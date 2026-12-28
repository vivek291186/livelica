"""LiveLica carousel renderer for Instagram and Facebook (1080x1350, 4:5).

Usage: python render_carousel.py carousel.json out_dir/

carousel.json:
{
  "date": "2026-12-29",                        # posting day: picks the theme of the day (7 themes rotate)
  "theme": "volt",                             # optional: force a theme (ice volt sunset paper grid lanes mono)
  "tag": "INLINE TRAINING",                    # small label on every slide
  "article_html": "article.html",              # optional, for diagram slides
  "slides": [
    {"type": "cover",   "title": "Exam season? Keep your speed", "sub": "90 minutes a week is enough"},
    {"type": "point",   "title": "Keep the frequency, cut the volume", "body": "Two 30 minute sessions beat one 90 minute session."},
    {"type": "diagram", "title": "What holds and what fades", "svg_index": 0},
    {"type": "quote",   "text": "Cut the session, never the sleep."},
    {"type": "photo",   "image": "img1.jpg", "title": "Product name", "sub": "One short line"},   # local file
    {"type": "cta",     "title": "Full guide with the weekly plan", "body": "Link in bio"}
  ]
}
More slide types for the rotating post formats:
    {"type": "myth", "myth": "Harder wheels are always faster.", "fact": "Only where grip is plentiful."}
    {"type": "compare", "title": "A vs B", "left": {"label": "A", "items": ["...", "..."]},
                                          "right": {"label": "B", "items": ["...", "..."]}, "caption": "optional"}
    {"type": "checklist", "title": "Before you ...", "items": ["...", "..."]}           # 3 to 5 items
    {"type": "steps", "title": "How to ... in three steps", "items": ["...", "..."]}    # 3 to 5 steps
    {"type": "quiz", "question": "...?", "options": ["...", "..."]}                     # 2 to 4 options
    {"type": "answer", "answer": "...", "body": "why"}
    {"type": "stat", "value": "84 to 86A", "label": "...", "body": "optional"}
Theme and format of the day: python render_carousel.py --plan YYYY-MM-DD
Writes slide_01.jpg, slide_02.jpg ... into out_dir.
"""
import json
import re
import sys
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter, ImageFont

W, H = 1080, 1350
M = 88  # outer margin
HERE = Path(__file__).resolve().parent

FONTS = {
    "display": "/usr/share/fonts/opentype/inter/InterDisplay-Bold.otf",
    "display_black": "/usr/share/fonts/opentype/inter/InterDisplay-ExtraBold.otf",
    "display_heavy": "/usr/share/fonts/opentype/inter/InterDisplay-Black.otf",
    "regular": "/usr/share/fonts/opentype/inter/Inter-Regular.otf",
    "medium": "/usr/share/fonts/opentype/inter/Inter-Medium.otf",
    "semibold": "/usr/share/fonts/opentype/inter/Inter-SemiBold.otf",
    "kanit_black": str(HERE / "fonts/Kanit-BlackItalic.ttf"),
    "kanit_xb": str(HERE / "fonts/Kanit-ExtraBoldItalic.ttf"),
    "kanit_sb": str(HERE / "fonts/Kanit-SemiBoldItalic.ttf"),
}
FALLBACK = "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"

