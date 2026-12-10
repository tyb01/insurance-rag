#!/usr/bin/env bash
# Smoke test, baseline (default top-k), top-k 3 and 10, then the report.
set -euo pipefail
cd "$(dirname "$0")/.."

docker build -q -t rag-eval eval/
run() {
  docker run --rm --network insurance-rag_default --env-file .env \
    --user "$(id -u):$(id -g)" -v "$PWD/eval:/eval" rag-eval "$@"
}

run --tag smoke --limit 6
python3 - <<'PY'
import json, sys
s = json.load(open("eval/results/smoke/summary.json"))
if s["failed_queries"] or any(s["ragas_unscored"].values()):
    sys.exit("Smoke test failed: stopping before the full runs.")
PY

run --tag baseline
run --tag topk3 --top-k 3
run --tag topk10 --top-k 10
python3 eval/make_report.py
