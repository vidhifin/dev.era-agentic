"""
normalise_sectors.py
---------------------
Normalises the sector + industry columns in the companies table to align with
the NSE Indices Industry Classification Structure (July 2023).

  sector   → NSE Sector level  (~20 clean values)
  industry → NSE Industry level (~55 clean values)

Applies to local india_market.duckdb first.
Then generates an identical update for MotherDuck.

Run:
    python3 normalise_sectors.py              # dry-run (prints changes)
    python3 normalise_sectors.py --apply      # write to local DB
    python3 normalise_sectors.py --apply --motherduck   # write to both
"""

import os, sys, argparse
from pathlib import Path

# ─────────────────────────────────────────────────────────────────────────────
#  NSE SECTOR MAP
#  Key   : current sector value in DB (from Tickertape / Screener.in / NSE indices)
#  Value : (new_nse_sector, new_nse_industry)
# ─────────────────────────────────────────────────────────────────────────────
SECTOR_MAP = {
    # ── Automobile and Auto Components ───────────────────────────────────────
    "Auto Components":                  ("Automobile and Auto Components", "Auto Components"),
    "Auto Parts":                       ("Automobile and Auto Components", "Auto Components"),
    "Automobile":                       ("Automobile and Auto Components", "Automobiles"),
    "Automobile and Auto Components":   ("Automobile and Auto Components", "Automobiles"),
    "Cycles":                           ("Automobile and Auto Components", "Auto Components"),
    "Four Wheelers":                    ("Automobile and Auto Components", "Automobiles"),
    "Three Wheelers":                   ("Automobile and Auto Components", "Automobiles"),
    "Tires & Rubber":                   ("Automobile and Auto Components", "Auto Components"),
    "Tractors":                         ("Capital Goods", "Agricultural, Commercial & Construction Vehicles"),
    "Trucks & Buses":                   ("Automobile and Auto Components", "Automobiles"),
    "Two Wheelers":                     ("Automobile and Auto Components", "Automobiles"),

    # ── Capital Goods ─────────────────────────────────────────────────────────
    "Aerospace & Defense Equipments":   ("Capital Goods", "Aerospace & Defense"),
    "Agricultural & Farm Machinery":    ("Capital Goods", "Agricultural, Commercial & Construction Vehicles"),
    "Batteries":                        ("Capital Goods", "Industrial Products"),
    "Cables":                           ("Capital Goods", "Industrial Products"),
    "Capital Goods":                    ("Capital Goods", "Industrial Manufacturing"),
    "Electrical Components & Equipments": ("Capital Goods", "Electrical Equipment"),
    "Electronic Equipments":            ("Capital Goods", "Industrial Products"),
    "Heavy Electrical Equipments":      ("Capital Goods", "Electrical Equipment"),
    "Heavy Machinery":                  ("Capital Goods", "Industrial Manufacturing"),
    "Industrial Machinery":             ("Capital Goods", "Industrial Manufacturing"),
    "Packaging":                        ("Capital Goods", "Industrial Products"),
    "Plastic Products":                 ("Capital Goods", "Industrial Products"),
    "Renewable Energy Equipment & Services": ("Capital Goods", "Electrical Equipment"),
    "Shipbuilding":                     ("Capital Goods", "Industrial Manufacturing"),

    # ── Chemicals ────────────────────────────────────────────────────────────
    "Chemicals":                        ("Chemicals", "Chemicals & Petrochemicals"),
    "Commodity Chemicals":              ("Chemicals", "Chemicals & Petrochemicals"),
    "Diversified Chemicals":            ("Chemicals", "Chemicals & Petrochemicals"),
    "Fertilizers & Agro Chemicals":     ("Chemicals", "Fertilizers & Agrochemicals"),
    "Paints":                           ("Consumer Durables", "Consumer Durables"),
    "Specialty Chemicals":              ("Chemicals", "Chemicals & Petrochemicals"),

    # ── Construction ─────────────────────────────────────────────────────────
    "Construction":                     ("Construction", "Construction"),
    "Construction & Engineering":       ("Construction", "Construction"),

    # ── Construction Materials ───────────────────────────────────────────────
    "Building Products - Ceramics":     ("Construction Materials", "Other Construction Materials"),
    "Building Products - Glass":        ("Construction Materials", "Other Construction Materials"),
    "Building Products - Granite":      ("Construction Materials", "Other Construction Materials"),
    "Building Products - Laminates":    ("Construction Materials", "Other Construction Materials"),
    "Building Products - Others":       ("Construction Materials", "Other Construction Materials"),
    "Building Products - Pipes":        ("Construction Materials", "Other Construction Materials"),
    "Building Products - Prefab Structures": ("Construction Materials", "Other Construction Materials"),
    "Cement":                           ("Construction Materials", "Cement & Cement Products"),
    "Construction Materials":           ("Construction Materials", "Other Construction Materials"),

    # ── Consumer Durables ────────────────────────────────────────────────────
    "Consumer Durables":                ("Consumer Durables", "Consumer Durables"),
    "Footwear":                         ("Consumer Durables", "Consumer Durables"),
    "Home Electronics & Appliances":    ("Consumer Durables", "Consumer Durables"),
    "Home Furnishing":                  ("Consumer Durables", "Consumer Durables"),
    "Housewares":                       ("Consumer Durables", "Consumer Durables"),
    "Precious Metals, Jewellery & Watches": ("Consumer Durables", "Consumer Durables"),
    "Stationery":                       ("Consumer Durables", "Consumer Durables"),

    # ── Consumer Services ────────────────────────────────────────────────────
    "Academic & Educational Services":  ("Consumer Services", "Other Consumer Services"),
    "Consumer Services":                ("Consumer Services", "Other Consumer Services"),
    "E-Commerce/App based Aggregator":  ("Consumer Services", "Retailing"),
    "Education Services":               ("Consumer Services", "Other Consumer Services"),
    "Hotels, Resorts & Cruise Lines":   ("Consumer Services", "Leisure Services"),
    "Restaurants & Cafes":              ("Consumer Services", "Leisure Services"),
    "Retail - Apparel":                 ("Consumer Services", "Retailing"),
    "Retail - Department Stores":       ("Consumer Services", "Retailing"),
    "Retail - Online":                  ("Consumer Services", "Retailing"),
    "Retail - Speciality":              ("Consumer Services", "Retailing"),
    "Retailing":                        ("Consumer Services", "Retailing"),
    "Theme Parks & Gaming":             ("Consumer Services", "Leisure Services"),
    "Tour & Travel Services":           ("Consumer Services", "Leisure Services"),
    "Wellness Services":                ("Consumer Services", "Leisure Services"),

    # ── Diversified ──────────────────────────────────────────────────────────
    "Conglomerates":                    ("Diversified", "Diversified"),
    "Diversified":                      ("Diversified", "Diversified"),

    # ── Fast Moving Consumer Goods ───────────────────────────────────────────
    "Agro Products":                    ("Fast Moving Consumer Goods", "Agricultural Food & other Products"),
    "Alcoholic Beverages":              ("Fast Moving Consumer Goods", "Beverages"),
    "Fast Moving Consumer Goods":       ("Fast Moving Consumer Goods", "Diversified FMCG"),
    "FMCG - Foods":                     ("Fast Moving Consumer Goods", "Food Products"),
    "FMCG - Household Products":        ("Fast Moving Consumer Goods", "Household Products"),
    "FMCG - Personal Products":         ("Fast Moving Consumer Goods", "Personal Products"),
    "FMCG - Tobacco":                   ("Fast Moving Consumer Goods", "Cigarettes & Tobacco Products"),
    "Packaged Foods & Meats":           ("Fast Moving Consumer Goods", "Food Products"),
    "Seeds":                            ("Fast Moving Consumer Goods", "Agricultural Food & other Products"),
    "Sugar":                            ("Fast Moving Consumer Goods", "Agricultural Food & other Products"),
    "Tea & Coffee":                     ("Fast Moving Consumer Goods", "Agricultural Food & other Products"),

    # ── Financial Services ───────────────────────────────────────────────────
    "Asset Management":                 ("Financial Services", "Capital Markets"),
    "Consumer Finance":                 ("Financial Services", "Finance"),
    "Diversified Financials":           ("Financial Services", "Finance"),
    "Financial Services":               ("Financial Services", "Finance"),
    "Home Financing":                   ("Financial Services", "Finance"),
    "Insurance":                        ("Financial Services", "Insurance"),
    "Investment Banking & Brokerage":   ("Financial Services", "Capital Markets"),
    "Payment Infrastructure":           ("Financial Services", "Financial Technology (Fintech)"),
    "Private Banks":                    ("Financial Services", "Banks"),
    "Public Banks":                     ("Financial Services", "Banks"),
    "Specialized Finance":              ("Financial Services", "Finance"),
    "Stock Exchanges & Ratings":        ("Financial Services", "Capital Markets"),

    # ── Forest Materials ─────────────────────────────────────────────────────
    "Forest Materials":                 ("Forest Materials", "Paper, Forest & Jute Products"),
    "Paper Products":                   ("Forest Materials", "Paper, Forest & Jute Products"),
    "Wood Products":                    ("Forest Materials", "Paper, Forest & Jute Products"),

    # ── Healthcare ───────────────────────────────────────────────────────────
    "Biotechnology":                    ("Healthcare", "Pharmaceuticals & Biotechnology"),
    "Health Care Equipment & Supplies": ("Healthcare", "Healthcare Equipment & Supplies"),
    "Healthcare":                       ("Healthcare", "Healthcare Services"),
    "Healthcare Services":              ("Healthcare", "Healthcare Services"),
    "Hospitals & Diagnostic Centres":   ("Healthcare", "Healthcare Services"),
    "Labs & Life Sciences Services":    ("Healthcare", "Healthcare Services"),
    "Pharmaceuticals":                  ("Healthcare", "Pharmaceuticals & Biotechnology"),

    # ── Information Technology ───────────────────────────────────────────────
    "Communication & Networking":       ("Information Technology", "IT - Hardware"),
    "Information Technology":           ("Information Technology", "IT - Software"),
    "IT Services & Consulting":         ("Information Technology", "IT - Software"),
    "Online Services":                  ("Information Technology", "IT - Services"),
    "Outsourced services":              ("Information Technology", "IT - Services"),
    "Software Services":                ("Information Technology", "IT - Software"),
    "Technology Hardware":              ("Information Technology", "IT - Hardware"),

    # ── Media, Entertainment & Publication ───────────────────────────────────
    "Advertising":                      ("Media, Entertainment & Publication", "Media"),
    "Animation":                        ("Media, Entertainment & Publication", "Entertainment"),
    "Cable & D2H":                      ("Media, Entertainment & Publication", "Media"),
    "Media & Entertainment":            ("Media, Entertainment & Publication", "Entertainment"),
    "Media Entertainment & Publication":("Media, Entertainment & Publication", "Entertainment"),
    "Movies & TV Serials":              ("Media, Entertainment & Publication", "Entertainment"),
    "Publishing":                       ("Media, Entertainment & Publication", "Printing & Publication"),
    "Radio":                            ("Media, Entertainment & Publication", "Media"),
    "TV Channels & Broadcasters":       ("Media, Entertainment & Publication", "Media"),

    # ── Metals & Mining ──────────────────────────────────────────────────────
    "Iron & Steel":                     ("Metals & Mining", "Ferrous Metals"),
    "Metals & Mining":                  ("Metals & Mining", "Diversified Metals"),
    "Metals - Aluminium":               ("Metals & Mining", "Non-Ferrous Metals"),
    "Metals - Coke":                    ("Metals & Mining", "Ferrous Metals"),
    "Metals - Copper":                  ("Metals & Mining", "Non-Ferrous Metals"),
    "Metals - Diversified":             ("Metals & Mining", "Diversified Metals"),
    "Mining - Coal":                    ("Oil, Gas & Consumable Fuels", "Consumable Fuels"),
    "Mining - Diversified":             ("Metals & Mining", "Minerals & Mining"),

    # ── Oil, Gas & Consumable Fuels ──────────────────────────────────────────
    "Gas Distribution":                 ("Oil, Gas & Consumable Fuels", "Gas"),
    "Oil & Gas":                        ("Oil, Gas & Consumable Fuels", "Oil"),
    "Oil & Gas - Equipment & Services": ("Oil, Gas & Consumable Fuels", "Oil"),
    "Oil & Gas - Exploration & Production": ("Oil, Gas & Consumable Fuels", "Oil"),
    "Oil & Gas - Refining & Marketing": ("Oil, Gas & Consumable Fuels", "Petroleum Products"),
    "Oil Gas & Consumable Fuels":       ("Oil, Gas & Consumable Fuels", "Oil"),

    # ── Power ────────────────────────────────────────────────────────────────
    "Power":                            ("Power", "Power Generation"),
    "Power Generation":                 ("Power", "Power Generation"),
    "Power Infrastructure":             ("Power", "Power"),
    "Power Trading & Consultancy":      ("Power", "Power"),
    "Power Transmission & Distribution":("Power", "Power"),
    "Renewable Energy":                 ("Power", "Power Generation"),

    # ── Realty ───────────────────────────────────────────────────────────────
    "Real Estate":                      ("Realty", "Realty"),
    "Realty":                           ("Realty", "Realty"),

    # ── Services ─────────────────────────────────────────────────────────────
    "Business Support Services":        ("Services", "Commercial Services & Supplies"),
    "Commodities Trading":              ("Services", "Commercial Services & Supplies"),
    "Dredging":                         ("Services", "Engineering Services"),
    "Employment Services":              ("Services", "Commercial Services & Supplies"),
    "Environmental Services":           ("Services", "Commercial Services & Supplies"),
    "Infrastructure":                   ("Services", "Transport Infrastructure"),
    "Logistics":                        ("Services", "Transport Services"),
    "Roads":                            ("Services", "Transport Infrastructure"),
    "Services":                         ("Services", "Commercial Services & Supplies"),

    # ── Telecommunication ────────────────────────────────────────────────────
    "Telecommunication":                ("Telecommunication", "Telecom - Services"),
    "Telecom Equipments":               ("Telecommunication", "Telecom - Equipment & Accessories"),
    "Telecom Infrastructure":           ("Telecommunication", "Telecom - Services"),
    "Telecom Services":                 ("Telecommunication", "Telecom - Services"),

    # ── Textiles ─────────────────────────────────────────────────────────────
    "Apparel & Accessories":            ("Textiles", "Textiles & Apparels"),
    "Textiles":                         ("Textiles", "Textiles & Apparels"),

    # ── Utilities ────────────────────────────────────────────────────────────
    "Water Management":                 ("Utilities", "Other Utilities"),
}

