#!/usr/bin/env bash
# Start an AWS CodeBuild project, wait for it, and show the end of its log.
# Usage: scripts/codebuild_run.sh <project-name> [env overrides as NAME=VALUE ...]
set -euo pipefail

PROJECT="$1"; shift
OVERRIDES=()
for kv in "$@"; do
  OVERRIDES+=("name=${kv%%=*},value=${kv#*=},type=PLAINTEXT")
done

ARGS=(--project-name "$PROJECT" --query 'build.id' --output text)
[[ ${#OVERRIDES[@]} -gt 0 ]] && ARGS+=(--environment-variables-override "${OVERRIDES[@]}")
BUILD_ID="$(aws codebuild start-build "${ARGS[@]}")"
echo "Started $BUILD_ID"

while :; do
  read -r STATUS PHASE < <(aws codebuild batch-get-builds --ids "$BUILD_ID" \
    --query 'builds[0].[buildStatus,currentPhase]' --output text)
  echo "$(date +%H:%M:%S)  $STATUS  $PHASE"
  [[ "$STATUS" == "IN_PROGRESS" ]] || break
  sleep 20
done

GROUP="$(aws codebuild batch-get-builds --ids "$BUILD_ID" --query 'builds[0].logs.groupName' --output text)"
STREAM="$(aws codebuild batch-get-builds --ids "$BUILD_ID" --query 'builds[0].logs.streamName' --output text)"
if [[ "$GROUP" != "None" && "$STREAM" != "None" ]]; then
  echo "---- last log lines ($GROUP) ----"
  aws logs get-log-events --log-group-name "$GROUP" --log-stream-name "$STREAM" --limit 25 \
    --query 'events[].message' --output text | tr '\t' '\n' | sed '/^$/d'
fi
[[ "$STATUS" == "SUCCEEDED" ]] || { echo "Build $STATUS. Full log: CloudWatch $GROUP" >&2; exit 1; }
