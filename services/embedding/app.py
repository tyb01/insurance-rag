"""Embedding service: the single place where text becomes vectors."""
import os
import time
import uuid
from contextlib import asynccontextmanager
from typing import Literal

from fastapi import FastAPI, Header, Response
from fastembed import TextEmbedding
from prometheus_client import CONTENT_TYPE_LATEST, Counter, Histogram, generate_latest
from pydantic import BaseModel, Field

from common.obs import get_logger, log

MODEL = os.getenv("EMBEDDING_MODEL", "nomic-ai/nomic-embed-text-v1.5")
THREADS = int(os.getenv("EMBEDDING_THREADS", "2"))
BATCH = int(os.getenv("EMBEDDING_BATCH", "8"))
PREFIX = {"document": "search_document: ", "query": "search_query: "}

logger = get_logger()
REQUESTS = Counter("embedding_requests_total", "Embedding requests", ["kind", "status"])
LATENCY = Histogram("embedding_latency_seconds", "Embedding latency", ["kind"],
                    buckets=(.01, .025, .05, .1, .25, .5, 1, 2.5, 5, 10, 30, 60))
state = {}


@asynccontextmanager
async def lifespan(app):
    state["model"] = TextEmbedding(model_name=MODEL, threads=THREADS)
    log(logger, "model loaded", model=MODEL, threads=THREADS)
    yield


app = FastAPI(title="Embedding service", lifespan=lifespan)


class EmbedRequest(BaseModel):
    texts: list[str] = Field(min_length=1, max_length=64)
    kind: Literal["document", "query"]


@app.post("/embed")
def embed(req: EmbedRequest, x_request_id: str | None = Header(default=None)):
    request_id = x_request_id or str(uuid.uuid4())
    start = time.perf_counter()
    try:
        texts = [PREFIX[req.kind] + t for t in req.texts]
        vectors = [v.tolist() for v in state["model"].embed(texts, batch_size=BATCH)]
    except Exception:
        REQUESTS.labels(req.kind, "error").inc()
        logger.exception("embedding failed", extra={"fields": {"request_id": request_id}})
        raise
    elapsed = time.perf_counter() - start
    REQUESTS.labels(req.kind, "ok").inc()
    LATENCY.labels(req.kind).observe(elapsed)
    log(logger, "embedded", request_id=request_id, kind=req.kind,
        count=len(texts), duration_ms=round(elapsed * 1000, 1))
    return {"model": MODEL, "vectors": vectors}


@app.get("/health")
def health():
    return {"status": "ok", "model": MODEL}


@app.get("/metrics")
def metrics():
    return Response(generate_latest(), media_type=CONTENT_TYPE_LATEST)
