#!/usr/bin/env python3
"""Make the web UI's brand images (static/brand/) from the drawn art.

    python3 tools/make_brand.py ART_DIR

ART_DIR holds title_full.png (the wide title), title_small.png (the
stacked title) and logo.png (the drawn fish), all with transparent
backgrounds. They are shrunk to twice the size they are shown at, so they
stay sharp on high-density screens without making the repository big.
Needs Pillow.
"""
import sys
from pathlib import Path

from PIL import Image

OUT = Path(__file__).resolve().parent.parent / "static" / "brand"


def fit(src, dest, w=None, h=None, square_bg=None):
    im = Image.open(src).convert("RGBA")
    im = im.crop(im.getbbox())                      # trim empty edges
    if h and im.height > h:
        im = im.resize((round(im.width * h / im.height), h), Image.LANCZOS)
    if w and im.width > w:
        im = im.resize((w, round(im.height * w / im.width)), Image.LANCZOS)
    if square_bg:                                   # solid square: home-screen icon
        side = max(im.size) + max(im.size) // 8
        sq = Image.new("RGBA", (side, side), square_bg)
        sq.paste(im, ((side - im.width) // 2, (side - im.height) // 2), im)
        im = sq.resize((w, w), Image.LANCZOS)
    im.save(OUT / dest, optimize=True)
    print(f"{dest}: {im.width}x{im.height}, {(OUT / dest).stat().st_size // 1024} KB")


def main():
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    art = Path(sys.argv[1])
    OUT.mkdir(parents=True, exist_ok=True)
    fit(art / "title_full.png", "wordmark.png", h=224)    # header: 112 px tall
    fit(art / "title_small.png", "title.png", h=192)      # footer: 96 px tall
    fit(art / "logo.png", "logo.png", w=760)              # home box: up to 380 px wide
    fit(art / "logo.png", "favicon.png", w=64, h=64)
    fit(art / "logo.png", "apple-touch-icon.png", w=180, square_bg=(255, 255, 255, 255))


if __name__ == "__main__":
    main()
