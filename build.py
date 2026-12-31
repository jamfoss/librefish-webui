#!/usr/bin/env python3
"""LibreFish web UI: build a browsable website from a LibreFish database.

Reads a LibreFish database file (read-only) and writes a static site into
build/: a home page with the A-Z index of every fish, search, and one page
per fish, family, genus, bait, lure and rod, plus "What fish is this?",
the add/edit form and the offline docs (docs/, docsite.py). Every link is relative, so the
site also works opened straight from the folder (file://).

Viewing needs nothing but this script. Adding and editing entries, and
"What fish is this?", need the small local server: server.py runs this
build for you and rebuilds after every change.

Usage:
    python3 build.py --db PATH/TO/librefish.db [--out build]

Needs: python3. Optional: Pillow (smaller image files), pandoc (nicer
docs pages), librefish-yaml (refreshes the form's field list, fields.json).
"""

import argparse
import datetime
import html
import json
import os
import re
import shutil
import sqlite3
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
FIELDS_FILE = HERE / "fields.json"        # the form's field list (see load_fields)
DOCS_DIR = HERE / "docs"                   # the offline docs (docs/*.html, docsite.py; update-docs.sh)
CACHE_DIR = HERE / ".cache" / "images"    # converted images, reused by the next build
ONLINE_DOCS = "https://librefish.org/docs/"
TABLES = ("fish", "bait", "lure", "rod", "family", "genus")

