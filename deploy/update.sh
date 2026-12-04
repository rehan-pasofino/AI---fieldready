#!/usr/bin/env bash
# Update a running AICG instance to the latest committed code.
#
#   sudo ./deploy/update.sh          # pull main, install deps, migrate, rebuild, restart
#   sudo AICG_BRANCH=xyz ./deploy/update.sh
#
# There is NO live/auto fetch from GitHub — the frontend is a static build and the
# backend is a long-running process, so an update is always: pull → deps → migrate →
# rebuild → restart. This script is that sequence, made idempotent and safe to re-run.
set -euo pipefail

APP_DIR="${AICG_APP_DIR:-/opt/aicg}"
SERVICE_USER="${AICG_USER:-aicg}"
SERVICE_NAME="${AICG_SERVICE:-aicg-api}"
BRANCH="${AICG_BRANCH:-main}"
PORT="${AICG_PORT:-8001}"

log() { printf '\n\033[1;34m==>\033[0m %s\n' "$*"; }
as_user() { sudo -u "$SERVICE_USER" "$@"; }

[ "$(id -u)" -eq 0 ] || { echo "Run with sudo (needs systemctl + writes as $SERVICE_USER)." >&2; exit 1; }
[ -d "$APP_DIR/.git" ] || { echo "No repo at $APP_DIR — run bootstrap.sh first." >&2; exit 1; }

log "Pulling $BRANCH"
as_user git -C "$APP_DIR" fetch --quiet origin "$BRANCH"
as_user git -C "$APP_DIR" checkout --quiet "$BRANCH"
as_user git -C "$APP_DIR" pull --ff-only --quiet origin "$BRANCH"
echo "  now at $(as_user git -C "$APP_DIR" rev-parse --short HEAD)"

log "Backend deps"
as_user "$APP_DIR/backend/.venv/bin/pip" install -q -r "$APP_DIR/backend/requirements.txt"

log "Database migrations"
( cd "$APP_DIR/backend" && as_user "$APP_DIR/backend/.venv/bin/alembic" upgrade head )

log "Frontend build"
( cd "$APP_DIR/frontend" && as_user npm ci --silent && as_user npm run build )

log "Restarting $SERVICE_NAME"
systemctl restart "$SERVICE_NAME"

log "Health check"
# Poll rather than check once — uvicorn needs a couple seconds to boot its workers,
# so a single immediate curl races the restart and reports a false failure.
healthy=""
for _ in $(seq 1 15); do
  if curl -fsS "http://127.0.0.1:${PORT}/health" >/dev/null 2>&1; then healthy=1; break; fi
  sleep 1
done
if [ -n "$healthy" ]; then
  echo "  ✓ $SERVICE_NAME healthy on :${PORT}"
else
  echo "  ✗ health check failed after ~15s — see: journalctl -u $SERVICE_NAME -n 50" >&2
  exit 1
fi
