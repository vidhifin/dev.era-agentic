"""
ERA Recommendation Engine v2 -- sector-aware 5-pillar scoring.
Logic sourced from ERA_Sector_Filter_Framework.xlsx (hardcoded).
Do not apply generic cutoffs. See FOUR RULES in the code comments.

FOUR ANTI-HALLUCINATION RULES:
  RULE 1 -- SCORE, do not hard-filter (except hygiene). Z-score within sector group.
  RULE 2 -- RELATIVE thresholds. Prefer percentile rank within own sector group.
             The ONLY absolute cutoffs are in the Hygiene gate.
  RULE 3 -- Use the RIGHT metric per sector; explicitly skip wrong ones.
             D/E and FCF are meaningless for banks.
             Trailing P/E is a trap for deep cyclicals (Metals, Cement, Auto).
  RULE 4 -- Skip, do not penalise, when data is missing. NULL != 0.
"""

import sys
import os
import statistics

sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))

from db_connection import get_db


_SECTOR_GROUPS = {
    "BANKS":      ["Financial Services"],
    "IT":         ["Information Technology"],
    "FMCG":       ["Fast Moving Consumer Goods"],
    "PHARMA":     ["Pharmaceuticals"],
    "HEALTHCARE": ["Hospital & Healthcare"],
    "AUTO":       ["Automobile", "Auto Components"],
    "METALS":     ["Metals & Mining"],
    "OIL_GAS":    ["Oil & Gas"],
    "CEMENT":     ["Cement"],
    "CAPGOODS":   ["Capital Goods", "Infrastructure"],
    "CHEMICALS":  ["Chemicals"],
    "POWER":      ["Power"],
    "TELECOM":    ["Telecommunication"],
    "REALTY":     ["Realty"],
    "CONSUMER":   ["Consumer Durables", "Retailing", "Media & Entertainment", "Paints"],
    "DEFAULT":    [],
}

_SECTOR_TO_GROUP = {s: g for g, sectors in _SECTOR_GROUPS.items() for s in sectors}

_GROUP_SCORING = {
    "BANKS": {
        "quality":   [("roa", +1), ("roe", +1)],
        "growth":    [("rev_growth", +1), ("eps_growth", +1)],
        "safety":    [("equity_to_assets", +1)],
        "valuation": [("pb", -1)],
    },
    "IT": {
        "quality":   [("roce", +1), ("ebitda_margin", +1), ("fcf_pat", +1)],
        "growth":    [("rev_growth", +1), ("eps_growth", +1)],
        "safety":    [("de_ratio", -1)],
        "valuation": [("pe_rank", -1)],
    },
    "FMCG": {
        "quality":   [("roce", +1), ("roe", +1), ("ebitda_margin", +1)],
        "growth":    [("rev_growth", +1), ("eps_growth", +1)],
        "safety":    [("de_ratio", -1), ("fcf_pat", +1)],
        "valuation": [("pe_rank", -1)],
    },
    "PHARMA": {
        "quality":   [("roce", +1), ("ebitda_margin", +1)],
        "growth":    [("rev_growth", +1), ("eps_growth", +1)],
        "safety":    [("nd_ebitda", -1)],
        "valuation": [("pe_rank", -1), ("ev_ebitda", -1)],
    },
    "HEALTHCARE": {
        "quality":   [("ebitda_margin", +1), ("roce", +1)],
        "growth":    [("rev_growth", +1), ("eps_growth", +1)],
        "safety":    [("nd_ebitda", -1)],
        "valuation": [("ev_ebitda", -1)],
    },
    "AUTO": {
        "quality":   [("roce", +1), ("ebitda_margin", +1)],
        "growth":    [("rev_growth", +1), ("eps_growth", +1)],
        "safety":    [("nd_ebitda", -1)],
        "valuation": [("ev_ebitda", -1)],
    },
    "METALS": {
        "quality":   [("ebitda_margin", +1), ("roce", +1)],
        "growth":    [("rev_growth", +1)],
        "safety":    [("nd_ebitda", -1)],
        "valuation": [("ev_ebitda", -1)],
    },
    "OIL_GAS": {
        "quality":   [("roce", +1), ("ebitda_margin", +1)],
        "growth":    [("rev_growth", +1)],
        "safety":    [("nd_ebitda", -1)],
        "valuation": [("ev_ebitda", -1), ("pb", -1)],
    },
    "CEMENT": {
        "quality":   [("ebitda_margin", +1), ("roce", +1)],
        "growth":    [("rev_growth", +1), ("eps_growth", +1)],
        "safety":    [("nd_ebitda", -1)],
        "valuation": [("ev_ebitda", -1)],
    },
    "CAPGOODS": {
        "quality":   [("roce", +1), ("ebitda_margin", +1)],
        "growth":    [("rev_growth", +1), ("eps_growth", +1)],
        "safety":    [("de_ratio", -1)],
        "valuation": [("pe_rank", -1), ("ev_ebitda", -1)],
    },
    "CHEMICALS": {
        "quality":   [("roce", +1), ("ebitda_margin", +1)],
        "growth":    [("rev_growth", +1), ("eps_growth", +1)],
        "safety":    [("nd_ebitda", -1)],
        "valuation": [("pe_rank", -1), ("ev_ebitda", -1)],
    },
    "POWER": {
        "quality":   [("roe", +1), ("ebitda_margin", +1)],
        "growth":    [("rev_growth", +1)],
        "safety":    [("nd_ebitda", -1)],
        "valuation": [("pb", -1), ("ev_ebitda", -1)],
    },
    "TELECOM": {
        "quality":   [("ebitda_margin", +1), ("roe", +1)],
        "growth":    [("rev_growth", +1)],
        "safety":    [("nd_ebitda", -1)],
        "valuation": [("ev_ebitda", -1)],
    },
    "REALTY": {
        "quality":   [("roe", +1), ("pat_margin", +1)],
        "growth":    [("rev_growth", +1), ("eps_growth", +1)],
        "safety":    [("de_ratio", -1)],
        "valuation": [("pb", -1)],
    },
    "CONSUMER": {
        "quality":   [("roce", +1), ("ebitda_margin", +1)],
        "growth":    [("rev_growth", +1), ("eps_growth", +1)],
        "safety":    [("de_ratio", -1)],
        "valuation": [("pe_rank", -1), ("ev_ebitda", -1)],
    },
    "DEFAULT": {
        "quality":   [("roe", +1), ("ebitda_margin", +1), ("roce", +1)],
        "growth":    [("rev_growth", +1), ("eps_growth", +1)],
        "safety":    [("nd_ebitda", -1)],
        "valuation": [("pe_rank", -1), ("ev_ebitda", -1)],
    },
}

