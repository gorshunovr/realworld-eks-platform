#!/usr/bin/env bash
# Three short k6 runs (about 3.5 minutes), then the comparison with baseline.json.
# Needs k6 and node; BASE_URL selects the target.
set -euo pipefail
cd "$(dirname "$0")"
out=$(mktemp -d)
for run in 1 2 3; do
  OUT="$out/$run.json" DURATION=${DURATION:-60s} k6 run --quiet load.js
done
node compare.js baseline.json "$out"/[123].json
