#!/usr/bin/env bash
# Pause the platform: stop running work, switch off pipeline triggers, remove the
# EKS dashboard stack. Data and code are kept; scripts/start.sh brings it back.
exec "$(dirname "$0")/platform.sh" pause
