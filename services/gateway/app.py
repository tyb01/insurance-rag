"""API gateway: the public entry point. Calls retrieval, then generation."""
import asyncio
import logging
import os
import time
import uuid

import httpx
from fastapi import FastAPI, Header, HTTPException, Response
from prometheus_client import CONTENT_TYPE_LATEST, Counter, Gauge, Histogram, generate_latest
from pydantic import BaseModel, Field

from common.obs import get_logger, log

RETRIEVAL_URL = os.getenv("RETRIEVAL_URL", "http://retrieval:8000")
GENERATION_URL = os.getenv("GENERATION_URL", "http://generation:8000")
MAX_IN_FLIGHT = int(os.getenv("MAX_IN_FLIGHT", "64"))

logger = get_logger()
app = FastAPI(title="Insurance Policy Q&A API")
REQUESTS = Counter("gateway_requests_total", "Queries", ["status"])
LATENCY = Histogram("gateway_latency_seconds", "End-to-end latency",
                    buckets=(.1, .25, .5, 1, 1.5, 2, 3, 5, 8, 13, 20, 30, 60))
IN_FLIGHT = Gauge("gateway_in_flight", "Queries being processed")
in_flight = 0


class Query(BaseModel):
    question: str = Field(min_length=3, max_length=1000)
    top_k: int | None = Field(default=None, ge=1, le=20)
    include_context: bool = False   # used by the evaluation scripts


async def call(client, url, payload, request_id, timeout, attempts):
    for attempt in range(1, attempts + 1):
        try:
            response = await client.post(url, json=payload, timeout=timeout,
                                         headers={"X-Request-ID": request_id})
            response.raise_for_status()
            return response.json()
        except httpx.HTTPError as exc:
            log(logger, "upstream call failed", logging.WARNING,
                request_id=request_id, url=url, attempt=attempt, error=str(exc))
            if attempt == attempts:
                raise
            await asyncio.sleep(0.2 * attempt)


@app.post("/query")
async def query(req: Query, response: Response, x_request_id: str | None = Header(default=None)):
    global in_flight
    request_id = x_request_id or str(uuid.uuid4())
    if in_flight >= MAX_IN_FLIGHT:   # backpressure instead of an ever-growing queue
        REQUESTS.labels("rejected").inc()
        raise HTTPException(503, "Server busy, retry shortly", headers={"Retry-After": "2"})
    in_flight += 1
    IN_FLIGHT.set(in_flight)
    start = time.perf_counter()
    try:
        async with httpx.AsyncClient() as client:
            search = {"question": req.question}
            if req.top_k:
                search["top_k"] = req.top_k
            retrieved = await call(client, f"{RETRIEVAL_URL}/retrieve", search, request_id, 15, 2)
            result = await call(client, f"{GENERATION_URL}/generate",
                                {"question": req.question, "chunks": retrieved["chunks"]},
                                request_id, 100, 1)   # generation does its own retries
    except httpx.HTTPError as exc:
        REQUESTS.labels("error").inc()
        log(logger, "query failed", logging.ERROR, request_id=request_id, error=str(exc))
        raise HTTPException(503, "The service is temporarily unavailable. Please try again.",
                            headers={"X-Request-ID": request_id})
    finally:
        in_flight -= 1
        IN_FLIGHT.set(in_flight)

    elapsed = time.perf_counter() - start
    REQUESTS.labels("ok").inc()
    LATENCY.observe(elapsed)
    timings = {**retrieved["timings"], "llm_ms": result["llm_ms"],
               "total_ms": round(elapsed * 1000, 1)}
    log(logger, "query served", request_id=request_id, abstained=result["abstained"],
        doc_ids=sorted({c["doc_id"][:12] for c in retrieved["chunks"]}), **timings)
    response.headers["X-Request-ID"] = request_id
    body = {"request_id": request_id, "answer": result["answer"],
            "abstained": result["abstained"], "sources": result["sources"],
            "usage": result["usage"], "cost_usd": result["cost_usd"], "timings": timings}
    if req.include_context:
        body["contexts"] = [c["text"] for c in retrieved["chunks"]]
    return body


@app.get("/health")
def health():
    return {"status": "ok"}


@app.get("/metrics")
def metrics():
    return Response(generate_latest(), media_type=CONTENT_TYPE_LATEST)
