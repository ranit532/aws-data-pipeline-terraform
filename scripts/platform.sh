#!/usr/bin/env bash
# Day/night switch for the parts of the platform that cost money while idle.
#
#   scripts/platform.sh up      start of day: create EKS + VPC + NAT, deploy the dashboard, print its URL (~20-25 min)
#   scripts/platform.sh down    end of day: remove the dashboard, its load balancer, EKS, VPC and NAT (~15 min)
#   scripts/platform.sh status  what is running now and roughly what it costs per hour
#
# What it never touches: the data platform (S3 data, Glue, Lambda, Athena, Step
# Functions, SNS, KMS, the dbt build). Those are serverless: they cost nothing
# while idle and keep working when the dashboard is down, including uploads,
# pipeline runs and `make dashboard-local`.
#
# The switch position is kept in terraform/runtime.auto.tfvars (git-ignored), so
# a later `make apply` keeps whatever state you left it in.
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
TF="$ROOT/terraform"
SWITCH="$TF/runtime.auto.tfvars"
# Uses your normal AWS credentials (AWS_PROFILE), like every other make target.
export AWS_REGION="${AWS_REGION:-$(aws configure get region 2>/dev/null || true)}"
[[ -n "$AWS_REGION" ]] || { echo "Set AWS_REGION or a region in your AWS profile." >&2; exit 1; }

NAME_PREFIX="$(terraform -chdir="$TF" output -json dashboard 2>/dev/null | python3 -c 'import json,sys; d=json.load(sys.stdin); print(d["cluster_name"] if d else "")' 2>/dev/null || true)"
CLUSTER="${NAME_PREFIX:-actuarial-platform-dev-eks}"
NAMESPACE="actuarial"

log() { printf '\n==> %s\n' "$*"; }
cluster_status() { aws eks describe-cluster --name "$CLUSTER" --query cluster.status --output text 2>/dev/null || echo "NONE"; }

set_switch() {
  printf '# Written by scripts/platform.sh: the dashboard day/night switch.\ndashboard_running = %s\n' "$1" > "$SWITCH"
}

apply() {
  log "terraform apply (dashboard_running = $1)"
  set_switch "$1"
  terraform -chdir="$TF" apply -auto-approve -input=false -no-color \
    | grep -E '^(Plan|Apply complete)|will be (created|destroyed)|^Error' || true
  # Fail loudly if the apply did not finish.
  terraform -chdir="$TF" plan -detailed-exitcode -input=false -no-color >/dev/null 2>&1 \
    || { echo "Terraform still has pending changes: run 'make plan' to see why." >&2; exit 1; }
}

up() {
  log "Starting the dashboard stack"
  apply true
  log "Building and deploying the dashboard (CodeBuild)"
  "$ROOT/scripts/deploy_dashboard.sh"
  log "Up. The data pipeline was never down; the dashboard URL is above."
}

down() {
  if [[ "$(cluster_status)" == "ACTIVE" ]]; then
    # Delete the app first: its Service owns the load balancer, which AWS
    # creates outside Terraform. Removing it here stops it from being orphaned
    # (and billed) and from blocking the VPC deletion.
    log "Removing the dashboard and its load balancer from $CLUSTER"
    KCFG="$(mktemp)"; trap 'rm -f "$KCFG"' EXIT
    if aws eks update-kubeconfig --name "$CLUSTER" --kubeconfig "$KCFG" >/dev/null \
       && KUBECONFIG="$KCFG" kubectl get namespace "$NAMESPACE" >/dev/null 2>&1; then
      KUBECONFIG="$KCFG" kubectl delete namespace "$NAMESPACE" --timeout=10m
    elif ! KUBECONFIG="$KCFG" kubectl version --request-timeout=10s >/dev/null 2>&1; then
      echo "Cannot reach the cluster API (is your public IP still in dashboard_allowed_cidrs?)." >&2
      echo "Fix that, or delete namespace '$NAMESPACE' another way, then run this again." >&2
      exit 1
    fi
  fi
  apply false
  aws ssm put-parameter --name "/${CLUSTER%-eks}/dashboard-url" --overwrite --type String \
    --value "stopped: run scripts/platform.sh up" >/dev/null 2>&1 || true
  log "Down. Idle cost is now only storage and a few cents a day for KMS / Secrets Manager."
}

status() {
  local cs nat lbs
  cs="$(cluster_status)"
  nat="$(aws ec2 describe-nat-gateways --filter Name=state,Values=available,pending \
          Name=tag:Name,Values="${CLUSTER%-eks}-dashboard*" --query 'length(NatGateways)' --output text 2>/dev/null || echo 0)"
  lbs="$(aws elbv2 describe-load-balancers --query "length(LoadBalancers[?contains(LoadBalancerName, 'k8s-actuaria')])" --output text 2>/dev/null || echo 0)"
  echo "Switch (runtime.auto.tfvars): $(grep -o 'true\|false' "$SWITCH" 2>/dev/null || echo 'not set (defaults to on)')"
  echo "EKS cluster $CLUSTER: $cs"
  echo "NAT gateways: $nat   Dashboard load balancers: $lbs"
  echo "Dashboard URL: $(aws ssm get-parameter --name "/${CLUSTER%-eks}/dashboard-url" --query Parameter.Value --output text 2>/dev/null || echo n/a)"
  if [[ "$cs" == "ACTIVE" ]]; then
    echo "Running cost while up: roughly US\$0.25-0.35/hour (EKS control plane ~0.10, NAT ~0.06, load balancer ~0.03, nodes ~0.05-0.15)."
  else
    echo "Dashboard stack is off: no hourly compute cost."
  fi
}

case "${1:-}" in
  up) up ;;
  down) down ;;
  status) status ;;
  *) echo "usage: $0 up|down|status" >&2; exit 2 ;;
esac
