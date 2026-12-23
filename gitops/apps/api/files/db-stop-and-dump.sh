#!/bin/sh
# Restore, step 2 of 5: stop the application's writes, then dump what is there now.
# Runs as the database owner: PGHOST PGPORT PGDATABASE PGUSER PGPASSWORD, plus APP_USER.
# /work/source.dump is the dump to be restored; it is checked before anything stops.
set -eu
work=${WORK:-/work}
run() { psql -X -A -t -q -v ON_ERROR_STOP=1 -v app="$APP_USER"; } # SQL on stdin

pg_restore --list "$work/source.dump" >/dev/null

# Writes resume on any failure here. Later failures: the next ArgoCD sync runs
# `api migrate`, which gives the role its login back.
failed() { echo 'ALTER ROLE :"app" LOGIN;' | run; }
trap failed EXIT
trap 'exit 143' INT TERM

date -u +%Y-%m-%dT%H:%M:%SZ >"$work/stopped_at"
echo 'ALTER ROLE :"app" NOLOGIN;' | run
left=1
for _ in $(seq 30); do
  echo "SELECT pg_terminate_backend(pid) FROM pg_stat_activity WHERE usename = :'app';" | run >/dev/null
  left=$(echo "SELECT count(*) FROM pg_stat_activity WHERE usename = :'app';" | run)
  [ "$left" != 0 ] || break
  sleep 1
done
[ "$left" = 0 ] || { echo "the application's sessions did not end" >&2; exit 1; }

# "table rows" of what is there now, for the report.
echo "select 'public.' || table_name || ' ' || (xpath('/row/c/text()',
  query_to_xml(format('select count(*) as c from public.%I', table_name), false, true, '')))[1]::text
  from information_schema.tables where table_schema = 'public' and table_type = 'BASE TABLE' order by 1;" |
  run >"$work/before.rows"

pg_dump --format=custom --file="$work/before.dump"
pg_restore --list "$work/before.dump" >/dev/null
trap - EXIT
echo "writes stopped, safety dump written"
