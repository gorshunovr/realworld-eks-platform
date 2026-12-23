#!/usr/bin/env bash
# Usage: scripts/ops/restore-test.sh <staging|prod>
# Proves both ways back to the data, and writes docs/evidence/restore-<env>.md:
#   1. RDS point-in-time recovery to a temporary instance, row counts against the live database;
#   2. the newest S3 dump restored into a scratch database on that instance, counted too.
# Run as rwp-deployer from an address in operator_cidrs. Takes 20 to 40 minutes.
# Creates one db.t4g.micro, a pod and a Secret, and removes exactly those, also on failure.
# shellcheck disable=SC2329 # guard, delete_instance and cleanup are reached through the EXIT trap
set -euo pipefail

env=${1:-}
[[ $env =~ ^(staging|prod)$ ]] || {
  echo "usage: $0 <staging|prod>" >&2
  exit 2
}
region=us-east-1
export AWS_REGION=$region AWS_DEFAULT_REGION=$region AWS_PAGER=""
root=$(cd "$(dirname "$0")/../.." && pwd)
live=rwp-$env-db
run=$(date -u +%m%d%H%M%S)
target=rwp-$env-restore-$run
pod=restore-test-$run
token=$run-$$-$RANDOM # tags our instance, so cleanup never removes anyone else's
db_requested="" pod_requested=""

die() {
  echo "error: $*" >&2
  exit 1
}

# Every destructive call goes through this.
guard() {
  [[ $1 =~ ^rwp-(staging|prod)-restore-[0-9]+$ ]] || die "refusing to touch '$1': not a *-restore-* instance"
}

rds() { # instance, query
  aws rds describe-db-instances --db-instance-identifier "$1" --query "DBInstances[0].$2" --output text
}

delete_instance() {
  guard "$target"
  local owner left
  if ! owner=$(rds "$target" "TagList[?Key=='RestoreTest'].Value | [0]" 2>"$tmp/err"); then
    grep -q DBInstanceNotFound "$tmp/err" && return 0 # never created
    cat "$tmp/err" >&2
    return 1
  fi
  if [ "$owner" != "$token" ]; then
    echo "not deleting $target: it does not carry this run's tag" >&2
    return 1
  fi
  echo "deleting temporary instance $target"
  # RDS refuses while the instance is still being created or modified.
  for left in $(seq 60 -1 1); do
    aws rds delete-db-instance --db-instance-identifier "$target" \
      --skip-final-snapshot --delete-automated-backups >/dev/null 2>&1 && break
    [ "$(rds "$target" DBInstanceStatus 2>/dev/null)" = deleting ] && break
    [ "$left" -gt 1 ] || return 1
    sleep 30
  done
  aws rds wait db-instance-deleted --db-instance-identifier "$target"
}

cleanup() {
  status=$?
  trap - EXIT INT TERM
  set +e
  if [ -n "$pod_requested" ]; then
    kubectl -n app delete pod,secret "$pod" --ignore-not-found --wait=false
  fi
  if [ -n "$db_requested" ] && ! delete_instance; then
    echo "CLEANUP FAILED: delete the RDS instance $target by hand" >&2
    status=1
  fi
  rm -rf "$tmp"
  exit "$status"
}

for tool in aws kubectl jq python3; do
  command -v "$tool" >/dev/null || die "$tool is not installed"
done
tmp=$(mktemp -d)
trap cleanup EXIT
trap 'exit 130' INT TERM

export KUBECONFIG=$tmp/kubeconfig
aws eks update-kubeconfig --name "rwp-$env" >/dev/null

age() { # ISO time -> seconds ago
  python3 -I -c 'import datetime,sys
t = datetime.datetime.fromisoformat(sys.argv[1].replace("Z", "+00:00"))
print(int((datetime.datetime.now(datetime.timezone.utc) - t).total_seconds()))' "$1"
}

# ---------- what exists now
subnet_group=$(rds "$live" DBSubnetGroup.DBSubnetGroupName)
param_group=$(rds "$live" 'DBParameterGroups[0].DBParameterGroupName')
read -r -a security_groups <<<"$(rds "$live" 'VpcSecurityGroups[].VpcSecurityGroupId')"
restorable=$(rds "$live" LatestRestorableTime)
pitr_rpo=$(age "$restorable")

bucket=$(aws s3api list-buckets --query "Buckets[?starts_with(Name, 'rwp-$env-backup-')].Name | [0]" --output text)
[ "$bucket" != None ] || die "no backup bucket for $env"
read -r dump_key dump_time <<<"$(aws s3api list-objects-v2 --bucket "$bucket" --prefix postgres/ \
  --query 'sort_by(Contents, &LastModified)[-1].[Key, LastModified]' --output text)"
