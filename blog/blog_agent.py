import sys
sys.stdout.reconfigure(encoding="utf-8", errors="replace")
sys.stderr.reconfigure(encoding="utf-8", errors="replace")

"""
ERA Blog Agent — Gemini-powered multi-agent SEO blog generator.
Uses Google Gemini 2.5 Flash as the primary LLM.

Pipeline:
  Agent 0 → Topic ideation   (live trend scan via DuckDuckGo)
  Agent 1 → Keyword research
  Agent 2 → Competitor analysis
  Agent 3 → Outline architect
  Agent 4 → Content writer    (long-form markdown, 1000+ words)
  Agent 5 → SEO optimizer     (title, meta, slug, tags, FAQ)

Run directly:
  python blog_agent.py                        # auto-detect trending topic
  python blog_agent.py "Your custom topic"    # use a specific topic
"""

import json
import os
import re
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

BASE_DIR = Path(__file__).parent

try:
    from pydantic import BaseModel, Field
    from ddgs import DDGS
    from google import genai as _genai
    from google.genai import types as _gtypes
except ImportError as e:
    print(f"[ERROR] Missing dependency: {e}")
    print("Run:  pip install -r requirements.txt")
    sys.exit(1)

from blog_publisher import publish_blog  # noqa: E402 (local import after deps check)

# ── Config ────────────────────────────────────────────────────────────────────
_CFG_PATH = BASE_DIR / "blog_config.json"
try:
    with open(_CFG_PATH) as f:
        CFG = json.load(f)
except Exception as e:
    print(f"[ERROR] Cannot read blog_config.json: {e}")
    sys.exit(1)

SITE_NAME       = CFG["site_name"]
SITE_DESC       = CFG["site_description"]
TARGET_AUDIENCE = CFG["target_audience"]
CONTENT_ANGLE   = CFG["content_angle"]
TREND_QUERIES   = CFG.get("trend_queries", [])
COVER_IMAGES    = CFG.get("cover_images", [])
AUTHOR_NAME     = CFG["author_name"]
AUTHOR_ROLE     = CFG["author_role"]
AUTHOR_INITIALS = CFG["author_initials"]
CATEGORY        = CFG.get("default_category", "Market Intelligence")
GEMINI_MODEL    = CFG.get("gemini_model", "gemini-2.5-flash")
MIN_WORDS       = CFG.get("min_word_count", 800)

# ── Gemini client ─────────────────────────────────────────────────────────────
# Load .env from blog/ dir first, then era-agentic/ parent
from dotenv import load_dotenv
load_dotenv(BASE_DIR / ".env")
load_dotenv(BASE_DIR.parent / ".env")

GEMINI_API_KEY = os.getenv("GEMINI_API_KEY", "")
if not GEMINI_API_KEY:
    print("[ERROR] GEMINI_API_KEY not set. Add it to era-agentic/blog/.env")
    sys.exit(1)

_client = _genai.Client(api_key=GEMINI_API_KEY)

_prompt_tokens = 0
_output_tokens = 0

# ── Claude fallback (kicks in when Gemini daily quota is exhausted) ───────────
_gemini_exhausted = False
_claude_client    = None


def _get_claude_client():
    global _claude_client
    if _claude_client is not None:
        return _claude_client
    try:
        import anthropic  # optional dep
        api_key = os.getenv("ANTHROPIC_API_KEY", "")
        if not api_key:
            print("  [!] ANTHROPIC_API_KEY not set — Claude fallback unavailable.", flush=True)
            return None
        _claude_client = anthropic.Anthropic(api_key=api_key)
        print("  [Claude] Fallback client ready.", flush=True)
        return _claude_client
    except ImportError:
        print("  [!] anthropic not installed — run: pip install anthropic", flush=True)
        return None


def _call_claude(system: str, user: str, max_tokens: int = 4096, has_schema: bool = False) -> str:
    """Claude Haiku fallback — auto-used when Gemini daily quota is exhausted."""
    client = _get_claude_client()
    if not client:
        return ""
    _sys = system
    if has_schema:
        _sys += "\n\nIMPORTANT: Respond with valid JSON ONLY. No markdown fences, no explanation."
    try:
        resp = client.messages.create(
            model="claude-haiku-4-5-20251001",
            max_tokens=max_tokens,
            system=_sys,
            messages=[{"role": "user", "content": user}],
        )
        return resp.content[0].text if resp.content else ""
    except Exception as exc:
        print(f"  [Claude error] {exc}", flush=True)
        return ""


