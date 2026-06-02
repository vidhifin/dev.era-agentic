#!/usr/bin/env python3
"""
model_weight_resolver.py — sector-aware weighted blend of valuation-model IVs.

Replaces the equal-weight simple-mean + majority-vote in generate_explanation
(code-review H1). It:
  1. takes the model results ERA already produced (List[ValuationResult]),
  2. keeps only models that produced a VALID iv (iv>0, not Insufficient Data, not _skipped),
  3. weights them by the sector matrix (keys = exact dispatch model names),
  4. applies three runtime rules — DDM-if-payer, SOTP company-level overlay, drop-&-renormalise,
  5. returns a robust central value (weighted median) + an honest range.

NO DB access. Pure functions of (results, nse_sector, ctype, payout_pct).
nse_sector strings match companies.sector / sector_benchmarks exactly.
Model-name keys match the run_all_models dispatch table exactly:
  'DCF' · 'EV/EBITDA' · 'EV/EBIT' · 'P/E Multiple' · 'P/B + Excess Return'
  · 'DDM' · 'Bank FCFE DCF' · 'NAV' · 'SOTP'
(Residual income lives inside 'P/B + Excess Return'; Realty's book leg uses the
existing 'NAV' model; a generic P/B multiple and 'P/EV' for insurance are not yet
built — their intended weight simply redistributes to the models that DO run.)
"""
from __future__ import annotations
from typing import List, Dict, Optional

# ── tunables ────────────────────────────────────────────────────────────────
DDM_PAYOUT_MIN = 15.0      # %  — DDM kept only if trailing payout ≥ this AND known
SOTP_W_HOLDCO  = 0.55      # weight when the company is a pure holding company (Diversified)
SOTP_W_OPCO    = 0.30      # weight when an operating co (e.g. ICICI) also has material subs
FAIR_BAND      = 0.12      # ±12% band around central → "fairly priced"
BAND_WEIGHT_MIN = 0.15     # models below this normalised weight stay out of the displayed IV band

# ── sector × model weight matrix (rows sum to 1.0; only models that EXIST) ───
SECTOR_MODEL_WEIGHTS: Dict[str, Dict[str, float]] = {
    # Financials — equity-side only (P/B+Excess = residual income; FCFE = bank equity DCF)
    "Banks":                              {"P/B + Excess Return":0.55, "Bank FCFE DCF":0.25, "P/E Multiple":0.10, "DDM":0.10},
    "Finance":                            {"P/B + Excess Return":0.55, "Bank FCFE DCF":0.25, "P/E Multiple":0.10, "DDM":0.10},
    "Insurance":                          {"P/B + Excess Return":0.45, "Bank FCFE DCF":0.25, "DDM":0.15, "P/E Multiple":0.15},  # TODO: P/EV
    # Stable / asset-light compounders
    "Information Technology":             {"DCF":0.40, "P/E Multiple":0.25, "EV/EBITDA":0.20, "DDM":0.15},
    "Fast Moving Consumer Goods":         {"DCF":0.35, "P/E Multiple":0.30, "EV/EBITDA":0.20, "DDM":0.15},
    "Healthcare":                         {"DCF":0.35, "EV/EBITDA":0.30, "P/E Multiple":0.25, "DDM":0.10},
    "Consumer Durables":                  {"DCF":0.30, "P/E Multiple":0.30, "EV/EBITDA":0.25, "DDM":0.15},
    "Consumer Services":                  {"DCF":0.40, "EV/EBITDA":0.30, "P/E Multiple":0.30},
    "Services":                           {"DCF":0.40, "EV/EBITDA":0.30, "P/E Multiple":0.30},
    # Order-book / engineering / specialty
    "Capital Goods":                      {"DCF":0.30, "P/E Multiple":0.30, "EV/EBITDA":0.25, "EV/EBIT":0.15},
    "Construction":                       {"DCF":0.30, "P/E Multiple":0.30, "EV/EBITDA":0.25, "EV/EBIT":0.15},
    "Chemicals":                          {"DCF":0.30, "EV/EBITDA":0.30, "P/E Multiple":0.25, "EV/EBIT":0.15},
    "Media, Entertainment & Publication": {"DCF":0.30, "EV/EBITDA":0.30, "P/E Multiple":0.25, "EV/EBIT":0.15},
    # Cyclicals — EV/EBITDA-led, trailing P/E down-weighted/excluded
    "Automobile and Auto Components":     {"EV/EBITDA":0.35, "DCF":0.25, "EV/EBIT":0.20, "P/E Multiple":0.20},
    "Metals & Mining":                    {"EV/EBITDA":0.45, "EV/EBIT":0.30, "DCF":0.25},
    "Construction Materials":             {"EV/EBITDA":0.45, "EV/EBIT":0.25, "DCF":0.20, "P/E Multiple":0.10},
    "Oil, Gas & Consumable Fuels":        {"EV/EBITDA":0.40, "DCF":0.25, "EV/EBIT":0.20, "DDM":0.15},
    "Forest Materials":                   {"EV/EBITDA":0.45, "EV/EBIT":0.25, "DCF":0.30},
    "Textiles":                           {"EV/EBITDA":0.45, "EV/EBIT":0.25, "DCF":0.30},
    # Regulated / leverage-structural
    "Power":                              {"EV/EBITDA":0.35, "DCF":0.25, "DDM":0.20, "EV/EBIT":0.20},
    "Utilities":                          {"EV/EBITDA":0.35, "DCF":0.25, "DDM":0.20, "EV/EBIT":0.20},
    "Telecommunication":                  {"EV/EBITDA":0.55, "DCF":0.25, "EV/EBIT":0.20},
    # Asset value / holdco
    "Realty":                             {"NAV":0.50, "DCF":0.30, "EV/EBITDA":0.20},
    "Diversified":                        {"DCF":0.40, "EV/EBITDA":0.30, "P/E Multiple":0.30},  # + SOTP overlay
}

