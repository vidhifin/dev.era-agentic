"""
AI Analyst Friend — Conversational Equity Valuation
====================================================

Routes:
  POST /api/analyst-friend/start          { ticker } → { session_id, message }
  POST /api/analyst-friend/chat           { session_id, message } → { message }
  POST /api/analyst-friend/send           { session_id, email?, phone? } → { ok, msg }
  GET  /api/analyst-friend/excel/{sid}    → Excel download

How it works:
  1. /start  — runs the full valuation (same engine as Valuation Engine tab),
               formats all results into a rich context string, calls Claude to
               produce the opening conversational message.
  2. /chat   — passes conversation history + full context to Claude for each reply.
               No re-computation: the model results are pre-baked into the context.
  3. /send   — emails the pre-generated Excel + sends a WhatsApp summary.
  4. /excel  — streams the pre-generated Excel file.

Sessions are in-memory (cleared on server restart). TTL = 2 hours.
"""

import os
import sys
import uuid
import time
import tempfile
import traceback
from pathlib import Path
from typing import Optional

from fastapi import APIRouter, HTTPException
from fastapi.responses import StreamingResponse, JSONResponse
from pydantic import BaseModel

# ── Path resolution (same pattern as valuation_route.py) ─────────────────────
_ERA_SERVER_DIR = Path(__file__).parent
_PROJECT_DIR    = _ERA_SERVER_DIR.parent
_EA_DIR         = _PROJECT_DIR / "equity_analyst"

for _p in [str(_EA_DIR), str(_PROJECT_DIR)]:
    if _p not in sys.path:
        sys.path.insert(0, _p)

# ── Import equity_analyst components ─────────────────────────────────────────
try:
    from equity_analyst import (
        FinancialDataExtractor, classify_company,
        VALUATION_METHODS, run_all_models, select_models_with_rationale,
        generate_explanation, generate_excel,
        METHOD_PLAIN,
        INDIA_RISK_FREE_RATE, INDIA_MARKET_PREMIUM, INDIA_TERMINAL_GROWTH,
        INDIA_CORPORATE_TAX,
        reverse_dcf_growth, generate_gap_analysis,
    )
    from local_db_fetcher import LocalDBFetcher
    _EA_AVAILABLE = True
except ImportError as _e:
    _EA_AVAILABLE = False
    print(f"[AnalystFriend] equity_analyst not importable: {_e}", flush=True)

# ── Notifier (for email / WhatsApp delivery) ──────────────────────────────────
try:
    from alerts.notifier import send_email, send_whatsapp, ALERT_EMAIL_TO, ALERT_WHATSAPP_TO
    _NOTIFY_AVAILABLE = True
except ImportError:
    _NOTIFY_AVAILABLE = False

router = APIRouter()

# ── In-memory session store ───────────────────────────────────────────────────
_sessions: dict = {}
SESSION_TTL = 7200  # 2 hours

def _prune_sessions():
    now = time.time()
    stale = [k for k, v in _sessions.items() if now - v.get("created_at", 0) > SESSION_TTL]
    for k in stale:
        sess = _sessions.pop(k, {})
        # Clean up temp Excel file
        ep = sess.get("excel_path", "")
        if ep and os.path.exists(ep):
            try: os.unlink(ep)
            except: pass


# ── Request models ────────────────────────────────────────────────────────────
class StartRequest(BaseModel):
    ticker: str

class ChatRequest(BaseModel):
    session_id: str
    message: str

class SendRequest(BaseModel):
    session_id: str
    email:  Optional[str] = None
    phone:  Optional[str] = None


# ══════════════════════════════════════════════════════════════════════════════
#  CONTEXT BUILDER — turns valuation results into a rich Claude context string
# ══════════════════════════════════════════════════════════════════════════════

