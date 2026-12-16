#!/usr/bin/env bash
# Start one pipeline execution and wait for it to finish.
# Usage: scripts/run_pipeline.sh [--crawl]   (--crawl also refreshes the bronze.raw_statistics table)
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
TF="terraform -chdir=$ROOT/terraform"
SFN_ARN="$($TF output -raw state_machine_arn)"

if [[ "${1:-}" == "--crawl" ]]; then
  CRAWLER="$($TF output -raw bronze_crawler)"
  echo "Starting crawler $CRAWLER (Athena exploration of raw CSV)"
  aws glue start-crawler --name "$CRAWLER" || true
fi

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

[[ "$STATUS" == "SUCCEEDED" ]] || { echo "Pipeline did not succeed; see the Step Functions console and CloudWatch logs." >&2; exit 1; }
echo "Done. Query the Gold tables in Athena workgroup: $($TF output -raw athena_workgroup)"
