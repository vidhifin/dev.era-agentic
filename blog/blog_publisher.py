"""
ERA Blog Publisher — Production Edition
========================================
Publishing pipeline (in order):
  1. Save markdown → frontend/content/blog/{slug}.md   (picked up by Next.js)
  2. Git commit + push → GitHub                        (triggers Vercel auto-deploy)
  3. Call Vercel Deploy Hook  (optional — faster redeploy, set VERCEL_DEPLOY_HOOK_URL)
  4. Save markdown → blog/output/{slug}.md             (local backup — always)
  5. POST to ERA Flask API     (optional — legacy, set PUBLISH_API_URL)
  6. Direct SQLite fallback    (if Flask API is unreachable)

Steps 1-2 are the production path. Steps 4-6 are kept for backwards-compatibility
with the local development server.
"""

import json
import os
import sqlite3
import subprocess
import uuid
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import quote as url_quote

import requests
from dotenv import load_dotenv

_BASE = Path(__file__).parent
load_dotenv(_BASE / ".env")
load_dotenv(_BASE / ".env.local", override=True)   # production overrides
load_dotenv(_BASE.parent / ".env")

# ── Config ─────────────────────────────────────────────────────────────────────
API_URL     = os.getenv("PUBLISH_API_URL", "")
ADMIN_KEY   = os.getenv("BLOG_ADMIN_KEY", os.getenv("ADMIN_API_KEY", "era-blog-secret-2025"))
SAVE_LOCAL  = os.getenv("SAVE_TO_FILE", "true").lower() == "true"
OUTPUT_DIR  = Path(os.getenv("OUTPUT_DIR", str(_BASE / "output")))

# Production: GitHub auto-publish (triggers Vercel redeploy)
GITHUB_TOKEN  = os.getenv("GITHUB_TOKEN", "")
GITHUB_REPO   = os.getenv("GITHUB_REPO", "")        # e.g. "yourname/era-agentic"
GITHUB_BRANCH = os.getenv("GITHUB_BRANCH", "main")
VERCEL_HOOK   = os.getenv("VERCEL_DEPLOY_HOOK_URL", "")

# Frontend content directory (relative to repo root)
_REPO_ROOT    = _BASE.parent
_CONTENT_DIR  = _REPO_ROOT / "frontend" / "content" / "blog"

# SQLite fallback
_DB_PATH = _REPO_ROOT / "era-server" / "era_blogs.db"


# ── Helper: build YAML-compatible frontmatter for gray-matter ─────────────────
def _build_frontmatter(data: dict) -> str:
    """
    Produce frontmatter that gray-matter can parse.
    We use compact JSON-in-YAML (JSON is valid YAML) to avoid pyyaml dependency.
    """
    return "---\n" + json.dumps(data, indent=2, ensure_ascii=False) + "\n---\n"


# ── Step 1: Write to frontend/content/blog/ ────────────────────────────────────
def _save_to_frontend_content(
    slug: str, title: str, content: str, excerpt: str,
    author: str, author_role: str, author_initials: str,
    category: str, tags: list, read_time: str, featured: bool,
    cover_image: str, meta_description: str, faq: list, now: str,
) -> Path | None:
    """Write the post as a markdown file into the Next.js content directory."""
    try:
        _CONTENT_DIR.mkdir(parents=True, exist_ok=True)

        frontmatter_data = {
            "id": str(uuid.uuid4())[:8],
            "slug": slug,
            "title": title,
            "excerpt": excerpt,
            "author": author,
            "author_role": author_role,
            "author_initials": author_initials,
            "cover_image": cover_image,
            "category": category,
            "tags": tags,
            "read_time": read_time,
            "published_at": now,
            "featured": featured,
            "meta_description": meta_description,
            "faq": faq,
        }

        md_content = _build_frontmatter(frontmatter_data) + "\n" + content
        dest = _CONTENT_DIR / f"{slug}.md"
        dest.write_text(md_content, encoding="utf-8")
        print(f"  ✅ Saved to frontend/content/blog/{slug}.md", flush=True)
        return dest

    except Exception as exc:
        print(f"  ❌ Could not save to frontend/content/blog: {exc}", flush=True)
        return None


# ── Step 2: Git commit + push → GitHub ────────────────────────────────────────
def _git_push(filepath: Path, title: str) -> bool:
    """
    Stage the new markdown file, commit, and push to GitHub.
    Requires GITHUB_TOKEN + GITHUB_REPO to be set in .env.
    """
    if not GITHUB_TOKEN or not GITHUB_REPO:
        print(
            "  ⚠️  GITHUB_TOKEN / GITHUB_REPO not set — skipping git push.\n"
            "      Post saved locally; push manually or set env vars for auto-deploy.",
            flush=True,
        )
        return False

    try:
        rel = filepath.relative_to(_REPO_ROOT).as_posix()

        # Stage
        subprocess.run(
            ["git", "add", rel],
            cwd=_REPO_ROOT, check=True, capture_output=True, timeout=30,
        )

        # Commit (only if there are staged changes)
        result = subprocess.run(
            ["git", "diff", "--cached", "--quiet"],
            cwd=_REPO_ROOT, capture_output=True,
        )
        if result.returncode == 0:
            print(f"  ⚠️  Git: nothing to commit (slug already exists).", flush=True)
            return False

        subprocess.run(
            ["git", "commit", "-m", f"blog: {title[:72]}"],
            cwd=_REPO_ROOT, check=True, capture_output=True, timeout=30,
        )

        # Push with token embedded in HTTPS URL (never logged)
        safe_token = url_quote(GITHUB_TOKEN, safe="")
        push_url   = f"https://{safe_token}@github.com/{GITHUB_REPO}.git"
        subprocess.run(
            ["git", "push", push_url, GITHUB_BRANCH],
            cwd=_REPO_ROOT, check=True, capture_output=True, timeout=60,
        )

        print(f"  ✅ Pushed to GitHub → {GITHUB_REPO}:{GITHUB_BRANCH}", flush=True)
        print(f"     Vercel will auto-deploy in ~2 min.", flush=True)
        return True

    except subprocess.CalledProcessError as exc:
        stderr = (exc.stderr or b"").decode(errors="replace").replace(GITHUB_TOKEN, "***")
        print(f"  ❌ Git push failed: {stderr[:300]}", flush=True)
        return False
    except Exception as exc:
        print(f"  ❌ Git operation failed: {exc}", flush=True)
        return False


