"""Ingestion worker. Run several copies to ingest in parallel."""
import json
import logging
import os
import socket
import threading
import time

from prometheus_client import Counter, Histogram, start_http_server
from qdrant_client import QdrantClient
from tokenizers import Tokenizer

import jobs
from chunking import InvalidDocument
from common.obs import get_logger, log
from pipeline import COLLECTION, index_document

MAX_ATTEMPTS = int(os.getenv("INGEST_MAX_ATTEMPTS", "3"))
BACKOFF = float(os.getenv("INGEST_BACKOFF_SECONDS", "5"))
logger = get_logger()
DOCS = Counter("ingest_documents_total", "Documents processed", ["status"])
CHUNKS = Counter("ingest_chunks_total", "Chunks indexed")
DURATION = Histogram("ingest_document_seconds", "Time per document",
                     buckets=(1, 5, 10, 30, 60, 120, 300, 600))


def process(r, client, tokenizer, job, **kwargs):
    start = time.perf_counter()
    fields = {"request_id": job["job_id"], "doc_id": job["doc_id"], "filename": job["filename"]}
    jobs.set_status(r, job, "processing")
    try:
        with open(os.path.join(jobs.DATA_DIR, job["doc_id"]), "rb") as f:
            data = f.read()
        result = index_document(client, tokenizer, data, job["filename"], job["job_id"], **kwargs)
    except Exception as exc:
        permanent = isinstance(exc, InvalidDocument)
        log(logger, "ingestion failed", logging.ERROR, error=str(exc),
            attempt=job["attempt"], permanent=permanent, **fields)
        if not permanent and job["attempt"] < MAX_ATTEMPTS:
            time.sleep(BACKOFF * job["attempt"])
            jobs.set_status(r, job, "queued")
            r.lpush(jobs.QUEUE, json.dumps({**job, "attempt": job["attempt"] + 1}))
        else:
            jobs.set_status(r, job, "failed", error=str(exc))
            r.lpush(jobs.DEAD, json.dumps(job))
            DOCS.labels("failed").inc()
        return
    elapsed = time.perf_counter() - start
    jobs.set_status(r, job, "indexed", chunks=result["chunks"], pages=result["pages"])
    DOCS.labels("indexed").inc()
    CHUNKS.inc(result["chunks"])
    DURATION.observe(elapsed)
    log(logger, "document indexed", duration_ms=round(elapsed * 1000, 1),
        collection=COLLECTION, **{**fields, **result})


def start_heartbeat(r, me):
    def beat():
        while True:
            try:
                r.set(f"ingest:alive:{me}", 1, ex=120)
            except Exception:
                logger.exception("heartbeat failed")
            time.sleep(5)
    r.set(f"ingest:alive:{me}", 1, ex=120)
    threading.Thread(target=beat, daemon=True).start()


def recover_orphans(r, me):
    """Requeue jobs held by workers whose heartbeat has expired."""
    for key in r.scan_iter("ingest:processing:*"):
        owner = key.split(":", 2)[2]
        if owner != me and not r.exists(f"ingest:alive:{owner}"):
            while r.lmove(key, jobs.QUEUE, "RIGHT", "LEFT"):
                log(logger, "recovered orphaned job", logging.WARNING, dead_worker=owner)


def main():
    r = jobs.connect()
    client = QdrantClient(url=os.getenv("QDRANT_URL", "http://qdrant:6333"), timeout=60)
    tokenizer = Tokenizer.from_file(os.getenv("TOKENIZER_PATH", "/app/tokenizer.json"))
    tokenizer.no_truncation()
    start_http_server(9100)
    me = socket.gethostname()
    start_heartbeat(r, me)
    mine = f"ingest:processing:{socket.gethostname()}"
    while r.lmove(mine, jobs.QUEUE, "RIGHT", "LEFT"):  # recover work after a crash
        pass
    log(logger, "worker ready", collection=COLLECTION)
    while True:
        try:
            recover_orphans(r, me)
            raw = r.blmove(jobs.QUEUE, mine, 5, "RIGHT", "LEFT")
            if raw:
                process(r, client, tokenizer, json.loads(raw))
                r.lrem(mine, 1, raw)
        except Exception:
            logger.exception("worker loop error")
            time.sleep(5)


if __name__ == "__main__":
    main()
