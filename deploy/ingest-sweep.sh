#!/usr/bin/env bash
# AICG ingest sweep: retries failed meeting-ingest jobs (every 15 min) and
# reconciles missed Fireflies deliveries (daily). Run as root on the VPS:
#
#   sudo ./deploy/ingest-sweep.sh              # run one sweep (with reconcile) now
#   sudo ./deploy/ingest-sweep.sh install-cron # install both cron entries
#
# Safe to run repeatedly: jobs are claimed atomically and ingestion is
# idempotent (unique meeting constraint). Check runs: journalctl -t aicg-ingest
set -euo pipefail

APP_DIR="${AICG_APP_DIR:-/opt/aicg}"
APP_USER="${AICG_APP_USER:-aicg}"

ok() { printf '\033[1;32m  ✓ %s\033[0m\n' "$*"; }

[ "$(id -u)" -eq 0 ] || { echo "Run as root (sudo)." >&2; exit 1; }

if [ "${1:-}" = "install-cron" ]; then
  cat > /etc/cron.d/aicg-ingest-sweep <<EOF
# AICG ingest sweep (installed by deploy/ingest-sweep.sh install-cron)
# Retries due/stuck ingest jobs every 15 minutes
*/15 * * * * $APP_USER cd $APP_DIR/backend && .venv/bin/python -m app.jobs.ingest_sweep 2>&1 | logger -t aicg-ingest
# Reconciliation every 6h: enqueue meetings whose webhook never arrived
45 */6 * * * $APP_USER cd $APP_DIR/backend && .venv/bin/python -m app.jobs.ingest_sweep --reconcile 2>&1 | logger -t aicg-ingest
EOF
  chmod 644 /etc/cron.d/aicg-ingest-sweep
  ok "Ingest sweep installed: retries every 15 min + reconcile every 6h (:45)"
  ok "Check runs with: journalctl -t aicg-ingest"
  exit 0
fi

sudo -u "$APP_USER" bash -c "cd $APP_DIR/backend && .venv/bin/python -m app.jobs.ingest_sweep --reconcile"