# Coarse fallback keyed on ctype when companies.sector is unknown/unmapped.
CTYPE_FALLBACK_WEIGHTS: Dict[str, Dict[str, float]] = {
    "Banks":        SECTOR_MODEL_WEIGHTS["Banks"],
    "Insurance":    SECTOR_MODEL_WEIGHTS["Insurance"],
    "AssetMgmt":    {"P/B + Excess Return":0.45, "DCF":0.25, "P/E Multiple":0.20, "DDM":0.10},
    "Commodities":  {"EV/EBITDA":0.45, "EV/EBIT":0.30, "DCF":0.25},
    "Infrastructure": {"DCF":0.30, "P/E Multiple":0.30, "EV/EBITDA":0.25, "EV/EBIT":0.15},
    "Real Estate":  SECTOR_MODEL_WEIGHTS["Realty"],
    "SaaS":         {"DCF":0.45, "EV/EBITDA":0.30, "P/E Multiple":0.25},
    "Holding Companies": SECTOR_MODEL_WEIGHTS["Diversified"],
    "Manufacturing": {"DCF":0.40, "EV/EBITDA":0.30, "P/E Multiple":0.30},
}
_DEFAULT_WEIGHTS = {"DCF":0.40, "EV/EBITDA":0.30, "P/E Multiple":0.30}


def weighted_median(pairs: List[tuple]) -> float:
    """pairs = [(value, weight), …]; weights need not be pre-normalised.
    Returns the value at which cumulative weight first reaches half the total;
    if it lands exactly on the midpoint, averages the two straddling values."""
    pairs = [(float(v), float(w)) for v, w in pairs if w > 0]
    if not pairs:
        return 0.0
    pairs.sort(key=lambda p: p[0])
    total = sum(w for _, w in pairs)
    half, cum = total / 2.0, 0.0
    for i, (v, w) in enumerate(pairs):
        cum += w
        if abs(cum - half) < 1e-9 and i + 1 < len(pairs):
            return (v + pairs[i + 1][0]) / 2.0
        if cum >= half:
            return v
    return pairs[-1][0]


def _base_weights(nse_sector: Optional[str], ctype: Optional[str]) -> Dict[str, float]:
    if nse_sector and nse_sector in SECTOR_MODEL_WEIGHTS:
        return dict(SECTOR_MODEL_WEIGHTS[nse_sector])
    if ctype and ctype in CTYPE_FALLBACK_WEIGHTS:
        return dict(CTYPE_FALLBACK_WEIGHTS[ctype])
    return dict(_DEFAULT_WEIGHTS)


def _valid_ivs(results: List) -> Dict[str, float]:
    """method -> iv for every result that produced a usable intrinsic value."""
    out: Dict[str, float] = {}
    for r in results:
        iv = getattr(r, "iv", 0) or 0
        verdict = getattr(r, "verdict", "") or ""
        details = getattr(r, "details", None) or {}
        if iv > 0 and verdict != "Insufficient Data" and not details.get("_skipped"):
            out[getattr(r, "method", "")] = float(iv)
    return out


