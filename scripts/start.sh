#!/usr/bin/env bash
# Start the platform: pipeline triggers on, EKS dashboard up (prints its URL).
#   scripts/start.sh                 everything (~20-25 min)
#   scripts/start.sh --no-dashboard  pipeline only; use `make dashboard-local` for the UI
exec "$(dirname "$0")/platform.sh" start "$@"
