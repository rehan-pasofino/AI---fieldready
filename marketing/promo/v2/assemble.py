#!/usr/bin/env python3
"""Promo v2 assembly — clips + focus keyframes → framed, camera-driven cut.

Layout (all paths relative to marketing/promo/v2/):
  clips/<scene>.webm + <scene>.json   from frontend/scripts/promo-record-v2.mjs
  assets/*.png                        from assets/src/render.mjs (backdrop, frame,
                                      phone, card-*, cap-*) + wcr-v2.pdf
  hook/*.mp4  (optional)              AI/stock b-roll, alphabetical order, ~2.5s each used
  vo/<segment>.mp3 (optional)         per-segment narration; segment holds until it ends
  music/*.mp3 (optional)              first file = bed, ducked under the VO
Output: out/promo-v2.mp4 (+ out/tmp/*.mp4 segments)

Run:  python3 assemble.py            (all)      python3 assemble.py meeting   (one segment, for review)
Requires ffmpeg (xfade, zoompan, sidechaincompress) + pdftoppm (for the PDF beat).
"""
import json, math, os, shutil, subprocess, sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
CLIPS, ASSETS, OUT, TMP = HERE / "clips", HERE / "assets", HERE / "out", HERE / "out" / "tmp"
HOOK, VO, MUSIC = HERE / "hook", HERE / "vo", HERE / "music"
TMP.mkdir(parents=True, exist_ok=True)

FPS = 30
W, H = 1920, 1080            # master
CW, CH = 3840, 2160          # 2× compositing canvas
HOLE = (480, 228, 2880, 1620)  # browser content hole on the canvas (x, y, w, h)
PHONE = (1530, 236, 780, 1688)
MIN_CROP_W = 2100            # deepest push-in (canvas px) ≈ 1.8× — rows read as a band, not a strip
SPEED = 1.25                 # demo clips play this much faster (interactions stay natural)
MOBILE_MAX = 5.5
EASE_D = 1.3                 # seconds per camera move (slow, eased)
XFADE = 0.8                  # dissolve length between segments
CAPTIONS_ON = False           # caption pills (user: not needed)
ENC = ["-c:v", "libx264", "-preset", "medium", "-crf", "18", "-pix_fmt", "yuv420p", "-r", str(FPS)]

CAPTIONS = {"meeting": "cap-meeting", "tasks": "cap-tasks", "sop": "cap-sop", "wcr": "cap-wcr",
            "pdf": "cap-pdf", "whitelabel": "cap-whitelabel", "mobile": "cap-whitelabel"}

# ---------------------------------------------------------------- helpers
def run(args):
    r = subprocess.run(["ffmpeg", "-y", "-loglevel", "error", *args], text=True, capture_output=True)
    if r.returncode:
        raise SystemExit("ffmpeg failed:\n" + " ".join(args) + "\n" + r.stderr)

def dur(path):
    r = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(path)],
                       text=True, capture_output=True)
    return float(r.stdout.strip() or 0)

def vo_len(seg):
    p = VO / f"{seg}.mp3"
    return dur(p) if p.exists() else 0.0

def ease(u):  # smoothstep as an ffmpeg expression over variable u (0..1)
    return f"(({u})*({u})*(3-2*({u})))"

def cam_expr(keys, T="(in/%d)" % FPS):
    """keys: [(t, (x, y, w, h) canvas crop)] → (w_expr, x_expr, y_expr) piecewise-eased."""
    def build(idx):
        expr = str(keys[-1][1][idx])
        for i in range(len(keys) - 1, 0, -1):
            t, box = keys[i]
            v0, v1 = keys[i - 1][1][idx], box[idx]
            u = f"(({T})-{t:.3f})/{EASE_D}"
            expr = f"if(lt({T},{t:.3f}),{v0:.1f},if(lt({T},{t + EASE_D:.3f}),{v0:.1f}+({v1 - v0:.1f})*{ease(u)},{expr}))"
        return expr
    return build(2), build(0), build(1)

def to_canvas(box, hole=HOLE, dpr=2):
    """CSS-px focus box (or None) → 16:9 canvas crop, clamped."""
    if box is None:
        return (0, 0, CW, CH)
    hx, hy, _, _ = hole
    x, y, w, h = hx + box["x"] * dpr, hy + box["y"] * dpr, box["w"] * dpr, box["h"] * dpr
    cx, cy = x + w / 2, y + h / 2
    if w / h < 16 / 9: w = h * 16 / 9
    else: h = w * 9 / 16
    w = max(w, MIN_CROP_W); h = w * 9 / 16
    if w > CW: w, h = CW, CH
    x = min(max(cx - w / 2, 0), CW - w); y = min(max(cy - h / 2, 0), CH - h)
    return (round(x), round(y), round(w), round(h))

