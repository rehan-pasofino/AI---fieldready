#!/usr/bin/env bash
# First-time AICG server setup. Idempotent — safe to re-run; it does what it can
# and stops at manual gates (DNS, TLS cert, .env secrets, OAuth registration) with
# clear next steps. Run as root on the VPS:
#
#   sudo REPO_URL=<git-url> ./deploy/bootstrap.sh
#
# Optional env overrides:
#   AICG_APP_DIR=/opt/aicg  AICG_USER=aicg  AICG_DB_NAME=fieldready
#   AICG_DB_PASSWORD=...     # if set and the DB is missing, the role+db are created
set -euo pipefail

APP_DIR="${AICG_APP_DIR:-/opt/aicg}"
SERVICE_USER="${AICG_USER:-aicg}"
SERVICE_NAME="${AICG_SERVICE:-aicg-api}"
BRANCH="${AICG_BRANCH:-main}"
PORT="${AICG_PORT:-8001}"
DB_NAME="${AICG_DB_NAME:-fieldready}"
REPO_URL="${REPO_URL:-}"
ENV_FILE="$APP_DIR/.env"

log()  { printf '\n\033[1;34m==>\033[0m %s\n' "$*"; }
warn() { printf '\033[1;33m  ! %s\033[0m\n' "$*"; }
ok()   { printf '\033[1;32m  ✓ %s\033[0m\n' "$*"; }
as_user() { sudo -u "$SERVICE_USER" "$@"; }

[ "$(id -u)" -eq 0 ] || { echo "Run as root (sudo)." >&2; exit 1; }
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

# --- 1. System dependencies (report only — install them yourself if missing) ---
log "Checking system dependencies"
missing=0
check() { if command -v "$1" >/dev/null 2>&1; then ok "$1"; else warn "missing: $1  ($2)"; missing=1; fi; }
check git    "apt install git"
check python3.12 "apt install python3.12 python3.12-venv"
check node   "install Node 20+ (nodesource)"
check npm    "comes with node"
check psql   "apt install postgresql"
check nginx  "apt install nginx"
check certbot "apt install certbot + your DNS plugin"
check ocrmypdf "apt install ocrmypdf   # OCR fallback for scanned/broken-font PDF uploads"
check redis-server "apt install redis-server   # rate-limit counters shared across workers"
check java "apt install default-jre-headless   # WCR: MPXJ schedule parser (runs as a subprocess)"
# WeasyPrint (WCR PDF renderers) needs the pango text stack — a library, not a binary:
dpkg -s libpango-1.0-0 >/dev/null 2>&1 || { warn "libpango missing → apt install libpango-1.0-0 libpangoft2-1.0-0   # WCR: WeasyPrint PDF rendering"; missing=1; }
[ "$missing" -eq 0 ] || warn "Install the missing packages above, then re-run."

# --- 2. Service user + directories ---
log "Service user + directories"
if id "$SERVICE_USER" >/dev/null 2>&1; then ok "user $SERVICE_USER exists"; else
  useradd --system --create-home --shell /bin/bash "$SERVICE_USER"; ok "created user $SERVICE_USER"
fi
mkdir -p "$APP_DIR" "$APP_DIR/data"
chown -R "$SERVICE_USER":"$SERVICE_USER" "$APP_DIR"
ok "$APP_DIR + $APP_DIR/data ready"

# --- 3. Clone / update the repo ---
log "Repository"
if [ -d "$APP_DIR/.git" ]; then
  as_user git -C "$APP_DIR" pull --ff-only --quiet origin "$BRANCH" || warn "pull skipped (local state?)"
  ok "repo present at $(as_user git -C "$APP_DIR" rev-parse --short HEAD)"
elif [ -n "$REPO_URL" ]; then
  as_user git clone --quiet --branch "$BRANCH" "$REPO_URL" "$APP_DIR"; ok "cloned $REPO_URL"
else
  warn "No repo at $APP_DIR and REPO_URL unset. Re-run with REPO_URL=<git-url>."; exit 1
fi

# --- 4. Python venv + deps ---
log "Backend venv"
[ -x "$APP_DIR/backend/.venv/bin/python" ] || as_user python3.12 -m venv "$APP_DIR/backend/.venv"
as_user "$APP_DIR/backend/.venv/bin/pip" install -q --upgrade pip
as_user "$APP_DIR/backend/.venv/bin/pip" install -q -r "$APP_DIR/backend/requirements.txt"
ok "dependencies installed"

# --- 5. Postgres database ---
log "Postgres database '$DB_NAME'"
if sudo -u postgres psql -tAc "SELECT 1 FROM pg_database WHERE datname='$DB_NAME'" | grep -q 1; then
  ok "database exists"
elif [ -n "${AICG_DB_PASSWORD:-}" ]; then
  sudo -u postgres psql -c "CREATE ROLE $SERVICE_USER LOGIN PASSWORD '$AICG_DB_PASSWORD';" 2>/dev/null || true
  sudo -u postgres psql -c "CREATE DATABASE $DB_NAME OWNER $SERVICE_USER;"
  ok "created role + database (set DATABASE_URL with this password)"