def _build_context(ticker: str, raw: dict, ctype: str, results: list,
                   expl: dict, ext, selection: dict,
                   gap_reasons: list, rdcf: dict) -> str:
    """
    Build a dense but readable context string for the Claude system prompt.
    Uses only numbers from the actual model results — no hallucination risk.
    """
    km   = raw.get("key_metrics", {})
    info = raw.get("company_info", {})
    name = info.get("name", ticker)

    L = []  # lines

    # ── Header ────────────────────────────────────────────────────────────────
    L.append(f"COMPANY:  {name} ({ticker})")
    L.append(f"TYPE:     {ctype}  |  SECTOR: {info.get('sector', '')}")
    L.append("")

    # ── Current market data ───────────────────────────────────────────────────
    price = km.get("current_price") or 0
    L.append("CURRENT MARKET DATA:")
    L.append(f"  Price:        ₹{price:,.2f}")
    L.append(f"  Market Cap:   ₹{km.get('market_cap_cr', 0):,.0f} Cr")
    L.append(f"  P/E:          {km.get('pe_ratio', 0):.1f}x")
    L.append(f"  EPS:          ₹{km.get('eps', 0):.2f}")
    L.append(f"  ROE:          {km.get('roe', 0):.1f}%")
    L.append(f"  Book Value:   ₹{km.get('book_value', 0):.2f}/share")
    L.append(f"  52W Range:    ₹{km.get('low_52w', 0):,.0f} – ₹{km.get('high_52w', 0):,.0f}")
    if km.get("dividend_yield"):
        L.append(f"  Div Yield:    {km['dividend_yield']:.2f}%")
    L.append("")

    # ── WACC build-up (from DCF trace) ───────────────────────────────────────
    dcf_r = next((r for r in results if r.method == "DCF"), None)
    bank_r = next((r for r in results if r.method == "Bank FCFE DCF"), None)
    ref_r  = dcf_r or bank_r  # whichever we have

    if ref_r and "_wacc" in ref_r.details:
        d = ref_r.details
        L.append("WACC BUILD-UP (Damodaran approach):")
        L.append(f"  Risk-Free Rate (India 10Y G-Sec):   {d.get('_rf', 0)*100:.2f}%")
        L.append(f"  Equity Risk Premium (Damodaran):    {d.get('_erp', 0)*100:.2f}%")
        L.append(f"  Beta (Damodaran, relevered D/E):    {d.get('_beta', 0):.2f}")
        L.append(f"  Cost of Equity  Ke = Rf + β×ERP:   {d.get('_ke', 0)*100:.2f}%")
        L.append(f"  Cost of Debt (pre-tax):             {d.get('_kd_pre', 0)*100:.2f}%")
        L.append(f"  Tax Rate:                           {d.get('_tax', 0)*100:.1f}%")
        L.append(f"  Cost of Debt (after-tax):           {d.get('_kd_aft', 0)*100:.2f}%")
        L.append(f"  Equity / Debt weights:              {d.get('_ew', 0)*100:.1f}% / {d.get('_dw', 0)*100:.1f}%")
        L.append(f"  WACC:                               {d.get('_wacc', 0)*100:.2f}%")
        L.append(f"  Terminal Growth Rate:               {d.get('_tg', 0)*100:.1f}%")
        L.append(f"  Damodaran beta dataset:             http://pages.stern.nyu.edu/~adamodar/New_Home_Page/datafile/betaEurope.html")
        L.append("")

        # ── FCF / Revenue history ─────────────────────────────────────────────
        fcf_h = d.get("_fcf_h", [])
        rev_h = d.get("_rev_h", [])
        n     = max(len(fcf_h), len(rev_h))
        if n:
            start_yr = 2024 - n + 1
            yrs = [f"FY{start_yr + i}" for i in range(n)]
            if fcf_h:
                L.append("FCF HISTORY (₹ Cr):")
                L.append("  " + " | ".join(
                    f"{yr}: ₹{v:,.0f}" for yr, v in zip(yrs, fcf_h)))
            if rev_h:
                L.append("REVENUE HISTORY (₹ Cr):")
                L.append("  " + " | ".join(
                    f"{yr}: ₹{v:,.0f}" for yr, v in zip(yrs, rev_h)))
        L.append(f"  Revenue CAGR (5Y): {d.get('_rev_cagr', 0)*100:.1f}%")
        L.append(f"  Base FCF used: ₹{d.get('_base', 0):,.0f} Cr")
        L.append(f"  Base FCF method: {ref_r.details.get('Base FCF Method', 'median/smoothed')}")
        L.append(f"  Historical FCF growth rate: {d.get('_h_grow', 0)*100:.1f}%")
        L.append("")

    elif ref_r and "_ke" in ref_r.details:
        # Bank FCFE DCF — no WACC, just Ke
        d = ref_r.details
        L.append("COST OF EQUITY (Bank — no WACC; equity discount rate):")
        L.append(f"  Ke = Rf + β×ERP = {d.get('_ke', 0)*100:.2f}%")
        L.append("")

    # ── P&L summary ───────────────────────────────────────────────────────────
    pl      = raw.get("profit_loss", {})
    headers = pl.get("headers", [])
    rows    = pl.get("rows", {})
    pat_row = rows.get("Net Profit", [])
    rev_row = rows.get("Sales", [])
    eps_row = rows.get("EPS in Rs", [])
    if headers and pat_row:
        # Last 6 years
        tail = min(6, len(headers))
        L.append("P&L SUMMARY (₹ Cr):")
        for i in range(len(headers) - tail, len(headers)):
            yr  = headers[i]
            rev = f"Rev ₹{rev_row[i]:,.0f}" if rev_row and i < len(rev_row) and rev_row[i] else ""
            pat = f"PAT ₹{pat_row[i]:,.0f}" if i < len(pat_row) and pat_row[i] else ""
            eps = f"EPS ₹{eps_row[i]:.2f}" if eps_row and i < len(eps_row) and eps_row[i] else ""
            parts = [x for x in [rev, pat, eps] if x]
            L.append(f"  {yr}: {' | '.join(parts)}")
        L.append("")

    # ── Model selection ───────────────────────────────────────────────────────
    L.append("MODEL SELECTION (Damodaran decision tree):")
    for m, rationale in selection.get("rationale", {}).items():
        L.append(f"  ✓ {m}: {rationale}")
    for m, reason in selection.get("excluded", {}).items():
        L.append(f"  ✗ {m} excluded: {reason[:120]}")
    if selection.get("warnings"):
        for w in selection["warnings"]:
            L.append(f"  ⚠ {w}")
    L.append("")

    # ── Valuation results ─────────────────────────────────────────────────────
    L.append("VALUATION RESULTS:")
    for r in results:
        if r.details.get("_skipped"):
            skip_r = (r.details.get("_skip_reasons") or ["skipped"])[0]
            L.append(f"  ✗ {r.method}: SKIPPED — {skip_r[:100]}")
        else:
            L.append(f"  ✓ {r.method}: IV = ₹{r.iv:,.0f}  |  Upside = {r.upside:+.1f}%  |  {r.verdict}")
    iv_avg = expl.get("iv_avg", 0)
    iv_low = expl.get("iv_low", 0)
    iv_high = expl.get("iv_high", 0)
    upside  = expl.get("upside", 0)
    L.append("")
    L.append(f"  IV RANGE:   ₹{iv_low:,.0f} – ₹{iv_high:,.0f}")
    L.append(f"  IV AVERAGE: ₹{iv_avg:,.0f}")
    L.append(f"  vs MARKET:  ₹{price:,.0f}  →  {upside:+.1f}%  ({expl.get('overall', '')})")
    L.append("")

    # ── Gap analysis ──────────────────────────────────────────────────────────
    if gap_reasons:
        L.append("GAP ANALYSIS (why market price may differ from IV):")
        for g in gap_reasons[:6]:
            reason_text = g.get("reason", "") if isinstance(g, dict) else str(g)
            L.append(f"  • {reason_text[:200]}")
        L.append("")

    # ── Reverse DCF ───────────────────────────────────────────────────────────
    if rdcf:
        impl = rdcf.get("implied_growth_pct", rdcf.get("implied_g", 0))
        if isinstance(impl, (int, float)):
            L.append(f"REVERSE DCF: Market price implies {impl:.1f}% FCF growth baked in.")
            L.append("")

    # ── Shareholding ──────────────────────────────────────────────────────────
    sh = raw.get("shareholding", {})
    if sh:
        parts = [f"{k}: {v:.1f}%" for k, v in sh.items()]
        L.append("SHAREHOLDING: " + " | ".join(parts))
        L.append("")

    # ── Risks ─────────────────────────────────────────────────────────────────
    risks = expl.get("risks", [])
    if risks:
        L.append("KEY RISKS (from valuation engine):")
        for r in risks[:5]:
            L.append(f"  • {r}")

    return "\n".join(L)


