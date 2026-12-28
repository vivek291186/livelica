"""Rotating visual themes for the long YouTube video renderer (make_video.py).

Ten bold looks, one per day: the theme comes from the publish date, so the channel gets a new
look every day and the same theme never runs two days in a row (a full cycle is ten days).

  python video_themes.py              # list the rotation
  python video_themes.py 2026-12-30   # theme for a date

Each theme sets a background painter, fonts, colours, a headline effect, the bullet marker, an
optional panel behind text (for busy backgrounds) and the frame around article diagrams.
Article diagrams keep their own dark background, so they sit on a framed card in every theme.
"""
import datetime as dt
import math
import random
import sys
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter, ImageFont

FONTS = Path(__file__).resolve().parent / "fonts"
_cache = {}


def F(name, size, weight=None):
    key = (name, size, weight)
    if key not in _cache:
        try:
            f = ImageFont.truetype(str(FONTS / name), size)
            if weight:
                try:
                    f.set_variation_by_axes([weight])
                except Exception:
                    pass
        except OSError:
            f = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", size)
        _cache[key] = f
    return _cache[key]


def rgba(c, a=255):
    return tuple(c[:3]) + (a,)


def vgrad(w, h, top, bottom, angle=False):
    g = Image.new("RGBA", (w, h))
    d = ImageDraw.Draw(g)
    for y in range(h):
        t = y / max(1, h - 1)
        d.line([(0, y), (w, y)], fill=tuple(int(top[i] + (bottom[i] - top[i]) * t) for i in range(3)) + (255,))
    return g


def overlay(img, draw_fn, blur=0):
    layer = Image.new("RGBA", img.size, (0, 0, 0, 0))
    draw_fn(ImageDraw.Draw(layer), layer)
    if blur:
        layer = layer.filter(ImageFilter.GaussianBlur(blur))
    img.alpha_composite(layer)


