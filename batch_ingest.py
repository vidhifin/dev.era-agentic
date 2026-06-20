"""
batch_ingest.py — Parallel bulk ingestion of NSE company documents into era_docs.duckdb.

Architecture:
  - N worker threads  : URL discovery → PDF download → text extract → chunk → OpenAI embed
  - 1 writer thread   : Single DuckDB connection; serialises all inserts via queue.Queue
  - NSE semaphore     : Caps concurrent NSE HTTP requests at 4 (avoids rate-limiting)
  - Batches of 100    : Prints cost + timing report, then uploads DB snapshot to S3

Usage:
    python3 batch_ingest.py                            # all symbols from india_market.duckdb
    python3 batch_ingest.py --limit 200               # first N symbols
    python3 batch_ingest.py --symbols WIPRO TCS INFY  # specific symbols
    python3 batch_ingest.py --workers 10              # parallel workers (default 10)
    python3 batch_ingest.py --batch-size 100          # symbols per cost-report window
    python3 batch_ingest.py --force                   # re-ingest even if already in DB
    python3 batch_ingest.py --skip-concalls           # skip concall PDFs (faster)
    python3 batch_ingest.py --resume                  # skip symbols already fully ingested
    python3 batch_ingest.py --no-s3                   # skip S3 upload after each batch
    python3 batch_ingest.py --s3-bucket my-bucket     # override S3 bucket (default: era-market-db)

Dependencies:
    Same as ingest_company.py — openai tiktoken pypdf requests duckdb
    Optional S3 upload: boto3  (pip install boto3)
"""

import argparse
import logging
import os
import queue
import shutil
import sys
import threading
import time
from concurrent.futures import ProcessPoolExecutor, ThreadPoolExecutor, as_completed
from datetime import datetime
from pathlib import Path

import duckdb

sys.path.insert(0, str(Path(__file__).parent))

from rate_governor import RateGovernor   # noqa: E402 — repo root on sys.path above

from ingest_company import (
    DB_PATH,
    DOCS_DIR,
    EMBED_PRICE,
    SCHEMA_SQL,
    chunk_text,
    doc_already_ingested,
    download_document,
    embed_chunks,
    extract_text,
    fetch_annual_report_urls,
    fetch_bse_document_urls,
    fetch_concall_urls,
    fetch_corp_ann_urls,
    get_openai_client,
    make_bse_session,
    make_doc_id,
    make_nse_session,
    mark_failed,
    process_doc,
    setup_logging,
    store_document,
)

# ── Config ────────────────────────────────────────────────────────────────────

INDIA_DB_PATH   = Path(__file__).parent.parent / "india_market.duckdb"   # symbol source
NSE_CONCURRENCY = 4          # max simultaneous NSE HTTP requests
BATCH_SIZE      = 100        # symbols per cost-report window
DEFAULT_WORKERS = 10
_RUN_ID = None               # data_runs id (provenance); set in main() from --run-id
S3_BUCKET       = "era-market-db"
S3_KEY          = "era_docs.duckdb"

# ── Shared state ──────────────────────────────────────────────────────────────

_nse_semaphore  = threading.Semaphore(NSE_CONCURRENCY)

# ── Logging ───────────────────────────────────────────────────────────────────

def _make_batch_logger() -> logging.Logger:
    log = logging.getLogger("batch_ingest")
    if log.handlers:
        return log
    log.setLevel(logging.INFO)
    fmt = logging.Formatter("%(asctime)s  %(levelname)-7s  %(message)s", "%H:%M:%S")
    sh  = logging.StreamHandler(sys.stdout)
    sh.setFormatter(fmt)
    log.addHandler(sh)
    LOGS_DIR = Path(__file__).parent / "logs"
    LOGS_DIR.mkdir(exist_ok=True)
    fh = logging.FileHandler(LOGS_DIR / f"batch_ingest_{datetime.now():%Y%m%d_%H%M%S}.log")
    fh.setFormatter(fmt)
    log.addHandler(fh)
    return log

# ── Symbol discovery ──────────────────────────────────────────────────────────

def load_symbols(log: logging.Logger) -> list[str]:
    """Load all NSE symbols from india_market.duckdb, sorted alphabetically."""
    if not INDIA_DB_PATH.exists():
        log.warning("india_market.duckdb not found at %s", INDIA_DB_PATH)
        log.warning("Falling back to symbols already in era_docs.duckdb")
        conn = duckdb.connect(str(DB_PATH), read_only=True)
        rows = conn.execute("SELECT DISTINCT symbol FROM doc_registry ORDER BY symbol").fetchall()
        conn.close()
        return [r[0] for r in rows]

    conn  = duckdb.connect(str(INDIA_DB_PATH), read_only=True)
    rows  = conn.execute("SELECT symbol FROM companies ORDER BY symbol").fetchall()
    conn.close()
    syms  = [r[0] for r in rows]
    log.info("Loaded %d symbols from india_market.duckdb", len(syms))
    return syms


