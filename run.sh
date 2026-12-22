#!/usr/bin/env bash
# Run the whole pipeline: fetch -> classify -> build dataset -> privacy check.
# Needs TYPESAFE_API_KEY in the environment. Never writes secrets.
set -euo pipefail
cd "$(dirname "$0")"
if [ -z "${TYPESAFE_API_KEY:-}" ]; then
  echo "TYPESAFE_API_KEY is not set" >&2
  exit 1
fi
DATE="${1:-$(date +%F)}"
mkdir -p "runs/$DATE"
python3 fetch_sources.py --date "$DATE"
python3 classify.py "runs/$DATE/candidates.json" "runs/$DATE/decisions.json" --workers 6
python3 build_dataset.py "runs/$DATE/decisions.json" --date "$DATE"
python3 privacy_check.py data/jobs.json
cp data/jobs.json "runs/$DATE/jobs.public.json"
cp private/review.json "runs/$DATE/review.private.json"
python3 summarize.py "runs/$DATE" > "runs/$DATE/run-summary.md"
echo "done: data/jobs.json, private/review.json, runs/$DATE/run-summary.md"
