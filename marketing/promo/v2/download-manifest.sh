#!/usr/bin/env bash
# Higgs generations for promo v2 (2026-09-15). Run from marketing/promo/v2/.
# Requires network access to d8j0ntlcm91z4.cloudfront.net.
set -euo pipefail
cd "$(dirname "$0")"
mkdir -p hook vo
B="https://d8j0ntlcm91z4.cloudfront.net/user_3DXWfKqpJrL4e0bhDkYDpbf8Q84"
get() { [ -s "$1" ] || curl -fsSL -o "$1" "$2"; echo "  $1"; }
# Hook (Kling 3.0 Pro, 5s, 16:9): clip 1 jobsite superintendent, clip 4 PM at desk
get hook/01-jobsite.mp4 "$B/hf_20260915_160540_e16b5023-62aa-44d4-81ea-136e4f326889.mp4"
get hook/02-desk.mp4    "$B/hf_20260915_160539_6a1a8419-f7ec-4f53-aaf1-3c4df742b1c9.mp4"
# Voiceover (ElevenLabs via Higgs, voice "Harrison"), one file per segment
get vo/hook.mp3       "$B/hf_20260915_161629_f6a119a3-e3ae-4349-8c89-060bef7473a6.mp3"
get vo/kept.mp3       "$B/hf_20260915_161628_79838d72-d03a-40e8-beb5-0410f1013df6.mp3"
get vo/meeting.mp3    "$B/hf_20260915_160642_5d2fdfea-e04d-4286-8d4f-f8ae502ffe6d.mp3"
get vo/tasks.mp3      "$B/hf_20260915_161548_4c848f00-41bd-4d70-a4f8-825f2ef89bf9.mp3"
get vo/sop.mp3        "$B/hf_20260915_161548_7b6e3bff-360f-4904-b4bc-d6e2fceb9246.mp3"
get vo/wcr.mp3        "$B/hf_20260915_161548_2529f442-bd0e-4754-9655-59ca704560b5.mp3"
get vo/pdf.mp3        "$B/hf_20260915_161629_9fa4af7a-17df-4410-812f-f715c247ddd6.mp3"
get vo/whitelabel.mp3 "$B/hf_20260915_161548_ac8f2aa1-a6b8-4d22-b0e0-9499c4cc579a.mp3"
get vo/mobile.mp3     "$B/hf_20260915_161548_af8e349d-1737-4b26-8e43-0b23f56895d7.mp3"
get vo/cta.mp3        "$B/hf_20260915_161628_800fc210-d5c2-4934-b8ed-08298e45e92c.mp3"
echo "done"