# ---------------------------------------------------------------------------
# Themes. One is picked per carousel: "theme" in carousel.json, or by "date"
# (the posting day) so the feed rotates through all of them, one a day.
# Every theme keeps the same layout, margins and type sizes, so text that fits
# in one theme fits in all of them.
# ---------------------------------------------------------------------------
THEMES = {
    "ice": dict(  # the original LiveLica navy and ice blue
        bg=(11, 18, 36), bg2=(17, 28, 54), accent=(56, 189, 248), accent2=(56, 189, 248),
        text=(241, 245, 249), body=(203, 213, 225), muted=(148, 163, 184), dim=(30, 94, 130),
        on_accent=(11, 18, 36), head="display_black", title="display", motif="streaks",
        outline_num=False, marker=False, pill_fill=False),
    "volt": dict(  # black and neon lime, racing stripes, italic sports type
        bg=(10, 10, 10), bg2=(26, 26, 26), accent=(198, 255, 0), accent2=(255, 255, 255),
        text=(250, 250, 250), body=(214, 214, 214), muted=(150, 150, 150), dim=(70, 90, 0),
        on_accent=(10, 10, 10), head="kanit_black", title="kanit_xb", motif="stripes",
        outline_num=True, marker=False, pill_fill=True),
    "sunset": dict(  # violet to magenta glow with hot orange
        bg=(34, 10, 62), bg2=(112, 18, 92), accent=(255, 140, 66), accent2=(255, 214, 102),
        text=(255, 247, 240), body=(240, 214, 230), muted=(205, 170, 200), dim=(150, 70, 120),
        on_accent=(34, 10, 62), head="display_heavy", title="display", motif="glow",
        outline_num=False, marker=True, pill_fill=False),
    "paper": dict(  # editorial cream, ink black, signal red blocks
        bg=(247, 242, 233), bg2=(238, 231, 218), accent=(240, 72, 40), accent2=(17, 17, 17),
        text=(17, 17, 17), body=(52, 52, 52), muted=(110, 104, 96), dim=(232, 196, 182),
        on_accent=(255, 255, 255), head="display_heavy", title="display", motif="blocks",
        outline_num=False, marker=False, pill_fill=True),
    "grid": dict(  # deep teal tech grid, cyan and pink
        bg=(5, 26, 34), bg2=(8, 46, 58), accent=(45, 226, 230), accent2=(255, 79, 163),
        text=(236, 252, 252), body=(190, 225, 228), muted=(120, 170, 176), dim=(20, 90, 100),
        on_accent=(5, 26, 34), head="display_black", title="display", motif="grid",
        outline_num=True, marker=False, pill_fill=False),
    "lanes": dict(  # race track blue with lane lines and yellow
        bg=(8, 34, 104), bg2=(20, 70, 186), accent=(255, 210, 0), accent2=(255, 255, 255),
        text=(255, 255, 255), body=(220, 230, 255), muted=(170, 190, 235), dim=(60, 100, 200),
        on_accent=(8, 34, 104), head="kanit_black", title="kanit_xb", motif="lanes",
        outline_num=False, marker=False, pill_fill=True),
    "mono": dict(  # clean white, cobalt, halftone dots
        bg=(250, 250, 252), bg2=(236, 240, 250), accent=(37, 99, 235), accent2=(12, 18, 40),
        text=(12, 18, 40), body=(51, 60, 84), muted=(100, 112, 140), dim=(200, 214, 245),
        on_accent=(255, 255, 255), head="display_heavy", title="display", motif="dots",
        outline_num=True, marker=True, pill_fill=False),
}
ROTATION = ["ice", "volt", "sunset", "paper", "grid", "lanes", "mono"]
T = dict(THEMES["ice"])


def pick_theme(spec):
    import datetime
    name = spec.get("theme")
    if not name and spec.get("date"):
        d = datetime.date.fromisoformat(spec["date"][:10])
        name = ROTATION[d.toordinal() % len(ROTATION)]
    return name if name in THEMES else "ice"


def font(kind, size):
    for p in (FONTS.get(kind), FALLBACK):
        if p and Path(p).exists():
            return ImageFont.truetype(p, size)
    return ImageFont.load_default()


def wrap(d, text, fnt, max_w):
    words, lines, cur = text.split(), [], ""
    for w in words:
        t = (cur + " " + w).strip()
        if d.textlength(t, font=fnt) <= max_w:
            cur = t
        else:
            if cur:
                lines.append(cur)
            cur = w
    if cur:
        lines.append(cur)
    return lines


def fit(d, text, kind, start, min_size, max_w, max_lines):
    size = start
    while size > min_size:
        f = font(kind, size)
        lines = wrap(d, text, f, max_w)
        if len(lines) <= max_lines:
            return f, lines, size
        size -= 4
    f = font(kind, min_size)
    return f, wrap(d, text, f, max_w), min_size


def _layer():
    return Image.new("RGBA", (W, H), (0, 0, 0, 0))


