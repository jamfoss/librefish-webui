"""The Docs section: a folder of Markdown files -> docs/ pages.

Used by librefish-webui (docs/ in that repository: the offline docs) and
by the LibreFish website (librefish.org/docs), which share this file.

Layout of the source folder:

    index.md              the landing page (docs/index.html)
    USAGE.md, ...         other top-level pages (docs/usage.html, ...)
    cli/                  a section (docs/cli/): one page per .md file
      index.md            optional: the section's own intro
      librefish.1.md      a man page source (pandoc's man format is understood)
      order.txt           optional: the order of the pages, one file name per
                          line, optionally followed by a tab and where the
                          file was copied from (update-docs.sh writes it)
      picture.png         images beside a page are copied with it

Page titles come from the front matter's `title:` (a man page's
"LIBREFISH" + "section: 1" becomes "librefish(1)"), else from the first
"# Heading", else from the file name. Links between the Markdown files
(`foo.md`, `docs/foo.md`, `../cli/foo.md#options`) are turned into links
between the pages. Every page goes into the site search.
"""
import html
import re
import shutil
from pathlib import Path

# Names for the usual sections; any other folder is named from its index.md
# title, or its folder name.
SECTION_TITLES = {"cli": "Command-line tools", "webui": "Web UI", "data": "Data and contributing",
                  "api": "API", "app": "Android app"}
SECTION_ORDER = ["webui", "cli", "data", "api", "app"]
IMAGE_EXTS = (".png", ".jpg", ".jpeg", ".webp", ".svg", ".gif")
# Where a copied page's other files can be read online. A link to a file
# that was not copied (LICENSE, a source file, ...) goes there; in a copy
# from a repository not listed here, such a link becomes plain text.
REPO_URLS = {"librefish-utils": "https://github.com/jamfoss/librefish-utils/blob/main/",
             "librefish-webui": "https://github.com/jamfoss/librefish-webui/blob/main/"}


def e(value):
    return html.escape("" if value is None else str(value), quote=True)


def front_matter(text):
    """'---' front matter with simple `key: value` lines -> (dict, body)."""
    meta = {}
    if text.startswith("---\n"):
        end = text.find("\n---", 4)
        if end != -1:
            for line in text[4:end].splitlines():
                if ":" in line and not line.lstrip().startswith("#"):
                    k, v = line.split(":", 1)
                    meta[k.strip()] = v.strip().strip("'\"")
            text = text[end + 4:].lstrip("\n")
    return meta, text


def shift_headings(md):
    """'# X' -> '## X' (outside code blocks), so the page title stays the
    only top-level heading."""
    out, fence = [], False
    for line in md.splitlines():
        if line.startswith("```") or line.startswith("~~~"):
            fence = not fence
        elif not fence and re.match(r"^#{1,5} ", line):
            line = "#" + line
        out.append(line)
    return "\n".join(out) + "\n"


def plain_images(md):
    """README-style raw HTML images -> Markdown: `<p align="center">` /
    `</p>` lines are dropped and `<img src="x" alt="y">` becomes ![y](x).
    Raw HTML is otherwise not passed through (it shows as text), so this
    keeps a centred logo at the end of a README from appearing as code."""
    out = []
    for line in md.splitlines():
        if re.match(r"^\s*</?(p|div|center)( [^>]*)?>\s*$", line, re.I):
            continue
        def img(m):
            tag = m.group(0)
            src = re.search(r'src="([^"]+)"', tag)
            alt = re.search(r'alt="([^"]*)"', tag)
            return f"![{alt.group(1) if alt else ''}]({src.group(1)})" if src else ""
        if re.match(r"^\s*<img\b[^>]*>\s*$", line, re.I):
            line = line.strip()            # indented, it would read as a code block
        out.append(re.sub(r"<img\b[^>]*>", img, line, flags=re.I))
    return "\n".join(out) + "\n"


def first_text(md):
    """The first plain paragraph, for the search index and page summaries."""
    for block in re.split(r"\n\s*\n", md):
        b = block.strip()
        if b and not re.match(r"^(#|```|\||[-*] |\d+\. |: |    |<|!\[)", b):
            t = re.sub(r"[*_`\[\]]|\(https?://[^)]*\)|\([\w./#-]+\.md[^)]*\)", "", " ".join(b.split()))
            return t[:200]
    return ""


class Page:
    def __init__(self, path, section, slug):
        text = path.read_text(encoding="utf-8")
        self.meta, body = front_matter(text)
        body = plain_images(body)
        self.path, self.section, self.slug = path, section, slug
        title = self.meta.get("title", "")
        if title and self.meta.get("section"):                 # a man page
            title = f"{title.lower()}({self.meta['section']})"
            self.man = True
        else:
            self.man = False
        if not title:
            m = re.match(r"^# (.+)\n", body)
            if m:
                title = m.group(1).strip()
                body = body[m.end():]
        self.title = title or path.stem.replace("_", " ").replace("-", " ")
        if re.search(r"^# ", body, re.M):
            body = shift_headings(body)
        self.body = body
        self.summary = self.meta.get("summary", "") or first_text(body)
        self.source = ""                                        # set from order.txt

    @property
    def url(self):                                              # relative to docs/
        return f"{self.section}/{self.slug}.html" if self.section else f"{self.slug}.html"


