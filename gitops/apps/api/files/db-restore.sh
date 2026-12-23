#!/bin/sh
# Restore, step 4 of 5: replace the data by /work/source.dump in ONE transaction, and
# commit only if every table has the rows the dump holds. Else nothing changes.
# Tables stay owned by the database owner and the dump carries the application's grants.
# Writes resume at the end, whatever the result.
set -eu
work=${WORK:-/work}
run() { psql -X -q -v ON_ERROR_STOP=1 -v app="$APP_USER" "$@"; }
login() { echo 'ALTER ROLE :"app" LOGIN;' | run; }
trap login EXIT
trap 'exit 143' INT TERM

# "table rows" as the dump holds them.
pg_restore --data-only --file="$work/data.sql" "$work/source.dump"
awk '!inside && /^COPY public\./ { table = $2; rows = 0; inside = 1; next }
     inside && $0 == "\\." { print table, rows; inside = 0; next }
     inside { rows++ }' "$work/data.sql" | sort >"$work/expected.rows"
[ -s "$work/expected.rows" ] || { echo "the dump holds no tables" >&2; exit 1; }

pg_restore --clean --if-exists --file="$work/restore.sql" "$work/source.dump"
while read -r table rows; do
  case $table in *[!a-z_.]*) echo "unexpected table name" >&2; exit 1 ;; esac
  printf "DO \$check\$ BEGIN IF (SELECT count(*) FROM %s) <> %d THEN RAISE EXCEPTION 'wrong row count in %s'; END IF; END \$check\$;\n" \
    "$table" "$rows" "$table"
done <"$work/expected.rows" >"$work/verify.sql"

run --single-transaction -f "$work/restore.sql" -f "$work/verify.sql" >/dev/null

# The report: names and numbers only.
awk -v source="$(cat "$work/source.key")" -v source_time="$(cat "$work/source.time")" \
  -v safety="$(cat "$work/safety.key")" -v stopped="$(cat "$work/stopped_at")" \
  -v restored="$(date -u +%Y-%m-%dT%H:%M:%SZ)" '
  FILENAME ~ /before/ { before[$1] = $2; seen[$1] = 1; next }
  { after[$1] = $2; seen[$1] = 1 }
  END {
    printf "{\"source\":\"%s\",\"source_time\":\"%s\",\"safety\":\"%s\",", source, source_time, safety
    printf "\"stopped_at\":\"%s\",\"restored_at\":\"%s\",\"tables\":{", stopped, restored
    for (t in seen) { printf "%s\"%s\":[%d,%d]", comma, t, before[t], after[t]; comma = "," }
    print "}}"
  }' "$work/before.rows" "$work/expected.rows" >"$work/report.json"
echo "restored and verified"
