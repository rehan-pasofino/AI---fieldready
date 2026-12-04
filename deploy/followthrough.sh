#!/usr/bin/env bash
# AICG follow-through job: overdue action-item reminders + unassigned nudges
# (MI 2.0 Phase 4). Run as root on the VPS:
#
#   sudo ./deploy/followthrough.sh              # run the sweep once now
#   sudo ./deploy/followthrough.sh install-cron # daily at 06:15 UTC via /etc/cron.d
#
# The job is idempotent (once-per-item, deduped against the notifications
# table) — extra runs never spam. Check runs: journalctl -t aicg-followthrough
set -euo pipefail

APP_DIR="${AICG_APP_DIR:-/opt/aicg}"
APP_USER="${AICG_APP_USER:-aicg}"

ok() { printf '\033[1;32m  ✓ %s\033[0m\n' "$*"; }

[ "$(id -u)" -eq 0 ] || { echo "Run as root (sudo)." >&2; exit 1; }

if [ "${1:-}" = "install-cron" ]; then
  cat > /etc/cron.d/aicg-followthrough <<EOF
# AICG daily follow-through (installed by deploy/followthrough.sh install-cron)
15 6 * * * $APP_USER cd $APP_DIR/backend && .venv/bin/python -m app.jobs.follow_through 2>&1 | logger -t aicg-followthrough
EOF
  chmod 644 /etc/cron.d/aicg-followthrough
  ok "Daily follow-through installed: 06:15 UTC via /etc/cron.d/aicg-followthrough"
  ok "Check runs with: journalctl -t aicg-followthrough"
  exit 0
fi

sudo -u "$APP_USER" bash -c "cd $APP_DIR/backend && .venv/bin/python -m app.jobs.follow_through"