def noise(img, amount=14, seed=0):
    rnd = random.Random(seed)
    w, h = img.size
    n = Image.effect_noise((w // 2, h // 2), 40).resize((w, h)).convert("L")
    tint = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    tint.putalpha(n.point(lambda v: int(abs(v - 128) / 128 * amount)))
    img.alpha_composite(tint)
    rnd.random()


# ------------------------------------------------------------------ backgrounds (w, h, rng) -> RGBA
def bg_neon(w, h, r):
    img = vgrad(w, h, (14, 6, 42), (58, 8, 82))
    s = w / 1920
    hy = int(h * 0.62)
    overlay(img, lambda d, l: d.ellipse([w / 2 - 420 * s, hy - 420 * s, w / 2 + 420 * s, hy + 300 * s],
                                        fill=(0, 230, 255, 70)), blur=90 * s)

    def grid(d, l):
        for i in range(1, 18):
            y = hy + int((i / 17) ** 2 * (h - hy))
            d.line([(0, y), (w, y)], fill=(255, 60, 200, 150), width=max(1, int(2 * s)))
        for i in range(-16, 17):
            d.line([(w / 2 + i * 30 * s, hy), (w / 2 + i * 260 * s, h)], fill=(255, 60, 200, 150), width=max(1, int(2 * s)))
        for _ in range(110):
            x, y, z = r.randint(0, w), r.randint(0, hy - 30), r.choice([1, 2, 2, 3])
            d.ellipse([x, y, x + z, y + z], fill=(255, 255, 255, r.randint(90, 230)))
    overlay(img, grid)
    return img


def bg_sunset(w, h, r):
    img = vgrad(w, h, (255, 138, 64), (92, 18, 112))
    s = w / 1920
    cx, cy, rad = int(w * 0.78), int(h * 0.56), int(300 * s)
    sun = vgrad(rad * 2, rad * 2, (255, 236, 90), (255, 70, 120))
    m = Image.new("L", (rad * 2, rad * 2), 0)
    md = ImageDraw.Draw(m)
    md.ellipse([0, 0, rad * 2, rad * 2], fill=255)
    for i in range(7):
        y = rad + int((30 + i * 38) * s)
        md.rectangle([0, y, rad * 2, y + int((6 + i * 3) * s)], fill=0)
    img.paste(sun, (cx - rad, cy - rad), m)
    hy = cy + rad - int(40 * s)

    def ground(d, l):
        d.rectangle([0, hy, w, h], fill=(42, 8, 66, 255))
        for i in range(1, 10):
            y = hy + int((i / 9) ** 1.8 * (h - hy))
            d.line([(0, y), (w, y)], fill=(255, 120, 160, 170), width=max(1, int(3 * s)))
        for i in range(-14, 15):
            d.line([(w * 0.78 + i * 40 * s, hy), (w * 0.78 + i * 300 * s, h)], fill=(255, 120, 160, 120), width=max(1, int(2 * s)))
    overlay(img, ground)
    return img


def bg_comic(w, h, r):
    img = Image.new("RGBA", (w, h), (255, 214, 0, 255))
    s = w / 1920
    cx, cy = w * 0.82, h * 0.2

    def burst(d, l):
        for k in range(36):
            a0, a1 = k * math.tau / 36, (k + 0.5) * math.tau / 36
            R = w * 1.5
            d.polygon([(cx, cy), (cx + R * math.cos(a0), cy + R * math.sin(a0)),
                       (cx + R * math.cos(a1), cy + R * math.sin(a1))], fill=(255, 236, 80, 255))
        step = int(30 * s)
        for y in range(0, h + step, step):
            for x in range(0, w + step, step):
                off = step / 2 if (y // step) % 2 else 0
                t = min(1.0, math.hypot(x - w * 0.1, y - h) / (w * 0.9))
                rr = (1 - t) * 10 * s
                if rr > 1:
                    d.ellipse([x + off - rr, y - rr, x + off + rr, y + rr], fill=(235, 40, 70, 255))
    overlay(img, burst)
    return img


def bg_riso(w, h, r):
    img = Image.new("RGBA", (w, h), (247, 239, 222, 255))
    s = w / 1920

    def blobs(d, l):
        d.ellipse([w * 0.70, -h * 0.25, w * 1.15, h * 0.55], fill=(255, 72, 150, 120))
        d.ellipse([w * 0.74, -h * 0.18, w * 1.19, h * 0.62], fill=(0, 120, 255, 70))
        d.rectangle([-40 * s, h * 0.80, w * 0.30, h + 40], fill=(0, 120, 255, 70))
        d.rectangle([-10 * s, h * 0.83, w * 0.33, h + 40], fill=(255, 72, 150, 90))
        for _ in range(26):
            x, y = r.randint(int(w * 0.55), w), r.randint(int(h * 0.55), h)
            d.text((x, y), "+", font=F("ArchivoBlack-Regular.ttf", int(36 * s)), fill=(0, 120, 255, 90))
    overlay(img, blobs)
    noise(img, 26, r.random())
    return img


def bg_glitch(w, h, r):
    img = Image.new("RGBA", (w, h), (8, 8, 14, 255))
    s = w / 1920

    def bars(d, l):
        for y in range(0, h, max(2, int(4 * s))):
            d.line([(0, y), (w, y)], fill=(255, 255, 255, 12), width=1)
        for _ in range(16):
            y, bh = r.randint(0, h), r.randint(int(4 * s), int(26 * s))
            x0 = r.choice([r.randint(int(w * 0.6), w), r.randint(-200, int(w * 0.15))])
            col = r.choice([(0, 255, 200, 70), (255, 0, 90, 70), (80, 90, 255, 70)])
            d.rectangle([x0, y, x0 + r.randint(int(120 * s), int(520 * s)), y + bh], fill=col)
    overlay(img, bars)
    return img


def bg_race(w, h, r):
    img = Image.new("RGBA", (w, h), (12, 16, 28, 255))
    s = w / 1920

    def stripes(d, l):
        for k, col in enumerate([(228, 0, 43, 255), (255, 255, 255, 255), (228, 0, 43, 255)]):
            x = w * 0.80 + k * 90 * s
            d.polygon([(x, 0), (x + 60 * s, 0), (x - h * 0.45 + 60 * s, h), (x - h * 0.45, h)], fill=col)
        c = int(26 * s)
        for i in range(0, w // c + 1):
            for j in range(2):
                if (i + j) % 2 == 0:
                    d.rectangle([i * c, j * c, i * c + c, j * c + c], fill=(255, 255, 255, 230))
        for _ in range(28):
            y = r.randint(int(80 * s), h)
            x = r.randint(int(w * 0.35), w)
            d.line([(x, y), (x + r.randint(int(80 * s), int(300 * s)), y)], fill=(255, 255, 255, 40), width=max(1, int(3 * s)))
    overlay(img, stripes)
    return img


def bg_notebook(w, h, r):
    img = Image.new("RGBA", (w, h), (253, 251, 242, 255))
    s = w / 1920

    def paper(d, l):
        g = int(48 * s)
        for x in range(0, w, g):
            d.line([(x, 0), (x, h)], fill=(120, 170, 230, 55), width=1)
        for y in range(0, h, g):
            d.line([(0, y), (w, y)], fill=(120, 170, 230, 70), width=1)
        d.line([(int(96 * s), 0), (int(96 * s), h)], fill=(235, 70, 80, 150), width=max(1, int(3 * s)))
        for _ in range(5):  # doodle squiggles in the right margin
            x, y = r.randint(int(w * 0.86), int(w * 0.95)), r.randint(int(h * 0.15), int(h * 0.8))
            pts = [(x + i * 10 * s, y + 12 * s * math.sin(i)) for i in range(10)]
            d.line(pts, fill=(60, 90, 200, 90), width=max(1, int(4 * s)))
    overlay(img, paper)
    noise(img, 10, r.random())
    return img


def bg_candy(w, h, r):
    img = vgrad(w, h, (255, 204, 232), (196, 240, 228))
    s = w / 1920

    def blobs(d, l):
        d.ellipse([w * 0.72, -h * 0.30, w * 1.20, h * 0.50], fill=(255, 140, 200, 150))
        d.ellipse([-w * 0.15, h * 0.70, w * 0.25, h * 1.35], fill=(140, 220, 255, 150))
        for _ in range(60):
            x, y = r.randint(0, w), r.randint(0, h)
            a = r.random() * math.pi
            L = 18 * s
            col = r.choice([(255, 90, 150), (90, 180, 255), (255, 200, 60), (120, 220, 150), (170, 110, 255)])
            d.line([(x, y), (x + L * math.cos(a), y + L * math.sin(a))], fill=col + (200,), width=max(2, int(7 * s)))
    overlay(img, blobs, blur=0)
    return img


def bg_ice(w, h, r):
    img = vgrad(w, h, (232, 246, 255), (176, 214, 244))
    s = w / 1920

    def rink(d, l):
        for k in range(5):  # sweeping lane arcs like a short track oval
            rad = (520 + k * 120) * s
            d.arc([w * 0.86 - rad, h * 0.55 - rad * 0.62, w * 0.86 + rad, h * 0.55 + rad * 0.62], 120, 300,
                  fill=(255, 255, 255, 130), width=max(1, int(4 * s)))
        d.arc([w * 0.86 - 760 * s, h * 0.55 - 470 * s, w * 0.86 + 760 * s, h * 0.55 + 470 * s], 120, 300,
              fill=(228, 0, 43, 85), width=max(2, int(8 * s)))
        for _ in range(90):  # blade scratches
            x, y = r.randint(0, w), r.randint(0, h)
            a = r.uniform(-0.35, 0.35)
            L = r.randint(int(40 * s), int(160 * s))
            d.line([(x, y), (x + L * math.cos(a), y + L * math.sin(a))], fill=(255, 255, 255, r.randint(60, 140)), width=1)
    overlay(img, rink)
    return img


def bg_swiss(w, h, r):
    img = Image.new("RGBA", (w, h), (241, 238, 230, 255))
    s = w / 1920

    def blocks(d, l):
        d.ellipse([w - 230 * s, -260 * s, w + 300 * s, 270 * s], fill=(16, 16, 16, 255))
        d.rectangle([0, 0, int(34 * s), h], fill=(228, 0, 43, 255))
        d.rectangle([w - 560 * s, h - 30 * s, w, h], fill=(228, 0, 43, 255))
        for i in range(5):
            d.line([(w - 150 * s + i * 26 * s, 300 * s), (w - 150 * s + i * 26 * s, 360 * s)],
                   fill=(16, 16, 16, 255), width=max(2, int(8 * s)))
    overlay(img, blocks)
    return img


THEMES = {
    "neon_night": dict(bg=bg_neon, head="Righteous-Regular.ttf", body=("SpaceGrotesk-Variable.ttf", 600),
                       fg=(255, 255, 255), accent=(0, 230, 255), accent2=(255, 60, 200), muted=(200, 190, 230),
                       fx="glow", glow=(255, 60, 200), bullet="dot", panel=(14, 6, 40, 185),
                       card=(0, 230, 255), card_shadow=(255, 60, 200), brand=(0, 230, 255)),
    "retro_sunset": dict(bg=bg_sunset, head="BowlbyOne-Regular.ttf", body=("SpaceGrotesk-Variable.ttf", 700),
                         fg=(255, 244, 214), accent=(255, 226, 70), accent2=(255, 110, 150), muted=(255, 214, 200),
                         fx="drop", drop=(70, 10, 90), drop_off=6, bullet="star", panel=(46, 10, 70, 205),
                         card=(255, 226, 70), card_shadow=(70, 10, 90), brand=(255, 226, 70), hscale=0.86),
    "comic_pop": dict(bg=bg_comic, head="Bungee-Regular.ttf", body=("SpaceGrotesk-Variable.ttf", 700),
                      fg=(18, 18, 28), accent=(230, 30, 60), accent2=(255, 255, 255), muted=(40, 40, 50),
                      fx="drop", drop=(255, 255, 255), drop_off=6, bullet="star",
                      panel=(255, 255, 255, 255), panel_border=(18, 18, 28), panel_shadow=(18, 18, 28),
                      card=(18, 18, 28), card_shadow=(230, 30, 60), brand=(18, 18, 28), hscale=0.84),
    "riso_print": dict(bg=bg_riso, head="Anton-Regular.ttf", body=("SpaceGrotesk-Variable.ttf", 700),
                       fg=(0, 72, 200), text=(30, 28, 60), accent=(255, 60, 140), accent2=(0, 120, 255),
                       muted=(70, 60, 90), fx="drop", drop=(255, 72, 150), drop_off=5, bullet="square",
                       upper=True, card=(0, 72, 200), card_shadow=(255, 72, 150), brand=(255, 60, 140), hscale=1.12),
    "glitch": dict(bg=bg_glitch, head="VT323-Regular.ttf", body=("VT323-Regular.ttf", None),
                   fg=(240, 255, 250), accent=(0, 255, 180), accent2=(255, 0, 90), muted=(150, 170, 170),
                   fx="rgb", bullet="pixel", hscale=1.55, bscale=1.32, upper=True,
                   card=(0, 255, 180), card_shadow=(255, 0, 90), brand=(0, 255, 180)),
    "race_day": dict(bg=bg_race, head="BlackOpsOne-Regular.ttf", body=("SpaceGrotesk-Variable.ttf", 700),
                     fg=(255, 255, 255), accent=(228, 0, 43), accent2=(255, 255, 255), muted=(190, 196, 210),
                     fx="shadow", bullet="chevron", panel=(12, 16, 28, 238), upper=True,
                     card=(255, 255, 255), card_shadow=(228, 0, 43), brand=(228, 0, 43), hscale=0.92),
    "marker_notebook": dict(bg=bg_notebook, head="PermanentMarker-Regular.ttf", body=("SpaceGrotesk-Variable.ttf", 700),
                            fg=(22, 32, 70), accent=(228, 40, 60), accent2=(255, 226, 60), muted=(70, 80, 110),
                            fx="highlight", highlight=(255, 226, 60, 190), bullet="arrow",
                            card=(22, 32, 70), card_shadow=(255, 226, 60), brand=(228, 40, 60)),
    "candy_pop": dict(bg=bg_candy, head="Shrikhand-Regular.ttf", body=("SpaceGrotesk-Variable.ttf", 700),
                      fg=(96, 20, 128), text=(60, 20, 90), accent=(255, 60, 140), accent2=(255, 255, 255),
                      muted=(110, 70, 130), fx="outline", stroke=(255, 255, 255), stroke_w=6,
                      bullet="dot", panel=(255, 255, 255, 190), card=(255, 60, 140), card_shadow=(96, 20, 128),
                      brand=(255, 60, 140), hscale=0.9),
    "ice_rink": dict(bg=bg_ice, head="Kanit-BlackItalic.ttf", body=("Kanit-SemiBoldItalic.ttf", None),
                     fg=(8, 16, 40), accent=(228, 0, 43), accent2=(0, 110, 220), muted=(50, 70, 110),
                     fx="none", bullet="dot", upper=True, card=(8, 16, 40), card_shadow=(228, 0, 43),
                     brand=(228, 0, 43)),
    "swiss_bold": dict(bg=bg_swiss, head="ArchivoBlack-Regular.ttf", body=("SpaceGrotesk-Variable.ttf", 600),
                       fg=(16, 16, 16), accent=(228, 0, 43), accent2=(16, 16, 16), muted=(80, 80, 80),
                       fx="none", bullet="square", card=(16, 16, 16), card_shadow=(228, 0, 43),
                       brand=(228, 0, 43), hscale=0.92),
}
# Dark and light looks alternate so consecutive days feel clearly different.
ROTATION = ["neon_night", "riso_print", "race_day", "marker_notebook", "glitch",
            "candy_pop", "retro_sunset", "ice_rink", "comic_pop", "swiss_bold"]


def theme_for(date):
    return ROTATION[date.toordinal() % len(ROTATION)]


def get(name):
    T = dict(THEMES[name])
    T["name"] = name
    T.setdefault("text", T["fg"])
    T.setdefault("hscale", 1.0)
    T.setdefault("bscale", 1.0)
    T.setdefault("upper", False)
    return T


if __name__ == "__main__":
    if len(sys.argv) > 1:
        print(theme_for(dt.date.fromisoformat(sys.argv[1])))
    else:
        today = dt.date.today()
        for k in range(len(ROTATION)):
            day = today + dt.timedelta(days=k)
            print(day.isoformat(), theme_for(day))
