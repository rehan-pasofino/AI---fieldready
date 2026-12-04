# AICG promo v2 — script + storyboard (for sign-off)

**Purpose:** client / sales-pitch video (sent to GC and contractor prospects, watched on a phone or laptop in a follow-up email).
**Target length:** ~68s. **Format:** 1920×1080, 30fps, 16:9. **Brand:** app dressed as the fictional "Meridian Builders"; AICG only on the CTA card.
**Style:** 5s AI-generated jobsite hook → art-directed UI demo (app in a browser frame on the navy backdrop, camera pushes into the one element that matters, one outcome caption per scene, music bed) → white-label close → CTA.

## What changes vs. the current cut

| Current cut | v2 |
|---|---|
| Full 1600×900 viewport, sidebar + empty margins in every shot; text unreadable | App recorded at 2× and framed inside a browser chrome on navy; each scene pushes in to a region where the text is legible at phone size |
| Static screens, cursor wandering | Every scene has one motion: a push-in, a state change (item assigned, answer streaming, PDF generating), or a reveal |
| Caption pills at the bottom of raw UI | Captions sit in the navy margin, Geist, orange keyword — never over the UI |
| No music, VO only | Music bed (low, modern, no vocals) + VO ducking |
| Cold open on a text card | Cold open on real-world footage of the problem |

## Script

| # | Time | Scene | On screen | VO (Brian, ElevenLabs) | Caption |
|---|---|---|---|---|---|
| 1 | 0:00–0:05 | **Hook** (AI footage, 2 shots) | Shot A: a superintendent on a jobsite on a phone call, framing walls behind. Shot B: a PM at a desk after hours, spreadsheet + inbox, rubbing eyes. Slow push, desaturated, navy grade. | "Every meeting on a construction project produces promises. Most of them get lost in someone's inbox." | — |
| 2 | 0:05–0:08 | **Title** (card) | Navy card: "Every promise, kept." → morphs to the Meridian dashboard sliding in inside a browser frame. | "Not anymore." | — |
| 3 | 0:08–0:20 | **Meeting Intelligence** | Meeting detail page. Push-in on the summary; cut to the Action items tab; an item gets assigned to James — chip appears, avatar stack updates, toast. | "Every call is summarized minutes after it ends — decisions captured, action items pulled out and assigned to the right person, automatically." | **Meetings** become decisions and tasks — automatically |
| 4 | 0:20–0:29 | **Tasks + follow-through** | Tasks view, "To me" tab, Overdue chip lights up; push-in on an overdue row; the notification bell badge ticks; a reminder email preview slides in on the right. | "Everyone sees exactly what's on their plate, and the app chases the overdue items — so you don't have to." | The app **chases** the overdue stuff |
| 5 | 0:29–0:40 | **SOP Assistant** | SOP chat. Question typed: "What's our change order approval process?" Answer streams (paced SSE fake); push-in on the cited source card; click → the original document opens on the section. | "Your company's own procedures answer questions instantly — with the exact section cited, straight from your documents." | Your SOPs, **cited** to the section |
| 6 | 0:40–0:52 | **Weekly Client Report** | Client Reports → a project. Schedule file dropped in (upload animation) → milestones + delays + change orders populate → "Generate" → progress → "Report generated & filed". | "And the weekly client report? Drop in your schedule and it builds itself — milestones, delays, change orders, photos." | The weekly report, **minutes** not hours |
| 7 | 0:52–0:56 | **PDF beat** | The v2 PDF page 1 rises up through the frame at true aspect (animated crop, not zoompan), Meridian logo in the header. | "Branded. Accurate. Ready to send." | — |
| 8 | 0:56–1:03 | **White-label + mobile** | Split: left, the login page with the Meridian logo on the white tile; right, an iPhone frame with the PWA home screen icon → dashboard. Sidebar logo tile push-in. | "And this isn't our app — it's yours. Your company, your logo, on every screen, and on every phone in the field." | Your **company**. Your logo. Every phone. |
| 9 | 1:03–1:08 | **CTA** (card) | AICG lockup, "Run your projects, not your paperwork." + user@example.com | "AICG. Intelligent construction. See it with your own logo on it." | — |

~150 words of VO at a relaxed pace ≈ 65s, plus lead-in/out.

## Production plan

1. **Hook footage (Higgs, uses credits — needs your OK).** 2 × 5s clips, 16:9, prompted for a realistic US commercial jobsite (framing stage, hi-vis, hard hats) and a home-office desk scene; graded navy/desaturated in ffmpeg so it sits with the brand. Generate 2 candidates per shot, pick the best. Fallback if quality disappoints: stock-style still images with a slow Ken Burns.
2. **UI scenes (Playwright, free).** Reuse `stage_guide_shoot.py` (Meridian staging) and `promo-record.mjs`, but: record at `deviceScaleFactor: 2`, add per-scene "focus regions" (x, y, w, h + timing) that the assembly uses to drive the push-ins, and add the missing beats (assign-with-chips, overdue badge, SOP source click, schedule upload). Scene order unchanged (mutating scenes last).
3. **Assembly (ffmpeg, free).** New `assemble-v2.sh`: navy backdrop → browser-frame PNG → clip composited at 2× with an animated aspect-true crop for the push-ins → caption PNGs in the margin → crossfades → music + VO mix with sidechain ducking. Captions and cards regenerated from an updated `cards.html`.
4. **VO.** ElevenLabs Brian as before, `<break>` pacing as in the 09-09 round, only after you approve the text above.
5. **Music.** I can't fetch tracks from stock libraries from here — either drop a licensed track into `marketing/promo/v2/music/` (Epidemic/Artlist/YouTube Audio Library, 70s+, no vocals, ~90–100 bpm) or I generate a bed with Higgs audio (credits).

## Decisions I need from you

1. Script text above — approve or edit.
2. OK to spend Higgs credits on the 2 hook clips (≈4 generations)?
3. Music: you supply a track, or I generate one?
4. Keep "Meridian Builders" as the fictional brand, or dress it as something else?
