"""Draw the KLIMATE logo (opening tree: one move branching into three openings) and the square icon.

Run: py -3.13 tools/make_logo.py  -> logo.png, static/logo.png, icon.png (Windows Segoe fonts).
"""
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter, ImageFont

ROOT = Path(__file__).resolve().parents[1]
F = "C:/Windows/Fonts/"
S = 4                                    # supersampling factor
BG = (11, 24, 43)
CYAN, GREEN, SOFT, INK = (6, 182, 212), (16, 185, 129), (148, 163, 184), (236, 254, 255)


def lerp(a, b, t):
    return tuple(int(a[i] + (b[i] - a[i]) * t) for i in range(3))


def tree(draw, cx, top, k):
    """The mark: root -> one move -> three openings. ``k`` scales it."""
    root, mid = (cx, top + 220 * k), (cx, top + 150 * k)
    leaves = [(cx - 110 * k, top + 40 * k), (cx, top + 20 * k), (cx + 110 * k, top + 40 * k)]
    lw = int(11 * k)
    draw.line([root, mid], fill=CYAN, width=lw)
    for i, leaf in enumerate(leaves):
        draw.line([mid, leaf], fill=lerp(CYAN, GREEN, (i + 1) / 3), width=lw)
    for i, (x, y) in enumerate(leaves):
        r = 24 * k
        draw.ellipse([x - r, y - r, x + r, y + r], fill=lerp(CYAN, GREEN, (i + 1) / 3))
        draw.ellipse([x - r * .45, y - r * .45, x + r * .45, y + r * .45], fill=BG)
    for (x, y), r in ((mid, 16 * k), (root, 20 * k)):
        draw.ellipse([x - r, y - r, x + r, y + r], fill=CYAN)


def with_glow(img, layer, radius):
    blur = layer.filter(ImageFilter.GaussianBlur(radius))
    glowing = Image.composite(blur.convert("RGB"), img, blur.split()[3])
    out = Image.blend(img, glowing, 0.6)
    out.paste(layer, (0, 0), layer)
    return out


def spaced(draw, text, font, y, width, gap, fill):
    sizes = [draw.textlength(c, font=font) for c in text]
    x = (width - sum(sizes) - gap * (len(text) - 1)) / 2
    start = x
    for c, w in zip(text, sizes):
        draw.text((x, y), c, font=font, fill=fill)
        x += w + gap
    return start, x - gap


def logo(w=844, h=545):
    img = Image.new("RGB", (w * S, h * S), BG)
    layer = Image.new("RGBA", img.size, (0, 0, 0, 0))
    top = 70 * S
    tree(ImageDraw.Draw(layer), w * S / 2, top, S)
    img = with_glow(img, layer, 18 * S)
    d = ImageDraw.Draw(img)
    y = top + 262 * S
    x0, x1 = spaced(d, "KLIMATE", ImageFont.truetype(F + "seguibl.ttf", 74 * S), y, w * S, 10 * S, INK)
    line_y = y + 96 * S
    for i in range(int(x1 - x0)):
        d.line([(x0 + i, line_y), (x0 + i, line_y + 3 * S)], fill=lerp(CYAN, GREEN, i / (x1 - x0)))
    spaced(d, "PERSONAL OPENING REPERTOIRE", ImageFont.truetype(F + "seguisb.ttf", 20 * S), line_y + 16 * S, w * S, 6 * S, SOFT)
    return img.resize((w, h), Image.LANCZOS)


def icon(size=512):
    img = Image.new("RGB", (size * S, size * S), BG)
    layer = Image.new("RGBA", img.size, (0, 0, 0, 0))
    k = size * S / 380                    # the tree is ~268k wide and ~244k tall: about 70% of the icon
    tree(ImageDraw.Draw(layer), size * S / 2, size * S / 2 - 118 * k, k)
    return with_glow(img, layer, 10 * k).resize((size, size), Image.LANCZOS)


if __name__ == "__main__":
    art = logo()
    art.save(ROOT / "logo.png")
    art.save(ROOT / "static" / "logo.png")
    icon().save(ROOT / "icon.png")
    print("logo.png, static/logo.png, icon.png written")