def background(variant=0):
    """Theme gradient plus the theme's motif. variant 0 = cover style, 1 = inner slide."""
    img = Image.new("RGB", (W, H), T["bg"])
    grad = Image.linear_gradient("L").resize((W, H)).rotate(35, expand=False)
    img = Image.composite(Image.new("RGB", (W, H), T["bg2"]), img, grad)
    lay = _layer()
    sd = ImageDraw.Draw(lay)
    a, a2, motif = T["accent"], T["accent2"], T["motif"]
    if motif == "streaks":
        rows = [(0.18, 7, 70), (0.24, 3, 45), (0.82, 5, 55), (0.88, 2, 35)] if variant == 0 else \
               [(0.10, 4, 40), (0.90, 6, 60), (0.95, 2, 30)]
        for y_rel, thick, alpha in rows:
            y = int(H * y_rel)
            sd.line([(-100, y + 260), (W + 100, y - 260)], fill=a + (alpha,), width=thick)
        lay = lay.filter(ImageFilter.GaussianBlur(1.2))
    elif motif == "stripes":
        # a faint wide band through the slide, and racing stripes clear of the footer in the corner
        sd.line([(-200, H * 0.9 + 400), (W + 200, H * 0.9 - 1000)], fill=a + (16,), width=260)
        for c, w, col, al in [(2330, 60, a, 255), (2410, 20, a2, 220), (2462, 10, a, 200)]:
            sd.line([(c - H - 200, H + 200), (c + 200, -200)], fill=col + (al,), width=w)
        lay = lay.filter(ImageFilter.GaussianBlur(0.6))
    elif motif == "glow":
        g = _layer()
        gd = ImageDraw.Draw(g)
        spots = [(W * 0.9, H * 0.12, 420, a, 120), (W * 0.05, H * 0.95, 480, a2, 90)] if variant == 0 else \
                [(W * 1.0, H * 0.9, 460, a, 100), (W * 0.0, H * 0.05, 380, a2, 70)]
        for x, y, r, col, al in spots:
            gd.ellipse([x - r, y - r, x + r, y + r], fill=col + (al,))
        lay = g.filter(ImageFilter.GaussianBlur(140))
        sd = ImageDraw.Draw(lay)
        for k in range(5):
            y = int(H * 0.78) + k * 26
            sd.line([(0, y), (W, y - 120)], fill=a2 + (40,), width=2)
    elif motif == "blocks":
        if variant == 0:
            sd.rectangle([W - 300, 0, W, 34], fill=a + (255,))
            sd.rectangle([0, H - 34, 420, H], fill=a2 + (255,))
            sd.rectangle([W - 26, 0, W, H], fill=a + (255,))
        else:
            sd.rectangle([0, 0, 26, H], fill=a + (255,))
            sd.rectangle([W - 200, H - 26, W, H], fill=a2 + (255,))
    elif motif == "grid":
        step = 60
        for x in range(0, W + 1, step):
            sd.line([(x, 0), (x, H)], fill=a + (22,), width=1)
        for y in range(0, H + 1, step):
            sd.line([(0, y), (W, y)], fill=a + (22,), width=1)
        g = _layer()
        gd = ImageDraw.Draw(g)
        cx, cy = (W * 0.85, H * 0.2) if variant == 0 else (W * 0.1, H * 0.85)
        gd.ellipse([cx - 300, cy - 300, cx + 300, cy + 300], fill=a2 + (90,))
        g = g.filter(ImageFilter.GaussianBlur(120))
        lay = Image.alpha_composite(g, lay)
        sd = ImageDraw.Draw(lay)
        sd.rectangle([0, H - 8, W, H], fill=a + (255,))
    elif motif == "lanes":
        cx, cy = (W + 120, H + 200) if variant == 0 else (W + 260, -260)
        for k in range(7):
            r = 520 + k * 72
            sd.ellipse([cx - r, cy - r, cx + r, cy + r], outline=(255, 255, 255, 46 if k % 2 else 26), width=4)
    elif motif == "dots":
        # fine halftone texture that fades out from one corner
        ox, oy = (W, H) if variant == 0 else (W, 0)
        for x in range(15, W, 30):
            for y in range(15, H, 30):
                dist = ((x - ox) ** 2 + (y - oy) ** 2) ** 0.5
                al = int(110 * max(0.0, 1 - dist / 900))
                if al > 8:
                    sd.ellipse([x - 2.6, y - 2.6, x + 2.6, y + 2.6], fill=a + (al,))
        sd.rectangle([0, 0, W, 14], fill=a + (255,))
    img = img.convert("RGBA")
    img.alpha_composite(lay)
    return img.convert("RGB")