[[ $dump_key == postgres/*.dump ]] || die "no dump in the backup bucket; run the db-backup CronJob first"
dump_rpo=$(age "$dump_time")

# ---------- 1. point-in-time restore
echo "restoring $live to $target (data as of $restorable)"
started=$SECONDS
db_requested=yes
aws rds restore-db-instance-to-point-in-time \
  --source-db-instance-identifier "$live" --target-db-instance-identifier "$target" \
  --use-latest-restorable-time --db-instance-class db.t4g.micro --no-multi-az \
  --db-subnet-group-name "$subnet_group" --vpc-security-group-ids "${security_groups[@]}" \
  --db-parameter-group-name "$param_group" --no-publicly-accessible --no-deletion-protection \
  --tags "Key=RestoreTest,Value=$token" "Key=Project,Value=realworld-eks-platform" "Key=Environment,Value=$env" \
  >/dev/null
aws rds wait db-instance-available --db-instance-identifier "$target" ||
  aws rds wait db-instance-available --db-instance-identifier "$target"
instance_seconds=$((SECONDS - started))
RESTORE_HOST=$(rds "$target" Endpoint.Address)

# A new master password that only this instance has, for CREATE DATABASE.
# RDS cannot set it during a PostgreSQL restore, only afterwards.
guard "$target"
aws rds modify-db-instance --db-instance-identifier "$target" \
  --manage-master-user-password --apply-immediately >/dev/null
for _ in $(seq 40); do
  [ "$(rds "$target" '[DBInstanceStatus, MasterUserSecret.SecretStatus]' | tr '\t' ' ')" = "available active" ] && break
  sleep 15
done
arn=$(rds "$target" MasterUserSecret.SecretArn)
[ "$arn" != None ] || die "RDS made no master secret for $target"
master=$(aws secretsmanager get-secret-value --secret-id "$arn" --query SecretString --output text)
RESTORE_USER=$(jq -r .username <<<"$master")
RESTORE_PASSWORD=$(jq -r .password <<<"$master")
export RESTORE_HOST RESTORE_USER RESTORE_PASSWORD

# ---------- a temporary pod that may reach the databases
# The db-backup label gives it that workload's NetworkPolicies (DNS, PostgreSQL, S3).
image=$(kubectl -n app get cronjob db-backup -o jsonpath='{.spec.jobTemplate.spec.template.spec.initContainers[0].image}')
pod_requested=yes
# Passwords go in on stdin, not on a command line.
jq -n --arg name "$pod" '{apiVersion: "v1", kind: "Secret", metadata: {name: $name, namespace: "app"},
  stringData: {host: env.RESTORE_HOST, username: env.RESTORE_USER, password: env.RESTORE_PASSWORD}}' |
  kubectl create -f - >/dev/null
jq -n --arg name "$pod" --arg image "$image" '
  def from($secret; $key): {valueFrom: {secretKeyRef: {name: $secret, key: $key}}};
  {apiVersion: "v1", kind: "Pod",
   metadata: {name: $name, namespace: "app", labels: {"app.kubernetes.io/name": "db-backup"}},
   spec: {
     restartPolicy: "Never", activeDeadlineSeconds: 3600, automountServiceAccountToken: false,
     securityContext: {runAsNonRoot: true, runAsUser: 10001, runAsGroup: 10001, fsGroup: 10001,
                       seccompProfile: {type: "RuntimeDefault"}},
     containers: [{
       name: "psql", image: $image, command: ["sleep", "3600"],
       securityContext: {allowPrivilegeEscalation: false, readOnlyRootFilesystem: true, capabilities: {drop: ["ALL"]}},
       resources: {requests: {cpu: "100m", memory: "128Mi"}, limits: {memory: "512Mi"}},
       env: [
         {name: "PGSSLMODE", value: "require"},
         ({name: "LIVE_HOST"} + from("db-app"; "host")),
         ({name: "PGPORT"} + from("db-app"; "port")),
         ({name: "APP_DB"} + from("db-app"; "dbname")),
         ({name: "APP_USER"} + from("db-app"; "username")),
         ({name: "APP_PASSWORD"} + from("db-app"; "password")),
         ({name: "RESTORE_HOST"} + from($name; "host")),
         ({name: "RESTORE_USER"} + from($name; "username")),
         ({name: "RESTORE_PASSWORD"} + from($name; "password"))
       ],
       volumeMounts: [{name: "tmp", mountPath: "/tmp"}]
     }],
     volumes: [{name: "tmp", emptyDir: {sizeLimit: "10Gi"}}]
   }}' | kubectl create -f - >/dev/null
kubectl -n app wait --for=condition=Ready "pod/$pod" --timeout=5m >/dev/null

in_pod() { # shell snippet; stdin is passed through
  kubectl -n app exec -i "$pod" -- sh -ec "$1"
}

# "table rows" for every table in schema public.
count_sql="select table_name || ' ' || (xpath('/row/c/text()',
  query_to_xml(format('select count(*) as c from public.%I', table_name), false, true, '')))[1]::text
  from information_schema.tables where table_schema = 'public' and table_type = 'BASE TABLE' order by 1;"
psql="psql -X -A -t -q -v ON_ERROR_STOP=1"

# The app's own role exists in the restored copy too, with the same password.
# The snippets expand inside the pod, not here.
# shellcheck disable=SC2016
in_pod 'PGHOST=$RESTORE_HOST PGUSER=$APP_USER PGPASSWORD=$APP_PASSWORD PGDATABASE=$APP_DB '"$psql" \
  <<<"$count_sql" >"$tmp/pitr"
pitr_rto=$((SECONDS - started))
# shellcheck disable=SC2016
in_pod 'PGHOST=$LIVE_HOST PGUSER=$APP_USER PGPASSWORD=$APP_PASSWORD PGDATABASE=$APP_DB '"$psql" \
  <<<"$count_sql" >"$tmp/live"

# ---------- 2. the newest dump, into a scratch database on the temporary instance
echo "restoring the newest dump into a scratch database"
started=$SECONDS
url=$(aws s3 presign "s3://$bucket/$dump_key" --expires-in 900)
# shellcheck disable=SC2016
printf '%s\n' "$url" | in_pod 'read -r url
  wget -q -O /tmp/db.dump "$url"
  export PGHOST=$RESTORE_HOST PGUSER=$RESTORE_USER PGPASSWORD=$RESTORE_PASSWORD
  createdb --maintenance-db=postgres scratch
  pg_restore --no-owner --no-privileges --exit-on-error --dbname=scratch /tmp/db.dump'
dump_seconds=$((SECONDS - started))
# shellcheck disable=SC2016
in_pod 'PGHOST=$RESTORE_HOST PGUSER=$RESTORE_USER PGPASSWORD=$RESTORE_PASSWORD PGDATABASE=scratch '"$psql" \
  <<<"$count_sql" >"$tmp/dump"

# ---------- report
evidence=$root/docs/evidence/restore-$env.md
mkdir -p "$(dirname "$evidence")"
result=0
python3 -I - "$tmp" "$env" "$pitr_rpo" "$instance_seconds" "$pitr_rto" "$dump_rpo" "$dump_seconds" <<'EOF' >"$tmp/report.md" || result=$?
import datetime, pathlib, sys

tmp, env, pitr_rpo, instance, pitr_rto, dump_rpo, dump_seconds = sys.argv[1:]
counts = {
    name: {t: int(n) for t, n in (line.split() for line in pathlib.Path(tmp, name).read_text().splitlines() if line)}
    for name in ("live", "pitr", "dump")
}
live = counts["live"]
ok = bool(live) and all(
    set(counts[k]) == set(live) and (sum(counts[k].values()) > 0 or sum(live.values()) == 0) for k in ("pitr", "dump")
)


def span(seconds):
    s = int(seconds)
    return f"{s // 3600}h {s % 3600 // 60}m {s % 60}s" if s >= 3600 else f"{s // 60}m {s % 60}s"


print(f"# Restore test: {env}\n")
print(f"{datetime.datetime.now(datetime.timezone.utc):%Y-%m-%d %H:%M} UTC, `scripts/ops/restore-test.sh {env}`. "
      f"Result: **{'PASS' if ok else 'FAIL'}**\n")
print("| Path | Data age when started (RPO) | Time to a usable database (RTO) |")
print("|---|---|---|")
print(f"| Point-in-time recovery | {span(pitr_rpo)} | {span(pitr_rto)} (instance available after {span(instance)}) |")
print(f"| Newest S3 dump | {span(dump_rpo)} | {span(dump_seconds)} to restore, plus {span(instance)} if an instance is needed |")
print("\n## Rows per table\n")
print("| Table | Live | Point-in-time copy | Dump copy |")
print("|---|---|---|---|")
for table in sorted(set().union(*counts.values())):
    print(f"| {table} | " + " | ".join(str(counts[k].get(table, "missing")) for k in ("live", "pitr", "dump")) + " |")
print("\nPass means both copies have every table of the live database and are not empty. "
      "Counts differ by what was written after the restore point or the dump.")
sys.exit(0 if ok else 1)
EOF
[ -s "$tmp/report.md" ] || die "could not build the report"
tee "$evidence" <"$tmp/report.md"
echo "written to docs/evidence/restore-$env.md"
exit "$result"
