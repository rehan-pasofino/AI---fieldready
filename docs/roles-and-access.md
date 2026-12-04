# Roles & access

Who can see and do what in your workspace. Written for J.A. Greene — the two roles
your team uses day to day are **Member** and **Admin**.

Prepared by AICG · last updated 2026-10-10.

---

## Member

The default role — what everyone on the team gets.

**Meetings**
- Sees the meetings they **recorded** (their own Fireflies meetings) or where they have
  an **assigned action item** — not the whole company's meetings.
- On meetings they recorded, they're the owner: they can assign action items (to
  teammates, outside contacts, or both), add items the AI missed, edit or delete items,
  delete the meeting, or re-run the analysis.
- On meetings where they only hold an assignment: read-only, plus **Mark done** on
  their own items (on a shared task, one person finishing it clears it for everyone)
  and **Undo**.

**Tasks**
- The Tasks page with **To me** (their assignments) and **By me** (items they handed
  out from their own meetings) tabs.

**Ask / AI**
- **Ask your meetings** — chat that answers from the meetings they can see.
- **SOP Assistant** — chat that answers from the company SOP library, with citations.

**Documents**
- View and download everything in the SOP library. No upload, no delete.

**Outside contacts**
- Can look up, add, and update outside contacts (subs, inspectors, owner reps) in the
  company contact book. Deleting a contact is admin-only.

**Integrations**
- Connects their **own** Fireflies account (personal webhook URL + signing secret).

**Everything else**: their own notifications and settings, installing the app on
their phone.

**Members cannot**: see other people's meetings, view company-wide task lists, manage
the team, upload or delete SOP documents, or open Client Reports.

---

## Admin

Everything a Member has, plus company-wide visibility and the management pages.

**Company-wide visibility**
- **All meetings** in the company, and company-wide chat answers.
- **Every action item** in the company (the "Org" task scope).
- Owner-level powers on **any** meeting or action item: assign, edit, delete,
  re-run analysis, undo a mistaken Mark done.

**Team**
- Invite people (choosing their role), change roles, remove members (their open
  items return to the unassigned pool), revoke pending invites.

**Documents**
- Upload and delete SOPs in the library — this is what the SOP Assistant answers from.

**Outside contacts**
- Everything members can, plus **delete** a contact (blocked while the contact still
  holds open tasks, so nothing gets orphaned).

**Integrations**
- The company-wide **Read.ai** connection, in addition to their own Fireflies.

**Client Reports**
- The full weekly client report workflow, on every project: schedule upload,
  milestones, delays & change orders, photos, generating the PDFs, and the project
  archive. Admins can also create projects and manage who works each one.

---

## Outside contacts (not a login)

People outside the company — subs, inspectors, owner reps — can be assigned action
items right alongside teammates. They get an email with a secure link to their one
task, and a button to mark it done. The link works for
90 days, shows them nothing else, and is cancelled if the task is reassigned or
removed. They never sign in and can't see anything beyond their own task.

---

## Quick reference

| Capability | Member | Admin |
|---|:---:|:---:|
| Own + assigned meetings; tasks To me / By me | ✅ | ✅ |
| Full control of meetings they recorded | ✅ | ✅ |
| Mark own assignments done / undo | ✅ | ✅ |
| Ask your meetings (their meetings) | ✅ | ✅ company-wide |
| SOP Assistant + view/download the SOP library | ✅ | ✅ |
| Contact book: look up / add / update | ✅ | ✅ |
| Contact book: delete | — | ✅ |
| Own Fireflies connection | ✅ | ✅ |
| All company meetings + company task list | — | ✅ |
| Full control of ANY meeting or item | — | ✅ |
| Team: invite, change roles, remove | — | ✅ |
| Documents: upload / delete SOPs | — | ✅ |
| Read.ai company connection | — | ✅ |
| Client Reports (all projects) | — | ✅ |

Anything outside these two roles — company branding and logo, turning features on,
new workspaces — is handled by AICG. Just ask.
