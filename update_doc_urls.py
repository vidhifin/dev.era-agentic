"""
update_doc_urls.py — Fill in URLs for locally-ingested docs in era_docs.duckdb

Usage:
  1. Upload each PDF to Google Drive (or wherever)
  2. Paste the public URL next to each doc_id below
  3. Run: python update_doc_urls.py
"""

import duckdb

# ── Fill in URLs here ─────────────────────────────────────────────────────────
# Format: 'doc_id': 'public_url'
URL_MAP = {
    'care_ratings_601eb897a994': 'https://www.careratings.com/uploads/newsfiles/1773059278_Corporate%20Performance%20-%20Q3%20FY26.pdf?utm_source=chatgpt.com',   # Corporate Performance - Q3 FY26
    'care_ratings_56e57fae44fc': 'https://www.careratings.com/uploads/newsfiles/1772455531_IIP%20-%20January%202026.pdf?utm_source=chatgpt.com',   # IIP - January 2026
    'care_ratings_573d3f044441': 'https://www.careratings.com/uploads/newsfiles/1769699961_Economic%20Survey%20FY26.pdf?utm_source=chatgpt.com',   # Economic Survey FY26
    'care_ratings_a99c9c8f30a9': 'https://www.careratings.com/uploads/newsfiles/1775142741_West%20Asia%20Conflict%20to%20Weigh%20on%20India%E2%80%99s%20Macro%20Fundamentals.pdf?utm_source=chatgpt.com',   # West Asia Conflict to Weigh on India's Macro Fundamentals
    'care_ratings_eb6b0005a143': 'https://www.careratings.com/uploads/newsfiles/1776171750_Global%20Turbulence%20Challenges%20India%27s%20BoP%20Position.pdf?utm_source=chatgpt.com',   # Global Turbulence Challenges India's BoP Position
    'care_ratings_f4d8170ebe42': 'https://www.careratings.com/uploads/newsfiles/1778579713_Rupee%20Under%20Stress%20Understanding%20Forex%20Volatility%20in%20the%20Current%20Context.pdf?utm_source=chatgpt.com',   # Rupee Under Stress - Forex Volatility
    'icra_0dbe30310d33':         'https://www.icra.in/Research/ViewResearchReport/icra-s-outlook-for-fy2027/6876',   # SH Outlook 26-3-2026
}
# ─────────────────────────────────────────────────────────────────────────────

DB = 'era_docs.duckdb'

def main():
    to_update = {k: v for k, v in URL_MAP.items() if v.strip()}
    if not to_update:
        print("No URLs filled in — edit URL_MAP in this file first.")
        return

    con = duckdb.connect(DB)
    for doc_id, url in to_update.items():
        con.execute("UPDATE macro_doc_registry SET url = ? WHERE doc_id = ?", [url, doc_id])
        print(f"  updated {doc_id}  →  {url[:60]}")
    con.commit()
    con.close()
    print(f"\nDone. Updated {len(to_update)} rows.")

if __name__ == '__main__':
    main()