# ── Step 3: Vercel Deploy Hook (optional) ─────────────────────────────────────
def _trigger_vercel_deploy() -> None:
    if not VERCEL_HOOK:
        return
    try:
        r = requests.post(VERCEL_HOOK, timeout=10)
        if r.ok:
            print("  ✅ Vercel deploy hook triggered — deployment queued.", flush=True)
        else:
            print(f"  ⚠️  Vercel hook returned {r.status_code}", flush=True)
    except Exception as exc:
        print(f"  ⚠️  Vercel hook failed: {exc}", flush=True)


# ── Step 4: Local markdown backup ─────────────────────────────────────────────
def _save_local_backup(
    slug: str, title: str, content: str, excerpt: str,
    author: str, author_role: str, author_initials: str,
    category: str, tags: list, read_time: str, featured: bool,
    cover_image: str, meta_description: str, faq: list, now: str,
) -> None:
    if not SAVE_LOCAL:
        return
    try:
        OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
        fm = json.dumps(
            {
                "title": title, "slug": slug, "excerpt": excerpt,
                "author": author, "author_role": author_role, "author_initials": author_initials,
                "category": category, "tags": tags, "read_time": read_time,
                "featured": featured, "cover_image": cover_image,
                "meta_description": meta_description, "date": now,
            },
            indent=2, ensure_ascii=False,
        )
        faq_md = ""
        if faq:
            faq_md = "\n\n## Frequently Asked Questions\n\n"
            for item in faq:
                faq_md += f"### {item.get('question', '')}\n{item.get('answer', '')}\n\n"

        (OUTPUT_DIR / f"{slug}.md").write_text(
            f"---\n{fm}\n---\n\n{content}{faq_md}", encoding="utf-8"
        )
        print(f"  ✅ Backup saved → {OUTPUT_DIR / f'{slug}.md'}", flush=True)
    except Exception as exc:
        print(f"  ⚠️  Local backup failed: {exc}", flush=True)


# ── Step 5/6: Legacy ERA Flask API + SQLite fallback ──────────────────────────
def _write_direct_db(slug, title, content, excerpt, author, author_role,
                     author_initials, category, tags, read_time, featured,
                     cover_image, meta_description, faq, now) -> bool:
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
        print(f"  ✅ Saved directly to SQLite → {_DB_PATH}", flush=True)
        return True
    except Exception as exc:
        print(f"  ❌ Direct DB write failed: {exc}", flush=True)
        return False


def _push_to_flask_api(slug, title, content, excerpt, author, author_role,
                        author_initials, category, tags, read_time, featured,
                        cover_image, meta_description, faq, now) -> bool | None:
    """Returns True=success, False=error, None=API not configured."""
    if not (API_URL and API_URL.startswith("http")):
        return None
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
            print(f"  ✅ Published to Flask API → {API_URL}", flush=True)
            return True
        if r.status_code == 409:
            print(f"  ⚠️  Slug '{slug}' already exists — skipping API.", flush=True)
            return True
        if r.status_code == 404:
            print("  ⚠️  Flask API route not found — falling back to SQLite.", flush=True)
            return False
        print(f"  ❌ API error {r.status_code}: {r.text[:200]}", flush=True)
        return False
    except requests.exceptions.ConnectionError:
        return False
    except Exception as exc:
        print(f"  ❌ API connection failed: {exc}", flush=True)
        return False


# ── Public entry point ─────────────────────────────────────────────────────────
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
    tags = tags or []
    faq  = faq  or []
    now  = datetime.now(timezone.utc).isoformat()

    print(f"\n📤 Publishing: {title[:60]}", flush=True)

    # 1. Write to frontend/content/blog/ (makes it available on Vercel)
    content_file = _save_to_frontend_content(
        slug, title, content, excerpt, author, author_role, author_initials,
        category, tags, read_time, featured, cover_image, meta_description, faq, now,
    )

    # 2. Git commit + push → GitHub → Vercel redeploys automatically
    pushed = False
    if content_file:
        pushed = _git_push(content_file, title)

    # 3. Trigger Vercel deploy hook (speeds up deployment if set)
    if pushed:
        _trigger_vercel_deploy()

    # 4. Local markdown backup (always, as a safety net)
    _save_local_backup(
        slug, title, content, excerpt, author, author_role, author_initials,
        category, tags, read_time, featured, cover_image, meta_description, faq, now,
    )

    # 5. Legacy Flask API + SQLite (for local dev server compatibility)
    api_result = _push_to_flask_api(
        slug, title, content, excerpt, author, author_role, author_initials,
        category, tags, read_time, featured, cover_image, meta_description, faq, now,
    )
    if api_result is False:
        _write_direct_db(
            slug, title, content, excerpt, author, author_role, author_initials,
            category, tags, read_time, featured, cover_image, meta_description, faq, now,
        )

    return content_file is not None
