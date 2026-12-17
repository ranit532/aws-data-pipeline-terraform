#!/usr/bin/env bash
# Run the dashboard on this machine against the deployed AWS pipeline:
# the FastAPI backend (port 8000) and the React dev server (port 5173, proxies /api).
# Same code and same AWS resources as the EKS deployment; credentials come from
# your AWS profile (AWS_PROFILE) and never leave this machine.
#
# Needs: Python 3.11+, Node 20+, `make apply` done. Stop with Ctrl-C.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
TF="terraform -chdir=${ROOT}/terraform"

aws sts get-caller-identity --query Account --output text >/dev/null \
  || { echo "No working AWS credentials (set AWS_PROFILE)." >&2; exit 1; }

out() { $TF output -raw "$1"; }
export AWS_REGION="$(aws configure get region)"
export ATHENA_WORKGROUP="$(out athena_workgroup)"
export GOLD_DATABASE="$($TF output -json glue_databases | python3 -c 'import json,sys; print(json.load(sys.stdin)["gold"])')"
export SILVER_DATABASE="$($TF output -json glue_databases | python3 -c 'import json,sys; print(json.load(sys.stdin)["silver"])')"
export BRONZE_BUCKET="$($TF output -json buckets | python3 -c 'import json,sys; print(json.load(sys.stdin)["bronze"])')"
export STATE_MACHINE_ARN="$(out state_machine_arn)"
export ANTHROPIC_SECRET_ID="$(out anthropic_api_secret_id)"
export DBT_DEFINITIONS_DIR="${ROOT}/dbt/models/marts"

VENV="${ROOT}/dashboard/backend/.venv"
if [ ! -x "${VENV}/bin/uvicorn" ]; then
  python3 -m venv "$VENV"
  "${VENV}/bin/pip" install -q -r "${ROOT}/dashboard/backend/requirements.txt"
fi
[ -d "${ROOT}/dashboard/frontend/node_modules" ] || (cd "${ROOT}/dashboard/frontend" && npm ci --no-audit --no-fund)

trap 'kill 0' EXIT
(cd "${ROOT}/dashboard/backend" && "${VENV}/bin/uvicorn" app:app --host 127.0.0.1 --port 8000) &
(cd "${ROOT}/dashboard/frontend" && npm run dev -- --host 127.0.0.1 --port 5173 --strictPort) &
echo "Dashboard: http://127.0.0.1:5173   (API: http://127.0.0.1:8000/api/docs)"
wait
