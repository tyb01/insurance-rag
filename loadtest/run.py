#!/usr/bin/env python3
"""Run from ~/insurance-rag: writes docs/REPORT.md, commits and zips, then load tests and updates both."""
import csv, json, os, statistics, subprocess, threading, time, urllib.request, urllib.error
from pathlib import Path

ZIP = str(Path.home() / "insurance-rag-submission.zip")
ENV = {**os.environ, "LLM_MODE": "mock"}
Q = ["Does motor insurance cover flooding?", "Does home insurance cover theft?",
     "Does international travel insurance cover medical emergencies?"]
rows, note = [], "Load test had not finished when this report was written."


def sh(cmd, env=None, check=False):
    return subprocess.run(cmd, shell=True, env=env, check=check, text=True, capture_output=True).stdout


def eval_table():
    out = ["| Run | Chunk | Top-k | Relevancy | Faithfulness | Ctx precision | Ctx recall | Correctness | Wrong abstain | Correct abstain | Mean s | P95 s | Cost USD |",
           "|" + "---|" * 13]
    for tag, chunk, k in [("topk3", 512, 3), ("baseline", 512, 5), ("topk10", 512, 10),
                          ("chunk256", 256, 10), ("chunk1024", 1024, 10)]:
        p = Path(f"eval/results/{tag}/summary.json")
        if not p.exists():
            continue
        s = json.loads(p.read_text()); g = s["ragas"]; a = s["abstention"]; l = s["latency_s"]
        v = [tag, chunk, k] + [g[n] for n in ("answer_relevancy", "faithfulness", "llm_context_precision_with_reference", "context_recall", "answer_correctness")]
        v += [f"{a['wrongly_abstained']}/{a['answerable']}", f"{a['correctly_abstained']}/{a['should_abstain']}", l["mean"], l["p95"], s["generation_cost_usd"]]
        out.append("| " + " | ".join(map(str, v)) + " |")
    return "\n".join(out)


def load_section():
    if not rows:
        return note
    out = [note, "", "| Replicas | Users | Req/s | Avg s | P95 s | Error % | CPU % (all containers) | Memory GiB |", "|" + "---|" * 8]
    out += ["| " + " | ".join(map(str, r)) + " |" for r in rows]
    for n in sorted({r[0] for r in rows}):
        sub = [r for r in rows if r[0] == n]
        out += ["", "```mermaid", "xychart-beta", f'  title "Throughput (req/s), {n} replica(s)"',
                "  x-axis [" + ", ".join(f'"{r[1]} users"' for r in sub) + "]", '  y-axis "req/s"',
                "  bar [" + ", ".join(str(r[2]) for r in sub) + "]", "```"]
    return "\n".join(out)


def write_report():
    qs = list(csv.DictReader(open("eval/questions.csv", encoding="utf-8-sig")))
    n = sum(bool((q["verified_by"] or "").strip()) for q in qs)
    Path("docs").mkdir(exist_ok=True)
    Path("docs/REPORT.md").write_text(f"""# Insurance Policy QA: Scalable RAG with RAGOps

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
Reference answers were drafted with AI assistance; {n} of {len(qs)} are marked as manually verified.

{eval_table()}

- Top-k 10 beat 3 and 5 on correctness and recall at higher latency and cost.
- Chunk 256 had the best average correctness and lower cost than 512, but cross-document recall fell from 0.61 to 0.33.
- Chunk 1024 had the highest recall but lower correctness, more wrong abstentions and the highest cost.
- Chosen setting: chunk 512, top-k 10, to keep cross-document coverage. Each setting ran once, so small differences may be noise.

## Load test (mock LLM, so it excludes real LLM latency and rate limits)
{load_section()}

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
""")


def commit():
    sh("git add -A && git commit -m 'Final report, load test'")
    sh(f"git archive --format=zip -o {ZIP} HEAD", check=True)


def one(url="http://localhost:8010/query", i=0):
    t = time.time()
    try:
        req = urllib.request.Request(url, json.dumps({"question": Q[i % 3]}).encode(), {"Content-Type": "application/json"})
        urllib.request.urlopen(req, timeout=60).read()
        return True, time.time() - t
    except Exception:
        return False, time.time() - t


def level(replicas, users, seconds=10):
    done, stats = [], []
    end = time.time() + seconds
    def user(i):
        while time.time() < end:
            ok, d = one(i=i); done.append((ok, d))
            if not ok:
                time.sleep(0.5)
    ts = [threading.Thread(target=user, args=(i,)) for i in range(users)]
    start = time.time()
    for t in ts: t.start()
    time.sleep(seconds / 2)
    stats = sh("docker ps -q --filter label=com.docker.compose.project=insurance-rag | xargs docker stats --no-stream --format '{{.CPUPerc}};{{.MemUsage}}'")
    for t in ts: t.join()
    cpu = mem = 0.0
    for line in stats.split():
        if ";" in line:
            c, m = line.split(";")
            cpu += float(c.strip("%"))
            for unit, f in (("GiB", 1), ("MiB", 1 / 1024), ("KiB", 1 / 1048576)):
                if m.endswith(unit): mem += float(m[:-3]) * f
    good = sorted(d for ok, d in done if ok)
    row = [replicas, users, round(len(good) / (time.time() - start), 2),
           round(statistics.mean(good), 3) if good else "-",
           round(good[int(0.95 * (len(good) - 1))], 3) if good else "-",
           round(100 * (len(done) - len(good)) / max(1, len(done)), 1), round(cpu), round(mem, 2)]
    rows.append(row); print(row, flush=True)


write_report(); commit()
print("REPORT AND ZIP READY:", ZIP, flush=True)
try:
    for n in (1, 2, 4):
        sh(f"docker compose up -d --scale gateway={n} --scale embedding={n} --scale retrieval={n} --scale generation={n}", env=ENV, check=True)
        if sh("docker compose exec -T generation printenv LLM_MODE").strip() != "mock":
            raise SystemExit("generation is not in mock mode; load test skipped")
        for _ in range(45):
            if one()[0]: break
            time.sleep(2)
        time.sleep(10)
        for users in (1, 10, 25, 50, 100):
            level(n, users)
    note = "Each level ran for 10 seconds on one machine. CPU and memory are one sample taken mid-run."
except BaseException as exc:
    note = f"Load test incomplete: {exc}"
finally:
    sh("docker compose up -d --scale gateway=2 --scale embedding=2 --scale retrieval=2 --scale generation=2",
       env={**os.environ, "LLM_MODE": "live"})
    Path("loadtest").mkdir(exist_ok=True)
    Path("loadtest/run.py").write_text(Path(__file__).read_text())
    with open("loadtest/results.csv", "w", newline="") as f:
        w = csv.writer(f)
        w.writerow("replicas,users,req_per_s,avg_s,p95_s,error_pct,cpu_pct,mem_gib".split(","))
        w.writerows(rows)
    write_report(); commit()
    print("FINAL ZIP:", ZIP)