def already_ingested_symbols(log: logging.Logger, db_path: Path = DB_PATH) -> set[str]:
    """Return symbols that already have at least one ingested doc in era_docs.duckdb."""
    if not Path(db_path).exists():
        return set()
    conn  = duckdb.connect(str(db_path), read_only=True)
    rows  = conn.execute(
        "SELECT DISTINCT symbol FROM doc_registry WHERE status = 'ingested'"
    ).fetchall()
    conn.close()
    syms  = {r[0] for r in rows}
    log.info("%d symbols already have ingested docs — use --force to re-ingest", len(syms))
    return syms


def select_symbols(scope: str, sector: str | None, exchange: str | None,
                   explicit: list[str] | None, symbols_file: str | None,
                   india_db: Path, log: logging.Logger, docs_db: Path | None = None) -> list[str]:
    """Resolve the symbol list from scope (company|sector|all|retry_failed) + optional
    sector/exchange. Explicit --symbols or --symbols-file always win (scope=company)."""
    if symbols_file and Path(symbols_file).exists():
        syms = [l.strip().upper() for l in Path(symbols_file).read_text().splitlines() if l.strip()]
        log.info("Loaded %d symbols from %s", len(syms), symbols_file)
        return syms
    if explicit:
        return [s.strip().upper() for s in explicit]
    if scope == "retry_failed":
        # P2: re-attempt symbols that have any non-ingested doc (download/extract/embed
        # failures incl. embed_failed). Read from the docs DB (the copy-swap scratch is
        # a copy of live, so it carries the failed rows). The failed doc_ids aren't in
        # the 'ingested' set → they get reprocessed; already-good docs are skipped.
        if not docs_db or not Path(docs_db).exists():
            log.warning("retry_failed: docs DB not found at %s", docs_db); return []
        dconn = duckdb.connect(str(docs_db), read_only=True)
        ex = (" AND exchange = ?" if exchange else "")
        q = f"SELECT DISTINCT symbol FROM doc_registry WHERE status <> 'ingested'{ex} ORDER BY symbol"
        rows = dconn.execute(q, ([exchange.upper()] if exchange else [])).fetchall()
        dconn.close()
        log.info("retry_failed: %d symbols with non-ingested docs (exchange=%s)", len(rows), exchange)
        return [r[0] for r in rows]
    if not Path(india_db).exists():
        log.warning("india DB not found at %s — falling back to era_docs symbols", india_db)
        return load_symbols(log)
    where, params = [], []
    if exchange:
        if exchange.upper() == "NSE":
            where.append("(exchange IS NULL OR exchange='NSE')")
        else:
            where.append("exchange = ?"); params.append(exchange.upper())
    if scope == "sector":
        if not sector:
            log.error("scope=sector requires --sector"); return []
        where.append("sector = ?"); params.append(sector)
    clause = (" WHERE " + " AND ".join(where)) if where else ""
    conn = duckdb.connect(str(india_db), read_only=True)
    rows = conn.execute(f"SELECT symbol FROM companies{clause} ORDER BY symbol", params).fetchall()
    conn.close()
    log.info("Selected %d symbols (scope=%s sector=%s exchange=%s)",
             len(rows), scope, sector, exchange)
    return [r[0] for r in rows]

# ── Writer thread ─────────────────────────────────────────────────────────────

_SENTINEL = object()   # signals writer thread to stop


def writer_thread(write_q: queue.Queue, log: logging.Logger,
                  db_path: Path = DB_PATH) -> None:
    """
    Single-threaded DuckDB writer.  Runs as a daemon thread.
    `db_path` lets the Data-Ops worker point writes at a copy-swap scratch era_docs.
    Messages on write_q are dicts with key 'type':
        {'type': 'store', 'doc_id', 'symbol', 'doc_meta', 'pdf_path',
                          'pages', 'raw_tokens', 'chunks', 'extra'?}
        {'type': 'fail',  'doc_id', 'symbol', 'doc_meta', 'pdf_path', 'error'}
        _SENTINEL  → stop
    """
    conn = duckdb.connect(str(db_path))
    conn.execute(SCHEMA_SQL)
    wlog = log.getChild("writer")

    while True:
        msg = write_q.get()
        if msg is _SENTINEL:
            break
        try:
            if msg["type"] == "store":
                store_document(
                    conn,
                    msg["doc_id"],
                    msg["symbol"],
                    msg["doc_meta"],
                    msg["pdf_path"],
                    msg["pages"],
                    msg["raw_tokens"],
                    msg["chunks"],
                    wlog,
                    extra=msg.get("extra"),
                )
            elif msg["type"] == "fail":
                mark_failed(
                    conn,
                    msg["doc_id"],
                    msg["symbol"],
                    msg["doc_meta"],
                    msg["pdf_path"],
                    msg["error"],
                    wlog,
                )
        except Exception as exc:
            wlog.error("Write error for %s: %s", msg.get("symbol"), exc)
        finally:
            write_q.task_done()

    conn.close()