# ─────────────────────────────────────────────────────────────────────────────
#  INDUSTRY OVERRIDES
#  For cases where the *current industry* value gives us more precision than
#  the sector alone.  Key = current industry value.
# ─────────────────────────────────────────────────────────────────────────────
INDUSTRY_OVERRIDE = {
    # Financial Services sub-classifications
    "NBFC":                     ("Financial Services", "Finance"),
    "Banks — Private Sector":   ("Financial Services", "Banks"),
    "Banks — Public Sector":    ("Financial Services", "Banks"),
    "Banks":                    ("Financial Services", "Banks"),
    "Asset Management":         ("Financial Services", "Capital Markets"),
    "Broking":                  ("Financial Services", "Capital Markets"),
    "Life Insurance":           ("Financial Services", "Insurance"),
    "General Insurance":        ("Financial Services", "Insurance"),
    "Insurance":                ("Financial Services", "Insurance"),
    "Housing Finance":          ("Financial Services", "Finance"),
    "Stock Exchange":           ("Financial Services", "Capital Markets"),
    "Commodity Exchange":       ("Financial Services", "Capital Markets"),
    "Credit Cards":             ("Financial Services", "Finance"),
    "Insurance Intermediaries": ("Financial Services", "Insurance"),
    "Health Insurance":         ("Financial Services", "Insurance"),
    "Depository":               ("Financial Services", "Capital Markets"),

    # Oil & Gas sub-classifications
    "Oil Refining & Marketing": ("Oil, Gas & Consumable Fuels", "Petroleum Products"),
    "Gas Transmission":         ("Oil, Gas & Consumable Fuels", "Gas"),
    "City Gas Distribution":    ("Oil, Gas & Consumable Fuels", "Gas"),
    "Crude Oil & Natural Gas":  ("Oil, Gas & Consumable Fuels", "Oil"),
    "Integrated Oil & Gas":     ("Oil, Gas & Consumable Fuels", "Oil"),
    "Lubricants":               ("Oil, Gas & Consumable Fuels", "Petroleum Products"),
    "LNG Terminals":            ("Oil, Gas & Consumable Fuels", "Gas"),

    # Power sub-classifications
    "Hydropower":               ("Power", "Power Generation"),
    "Wind Energy":              ("Power", "Power Generation"),
    "Integrated Power":         ("Power", "Power"),
    "Power Transmission":       ("Power", "Power"),

    # Auto sub-classifications
    "Tyres":                    ("Automobile and Auto Components", "Auto Components"),
    "Wiring Harness & Components": ("Automobile and Auto Components", "Auto Components"),
    "Auto Ancillaries":         ("Automobile and Auto Components", "Auto Components"),
    "Passenger Vehicles":       ("Automobile and Auto Components", "Automobiles"),
    "Commercial Vehicles":      ("Automobile and Auto Components", "Automobiles"),
    "Two Wheelers & Commercial Vehicles": ("Automobile and Auto Components", "Automobiles"),
    "Utility Vehicles & Tractors": ("Automobile and Auto Components", "Automobiles"),
    "Commercial & Passenger Vehicles": ("Automobile and Auto Components", "Automobiles"),

    # Metals sub-classifications
    "Steel":                    ("Metals & Mining", "Ferrous Metals"),
    "Steel Pipes & Tubes":      ("Metals & Mining", "Ferrous Metals"),
    "Aluminium":                ("Metals & Mining", "Non-Ferrous Metals"),
    "Copper":                   ("Metals & Mining", "Non-Ferrous Metals"),
    "Iron Ore Pellets":         ("Metals & Mining", "Ferrous Metals"),
    "Coal Mining":              ("Oil, Gas & Consumable Fuels", "Consumable Fuels"),
    "Iron Ore Mining":          ("Metals & Mining", "Minerals & Mining"),
    "Manganese Ore":            ("Metals & Mining", "Minerals & Mining"),
    "Non-Ferrous Metals":       ("Metals & Mining", "Non-Ferrous Metals"),
    "Mining":                   ("Metals & Mining", "Minerals & Mining"),
    "Diversified Metals":       ("Metals & Mining", "Diversified Metals"),

    # Healthcare sub-classifications
    "Hospitals":                ("Healthcare", "Healthcare Services"),
    "Diagnostics":              ("Healthcare", "Healthcare Services"),

    # IT sub-classifications
    "Internet & E-Commerce":    ("Information Technology", "IT - Services"),

    # FMCG sub-classifications
    "Food & Beverages":         ("Fast Moving Consumer Goods", "Food Products"),
    "Personal Care":            ("Fast Moving Consumer Goods", "Personal Products"),
    "Cigarettes & Tobacco":     ("Fast Moving Consumer Goods", "Cigarettes & Tobacco Products"),
    "Food — Rice":              ("Fast Moving Consumer Goods", "Agricultural Food & other Products"),
    "Dairy Products":           ("Fast Moving Consumer Goods", "Food Products"),
    "Beverages":                ("Fast Moving Consumer Goods", "Beverages"),
    "Diversified FMCG":         ("Fast Moving Consumer Goods", "Diversified FMCG"),

    # Media sub-classifications
    "Media":                    ("Media, Entertainment & Publication", "Media"),
    "Broadcasting":             ("Media, Entertainment & Publication", "Media"),
    "Cable TV":                 ("Media, Entertainment & Publication", "Media"),
    "Print Media":              ("Media, Entertainment & Publication", "Printing & Publication"),
    "Multiplex Cinemas":        ("Media, Entertainment & Publication", "Entertainment"),

    # Consumer Services sub-classifications
    "Hotels":                   ("Consumer Services", "Leisure Services"),
    "E-Commerce Retail":        ("Consumer Services", "Retailing"),
    "Food Delivery":            ("Consumer Services", "Retailing"),
    "Retail":                   ("Consumer Services", "Retailing"),
    "Supermarkets":             ("Consumer Services", "Retailing"),
    "Apparel Retail":           ("Consumer Services", "Retailing"),
    "Airlines":                 ("Services", "Transport Services"),

    # Services sub-classifications
    "Logistics":                ("Services", "Transport Services"),
    "Roads & Highways":         ("Services", "Transport Infrastructure"),
    "Ports & Logistics":        ("Services", "Transport Infrastructure"),
    "Courier & Logistics":      ("Services", "Transport Services"),
    "Rail Logistics":           ("Services", "Transport Services"),
    "Diversified Infrastructure": ("Services", "Transport Infrastructure"),

    # Telecom sub-classifications
    "Integrated Telecom":       ("Telecommunication", "Telecom - Services"),
    "Telecom Equipment":        ("Telecommunication", "Telecom - Equipment & Accessories"),
    "Optical Fibre":            ("Telecommunication", "Telecom - Equipment & Accessories"),
    "Data Communication Services": ("Telecommunication", "Telecom - Services"),

    # Realty sub-classifications
    "Real Estate":              ("Realty", "Realty"),
    "Real Estate Development":  ("Realty", "Realty"),
    "Government Real Estate":   ("Realty", "Realty"),
    "Malls & Real Estate":      ("Realty", "Realty"),
}