_PILLAR_WEIGHTS = {
    "default":    {"quality": 0.30, "growth": 0.25, "safety": 0.25, "valuation": 0.20},
    "value":      {"quality": 0.20, "growth": 0.15, "safety": 0.30, "valuation": 0.35},
    "growth":     {"quality": 0.25, "growth": 0.40, "safety": 0.15, "valuation": 0.20},
    "quality":    {"quality": 0.40, "growth": 0.25, "safety": 0.25, "valuation": 0.10},
    "dividend":   {"quality": 0.25, "growth": 0.10, "safety": 0.35, "valuation": 0.30},
    "contrarian": {"quality": 0.20, "growth": 0.15, "safety": 0.35, "valuation": 0.30},
    "risk_averse":{"quality": 0.30, "growth": 0.15, "safety": 0.40, "valuation": 0.15},
}

_CTE = (
    "WITH prices_latest AS (\n"
    "    SELECT p.symbol, p.close AS current_price, p.date AS price_date\n"
    "    FROM prices p\n"
    "    INNER JOIN (\n"
    "        SELECT symbol, MAX(date) AS max_date FROM prices GROUP BY symbol\n"
    "    ) lp ON p.symbol = lp.symbol AND p.date = lp.max_date\n"
    "),\n"
    "fin_ranked AS (\n"
    "    SELECT f.*,\n"
    "           ROW_NUMBER() OVER (PARTITION BY f.symbol ORDER BY f.year DESC) AS yr_rank\n"
    "    FROM financials f\n"
    "    WHERE f.quarter = 0\n"
    "),\n"
    "fin_latest AS (\n"
    "    SELECT * FROM fin_ranked WHERE yr_rank = 1\n"
    "),\n"
    "fin_prev AS (\n"
    "    SELECT * FROM fin_ranked WHERE yr_rank = 2\n"
    "),\n"
    "fin_count AS (\n"
    "    SELECT symbol, COUNT(*) AS annual_count\n"
    "    FROM financials WHERE quarter = 0\n"
    "    GROUP BY symbol\n"
    "),\n"
    "hygiene_avg AS (\n"
    "    SELECT symbol,\n"
    "           AVG(\n"
    "               CASE WHEN net_profit > 0 AND operating_cash_flow IS NOT NULL\n"
    "               THEN operating_cash_flow / net_profit ELSE NULL END\n"
    "           ) AS cfo_pat_3yr_avg\n"
    "    FROM (\n"
    "        SELECT f.symbol, f.net_profit, f.operating_cash_flow,\n"
    "               ROW_NUMBER() OVER (PARTITION BY f.symbol ORDER BY f.year DESC) AS rn\n"
    "        FROM financials f WHERE f.quarter = 0\n"
    "    ) ranked\n"
    "    WHERE rn <= 3\n"
    "    GROUP BY symbol\n"
    "),\n"
    "screener AS (\n"
    "    SELECT\n"
    "        c.symbol,\n"
    "        c.company_name,\n"
    "        COALESCE(c.sector,   'N/A')                                              AS sector,\n"
    "        COALESCE(c.industry, 'N/A')                                              AS industry,\n"
    "        ROUND(pl.current_price, 2)                                               AS price,\n"
    "        pl.price_date,\n"
    "        fc.annual_count,\n"
    "        fl.eps,\n"
    "        ROUND(fl.revenue,                    0)                                  AS revenue,\n"
    "        ROUND(fl.net_profit,                 0)                                  AS net_profit,\n"
    "        ROUND(fl.ebitda,                     0)                                  AS ebitda,\n"
    "        ROUND(COALESCE(fl.debt, 0),          0)                                  AS debt,\n"
    "        ROUND(fl.equity,                     0)                                  AS equity,\n"
    "        ROUND(fl.assets,                     0)                                  AS assets,\n"
    "        ROUND(COALESCE(fl.cash_equivalents, 0), 0)                               AS cash,\n"
    "        ROUND(fl.operating_cash_flow,        0)                                  AS ocf,\n"
    "        ROUND(fl.capital_expenditure,        0)                                  AS capex,\n"
    "        ROUND(fl.book_value_per_share,       2)                                  AS bvps,\n"
    "        ROUND(fl.shares_outstanding / 1e7,   2)                                  AS shares_cr,\n"
    "        ROUND(pl.current_price * fl.shares_outstanding / 1e7, 0)                AS market_cap_cr,\n"
    "        ROUND(pl.current_price / NULLIF(fl.eps, 0), 2)                          AS pe,\n"
    "        ROUND(COALESCE(fl.debt, 0) / NULLIF(fl.equity, 0), 2)                   AS de_ratio,\n"
    "        ROUND(pl.current_price / NULLIF(fl.book_value_per_share, 0), 2)         AS pb,\n"
    "        ROUND(fl.net_profit / NULLIF(fl.revenue,  0) * 100, 2)                  AS pat_margin,\n"
    "        ROUND(fl.ebitda     / NULLIF(fl.revenue,  0) * 100, 2)                  AS ebitda_margin,\n"
    "        ROUND(fl.net_profit / NULLIF(fl.equity,   0) * 100, 2)                  AS roe,\n"
    "        ROUND(fl.ebitda / NULLIF(fl.equity + COALESCE(fl.debt, 0), 0) * 100, 2) AS roce,\n"
    "        ROUND(fl.net_profit / NULLIF(fl.assets,   0) * 100, 2)                  AS roa,\n"
    "        ROUND(fl.equity     / NULLIF(fl.assets,   0), 3)                         AS equity_to_assets,\n"
    "        CASE WHEN fl.ebitda > 0\n"
    "             THEN LEAST(ROUND((COALESCE(fl.debt, 0) - COALESCE(fl.cash_equivalents, 0))\n"
    "                              / fl.ebitda, 2), 10.0)\n"
    "        ELSE NULL END                                                             AS nd_ebitda,\n"
    "        CASE WHEN fl.ebitda > 0\n"
    "             THEN LEAST(ROUND((pl.current_price * fl.shares_outstanding / 1e7\n"
    "                               + COALESCE(fl.debt, 0) - COALESCE(fl.cash_equivalents, 0))\n"
    "                              / fl.ebitda, 2), 50.0)\n"
    "        ELSE NULL END                                                             AS ev_ebitda,\n"
    "        CASE WHEN fl.operating_cash_flow IS NOT NULL AND fl.capital_expenditure IS NOT NULL\n"
    "             THEN ROUND((fl.operating_cash_flow - fl.capital_expenditure)\n"
    "                        / NULLIF(fl.net_profit, 0), 2)\n"
    "        ELSE NULL END                                                             AS fcf_pat,\n"
    "        ROUND((fl.eps - fp.eps) / NULLIF(ABS(fp.eps), 0.001) * 100, 1)         AS eps_growth,\n"
    "        ROUND((fl.revenue - fp.revenue) / NULLIF(fp.revenue, 0.001) * 100, 1)  AS rev_growth,\n"
    "        ROUND(COALESCE(ha.cfo_pat_3yr_avg, -1), 2)                              AS cfo_pat_3yr,\n"
    "        ROUND(COALESCE(da.annual_dividend, 0) / NULLIF(pl.current_price, 0) * 100, 2) AS div_yield,\n"
    "        ROUND(p52.high_52w, 2)                                                   AS high_52w,\n"
    "        ROUND(p52.low_52w,  2)                                                   AS low_52w,\n"
    "        ROUND((pl.current_price - p52.high_52w) / NULLIF(p52.high_52w, 0) * 100, 1) AS pct_from_52w_high\n"
    "    FROM companies c\n"
    "    JOIN  fin_latest    fl ON c.symbol = fl.symbol\n"
    "    JOIN  prices_latest pl ON c.symbol = pl.symbol\n"
    "    JOIN  fin_count     fc ON c.symbol = fc.symbol\n"
    "    LEFT JOIN fin_prev  fp ON c.symbol = fp.symbol\n"
    "    LEFT JOIN hygiene_avg ha ON c.symbol = ha.symbol\n"
    "    LEFT JOIN (\n"
    "        SELECT symbol, SUM(value) AS annual_dividend\n"
    "        FROM corporate_actions\n"
    "        WHERE action_type = 'dividend'\n"
    "          AND date >= CURRENT_DATE - INTERVAL '365' DAY\n"
    "        GROUP BY symbol\n"
    "    ) da ON c.symbol = da.symbol\n"
    "    LEFT JOIN (\n"
    "        SELECT symbol, MAX(high) AS high_52w, MIN(low) AS low_52w\n"
    "        FROM prices WHERE date >= CURRENT_DATE - INTERVAL '365' DAY\n"
    "        GROUP BY symbol\n"
    "    ) p52 ON c.symbol = p52.symbol\n"
    "    WHERE pl.current_price > 0\n"
    "      AND fl.equity > 0\n"
    "      AND fc.annual_count >= 2\n"
    "      AND pl.price_date >= CURRENT_DATE - INTERVAL '60' DAY\n"
    ")\n"
)

