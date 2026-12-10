"""Retrieval service: embed the question, search Qdrant, return ranked chunks."""
import logging
import os
import time
import uuid

import httpx
from fastapi import FastAPI, Header, HTTPException, Response
from prometheus_client import CONTENT_TYPE_LATEST, Counter, Histogram, generate_latest
from pydantic import BaseModel, Field
from qdrant_client import QdrantClient

from common.obs import get_logger, log

EMBEDDING_URL = os.getenv("EMBEDDING_URL", "http://embedding:8000")
CHUNK_SIZE = os.getenv("CHUNK_SIZE", "512")
OVERLAP = os.getenv("CHUNK_OVERLAP_PCT", "10")
COLLECTION = os.getenv("QDRANT_COLLECTION") or f"policies_c{CHUNK_SIZE}_o{OVERLAP}"
TOP_K = int(os.getenv("TOP_K", "5"))
ATTEMPTS = 3

logger = get_logger()
app = FastAPI(title="Retrieval service")
qdrant = QdrantClient(url=os.getenv("QDRANT_URL", "http://qdrant:6333"), timeout=5)

REQUESTS = Counter("retrieval_requests_total", "Retrieval requests", ["status"])
LATENCY = Histogram("retrieval_stage_seconds", "Latency per stage", ["stage"],
                    buckets=(.005, .01, .025, .05, .1, .25, .5, 1, 2.5, 5, 10))
TOP_SCORE = Histogram("retrieval_top_score", "Best similarity score per query",
                      buckets=(.3, .4, .5, .55, .6, .65, .7, .75, .8, .9, 1))


class RetrieveRequest(BaseModel):
    question: str = Field(min_length=3, max_length=1000)
    top_k: int = Field(default=TOP_K, ge=1, le=20)


def embed_query(question, request_id):
    for attempt in range(1, ATTEMPTS + 1):
        try:
            response = httpx.post(f"{EMBEDDING_URL}/embed",
                                  json={"texts": [question], "kind": "query"},
                                  headers={"X-Request-ID": request_id}, timeout=10)
            response.raise_for_status()
            return response.json()["vectors"][0]
        except httpx.HTTPError as exc:
            log(logger, "embedding call failed", logging.WARNING,
                request_id=request_id, attempt=attempt, error=str(exc))
            if attempt == ATTEMPTS:
                raise
            time.sleep(0.2 * attempt)


@app.post("/retrieve")
def retrieve(req: RetrieveRequest, x_request_id: str | None = Header(default=None)):
    request_id = x_request_id or str(uuid.uuid4())
    try:
        start = time.perf_counter()
        vector = embed_query(req.question, request_id)
        embedded = time.perf_counter()
        hits = qdrant.query_points(COLLECTION, query=vector, limit=req.top_k,
                                   with_payload=True).points
        done = time.perf_counter()
    except Exception as exc:
        REQUESTS.labels("error").inc()
        log(logger, "retrieval failed", logging.ERROR, request_id=request_id, error=str(exc))
        raise HTTPException(503, "Retrieval is temporarily unavailable")

    LATENCY.labels("embedding").observe(embedded - start)
    LATENCY.labels("qdrant").observe(done - embedded)
    REQUESTS.labels("ok").inc()
    if hits:
        TOP_SCORE.observe(hits[0].score)
    chunks = [{"score": round(h.score, 4), **{k: h.payload[k] for k in
               ("doc_id", "filename", "title", "page", "page_end", "section",
                "chunk_index", "text")}} for h in hits]
    timings = {"embedding_ms": round((embedded - start) * 1000, 1),
               "qdrant_ms": round((done - embedded) * 1000, 1)}
    log(logger, "retrieved", request_id=request_id, collection=COLLECTION,
        doc_ids=sorted({c["doc_id"][:12] for c in chunks}),
        top_score=chunks[0]["score"] if chunks else None, **timings)
    return {"request_id": request_id, "chunks": chunks, "timings": timings}


@app.get("/health")
def health():
    if not qdrant.collection_exists(COLLECTION):
        raise HTTPException(503, f"collection {COLLECTION} not found")
    return {"status": "ok", "collection": COLLECTION}


@app.get("/metrics")
def metrics():
    return Response(generate_latest(), media_type=CONTENT_TYPE_LATEST)
