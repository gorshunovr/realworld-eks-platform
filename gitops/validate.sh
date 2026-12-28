#!/usr/bin/env bash
# Renders what ArgoCD would apply in both environments and checks it.
# Needs helm, yq, kubeconform, jq, and promtool or docker/podman; uses kyverno and trivy when installed.
# OUT=<dir> keeps the rendered files. SKIP_CHARTS="name ..." skips remote charts (reported at the end).
set -euo pipefail
cd "$(dirname "$0")"
OUT=${OUT:-$(mktemp -d)}
CACHE=${CHART_CACHE:-${XDG_CACHE_HOME:-$HOME/.cache}/rwp-charts}
SKIP=" ${SKIP_CHARTS:-} "
KUBE=1.36.0
CRDS='https://raw.githubusercontent.com/datreeio/CRDs-catalog/main/{{.Group}}/{{.ResourceKind}}_{{.ResourceAPIVersion}}.json'
PAUSES=(15 45 90) # seconds before each new attempt at a refused download
mkdir -p "$OUT" "$CACHE"

conform() {
  local out rc pause
  for pause in "${PAUSES[@]}" ""; do
    rc=0
    # CRDs themselves have no schema in either catalog.
    out=$(kubeconform -strict -summary -n 8 -kubernetes-version $KUBE -skip CustomResourceDefinition \
      -cache "$CACHE" -schema-location default -schema-location "$CRDS" "$@" 2>&1) || rc=$?
    printf '%s\n' "$out"
    if [ $rc = 0 ] || [ -z "$pause" ] || [[ $out != *'failed downloading schema'* ]]; then
      return $rc
    fi
    echo "trying kubeconform again in ${pause}s: a schema download failed" >&2
    sleep "$pause"
  done
}

facts() { # fake annotations of the cluster secret
  local env=$1 host=example.test
  [ "$env" = prod ] || host=$env.$host
  cat <<EOF
cluster:
  env: $env
  name: rwp-$env
  region: us-east-1
  accountId: "000000000000"
  vpcId: vpc-00000000000000000
  domain: example.test
  host: $host
  karpenterNodeRole: rwp-$env-karpenter-node
  karpenterQueue: rwp-$env-karpenter
  backupBucket: rwp-$env-backup-x
  lokiBucket: rwp-$env-loki-x
  incidentsBucket: rwp-$env-incidents-x
  dbMasterSecretArn: arn:aws:secretsmanager:us-east-1:000000000000:secret:rds!db-x
EOF
}

fetch() { # repo name version -> unpacked chart directory
  local dir=$CACHE/$2-$3 tmp ref pause
  if [ ! -d "$dir" ]; then
    case $1 in
      https://*) ref=("$2" --repo "$1") ;;
      *) ref=("oci://$1/$2") ;;
    esac
    tmp=$(mktemp -d "$CACHE/tmp.XXXXXX")
    for pause in "${PAUSES[@]}" ""; do
      helm pull "${ref[@]}" --version "$3" --untar -d "$tmp" >&2 && break
      rm -rf "$tmp"
      # errexit is off inside $(fetch ...), so the last failure has to be returned.
      [ -n "$pause" ] || return 1
      echo "trying helm pull of $2 $3 again in ${pause}s" >&2
      sleep "$pause"
      mkdir "$tmp"
    done
    [ -d "$dir" ] || mv "$tmp/$2" "$dir"
    rm -rf "$tmp"
  fi
  echo "$dir"
}