def resolve_blend(results: List,
                  nse_sector: Optional[str] = None,
                  ctype: Optional[str] = None,
                  payout_pct: Optional[float] = None,
                  sotp_weight: Optional[float] = None) -> Dict:
    """Return {central, low, high, weights, models_used, models_dropped}.
    central = sector-weighted median over the models that both apply AND produced a valid IV."""
    ivs = _valid_ivs(results)                      # only models that produced a value
    if not ivs:
        return {"central": 0.0, "low": 0.0, "high": 0.0, "band_low": 0.0, "band_high": 0.0,
                "weights": {}, "models_used": [], "models_dropped": [], "dropped_detail": {}}

    base = _base_weights(nse_sector, ctype)

    # Rule 1 — DDM-if-payer: drop DDM only when payout is KNOWN and below the floor
    ddm_dropped_payout = False
    if payout_pct is not None and payout_pct < DDM_PAYOUT_MIN and "DDM" in base:
        base.pop("DDM", None)
        ddm_dropped_payout = True

    # Rule 2 — SOTP company-level overlay: if a valid SOTP IV exists, inject it on top
    # and shrink the operating models to (1 - w_sotp). (SOTP is never in the static matrix.)
    if "SOTP" in ivs:
        w_sotp = sotp_weight if sotp_weight is not None else (
            SOTP_W_HOLDCO if nse_sector == "Diversified" else SOTP_W_OPCO)
        w_sotp = max(0.0, min(0.9, w_sotp))
        base = {m: w * (1.0 - w_sotp) for m, w in base.items()}
        base["SOTP"] = w_sotp

    # Rule 3 — drop-&-renormalise: keep only weights for models that produced a valid IV
    live = {m: w for m, w in base.items() if m in ivs and w > 0}
    if not live:                                   # matrix and reality disagree → equal-weight survivors
        live = {m: 1.0 for m in ivs}
    tot = sum(live.values())
    live = {m: w / tot for m, w in live.items()}

    pairs = [(ivs[m], live[m]) for m in live]
    central = weighted_median(pairs)
    used_ivs = [ivs[m] for m in live]

    # Displayed band: ignore negligible-weight models so a ~10% method doesn't
    # set the headline floor/ceiling (e.g. a bank's small DDM leg). Fall back to
    # all used models if the threshold would leave fewer than two.
    band = {m: w for m, w in live.items() if w >= BAND_WEIGHT_MIN}
    if len(band) < 2:
        band = dict(live)
    band_ivs = [ivs[m] for m in band]

    dropped = sorted(m for m in ivs if m not in live)
    dropped_detail = {
        m: ("ddm_payout" if (m == "DDM" and ddm_dropped_payout) else "sector")
        for m in dropped
    }
    return {
        "central": round(central, 2),
        "low":  round(min(used_ivs), 2),
        "high": round(max(used_ivs), 2),
        "band_low":  round(min(band_ivs), 2),
        "band_high": round(max(band_ivs), 2),
        "weights": {m: round(w, 3) for m, w in live.items()},
        "models_used": sorted(live, key=lambda m: -live[m]),
        "models_dropped": dropped,
        "dropped_detail": dropped_detail,
    }


def verdict_from(central: float, price: float, band: float = FAIR_BAND) -> str:
    if not price or central <= 0:
        return "Insufficient Data"
    if central > price * (1 + band):
        return "UNDERVALUED"
    if central < price * (1 - band):
        return "OVERVALUED"
    return "FAIRLY PRICED"