# ─────────────────────────────────────────────────────────────────────────────
#  MANUAL OVERRIDES  (specific symbols with wrong classifications)
# ─────────────────────────────────────────────────────────────────────────────
MANUAL_OVERRIDES = {
    # Misclassified as banks
    "BI":          ("Healthcare", "Healthcare Equipment & Supplies"),  # Bilcare — pharma packaging
    "ABAN":        ("Oil, Gas & Consumable Fuels", "Oil"),             # Aban Offshore — offshore drilling
    "MERCANTILE":  ("Diversified", "Diversified"),                     # Mercantile Ventures — diversified holdings
}


def resolve(symbol: str, cur_sector: str, cur_industry: str):
    """Return (new_sector, new_industry) for a company."""
    # 1. Manual override takes top priority
    if symbol in MANUAL_OVERRIDES:
        return MANUAL_OVERRIDES[symbol]

    # 2. Industry-level override (more specific than sector)
    if cur_industry and cur_industry in INDUSTRY_OVERRIDE:
        return INDUSTRY_OVERRIDE[cur_industry]

    # 3. Sector-level mapping
    if cur_sector and cur_sector in SECTOR_MAP:
        return SECTOR_MAP[cur_sector]

    # 4. No mapping found — keep as-is
    return (cur_sector, cur_industry)