# ── S3 upload ─────────────────────────────────────────────────────────────────

def _upload_to_s3(bucket: str, key: str, log: logging.Logger) -> bool:
    """Upload era_docs.duckdb to S3. Returns True on success."""
    try:
        import boto3
    except ImportError:
        log.warning("boto3 not installed — skipping S3 upload (pip install boto3)")
        return False
    try:
        t0 = time.time()
        size_mb = DB_PATH.stat().st_size / 1e6
        log.info("  Uploading era_docs.duckdb (%.0f MB) → s3://%s/%s ...", size_mb, bucket, key)
        s3 = boto3.client("s3")
        s3.upload_file(
            str(DB_PATH), bucket, key,
            ExtraArgs={"StorageClass": "STANDARD_IA"},   # cheaper for infrequent access
            Callback=lambda n: None,
        )
        elapsed = time.time() - t0
        log.info("  ✓ S3 upload complete — %.0fs  (s3://%s/%s)", elapsed, bucket, key)
        return True
    except Exception as exc:
        log.error("  S3 upload failed: %s", exc)
        return False


_s3_pdf_client = None
_s3_pdf_lock   = threading.Lock()


def _upload_pdf_to_s3(bucket: str, local_path: Path, exchange: str,
                      symbol: str, doc_id: str, log: logging.Logger) -> str | None:
    """Upload one original PDF to s3://<bucket>/docs/<exchange>/<symbol>/<doc_id>.pdf.
    Idempotent: if the key already exists with the SAME byte size we skip the upload
    (re-runs / rebuilds don't re-PUT); a size mismatch (truncated/corrupt earlier
    upload) forces a re-upload. Returns the s3:// URI on success, else None.
    Thread-safe (shared boto3 client)."""
    global _s3_pdf_client
    try:
        import boto3
        from botocore.exceptions import ClientError
        with _s3_pdf_lock:
            if _s3_pdf_client is None:
                _s3_pdf_client = boto3.client("s3")
        key = f"docs/{(exchange or 'NSE').upper()}/{symbol}/{doc_id}{local_path.suffix or '.pdf'}"
        uri = f"s3://{bucket}/{key}"
        local_size = local_path.stat().st_size

        # Skip-if-exists + size match (the dedup the operator asked for).
        try:
            head = _s3_pdf_client.head_object(Bucket=bucket, Key=key)
            if head.get("ContentLength") == local_size:
                log.debug("  [%s] S3 PDF already present (%d B) — skipping upload", doc_id, local_size)
                return uri
            log.info("  [%s] S3 PDF size mismatch (s3=%s local=%d) — re-uploading",
                     doc_id, head.get("ContentLength"), local_size)
        except ClientError as ce:
            if ce.response.get("Error", {}).get("Code") not in ("404", "NoSuchKey", "NotFound"):
                raise   # a real error (perms/network), not just a missing key

        _s3_pdf_client.upload_file(
            str(local_path), bucket, key,
            ExtraArgs={"StorageClass": "STANDARD_IA"})
        return uri
    except ImportError:
        return None
    except Exception as exc:  # noqa: BLE001 — PDF archival is best-effort
        log.warning("  [%s] S3 PDF upload failed: %s", doc_id, exc)
        return None

# ── Off-box extract+embed via Lambda (Phase 3 dispatcher) ──────────────────────
# When enabled, the on-box box only FETCHES (governed, single egress); the CPU-bound
# extract + embed runs in the era-docs-extract Lambda. Fetch → upload PDF to S3 →
# invoke Lambda → it writes an embeddings bundle to S3 → we read it back as the
# process_doc result and the single on-box writer batches it into era_docs.
_LAMBDA = {"enabled": False, "fn": "era-docs-extract", "region": "ap-south-1"}
_lambda_client = None
_lambda_client_lock = threading.Lock()


