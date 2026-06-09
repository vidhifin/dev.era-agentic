"""
Publish all saved markdown files in output/ to the ERA blog DB.
Run this once after a server restart or after quota issues prevented API publishing.

Usage:
    python publish_saved.py
"""

import sys
sys.stdout.reconfigure(encoding="utf-8", errors="replace")

import json
from pathlib import Path

BASE = Path(__file__).parent
OUTPUT_DIR = BASE / "output"

from dotenv import load_dotenv
load_dotenv(BASE / ".env")

from blog_publisher import publish_blog


def _parse_frontmatter(text: str) -> tuple[dict, str]:
    """Split ---JSON--- frontmatter from markdown body."""
    if not text.startswith("---"):
        return {}, text
    end = text.find("\n---\n", 4)
    if end == -1:
        return {}, text
    fm_raw = text[4:end].strip()
    body   = text[end + 5:].strip()
    try:
        return json.loads(fm_raw), body
    except Exception:
        return {}, body


def main():
    files = sorted(OUTPUT_DIR.glob("*.md"))
    if not files:
        print("No saved articles found in output/")
        return

    ok = fail = skip = 0
    for path in files:
        text = path.read_text(encoding="utf-8")
        meta, content = _parse_frontmatter(text)
        if not meta or not content:
            print(f"  ⚠️  Skipping {path.name} — could not parse frontmatter")
            skip += 1
            continue

        slug = meta.get("slug") or path.stem
        print(f"\n→ Publishing: {meta.get('title', slug)}")
        faq_raw = meta.get("faq") or []
        result = publish_blog(
            slug             = slug,
            title            = meta.get("title", slug),
            content          = content,
            excerpt          = meta.get("excerpt", ""),
            author           = meta.get("author", "ERA Research Team"),
            author_role      = meta.get("author_role", "Quantitative Analyst"),
            author_initials  = meta.get("author_initials", "ER"),
            category         = meta.get("category", "Market Intelligence"),
            tags             = meta.get("tags") or [],
            read_time        = meta.get("read_time", "6 min"),
            featured         = bool(meta.get("featured", False)),
            cover_image      = meta.get("cover_image", ""),
            meta_description = meta.get("meta_description", ""),
            faq              = faq_raw,
        )
        if result:
            ok += 1
        else:
            fail += 1

    print(f"\n{'='*50}")
    print(f"Done: {ok} published, {fail} failed, {skip} skipped")


if __name__ == "__main__":
    main()
