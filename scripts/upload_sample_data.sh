#!/usr/bin/env bash
# Upload the synthetic backfill in ./data/insurance to the Bronze bucket. The
# generator already writes the layout the pipeline expects:
#   actuarial/raw/<table>/entity=XX/[year=YYYY/]*.csv.gz   policy admin, claims, finance extracts
#   actuarial/valuation/{ifrs17,solvency2}/valuation_date=D/entity=XX/*.json
#   actuarial/market_data/month=YYYY-MM/*.json              FX rates and yield curves
#   actuarial/reference/*.json                              entities, products, policy id ranges
#
# Usage: scripts/upload_sample_data.sh [DATA_DIR]     (default ./data/insurance)
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
DATA="${1:-$ROOT/data/insurance}"
[[ -d "$DATA/actuarial" ]] || { echo "No data in $DATA. Run: make data" >&2; exit 1; }
BRONZE="$(terraform -chdir="$ROOT/terraform" output -json buckets | python3 -c 'import json,sys; print(json.load(sys.stdin)["bronze"])')"

echo "Uploading $(du -sh "$DATA/actuarial" | cut -f1) to s3://$BRONZE/actuarial/"
aws s3 sync "$DATA/actuarial" "s3://$BRONZE/actuarial" --only-show-errors --no-progress
echo "Uploaded to s3://$BRONZE (encrypted at rest with the pipeline KMS key)"
