"""LiveLica blog-to-YouTube video renderer.

Usage: python make_video.py scenes.json out.mp4 [--voice bm_george] [--speed 1.0] [--theme NAME | --date YYYY-MM-DD]

The look rotates daily through the themes in video_themes.py, picked from the publish date (the work
folder's YYYY-MM-DD prefix by default), so each day's video looks different.

scenes.json:
{
  "title": "Video title",
  "url": "https://www.livelica.com/blogs/...",
  "scenes": [
    {"type": "title",   "heading": "...", "sub": "...", "narration": "..."},
    {"type": "points",  "heading": "...", "bullets": ["...", "..."], "narration": "..."},
    {"type": "diagram", "heading": "...", "svg": "<svg ...>...</svg>", "narration": "..."},
    {"type": "end",     "heading": "...", "sub": "...", "narration": "..."}
  ]
}
Each scene is shown for exactly as long as its narration lasts, plus a short pause.
"""
import argparse
import datetime as dt
import json
import math
import random
import os
import re
import subprocess
import tempfile
from pathlib import Path

import numpy as np
import soundfile as sf
from PIL import Image, ImageDraw, ImageFont

import video_themes as vt

HERE = Path(__file__).resolve().parent
MODEL_DIR = Path(os.environ.get("KOKORO_DIR", HERE / "models"))
W, H = 1920, 1080
BG = (15, 23, 42)          # #0f172a
PANEL = (17, 28, 51)
ICE = (56, 189, 248)       # #38bdf8
WHITE = (241, 245, 249)
MUTED = (148, 163, 184)
GREEN = (34, 197, 94)
PAUSE = 0.7                # seconds of silence after each scene
SR = 24000


