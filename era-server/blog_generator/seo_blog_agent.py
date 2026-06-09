import os
import sys
import json
import time
from datetime import datetime, timezone
from dotenv import load_dotenv

try:
    from pydantic import BaseModel, Field
    from ddgs import DDGS
except ImportError:
    print("Please install requirements: pip install -r requirements.txt")
    sys.exit(1)

from publisher import publish_blog

load_dotenv(".env")

# Load Configuration
CONFIG_FILE = "config.json"
try:
    with open(CONFIG_FILE, "r") as f:
        config = json.load(f)
except Exception as e:
    print(f"Error loading {CONFIG_FILE}: {e}")
    sys.exit(1)

SITE_NAME = config.get("site_name", "My Blog")
SITE_DESC = config.get("site_description", "A great blog.")
TARGET_AUDIENCE = config.get("target_audience", "General audience")
CONTENT_ANGLE = config.get("content_angle", "Informative and engaging")
TREND_QUERIES = config.get("trend_queries", ["latest industry trends 2025"])
COVER_IMAGES = config.get("cover_images", ["https://images.unsplash.com/photo-1611974789855-9c2a0a7236a3?auto=format&fit=crop&q=80&w=1920"])
AUTHOR_NAME = config.get("author_name", "Admin")
AUTHOR_ROLE = config.get("author_role", "Editor")
AUTHOR_INITIALS = config.get("author_initials", "AD")
CATEGORY = config.get("category", "Blog")

# ── LLM client: OpenAI (primary) or Gemini (fallback) ────────────────────────
OPENAI_API_KEY = os.getenv("OPENAI_API_KEY")
GEMINI_API_KEY = os.getenv("GEMINI_API_KEY")

_USE_OPENAI = bool(OPENAI_API_KEY)

if _USE_OPENAI:
    try:
        import openai as _oai
        _oai_client = _oai.OpenAI(api_key=OPENAI_API_KEY)
        LLM_LABEL = "gpt-4o-mini"
        print("[LLM] Using OpenAI GPT-4o-mini")
    except ImportError:
        print("Please install: pip install openai")
        sys.exit(1)
elif GEMINI_API_KEY:
    try:
        from google import genai as _genai
        from google.genai import types as _gtypes
        _gem_client = _genai.Client(api_key=GEMINI_API_KEY)
        LLM_LABEL = "gemini-2.5-flash"
        print("[LLM] Using Gemini 2.5 Flash")
    except ImportError:
        print("Please install: pip install google-genai")
        sys.exit(1)
else:
    print("ERROR: Neither OPENAI_API_KEY nor GEMINI_API_KEY is set in your .env file.")
    sys.exit(1)

total_prompt_tokens = 0
total_candidate_tokens = 0

def _schema_hint(model_class) -> str:
    try:
        lines = [
            "Return a valid JSON object with EXACTLY these fields (no extra keys, no markdown fences):",
            "{",
        ]
        for name, field in model_class.model_fields.items():
            annotation = str(field.annotation)
            desc = field.description or ""
            if "FAQItem" in annotation:
                type_hint = 'array of {"question": string, "answer": string} objects'
            elif "list" in annotation.lower():
                type_hint = "array of strings"
            else:
                type_hint = "string"
            lines.append(f'  "{name}": <{type_hint}>,  // {desc}')
        lines.append("}")
        return "\n".join(lines)
    except Exception:
        return ""

