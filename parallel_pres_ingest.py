#!/usr/bin/env python3
"""
parallel_pres_ingest.py — FULL NSE investor-presentations ingest, parallelised.

Everything lives in ONE run folder (default /home/ubuntu/pres_ingest_run) so the
working dirs stay clean:
    <run-dir>/shard_1.duckdb ... shard_N.duckdb   per-worker DBs (deletable after merge)
    <run-dir>/worker_1.log   ... worker_N.log     per-worker live progress
    <run-dir>/main.log                            aggregate progress (when nohup'd)

Presentations only, last 2 years. Workers run in parallel (each writes its own
shard DB → no DuckDB write-lock contention), then all shards merge into
era_docs.duckdb at the end.

Run:
  cd /home/ubuntu/era-agentic && source venv/bin/activate
  nohup python3 -u parallel_pres_ingest.py --workers 10 \
    > /home/ubuntu/pres_ingest_run/main.log 2>&1 &

Watch ALL workers live:
  tail -f /home/ubuntu/pres_ingest_run/worker_*.log
Watch one worker:
  tail -f /home/ubuntu/pres_ingest_run/worker_3.log

Test on a subset first:
  python3 -u parallel_pres_ingest.py --workers 10 --limit 100

Merge later if interrupted (shards persist):
  python3 -u parallel_pres_ingest.py --merge-only
"""
import argparse, glob, os, re, shutil, subprocess, time
import multiprocessing as mp
import duckdb

HERE      = os.path.dirname(os.path.abspath(__file__))
MARKET_DB = os.environ.get("MARKET_DB", "/home/ubuntu/india_market.duckdb")
DOCS_DB   = os.environ.get("DOCS_DB",   "/home/ubuntu/era_docs.duckdb")

# presentations only, last 2 years
ENV = dict(os.environ,
           ING_AR_MAX="0", ING_CONCALL_MAX="0", ING_CORP_ANN_MAX="0",
           ING_PRES_MAX="50", ING_LOOKBACK_DAYS="760")

RE_COST = re.compile(r"Embedding cost:\s*~\$([\d.]+)")
RE_DOCS = re.compile(r"Docs ingested:\s*(\d+)")


def nse_symbols():
    c = duckdb.connect(MARKET_DB, read_only=True)
    rows = c.execute("SELECT symbol FROM companies WHERE exchange='NSE' ORDER BY symbol").fetchall()
    c.close()
    return [r[0] for r in rows]


def worker(wid: int, syms: list, shard_db: str, logpath: str, q: mp.Queue):
    with open(logpath, "w", buffering=1) as lf:          # line-buffered → live tail
        t0 = time.time(); wcost = 0.0; wdocs = 0
        lf.write(f"worker {wid}: {len(syms)} symbols -> {os.path.basename(shard_db)}\n")
        for j, sym in enumerate(syms, 1):
            cost = 0.0; docs = 0; note = ""
            try:
                r = subprocess.run(
                    ["python3", os.path.join(HERE, "ingest_company.py"), sym, "--db-path", shard_db],
                    env=ENV, capture_output=True, text=True, timeout=900)
                out = (r.stdout or "") + (r.stderr or "")
                if RE_COST.search(out): cost = float(RE_COST.search(out).group(1))
                if RE_DOCS.search(out): docs = int(RE_DOCS.search(out).group(1))
                if "Conflicting lock" in out: note = "LOCK"
            except Exception as e:
                note = f"ERR:{type(e).__name__}"
            # free disk: drop the downloaded PDFs once embedded — they're in the
            # shard now and would otherwise pile up and fill the disk (Errno 28).
            shutil.rmtree(os.path.join(HERE, "docs", sym.upper()), ignore_errors=True)
            wcost += cost; wdocs += docs
            el = time.time() - t0
            lf.write(f"[w{wid:02d}] [{j}/{len(syms)}] {sym:<12} decks={docs:<2} ${cost:.4f} {note:<5}"
                     f"| w-total ${wcost:.4f} | {int(el//60)}m{int(el%60):02d}s\n")
            q.put((sym, docs, cost))
        lf.write(f"worker {wid} DONE: {wdocs} decks, ${wcost:.4f}, {(time.time()-t0)/60:.1f} min\n")


