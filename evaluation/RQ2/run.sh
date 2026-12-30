#!/bin/bash
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
exec python3 "$ROOT/evaluation/run.py" --experiment rq2 --out "${1:-$ROOT/results/RQ2}" "${@:2}"