def run(db_path: str, apply: bool, label: str):
    import duckdb
    con = duckdb.connect(db_path, read_only=(not apply))
    rows = con.execute(
        "SELECT symbol, sector, industry FROM companies ORDER BY symbol"
    ).fetchall()

    changes = []
    unmapped = []
    for sym, sec, ind in rows:
        new_sec, new_ind = resolve(sym, sec or "", ind or "")
        if new_sec != sec or new_ind != ind:
            changes.append((sym, sec, ind, new_sec, new_ind))
        elif sec and sec not in SECTOR_MAP and sym not in MANUAL_OVERRIDES:
            if ind not in INDUSTRY_OVERRIDE:
                unmapped.append((sym, sec, ind))

    print(f"\n{'='*60}")
    print(f"  {label}")
    print(f"{'='*60}")
    print(f"  Total companies : {len(rows)}")
    print(f"  Changes pending : {len(changes)}")
    print(f"  Unmapped sectors: {len(unmapped)}")

    if unmapped:
        print(f"\n  ⚠️  Unmapped (will be left unchanged):")
        for s, sec, ind in unmapped[:20]:
            print(f"     {s:20s}  sector={sec!r:40s}  industry={ind!r}")
        if len(unmapped) > 20:
            print(f"     ... and {len(unmapped)-20} more")

    if apply:
        print(f"\n  Applying {len(changes)} updates...")
        for sym, old_sec, old_ind, new_sec, new_ind in changes:
            con.execute(
                "UPDATE companies SET sector=?, industry=? WHERE symbol=?",
                [new_sec, new_ind, sym]
            )
        print(f"  ✅  Done.")

        # Print final stats
        sector_counts = con.execute(
            "SELECT sector, COUNT(*) FROM companies GROUP BY sector ORDER BY COUNT(*) DESC"
        ).fetchall()
        print(f"\n  Final sector distribution ({len(sector_counts)} distinct sectors):")
        for sec, cnt in sector_counts:
            print(f"    {cnt:5d}  {sec}")
    else:
        print(f"\n  (Dry-run — pass --apply to write changes)")
        print(f"\n  Sample changes (first 20):")
        for sym, old_sec, old_ind, new_sec, new_ind in changes[:20]:
            print(f"    {sym:20s}  {old_sec!r:35s} → {new_sec!r}")
            if old_ind != new_ind:
                print(f"    {'':20s}  {old_ind!r:35s} → {new_ind!r}")

    con.close()
    return changes


