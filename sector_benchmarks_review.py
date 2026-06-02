#!/usr/bin/env python3
"""
sector_benchmarks_review.py — preview BEFORE vs NEW for all 7 sector metrics.

DRY-RUN by default: prints the currently-stored value next to the freshly-computed
value (per metric, per sector) and writes NOTHING. Add --apply to actually update.

    # 1) look first (no changes):
    python3 sector_benchmarks_review.py /path/to/india_market.duckdb
    # 2) happy with the diff? apply it:
    python3 sector_benchmarks_review.py /path/to/india_market.duckdb --apply

Run from the era-agentic/ dir (imports recompute_sector_benchmarks.py).
"""
import sys, duckdb
from recompute_sector_benchmarks import compute_rows, write_rows, METRICS, MULTIPLES

def fmt(v, metric):
    if v is None:
        return "—"
    return f"{v:.2f}x" if metric in MULTIPLES else f"{v:.4f}"

def main(db_path, apply=False):
    con = duckdb.connect(db_path, read_only=not apply)   # dry-run physically cannot write

    before = {(s, m): v for s, m, v in con.execute(
        f"SELECT sector, metric, value FROM sector_benchmarks WHERE metric IN ({','.join('?'*len(METRICS))})",
        METRICS).fetchall()}
    new_rows = compute_rows(con)
    new = {(s, m): v for s, m, v in new_rows}

    print(f"\n{'BEFORE → NEW sector_benchmarks':^72}")
    print(f"{'(dry-run, nothing written)' if not apply else '(APPLYING)':^72}\n")
    for metric in METRICS:
        print(f"=== {metric} ===")
        sectors = sorted({s for (s, m) in set(before) | set(new) if m == metric})
        for s in sectors:
            b, n = before.get((s, metric)), new.get((s, metric))
            if b is None:                       tag = "  NEW"
            elif n is None:                     tag = "  DROPPED (now <5 names / excluded)"
            elif b:                             tag = f"  ({(n-b)/b*100:+.0f}%)"
            else:                               tag = ""
            print(f"   {s:<38} {fmt(b,metric):>9} → {fmt(n,metric):>9}{tag}")
        print()

    print(f"summary: stored rows = {len(before)}   |   newly-computed rows = {len(new_rows)}")
    if apply:
        write_rows(con, new_rows)
        print("APPLIED — sector_benchmarks updated. (remember to propagate: see runbook)")
    else:
        print("DRY-RUN — nothing written. Re-run with --apply once the diff looks right.")
    con.close()

if __name__ == "__main__":
    pos = [a for a in sys.argv[1:] if not a.startswith("-")]
    if not pos:
        sys.exit("usage: python3 sector_benchmarks_review.py <db_path> [--apply]")
    main(pos[0], apply="--apply" in sys.argv)