def load(src):
    """-> (landing Page or None, top-level pages, [(name, title, intro Page, pages)])."""
    src = Path(src)
    landing = Page(src / "index.md", "", "index") if (src / "index.md").is_file() else None
    top = [Page(p, "", p.stem.lower()) for p in sorted(src.glob("*.md")) if p.name != "index.md"]
    sections = []
    dirs = [d for d in src.iterdir() if d.is_dir() and not d.name.startswith(".")]
    dirs.sort(key=lambda d: (SECTION_ORDER.index(d.name) if d.name in SECTION_ORDER else 99, d.name))
    for d in dirs:
        files = {p.name: p for p in d.glob("*.md") if p.name != "index.md"}
        order, sources = [], {}
        if (d / "order.txt").is_file():
            for line in (d / "order.txt").read_text(encoding="utf-8").splitlines():
                name, _, source = line.partition("\t")
                name = name.strip()
                if name in files and name not in order:
                    order.append(name)
                    sources[name] = source.strip()
        order += sorted(n for n in files if n not in order)
        pages = []
        for name in order:
            p = Page(files[name], d.name, Path(name).stem.lower())
            p.source = sources.get(name, "")
            pages.append(p)
        intro = Page(d / "index.md", d.name, "index") if (d / "index.md").is_file() else None
        title = (intro.title if intro and intro.meta.get("title") else
                 SECTION_TITLES.get(d.name, d.name.replace("_", " ").title()))
        if pages or intro:
            sections.append((d.name, title, intro, pages))
    return landing, top, sections