def chrome(d, tag, idx, total, dark_footer=False):
    """Brand wordmark, category tag and slide counter."""
    d.text((M, 78), "LIVELICA", font=font("display_black", 34), fill=T["text"])
    tf = font("semibold", 22)
    tw = d.textlength(tag, font=tf)
    box = [W - M - tw - 40, 70, W - M, 116]
    if T["pill_fill"]:
        d.rounded_rectangle(box, radius=23, fill=T["accent"])
        d.text((W - M - tw - 20, 81), tag, font=tf, fill=T["on_accent"])
    else:
        d.rounded_rectangle(box, radius=23, outline=T["accent"], width=2)
        d.text((W - M - tw - 20, 81), tag, font=tf, fill=T["accent"])
    dot_y = H - 92
    x = M
    for i in range(total):
        wdt = 46 if i == idx else 14
        d.rounded_rectangle([x, dot_y, x + wdt, dot_y + 14], radius=7, fill=T["accent"] if i == idx else T["dim"])
        x += wdt + 10
    d.text((W - M, dot_y - 6), "@livelicax", font=font("medium", 24), fill=T["muted"], anchor="ra")


def slide_cover(s, tag, idx, total):
    img = background(0)
    d = ImageDraw.Draw(img)
    chrome(d, tag, idx, total)
    f, lines, size = fit(d, s["title"], T["head"], 112, 72, W - 2 * M - 20, 5)
    lh = int(size * 1.1)
    block = len(lines) * lh
    y = (H - block) // 2 - 60
    for k, line in enumerate(lines):
        last = k == len(lines) - 1
        if last and T["marker"]:
            bx = d.textbbox((M, y), line, font=f)
            d.rectangle([bx[0] - 16, bx[1] - 12, bx[2] + 16, bx[3] + 12], fill=T["accent"])
            d.text((M, y), line, font=f, fill=T["on_accent"])
        else:
            d.text((M, y), line, font=f, fill=T["accent"] if last else T["text"])
        y += lh
    if s.get("sub"):
        y += 30
        sf = font("medium", 40)
        for line in wrap(d, s["sub"], sf, W - 2 * M):
            d.text((M, y), line, font=sf, fill=T["muted"])
            y += 54
    sw = font("semibold", 30)
    d.text((W - M, H - 170), "Swipe", font=sw, fill=T["text"], anchor="ra")
    ax = W - M - d.textlength("Swipe", font=sw) - 70
    d.line([(ax, H - 152), (ax + 50, H - 152)], fill=T["accent"], width=4)
    d.polygon([(ax + 50, H - 162), (ax + 64, H - 152), (ax + 50, H - 142)], fill=T["accent"])
    return img


