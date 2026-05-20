"""
macro_sources.py — Source URL resolution for macro events.

resolve_source() maps a (event_id, sector_key, evidence_headline) triple to a
dict with 'url' and 'label' keys so the dashboard can link evidence articles.

Priority:
  1. If headline_url_map contains a URL for the evidence_headline, use it.
  2. Otherwise return empty strings (dashboard gracefully hides the link).
"""

from __future__ import annotations


def resolve_source(
    event_id:          str,
    sector_key:        str,
    evidence_headline: str | None  = None,
    headline_url_map:  dict | None = None,
) -> dict:
    """
    Return {"url": str, "label": str} for a macro event impact card.

    Parameters
    ----------
    event_id          : canonical event identifier (e.g. "rbi_rate_hike")
    sector_key        : resolved sector key (e.g. "banks", "it")
    evidence_headline : the news headline used as evidence, if any
    headline_url_map  : mapping of headline text -> article URL, built from
                        live news fetch in _fetch_macro_headlines()

    Returns
    -------
    dict with keys "url" (str) and "label" (str), both may be empty string.
    """
    if not headline_url_map:
        return {"url": "", "label": ""}

    def _extract(entry) -> tuple[str, str]:
        """headline_url_map values are {"url": str, "source": str} dicts."""
        if isinstance(entry, dict):
            return entry.get("url", "") or "", entry.get("source", "") or "Source"
        # fallback: entry is a plain URL string (older callers)
        return str(entry) if entry else "", "Source"

    # Try exact match first
    if evidence_headline and evidence_headline in headline_url_map:
        url, lbl = _extract(headline_url_map[evidence_headline])
        return {"url": url, "label": lbl or "Source"}

    # Try partial match — headline text may have been truncated
    if evidence_headline:
        hl_lower = evidence_headline.lower()
        for key, entry in headline_url_map.items():
            if key.lower()[:60] in hl_lower or hl_lower[:60] in key.lower():
                url, lbl = _extract(entry)
                return {"url": url, "label": lbl or "Source"}

    return {"url": "", "label": ""}
