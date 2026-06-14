#!/usr/bin/env python3
"""Refresh AMFI Large/Mid/Small cap categorization into companies.cap_category. Semi-annual."""
import os, re, io, requests, pandas as pd, duckdb
PAGE="https://www.amfiindia.com/otherdata/categorisation-of-stocks"
# Honor LOCAL_DB_PATH (the copy-swap scratch); falls back to the prod default.
DB = os.environ.get("LOCAL_DB_PATH") or "/home/ubuntu/era-agentic/india_market.duckdb"
H={'User-Agent':'Mozilla/5.0'}

def latest_xlsx_url():
    html=requests.get(PAGE, headers=H, timeout=30).text
    cand=[u for u in re.findall(r'href="([^"]+\.xlsx)"', html) if 'capital' in u.lower()]
    def score(u):
        s=u.lower().replace('%20',' ')
        yr=re.search(r'(20\d{2})', s); mon=12 if 'dec' in s else 6 if 'jun' in s else 0
        return (int(yr.group(1)) if yr else 0, mon)
    cand.sort(key=score, reverse=True)
    if not cand: raise SystemExit("no AMFI xlsx link found")
    u=cand[0]; return u if u.startswith('http') else 'https://www.amfiindia.com'+u

def main():
    url=latest_xlsx_url(); print("latest AMFI file:", url, flush=True)
    raw=requests.get(url, headers=H, timeout=60).content
    probe=pd.read_excel(io.BytesIO(raw), header=None, nrows=10)
    hdr=next((i for i in range(len(probe)) if 'ISIN' in [str(c).strip().upper() for c in probe.iloc[i]]), None)
    if hdr is None: raise SystemExit("header row not found")
    df=pd.read_excel(io.BytesIO(raw), header=hdr); df.columns=[str(c).strip() for c in df.columns]
    isin_c=next(c for c in df.columns if c.upper()=='ISIN')
    nse_c =next((c for c in df.columns if 'nse symbol' in c.lower()), None)
    cat_c =next(c for c in df.columns if 'categ' in c.lower())
    mcap_c=next((c for c in df.columns if 'average of all' in c.lower()), None)
    norm=lambda x:'Large Cap' if 'large' in str(x).lower() else 'Mid Cap' if 'mid' in str(x).lower() else 'Small Cap' if 'small' in str(x).lower() else None
    df['cat']=df[cat_c].map(norm); df['isin']=df[isin_c].astype(str).str.strip()
    df['nse']=df[nse_c].astype(str).str.strip() if nse_c else ''
    df['mcap']=pd.to_numeric(df[mcap_c], errors='coerce') if mcap_c else None
    df=df.dropna(subset=['cat'])
    print("classified rows:", len(df), df['cat'].value_counts().to_dict(), flush=True)
    con=duckdb.connect(DB)
    cols=[r[1] for r in con.execute("PRAGMA table_info('companies')").fetchall()]
    if 'cap_category' not in cols: con.execute("ALTER TABLE companies ADD COLUMN cap_category VARCHAR")
    if 'avg_mcap_cr'  not in cols: con.execute("ALTER TABLE companies ADD COLUMN avg_mcap_cr DOUBLE")
    con.execute("CREATE OR REPLACE TEMP TABLE amfi(isin VARCHAR,nse VARCHAR,cat VARCHAR,mcap DOUBLE)")
    con.executemany("INSERT INTO amfi VALUES (?,?,?,?)", df[['isin','nse','cat','mcap']].values.tolist())
    con.execute("UPDATE companies SET cap_category=a.cat, avg_mcap_cr=a.mcap FROM amfi a WHERE companies.isin=a.isin")
    con.execute("UPDATE companies SET cap_category=a.cat, avg_mcap_cr=a.mcap FROM amfi a WHERE companies.symbol=a.nse AND (companies.isin IS NULL OR companies.isin NOT IN (SELECT isin FROM amfi))")
    for cat,c in con.execute("SELECT cap_category,COUNT(*) FROM companies GROUP BY cap_category ORDER BY 2 DESC NULLS LAST").fetchall():
        print(f"  {cat or 'UNCLASSIFIED'}: {c}", flush=True)
    con.close()
if __name__=="__main__": main()
