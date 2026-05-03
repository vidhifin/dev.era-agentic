"""
populate_sectors.py — Populate sector + industry in the companies table.

Two-pass approach:
  Pass 1: known-symbol overrides (Nifty 500 + common NSE names)
  Pass 2: company_name keyword inference for everything else

Run once (idempotent — safe to re-run):
    python3 era-agentic/populate_sectors.py

Stop stock_server / main.py first so DuckDB write lock is free.
"""

import os
import re
import sys

DB_CANDIDATES = [
    os.path.join(os.path.dirname(__file__), "..", "india_market.duckdb"),  # ERA/
    os.path.join(os.path.dirname(__file__), "india_market.duckdb"),        # era-agentic/
]


def find_db():
    for c in DB_CANDIDATES:
        p = os.path.normpath(c)
        if os.path.exists(p) and os.path.getsize(p) > 1_000_000:
            return p
    return None


# ── Pass 1: symbol → (sector, industry) overrides ────────────────────────────
SYMBOL_MAP: dict[str, tuple[str, str]] = {
    # ── Information Technology ────────────────────────────────────────
    "TCS":         ("Information Technology", "IT Services & Consulting"),
    "INFY":        ("Information Technology", "IT Services & Consulting"),
    "WIPRO":       ("Information Technology", "IT Services & Consulting"),
    "HCLTECH":     ("Information Technology", "IT Services & Consulting"),
    "TECHM":       ("Information Technology", "IT Services & Consulting"),
    "LTIM":        ("Information Technology", "IT Services & Consulting"),
    "MPHASIS":     ("Information Technology", "IT Services & Consulting"),
    "PERSISTENT":  ("Information Technology", "IT Services & Consulting"),
    "COFORGE":     ("Information Technology", "IT Services & Consulting"),
    "KPITTECH":    ("Information Technology", "IT Services & Consulting"),
    "LTTS":        ("Information Technology", "IT Services & Consulting"),
    "OFSS":        ("Information Technology", "IT Services & Consulting"),
    "HEXAWARE":    ("Information Technology", "IT Services & Consulting"),
    "NIITTECH":    ("Information Technology", "IT Services & Consulting"),
    "MINDTREE":    ("Information Technology", "IT Services & Consulting"),
    "CYIENT":      ("Information Technology", "IT Services & Consulting"),
    "TATAELXSI":   ("Information Technology", "IT Services & Consulting"),
    "MASTEK":      ("Information Technology", "IT Services & Consulting"),
    "ZENSARTECH":  ("Information Technology", "IT Services & Consulting"),
    "ROUTE":       ("Information Technology", "IT Services & Consulting"),
    "ECLERX":      ("Information Technology", "IT Services & Consulting"),
    "RATEGAIN":    ("Information Technology", "IT Services & Consulting"),
    "HAPPSTMNDS":  ("Information Technology", "IT Services & Consulting"),
    "SONACOMS":    ("Information Technology", "IT Services & Consulting"),
    "FSL":         ("Information Technology", "IT Services & Consulting"),
    "BSOFT":       ("Information Technology", "IT Services & Consulting"),
    "NAUKRI":      ("Information Technology", "Internet & E-Commerce"),
    "ZOMATO":      ("Consumer Services", "Food Delivery"),
    "SWIGGY":      ("Consumer Services", "Food Delivery"),
    "NYKAA":       ("Consumer Services", "E-Commerce Retail"),
    "POLICYBZR":   ("Financial Services", "Insurance Intermediaries"),

    # ── Financial Services — Banks ─────────────────────────────────────
    "HDFCBANK":    ("Financial Services", "Banks — Private Sector"),
    "ICICIBANK":   ("Financial Services", "Banks — Private Sector"),
    "KOTAKBANK":   ("Financial Services", "Banks — Private Sector"),
    "AXISBANK":    ("Financial Services", "Banks — Private Sector"),
    "INDUSINDBK":  ("Financial Services", "Banks — Private Sector"),
    "BANDHANBNK":  ("Financial Services", "Banks — Private Sector"),
    "FEDERALBNK":  ("Financial Services", "Banks — Private Sector"),
    "IDFCFIRSTB":  ("Financial Services", "Banks — Private Sector"),
    "KTKBANK":     ("Financial Services", "Banks — Private Sector"),
    "RBLBANK":     ("Financial Services", "Banks — Private Sector"),
    "YESBANK":     ("Financial Services", "Banks — Private Sector"),
    "DCBBANK":     ("Financial Services", "Banks — Private Sector"),
    "CUB":         ("Financial Services", "Banks — Private Sector"),
    "SOUTHBANK":   ("Financial Services", "Banks — Private Sector"),
    "KARURVYSYA":  ("Financial Services", "Banks — Private Sector"),
    "LAKSHVILAS":  ("Financial Services", "Banks — Private Sector"),
    "SBIN":        ("Financial Services", "Banks — Public Sector"),
    "PNB":         ("Financial Services", "Banks — Public Sector"),
    "BANKBARODA":  ("Financial Services", "Banks — Public Sector"),
    "CANBK":       ("Financial Services", "Banks — Public Sector"),
    "UNIONBANK":   ("Financial Services", "Banks — Public Sector"),
    "INDIANB":     ("Financial Services", "Banks — Public Sector"),
    "IOB":         ("Financial Services", "Banks — Public Sector"),
    "CENTRALBK":   ("Financial Services", "Banks — Public Sector"),
    "BANKINDIA":   ("Financial Services", "Banks — Public Sector"),
    "MAHABANK":    ("Financial Services", "Banks — Public Sector"),
    "UCOBANK":     ("Financial Services", "Banks — Public Sector"),
    "J&KBANK":     ("Financial Services", "Banks — Public Sector"),
    # NBFCs / Financial
    "BAJFINANCE":  ("Financial Services", "NBFC"),
    "BAJAJFINSV":  ("Financial Services", "NBFC"),
    "CHOLAFIN":    ("Financial Services", "NBFC"),
    "MUTHOOTFIN":  ("Financial Services", "NBFC"),
    "SBICARD":     ("Financial Services", "Credit Cards"),
    "HDFCAMC":     ("Financial Services", "Asset Management"),
    "NIPPONLIFE":  ("Financial Services", "Asset Management"),
    "ABCAPITAL":   ("Financial Services", "NBFC"),
    "M&MFIN":      ("Financial Services", "NBFC"),
    "LTFH":        ("Financial Services", "NBFC"),
    "POWERFIN":    ("Financial Services", "NBFC"),
    "RECLTD":      ("Financial Services", "NBFC"),
    "IRFC":        ("Financial Services", "NBFC"),
    "PFC":         ("Financial Services", "NBFC"),
    "SUNDARMFIN":  ("Financial Services", "NBFC"),
    "SHRIRAMFIN":  ("Financial Services", "NBFC"),
    "LICHSGFIN":   ("Financial Services", "Housing Finance"),
    "CANFINHOME":  ("Financial Services", "Housing Finance"),
    "AAVAS":       ("Financial Services", "Housing Finance"),
    "HOMEFIRST":   ("Financial Services", "Housing Finance"),
    # Insurance
    "SBILIFE":     ("Financial Services", "Life Insurance"),
    "HDFCLIFE":    ("Financial Services", "Life Insurance"),
    "ICICIPRULI":  ("Financial Services", "Life Insurance"),
    "LICI":        ("Financial Services", "Life Insurance"),
    "MAXLIFE":     ("Financial Services", "Life Insurance"),
    "ICICIGI":     ("Financial Services", "General Insurance"),
    "NIACL":       ("Financial Services", "General Insurance"),
    "STARHEALTH":  ("Financial Services", "Health Insurance"),
    # Capital Markets / Exchanges
    "BSE":         ("Financial Services", "Stock Exchange"),
    "MCX":         ("Financial Services", "Commodity Exchange"),
    "CDSL":        ("Financial Services", "Depository"),
    "ANGELONE":    ("Financial Services", "Broking"),
    "MOTILALOFS":  ("Financial Services", "Broking"),
    "IIFL":        ("Financial Services", "Broking"),
    "5PAISA":      ("Financial Services", "Broking"),

    # ── Pharmaceuticals ───────────────────────────────────────────────
    "SUNPHARMA":   ("Pharmaceuticals", "Pharmaceuticals"),
    "DRREDDY":     ("Pharmaceuticals", "Pharmaceuticals"),
    "CIPLA":       ("Pharmaceuticals", "Pharmaceuticals"),
    "DIVISLAB":    ("Pharmaceuticals", "Pharmaceuticals"),
    "BIOCON":      ("Pharmaceuticals", "Biotechnology"),
    "ALKEM":       ("Pharmaceuticals", "Pharmaceuticals"),
    "LUPIN":       ("Pharmaceuticals", "Pharmaceuticals"),
    "AUROPHARMA":  ("Pharmaceuticals", "Pharmaceuticals"),
    "GLAND":       ("Pharmaceuticals", "Pharmaceuticals"),
    "IPCALAB":     ("Pharmaceuticals", "Pharmaceuticals"),
    "TORNTPHARM":  ("Pharmaceuticals", "Pharmaceuticals"),
    "ABBOTINDIA":  ("Pharmaceuticals", "Pharmaceuticals"),
    "PFIZER":      ("Pharmaceuticals", "Pharmaceuticals"),
    "GLAXO":       ("Pharmaceuticals", "Pharmaceuticals"),
    "SANOFI":      ("Pharmaceuticals", "Pharmaceuticals"),
    "NATCOPHARMA": ("Pharmaceuticals", "Pharmaceuticals"),
    "AJANTPHARM":  ("Pharmaceuticals", "Pharmaceuticals"),
    "JBCHEPHARM":  ("Pharmaceuticals", "Pharmaceuticals"),
    "GRANULES":    ("Pharmaceuticals", "Pharmaceuticals"),
    "LAURUSLABS":  ("Pharmaceuticals", "Pharmaceuticals"),
    "SOLARA":      ("Pharmaceuticals", "Pharmaceuticals"),
    "ERIS":        ("Pharmaceuticals", "Pharmaceuticals"),
    "SUVEN":       ("Pharmaceuticals", "Pharmaceuticals"),
    "APLLTD":      ("Pharmaceuticals", "Pharmaceuticals"),
    "SEQUENT":     ("Pharmaceuticals", "Animal Health"),
    "STRIDES":     ("Pharmaceuticals", "Pharmaceuticals"),
    "DIVI":        ("Pharmaceuticals", "Active Pharma Ingredients"),
    # Diagnostics / Healthcare Services
    "MAXHEALTH":   ("Healthcare Services", "Hospitals"),
    "APOLLOHOSP":  ("Healthcare Services", "Hospitals"),
    "FORTIS":      ("Healthcare Services", "Hospitals"),
    "NH":          ("Healthcare Services", "Hospitals"),
    "KIMS":        ("Healthcare Services", "Hospitals"),
    "RAINBOW":     ("Healthcare Services", "Hospitals"),
    "METROPOLIS":  ("Healthcare Services", "Diagnostics"),
    "LALPATHLAB":  ("Healthcare Services", "Diagnostics"),
    "THYROCARE":   ("Healthcare Services", "Diagnostics"),
    "KRSNAA":      ("Healthcare Services", "Diagnostics"),
    "SUVENPHARMA": ("Pharmaceuticals", "Pharmaceuticals"),

    # ── FMCG / Consumer Staples ───────────────────────────────────────
    "HINDUNILVR":  ("Fast Moving Consumer Goods", "Personal Care"),
    "NESTLEIND":   ("Fast Moving Consumer Goods", "Food & Beverages"),
    "BRITANNIA":   ("Fast Moving Consumer Goods", "Food & Beverages"),
    "DABUR":       ("Fast Moving Consumer Goods", "Personal Care"),
    "MARICO":      ("Fast Moving Consumer Goods", "Personal Care"),
    "COLPAL":      ("Fast Moving Consumer Goods", "Personal Care"),
    "GODREJCP":    ("Fast Moving Consumer Goods", "Personal Care"),
    "ITC":         ("Fast Moving Consumer Goods", "Cigarettes & Tobacco"),
    "EMAMILTD":    ("Fast Moving Consumer Goods", "Personal Care"),
    "VBL":         ("Fast Moving Consumer Goods", "Beverages"),
    "TATACONSUM":  ("Fast Moving Consumer Goods", "Food & Beverages"),
    "GODREJIND":   ("Fast Moving Consumer Goods", "Diversified FMCG"),
    "JYOTHYLAB":   ("Fast Moving Consumer Goods", "Personal Care"),
    "BAJAJCON":    ("Fast Moving Consumer Goods", "Personal Care"),
    "PGHH":        ("Fast Moving Consumer Goods", "Personal Care"),
    "HATSUN":      ("Fast Moving Consumer Goods", "Dairy Products"),
    "HERITAGE":    ("Fast Moving Consumer Goods", "Dairy Products"),
    "KRBL":        ("Fast Moving Consumer Goods", "Food — Rice"),
    "MCCLEODRUS":  ("Fast Moving Consumer Goods", "Tea & Coffee"),
    "TATACOFFEE":  ("Fast Moving Consumer Goods", "Tea & Coffee"),

    # ── Automobile & Auto Components ──────────────────────────────────
    "MARUTI":      ("Automobile", "Passenger Vehicles"),
    "TATAMOTORS":  ("Automobile", "Commercial & Passenger Vehicles"),
    "M&M":         ("Automobile", "Utility Vehicles & Tractors"),
    "BAJAJ-AUTO":  ("Automobile", "Two Wheelers"),
    "HEROMOTOCO":  ("Automobile", "Two Wheelers"),
    "TVSMOTORS":   ("Automobile", "Two Wheelers"),
    "EICHERMOT":   ("Automobile", "Two Wheelers & Commercial Vehicles"),
    "ASHOKLEY":    ("Automobile", "Commercial Vehicles"),
    "TVSMOTOR":    ("Automobile", "Two Wheelers"),
    "MRF":         ("Auto Components", "Tyres"),
    "APOLLOTYRE":  ("Auto Components", "Tyres"),
    "CEATLTD":     ("Auto Components", "Tyres"),
    "BALKRISIND":  ("Auto Components", "Tyres"),
    "MOTHERSON":   ("Auto Components", "Wiring Harness & Components"),
    "BOSCHLTD":    ("Auto Components", "Auto Ancillaries"),
    "EXIDEIND":    ("Auto Components", "Batteries"),
    "AMARAJABAT":  ("Auto Components", "Batteries"),
    "SUPRAJIT":    ("Auto Components", "Cables"),
    "ENDURANCE":   ("Auto Components", "Auto Ancillaries"),
    "CRAFTSMAN":   ("Auto Components", "Auto Ancillaries"),
    "SUNAUTOMOTI": ("Auto Components", "Auto Ancillaries"),
    "MINDAIND":    ("Auto Components", "Auto Ancillaries"),
    "UNO":         ("Auto Components", "Auto Ancillaries"),
    "JTLIND":      ("Auto Components", "Auto Ancillaries"),

    # ── Oil & Gas ─────────────────────────────────────────────────────
    "RELIANCE":    ("Oil & Gas", "Integrated Oil & Gas"),
    "ONGC":        ("Oil & Gas", "Crude Oil & Natural Gas"),
    "IOC":         ("Oil & Gas", "Oil Refining & Marketing"),
    "BPCL":        ("Oil & Gas", "Oil Refining & Marketing"),
    "HINDPETRO":   ("Oil & Gas", "Oil Refining & Marketing"),
    "GAIL":        ("Oil & Gas", "Gas Transmission"),
    "OIL":         ("Oil & Gas", "Crude Oil & Natural Gas"),
    "MGL":         ("Oil & Gas", "City Gas Distribution"),
    "IGL":         ("Oil & Gas", "City Gas Distribution"),
    "GSPL":        ("Oil & Gas", "Gas Transmission"),
    "PETRONET":    ("Oil & Gas", "LNG Terminals"),
    "CASTROLIND":  ("Oil & Gas", "Lubricants"),

    # ── Power / Utilities ─────────────────────────────────────────────
    "NTPC":        ("Power", "Power Generation"),
    "POWERGRID":   ("Power", "Power Transmission"),
    "ADANIGREEN":  ("Power", "Renewable Energy"),
    "ADANIPOWER":  ("Power", "Power Generation"),
    "TATAPOWER":   ("Power", "Integrated Power"),
    "CESC":        ("Power", "Integrated Power"),
    "TORNTPOWER":  ("Power", "Integrated Power"),
    "JSWENERGY":   ("Power", "Power Generation"),
    "NHPC":        ("Power", "Hydropower"),
    "SJVN":        ("Power", "Hydropower"),
    "INOXWIND":    ("Power", "Wind Energy"),
    "SUZLON":      ("Power", "Wind Energy"),
    "GREENKO":     ("Power", "Renewable Energy"),
    "RPOWER":      ("Power", "Power Generation"),
    "CUMMINSIND":  ("Capital Goods", "Engines & Power Equipment"),

    # ── Capital Goods / Industrials ───────────────────────────────────
    "LT":          ("Capital Goods", "Construction & Engineering"),
    "SIEMENS":     ("Capital Goods", "Industrial Automation"),
    "ABB":         ("Capital Goods", "Industrial Automation"),
    "BEL":         ("Capital Goods", "Defence Electronics"),
    "HAL":         ("Capital Goods", "Defence Aerospace"),
    "BHEL":        ("Capital Goods", "Heavy Electrical Equipment"),
    "THERMAX":     ("Capital Goods", "Industrial Boilers & Heat Exchange"),
    "GRINDWELL":   ("Capital Goods", "Grinding Wheels"),
    "AIAENG":      ("Capital Goods", "Mining & Mineral Equipment"),
    "CGPOWER":     ("Capital Goods", "Power Transformers"),
    "BHARAT":      ("Capital Goods", "Defence"),
    "MAZAGON":     ("Capital Goods", "Defence Shipbuilding"),
    "COCHINSHIP":  ("Capital Goods", "Shipbuilding"),
    "GARDENREACH": ("Capital Goods", "Defence Shipbuilding"),
    "POLONMED":    ("Capital Goods", "Medical Equipment"),
    "KENNAMETAL":  ("Capital Goods", "Cutting Tools"),
    "TIINDIA":     ("Capital Goods", "Precision Components"),
    "CRAFTSMAN":   ("Capital Goods", "Precision Engineering"),
    "KAYNES":      ("Capital Goods", "Electronics Manufacturing"),
    "DIXONTECH":   ("Consumer Durables", "Electronics Manufacturing"),
    "AMBER":       ("Consumer Durables", "Air Conditioner Components"),

    # ── Metals & Mining ───────────────────────────────────────────────
    "TATASTEEL":   ("Metals & Mining", "Steel"),
    "JSWSTEEL":    ("Metals & Mining", "Steel"),
    "HINDALCO":    ("Metals & Mining", "Aluminium"),
    "VEDL":        ("Metals & Mining", "Diversified Metals"),
    "COALINDIA":   ("Metals & Mining", "Coal Mining"),
    "NMDC":        ("Metals & Mining", "Iron Ore Mining"),
    "SAIL":        ("Metals & Mining", "Steel"),
    "NATIONALUM":  ("Metals & Mining", "Aluminium"),
    "JINDALSTEL":  ("Metals & Mining", "Steel"),
    "JSPL":        ("Metals & Mining", "Steel"),
    "WELCORP":     ("Metals & Mining", "Steel Pipes & Tubes"),
    "APL":         ("Metals & Mining", "Steel Pipes"),
    "RATNAMANI":   ("Metals & Mining", "Steel Pipes & Tubes"),
    "HINDCOPPER":  ("Metals & Mining", "Copper"),
    "HINDCOPPER":  ("Metals & Mining", "Copper"),
    "MOIL":        ("Metals & Mining", "Manganese Ore"),
    "KIOCL":       ("Metals & Mining", "Iron Ore Pellets"),

    # ── Cement ────────────────────────────────────────────────────────
    "ULTRACEMCO":  ("Cement", "Cement"),
    "SHREECEM":    ("Cement", "Cement"),
    "AMBUJACEM":   ("Cement", "Cement"),
    "ACC":         ("Cement", "Cement"),
    "DALMIACEM":   ("Cement", "Cement"),
    "RAMCOCEM":    ("Cement", "Cement"),
    "HEIDELBERG":  ("Cement", "Cement"),
    "JKCEMENT":    ("Cement", "Cement"),
    "NUVOCO":      ("Cement", "Cement"),
    "STARCEMENT":  ("Cement", "Cement"),
    "BIRLASOFT":   ("Information Technology", "IT Services & Consulting"),

    # ── Consumer Durables ─────────────────────────────────────────────
    "TITAN":       ("Consumer Durables", "Jewellery & Watches"),
    "VOLTAS":      ("Consumer Durables", "Air Conditioners"),
    "HAVELLS":     ("Consumer Durables", "Electrical Equipment"),
    "VGUARD":      ("Consumer Durables", "Electrical Appliances"),
    "CROMPTON":    ("Consumer Durables", "Electrical Appliances"),
    "SYMPHONY":    ("Consumer Durables", "Air Coolers"),
    "BLUESTAR":    ("Consumer Durables", "Air Conditioners"),
    "WHIRLPOOL":   ("Consumer Durables", "White Goods"),
    "KAJARIACER":  ("Consumer Durables", "Tiles & Sanitaryware"),
    "CERA":        ("Consumer Durables", "Tiles & Sanitaryware"),
    "HINDWAREAPP": ("Consumer Durables", "Tiles & Sanitaryware"),
    "BATAINDIA":   ("Consumer Durables", "Footwear"),
    "RELAXO":      ("Consumer Durables", "Footwear"),
    "VMART":       ("Consumer Services", "Retail"),

    # ── Telecom ───────────────────────────────────────────────────────
    "BHARTIARTL":  ("Telecommunication", "Integrated Telecom"),
    "IDEA":        ("Telecommunication", "Integrated Telecom"),
    "TATACOMM":    ("Telecommunication", "Data Communication Services"),
    "HFCL":        ("Telecommunication", "Telecom Equipment"),
    "STLTECH":     ("Telecommunication", "Optical Fibre"),
    "TEJASNET":    ("Telecommunication", "Telecom Equipment"),

    # ── Realty ────────────────────────────────────────────────────────
    "DLF":         ("Realty", "Real Estate Development"),
    "GODREJPROP":  ("Realty", "Real Estate Development"),
    "OBEROIRLTY":  ("Realty", "Real Estate Development"),
    "PRESTIGE":    ("Realty", "Real Estate Development"),
    "BRIGADE":     ("Realty", "Real Estate Development"),
    "PHOENIXLTD":  ("Realty", "Malls & Real Estate"),
    "SOBHA":       ("Realty", "Real Estate Development"),
    "SUNTECK":     ("Realty", "Real Estate Development"),
    "MAHADEV":     ("Realty", "Real Estate Development"),
    "MAHINDCIE":   ("Auto Components", "Forgings"),
    "NCLIND":      ("Realty", "Construction"),
    "NBCC":        ("Realty", "Government Real Estate"),

    # ── Chemicals ─────────────────────────────────────────────────────
    "PIDILITIND":  ("Chemicals", "Adhesives & Sealants"),
    "AARTIIND":    ("Chemicals", "Specialty Chemicals"),
    "DEEPAKNTR":   ("Chemicals", "Specialty Chemicals"),
    "VINATIORGA":  ("Chemicals", "Specialty Chemicals"),
    "NAVINFLUOR":  ("Chemicals", "Fluorochemicals"),
    "CLEAN":       ("Chemicals", "Specialty Chemicals"),
    "SUDARSCHEM":  ("Chemicals", "Specialty Chemicals"),
    "GALAXYSURF":  ("Chemicals", "Surfactants"),
    "FINEORG":     ("Chemicals", "Oleochemicals"),
    "NOCIL":       ("Chemicals", "Rubber Chemicals"),
    "ATUL":        ("Chemicals", "Specialty Chemicals"),
    "TATACHEM":    ("Chemicals", "Soda Ash & Chemicals"),
    "GHCL":        ("Chemicals", "Soda Ash"),
    "SRF":         ("Chemicals", "Fluoropolymers & Packaging Films"),
    "GUJARAT":     ("Chemicals", "Fluorochemicals"),
    "GUJFLUORO":   ("Chemicals", "Fluorochemicals"),
    "ROSSARI":     ("Chemicals", "Specialty Chemicals"),
    "GODREJAGRO":  ("Chemicals", "Agrochemicals"),
    "PIIND":       ("Chemicals", "Agrochemicals"),
    "RALLIS":      ("Chemicals", "Agrochemicals"),
    "DHANUKA":     ("Chemicals", "Agrochemicals"),
    "BAYER":       ("Chemicals", "Agrochemicals"),
    "COROMANDEL":  ("Chemicals", "Fertilisers"),
    "GNFC":        ("Chemicals", "Fertilisers"),
    "GSFC":        ("Chemicals", "Fertilisers"),
    "CHAMBAL":     ("Chemicals", "Fertilisers"),

    # ── Retail ────────────────────────────────────────────────────────
    "DMART":       ("Retailing", "Supermarkets"),
    "TRENT":       ("Retailing", "Apparel Retail"),
    "PVRINOX":     ("Consumer Services", "Multiplex Cinemas"),
    "INOXLEISUR":  ("Consumer Services", "Multiplex Cinemas"),

    # ── Media ─────────────────────────────────────────────────────────
    "ZEEL":        ("Media & Entertainment", "Broadcasting"),
    "SUNTV":       ("Media & Entertainment", "Broadcasting"),
    "NETWORK18":   ("Media & Entertainment", "Broadcasting"),
    "TV18BRDCST":  ("Media & Entertainment", "Broadcasting"),
    "JAGRAN":      ("Media & Entertainment", "Print Media"),
    "DBCORP":      ("Media & Entertainment", "Print Media"),
    "HATHWAY":     ("Media & Entertainment", "Cable TV"),
    "DEN":         ("Media & Entertainment", "Cable TV"),

    # ── Paints ────────────────────────────────────────────────────────
    "ASIANPAINT":  ("Paints", "Decorative Paints"),
    "BERGER":      ("Paints", "Decorative Paints"),
    "KANSAINER":   ("Paints", "Decorative Paints"),
    "INDIGO":      ("Paints", "Decorative Paints"),
    "AKZOINDIA":   ("Paints", "Decorative Paints"),

    # ── Infrastructure / Logistics ────────────────────────────────────
    "ADANIENT":    ("Infrastructure", "Diversified Infrastructure"),
    "ADANIPORTS":  ("Infrastructure", "Ports & Logistics"),
    "GMRINFRA":    ("Infrastructure", "Airports"),
    "IRB":         ("Infrastructure", "Roads & Highways"),
    "KNR":         ("Infrastructure", "Roads & Highways"),
    "NCC":         ("Infrastructure", "Construction"),
    "JKIL":        ("Infrastructure", "Construction"),
    "PNCINFRA":    ("Infrastructure", "Roads & Highways"),
    "CONCOR":      ("Infrastructure", "Rail Logistics"),
    "ALLCARGO":    ("Infrastructure", "Logistics"),
    "GATI":        ("Infrastructure", "Logistics"),
    "DELHIVERY":   ("Infrastructure", "Logistics"),
    "BLUEDART":    ("Infrastructure", "Courier & Logistics"),
    "APOLLOPIPES": ("Infrastructure", "Pipes"),
    "SUPREMEIND":  ("Chemicals", "Plastics"),

    # ── Hotels / Hospitality ──────────────────────────────────────────
    "INDHOTEL":    ("Consumer Services", "Hotels"),
    "EIHOTEL":     ("Consumer Services", "Hotels"),
    "LEMONTREE":   ("Consumer Services", "Hotels"),
    "CHALET":      ("Consumer Services", "Hotels"),
    "MAHINDRAHOLIDAY": ("Consumer Services", "Hotels"),

    # ── Aviation ──────────────────────────────────────────────────────
    "INDIGO":      ("Consumer Services", "Airlines"),
    "SPICEJET":    ("Consumer Services", "Airlines"),
    "AIRINDIA":    ("Consumer Services", "Airlines"),
}