def _call(
    system: str,
    user: str,
    schema=None,
    max_tokens: int = 4096,
    retries: int = 4,
) -> str:
    """Single Gemini call with retry on transient errors; auto-falls back to Claude."""
    global _prompt_tokens, _output_tokens, _gemini_exhausted
    _TRANSIENT = ("503", "429", "500", "UNAVAILABLE", "RESOURCE_EXHAUSTED",
                  "INTERNAL", "overloaded", "timeout", "Timeout")

    # Quota already hit this session — skip Gemini entirely
    if _gemini_exhausted:
        return _call_claude(system, user, max_tokens, has_schema=(schema is not None))

    for attempt in range(1, retries + 1):
        try:
            cfg_kwargs: dict = dict(
                system_instruction=system,
                temperature=0.7,
                max_output_tokens=max_tokens,
            )
            if schema is not None:
                cfg_kwargs["response_mime_type"] = "application/json"
                cfg_kwargs["response_schema"]   = schema

            resp = _client.models.generate_content(
                model=GEMINI_MODEL,
                contents=user,
                config=_gtypes.GenerateContentConfig(**cfg_kwargs),
            )
            if resp.usage_metadata:
                _prompt_tokens += getattr(resp.usage_metadata, "prompt_token_count", 0)
                _output_tokens += getattr(resp.usage_metadata, "candidates_token_count", 0)
            return (resp.text or "").strip()

        except Exception as exc:
            err = str(exc)
            # Daily quota exhausted — switch to Claude for the rest of this run
            if "GenerateRequestsPerDay" in err:
                _gemini_exhausted = True
                print("  [!] Gemini daily quota exhausted — switching to Claude fallback.", flush=True)
                return _call_claude(system, user, max_tokens, has_schema=(schema is not None))
            if attempt < retries and any(t in err for t in _TRANSIENT):
                m = re.search(r"retry in (\d+(?:\.\d+)?)s", err)
                wait = min(int(float(m.group(1))) + 2, 90) if m else 25 * attempt
                print(f"  [retry {attempt}/{retries}] Gemini busy — waiting {wait}s…", flush=True)
                time.sleep(wait)
                continue
            print(f"  [Gemini error] {exc}", flush=True)
            return ""
    return ""


def _parse_json(text: str, fallback: dict) -> dict:
    """Safely parse JSON; return fallback on failure."""
    try:
        # Strip markdown fences if present
        t = text.strip()
        if t.startswith("```"):
            t = "\n".join(t.split("\n")[1:])
            t = t.rsplit("```", 1)[0]
        return json.loads(t.strip())
    except Exception:
        return fallback


# ── Pydantic schemas (used as Gemini response_schema) ─────────────────────────

class KeywordData(BaseModel):
    primary_keyword:           str       = Field(description="Main SEO target keyword")
    secondary_keywords:        list[str] = Field(description="5–8 secondary keywords")
    long_tail_keywords:        list[str] = Field(description="8–12 long-tail phrases")
    lsi_keywords:              list[str] = Field(description="10–15 LSI / semantic keywords")
    people_also_ask:           list[str] = Field(description="8–10 Google PAA questions")
    search_intent:             str       = Field(description="Informational / Commercial / Transactional")
    target_audience:           str       = Field(description="Specific audience profile")
    content_angle:             str       = Field(description="Unique editorial angle")
    estimated_monthly_searches: str      = Field(description="Rough monthly search volume")


class FAQItem(BaseModel):
    question: str
    answer:   str


class MetadataSchema(BaseModel):
    title:            str        = Field(description="SEO title, 52–60 chars")
    meta_description: str        = Field(description="148–158 char compelling meta description")
    excerpt:          str        = Field(description="2–3 sentence blog card summary")
    slug_suggestion:  str        = Field(description="Clean URL slug, hyphens only, lowercase")
    tags:             list[str]  = Field(description="5–7 specific tags")
    category:         str        = Field(description="Category name")
    read_time:        str        = Field(description="Estimated read time e.g. '7 min'")
    faq:              list[FAQItem] = Field(description="5–8 FAQ items")