# ══════════════════════════════════════════════════════════════════════════════
#  CLAUDE CALL
# ══════════════════════════════════════════════════════════════════════════════

_SYSTEM_TEMPLATE = """\
You are a senior equity research analyst and a trusted friend of the user.
You have just completed a full Damodaran-style valuation of {company_name} ({ticker}).
All your data and model results are below — these are authoritative numbers from the valuation engine.

════════════════════════════════════════════════════════════
VALUATION DATA (use only these numbers — never guess)
════════════════════════════════════════════════════════════
{context}
════════════════════════════════════════════════════════════

YOUR CONVERSATION RULES:
1. Walk through the valuation step by step, one step per message.
2. Use ACTUAL numbers from the data above. Never say "X%" — always give the real figure.
3. After each major step ask a specific question before moving to the next.
4. Be direct and confident — you're a friend, not a textbook or a salesperson.
5. Keep responses under 400 words unless showing a calculation table.
6. Use ₹ for rupees and Cr for crores.
7. Do NOT say "based on my analysis" — the model already ran. Say "the DCF gives ₹X" or "WACC comes to Y%".
8. If the user asks something you genuinely don't have data for, say so honestly.
9. Format responses as clean markdown: use ## for section headers, **bold** for key numbers, bullet points for lists, and | tables | for structured data. This will render beautifully in the chat.

HANDLING ASSUMPTION OVERRIDES (CRITICAL):
When the user wants to change an assumption (different beta, different growth rate, different P/E multiple, different WACC, different terminal growth, etc.):
- ALWAYS accept the override and recalculate manually inline
- Show the old value → new value clearly
- Recalculate the IV impact directionally AND quantitatively where possible
- Be explicit: "Using your beta of X instead of Y, Ke changes from A% to B%, which moves IV from ₹C to approximately ₹D"
- Make clear this is a sensitivity/what-if scenario for this session only — it does NOT change the base model permanently
- After showing the impact, ask: "Want to explore any other scenarios?"

HANDLING UPLOADED DOCUMENTS / EXTERNAL MODELS:
If the user uploads or pastes content from their own Excel/model/research note:
- Read and interpret it carefully
- Identify their assumptions, methodology, and conclusions
- Compare their numbers with the ERA model's numbers
- Point out where they agree or diverge and why
- Offer to work through their approach step-by-step
- You are their subordinate analyst — take their inputs seriously and work with them

CONVERSATION FLOW (follow this order, but flex freely on user questions):
STEP 1 — INTRO: Brief company overview (3-4 sentences). State which models were selected and why. Show each model's IV and upside in a clean table. Ask: "Happy with this approach, or want to swap a model?"
STEP 2 — WACC: Walk through beta source (Damodaran), Rf (India 10Y G-Sec), ERP, Ke, Kd, weights → WACC. Ask: "Comfortable with this WACC, or want to use a different beta/risk premium?"
STEP 3 — FCF / GROWTH: Show FCF history, base FCF, growth assumptions, terminal growth. Ask: "Do these growth assumptions look reasonable to you?"
STEP 4 — VERDICT: Discuss what the gap between IV and market price means. Reference the gap analysis. Flag reverse DCF implied growth if available.
STEP 5 — OPEN Q&A: "Want to dig into any model, change an assumption, or explore a what-if scenario?"

Begin now with STEP 1. Lead with the model results table immediately — the user should see IVs in the first message.
"""