def slide_point(s, tag, idx, total, number):
    img = background(1)
    d = ImageDraw.Draw(img)
    chrome(d, tag, idx, total)
    tf, tlines, tsize = fit(d, s["title"], T["title"], 80, 54, W - 2 * M - 20, 4)
    bf, blines, bsize = (None, [], 0)
    if s.get("body"):
        bf, blines, bsize = fit(d, s["body"], "regular", 48, 36, W - 2 * M, 8)
    num_h, gap = 170, 40
    block = num_h + gap + len(tlines) * int(tsize * 1.16) + 80 + len(blines) * int(bsize * 1.42)
    y = max(180, (H - block) // 2)
    nf = font(T["head"], 170)
    if T["outline_num"]:
        d.text((M, y - 20), f"{number:02d}", font=nf, fill=T["bg"], stroke_width=4, stroke_fill=T["accent"])
    else:
        d.text((M, y - 20), f"{number:02d}", font=nf, fill=T["dim"])
    y += num_h + gap
    for line in tlines:
        d.text((M, y), line, font=tf, fill=T["text"])
        y += int(tsize * 1.16)
    d.rectangle([M, y + 26, M + 120, y + 32], fill=T["accent"])
    if T["accent2"] != T["accent"]:
        d.rectangle([M + 132, y + 26, M + 156, y + 32], fill=T["accent2"])
    y += 80
    for line in blines:
        d.text((M, y), line, font=bf, fill=T["body"])
        y += int(bsize * 1.42)
    return img


def slide_quote(s, tag, idx, total):
    img = background(0)
    d = ImageDraw.Draw(img)
    chrome(d, tag, idx, total)
    d.text((M - 8, 300), "\u201c", font=font("display_black", 260), fill=T["accent"])
    f, lines, size = fit(d, s["text"], T["title"], 84, 56, W - 2 * M - 20, 6)
    y = 560
    for line in lines:
        d.text((M, y), line, font=f, fill=T["text"])
        y += int(size * 1.18)
    return img


def slide_diagram(s, tag, idx, total, svgs, tmp):
    import cairosvg
    img = background(1)
    d = ImageDraw.Draw(img)
    chrome(d, tag, idx, total)
    tf, tlines, tsize = fit(d, s["title"], T["title"], 64, 46, W - 2 * M - 20, 3)
    y = 200
    for line in tlines:
        d.text((M, y), line, font=tf, fill=T["text"])
        y += int(tsize * 1.16)
    svg = svgs[s["svg_index"]]
    for a, b in [("viewbox=", "viewBox="), ("markerwidth=", "markerWidth="), ("markerheight=", "markerHeight="),
                 ("refx=", "refX="), ("refy=", "refY=")]:
        svg = svg.replace(a, b)
    svg = re.sub(r'style="[^"]*"', "", svg, count=1)
    if "xmlns=" not in svg:
        svg = svg.replace("<svg", '<svg xmlns="http://www.w3.org/2000/svg"', 1)
    png = Path(tmp) / f"dia_{idx}.png"
    cairosvg.svg2png(bytestring=svg.encode(), write_to=str(png), output_width=1800)
    dia = Image.open(png).convert("RGB")
    side = 36
    avail_top, avail_bot = y + 40, H - 150
    max_w, max_h = W - 2 * side, avail_bot - avail_top
    scale = min(max_w / dia.width, max_h / dia.height)
    dia = dia.resize((int(dia.width * scale), int(dia.height * scale)), Image.LANCZOS)
    top = avail_top + (max_h - dia.height) // 2
    left = (W - dia.width) // 2
    # The article SVGs are drawn for a dark page, so they always sit on a dark card.
    card_pad = 18
    d.rounded_rectangle([left - card_pad, top - card_pad, left + dia.width + card_pad, top + dia.height + card_pad],
                        radius=30, fill=(14, 22, 40), outline=T["accent"], width=3)
    mask = Image.new("L", dia.size, 0)
    ImageDraw.Draw(mask).rounded_rectangle([0, 0, dia.width, dia.height], radius=22, fill=255)
    img.paste(dia, (left, top), mask)
    if s.get("caption"):
        cf = font("regular", 32)
        cy = top + dia.height + 30 + card_pad
        for line in wrap(d, s["caption"], cf, W - 2 * M):
            d.text((M, cy), line, font=cf, fill=T["muted"])
            cy += 44
    return img


def slide_photo(s, tag, idx, total, root):
    """Real product photo on a light card, product name above, short line below."""
    img = background(0)
    d = ImageDraw.Draw(img)
    chrome(d, tag, idx, total)
    tf, tlines, tsize = fit(d, s.get("title", ""), T["head"], 72, 48, W - 2 * M, 3)
    y = 190
    for line in tlines:
        d.text((M, y), line, font=tf, fill=T["text"])
        y += int(tsize * 1.1)
    src = Image.open(root / s["image"]).convert("RGB")
    top = y + 40
    bottom = H - (230 if s.get("sub") else 150)
    box_w, box_h = W - 2 * 60, bottom - top
    card = Image.new("RGB", (box_w, box_h), (255, 255, 255))
    sc = min((box_w - 40) / src.width, (box_h - 40) / src.height)
    ph = src.resize((int(src.width * sc), int(src.height * sc)), Image.LANCZOS)
    card.paste(ph, ((box_w - ph.width) // 2, (box_h - ph.height) // 2))
    mask = Image.new("L", card.size, 0)
    ImageDraw.Draw(mask).rounded_rectangle([0, 0, box_w, box_h], radius=32, fill=255)
    img.paste(card, (60, top), mask)
    if s.get("sub"):
        d.text((M, bottom + 30), s["sub"], font=font("medium", 36), fill=T["accent"])
    return img


def slide_cta(s, tag, idx, total):
    img = background(0)
    d = ImageDraw.Draw(img)
    chrome(d, tag, idx, total)
    d.text((W // 2, 420), "LIVELICA", font=font(T["head"], 120), fill=T["accent"], anchor="mm")
    f, lines, size = fit(d, s.get("title", "Full guide on our blog"), T["title"], 64, 46, W - 2 * M, 3)
    y = 560
    for line in lines:
        d.text((W // 2, y), line, font=f, fill=T["text"], anchor="ma")
        y += int(size * 1.17)
    y += 50
    label = s.get("body", "Link in bio")
    bf = font("semibold", 40)
    bw = d.textlength(label, font=bf)
    d.rounded_rectangle([(W - bw) // 2 - 44, y, (W + bw) // 2 + 44, y + 92], radius=46, fill=T["accent"])
    d.text((W // 2, y + 46), label, font=bf, fill=T["on_accent"], anchor="mm")
    d.text((W // 2, y + 170), "Save this for your next session", font=font("medium", 32), fill=T["muted"], anchor="mm")
    return img


# ---------------------------------------------------------------------------
# Extra slide layouts used by the rotating post formats.
# ---------------------------------------------------------------------------
FORMATS = ["tips", "myth_fact", "compare", "checklist", "steps", "quiz"]


def plan(date_str):
    """Theme and post format for a posting day. 7 themes and 6 formats, so the pairing keeps changing."""
    import datetime
    o = datetime.date.fromisoformat(date_str[:10]).toordinal()
    return ROTATION[o % len(ROTATION)], FORMATS[o % len(FORMATS)]


def panel(img, box, radius=28, alpha=16, outline=None):
    lay = _layer()
    ImageDraw.Draw(lay).rounded_rectangle(box, radius=radius, fill=T["text"] + (alpha,),
                                          outline=(outline + (255,)) if outline else None, width=3 if outline else 0)
    img = img.convert("RGBA")
    img.alpha_composite(lay)
    return img.convert("RGB")


def label_pill(d, x, y, text, filled=True, col=None):
    col = col or T["accent"]
    f = font("semibold", 26)
    tw = d.textlength(text, font=f)
    if filled:
        d.rounded_rectangle([x, y, x + tw + 44, y + 52], radius=26, fill=col)
        d.text((x + 22, y + 11), text, font=f, fill=T["on_accent"])
    else:
        d.rounded_rectangle([x, y, x + tw + 44, y + 52], radius=26, outline=col, width=3)
        d.text((x + 22, y + 11), text, font=f, fill=col)
    return y + 52


def slide_title(d, text, y=200, start=64, min_size=46, lines=3):
    tf, tlines, tsize = fit(d, text, T["title"], start, min_size, W - 2 * M - 20, lines)
    for line in tlines:
        d.text((M, y), line, font=tf, fill=T["text"])
        y += int(tsize * 1.16)
    return y


def slide_myth(s, tag, idx, total):
    img = background(1)
    d = ImageDraw.Draw(img)
    mf, mlines, msize = fit(d, s["myth"], T["title"], 60, 44, W - 2 * M - 20, 4)
    ff, flines, fsize = fit(d, s["fact"], "regular", 46, 34, W - 2 * M, 7)
    block = 52 + 30 + len(mlines) * int(msize * 1.18) + 90 + 52 + 30 + len(flines) * int(fsize * 1.42)
    y = max(170, (H - block) // 2)
    label_pill(d, M, y, "MYTH", filled=False, col=T["muted"])
    y += 82
    for line in mlines:
        d.text((M, y), line, font=mf, fill=T["muted"])
        lw = d.textlength(line, font=mf)
        d.line([(M, y + int(msize * 0.62)), (M + lw, y + int(msize * 0.62))], fill=T["accent2"] if T["accent2"] != T["text"] else T["accent"], width=5)
        y += int(msize * 1.18)
    y += 40
    d.rectangle([M, y, W - M, y + 3], fill=T["dim"])
    y += 50
    label_pill(d, M, y, "FACT", filled=True)
    y += 82
    for line in flines:
        d.text((M, y), line, font=ff, fill=T["text"])
        y += int(fsize * 1.42)
    chrome(d, tag, idx, total)
    return img


def slide_compare(s, tag, idx, total):
    img = background(1)
    d = ImageDraw.Draw(img)
    tf, tlines, tsize = fit(d, s["title"], T["title"], 64, 46, W - 2 * M - 20, 3)
    th = len(tlines) * int(tsize * 1.16)
    gap = 24
    cw = (W - 2 * M - gap) // 2
    itf = font("regular", 34)
    cols = []
    for side in ("left", "right"):
        c = s[side]
        lf, llines, lsize = fit(d, c["label"], T["head"], 56, 36, cw - 56, 2)
        items = [wrap(d, it, itf, cw - 84) for it in c.get("items", [])[:4]]
        hgt = 44 + len(llines) * int(lsize * 1.12) + 34 + sum(len(i) * 46 + 30 for i in items) + 24
        cols.append((lf, llines, lsize, items, hgt))
    ch = max(c[4] for c in cols)
    cap_h = 0
    if s.get("caption"):
        cap_h = 40 + len(wrap(d, s["caption"], font("medium", 32), W - 2 * M)) * 44
    ty = max(170, (H - (th + 50 + ch + cap_h)) // 2)
    top = ty + th + 50
    for k, (lf, llines, lsize, items, _) in enumerate(cols):
        x = M + k * (cw + gap)
        img = panel(img, [x, top, x + cw, top + ch], outline=T["accent"] if k == 0 else T["accent2"])
    d = ImageDraw.Draw(img)
    slide_title(d, s["title"], y=ty)
    for k, (lf, llines, lsize, items, _) in enumerate(cols):
        x = M + k * (cw + gap)
        col = T["accent"] if k == 0 else T["accent2"]
        yy = top + 44
        for line in llines:
            d.text((x + 28, yy), line, font=lf, fill=col)
            yy += int(lsize * 1.12)
        yy += 34
        for lines in items:
            d.ellipse([x + 30, yy + 15, x + 44, yy + 29], fill=col)
            for line in lines:
                d.text((x + 60, yy), line, font=itf, fill=T["body"])
                yy += 46
            yy += 30
    if s.get("caption"):
        cf = font("medium", 32)
        cy = top + ch + 40
        for line in wrap(d, s["caption"], cf, W - 2 * M):
            d.text((M, cy), line, font=cf, fill=T["muted"])
            cy += 44
    chrome(d, tag, idx, total)
    return img


def _list_slide(s, tag, idx, total, kind):
    img = background(1)
    d = ImageDraw.Draw(img)
    itf = font("medium", 38)
    items = [wrap(d, it, itf, W - 2 * M - 110) for it in s["items"][:5]]
    tf, tlines, tsize = fit(d, s["title"], T["title"], 64, 46, W - 2 * M - 20, 3)
    block = len(tlines) * int(tsize * 1.16) + 60 + sum(len(i) * 52 + 44 for i in items)
    y = max(180, (H - block) // 2)
    y = slide_title(d, s["title"], y=y)
    y += 60
    for n, lines in enumerate(items):
        cy = y + 26
        if kind == "check":
            d.rounded_rectangle([M, y + 4, M + 52, y + 56], radius=12, fill=T["accent"])
            d.line([(M + 13, y + 31), (M + 23, y + 42), (M + 40, y + 18)], fill=T["on_accent"], width=6, joint="curve")
        else:
            if n < len(items) - 1:
                nxt = y + len(lines) * 52 + 44
                d.line([(M + 27, cy), (M + 27, nxt + 26)], fill=T["dim"], width=4)
            d.ellipse([M, y, M + 54, y + 54], fill=T["accent"])
            d.text((M + 27, y + 27), str(n + 1), font=font("display_black", 30), fill=T["on_accent"], anchor="mm")
        for line in lines:
            d.text((M + 90, y + 2), line, font=itf, fill=T["text"])
            y += 52
        y += 44
    chrome(d, tag, idx, total)
    return img


def slide_quiz(s, tag, idx, total):
    img = background(0)
    d = ImageDraw.Draw(img)
    qf, qlines, qsize = fit(d, s["question"], T["head"], 84, 56, W - 2 * M - 20, 4)
    of = font("medium", 42)
    opts = [wrap(d, o, of, W - 2 * M - 150) for o in s["options"][:4]]
    hgts = [48 + len(l) * 54 for l in opts]
    block = 52 + 40 + len(qlines) * int(qsize * 1.12) + 60 + sum(h + 24 for h in hgts)
    y0 = max(170, (H - block) // 2 - 30)
    y = y0 + 52 + 40 + len(qlines) * int(qsize * 1.12) + 60
    boxes = []
    for lines, hgt in zip(opts, hgts):
        boxes.append((y, hgt, lines))
        y += hgt + 24
    for (by, hgt, _) in boxes:
        img = panel(img, [M, by, W - M, by + hgt], radius=28)
    d = ImageDraw.Draw(img)
    label_pill(d, M, y0, "QUICK QUIZ", filled=True)
    y = y0 + 92
    for line in qlines:
        d.text((M, y), line, font=qf, fill=T["text"])
        y += int(qsize * 1.12)
    for n, (by, hgt, lines) in enumerate(boxes):
        d.ellipse([M + 24, by + hgt // 2 - 30, M + 84, by + hgt // 2 + 30], outline=T["accent"], width=4)
        d.text((M + 54, by + hgt // 2), "ABCD"[n], font=font("display_black", 32), fill=T["accent"], anchor="mm")
        ty = by + 22
        for line in lines:
            d.text((M + 114, ty), line, font=of, fill=T["text"])
            ty += 54
    d.text((W - M, H - 170), "Swipe for the answer", font=font("semibold", 30), fill=T["text"], anchor="ra")
    chrome(d, tag, idx, total)
    return img


def slide_answer(s, tag, idx, total):
    img = background(1)
    d = ImageDraw.Draw(img)
    af, alines, asize = fit(d, s["answer"], T["head"], 96, 56, W - 2 * M - 20, 4)
    bf, blines, bsize = (None, [], 0)
    if s.get("body"):
        bf, blines, bsize = fit(d, s["body"], "regular", 46, 34, W - 2 * M, 8)
    block = 52 + 40 + len(alines) * int(asize * 1.12) + 50 + len(blines) * int(bsize * 1.42)
    y = max(170, (H - block) // 2)
    label_pill(d, M, y, "ANSWER", filled=True)
    y += 92
    for line in alines:
        d.text((M, y), line, font=af, fill=T["accent"])
        y += int(asize * 1.12)
    y += 50
    for line in blines:
        d.text((M, y), line, font=bf, fill=T["body"])
        y += int(bsize * 1.42)
    chrome(d, tag, idx, total)
    return img


def slide_stat(s, tag, idx, total):
    img = background(0)
    d = ImageDraw.Draw(img)
    vf, vlines, vsize = fit(d, s["value"], T["head"], 220, 110, W - 2 * M, 2)
    lf, llines, lsize = fit(d, s.get("label", ""), T["title"], 56, 40, W - 2 * M - 20, 3)
    bf, blines, bsize = (None, [], 0)
    if s.get("body"):
        bf, blines, bsize = fit(d, s["body"], "regular", 42, 32, W - 2 * M, 5)
    block = len(vlines) * int(vsize * 1.02) + 40 + len(llines) * int(lsize * 1.16) + 50 + len(blines) * int(bsize * 1.42)
    y = max(170, (H - block) // 2 - 20)
    for line in vlines:
        d.text((M, y), line, font=vf, fill=T["accent"])
        y += int(vsize * 1.02)
    y += 40
    for line in llines:
        d.text((M, y), line, font=lf, fill=T["text"])
        y += int(lsize * 1.16)
    y += 50
    for line in blines:
        d.text((M, y), line, font=bf, fill=T["body"])
        y += int(bsize * 1.42)
    chrome(d, tag, idx, total)
    return img


def main():
    import tempfile
    if sys.argv[1] == "--plan":
        theme, fmt = plan(sys.argv[2])
        print(json.dumps({"date": sys.argv[2], "theme": theme, "format": fmt}))
        return
    spec_path, out_dir = Path(sys.argv[1]), Path(sys.argv[2])
    out_dir.mkdir(parents=True, exist_ok=True)
    spec = json.loads(spec_path.read_text(encoding="utf-8"))
    theme = pick_theme(spec)
    T.clear()
    T.update(THEMES[theme])
    print(f"theme: {theme}")
    svgs = []
    if spec.get("article_html"):
        html = (spec_path.parent / spec["article_html"]).read_text(encoding="utf-8")
        svgs = re.findall(r"<svg.*?</svg>", html, flags=re.S | re.I)
    tag = spec.get("tag", "SPEED SKATING").upper()
    slides = spec["slides"]
    total, number = len(slides), 0
    with tempfile.TemporaryDirectory() as tmp:
        for i, s in enumerate(slides):
            t = s["type"]
            if t == "cover":
                img = slide_cover(s, tag, i, total)
            elif t == "point":
                number += 1
                img = slide_point(s, tag, i, total, number)
            elif t == "quote":
                img = slide_quote(s, tag, i, total)
            elif t == "diagram":
                img = slide_diagram(s, tag, i, total, svgs, tmp)
            elif t == "myth":
                img = slide_myth(s, tag, i, total)
            elif t == "compare":
                img = slide_compare(s, tag, i, total)
            elif t == "checklist":
                img = _list_slide(s, tag, i, total, "check")
            elif t == "steps":
                img = _list_slide(s, tag, i, total, "steps")
            elif t == "quiz":
                img = slide_quiz(s, tag, i, total)
            elif t == "answer":
                img = slide_answer(s, tag, i, total)
            elif t == "stat":
                img = slide_stat(s, tag, i, total)
            elif t == "photo":
                img = slide_photo(s, tag, i, total, spec_path.parent)
            else:
                img = slide_cta(s, tag, i, total)
            p = out_dir / f"slide_{i + 1:02d}.jpg"
            img.save(p, quality=93, subsampling=0)
            print(p)


if __name__ == "__main__":
    main()