def _make_lambda_extract(bucket: str | None, exchange: str, symbol: str, log):
    """Build a process_doc `lambda_extract` callback, or None if no S3 bucket
    (the Lambda reads the PDF from S3, so archival must be on)."""
    if not bucket:
        return None

    def _extract(pdf_paths, doc_id, doc, _sha):
        global _lambda_client
        import json as _json
        try:
            import boto3
            uri = _upload_pdf_to_s3(bucket, pdf_paths[0], exchange, symbol, doc_id, log)
            if not uri:
                return {"ok": False, "error": "pdf S3 upload failed"}
            key = uri.split(f"{bucket}/", 1)[1]
            with _lambda_client_lock:
                if _lambda_client is None:
                    _lambda_client = boto3.client("lambda", region_name=_LAMBDA["region"])
            resp = _lambda_client.invoke(
                FunctionName=_LAMBDA["fn"],
                Payload=_json.dumps({"pdf_s3_key": key, "doc_id": doc_id,
                                     "symbol": symbol, "doc_type": doc.get("doc_type"),
                                     "exchange": exchange}).encode())
            out = _json.loads(resp["Payload"].read() or b"{}")
            if resp.get("FunctionError") or not out.get("ok"):
                return {"ok": False, "error": out.get("error") or resp.get("FunctionError") or "lambda error"}
            bkey = out["bundle_s3_key"]
            obj = _s3_pdf_client.get_object(Bucket=bucket, Key=bkey)
            b = _json.loads(obj["Body"].read())
            try:
                _s3_pdf_client.delete_object(Bucket=bucket, Key=bkey)   # bundle consumed
            except Exception:  # noqa: BLE001
                pass
            return {"ok": True, "pages": b.get("pages", 0), "chunks": b.get("chunks") or [],
                    "extractor": b.get("extractor"), "pipeline_version": b.get("pipeline_version")}
        except Exception as e:  # noqa: BLE001 — one bad doc never aborts the batch
            return {"ok": False, "error": f"lambda invoke/read: {e}"}

    return _extract


# ── Per-company worker ────────────────────────────────────────────────────────

def _pool_warmup(_):
    """No-op to force-spawn the ProcessPool workers while the main process is still
    single-threaded (forking from a multithreaded process is unsafe)."""
    return True