render() { # env application-file
  local env=$1 app=$2 name ns chart dir values=${2%.yaml}.values args=()
  name=$(yq '.metadata.name' "$app")
  ns=$(yq '.spec.destination.namespace' "$app")
  chart=$(yq '.spec.source.chart // ""' "$app")
  yq '.spec.source.helm.values' "$app" >"$values"
  if [ -n "$chart" ]; then
    case $SKIP in *" $chart "*) return 0 ;; esac
    dir=$(fetch "$(yq '.spec.source.repoURL' "$app")" "$chart" "$(yq '.spec.source.targetRevision' "$app")")
  else
    dir=$(yq '.spec.source.path' "$app")
    dir=${dir#gitops/}
    if [ "$(yq '.spec.source.helm.valueFiles // [] | length' "$app")" != 0 ]; then
      args+=(-f "$dir/envs/$env.yaml")
    fi
    helm lint --quiet "$dir" ${args[@]+"${args[@]}"} -f "$values" >&2
  fi
  helm template "$name" "$dir" -n "$ns" --include-crds --kube-version $KUBE --api-versions argoproj.io/v1alpha1 --api-versions monitoring.coreos.com/v1 \
    ${args[@]+"${args[@]}"} -f "$values" >"$OUT/$env/$name.yaml"
}

pids=()
for env in staging prod; do
  rm -rf "${OUT:?}/$env"
  mkdir -p "$OUT/$env/apps"
  facts $env >"$OUT/$env/facts"
  helm template rwp platform -f "$OUT/$env/facts" >"$OUT/$env/parent.yaml"
  for name in $(yq -N '.metadata.name' "$OUT/$env/parent.yaml"); do
    app=$OUT/$env/apps/$name.yaml
    n=$name yq 'select(.metadata.name == strenv(n))' "$OUT/$env/parent.yaml" >"$app"
    render $env "$app" &
    pids+=($!)
  done
done
failed=0
for p in "${pids[@]}"; do wait "$p" || failed=1; done
[ $failed = 0 ] || { echo "render failed" >&2; exit 1; }

# The ApplicationSet must pass exactly the facts faked above.
diff <(yq '.spec.template.spec.source.helm.values' bootstrap/appset.yaml | sed -nE 's/^  ([A-Za-z]+):.*/\1/p') \
  <(facts staging | sed -nE 's/^  ([A-Za-z]+):.*/\1/p') || { echo "appset.yaml and facts() differ" >&2; exit 1; }

conform bootstrap/*.yaml "$OUT"/staging/*.yaml "$OUT"/prod/*.yaml

# The api chart with a database operation in it (operations/<env>.yaml is normally empty).
for op in backup restore; do
  rm -rf "$OUT/op" && cp -R apps/api "$OUT/op"
  printf 'id: "20260101000000-1"\ntype: %s\nsource: latest-dump\nrequested: 1767225600\n' "$op" >"$OUT/op/operations/staging.yaml"
  helm template api "$OUT/op" -n app -f "$OUT/op/envs/staging.yaml" -f "$OUT/staging/apps/api.values" >"$OUT/op-$op.yaml"
  grep -q "name: db-op-20260101000000-1" "$OUT/op-$op.yaml"
  conform "$OUT/op-$op.yaml"
done

# Alert rules and dashboard queries (promtool).
platform/monitoring/tests/check.sh

if command -v kyverno >/dev/null; then
  rm -rf "$OUT/kyverno" && cp -R platform/config/tests "$OUT/kyverno"
  yq 'select(.kind == "ValidatingPolicy")' "$OUT/prod/policies.yaml" >"$OUT/kyverno/policy.yaml"
  kyverno test "$OUT/kyverno"
else
  echo "SKIPPED: kyverno tests (CLI not installed)"
fi

if command -v trivy >/dev/null; then
  rm -rf "$OUT/trivy" && mkdir -p "$OUT/trivy"
  for env in staging prod; do
    for a in app-base api frontend; do cp "$OUT/$env/$a.yaml" "$OUT/trivy/$env-$a.yaml"; done
  done
  trivy config --quiet --severity HIGH,CRITICAL --exit-code 1 "$OUT/trivy"
else
  echo "SKIPPED: trivy (not installed)"
fi

[ "$SKIP" = "  " ] || echo "SKIPPED remote charts:$SKIP"
echo "OK (rendered files: $OUT)"