def call_llm(system_prompt: str, user_prompt: str, response_schema=None,
             retries: int = 3, max_tokens: int = 4096) -> str:
    global total_prompt_tokens, total_candidate_tokens

    for attempt in range(1, retries + 1):
        try:
            if _USE_OPENAI:
                sys_content = system_prompt
                if response_schema:
                    sys_content += "\n\n" + _schema_hint(response_schema)
                kwargs = dict(
                    model="gpt-4o-mini",
                    temperature=0.7,
                    max_tokens=max_tokens,
                    messages=[
                        {"role": "system", "content": sys_content},
                        {"role": "user", "content": user_prompt},
                    ],
                    response_format={"type": "json_object"} if response_schema else None,
                )
                if kwargs["response_format"] is None:
                    del kwargs["response_format"]
                resp = _oai_client.chat.completions.create(**kwargs)
                total_prompt_tokens += resp.usage.prompt_tokens
                total_candidate_tokens += resp.usage.completion_tokens
                return resp.choices[0].message.content.strip()
            else:
                from google.genai import types as _gtypes
                cfg = _gtypes.GenerateContentConfig(
                    system_instruction=system_prompt,
                    temperature=0.7,
                    max_output_tokens=max_tokens,
                )
                if response_schema:
                    cfg.response_mime_type = "application/json"
                    cfg.response_schema = response_schema
                response = _gem_client.models.generate_content(
                    model="gemini-2.5-flash",
                    contents=user_prompt,
                    config=cfg,
                )
                if response.usage_metadata:
                    total_prompt_tokens += getattr(response.usage_metadata, "prompt_token_count", 0)
                    total_candidate_tokens += getattr(response.usage_metadata, "candidates_token_count", 0)
                return response.text

        except Exception as e:
            err = str(e)
            transient = ("503", "429", "500", "UNAVAILABLE", "RESOURCE_EXHAUSTED",
                         "INTERNAL", "rate_limit", "RateLimitError", "APIStatusError",
                         "overloaded", "timeout", "Timeout")
            if attempt < retries and any(x in err for x in transient):
                wait = 20 * attempt
                label = "OpenAI" if _USE_OPENAI else "Gemini"
                print(f"  [retry {attempt}/{retries}] {label} busy — waiting {wait}s...")
                time.sleep(wait)
                continue
            print(f"LLM Error: {e}")
            return ""
    return ""

def agent_topic_ideator() -> str:
    print("\n[Agent 0] Scanning live trends for a highly engaging topic...")
    all_snippets = []
    ddgs = DDGS(timeout=12)

    for query in TREND_QUERIES[:5]:
        try:
            results = ddgs.text(query, max_results=3)
            for r in results:
                all_snippets.append(f"- [{r.get('title')}] {r.get('body', '')[:200]}")
        except Exception:
            pass

    trend_context = "\n".join(all_snippets[:80])
    print(f" -> Collected {len(all_snippets)} live signals.")

    topic = call_llm(
        f"You are a viral content strategist and elite SEO editor for '{SITE_NAME}', which is about {SITE_DESC}.\n\n"
        "Your task: Choose ONE blog topic that will:\n"
        "1. Rank well on Google within 30 days.\n"
        "2. Be shared widely on social media by your target audience.\n"
        "3. Answer a burning question that people are actively searching RIGHT NOW.\n"
        "4. Provide genuine educational value — not clickbait.\n\n"
        "Return ONLY the final topic — one punchy, specific string. No quotes. No explanation.",
        f"Live trends and headlines:\n\n{trend_context}\n\nPick the single best viral + high-traffic blog topic for today:",
    ).strip("\"'").strip()

    print(f" -> Selected topic: {topic}")
    return topic

class KeywordData(BaseModel):
    primary_keyword: str = Field(description="The main target keyword")
    secondary_keywords: list[str] = Field(description="5-8 secondary keywords")
    long_tail_keywords: list[str] = Field(description="8-12 long-tail keyword phrases")
    lsi_keywords: list[str] = Field(description="10-15 LSI/semantic keywords")
    people_also_ask: list[str] = Field(description="8-10 specific questions from Google's 'People Also Ask' box")
    search_intent: str = Field(description="Primary search intent")
    target_audience: str = Field(description="Specific audience profile")
    content_angle: str = Field(description="The unique editorial angle")
    estimated_monthly_searches: str = Field(description="Rough monthly search volume")