def caption_inputs(name, total):
    """Extra ffmpeg inputs + filter to overlay a caption pill with fades."""
    key = CAPTIONS.get(name) if CAPTIONS_ON else None
    if not key or not (ASSETS / f"{key}.png").exists():
        return [], ""
    fin, fout = 0.5, max(total - 0.9, 0.6)
    flt = (f"[cap]format=rgba,fade=in:st={fin}:d=0.4:alpha=1,fade=out:st={fout}:d=0.4:alpha=1[capf];"
           f"[v][capf]overlay=(W-w)/2:H-h-28[v]")
    return ["-framerate", str(FPS), "-loop", "1", "-i", str(ASSETS / f"{key}.png")], flt

# ---------------------------------------------------------------- segment builders
def seg_desktop(name):
    meta = json.loads((CLIPS / f"{name}.json").read_text())
    clip = CLIPS / f"{name}.webm"
    dpr = meta.get("dpr", 2)
    # skip the page-load dead time before the first keyframe
    focus = meta["focus"]
    skip = max(0.0, (focus[0]["t"] if focus else 0) - 0.4)
    clen = (dur(clip) - skip) / SPEED
    total = max(clen, vo_len(name) + 0.6 + XFADE)
    keys = [((k["t"] - skip) / SPEED, to_canvas(k["box"], dpr=dpr)) for k in focus] or [(0, to_canvas(None))]
    if keys[0][0] > 0: keys.insert(0, (0.0, keys[0][1]))
    we, xe, ye = cam_expr(keys)
    cap_in, cap_flt = caption_inputs(name, total)
    idx_cap = 3 if cap_in else None
    flt = (
        f"[1:v]trim=start={skip:.2f},setpts=(PTS-STARTPTS)/{SPEED},fps={FPS},scale={HOLE[2]}:{HOLE[3]},setsar=1,tpad=stop_mode=clone:stop_duration={max(total - clen, 0):.2f}[clip];"
        f"[0:v][clip]overlay={HOLE[0]}:{HOLE[1]}:shortest=1[a];"
        f"[a][2:v]overlay=0:0:shortest=1[b];"
        f"[b]zoompan=z='{CW}/({we})':x='{xe}':y='{ye}':d=1:s={W}x{H}:fps={FPS},setsar=1[v]"
        + (f";[{idx_cap}:v]copy[cap];" + cap_flt if cap_in else "")
    )
    run(["-framerate", str(FPS), "-loop", "1", "-i", str(ASSETS / "backdrop.png"), "-i", str(clip), "-framerate", str(FPS), "-loop", "1", "-i", str(ASSETS / "frame.png"),
         *cap_in, "-filter_complex", flt, "-map", "[v]", "-t", f"{total:.2f}", *ENC, str(TMP / f"{name}.mp4")])
    return total

def seg_mobile(name="mobile"):
    clip = CLIPS / f"{name}.webm"
    clen = min(dur(clip), MOBILE_MAX)
    total = max(clen, vo_len(name) + 0.6 + XFADE)
    cap_in, cap_flt = caption_inputs(name, total)
    flt = (
        f"[1:v]fps={FPS},scale={PHONE[2]}:{PHONE[3]},setsar=1,tpad=stop_mode=clone:stop_duration={max(total - clen, 0):.2f}[clip];"
        f"[0:v][clip]overlay={PHONE[0]}:{PHONE[1]}:shortest=1[a];[a][2:v]overlay=0:0:shortest=1[b];"
        f"[b]zoompan=z='if(lt(in/{FPS},0.2),1.0,min(1.0+0.06*(in/{FPS}-0.2)/3,1.06))':x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':d=1:s={W}x{H}:fps={FPS},setsar=1[v]"
        + (";[3:v]copy[cap];" + cap_flt if cap_in else "")
    )
    run(["-framerate", str(FPS), "-loop", "1", "-i", str(ASSETS / "backdrop.png"), "-i", str(clip), "-framerate", str(FPS), "-loop", "1", "-i", str(ASSETS / "phone.png"),
         *cap_in, "-filter_complex", flt, "-map", "[v]", "-t", f"{total:.2f}", *ENC, str(TMP / f"{name}.mp4")])
    return total

