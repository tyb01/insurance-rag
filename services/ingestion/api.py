"""Upload API for the offline pipeline."""
import json
import os

from fastapi import FastAPI, HTTPException, Response, UploadFile
from prometheus_client import CONTENT_TYPE_LATEST, Counter, generate_latest

import jobs
from common.obs import get_logger, log

MAX_BYTES = int(os.getenv("MAX_UPLOAD_MB", "20")) * 1024 * 1024
logger = get_logger()
app = FastAPI(title="Ingestion API")
r = jobs.connect()
UPLOADS = Counter("ingest_uploads_total", "Upload requests", ["status"])


@app.post("/documents", status_code=202)
def upload(file: UploadFile):
    data = file.file.read(MAX_BYTES + 1)
    name = os.path.basename(file.filename or "document.pdf")
    if len(data) > MAX_BYTES or not data.startswith(b"%PDF"):
        UPLOADS.labels("rejected").inc()
        log(logger, "upload rejected", filename=name, size=len(data))
        raise HTTPException(400, f"Only PDF files up to {MAX_BYTES // 1024 // 1024} MB are accepted")
    result = jobs.submit(r, data, name)
    UPLOADS.labels(result["status"]).inc()
    log(logger, "upload received", filename=name, doc_id=result["doc_id"], status=result["status"])
    return result


@app.get("/documents/{doc_id}")
def status(doc_id: str):
    value = r.get(jobs.doc_key(doc_id))
    if not value:
        raise HTTPException(404, "unknown document")
    return json.loads(value)


@app.get("/health")
def health():
    r.ping()
    return {"status": "ok", "queue_length": r.llen(jobs.QUEUE)}


@app.get("/metrics")
def metrics():
    return Response(generate_latest(), media_type=CONTENT_TYPE_LATEST)