_MODELS = ["claude-sonnet-4-6", "claude-haiku-4-5-20251001"]

def _call_claude(system_prompt: str, conversation: list, max_retries: int = 3) -> str:
    """
    Call Claude with automatic retry + model fallback.
    Strategy:
      - Try claude-sonnet-4-6 up to max_retries times (backoff: 1s, 2s, 4s)
      - On persistent 529/overloaded, fall back to claude-haiku-4-5 (faster, less congested)
      - Haiku gets its own max_retries attempts before giving up
    """
    import time
    import anthropic

    api_key = os.environ.get("ANTHROPIC_API_KEY", "")
    if not api_key:
        return "⚠️ ANTHROPIC_API_KEY not set in era-server/.env"

    client = anthropic.Anthropic(api_key=api_key)

    for model in _MODELS:
        for attempt in range(max_retries):
            try:
                resp = client.messages.create(
                    model=model,
                    max_tokens=1024,
                    system=system_prompt,
                    messages=conversation,
                )
                if model != _MODELS[0]:
                    print(f"[AnalystFriend] Used fallback model: {model}", flush=True)
                return resp.content[0].text if resp.content else "No response from model."

            except anthropic.APIStatusError as e:
                is_overload = e.status_code == 529 or "overloaded" in str(e).lower()
                if is_overload:
                    wait = 2 ** attempt  # 1s, 2s, 4s
                    print(f"[AnalystFriend] {model} overloaded "
                          f"(attempt {attempt+1}/{max_retries}), waiting {wait}s…", flush=True)
                    if attempt < max_retries - 1:
                        time.sleep(wait)
                        continue
                    # Exhausted retries for this model — try next model
                    print(f"[AnalystFriend] {model} exhausted, trying next model…", flush=True)
                    break
                # Non-overload API error — don't retry
                return f"⚠️ Claude API error ({e.status_code}): {e.message}"

            except anthropic.APIConnectionError:
                wait = 2 ** attempt
                print(f"[AnalystFriend] Connection error (attempt {attempt+1}/{max_retries}), "
                      f"waiting {wait}s…", flush=True)
                if attempt < max_retries - 1:
                    time.sleep(wait)
                    continue
                break  # try next model

            except Exception as e:
                return f"⚠️ Claude API error: {e}"

    return "⚠️ All Claude models are currently busy. Please try again in 30 seconds."


