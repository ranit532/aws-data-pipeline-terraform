#!/usr/bin/env bash
# Build the dashboard image, push it to ECR and deploy it to the EKS cluster.
# Needs enable_dashboard = true (terraform apply), Docker, kubectl.
#
# Usage: scripts/deploy_dashboard.sh [IMAGE_TAG]   (default: current git commit)
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
TF="terraform -chdir=$ROOT/terraform"
out() { $TF output -json "$1"; }
py() { python3 -c "import json,sys; d=json.load(sys.stdin); print($1)"; }

DASH="$(out dashboard)"
[[ "$DASH" != "null" ]] || { echo "Set enable_dashboard = true in terraform.tfvars and run make plan apply first." >&2; exit 1; }
CLUSTER="$(echo "$DASH" | py 'd["cluster_name"]')"
REPO="$(echo "$DASH" | py 'd["ecr_repository"]')"
REGION="$(aws configure get region || echo "${AWS_REGION:-ap-south-1}")"
REGION="${AWS_REGION:-$REGION}"
TAG="${1:-$(git -C "$ROOT" rev-parse --short HEAD)$([[ -n "$(git -C "$ROOT" status --porcelain)" ]] && echo "-dirty-$(date +%s)")}"
CIDRS_JSON="$(echo "$DASH" | py 'json.dumps(d["allowed_cidrs"])')"
CIDRS="$(echo "$DASH" | py '", ".join(d["allowed_cidrs"])')"

echo "→ Building $REPO:$TAG"
aws ecr get-login-password --region "$REGION" | docker login --username AWS --password-stdin "${REPO%%/*}" >/dev/null
docker build --platform linux/amd64 -f "$ROOT/dashboard/Dockerfile" -t "$REPO:$TAG" "$ROOT"
docker push "$REPO:$TAG"

echo "→ Deploying to $CLUSTER"
aws eks update-kubeconfig --name "$CLUSTER" --region "$REGION" >/dev/null

OVERLAY="$ROOT/dashboard/k8s/overlays/generated"   # git-ignored
mkdir -p "$OVERLAY"
GOLD="$(out glue_databases | py 'd["gold"]')"
SILVER="$(out glue_databases | py 'd["silver"]')"
cat > "$OVERLAY/kustomization.yaml" <<YAML
apiVersion: kustomize.config.k8s.io/v1beta1
kind: Kustomization
resources:
  - ../../base
images:
  - name: dashboard
    newName: $REPO
    newTag: "$TAG"
configMapGenerator:
  - name: dashboard-config
    behavior: replace
    literals:
      - AWS_REGION=$REGION
      - ATHENA_WORKGROUP=$($TF output -raw athena_workgroup)
      - GOLD_DATABASE=$GOLD
      - SILVER_DATABASE=$SILVER
      - ANTHROPIC_SECRET_ID=$($TF output -raw anthropic_api_secret_id)
patches:
  - target: {kind: Service, name: dashboard}
    patch: |-
      - op: replace
        path: /spec/loadBalancerSourceRanges
        value: $CIDRS_JSON
YAML

kubectl apply -k "$OVERLAY"
kubectl -n actuarial rollout status deployment/dashboard --timeout=5m

echo "→ Waiting for the load balancer address"
for _ in $(seq 1 60); do
  HOST="$(kubectl -n actuarial get svc dashboard -o jsonpath='{.status.loadBalancer.ingress[0].hostname}' 2>/dev/null || true)"
  [[ -n "$HOST" ]] && break
  sleep 10
done
echo "Dashboard: http://${HOST:-<pending: kubectl -n actuarial get svc dashboard>}  (reachable only from: ${CIDRS:-dashboard_allowed_cidrs})"
