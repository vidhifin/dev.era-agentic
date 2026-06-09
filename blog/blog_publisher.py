"""
ERA Blog Publisher
Saves generated blog posts as markdown files (output/) AND pushes to the
ERA backend API (/api/blogs) when PUBLISH_API_URL + BLOG_ADMIN_KEY are set.
Falls back to direct SQLite write if the API is unreachable or returns 404.
"""

import json
import os
import sqlite3
import uuid
from datetime import datetime, timezone
from pathlib import Path

import requests
from dotenv import load_dotenv

_BASE = Path(__file__).parent
load_dotenv(_BASE / ".env")
load_dotenv(_BASE.parent / ".env")

API_URL     = os.getenv("PUBLISH_API_URL", "")
ADMIN_KEY   = os.getenv("BLOG_ADMIN_KEY", os.getenv("ADMIN_API_KEY", "era-blog-secret-2025"))
SAVE_LOCAL  = os.getenv("SAVE_TO_FILE", "true").lower() == "true"
OUTPUT_DIR  = Path(os.getenv("OUTPUT_DIR", str(_BASE / "output")))

# Direct DB path (same as blog_route.py uses)
_DB_PATH = _BASE.parent / "era-server" / "era_blogs.db"


def _write_direct_db(slug, title, content, excerpt, author, author_role,
                     author_initials, category, tags, read_time, featured,
                     cover_image, meta_description, faq, now) -> bool:
    """Write directly to SQLite when the API is not available."""
    try:
        conn = sqlite3.connect(str(_DB_PATH))
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("""
            CREATE TABLE IF NOT EXISTS blogs (
                id TEXT PRIMARY KEY, slug TEXT UNIQUE NOT NULL,
                title TEXT NOT NULL, excerpt TEXT, content TEXT NOT NULL,
                author TEXT DEFAULT 'ERA Research Team',
                author_role TEXT DEFAULT 'Quantitative Analyst',
                author_initials TEXT DEFAULT 'ER',
                cover_image TEXT DEFAULT '', category TEXT DEFAULT 'Market Intelligence',
                tags TEXT DEFAULT '[]', read_time TEXT DEFAULT '5 min',
                published_at TEXT DEFAULT (datetime('now')),
                featured INTEGER DEFAULT 0, meta_description TEXT DEFAULT '',
                faq TEXT DEFAULT '[]'
            )
        """)
        conn.execute("""
            INSERT OR IGNORE INTO blogs
            (id, slug, title, excerpt, content, author, author_role, author_initials,
             cover_image, category, tags, read_time, published_at, featured,
             meta_description, faq)
            VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
        """, (
            str(uuid.uuid4()), slug, title, excerpt, content,
            author, author_role, author_initials,
            cover_image, category, json.dumps(tags, ensure_ascii=False),
            read_time, now, int(featured),
            meta_description, json.dumps(faq, ensure_ascii=False),
        ))
        conn.commit()
        conn.close()
        print(f"  ✅ Saved directly to DB → {_DB_PATH}", flush=True)
        return True
    except Exception as e:
        print(f"  ❌ Direct DB write failed: {e}", flush=True)
        return False


def publish_blog(
    slug: str,
    title: str,
    content: str,
    excerpt: str = "",
    author: str = "ERA Research Team",
    author_role: str = "Quantitative Analyst",
    author_initials: str = "ER",
    category: str = "Market Intelligence",
    tags: list = None,
    read_time: str = "6 min",
    featured: bool = True,
    cover_image: str = "",
    meta_description: str = "",
    faq: list = None,
) -> bool:
    """Save locally and/or push to API. Returns True if API push succeeded (or not configured)."""
    tags = tags or []
    faq  = faq  or []
    now  = datetime.now(timezone.utc).isoformat()

    # ── 1. Save markdown file ─────────────────────────────────────────────────
    if SAVE_LOCAL:
        OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
        faq_md = ""
        if faq:
            faq_md = "\n\n## Frequently Asked Questions\n\n"
            for item in faq:
                faq_md += f"### {item.get('question', '')}\n{item.get('answer', '')}\n\n"

        frontmatter = json.dumps({
            "title": title, "slug": slug, "excerpt": excerpt,
            "author": author, "author_role": author_role, "author_initials": author_initials,
            "category": category, "tags": tags, "read_time": read_time,
            "featured": featured, "cover_image": cover_image,
            "meta_description": meta_description, "date": now,
        }, indent=2, ensure_ascii=False)

        md = f"---\n{frontmatter}\n---\n\n{content}{faq_md}"
        out_path = OUTPUT_DIR / f"{slug}.md"
        out_path.write_text(md, encoding="utf-8")
        print(f"  ✅ Saved locally → {out_path}", flush=True)

    # ── 2. Push to ERA backend (with direct DB fallback) ─────────────────────
    if API_URL and API_URL.startswith("http"):
        payload = {
            "slug": slug, "title": title, "content": content, "excerpt": excerpt,
            "author": author, "author_role": author_role, "author_initials": author_initials,
            "category": category, "tags": tags, "read_time": read_time,
            "featured": featured, "cover_image": cover_image,
            "meta_description": meta_description, "faq": faq,
        }
        try:
            r = requests.post(
                API_URL, json=payload,
                headers={"Content-Type": "application/json", "x-admin-key": ADMIN_KEY},
                timeout=15,
            )
            if r.status_code in (200, 201):
                print(f"  ✅ Published to API → {API_URL}", flush=True)
                return True
            elif r.status_code == 409:
                print(f"  ⚠️  Slug '{slug}' already exists — skipping.", flush=True)
                return True
            elif r.status_code == 404:
                print("  ⚠️  API route not found (server may need restart) — writing directly to DB.", flush=True)
                return _write_direct_db(slug, title, content, excerpt, author, author_role,
                                        author_initials, category, tags, read_time, featured,
                                        cover_image, meta_description, faq, now)
            else:
                print(f"  ❌ API error {r.status_code}: {r.text[:200]}", flush=True)
                return False
        except requests.exceptions.ConnectionError:
            print("  ⚠️  API server unreachable — writing directly to DB.", flush=True)
            return _write_direct_db(slug, title, content, excerpt, author, author_role,
                                    author_initials, category, tags, read_time, featured,
                                    cover_image, meta_description, faq, now)
        except Exception as e:
            print(f"  ❌ API connection failed: {e}", flush=True)
            return False
    else:
        print("  ℹ️  PUBLISH_API_URL not set — writing directly to DB.", flush=True)
        return _write_direct_db(slug, title, content, excerpt, author, author_role,
                                author_initials, category, tags, read_time, featured,
                                cover_image, meta_description, faq, now)
