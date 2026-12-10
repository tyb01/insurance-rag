"""Offline test: in-memory Qdrant and Redis, fake embedder and tokenizer.
Run: python tests/test_ingestion.py"""
import json, os, sys, tempfile
os.environ["UPLOAD_DIR"] = tempfile.mkdtemp()
os.environ["INGEST_BACKOFF_SECONDS"] = "0"
os.environ["CHUNK_SIZE"] = "50"
root = os.path.join(os.path.dirname(__file__), "..")
sys.path[:0] = [root, os.path.join(root, "services", "ingestion")]

import fakeredis, pymupdf
from qdrant_client import QdrantClient
from tokenizers import Tokenizer, models, pre_tokenizers

import jobs, pipeline, worker

tok = Tokenizer(models.WordLevel({"[UNK]": 0}, unk_token="[UNK]"))
tok.pre_tokenizer = pre_tokenizers.Whitespace()

def pdf(image_only=False):
    doc = pymupdf.open(); page = doc.new_page()
    text = "SECTION 1 THEFT COVER\n" + "\n".join("The company covers theft following forcible entry." for _ in range(30))
    page.insert_text((40, 50), text, fontsize=10)
    if image_only:  # turn the page into a picture to exercise OCR
        pix = page.get_pixmap(dpi=200); scan = pymupdf.open()
        p = scan.new_page(); p.insert_image(p.rect, pixmap=pix); return scan.tobytes()
    return doc.tobytes()

fake = lambda texts, rid: [[0.1] * pipeline.VECTOR_SIZE for _ in texts]
r, q = fakeredis.FakeRedis(decode_responses=True), QdrantClient(":memory:")

def run(embed_fn=fake):
    while raw := r.rpop(jobs.QUEUE):
        worker.process(r, q, tok, json.loads(raw), embed_fn=embed_fn)

def status(doc_id):
    return json.loads(r.get(jobs.doc_key(doc_id)))

good = pdf()
a = jobs.submit(r, good, "Home-Policy.pdf"); run()
n = q.count(pipeline.COLLECTION).count
assert status(a["doc_id"])["status"] == "indexed" and n > 1, status(a["doc_id"])
point = q.scroll(pipeline.COLLECTION, limit=1)[0][0].payload
assert point["page"] == 1 and point["section"].startswith("SECTION 1") and point["token_count"] <= 50
print("PASS index", n, "chunks")

assert jobs.submit(r, good, "copy.pdf")["status"] == "duplicate"
pipeline.index_document(q, tok, good, "Home-Policy.pdf", "x", embed_fn=fake)
assert q.count(pipeline.COLLECTION).count == n
print("PASS duplicate prevention")

bad = jobs.submit(r, b"%PDF-1.7 garbage", "bad.pdf"); run()
assert status(bad["doc_id"])["status"] == "failed" and r.llen(jobs.DEAD) == 1
print("PASS invalid document")

calls = []
def down(texts, rid):
    calls.append(1); raise ConnectionError("embedding down")
retry = pdf()
b = jobs.submit(r, retry, "retry.pdf"); run(down)
assert len(calls) == 3 and status(b["doc_id"])["status"] == "failed"
assert jobs.submit(r, retry, "retry.pdf")["status"] == "queued"; run()
assert status(b["doc_id"])["status"] == "indexed"
print("PASS bounded retries and resubmit")

res = pipeline.index_document(q, tok, pdf(image_only=True), "scan.pdf", "x", embed_fn=fake)
assert res["ocr_pages"] == 1 and res["chunks"] > 0, res
print("PASS OCR fallback", res["chunks"], "chunks")