FIELD = HERE / "field"   # AI clip(s) of a super on his phone; first file used

def seg_field(name="field"):
    """The SOP section: jobsite footage full-frame (cutting between field/*.mp4 in order),
    phone frame at right with the sopmobile recording (question → answer → sources)."""
    files = sorted(FIELD.glob("*.mp4")) + sorted(FIELD.glob("*.mov"))
    clip = CLIPS / "sopmobile.webm"
    if not files or not clip.exists():
        return None
    skip = 2.0                                   # page-load dead time at the head of the recording
    clen = dur(clip) - skip
    total = max(clen + 0.6, vo_len(name) + 0.6 + XFADE)
    n = min(len(files), 3)
    per = (total + XFADE * (n - 1)) / n           # each shot's length incl. dissolve overlap
    # --- background: shots joined with dissolves, each graded + slow push, held if shorter than `per`
    ins, flt, offset = [], [], 0.0
    for i, f in enumerate(files[:n]):
        ins += ["-i", str(f)]
        flt.append(f"[{i}:v]fps={FPS},scale={W}:{H}:force_original_aspect_ratio=increase,crop={W}:{H},"
                   f"tpad=stop_mode=clone:stop_duration=6,trim=duration={per:.2f},setpts=PTS-STARTPTS,"
                   f"eq=saturation=0.6:contrast=1.05:brightness=-0.03,colorbalance=bs=0.12:bm=0.04:bh=-0.05:rs=-0.04,vignette=PI/4.5,"
                   f"zoompan=z='1+0.05*in/({per*FPS:.0f})':x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':d=1:s={W}x{H}:fps={FPS},setsar=1[s{i}]")
    prev = "[s0]"
    for i in range(1, n):
        offset += per - XFADE
        out = f"[x{i}]" if i < n - 1 else "[bg]"
        flt.append(f"{prev}[s{i}]xfade=transition=fade:duration={XFADE}:offset={offset:.3f}{out}")
        prev = out
    if n == 1: flt.append("[s0]null[bg]")
    run([*ins, "-filter_complex", ";".join(flt), "-map", "[bg]", "-t", f"{total:.2f}", *ENC, str(TMP / "field-bg.mp4")])
    # --- phone at right third, ~78% of frame height
    ph_h = 1688; ph_w = 780; scale = (H * 0.78) / ph_h
    sw, sh = round(ph_w * scale), round(ph_h * scale)
    sx, sy = round(W * 0.70 - sw / 2), round((H - sh) / 2 + 20)
    px, py, pw, phh = PHONE; bez = 70
    flt = (
        f"[1:v]trim=start={skip:.2f},setpts=PTS-STARTPTS,fps={FPS},scale={sw}:{sh},setsar=1,tpad=stop_mode=clone:stop_duration=10[scr];"
        f"[2:v]crop={pw + 2*bez}:{phh + 2*bez}:{px - bez}:{py - bez},scale={round((pw + 2*bez) * scale)}:{round((phh + 2*bez) * scale)}[frm];"
        f"[0:v][scr]overlay={sx}:{sy}:shortest=1[a];[a][frm]overlay={sx - round(bez*scale)}:{sy - round(bez*scale)}:shortest=1[v]"
    )
    run(["-i", str(TMP / "field-bg.mp4"), "-i", str(clip), "-framerate", str(FPS), "-loop", "1", "-i", str(ASSETS / "phone.png"),
         "-filter_complex", flt, "-map", "[v]", "-t", f"{total:.2f}", *ENC, str(TMP / f"{name}.mp4")])
    return total

def seg_card(name, base):
    total = max(base, vo_len(name) + 0.6 + XFADE, 2 * XFADE + 1.0)
    run(["-framerate", str(FPS), "-loop", "1", "-t", f"{total:.2f}", "-i", str(ASSETS / f"card-{name}.png"),
         "-vf", f"scale={W}:{H},setsar=1,zoompan=z='1+0.04*in/({total*FPS})':x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':d=1:s={W}x{H}:fps={FPS}",
         *ENC, str(TMP / f"{name}.mp4")])
    return total

