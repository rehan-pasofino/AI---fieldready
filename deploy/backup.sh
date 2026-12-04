#!/usr/bin/env bash
# AICG backup: Postgres dump + uploaded-files archive, with rotation and an
# optional off-box copy. Run as root on the VPS:
#
#   sudo ./deploy/backup.sh                # take one backup now
#   sudo ./deploy/backup.sh install-cron   # nightly at 03:15 via /etc/cron.d
#
# Each run produces /var/backups/aicg/aicg-<UTC timestamp>/ containing:
#   db.dump      pg_dump custom format (compressed; restore with pg_restore)
#   data.tar.gz  the uploaded-files dir (SOP originals, branding logos)
#   env          copy of /opt/aicg/.env (SECRETS — backups must stay root-only)
#
# Off-box copy (strongly recommended — a local backup dies with the disk):
# set RCLONE_REMOTE in /etc/aicg-backup.env (e.g. RCLONE_REMOTE=b2:aicg-backups)
# after `rclone config`; each run then syncs the whole backup root remotely.
# See deploy/BACKUPS.md for setup + tested restore steps.
#
# Optional env overrides (or via /etc/aicg-backup.env):
#   AICG_DB_NAME=fieldready  AICG_APP_DIR=/opt/aicg
#   BACKUP_ROOT=/var/backups/aicg  KEEP_DAYS=14  RCLONE_REMOTE=
set -euo pipefail

# Site-local settings (RCLONE_REMOTE etc.) — kept out of the repo
[ -f /etc/aicg-backup.env ] && . /etc/aicg-backup.env

APP_DIR="${AICG_APP_DIR:-/opt/aicg}"
DB_NAME="${AICG_DB_NAME:-fieldready}"
BACKUP_ROOT="${BACKUP_ROOT:-/var/backups/aicg}"
KEEP_DAYS="${KEEP_DAYS:-14}"
RCLONE_REMOTE="${RCLONE_REMOTE:-}"

log()  { printf '\n\033[1;34m==>\033[0m %s\n' "$*"; }
warn() { printf '\033[1;33m  ! %s\033[0m\n' "$*"; }
ok()   { printf '\033[1;32m  ✓ %s\033[0m\n' "$*"; }

[ "$(id -u)" -eq 0 ] || { echo "Run as root (sudo)." >&2; exit 1; }
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

# --- install-cron: nightly run via /etc/cron.d, logging to syslog ---
if [ "${1:-}" = "install-cron" ]; then
  cat > /etc/cron.d/aicg-backup <<EOF
# AICG nightly backup (installed by deploy/backup.sh install-cron)
15 3 * * * root $HERE/backup.sh 2>&1 | logger -t aicg-backup
EOF
  chmod 644 /etc/cron.d/aicg-backup
  ok "Nightly backup installed: 03:15 UTC via /etc/cron.d/aicg-backup"
  ok "Check runs with: journalctl -t aicg-backup"
  exit 0
fi

STAMP="$(date -u +%Y%m%d-%H%M%S)"
DEST="$BACKUP_ROOT/aicg-$STAMP"
# Backups hold the .env (secrets) and client data — root-only, always.
mkdir -p "$DEST"
chmod 700 "$BACKUP_ROOT"

log "Backing up to $DEST"

# 1. Postgres — custom format: compressed, restorable table-by-table
sudo -u postgres pg_dump -Fc "$DB_NAME" > "$DEST/db.dump"
ok "db.dump ($(du -h "$DEST/db.dump" | cut -f1)) — $DB_NAME"

# 2. Uploaded files (SOP originals, branding logos). DATA_DIR from .env when
# set, else the app default $APP_DIR/data. Missing dir = fresh install, skip.
DATA_DIR="$(grep -E '^DATA_DIR=' "$APP_DIR/.env" 2>/dev/null | cut -d= -f2- || true)"
DATA_DIR="${DATA_DIR:-$APP_DIR/data}"
if [ -d "$DATA_DIR" ]; then
  tar -czf "$DEST/data.tar.gz" -C "$(dirname "$DATA_DIR")" "$(basename "$DATA_DIR")"
  ok "data.tar.gz ($(du -h "$DEST/data.tar.gz" | cut -f1)) — $DATA_DIR"
else
  warn "No data dir at $DATA_DIR — skipping files archive"
fi

# 3. The env file — needed for full disaster recovery (contains ENCRYPTION_KEY:
# without it, every stored Fireflies/Anthropic key is unrecoverable ciphertext)
install -m 600 "$APP_DIR/.env" "$DEST/env"
ok "env (secrets — keep backups root-only)"

# 4. Rotation — prune local backups older than KEEP_DAYS
PRUNED=$(find "$BACKUP_ROOT" -maxdepth 1 -type d -name 'aicg-*' -mtime +"$KEEP_DAYS" -print -exec rm -rf {} + | wc -l | tr -d ' ')
if [ "$PRUNED" -gt 0 ]; then
  ok "Pruned $PRUNED backup(s) older than $KEEP_DAYS days"
fi

# 5. Off-box copy — rclone sync of the whole backup root (mirrors rotation too)
if [ -n "$RCLONE_REMOTE" ]; then
  if ! command -v rclone >/dev/null 2>&1; then
    warn "RCLONE_REMOTE set but rclone not installed (apt install rclone)"
  elif rclone sync "$BACKUP_ROOT" "$RCLONE_REMOTE" --transfers 4; then
    ok "Synced to $RCLONE_REMOTE"
  else
    warn "rclone sync FAILED — this backup is LOCAL ONLY"
  fi
else
  warn "No RCLONE_REMOTE configured — backup is LOCAL ONLY (dies with the disk). See deploy/BACKUPS.md"
fi

log "Done: $DEST"
