"""Query the RAG gateway with the question set, then score the answers with Ragas.

Answerable questions get Ragas metrics. Unanswerable and irrelevant questions are
scored only on abstention.
"""
import argparse
import csv
import json
import math
import os
import statistics
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import requests
from langchain_core.embeddings import Embeddings
from langchain_openai import ChatOpenAI
from ragas import EvaluationDataset, SingleTurnSample, evaluate
from ragas.embeddings import LangchainEmbeddingsWrapper
from ragas.llms import LangchainLLMWrapper
from ragas.metrics import (AnswerCorrectness, Faithfulness, LLMContextPrecisionWithReference,
                           LLMContextRecall, ResponseRelevancy)
from ragas.run_config import RunConfig

GATEWAY = os.getenv("GATEWAY_URL", "http://lb:80")
EMBED = os.getenv("EMBEDDING_URL", "http://lb:8101")
LLM_BASE = os.getenv("LLM_BASE_URL", "https://openrouter.ai/api/v1")
KEY = os.getenv("OPENROUTER_API_KEY", "").strip().strip("\"'")
JUDGE = os.getenv("JUDGE_MODEL", "google/gemini-3.1-flash-lite")
NEGATIVE = {"unanswerable", "irrelevant"}


class ServiceEmbeddings(Embeddings):
    """Reuse the system's own embedding service."""

    def embed_documents(self, texts):
        out = []
        for i in range(0, len(texts), 64):
            r = requests.post(f"{EMBED}/embed", timeout=60,
                              json={"texts": texts[i:i + 64], "kind": "query"})
            r.raise_for_status()
            out += r.json()["vectors"]
        return out

    def embed_query(self, text):
        return self.embed_documents([text])[0]


def ask(row, top_k):
    body = {"question": row["question"], "include_context": True}
    if top_k:
        body["top_k"] = top_k
    error = ""
    for attempt in range(3):
        start = time.perf_counter()
        try:
            r = requests.post(f"{GATEWAY}/query", json=body, timeout=120)
            r.raise_for_status()
            data = r.json()
            contexts = [c["text"] if isinstance(c, dict) else c for c in data.get("contexts") or []]
            return {**row, "answer": data["answer"], "abstained": bool(data["abstained"]),
                    "contexts": contexts, "latency_s": round(time.perf_counter() - start, 3),
                    "cost_usd": data.get("cost_usd") or 0, "error": ""}
        except Exception as exc:
            error = str(exc)[:200]
            time.sleep(2 * (attempt + 1))
    return {**row, "answer": "", "abstained": False, "contexts": [], "latency_s": None,
            "cost_usd": 0, "error": error}


def mean(values):
    values = [v for v in values if v is not None and not math.isnan(v)]
    return round(statistics.mean(values), 4) if values else None


def percentile(values, q):
    values = sorted(values)
    return values[max(0, math.ceil(q * len(values)) - 1)] if values else None


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--tag", required=True, help="name of this configuration")
    p.add_argument("--top-k", type=int)
    p.add_argument("--limit", type=int, help="smoke test: only N questions, spread across the set")
    p.add_argument("--questions", default="/eval/questions.csv")
    p.add_argument("--out", default="/eval/results")
    args = p.parse_args()
    if not KEY:
        raise SystemExit("OPENROUTER_API_KEY is not set")

    with open(args.questions, encoding="utf-8-sig") as f:
        rows = list(csv.DictReader(f))
    if args.limit:
        rows = rows[::max(1, len(rows) // args.limit)][:args.limit]

    print(f"querying {len(rows)} questions ...")
    with ThreadPoolExecutor(int(os.getenv("EVAL_QUERY_WORKERS", "2"))) as pool:
        results = list(pool.map(lambda r: ask(r, args.top_k), rows))
    failed = [r for r in results if r["error"]]
    for r in failed:
        print("  FAILED", r["id"], r["error"])
    ok = [r for r in results if not r["error"]]

    answerable = [r for r in ok if r["category"] not in NEGATIVE]
    negative = [r for r in ok if r["category"] in NEGATIVE]
    scores = {}
    if answerable:
        llm = LangchainLLMWrapper(ChatOpenAI(model=JUDGE, base_url=LLM_BASE, api_key=KEY,
                                             temperature=0, timeout=90, max_retries=3))
        emb = LangchainEmbeddingsWrapper(ServiceEmbeddings())
        metrics = [ResponseRelevancy(strictness=1), Faithfulness(),
                   LLMContextPrecisionWithReference(), LLMContextRecall(), AnswerCorrectness()]
        samples = [SingleTurnSample(user_input=r["question"], response=r["answer"],
                                    reference=r["reference_answer"],
                                    retrieved_contexts=r["contexts"] or ["(nothing retrieved)"])
                   for r in answerable]
        frame = evaluate(EvaluationDataset(samples=samples), metrics=metrics, llm=llm,
                         embeddings=emb, raise_exceptions=False,
                         run_config=RunConfig(max_workers=int(os.getenv("EVAL_WORKERS", "8")),
                                              timeout=180)).to_pandas()
        names = [m.name for m in metrics]
        for r, (_, s) in zip(answerable, frame.iterrows()):
            scores[r["id"]] = {n: float(s[n]) for n in names}
    else:
        names = []

    out = Path(args.out) / args.tag
    out.mkdir(parents=True, exist_ok=True)
    fields = ["id", "category", "question", "reference_answer", "answer", "abstained",
              "latency_s", "cost_usd", "error"] + names
    with open(out / "details.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=fields, extrasaction="ignore")
        w.writeheader()
        for r in results:
            w.writerow({**r, **scores.get(r["id"], {})})

    latencies = [r["latency_s"] for r in ok]
    summary = {
        "tag": args.tag, "top_k": args.top_k or "default", "judge": JUDGE,
        "questions": len(results), "failed_queries": len(failed),
        "ragas": {n: mean([s[n] for s in scores.values()]) for n in names},
        "ragas_unscored": {n: sum(math.isnan(s[n]) for s in scores.values()) for n in names},
        "ragas_by_category": {
            c: {n: mean([scores[r["id"]][n] for r in answerable if r["category"] == c])
                for n in names}
            for c in sorted({r["category"] for r in answerable})},
        "abstention": {
            "should_abstain": len(negative),
            "correctly_abstained": sum(r["abstained"] for r in negative),
            "answerable": len(answerable),
            "wrongly_abstained": sum(r["abstained"] for r in answerable)},
        "latency_s": {"mean": mean(latencies), "p50": percentile(latencies, 0.5),
                      "p95": percentile(latencies, 0.95)},
        "generation_cost_usd": round(sum(r["cost_usd"] for r in ok), 6),
    }
    (out / "summary.json").write_text(json.dumps(summary, indent=2))
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()