_GROUP_MIN_SIZE = 3


def _zscore(vals):
    """Population z-score. None values preserved as None (RULE 4)."""
    import math
    clean = [float(v) for v in vals if v is not None and v == v]
    if len(clean) < 2:
        return [0.0 if v is not None else None for v in vals]
    mu  = sum(clean) / len(clean)
    sig = math.sqrt(sum((x - mu) ** 2 for x in clean) / len(clean))
    if sig == 0:
        return [0.0 if v is not None else None for v in vals]
    return [(float(v) - mu) / sig if (v is not None and v == v) else None for v in vals]


def _pct_rank(vals):
    """Percentile rank 0.0-1.0 within the list. 0 = lowest, 1 = highest."""
    clean = sorted(v for v in vals if v is not None and v == v)
    n = len(clean)
    if n < 2:
        return [0.5 if v is not None else None for v in vals]
    result = []
    for v in vals:
        if v is None or v != v:
            result.append(None)
        else:
            result.append(sum(1 for x in clean if x <= v) / n)
    return result


def _rows_to_dicts(cur):
    cols = [d[0] for d in cur.description]
    return [dict(zip(cols, row)) for row in cur.fetchall()]


def _score_group(rows, scoring, weights):
    """
    Score stocks within the same sector group using pillar z-scores.
    RULE 4: NULL metrics excluded from pillar average for that stock only.
    Adds composite_score and pe_rank to each dict.
    """
    if not rows:
        return rows

    pe_vals  = [r.get("pe") for r in rows]
    pe_ranks = _pct_rank(pe_vals)
    for i, r in enumerate(rows):
        r["pe_rank"] = pe_ranks[i]

    pillar_scores = {}
    for pillar, metric_dirs in scoring.items():
        if not metric_dirs:
            continue
        metric_zs = []
        for metric, direction in metric_dirs:
            raw = [r.get(metric) for r in rows]
            zs  = _zscore(raw)
            metric_zs.append([z * direction if z is not None else None for z in zs])

        pillar_col = []
        for i in range(len(rows)):
            vals = [mz[i] for mz in metric_zs if mz[i] is not None]
            pillar_col.append(statistics.mean(vals) if vals else 0.0)
        pillar_scores[pillar] = pillar_col

    for i, r in enumerate(rows):
        score = 0.0
        wt    = 0.0
        for pillar, w in weights.items():
            if pillar in pillar_scores:
                score += pillar_scores[pillar][i] * w
                wt    += w
        r["composite_score"] = round(score / wt, 4) if wt > 0 else 0.0

    return rows


