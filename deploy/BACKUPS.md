# AICG backups — setup, off-box copy, restore

Everything a client trusts us with lives in two places on the VPS:
**Postgres** (`fieldready` — orgs, users, meetings, action items, SOP markdown,
encrypted API keys) and the **data dir** (`/opt/aicg/data` — uploaded SOP
originals + branding logos). `deploy/backup.sh` captures both, plus `.env`
(the `ENCRYPTION_KEY` in it is required to ever read the stored Fireflies /
Anthropic keys — a DB backup without it is partially ciphertext).

## One-time setup (VPS)

```bash
sudo /opt/aicg/deploy/backup.sh                # take the first backup, check output
sudo /opt/aicg/deploy/backup.sh install-cron   # nightly at 03:15 UTC
```

Backups land in `/var/backups/aicg/aicg-<timestamp>/` (`db.dump`, `data.tar.gz`,
`env`), root-only, pruned after 14 days (`KEEP_DAYS` to change).

## Off-box copy (do this — a local backup dies with the disk)

Recommended: **Backblaze B2** (cheap, simple) via rclone, but any rclone-supported
target (S3, another server over SFTP, Google Drive) works the same way:

```bash
sudo apt install -y rclone
sudo rclone config          # create a remote, e.g. name "b2" (B2: keyID + appKey)
echo 'RCLONE_REMOTE=b2:aicg-backups' | sudo tee /etc/aicg-backup.env
sudo /opt/aicg/deploy/backup.sh   # verify: ends with "Synced to b2:aicg-backups"
```

Every nightly run then mirrors `/var/backups/aicg` to the remote (deletions from
rotation propagate — the remote keeps the same 14-day window).

> Backups contain secrets (`env`) and client documents. Treat the remote bucket
> like the server: private, unique credentials, no sharing.

## Monitoring

- `journalctl -t aicg-backup` — nightly run output
- `sudo ls -lt /var/backups/aicg | head` — is the newest backup from last night?
- A backup that ends with "LOCAL ONLY" warnings has **not** left the box.

## Restore (tested procedure)

On a fresh VPS: run `deploy/bootstrap.sh` first (installs Postgres/nginx/venv),
then restore over it. On the existing box, just stop the app first.

```bash
sudo systemctl stop aicg-api
B=/var/backups/aicg/aicg-<timestamp>          # pick the backup to restore

# 1. Database — drop and recreate, then pg_restore
sudo -u postgres psql -c "DROP DATABASE IF EXISTS fieldready;"
sudo -u postgres psql -c "CREATE DATABASE fieldready OWNER aicg;"
sudo -u postgres pg_restore -d fieldready --no-owner --role=aicg "$B/db.dump"

# 2. Uploaded files
sudo rm -rf /opt/aicg/data
sudo tar -xzf "$B/data.tar.gz" -C /opt/aicg
sudo chown -R aicg:aicg /opt/aicg/data

# 3. Env (only on a fresh box — the live box already has it)
sudo install -m 600 -o aicg -g aicg "$B/env" /opt/aicg/.env

sudo systemctl start aicg-api
curl -fsS https://app.aicgbuilds.com/api/public/branding/test   # smoke test
```

Also sign in and open a meeting + ask the SOP assistant a question — that
exercises DB + files + decryption end-to-end.

## Notes

- `db.dump` is pg_dump **custom format**: use `pg_restore` (not psql); it's
  compressed and supports selective restore (`pg_restore -l` to list).
- Restoring an older backup logs everyone out only if `JWT_SECRET` differs
  (same `.env` = sessions keep working, minus any revoked in between).
- Redis (rate-limit counters) is deliberately NOT backed up — counters are
  transient.
- Fireflies re-delivery: meetings that arrived after the backup was taken can
  be re-fetched by asking users to use "Run AI analysis"/reprocess, or via
  Fireflies' dashboard re-send; idempotency (org_id + fireflies_meeting_id)
  makes duplicates safe.