# ── Pass 2: company_name keyword → (sector, industry) ────────────────────────
# Each entry: (regex_pattern, sector, industry)
# Patterns are applied to UPPER(company_name), first match wins
NAME_RULES: list[tuple[str, str, str]] = [
    # IT / Software
    (r'\b(TECHNOLOGIES|TECH\b|SOFTWARE|INFOTECH|INFOSYSTEMS|INFOTECH|DIGITECH|TECHNO)\b',
     "Information Technology", "IT Services & Consulting"),
    (r'\bSOLUTIONS\b.*(LIMITED|LTD)',
     "Information Technology", "IT Services & Consulting"),
    (r'\b(WIPRO|INFOSYS|HEXAWARE|MPHASIS|PERSISTENT|COFORGE|MASTEK|ZENSAR|BIRLASOFT)\b',
     "Information Technology", "IT Services & Consulting"),

    # Banks
    (r'\bBANK\b',  "Financial Services", "Banks"),

    # NBFC / Finance
    (r'\b(FINANCE|FINANCIAL|FINSERV|FINCORP|FINVEST|LEASING|LENDING)\b',
     "Financial Services", "NBFC"),
    (r'\b(INSURANCE|LIFE INSURANCE|GENERAL INSURANCE)\b',
     "Financial Services", "Insurance"),
    (r'\b(ASSET MANAGEMENT|AMC|MUTUAL FUND)\b',
     "Financial Services", "Asset Management"),
    (r'\b(HOUSING FINANCE|HOME FINANCE|MORTGAGE)\b',
     "Financial Services", "Housing Finance"),

    # Pharma / Biotech
    (r'\b(PHARMA|PHARMACEUTICAL|LABORATORIES|LAB\b|LABS\b|BIOMED|BIOTECH|BIOTECHNOLOGY|LIFESCIENCES|LIFE SCIENCES|FORMULATIONS|GENERICS|DRUGS?)\b',
     "Pharmaceuticals", "Pharmaceuticals"),
    (r'\b(HOSPITAL|HEALTHCARE|HEALTH CARE|DIAGNOSTIC|DIAGNOSTICS|CLINICS?|MEDICAL CENTRE)\b',
     "Healthcare Services", "Hospitals"),

    # FMCG
    (r'\b(FOODS?\b|BEVERAGES?|DAIRY|CONFECTIONERY|BISCUIT|SNACK|NUTRITION|AGRO FOOD|EDIBLE OIL)\b',
     "Fast Moving Consumer Goods", "Food & Beverages"),
    (r'\b(CONSUMER PRODUCTS|PERSONAL CARE|HYGIENE|SOAP|SHAMPOO|DETERGENT|COSMETICS?)\b',
     "Fast Moving Consumer Goods", "Personal Care"),
    (r'\b(TOBACCO|CIGARETTE)\b',
     "Fast Moving Consumer Goods", "Cigarettes & Tobacco"),

    # Auto
    (r'\b(AUTOMOBILES?|MOTORS?|AUTO COMPONENTS?|TRACTOR|VEHICLE)\b',
     "Automobile", "Automobile"),
    (r'\b(TYRES?|RUBBER|TUBE)\b',
     "Auto Components", "Tyres"),
    (r'\bBATTER(Y|IES)\b',
     "Auto Components", "Batteries"),

    # Oil & Gas / Energy
    (r'\b(PETROLEUM|REFINER(Y|IES)|PETROCHEMICAL|OIL\b|CRUDE)\b',
     "Oil & Gas", "Oil Refining & Marketing"),
    (r'\bGAS (AUTHORITY|DISTRIBUTION|TRANSMISSION|COMPANY)\b',
     "Oil & Gas", "Gas Distribution"),
    (r'\b(LUBRICANT|GREASE)\b',
     "Oil & Gas", "Lubricants"),

    # Power
    (r'\b(POWER\b|ENERGY\b|ELECTRICITY|SOLAR|WIND ENERGY|HYDRO POWER|THERMAL POWER)\b',
     "Power", "Power Generation"),

    # Capital Goods
    (r'\b(ENGINEERING\b|EQUIPMENT|BOILERS?|TURBINE|TRANSFORMER|SWITCHGEAR|COMPRESSOR|PUMPS?)\b',
     "Capital Goods", "Industrial Equipment"),
    (r'\b(DEFENCE|DEFENSE|ARMAMENT|ORDINANCE|ARMOUR)\b',
     "Capital Goods", "Defence"),

    # Metals
    (r'\b(STEEL|IRON|FERRO|SPONGE IRON|STAINLESS)\b',
     "Metals & Mining", "Steel"),
    (r'\b(ALUMINIUM|ALUMINUM)\b',
     "Metals & Mining", "Aluminium"),
    (r'\b(COPPER|ZINC|LEAD|NICKEL|TITANIUM|MANGANESE)\b',
     "Metals & Mining", "Non-Ferrous Metals"),
    (r'\b(COAL|MINING|MINES?|MINERAL|ORE)\b',
     "Metals & Mining", "Mining"),

    # Cement
    (r'\bCEMENT\b',  "Cement", "Cement"),

    # Chemicals
    (r'\b(CHEMICALS?|PETROCHEMICALS?|SPECIALTY CHEM|AGROCHEMICAL|FERTILISER|FERTILIZER|PESTICIDE|INSECTICIDE|HERBICIDE)\b',
     "Chemicals", "Specialty Chemicals"),
    (r'\bFLUOR(O|INE|OCHEMICAL)',
     "Chemicals", "Fluorochemicals"),
    (r'\bPAINT(S)?\b',
     "Paints", "Decorative Paints"),
    (r'\b(ADHESIVE|SEALANT)\b',
     "Chemicals", "Adhesives"),

    # Telecom
    (r'\b(TELECOM|TELECOMMUNICATIONS?|CELLULAR|BROADBAND|FIBER|FIBRE)\b',
     "Telecommunication", "Telecom Services"),

    # Realty
    (r'\b(REALT(Y|IES?)|REAL ESTATE|DEVELOPER|BUILDERS?|INFRASTRUCTURE|CONSTRUCTIONS?|HOUSING)\b',
     "Realty", "Real Estate"),

    # Retail
    (r'\b(RETAIL|SUPERMARKET|HYPERMARKET|DEPARTMENTAL STORE)\b',
     "Retailing", "Retail"),

    # Textiles
    (r'\b(TEXTILE|YARN|FABRIC|SPINNING|WEAVING|GARMENT|APPAREL|DENIM|POLYESTER|NYLON|FIBRE)\b',
     "Textiles", "Textiles"),

    # Media
    (r'\b(MEDIA|BROADCAST|TELEVISION|ENTERTAINMENT|FILM|MOVIES?|NETWORK|PUBLISHING|PRESS)\b',
     "Media & Entertainment", "Media"),

    # Logistics
    (r'\b(LOGISTICS?|COURIER|CARGO|SHIPPING|WAREHOUSING|FREIGHT|PORT\b)\b',
     "Infrastructure", "Logistics"),

    # Hotels / Hospitality
    (r'\b(HOTEL|RESORT|HOSPITALITY|LEISURE)\b',
     "Consumer Services", "Hotels"),

    # Aviation
    (r'\b(AIRLINES?|AVIATION|AIRWAYS?)\b',
     "Consumer Services", "Airlines"),

    # Sugar
    (r'\bSUGAR\b',
     "Fast Moving Consumer Goods", "Sugar"),

    # Paper
    (r'\b(PAPER|PACKAGING|BOARD|CARDBOARD)\b',
     "Forest Materials", "Paper & Packaging"),
]