def merge(run_dir):
    shard_dbs = sorted(glob.glob(os.path.join(run_dir, "shard_*.duckdb")))
    con = duckdb.connect(DOCS_DB)
    total = 0
    for sdb in shard_dbs:
        con.execute(f"ATTACH '{sdb}' AS s (READ_ONLY)")
        con.execute("INSERT OR REPLACE INTO doc_registry SELECT * FROM s.doc_registry")
        con.execute("INSERT OR REPLACE INTO doc_chunks   SELECT * FROM s.doc_chunks")
        total += con.execute("SELECT count(*) FROM s.doc_chunks").fetchone()[0]
        con.execute("DETACH s")
    con.close()
    return total, len(shard_dbs)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--workers", type=int, default=10)
    ap.add_argument("--run-dir", default="/home/ubuntu/pres_ingest_run")
    ap.add_argument("--limit", type=int, default=None, help="only first N symbols (testing)")
    ap.add_argument("--merge-only", action="store_true")
    args = ap.parse_args()

    os.makedirs(args.run_dir, exist_ok=True)

    if args.merge_only:
        print(f"Merging shards in {args.run_dir} -> era_docs.duckdb ...", flush=True)
        n, k = merge(args.run_dir)
        print(f"  merged {n:,} chunks from {k} shards", flush=True)
        return

    syms = nse_symbols()
    if args.limit:
        syms = syms[:args.limit]
    total = len(syms)
    W = args.workers
    shards  = [syms[i::W] for i in range(W)]                      # round-robin = balanced
    shard_dbs = [os.path.join(args.run_dir, f"shard_{i+1}.duckdb") for i in range(W)]
    logs      = [os.path.join(args.run_dir, f"worker_{i+1}.log")  for i in range(W)]

    print(f"Parallel presentations ingest — {total} NSE symbols, {W} workers", flush=True)
    print(f"run dir : {args.run_dir}", flush=True)
    print(f"watch   : tail -f {args.run_dir}/worker_*.log\n", flush=True)

    q = mp.Queue()
    procs = [mp.Process(target=worker, args=(i+1, shards[i], shard_dbs[i], logs[i], q)) for i in range(W)]
    t0 = time.time()
    for p in procs: p.start()

    done = 0; tot_cost = 0.0; tot_docs = 0
    while done < total:
        sym, docs, cost = q.get()
        done += 1; tot_cost += cost; tot_docs += docs
        el = time.time() - t0
        eta = (el / done) * (total - done)
        if done % 10 == 0 or done == total:                      # aggregate heartbeat
            print(f"[{done:4d}/{total}] total ${tot_cost:.4f} | {tot_docs} decks "
                  f"| {el/60:.0f}m elapsed | ETA {eta/60:.0f}m", flush=True)

    for p in procs: p.join()
    el = time.time() - t0

    print(f"\n{'='*60}\n  FETCH+EMBED DONE — {total} symbols, {tot_docs} decks, ${tot_cost:.4f}, {el/60:.1f} min", flush=True)
    print(f"  merging shards into era_docs.duckdb ...", flush=True)
    try:
        n, k = merge(args.run_dir)
        print(f"  ✓ merged {n:,} chunks from {k} shards into {DOCS_DB}", flush=True)
        print(f"  cleanup when happy: rm {args.run_dir}/shard_*.duckdb", flush=True)
    except Exception as e:
        print(f"  ⚠ merge failed ({e}) — era_docs.duckdb likely locked by the app.", flush=True)
        print(f"    Re-run later: python3 -u parallel_pres_ingest.py --merge-only --run-dir {args.run_dir}", flush=True)
    print(f"{'='*60}", flush=True)


if __name__ == "__main__":
    main()
