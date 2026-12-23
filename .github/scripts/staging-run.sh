#!/usr/bin/env bash
# Usage: staging-run.sh up|down
# Builds or removes staging with infra/env.sh from a GitHub machine. The Kubernetes API of
# staging accepts this machine's address only while this script runs. Full Terraform output
# stays in RUNNER_TEMP, because the logs are public.
set -euo pipefail
action=$1
[[ $action =~ ^(up|down)$ ]] || exit 2
: "${OPERATOR_CIDRS:?set the secret OPERATOR_CIDRS in the environment staging-lifecycle}"
here=$(cd "$(dirname "$0")" && pwd)
root=$(cd "$here/../.." && pwd)
name=rwp-staging
log=$RUNNER_TEMP/staging.log

# Prod must be out of this role's reach, or nothing starts. Reads and dry runs only.
refused() { # <what> <command>
  local what=$1 answer
  shift
  if answer=$("$@" 2>&1 >/dev/null); then
    echo "::error::this role can reach prod: $what"
    exit 1
  fi
  grep -qE 'AccessDenied|UnauthorizedOperation|Forbidden|not authorized' <<<"$answer" || {
    echo "::error::no clear refusal: $what"
    "$here/redact.sh" <<<"$answer" | head -3
    exit 1
  }
  echo "refused, as it must be: $what"
}
state=$(sed -nE 's/^ *bucket *= *"([^"]+)".*/\1/p' "$root/infra/live/prod/data/backend.tf")
refused "Terraform state of prod" aws s3api get-object --bucket "$state" --key prod/data.tfstate "$RUNNER_TEMP/never"
refused "the prod cluster" aws eks describe-cluster --name rwp-prod
refused "the prod database" aws rds describe-db-instances --db-instance-identifier rwp-prod-db
refused "the prod database password" aws secretsmanager describe-secret --secret-id rwp/prod/db-master
refused "the image repositories" aws ecr describe-repositories
prod_vpc=$(aws ec2 describe-vpcs --filters Name=tag:Name,Values=rwp-prod --query 'Vpcs[0].VpcId' --output text)
if [ "$prod_vpc" != None ]; then
  refused "the prod network" aws ec2 delete-vpc --vpc-id "$prod_vpc" --dry-run
  for id in $(aws ec2 describe-instances --filters "Name=vpc-id,Values=$prod_vpc" Name=instance-state-name,Values=running \
    --query 'Reservations[].Instances[].InstanceId' --output text); do
    refused "a prod server" aws ec2 terminate-instances --instance-ids "$id" --dry-run
  done
fi

ip=$(curl -fsS -m 10 https://checkip.amazonaws.com)
[[ $ip =~ ^[0-9]+(\.[0-9]+){3}$ ]] || { echo "::error::no IPv4 address"; exit 1; }
both=$(jq -c --arg ip "$ip/32" '. + [$ip] | unique' <<<"$OPERATOR_CIDRS")
export TF_VAR_operator_cidrs=$both
export TF_CLI_ARGS_apply="-auto-approve -input=false -no-color -lock-timeout=5m"
export TF_CLI_ARGS_destroy=$TF_CLI_ARGS_apply

exists() { aws eks describe-cluster --name "$name" --query cluster.name --output text >/dev/null 2>&1; }

# allow <JSON list>: who may reach the Kubernetes API
allow() {
  local have want id
  aws eks wait cluster-active --name "$name"
  have=$(aws eks describe-cluster --name "$name" --output json | jq -c '.cluster.resourcesVpcConfig.publicAccessCidrs | sort')
  want=$(jq -c 'sort' <<<"$1")
  [ "$have" != "$want" ] || return 0
  id=$(aws eks update-cluster-config --name "$name" --query update.id --output text \
    --resources-vpc-config "publicAccessCidrs=$(jq -r 'join(",")' <<<"$1")")
  for _ in $(seq 90); do
    case $(aws eks describe-update --name "$name" --update-id "$id" --query update.status --output text) in
      Successful) return 0 ;;
      Failed | Cancelled) return 1 ;;
    esac
    sleep 10
  done
  return 1
}

# shellcheck disable=SC2317,SC2329 # the trap runs it
close_access() {
  local status=$?
  if exists; then
    allow "$OPERATOR_CIDRS" || { echo "::error::could not remove this machine from the API's address list"; status=1; }
  fi
  exit "$status"
}
trap close_access EXIT

run() { # env.sh, showing only progress and errors
  "$root/infra/env.sh" staging "$1" 2>&1 | tee -a "$log" | "$here/redact.sh" |
    sed -u -nE '/^== |^waiting|timed out|[eE]rror|^[^ ].*: (Creat|Modif|Destr|Still)|^(Apply|Destroy) complete|" deleted/p'
}

wait_for() { # <minutes> <what> <command that prints what is missing>
  local left=$(($1 * 6)) what=$2 missing=
  shift 2
  while [ "$left" -gt 0 ]; do
    missing=$("$@" 2>/dev/null) || missing="no answer"
    [ -n "$missing" ] || { echo "$what: done"; return 0; }
    left=$((left - 1))
    sleep 10
  done
  echo "::error::$what: still waiting for $missing"
  return 1
}

# shellcheck disable=SC2317,SC2329 # wait_for runs it
unhealthy() {
  kubectl --request-timeout=15s -n argocd get applications.argoproj.io -o json | jq -r '
    if (.items | map(.metadata.name) | contains(["api", "frontend", "rwp-staging"])) then
      [.items[] | select(.status.sync.status != "Synced" or .status.health.status != "Healthy") | .metadata.name] | join(" ")
    else "the first applications" end'
}

# shellcheck disable=SC2317,SC2329 # wait_for runs it
firing() { curl -fsS -m 10 localhost:19093/api/v2/alerts | jq -r '[.[].labels | select(.severity == "critical") | .alertname] | join(" ")'; }

if [ "$action" = down ]; then
  if exists; then allow "$both"; fi
  run destroy
  # Every teardown leaves a final snapshot. Keep the newest two.
  aws rds describe-db-snapshots --snapshot-type manual --output json |
    jq -r '[.DBSnapshots[] | select(.DBSnapshotIdentifier | startswith("rwp-staging-db-final-")) | select(.Status == "available")]
      | sort_by(.SnapshotCreateTime) | .[:-2][].DBSnapshotIdentifier' |
    while read -r old; do
      aws rds delete-db-snapshot --db-snapshot-identifier "$old" --query DBSnapshot.DBSnapshotIdentifier --output text
    done
  exit 0
fi

run apply
KUBECONFIG=$RUNNER_TEMP/kubeconfig
export KUBECONFIG
aws eks update-kubeconfig --name "$name" >/dev/null
wait_for 35 "applications healthy" unhealthy
# A new database has no backup yet, which is a critical alert. Don't hand over a false incident.
kubectl -n app create job "db-backup-first-$(date +%s)" --from=cronjob/db-backup >/dev/null
kubectl -n monitoring port-forward svc/alertmanager-operated 19093:9093 >/dev/null 2>&1 &
forward=$!
result=0
wait_for 20 "no critical alert" firing || result=1
kill "$forward" || true
exit "$result"
