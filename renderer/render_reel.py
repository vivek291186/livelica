"""LiveLica daily 10 second Instagram Reel: real product cutout, animated, on a rotating theme,
with a rotating animation style and an original synthesized beat (no copyrighted audio).

Usage:
  python render_reel.py reel.json out_dir/ [--date YYYY-MM-DD] [--theme NAME] [--anim NAME]
  python render_reel.py --list          # shows the next 14 days of theme + animation + beat

reel.json:
{
  "photo": "product.jpg",
  "lines": [{"text": "SPIN", "style": "accent"}, ...],   # same rules as hero.json
  "product": "Power Bearings Red",
  "tag": "BEARINGS",
  "cta": "SHOP AT LIVELICA.COM"                           # optional end line
}
Writes out_dir/reel.mp4 (1080x1920, 30 fps, 10 s, AAC audio), out_dir/cover.jpg (a frame for the
Reel cover) and out_dir/look.txt (theme, animation, bpm).

Themes come from render_themed.py (7). Animations (6) and the beat (seeded by date) rotate on
different cycles, so the full combination repeats only after 42 days and the beat is new every day.
"""
import argparse
import datetime as dt
import math
import random
import subprocess
import tempfile
from pathlib import Path

import numpy as np
import soundfile as sf
from PIL import Image, ImageChops, ImageDraw, ImageFilter

import render_themed as rt

W, H, FPS, DUR = 1080, 1920, 30, 10.0
N = int(FPS * DUR)
SR = 44100
ANIMS = ["slam", "slide", "bounce", "spin", "glitch", "wipe"]


# ---------------------------------------------------------------- easing
def clamp(x, a=0.0, b=1.0):
    return max(a, min(b, x))


def prog(t, t0, t1):
    return clamp((t - t0) / max(1e-6, t1 - t0))


def ease_out(x):
    return 1 - (1 - x) ** 3


def ease_in_out(x):
    return 3 * x * x - 2 * x * x * x


def back(x, s=1.9):
    x -= 1
    return x * x * ((s + 1) * x + s) + 1


def elastic(x):
    if x <= 0 or x >= 1:
        return clamp(x)
    return 2 ** (-10 * x) * math.sin((x * 10 - 0.75) * (2 * math.pi) / 3) + 1


def bounce(x):
    n, d = 7.5625, 2.75
    if x < 1 / d:
        return n * x * x
    if x < 2 / d:
        x -= 1.5 / d
        return n * x * x + .75
    if x < 2.5 / d:
        x -= 2.25 / d
        return n * x * x + .9375
    x -= 2.625 / d
    return n * x * x + .984375


# ---------------------------------------------------------------- look selection
def look_for(day):
    o = day.toordinal()
    theme = rt.ROTATION[(o + 3) % len(rt.ROTATION)]  # never the same look as that day's image post
    anim = ANIMS[(o * 5 + 2) % len(ANIMS)]
    rng = random.Random(o)
    bpm = rng.choice([96, 100, 104, 108, 112, 116, 120, 124])
    return theme, anim, bpm