def _ingest_symbol(
    symbol:         str,
    force:          bool,
    skip_concalls:  bool,
    openai_client,
    write_q:        queue.Queue,
    ingested_ids:   set[str],   # pre-loaded set of already-ingested doc_ids
    s3_pdf_bucket:  str | None = None,   # P1: archive originals here before delete
    exchange:       str = "NSE",
    bse_code:       str | None = None,   # P3: required when exchange == "BSE"
    governor=None,                       # rate governor (acquire before each fetch)
    extract_pool=None,                   # ProcessPoolExecutor for CPU-bound extraction
) -> dict:
    """
    Worker function — runs in a thread pool.
    Returns a cost dict: {symbol, docs_ok, docs_failed, docs_skipped,
                          embed_tokens, embed_cost, elapsed_s}
    """
    t0     = time.time()
    log    = setup_logging(symbol)   # per-symbol log file
    result = dict(
        symbol       = symbol,
        docs_ok      = 0,
        docs_failed  = 0,
        docs_skipped = 0,
        embed_tokens = 0,
        embed_cost   = 0.0,
        elapsed_s    = 0.0,
    )

    sym_dir = DOCS_DIR / symbol
    sym_dir.mkdir(parents=True, exist_ok=True)

    # Discover docs — BSE (by scrip code) or NSE (by symbol). Concurrency-capped.
    if exchange == "BSE":
        if not bse_code:
            log.warning(f"  [{symbol}] no bse_code — skipping BSE ingest")
            result["elapsed_s"] = time.time() - t0
            return result
        with _nse_semaphore:
            session  = make_bse_session(log)
            all_docs = fetch_bse_document_urls(session, str(bse_code), symbol, log)
            time.sleep(0.3)
    else:
        with _nse_semaphore:
            session = make_nse_session(log)
            time.sleep(0.3)
        with _nse_semaphore:
            all_docs  = fetch_annual_report_urls(session, symbol, log)
            time.sleep(0.3)
        if not skip_concalls:
            with _nse_semaphore:
                all_docs += fetch_concall_urls(session, symbol, log)
                time.sleep(0.3)
        with _nse_semaphore:
            all_docs += fetch_corp_ann_urls(session, symbol, log)

    for doc in all_docs:
        doc_id = make_doc_id(symbol, doc["doc_type"], doc["url"])

        # Skip check — uses pre-loaded set (no DB connection needed in worker)
        if not force and doc_id in ingested_ids:
            log.info("  [%s] Already ingested — skipping", doc_id)
            result["docs_skipped"] += 1
            continue

        # Per-doc pipeline: governed fetch → download → ProcessPool extract → embed.
        # Rate governor caps the aggregate request rate to the source; extraction
        # runs in the (nice'd) process pool to use both cores without the GIL wall.
        source = "bse" if exchange == "BSE" else "nse"
        lx = _make_lambda_extract(s3_pdf_bucket, exchange, symbol, log) if _LAMBDA["enabled"] else None
        bundle = process_doc(session, source, symbol, doc,
                             governor=governor, client=openai_client,
                             dest_dir=sym_dir, log=log,
                             extract_executor=(None if _LAMBDA["enabled"] else extract_pool),
                             lambda_extract=lx)
        if bundle["status"] != "ok":
            log.warning("  [%s] %s", doc_id, bundle.get("error"))
            write_q.put({"type": "fail", "doc_id": doc_id, "symbol": symbol,
                         "doc_meta": doc, "pdf_path": None, "error": bundle.get("error")})
            result["docs_failed"] += 1
            for f in sym_dir.glob(f"{doc_id}*"):     # sweep this doc's partial files
                try:
                    f.unlink()
                except OSError:
                    pass
            continue

        pdf_paths   = [Path(p) for p in bundle["pdf_paths"]]
        total_pages = bundle["pages"]
        raw_tokens  = bundle["raw_tokens"]
        chunks      = bundle["chunks"]
        chunk_toks  = sum(c["tokens"] for c in chunks)
        result["embed_tokens"] += chunk_toks
        result["embed_cost"]   += chunk_toks * EMBED_PRICE

        # P1: archive the original PDF to S3 BEFORE deleting it locally.
        doc_s3_path = None
        if s3_pdf_bucket:
            doc_s3_path = _upload_pdf_to_s3(
                s3_pdf_bucket, pdf_paths[0], exchange, symbol, doc_id, log)

        # Queue for DB write (serialised by writer thread)
        write_q.put({
            "type":       "store",
            "doc_id":     doc_id,
            "symbol":     symbol,
            "doc_meta":   doc,
            "pdf_path":   pdf_paths[0],
            "pages":      total_pages,
            "raw_tokens": raw_tokens,
            "chunks":     chunks,
            "extra":      {"exchange": exchange,
                           "source": exchange.lower(),
                           "doc_s3_path": doc_s3_path,
                           "doc_bytes": (pdf_paths[0].stat().st_size
                                         if pdf_paths and pdf_paths[0].exists() else None),
                           "run_id": _RUN_ID,            # provenance: producing job
                           **bundle.get("prov", {})},    # fetched_at, sha256, extractor, embed_*, …
        })
        result["docs_ok"] += 1

        # Delete this doc's local files after embed + S3 archival — glob {doc_id}*
        # so the .zip (download_document leaves it) and extracted _p*.pdf go too.
        for f in sym_dir.glob(f"{doc_id}*"):
            try:
                f.unlink()
            except OSError:
                pass

    # Sweep this symbol's scratch dir: success docs are embedded + in S3; failed
    # docs re-download on retry. Stops the docs/ PDF-cache leak (failure paths
    # above don't delete per-doc, and the writer only needs the file *name*).
    shutil.rmtree(sym_dir, ignore_errors=True)
    result["elapsed_s"] = time.time() - t0
    return result

# ── Batch cost report ─────────────────────────────────────────────────────────

def _print_batch_report(
    batch_num:   int,
    results:     list[dict],
    batch_secs:  float,
    cumulative:  dict,
    log:         logging.Logger,
    s3_bucket:   str | None = None,
) -> None:
    ok       = sum(r["docs_ok"]      for r in results)
    failed   = sum(r["docs_failed"]  for r in results)
    skipped  = sum(r["docs_skipped"] for r in results)
    tok      = sum(r["embed_tokens"] for r in results)
    cost     = sum(r["embed_cost"]   for r in results)

    cumulative["docs_ok"]      += ok
    cumulative["docs_failed"]  += failed
    cumulative["docs_skipped"] += skipped
    cumulative["embed_tokens"] += tok
    cumulative["embed_cost"]   += cost
    cumulative["symbols"]      += len(results)
    # Per-company outcomes for the Data-Ops detail (DH2): which symbols got new docs,
    # which failed, which were already complete. Capped to keep the result JSON small.
    comp = cumulative.setdefault("companies", [])
    for r in results:
        if len(comp) >= 2000:
            break
        st = "failed" if (r["docs_failed"] and not r["docs_ok"]) else ("ok" if r["docs_ok"] else "none")
        e = {"symbol": r["symbol"], "status": st}
        if r["docs_ok"]:
            e["rows"] = r["docs_ok"]
        comp.append(e)

    log.info("")
    log.info("═" * 65)
    log.info("  BATCH %d COMPLETE  —  %d symbols  —  %.0fs wall time",
             batch_num, len(results), batch_secs)
    log.info("─" * 65)
    log.info("  This batch")
    log.info("    Docs ingested : %d", ok)
    log.info("    Docs failed   : %d", failed)
    log.info("    Docs skipped  : %d", skipped)
    log.info("    Embed tokens  : %s", f"{tok:,}")
    log.info("    Embed cost    : $%.4f  (OpenAI text-embedding-3-small)", cost)
    log.info("─" * 65)
    log.info("  Cumulative  (%d symbols so far)", cumulative["symbols"])
    log.info("    Docs ingested : %d", cumulative["docs_ok"])
    log.info("    Docs failed   : %d", cumulative["docs_failed"])
    log.info("    Embed tokens  : %s", f"{cumulative['embed_tokens']:,}")
    log.info("    Embed cost    : $%.4f", cumulative["embed_cost"])
    log.info("═" * 65)
    log.info("")

    # S3 snapshot after every batch
    if s3_bucket:
        _upload_to_s3(s3_bucket, S3_KEY, log)

