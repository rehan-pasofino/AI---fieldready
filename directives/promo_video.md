# Directive: produce / refresh the marketing promo video

**Objective:** a ~90s screen-recorded promo of the app dressed as a fictional
contractor ("Meridian Builders"), with caption pills, title cards, and an AI
voiceover. Re-run after meaningful UI changes so the video never goes stale.

**Pipeline (3 commands + assembly):**

1. **Stage** (from `backend/`, dev stack running — backend :8000, vite :4381):
   `PYTHONPATH=$PWD .venv/bin/python ../execution/stage_guide_shoot.py --org-name "Meridian Builders" --logo "../marketing/promo/assets/meridian-logo.png"`
   Fictional data only (Riverside Commons meeting, Maria/James/Alex personas);
   also deactivates leftover `E2E Vista Endo` WCR projects (permanent, they're
   e2e litter) and hides the dev identity (superadmin parked, host_email set).
2. **Record** (from `frontend/`): `node scripts/promo-record.mjs [scene]`
   Scenes: whitelabel, mobile, sop, meeting, tasks, wcr — **this order matters**
   (meeting/tasks mutate item states other scenes would show). The wcr scene
   self-preps its demo project (creates + syncs the 65-task fixture, clears the
   gate, warms MPXJ/WeasyPrint with a quiet v1 generate) and exports the v2 PDF
   for the zoom shot. SOP answers are an in-page paced SSE fake (no API key
   needed). Clips land in `marketing/promo/clips/`.
3. **Assemble** (from `marketing/promo/`): `./assemble.sh [vo.mp3]`
   → `out/promo-silent.mp4` (or `out/promo.mp4` with the narration track).
   Caption pills are pre-rendered PNGs (`assets/captions/`) because the
   Homebrew ffmpeg lacks drawtext; regenerate them via the snippet in git
   history / by editing text in `promo-record`'s caption map era.
4. **Restore:** `stage_guide_shoot.py --cleanup` (org name/logo/meetings back).

**Gotchas learned:**
- zoompan multiplies frames — cap duration on the OUTPUT (`-t` after filters).
- Caption pill HTML: `align-items: flex-start` or the pill stretches to the
  viewport; await `document.fonts.ready` before screenshotting.
- Playwright videos have no OS cursor — the recorder injects a fake dot.
- Tenant-host (branded login) shots need the production-preview server with
  `VITE_APP_ORIGIN` baked in — the white-label beat uses the in-app shell
  instead.
- Voiceover: Higgs `generate_audio` (uses credits — confirm with the user;
  script in `narration.md`, user-approved text only).
