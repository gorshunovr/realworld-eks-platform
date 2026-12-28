#!/usr/bin/env bash
# Usage: infra/env.sh <staging|prod> <plan|apply|destroy>
# Run as rwp-deployer with TF_VAR_operator_cidrs='["<your-ip>/32"]'.
set -euo pipefail

usage() {
  echo "usage: $0 <env> <plan|apply|destroy>" >&2
  exit 2
}
[ $# -eq 2 ] || usage
env=$1
action=$2
region=us-east-1
live="$(cd "$(dirname "$0")" && pwd)/live/$env"
[ -d "$live" ] || usage
: "${TF_VAR_operator_cidrs:?set TF_VAR_operator_cidrs, e.g. '[\"203.0.113.7/32\"]'}"

tf() {
  local layer=$1
  shift
  echo "== $env/$layer: $1"
  terraform -chdir="$live/$layer" init -input=false >/dev/null
  terraform -chdir="$live/$layer" "$@"
}

# wait_until <description> <command that prints nothing when done>
wait_until() {
  local what=$1 left
  shift
  for _ in $(seq 90); do
    left=$("$@")
    [ -z "$left" ] && return 0
    echo "waiting for $what"
    sleep 10
  done
  echo "timed out waiting for $what: $left" >&2
  return 1
}

load_balancers() {
  aws elbv2 describe-load-balancers --region "$region" --output text \
    --query "LoadBalancers[?VpcId=='$vpc'].LoadBalancerName"
}

# A records external-dns made for this environment: <zone> <host>.
dns_records() {
  local id
  id=$(aws route53 list-hosted-zones-by-name --dns-name "$1" --query 'HostedZones[0].Id' --output text)
  aws route53 list-resource-record-sets --hosted-zone-id "$id" --output text \
    --query "ResourceRecordSets[?Type=='A' && (Name=='$2.' || Name=='grafana.$2.')].Name"
}

karpenter_instances() {
  aws ec2 describe-instances --region "$region" --output text \
    --filters "Name=tag:eks:eks-cluster-name,Values=rwp-$env" "Name=tag-key,Values=karpenter.sh/nodepool" \
    "Name=instance-state-name,Values=pending,running,shutting-down,stopping,stopped" \
    --query 'Reservations[].Instances[].InstanceId'
}

# Turns off automatic sync of every ArgoCD app and stops running syncs. Prints the apps
# that weren't quiet yet. All apps are checked together, because a running sync of the
# parent writes its children again, with automatic sync on.
unsettled_apps() {
  local json name todo names=""
  # errexit is off inside $(unsettled_apps), and no answer must not look like "done".
  json=$(kubectl -n argocd get applications.argoproj.io -o json) || { echo "(no answer)"; return 0; }
  todo=$(jq -r --arg parent "rwp-$env" '
    [.items[] | {name: .metadata.name, auto: (.spec.syncPolicy.automated != null), op: (.operation != null),
      phase: (.status.operationState.phase // "-")}
      | select(.auto or .op or .phase == "Running" or .phase == "Terminating")]
    | sort_by(.name != $parent) | .[].name' <<<"$json") || { echo "(no answer)"; return 0; }
  for name in $todo; do
    names+="$name "
    kubectl -n argocd patch applications.argoproj.io "$name" --type=merge \
      -p '{"spec":{"syncPolicy":{"automated":null}}}' >/dev/null || true
    # What "argocd app terminate-op" does; it also ends the retries. The test makes it
    # fail, harmlessly, when no sync is running.
    kubectl -n argocd patch applications.argoproj.io "$name" --type=json -p '[
      {"op":"test","path":"/status/operationState/phase","value":"Running"},
      {"op":"replace","path":"/status/operationState/phase","value":"Terminating"}]' >/dev/null 2>&1 || true
  done
  echo "$names"
}

# Kubernetes made load balancers, instances and volumes that Terraform doesn't
# know about. They must go while their controllers still run.
drain_cluster() {
  # Skip only when AWS says the cluster doesn't exist. Any other failure must
  # stop here, or the destroy would orphan load balancers, volumes and nodes.
  local err
  if ! err=$(aws eks describe-cluster --region "$region" --name "rwp-$env" 2>&1 >/dev/null); then
    if grep -q ResourceNotFoundException <<<"$err"; then
      echo "no cluster rwp-$env; nothing to drain"
      return 0
    fi
    echo "can't check cluster rwp-$env, stopping: $err" >&2
    return 1
  fi
  local vpc
  vpc=$(aws eks describe-cluster --region "$region" --name "rwp-$env" \
    --query cluster.resourcesVpcConfig.vpcId --output text)
  KUBECONFIG=$(mktemp)
  export KUBECONFIG
  aws eks update-kubeconfig --region "$region" --name "rwp-$env" >/dev/null

  # 1. The ArgoCD apps: root first (orphaning, so nothing gets recreated), then
  # rwp-<env> and its children, cascading. Sync waves in gitops/ decide the
  # order, so controllers must outlive what they clean up.
  local host="" zone="" app
  if kubectl get crd applications.argoproj.io >/dev/null 2>&1; then
    host=$(kubectl -n argocd get secret in-cluster --ignore-not-found -o jsonpath='{.metadata.annotations.host}')
    zone=$(kubectl -n argocd get secret in-cluster --ignore-not-found -o jsonpath='{.metadata.annotations.domain}')
    kubectl -n argocd scale deployment -l app.kubernetes.io/name=argocd-applicationset-controller --replicas=0
    if [ -n "$(kubectl -n argocd get applications.argoproj.io root --ignore-not-found -o name)" ]; then
      kubectl -n argocd patch applications.argoproj.io root --type=merge -p '{"metadata":{"finalizers":null}}'
      kubectl -n argocd delete applications.argoproj.io root --cascade=orphan
    fi
    for app in $(kubectl -n argocd get applications.argoproj.io -o name); do
      kubectl -n argocd patch "$app" --type=merge \
        -p '{"metadata":{"finalizers":["resources-finalizer.argocd.argoproj.io"]}}'
    done
    # The Ingress goes first, with the app namespace, while external-dns still
    # runs to remove its records. No app may sync by itself any more: the parent
    # would put them back, and api and frontend would retry in the missing
    # namespace. ArgoCD doesn't delete an app during a sync, so none may be running.
    if [ -n "$(kubectl -n argocd get applications.argoproj.io "rwp-$env" --ignore-not-found -o name)" ]; then
      wait_until "running syncs" unsettled_apps
      sleep 10 # a sync that was just being started shows up by now
      wait_until "running syncs" unsettled_apps
      kubectl -n argocd delete applications.argoproj.io app-base --ignore-not-found --wait --timeout=10m
      wait_until "load balancers" load_balancers
      wait_until "DNS records" dns_records "$zone" "$host"
      # Their operator must still run to release them, and the cascade removes
      # it in the same step.
      if kubectl get crd prometheuses.monitoring.coreos.com >/dev/null 2>&1; then
        kubectl delete prometheuses.monitoring.coreos.com,alertmanagers.monitoring.coreos.com --all -A --wait --timeout=5m
      fi
    fi
    kubectl -n argocd delete applications.argoproj.io "rwp-$env" --ignore-not-found --wait --timeout=20m
  fi

  # 2. Load balancers and their DNS records. The deletes catch anything the
  # cascade did not own.
  kubectl delete ingress --all -A --wait --timeout=10m
  kubectl get svc -A -o jsonpath='{range .items[?(@.spec.type=="LoadBalancer")]}{.metadata.namespace} {.metadata.name}{"\n"}{end}' |
    while read -r ns name; do kubectl -n "$ns" delete svc "$name" --wait --timeout=10m </dev/null; done
  wait_until "load balancers" load_balancers
  if [ -n "$host" ]; then
    wait_until "DNS records" dns_records "$zone" "$host"
  fi

  # 3. Volumes: the claims go only after the pods that mount them.
  kubectl delete statefulset --all -A --wait --timeout=10m
  kubectl delete pvc --all -A --wait --timeout=10m

  # 4. Karpenter nodes.
  if kubectl get crd nodepools.karpenter.sh >/dev/null 2>&1; then
    kubectl delete nodepools.karpenter.sh --all --wait --timeout=15m
    kubectl delete nodeclaims.karpenter.sh --all --wait --timeout=15m
  fi
  wait_until "Karpenter instances" karpenter_instances
  # Karpenter removes the instance profiles it made. Their names are outside
  # what the deployer may touch, and they would block deleting the node role.
  if kubectl get crd ec2nodeclasses.karpenter.k8s.aws >/dev/null 2>&1; then
    kubectl delete ec2nodeclasses.karpenter.k8s.aws --all --wait --timeout=10m
  fi
  rm -f "$KUBECONFIG"
  unset KUBECONFIG
}

case $action in
plan | apply)
  # A layer can only be planned once the layers before it are applied.
  for layer in network cluster data argocd; do tf "$layer" "$action"; done
  ;;
destroy)
  if [ "$env" = prod ]; then
    echo "prod has deletion protection; turn it off in live/prod/data first."
    read -r -p "Type 'prod' to continue: " answer
    [ "$answer" = prod ] || exit 1
  fi
  drain_cluster
  for layer in argocd data cluster network; do tf "$layer" destroy; done
  ;;
*) usage ;;
esac