# ── Main ──────────────────────────────────────────────────────────────────────

def main() -> None:
    parser = argparse.ArgumentParser(description="Parallel bulk ingestion for ERA docs")
    parser.add_argument("--symbols",      nargs="+", help="Override: specific symbols only")
    parser.add_argument("--limit",        type=int,  help="Process first N symbols only")
    parser.add_argument("--workers",      type=int,  default=DEFAULT_WORKERS,
                        help=f"Parallel worker threads for I/O stages (default {DEFAULT_WORKERS})")
    parser.add_argument("--extract-procs", type=int, default=int(os.getenv("ERA_EXTRACT_PROCS", "2")),
                        help="ProcessPool workers for CPU-bound PDF extraction (default 2 = vCPUs)")
    parser.add_argument("--batch-size",   type=int,  default=BATCH_SIZE,
                        help=f"Symbols per cost report (default {BATCH_SIZE})")
    parser.add_argument("--force",        action="store_true",
                        help="Re-ingest even if already in DB")
    parser.add_argument("--skip-concalls",action="store_true",
                        help="Skip concall PDFs")
    parser.add_argument("--resume",       action="store_true",
                        help="Skip symbols that already have any ingested doc")
    parser.add_argument("--no-s3",        action="store_true",
                        help="Skip S3 upload after each batch")
    parser.add_argument("--s3-bucket",    type=str, default=S3_BUCKET,
                        help=f"S3 bucket for DB snapshots (default: {S3_BUCKET})")
    # ── P1: Data-Ops worker integration ──
    parser.add_argument("--db-path",      type=str, default=None,
                        help="Override era_docs DB path (the copy-swap scratch when run by the worker)")
    parser.add_argument("--india-db-path", type=str, default=None,
                        help="Override india_market DB path (symbol source; role-correct on dev/prod)")
    parser.add_argument("--symbols-file", type=str, default=None,
                        help="Newline-delimited symbols to ingest (worker writes this)")
    parser.add_argument("--scope",        choices=["company", "sector", "all", "retry_failed"], default="company",
                        help="company (use --symbols/-file) | sector (--sector) | all (whole universe)")
    parser.add_argument("--sector",       type=str, default=None, help="Sector name for --scope sector (NSE only)")
    parser.add_argument("--exchange",     type=str, default="NSE", choices=["NSE", "BSE"],
                        help="Source exchange (P1 = NSE)")
    parser.add_argument("--no-s3-pdfs",   action="store_true",
                        help="Skip archiving original PDFs to S3")
    parser.add_argument("--s3-pdf-bucket", type=str, default=S3_BUCKET,
                        help=f"S3 bucket for original-PDF archival (default: {S3_BUCKET})")
    parser.add_argument("--run-id",       type=str, default=None, help="Data-Ops run id (for result-json)")
    parser.add_argument("--result-json",  type=str, default=None,
                        help="Write {rows_fetched, rows_affected, ...} job stats here on exit")
    parser.add_argument("--force-live-write", action="store_true",
                        help="Override the live-DB write guard (NOT recommended — use the queue).")
    parser.add_argument("--extract-via-lambda", action="store_true",
                        help="Off-box extract+embed: fetch on-box (governed) then invoke the "
                             "era-docs-extract Lambda per doc. Requires S3 PDF archival.")
    parser.add_argument("--lambda-function", type=str,
                        default=os.getenv("ERA_EXTRACT_LAMBDA", "era-docs-extract"),
                        help="Lambda function name for --extract-via-lambda")
    parser.add_argument("--lambda-region", type=str,
                        default=os.getenv("ERA_LAMBDA_REGION") or os.getenv("AWS_REGION") or "ap-south-1",
                        help="AWS region of the extract Lambda")
    args = parser.parse_args()

    global _RUN_ID
    _RUN_ID = args.run_id            # provenance: stamp the producing job on each row
    if args.extract_via_lambda:
        if args.no_s3_pdfs:
            parser.error("--extract-via-lambda requires S3 PDF archival (drop --no-s3-pdfs); "
                         "the Lambda reads the PDF from S3")
        _LAMBDA.update(enabled=True, fn=args.lambda_function, region=args.lambda_region)
    s3_bucket   = None if args.no_s3 else args.s3_bucket
    s3_pdf_bkt  = None if args.no_s3_pdfs else args.s3_pdf_bucket
    db_path     = Path(args.db_path) if args.db_path else DB_PATH
    india_db    = Path(args.india_db_path) if args.india_db_path else INDIA_DB_PATH
    exchange    = (args.exchange or "NSE").upper()

    log = _make_batch_logger()

    # Guard: refuse a direct write to a LIVE era_docs DB. The worker passes a
    # copy-swap scratch (<db>.new) which is NOT a live path → no-op there; this only
    # bites a manual `batch_ingest --db-path <live era_docs>` (the incident shape).
    try:
        import db_lock  # repo root on sys.path (line 41)
        if db_lock.acquire_live_write_or_refuse(str(db_path), force=args.force_live_write):
            log.info("  [lock] holding write lock on live DB %s", db_path)
    except Exception as e:  # noqa: BLE001 — LockBusy (refuse) or import issue
        log.error(str(e))
        sys.exit(2)
    log.info("ERA Batch Ingest — %d workers, scope=%s exchange=%s db=%s s3-pdfs=%s",
             args.workers, args.scope, exchange, db_path, s3_pdf_bkt or "disabled")

    # ── Symbol list (scope-aware) ─────────────────────────────────────────────
    symbols = select_symbols(args.scope, args.sector, exchange,
                             args.symbols, args.symbols_file, india_db, log, docs_db=db_path)

    if args.limit:
        symbols = symbols[:args.limit]
        log.info("Limited to first %d symbols", len(symbols))

    if args.resume:
        done    = already_ingested_symbols(log, db_path)
        symbols = [s for s in symbols if s not in done]
        log.info("%d symbols remaining after resume filter", len(symbols))

    if not symbols:
        log.warning("No symbols to process — exiting")
        if args.result_json:
            import json as _json
            Path(args.result_json).write_text(_json.dumps(
                {"rows_fetched": 0, "rows_affected": 0, "docs_ok": 0, "docs_failed": 0, "symbols": 0}))
        return

    # ── P3: symbol → bse_code map (needed when exchange=BSE) ──────────────────
    code_map: dict[str, str] = {}
    if exchange == "BSE" and Path(india_db).exists():
        conn = duckdb.connect(str(india_db), read_only=True)
        code_map = {r[0]: str(r[1]) for r in conn.execute(
            "SELECT symbol, bse_code FROM companies WHERE exchange='BSE' AND bse_code IS NOT NULL").fetchall()}
        conn.close()
        log.info("Loaded %d BSE scrip codes", len(code_map))

    # ── Pre-load ingested doc_ids (avoids per-worker DB reads) ───────────────
    ingested_ids: set[str] = set()
    if not args.force and Path(db_path).exists():
        conn = duckdb.connect(str(db_path), read_only=True)
        rows = conn.execute(
            "SELECT doc_id FROM doc_registry WHERE status = 'ingested'"
        ).fetchall()
        conn.close()
        ingested_ids = {r[0] for r in rows}
        log.info("%d doc_ids already ingested in DB", len(ingested_ids))

    # ── OpenAI client (shared; thread-safe) ──────────────────────────────────
    openai_client = get_openai_client(log)

    # ── Low OS priority so live API/web traffic always preempts us; rate governor
    #    (aggregate per-source cap) + ProcessPool for CPU-bound extraction (2 vCPUs).
    try:
        os.nice(int(os.getenv("ERA_INGEST_NICE", "10")))   # raising niceness is always permitted
    except Exception:  # noqa: BLE001
        pass
    n_extract = max(1, args.extract_procs)
    extract_pool = ProcessPoolExecutor(max_workers=n_extract)
    # Force-spawn the workers now, while single-threaded (fork-in-threaded = unsafe).
    list(extract_pool.map(_pool_warmup, range(n_extract)))
    try:
        governor = RateGovernor()
        governor.ensure("nse"); governor.ensure("bse")
        log.info("Rate governor + extraction pool ready (procs=%d, nice=%s)",
                 n_extract, os.getenv("ERA_INGEST_NICE", "10"))
    except Exception as e:  # noqa: BLE001 — degrade gracefully if the governor store is unreachable
        governor = None
        log.warning("Rate governor unavailable (%s) — proceeding without aggregate rate cap", e)

    # ── Writer thread ─────────────────────────────────────────────────────────
    write_q = queue.Queue()
    wt      = threading.Thread(target=writer_thread, args=(write_q, log, db_path), daemon=True)
    wt.start()
    log.info("Writer thread started")

    # ── Process in batches ────────────────────────────────────────────────────
    cumulative = dict(symbols=0, docs_ok=0, docs_failed=0,
                      docs_skipped=0, embed_tokens=0, embed_cost=0.0)
    total_start = time.time()

    batches = [
        symbols[i : i + args.batch_size]
        for i in range(0, len(symbols), args.batch_size)
    ]
    log.info("Processing %d symbols in %d batch(es) of up to %d",
             len(symbols), len(batches), args.batch_size)

    for b_idx, batch in enumerate(batches, 1):
        log.info("")
        log.info("── Batch %d/%d  (%d symbols) ──────────────────────────────",
                 b_idx, len(batches), len(batch))
        batch_start   = time.time()
        batch_results = []

        with ThreadPoolExecutor(max_workers=args.workers) as pool:
            futures = {
                pool.submit(
                    _ingest_symbol,
                    sym,
                    args.force,
                    args.skip_concalls,
                    openai_client,
                    write_q,
                    ingested_ids,
                    s3_pdf_bkt,
                    exchange,
                    code_map.get(sym),
                    governor,
                    extract_pool,
                ): sym
                for sym in batch
            }
            for fut in as_completed(futures):
                sym = futures[fut]
                try:
                    res = fut.result()
                    batch_results.append(res)
                    log.info("  ✓ %-15s  docs=%d  tokens=%s  cost=$%.4f  %.0fs",
                             sym,
                             res["docs_ok"] + res["docs_failed"],
                             f"{res['embed_tokens']:,}",
                             res["embed_cost"],
                             res["elapsed_s"])
                except Exception as exc:
                    log.error("  ✗ %-15s  CRASHED: %s", sym, exc)
                    batch_results.append(dict(
                        symbol=sym, docs_ok=0, docs_failed=1, docs_skipped=0,
                        embed_tokens=0, embed_cost=0.0, elapsed_s=0.0
                    ))

        # Wait for writer to drain this batch before printing report
        write_q.join()

        _print_batch_report(
            batch_num  = b_idx,
            results    = batch_results,
            batch_secs = time.time() - batch_start,
            cumulative = cumulative,
            log        = log,
            s3_bucket  = s3_bucket,
        )

    # ── Shutdown writer + extraction pool ─────────────────────────────────────
    write_q.put(_SENTINEL)
    wt.join()
    extract_pool.shutdown(wait=True)

    # End-of-run backstop: sweep any symbol scratch dirs a crashed worker left
    # behind (per-symbol cleanup is skipped if _ingest_symbol raised). Keeps the
    # docs/ PDF cache from accumulating (the 48 GB leak).
    try:
        for d in DOCS_DIR.iterdir():
            if d.is_dir():
                shutil.rmtree(d, ignore_errors=True)
    except (OSError, FileNotFoundError):
        pass

    total_secs = time.time() - total_start
    log.info("All batches complete.  Total time: %.0fs (%.1f min)", total_secs, total_secs / 60)
    log.info("Total cost (embeddings only): $%.4f", cumulative["embed_cost"])
    log.info("Note: promise scoring cost is separate — run batch_promise_score.py after ingestion")

    # ── Result JSON for the Data-Ops worker (rows_affected = docs ingested) ──
    if args.result_json:
        import json as _json
        Path(args.result_json).write_text(_json.dumps({
            "rows_fetched":  cumulative["docs_ok"],
            "rows_affected": cumulative["docs_ok"],
            "docs_ok":       cumulative["docs_ok"],
            "docs_failed":   cumulative["docs_failed"],
            "docs_skipped":  cumulative["docs_skipped"],
            "symbols":       cumulative["symbols"],
            "embed_cost":    round(cumulative["embed_cost"], 4),
            "companies":     cumulative.get("companies", []),
            "run_id":        args.run_id,
        }))
        log.info("Wrote result JSON → %s", args.result_json)


if __name__ == "__main__":
    main()
