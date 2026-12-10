"""Index one document: parse -> chunk -> embed -> upsert. Safe to repeat."""
import hashlib
import os
import uuid

import httpx
from qdrant_client import QdrantClient, models

from chunking import chunk_document, parse_pdf

CHUNK_SIZE = int(os.getenv("CHUNK_SIZE", "512"))
CHUNK_OVERLAP = int(os.getenv("CHUNK_OVERLAP_PCT", "10"))
VECTOR_SIZE = int(os.getenv("VECTOR_SIZE", "768"))
SHARDS = int(os.getenv("QDRANT_SHARDS", "3"))
REPLICATION = int(os.getenv("QDRANT_REPLICATION", "1"))
EMBEDDING_URL = os.getenv("EMBEDDING_URL", "http://embedding:8000")
# One collection per chunking setup, so experiments never mix.
COLLECTION = os.getenv("QDRANT_COLLECTION") or f"policies_c{CHUNK_SIZE}_o{CHUNK_OVERLAP}"


def document_id(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def ensure_collection(client: QdrantClient):
    if client.collection_exists(COLLECTION):
        return
    try:
        client.create_collection(
            COLLECTION,
            vectors_config=models.VectorParams(size=VECTOR_SIZE, distance=models.Distance.COSINE),
            shard_number=SHARDS,
            replication_factor=REPLICATION,
        )
        client.create_payload_index(COLLECTION, "doc_id", models.PayloadSchemaType.KEYWORD)
    except Exception:
        if not client.collection_exists(COLLECTION):  # another worker may have won the race
            raise


def embed(texts, request_id):
    # A new connection per batch lets Docker DNS spread work across replicas.
    response = httpx.post(f"{EMBEDDING_URL}/embed", json={"texts": texts, "kind": "document"},
                          headers={"X-Request-ID": request_id}, timeout=120)
    response.raise_for_status()
    return response.json()["vectors"]


def index_document(client, tokenizer, data, filename, request_id, embed_fn=embed, batch=16):
    doc_id = document_id(data)
    pages = parse_pdf(data)
    chunks = chunk_document(pages, tokenizer, CHUNK_SIZE, CHUNK_OVERLAP)
    ensure_collection(client)
    title = os.path.splitext(filename)[0].replace("-", " ").replace("_", " ")
    for i in range(0, len(chunks), batch):
        group = chunks[i:i + batch]
        vectors = embed_fn([f"{title} | {c['section']}\n{c['text']}" for c in group], request_id)
        client.upsert(COLLECTION, wait=True, points=[
            models.PointStruct(
                # Deterministic ID: re-indexing overwrites instead of duplicating.
                id=str(uuid.uuid5(uuid.NAMESPACE_URL, f"{doc_id}:{c['chunk_index']}")),
                vector=vector,
                payload={**c, "doc_id": doc_id, "filename": filename, "title": title},
            )
            for c, vector in zip(group, vectors)
        ])
    return {"doc_id": doc_id, "pages": len(pages), "chunks": len(chunks),
            "ocr_pages": sum(ocr for _, _, ocr in pages)}
