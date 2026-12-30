#!/bin/bash
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
OUT="${1:-$ROOT/results/RQ3}"
bash "$ROOT/evaluation/RQ1/run.sh" "$OUT/rq1" "${@:2}"
exec python3 "$ROOT/evaluation/nested-loto.py" --out "$OUT" --rq1 "$OUT/rq1" "${@:2}"
