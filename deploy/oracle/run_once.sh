#!/usr/bin/env bash
# One scanner pass (same entry point as the GitHub Action). Called by lkx-trader.service every 2 minutes.
set -uo pipefail
APP=/opt/lkx
set -a; . /etc/lkx/trader.env; set +a
export SCRIP_MASTER_CACHE_DIR=/var/cache/lkx/scrip_master
cd "$APP/repo"
# refresh code once per day only (first pass of the day); never mid-session
STAMP="$APP/.pulled_$(date +%F)"
if [ ! -f "$STAMP" ]; then
  if git fetch -q --depth 1 origin main && git reset -q --hard origin/main; then rm -f "$APP"/.pulled_*; touch "$STAMP"; fi
fi
exec flock -n /tmp/lkx-trader.lock "$APP/venv/bin/python" scripts/main.py