def _reason(s):
    """
    Sector-aware reason string showing gold-nugget signal for the stock's group.
    Format: "SECTOR | Metric1: val | Metric2: val | Gold-nugget: ..."
    """
    grp    = s.get("_group", "DEFAULT")
    sector = s.get("sector", "")
    parts  = []

    if grp == "BANKS":
        parts = [
            "ROA: {}%".format(s.get("roa", "?")),
            "ROE: {}%".format(s.get("roe", "?")),
            "P/B: {}x".format(s.get("pb", "?")),
            "Gold-nugget: rising ROA + P/B below sector median",
        ]
    elif grp == "IT":
        parts = [
            "ROCE: {}%".format(s.get("roce", "?")),
            "EBITDA margin: {}%".format(s.get("ebitda_margin", "?")),
            "Rev growth: {}%".format(s.get("rev_growth", "?")),
            "Gold-nugget: high ROCE + strong FCF + P/E at/below IT peers",
        ]
    elif grp == "FMCG":
        parts = [
            "ROCE: {}%".format(s.get("roce", "?")),
            "EBITDA margin: {}%".format(s.get("ebitda_margin", "?")),
            "Rev growth: {}%".format(s.get("rev_growth", "?")),
            "Gold-nugget: volume-led growth + margin intact + P/E at relative discount",
        ]
    elif grp == "PHARMA":
        parts = [
            "ROCE: {}%".format(s.get("roce", "?")),
            "EBITDA margin: {}%".format(s.get("ebitda_margin", "?")),
            "EV/EBITDA: {}x".format(s.get("ev_ebitda", "?")),
            "Gold-nugget: domestic/branded growth + improving ROCE + clean balance sheet",
        ]
    elif grp == "HEALTHCARE":
        parts = [
            "EBITDA margin: {}%".format(s.get("ebitda_margin", "?")),
            "ROCE: {}%".format(s.get("roce", "?")),
            "EV/EBITDA: {}x".format(s.get("ev_ebitda", "?")),
            "Gold-nugget: rising EBITDA margin + maturing-asset ROCE + EV/EBITDA reasonable",
        ]
    elif grp == "AUTO":
        parts = [
            "ROCE: {}%".format(s.get("roce", "?")),
            "EBITDA margin: {}%".format(s.get("ebitda_margin", "?")),
            "EV/EBITDA: {}x".format(s.get("ev_ebitda", "?")),
            "Gold-nugget: volume-cycle upturn + margin expansion + EV/EBITDA at/below mid-cycle",
        ]
    elif grp == "METALS":
        parts = [
            "EBITDA margin: {}%".format(s.get("ebitda_margin", "?")),
            "EV/EBITDA: {}x".format(s.get("ev_ebitda", "?")),
            "ND/EBITDA: {}x".format(s.get("nd_ebitda", "?")),
            "Gold-nugget: low-cost producer + ND/EBITDA falling + EV/EBITDA below mid-cycle",
        ]
    elif grp == "OIL_GAS":
        parts = [
            "ROCE: {}%".format(s.get("roce", "?")),
            "EV/EBITDA: {}x".format(s.get("ev_ebitda", "?")),
            "P/B: {}x".format(s.get("pb", "?")),
            "Gold-nugget: improving margin + EV/EBITDA reasonable + dividend + deleveraging",
        ]
    elif grp == "CEMENT":
        parts = [
            "EBITDA margin: {}%".format(s.get("ebitda_margin", "?")),
            "ROCE: {}%".format(s.get("roce", "?")),
            "EV/EBITDA: {}x".format(s.get("ev_ebitda", "?")),
            "Gold-nugget: rising margin + utilisation up + EV/EBITDA below mid-cycle",
        ]
    elif grp == "CAPGOODS":
        parts = [
            "ROCE: {}%".format(s.get("roce", "?")),
            "Rev growth: {}% (order-execution proxy)".format(s.get("rev_growth", "?")),
            "EV/EBITDA: {}x".format(s.get("ev_ebitda", "?")),
            "Gold-nugget: strong order-execution + ROCE expanding + reasonable P/E",
        ]
    elif grp == "CHEMICALS":
        parts = [
            "ROCE: {}%".format(s.get("roce", "?")),
            "EBITDA margin: {}%".format(s.get("ebitda_margin", "?")),
            "EV/EBITDA: {}x".format(s.get("ev_ebitda", "?")),
            "Gold-nugget: high ROCE + durable margin + capex-led growth",
        ]
    elif grp == "POWER":
        parts = [
            "ROE: {}%".format(s.get("roe", "?")),
            "EBITDA margin: {}%".format(s.get("ebitda_margin", "?")),
            "P/B: {}x".format(s.get("pb", "?")),
            "Gold-nugget: high utilisation + regulated cash flows + manageable leverage",
        ]
    elif grp == "TELECOM":
        parts = [
            "EBITDA margin: {}%".format(s.get("ebitda_margin", "?")),
            "EV/EBITDA: {}x".format(s.get("ev_ebitda", "?")),
            "Gold-nugget: ARPU up + EBITDA margin expanding + deleveraging",
        ]
    elif grp == "REALTY":
        parts = [
            "ROE: {}%".format(s.get("roe", "?")),
            "Rev growth: {}%".format(s.get("rev_growth", "?")),
            "P/B: {}x".format(s.get("pb", "?")),
            "Gold-nugget: revenue momentum + falling net debt + reasonable P/B",
        ]
    elif grp == "CONSUMER":
        parts = [
            "ROCE: {}%".format(s.get("roce", "?")),
            "EBITDA margin: {}%".format(s.get("ebitda_margin", "?")),
            "Rev growth: {}%".format(s.get("rev_growth", "?")),
            "Gold-nugget: volume + premiumisation + ROCE > 18% + P/E at/below median",
        ]
    else:
        parts = [
            "ROE: {}%".format(s.get("roe", "?")),
            "EBITDA margin: {}%".format(s.get("ebitda_margin", "?")),
            "Rev growth: {}%".format(s.get("rev_growth", "?")),
            "Gold-nugget: improving ROCE + positive FCF + de-risked balance sheet",
        ]

    if s.get("div_yield") and s["div_yield"] >= 2.0:
        parts.append("Div yield: {:.1f}%".format(s["div_yield"]))

    label = "{} | ".format(sector) if sector and sector != "N/A" else ""
    return label + " | ".join(parts)