def seg_pdf(name="pdf"):
    page = ASSETS / "wcr-v2-page1.png"
    pdf = ASSETS / "wcr-v2.pdf"
    if pdf.exists() and shutil.which("pdftoppm"):
        subprocess.run(["pdftoppm", "-png", "-r", "170", "-f", "1", "-l", "1", "-singlefile", str(pdf), str(ASSETS / "wcr-v2-page1")], check=True)
    if not page.exists():
        raise SystemExit("pdf beat: assets/wcr-v2-page1.png missing (record the wcr scene first)")
    total = max(4.5, vo_len(name) + 0.6 + XFADE)
    cap_in, cap_flt = caption_inputs(name, total)
    # page at 1500px wide, centred, rising through the frame at true aspect (animated crop, not zoompan)
    flt = (f"[1:v]fps={FPS},scale=1500:-2,setsar=1[pg];[0:v][pg]overlay=(W-w)/2:'H*0.18-(h-H*0.64)*t/{total:.2f}':shortest=1[v]"
           + (";[2:v]copy[cap];" + cap_flt if cap_in else ""))
    run(["-framerate", str(FPS), "-loop", "1", "-i", str(ASSETS / "backdrop.png"), "-framerate", str(FPS), "-loop", "1", "-i", str(page), *cap_in,
         "-filter_complex", f"[0:v]scale={W}:{H},setsar=1[bg];[bg]null[0v];" + flt.replace("[0:v]", "[0v]"),
         "-map", "[v]", "-t", f"{total:.2f}", *ENC, str(TMP / f"{name}.mp4")])
    return total

def seg_hook():
    files = sorted(HOOK.glob("*.mp4")) + sorted(HOOK.glob("*.mov")) + sorted(HOOK.glob("*.webm"))
    if not files:
        return None
    n = min(len(files), 3)
    # the clips together (minus dissolves) must cover the opening line + lead-in/out
    per = max(2.4, (vo_len("hook") + 0.35 + 0.6 + XFADE * n) / n)
    parts = []
    for i, f in enumerate(files[:3]):
        o = TMP / f"hook{i}.mp4"
        # navy grade: desaturate, cool shadows, slight vignette, slow push
        run(["-i", str(f), "-t", f"{per:.2f}", "-vf",
             f"fps={FPS},scale={W}:{H}:force_original_aspect_ratio=increase,crop={W}:{H},"
             f"eq=saturation=0.6:contrast=1.05:brightness=-0.03,colorbalance=bs=0.12:bm=0.04:bh=-0.05:rs=-0.04,vignette=PI/4.5,"
             f"zoompan=z='1+0.05*in/({per*FPS})':x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':d=1:s={W}x{H}:fps={FPS},setsar=1",
             "-an", *ENC, str(o)])
        parts.append(o)
    return parts

