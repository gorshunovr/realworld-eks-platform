#!/usr/bin/env bash
# The alert bridge self-test, rule syntax, rule unit tests, and every PromQL expression in the dashboards.
# Uses promtool, or runs it from the Prometheus image with docker or podman.
set -euo pipefail
cd "$(dirname "$0")/.."
python3 -I tests/bridge_test.py
# The agent's pipeline scripts, tested here so that the required check "gitops" runs them.
for t in ../../../.github/scripts/tests/test_*.py; do python3 -I -B "$t"; done
image=docker.io/prom/prometheus:v3.17.0@sha256:a6f2ddb4d32d78318cb4b13444db5bc15121785be19b74599ae1067a9a20761c

tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
mkdir "$tmp/files" "$tmp/tests"
cp files/rules.yaml "$tmp/files/"
cp tests/rules_test.yaml "$tmp/tests/"
# Each dashboard query as a recording rule, so promtool parses it.
# shellcheck disable=SC2016 # $__rate_interval and $search are Grafana's, not the shell's
{
  printf 'groups:\n  - name: dashboards\n    rules:\n'
  jq -r '.panels[].targets[] | select(.datasource.type == "prometheus") | .expr
    | gsub("\\$__rate_interval"; "5m") | "      - record: dashboard:query\n        expr: " + tojson' files/dashboards/*.json
} >"$tmp/files/dashboards.yaml"
chmod -R a+rX "$tmp"

if command -v promtool >/dev/null; then
  run() { (cd "$tmp" && promtool "$@"); }
else
  engine=$(command -v docker || command -v podman) || { echo "need promtool, docker or podman" >&2; exit 1; }
  run() { "$engine" run --rm -v "$tmp:/w:ro" -w /w --entrypoint promtool "$image" "$@"; }
fi
run check rules --lint=none files/rules.yaml files/dashboards.yaml
run test rules tests/rules_test.yaml