def font(size, bold=False):
    candidates = [
        "/usr/share/fonts/opentype/inter/Inter-Bold.otf" if bold else "/usr/share/fonts/opentype/inter/Inter-Regular.otf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf" if bold else "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    ]
    for c in candidates:
        if os.path.exists(c):
            return ImageFont.truetype(c, size)
    return ImageFont.load_default()


def wrap(draw, text, fnt, max_w):
    words, lines, cur = text.split(), [], ""
    for w in words:
        trial = (cur + " " + w).strip()
        if draw.textlength(trial, font=fnt) <= max_w:
            cur = trial
        else:
            if cur:
                lines.append(cur)
            cur = w
    if cur:
        lines.append(cur)
    return lines


# ------------------------------------------------------------------ theme drawing
T = vt.get(vt.ROTATION[0])     # set in main() from the publish date
_BG = {}


def background(w=W, h=H):
    key = (T["name"], w, h)
    if key not in _BG:
        _BG[key] = T["bg"](w, h, random.Random(f"{T['name']}-{w}"))
    return _BG[key].copy()


def hfont(size):
    return vt.F(T["head"], int(size * T["hscale"]))


def bfont(size):
    name, weight = T["body"]
    return vt.F(name, int(size * T["bscale"]), weight)


def htext(t):
    return t.upper() if T["upper"] else t


def fx_text(img, xy, text, fnt, fill, anchor="la"):
    """Headline text with the theme's effect."""
    fx = T["fx"]
    d = ImageDraw.Draw(img)
    x, y = xy
    if fx == "glow":
        vt.overlay(img, lambda dd, l: dd.text(xy, text, font=fnt, fill=vt.rgba(T["glow"]), anchor=anchor), blur=16)
        vt.overlay(img, lambda dd, l: dd.text(xy, text, font=fnt, fill=vt.rgba(T["glow"]), anchor=anchor), blur=6)
    elif fx == "drop":
        o = T.get("drop_off", 6)
        d.text((x + o, y + o), text, font=fnt, fill=vt.rgba(T["drop"]), anchor=anchor)
    elif fx == "shadow":
        vt.overlay(img, lambda dd, l: dd.text((x + 6, y + 8), text, font=fnt, fill=(0, 0, 0, 200), anchor=anchor), blur=8)
    elif fx == "rgb":
        d.text((x - 6, y), text, font=fnt, fill=(255, 0, 90, 255), anchor=anchor)
        d.text((x + 6, y + 2), text, font=fnt, fill=(0, 240, 255, 255), anchor=anchor)
    elif fx == "highlight":
        l_, t_, r_, b_ = d.textbbox(xy, text, font=fnt, anchor=anchor)
        hh = (b_ - t_)
        vt.overlay(img, lambda dd, l: dd.polygon([(l_ - 14, t_ + hh * 0.45), (r_ + 18, t_ + hh * 0.38),
                                                   (r_ + 10, b_ + 6), (l_ - 8, b_ + 12)], fill=T["highlight"]))
    d = ImageDraw.Draw(img)
    if fx == "outline":
        d.text(xy, text, font=fnt, fill=vt.rgba(fill), anchor=anchor,
               stroke_width=T["stroke_w"], stroke_fill=vt.rgba(T["stroke"]))
    else:
        d.text(xy, text, font=fnt, fill=vt.rgba(fill), anchor=anchor)


def panel(img, box, radius=36):
    if not T.get("panel"):
        return
    x0, y0, x1, y1 = box
    if T.get("panel_shadow"):
        vt.overlay(img, lambda d, l: d.rounded_rectangle([x0 + 14, y0 + 14, x1 + 14, y1 + 14], radius,
                                                          fill=vt.rgba(T["panel_shadow"])))
    vt.overlay(img, lambda d, l: d.rounded_rectangle(box, radius, fill=T["panel"],
                                                      outline=vt.rgba(T["panel_border"]) if T.get("panel_border") else None,
                                                      width=6 if T.get("panel_border") else 0))


def marker(d, x, y, size):
    """Bullet marker; (x, y) is the top left of a size x size box."""
    c = vt.rgba(T["accent"])
    st = T["bullet"]
    cx, cy, r = x + size / 2, y + size / 2, size / 2
    if st == "dot":
        d.ellipse([x, y, x + size, y + size], fill=c)
    elif st == "square":
        d.rectangle([x, y, x + size, y + size], fill=c)
    elif st == "pixel":
        q = size / 3
        for i, j in [(1, 0), (0, 1), (1, 1), (2, 1), (1, 2)]:
            d.rectangle([x + i * q, y + j * q, x + (i + 1) * q, y + (j + 1) * q], fill=c)
    elif st == "star":
        pts = []
        for k in range(10):
            a = -math.pi / 2 + k * math.pi / 5
            rr = r * 1.25 if k % 2 == 0 else r * 0.55
            pts.append((cx + rr * math.cos(a), cy + rr * math.sin(a)))
        d.polygon(pts, fill=c, outline=vt.rgba(T["fg"]), width=2)
    elif st == "chevron":
        for k in (0, 0.6):
            ox = x + k * size
            d.polygon([(ox, y), (ox + size * 0.45, y), (ox + size * 0.95, cy), (ox + size * 0.45, y + size),
                       (ox, y + size), (ox + size * 0.5, cy)], fill=c)
    elif st == "arrow":
        d.line([(x - 6, cy), (x + size, cy)], fill=c, width=6)
        d.line([(x + size * 0.45, y), (x + size + 2, cy), (x + size * 0.45, y + size)], fill=c, width=6, joint="curve")


def underline(d, x, y):
    c = vt.rgba(T["accent"])
    if T["bullet"] == "arrow":
        d.line([(x, y + 22), (x + 90, y + 14), (x + 190, y + 24)], fill=c, width=8, joint="curve")
    elif T["bullet"] == "chevron":
        for k in range(4):
            d.polygon([(x + k * 50, y + 12), (x + k * 50 + 30, y + 12), (x + k * 50 + 46, y + 24),
                       (x + k * 50 + 30, y + 36), (x + k * 50, y + 36), (x + k * 50 + 16, y + 24)], fill=c)
    else:
        d.rectangle([x, y + 16, x + 200, y + 28], fill=c)


def base(brand=True):
    img = background()
    d = ImageDraw.Draw(img)
    if brand:
        d.text((90, H - 80), "LIVELICA", font=vt.F("Kanit-BlackItalic.ttf", 34), fill=vt.rgba(T["brand"]))
        d.text((W - 90, H - 78), "livelica.com", font=bfont(28), fill=vt.rgba(T["muted"]), anchor="ra")
    return img, d


def fit_lines(d, text, size_fn, size, max_w, max_lines, min_size=40):
    while True:
        f = size_fn(size)
        lines = wrap(d, text, f, max_w)
        if len(lines) <= max_lines or size <= min_size:
            return f, lines, size
        size -= 6


def save(img, path):
    img.convert("RGB").save(path)


def render_title(s, path):
    img, d = base()
    head = htext(s["heading"])
    hf, lines, size = fit_lines(d, head, hfont, 96, 1560, 3)
    lh = int(hf.size * 1.18)
    sub = s.get("sub")
    sf_ = bfont(42)
    sub_lines = wrap(d, sub, sf_, 1500) if sub else []
    block = len(lines) * lh + (40 + len(sub_lines) * 58 if sub else 0)
    y = (H - block) // 2 - 30
    panel(img, (W // 2 - 860, y - 70, W // 2 + 860, y + block + 70))
    for k, line in enumerate(lines):
        fx_text(img, (W // 2, y + k * lh + lh // 2), line, hf, T["fg"], anchor="mm")
    d = ImageDraw.Draw(img)
    yy = y + len(lines) * lh + 40
    for line in sub_lines:
        d.text((W // 2, yy + 24), line, font=sf_, fill=vt.rgba(T["accent"]), anchor="mm")
        yy += 58
    save(img, path)


def render_points(s, path, visible=None):
    """Heading plus bullets; `visible` limits how many bullets are drawn (for one-by-one reveals)."""
    img, d = base()
    hf, head, _ = fit_lines(d, htext(s["heading"]), hfont, 68, 1600, 2)
    bf = bfont(48)
    hl = int(hf.size * 1.2)
    bl = int(bf.size * 1.3)
    bullets = s.get("bullets", [])
    blines = [wrap(d, b, bf, 1460) for b in bullets]
    block_h = len(head) * hl + 80 + sum(len(l) * bl + 36 for l in blines)
    y = max(110, (H - 110 - block_h) // 2)
    panel(img, (90, y - 60, W - 90, y + block_h + 40))
    for k, line in enumerate(head):
        fx_text(img, (150, y + k * hl), line, hf, T["fg"])
    d = ImageDraw.Draw(img)
    y += len(head) * hl
    underline(d, 150, y)
    y += 80
    n = len(bullets) if visible is None else visible
    ms = int(bf.size * 0.5)
    for idx, lines in enumerate(blines):
        if idx < n:
            marker(d, 158, y + (bl - ms) // 2 - 2, ms)
            for line in lines:
                d.text((158 + ms + 40, y), line, font=bf, fill=vt.rgba(T["text"]))
                y += bl
        else:
            y += bl * len(lines)
        y += 36
    save(img, path)


def points_states(s, tmp, i, dur):
    """Images and durations that reveal bullets one at a time across the narration."""
    n = len(s.get("bullets", []))
    if n == 0:
        p = Path(tmp) / f"s{i:02d}_0.png"
        render_points(s, p)
        return [(p, dur)]
    lead = min(3.0, dur * 0.12)               # heading alone for a moment
    step = (dur - lead) / n
    out = []
    for k in range(n + 1):
        p = Path(tmp) / f"s{i:02d}_{k}.png"
        render_points(s, p, visible=k)
        out.append((p, lead if k == 0 else step))
    return out


def render_diagram(s, path, tmp):
    import cairosvg
    svg = s["svg"]
    # Shopify lowercases attribute names; restore the ones cairo needs.
    svg = svg.replace("viewbox=", "viewBox=").replace("markerwidth=", "markerWidth=").replace(
        "markerheight=", "markerHeight=").replace("refx=", "refX=").replace("refy=", "refY=")
    svg = re.sub(r'style="[^"]*"', "", svg, count=1)
    if "xmlns=" not in svg:
        svg = svg.replace("<svg", '<svg xmlns="http://www.w3.org/2000/svg"', 1)
    png = Path(tmp) / (Path(path).stem + "_svg.png")
    cairosvg.svg2png(bytestring=svg.encode(), write_to=str(png), output_width=1640)
    img, d = base()
    top = 70
    if s.get("heading"):
        hf, lines, _ = fit_lines(d, htext(s["heading"]), hfont, 54, 1700, 1, 34)
        fx_text(img, (W // 2, 90), lines[0], hf, T["fg"], anchor="mm")
        top = 160
    dia = Image.open(png).convert("RGB")
    max_w, max_h = 1640, H - top - 150
    scale = min(max_w / dia.width, max_h / dia.height)
    dia = dia.resize((int(dia.width * scale), int(dia.height * scale)), Image.LANCZOS)
    x0, y0 = (W - dia.width) // 2, top + (max_h - dia.height) // 2
    b = 10
    vt.overlay(img, lambda dd, l: dd.rounded_rectangle([x0 - b + 18, y0 - b + 18, x0 + dia.width + b + 18,
                                                        y0 + dia.height + b + 18], 22, fill=vt.rgba(T["card_shadow"])))
    vt.overlay(img, lambda dd, l: dd.rounded_rectangle([x0 - b, y0 - b, x0 + dia.width + b, y0 + dia.height + b],
                                                        22, fill=vt.rgba(T["card"])))
    img.paste(dia, (x0, y0))
    save(img, path)


def render_end(s, path):
    img, d = base(brand=False)
    hf, lines, _ = fit_lines(d, htext(s["heading"]), hfont, 60, 1500, 3)
    lh = int(hf.size * 1.2)
    sf_ = bfont(38)
    sub = wrap(d, s["sub"], sf_, 1600) if s.get("sub") else []
    block = 150 + len(lines) * lh + 30 + len(sub) * 52
    y = (H - block) // 2
    panel(img, (W // 2 - 860, y - 60, W // 2 + 860, y + block + 50))
    d = ImageDraw.Draw(img)
    d.text((W // 2, y + 60), "LIVELICA", font=vt.F("Kanit-BlackItalic.ttf", 120), fill=vt.rgba(T["brand"]), anchor="mm")
    y += 150
    for k, line in enumerate(lines):
        fx_text(img, (W // 2, y + k * lh + lh // 2), line, hf, T["fg"], anchor="mm")
    d = ImageDraw.Draw(img)
    y += len(lines) * lh + 30
    for line in sub:
        d.text((W // 2, y + 20), line, font=sf_, fill=vt.rgba(T["muted"] if not T.get("panel") else T["accent"]), anchor="mm")
        y += 52
    save(img, path)


def render_thumbnail(spec, path):
    """1280x720 YouTube thumbnail in the day's theme: short punchy text, last line in the accent colour."""
    tw, th = 1280, 720
    img = background(tw, th)
    d = ImageDraw.Draw(img)
    text = htext(spec.get("thumbnail_text") or spec["title"])
    size = 112
    while size > 56:
        f = hfont(size)
        lines = wrap(d, text, f, 1080)
        if len(lines) <= 3:
            break
        size -= 8
    lh = int(f.size * 1.12)
    y = (th - len(lines) * lh) // 2 - 40
    if T.get("panel"):
        vt.overlay(img, lambda dd, l: dd.rounded_rectangle([40, y - 40, tw - 40, y + len(lines) * lh + 30], 30, fill=T["panel"]))
    for k, line in enumerate(lines):
        fx_text(img, (80, y + k * lh), line, f, T["accent"] if k == len(lines) - 1 else T["fg"])
    d = ImageDraw.Draw(img)
    d.text((80, th - 92), "LIVELICA", font=vt.F("Kanit-BlackItalic.ttf", 50), fill=vt.rgba(T["brand"]))
    d.text((tw - 70, th - 80), "speed skating guides", font=bfont(32), fill=vt.rgba(T["muted"]), anchor="ra")
    save(img, path)


def mmss(t):
    return f"{int(t // 60)}:{int(t % 60):02d}"


def tts(kokoro, text, voice, speed):
    """Synthesize sentence by sentence (keeps each chunk inside the model's limit)."""
    lang = "en-gb" if voice.startswith("b") else "en-us"
    sentences = [x.strip() for x in re.split(r"(?<=[.!?])\s+", text) if x.strip()]
    parts = []
    for sent in sentences:
        audio, sr = kokoro.create(sent, voice=voice, speed=speed, lang=lang)
        parts.append(audio)
        parts.append(np.zeros(int(0.18 * sr), dtype=audio.dtype))
    return np.concatenate(parts) if parts else np.zeros(SR, dtype=np.float32)


def srt_time(t):
    h, rem = divmod(t, 3600)
    m, s = divmod(rem, 60)
    return f"{int(h):02d}:{int(m):02d}:{int(s):02d},{int((s % 1) * 1000):03d}"


def pick_theme(a, spec):
    """--theme, then the spec's "theme", else the publish date: --date, the spec's "date", the work
    folder's YYYY-MM-DD prefix, or today in Asia/Kolkata."""
    name = a.theme or spec.get("theme")
    if name:
        return name
    when = a.date or spec.get("date")
    if not when:
        m = re.match(r"(\d{4}-\d{2}-\d{2})", Path(a.spec).resolve().parent.name)
        when = m.group(1) if m else None
    day = dt.date.fromisoformat(when) if when else (dt.datetime.utcnow() + dt.timedelta(hours=5, minutes=30)).date()
    return vt.theme_for(day)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("spec")
    ap.add_argument("out")
    ap.add_argument("--voice", default="am_michael")
    ap.add_argument("--speed", type=float, default=1.0)
    ap.add_argument("--theme", help="force a theme (python video_themes.py lists them)")
    ap.add_argument("--date", help="publish date YYYY-MM-DD that picks the theme")
    a = ap.parse_args()

    from kokoro_onnx import Kokoro
    kokoro = Kokoro(str(MODEL_DIR / "kokoro-v1.0.onnx"), str(MODEL_DIR / "voices-v1.0.bin"))
    spec = json.loads(Path(a.spec).read_text(encoding="utf-8"))
    global T
    T = vt.get(pick_theme(a, spec))
    print(f"theme: {T['name']}", flush=True)
    # Diagrams can be pulled straight from the article HTML: {"type":"diagram","svg_index":0}
    if spec.get("article_html"):
        html = (Path(a.spec).parent / spec["article_html"]).read_text(encoding="utf-8")
        svgs = re.findall(r"<svg.*?</svg>", html, flags=re.S | re.I)
        for s in spec["scenes"]:
            if s["type"] == "diagram" and "svg_index" in s:
                s["svg"] = svgs[s["svg_index"]]

    with tempfile.TemporaryDirectory() as tmp:
        segs, srt, chapters, clock = [], [], [], 0.0
        for i, s in enumerate(spec["scenes"]):
            audio = tts(kokoro, s["narration"], a.voice, a.speed)
            audio = np.concatenate([audio, np.zeros(int(PAUSE * SR), dtype=audio.dtype)])
            wav = Path(tmp) / f"s{i:02d}.wav"
            sf.write(wav, audio, SR)
            dur = len(audio) / SR

            if s["type"] == "points":
                states = points_states(s, tmp, i, dur)
            else:
                img = Path(tmp) / f"s{i:02d}.png"
                {"title": render_title, "end": render_end}.get(
                    s["type"], lambda s, p: render_diagram(s, p, tmp))(s, img)
                states = [(img, dur)]
            ilist = Path(tmp) / f"s{i:02d}_imgs.txt"
            ilist.write_text("".join(f"file '{p}'\nduration {d:.3f}\n" for p, d in states)
                             + f"file '{states[-1][0]}'\n")
            seg = Path(tmp) / f"s{i:02d}.mp4"
            subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "concat", "-safe", "0", "-i", str(ilist),
                            "-i", str(wav), "-vf", "fps=30,format=yuv420p", "-c:v", "libx264", "-tune", "stillimage",
                            "-preset", "medium", "-crf", "28", "-c:a", "aac", "-b:a", "128k",
                            "-ar", "48000", "-t", f"{dur:.3f}", str(seg)], check=True)
            segs.append(seg)
            # Captions: one cue per sentence, timed in proportion to its length
            sents = [x.strip() for x in re.split(r"(?<=[.!?])\s+", s["narration"]) if x.strip()]
            total_chars = sum(len(x) for x in sents) or 1
            t = clock
            for sent in sents:
                span = (dur - PAUSE) * len(sent) / total_chars
                srt.append(f"{len(srt) + 1}\n{srt_time(t)} --> {srt_time(t + span)}\n{sent}\n")
                t += span
            chapters.append(f"{mmss(clock)} {s.get('chapter') or s['heading']}")
            clock += dur
            print(f"scene {i + 1}/{len(spec['scenes'])}: {s['type']} {dur:.1f}s", flush=True)

        # Optional real human intro (e.g. 5 to 10 seconds of the owner on camera), prepended to every video.
        intro = HERE / "assets" / "intro.mp4"
        if intro.exists():
            norm = Path(tmp) / "intro.mp4"
            subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", str(intro), "-vf",
                            f"scale={W}:{H}:force_original_aspect_ratio=decrease,pad={W}:{H}:(ow-iw)/2:(oh-ih)/2,fps=30,format=yuv420p",
                            "-c:v", "libx264", "-preset", "medium", "-crf", "23", "-c:a", "aac", "-b:a", "128k",
                            "-ar", "48000", "-ac", "1", str(norm)], check=True)
            idur = float(subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of",
                                         "default=nw=1:nk=1", str(norm)], capture_output=True, text=True).stdout)
            segs.insert(0, norm)
            chapters = ["0:00 Intro"] + [f"{mmss(float(c.split()[0].split(':')[0]) * 60 + float(c.split()[0].split(':')[1]) + idur)} {c.split(' ', 1)[1]}" for c in chapters]
            new_srt = []
            for cue in srt:
                parts = cue.split("\n")
                a_, b_ = parts[1].split(" --> ")
                def to_s(x):
                    h, m_, rest = x.split(":"); s_, ms = rest.split(",")
                    return int(h) * 3600 + int(m_) * 60 + int(s_) + int(ms) / 1000
                parts[1] = f"{srt_time(to_s(a_) + idur)} --> {srt_time(to_s(b_) + idur)}"
                new_srt.append("\n".join(parts))
            srt = new_srt
            clock += idur

        lst = Path(tmp) / "list.txt"
        lst.write_text("".join(f"file '{p}'\n" for p in segs))
        subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "concat", "-safe", "0", "-i", str(lst),
                        "-c", "copy", "-movflags", "+faststart", a.out], check=True)
        out = Path(a.out)
        out.with_suffix(".srt").write_text("\n".join(srt), encoding="utf-8")
        if not chapters[0].startswith("0:00 Intro"):
            chapters[0] = "0:00 " + chapters[0].split(" ", 1)[1]
        out.with_name(out.stem + "_chapters.txt").write_text("\n".join(chapters) + "\n", encoding="utf-8")
        render_thumbnail(spec, out.with_name(out.stem + "_thumbnail.png"))
    mb = os.path.getsize(a.out) / 1e6
    print(f"done: {a.out} {clock / 60:.1f} min {mb:.1f} MB")


if __name__ == "__main__":
    main()