# ---------------------------------------------------------------- program
def build_all(only=None):
    """only: a segment name (build just it), 'mux' (reuse out/tmp/*.mp4, redo the joins + audio), or None."""
    order = []  # (segment name, tmp file, duration, vo key)
    reuse = only == "mux"
    if only and not reuse:
        builders = {"meeting": seg_desktop, "tasks": seg_desktop, "sop": seg_desktop, "wcr": seg_desktop,
                    "whitelabel": seg_desktop, "mobile": lambda n: seg_mobile(n), "pdf": lambda n: seg_pdf(n),
                    "hook": lambda n: seg_hook(), "field": lambda n: seg_field(), "intro": lambda n: seg_card(n, 5.0),
                    "kept": lambda n: seg_card(n, 2.6), "cta": lambda n: seg_card(n, 5.0)}
        d = builders[only](only); print(f"{only}: {d} → out/tmp/"); return
    hooks = sorted(TMP.glob("hook[0-9].mp4")) if reuse else (seg_hook() or [])
    if hooks:
        for i, p in enumerate(hooks): order.append((f"hook{i}", p, dur(p), "hook" if i == 0 else None))
    else:
        if not reuse: seg_card("intro", 5.0)
        order.append(("intro", TMP / "intro.mp4", dur(TMP / "intro.mp4"), "intro"))
    def add(name, build):
        if not reuse: build()
        order.append((name, TMP / f"{name}.mp4", dur(TMP / f"{name}.mp4"), name))  # actual encoded length
    add("kept", lambda: seg_card("kept", 2.6))
    for s in ["meeting", "tasks"]: add(s, lambda s=s: seg_desktop(s))   # desktop SOP scene retired → field beat
    if (reuse and (TMP / "field.mp4").exists()) or (not reuse and seg_field() is not None):
        order.append(("field", TMP / "field.mp4", dur(TMP / "field.mp4"), "field"))
    add("wcr", lambda: seg_desktop("wcr"))
    add("pdf", seg_pdf)
    add("whitelabel", lambda: seg_desktop("whitelabel"))
    add("mobile", seg_mobile)
    add("cta", lambda: seg_card("cta", 5.0))
    for n, _, d, _ in order: print(f"  {n:<11}{d:6.2f}s")

    # ---- video: xfade chain
    ins = []; flt = []; offset = 0.0
    for i, (_, p, d, _) in enumerate(order):
        ins += ["-i", str(p)]
    prev = "[0:v]"
    for i in range(1, len(order)):
        offset += order[i - 1][2] - XFADE
        out = f"[x{i}]" if i < len(order) - 1 else "[v]"
        flt.append(f"{prev}[{i}:v]xfade=transition=fade:duration={XFADE}:offset={offset:.3f}{out}")
        prev = out
    total = offset + order[-1][2]
    # subtle AICG watermark, bottom-right, hidden during the CTA card (it carries the full lockup)
    wm = ASSETS / "watermark.png"
    if wm.exists():
        cta_start = sum(d - XFADE for _, _, d, _ in order[:-1])
        ins += ["-framerate", str(FPS), "-loop", "1", "-i", str(wm)]
        flt[-1] = flt[-1].replace("[v]", "[v0]")
        flt.append(f"[{len(order)}:v]format=rgba,colorchannelmixer=aa=0.55[wm];"
                   f"[v0][wm]overlay=40:H-h-32:enable='lt(t,{cta_start - XFADE:.2f})':shortest=1[v]")
    run([*ins, "-filter_complex", ";".join(flt), "-map", "[v]", "-t", f"{total:.2f}", *ENC, str(OUT / "promo-v2-silent.mp4")])
    print(f"video: {total:.1f}s → out/promo-v2-silent.mp4")

    # ---- audio: per-segment VO placed at segment starts (+0.35s), music ducked under it
    starts, t = {}, 0.0
    for i, (n, _, d, key) in enumerate(order):
        if key: starts[key] = t
        t += d - (XFADE if i < len(order) - 1 else 0)
    vo_parts = []
    prev_end = -1.0
    for k in starts:  # insertion order = playback order
        p = VO / f"{k}.mp3"
        if not p.exists(): continue
        st = max(starts[k], prev_end - 0.35 + 0.3)  # never overlap the previous line (≥0.3s gap)
        vo_parts.append((st, p)); prev_end = st + 0.35 + dur(p)
        print(f"  vo {k:<11} {st + 0.35:6.2f}s → {prev_end:6.2f}s  (segment starts {starts[k]:.2f})")
    music = sorted(MUSIC.glob("*.mp3")) + sorted(MUSIC.glob("*.wav")) + sorted(MUSIC.glob("*.m4a"))
    if not vo_parts and not music:
        shutil.copy(OUT / "promo-v2-silent.mp4", OUT / "promo-v2.mp4"); print("no vo/ or music/ — wrote out/promo-v2.mp4 (silent)"); return
    ins = ["-i", str(OUT / "promo-v2-silent.mp4")]; flt = []; mixes = []
    for i, (st, p) in enumerate(vo_parts):
        ins += ["-i", str(p)]
        flt.append(f"[{i + 1}:a]adelay={int((st + 0.35) * 1000)}|{int((st + 0.35) * 1000)},volume=1.0[vo{i}]")
        mixes.append(f"[vo{i}]")
    if mixes:
        flt.append("".join(mixes) + f"amix=inputs={len(mixes)}:normalize=0" + (",asplit[vo][vo2]" if music else "[vo]"))
    if music:
        mi = len(vo_parts) + 1
        ins += ["-stream_loop", "-1", "-i", str(music[0])]
        flt.append(f"[{mi}:a]atrim=0:{total:.2f},afade=in:st=0:d=1.2,afade=out:st={total - 2.5:.2f}:d=2.5,volume=0.28[mus]")
        if mixes:
            flt.append("[mus][vo2]sidechaincompress=threshold=0.03:ratio=6:attack=40:release=600[musd];[musd][vo]amix=inputs=2:normalize=0[a]")
        else:
            flt.append("[mus]anull[a]")
    else:
        flt.append("[vo]anull[a]")
    run([*ins, "-filter_complex", ";".join(flt), "-map", "0:v", "-map", "[a]", "-c:v", "copy", "-c:a", "aac", "-b:a", "192k",
         "-shortest", str(OUT / "promo-v2.mp4")])
    print("wrote out/promo-v2.mp4")

if __name__ == "__main__":
    OUT.mkdir(exist_ok=True)
    build_all(sys.argv[1] if len(sys.argv) > 1 else None)