# ══════════════════════════════════════════════════════════════════════════════
#  SELF-TEST  —  run:  python3 model_weight_resolver.py
#  Expected values are hand-derived; every case must print PASS.
# ══════════════════════════════════════════════════════════════════════════════
if __name__ == "__main__":
    class R:  # minimal stand-in for ValuationResult (method, iv, verdict, details)
        def __init__(self, method, iv, verdict="OK", details=None):
            self.method, self.iv, self.verdict = method, iv, verdict
            self.upside = 0.0
            self.details = details or {}

    def approx(a, b, t=0.5): return abs(a - b) <= t
    fails = 0
    def check(name, cond):
        global fails
        print(f"  {'PASS' if cond else 'FAIL'}  {name}")
        if not cond: fails += 1

    # T0 — weighted_median primitives
    check("wmed single", weighted_median([(500, 0.9)]) == 500)
    check("wmed 50/50 averages", weighted_median([(100, 0.5), (200, 0.5)]) == 150)
    check("wmed dominant>50%", weighted_median([(300,.1),(460,.25),(500,.55),(520,.10)]) == 500)

    # T1 — Bank, dividend payer: P/B+Excess .55 dominates → central 500; DDM 300 only widens range
    bank = [R("P/B + Excess Return",500), R("Bank FCFE DCF",460), R("P/E Multiple",520), R("DDM",300)]
    b1 = resolve_blend(bank, nse_sector="Banks", payout_pct=25)
    check("T1 bank central=500", b1["central"] == 500)
    check("T1 bank low=300/high=520", b1["low"] == 300 and b1["high"] == 520)
    check("T1 DDM kept (payer)", "DDM" in b1["weights"])
    check("T1 band 460-500 (small P/E & DDM trimmed from band)", b1["band_low"] == 460 and b1["band_high"] == 500)

    # T2 — Bank, NON-payer: DDM dropped & weight redistributed → central still 500, range excl. DDM
    b2 = resolve_blend(bank, nse_sector="Banks", payout_pct=5)
    check("T2 DDM dropped (non-payer)", "DDM" not in b2["weights"])
    check("T2 central=500", b2["central"] == 500)
    check("T2 low=460 (DDM 300 not in range)", b2["low"] == 460)
    check("T2 weights renormalise to 1", approx(sum(b2["weights"].values()), 1.0, 1e-6))
    check("T2 DDM drop reason = payout", b2["dropped_detail"].get("DDM") == "ddm_payout")
    check("T2 band high=500 (P/E 520 trimmed)", b2["band_high"] == 500)

    # T3 — Metals: P/E is a 600 outlier but EXCLUDED by the sector (weight 0) → ignored
    metals = [R("EV/EBITDA",200), R("EV/EBIT",180), R("DCF",150), R("P/E Multiple",600)]
    b3 = resolve_blend(metals, nse_sector="Metals & Mining")
    check("T3 P/E excluded", "P/E Multiple" not in b3["weights"])
    check("T3 central=180 (outlier ignored)", b3["central"] == 180)
    check("T3 high=200 (not 600)", b3["high"] == 200)
    check("T3 P/E drop reason = sector", b3["dropped_detail"].get("P/E Multiple") == "sector")
    check("T3 band 150-200", b3["band_low"] == 150 and b3["band_high"] == 200)

    # T4 — ICICI: bank models + a valid SOTP → SOTP injected at 0.30, central stays 480, range to 560
    icici = [R("P/B + Excess Return",480), R("Bank FCFE DCF",450), R("P/E Multiple",500),
             R("DDM",320), R("SOTP",560)]
    b4 = resolve_blend(icici, nse_sector="Banks", payout_pct=25)
    check("T4 SOTP injected", approx(b4["weights"].get("SOTP",0), 0.30, 1e-6))
    check("T4 central=480", b4["central"] == 480)
    check("T4 high=560 (SOTP credited in range)", b4["high"] == 560)
    check("T4 weights sum to 1", approx(sum(b4["weights"].values()), 1.0, 1e-6))

    # T5 — IT, two models NM/absent → drop-&-renormalise over DCF+P/E only
    it = [R("DCF",1000), R("P/E Multiple",1200),
          R("EV/EBITDA",0, verdict="Insufficient Data")]   # EV/EBITDA produced no IV
    b5 = resolve_blend(it, nse_sector="Information Technology", payout_pct=30)
    check("T5 only DCF+P/E used", set(b5["weights"]) == {"DCF","P/E Multiple"})
    check("T5 renorm sums to 1", approx(sum(b5["weights"].values()), 1.0, 1e-6))
    check("T5 central=1000 (DCF .615 > .5)", b5["central"] == 1000)

    # T6 — verdict bands
    check("verdict UNDER", verdict_from(500, 420) == "UNDERVALUED")
    check("verdict FAIR",  verdict_from(500, 480) == "FAIRLY PRICED")
    check("verdict OVER",  verdict_from(406, 745) == "OVERVALUED")

    # T7 — unknown sector falls back to ctype, then default; never throws / never empty
    b7 = resolve_blend([R("DCF",100), R("EV/EBITDA",120)], nse_sector="Nonexistent", ctype="Manufacturing")
    check("T7 fallback non-empty", b7["central"] > 0 and approx(sum(b7["weights"].values()),1.0,1e-6))

    print(f"\n{'ALL TESTS PASSED ✅' if fails==0 else f'{fails} TEST(S) FAILED ❌'}")
    raise SystemExit(1 if fails else 0)
