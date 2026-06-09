# ERA Blog Automation

Gemini-powered multi-agent SEO blog generator.  
Publishes two new posts daily — **10:00 AM IST** and **5:00 PM IST** — fully automatically.

---

## Folder structure

```
era-agentic/blog/
├── blog_agent.py          ← 6-agent Gemini pipeline (topic → keywords → outline → article → SEO)
├── blog_publisher.py      ← Save to output/ AND push to /api/blogs
├── blog_scheduler.py      ← Python daemon: fires at 10 AM + 5 PM IST
├── blog_config.json       ← Site name, audience, trend queries, Gemini model
├── requirements.txt       ← Python deps
├── .env.example           ← Copy to .env and fill in keys
│
├── run_now.bat            ← Run the agent once (with optional topic)
├── start_scheduler.bat    ← Start the Python daemon manually
├── windows_task_schedule.bat ← Register as Windows Scheduled Tasks (run as Admin)
│
├── output/                ← Generated .md files (one per post)
└── logs/                  ← Scheduler + agent logs (daily rotation)
```

---

## Quick start

### 1. Install dependencies
```bash
cd era-agentic/blog
pip install -r requirements.txt
```

### 2. Create your .env
```bash
copy .env.example .env
# Edit .env — set GEMINI_API_KEY at minimum
```

### 3. Test one run
```bash
python blog_agent.py                        # auto-detect topic
python blog_agent.py "Nifty 50 outlook 2025"  # custom topic
```

### 4a. Start Python scheduler (foreground daemon)
```bash
python blog_scheduler.py            # runs forever, fires at 10 AM + 5 PM IST
python blog_scheduler.py --test     # dry-run (logs without calling Gemini)
python blog_scheduler.py --now      # run immediately once then exit
```

### 4b. Register as Windows Scheduled Tasks (recommended for production)
Right-click `windows_task_schedule.bat` → **Run as administrator**.  
This creates two tasks:
- `ERA_Blog_10AM` — fires daily at 10:00 AM
- `ERA_Blog_5PM` — fires daily at 05:00 PM

---

## Configuration (`blog_config.json`)

| Key | Default | Description |
|-----|---------|-------------|
| `site_name` | ERA AI | Brand name injected into prompts |
| `target_audience` | Indian investors… | LLM audience profile |
| `trend_queries` | 8 queries | DuckDuckGo search queries for topic ideation |
| `schedule_times_ist` | `["10:00","17:00"]` | IST times to fire |
| `gemini_model` | `gemini-2.5-flash` | Gemini model ID |
| `min_word_count` | 800 | Abort if article shorter than this |

---

## Backend API

The ERA server exposes `/api/blogs` (see `era-server/blog_route.py`):

| Method | Endpoint | Auth | Description |
|--------|----------|------|-------------|
| GET | `/api/blogs` | — | List posts (filter by category, featured) |
| GET | `/api/blogs/{slug}` | — | Single post |
| GET | `/api/blogs/categories` | — | Category counts |
| POST | `/api/blogs` | `x-admin-key` | Create post |
| DELETE | `/api/blogs/{slug}` | `x-admin-key` | Delete post |

Set `BLOG_ADMIN_KEY` in `.env` to match the server's `BLOG_ADMIN_KEY` env var.

---

## Frontend pages

| Route | File | Description |
|-------|------|-------------|
| `/blog` | `frontend/app/blog/page.tsx` | Top-level blog listing (dynamic, API-driven) |
| `/blog/{slug}` | `frontend/app/blog/[slug]/page.tsx` | Full article with markdown rendering + FAQ accordion |