# ---------------------------------------------------------------- music
def synth_beat(bpm, seed, dur=DUR):
    """Original funky loop: kick, clap, swung hats, a pentatonic bass line and chord stabs."""
    rng = random.Random(seed)
    n = int(SR * dur)
    out = np.zeros(n, dtype=np.float64)
    beat = 60.0 / bpm
    step = beat / 4
    swing = rng.choice([0.0, 0.08, 0.14])
    root = rng.choice([41, 43, 45, 46, 48])  # MIDI F2..C3
    scale = [0, 3, 5, 7, 10, 12]
    t = np.arange(int(SR * 0.6)) / SR

    def hz(m):
        return 440 * 2 ** ((m - 69) / 12)

    def add(sig, at):
        i = int(at * SR)
        if i >= n:
            return
        j = min(n, i + len(sig))
        out[i:j] += sig[:j - i]

    kick = np.sin(2 * np.pi * (45 + 110 * np.exp(-t * 28)) * t) * np.exp(-t * 7)
    kick = kick[: int(SR * .35)]
    noise = np.random.default_rng(seed).standard_normal(len(t))
    clap = noise * np.exp(-t * 22) * .5
    clap = np.convolve(clap, np.ones(6) / 6, mode="same")[: int(SR * .25)]
    hat = np.diff(noise, prepend=0) * np.exp(-t * 90) * .18
    hat = hat[: int(SR * .06)]
    kick_pat = rng.choice([[0, 8], [0, 7, 10], [0, 3, 8, 11], [0, 6, 8, 14]])
    bass_pat = [rng.choice([None, 0, 0, 2, 3, 4]) if s % 2 == 0 or rng.random() < .3 else None
                for s in range(16)]
    bass_pat[0] = 0
    chord_steps = rng.choice([[6, 14], [4, 12], [7, 15]])
    chord = [root + 24 + c for c in rng.choice([[0, 3, 7, 10], [0, 4, 7, 11], [0, 5, 7, 10]])]

    bars = int(dur / (beat * 4)) + 1
    for bar in range(bars):
        for s in range(16):
            tt = bar * beat * 4 + s * step + (swing * step if s % 2 else 0)
            if tt > dur - 0.4:
                continue
            if s in kick_pat:
                add(kick * .9, tt)
            if s in (4, 12):
                add(clap, tt)
            add(hat * (1.0 if s % 2 else .55), tt)
            if bass_pat[s] is not None:
                m = root + scale[bass_pat[s]]
                ln = int(SR * step * 1.6)
                tb = np.arange(ln) / SR
                saw = 2 * ((tb * hz(m)) % 1) - 1
                env = np.exp(-tb * 6) * np.minimum(1, tb * 400)
                b = (np.sin(2 * np.pi * hz(m) * tb) * .6 + saw * .25) * env * .5
                add(b, tt)
            if s in chord_steps and bar >= 1:
                ln = int(SR * .18)
                tc = np.arange(ln) / SR
                st = sum(np.sign(np.sin(2 * np.pi * hz(m) * tc)) for m in chord) / len(chord)
                st = np.convolve(st, np.ones(18) / 18, mode="same") * np.exp(-tc * 14) * .22
                add(st, tt)
    # riser into the outro and a fade
    rl = int(SR * 1.2)
    tr = np.arange(rl) / SR
    riser = np.random.default_rng(seed + 1).standard_normal(rl) * (tr / tr[-1]) ** 2 * .08
    add(riser, dur - 2.9)
    out = np.tanh(out * 1.4)
    fade = np.ones(n)
    fl = int(SR * .8)
    fade[-fl:] = np.linspace(1, 0, fl)
    fade[: int(SR * .02)] = np.linspace(0, 1, int(SR * .02))
    out *= fade
    return (out / max(1e-6, np.abs(out).max()) * .85).astype(np.float32)