def run_motherduck(changes: list, apply: bool):
    """Push the same set of changes to MotherDuck."""
    env_file = Path(__file__).parent / "era-server" / ".env"
    if env_file.exists():
        with open(env_file) as f:
            for line in f:
                line = line.strip()
                if not line or line.startswith("#") or "=" not in line:
                    continue
                k, _, v = line.partition("=")
                k = k.strip(); v = v.strip().strip('"').strip("'")
                if k and k not in os.environ:
                    os.environ[k] = v

    token = os.getenv("MOTHERDUCK_TOKEN", "").strip()
    db    = os.getenv("MOTHERDUCK_DB", "india_market").strip()
    if not token:
        print("  ❌  MOTHERDUCK_TOKEN not found — skipping MotherDuck")
        return

    os.environ["motherduck_token"] = token
    import duckdb
    print(f"\n{'='*60}")
    print(f"  MotherDuck: md:{db}")
    print(f"{'='*60}")

    con = duckdb.connect(f"md:{db}")
    if apply:
        print(f"  Applying {len(changes)} updates to MotherDuck...")
        for sym, old_sec, old_ind, new_sec, new_ind in changes:
            con.execute(
                "UPDATE companies SET sector=?, industry=? WHERE symbol=?",
                [new_sec, new_ind, sym]
            )
        print(f"  ✅  MotherDuck updated.")
    else:
        print(f"  (Dry-run — MotherDuck not modified)")
    con.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--apply",       action="store_true", help="Write changes (default: dry-run)")
    parser.add_argument("--motherduck",  action="store_true", help="Also update MotherDuck")
    args = parser.parse_args()

    local_db = Path(__file__).parent.parent / "india_market.duckdb"
    if not local_db.exists():
        sys.exit(f"❌  Local DB not found: {local_db}")

    import duckdb
    changes = run(str(local_db), apply=args.apply, label=f"Local DB: {local_db.name}")

    if args.motherduck:
        run_motherduck(changes, apply=args.apply)

    if not args.apply:
        print("\n  Run with --apply to write changes, --apply --motherduck for both DBs.\n")
