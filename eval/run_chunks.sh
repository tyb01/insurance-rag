#!/usr/bin/env bash
# Chunk size experiment: index into policies_c256_o10 and policies_c1024_o10,
# evaluate each at top-k 10, then switch back to 512.
set -euo pipefail
cd "$(dirname "$0")/.."
export CHUNK_OVERLAP_PCT=10 TOP_K=10

switch_to() {
  CHUNK_SIZE="$1" docker compose up -d --no-deps ingest-api ingest-worker retrieval
}
trap 'echo "restoring chunk size 512"; switch_to 512' EXIT

wait_for() {  # wait_for <description> <command...>
  local what="$1"; shift
  for _ in $(seq 90); do "$@" >/dev/null 2>&1 && return 0; sleep 2; done
  echo "timed out waiting for $what"; exit 1
}

index_all() {
  wait_for "ingest API" curl -fs http://localhost:8001/health
  local ids=() id status
  for f in data/raw/*.pdf; do
    id=$(curl -fsS -F "file=@$f" http://localhost:8001/documents |
         python3 -c 'import json,sys; print(json.load(sys.stdin)["doc_id"])')
    ids+=("$id")
  done
  for id in "${ids[@]}"; do
    for _ in $(seq 180); do
      status=$(curl -fsS "http://localhost:8001/documents/$id" |
               python3 -c 'import json,sys; print(json.load(sys.stdin)["status"])')
      [[ $status == indexed || $status == failed ]] && break
      sleep 5
    done
    echo "$id $status"
    [[ $status == indexed ]] || { echo "indexing did not finish"; exit 1; }
  done
}

for size in 256 1024; do
  echo "=== chunk size $size ==="
  switch_to "$size"
  index_all
  wait_for "retrieval" curl -fs -m 60 -X POST http://localhost:8010/query \
    -H 'Content-Type: application/json' -d '{"question": "Does motor insurance cover flooding?"}'
  docker compose exec -T retrieval python -c \
    "import urllib.request as u; print(u.urlopen('http://127.0.0.1:8000/health').read().decode())" |
    tee /dev/stderr | grep -q "policies_c${size}_o10"
  docker run --rm --network insurance-rag_default --env-file .env \
    --user "$(id -u):$(id -g)" -v "$PWD/eval:/eval" rag-eval --tag "chunk$size" --top-k 10
done

python3 eval/make_report.py
