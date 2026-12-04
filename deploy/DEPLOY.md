# AICG — Live-Testing Deployment Runbook

Bring the app up on **`app.aicgbuilds.com`** (nested layout) on the existing Ubuntu VPS,
co-located with the predecessor at `meetings.aicgbuilds.com`.

- **Main app / login:** `app.aicgbuilds.com`
- **Org tenants:** `{slug}.app.aicgbuilds.com` · **Superadmin:** `aicg.app.aicgbuilds.com`
- **Host:** Ubuntu VPS `your-server-host` (nginx + systemd + Certbot + co-located Postgres)

Artifacts referenced here live in `deploy/`: [`aicg-api.service`](./aicg-api.service),
[`nginx-aicg.conf`](./nginx-aicg.conf), [`.env.production.example`](./.env.production.example).

Assumes repo checked out at **`/opt/aicg`** and a service user **`aicg`**. Adjust to taste.

---

## Fast path (scripts)

Three helper scripts in `deploy/` automate the mechanical steps. They stop at the
manual gates (DNS, TLS cert, `.env` secrets you can't guess, OAuth registration) with
clear next steps, and are idempotent — safe to re-run.

```bash
# 1. DNS + wildcard cert first (steps 1-2 below — these can't be scripted).
# 2. Then, on the VPS, one command does user/dirs/clone/venv/deps/db/.env/migrate/
#    build/systemd/nginx, pausing where it needs you:
sudo REPO_URL=<git-url> AICG_DB_PASSWORD=<choose-one> ./deploy/bootstrap.sh
#    → first run creates /opt/aicg/.env with the 3 secrets auto-generated; it tells
#      you to fill DATABASE_URL + OAuth creds, then re-run to finish.
# 3. Every future update (manual — nothing is fetched live; pulls + rebuilds + restarts):
sudo ./deploy/update.sh
# Standalone secret generator (bootstrap already calls this logic):
./deploy/gen-secrets.sh
```

The numbered steps below are the full manual reference — read them to understand what
the scripts do, or follow them by hand.

---

## 1. DNS — Cloudflare (do first — cert issuance needs it)

Two A records, both → `your-server-host`:

| Host | Type | Value | Proxy status |
|---|---|---|---|
| `app` | A | `your-server-host` | **DNS only (grey cloud)** |
| `*.app` | A (wildcard) | `your-server-host` | **DNS only (grey cloud)** |

> ⚠️ **Set both to "DNS only" (grey cloud), not proxied (orange).** Cloudflare's free
> edge cert covers `*.aicgbuilds.com` (one level) but **not** the two-level wildcard
> `*.app.aicgbuilds.com`, so proxying the tenant subdomains would break TLS at the edge.
> Grey-cloud sends traffic straight to the origin, which uses the Let's Encrypt wildcard
> cert from step 2. (You can revisit Cloudflare proxying later with Advanced Certificate
> Manager.) The existing `meetings.aicgbuilds.com` record is unrelated — leave it.

## 2. TLS — wildcard cert (Cloudflare DNS-01)

A wildcard cert **cannot** use HTTP-01. Use the Cloudflare DNS plugin:

```bash
# Plugin (Ubuntu): apt, or pipx if you installed certbot via pipx/snap
sudo apt install -y python3-certbot-dns-cloudflare

# Cloudflare API token: dash.cloudflare.com → My Profile → API Tokens → Create Token
#   → "Edit zone DNS" template → Zone Resources: Include → Specific zone → aicgbuilds.com
sudo install -m 600 /dev/stdin /etc/letsencrypt/cloudflare.ini <<'EOF'
dns_cloudflare_api_token = PASTE_TOKEN_HERE
EOF

sudo certbot certonly \
  --dns-cloudflare \
  --dns-cloudflare-credentials /etc/letsencrypt/cloudflare.ini \
  --deploy-hook "systemctl reload nginx" \
  -d app.aicgbuilds.com -d '*.app.aicgbuilds.com'
```

Cert lands at `/etc/letsencrypt/live/app.aicgbuilds.com/` (paths already in the nginx conf).
Certbot installs a renewal timer automatically; the `--deploy-hook` reloads nginx on each
renewal so the new cert is picked up. Verify renewal with `sudo certbot renew --dry-run`.

## 3. Postgres

On the box's existing Postgres, create a dedicated DB + role:

```bash
sudo -u postgres psql -c "CREATE ROLE aicg LOGIN PASSWORD 'CHANGE_ME';"
sudo -u postgres psql -c "CREATE DATABASE fieldready OWNER aicg;"
```

(Confirm the DB name doesn't collide with the predecessor's — it uses its own.)

## 4. Code, venv, deps

```bash
sudo mkdir -p /opt/aicg && sudo chown aicg:aicg /opt/aicg
sudo -u aicg git clone <repo-url> /opt/aicg
cd /opt/aicg/backend
sudo -u aicg python3.12 -m venv .venv
sudo -u aicg .venv/bin/pip install -r requirements.txt

# System dep (not pip): OCR fallback for scanned/broken-font PDF uploads.
# Pulls tesseract-ocr + ghostscript. Without it, such uploads 400 with an
# "automatic OCR is not available on this server" message.
sudo apt install -y ocrmypdf

# System deps (not pip) for the Weekly Client Report generator (WCR):
# - default-jre-headless: MPXJ reads .mpp schedules (runs as a short-lived subprocess)
# - libpango*: WeasyPrint renders the report PDFs
# Without java, schedule uploads 400 with "no Java runtime installed".
sudo apt install -y default-jre-headless libpango-1.0-0 libpangoft2-1.0-0
```

## 5. Environment file

```bash
sudo -u aicg cp deploy/.env.production.example /opt/aicg/.env
sudo -u aicg chmod 600 /opt/aicg/.env
# then edit /opt/aicg/.env — fill DATABASE_URL, generate the 3 secrets, set OAuth creds:
python3 -c "import secrets;print(secrets.token_urlsafe(48))"                       # JWT_SECRET, SESSION_SECRET
python3 -c "from cryptography.fernet import Fernet;print(Fernet.generate_key().decode())"  # ENCRYPTION_KEY
```

Required: `DATABASE_URL`, `APP_DOMAIN=app.aicgbuilds.com`, `JWT_SECRET`, `SESSION_SECRET`,
`ENCRYPTION_KEY`, `SUPERADMIN_EMAIL`, at least one OAuth provider's id/secret, `DEV_MODE=false`,
`DEV_AUTH_ENABLED=false`. The app **refuses to start** if a secret is blank or a DEV flag is on.

## 6. Migrate

```bash
cd /opt/aicg/backend && sudo -u aicg .venv/bin/alembic upgrade head
```

(`alembic/env.py` injects `DATABASE_URL` from the same `.env`.)

## 7. Frontend build

`frontend/.env.production` already pins `VITE_APP_ORIGIN=https://app.aicgbuilds.com`
(the OAuth-centralization host). Build the static SPA nginx will serve:

```bash
cd /opt/aicg/frontend && sudo -u aicg npm ci && sudo -u aicg npm run build   # → frontend/dist/
```

## 8. Data dir

```bash
sudo -u aicg mkdir -p /opt/aicg/data    # persistent SOP originals (DATA_DIR)
```

## 9. systemd + nginx

```bash
sudo cp deploy/aicg-api.service /etc/systemd/system/aicg-api.service
# confirm port 8001 is free first: sudo ss -ltnp | grep 800
sudo systemctl daemon-reload && sudo systemctl enable --now aicg-api
journalctl -u aicg-api -f          # watch it come up; startup guards log here

sudo cp deploy/nginx-aicg.conf /etc/nginx/sites-available/aicg
sudo ln -s /etc/nginx/sites-available/aicg /etc/nginx/sites-enabled/aicg
# Only one vhost per port may be `default_server`. If the predecessor already
# claims it, `nginx -t` errors on "duplicate default server" — check and, if so,
# delete the port-80 default_server block from the conf before reloading:
sudo nginx -T | grep -n default_server
sudo nginx -t && sudo systemctl reload nginx
```

## 10. OAuth app registration (register ONCE — no per-org work ever)

Because all logins route through the app host, register exactly these:

- **Google** (recommended for the superadmin): authorized redirect URI
  `https://app.aicgbuilds.com/api/auth/callback/google`
- **Microsoft** (optional): redirect URI
  `https://app.aicgbuilds.com/api/auth/callback/microsoft` — and either register the
  **`xms_edov`** optional claim on the Entra app or pin `MICROSOFT_TENANT`, or all Microsoft
  logins reject as unverified.

## 11. First run — superadmin bootstrap

1. Browse `https://app.aicgbuilds.com` → sign in with **Google** as `user@example.com`.
2. `_ensure_superadmin` auto-provisions the superadmin + operator org and redirects to
   `https://aicg.app.aicgbuilds.com/dashboard`. No DB editing.
3. Open `/superadmin`.

## 12. Seed a test client (prod DB starts empty)

A fresh `ENCRYPTION_KEY` + fresh DB means dev-encrypted keys/data do **not** carry over
(expected). In `/superadmin`:

1. Create the client org → set its **Anthropic key** → generate an **admin invite link**.
2. Open the invite on `{slug}.app.aicgbuilds.com`, sign in → the session cookie follows.
3. Upload the client's SOPs via **`/admin/docs`** (drag-drop).
   > The bulk importer `execution/ingest_sops.py` relies on dev-login (disabled in prod),
   > so use the UI for these. Broken-encoding / scanned PDFs are OCR'd automatically
   > server-side (needs `ocrmypdf` installed — see §4).

## 12b. Backups (before real client data)

```bash
sudo /opt/aicg/deploy/backup.sh                # first backup now
sudo /opt/aicg/deploy/backup.sh install-cron   # nightly 03:15 UTC
```

## 12b-2. Follow-through job (MI 2.0 Phase 4 — one-time)

Daily sweep that reminds assignees about overdue action items and nudges
meeting owners about items unassigned for 3+ days (in-app + email, once per
item — idempotent):

```bash
sudo /opt/aicg/deploy/followthrough.sh install-cron   # daily 06:15 UTC
sudo /opt/aicg/deploy/followthrough.sh                # optional: run once now
# verify runs: journalctl -t aicg-followthrough
```

Then configure the off-box copy (rclone → B2/S3/SFTP) — full setup + tested
restore procedure in [BACKUPS.md](BACKUPS.md). A backup that never leaves the
box dies with the disk.

## 12c. Client onboarding guide site (jagonboarding.app.aicgbuilds.com)

Two static guides served from the repo checkout — `/` is the **member guide**
(`docs/onboarding/member-guide.html`, share with invitees) and `/admin` is the
**admin guide** (`docs/onboarding/admin-guide.html`). Covered by the existing
wildcard DNS + cert; republished automatically by every `update.sh`. One-time
nginx install (re-run the copy + reload whenever the conf changes):

```bash
sudo cp /opt/aicg/deploy/nginx-onboarding.conf /etc/nginx/sites-available/aicg-onboarding
sudo ln -sf /etc/nginx/sites-available/aicg-onboarding /etc/nginx/sites-enabled/
sudo nginx -t && sudo systemctl reload nginx
```

To have invite emails link the guides automatically, set in `/opt/aicg/.env`
(members get the base URL, admins get `{base}/admin`; blank = no guide line):

```
ONBOARDING_GUIDE_URL=https://jagonboarding.app.aicgbuilds.com
```

## 13. Smoke test

```bash
curl -fsS https://app.aicgbuilds.com/health      # → {"status":"healthy"}
```

Then in a browser (see the plan's verification list): login over HTTPS → superadmin lands
on the `aicg.` subdomain → create org → accept invite on `{slug}.` → SOP question returns a
cited answer → devtools shows the session cookie as
`Secure; Domain=.app.aicgbuilds.com; HttpOnly; SameSite=Lax`. For Meeting Intelligence, set
a user's Fireflies key in Settings and paste the shown webhook URL
(`https://app.aicgbuilds.com/webhook/fireflies/{user_id}`) into Fireflies.

---

## Updating a running instance

```bash
cd /opt/aicg && sudo -u aicg git pull
cd backend && sudo -u aicg .venv/bin/pip install -r requirements.txt \
  && sudo -u aicg .venv/bin/alembic upgrade head
cd ../frontend && sudo -u aicg npm ci && sudo -u aicg npm run build
sudo systemctl restart aicg-api
```

One-time before the WCR (Client Reports) release: install its system deps
(`sudo apt install -y default-jre-headless libpango-1.0-0 libpangoft2-1.0-0`, see §4),
then enable the feature per org in `/superadmin` → Client Reports → Enable.

## Deferred to real production (not required for testing)

~~slowapi rate limiting~~ and ~~JWT revocation~~ shipped 2026-07-28 — rate limiting needs
`redis-server` installed (see §4-adjacent checks) + `RATE_LIMIT_STORAGE_URI=redis://127.0.0.1:6379`
in `.env`. Email is provider-agnostic via `SMTP_*` env vars (Resend/Postmark/SES/Gmail — see
`.env.production.example`); add SPF/DKIM at the provider. Still deferred: moving the edge-level
TrustedHost/security-headers into app middleware; fail-closed host check. See `PROJECT_STATE.md`.

## 12d. Ingest sweep (meeting-delivery resilience, 2026-09-10)

One-time after deploying the ingest-jobs migration:

    sudo /opt/aicg/deploy/ingest-sweep.sh install-cron

Installs two cron entries: retries failed/stuck meeting-ingest jobs every
15 minutes, and a reconciliation every 6 hours (at :45) that enqueues any
Fireflies meeting whose webhook never arrived. Check runs: `journalctl -t aicg-ingest`.
Failed deliveries are visible (and manually retryable) on /superadmin.

## 12e. External task assignees — per-org sender email (2026-09-29)

Tasks can be assigned to people outside the app (org contact book), notified
by email with a mark-done button. Works with the existing SMTP creds out of
the box; one optional layer of setup. (A WhatsApp/Twilio rail existed
2026-09-29 → 2026-10-10 but was removed before ever being activated.)

### Per-org sender email (Gmail alias — required per org that wants its own From address)

1. Google Admin (`admin.google.com`) → Directory → Users → the `solutions@`
   user → *Email aliases* → add `{org}@aicgbuilds.com` (free, no license;
   max 30 aliases per user).
2. Gmail logged in as `solutions@` → Settings → *Accounts* → "Send mail as" →
   add the alias with "Treat as an alias" checked (same-account aliases skip
   verification). **REQUIRED** — Gmail silently rewrites an unregistered From
   back to the authenticated address.
3. App: `/superadmin` → org → *Sender email* → the alias. Blank = platform
   default. No .env/DNS/restart; SPF/DKIM/DMARC are domain-level (done 2026-08).
   Account-wide Gmail limit ~2k emails/day across all aliases.


## 12f. Plaud notetaker (2026-10-21)

Per-user, zero server config: each user generates their webhook secret on the
Integrations page and builds their own Zap (Plaud "transcripts generated" →
Webhooks by Zapier POST to their `/webhook/plaud/{user_id}` URL with the
`X-Plaud-Secret` header). Secrets live encrypted in the DB — **no new env
vars**. Nginx already proxies `/webhook/`. Failed/unroutable deliveries show
on the superadmin ingest card like the other providers.
