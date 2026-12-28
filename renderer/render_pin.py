"""LiveLica Pinterest pin renderer: a 1000x1500 pin in one of many bold themes, a fresh look every day.

Usage:
  python render_pin.py themes                      # list theme names
  python render_pin.py pick YYYY-MM-DD [N]         # N themes (default 2) not used for the longest time,
                                                   # read from the "theme" of pinterest posts in media.py list
  python render_pin.py render pin.json out.jpg     # render one pin
  python render_pin.py cutout photo.jpg cut.png    # cut the product out of a shop photo (rembg)

pin.json:
{
  "kind": "product" | "guide",
  "theme": "neon_night",                 # from pick
  "seed": "2026-12-28-product",          # any string; varies layout details and palette
  "kicker": "SHORT TRACK BOOTS",         # small tag at the top
  "lines": [{"text": "HEAT MOLDED"}, {"text": "LOCKED", "accent": true}, {"text": "INTO EVERY TURN"}],
  "cutout": "cut.png",                   # product: transparent PNG of the product (from cutout)
  "chips": ["CARBON SHELL", "HEAT MOLDABLE", "SIZES 32 TO 48"],   # product: up to 3 short facts
  "points": ["Knock off the burr", "Polish 40, 30, 3 micron", "Clamp it straight"],  # guide: up to 3 teasers
  "cta": "SHOP AT LIVELICA.COM"
}
"""
import colorsys
import hashlib
import json
import math
import random
import subprocess
import sys
from pathlib import Path

from PIL import Image, ImageChops, ImageDraw, ImageFilter, ImageFont, ImageOps

HERE = Path(__file__).resolve().parent
FONTS = HERE / "fonts"
LOGO = HERE / "assets" / "livelica-logo-white.png"
W, H = 1000, 1500
RED = (228, 0, 43)


# ---------------------------------------------------------------- helpers
def font(name, size):
    return ImageFont.truetype(str(FONTS / name), int(size))


def fit(name, text, max_w, size, min_size=40):
    while size > min_size:
        f = font(name, size)
        if f.getlength(text) <= max_w:
            return f
        size -= 4
    return font(name, min_size)


def hexc(h, a=255):
    h = h.lstrip("#")
    return tuple(int(h[i:i + 2], 16) for i in (0, 2, 4)) + (a,)


def vgrad(c1, c2, w=W, h=H):
    g = Image.linear_gradient("L").resize((w, h))
    return Image.composite(Image.new("RGBA", (w, h), c2), Image.new("RGBA", (w, h), c1), g)


def text_img(text, f, fill, stroke=0, stroke_fill=None, pad=40):
    bb = f.getbbox(text, stroke_width=stroke)
    w, h = bb[2] - bb[0] + pad * 2, bb[3] - bb[1] + pad * 2
    im = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    ImageDraw.Draw(im).text((pad - bb[0], pad - bb[1]), text, font=f, fill=fill,
                            stroke_width=stroke, stroke_fill=stroke_fill)
    return im


def mtext_img(text, f, fill, pad=8, spacing=6):
    d = ImageDraw.Draw(Image.new("RGBA", (1, 1)))
    bb = d.multiline_textbbox((0, 0), text, font=f, spacing=spacing)
    im = Image.new("RGBA", (bb[2] - bb[0] + pad * 2, bb[3] - bb[1] + pad * 2), (0, 0, 0, 0))
    ImageDraw.Draw(im).multiline_text((pad - bb[0], pad - bb[1]), text, font=f, fill=fill, spacing=spacing)
    return im


def tint(layer, color):
    out = Image.new("RGBA", layer.size, color[:3] + (0,))
    out.putalpha(ImageChops.multiply(layer.getchannel("A"), Image.new("L", layer.size, color[3] if len(color) > 3 else 255)))
    return out


def paste(canvas, layer, xy):
    canvas.alpha_composite(layer, (int(xy[0]), int(xy[1])))


def glow(layer, color, radius=18, strength=2):
    pad = radius * 3
    big = Image.new("RGBA", (layer.width + pad * 2, layer.height + pad * 2), (0, 0, 0, 0))
    big.alpha_composite(layer, (pad, pad))
    g = tint(big, color).filter(ImageFilter.GaussianBlur(radius))
    out = Image.new("RGBA", big.size, (0, 0, 0, 0))
    for _ in range(strength):
        out.alpha_composite(g)
    out.alpha_composite(big)
    return out


def extrude(layer, color, dx, dy, steps):
    w, h = layer.size
    ox, oy = (0 if dx >= 0 else -dx * steps), (0 if dy >= 0 else -dy * steps)
    out = Image.new("RGBA", (w + abs(dx) * steps, h + abs(dy) * steps), (0, 0, 0, 0))
    sh = tint(layer, color)
    for i in range(steps, 0, -1):
        out.alpha_composite(sh, (ox + dx * i, oy + dy * i))
    out.alpha_composite(layer, (ox, oy))
    return out


def drop_shadow(layer, color=(0, 0, 0, 150), off=(0, 14), blur=18):
    pad = blur * 2 + max(abs(off[0]), abs(off[1]))
    out = Image.new("RGBA", (layer.width + pad * 2, layer.height + pad * 2), (0, 0, 0, 0))
    sh = Image.new("RGBA", out.size, (0, 0, 0, 0))
    sh.alpha_composite(tint(layer, color), (pad + off[0], pad + off[1]))
    out.alpha_composite(sh.filter(ImageFilter.GaussianBlur(blur)) if blur else sh)
    out.alpha_composite(layer, (pad, pad))
    return out


def outline(layer, color, width):
    a = layer.getchannel("A").filter(ImageFilter.MaxFilter(width * 2 + 1))
    pad = width
    big = Image.new("RGBA", (layer.width + pad * 2, layer.height + pad * 2), (0, 0, 0, 0))
    a2 = Image.new("L", big.size, 0)
    a2.paste(ImageOps.expand(layer.getchannel("A"), pad).filter(ImageFilter.MaxFilter(width * 2 + 1)))
    big.paste(Image.new("RGBA", big.size, color), (0, 0), a2)
    big.alpha_composite(layer, (pad, pad))
    return big


