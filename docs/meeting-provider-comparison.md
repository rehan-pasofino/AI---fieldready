# Meeting Notetaker Comparison — Fireflies vs Read.ai (for FieldReady / J.A. Greene)

_Prepared 2026-08-13. Pricing taken directly from the vendors' official pricing pages and Fireflies' official API docs (Aug 2026). Verify current numbers before purchasing._

## Scope

Evaluating which meeting-transcription provider J.A. Greene should use to feed
FieldReady's Meeting Intelligence. JAG = ≈26 employees: 2 owners + ≈6 project
managers who **run** meetings, and ≈18 who don't.

---

## Key fact: you do NOT need a paid seat for all 26

On **both** platforms, only the person who **hosts** the meeting needs a paid
seat — the notetaker attaches to the host's calendar; other attendees need
nothing. And in FieldReady, the other ≈18 employees receive their action items
and view meetings **inside the app** — they never touch Fireflies or Read.ai.

**You buy ≈8 seats (2 owners + 6 PMs), not 26.** Fewer if some PMs don't host.

---

## Cost (for ≈8 meeting-runners)

| | Fireflies | Read.ai |
|---|---|---|
| Lowest tier that runs **our integration** | **Pro** — API + per-owner webhooks (Free has neither) | **Pro** — webhooks (Free has none) |
| Per seat, annual billing | **≈$10/mo** | ≈$15/mo |
| Per seat, monthly billing | ≈$18/mo | ≈$19.75/mo |
| Seat minimum | None | None on Pro (Enterprise+ has a 5+ license min — not needed) |
| **≈8 seats, annual** | **≈$80/mo (≈$960/yr)** | **≈$120/mo (≈$1,440/yr)** |

**Fireflies is ≈$40/mo (≈$480/yr) cheaper** at this size. Our integration uses
each host's **own** webhook + API key (the "Meeting Host = me" model), which runs
on Fireflies **Pro ($10)** — Fireflies only requires the pricier Enterprise tier
for *team-wide* webhooks, which we deliberately don't use. Read.ai's cheapest
webhook-capable tier is Pro at $15.

> Note: Fireflies' pricing page lists "API access" from Pro but doesn't itemize
> webhooks separately; the tier read here comes from Fireflies' API docs
> (per-owner webhooks are not tier-gated; only team-wide webhooks need
> Enterprise). Worth a one-line confirmation with Fireflies before purchase.

---

## Ease of use, day to day

**Roughly a tie.** Both auto-join calendar meetings (Zoom / Google Meet / Teams),
transcribe, and summarize with no effort during the call. A PM's daily
experience is essentially identical.

---

## Setup complexity — the real differentiator (favors Read.ai)

- **Fireflies is per-user and fiddly.** Each of the 8 hosts must individually:
  get a Pro seat, generate an API key, paste it into FieldReady Settings,
  copy their personal webhook URL, create the webhook in Fireflies *with* the
  signing secret, and add a "Meeting Host = my email" rule. That's all of Part 3
  of the onboarding guide — ≈10 min per person, and the step users most often get
  wrong. Every new PM repeats it.
- **Read.ai is workspace-level — one setup, total.** An admin configures **one**
  webhook for the whole workspace. No per-user keys, no per-user rules. New PM
  joins → nothing to configure. Much less friction for non-technical staff.

---

## Integration effort in FieldReady — the real differentiator (favors Fireflies)

- **Fireflies is already built, live, and tested.** Zero additional development;
  JAG can onboard today.
- **Read.ai is not built yet.** It's been verified *viable* (a real webhook
  payload was captured 2026-08-13: routing by `owner.email`, HMAC signature, and
  transcript shape all check out), but wiring it in is a focused dev effort:
  a new webhook endpoint, per-org signing-secret storage, a transcript adapter,
  a provider tag on meetings, and matching onboarding changes. About a few days
  before production-ready.

---

## Other factors

- **Privacy / consent:** Read.ai has drawn criticism for auto-joining and
  summarizing meetings without explicit consent (some universities warned staff
  off it). Lower stakes for a construction firm, but "a bot silently joined and
  recorded" can be awkward in client meetings. Fireflies is generally seen as
  more transparent about the notetaker's presence.