else
  warn "DB missing. Either set AICG_DB_PASSWORD and re-run, or create it manually:"
  echo "     sudo -u postgres psql -c \"CREATE ROLE $SERVICE_USER LOGIN PASSWORD '...';\""
  echo "     sudo -u postgres psql -c \"CREATE DATABASE $DB_NAME OWNER $SERVICE_USER;\""
fi

# --- 6. .env (auto-fills the 3 secrets; you fill DB url + OAuth) ---
log "Environment file"
if [ ! -f "$ENV_FILE" ]; then
  as_user cp "$APP_DIR/deploy/.env.production.example" "$ENV_FILE"
  chmod 600 "$ENV_FILE"; chown "$SERVICE_USER":"$SERVICE_USER" "$ENV_FILE"
  # Fill the three blank secrets (+ the DB password into DATABASE_URL, if given).
  sudo -u "$SERVICE_USER" env DBPW="${AICG_DB_PASSWORD:-}" \
    "$APP_DIR/backend/.venv/bin/python" - "$ENV_FILE" <<'PY'
import os, secrets, sys
from urllib.parse import quote
from cryptography.fernet import Fernet
path = sys.argv[1]
vals = {
    "JWT_SECRET": secrets.token_urlsafe(48),
    "SESSION_SECRET": secrets.token_urlsafe(48),
    "ENCRYPTION_KEY": Fernet.generate_key().decode(),
}
dbpw = os.environ.get("DBPW", "")
out = []
for line in open(path):
    key = line.split("=", 1)[0].strip()
    if key in vals and line.rstrip("\n").endswith("="):
        out.append(f"{key}={vals.pop(key)}\n")
    elif key == "DATABASE_URL" and dbpw and "CHANGE_ME" in line:
        # URL-encode so a password with URL-special chars stays valid in the DSN.
        out.append(line.replace("CHANGE_ME", quote(dbpw, safe="")))
    else:
        out.append(line)
open(path, "w").writelines(out)
PY
  ok "created $ENV_FILE with generated secrets"
  if [ -n "${AICG_DB_PASSWORD:-}" ]; then
    warn "EDIT $ENV_FILE: set GOOGLE_CLIENT_ID + GOOGLE_CLIENT_SECRET, then re-run."
  else
    warn "EDIT $ENV_FILE: set DATABASE_URL password + GOOGLE_CLIENT_ID/SECRET, then re-run."
  fi
  exit 0
fi
ok ".env present"

# Guard: don't proceed to migrate/start until the essentials are filled.
need_fill=0
for key in DATABASE_URL JWT_SECRET SESSION_SECRET ENCRYPTION_KEY; do
  if grep -qE "^${key}=$" "$ENV_FILE" || ! grep -qE "^${key}=." "$ENV_FILE"; then
    warn "$key is empty in $ENV_FILE"; need_fill=1
  fi
done
if grep -qE "CHANGE_ME" "$ENV_FILE"; then warn "$ENV_FILE still contains CHANGE_ME"; need_fill=1; fi
[ "$need_fill" -eq 0 ] || { warn "Fill the values above, then re-run."; exit 0; }

# --- 7. Migrate + build ---
log "Database migrations"
( cd "$APP_DIR/backend" && as_user "$APP_DIR/backend/.venv/bin/alembic" upgrade head )
log "Frontend build"
( cd "$APP_DIR/frontend" && as_user npm ci --silent && as_user npm run build )
ok "migrated + built"

# --- 8. systemd ---
log "systemd service"
install -m 644 "$HERE/aicg-api.service" "/etc/systemd/system/${SERVICE_NAME}.service"
systemctl daemon-reload
systemctl enable --now "$SERVICE_NAME"
sleep 2
if curl -fsS "http://127.0.0.1:${PORT}/health" >/dev/null; then ok "$SERVICE_NAME healthy on :${PORT}"
else warn "service not healthy — journalctl -u $SERVICE_NAME -n 50"; fi

# --- 9. nginx (only wired once the TLS cert exists) ---
log "nginx"
if [ -f "/etc/letsencrypt/live/app.aicgbuilds.com/fullchain.pem" ]; then
  install -m 644 "$HERE/nginx-aicg.conf" "/etc/nginx/sites-available/aicg"
  ln -sf "/etc/nginx/sites-available/aicg" "/etc/nginx/sites-enabled/aicg"
  warn "Check for a duplicate default_server first: nginx -T | grep default_server"
  if nginx -t; then systemctl reload nginx; ok "nginx reloaded"; else warn "nginx -t failed — fix, then: systemctl reload nginx"; fi
else
  warn "TLS cert not found. Obtain it first (DNS-01 wildcard), then re-run:"
  echo "     sudo certbot certonly --dns-<provider> -d app.aicgbuilds.com -d '*.app.aicgbuilds.com'"
fi

log "Bootstrap complete. Next: register OAuth redirect URIs, then sign in as the superadmin (DEPLOY.md steps 10-11)."
