"""
ERA Blog API — /api/blogs/*
SQLite-backed blog CRUD.  All writes require the x-admin-key header.
DB: era_blogs.db (same dir as this file, auto-created on first write).
"""

import json
import os
import sqlite3
import uuid
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

from fastapi import APIRouter, Header, HTTPException, Query
from fastapi.responses import JSONResponse
from pydantic import BaseModel

router = APIRouter()

_DB_PATH = Path(__file__).parent / "era_blogs.db"
_ADMIN_KEY = os.environ.get("BLOG_ADMIN_KEY", "era-blog-secret-2025")

# ── DB helpers ────────────────────────────────────────────────────────────────

@contextmanager
def _db():
    conn = sqlite3.connect(str(_DB_PATH))
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def _ensure_schema():
    with _db() as conn:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS blogs (
                id              TEXT PRIMARY KEY,
                slug            TEXT UNIQUE NOT NULL,
                title           TEXT NOT NULL,
                excerpt         TEXT,
                content         TEXT NOT NULL,
                author          TEXT DEFAULT 'Intrynsic Research Team',
                author_role     TEXT DEFAULT 'Quantitative Analyst',
                author_initials TEXT DEFAULT 'ER',
                cover_image     TEXT DEFAULT '',
                category        TEXT DEFAULT 'Market Intelligence',
                tags            TEXT DEFAULT '[]',
                read_time       TEXT DEFAULT '5 min',
                published_at    TEXT DEFAULT (datetime('now')),
                featured        INTEGER DEFAULT 0,
                meta_description TEXT DEFAULT '',
                faq             TEXT DEFAULT '[]'
            )
        """)


_ensure_schema()


def _row_to_dict(row: sqlite3.Row) -> dict:
    d = dict(row)
    for field in ("tags", "faq"):
        try:
            d[field] = json.loads(d[field] or "[]")
        except Exception:
            d[field] = []
    d["featured"] = bool(d.get("featured"))
    return d


# ── Request / Response models ─────────────────────────────────────────────────

class BlogCreate(BaseModel):
    slug: str
    title: str
    content: str
    excerpt: str = ""
    author: str = "Intrynsic Research Team"
    author_role: str = "Quantitative Analyst"
    author_initials: str = "ER"
    cover_image: str = ""
    category: str = "Market Intelligence"
    tags: list[str] = []
    read_time: str = "5 min"
    featured: bool = False
    meta_description: str = ""
    faq: list[dict] = []


# ── Routes ────────────────────────────────────────────────────────────────────

@router.get("/api/blogs")
async def list_blogs(
    category: Optional[str] = Query(None),
    featured: Optional[bool] = Query(None),
    limit: int = Query(20, ge=1, le=100),
    offset: int = Query(0, ge=0),
):
    """List published blogs, newest first. Optional category and featured filters."""
    filters, params = [], []
    if category:
        filters.append("category = ?")
        params.append(category)
    if featured is not None:
        filters.append("featured = ?")
        params.append(int(featured))
    where = ("WHERE " + " AND ".join(filters)) if filters else ""
    params_q = params + [limit, offset]

    with _db() as conn:
        rows = conn.execute(
            f"SELECT * FROM blogs {where} ORDER BY published_at DESC LIMIT ? OFFSET ?",
            params_q,
        ).fetchall()
        total = conn.execute(
            f"SELECT COUNT(*) FROM blogs {where}", params
        ).fetchone()[0]

    return {
        "blogs": [_row_to_dict(r) for r in rows],
        "total": total,
        "limit": limit,
        "offset": offset,
    }


@router.get("/api/blogs/categories")
async def list_categories():
    """Return distinct categories with post counts."""
    with _db() as conn:
        rows = conn.execute(
            "SELECT category, COUNT(*) as count FROM blogs GROUP BY category ORDER BY count DESC"
        ).fetchall()
    return [{"category": r["category"], "count": r["count"]} for r in rows]


@router.get("/api/blogs/{slug}")
async def get_blog(slug: str):
    """Fetch a single blog post by slug."""
    with _db() as conn:
        row = conn.execute("SELECT * FROM blogs WHERE slug = ?", (slug,)).fetchone()
    if not row:
        raise HTTPException(status_code=404, detail=f"Blog post '{slug}' not found.")
    return _row_to_dict(row)


@router.post("/api/blogs")
async def create_blog(
    body: BlogCreate,
    x_admin_key: Optional[str] = Header(None),
):
    """Create a new blog post. Requires x-admin-key header."""
    if x_admin_key != _ADMIN_KEY:
        raise HTTPException(status_code=401, detail="Invalid or missing admin key.")

    post_id = str(uuid.uuid4())
    now = datetime.now(timezone.utc).isoformat()

    try:
        with _db() as conn:
            conn.execute(
                """INSERT INTO blogs
                   (id, slug, title, excerpt, content, author, author_role,
                    author_initials, cover_image, category, tags, read_time,
                    published_at, featured, meta_description, faq)
                   VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                (
                    post_id,
                    body.slug,
                    body.title,
                    body.excerpt,
                    body.content,
                    body.author,
                    body.author_role,
                    body.author_initials,
                    body.cover_image,
                    body.category,
                    json.dumps(body.tags),
                    body.read_time,
                    now,
                    int(body.featured),
                    body.meta_description,
                    json.dumps(body.faq),
                ),
            )
    except sqlite3.IntegrityError:
        raise HTTPException(status_code=409, detail=f"Slug '{body.slug}' already exists.")

    return {"id": post_id, "slug": body.slug, "published_at": now}


@router.delete("/api/blogs/{slug}")
async def delete_blog(
    slug: str,
    x_admin_key: Optional[str] = Header(None),
):
    """Delete a blog post by slug. Requires x-admin-key header."""
    if x_admin_key != _ADMIN_KEY:
        raise HTTPException(status_code=401, detail="Invalid or missing admin key.")
    with _db() as conn:
        result = conn.execute("DELETE FROM blogs WHERE slug = ?", (slug,))
    if result.rowcount == 0:
        raise HTTPException(status_code=404, detail=f"Blog post '{slug}' not found.")
    return {"deleted": slug}
