#!/usr/bin/env bash
# Store the Anthropic API key for the data agent in AWS Secrets Manager.
#
# SECURITY:
#  * The key is typed at a hidden prompt (not echoed, not saved in shell history).
#  * It is piped to the AWS CLI over stdin, so it never appears in the process list.
#  * It never touches Terraform files or Terraform state.
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
SECRET_ID="$(terraform -chdir="$ROOT/terraform" output -raw anthropic_api_secret_id)"

read -r -s -p "Paste Anthropic API key (input hidden): " API_KEY
echo
[[ -n "$API_KEY" ]] || { echo "Empty key, aborting." >&2; exit 1; }

printf '%s' "$API_KEY" | aws secretsmanager put-secret-value \
  --secret-id "$SECRET_ID" \
  --secret-string file:///dev/stdin \
  --query 'VersionId' --output text >/dev/null
unset API_KEY

echo "Stored in Secrets Manager secret: $SECRET_ID"
echo "Restart the dashboard to pick it up: kubectl -n actuarial rollout restart deployment/dashboard"