def sector_quality_picks(cfg, symbol_filter=None, symbol_exclude=None):
    """
    Sector-aware 5-pillar composite scoring.

    Steps:
      1. SQL fetch: equity > 0, price > 0, annual_count >= 2, price within 30 days.
      2. Python hygiene: CFO/PAT 3yr avg < threshold (sentinel -1 = missing, skip).
      3. Group by sector. Groups < _GROUP_MIN_SIZE folded into DEFAULT.
      4. Z-score each group independently; compute weighted composite.
      5. Sort by composite_score, return top N.

    cfg keys (config.yaml morning_brief.sector_picks):
      count             int    total picks (default 6)
      min_market_cap_cr float  min market cap crores (default 500)
      style             str    pillar weight style (default "default")
      hygiene.cfo_pat_min float CFO/PAT threshold (default 0.5)
    """
    count    = int(cfg.get("count", 6))
    min_mcap = float(cfg.get("min_market_cap_cr", 500))
    style    = str(cfg.get("style", "default"))
    hygiene  = cfg.get("hygiene") or {}
    cfo_min  = float(hygiene.get("cfo_pat_min", 0.5)) if isinstance(hygiene, dict) else 0.5
    weights  = _PILLAR_WEIGHTS.get(style, _PILLAR_WEIGHTS["default"])

    sym_clause = (
        "AND symbol IN ({})".format(",".join("'{}'".format(s) for s in symbol_filter))
        if symbol_filter else ""
    )
    excl_clause = (
        "AND symbol NOT IN ({})".format(",".join("'{}'".format(s) for s in symbol_exclude))
        if symbol_exclude else ""
    )

    sql = (
        _CTE
        + "SELECT * FROM screener\n"
        + "WHERE net_profit > 0\n"
        + "  AND market_cap_cr >= {}\n".format(min_mcap)
        + "  {}\n".format(sym_clause)
        + "  {}\n".format(excl_clause)
        + "ORDER BY market_cap_cr DESC\n"
    )

    try:
        conn = get_db()
        rows = _rows_to_dicts(conn.execute(sql))
    except Exception as e:
        print("[stock_picker] sector_quality_picks query error: {}".format(e), flush=True)
        return []

    before = len(rows)
    rows = [
        r for r in rows
        if not (
            r.get("cfo_pat_3yr") is not None
            and r["cfo_pat_3yr"] >= 0
            and r["cfo_pat_3yr"] < cfo_min
        )
    ]
    removed = before - len(rows)
    if removed:
        print("[stock_picker] Hygiene removed {} stocks (CFO/PAT < {})".format(removed, cfo_min), flush=True)

    groups = {}
    for r in rows:
        grp = _SECTOR_TO_GROUP.get(r.get("sector", ""), "DEFAULT")
        r["_group"] = grp
        groups.setdefault(grp, []).append(r)

    small = [g for g, g_rows in groups.items() if len(g_rows) < _GROUP_MIN_SIZE and g != "DEFAULT"]
    if small:
        for g in small:
            for r in groups.pop(g):
                r["_group"] = "DEFAULT"
                groups.setdefault("DEFAULT", []).append(r)

    scored = []
    for grp, grp_rows in groups.items():
        scoring = _GROUP_SCORING.get(grp, _GROUP_SCORING["DEFAULT"])
        scored.extend(_score_group(grp_rows, scoring, weights))

    scored.sort(key=lambda r: r.get("composite_score", 0), reverse=True)

    print(
        "[stock_picker] sector_quality_picks: {} eligible stocks -> returning top {} | style={!r}".format(
            len(scored), min(count, len(scored)), style
        ),
        flush=True,
    )
    return scored[:count]


