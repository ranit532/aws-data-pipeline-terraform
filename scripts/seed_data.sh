#!/usr/bin/env bash
# Generate the synthetic insurance backfill in AWS CodeBuild and write it to Bronze.
# Usage: scripts/seed_data.sh [SCALE]     (default: seed_scale from Terraform, 1.0)
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
PROJECT="$(terraform -chdir="$ROOT/terraform" output -raw seed_codebuild_project)"
if [[ $# -gt 0 ]]; then
  "$ROOT/scripts/codebuild_run.sh" "$PROJECT" "SEED_SCALE=$1"
else
  "$ROOT/scripts/codebuild_run.sh" "$PROJECT"
fi
