"""AWS Lambda handler — off-box PDF extract + embed (Phase 3).

The CPU-bound bottleneck in doc ingestion is PDF text extraction (the 2-vCPU box
wall). This Lambda does ONLY extract + chunk + embed — it touches just S3 + OpenAI
(both public), so it needs NO VPC/NAT, and it NEVER hits the rate-limited sources
(NSE/BSE). Fetching stays on-box (single egress, governed) — the box uploads each
fetched PDF to S3, then fans out to this Lambda, which writes an embeddings "bundle"
back to S3 for the on-box dispatcher to batch-write into era_docs via copy-swap.

It REUSES the exact on-box pipeline functions (no rewrite): extract_text, chunk_text,
embed_chunks from ingest_company.

Event (one doc per invocation):
  { "pdf_s3_key": "docs/BSE/SYM/<doc_id>.pdf",   # PDF already in S3 (fetched on-box)
    "doc_id": "<deterministic doc id>",
    "symbol": "SYM", "doc_type": "annual_report", "exchange": "BSE",
    "bucket": "era-market-db",                    # optional (default ERA_S3_BUCKET)
    "result_prefix": "extract_results" }          # optional

Returns / writes to s3://<bucket>/<result_prefix>/<doc_id>.json:
  { ok, doc_id, symbol, doc_type, pages, n_chunks, embed_model, embed_dim,
    chunks: [{chunk_idx, text, tokens, embedding:[...]}], extractor, pipeline_version }
"""
import json
import logging
import os
import tempfile
from pathlib import Path

import boto3

# Reuse the SAME extraction/chunk/embed pipeline as the on-box worker (no rewrite).
from ingest_company import (
    extract_text, chunk_text, embed_chunks,
    EMBED_MODEL, EMBED_DIM, PIPELINE_VERSION,
)
from openai import OpenAI

log = logging.getLogger("era-extract-lambda")
log.setLevel(logging.INFO)

_s3 = boto3.client("s3")
_DEFAULT_BUCKET = os.environ.get("ERA_S3_BUCKET", "era-market-db").replace("s3://", "").split("/")[0]
_openai_client = None   # reused across warm invocations


def _client() -> OpenAI:
    """OpenAI client — key from env (OPENAI_API_KEY) or Secrets Manager
    (ERA_OPENAI_SECRET). Cached across warm invocations."""
    global _openai_client
    if _openai_client is not None:
        return _openai_client
    key = os.environ.get("OPENAI_API_KEY", "").strip()
    if not key:
        secret_id = os.environ.get("ERA_OPENAI_SECRET", "").strip()
        if secret_id:
            sm = boto3.client("secretsmanager")
            raw = sm.get_secret_value(SecretId=secret_id)["SecretString"].strip()
            # secret may be the raw key or a JSON blob {"OPENAI_API_KEY": "..."}
            try:
                key = json.loads(raw).get("OPENAI_API_KEY", raw).strip()
            except (json.JSONDecodeError, AttributeError):
                key = raw
    key = key.split("#")[0].strip()   # tolerate an inline #comment (matches on-box hardening)
    if not key:
        raise RuntimeError("No OpenAI key (set OPENAI_API_KEY or ERA_OPENAI_SECRET)")
    _openai_client = OpenAI(api_key=key)
    return _openai_client


def handler(event, _context):
    bucket = (event.get("bucket") or _DEFAULT_BUCKET).replace("s3://", "").split("/")[0]
    pdf_key = event["pdf_s3_key"]
    doc_id = event["doc_id"]
    prefix = (event.get("result_prefix") or "extract_results").strip("/")
    out_key = f"{prefix}/{doc_id}.json"

    log.info("extract+embed doc_id=%s pdf=s3://%s/%s", doc_id, bucket, pdf_key)
    tmp = Path(tempfile.gettempdir()) / f"{doc_id}.pdf"
    try:
        _s3.download_file(bucket, pdf_key, str(tmp))

        text, pages = extract_text(tmp, log)            # reuse on-box extractor (pypdf)
        if pages == 0:
            return {"ok": False, "doc_id": doc_id, "error": "extraction_failed", "pages": 0}

        chunks = chunk_text(text, doc_id, log)          # reuse on-box chunker (tiktoken)
        if not chunks:
            return {"ok": False, "doc_id": doc_id, "error": "no_text", "pages": pages}

        chunks = embed_chunks(chunks, _client(), log)   # returns a NEW list with 'embedding' added (raises on failure → no zero-vectors)

        bundle = {
            "ok": True, "doc_id": doc_id,
            "symbol": event.get("symbol"), "doc_type": event.get("doc_type"),
            "exchange": event.get("exchange"),
            "pages": pages, "n_chunks": len(chunks),
            "embed_model": EMBED_MODEL, "embed_dim": EMBED_DIM,
            "extractor": "pypdf", "pipeline_version": PIPELINE_VERSION,
            "chunks": chunks,
        }
        body = json.dumps(bundle).encode()
        _s3.put_object(Bucket=bucket, Key=out_key, Body=body,
                       ContentType="application/json")
        log.info("doc_id=%s → %d chunks, bundle s3://%s/%s (%.1f MB)",
                 doc_id, len(chunks), bucket, out_key, len(body) / 1e6)
        return {"ok": True, "doc_id": doc_id, "bundle_s3_key": out_key,
                "n_chunks": len(chunks), "pages": pages}
    finally:
        try:
            tmp.unlink()
        except OSError:
            pass
