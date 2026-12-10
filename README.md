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

## Deployment
1. Install Docker with Compose. Copy `.env.example` to `.env` and set `OPENROUTER_API_KEY` and `GRAFANA_PASSWORD`.
2. `docker compose up --build -d`
3. Index the documents: `for f in data/raw/*.pdf; do curl -F "file=@$f" http://localhost:8001/documents; done`

## API
- `POST http://localhost:8010/query` with `{"question": "...", "top_k": 10, "include_context": false}`
- `POST http://localhost:8001/documents` (PDF upload), `GET http://localhost:8001/documents/{doc_id}` (status)
- Grafana: http://localhost:3000

## Dataset, evaluation and report
- Dataset: UBL Insurers policy wordings (https://ublinsurers.com/media/policy-wordings), copies in `data/raw/`
- Evaluation questions and reference answers: `eval/questions.csv`; results: `eval/results/REPORT.md`
- Load test: `loadtest/`; technical report: `docs/REPORT.md`