_DIP_CTE = (
    "WITH prices_latest AS (\n"
    "    SELECT p.symbol, p.close AS current_price\n"
    "    FROM prices p\n"
    "    INNER JOIN (\n"
    "        SELECT symbol, MAX(date) AS max_date FROM prices GROUP BY symbol\n"
    "    ) lp ON p.symbol = lp.symbol AND p.date = lp.max_date\n"
    "),\n"
    "fin_latest AS (\n"
    "    SELECT f.*\n"
    "    FROM financials f\n"
    "    INNER JOIN (\n"
    "        SELECT symbol, MAX(year) AS max_year\n"
    "        FROM financials WHERE quarter = 0 GROUP BY symbol\n"
    "    ) ly ON f.symbol = ly.symbol AND f.year = ly.max_year\n"
    "    WHERE f.quarter = 0\n"
    "),\n"
    "screener AS (\n"
    "    SELECT\n"
    "        c.symbol, c.company_name,\n"
    "        COALESCE(c.sector, 'N/A') AS sector,\n"
    "        ROUND(pl.current_price, 2)                                         AS price,\n"
    "        ROUND(pl.current_price / NULLIF(fl.eps, 0), 2)                    AS pe,\n"
    "        ROUND(fl.net_profit / NULLIF(fl.equity, 0) * 100, 2)              AS roe,\n"
    "        ROUND(fl.debt / NULLIF(fl.equity, 0), 2)                          AS de_ratio,\n"
    "        ROUND(fl.net_profit / NULLIF(fl.revenue, 0) * 100, 2)             AS pat_margin,\n"
    "        ROUND(pl.current_price * fl.shares_outstanding / 1e7, 0)          AS market_cap_cr,\n"
    "        ROUND((fl.eps - fp.eps) / NULLIF(ABS(fp.eps), 0.001) * 100, 1)   AS eps_growth,\n"
    "        ROUND((pl.current_price - p52.high_52w)\n"
    "              / NULLIF(p52.high_52w, 0) * 100, 1)                         AS pct_from_52w_high\n"
    "    FROM companies c\n"
    "    JOIN fin_latest fl ON c.symbol = fl.symbol\n"
    "    JOIN prices_latest pl ON c.symbol = pl.symbol\n"
    "    LEFT JOIN (\n"
    "        SELECT f.*\n"
    "        FROM financials f\n"
    "        INNER JOIN (\n"
    "            SELECT symbol, MAX(year) - 1 AS prev_year\n"
    "            FROM financials WHERE quarter = 0 GROUP BY symbol\n"
    "        ) py ON f.symbol = py.symbol AND f.year = py.prev_year\n"
    "        WHERE f.quarter = 0\n"
    "    ) fp ON c.symbol = fp.symbol\n"
    "    LEFT JOIN (\n"
    "        SELECT symbol, MAX(high) AS high_52w\n"
    "        FROM prices WHERE date >= CURRENT_DATE - INTERVAL '365' DAY\n"
    "        GROUP BY symbol\n"
    "    ) p52 ON c.symbol = p52.symbol\n"
    "    WHERE fl.eps > 0 AND pl.current_price > 0 AND fl.equity > 0\n"
    ")\n"
)