# ── Agents ────────────────────────────────────────────────────────────────────

def agent_topic_ideator() -> str:
    """Agent 0: scan live trends and return the best blog topic."""
    print("\n[Agent 0] Scanning live trends…", flush=True)
    snippets: list[str] = []
    ddgs = DDGS(timeout=12)
    for query in TREND_QUERIES[:6]:
        try:
            for r in ddgs.text(query, max_results=3):
                snippets.append(f"- [{r.get('title')}] {r.get('body', '')[:200]}")
        except Exception:
            pass

    context = "\n".join(snippets[:80])
    print(f"  → {len(snippets)} live signals collected.", flush=True)

    topic = _call(
        f"You are a viral content strategist for '{SITE_NAME}', which is {SITE_DESC}.\n"
        "Return ONLY the final blog topic — one punchy, specific string, no quotes, no explanation.",
        f"Live trends:\n{context}\n\n"
        "Pick the single best viral + high-traffic blog topic for today's Indian finance audience:",
    ).strip("\"'").strip()

    print(f"  → Topic selected: {topic}", flush=True)
    return topic


def agent_keyword_research(topic: str) -> dict:
    """Agent 1: deep keyword research."""
    print("\n[Agent 1] Keyword research…", flush=True)

    result = _call(
        f"Elite SEO strategist for {SITE_NAME} ({SITE_DESC}).\nAudience: {TARGET_AUDIENCE}.",
        f"Topic: {topic}\n\nProvide comprehensive keyword research optimised for Indian finance search volume and intent.",
        schema=KeywordData,
    )
    data = _parse_json(result, {
        "primary_keyword": topic, "secondary_keywords": [], "long_tail_keywords": [],
        "lsi_keywords": [], "people_also_ask": [], "search_intent": "Informational",
        "target_audience": TARGET_AUDIENCE, "content_angle": CONTENT_ANGLE,
        "estimated_monthly_searches": "Medium",
    })
    print(f"  → Primary keyword: '{data.get('primary_keyword')}'", flush=True)
    return data


def agent_competitor_analysis(primary_kw: str, long_tails: list) -> str:
    """Agent 2: SERP competitor analysis and content gap."""
    print(f"\n[Agent 2] Competitor analysis for '{primary_kw}'…", flush=True)
    ddgs = DDGS(timeout=12)
    comp_data = ["=== TOP SERP RESULTS ==="]
    try:
        for i, r in enumerate(ddgs.text(primary_kw, max_results=6), 1):
            comp_data.append(f"{i}. {r.get('title')}\n   {r.get('body', '')[:220]}")
    except Exception as e:
        comp_data.append(f"Search failed: {e}")

    return _call(
        f"Senior SEO Content Strategist for {SITE_NAME}.\n"
        "Find exactly what competing content is missing so our article becomes the definitive resource.",
        f"Primary keyword: {primary_kw}\nSERP data:\n{chr(10).join(comp_data)}\n\n"
        "Provide a precise content gap analysis.",
    )


def agent_outline_generator(topic: str, keywords: dict, competitor_gap: str) -> str:
    """Agent 3: SEO-optimised content outline."""
    print("\n[Agent 3] Building content outline…", flush=True)
    pkw  = keywords.get("primary_keyword") or topic
    skws = "\n".join(f"- {k}" for k in (keywords.get("secondary_keywords") or []))
    paa  = "\n".join(f"- {q}" for q in (keywords.get("people_also_ask") or []))

    return _call(
        f"Master content architect for {SITE_NAME}. You create outlines that rank #1 on Google.",
        f"Topic: {topic}\nPrimary keyword: {pkw}\nSecondary keywords:\n{skws}\n\n"
        f"PAA questions:\n{paa}\n\nCompetitor gaps:\n{competitor_gap}\n\n"
        "Produce a DETAILED long-form outline targeting 1200+ words with:\n"
        "Hook → H2/H3 sections → Key takeaways → FAQ → Conclusion.",
    )


