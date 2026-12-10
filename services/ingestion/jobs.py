"""Redis job queue shared by the upload API and the workers."""
import json
import os
import time
import uuid

import redis

from pipeline import COLLECTION, document_id

QUEUE = "ingest:queue"
DEAD = "ingest:failed"
DATA_DIR = os.getenv("UPLOAD_DIR", "/data/uploads")


def connect():
    return redis.Redis.from_url(os.getenv("REDIS_URL", "redis://redis:6379/0"), decode_responses=True, socket_timeout=30)


def doc_key(doc_id):
    return f"ingest:doc:{COLLECTION}:{doc_id}"


def submit(r, data: bytes, filename: str):
    """Queue a document unless identical content is already queued or indexed."""
    doc_id = document_id(data)
    key = doc_key(doc_id)
    job = {"job_id": str(uuid.uuid4()), "doc_id": doc_id, "filename": filename, "attempt": 1}
    # SET NX is atomic, so two concurrent uploads cannot both be queued.
    claim = {"status": "queued", "filename": filename, "job_id": job["job_id"]}
    if not r.set(key, json.dumps(claim), nx=True):
        current = json.loads(r.get(key))
        if current["status"] != "failed":
            return {"doc_id": doc_id, "status": "duplicate", "existing": current}
        r.set(key, json.dumps(claim))
    os.makedirs(DATA_DIR, exist_ok=True)
    with open(os.path.join(DATA_DIR, doc_id), "wb") as f:
        f.write(data)
    r.lpush(QUEUE, json.dumps(job))
    return {"doc_id": doc_id, "status": "queued", "job_id": job["job_id"]}


def set_status(r, job, status, **extra):
    r.set(doc_key(job["doc_id"]), json.dumps(
        {"status": status, "filename": job["filename"], "job_id": job["job_id"],
         "updated": time.time(), **extra}))