def yesterday_dip_candidates(cfg, symbol_filter=None, symbol_exclude=None):
    """Quality stocks that fell yesterday -- potential snap-back plays."""
    c = cfg
    sym_clause = (
        "AND s.symbol IN ({})".format(",".join("'{}'".format(s) for s in symbol_filter))
        if symbol_filter else ""
    )
    excl_clause = (
        "AND s.symbol NOT IN ({})".format(",".join("'{}'".format(s) for s in symbol_exclude))
        if symbol_exclude else ""
    )
    sql = (
        _DIP_CTE
        + "SELECT s.symbol, s.company_name, s.sector, s.price,\n"
        + "       s.pe, s.roe, s.de_ratio, s.pat_margin, s.market_cap_cr,\n"
        + "       s.pct_from_52w_high, s.eps_growth,\n"
        + "       ROUND((s.price - prev_close.prev_close)\n"
        + "             / NULLIF(prev_close.prev_close, 0) * 100, 2) AS day_change_pct\n"
        + "FROM screener s\n"
        + "JOIN (\n"
        + "    SELECT symbol, close AS prev_close\n"
        + "    FROM (\n"
        + "        SELECT symbol, close,\n"
        + "               ROW_NUMBER() OVER (PARTITION BY symbol ORDER BY date DESC) AS rn\n"
        + "        FROM prices\n"
        + "    ) ranked\n"
        + "    WHERE rn = 2\n"
        + ") prev_close ON s.symbol = prev_close.symbol\n"
        + "WHERE roe          >= {}\n".format(c.get("min_roe", 10))
        + "  AND pe           BETWEEN 4 AND {}\n".format(c.get("max_pe", 45))
        + "  AND de_ratio     BETWEEN 0 AND {}\n".format(c.get("max_de_ratio", 1.5))
        + "  AND market_cap_cr >= 200\n"
        + "  AND ROUND((s.price - prev_close.prev_close) / NULLIF(prev_close.prev_close, 0) * 100, 2)\n"
        + "      <= -{}\n".format(c.get("min_drop_pct", 3.0))
        + "  {}\n".format(sym_clause)
        + "  {}\n".format(excl_clause)
        + "ORDER BY day_change_pct ASC\n"
        + "LIMIT {}\n".format(c.get("count", 4))
    )
    conn = get_db()
    return _rows_to_dicts(conn.execute(sql))


