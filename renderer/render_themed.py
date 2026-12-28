"""LiveLica themed hero post: the real product photo, cut out, on one of several rotating looks.

Usage:
  python render_themed.py hero.json out_dir/ [--theme NAME | --date YYYY-MM-DD] [--photo product.jpg]

hero.json (same as render_hero.py; "background" fields are ignored here):
{
  "photo": "product.jpg",                 # real product photo (or pass --photo)
  "lines": [{"text": "READY TO", "style": "white"},
            {"text": "RACE", "style": "accent"},
            {"text": "THIS SEASON?", "style": "white"}],
  "product": "EHS Short Track Boots",
  "tag": "SHORT TRACK"                    # optional small kicker some themes show (product type)
}
Without --theme the theme is picked from the date (Asia/Kolkata today by default), so the look
changes every day and the same theme never runs two days in a row. `--list` prints the rotation.

Every theme keeps the owner's layout rules: headline at the top with exactly one big accent word,
the real product photo (never AI), the real LiveLica logo bottom left, product name bottom right,
headline never over the product.
Writes post.jpg (1080x1350) and story.jpg (1080x1920, used by render_hero_video.py).
"""
import argparse
import datetime as dt
import json
import math
import random
from pathlib import Path

from PIL import Image, ImageChops, ImageDraw, ImageFilter, ImageFont

HERE = Path(__file__).resolve().parent
FONTS = HERE / "fonts"
LOGO = HERE / "assets" / "livelica-logo-white.png"
RED = (228, 0, 43)
NAVY = (8, 16, 40)
WHITE = (255, 255, 255)


def font(name, size):
    f = ImageFont.truetype(str(FONTS / name), size)
    if name.startswith("SpaceGrotesk"):
        try:
            f.set_variation_by_name("Bold")
        except Exception:
            pass
    return f


# ---------------------------------------------------------------- helpers
def vgrad(W, H, stops):
    """Vertical gradient. stops: list of (t, (r,g,b))."""
    col = Image.new("RGB", (1, H))
    for y in range(H):
        t = y / max(1, H - 1)
        for (t0, c0), (t1, c1) in zip(stops, stops[1:]):
            if t0 <= t <= t1:
                k = (t - t0) / max(1e-6, t1 - t0)
                col.putpixel((0, y), tuple(int(a + (b - a) * k) for a, b in zip(c0, c1)))
                break
    return col.resize((W, H)).convert("RGBA")


def glow(W, H, box, color, blur, strength=1.0):
    m = Image.new("L", (W, H), 0)
    ImageDraw.Draw(m).ellipse(box, fill=int(255 * strength))
    m = m.filter(ImageFilter.GaussianBlur(blur))
    layer = Image.new("RGBA", (W, H), color + (255,))
    layer.putalpha(m)
    return layer


def recolor_logo(logo, white_to):
    """Logo is white LIVE + red LICA; for light backgrounds turn the white part into white_to."""
    px = logo.load()
    out = logo.copy()
    po = out.load()
    for y in range(logo.height):
        for x in range(logo.width):
            r, g, b, a = px[x, y]
            if a and r > 200 and g > 200 and b > 200:
                po[x, y] = white_to + (a,)
    return out


def outline(cut, width, color):
    """Sticker style outline around the cutout."""
    a = cut.getchannel("A").point(lambda v: 255 if v > 100 else 0)
    big = a.filter(ImageFilter.MaxFilter(width * 2 + 1)).filter(ImageFilter.GaussianBlur(1.2))
    pad = Image.new("RGBA", cut.size, color + (0,))
    pad.putalpha(big)
    pad.alpha_composite(cut)
    return pad


def get_cutout(photo, cache):
    if cache.exists() and cache.stat().st_mtime >= photo.stat().st_mtime:
        return Image.open(cache).convert("RGBA")
    from rembg import new_session, remove
    cut = remove(Image.open(photo).convert("RGB"), session=new_session("isnet-general-use"))
    alpha = cut.getchannel("A").point(lambda v: 0 if v < 40 else v)
    cut.putalpha(alpha)
    cut = cut.crop(alpha.point(lambda v: 255 if v >= 128 else 0).getbbox())
    cut.save(cache)
    return cut


def lift(cut, amount=1.25):
    """Brighten very dark products a little so black boots read on dark themes."""
    rgb = cut.convert("RGB").point(lambda v: min(255, int(v * amount + 6)))
    out = rgb.convert("RGBA")
    out.putalpha(cut.getchannel("A"))
    return out