# ---------------------------------------------------------------- layers
def build_layers(spec, T, cut):
    align = T.get("align", "center")
    bg = T["bg"](W, H, random.Random(1))
    top = 260
    kicker = None
    if T.get("kicker"):
        kicker = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        d = ImageDraw.Draw(kicker)
        kf = rt.font(T["label"], int(W * .03))
        tag = (spec.get("tag") or "LIVELICA").upper()
        kc = rt.RED if T["white"] == rt.NAVY else rt.WHITE
        if align == "left":
            d.rectangle([70, top - 54, 110, top - 48], fill=rt.RED + (255,))
            d.text((70, top - 30), tag, font=kf, fill=kc + (255,), anchor="lm")
        else:
            d.rectangle([W / 2 - 40, top - 54, W / 2 + 40, top - 48], fill=rt.RED + (255,))
            d.text((W // 2, top - 30), tag, font=kf, fill=kc + (255,), anchor="mm")
        top += 20
    lines, boxes = [], []
    y = top
    for ln in spec["lines"]:
        layer = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        y2 = rt.draw_headline(layer, T, [ln], W, y, align)
        bb = layer.getbbox() or (0, y, W, y2)
        lines.append((layer, ln.get("style") == "accent"))
        boxes.append(bb)
        y = y2
    head_bottom = y

    # footer
    foot = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    logo = Image.open(rt.LOGO).convert("RGBA")
    lw = int(W * .34)
    logo = logo.resize((lw, int(logo.height * lw / logo.width)), Image.LANCZOS)
    ly = H - logo.height - 70
    band = T.get("band") or (rt.NAVY if T.get("logo") == "navyband" else None)
    if band:
        fade = Image.new("RGBA", (W, 60), band + (0,))
        fade.putalpha(Image.linear_gradient("L").resize((W, 60)))
        foot.alpha_composite(fade, (0, ly - 90))
        ImageDraw.Draw(foot).rectangle([0, ly - 30, W, H], fill=band + (255,))
    elif T["white"] != rt.NAVY:
        blk = Image.new("RGBA", logo.size, (0, 0, 0, 0))
        blk.putalpha(logo.getchannel("A").point(lambda a: a * 160 // 255))
        sh = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        sh.paste(blk, (56, ly + 4), blk)
        foot.alpha_composite(sh.filter(ImageFilter.GaussianBlur(8)))
    foot.alpha_composite(logo, (56, ly))
    if spec.get("product"):
        d = ImageDraw.Draw(foot)
        name = spec["product"].upper()
        pf = rt.fit(d, T["label"], name, W - lw - 160, int(W * .03), 18)
        d.text((W - 56, ly + logo.height // 2), name, font=pf, fill=(T.get("label_color") or rt.WHITE) + (240,),
                anchor="rm")
    footer_top = ly - 40 - (40 if band else 0)

    # CTA pill (shown in the outro, just above the footer)
    cta = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    d = ImageDraw.Draw(cta)
    cf = rt.font(T["label"], 46)
    text = spec.get("cta", "SHOP AT LIVELICA.COM")
    tw = d.textlength(text, font=cf)
    pill_h = 100
    cy = footer_top - 40 - pill_h
    pill_col = T.get("accent_pill") or (rt.RED if T["accent"] != rt.RED else rt.NAVY)
    if T["bg"] is rt.bg_split:
        pill_col = rt.NAVY
    d.rounded_rectangle([(W - tw) / 2 - 50, cy, (W + tw) / 2 + 50, cy + pill_h], radius=50,
                        fill=pill_col + (255,), outline=(255, 255, 255, 255), width=4)
    d.text((W / 2, cy + pill_h / 2), text, font=cf, fill=(255, 255, 255, 255), anchor="mm")
    cta_top = cy

    # product
    c = rt.lift(cut, T.get("lift", 1.0))
    box_top = head_bottom + 60
    box_h = cta_top - 50 - box_top
    s = min(W * .84 / c.width, box_h / c.height)
    c = c.resize((int(c.width * s), int(c.height * s)), Image.LANCZOS)
    if T.get("sticker"):
        c = rt.outline(c, T.get("sticker_w", 10), T["sticker"])
    if T.get("rim"):
        rim = Image.new("RGBA", c.size, T["rim"] + (0,))
        rim.putalpha(c.getchannel("A").filter(ImageFilter.MaxFilter(9)).filter(ImageFilter.GaussianBlur(10)))
        rim.alpha_composite(c)
        c = rim
    elif T.get("drop") and T.get("sticker"):
        pad = Image.new("RGBA", (c.width + 16, c.height + 16), (0, 0, 0, 0))
        dsh = Image.new("RGBA", c.size, T["drop"] + (0,))
        dsh.putalpha(c.getchannel("A"))
        pad.alpha_composite(dsh, (16, 16))
        pad.alpha_composite(c, (0, 0))
        c = pad
    pcx = W / 2
    pcy = box_top + box_h / 2
    return dict(bg=bg, kicker=kicker, lines=lines, boxes=boxes, foot=foot, cta=cta, prod=c,
                pc=(pcx, pcy), shadow_y=pcy + c.height / 2)


def place(canvas, img, cx, cy, scale=1.0, rot=0.0, alpha=1.0):
    if alpha <= 0.01 or scale <= 0.01:
        return
    im = img
    if abs(scale - 1) > 1e-3:
        im = im.resize((max(1, int(im.width * scale)), max(1, int(im.height * scale))), Image.BILINEAR)
    if abs(rot) > .05:
        im = im.rotate(rot, resample=Image.BILINEAR, expand=True)
    if alpha < .999:
        a = im.getchannel("A").point(lambda v: int(v * alpha))
        im = im.copy()
        im.putalpha(a)
    canvas.alpha_composite(im, (int(cx - im.width / 2), int(cy - im.height / 2))) if (
        0 <= int(cx - im.width / 2) and 0 <= int(cy - im.height / 2)
        and int(cx - im.width / 2) + im.width <= W and int(cy - im.height / 2) + im.height <= H
    ) else paste_clipped(canvas, im, int(cx - im.width / 2), int(cy - im.height / 2))


def paste_clipped(canvas, im, x, y):
    x0, y0 = max(0, x), max(0, y)
    x1, y1 = min(W, x + im.width), min(H, y + im.height)
    if x1 <= x0 or y1 <= y0:
        return
    canvas.alpha_composite(im.crop((x0 - x, y0 - y, x1 - x, y1 - y)), (x0, y0))


def shift_layer(canvas, layer, dx=0, dy=0, scale=1.0, alpha=1.0, about=None, rot=0.0):
    """Composite a full canvas layer moved / scaled about a point."""
    if alpha <= .01:
        return
    lay = layer
    if scale != 1.0 or rot:
        ax, ay = about or (W / 2, H / 2)
        inv = 1 / max(scale, 1e-3)
        ca, sa = math.cos(math.radians(rot)) * inv, math.sin(math.radians(rot)) * inv
        lay = layer.transform((W, H), Image.AFFINE,
                              (ca, sa, ax - ca * (ax + dx) - sa * (ay + dy),
                               -sa, ca, ay + sa * (ax + dx) - ca * (ay + dy)), resample=Image.BILINEAR)
        dx = dy = 0
    if alpha < .999:
        lay = lay.copy()
        lay.putalpha(lay.getchannel("A").point(lambda v: int(v * alpha)))
    if dx or dy:
        paste_clipped(canvas, lay, int(dx), int(dy))
    else:
        canvas.alpha_composite(lay)


def rgb_split(frame, amt):
    if amt < 1:
        return frame
    r, g, b = frame.split()
    r = ImageChops.offset(r, int(amt), 0)
    b = ImageChops.offset(b, -int(amt), 0)
    return Image.merge("RGB", (r, g, b))


# ---------------------------------------------------------------- frame
def frame_at(i, L, anim, bpm, rng_seed):
    t = i / FPS
    beat = 60 / bpm
    bphase = (t % beat) / beat
    pulse = math.exp(-bphase * 6)  # 1 on the beat, decays
    z = 1.0 + .06 * (t / DUR)  # slow push in on the background keeps every second moving
    img = L["bg"].transform((W, H), Image.AFFINE, (1 / z, 0, W / 2 * (1 - 1 / z), 0, 1 / z, H / 2 * (1 - 1 / z)),
                            resample=Image.BILINEAR)
    shake = (0, 0)

    # background breathing
    # (subtle scale pulse on the beat keeps it alive without moving the product box)
    # product timing
    p_in = prog(t, .25, 1.25)
    out = prog(t, 7.6, 8.4)
    pcx, pcy = L["pc"]
    prod = L["prod"]
    sc, rot, a, dx, dy = 1.0, 0.0, 1.0, 0.0, 0.0
    if anim == "slam":
        sc = 2.4 - 1.4 * ease_out(p_in) if p_in < 1 else 1.0
        a = clamp(p_in * 3)
        if 1.25 <= t < 1.6:
            k = (1.6 - t) / .35
            shake = (rng_seed.uniform(-22, 22) * k, rng_seed.uniform(-22, 22) * k)
    elif anim == "slide":
        dx = (1 - ease_out(p_in)) * W * 1.1
        rot = -(1 - ease_out(p_in)) * 8
    elif anim == "bounce":
        dy = -(1 - bounce(p_in)) * H * .8
    elif anim == "spin":
        e = back(p_in)
        sc = .2 + .8 * e
        rot = (1 - ease_out(p_in)) * 200
        a = clamp(p_in * 2)
    elif anim == "glitch":
        a = 1.0 if p_in > .15 else 0
        dx = (rng_seed.uniform(-40, 40) if p_in < 1 else 0)
    elif anim == "wipe":
        dx = 0
    # idle: float + beat pump
    idle = prog(t, 1.3, 1.6)
    dy += math.sin(t * 2.2) * 10 * idle
    sc *= 1 + .025 * pulse * idle
    rot += math.sin(t * 1.4) * 1.5 * idle if anim in ("spin", "bounce", "slide") else 0
    # outro: product lifts and shrinks a little so the CTA sits below it
    sc *= 1 - .08 * ease_in_out(out)
    dy -= 40 * ease_in_out(out)

    # contact shadow
    sh = Image.new("L", (W, H), 0)
    sw = prod.width * sc * .8
    syy = L["shadow_y"] + (dy if anim != "bounce" else 0) * 0 - 10
    sa = int(150 * a * (1 - min(1, abs(dy) / 500)))
    if sa > 5:
        ImageDraw.Draw(sh).ellipse([pcx + dx - sw / 2, syy - 14, pcx + dx + sw / 2, syy + 22], fill=sa)
        img.paste((0, 0, 0), (0, 0), sh.filter(ImageFilter.GaussianBlur(16)))

    if anim == "wipe" and p_in < 1:
        tmp = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        place(tmp, prod, pcx + dx, pcy + dy, sc, rot, a)
        m = Image.new("L", (W, H), 0)
        e = ease_in_out(p_in)
        x = -W * .4 + e * W * 1.8
        ImageDraw.Draw(m).polygon([(0, 0), (x, 0), (x - W * .4, H), (0, H)], fill=255)
        tmp.putalpha(ImageChops.multiply(tmp.getchannel("A"), m))
        img.alpha_composite(tmp)
        bar = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        ImageDraw.Draw(bar).polygon([(x, 0), (x + 30, 0), (x - W * .4 + 30, H), (x - W * .4, H)],
                                    fill=rt.RED + (255,) if L["accent"] != rt.RED else (255, 255, 255, 255))
        if p_in > 0:
            img.alpha_composite(bar)
    else:
        place(img, prod, pcx + dx, pcy + dy, sc, rot, a)

    # headline lines, staggered
    for k, ((layer, accent), bb) in enumerate(zip(L["lines"], L["boxes"])):
        t0 = 1.0 + k * .32
        p = prog(t, t0, t0 + .55)
        if p <= 0:
            continue
        about = ((bb[0] + bb[2]) / 2, (bb[1] + bb[3]) / 2)
        lsc, ldx, ldy, la, lrot = 1.0, 0, 0, 1.0, 0
        if anim == "slam":
            lsc = 1.9 - .9 * ease_out(p)
            la = clamp(p * 2.5)
        elif anim == "slide":
            ldx = (-1 if k % 2 == 0 else 1) * (1 - ease_out(p)) * W
        elif anim == "bounce":
            lsc = elastic(p)
        elif anim == "spin":
            ldy = -(1 - back(p)) * 260
            la = clamp(p * 2)
        elif anim == "glitch":
            la = 1.0 if p > .2 or int(t * 30) % 2 else 0
            ldx = rng_seed.uniform(-30, 30) * (1 - p)
        elif anim == "wipe":
            lay = layer.copy()
            m = Image.new("L", (W, H), 0)
            ImageDraw.Draw(m).rectangle([0, 0, bb[0] + (bb[2] - bb[0]) * ease_in_out(p) + 4, H], fill=255)
            lay.putalpha(ImageChops.multiply(lay.getchannel("A"), m))
            layer = lay
        if accent:
            ap = prog(t, 6.4, 7.4)
            lsc *= 1 + .12 * math.sin(ap * math.pi) + .03 * pulse * prog(t, 2.2, 2.6)
        shift_layer(img, layer, ldx, ldy, lsc, la, about, lrot)
    if L["kicker"] is not None:
        shift_layer(img, L["kicker"], 0, -(1 - ease_out(prog(t, .8, 1.3))) * 80, 1, prog(t, .8, 1.3))

    # footer slides up, CTA pops in
    fp = ease_out(prog(t, .1, .7))
    shift_layer(img, L["foot"], 0, (1 - fp) * 260, 1, 1)
    cp = prog(t, 8.0, 8.6)
    if cp > 0:
        cs = back(cp)
        shift_layer(img, L["cta"], 0, 0, max(.01, cs) * (1 + .04 * pulse), clamp(cp * 3),
                    (W / 2, L["cta"].getbbox()[1] + 50 if L["cta"].getbbox() else H * .8))

    frame = img.convert("RGB")
    if anim == "glitch":
        g = 0
        if p_in < 1:
            g = 18 * (1 - p_in)
        if any(abs(t - x) < .07 for x in (3.2, 5.1, 6.9)):
            g = 14
        frame = rgb_split(frame, g)
    if shake != (0, 0):
        frame = frame.transform((W, H), Image.AFFINE, (1 / 1.04, 0, W * .02 + shake[0], 0, 1 / 1.04,
                                                       H * .02 + shake[1]), resample=Image.BILINEAR)
    # flash on impact moments
    flash = 0
    if anim in ("slam", "glitch") and 1.22 <= t < 1.4:
        flash = (1.4 - t) / .18 * .55
    if t < .25:
        flash = max(flash, 1 - t / .25)
    if flash > 0:
        frame = Image.blend(frame, Image.new("RGB", (W, H), (255, 255, 255) if t >= .25 else (0, 0, 0)),
                            min(1, flash))
    return frame


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("spec", nargs="?")
    ap.add_argument("out", nargs="?")
    ap.add_argument("--date")
    ap.add_argument("--theme")
    ap.add_argument("--anim")
    ap.add_argument("--bpm", type=int)
    ap.add_argument("--list", action="store_true")
    a = ap.parse_args()
    today = dt.datetime.now(dt.timezone(dt.timedelta(hours=5, minutes=30))).date()
    if a.list:
        for k in range(14):
            d = today + dt.timedelta(days=k)
            print(d, *look_for(d))
        return
    import json
    day = dt.date.fromisoformat(a.date) if a.date else today
    theme, anim, bpm = look_for(day)
    theme, anim, bpm = a.theme or theme, a.anim or anim, a.bpm or bpm
    T = rt.THEMES[theme]
    spec_path, out = Path(a.spec), Path(a.out)
    spec = json.loads(spec_path.read_text(encoding="utf-8"))
    photo = spec_path.parent / spec.get("photo", "product.jpg")
    cut = rt.get_cutout(photo, photo.with_name(photo.stem + "_cutout.png"))
    L = build_layers(spec, T, cut)
    L["accent"] = T["accent"]
    out.mkdir(parents=True, exist_ok=True)
    rng = random.Random(day.toordinal())
    with tempfile.TemporaryDirectory() as tmp:
        wav = Path(tmp) / "beat.wav"
        sf.write(wav, synth_beat(bpm, day.toordinal()), SR)
        proc = subprocess.Popen(
            ["ffmpeg", "-y", "-loglevel", "error", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{W}x{H}",
             "-r", str(FPS), "-i", "-", "-i", str(wav), "-map", "0:v", "-map", "1:a",
             "-c:v", "libx264", "-preset", "veryfast", "-crf", "19", "-pix_fmt", "yuv420p",
             "-c:a", "aac", "-b:a", "160k", "-ar", "44100", "-t", str(DUR), "-movflags", "+faststart",
             str(out / "reel.mp4")], stdin=subprocess.PIPE)
        for i in range(N):
            fr = frame_at(i, L, anim, bpm, rng)
            if i == int(FPS * 6.0):
                fr.save(out / "cover.jpg", quality=92)
            proc.stdin.write(fr.tobytes())
        proc.stdin.close()
        proc.wait()
    (out / "look.txt").write_text(f"theme {theme}\nanim {anim}\nbpm {bpm}\n")
    print(f"done: {out / 'reel.mp4'} theme={theme} anim={anim} bpm={bpm}")


if __name__ == "__main__":
    main()
