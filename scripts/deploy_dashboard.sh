#!/usr/bin/env bash
# Build and deploy the dashboard entirely in AWS: a CodeBuild project inside the
# VPC builds the image, pushes it to ECR and applies the Kubernetes manifests to
# EKS. Nothing runs on this machine except the AWS CLI.
#
# Needs enable_dashboard = true (make plan apply).
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
DASH="$(terraform -chdir="$ROOT/terraform" output -json dashboard)"
[[ "$DASH" != "null" ]] || { echo "Set enable_dashboard = true in terraform.tfvars and run make plan apply first." >&2; exit 1; }
get() { echo "$DASH" | python3 -c "import json,sys; print(json.load(sys.stdin)['$1'])"; }

"$ROOT/scripts/codebuild_run.sh" "$(get deploy_project)"
URL="$(aws ssm get-parameter --name "$(get url_parameter)" --query 'Parameter.Value' --output text)"
echo "Dashboard: $URL  (reachable only from: $(get allowed_cidrs))"
