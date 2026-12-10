# Insurance Policy QA: Scalable RAG with RAGOps

## Architecture
```mermaid
flowchart LR
  U[Client] --> LB[Nginx load balancer]
  LB --> G[Gateway replicas]
  G --> R[Retrieval replicas]
  G --> GEN[Generation replicas]
  R --> E[Embedding replicas]
  R --> Q[(Qdrant 3 nodes, 3 shards, replication 2)]
  GEN --> LLM[OpenRouter LLM]
  P[PDF upload] --> API[Ingest API] --> RQ[(Redis queue)] --> W[Ingest workers]
  W --> E
  W --> Q
  PR[Prometheus + cAdvisor] --> GF[Grafana]
  AL[Alloy] --> LK[Loki] --> GF
```
All internal service calls go through Nginx. Offline ingestion and online query share only Qdrant and the embedding service.

Embedding: nomic-embed-text-v1.5. LLM: openai/gpt-4o-mini via OpenRouter. Dataset: five UBL Insurers policy wordings in `data/raw/`.

## Evaluation (Ragas, 50 questions, judge gemini-3.1-flash-lite)
Reference answers were drafted with AI assistance; 0 of 50 are marked as manually verified.

| Run | Chunk | Top-k | Relevancy | Faithfulness | Ctx precision | Ctx recall | Correctness | Wrong abstain | Correct abstain | Mean s | P95 s | Cost USD |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| topk3 | 512 | 3 | 0.6115 | 0.6432 | 0.4125 | 0.55 | 0.4417 | 13/40 | 10/10 | 1.8244 | 4.095 | 0.009877 |
| baseline | 512 | 5 | 0.6487 | 0.6684 | 0.4108 | 0.6646 | 0.528 | 11/40 | 10/10 | 1.8508 | 4.911 | 0.019111 |
| topk10 | 512 | 10 | 0.7413 | 0.7447 | 0.3974 | 0.8021 | 0.593 | 6/40 | 10/10 | 2.435 | 5.216 | 0.033211 |
| chunk256 | 256 | 10 | 0.7898 | 0.7526 | 0.455 | 0.7458 | 0.6294 | 5/40 | 10/10 | 1.9755 | 4.327 | 0.0218 |
| chunk1024 | 1024 | 10 | 0.6572 | 0.7014 | 0.4338 | 0.8417 | 0.5605 | 10/40 | 10/10 | 2.9038 | 5.974 | 0.069391 |

- Top-k 10 beat 3 and 5 on correctness and recall at higher latency and cost.
- Chunk 256 had the best average correctness and lower cost than 512, but cross-document recall fell from 0.61 to 0.33.
- Chunk 1024 had the highest recall but lower correctness, more wrong abstentions and the highest cost.
- Chosen setting: chunk 512, top-k 10, to keep cross-document coverage. Each setting ran once, so small differences may be noise.

## Load test (mock LLM, so it excludes real LLM latency and rate limits)
Results are in the section at the end of this report.

## Failure tests performed
| Test | Result |
|---|---|
| Embedding replica killed | Requests kept returning 200 |
| Qdrant leader node killed | New leader elected, requests succeeded (first took 4.1 s) |
| Ingest worker killed mid-job | Job recovered, queries unaffected |
| LLM API unavailable | Clean HTTP 503 |
| Generation service stopped | ServiceUnavailable and TargetDown alerts fired |
| Unanswerable and irrelevant questions | 10/10 abstained |
| Duplicate and invalid documents | Covered by `tests/test_ingestion.py` |

## Monitoring and logging
Grafana dashboard, three or more alerts (latency, error rate, availability) and Loki logs with a request ID traced across services. No API key found in application logs for the hour checked.

## Limitations
- Nginx is a single point of failure; all replicas run on one machine.
- Motor and Personal Accident PDFs are scans, so OCR errors remain.
- The home PDF repeats pages 7-8 as 9-10; the domestic policy states two different baggage proof thresholds.
- cAdvisor is privileged and Alloy reads the Docker socket.
- Only two parameters (top-k, chunk size) were tested; the assignment asks for three.

## Improvements
Reranking or hybrid search, a third experiment (overlap or LLM model), longer load tests with the real LLM, and multi-host deployment.

## Load test results (mock LLM, 10 s per level)

| replicas | users | req_per_s | avg_s | p95_s | error_pct | cpu_pct | mem_gib |
|---|---|---|---|---|---|---|---|
| 1 | 1 | 1.16 | 0.859 | 0.87 | 0.0 | 31 | 3.63 |
| 1 | 10 | 10.7 | 0.903 | 1.022 | 0.0 | 111 | 3.69 |
| 1 | 25 | 22.6 | 1.087 | 1.308 | 0.0 | 261 | 3.76 |
| 1 | 50 | 33.56 | 1.436 | 1.981 | 0.0 | 342 | 3.86 |
| 1 | 100 | 32.66 | 1.875 | 2.737 | 58.6 | 434 | 3.89 |
| 2 | 1 | 1.16 | 0.864 | 0.874 | 0.0 | 33 | 4.95 |
| 2 | 10 | 10.58 | 0.905 | 1.008 | 0.0 | 170 | 4.97 |
| 2 | 25 | 24.17 | 0.99 | 1.47 | 0.0 | 428 | 5.02 |
| 2 | 50 | 36.22 | 1.312 | 1.865 | 0.0 | 716 | 5.1 |
| 2 | 100 | 38.18 | 2.444 | 3.686 | 0.0 | 725 | 5.17 |
| 4 | 1 | 1.16 | 0.861 | 0.875 | 0.0 | 51 | 7.09 |
| 4 | 10 | 11.08 | 0.89 | 0.968 | 0.0 | 259 | 7.06 |
| 4 | 25 | 24.97 | 0.963 | 1.255 | 0.0 | 512 | 7.13 |
| 4 | 50 | 36.32 | 1.323 | 1.803 | 0.0 | 754 | 7.23 |

```mermaid
xychart-beta
  title "Throughput at 50 users"
  x-axis ["1 replica", "2 replicas", "4 replicas"]
  y-axis "req/s"
  bar [33.56, 36.22, 36.32]
```

The 4 replicas / 100 users level was not completed.

## Bottleneck analysis
- 1 replica, 100 users: 58.6% errors, likely backpressure rejections (64 in-flight limit).
- 2 replicas, 100 users: 0% errors, 38 req/s, P95 3.7 s.
- Throughput levels off near 36 req/s. CPU reached 754% of 800% (8 cores), so host CPU is the likely limit.
- Improvements: more hosts, query embedding cache, tuned embedding threads.