def agent_content_writer(outline: str, keywords: dict, topic: str) -> str:
    """Agent 4: write the full long-form article."""
    print("\n[Agent 4] Writing article…", flush=True)
    pkw = keywords.get("primary_keyword") or topic

    return _call(
        f"Top-tier finance writer for {SITE_NAME}.\n"
        f"Write for: {TARGET_AUDIENCE}\nAngle: {CONTENT_ANGLE}\n"
        f"Target keyword: {pkw}\n"
        "Format with markdown (# for title, ## for H2, ### for H3). No HTML. "
        "Tables and bullet lists where appropriate.",
        f"Topic: {topic}\n\nOutline:\n{outline}\n\nWrite the complete, publication-ready article.",
        max_tokens=8192,
    )


def agent_seo_optimizer(content: str, keywords: dict) -> dict:
    """Agent 5: generate SEO metadata + FAQ."""
    print("\n[Agent 5] SEO optimisation…", flush=True)
    pkw = keywords.get("primary_keyword") or ""

    result = _call(
        f"Elite SEO metadata specialist for {SITE_NAME}.",
        f"Primary keyword: {pkw}\n\nArticle content:\n{content[:6000]}\n\n"
        "Generate optimised metadata per the schema.",
        schema=MetadataSchema,
    )
    data = _parse_json(result, {
        "title": topic if (topic := keywords.get("primary_keyword")) else SITE_NAME,
        "meta_description": "An analysis from " + SITE_NAME,
        "excerpt": "Read our latest market intelligence post.",
        "slug_suggestion": "new-post",
        "tags": ["Finance", "India"],
        "category": CATEGORY,
        "read_time": "6 min",
        "faq": [],
    })
    print(f"  → Title: '{data.get('title')}'", flush=True)
    return data


# ── Orchestrator ──────────────────────────────────────────────────────────────

def run_blog_pipeline(topic: str) -> bool:
    """Run the full 5-agent pipeline and publish. Returns True on success."""
    print("=" * 66, flush=True)
    print(f"[*] ERA BLOG AGENT — {SITE_NAME}", flush=True)
    print(f"    Gemini model : {GEMINI_MODEL}", flush=True)
    print(f"    Topic        : {topic}", flush=True)
    print("=" * 66, flush=True)

    keywords       = agent_keyword_research(topic)
    pkw            = keywords.get("primary_keyword") or topic
    long_tails     = keywords.get("long_tail_keywords") or []
    competitor_gap = agent_competitor_analysis(pkw, long_tails)
    outline        = agent_outline_generator(topic, keywords, competitor_gap)
    content        = agent_content_writer(outline, keywords, topic)
    metadata       = agent_seo_optimizer(content, keywords)

    if not content or len(content.split()) < MIN_WORDS:
        print(f"\n[!] ABORTED — Content too short ({len(content.split())} words, min {MIN_WORDS}).", flush=True)
        return False

    word_count = len(content.split())
    print(f"\n[*] Content ready — ~{word_count:,} words.", flush=True)
    print(f"    Tokens used  : {_prompt_tokens:,} prompt + {_output_tokens:,} output", flush=True)

    # Build final slug
    raw_slug  = (metadata.get("slug_suggestion") or topic).lower()
    raw_slug  = raw_slug.replace(" ", "-").replace("_", "-")
    raw_slug  = "".join(c for c in raw_slug if c.isalnum() or c == "-").strip("-")
    slug      = f"{raw_slug}-{int(datetime.now(timezone.utc).timestamp())}"

    cover = COVER_IMAGES[abs(hash(slug)) % len(COVER_IMAGES)] if COVER_IMAGES else ""

    publish_blog(
        slug             = slug,
        title            = metadata.get("title", topic),
        content          = content,
        excerpt          = metadata.get("excerpt", ""),
        author           = AUTHOR_NAME,
        author_role      = AUTHOR_ROLE,
        author_initials  = AUTHOR_INITIALS,
        category         = metadata.get("category", CATEGORY),
        tags             = metadata.get("tags", []),
        read_time        = metadata.get("read_time", "6 min"),
        featured         = True,
        cover_image      = cover,
        meta_description = metadata.get("meta_description", ""),
        faq              = metadata.get("faq", []),
    )

    print("\n[*] PIPELINE COMPLETED SUCCESSFULLY!", flush=True)
    return True


if __name__ == "__main__":
    _topic = sys.argv[1].strip() if len(sys.argv) > 1 else agent_topic_ideator()
    if not _topic:
        print("[!] Could not determine a topic. Aborting.")
        sys.exit(1)
    success = run_blog_pipeline(_topic)
    sys.exit(0 if success else 1)
