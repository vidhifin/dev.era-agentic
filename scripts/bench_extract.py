#!/usr/bin/env python3
"""Read-only benchmark: PDF text-extraction throughput, ThreadPool vs ProcessPool.

Proves the GIL wall on this box (CPU-bound pypdf extraction doesn't scale with
threads, but does with processes) and sizes batch_ingest's --extract-procs.
Pure timing — reads PDFs, writes nothing.

Usage:  bench_extract.py <pdf1> [<pdf2> ...] [--reps N] [--workers 1,2,4]
"""
from __future__ import annotations

import argparse
import os
import sys
import time
from concurrent.futures import ProcessPoolExecutor, ThreadPoolExecutor

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from ingest_company import _extract_pdf_worker  # noqa: E402


def _run(paths, executor_cls, workers):
    t0 = time.monotonic()
    with executor_cls(max_workers=workers) as ex:
        list(ex.map(_extract_pdf_worker, paths))
    return time.monotonic() - t0


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("pdfs", nargs="+")
    ap.add_argument("--reps", type=int, default=3, help="repeat the PDF set N× for a bigger workload")
    ap.add_argument("--workers", default="1,2,4", help="comma list of worker counts to sweep")
    a = ap.parse_args()
    paths = [p for p in a.pdfs for _ in range(a.reps)]
    sizes = sum(os.path.getsize(p) for p in a.pdfs) / 1e6
    print(f"cpu_count={os.cpu_count()}  workload={len(paths)} extractions "
          f"({len(a.pdfs)} pdfs × {a.reps}, {sizes:.1f} MB set)")
    print(f"{'workers':>7} | {'threads(s)':>10} | {'procs(s)':>9} | {'proc speedup':>12}")
    for w in [int(x) for x in a.workers.split(",")]:
        tt = _run(paths, ThreadPoolExecutor, w)
        pt = _run(paths, ProcessPoolExecutor, w)
        print(f"{w:>7} | {tt:>10.2f} | {pt:>9.2f} | {tt/pt:>11.2f}x")


if __name__ == "__main__":
    main()