def quality_at_reasonable_price(cfg, symbol_filter=None, symbol_exclude=None):
    """Alias for sector_quality_picks — used by morning_brief.py."""
    return sector_quality_picks(cfg, symbol_filter=symbol_filter, symbol_exclude=symbol_exclude)


def momentum_compounders(cfg, symbol_filter=None, symbol_exclude=None):
    """Growth-style sector picks (eps_growth + revenue momentum weighted higher)."""
    growth_cfg = dict(cfg)
    growth_cfg["style"] = "growth"
    return sector_quality_picks(growth_cfg, symbol_filter=symbol_filter, symbol_exclude=symbol_exclude)


def quality_universe(cfg):
    """Full universe of quality stocks for intraday dip monitoring."""
    c = cfg
    sql = (
        _DIP_CTE
        + "SELECT symbol, company_name, sector, price, pe, roe,\n"
        + "       de_ratio, pat_margin, market_cap_cr, pct_from_52w_high\n"
        + "FROM screener\n"
        + "WHERE roe          >= {}\n".format(c.get("min_roe", 10))
        + "  AND pe           BETWEEN {} AND {}\n".format(c.get("min_pe", 4), c.get("max_pe", 50))
        + "  AND de_ratio     BETWEEN 0 AND {}\n".format(c.get("max_de_ratio", 1.5))
        + "  AND pat_margin   >= {}\n".format(c.get("min_pat_margin", 5))
        + "  AND market_cap_cr >= {}\n".format(c.get("min_market_cap_cr", 300))
        + "ORDER BY market_cap_cr DESC NULLS LAST\n"
    )
    conn = get_db()
    return _rows_to_dicts(conn.execute(sql))