- **Transcript quality:** in the captured test, Read.ai rendered an Urdu/English
  meeting into Hindi/Devanagari — messy. Very likely a non-issue for JAG's
  **English** meetings, but worth spot-checking on a couple of real calls.
- **Maturity for our pattern:** Fireflies' per-user API + host rules is a proven
  fit (FieldReady was built on it). Read.ai's API is still labeled open beta.

---

## Recommendation

Fireflies wins on **two** of the three axes — it's already built and it's cheaper.
Read.ai's only edge is simpler onboarding.

1. **Launch JAG on Fireflies now** — live, tested, no build required, and ≈$40/mo
   cheaper. Put the ≈8 owners/PMs on Fireflies **Pro** ($10/seat annual);
   everyone else stays seat-free.
2. **Keep Read.ai as a fallback**, not a cost play — its one-webhook-per-workspace
   model is genuinely simpler to onboard, so it's worth revisiting only if the
   per-user Fireflies setup proves painful across the 8 hosts. Note it would cost
   *more*, not less, and requires a few days of build first.
3. **Optionally, support both** and let each org choose — but only after JAG is
   live and you've felt whether the Fireflies onboarding friction is a real
   problem in practice.

---

## Sources

**Official (primary — pricing and tiers taken from these):**
- Fireflies pricing — <https://fireflies.ai/pricing> (Pro $10/seat annual incl. API access)
- Fireflies API — webhooks documentation — <https://docs.fireflies.ai/graphql-api/webhooks> ("Team-wide webhooks are only supported for the Enterprise tier"; per-owner webhooks not tier-gated)
- Fireflies API overview — <https://fireflies.ai/fireflies-api>
- Read.ai pricing — <https://www.read.ai/pricing> (Pro $15/user annual incl. webhooks)
- Read.ai webhooks — getting started (support) — <https://support.read.ai/hc/en-us/articles/16352415827219-Getting-Started-with-Webhooks>
- Read.ai webhooks announcement — <https://www.read.ai/post/read-integration-webhooks>

**Background (third-party; used only for orientation, not final numbers):**
- Read.ai plan breakdown — <https://meetgeek.ai/blog/read-ai-pricing>
- Fireflies vs Read.ai (Fireflies-authored, treat as biased) — <https://fireflies.ai/blog/fireflies-vs-read-ai/>

> Correction note: an earlier draft put Fireflies' integration on the Business
> tier ($19), citing a third-party page. Fireflies' own pricing page + API docs
> confirm **Pro ($10)** is sufficient for our per-owner webhook + API model —
> which makes Fireflies the cheaper option, not Read.ai.


---

## Addendum (2026-10-21): Plaud — third provider, shipped

Plaud (the in-person AI voice recorder) was added as the third source. It has
no webhooks and no public API; its only official automation outlet is the
**Zapier integration** (triggers "transcripts generated" / "summaries
generated" — on Plaud Web v4+ this is the "Zapier Zaps" connector). The
integration is therefore a **Zapier relay**: each user's Zap POSTs the
finished transcript to their personal `/webhook/plaud/{user_id}` URL.

Provider checklist as built:
- Adapter `services/plaud.py` — tolerant alias parsing (we define the JSON
  contract; the user maps fields in the Zap editor), deterministic
  hash-fallback dedupe id when no file id is mapped.
- Auth: per-user shared secret in the `X-Plaud-Secret` header, compared
  constant-time — the THIRD convention (Fireflies = HMAC/literal key,
  Read.ai = HMAC/base64 key) because Zapier can't compute HMACs.
- Inline transcript rides the durable ingest job (Read.ai pattern); per-user
  routing via the URL (Fireflies pattern); settle delay 0; no reconciliation
  (nothing to poll); `source_url`/`host_email` are null by design.
- Caveats: the recommended action is a FREE "Code by Zapier" step whose JS
  fetch POSTs to the webhook (the Integrations card generates the snippet,
  URL baked in; free Code steps get 1s runtime — ample for a transcript
  POST). The premium "Webhooks by Zapier" action works too on paid plans.
  Zapier's Zap test
  creates a real meeting; the trigger's exact field names are only visible in
  the Zap editor — the Integrations card pins the mapping and the parser
  tolerates aliases.
