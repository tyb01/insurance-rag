# Insurance Policy RAG System

## Quick start
Prerequisites: Docker with Compose, PDFs in `data/raw/`, `.env` (see `.env.example`).

    docker compose up --build -d

## Ingestion API (port 8001)
| Method | Path | Purpose |
|---|---|---|
| POST | /documents | Upload a PDF (form field `file`) |
| GET | /documents/{doc_id} | Indexing status |
| GET | /health | Health and queue length |
| GET | /metrics | Prometheus metrics |

Interactive docs: http://localhost:8001/docs