# ─────────────────────────────────────────────────────────────────────────────

def infer_sector(symbol: str, company_name: str) -> tuple[str | None, str | None]:
    """Return (sector, industry) for a company, or (None, None) if unknown."""
    sym = symbol.upper().replace("-", "").replace("&", "")
    # Pass 1: explicit symbol override
    if sym in SYMBOL_MAP:
        return SYMBOL_MAP[sym]
    # Also try original symbol
    if symbol.upper() in SYMBOL_MAP:
        return SYMBOL_MAP[symbol.upper()]

    # Pass 2: name pattern
    name_up = company_name.upper()
    for pattern, sector, industry in NAME_RULES:
        if re.search(pattern, name_up):
            return sector, industry

    return None, None


def main():
    import duckdb

    db_path = find_db()
    if not db_path:
        print("ERROR: india_market.duckdb not found. Pass DB path as argument.")
        sys.exit(1)

    print(f"DB: {db_path}")
    con = duckdb.connect(db_path, read_only=False)

    # Fetch all companies
    rows = con.execute("SELECT symbol, company_name, sector, industry FROM companies").fetchall()
    print(f"Total companies: {len(rows)}")

    updates = []
    skipped = 0
    for symbol, company_name, curr_sector, curr_industry in rows:
        sector, industry = infer_sector(symbol, company_name or "")
        if sector:
            updates.append((sector, industry, symbol))
        else:
            skipped += 1

    print(f"Will update: {len(updates)}  |  No match: {skipped}")

    # Batch update
    con.executemany(
        "UPDATE companies SET sector = ?, industry = ? WHERE symbol = ?",
        updates
    )
    con.commit()

    # Verify
    result = con.execute(
        "SELECT sector, COUNT(*) AS n FROM companies GROUP BY sector ORDER BY n DESC"
    ).fetchall()
    print("\nSector distribution after update:")
    total_mapped = 0
    for sector, n in result:
        if sector:
            print(f"  {str(sector):45s} {n}")
            total_mapped += n
        else:
            print(f"  {'(NULL)':45s} {n}")

    total = con.execute("SELECT COUNT(*) FROM companies").fetchone()[0]
    print(f"\nCoverage: {total_mapped}/{total} = {total_mapped/total*100:.1f}%")
    con.close()


if __name__ == "__main__":
    main()
