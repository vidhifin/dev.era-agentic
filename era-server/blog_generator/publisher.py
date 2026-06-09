import os
import requests
import json
from datetime import datetime, timezone
from dotenv import load_dotenv

load_dotenv(".env")

API_URL = os.getenv("PUBLISH_API_URL")
ADMIN_KEY = os.getenv("ADMIN_API_KEY")
SAVE_TO_FILE = os.getenv("SAVE_TO_FILE", "true").lower() == "true"
OUTPUT_DIR = os.getenv("OUTPUT_DIR", "./output")

def publish_blog(slug, title, content, excerpt, author, category, tags, read_time,
                 featured=False, cover_image="", meta_description="", faq=None,
                 author_role="Content Strategist", author_initials="ET"):
    """
    Publishes a new blog to a backend API if configured, and saves it to a local markdown file.
    """
    
    # Optional: Format the blog as markdown frontmatter to save it locally
    if SAVE_TO_FILE:
        if not os.path.exists(OUTPUT_DIR):
            os.makedirs(OUTPUT_DIR)
        
        md_content = f"""---
title: "{title}"
slug: "{slug}"
excerpt: "{excerpt}"
author: "{author}"
author_role: "{author_role}"
category: "{category}"
tags: {json.dumps(tags)}
read_time: "{read_time}"
featured: {str(featured).lower()}
cover_image: "{cover_image}"
meta_description: "{meta_description}"
date: "{datetime.now(timezone.utc).isoformat()}"
---

{content}
"""
        # Append FAQs if available
        if faq and len(faq) > 0:
            md_content += "\n## Frequently Asked Questions\n\n"
            for f in faq:
                md_content += f"### {f.get('question')}\n{f.get('answer')}\n\n"
                
        file_path = os.path.join(OUTPUT_DIR, f"{slug}.md")
        with open(file_path, "w", encoding="utf-8") as f:
            f.write(md_content)
        print(f"[SUCCESS] Saved locally to {file_path}")

    # Push to API if configured
    if API_URL and ADMIN_KEY and API_URL.startswith("http"):
        payload = {
            "slug": slug,
            "title": title,
            "content": content,
            "excerpt": excerpt,
            "author": author,
            "author_role": author_role,
            "author_initials": author_initials,
            "category": category,
            "tags": tags,
            "read_time": read_time,
            "featured": featured,
            "cover_image": cover_image,
            "meta_description": meta_description,
            "faq": faq or []
        }
        
        headers = {
            "Content-Type": "application/json",
            "x-admin-key": ADMIN_KEY
        }
        
        print(f"Uploading blog '{title}' to {API_URL}...")
        try:
            response = requests.post(API_URL, json=payload, headers=headers)
            if response.status_code == 200:
                print("[SUCCESS] Successfully published to API!")
            else:
                print(f"[FAILED] Failed to publish. Status: {response.status_code}")
                print(response.text)
        except Exception as e:
            print(f"Error connecting to backend API: {e}")
    else:
        print("[INFO] API_URL or ADMIN_API_KEY not configured. Skipping API push.")