def fit(d, fname, text, max_w, size, min_size=30):
    while size > min_size:
        f = font(fname, size)
        if d.textlength(text, font=f) <= max_w:
            return f
        size -= 3
    return font(fname, min_size)


# ---------------------------------------------------------------- themes
# Each theme: dict with fonts/colours plus bg(W,H,rng) and optional deco/product hooks.

def bg_classic(W, H, rng):
    bg = Image.new("RGBA", (W, H), (6, 12, 28, 255))
    bg.alpha_composite(glow(W, H, [W * .05, H * .38, W * .95, H * .98], (30, 80, 140), W // 6, .75))
    return bg


def bg_pop(W, H, rng):
    bg = Image.new("RGBA", (W, H), RED + (255,))
    d = ImageDraw.Draw(bg)
    # halftone dots growing toward the bottom right
    step = 34
    for y in range(0, H + step, step):
        for x in range(0, W + step, step):
            t = (x / W + y / H) / 2
            r = 2 + 11 * t ** 1.6
            ox = step / 2 if (y // step) % 2 else 0
            d.ellipse([x + ox - r, y - r, x + ox + r, y + r], fill=(196, 0, 36, 255))
    # navy burst behind the product
    cx, cy, n = W / 2, H * .64, 18
    R1, R2 = W * .52, W * .40
    pts = []
    for i in range(n * 2):
        ang = math.pi * i / n
        R = R1 if i % 2 == 0 else R2
        pts.append((cx + R * math.cos(ang), cy + R * math.sin(ang) * .82))
    d.polygon(pts, fill=NAVY + (255,))
    return bg


def bg_swiss(W, H, rng):
    bg = Image.new("RGBA", (W, H), (244, 242, 237, 255))
    d = ImageDraw.Draw(bg)
    for i in range(1, 6):
        x = int(W * i / 6)
        d.line([x, 0, x, H], fill=(225, 222, 214, 255), width=2)
    # red block bottom and a navy column
    d.rectangle([0, int(H * .80), W, H], fill=NAVY + (255,))
    d.rectangle([int(W * 5 / 6), int(H * .80) - 18, W, int(H * .80)], fill=RED + (255,))
    return bg


def bg_neon(W, H, rng):
    bg = Image.new("RGBA", (W, H), (10, 6, 22, 255))
    bg.alpha_composite(glow(W, H, [-W * .3, H * .30, W * .7, H * 1.0], (255, 0, 140), W // 5, .55))
    bg.alpha_composite(glow(W, H, [W * .35, H * .25, W * 1.3, H * .95], (0, 200, 255), W // 5, .50))
    ring = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    rd = ImageDraw.Draw(ring)
    cx, cy, r = W / 2, H * .63, W * .40
    rd.ellipse([cx - r, cy - r * .9, cx + r, cy + r * .9], outline=(255, 60, 200, 255), width=10)
    bg.alpha_composite(ring.filter(ImageFilter.GaussianBlur(14)))
    bg.alpha_composite(ring)
    # floor grid
    d = ImageDraw.Draw(bg)
    hz = int(H * .86)
    for i in range(-12, 13):
        d.line([W / 2 + i * 40, hz, W / 2 + i * 180, H], fill=(0, 200, 255, 90), width=2)
    for k in range(6):
        y = hz + int((H - hz) * (k / 6) ** 1.7)
        d.line([0, y, W, y], fill=(0, 200, 255, 90), width=2)
    return bg


def bg_split(W, H, rng):
    bg = Image.new("RGBA", (W, H), NAVY + (255,))
    d = ImageDraw.Draw(bg)
    d.polygon([(0, H * .70), (W, H * .40), (W, H), (0, H)], fill=RED + (255,))
    d.polygon([(0, H * .74), (W, H * .44), (W, H * .46), (0, H * .76)], fill=WHITE + (255,))
    # speed stripes top right
    for i in range(5):
        y = H * .30 + i * 26
        d.line([W * .62 + i * 30, y, W + 40, y - 120], fill=(255, 255, 255, 40), width=10)
    return bg


def bg_retro(W, H, rng):
    bg = vgrad(W, H, [(0, (40, 10, 70)), (.45, (220, 40, 110)), (.72, (255, 150, 60)), (1, (255, 200, 90))])
    d = ImageDraw.Draw(bg)
    # striped sun
    cx, cy, r = W / 2, H * .62, W * .36
    sun = Image.new("L", (W, H), 0)
    sd = ImageDraw.Draw(sun)
    sd.ellipse([cx - r, cy - r, cx + r, cy + r], fill=255)
    for k in range(7):
        y = cy + r * (0.05 + k * 0.14)
        sd.rectangle([0, y, W, y + 6 + k * 3], fill=0)
    sun_c = vgrad(W, H, [(0, (255, 240, 120)), (.6, (255, 120, 80)), (1, (255, 60, 120))])
    sun_c.putalpha(sun)
    bg.alpha_composite(sun_c)
    hz = int(H * .82)
    d.rectangle([0, hz, W, H], fill=(30, 8, 60, 255))
    for i in range(-14, 15):
        d.line([W / 2 + i * 30, hz, W / 2 + i * 170, H], fill=(255, 80, 200, 200), width=3)
    for k in range(7):
        y = hz + int((H - hz) * (k / 7) ** 1.8)
        d.line([0, y, W, y], fill=(255, 80, 200, 200), width=3)
    return bg


def bg_blueprint(W, H, rng):
    bg = Image.new("RGBA", (W, H), (14, 58, 128, 255))
    d = ImageDraw.Draw(bg)
    for x in range(0, W, 30):
        d.line([x, 0, x, H], fill=(255, 255, 255, 22 if x % 150 else 50), width=1)
    for y in range(0, H, 30):
        d.line([0, y, W, y], fill=(255, 255, 255, 22 if y % 150 else 50), width=1)
    bg.alpha_composite(glow(W, H, [W * .1, H * .40, W * .9, H * .95], (60, 140, 230), W // 6, .6))
    return bg


THEMES = {
    "classic": dict(bg=bg_classic, head="Kanit-BlackItalic.ttf", label="Kanit-SemiBoldItalic.ttf",
                    white=WHITE, accent=RED, accent_stroke=WHITE, logo="white", shadow=True, lift=1.0),
    "pop": dict(bg=bg_pop, head="Bungee-Regular.ttf", label="Bungee-Regular.ttf",
                white=WHITE, accent=(255, 214, 0), accent_band=NAVY, logo="navyband", sticker=WHITE,
                drop=(8, 16, 40), lift=1.3, tilt=-4),
    "swiss": dict(bg=bg_swiss, head="ArchivoBlack-Regular.ttf", label="SpaceGrotesk-Variable.ttf",
                  white=NAVY, accent=RED, logo="white", align="left", kicker=True, lift=1.0,
                  floor_shadow=True, label_color=WHITE),
    "neon": dict(bg=bg_neon, head="RubikMonoOne-Regular.ttf", label="SpaceGrotesk-Variable.ttf",
                 white=WHITE, accent=(255, 60, 200), neon=True, logo="white", lift=1.45, rim=(0, 220, 255), band=(10, 6, 22)),
    "split": dict(bg=bg_split, head="Anton-Regular.ttf", label="SpaceGrotesk-Variable.ttf",
                  white=WHITE, accent=RED, accent_stroke=WHITE, logo="white", shadow=True, lift=1.35,
                  sticker=WHITE, sticker_w=6, scale_up=1.12, band=NAVY),
    "retro": dict(bg=bg_retro, head="BowlbyOneSC-Regular.ttf", label="BowlbyOneSC-Regular.ttf",
                  white=WHITE, accent=(255, 230, 60), drop=(60, 10, 90), logo="white", lift=1.4,
                  sticker=WHITE, sticker_w=7, band=(30, 8, 60)),
    "blueprint": dict(bg=bg_blueprint, head="SpaceGrotesk-Variable.ttf", label="SpaceGrotesk-Variable.ttf",
                      white=WHITE, accent=WHITE, accent_pill=RED, logo="white", lift=1.35,
                      callouts=True, kicker=True, band=(8, 30, 72)),
}
ROTATION = ["pop", "swiss", "neon", "split", "retro", "blueprint", "classic"]


def theme_for(date):
    return ROTATION[date.toordinal() % len(ROTATION)]


# ---------------------------------------------------------------- headline
def draw_headline(img, T, lines, W, top_y, align):
    """Draws the headline; returns the y just below it."""
    d = ImageDraw.Draw(img)
    margin = 70
    y = top_y
    for ln in lines:
        accent = ln.get("style") == "accent"
        text = ln["text"]
        size = int(W * (0.22 if accent else 0.095))
        if T["head"].startswith("Anton"):
            size = int(size * 1.25)
        if T["head"].startswith(("Rubik", "Bungee")):
            size = int(size * 0.86)
        f = fit(d, T["head"], text, W - 2 * margin - (60 if T.get("accent_pill") and accent else 0), size)
        bb = d.textbbox((0, 0), text, font=f, anchor="la")
        tw, th = bb[2] - bb[0], bb[3] - bb[1]
        x = margin if align == "left" else (W - tw) // 2
        y0 = y - bb[1]
        color = (T["accent"] if accent else T["white"]) + (255,)
        layer = Image.new("RGBA", img.size, (0, 0, 0, 0))
        ld = ImageDraw.Draw(layer)
        if accent and T.get("accent_band"):
            pad = 26
            ld.rectangle([x - pad, y - pad * .6, x + tw + pad, y + th + pad * .6], fill=T["accent_band"] + (255,))
        if accent and T.get("accent_pill"):
            pad = 34
            ld.rounded_rectangle([x - pad, y - pad * .55, x + tw + pad, y + th + pad * .55],
                                 radius=int(th * .35), fill=T["accent_pill"] + (255,))
        if T.get("drop"):
            ld.text((x + 9, y0 + 9), text, font=f, fill=T["drop"] + (255,))
        if T.get("neon"):
            g = Image.new("RGBA", img.size, (0, 0, 0, 0))
            ImageDraw.Draw(g).text((x, y0), text, font=f, fill=color, stroke_width=4, stroke_fill=color)
            layer.alpha_composite(g.filter(ImageFilter.GaussianBlur(18)))
            layer.alpha_composite(g.filter(ImageFilter.GaussianBlur(6)))
        if T.get("shadow"):
            s = Image.new("RGBA", img.size, (0, 0, 0, 0))
            ImageDraw.Draw(s).text((x, y0 + 6), text, font=f, fill=(0, 0, 0, 150))
            layer.alpha_composite(s.filter(ImageFilter.GaussianBlur(12)))
        stroke = 3 if (accent and T.get("accent_stroke")) else 0
        ImageDraw.Draw(layer).text((x, y0), text, font=f, fill=color, stroke_width=stroke,
                                   stroke_fill=(T.get("accent_stroke") or WHITE) + (255,))
        if T.get("tilt") and accent:
            layer = layer.rotate(T["tilt"], resample=Image.BICUBIC, center=(W / 2, y + th / 2))
        img.alpha_composite(layer)
        y += th + int(W * (0.045 if (T.get("accent_band") or T.get("accent_pill")) and accent else 0.03))
        if T.get("accent_band") and accent or T.get("accent_pill") and accent:
            y += 14
    return y


# ---------------------------------------------------------------- compose
def compose(cut, spec, T, W, H, top_y):
    rng = random.Random(42)
    img = T["bg"](W, H, rng)
    align = T.get("align", "center")
    margin = 70

    # small kicker above the headline
    if T.get("kicker"):
        d = ImageDraw.Draw(img)
        kf = font(T["label"], int(W * .028))
        tag = (spec.get("tag") or "LIVELICA").upper()
        kc = RED if T["white"] == NAVY else WHITE
        kx = margin if align == "left" else W // 2
        d.rectangle([kx - (0 if align == "left" else 40), top_y - 50, kx + (40 if align == "left" else 40),
                     top_y - 44], fill=RED + (255,))
        d.text((kx if align == "left" else W // 2, top_y - 30), f"{tag}  /  {dt.date.today():%Y}",
               font=kf, fill=kc + (255,), anchor="lm" if align == "left" else "mm")
        top_y += 20

    head_bottom = draw_headline(img, T, spec["lines"], W, top_y, align)

    # footer zone
    logo = Image.open(LOGO).convert("RGBA")
    lw = int(W * .34)
    logo = logo.resize((lw, int(logo.height * lw / logo.width)), Image.LANCZOS)
    ly = H - logo.height - 60
    footer_top = ly - 40

    # product fits between headline and footer
    c = lift(cut, T.get("lift", 1.0))
    box_top = head_bottom + int(H * .03)
    box_h = footer_top - box_top - (int(H * .05) if T.get("floor_shadow") else 0)
    box_w = W * (.82 if not T.get("callouts") else .70)
    s = min(box_w / c.width, box_h / c.height) * T.get("scale_up", 1.0)
    s = min(s, box_h / c.height)
    c = c.resize((int(c.width * s), int(c.height * s)), Image.LANCZOS)
    if T.get("sticker"):
        c = outline(c, T.get("sticker_w", 10), T["sticker"])
    px = (W - c.width) // 2
    py = box_top + (box_h - c.height) // 2 + int(box_h * .04)
    py = min(py, footer_top - c.height)

    # contact shadow
    sh = Image.new("L", (W, H), 0)
    ImageDraw.Draw(sh).ellipse([px + c.width * .1, py + c.height - 18, px + c.width * .9, py + c.height + 22],
                               fill=170)
    img.paste((0, 0, 0), (0, 0), sh.filter(ImageFilter.GaussianBlur(16)))
    if T.get("drop") and T.get("sticker"):
        dshadow = Image.new("RGBA", c.size, T["drop"] + (0,))
        dshadow.putalpha(c.getchannel("A"))
        img.alpha_composite(dshadow, (px + 16, py + 16))
    if T.get("rim"):
        rim = Image.new("RGBA", c.size, T["rim"] + (0,))
        rim.putalpha(c.getchannel("A").filter(ImageFilter.MaxFilter(9)).filter(ImageFilter.GaussianBlur(10)))
        img.alpha_composite(rim, (px, py))
    img.alpha_composite(c, (px, py))

    if T.get("callouts"):
        d = ImageDraw.Draw(img)
        lf = font(T["label"], int(W * .024))
        wc = (255, 255, 255, 230)
        # dimension line under the product
        yb = py + c.height + 22
        d.line([px, yb, px + c.width, yb], fill=wc, width=2)
        for xx in (px, px + c.width):
            d.line([xx, yb - 12, xx, yb + 12], fill=wc, width=2)
        # corner brackets around the product
        L = 40
        for (cx, cy, sx, sy) in [(px - 20, py - 20, 1, 1), (px + c.width + 20, py - 20, -1, 1),
                                 (px - 20, py + c.height + 4, 1, -1), (px + c.width + 20, py + c.height + 4, -1, -1)]:
            d.line([cx, cy, cx + sx * L, cy], fill=wc, width=3)
            d.line([cx, cy, cx, cy + sy * L], fill=wc, width=3)
        d.text((W - margin, py - 34), "FIG. 01", font=lf, fill=wc, anchor="rs")

    # logo bottom left
    lmode = T.get("logo", "white")
    band = T.get("band") or (NAVY if lmode == "navyband" else None)
    if band:
        # solid footer band so the red half of the logo never sits on red or a busy grid
        fade = Image.new("RGBA", (W, 60), band + (0,))
        fade.putalpha(Image.linear_gradient("L").rotate(180).resize((W, 60)).point(lambda v: 255 - v))
        img.alpha_composite(fade, (0, ly - 90))
        ImageDraw.Draw(img).rectangle([0, ly - 30, W, H], fill=band + (255,))
    shadow_needed = not band and T["white"] != NAVY
    if shadow_needed:
        shl = Image.new("RGBA", img.size, (0, 0, 0, 0))
        blk = Image.new("RGBA", logo.size, (0, 0, 0, 160))
        blk.putalpha(logo.getchannel("A").point(lambda a: a * 160 // 255))
        shl.paste(blk, (56, ly + 4), blk)
        img.alpha_composite(shl.filter(ImageFilter.GaussianBlur(8)))
    img.alpha_composite(logo, (56, ly))

    # product name bottom right
    if spec.get("product"):
        d = ImageDraw.Draw(img)
        name = spec["product"].upper()
        pf = fit(d, T["label"], name, W - lw - 56 - 56 - 40, int(W * .03), 18)
        col = T.get("label_color") or WHITE
        d.text((W - 56, ly + logo.height // 2), name, font=pf, fill=col + (240,), anchor="rm")
    return img.convert("RGB")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("spec", nargs="?")
    ap.add_argument("out", nargs="?")
    ap.add_argument("--theme")
    ap.add_argument("--date", help="YYYY-MM-DD; picks the theme for that day")
    ap.add_argument("--photo")
    ap.add_argument("--list", action="store_true")
    a = ap.parse_args()
    today = dt.datetime.now(dt.timezone(dt.timedelta(hours=5, minutes=30))).date()
    if a.list:
        for i in range(7):
            day = today + dt.timedelta(days=i)
            print(day, theme_for(day))
        return
    day = dt.date.fromisoformat(a.date) if a.date else today
    name = a.theme or theme_for(day)
    T = THEMES[name]
    spec_path, out = Path(a.spec), Path(a.out)
    spec = json.loads(spec_path.read_text(encoding="utf-8"))
    photo = Path(a.photo) if a.photo else spec_path.parent / spec.get("photo", "product.jpg")
    cut = get_cutout(photo, photo.with_name(photo.stem + "_cutout.png"))
    out.mkdir(parents=True, exist_ok=True)
    compose(cut, spec, T, 1080, 1350, 80).save(out / "post.jpg", quality=93)
    compose(cut, spec, T, 1080, 1920, 230).save(out / "story.jpg", quality=93)
    (out / "theme.txt").write_text(name + "\n")
    print("theme", name, "wrote", out / "post.jpg", out / "story.jpg")


if __name__ == "__main__":
    main()
