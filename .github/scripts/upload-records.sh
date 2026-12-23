#!/usr/bin/env bash
# Uploads the incident records in $RECORDS (base64 JSON {"records/<env>/<name>.md": text})
# to the incidents bucket of their environment. BUCKETS is "<env>=<bucket> ...", found by an
# earlier job: this one runs in the environment "agent", which only the incident role trusts.
# Needs also what s3-incidents.sh needs.
set -euo pipefail
# shellcheck source=.github/scripts/s3-incidents.sh
. "$(dirname "$0")/s3-incidents.sh"
json=$(base64 -d <<<"$RECORDS")
while read -r key; do
  [[ $key =~ ^records/(staging|prod)/[0-9]{4}-[0-9]{2}-[0-9]{2}-issue-[0-9]+\.md$ ]] || { echo "bad record key" >&2; exit 1; }
  env=${BASH_REMATCH[1]}
  bucket=$(tr ' ' '\n' <<<"$BUCKETS" | sed -n "s/^$env=//p")
  [ -n "$bucket" ] || { echo "::warning::no incidents bucket for $env, record lost"; continue; }
  jq -r --arg key "$key" '.[$key]' <<<"$json" >"$RUNNER_TEMP/record.md"
  with_incident_role "$env" aws s3 cp "$RUNNER_TEMP/record.md" "s3://$bucket/$key" --only-show-errors
done < <(jq -r 'keys[]' <<<"$json")
