#!/usr/bin/env bash
# Upload the Kaggle backfill in ./data to the Bronze bucket using the layout the
# pipeline expects:
#   youtube/raw_statistics/region=<r>/<R>videos.csv
#   youtube/raw_statistics_reference_data/region=<r>/<R>_category_id.json
#
# Usage: scripts/upload_sample_data.sh [REGION ...]    (default: every file in ./data)
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
DATA="$ROOT/data"
BRONZE="$(terraform -chdir="$ROOT/terraform" output -json buckets | python3 -c 'import json,sys; print(json.load(sys.stdin)["bronze"])')"

if [[ $# -gt 0 ]]; then
  REGIONS=("$@")
else
  REGIONS=()
  for f in "$DATA"/*videos.csv; do
    [[ -e "$f" ]] || { echo "No CSV files in $DATA. Run scripts/fetch_sample_data.sh first." >&2; exit 1; }
    b="$(basename "$f")"; REGIONS+=("${b%videos.csv}")
  done
fi

for r in "${REGIONS[@]}"; do
  R="$(echo "$r" | tr '[:lower:]' '[:upper:]')"
  l="$(echo "$r" | tr '[:upper:]' '[:lower:]')"
  echo "→ region=$l"
  aws s3 cp "$DATA/${R}videos.csv" "s3://$BRONZE/youtube/raw_statistics/region=$l/${R}videos.csv" --only-show-errors
  aws s3 cp "$DATA/${R}_category_id.json" "s3://$BRONZE/youtube/raw_statistics_reference_data/region=$l/${R}_category_id.json" --only-show-errors
done
echo "Uploaded to s3://$BRONZE (encrypted at rest with the pipeline KMS key)"
