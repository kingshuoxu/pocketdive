#!/usr/bin/env bash
# Run from a full checkout with the pinned model already listening on loopback.
set -euo pipefail
if [[ $# != 2 || ! $1 =~ ^v([2-9]|10)$ ]]; then
  echo 'Usage: bash evals/planning_v2/run.sh v2|v3|v4|v5|v6|v7|v8|v9|v10 NEW_OUTPUT_DIR' >&2
  exit 64
fi
export PD_PLANNING_SET=$1 OMP_THREAD_LIMIT=1 OPENBLAS_NUM_THREADS=1 OPENCV_FOR_THREADS_NUM=1
export PYTHONDONTWRITEBYTECODE=1
base=c3a78a542eb219799a8b85f5c9a7f83c0e2fcee3
git cat-file -e "$base^{commit}"
python3 - <<'PY'
import json, urllib.request
from evals.planning_v2.experiment import corpus
from ocr_rows import _engine
from pocket_dive import NoRedirect
corpus()
if _engine() is None:
    raise SystemExit("missing verified OCR model")
client = urllib.request.build_opener(urllib.request.ProxyHandler({}), NoRedirect())
with client.open("http://127.0.0.1:8080/health", timeout=5) as response:
    if json.load(response).get("status") != "ok":
        raise SystemExit("model not ready")
PY
mkdir -- "$2"
out=$(cd "$2" && pwd)
tmp=$(mktemp -d)
trap 'rm -rf -- "$tmp"' EXIT
git archive "$base" | tar -x -C "$tmp"
mkdir -p "$tmp/evals"
cp -R evals/planning_v1 evals/planning_v2 "$tmp/evals/"
python3 -c 'from evals.planning_v1.suite import runtime_id; print(runtime_id())' > "$out/runtime.txt"
(
  cd "$tmp"
  for arm in base original; do
    python3 -m evals.planning_v2.experiment "$arm" "$out/$arm.jsonl"
  done
)
for arm in reference matched actions text visible flow ordered graph_rules board; do
  python3 -m evals.planning_v2.experiment "$arm" "$out/$arm.jsonl"
done
python3 -m evals.planning_v2.score "$out" > "$out/summary.json"
