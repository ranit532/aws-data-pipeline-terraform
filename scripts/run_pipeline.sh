#!/usr/bin/env bash
# Start one pipeline execution and wait for it to finish.
#   policy admin feed -> Bronze -> Silver (Glue + Lambda, crawler) -> DQ gate -> dbt Gold
# Usage: scripts/run_pipeline.sh
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
TF="terraform -chdir=$ROOT/terraform"
SFN_ARN="$($TF output -raw state_machine_arn)"

EXEC_ARN="$(aws stepfunctions start-execution \
  --state-machine-arn "$SFN_ARN" \
  --input '{"triggered_by":"manual"}' \
  --query executionArn --output text)"
echo "Started: $EXEC_ARN"

while :; do
  STATUS="$(aws stepfunctions describe-execution --execution-arn "$EXEC_ARN" --query status --output text)"
  echo "$(date +%H:%M:%S)  $STATUS"
  [[ "$STATUS" == "RUNNING" ]] || break
  sleep 30
done

[[ "$STATUS" == "SUCCEEDED" ]] || { echo "Pipeline did not succeed; see the Step Functions console, the SNS alert and CloudWatch logs." >&2; exit 1; }
echo "Done. Gold marts are in Glue database $($TF output -json glue_databases | python3 -c 'import json,sys; print(json.load(sys.stdin)["gold"])') (Athena workgroup $($TF output -raw athena_workgroup))."
