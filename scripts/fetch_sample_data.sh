#!/usr/bin/env bash
# Download the public Kaggle "Trending YouTube Video Statistics" sample files
# (CC0 licensed, as mirrored in the reference repository) into ./data.
# ./data is git-ignored: datasets are never committed.
#
# Usage: scripts/fetch_sample_data.sh [REGION ...]     (default: CA GB US IN)
set -euo pipefail

REPO_RAW="https://raw.githubusercontent.com/darshilparmar/youtube-data-piepline-aws-s3-lambda-glue-athena-stepfunction/main/data"
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
DEST="$ROOT/data"
if [[ $# -gt 0 ]]; then REGIONS=("$@"); else REGIONS=(CA GB US IN); fi

mkdir -p "$DEST"
for r in "${REGIONS[@]}"; do
  R="$(echo "$r" | tr '[:lower:]' '[:upper:]')"
  for f in "${R}videos.csv" "${R}_category_id.json"; do
    if [[ -s "$DEST/$f" ]]; then
      echo "✓ $f (already present)"
      continue
    fi
    echo "↓ $f"
    curl -fSL --retry 3 --proto '=https' --tlsv1.2 -o "$DEST/$f" "$REPO_RAW/$f"
  done
done
echo "Sample data in $DEST"