MONTHS = "JFMAMJJASOND"
MONTH_NAMES = ["Jan", "Feb", "Mar", "Apr", "May", "Jun",
               "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]

# Long text fields shown as prose sections, in page order.
TEXT_FIELDS = [
    ("description", "Overview"),
    ("identification", "Identification"),
    ("color", "Color"),
    ("habitat", "Habitat"),
    ("behavior", "Behavior"),
    ("feeding", "Feeding"),
    ("catching", "Catching"),
    ("handling", "Handling"),
    ("edibility", "Edibility"),
    ("size", "Size"),
    ("conservation", "Conservation"),
]

IUCN = {"LC": "Least Concern", "NT": "Near Threatened", "VU": "Vulnerable",
        "EN": "Endangered", "CR": "Critically Endangered",
        "EW": "Extinct in the Wild", "EX": "Extinct",
        "DD": "Data Deficient", "NE": "Not Evaluated"}

FISH_SVG = ('<svg class="ph" viewBox="0 0 64 32" aria-hidden="true"><path '
            'fill="currentColor" d="M2 16c8-11 22-14 36-9l14-6-4 15 4 15-14-6'
            'C24 30 10 27 2 16zm40-3a2 2 0 1 0 0 .1z"/></svg>')

# The header mark and the browser-tab icon: a plain grey fish in a circle.
LOGO_SVG = ('<svg viewBox="0 0 64 64" aria-hidden="true"><circle cx="32" cy="32" '
            'r="30" fill="#1d6e78"/><path fill="#f4f3ee" d="M10 33c7-10 19-13 '
            '31-8l11-6-3 14 3 14-11-6C29 46 17 43 10 33zm34-3a2.2 2.2 0 1 0 0 '
            '.1z"/></svg>')

# Reads the saved light/dark choice and units before the page paints (no
# flash). Order: ?lf=theme.units in the URL (carries the choice between
# pages under file://, where Firefox gives every file its own storage),
# then localStorage, then the system setting. A file, not an inline script,
# so a Content-Security-Policy can forbid inline scripts.
BOOT_JS = ("(function(){var d=document.documentElement,t,u,s,p;"
           "try{p=new URLSearchParams(location.search).get('lf')}catch(e){}"
           "if(p){p=p.split('.');t=p[0];u=p[1]}"
           "try{s=window.localStorage}catch(e){}"
           "if(s){try{t=t||s.getItem('lf-theme');u=u||s.getItem('lf-units')}catch(e){}}"
           "if(t!=='dark'&&t!=='light')t=matchMedia('(prefers-color-scheme: dark)').matches?'dark':'light';"
           "if(u!=='metric'&&u!=='imperial')u='both';"
           "d.dataset.theme=t;d.dataset.units=u})()\n")


# ---------------------------------------------------------------- helpers

def e(value):
    """HTML-escape any value (None becomes an empty string)."""
    return "" if value is None else html.escape(str(value), quote=True)


def slugify(name):
    """A file name for an entry: 'Micropterus salmoides' -> 'micropterus_salmoides'."""
    return re.sub(r"[^a-z0-9]+", "_", str(name).lower()).strip("_") or "entry"


def entry_url(table, name):
    """The page of one entry, relative to the site root."""
    folder = {"fish": "fish", "bait": "bait", "lure": "lure", "rod": "rod",
              "family": "family", "genus": "genus"}[table]
    return f"{folder}/{slugify(name)}.html"


def label(value):
    """Turn an enum value like open_ocean into 'Open ocean'."""
    if value is None:
        return ""
    s = str(value).replace("_", " ")
    return s[:1].upper() + s[1:]


def num(value, places=1):
    """Format a number: thousands separators, no pointless trailing zeros."""
    if value is None:
        return None
    if float(value).is_integer():
        return f"{int(value):,}"
    return f"{value:,.{places}f}".rstrip("0").rstrip(".")


def auto(v):
    """Round a converted value sensibly: 2 places under 1, 1 under 10, else 0."""
    if v < 1:
        return num(round(v, 2), 2)
    if v < 10:
        return num(round(v, 1))
    return num(round(v))


def feet_inches(cm):
    ft, inch = divmod(round(cm / 2.54), 12)
    return f"{ft}′{inch}″"


# kind -> (metric unit, imperial converter, imperial unit)
CONVERT = {
    "cm":   ("cm",   lambda v: auto(v / 2.54), "in"),
    "kg":   ("kg",   lambda v: auto(v * 2.2046226), "lb"),
    "m":    ("m",    lambda v: auto(v * 3.28084), "ft"),
    "C":    ("°C",   lambda v: num(round(v * 9 / 5 + 32)), "°F"),
    "kmh":  ("km/h", lambda v: auto(v / 1.609344), "mph"),
    "g":    ("g",    lambda v: auto(v / 28.349523), "oz"),
    "lbt":  ("kg",   lambda v: num(round(v * 2.2046226)), "lb"),   # line test
    "rod":  ("cm",   feet_inches, ""),
}


def meas(lo, hi, kind):
    """A measurement in both unit systems; CSS shows the chosen one(s).

    None when there is no value. Example (both): '40.6 cm (16 in)'."""
    if lo is None and hi is None:
        return None
    if lo is not None and hi is not None and lo == hi:
        hi = None
    if lo is None:
        lo, hi = hi, None
    unit, conv, iunit = CONVERT[kind]
    if hi is None:
        m, i = f"{num(lo)} {unit}", f"{conv(lo)} {iunit}".strip()
    else:
        m, i = f"{num(lo)}–{num(hi)} {unit}", f"{conv(lo)}–{conv(hi)} {iunit}".strip()
    return f'<span class="m">{e(m)}</span><span class="i">{e(i)}</span>'


def split_list(text):
    if not text:
        return []
    return [p.strip() for p in re.split(r"[\n;]|,\s*", text) if p.strip()]


def paragraphs(text):
    blocks = [b.strip() for b in re.split(r"\n\s*\n", text or "") if b.strip()]
    return "".join(f"<p>{e(b)}</p>" for b in blocks)


def first_sentence(text):
    """The one-sentence summary that starts every long text field."""
    if not text:
        return ""
    m = re.match(r"(.+?[.!?])(\s|$)", text.strip(), re.S)
    return (m.group(1) if m else text.strip()).replace("\n", " ")


URL_RE = re.compile(r"(https?://[^\s<>\"']+)")


def linkify(line):
    """Escape a source line and turn its http(s) URLs into links."""
    out, pos = [], 0
    for m in URL_RE.finditer(line):
        out.append(e(line[pos:m.start()]))
        url = m.group(1)
        out.append(f'<a href="{e(url)}" rel="noopener noreferrer">{e(url)}</a>')
        pos = m.end()
    out.append(e(line[pos:]))
    return "".join(out)


def markdown_to_html(md):
    """Markdown -> HTML for the help page.

    pandoc when it is installed (raw HTML in the source is not passed
    through); otherwise a small built-in converter that knows headings,
    paragraphs, bullet and numbered lists, definition lists (the man
    pages' "term" + ": text" lines), tables, code blocks, `code`, **bold**,
    *italic* and links: enough for the docs (docs/, docsite.py)."""
    if shutil.which("pandoc"):
        r = subprocess.run(["pandoc", "-f", "markdown-raw_html-raw_attribute", "-t", "html5",
                            "--wrap=none"], input=md, capture_output=True, text=True, check=True)
        return r.stdout.replace("<table", '<div class="table-wrap"><table').replace("</table>", "</table></div>")

    def inline(t):
        t = e(t)
        t = re.sub(r"`([^`]+)`", r"<code>\1</code>", t)
        t = re.sub(r"\*\*([^*]+)\*\*", r"<b>\1</b>", t)
        t = re.sub(r"(?<![\w*])\*([^*\s][^*]*?)\*(?![\w*])", r"<i>\1</i>", t)
        t = re.sub(r"\\([-*_\[\]`#|])", r"\1", t)                     # \- \* ... escapes
        t = re.sub(r"!\[([^\]]*)\]\((https?://[^)\s]+|[\w./-]+)\)", r'<img src="\2" alt="\1">', t)
        t = re.sub(r"\[([^\]]+)\]\((https?://[^)\s]+|[\w./#-]+)\)", r'<a href="\2">\1</a>', t)
        t = re.sub(r"&lt;(https?://[^\s&]+)&gt;", r'<a href="\1">\1</a>', t)     # <https://...>
        return t

    def cells(row):                       # "| a | b \| c |" -> ["a", "b | c"]
        row = row.strip().strip("|").replace("\\|", "\0")
        return [c.strip().replace("\0", "|") for c in row.split("|")]

    out, para, items, kind, code, dl = [], [], [], None, None, []
    def flush_dl():
        nonlocal dl
        if dl:
            out.append("<dl>" + "".join(f"<dt>{inline(t)}</dt><dd>{inline(d)}</dd>" for t, d in dl) + "</dl>")
        dl = []
    def flush():
        nonlocal para, items, kind
        flush_dl()
        if para:
            out.append(f"<p>{inline(' '.join(para))}</p>")
        if items:
            out.append(f"<{kind}>" + "".join(f"<li>{inline(i)}</li>" for i in items) + f"</{kind}>")
        para, items, kind = [], [], None
    for line in md.splitlines():
        if code is not None:
            if line.startswith("```"):
                out.append("<pre><code>" + e("\n".join(code)) + "</code></pre>")
                code = None
            else:
                code.append(line)
            continue
        if line.startswith(": ") and (para or dl):        # definition: the term is the line(s) above
            if para:
                dl.append((" ".join(para), line[2:].strip()))
                para = []
            else:
                dl[-1] = (dl[-1][0], dl[-1][1] + " " + line[2:].strip())
            continue
        if dl and line.startswith("  ") and line.strip():  # the definition goes on
            dl[-1] = (dl[-1][0], dl[-1][1] + " " + line.strip())
            continue
        if line.startswith("```"):
            flush(); code = []
        elif line.startswith("|"):
            flush()
            if re.match(r"^\|[\s:|-]+\|$", line.strip()):
                continue                               # the |---|---| line
            tag = "th" if not out or not out[-1].startswith("<tr") else "td"
            out.append("<tr>" + "".join(f"<{tag}>{inline(c)}</{tag}>" for c in cells(line)) + "</tr>")
        elif re.match(r"^#{1,4} ", line):
            flush()
            n = len(line.split(" ")[0])
            text = line[n + 1:].strip()
            anchor = re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")     # as pandoc makes them
            out.append(f'<h{n} id="{anchor}">{inline(text)}</h{n}>')
        elif re.match(r"^\s*([-*]|\d+\.) ", line):
            k = "ol" if re.match(r"^\s*\d+\.", line) else "ul"
            if para or (kind and kind != k):
                flush()
            kind = k
            items.append(re.sub(r"^\s*([-*]|\d+\.) ", "", line))
        elif line.startswith("    ") and not para and not items:
            out.append("<pre><code>" + e(line[4:]) + "</code></pre>")
        elif not line.strip():
            flush()
        elif items and line.startswith("  "):
            items[-1] += " " + line.strip()
        else:
            para.append(line.strip())
    flush()
    html_out = "\n".join(out)
    # wrap table rows in a table; join neighbouring one-line code blocks
    html_out = re.sub(r"((?:<tr>.*</tr>\n?)+)", r'<div class="table-wrap"><table>\1</table></div>', html_out)
    return re.sub(r"</code></pre>\n?<pre><code>", "\n", html_out)


# ---------------------------------------------------------------- fields

def load_fields(refresh=True):
    """The fields of every table, with their rules, for the add/edit form.

    Read from `librefish-yaml template TABLE` (librefish-utils), so the form
    follows the same rules as the CLI; each field's comment there is its
    rule ("one of: ...", "1 to 10", "kg, over 0, up to 25000", ...). The
    result is saved in fields.json, which is used when librefish-yaml is
    not installed."""
    tool = shutil.which("librefish-yaml") if refresh else None
    if not tool:
        return json.loads(FIELDS_FILE.read_text(encoding="utf-8"))
    spec = {}
    try:
        for table in TABLES:
            txt = subprocess.run([tool, "template", table], capture_output=True, text=True,
                                 check=True).stdout
            fields, hints = [], {}
            for line in txt.splitlines():
                m = re.match(r"^# ([a-z_]+): (.+)$", line)       # the shape of a long text field
                if m:
                    hints[m.group(1)] = m.group(2)
                    continue
                m = re.match(r"^([a-z_]+):\s*(?:#\s*(.*))?$", line)
                if m:
                    fields.append({"key": m.group(1), "rule": (m.group(2) or "").strip(),
                                   "hint": hints.get(m.group(1), "")})
            spec[table] = fields
    except (OSError, subprocess.CalledProcessError):
        return json.loads(FIELDS_FILE.read_text(encoding="utf-8"))
    text = json.dumps(spec, indent=1) + "\n"
    try:
        if not FIELDS_FILE.is_file() or FIELDS_FILE.read_text(encoding="utf-8") != text:
            FIELDS_FILE.write_text(text, encoding="utf-8")
    except OSError:
        pass                                  # a read-only checkout: keep the old copy
    return spec


# ---------------------------------------------------------------- the site

class Site:
    def __init__(self, db, out):
        self.db_path = Path(db)
        self.db = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
        self.db.row_factory = sqlite3.Row
        self.out = Path(out)
        self.index = []          # search index entries
        self.thumbs = {}         # fish id -> (full image path, small image path)
        self.gallery = {}        # fish id -> list of image dicts
        self.geo = {}            # fish id -> list of map areas
        try:
            from PIL import Image          # optional: shrinks images
            self.pil = Image
        except ImportError:
            self.pil = None

    # ---------- data ----------
    def q(self, sql, *args):
        return self.db.execute(sql, args).fetchall()

    def load(self):
        rows = self.q("SELECT * FROM db_info")
        self.info = rows[0] if rows else {"last_rebuild_timestamp": "?", "schema_version": "?"}
        self.fish = self.q("SELECT * FROM fish ORDER BY common_name COLLATE NOCASE")
        self.families = {r["id"]: r for r in self.q("SELECT * FROM families ORDER BY name COLLATE NOCASE")}
        self.genera = {r["id"]: r for r in self.q("SELECT * FROM genera ORDER BY name COLLATE NOCASE")}
        self.baits = {r["id"]: r for r in self.q("SELECT * FROM baits ORDER BY name COLLATE NOCASE")}
        self.lures = {r["id"]: r for r in self.q("SELECT * FROM lures ORDER BY name COLLATE NOCASE")}
        self.rods = {r["id"]: r for r in self.q("SELECT * FROM rods ORDER BY name COLLATE NOCASE")}
        self.fish_by_id = {r["id"]: r for r in self.fish}

        def links(table, col):
            m = {}
            for r in self.q(f"SELECT fish_id, {col} FROM {table}"):
                m.setdefault(r[0], []).append(r[1])
            return m
        self.f_baits = links("fish_baits", "bait_id")
        self.f_lures = links("fish_lures", "lure_id")
        self.f_rods = links("fish_rods", "rod_id")
        self.r_baits, self.r_lures, self.r_rods = {}, {}, {}
        for src, dst in ((self.f_baits, self.r_baits), (self.f_lures, self.r_lures),
                         (self.f_rods, self.r_rods)):
            for fid, ids in src.items():
                for i in ids:
                    dst.setdefault(i, []).append(fid)
        # Look-alikes are one-way, as the CLI shows them: the ones a fish names.
        self.similar = links("fish_similar", "similar_id")

        for r in self.q("SELECT * FROM geo_areas"):
            self.geo.setdefault(r["fish_id"], []).append(
                {"lat": r["latitude"], "lon": r["longitude"], "r": r["radius_meters"],
                 "label": r["label"] or "", "country": r["country"] or ""})

    def fish_url(self, f):
        return entry_url("fish", f["scientific_name"])

    # ---------- images ----------
    def save_image(self, blob, dest_stem, size):
        """Write one image from the database; returns the file name.

        With Pillow: shrunk to fit size x size, as WebP, kept in .cache/
        so a rebuild only converts new or changed images. Without: the
        original bytes, as stored."""
        if self.pil:
            import hashlib
            import io
            path = dest_stem.with_suffix(".webp")
            cached = CACHE_DIR / f"{hashlib.sha256(blob).hexdigest()}-{size}.webp"
            if not cached.is_file():
                CACHE_DIR.mkdir(parents=True, exist_ok=True)
                with self.pil.open(io.BytesIO(blob)) as im:
                    im.thumbnail((size, size))
                    if im.mode not in ("RGB", "RGBA"):
                        im = im.convert("RGBA")
                    tmp = cached.with_suffix(f".{os.getpid()}.tmp")
                    im.save(tmp, "WEBP", quality=84, method=4)
                    os.replace(tmp, cached)
            shutil.copyfile(cached, path)
            return path.name
        kind = "png" if blob[:4] == b"\x89PNG" else "webp" if blob[8:12] == b"WEBP" else "jpg"
        path = dest_stem.with_suffix("." + kind)
        path.write_bytes(blob)
        return path.name

    def write_images(self):
        d = self.out / "img" / "fish"
        captions, primaries = {}, {}
        for r in self.q("SELECT fish_id, blob, caption FROM images WHERE role='thumbnail' AND fish_id IS NOT NULL"):
            f = self.fish_by_id.get(r["fish_id"])
            if not f:
                continue
            d.mkdir(parents=True, exist_ok=True)
            slug = slugify(f["scientific_name"])
            full = self.save_image(r["blob"], d / slug, 1200)
            small = self.save_image(r["blob"], d / f"{slug}-384", 384)
            self.thumbs[f["id"]] = (f"img/fish/{full}", f"img/fish/{small}")
            captions[f["id"]] = r["caption"]
        pd = self.out / "img" / "primary"
        for r in self.q("SELECT fish_id, blob, caption FROM images WHERE role='primary_photo' AND fish_id IS NOT NULL"):
            f = self.fish_by_id.get(r["fish_id"])
            if not f:
                continue
            pd.mkdir(parents=True, exist_ok=True)
            name = self.save_image(r["blob"], pd / slugify(f["scientific_name"]), 1200)
            primaries[f["id"]] = (f"img/primary/{name}", r["caption"])
        for f in self.fish:
            g = []
            if f["id"] in primaries:
                g.append({"src": primaries[f["id"]][0], "kind": "Photo", "caption": primaries[f["id"]][1]})
            if f["id"] in self.thumbs:
                g.append({"src": self.thumbs[f["id"]][0], "kind": "Picture", "caption": captions.get(f["id"])})
            if g:
                self.gallery[f["id"]] = g

    # ---------- page shell ----------
    # ---------- brand images: static/brand/ (tools/make_brand.py) ----------
    def brand(self, name):
        """True when static/brand/NAME exists (the drawn title and logo)."""
        return (HERE / "static" / "brand" / name).is_file()

    def brand_html(self, root):
        """The header title: the drawn wide title, else the plain mark and name."""
        if self.brand("wordmark.png"):
            return f'<img class="brand-word" src="{root}static/brand/wordmark.png" alt="LibreFish">'
        return f"{LOGO_SVG}LibreFish"

    def footer_title(self, root):
        """The stacked title in the footer's bottom right corner."""
        if not self.brand("title.png"):
            return ""
        return (f'<a class="footer-title" href="{root}index.html">'
                f'<img src="{root}static/brand/title.png" alt="LibreFish"></a>')

    def icons_html(self, root):
        if self.brand("favicon.png"):
            html_ = f'<link rel="icon" type="image/png" href="{root}static/brand/favicon.png">'
            if self.brand("apple-touch-icon.png"):
                html_ += f'\n<link rel="apple-touch-icon" href="{root}static/brand/apple-touch-icon.png">'
            return html_
        return f'<link rel="icon" type="image/svg+xml" href="{root}static/favicon.svg">'

    def page(self, path, title, body, root, current="", extra_head="", desc=""):
        nav = [("index.html", "Home", "home"), ("browse.html?type=fish", "Fish", "fish"),
               ("families.html", "Families", "families"), ("browse.html?type=bait", "Baits", "bait"),
               ("browse.html?type=lure", "Lures", "lure"), ("browse.html?type=rod", "Rods", "rod"),
               ("browse.html?type=all", "Everything", "all"), ("identify.html", "What fish?", "identify"),
               ("edit.html", "Add", "edit"), ("docs/index.html", "Docs", "docs")]
        nav_html = "".join(
            f'<a href="{root}{h}"{" aria-current=\"page\"" if k == current else ""}>{t}</a>'
            for h, t, k in nav)
        meta_desc = f'<meta name="description" content="{e(desc)}">' if desc else ""
        doc = f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{e(title)} · LibreFish</title>
{meta_desc}
<meta name="color-scheme" content="light dark">
<script src="{root}static/boot.js"></script>
<link rel="stylesheet" href="{root}static/style.css">
{self.icons_html(root)}
{extra_head}
</head>
<body data-root="{root}">
<a class="skip" href="#main">Skip to content</a>
<header class="site-header">
 <div class="topbar">
  <div class="wrap bar">
    <a class="brand" href="{root}index.html">{self.brand_html(root)}</a>
    <form class="searchbox" action="{root}browse.html" role="search">
      <input type="search" name="q" placeholder="Search fish and gear (try Lepomis*)" aria-label="Search">
      <input type="hidden" name="type" value="all">
      <button type="submit">Search</button>
    </form>
    <div class="toggles">
      <button class="units-toggle" type="button" title="Units: both / metric / imperial">Both</button>
      <button class="theme-toggle" type="button" aria-label="Toggle dark mode">☾</button>
    </div>
  </div>
 </div>
 <div class="navbar"><nav class="nav wrap" aria-label="Main">{nav_html}</nav></div>
</header>
<main id="main" class="wrap">
{body}
</main>
<footer class="site-footer">
  <div class="wrap">
    <p>LibreFish web UI · database <code>{e(self.db_path.name)}</code>, built
    {e(self.info["last_rebuild_timestamp"])} UTC (schema v{e(self.info["schema_version"])}) ·
    <a href="{root}docs/index.html">Docs</a> · <a href="{ONLINE_DOCS}">Online documentation</a></p>
    {self.footer_title(root)}
  </div>
</footer>
<script src="{root}static/app.js"></script>
</body>
</html>
"""
        p = self.out / path
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(doc, encoding="utf-8")

    def edit_link(self, table, name, root):
        """The "Edit" button on an entry page (needs server.py to save)."""
        return (f'<p class="edit-bar"><a class="btn ghost" href="{root}edit.html?table={table}'
                f'&amp;name={e(name)}">Edit this entry</a></p>')

    # ---------- small pieces ----------
    def thumb_img(self, fid, root, small=True):
        t = self.thumbs.get(fid)
        if not t:
            return FISH_SVG
        return f'<img loading="lazy" src="{root}{t[1] if small else t[0]}" alt="">'

    def water_chip(self, w):
        return f'<span class="chip">{e(label(w))}</span>' if w else ""

    def fish_card(self, f, root):
        tags = self.water_chip(f["water_type"])
        if f["population_level"]:
            tags += (f'<span class="chip" title="{e(IUCN.get(f["population_level"]))}">'
                     f'{e(f["population_level"])}</span>')
        return (f'<a class="card" href="{root}{self.fish_url(f)}"><div class="thumb">'
                f'{self.thumb_img(f["id"], root)}</div><div class="body">'
                f'<div class="name">{e(f["common_name"])}</div>'
                f'<div class="sub sci">{e(f["scientific_name"])}</div>'
                f'<div class="tags">{tags}</div></div></a>')

    def fish_mini(self, f, root):
        return (f'<a href="{root}{self.fish_url(f)}">{self.thumb_img(f["id"], root)}'
                f'<span><b>{e(f["common_name"])}</b><small class="sci">{e(f["scientific_name"])}</small></span></a>')

    def gear_mini(self, kind, row, root, sub=""):
        return (f'<a href="{root}{entry_url(kind, row["name"])}">'
                f'<span><b>{e(row["name"])}</b><small>{e(sub)}</small></span></a>')

    def gallery_html(self, f, root):
        g = self.gallery.get(f["id"])
        if not g:
            return f'<figure class="gallery empty-fig">{FISH_SVG}<figcaption>No image</figcaption></figure>'
        slides = ""
        for i, im in enumerate(g):
            cap = f'<span class="kind">{e(im["kind"])}</span>' + (f' {e(im["caption"])}' if im["caption"] else "")
            slides += (f'<figure class="slide" aria-label="Image {i + 1} of {len(g)}">'
                       f'<div class="frame"><img src="{root}{im["src"]}" alt="{e(f["common_name"])}"'
                       f'{" loading=\"lazy\"" if i else ""}></div><figcaption>{cap}</figcaption></figure>')
        nav = ""
        if len(g) > 1:
            nav = ('<button class="gnav prev" type="button" aria-label="Previous image">‹</button>'
                   '<button class="gnav next" type="button" aria-label="Next image">›</button>'
                   f'<div class="gcount" aria-live="polite">1 / {len(g)}</div>')
        return f'<div class="gallery" data-count="{len(g)}"><div class="slides" tabindex="0">{slides}</div>{nav}</div>'

    # ---------- pages ----------
    def build_fish(self):
        root = "../"
        for f in self.fish:
            fam = self.families.get(f["family_id"])
            gen = self.genera.get(f["genus_id"])
            crumbs = ['<a href="../families.html">Families</a>']
            if fam:
                crumbs.append(f'<a href="../{entry_url("family", fam["name"])}">{e(fam["name"])}</a>')
            if gen:
                crumbs.append(f'<a href="../{entry_url("genus", gen["name"])}" class="sci">{e(gen["name"])}</a>')
            crumbs.append(f'<span class="sci">{e(f["scientific_name"])}</span>')

            badges = self.water_chip(f["water_type"])
            for k in ("habitat_type", "migration", "edibility_status"):
                if f[k]:
                    badges += f'<span class="chip">{e(label(f[k]))}</span>'
            if f["danger"] and f["danger"] != "harmless":
                badges += f'<span class="chip danger">⚠ {e(label(f["danger"]))}</span>'
            if f["population_level"]:
                pl = f["population_level"]
                badges += f'<span class="chip">IUCN {e(pl)} · {e(IUCN.get(pl, ""))}</span>'

            aka = split_list(f["other_names"])
            aka_html = f'<p class="aka">Also called: {e(", ".join(aka))}</p>' if aka else ""
            summary = first_sentence(f["description"])
            lede = f'<p class="lede">{e(summary)}</p>' if summary else ""

            facts = [
                ("Common length", meas(f["common_length_min"], f["common_length_max"], "cm")),
                ("Record length", meas(f["record_length"], None, "cm")),
                ("Common weight", meas(f["common_weight_min"], f["common_weight_max"], "kg")),
                ("Record weight", meas(f["record_weight"], None, "kg")),
                ("Depth", meas(f["depth_min"], f["depth_max"], "m")),
                ("Water temp", meas(f["water_temp_min"], f["water_temp_max"], "C")),
                ("Speed", meas(f["speed_min"], f["speed_max"], "kmh")),
                ("Lifespan", e(f"{num(f['lifespan'])} years") if f["lifespan"] else None),
                ("Activity", e(label(f["activity"])) or None),
                ("Diet", e(label(f["diet"])) or None),
                ("Feeding zone", e(label(f["feeding_zone"])) or None),
                ("Hunting", e(label(f["hunting_strategy"])) or None),
                ("Social", e(label(f["social_structure"])) or None),
                ("Danger", e(label(f["danger"])) or None),
                ("From shore", {1: "Yes", 0: "No"}.get(f["caught_from_land"])),
            ]
            facts_html = "".join(f'<div class="fact"><div class="k">{k}</div><div class="v">{v}</div></div>'
                                 for k, v in facts if v)

            meters = ""
            for k, name in (("catchability", "Catchability"), ("fight", "Fight"), ("rarity", "Rarity")):
                if f[k]:
                    meters += (f'<div class="meter"><span>{name}</span><span class="track">'
                               f'<span class="fill" style="width:{int(f[k]) * 10}%"></span></span>'
                               f'<b>{int(f[k])}/10</b></div>')
            months = ""
            am = f["active_months"]
            if am is not None:
                cells = "".join(f'<span class="{"on" if am >> i & 1 else ""}" title="{MONTH_NAMES[i]}">{MONTHS[i]}</span>'
                                for i in range(12))
                months = f'<h3 class="months-h">Active months</h3><div class="months">{cells}</div>'

            chips = ""
            for k, name in (("structure", "Structure"), ("catching_techniques", "Techniques"), ("other_gear", "Other gear")):
                items = split_list(f[k])
                if items:
                    chips += f'<p><b>{name}:</b> ' + " ".join(f'<span class="chip">{e(i)}</span>' for i in items) + "</p>"

            gear = ""
            for title, ids, table, kind, subk in (
                    ("Lures", self.f_lures.get(f["id"], []), self.lures, "lure", "lure_type"),
                    ("Baits", self.f_baits.get(f["id"], []), self.baits, "bait", "bait_type"),
                    ("Rods and setups", self.f_rods.get(f["id"], []), self.rods, "rod", "technique")):
                rows = sorted((table[i] for i in ids if i in table), key=lambda r: r["name"].lower())
                if rows:
                    gear += (f'<section class="section"><h2>{title}</h2><div class="mini">'
                             + "".join(self.gear_mini(kind, r, root, label(r[subk])) for r in rows) + "</div></section>")
            sim = sorted((self.fish_by_id[i] for i in self.similar.get(f["id"], ()) if i in self.fish_by_id),
                         key=lambda r: r["common_name"].lower())
            if sim:
                gear += ('<section class="section"><h2>Similar species</h2><div class="mini">'
                         + "".join(self.fish_mini(s, root) for s in sim) + "</div></section>")

            # map: nothing is loaded from OpenStreetMap until "Show map" is pressed
            pts = self.geo.get(f["id"])
            if pts:
                map_html = (f'<section class="section"><h2>Where it lives</h2>'
                            f'<div class="map" data-points="{e(json.dumps(pts))}">'
                            f'<div class="map-cover"><button class="btn load-map" type="button">Show map</button>'
                            f'<p class="hint">{len(pts)} area(s). The map tiles come from OpenStreetMap (needs a connection).</p>'
                            f'</div></div></section>')
            else:
                map_html = ('<section class="section"><h2>Where it lives</h2>'
                            '<p class="empty">No map areas yet (the <code>geo</code> field).</p></section>')

            prose = "".join(f'<section class="section prose"><h2>{name}</h2>{paragraphs(f[k])}</section>'
                            for k, name in TEXT_FIELDS if f[k])
            sources = [s for s in (f["sources"] or "").splitlines() if s.strip()]
            src_html = ('<section class="section"><h2>Sources</h2><ul class="sources">'
                        + "".join(f"<li>{linkify(s)}</li>" for s in sources) + "</ul></section>") if sources else ""

            body = f"""
<p class="crumbs">{' › '.join(crumbs)}</p>
<div class="entry-head">
  <div class="entry-media">{self.gallery_html(f, root)}</div>
  <div>
    <h1>{e(f["common_name"])}</h1>
    <div class="sci muted big-sci">{e(f["scientific_name"])}</div>
    {aka_html}
    {lede}
    <div class="badges">{badges}</div>
    <div class="facts">{facts_html}</div>
    <div class="meters">{meters}</div>
    {months}
  </div>
</div>
{chips and f'<div class="section">{chips}</div>'}
{gear}
{map_html}
{prose}
{src_html}
<p class="muted section small">Added {e(f["date_added"])} · updated {e(f["date_updated"])}</p>
{self.edit_link("fish", f["scientific_name"], root)}
"""
            self.page(self.fish_url(f), f["common_name"], body, root, "fish", desc=summary)
            self.index.append({"k": "fish", "n": f["common_name"], "s": f["scientific_name"],
                               "u": self.fish_url(f), "t": self.thumbs.get(f["id"], (None, None))[1],
                               "w": f["water_type"] or "", "iu": f["population_level"] or "",
                               "f": [f["common_name"], f["scientific_name"]] + aka})

    def build_taxa(self):
        root = "../"
        by_family, by_genus = {}, {}
        for f in self.fish:
            by_family.setdefault(f["family_id"], []).append(f)
            by_genus.setdefault(f["genus_id"], []).append(f)
        genus_family = {f["genus_id"]: f["family_id"] for f in self.fish if f["genus_id"] and f["family_id"]}

        for fid, fam in self.families.items():
            members = by_family.get(fid, [])
            gens = sorted({f["genus_id"] for f in members if f["genus_id"] in self.genera},
                          key=lambda g: self.genera[g]["name"].lower())
            gen_links = " ".join(f'<a class="chip sci" href="../{entry_url("genus", self.genera[g]["name"])}">'
                                 f'{e(self.genera[g]["name"])}</a>' for g in gens)
            body = (f'<p class="crumbs"><a href="../families.html">Families</a> › {e(fam["name"])}</p>'
                    f'<h1>{e(fam["name"])}</h1><p class="muted">Family · {len(members)} fish · {len(gens)} genera</p>'
                    + (f'<div class="prose">{paragraphs(fam["description"])}</div>' if fam["description"] else "")
                    + (f'<h2>Genera</h2><div class="badges">{gen_links}</div>' if gens else "")
                    + '<h2>Fish</h2>'
                    + ('<div class="grid">' + "".join(self.fish_card(f, root) for f in members) + "</div>"
                       if members else '<p class="empty">No fish in this family yet.</p>')
                    + self.edit_link("family", fam["name"], root))
            url = entry_url("family", fam["name"])
            self.page(url, fam["name"], body, root, "families")
            self.index.append({"k": "family", "n": fam["name"], "u": url, "sub": f"Family · {len(members)} fish",
                               "t": next((self.thumbs[f["id"]][1] for f in members if f["id"] in self.thumbs), None),
                               "w": "", "f": [fam["name"]]})

        for gid, gen in self.genera.items():
            members = by_genus.get(gid, [])
            fam = self.families.get(genus_family.get(gid))
            crumbs = '<a href="../families.html">Families</a> › '
            if fam:
                crumbs += f'<a href="../{entry_url("family", fam["name"])}">{e(fam["name"])}</a> › '
            body = (f'<p class="crumbs">{crumbs}<span class="sci">{e(gen["name"])}</span></p>'
                    f'<h1 class="sci">{e(gen["name"])}</h1><p class="muted">Genus · {len(members)} fish</p>'
                    + (f'<div class="prose">{paragraphs(gen["description"])}</div>' if gen["description"] else "")
                    + ('<div class="grid section">' + "".join(self.fish_card(f, root) for f in members) + "</div>"
                       if members else '<p class="empty">No fish in this genus yet.</p>')
                    + self.edit_link("genus", gen["name"], root))
            url = entry_url("genus", gen["name"])
            self.page(url, gen["name"], body, root, "families")
            self.index.append({"k": "genus", "n": gen["name"], "u": url, "sub": f"Genus · {len(members)} fish",
                               "t": next((self.thumbs[f["id"]][1] for f in members if f["id"] in self.thumbs), None),
                               "w": "", "f": [gen["name"]]})

        rows = "".join(
            f'<li><a href="{entry_url("family", fam["name"])}">{e(fam["name"])}</a> '
            f'<span class="muted">{len(by_family.get(fid, []))} fish</span></li>'
            for fid, fam in self.families.items())
        self.page("families.html", "Families",
                  f'<h1>Families</h1><p class="muted">{len(self.families)} families, {len(self.genera)} genera.</p>'
                  + (f'<ul class="az">{rows}</ul>' if rows else '<p class="empty">No families yet.</p>'),
                  "", "families")

    def gear_fields(self, kind, r):
        if kind == "bait":
            return [("Type", e(label(r["bait_type"])))]
        if kind == "lure":
            return [("Type", e(label(r["lure_type"]))),
                    ("Weight", meas(r["weight_min"], r["weight_max"], "g")),
                    ("Running depth", meas(r["running_depth_min"], r["running_depth_max"], "m"))]
        hook = (f'{r["hook_size_min"]}–{r["hook_size_max"]}' if r["hook_size_min"] and r["hook_size_max"]
                and r["hook_size_min"] != r["hook_size_max"] else r["hook_size_min"] or r["hook_size_max"])
        fly = None
        if r["fly_line_weight_min"] or r["fly_line_weight_max"]:
            lo, hi = r["fly_line_weight_min"], r["fly_line_weight_max"]
            fly = f"{lo}–{hi} wt" if lo and hi and lo != hi else f"{lo or hi} wt"
        return [("Reel", e(label(r["reel_type"]))), ("Technique", e(label(r["technique"]))),
                ("Rod length", meas(r["rod_length_min"], r["rod_length_max"], "rod")),
                ("Lure weight", meas(r["lure_weight_min"], r["lure_weight_max"], "g")),
                ("Line", e(label(r["line_type"]))),
                ("Line test", meas(r["line_test_min"], r["line_test_max"], "lbt")),
                ("Fly line", e(fly)), ("Leader", e(label(r["leader_type"]))),
                ("Leader test", meas(r["leader_test"], None, "lbt")),
                ("Hook", e(label(r["hook_type"]))), ("Hook size", e(hook))]

    def build_gear(self):
        root = "../"
        names = {"bait": "Bait", "lure": "Lure", "rod": "Rod"}
        for kind, table, rev, subk in (("bait", self.baits, self.r_baits, "bait_type"),
                                       ("lure", self.lures, self.r_lures, "lure_type"),
                                       ("rod", self.rods, self.r_rods, "technique")):
            imgdir = self.out / "img" / kind
            for gid, r in table.items():
                fish = sorted((self.fish_by_id[i] for i in rev.get(gid, []) if i in self.fish_by_id),
                              key=lambda f: f["common_name"].lower())
                thumb = None
                img = self.q(f"SELECT blob FROM images WHERE role='thumbnail' AND {kind}_id = ?", gid)
                if img:
                    imgdir.mkdir(parents=True, exist_ok=True)
                    thumb = f"img/{kind}/" + self.save_image(img[0]["blob"], imgdir / slugify(r["name"]), 900)
                facts = "".join(f'<div class="fact"><div class="k">{k}</div><div class="v">{v}</div></div>'
                                for k, v in self.gear_fields(kind, r) if v)
                body = (f'<p class="crumbs"><a href="../browse.html?type={kind}">{names[kind]}s</a> › {e(r["name"])}</p>'
                        f'<h1>{e(r["name"])}</h1><p class="muted">{names[kind]}</p>'
                        + f'<div class="gear-top{" has-img" if thumb else ""}">'
                        + (f'<img class="gear-img" src="{root}{thumb}" alt="{e(r["name"])}">' if thumb else "")
                        + '<div class="gear-info">'
                        + (f'<div class="facts">{facts}</div>' if facts else "")
                        + (f'<div class="prose section">{paragraphs(r["description"])}</div>' if r["description"] else "")
                        + '</div></div>'
                        + f'<h2>Fish caught with it ({len(fish)})</h2>'
                        + ('<div class="grid">' + "".join(self.fish_card(f, root) for f in fish) + "</div>"
                           if fish else '<p class="empty">No fish linked yet.</p>')
                        + self.edit_link(kind, r["name"], root))
                url = entry_url(kind, r["name"])
                self.page(url, r["name"], body, root, kind)
                sub = label(r[subk])
                self.index.append({"k": kind, "n": r["name"], "u": url, "w": "",
                                   "sub": names[kind] + (f" · {sub}" if sub else "") + f" · {len(fish)} fish",
                                   "t": thumb, "f": [r["name"]]})

    def build_browse(self):
        js = "window.LF_INDEX=" + json.dumps(self.index, ensure_ascii=False, separators=(",", ":")) + ";"
        (self.out / "search-index.js").write_text(js, encoding="utf-8")
        types = [("fish", "Fish"), ("family", "Families"), ("genus", "Genera"), ("bait", "Baits"),
                 ("lure", "Lures"), ("rod", "Rods"), ("all", "Everything")]
        waters = [("", "Any water"), ("freshwater", "Freshwater"), ("marine", "Marine"), ("brackish", "Brackish")]
        tb = "".join(f'<button type="button" data-value="{v}" aria-pressed="{str(v == "fish").lower()}">{t}</button>' for v, t in types)
        wb = "".join(f'<button type="button" data-value="{v}" aria-pressed="{str(v == "").lower()}">{t}</button>' for v, t in waters)
        body = f"""
<h1>Browse and search</h1>
<div class="toolbar">
  <input id="q" type="search" placeholder="Search names, e.g. bass, Lepomis*, *Trout" aria-label="Search entries" autocomplete="off">
  <div class="filters" data-group="type" role="group" aria-label="Entry type">{tb}</div>
  <div class="filters" data-group="water" role="group" aria-label="Water type">{wb}</div>
  <div class="hint"><span id="count"></span> · Plain words match anywhere, any case (like <code>librefish search -G</code>).
  A pattern with <code>*</code> or <code>?</code> is a glob: whole name, case-sensitive (like <code>librefish search 'Lepomis*'</code>).</div>
</div>
<div id="results" class="grid" aria-live="polite"></div>
<noscript><p>Search needs JavaScript. Every fish is also listed on the <a href="index.html#az">home page</a>.</p></noscript>
"""
        self.page("browse.html", "Browse", body, "", "", extra_head='<script src="search-index.js"></script>')

    def build_home(self):
        counts = (f"{len(self.fish)} fish · {len(self.families)} families · {len(self.genera)} genera · "
                  f"{len(self.baits)} baits · {len(self.lures)} lures · {len(self.rods)} rods")
        az = "".join(f'<li><a href="{self.fish_url(f)}">{e(f["common_name"])}</a> '
                     f'<span class="sci muted">{e(f["scientific_name"])}</span></li>' for f in self.fish)
        if not az:
            az_html = ('<p class="empty">This database has no fish yet. '
                       '<a href="edit.html?table=fish">Add the first one</a>.</p>')
        else:
            az_html = f'<ul class="az">{az}</ul>'
        logo = ('<img class="hero-logo" src="static/brand/logo.png" alt="" aria-hidden="true">'
                if self.brand("logo.png") else "")
        body = f"""
<section class="hero{" with-art" if logo else ""}">
  {logo}
  <div class="hero-text">
    <h1>LibreFish</h1>
    <p>A fish and fishing reference, built from your own LibreFish database
    (<code>{e(self.db_path.name)}</code>): {counts}.</p>
    <div class="cta">
      <a class="btn" href="browse.html?type=fish">Browse the fish</a>
      <a class="btn ghost" href="#start">Get started</a>
    </div>
  </div>
</section>

<section class="panel" id="start">
  <h2>Getting started</h2>
  <ul>
    <li><b>Find something:</b> the search bar at the top, or <a href="browse.html?type=fish">browse</a> fish,
    <a href="families.html">families</a>, <a href="browse.html?type=bait">baits</a>,
    <a href="browse.html?type=lure">lures</a> and <a href="browse.html?type=rod">rods</a>.</li>
    <li><b>Add or change an entry:</b> <a href="edit.html">Add</a> in the menu, or "Edit this entry" at the
    bottom of any page. Saving needs the web UI started with <code>python3 server.py</code>.</li>
    <li><b>Name a fish from a photo:</b> <a href="identify.html">What fish is this?</a> (needs an AI API key).</li>
    <li><b>Help:</b> <a href="docs/usage.html">using this web UI</a> (setting up a database, managing it,
    API keys), the <a href="docs/index.html">offline docs</a> (with the <code>librefish</code> manual pages),
    and the full <a href="{ONLINE_DOCS}">online documentation</a> for the web UI and the
    <code>librefish</code> command-line tools.</li>
  </ul>
</section>

<h2 id="az">All fish (A–Z)</h2>
{az_html}
"""
        self.page("index.html", "Home", body, "", "home")

    def build_identify(self):
        body = """
<h1>What fish is this?</h1>
<p class="lede">Choose or take a photo of a fish: an AI model suggests the species and links to its entry
in your database.</p>
<p class="muted">AI identifications can be wrong. Check the features in the entry before you rely on one,
and always check local rules before keeping a fish.</p>
<div id="fishid" class="fishid">
  <form id="fishid-form" class="panel">
    <label class="fishid-drop">
      <input type="file" id="fishid-file" accept="image/*">
      <span>Take a photo or choose one</span>
    </label>
    <img id="fishid-preview" alt="" hidden>
    <p class="muted small">Best results: the whole fish, side-on, in daylight. The photo is shrunk and its
    location data removed before it is sent to the AI service; it is not stored.</p>
    <button class="btn" id="fishid-go" type="submit" disabled>Identify</button>
    <p class="muted" id="fishid-left"></p>
  </form>
  <div id="fishid-out" aria-live="polite"></div>
</div>
<p class="muted small">Needs <code>python3 server.py</code> and an API key: see
<a href="docs/usage.html#what-fish-is-this">the docs</a>.</p>
"""
        self.page("identify.html", "What fish is this?", body, "", "identify")

    def build_edit(self):
        """The add/edit form. It needs server.py: the server hands each saved
        entry to the librefish program (the only thing that writes to a
        LibreFish database) and rebuilds the site."""
        data = {
            "spec": load_fields(),
            "names": {
                "fish": sorted((f["scientific_name"] for f in self.fish), key=str.lower),
                "family": sorted((r["name"] for r in self.families.values()), key=str.lower),
                "genus": sorted((r["name"] for r in self.genera.values()), key=str.lower),
                "bait": sorted((r["name"] for r in self.baits.values()), key=str.lower),
                "lure": sorted((r["name"] for r in self.lures.values()), key=str.lower),
                "rod": sorted((r["name"] for r in self.rods.values()), key=str.lower),
            },
        }
        blob = json.dumps(data, ensure_ascii=False).replace("</", "<\\/")
        tabs = "".join(f'<button type="button" class="chip" data-table="{t}">{n}</button>' for t, n in
                       (("fish", "Fish"), ("bait", "Bait"), ("lure", "Lure"), ("rod", "Rod setup"),
                        ("family", "Family"), ("genus", "Genus")))
        body = f"""
<h1 id="edit-title">Add an entry</h1>
<p class="muted">Fill in what you know and leave the rest empty. Saving checks the entry with the same rules
as the <code>librefish</code> command, writes it to your database, and rebuilds these pages.
Measurements are metric (cm, kg, °C, meters).</p>
<p id="edit-status" class="notice" hidden></p>
<div class="edit-tables" role="tablist">{tabs}</div>
<form id="edit-form" class="panel edit-form" novalidate></form>
<div id="edit-out" class="panel" hidden aria-live="polite"></div>
<script type="application/json" id="edit-data">{blob}</script>
"""
        self.page("edit.html", "Add or edit", body, "", "edit")

    def build_docs(self):
        """docs/ -> docs/*.html: this web UI's guide, its README and the
        librefish manual pages, readable offline (docsite.py)."""
        import docsite
        return docsite.build(self, DOCS_DIR, markdown_to_html, online=ONLINE_DOCS)

    def build(self):
        if self.out.exists():
            shutil.rmtree(self.out)
        self.out.mkdir(parents=True)
        shutil.copytree(HERE / "static", self.out / "static")
        (self.out / "static" / "boot.js").write_text(BOOT_JS, encoding="utf-8")
        (self.out / "static" / "favicon.svg").write_text(
            LOGO_SVG.replace(' aria-hidden="true"', ' xmlns="http://www.w3.org/2000/svg"'), encoding="utf-8")
        self.load()
        self.write_images()
        self.build_fish()
        self.build_taxa()
        self.build_gear()
        self.build_browse()
        self.build_home()
        self.build_identify()
        self.build_edit()
        self.build_docs()
        self.db.close()


def build_site(db, out):
    """Build the whole site; returns the number of pages. Used by server.py."""
    Site(db, out).build()
    return sum(1 for _ in Path(out).rglob("*.html"))


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--db", default=os.environ.get("LIBREFISH_DB_PATH", ""),
                    help="the LibreFish database file (default: $LIBREFISH_DB_PATH)")
    ap.add_argument("--out", default=str(HERE / "build"), help="output folder (default: build/)")
    a = ap.parse_args()
    if not a.db:
        sys.exit("build.py: no database given: --db PATH (or set LIBREFISH_DB_PATH).\n"
                 "A new, empty one: librefish -p PATH init")
    if not os.path.isfile(a.db):
        sys.exit(f"build.py: database not found: {a.db}")
    pages = build_site(a.db, a.out)
    print(f"built {pages} pages into {a.out} at {datetime.datetime.now():%Y-%m-%d %H:%M}")


if __name__ == "__main__":
    main()