def agent_keyword_research(topic: str) -> dict:
    print("\n[Agent 1] Conducting deep keyword research and intent analysis...")
    
    result = call_llm(
        f"You are an elite SEO strategist for {SITE_NAME} ({SITE_DESC}).\n"
        f"Target Audience: {TARGET_AUDIENCE}\n\n"
        "Provide comprehensive keyword research optimized for search volume and intent.",
        f"Topic: {topic}\n\nProvide the keyword research data according to the schema.",
        response_schema=KeywordData,
    )
    try:
        data = json.loads(result)
        print(f" -> Primary KW: '{data.get('primary_keyword')}'")
        return data
    except Exception:
        return {
            "primary_keyword": topic,
            "secondary_keywords": [],
            "long_tail_keywords": [],
            "lsi_keywords": [],
            "people_also_ask": [],
            "search_intent": "Informational",
            "target_audience": TARGET_AUDIENCE,
            "content_angle": CONTENT_ANGLE,
            "estimated_monthly_searches": "Medium",
        }

def agent_competitor_analysis(primary_keyword: str, long_tail_keywords: list) -> str:
    print(f"\n[Agent 2] Analyzing top-ranking competitors for '{primary_keyword}'...")
    competitor_data = []
    ddgs = DDGS(timeout=12)

    try:
        results = ddgs.text(primary_keyword, max_results=6)
        competitor_data.append("=== TOP RANKING PAGES ===")
        for i, r in enumerate(results, 1):
            competitor_data.append(f"{i}. {r.get('title')}\n   Preview: {r.get('body', '')[:220]}")
    except Exception as e:
        competitor_data.append(f"Search failed: {e}")

    context = "\n".join(competitor_data)
    return call_llm(
        f"You are a Senior SEO Content Strategist for {SITE_NAME}.\n"
        "Find EXACTLY what competing content is missing so our article becomes the definitive resource.",
        f"Primary Keyword: {primary_keyword}\nCompetitor SERP Data:\n{context}\n\nProvide a precise content gap analysis.",
    )

def agent_outline_generator(topic: str, keywords: dict, competitor_analysis: str) -> str:
    print("\n[Agent 3] Architecting comprehensive SEO-optimized outline...")
    primary_kw = keywords.get("primary_keyword") or topic
    secondary_kws = "\n".join(f"- {kw}" for kw in (keywords.get("secondary_keywords") or []))
    paa_formatted = "\n".join(f"- {q}" for q in (keywords.get("people_also_ask") or []))

    return call_llm(
        f"You are a Master Content Architect for {SITE_NAME}.\n"
        "You create outlines that rank #1 on Google and engage users deeply.",
        f"Topic: {topic}\nPrimary Keyword: {primary_kw}\n"
        f"Secondary Keywords:\n{secondary_kws}\n\n"
        f"FAQ Questions:\n{paa_formatted}\n\n"
        f"Competitor Gaps:\n{competitor_analysis}\n\n"
        "Produce a DETAILED long-form outline targeting 1500+ words with Hook, H2/H3 structure, Key Takeaways, FAQ, and Conclusion.",
    )

def agent_content_writer(outline: str, keywords: dict, topic: str) -> str:
    print("\n[Agent 4] Writing premium long-form content...")
    primary_kw = keywords.get("primary_keyword") or topic
    target_audience = keywords.get("target_audience") or TARGET_AUDIENCE

    return call_llm(
        f"You are a top-tier writer for {SITE_NAME}.\n"
        f"CONTENT STANDARDS:\n- Write for: {target_audience}\n- Angle: {CONTENT_ANGLE}\n"
        "- Format nicely with markdown (H2 for main headings, H3 for sub).\n"
        f"- Target keyword: {primary_kw}\n",
        f"Topic: {topic}\n\nOutline:\n{outline}\n\nWrite the complete, publication-ready article.",
        max_tokens=8192,
    )

class FAQItem(BaseModel):
    question: str
    answer: str

