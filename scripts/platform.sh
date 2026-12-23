#!/usr/bin/env bash
# Start / pause switch for everything in the platform that can cost money.
#
#   scripts/platform.sh pause    stop all spend: halt running work, switch off the
#                                pipeline triggers, remove the EKS dashboard stack (~15 min)
#   scripts/platform.sh start    switch the triggers back on, recreate the EKS
#                                stack and deploy the dashboard; prints its URL (~20-25 min)
#   scripts/platform.sh start --no-dashboard
#                                triggers only: pipeline and `make dashboard-local`, no EKS
#   scripts/platform.sh status   what is on, and what it costs per hour
#
# Scripts/start.sh and scripts/pause.sh are shortcuts to these. Pause never
# deletes data, the Glue catalog, Lambda code, IAM roles or the dashboard images:
# start brings back the same platform.
#
# What pause does, in order:
#   1. stops running Step Functions executions, Glue job runs and CodeBuild builds
#   2. deletes the dashboard from EKS, so AWS removes its load balancer
#   3. terraform apply with pipeline_paused = true and dashboard_running = false:
#      the schedule and upload rules are disabled (uploads wait in landing/), and
#      the EKS cluster, its nodes, the VPC and the NAT gateway are removed
#
# While paused you pay only for storage (S3 data, ECR images, logs) and the fixed
# monthly KMS key and secret: about US$2-3 a month at this data volume.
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
PREFIX="${CLUSTER%-eks}"          # e.g. actuarial-platform-dev
NAMESPACE="actuarial"
URL_PARAM="/$PREFIX/dashboard-url"

log() { printf '\n==> %s\n' "$*"; }
cluster_status() { aws eks describe-cluster --name "$CLUSTER" --query cluster.status --output text 2>/dev/null || echo "NONE"; }
switch_value() { sed -n "s/^$1 *= *//p" "$SWITCH" 2>/dev/null || true; }

set_switch() { # $1 = dashboard_running, $2 = pipeline_paused
  printf '# Written by scripts/platform.sh (start / pause). Not committed.\ndashboard_running = %s\npipeline_paused   = %s\n' "$1" "$2" > "$SWITCH"
}

apply() {
  log "terraform apply (dashboard_running = $1, pipeline_paused = $2)"
  set_switch "$1" "$2"
  terraform -chdir="$TF" apply -auto-approve -input=false -no-color \
    | grep -E '^(Plan|Apply complete)|will be (created|destroyed|updated)|^Error' || true
  # Fail loudly if the apply did not finish.
  terraform -chdir="$TF" plan -detailed-exitcode -input=false -no-color >/dev/null 2>&1 \
    || { echo "Terraform still has pending changes: run 'make plan' to see why." >&2; exit 1; }
}

stop_running_work() {
  log "Stopping running pipeline work"
  local sm job p arn id
  for sm in $(aws stepfunctions list-state-machines --query "stateMachines[?starts_with(name, '$PREFIX')].stateMachineArn" --output text); do
    for arn in $(aws stepfunctions list-executions --state-machine-arn "$sm" --status-filter RUNNING --query 'executions[].executionArn' --output text); do
      aws stepfunctions stop-execution --execution-arn "$arn" --cause "Paused by scripts/platform.sh" >/dev/null && echo "  stopped execution ${arn##*:}"
    done
  done
  for job in $(aws glue list-jobs --query "JobNames[?starts_with(@, '$PREFIX')]" --output text); do
    for id in $(aws glue get-job-runs --job-name "$job" --query "JobRuns[?JobRunState=='RUNNING' || JobRunState=='STARTING' || JobRunState=='WAITING'].Id" --output text); do
      aws glue batch-stop-job-run --job-name "$job" --job-run-ids "$id" >/dev/null && echo "  stopped Glue run $job/$id"
    done
  done
  for p in $(aws codebuild list-projects --query "projects[?starts_with(@, '$PREFIX')]" --output text); do
    for id in $(aws codebuild list-builds-for-project --project-name "$p" --query 'ids[:5]' --output text); do
      if [[ "$(aws codebuild batch-get-builds --ids "$id" --query 'builds[0].buildStatus' --output text)" == "IN_PROGRESS" ]]; then
        aws codebuild stop-build --id "$id" >/dev/null && echo "  stopped build $id"
      fi
    done
  done
}

remove_dashboard_app() {
  [[ "$(cluster_status)" == "ACTIVE" ]] || return 0
  # Delete the app first: its Service owns the load balancer, which AWS creates
  # outside Terraform. Removing it here stops it from being orphaned (and
  # billed) and from blocking the VPC deletion.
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
}

pause() {
  stop_running_work
  remove_dashboard_app
  apply false true
  aws ssm put-parameter --name "$URL_PARAM" --overwrite --type String \
    --value "paused: run scripts/start.sh" >/dev/null 2>&1 || true
  log "Paused. No compute is running and nothing can trigger a run."
  status
}

start() {
  local dashboard=true
  [[ "${1:-}" == "--no-dashboard" ]] && dashboard=false
  log "Starting the platform (dashboard on EKS: $dashboard)"
  apply "$dashboard" false
  if [[ "$dashboard" == true ]]; then
    log "Building and deploying the dashboard (CodeBuild)"
    "$ROOT/scripts/deploy_dashboard.sh"
  fi
  log "Started. Remember: scripts/pause.sh when you're done."
}

status() {
  local cs nat lbs running
  cs="$(cluster_status)"
  nat="$(aws ec2 describe-nat-gateways --filter Name=state,Values=available,pending \
          Name=tag:Name,Values="$PREFIX-dashboard*" --query 'length(NatGateways)' --output text 2>/dev/null || echo 0)"
  lbs="$(aws elbv2 describe-load-balancers --query "length(LoadBalancers[?contains(LoadBalancerName, 'k8s-actuaria')])" --output text 2>/dev/null || echo 0)"
  running=0
  for sm in $(aws stepfunctions list-state-machines --query "stateMachines[?starts_with(name, '$PREFIX')].stateMachineArn" --output text 2>/dev/null); do
    running=$((running + $(aws stepfunctions list-executions --state-machine-arn "$sm" --status-filter RUNNING --query 'length(executions)' --output text)))
  done
  echo
  echo "Pipeline triggers:  $([[ "$(switch_value pipeline_paused)" == true ]] && echo 'PAUSED (schedule and uploads off)' || echo 'on')"
  echo "Pipeline runs now:  $running"
  echo "EKS cluster:        $cs   NAT gateways: $nat   load balancers: $lbs"
  echo "Dashboard URL:      $(aws ssm get-parameter --name "$URL_PARAM" --query Parameter.Value --output text 2>/dev/null || echo n/a)"
  if [[ "$cs" != "NONE" || "$nat" != "0" || "$lbs" != "0" ]]; then
    echo "Hourly cost:        roughly US\$0.25-0.35 while the EKS stack is up. Run scripts/pause.sh when done."
  else
    echo "Hourly cost:        none (only storage and the fixed KMS key / secret)."
  fi
}

case "${1:-}" in
  pause | down) pause ;;
  start | up) start "${2:-}" ;;
  status) status ;;
  *) echo "usage: $0 start [--no-dashboard] | pause | status" >&2; exit 2 ;;
esac
