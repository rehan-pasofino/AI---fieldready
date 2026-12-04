# AICG — Master Specification

> **Product:** AI-powered operations platform for construction contractors
> **Status:** Pre-build spec (v1.0)
> **Owner:** AICG Builds
> **Last updated:** July 2026

---

## 1. Product Overview

AICG is a multi-tenant SaaS platform built for construction contractors. It turns meetings, documents, and past project data into structured, actionable output. The platform centers on a shared **document intelligence layer** (vector search over each org's documents) that powers multiple features.

### Core value proposition
Contractors waste hours on manual, repetitive knowledge work — writing up meeting notes, tracking action items across projects, digging through SOPs, and building bids by cross-referencing old proposals. AICG automates all of this from a single platform that already understands their business context.

### The four pillars
1. **Meeting Intelligence** — Fireflies transcripts auto-processed into summaries, decisions, and action items
2. **Action Items** — assign, track, and complete tasks across the team
3. **SOP Assistant** — RAG chatbot that answers questions from the org's SOP library
4. **Proposal Generator** — AI-drafted project bids built from past proposals + SOPs

All four share the same document intelligence layer (pgvector), meaning every document uploaded makes every feature smarter.

---

## 2. Target User

Commercial and residential construction contractors — general contractors, subcontractors, and construction management firms. Typically small-to-mid teams (4–50 people) who currently juggle meetings, project docs, and bids manually.

**First client:** onboarding in progress (< 2 week timeline).
**Internal org:** AICG Builds.

---

## 3. Architecture

### Model: Multi-tenant SaaS
One deployment. All organizations share the same application and database, isolated by `org_id` on every query. Each org gets its own subdomain.

```
app.fieldready.com          → main app, login, org creation
aicg.fieldready.com         → AICG Builds org
{client}.fieldready.com     → each client org
```

> **Domain:** `fieldready.com` or `fieldready.ai` — TBC.
> Requires a **wildcard DNS A record** (`*.fieldready.com → server IP`) and **wildcard SSL cert** (`*.fieldready.com` via Certbot DNS challenge).

### Deployment target
- Existing Ubuntu VPS (`your-server-host`)
- nginx reverse proxy (wildcard server block)
- systemd for process management
- Certbot for SSL

---

## 4. Tech Stack

| Layer | Choice | Notes |
|---|---|---|
| Backend | FastAPI (Python 3.11+) | Async REST API |
| Database | PostgreSQL 15+ with **pgvector** | Vector search inside main DB — no separate vector service |
| ORM | SQLAlchemy 2.x | Async engine |
| Migrations | Alembic | Schema versioning |
| Auth | Microsoft + Google OAuth via Authlib | OAuth-only, no passwords. Microsoft Entra ID (primary — clients are M365) + Google |
| Sessions | JWT (httponly cookies) | Or server-side sessions |
| Frontend | Vue 3 + Vite | PWA-enabled |
| PWA | vite-plugin-pwa (Workbox) | Installable, offline shell, push-ready |
| Embeddings | OpenAI `text-embedding-3-small` | Cheap, high quality |
| LLM | Claude Sonnet (`claude-sonnet-4-6`) | Summaries, SOP answers, proposal drafts |
| Doc parsing | pdfplumber, python-docx, chardet | PDF / Word / txt extraction |
| File storage | Local filesystem per org | `/data/orgs/{org_id}/...` — S3 later |
| Email | Gmail SMTP (app password) → transactional provider later | Notifications |
| Web server | nginx + Certbot | Wildcard SSL |
| Process mgr | systemd | Auto-restart, boot persistence |
| *Future: real-time* | *WebSockets (FastAPI) + Redis pub/sub* | *For messaging/inboxes — see §15. Not in v1.* |

### Environment variables
```
# Database
DATABASE_URL=postgresql+asyncpg://USER:PASS@localhost/fieldready

# Auth — Microsoft Entra ID (primary)
MICROSOFT_CLIENT_ID=
MICROSOFT_CLIENT_SECRET=
MICROSOFT_TENANT=common      # "common" allows any M365 org + personal accounts

# Auth — Google (secondary)
GOOGLE_CLIENT_ID=
GOOGLE_CLIENT_SECRET=

# Sessions
JWT_SECRET=
SESSION_SECRET=

# AI
# NOTE: no global Anthropic key — each org has its own key (Fernet-encrypted in DB),
# created inside a dedicated Anthropic workspace so spend/rate limits apply per client.
# See §6 "Anthropic key provisioning". OpenAI embeddings key stays platform-wide.
OPENAI_API_KEY=

# Email
GMAIL_ADDRESS=
GMAIL_APP_PASSWORD=

# App
APP_DOMAIN=fieldready.com
ENCRYPTION_KEY=          # Fernet key for encrypting per-user Fireflies API keys + per-org Anthropic API keys
SUPERADMIN_EMAIL=        # bootstrap the first super admin
```

---

## 5. User Roles & Permissions

```
Super Admin (AICG / platform owner)
  ├── creates Organizations
  ├── appoints Org Admins
  └── platform-wide visibility

Org Admin
  ├── sees ALL meetings in their org
  ├── invites / removes team members
  ├── manages SOP documents & past proposals
  ├── manages org settings & branding
  └── all member permissions

Org Member
  ├── sees OWN meetings + meetings they have assigned action items in
  ├── uses SOP Assistant
  ├── creates & manages proposals
  ├── assigns & completes action items
  └── manages own profile & Fireflies API key
```

**Isolation rule:** every query is scoped by `org_id`. A user in one org can never read another org's data. Enforced at the query layer, not just the UI.

---

## 6. Authentication & Onboarding

### Auth method
OAuth only (Authlib) — **Microsoft Entra ID** (primary; clients are on Microsoft 365) and **Google** (secondary; for Google Workspace clients). No passwords stored.

The login page presents two buttons: "Sign in with Microsoft" and "Sign in with Google". Whichever provider a user authenticates with, they resolve to the same `User` record **by email address** — an invited `user@example.com` matches whether he signs in via Microsoft or Google, as long as the verified email matches the invite. The `auth_provider` field records which provider was used.

### Org creation
Super Admin creates orgs manually via `/superadmin` panel — sets org name, slug (subdomain), the org's Anthropic API key, and appoints the initial Org Admin by email.

### Anthropic key provisioning (per client org)
All client orgs run on AICG's single Anthropic account, but each org gets its **own API key inside a dedicated Anthropic workspace** so monthly spend caps and rate limits apply per client, and usage/cost reports can be pulled per workspace.

Per-client checklist (in the Anthropic Console — key creation and limit-setting are Console-only; workspace creation could later be automated via the Admin API):
1. Create a workspace named for the org (e.g. "AICG – Acme Construction")
2. Create an API key inside that workspace
3. Set the workspace's monthly spend limit (and rate limits if needed)
4. Paste the key into the `/superadmin` org form → stored Fernet-encrypted on the Organizations row

**Strict mode — no fallback:** an org with no Anthropic key configured has all AI features (meeting summaries, SOP assistant, proposal drafts) disabled, with a clear message in the UI. There is no shared/global fallback key.

### Invite flow
1. Org Admin enters teammate's email in `/admin/team`
2. System creates an `Invite` record with a unique token, sends invite email
3. Recipient clicks link → `app.fieldready.com/invite/{token}`
4. Signs in with Microsoft or Google (must use an email matching the invite)
5. On success, user is created, linked to the org, `auth_provider` recorded, invite marked accepted
6. Redirected into their org subdomain

### Session
JWT in httponly cookie, scoped to org subdomain. Middleware resolves `org_id` from subdomain + validates user belongs to that org.

---

## 7. Database Schema

> All tables use UUID primary keys. All org-scoped tables carry `org_id` (indexed).
> Timestamps (`created_at`, `updated_at`) on all tables.

### Organizations
| Column | Type | Notes |
|---|---|---|
| id | UUID (PK) | |
| name | text | "AICG Builds" |
| slug | text (unique) | "aicg" → aicg.fieldready.com |
| plan | enum | free / pro / enterprise |
| anthropic_api_key | text (encrypted) | Fernet-encrypted, nullable — key from the org's dedicated Anthropic workspace; AI features disabled while null |
| branding | JSONB | logo URL, company info for proposals (nullable) |
| created_at | timestamp | |

### Users
| Column | Type | Notes |
|---|---|---|
| id | UUID (PK) | |
| org_id | UUID (FK) | |
| email | text (indexed) | the identity anchor — matches invites across providers |
| name | text | |
| auth_provider | enum | microsoft / google |
| provider_id | text | unique ID from the OAuth provider |
| role | enum | superadmin / admin / member |
| fireflies_api_key | text (encrypted) | Fernet-encrypted, nullable |
| created_at | timestamp | |

### Invites
| Column | Type | Notes |
|---|---|---|
| id | UUID (PK) | |
| org_id | UUID (FK) | |
| email | text | |
| token | text (unique) | |
| invited_by | UUID (FK → Users) | |
| accepted_at | timestamp | nullable |
| created_at | timestamp | |

### Meetings
| Column | Type | Notes |
|---|---|---|
| id | UUID (PK) | |
| org_id | UUID (FK) | |
| user_id | UUID (FK → Users) | meeting owner |
| fireflies_meeting_id | text | |
| title | text | |
| date | text | formatted date |
| duration | text | |
| participants | text | comma-separated |
| summary | text | Claude-generated |
| key_decisions | JSONB | array of strings |
| created_at | timestamp | |

### ActionItems
| Column | Type | Notes |
|---|---|---|
| id | UUID (PK) | |
| meeting_id | UUID (FK) | |
| org_id | UUID (FK) | |
| task | text | |
| owner | text | Claude-extracted name |
| deadline | text | |
| assigned_to | UUID (FK → Users) | nullable |
| assigned_by | UUID (FK → Users) | nullable |
| assigned_at | timestamp | nullable |
| status | enum | pending / assigned / done |
| completed_at | timestamp | nullable |
| created_at | timestamp | |

### Documents
> Unified table for SOPs and past proposals — distinguished by `doc_type`.

| Column | Type | Notes |
|---|---|---|
| id | UUID (PK) | |
| org_id | UUID (FK) | |
| doc_type | enum | sop / proposal |
| filename | text | |
| file_path | text | local path |
| uploaded_by | UUID (FK → Users) | |
| uploaded_at | timestamp | |

### DocumentChunks
| Column | Type | Notes |
|---|---|---|
| id | UUID (PK) | |
| doc_id | UUID (FK → Documents) | |
| org_id | UUID (FK) | denormalized for fast filtering |
| doc_type | enum | denormalized (sop / proposal) |
| chunk_text | text | |
| chunk_index | int | position in doc |
| page_ref | text | page/section reference, nullable |
| embedding | vector(1536) | pgvector — text-embedding-3-small dims |

### Proposals
| Column | Type | Notes |
|---|---|---|
| id | UUID (PK) | |
| org_id | UUID (FK) | |
| created_by | UUID (FK → Users) | |
| project_name | text | |
| client_name | text | |
| job_details | JSONB | type, location, scope, size |
| generated_content | text | draft (markdown or HTML) |
| status | enum | draft / finalized |
| created_at | timestamp | |
| updated_at | timestamp | |

### Notifications
> Generalized notification spine. Built now (replaces scattered email calls), extended later for in-app messaging. See §15.

| Column | Type | Notes |
|---|---|---|
| id | UUID (PK) | |
| org_id | UUID (FK) | |
| user_id | UUID (FK → Users) | recipient |
| type | enum | meeting_processed / action_assigned / action_completed / (later: message / mention) |
| payload | JSONB | type-specific data (meeting_id, action_item_id, etc.) |
| channels | JSONB | which channels fired, e.g. ["email"] — later ["email","in_app","push"] |
| read_at | timestamp | nullable (for in-app) |
| created_at | timestamp | |

---

## 8. Features (Detailed)

### 8.1 Meeting Intelligence

**Trigger:** Fireflies webhook per user → `POST /webhook/fireflies/{user_id}`

**Pipeline:**
1. Webhook receives `{ event, meeting_id }`. Acknowledge with 200 immediately, process in background.
2. Handle Fireflies test pings (`event: "test"`) gracefully.
3. Real event is `meeting.transcribed`.
4. Look up user by `user_id` in URL → get their encrypted Fireflies API key → decrypt.
5. Fetch transcript via Fireflies GraphQL API (`https://api.fireflies.ai/graphql`).
   - Query fields: `id, title, date, duration, participants, sentences { speaker_name, text, start_time }`
   - **Note:** field is `text`, NOT `raw_words` (schema changed).
6. Format transcript into speaker-labeled text.
7. Send to Claude → structured JSON: `{ summary, action_items[], key_decisions[] }`.
8. Store meeting + action items in DB (scoped to user's org).
9. Email the meeting owner a formatted summary.

**Claude output contract (JSON):**
```json
{
  "summary": "3-5 sentence executive summary",
  "action_items": [
    { "owner": "name or TBD", "task": "...", "deadline": "... or Not specified" }
  ],
  "key_decisions": ["decision 1", "decision 2"]
}
```

**Important:** webhook only fires for meetings the Fireflies account owner organizes. Each user connects their own Fireflies account.

### 8.2 Action Items

- Displayed per meeting: task, owner, deadline, status.
- **Assign:** dropdown of org members → sets `assigned_to`, `assigned_by`, `assigned_at`, status → `assigned`.
- Assignee receives email notification.
- Assignee sees it in `/assigned` ("Assigned to me").
- Assignee can **mark done** → status `done`, `completed_at` set.
- Completion visible to meeting owner in meeting detail view.

### 8.3 SOP Assistant (RAG)

**On document upload (doc_type = sop):**
1. Store file at `/data/orgs/{org_id}/sops/`.
2. Extract text (pdfplumber / python-docx / chardet by type).
3. Chunk (~500 tokens, ~50 token overlap), preserving page/section refs.
4. Embed each chunk (OpenAI text-embedding-3-small → vector(1536)).
5. Store chunks + embeddings in `DocumentChunks`, tagged `org_id`, `doc_type=sop`.

**On user question:**
1. Embed the question.
2. pgvector similarity search (cosine) over `DocumentChunks` WHERE `org_id = ?` AND `doc_type = 'sop'`, top 3–5.
3. Send chunks + question to Claude.
4. Return: extracted snippet + source doc name + page/section reference.

**UI:** dedicated chat page. User asks → answer with snippet + clickable source doc reference.

### 8.4 Proposal Generator

**Input:** contractor fills a form — project name, client name, project type, location, scope description, size/scale.

**Generation:**
1. Embed the job description/scope.
2. pgvector search over `DocumentChunks` WHERE `org_id = ?` — pulls from BOTH `doc_type = 'proposal'` (past bids) AND `doc_type = 'sop'`.
3. Send job details + retrieved context to Claude with a proposal-drafting prompt.
4. Claude generates a structured draft: scope of work, line items, terms, timeline — in the contractor's own voice/pricing style (learned from past proposals).
5. Store as `Proposals` record, status `draft`.

**Editing:** contractor edits inline (rich text editor).

**Export:** PDF and Word, using org branding (logo, company info) as letterhead.

**Key insight:** past winning proposals contain real pricing, scope language, and terms. Using them as RAG context makes output specific to that contractor, not generic.

### 8.5 Notifications

All notifications route through a single **`notify(user, type, payload)`** service (`services/notify.py`) — never scattered email calls. See §15 for the full rationale.

Current notification types (all delivered via email today):
- `meeting_processed` (to owner)
- `action_assigned` (to assignee)
- `action_completed` (to meeting owner)

Each call writes a `Notifications` row AND dispatches to the active channels. Today the only channel is email; the same call sites later gain in-app + push channels with zero changes to the calling code.

PWA push notifications for action item assignments — later phase.

---

## 9. Routes / Pages

### App (org subdomain)
```
/login                    OAuth entry (Microsoft + Google)
/dashboard                meeting list (own + assigned)
/meetings/{id}            meeting detail + action items
/assigned                 action items assigned to me
/sop                      SOP Assistant chat
/proposals                proposal list (draft + finalized)
/proposals/new            job details form
/proposals/{id}           edit/review generated proposal
/proposals/{id}/export    download PDF or Word
/settings                 profile, Fireflies API key
```

### Admin (org subdomain, admin role)
```
/admin/team               invite/manage members, roles
/admin/docs               upload/manage SOPs + past proposals
/admin/branding           logo, company info for proposals
```

### Super Admin (app.fieldready.com)
```
/superadmin               create orgs, appoint admins
```

### Webhooks
```
POST /webhook/fireflies/{user_id}    per-user Fireflies webhook
```

---

## 10. Design System

> Derived from the AICG brand book (Boto Agency, 2026).

### Colors
```css
--color-white:    #F2F3F7;   /* backgrounds, card surfaces */
--color-silver:   #D0D5E3;   /* borders, subtle backgrounds */
--color-slate:    #8D93A0;   /* secondary text, meta, placeholders */
--color-orange:   #E74715;   /* primary accent, CTAs, active states */
--color-midnight: #081333;   /* primary text, sidebar, dark surfaces */
```

> Note: `#0A2E49` (dark blue) from the original brand book is intentionally excluded.

Opacity derivatives for hierarchy:
```css
--color-midnight-60: rgba(8, 19, 51, 0.6);   /* secondary text on light */
--color-midnight-12: rgba(8, 19, 51, 0.12);  /* hairline borders */
```

### Typography
```css
--font-display: 'Geist', sans-serif;        /* headings, navigation, titles */
--font-body:    'Nunito Sans', sans-serif;  /* body text, labels, paragraphs */
```
Both are variable fonts, OFL-licensed (free for commercial use). Geist (Vercel) ships 9 weights (Thin→Black); Nunito Sans is a variable font with weight, width, and optical-size axes. Self-host the font files (in the brand assets folder) or load via Google Fonts.

### Visual language
- Dark midnight surfaces (sidebar, headers) with orange accent
- White/off-white content areas
- Orange for all primary actions and active states
- Geometric, angular brand motifs (Growth / Connection / Foundation)
- Thin orange rules as structural dividers
- High contrast throughout — "clear, strong, future-focused"
- Uppercase labels with letter-spacing for meta text
- Minimal border-radius on structural elements; subtle radius on cards

### UI application
| Element | Style |
|---|---|
| Sidebar | midnight bg, white nav text, orange active indicator |
| Main content | white bg |
| Primary button | orange fill, white text |
| Cards | white, silver border |
| Section headers | midnight, Geist medium/bold |
| Body text | midnight, Nunito Sans regular |
| Secondary text | slate, Nunito Sans |
| Dividers | thin orange or silver rules |

### Logo & branding
The product is branded **AICG** and uses the AICG visual identity.

- **Mark:** use the **orange glyph only** (the isolated `#E74715` angular monogram) — NOT the full "AiCG" wordmark lockup. Official glyph SVG is in the AICG Branding Drive folder (`Logo/RGB/SVG`, file `ACG-26.svg` / `ACG-23.svg` — the standalone icon).
- **Product wordmark:** "AICG" set in Geist Bold, ~18px, letter-spacing −0.01em, next to the glyph.
- **Org label:** below the glyph+wordmark, show the logged-in user's org name (e.g. "AICG") as a plain uppercase Geist label, slate color, letter-spacing 0.1em. No switcher/avatar/chevron — each user belongs to one org.
- Geometric supporting elements (Growth/Connection/Foundation) are available in Drive for empty states / login watermark accents — use the glyph as a large low-opacity (~0.06) watermark on dark brand panels.

### Layout patterns (from mockups)
- **Sidebar:** 216px wide, `--color-midnight` bg. Header = glyph + AICG + org label, divider below. Nav items: 14px, icon + label, active state = orange left-bar (3px) + `rgba(231,71,21,0.14)` bg. "Assigned to me" carries an orange count badge. Settings pinned at bottom.
- **Top bar:** 60px, white, search input left, bell + user avatar right.
- **Content:** `--color-white` bg, 24px padding. Page title in Geist 26px/700. Uppercase Geist section labels (11px, letter-spacing 0.08em, slate).
- **Metric cards:** white, silver border, 12px radius. Value in Geist 28px/700; color encodes meaning (midnight=neutral, orange=needs attention, green=done).
- **List rows** (meetings): white cards, 12px radius, orange icon tile (40px) + title + meta + status pill + chevron.
- **Status pills:** `--radius-full`, Geist 600 12px. pending=amber, assigned=orange, done=green (matches token `--status-*`).
- **Action items:** checkbox + task + owner/deadline meta + status pill + Assign button (orange) OR assignee avatar. Done = struck-through + green filled check.
- **User avatars:** 32px circle, orange bg, white Geist initials.

### Responsive
- **Desktop:** sidebar persistent; login is 50/50 split (brand panel left, sign-in right).
- **Mobile (< `--bp-lg`):** sidebar → hamburger drawer; login → stacked (condensed midnight brand strip on top, sign-in below). Touch targets ≥ 48px. Metric cards drop to 2-up or single column.

### Login screen
- Desktop: left = midnight brand panel (glyph, "Intelligent Construction" eyebrow, tagline "Every meeting, turned into action.", glyph watermark); right = sign-in.
- Sign-in: **Microsoft button first** (clients are M365), then Google. 48–50px tall, white, silver border, real provider logos. Invite-only helper text below.

---

## 11. Project Structure

```
fieldready/
├── backend/
│   ├── main.py                 app entry, middleware, subdomain routing
│   ├── config.py               env + settings
│   ├── database.py             async engine, session
│   ├── models.py               SQLAlchemy models
│   ├── auth.py                 Microsoft + Google OAuth, JWT, session middleware
│   ├── encryption.py           Fernet helpers for API keys
│   ├── webhook.py              Fireflies webhook handler
│   ├── routers/
│   │   ├── meetings.py
│   │   ├── action_items.py
│   │   ├── sop.py
│   │   ├── proposals.py
│   │   ├── documents.py
│   │   ├── users.py
│   │   ├── admin.py
│   │   └── superadmin.py
│   ├── services/
│   │   ├── fireflies.py        GraphQL client
│   │   ├── claude.py           Claude API wrapper
│   │   ├── embeddings.py       OpenAI embeddings
│   │   ├── vector_search.py    pgvector similarity queries
│   │   ├── doc_parser.py       PDF/Word/txt → text → chunks
│   │   ├── email.py            SMTP notifications
│   │   ├── notify.py           central notification dispatch — see §15
│   │   └── exporter.py         proposal → PDF/Word
│   ├── alembic/                migrations
│   └── requirements.txt
├── frontend/
│   ├── src/
│   │   ├── main.js
│   │   ├── App.vue
│   │   ├── router/
│   │   ├── stores/             Pinia
│   │   ├── views/
│   │   │   ├── Dashboard.vue
│   │   │   ├── MeetingDetail.vue
│   │   │   ├── Assigned.vue
│   │   │   ├── SopAssistant.vue
│   │   │   ├── Proposals.vue
│   │   │   ├── ProposalNew.vue
│   │   │   ├── ProposalEdit.vue
│   │   │   ├── Settings.vue
│   │   │   ├── admin/
│   │   │   └── superadmin/
│   │   ├── components/
│   │   └── assets/
│   │       └── styles/         design tokens, base css
│   ├── public/
│   │   ├── manifest.json       PWA manifest
│   │   └── icons/              192, 512 icons
│   ├── vite.config.js          vite-plugin-pwa config
│   └── package.json
├── data/                       per-org file storage (gitignored)
├── .env
└── README.md
```

---

## 12. Build Phases

### Phase 1 — Foundation (build first)
- Database schema + migrations (Postgres + pgvector)
- Microsoft + Google OAuth + session middleware + subdomain routing
- Super admin: create orgs, appoint admins
- Invite flow + team management
- User settings (Fireflies API key, encrypted)

### Phase 2 — Meeting Intelligence
- Per-user Fireflies webhook routing
- Transcript fetch → Claude → store pipeline
- Meeting dashboard + detail views
- Email notifications

### Phase 3 — Action Items
- Assignment UI + dropdown
- "Assigned to me" view
- Mark done + completion tracking
- Assignment/completion email notifications

### Phase 4 — Document Intelligence
- Doc upload + parsing + chunking + embedding pipeline
- pgvector search service
- SOP Assistant chat UI
- Admin doc management

### Phase 5 — Proposal Generator
- Job details form
- Retrieval + Claude generation
- Inline editor
- PDF/Word export with org branding

### Phase 6 — PWA + Polish
- PWA manifest, service worker, installable
- Push notifications
- Design system polish across all views
- Mobile responsiveness

---

## 13. Open Items

- [ ] **Domain:** confirm `fieldready.com` vs `fieldready.ai`
- [ ] **Microsoft Entra ID app registration** — register the app in Azure portal, get client ID/secret, set redirect URI to `https://app.fieldready.com/auth/microsoft/callback`, set tenant to `common`
- [ ] **Google Cloud OAuth app** — create OAuth client, set redirect URI to `https://app.fieldready.com/auth/google/callback`
- [ ] **OpenAI API key** for embeddings
- [ ] **Billing:** Stripe integration — deferred, decision pending
- [ ] **Org branding** setup for proposal letterheads — Phase 5
- [ ] **Webhook signature verification** (`x-hub-signature` from Fireflies) — security hardening before public launch
- [ ] Font licensing: Geist + Nunito Sans both OFL, cleared for commercial use. Font files in brand assets Drive folder.

---

## 14. Reference: Existing Pipeline

A working single-tenant version of the Meeting Intelligence pipeline already runs on the VPS (`meetings.aicgbuilds.com`), proving:
- Fireflies GraphQL transcript fetch (field: `text`)
- Claude summary/action-item extraction
- Gmail SMTP delivery
- systemd + nginx + Certbot deployment
- Real webhook event confirmed: `meeting.transcribed` with `meeting_id`

This pipeline's logic (`fireflies.py`, `claude_processor.py`, `email_sender.py`) ports directly into `backend/services/` as the multi-tenant foundation.

---

## 15. Future: Messaging & Inboxes (Architectural Provisions)

In-app messaging and team inboxes are **not built in v1**, but the architecture is designed so they slot in without a refactor. This section documents the intentional provisions.

### 15.1 The `notify()` service pattern (build in v1)

**Rule:** notifications are NEVER sent with inline email calls scattered through feature code. Every notification goes through one dispatcher:

```python
# services/notify.py
async def notify(user, type: str, payload: dict):
    # 1. Write a Notifications row (persistent record)
    # 2. Dispatch to that user's active channels
    #    v1:    email
    #    later: email + in_app (WebSocket push) + PWA push
```

Call sites look like:
```python
await notify(owner, "meeting_processed", {"meeting_id": m.id})
await notify(assignee, "action_assigned", {"action_item_id": ai.id})
```

**Why this matters:** when in-app messaging arrives, message/mention notifications become new `type` values and the in-app + push channels get added *inside* `notify()`. Zero changes to any feature code. This is the single most important provision — it prevents a painful refactor of notification logic spread across meetings, action items, proposals, etc.

### 15.2 Real-time transport (add when messaging is built)

- **WebSockets** (FastAPI native) for live message delivery and inbox updates.
- **SSE** is an acceptable lighter alternative if only server→client push is needed (notification badges, unread counts).
- **nginx** must be configured to proxy WebSocket upgrade headers (`Upgrade`, `Connection`) — note this in the nginx config when the time comes.
- A `backend/ws.py` connection manager handles per-user socket registration, scoped by `org_id`.

### 15.3 Redis (add when messaging is built, or earlier if scaling)

Introduced alongside real-time features for:
- **Pub/sub** — broadcast a message to the right user even across multiple server processes/workers.
- **Presence** — who's online.
- **Unread counts / fan-out** — fast notification badges.

Not required for v1 (single uvicorn process, Postgres-only). Becomes necessary when either (a) messaging is added, or (b) the app scales to multiple workers/servers.

### 15.4 Forward-looking schema (do NOT build in v1)

Sketched so the eventual tables are anticipated and the current schema stays compatible:

```
Conversations
├── id, org_id
├── type (dm / group / channel)
├── title (nullable, for named channels)
├── created_by, created_at

ConversationMembers
├── conversation_id, user_id
├── last_read_at        # drives unread counts
├── joined_at

Messages
├── id, conversation_id, org_id
├── sender_id
├── body
├── attachments (JSONB, nullable)
├── created_at, edited_at, deleted_at
```

The existing `Notifications` table already covers message/mention alerts via new `type` values (`message`, `mention`) — no new notification infrastructure needed, just new types flowing through the same `notify()` spine and WebSocket channel.

### 15.5 Build sequencing

When messaging is prioritized, the order is:
1. Add Redis + WebSocket connection manager (`ws.py`) + nginx WS proxy config.
2. Extend `notify()` with `in_app` (WebSocket) channel — existing notifications instantly gain live delivery.
3. Add Conversations / ConversationMembers / Messages tables + migrations.
4. Build inbox + chat UI in Vue (reuses the existing app shell, sidebar, design system).
5. Add `message` / `mention` notification types.

Because the notification spine, org isolation, user model, and design system already exist, messaging becomes primarily a UI + real-time-transport effort rather than a foundational rebuild.
