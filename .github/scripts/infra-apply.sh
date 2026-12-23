#!/usr/bin/env bash
# Usage: infra-apply.sh <staging|prod> auto|approved
#   auto      plans network, cluster, data in order and applies each SAFE plan exactly as
#             saved. At the first UNSAFE one it stops and writes hold_<env>=<hash of its changes>.
#   approved  plans again and applies the unsafe plan the owner saw (HOLD=<hash>) and the safe
#             ones around it. Another unsafe plan stops it: that one needs its own approval.
# Plans hold secrets: they stay in RUNNER_TEMP, and only action, type and address are shown.
set -euo pipefail
env=$1 mode=$2
[[ $env =~ ^(staging|prod)$ && $mode =~ ^(auto|approved)$ ]] || exit 2
: "${TF_VAR_operator_cidrs:?set the OPERATOR_CIDRS secret of this environment}"
here=$(dirname "$0")
summary=${GITHUB_STEP_SUMMARY:-/dev/null}
log=$RUNNER_TEMP/log
checked=""

# A run that waited must not undo a newer commit.
git fetch -q --depth=1 origin main
git diff --quiet HEAD FETCH_HEAD -- infra || {
  echo "::error::infra/ on main changed since this run started; the newer run applies it"
  exit 1
}

fail() {
  grep -A8 'Error' "$log" | head -40 | "$here/redact.sh"
  exit 1
}

for layer in network cluster data; do
  dir=infra/live/$env/$layer
  echo "== $layer"
  terraform -chdir="$dir" init -input=false >"$log" 2>&1 || fail
  terraform -chdir="$dir" plan -input=false -no-color -lock-timeout=5m -out="$RUNNER_TEMP/plan" >"$log" 2>&1 || fail
  status=0
  terraform -chdir="$dir" show -json "$RUNNER_TEMP/plan" |
    python3 -I -B "$here/infra_classify.py" >"$RUNNER_TEMP/changes" || status=$?
  [[ $status == 0 || $status == 10 ]] || exit 1
  {
    echo "### $env $layer"
    echo '```'
    "$here/redact.sh" <"$RUNNER_TEMP/changes"
    echo '```'
  } | tee -a "$summary"
  if [ "$status" = 10 ]; then
    hash=$(sha256sum "$RUNNER_TEMP/changes" | cut -c1-16)
    if [ "$mode" = auto ]; then
      echo "hold_$env=$hash" >>"$GITHUB_OUTPUT"
      echo "$env $layer and the layers after it wait for the owner's approval" | tee -a "$summary"
      exit 0
    fi
    [ -z "$checked" ] || {
      echo "::error::$layer has changes nobody has approved yet; start the workflow again to see and approve them"
      exit 1
    }
    [ "$hash" = "${HOLD:?}" ] || {
      echo "::error::the plan is not the one that was approved; start the workflow again"
      exit 1
    }
    checked=yes
  fi
  # Progress and errors only: attribute values stay out of the log.
  terraform -chdir="$dir" apply -input=false -no-color -lock-timeout=5m "$RUNNER_TEMP/plan" 2>&1 |
    tee "$log" | "$here/redact.sh" |
    sed -nE '/^[^ ].*: (Creat|Modif|Destr|Still)|^(Apply complete|No changes)|Error|^[│╷╵]/p'
  rm -f "$RUNNER_TEMP/plan"
  echo "- $layer applied" >>"$summary"
done
