#!/usr/bin/env bash
# Generate the three production secrets and print ready-to-paste .env lines.
# Run anywhere Python + cryptography are available (e.g. the backend venv):
#   ./deploy/gen-secrets.sh
# or on the box:  /opt/aicg/backend/.venv/bin/python is picked up automatically.
set -euo pipefail

# Prefer a Python that already has `cryptography` (the backend venv), else system.
PY=""
for cand in \
  "${AICG_APP_DIR:-/opt/aicg}/backend/.venv/bin/python" \
  "./backend/.venv/bin/python" \
  "python3"; do
  if command -v "$cand" >/dev/null 2>&1 || [ -x "$cand" ]; then
    if "$cand" -c "import cryptography" >/dev/null 2>&1; then PY="$cand"; break; fi
  fi
done

if [ -z "$PY" ]; then
  echo "ERROR: no Python with the 'cryptography' package found." >&2
  echo "Run this from the backend venv, or: pip install cryptography" >&2
  exit 1
fi

jwt="$("$PY" -c 'import secrets;print(secrets.token_urlsafe(48))')"
session="$("$PY" -c 'import secrets;print(secrets.token_urlsafe(48))')"
fernet="$("$PY" -c 'from cryptography.fernet import Fernet;print(Fernet.generate_key().decode())')"

cat <<EOF

# --- Generated $(date -u +%Y-%m-%dT%H:%M:%SZ) — paste into /opt/aicg/.env ---
JWT_SECRET=${jwt}
SESSION_SECRET=${session}
ENCRYPTION_KEY=${fernet}

# NOTE: ENCRYPTION_KEY encrypts per-org Anthropic keys + per-user Fireflies keys
# at rest. If you ever rotate it, every stored key must be re-entered. Back it up.
EOF