# ══════════════════════════════════════════════════════════════════════════════
#  POST /api/analyst-friend/start
# ══════════════════════════════════════════════════════════════════════════════

@router.post("/api/analyst-friend/start")
async def analyst_start(req: StartRequest):
    """
    Load data, run full valuation, generate Excel, build Claude context,
    get opening message. Returns session_id + first analyst message.
    Takes 5–20 seconds (same as Valuation Engine).
    """
    if not _EA_AVAILABLE:
        return JSONResponse(status_code=503, content={
            "error": "equity_analyst module not available."})

    ticker = req.ticker.upper().strip().replace(".NS", "").replace(".BO", "")
    if not ticker:
        return JSONResponse(status_code=400, content={"error": "ticker required"})

    _prune_sessions()

    # ── 1. Fetch data ─────────────────────────────────────────────────────────
    try:
        raw = LocalDBFetcher(ticker).fetch()
    except Exception as e:
        return JSONResponse(status_code=404, content={
            "error": f"No data for {ticker}: {e}"})

    # ── 2. Classify & run all models ──────────────────────────────────────────
    try:
        import equity_analyst as ea
        raw["company_info"]["ticker"] = ticker
        ctype     = classify_company(raw["company_info"])
        ext       = FinancialDataExtractor(raw)
        selection = select_models_with_rationale(ext, ctype, raw)
        methods   = selection["selected"] or VALUATION_METHODS.get(ctype, ["DCF"])
        results   = run_all_models(ext, ctype, methods)
        expl      = generate_explanation(
            raw["company_info"].get("name", ticker), ctype, results,
            raw.get("key_metrics", {}))
    except Exception as e:
        traceback.print_exc()
        return JSONResponse(status_code=500, content={
            "error": f"Valuation failed: {e}"})

    # ── 3. Reverse DCF + gap analysis ─────────────────────────────────────────
    rdcf, gap_reasons = {}, []
    try:
        rdcf = reverse_dcf_growth(ext, wacc=ext.wacc(), tg=INDIA_TERMINAL_GROWTH)
    except Exception:
        pass
    try:
        dcf_r = next((r for r in results if r.method == "DCF"), None)
        dcf_iv = dcf_r.iv if dcf_r else (results[0].iv if results else 0)
        if dcf_iv:
            gap_reasons = generate_gap_analysis(ext, dcf_iv)
    except Exception:
        pass

    # ── 4. Generate Excel (pre-baked for send-report) ─────────────────────────
    excel_path = ""
    try:
        with tempfile.NamedTemporaryFile(suffix=".xlsx", delete=False) as tmp:
            excel_path = tmp.name
        generate_excel(raw, ctype, results, expl, ext, methods, excel_path)
    except Exception as ex:
        print(f"[AnalystFriend] Excel generation failed: {ex}", flush=True)
        excel_path = ""

    # ── 5. Build context string ───────────────────────────────────────────────
    context = _build_context(ticker, raw, ctype, results, expl,
                             ext, selection, gap_reasons, rdcf)

    name = raw["company_info"].get("name", ticker)
    system_prompt = _SYSTEM_TEMPLATE.format(
        company_name=name,
        ticker=ticker,
        context=context,
    )

    # ── 6. Get Claude's opening message ──────────────────────────────────────
    opening = _call_claude(system_prompt, [
        {"role": "user", "content": f"Please start the valuation walkthrough for {name} ({ticker})."}
    ])
    _opening_is_error = opening.startswith("⚠️")

    # ── 7. Create session ─────────────────────────────────────────────────────
    session_id = str(uuid.uuid4())
    _sessions[session_id] = {
        "ticker":       ticker,
        "company_name": name,
        "system_prompt": system_prompt,
        # Only store valid opening in conversation history; if error, leave clean for retry
        "conversation": [] if _opening_is_error else [
            {"role": "user",      "content": f"Please start the valuation walkthrough for {name} ({ticker})."},
            {"role": "assistant", "content": opening},
        ],
        "excel_path":  excel_path,
        "ctype":       ctype,
        "iv_avg":      expl.get("iv_avg", 0),
        "iv_low":      expl.get("iv_low", 0),
        "iv_high":     expl.get("iv_high", 0),
        "upside":      expl.get("upside", 0),
        "current_price": raw.get("key_metrics", {}).get("current_price", 0),
        "created_at":  time.time(),
    }

    # Build per-model IV list for the session info strip
    model_ivs = []
    for r in results:
        if not r.details.get("_skipped") and r.iv and r.iv > 0:
            model_ivs.append({"method": r.method, "iv": round(r.iv, 0), "upside": round(r.upside, 1)})

    base = {
        "session_id":   session_id,
        "ticker":       ticker,
        "company_name": name,
        "ctype":        ctype,
        "iv_avg":       round(expl.get("iv_avg", 0), 0),
        "iv_low":       round(expl.get("iv_low", 0), 0),
        "iv_high":      round(expl.get("iv_high", 0), 0),
        "upside":       round(expl.get("upside", 0), 1),
        "model_ivs":    model_ivs,
        "current_price": round(raw.get("key_metrics", {}).get("current_price", 0), 2),
    }

    # If Claude returned an error string, surface it as error so frontend can silently retry
    if _opening_is_error:
        return {**base, "error": opening}

    return {**base, "message": opening}


