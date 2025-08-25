#!/usr/bin/env bash
set -euo pipefail
python3 PM2/export_assets.py --limit 200 --workers 24 --rps 18 --timeout 30 --retries 2
python3 PM2/runner_pm2.py --from data/payload_ok.csv --workers 8 --rps 6 --timeout 30 --retries 2
