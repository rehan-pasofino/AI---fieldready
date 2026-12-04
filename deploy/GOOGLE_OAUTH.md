# Google OAuth setup for AICG

Sign-in uses Google (recommended) via OpenID Connect. You register **one** OAuth client and
paste its two values into `/opt/aicg/.env`. Because all logins route through the single app
host, you never touch this again when adding client orgs.

Console: <https://console.cloud.google.com>

## 1. Project

Create or pick a project (e.g. **AICG**) at the top-left project picker.

## 2. OAuth consent screen

**APIs & Services → OAuth consent screen**

- **User type: External.** (Your clients sign in with their own Google accounts, which are
  outside your Workspace, so "Internal" would lock them out.) The app is invite-only at its
  own layer, so External is safe.
- App name **AICG**, a user-support email, and a developer contact email.
- **Scopes:** add `openid`, `email`, `profile` — all non-sensitive, so no Google review.
- **Publish it** (Publishing status → "Publish app" / "In production"). Non-sensitive scopes
  don't need verification, and publishing lets any invited Google user sign in. If you leave
  it in **Testing** instead, only emails you add under "Test users" can log in — fine for a
  first smoke test with just `user@example.com`, but you'd add each client tester by hand.

## 3. OAuth client ID

**APIs & Services → Credentials → Create Credentials → OAuth client ID**

- **Application type: Web application**
- **Name:** AICG Web
- **Authorized redirect URIs → Add URI:**

  ```
  https://app.aicgbuilds.com/api/auth/callback/google
  ```

  That is the **only** redirect URI needed (login is centralized on the app host). No
  per-org entries, no trailing slash, exact match.
- (Authorized JavaScript origins can be left empty — this is a server-side flow.)
- **Create** → copy the **Client ID** and **Client secret**.

## 4. Put them in `.env`

In `/opt/aicg/.env`:

```
GOOGLE_CLIENT_ID=<the client id>.apps.googleusercontent.com
GOOGLE_CLIENT_SECRET=<the client secret>
```

Then finish the deploy (re-run `bootstrap.sh`, or restart the service if already up).

## Notes

- The superadmin `user@example.com` and all users must have a **Google-verified email**
  (Workspace and normal Gmail accounts do) — the backend rejects unverified emails.
- Microsoft sign-in is optional and off unless you also set `MICROSOFT_CLIENT_ID/SECRET`; if
  you add it later on the `common` tenant you must register the `xms_edov` optional claim or
  all Microsoft logins reject as unverified. Google needs none of that.