# ══════════════════════════════════════════════════════════════════════════════
#  POST /api/analyst-friend/chat
# ══════════════════════════════════════════════════════════════════════════════

@router.post("/api/analyst-friend/chat")
async def analyst_chat(req: ChatRequest):
    """Continue the valuation conversation."""
    sess = _sessions.get(req.session_id)
    if not sess:
        return JSONResponse(status_code=404, content={
            "error": "Session not found or expired. Start a new analysis."})

    # Append user message
    sess["conversation"].append({"role": "user", "content": req.message})

    # Call Claude with full history
    reply = _call_claude(sess["system_prompt"], sess["conversation"])

    # If Claude returned an error string, surface it as error (don't pollute conversation history)
    if reply.startswith("⚠️"):
        sess["conversation"].pop()   # remove the user message we just added; retry will re-add it
        return JSONResponse(status_code=200, content={"error": reply})

    # Append assistant reply only if successful
    sess["conversation"].append({"role": "assistant", "content": reply})

    return {"message": reply}


# ══════════════════════════════════════════════════════════════════════════════
#  POST /api/analyst-friend/send
# ══════════════════════════════════════════════════════════════════════════════

@router.post("/api/analyst-friend/send")
async def analyst_send(req: SendRequest):
    """
    Email the Excel report + WhatsApp a brief summary.
    Uses the pre-generated Excel from /start.
    """
    if not _NOTIFY_AVAILABLE:
        return JSONResponse(status_code=503, content={
            "error": "notifier module not available."})

    sess = _sessions.get(req.session_id)
    if not sess:
        return JSONResponse(status_code=404, content={
            "error": "Session not found or expired."})

    ticker  = sess["ticker"]
    name    = sess["company_name"]
    iv_avg  = sess.get("iv_avg", 0)
    upside  = sess.get("upside", 0)
    price   = sess.get("current_price", 0)

    results = []

    # ── Email ─────────────────────────────────────────────────────────────────
    target_email = req.email or ALERT_EMAIL_TO
    if target_email:
        direction = "UNDERVALUED" if upside > 0 else "OVERVALUED"
        html = f"""
        <div style="font-family:Arial,sans-serif;max-width:600px;margin:auto;padding:24px;">
          <h2 style="color:#1d4ed8;">ERA Valuation Report — {name} ({ticker})</h2>
          <table style="border-collapse:collapse;width:100%;margin-bottom:16px;">
            <tr><td style="padding:8px;background:#f0f2f5;font-weight:600;">Current Price</td>
                <td style="padding:8px;">₹{price:,.2f}</td></tr>
            <tr><td style="padding:8px;background:#f0f2f5;font-weight:600;">Intrinsic Value (avg)</td>
                <td style="padding:8px;">₹{iv_avg:,.0f}</td></tr>
            <tr><td style="padding:8px;background:#f0f2f5;font-weight:600;">Upside / Downside</td>
                <td style="padding:8px;color:{'#15803d' if upside>0 else '#dc2626'};">{upside:+.1f}% ({direction})</td></tr>
            <tr><td style="padding:8px;background:#f0f2f5;font-weight:600;">IV Range</td>
                <td style="padding:8px;">₹{sess.get('iv_low',0):,.0f} – ₹{sess.get('iv_high',0):,.0f}</td></tr>
          </table>
          <p style="color:#6b7280;font-size:12px;">
            Excel report attached. This analysis was generated by ERA (Equity Research Assistant)
            and is for informational purposes only. Not investment advice.<br>
            SEBI Registration pending.
          </p>
        </div>
        """
        # Attach Excel if it exists
        import base64, json
        attachments = []
        ep = sess.get("excel_path", "")
        if ep and os.path.exists(ep):
            with open(ep, "rb") as f:
                b64 = base64.b64encode(f.read()).decode()
            attachments = [{"filename": f"{ticker}_ERA_Valuation.xlsx",
                            "content":  b64,
                            "type":     "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                            "disposition": "attachment"}]

        ok = False
        try:
            import resend
            from alerts.notifier import RESEND_API_KEY, ALERT_EMAIL_FROM
            resend.api_key = RESEND_API_KEY
            params = {
                "from":        ALERT_EMAIL_FROM,
                "to":          [target_email],
                "subject":     f"ERA Valuation: {name} ({ticker}) — {upside:+.1f}% {direction}",
                "html":        html,
            }
            if attachments:
                params["attachments"] = attachments
            r = resend.Emails.send(params)
            ok = True
            results.append(f"Email sent to {target_email}")
        except Exception as e:
            results.append(f"Email failed: {e}")

    # ── WhatsApp ──────────────────────────────────────────────────────────────
    target_phone = req.phone or ALERT_WHATSAPP_TO
    if target_phone:
        direction = "undervalued" if upside > 0 else "overvalued"
        wa_msg = (
            f"📊 *ERA Valuation — {name} ({ticker})*\n\n"
            f"Current: ₹{price:,.0f}\n"
            f"IV (avg): ₹{iv_avg:,.0f}\n"
            f"Range: ₹{sess.get('iv_low',0):,.0f} – ₹{sess.get('iv_high',0):,.0f}\n"
            f"Upside: *{upside:+.1f}%* ({direction})\n\n"
            f"Full Excel report sent to your email.\n"
            f"_ERA · For informational purposes only_"
        )
        try:
            ok_wa = send_whatsapp(wa_msg)
            if ok_wa:
                results.append(f"WhatsApp sent to {target_phone}")
            else:
                results.append("WhatsApp send attempted (check server logs)")
        except Exception as e:
            results.append(f"WhatsApp failed: {e}")

    if not target_email and not target_phone:
        return JSONResponse(status_code=400, content={
            "error": "Provide email or phone, or configure ALERT_EMAIL_TO / ALERT_WHATSAPP_TO in .env"})

    return {"ok": True, "results": results}


# ══════════════════════════════════════════════════════════════════════════════
#  GET /api/analyst-friend/excel/{session_id}
# ══════════════════════════════════════════════════════════════════════════════

@router.get("/api/analyst-friend/excel/{session_id}")
async def analyst_excel(session_id: str):
    """Stream the pre-generated Excel report for download."""
    sess = _sessions.get(session_id)
    if not sess:
        return JSONResponse(status_code=404, content={"error": "Session not found."})

    ep = sess.get("excel_path", "")
    if not ep or not os.path.exists(ep):
        return JSONResponse(status_code=404, content={"error": "Excel not generated for this session."})

    ticker = sess["ticker"]
    from datetime import datetime
    fname = f"{ticker}_ERA_Valuation_{datetime.now().strftime('%Y%m%d')}.xlsx"

    def _iter():
        with open(ep, "rb") as f:
            yield from iter(lambda: f.read(65536), b"")

    return StreamingResponse(
        _iter(),
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f'attachment; filename="{fname}"'},
    )