class MetadataSchema(BaseModel):
    title: str = Field(description="SEO title: 52-60 chars")
    meta_description: str = Field(description="148-158 chars compelling meta description")
    excerpt: str = Field(description="2-3 sentence blog card summary")
    slug_suggestion: str = Field(description="Clean URL slug, hyphens only")
    tags: list[str] = Field(description="5-7 specific tags")
    category: str = Field(description="Category name")
    read_time: str = Field(description="Estimated read time (e.g., '5 min')")
    faq: list[FAQItem] = Field(description="5-8 FAQ items.")

def agent_seo_optimizer(content: str, keywords: dict) -> dict:
    print("\n[Agent 5] Optimizing SEO metadata and building FAQ...")
    primary_kw = keywords.get("primary_keyword") or ""

    result = call_llm(
        f"You are an elite SEO Metadata Specialist for {SITE_NAME}.",
        f"Primary Keyword: {primary_kw}\n\nFull Article Content:\n{content[:7000]}\n\n"
        "Generate optimized metadata according to the schema.",
        response_schema=MetadataSchema,
    )
    try:
        data = json.loads(result)
        print(f" -> Title: '{data.get('title')}'")
        return data
    except Exception:
        return {
            "title": SITE_NAME + " Blog Post",
            "meta_description": "An engaging post from " + SITE_NAME,
            "excerpt": "Read our latest post.",
            "slug_suggestion": "new-post",
            "tags": ["Blog"],
            "category": CATEGORY,
            "read_time": "5 min",
            "faq": [],
        }

def run_blog_pipeline(topic: str):
    print("=" * 66)
    print(f"[*] MULTI-AGENT SEO BLOG GENERATOR — {SITE_NAME}")
    print(f"    Topic: '{topic}'")
    print("=" * 66)

    keywords = agent_keyword_research(topic)
    primary_kw = keywords.get("primary_keyword") or topic
    long_tails  = keywords.get("long_tail_keywords") or []
    competitor_angle = agent_competitor_analysis(primary_kw, long_tails)
    outline = agent_outline_generator(topic, keywords, competitor_angle)
    content = agent_content_writer(outline, keywords, topic)
    metadata = agent_seo_optimizer(content, keywords)

    if not content or len(content.strip()) < 500:
        print("\n[!] ABORTED: Content is empty or too short.")
        sys.exit(1)

    word_count = len(content.split())
    print(f"\n[Orchestrator] Content ready — ~{word_count:,} words. Publishing...")

    slug_base = metadata.get("slug_suggestion") or metadata.get("title", topic)
    raw_slug = slug_base.lower().replace(" ", "-").replace("--", "-")
    slug = "".join(c for c in raw_slug if c.isalnum() or c == "-").strip("-")
    slug = f"{slug}-{int(datetime.now(timezone.utc).timestamp())}"
    
    if COVER_IMAGES:
        cover_image = COVER_IMAGES[abs(hash(slug)) % len(COVER_IMAGES)]
    else:
        cover_image = ""

    publish_blog(
        slug=slug,
        title=metadata.get("title", topic),
        content=content,
        excerpt=metadata.get("excerpt", ""),
        author=AUTHOR_NAME,
        author_role=AUTHOR_ROLE,
        author_initials=AUTHOR_INITIALS,
        category=metadata.get("category", CATEGORY),
        tags=metadata.get("tags", []),
        read_time=metadata.get("read_time", "5 min"),
        featured=True,
        cover_image=cover_image,
        meta_description=metadata.get("meta_description", ""),
        faq=metadata.get("faq", []),
    )

    print("\n[*] PIPELINE COMPLETED SUCCESSFULLY!")

if __name__ == "__main__":
    topic = sys.argv[1] if len(sys.argv) > 1 else agent_topic_ideator()
    if not topic:
        print("\n[!] ABORTED: Could not determine a blog topic.")
        sys.exit(1)
    run_blog_pipeline(topic)