def noise(canvas, amount=18, seed=0, mono=True):
    rnd = random.Random(seed)
    n = Image.effect_noise((W // 2, H // 2), 60).resize((W, H)).convert("L")
    layer = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    layer.putalpha(n.point(lambda v: int(abs(v - 128) * amount / 64)))
    canvas.alpha_composite(layer)


def halftone(canvas, color, step=26, rmax=9, region=None, seed=0, fade="diag"):
    d = ImageDraw.Draw(canvas)
    x0, y0, x1, y1 = region or (0, 0, W, H)
    for yy in range(y0, y1, step):
        for xx in range(x0 + (step // 2 if (yy // step) % 2 else 0), x1, step):
            t = ((xx - x0) / max(1, x1 - x0) + (yy - y0) / max(1, y1 - y0)) / 2 if fade == "diag" else (yy - y0) / max(1, y1 - y0)
            r = rmax * (0.15 + 0.85 * t)
            d.ellipse([xx - r, yy - r, xx + r, yy + r], fill=color)


def logo(on_light=False, width=300, ink=(12, 12, 20)):
    lg = Image.open(LOGO).convert("RGBA")
    lg = lg.resize((width, int(lg.height * width / lg.width)), Image.LANCZOS)
    if on_light:
        px = lg.load()
        for y in range(lg.height):
            for x in range(lg.width):
                r, g, b, a = px[x, y]
                if a and r > 200 and g > 200:
                    px[x, y] = ink[:3] + (a,)
    return lg


def rounded(size, radius, fill, outline_c=None, ow=0):
    im = Image.new("RGBA", size, (0, 0, 0, 0))
    ImageDraw.Draw(im).rounded_rectangle([0, 0, size[0] - 1, size[1] - 1], radius, fill=fill,
                                         outline=outline_c, width=ow)
    return im


# ---------------------------------------------------------------- themes
# Each theme: palettes (list), fonts, a background painter, headline effect, photo treatment, chip style.
def bg_neon(c, p, r):
    c.alpha_composite(vgrad(hexc(p["bg1"]), hexc(p["bg2"])))
    d = ImageDraw.Draw(c)
    hy = int(H * 0.60)
    for i in range(1, 16):  # perspective floor
        y = hy + int((i / 15) ** 2 * (H - hy))
        d.line([(0, y), (W, y)], fill=hexc(p["grid"], 120), width=2)
    for i in range(-12, 13):
        d.line([(W / 2 + i * 22, hy), (W / 2 + i * 190, H)], fill=hexc(p["grid"], 120), width=2)
    sun = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    ImageDraw.Draw(sun).ellipse([W / 2 - 260, hy - 300, W / 2 + 260, hy + 220], fill=hexc(p["sun"], 90))
    c.alpha_composite(sun.filter(ImageFilter.GaussianBlur(80)))
    for _ in range(70):
        x, y, s = r.randint(0, W), r.randint(0, hy - 40), r.choice([1, 1, 2, 3])
        d.ellipse([x, y, x + s, y + s], fill=(255, 255, 255, r.randint(90, 230)))


def bg_sunset(c, p, r):
    c.alpha_composite(vgrad(hexc(p["bg1"]), hexc(p["bg2"])))
    cx, cy, rad = W // 2, int(H * 0.47), 330
    sun = vgrad(hexc(p["sun1"]), hexc(p["sun2"]), rad * 2, rad * 2)
    m = Image.new("L", (rad * 2, rad * 2), 0)
    md = ImageDraw.Draw(m)
    md.ellipse([0, 0, rad * 2, rad * 2], fill=255)
    for i in range(7):  # stripes cut into the lower sun
        y = rad + 40 + i * 42
        md.rectangle([0, y, rad * 2, y + 6 + i * 3], fill=0)
    c.paste(sun, (cx - rad, cy - rad), m)
    d = ImageDraw.Draw(c)
    hy = cy + rad - 60
    d.rectangle([0, hy, W, H], fill=hexc(p["ground"]))
    for i in range(1, 12):
        y = hy + int((i / 11) ** 1.8 * (H - hy))
        d.line([(0, y), (W, y)], fill=hexc(p["sun1"], 140), width=3)


def bg_comic(c, p, r):
    c.alpha_composite(Image.new("RGBA", (W, H), hexc(p["bg"])))
    halftone(c, hexc(p["dot"], 255), step=30, rmax=10, seed=r.random())
    burst = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    bd = ImageDraw.Draw(burst)
    cx, cy = W // 2, int(H * 0.68)
    pts = []
    n = 22
    for i in range(n * 2):
        a = i * math.pi / n + r.random() * 0.05
        rr = 470 if i % 2 == 0 else 330
        pts.append((cx + math.cos(a) * rr, cy + math.sin(a) * rr * 0.9))
    bd.polygon(pts, fill=hexc(p["burst"]), outline=(0, 0, 0, 255), width=8)
    c.alpha_composite(burst)


def bg_riso(c, p, r):
    c.alpha_composite(Image.new("RGBA", (W, H), hexc(p["paper"])))
    for col in (p["ink1"], p["ink2"]):
        blob = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        bd = ImageDraw.Draw(blob)
        x, y = r.randint(-100, W - 300), r.randint(int(H * 0.4), H - 300)
        s = r.randint(380, 620)
        bd.ellipse([x, y, x + s, y + s * 0.9], fill=hexc(col, 150))
        c.alpha_composite(blob)
    d = ImageDraw.Draw(c)
    for i in range(0, W, 46):
        d.line([(i, H - 120), (i + 60, H - 180)], fill=hexc(p["ink2"], 90), width=6)
    noise(c, 26, r.random())


def bg_acid(c, p, r):
    c.alpha_composite(Image.new("RGBA", (W, H), hexc(p["bg"])))
    d = ImageDraw.Draw(c)
    ph = r.random() * 6
    for k in range(9):
        y0 = int(H * 0.50) + k * 95
        pts = [(x, y0 + math.sin(x / 70 + ph + k) * 26) for x in range(-10, W + 20, 10)]
        d.line(pts, fill=hexc(p["wave"], 255), width=22)


def bg_bauhaus(c, p, r):
    c.alpha_composite(Image.new("RGBA", (W, H), hexc(p["bg"])))
    d = ImageDraw.Draw(c)
    flip = r.random() < 0.5
    cx = 760 if flip else 240
    d.ellipse([cx - 330, 640, cx + 330, 1300], fill=hexc(p["c1"]))
    qx = 0 if flip else W
    d.pieslice([qx - 420, H - 420, qx + 420, H + 420], 180 if flip else 270, 270 if flip else 360, fill=hexc(p["c2"]))
    tx = W - 330 if not flip else 330
    d.polygon([(tx - 170, 1180), (tx + 170, 1180), (tx, 900)], fill=hexc(p["c3"]))
    d.rectangle([0, 0, W, 26], fill=hexc(p["ink"]))
    for i in range(6):
        d.rectangle([60 + i * 38, H - 70, 80 + i * 38, H - 50], fill=hexc(p["ink"]))


def bg_glitch(c, p, r):
    c.alpha_composite(vgrad(hexc(p["bg1"]), hexc(p["bg2"])))
    d = ImageDraw.Draw(c)
    for _ in range(26):
        y = r.randint(0, H)
        h = r.randint(4, 40)
        x = r.randint(-200, W)
        d.rectangle([x, y, x + r.randint(80, 600), y + h], fill=hexc(r.choice([p["a1"], p["a2"]]), r.randint(30, 110)))
    for y in range(0, H, 6):
        d.line([(0, y), (W, y)], fill=(0, 0, 0, 70), width=2)


def bg_race(c, p, r):
    c.alpha_composite(Image.new("RGBA", (W, H), hexc(p["bg"])))
    stripes = Image.new("RGBA", (W * 2, H * 2), (0, 0, 0, 0))
    sd = ImageDraw.Draw(stripes)
    for i, wdt in enumerate((90, 30, 14)):
        x = 900 + i * 150
        sd.rectangle([x, 0, x + wdt, H * 2], fill=hexc(p["stripe"], 235))
    stripes = stripes.rotate(-24 if r.random() < 0.5 else 24, resample=Image.BICUBIC)
    c.alpha_composite(stripes.crop((W // 2, H // 2, W // 2 + W, H // 2 + H)))
    d = ImageDraw.Draw(c)
    sq = 40
    y0 = 0
    for row in range(2):
        for col in range(W // sq + 1):
            if (row + col) % 2 == 0:
                d.rectangle([col * sq, y0 + row * sq, col * sq + sq, y0 + row * sq + sq], fill=hexc(p["check"]))
    vig = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    ImageDraw.Draw(vig).ellipse([-300, -300, W + 300, H + 200], fill=(0, 0, 0, 0))
    noise(c, 10, r.random())


def bg_sticker(c, p, r):
    c.alpha_composite(Image.new("RGBA", (W, H), hexc(p["bg"])))
    d = ImageDraw.Draw(c)
    cols = p["confetti"]
    for _ in range(90):
        x, y = r.randint(0, W), r.randint(0, H)
        s = r.randint(10, 34)
        col = hexc(r.choice(cols))
        k = r.random()
        if k < 0.33:
            d.ellipse([x, y, x + s, y + s], fill=col)
        elif k < 0.66:
            d.rectangle([x, y, x + s, y + s // 3], fill=col)
        else:
            d.polygon([(x, y + s), (x + s / 2, y), (x + s, y + s)], fill=col)


def bg_vapor(c, p, r):
    c.alpha_composite(vgrad(hexc(p["bg1"]), hexc(p["bg2"])))
    d = ImageDraw.Draw(c)
    cx, cy = W // 2, int(H * 0.52)
    sun = vgrad(hexc(p["sun1"]), hexc(p["sun2"]), 520, 520)
    m = Image.new("L", (520, 520), 0)
    ImageDraw.Draw(m).ellipse([0, 0, 520, 520], fill=255)
    c.paste(sun, (cx - 260, cy - 260), m)
    hy = cy + 150
    d.rectangle([0, hy, W, H], fill=hexc(p["floor"], 200))
    for i in range(1, 14):
        y = hy + int((i / 13) ** 2 * (H - hy))
        d.line([(0, y), (W, y)], fill=hexc(p["grid"]), width=3)
    for i in range(-10, 11):
        d.line([(W / 2 + i * 30, hy), (W / 2 + i * 170, H)], fill=hexc(p["grid"]), width=3)


def bg_ice(c, p, r):
    c.alpha_composite(vgrad(hexc(p["bg1"]), hexc(p["bg2"])))
    shard = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    sd = ImageDraw.Draw(shard)
    for _ in range(28):
        x, y = r.randint(-100, W), r.randint(0, H)
        s = r.randint(80, 320)
        pts = [(x + math.cos(a) * s * r.uniform(0.4, 1), y + math.sin(a) * s * r.uniform(0.4, 1))
               for a in sorted(r.uniform(0, 6.28) for _ in range(5))]
        sd.polygon(pts, fill=(255, 255, 255, r.randint(25, 70)), outline=(255, 255, 255, 120))
    c.alpha_composite(shard)
    d = ImageDraw.Draw(c)
    for k in range(3):  # skate tracks carved into the ice
        y = 1240 + k * 40
        d.arc([-400, y - 400, W + 400, y + 200], 200, 340, fill=hexc(p["track"], 120), width=4)


def bg_magazine(c, p, r):
    c.alpha_composite(Image.new("RGBA", (W, H), hexc(p["bg"])))
    d = ImageDraw.Draw(c)
    d.rectangle([0, 0, W, 120], fill=hexc(p["band"]))
    f = font("Anton-Regular.ttf", 88)
    d.text((50, 60), p["mast"], font=f, fill=hexc(p["bg"]), anchor="lm")
    d.rectangle([0, H - 26, W, H], fill=hexc(p["band"]))
    d.rectangle([0, 128, W, 140], fill=hexc(p["accent"]))


def bg_wave(c, p, r):
    c.alpha_composite(vgrad(hexc(p["bg1"]), hexc(p["bg2"])))
    ph = r.random() * 6
    for k in range(6):
        layer = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        ld = ImageDraw.Draw(layer)
        y0 = 700 + k * 120
        pts = [(x, y0 + math.sin(x / 160 + ph + k * 0.7) * 70) for x in range(-20, W + 40, 12)]
        ld.polygon(pts + [(W + 40, H), (-20, H)], fill=hexc(p["waves"][k % len(p["waves"])], 120))
        c.alpha_composite(layer)


def bg_graffiti(c, p, r):
    c.alpha_composite(vgrad(hexc(p["bg1"]), hexc(p["bg2"])))
    noise(c, 40, r.random())
    d = ImageDraw.Draw(c)
    for i in range(0, H, 90):  # brick courses
        d.line([(0, i), (W, i)], fill=(0, 0, 0, 40), width=3)
        for x in range((i // 90) % 2 * 90, W, 180):
            d.line([(x, i), (x, i + 90)], fill=(0, 0, 0, 30), width=3)
    for col in p["spray"]:
        sp = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        spd = ImageDraw.Draw(sp)
        cx, cy = r.randint(100, W - 100), r.randint(600, H - 200)
        for _ in range(900):
            a, rr = r.uniform(0, 6.28), abs(r.gauss(0, 150))
            x, y = cx + math.cos(a) * rr, cy + math.sin(a) * rr
            s = r.choice([2, 3, 4, 6])
            spd.ellipse([x, y, x + s, y + s], fill=hexc(col, 200))
        c.alpha_composite(sp)


def bg_blueprint(c, p, r):
    c.alpha_composite(Image.new("RGBA", (W, H), hexc(p["bg"])))
    d = ImageDraw.Draw(c)
    for x in range(0, W, 25):
        d.line([(x, 0), (x, H)], fill=(255, 255, 255, 60 if x % 125 else 110), width=1)
    for y in range(0, H, 25):
        d.line([(0, y), (W, y)], fill=(255, 255, 255, 60 if y % 125 else 110), width=1)
    d.rectangle([30, 30, W - 30, H - 30], outline=(255, 255, 255, 200), width=3)
    f = font("VT323-Regular.ttf", 34)
    d.text((W - 50, H - 60), "DWG LL-" + str(r.randint(100, 999)) + "  SCALE 1:1", font=f, fill=(255, 255, 255, 200), anchor="rm")


def bg_arcade(c, p, r):
    c.alpha_composite(Image.new("RGBA", (W, H), hexc(p["bg"])))
    d = ImageDraw.Draw(c)
    for _ in range(120):
        x, y = r.randrange(0, W, 8), r.randrange(0, H, 8)
        s = r.choice([4, 8, 8, 12])
        d.rectangle([x, y, x + s, y + s], fill=hexc(r.choice(p["pix"]), r.randint(120, 255)))
    for y in range(0, H, 4):
        d.line([(0, y), (W, y)], fill=(0, 0, 0, 60), width=1)
    f = font("VT323-Regular.ttf", 44)
    d.text((50, 50), "1UP  " + str(r.randint(10000, 99999)), font=f, fill=hexc(p["hud"]))
    d.text((W - 50, 50), "HI " + str(r.randint(100000, 999999)), font=f, fill=hexc(p["hud"]), anchor="ra")


THEMES = {
    "neon_night": dict(bg=bg_neon, light=False, f_main="Bungee-Regular.ttf", f_acc="Monoton-Regular.ttf", fx="neon",
                       photo="glow", chip="outline", palettes=[
                           dict(bg1="#0a0418", bg2="#1b0636", grid="#ff2bd6", sun="#ff2bd6", t="#ffffff", acc="#29f3ff", glow="#ff2bd6"),
                           dict(bg1="#020b14", bg2="#03243a", grid="#29f3ff", sun="#29f3ff", t="#ffffff", acc="#ffe600", glow="#29f3ff")]),
    "retro_sunset": dict(bg=bg_sunset, light=False, f_main="Shrikhand-Regular.ttf", f_acc="Shrikhand-Regular.ttf", fx="extrude",
                         photo="shadow", chip="solid", palettes=[
                             dict(bg1="#2a0845", bg2="#ff6a3d", sun1="#ffd23f", sun2="#ff3d77", ground="#1a0533", t="#fff4d6", acc="#ffd23f", ext="#c2185b"),
                             dict(bg1="#0b1d51", bg2="#ff8f3f", sun1="#fff06a", sun2="#ff4f5a", ground="#08122e", t="#ffffff", acc="#fff06a", ext="#e4002b")]),
    "comic_pop": dict(bg=bg_comic, light=True, f_main="BowlbyOne-Regular.ttf", f_acc="BowlbyOne-Regular.ttf", fx="comic",
                      photo="sticker", chip="comic", palettes=[
                          dict(bg="#ffe23b", dot="#ffb703", burst="#ff3b3b", t="#ffffff", acc="#ffe23b", ink="#000000"),
                          dict(bg="#55d6ff", dot="#2bb0e8", burst="#ffe23b", t="#ffffff", acc="#ff3b8b", ink="#000000")]),
    "riso_print": dict(bg=bg_riso, light=True, f_main="ArchivoBlack-Regular.ttf", f_acc="ArchivoBlack-Regular.ttf", fx="riso",
                       photo="riso", chip="riso", palettes=[
                           dict(paper="#f4eee1", ink1="#ff48b0", ink2="#0078bf", t="#0078bf", acc="#ff48b0", ink="#1d1d1b"),
                           dict(paper="#f2efe6", ink1="#ffe800", ink2="#00a95c", t="#00a95c", acc="#ff6c2f", ink="#1d1d1b")]),
    "acid_lime": dict(bg=bg_acid, light=True, f_main="Anton-Regular.ttf", f_acc="Anton-Regular.ttf", fx="hardshadow",
                      photo="shadow", chip="solid_dark", palettes=[
                          dict(bg="#c6ff00", wave="#111111", t="#111111", acc="#ff2d87", sh="#ffffff", ink="#111111"),
                          dict(bg="#ff5fd2", wave="#1a1a1a", t="#1a1a1a", acc="#c6ff00", sh="#ffffff", ink="#1a1a1a")]),
    "bauhaus": dict(bg=bg_bauhaus, light=True, f_main="RubikMonoOne-Regular.ttf", f_acc="RubikMonoOne-Regular.ttf", fx="plain",
                    photo="shadow", chip="square", palettes=[
                        dict(bg="#f1e9d8", c1="#e4002b", c2="#1c4fd8", c3="#ffc20e", t="#111111", acc="#e4002b", ink="#111111"),
                        dict(bg="#ece6da", c1="#1c4fd8", c2="#ffc20e", c3="#e4002b", t="#111111", acc="#1c4fd8", ink="#111111")]),
    "glitch": dict(bg=bg_glitch, light=False, f_main="BlackOpsOne-Regular.ttf", f_acc="BlackOpsOne-Regular.ttf", fx="glitch",
                   photo="glitch", chip="outline", palettes=[
                       dict(bg1="#05060a", bg2="#121826", a1="#00f0ff", a2="#ff003c", t="#ffffff", acc="#ffffff", glow="#00f0ff"),
                       dict(bg1="#0b0014", bg2="#1d0b2e", a1="#39ff14", a2="#ff00e6", t="#ffffff", acc="#39ff14", glow="#ff00e6")]),
    "race_day": dict(bg=bg_race, light=False, f_main="Kanit-BlackItalic.ttf", f_acc="Kanit-BlackItalic.ttf", fx="race",
                     photo="shadow", chip="solid_light", palettes=[
                         dict(bg="#e4002b", stripe="#ffffff", check="#111111", t="#ffffff", acc="#111111", glow="#000000"),
                         dict(bg="#0d1b3d", stripe="#e4002b", check="#ffffff", t="#ffffff", acc="#e4002b", glow="#000000")]),
    "sticker_bomb": dict(bg=bg_sticker, light=False, f_main="Bungee-Regular.ttf", f_acc="Bungee-Regular.ttf", fx="stickers",
                         photo="sticker", chip="sticker", palettes=[
                             dict(bg="#14b8a6", confetti=["#ffe23b", "#ff3b8b", "#ffffff", "#7c3aed"], stickers=["#ff3b8b", "#ffe23b", "#7c3aed"], t="#ffffff", acc="#111111"),
                             dict(bg="#7c3aed", confetti=["#c6ff00", "#ff8a00", "#ffffff", "#29f3ff"], stickers=["#ff8a00", "#c6ff00", "#29f3ff"], t="#ffffff", acc="#111111")]),
    "vaporwave": dict(bg=bg_vapor, light=False, f_main="Righteous-Regular.ttf", f_acc="Monoton-Regular.ttf", fx="vapor",
                      photo="glow", chip="outline", palettes=[
                          dict(bg1="#ff9de2", bg2="#7a5cff", sun1="#ffe66d", sun2="#ff5fa2", floor="#2b0b4f", grid="#29f3ff", t="#ffffff", acc="#ffffff", glow="#ff5fa2", o1="#29f3ff", o2="#ff2bd6"),
                          dict(bg1="#a0f1ff", bg2="#ff7ad9", sun1="#fff6a8", sun2="#ff7ad9", floor="#3a0a5c", grid="#ffe66d", t="#ffffff", acc="#ffffff", glow="#7a5cff", o1="#7a5cff", o2="#ff2bd6")]),
    "ice_rink": dict(bg=bg_ice, light=True, f_main="BebasNeue-Regular.ttf", f_acc="BebasNeue-Regular.ttf", fx="frost",
                     photo="shadow", chip="solid_dark", palettes=[
                         dict(bg1="#ffffff", bg2="#8fd3ff", track="#0d3b66", t="#0d2a4a", acc="#e4002b", ink="#0d2a4a"),
                         dict(bg1="#e8f7ff", bg2="#4aa8ff", track="#ffffff", t="#06203d", acc="#ff2d55", ink="#06203d")]),
    "magazine": dict(bg=bg_magazine, light=True, f_main="Anton-Regular.ttf", f_acc="Anton-Regular.ttf", fx="mag",
                     photo="shadow", chip="square", palettes=[
                         dict(bg="#ffffff", band="#111111", accent="#e4002b", mast="SPEED WEEKLY", t="#111111", acc="#e4002b", ink="#111111"),
                         dict(bg="#fff4e0", band="#0d1b3d", accent="#ff8a00", mast="SKATE QUARTERLY", t="#0d1b3d", acc="#ff8a00", ink="#0d1b3d")]),
    "duotone_wave": dict(bg=bg_wave, light=False, f_main="Kanit-ExtraBoldItalic.ttf", f_acc="Kanit-BlackItalic.ttf", fx="shadow",
                         photo="shadow", chip="glass", palettes=[
                             dict(bg1="#3a0ca3", bg2="#ff7b00", waves=["#f72585", "#ffba08", "#4cc9f0"], t="#ffffff", acc="#ffe066"),
                             dict(bg1="#003049", bg2="#d62828", waves=["#f77f00", "#fcbf49", "#eae2b7"], t="#ffffff", acc="#fcbf49")]),
    "graffiti": dict(bg=bg_graffiti, light=False, f_main="PermanentMarker-Regular.ttf", f_acc="PermanentMarker-Regular.ttf", fx="graffiti",
                     photo="sticker", chip="tape", palettes=[
                         dict(bg1="#5b5b5b", bg2="#2e2e2e", spray=["#39ff14", "#ff2bd6"], t="#ffffff", acc="#39ff14", ink="#000000"),
                         dict(bg1="#6b5e55", bg2="#2a2420", spray=["#ffe600", "#00d1ff"], t="#ffffff", acc="#ffe600", ink="#000000")]),
    "blueprint": dict(bg=bg_blueprint, light=False, f_main="SpaceGrotesk-VF.ttf", f_acc="BebasNeue-Regular.ttf", fx="blueprint",
                      photo="blueprint", chip="outline", palettes=[
                          dict(bg="#0b4f9c", t="#ffffff", acc="#ffe066", glow="#ffffff"),
                          dict(bg="#123a5e", t="#ffffff", acc="#7df9ff", glow="#ffffff")]),
    "arcade": dict(bg=bg_arcade, light=False, f_main="Bungee-Regular.ttf", f_acc="BungeeShade-Regular.ttf", fx="arcade",
                   photo="glow", chip="pixel", palettes=[
                       dict(bg="#0b0b1e", pix=["#ff2bd6", "#29f3ff", "#ffe600", "#39ff14"], hud="#ffe600", t="#ffffff", acc="#ffe600", glow="#ff2bd6"),
                       dict(bg="#120020", pix=["#ff8a00", "#00ffa3", "#ffffff", "#7c3aed"], hud="#00ffa3", t="#ffffff", acc="#ff8a00", glow="#7c3aed")]),
}


# ---------------------------------------------------------------- headline effects
def line_layer(th, p, text, accent, size_main, size_acc, max_w, r, idx):
    upper = text.upper() if th["fx"] not in ("graffiti",) else text.upper()
    fname = th["f_acc"] if accent else th["f_main"]
    f = fit(fname, upper, max_w - 40, size_acc if accent else size_main)
    col = hexc(p["acc"] if accent else p["t"])
    fx = th["fx"]
    if fx == "neon":
        lay = text_img(upper, f, (255, 255, 255, 255) if accent else col)
        return glow(glow(lay, hexc(p["acc"] if accent else p["glow"]), 10, 2), hexc(p["acc"] if accent else p["glow"]), 32, 2)
    if fx == "extrude":
        lay = text_img(upper, f, col)
        return drop_shadow(extrude(lay, hexc(p["ext"]), 3, 3, 9), (0, 0, 0, 120), (0, 10), 16)
    if fx == "comic":
        lay = text_img(upper, f, col, stroke=9, stroke_fill=(0, 0, 0, 255))
        return extrude(lay, (0, 0, 0, 255), 3, 3, 4)
    if fx == "riso":
        a = text_img(upper, f, hexc(p["acc"] if not accent else p["t"], 230))
        b = text_img(upper, f, hexc(p["t"] if not accent else p["acc"], 230))
        out = Image.new("RGBA", (a.width + 8, a.height + 6), (0, 0, 0, 0))
        out.alpha_composite(a, (7, 5))
        out.alpha_composite(b, (0, 0))
        return out
    if fx == "hardshadow":
        lay = text_img(upper, f, col)
        out = Image.new("RGBA", (lay.width + 14, lay.height + 14), (0, 0, 0, 0))
        out.alpha_composite(tint(lay, hexc(p["sh"])), (14, 14))
        out.alpha_composite(lay)
        return out
    if fx == "plain":
        return text_img(upper, f, col)
    if fx == "glitch":
        lay = text_img(upper, f, col)
        out = Image.new("RGBA", (lay.width + 24, lay.height), (0, 0, 0, 0))
        out.alpha_composite(tint(lay, hexc(p["a2"], 220)), (0, 0))
        out.alpha_composite(tint(lay, hexc(p["a1"], 220)), (24, 0))
        out.alpha_composite(lay, (12, 0))
        for _ in range(3):  # sliced displacement
            y = r.randint(10, out.height - 30)
            hgt = r.randint(6, 18)
            sl = out.crop((0, y, out.width, y + hgt))
            out.paste((0, 0, 0, 0), (0, y, out.width, y + hgt))
            out.alpha_composite(sl, (r.randint(-18, 18) % 1, y))
            out.alpha_composite(sl, (0, y))
        return out
    if fx == "race":
        lay = text_img(upper, f, col, stroke=4 if accent else 0, stroke_fill=(255, 255, 255, 255))
        return drop_shadow(lay, (0, 0, 0, 160), (6, 10), 10)
    if fx == "stickers":
        lay = text_img(upper, f, (255, 255, 255, 255) if not accent else hexc("#111111"), pad=10)
        sc = hexc(p["stickers"][idx % len(p["stickers"])])
        if accent:
            sc = hexc("#ffffff")
        back = rounded((lay.width + 50, lay.height + 30), 28, sc)
        back.alpha_composite(lay, (25, 15))
        back = outline(back, (17, 17, 17, 255), 6)
        back = back.rotate(r.uniform(-5, 5), expand=True, resample=Image.BICUBIC)
        return drop_shadow(back, (0, 0, 0, 110), (0, 10), 12)
    if fx == "vapor":
        lay = text_img(upper, f, col)
        out = Image.new("RGBA", (lay.width + 20, lay.height + 20), (0, 0, 0, 0))
        out.alpha_composite(tint(lay, hexc(p["o1"])), (0, 0))
        out.alpha_composite(tint(lay, hexc(p["o2"])), (20, 20))
        out.alpha_composite(lay, (10, 10))
        return out
    if fx == "frost":
        lay = text_img(upper, f, col)
        return glow(lay, (255, 255, 255, 255), 14, 2)
    if fx == "mag":
        return text_img(upper, f, col)
    if fx == "shadow":
        lay = text_img(upper, f, col)
        return drop_shadow(lay, (0, 0, 0, 140), (0, 10), 14)
    if fx == "graffiti":
        lay = text_img(upper, f, col, stroke=8, stroke_fill=(0, 0, 0, 255))
        out = drop_shadow(lay, hexc(p["acc"] if not accent else "#ff2bd6", 200), (10, 12), 2)
        d = ImageDraw.Draw(out)
        for _ in range(4):  # drips
            x = r.randint(60, out.width - 60)
            y = out.height // 2 + r.randint(0, 30)
            ln = r.randint(30, 90)
            d.rounded_rectangle([x, y, x + 10, y + ln], 5, fill=col)
        return out
    if fx == "blueprint":
        f2 = fit(th["f_acc"], upper, max_w - 40, (size_acc if accent else size_main) * 1.1)
        return text_img(upper, f2, col)
    if fx == "arcade":
        lay = text_img(upper, f, col)
        return glow(extrude(lay, hexc(p["glow"]), 4, 4, 3), hexc(p["glow"]), 20, 1)
    return text_img(upper, f, col)


def headline(th, p, lines, max_w, max_h, r, small=False):
    """Stack the lines by their visible letters (glows and shadows may overlap), then tilt for some themes."""
    base = 128 if not small else 108
    gap = 22 if th["fx"] != "stickers" else 4
    for scale in (1.0, 0.92, 0.84, 0.76, 0.68, 0.6, 0.52):
        lays = [line_layer(th, p, ln["text"], ln.get("accent"), base * scale, base * 1.85 * scale, max_w, r, i)
                for i, ln in enumerate(lines)]
        inks = [l.getchannel("A").point(lambda v: 255 if v > 170 else 0).getbbox() or (0, 0, l.width, l.height) for l in lays]
        tot = sum(b[3] - b[1] for b in inks) + gap * (len(lays) - 1)
        if tot <= max_h:
            break
    margin = max(max(b[1], l.height - b[3]) for l, b in zip(lays, inks))
    blk = Image.new("RGBA", (max(l.width for l in lays), tot + margin * 2), (0, 0, 0, 0))
    y = margin
    for l, b in zip(lays, inks):
        cx = (b[0] + b[2]) // 2
        blk.alpha_composite(l, (blk.width // 2 - cx, y - b[1]))
        y += (b[3] - b[1]) + gap
    tilt = {"comic": -4, "graffiti": -5, "extrude": -3}.get(th["fx"], 0)
    if tilt:
        blk = blk.rotate(tilt * (1 if r.random() < 0.7 else -1), expand=True, resample=Image.BICUBIC)
    if blk.width > W:
        s = W / blk.width
        blk = blk.resize((int(blk.width * s), int(blk.height * s)), Image.LANCZOS)
        margin = int(margin * s)
    return blk, margin


# ---------------------------------------------------------------- photo, chips, points, cta
def photo_layer(th, p, cut, box_w, box_h, r):
    s = min(box_w / cut.width, box_h / cut.height)
    im = cut.resize((max(1, int(cut.width * s)), max(1, int(cut.height * s))), Image.LANCZOS)
    kind = th["photo"]
    if kind == "sticker":
        im = outline(im, (255, 255, 255, 255), 16)
        im = outline(im, (0, 0, 0, 255), 4) if th["light"] or th["fx"] == "graffiti" else im
        im = im.rotate(r.uniform(-6, 6), expand=True, resample=Image.BICUBIC)
        return drop_shadow(im, (0, 0, 0, 140), (8, 16), 14)
    if kind == "glow":
        return glow(im, hexc(p.get("glow", "#ffffff"), 200), 40, 2)
    if kind == "riso":
        out = Image.new("RGBA", (im.width + 24, im.height + 20), (0, 0, 0, 0))
        out.alpha_composite(tint(im, hexc(p["acc"], 200)), (24, 20))
        out.alpha_composite(im, (0, 0))
        return out
    if kind == "glitch":
        out = Image.new("RGBA", (im.width + 30, im.height), (0, 0, 0, 0))
        out.alpha_composite(tint(im, hexc(p["a2"], 160)), (0, 0))
        out.alpha_composite(tint(im, hexc(p["a1"], 160)), (30, 0))
        out.alpha_composite(im, (15, 0))
        return out
    if kind == "blueprint":
        lay = drop_shadow(im, (0, 0, 0, 120), (0, 12), 16)
        d = ImageDraw.Draw(lay)
        d.line([(30, lay.height - 20), (lay.width - 30, lay.height - 20)], fill=(255, 255, 255, 220), width=3)
        for x in (30, lay.width - 30):
            d.line([(x, lay.height - 34), (x, lay.height - 6)], fill=(255, 255, 255, 220), width=3)
        return lay
    return drop_shadow(im, (0, 0, 0, 150), (0, 22), 24)


def chip_row(th, p, chips, max_w, r):
    if not chips:
        return None
    style = th["chip"]
    light = th["light"]
    ink = hexc(p.get("ink", "#111111"))
    f = font("Kanit-SemiBoldItalic.ttf" if style not in ("pixel",) else "VT323-Regular.ttf", 34 if style != "pixel" else 44)
    items = []
    for i, t in enumerate(chips[:3]):
        t = t.upper()
        tw = int(f.getlength(t))
        w, h = tw + 44, 62
        if style == "outline":
            im = rounded((w, h), 31, (0, 0, 0, 90), hexc(p.get("acc", "#ffffff")), 3)
            tc = hexc(p.get("acc", "#ffffff"))
        elif style == "solid":
            im = rounded((w, h), 31, hexc(p["acc"]))
            tc = hexc("#1a0533")
        elif style == "solid_dark":
            im = rounded((w, h), 12, ink)
            tc = hexc(p.get("bg", "#ffffff")) if "bg" in p else (255, 255, 255, 255)
        elif style == "solid_light":
            im = rounded((w, h), 8, (255, 255, 255, 255))
            tc = hexc("#111111")
        elif style == "comic":
            im = outline(rounded((w, h), 10, (255, 255, 255, 255)), (0, 0, 0, 255), 5)
            tc = hexc("#000000")
        elif style == "riso":
            im = rounded((w, h), 31, (0, 0, 0, 0), hexc(p["t"]), 4)
            tc = hexc(p["t"])
        elif style == "square":
            im = rounded((w, h), 0, hexc(p["acc"]))
            tc = (255, 255, 255, 255)
        elif style == "sticker":
            im = outline(rounded((w, h), 31, hexc(p["stickers"][i % 3])), (17, 17, 17, 255), 4)
            tc = (255, 255, 255, 255)
        elif style == "glass":
            im = rounded((w, h), 31, (255, 255, 255, 60), (255, 255, 255, 160), 2)
            tc = (255, 255, 255, 255)
        elif style == "tape":
            im = rounded((w, h), 2, hexc("#f5e663", 235))
            tc = hexc("#111111")
        elif style == "pixel":
            im = rounded((w, h), 0, hexc(p["acc"]))
            tc = hexc(p["bg"])
        else:
            im = rounded((w, h), 31, (255, 255, 255, 255))
            tc = hexc("#111111")
        d = ImageDraw.Draw(im)
        d.text((im.width // 2, im.height // 2 + 1), t, font=f, fill=tc, anchor="mm")
        if style == "tape":
            im = im.rotate(r.uniform(-4, 4), expand=True, resample=Image.BICUBIC)
        items.append(im)
    gap = 16
    total = sum(i.width for i in items) + gap * (len(items) - 1)
    if total > max_w:  # stack two rows if it doesn't fit
        rows = [items[:2], items[2:]] if len(items) == 3 else [[it] for it in items]
    else:
        rows = [items]
    rws = []
    for row in rows:
        if not row:
            continue
        tw = sum(i.width for i in row) + gap * (len(row) - 1)
        rh = max(i.height for i in row)
        im = Image.new("RGBA", (tw, rh), (0, 0, 0, 0))
        x = 0
        for it in row:
            im.alpha_composite(it, (x, (rh - it.height) // 2))
            x += it.width + gap
        rws.append(im)
    out = Image.new("RGBA", (max(i.width for i in rws), sum(i.height for i in rws) + 12 * (len(rws) - 1)), (0, 0, 0, 0))
    y = 0
    for im in rws:
        out.alpha_composite(im, ((out.width - im.width) // 2, y))
        y += im.height + 12
    return out


def points_block(th, p, points, max_w, r):
    light = th["light"]
    tc = hexc(p.get("ink", "#111111")) if light else (255, 255, 255, 255)
    acc = hexc(p["acc"])
    f = font("Kanit-SemiBoldItalic.ttf", 50)
    fn = font(th["f_main"] if th["f_main"] not in ("Monoton-Regular.ttf",) else "Bungee-Regular.ttf", 46)
    rows = []
    for i, t in enumerate(points[:3]):
        ff = font("Kanit-SemiBoldItalic.ttf", 54)
        words, ln, lines = t.split(), "", []
        for wd in words:
            if ff.getlength((ln + " " + wd).strip()) <= max_w - 180:
                ln = (ln + " " + wd).strip()
            else:
                lines.append(ln)
                ln = wd
        lines.append(ln)
        t = "\n".join(lines[:2]) if len(lines) <= 2 else "\n".join([lines[0], " ".join(lines[1:])])
        badge = Image.new("RGBA", (96, 96), (0, 0, 0, 0))
        bd = ImageDraw.Draw(badge)
        if th["chip"] in ("square", "pixel"):
            bd.rectangle([4, 4, 92, 92], fill=acc)
        else:
            bd.ellipse([4, 4, 92, 92], fill=acc, outline=(0, 0, 0, 255) if light else None, width=4 if light else 0)
        num_c = (255, 255, 255, 255) if sum(acc[:3]) < 420 else (17, 17, 17, 255)
        bd.text((48, 50), str(i + 1), font=fn, fill=num_c, anchor="mm")
        txt = mtext_img(t, ff, tc)
        if not light:
            txt = drop_shadow(txt, (0, 0, 0, 150), (0, 4), 6)
        row = Image.new("RGBA", (96 + 28 + txt.width, max(96, txt.height)), (0, 0, 0, 0))
        row.alpha_composite(badge, (0, (row.height - 96) // 2))
        row.alpha_composite(txt, (124, (row.height - txt.height) // 2))
        rows.append(row)
    panel_w = max_w
    gap = 40
    ph = sum(r_.height for r_ in rows) + gap * (len(rows) - 1) + 80
    panel = Image.new("RGBA", (panel_w, ph), (0, 0, 0, 0))
    if light:
        bgp = rounded((panel_w, ph), 30, (255, 255, 255, 215), (0, 0, 0, 255) if th["fx"] in ("comic", "riso") else None, 5 if th["fx"] in ("comic", "riso") else 0)
    else:
        bgp = rounded((panel_w, ph), 30, (0, 0, 0, 120), (255, 255, 255, 70), 2)
    panel.alpha_composite(bgp)
    y = 40
    for row in rows:
        panel.alpha_composite(row, (44, y))
        y += row.height + gap
    return panel


def cta_bar(th, p, text):
    f = font("Kanit-BlackItalic.ttf", 46)
    tw = int(f.getlength(text.upper()))
    light = th["light"]
    acc = hexc(p["acc"])
    if th["fx"] in ("race",):
        bgc, tc = (255, 255, 255, 255), (17, 17, 17, 255)
    elif light:
        bgc, tc = hexc(p.get("ink", "#111111")), hexc(p.get("bg", p.get("paper", "#ffffff"))) if ("bg" in p or "paper" in p) else (255, 255, 255, 255)
    else:
        bgc = acc
        tc = (17, 17, 17, 255) if sum(acc[:3]) > 420 else (255, 255, 255, 255)
    bar = rounded((tw + 175, 96), 48 if th["chip"] not in ("square", "pixel") else 0, bgc)
    d = ImageDraw.Draw(bar)
    d.text((40, 48), text.upper(), font=f, fill=tc, anchor="lm")
    ax = tw + 95
    d.polygon([(ax, 30), (ax + 38, 48), (ax, 66)], fill=tc)
    d.rectangle([ax - 26, 44, ax, 52], fill=tc)
    if th["fx"] in ("comic",):
        bar = outline(bar, (0, 0, 0, 255), 5)
    return drop_shadow(bar, (0, 0, 0, 110), (0, 8), 10)


def kicker_tag(th, p, text):
    f = font("Kanit-SemiBoldItalic.ttf", 36)
    tw = int(f.getlength(text.upper()))
    light = th["light"]
    ink = hexc(p.get("ink", "#111111"))
    if light:
        im = rounded((tw + 50, 64), 32 if th["chip"] not in ("square",) else 0, ink)
        tc = (255, 255, 255, 255)
    else:
        im = rounded((tw + 50, 64), 32, (0, 0, 0, 110), (255, 255, 255, 200), 2)
        tc = (255, 255, 255, 255)
    ImageDraw.Draw(im).text((im.width // 2, 33), text.upper(), font=f, fill=tc, anchor="mm")
    return im


# ---------------------------------------------------------------- compose
def render(spec, spec_dir):
    th_name = spec["theme"]
    th = THEMES[th_name]
    seed = int(hashlib.md5(spec.get("seed", th_name).encode()).hexdigest()[:8], 16)
    r = random.Random(seed)
    pi = spec.get("palette")
    p = th["palettes"][pi if pi is not None else seed % len(th["palettes"])]
    c = Image.new("RGBA", (W, H), (0, 0, 0, 255))
    th["bg"](c, p, r)

    top = 160 if th_name == "magazine" else 70
    if th_name in ("arcade", "race_day"):
        top = 115
    k = kicker_tag(th, p, spec.get("kicker", "LIVELICA"))
    paste(c, k, ((W - k.width) // 2, top))
    y = top + k.height + 10

    product = spec.get("kind") == "product"
    hl, m = headline(th, p, spec["lines"], W - 90, 440 if product else 520, r, small=product)
    y += 34
    paste(c, hl, ((W - hl.width) // 2, y - m))
    y += hl.height - 2 * m + 40

    bottom_reserved = 290
    if product and spec.get("cutout"):
        cut = Image.open(spec_dir / spec["cutout"]).convert("RGBA")
        chips = chip_row(th, p, spec.get("chips", []), W - 100, r)
        ch_h = chips.height + 24 if chips else 0
        avail_h = H - bottom_reserved - y - ch_h
        ph = photo_layer(th, p, cut, W * 0.84, max(250, avail_h - 20), r)
        py = y + max(0, (avail_h - ph.height) // 2)
        paste(c, ph, ((W - ph.width) // 2, py))
        if chips:
            paste(c, chips, ((W - chips.width) // 2, H - bottom_reserved - chips.height + 10))
    elif spec.get("points"):
        pb = points_block(th, p, spec["points"], W - 110, r)
        avail = H - bottom_reserved - y
        if pb.height > avail:
            s = avail / pb.height
            pb = pb.resize((int(pb.width * s), int(pb.height * s)), Image.LANCZOS)
        paste(c, pb, ((W - pb.width) // 2, y + max(10, (avail - pb.height) // 3)))

    cta = cta_bar(th, p, spec.get("cta", "LIVELICA.COM"))
    cy = H - 250
    paste(c, cta, ((W - cta.width) // 2, cy))
    lg = logo(on_light=th["light"] and th_name not in ("race_day",), width=270, ink=hexc(p.get("ink", "#111111")))
    ly = H - lg.height - (60 if th_name not in ("magazine", "bauhaus") else 70)
    if not th["light"]:
        lg = drop_shadow(lg, (0, 0, 0, 160), (0, 4), 8)
    paste(c, lg, ((W - lg.width) // 2, ly))
    return c.convert("RGB")


# ---------------------------------------------------------------- theme rotation
def used_themes():
    """theme -> last date used, from the pinterest posts recorded in the media manifests."""
    out = {}
    try:
        res = subprocess.run([sys.executable, str(HERE / "media.py"), "list"], capture_output=True, text=True, check=True)
    except Exception:
        return out
    for line in res.stdout.splitlines():
        try:
            m = json.loads(line)
        except ValueError:
            continue
        for post in m.get("posts", []):
            t = post.get("theme")
            if post.get("network") == "pinterest" and t:
                t = t.split("/")[0]
                out[t] = max(out.get(t, ""), post.get("date", ""))
    return out


def pick(date, n=2):
    used = used_themes()
    rnd = random.Random(date)
    names = list(THEMES)
    rnd.shuffle(names)
    names.sort(key=lambda t: used.get(t, ""))  # never used first, then oldest
    return names[:n]


def cutout(src, dst):
    from rembg import new_session, remove
    cut = remove(Image.open(src).convert("RGB"), session=new_session("isnet-general-use"))
    alpha = cut.getchannel("A").point(lambda v: 0 if v < 40 else v)
    cut.putalpha(alpha)
    cut = cut.crop(alpha.point(lambda v: 255 if v >= 128 else 0).getbbox())
    cut.save(dst)


def main():
    cmd = sys.argv[1]
    if cmd == "themes":
        print("\n".join(THEMES))
    elif cmd == "pick":
        print("\n".join(pick(sys.argv[2], int(sys.argv[3]) if len(sys.argv) > 3 else 2)))
    elif cmd == "cutout":
        cutout(sys.argv[2], sys.argv[3])
    elif cmd == "render":
        sp = Path(sys.argv[2])
        spec = json.loads(sp.read_text(encoding="utf-8"))
        out = Path(sys.argv[3])
        out.parent.mkdir(parents=True, exist_ok=True)
        render(spec, sp.parent).save(out, quality=92)
        print("wrote", out)
    else:
        sys.exit(__doc__)


if __name__ == "__main__":
    main()