def build(site, src, md_to_html, title="Docs", online=""):
    """Write docs/ into site.out. `site` needs .out, .index (the search
    index list) and .page(path, title, body, root, current, desc=...).
    `online`: a link to the online docs, shown on the landing page.
    Returns the number of pages written."""
    src = Path(src)
    if not src.is_dir():
        return 0
    landing, top, sections = load(src)
    out = Path(site.out) / "docs"
    out.mkdir(parents=True, exist_ok=True)

    # every page by file stem, for links between the Markdown files
    by_stem = {}
    for p in top + [p for _, _, _, ps in sections for p in ps]:
        by_stem.setdefault(p.slug, []).append(p)
    for name, _, intro, _ in sections:
        by_stem.setdefault(name, []).append(Page.__new__(Page))      # "cli/" -> its index
        by_stem[name][-1].section, by_stem[name][-1].slug = name, "index"

    def fix_links(body_html, here):
        """Relative links in a page: to another doc -> that page (relative to
        `here`'s folder); to any other file -> the file online when `here`
        is a copy from a known repository, else plain text."""
        up = "../" if here.section else ""
        repo, _, src_path = here.source.partition("/")
        src_dir = str(Path(src_path).parent) if src_path else ""
        def target_for(target):
            stem = re.sub(r"\.(md|html)$", "", Path(target).name.lower())
            if target.lower().endswith((".md", ".html")) and stem in by_stem:
                cands = by_stem[stem]
                best = next((c for c in cands if c.section == here.section), cands[0])
                return f"{up}{best.url}"
            if (src.joinpath(here.section, target) if here.section else src / target).exists():
                return target                                   # an image or file beside it
            if repo in REPO_URLS:
                path = Path(src_dir, target) if src_dir not in ("", ".") else Path(target)
                parts = []
                for part in path.parts:                          # resolve ../ inside the repo
                    if part == "..":
                        parts = parts[:-1]
                    elif part != ".":
                        parts.append(part)
                return REPO_URLS[repo] + "/".join(parts)
            return None
        def sub(m):
            target, anchor, rest, text = m.group(1), m.group(2) or "", m.group(3), m.group(4)
            new = target_for(target)
            if new is None:
                return text                                     # nowhere to send it: plain text
            return f'<a href="{new}{anchor}"{rest}>{text}</a>'
        body_html = re.sub(r'<a href="(?![a-z][a-z0-9+.-]*:|/|#)([^"#]+)(#[^"]*)?"([^>]*)>(.*?)</a>', sub,
                           body_html, flags=re.S)

        def img(m):
            """An image that was not copied: a link to it online, or its name."""
            tag = m.group(0)
            s = re.search(r'src="([^"]+)"', tag)
            target = s.group(1) if s else ""
            if not target or re.match(r"[a-z][a-z0-9+.-]*:|/", target):
                return tag
            if (src.joinpath(here.section, target) if here.section else src / target).exists():
                return tag
            a = re.search(r'alt="([^"]*)"', tag)
            alt = a.group(1) if a and a.group(1) else Path(target).name
            online = target_for(target)
            if online and online.startswith("http"):
                return f'<p class="muted docs-img">{alt} (<a href="{online}">image on GitHub</a>)</p>'
            return f'<p class="muted docs-img">{alt} (image not included)</p>'
        # pandoc wraps a lone image in <figure>; replace the whole figure
        def figure(m):
            new = img(re.match(r".*", m.group(1), re.S))
            return m.group(0) if new == m.group(1) else new
        body_html = re.sub(r'<figure>\s*(<img [^>]*>).*?</figure>', figure, body_html, flags=re.S)
        return re.sub(r'<img [^>]*>', img, body_html)

    # images beside the pages
    for d in [src] + [src / n for n, _, _, _ in sections]:
        for f in d.iterdir():
            if f.is_file() and f.suffix.lower() in IMAGE_EXTS:
                dest = out / (d.name if d != src else "")
                dest.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(f, dest / f.name)

    def nav_html(current, root):
        """The side menu: every section and its pages."""
        docs = f"{root}docs/"
        def link(p, label=None):
            cur = ' aria-current="page"' if p is current else ""
            return f'<a href="{docs}{p.url}"{cur}>{e(label or p.title)}</a>'
        parts = [f'<a class="docs-home" href="{docs}index.html"'
                 f'{" aria-current=\"page\"" if current is landing and landing else ""}>{e(title)}</a>']
        if top:
            parts.append("<ul>" + "".join(f"<li>{link(p)}</li>" for p in top) + "</ul>")
        for name, stitle, intro, pages in sections:
            head = (f'<a href="{docs}{name}/index.html"'
                    f'{" aria-current=\"page\"" if current is not None and getattr(current, "_section_index", None) == name else ""}>'
                    f'{e(stitle)}</a>')
            parts.append(f'<h3>{head}</h3><ul>' + "".join(f"<li>{link(p)}</li>" for p in pages) + "</ul>")
        return f'<nav class="docs-nav" aria-label="Documentation">{"".join(parts)}</nav>'

    def write(path, page_title, body, root, current, crumbs, desc=""):
        doc = (f'<p class="crumbs">{crumbs}</p><div class="docs-layout">{nav_html(current, root)}'
               f'<article class="article md docs-page">{body}</article></div>')
        site.page(path, page_title, doc, root, "docs", desc=desc)

    def page_list(pages, prefix=""):
        if not pages:
            return ""
        return '<ul class="docs-list">' + "".join(
            f'<li><a href="{prefix}{p.url if not prefix else p.slug + ".html"}">{e(p.title)}</a>'
            f'{" <span class=\"muted\">" + e(p.summary) + "</span>" if p.summary else ""}</li>'
            for p in pages) + "</ul>"

    n = 0
    # the landing page: its own text, then every section with its pages
    body = f"<h1>{e(landing.title if landing else title)}</h1>"
    if landing:
        body += fix_links(md_to_html(landing.body), landing)
    if top:
        body += page_list(top)
    for name, stitle, intro, pages in sections:
        body += (f'<h2><a href="{name}/index.html">{e(stitle)}</a></h2>'
                 + '<ul class="docs-list">' + "".join(
                     f'<li><a href="{p.url}">{e(p.title)}</a>'
                     f'{" <span class=\"muted\">" + e(p.summary) + "</span>" if p.summary else ""}</li>'
                     for p in pages) + "</ul>")
    if online:
        body += f'<p class="muted">The latest documentation is also online: <a href="{e(online)}">{e(online)}</a></p>'
    write("docs/index.html", title, body, "../", landing, e(title), desc="LibreFish documentation")
    n += 1

    for p in top:
        body = f"<h1>{e(p.title)}</h1>" + fix_links(md_to_html(p.body), p)
        write(f"docs/{p.url}", p.title, body, "../", p, f'<a href="index.html">{e(title)}</a>', p.summary)
        site.index.append({"k": "docs", "n": p.title, "u": f"docs/{p.url}", "w": "", "t": None,
                           "sub": title, "f": [p.title, p.summary]})
        n += 1

    for name, stitle, intro, pages in sections:
        crumbs = f'<a href="../index.html">{e(title)}</a>'
        body = f"<h1>{e(stitle)}</h1>"
        if intro:
            body += fix_links(md_to_html(intro.body), intro)
        body += page_list(pages, prefix="./")
        marker = Page.__new__(Page)
        marker._section_index = name
        write(f"docs/{name}/index.html", stitle, body, "../../", marker, crumbs,
              intro.summary if intro else stitle)
        n += 1
        for p in pages:
            meta = ""
            if p.man and (p.meta.get("footer") or p.meta.get("date")):
                meta = (f'<p class="muted docs-meta">Manual page · '
                        f'{e(" · ".join(x for x in (p.meta.get("footer"), p.meta.get("date")) if x))}</p>')
            body = f"<h1>{e(p.title)}</h1>{meta}" + fix_links(md_to_html(p.body), p)
            if p.source:
                body += (f'<p class="muted docs-source">This page is a copy of <code>{e(p.source)}</code>, '
                         f'made by update-docs.sh: edit it there.</p>')
            write(f"docs/{p.url}", p.title, body, "../../", p,
                  f'{crumbs} › <a href="index.html">{e(stitle)}</a>', p.summary)
            site.index.append({"k": "docs", "n": p.title, "u": f"docs/{p.url}", "w": "", "t": None,
                               "sub": f"{title} · {stitle}", "f": [p.title, p.summary]})
            n += 1
    return n
