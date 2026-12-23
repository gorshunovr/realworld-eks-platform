#!/usr/bin/env bash
# Usage: changed.sh <extended regex of paths>
# Writes run=true when a file changed since $BASE_SHA matches, or anything in .github/.
# Required checks must always report, so jobs skip steps instead of using path filters.
set -euo pipefail
run=true
if git cat-file -e "${BASE_SHA:-none}^{commit}" 2>/dev/null; then
  files=$(git diff --name-only "$BASE_SHA" HEAD)
  grep -qE "$1|^\.github/" <<<"$files" || run=false
fi
echo "run=$run" | tee -a "${GITHUB_OUTPUT:-/dev/null}"
