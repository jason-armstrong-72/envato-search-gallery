#!/usr/bin/env python3
"""Build an HTML gallery from Envato MCP search results, styled by the JA design system skill.

Usage:
    build_gallery.py results.json [--out PATH] [--open] [--no-serve] [--keep]
    build_gallery.py - < results.json

By default the page is written to ~/.cache/stock-asset-gallery and served by a small local server
(gallery_server.py), and the `open:` line holds an http://localhost link. If the server cannot
start, or --no-serve or --out is used, the `open:` line holds a file:// link instead. Nothing
opens in a browser unless --open is given.

Input JSON, one search:
    {
      "query": "compounding pharmacy",
      "asset_type": "photos",              # key in references/filters.json
      "sort": "popular",
      "filters": {"orientation": "landscape"},   # filters actually applied, may be {}
      "results": [
        {"title": "...", "author": "...", "link": "https://elements.envato.com/...",
         "img": "https://elements-resized.envatousercontent.com/...&s=<signature>"}
      ]
    }

Instead of "results", a search may give "mcp": the search tool's raw output (the object that starts
{"$prefab": ...}, or a list of them for several pages), copied whole. The builder reads the titles,
authors, links and signed preview URLs from it, so nothing has to be copied by hand.

A board, several searches on one page:
    {
      "title": "Pharmacy launch kit",
      "brief": "optional: the brief the board answers, one or two sentences",
      "sections": [
        {"heading": "Hero photo", "query": "...", "asset_type": "photos", "sort": "relevance",
         "filters": {}, "mcp": {...}},
        {"heading": "Background track", "query": "...", "asset_type": "music", "results": [...]}
      ]
    }

Optional at the top level of either form: "project" (a client or project name: it shows on the page
and starts the file name) and "keep": true (or --keep), which marks the page so the 7-day clean-up
skips it and its picks. A section may give "page", the results page its search fetched last (default:
1, or the number of outputs under "mcp"); the page's Next page request asks for the one after.

The page never searches. Next page, More like this and a filter value each copy a ready request for
the user to paste into the chat, so every search stays with the agent and Envato's MCP tools.

A page holds at most MAX_RESULTS items, the limit the skill sets for one request; the rest are
dropped with a note. An item whose link is already on the page is shown once. Music and sound
effects have no preview, so they are listed as rows with a link; every other type is a card.

Each `img` must be the FULL signed URL from the search result, including the trailing
`&s=` signature. A truncated URL makes the image host answer "Wrong signature".

This script never requests a preview. The page points each <img> at the signed URL and the browser
loads it, the same way an MCP client shows the search result, so no copy of a preview is made or kept.
The page therefore needs a network connection to show its images. An `img` that is a local path
(relative to the input file) or a file:// URL is read from disk and embedded instead, which is how
references/offline-input.json builds with no network.

The look is the JA design system: the page inlines the skill's tokens.css and components.css and is
written in its components (ds-page, ds-media-grid, ds-table, ds-lightbox and so on). The skill is read
from $JA_SKILL if that is set, else ~/.claude/skills/ja-brand-design-system. If that folder or
either CSS file is missing, the bundled copy in themes/ja/ is used instead (see check_theme_sync.py),
and the build prints one line saying which. The Google Fonts links, the brand logo, its alt text,
height and placement come from the same folder's theme.json. The page follows the display's light or
dark setting and has a Light, Dark and System switch.

Standard library only.
"""
import argparse
import base64
import html
import json
import re
import sys
import webbrowser
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import check_theme_sync
import gallery_server

KEEP_DAYS = 7
MAX_RESULTS = 60
PREVIEW_HOST = "envatousercontent.com"  # Envato's image host: every preview the MCP server returns
SKILL_DIR = Path(__file__).resolve().parent.parent
FILTERS_PATH = SKILL_DIR / "references" / "filters.json"
BUNDLED_DIR = check_theme_sync.BUNDLED
MIME = {".svg": "image/svg+xml", ".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg",
        ".webp": "image/webp"}
# Asset types with no preview image: shown as rows with a link.
AUDIO_TYPES = {"music", "sound-effects"}
# The shape of a type's preview: video covers are 16:9, photos keep the design system's 4:3, and the
# cover images of templates, fonts and so on are 3:2.
WIDE_TYPES = {"stock-video", "video-templates"}
NAMES = {
    "photos": "Photos", "stock-video": "Stock video", "music": "Music", "sound-effects": "Sound effects",
    "graphics": "Graphics", "graphic-templates": "Graphic templates", "fonts": "Fonts",
    "presentation-templates": "Presentation templates", "video-templates": "Video templates",
    "web-templates": "Web templates", "add-ons": "Add-ons", "wordpress": "WordPress",
    "cms-templates": "CMS templates",
}
# 3D is no longer searched (Envato returns model files, not images). A board or gallery JSON from an
# older run may still carry it: it builds as a generic image card under a "3D" heading.
LEGACY_NAMES = {"3d": "3D"}


OFFLINE_DIR = SKILL_DIR / "references" / "offline-images"


def read_local_image(url, base):
    """Read an image from disk and return it as a data URI. A relative path is taken from `base`.

    Only the skill's own references/offline-images/ may be read, so an input cannot pull any other
    file on the machine (a screenshot, say) into a page."""
    path = Path(url[len("file://"):] if url.startswith("file://") else url)
    path = (path if path.is_absolute() else Path(base) / path).resolve()
    try:
        path.relative_to(OFFLINE_DIR.resolve())
    except ValueError:
        raise ValueError("a local img must be in the skill's references/offline-images folder")
    mime = MIME.get(path.suffix.lower())
    if not mime:
        raise ValueError(f"unsupported image type {path.suffix or '(none)'}: {path}")
    try:
        return f"data:{mime};base64,{base64.b64encode(path.read_bytes()).decode('ascii')}"
    except OSError as exc:
        raise ValueError(f"image file not readable: {exc}")


def preview_src(item, base="."):
    """The value for one preview's <img src>, or raise with a clear reason.

    A remote preview is never requested here: its signed https URL is returned as it is, for the
    browser to load. An `img` that is not a URL is read from disk (a relative path from `base`) and
    returned as a data URI, which lets references/offline-input.json build without a network.
    """
    url = (item.get("img") or "").strip()
    if not url:
        raise ValueError("no img url")
    if url.startswith("http://"):
        raise ValueError("img must be an https URL")
    if not url.startswith("https://"):
        return read_local_image(url, base)
    parts = urlsplit(url)
    if not parts.hostname or re.search(r"[\s<>\"']", url):
        raise ValueError("img is not a legal URL")
    if not (parts.hostname == PREVIEW_HOST or parts.hostname.endswith("." + PREVIEW_HOST)):
        raise ValueError(f"img is not an Envato preview (host must be {PREVIEW_HOST})")
    if not parse_qs(parts.query).get("s"):
        raise ValueError(
            "the img URL has no signature, so the image host would answer 'Wrong signature'. "
            "It was truncated: copy it whole, including the trailing &s=... token."
        )
    return url


# ---- reading the search tool's own output ----------------------------------------------------

def _children(node):
    kids = node.get("children") if isinstance(node, dict) else None
    return kids if isinstance(kids, list) else []


def _walk(node):
    """Every dict in the tree, depth first, in document order."""
    if isinstance(node, dict):
        yield node
        for kid in _children(node):
            yield from _walk(kid)
    elif isinstance(node, list):
        for kid in node:
            yield from _walk(kid)


def _author(text):
    """'by POCSTOCK' or a dash and 'by POCSTOCK' gives 'POCSTOCK'; anything else gives ''."""
    m = re.match(r"^\W*by\s+(.+)$", (text or "").strip())
    return m.group(1).strip() if m else ""


def _link_button(node):
    for n in _walk(node):
        if n.get("type") == "Button":
            url = ((n.get("onClick") or {}).get("url") or "").strip()
            if url:
                return n.get("label", ""), url
    return "", ""


def extract_mcp(raw):
    """The results in one search tool output, or a list of them, as builder items.

    An image result is a Card holding an Image, a link Button and a 'by ...' Text. A result with no
    preview (music, sound effects) is a Row holding a link Button and a '... by ...' Text.
    """
    if isinstance(raw, str):
        raw = json.loads(raw)
    roots = raw if isinstance(raw, list) else [raw]
    items = []
    for root in roots:
        view = root.get("view", root) if isinstance(root, dict) else root
        for node in _walk(view):
            kind = node.get("type")
            if kind not in ("Card", "Row"):
                continue
            title, link = _link_button(node)
            if not link:
                continue
            img, alt, author = "", "", ""
            for n in _walk(node):
                if n.get("type") == "Image" and not img:
                    img, alt = n.get("src", ""), n.get("alt", "")
                elif n.get("type") == "Text" and not author:
                    author = _author(n.get("content", ""))
            items.append({"title": title or alt, "author": author, "link": link, "img": img})
    return items


def sections_of(spec):
    """The input as a list of sections. A single search is one section with no heading."""
    raw = spec.get("sections")
    if not isinstance(raw, list) or not raw:
        raw = [{k: spec.get(k) for k in ("query", "asset_type", "sort", "filters", "results", "mcp", "page")}]
    out = []
    for sec in raw:
        asset_type = sec.get("asset_type") or "photos"
        if asset_type not in NAMES and asset_type not in LEGACY_NAMES:
            raise ValueError(f"unknown asset_type {str(asset_type)[:40]!r}: use one of {', '.join(NAMES)}")
        results = list(sec.get("results") or [])
        pages = 1
        if sec.get("mcp"):
            results += extract_mcp(sec["mcp"])
            pages = len(sec["mcp"]) if isinstance(sec["mcp"], list) else 1
        try:
            page = max(1, int(sec.get("page") or pages))
        except (TypeError, ValueError):
            page = pages
        out.append({
            "heading": sec.get("heading") or "",
            "note": sec.get("note") or "",
            "query": sec.get("query") or "",
            "asset_type": asset_type,
            "sort": sec.get("sort") or "popular",
            "filters": sec.get("filters") or {},
            "page": page,
            "results": results,
        })
    return out


def kind_of(asset_type, item):
    """'row' for audio and anything without a preview, else 'card'."""
    return "row" if asset_type in AUDIO_TYPES or not (item.get("img") or "").strip() else "card"


def ratio_of(asset_type):
    return "wide" if asset_type in WIDE_TYPES else ("photo" if asset_type == "photos" else "cover")


def load_filters(asset_type):
    try:
        data = json.loads(FILTERS_PATH.read_text())
    except (OSError, ValueError):
        return {}
    return data.get(asset_type, {})


def filters_panel(asset_type, applied):
    """The filters available for the asset type, as a ds-card holding a ds-accordion of details."""
    available = load_filters(asset_type)
    if not available:
        return ""
    rows = []
    for name, values in available.items():
        is_applied = name in applied
        if isinstance(values, list):
            chips = "".join(
                '<button type="button" class="ds-chip is-action{}" data-filter-name="{}" data-filter-value="{}"'
                ' aria-pressed="{}">{}</button>'.format(
                    " is-selected" if is_applied and str(applied[name]) == v else "",
                    html.escape(name, quote=True), html.escape(v, quote=True),
                    "true" if is_applied and str(applied[name]) == v else "false", html.escape(v),
                )
                for v in values
            )
            body = f'<div class="ds-row">{chips}</div>'
        else:
            body = f'<p class="ds-help">{html.escape(str(values))}</p>'
        mark = " &middot; applied" if is_applied else ""
        rows.append(
            f'<details{" open" if is_applied else ""}><summary>{html.escape(name)}{mark}</summary>{body}</details>'
        )
    return (
        '<section class="ds-section"><div class="ds-card"><h2>Filters available for {}</h2>'
        '<p class="ds-help">Click a value to copy a request for the same search with that filter.</p>'
        '<div class="ds-accordion">{}</div></div></section>'.format(html.escape(asset_type), "".join(rows))
    )


# ---- the JA design system ---------------------------------------------------------------------

def resolve_source():
    """Pick where the design system is read from. Returns (folder, one line saying which).

    The live skill ($JA_SKILL, else ~/.claude/skills/ja-brand-design-system) is used when both
    tokens.css and components.css are there. Otherwise the bundled copy in themes/ja/ is.
    """
    live = check_theme_sync.live_dir()
    if check_theme_sync.live_usable(live):
        ver = check_theme_sync.version_of(live)
        return live, f"theme: JA skill at {live}" + (f" ({ver})" if ver else "")
    if not check_theme_sync.live_usable(BUNDLED_DIR):
        sys.exit(f"error: no tokens.css and components.css in the JA skill ({live}) or the bundled copy ({BUNDLED_DIR})")
    ver = check_theme_sync.version_of(BUNDLED_DIR)
    return BUNDLED_DIR, (f"theme: bundled copy in themes/ja" + (f" ({ver})" if ver else "")
                         + f", because the JA skill is not usable at {live}")


def read_theme_json(source):
    """theme.json from the source folder, else from the bundled copy, else {}. Read for fonts and brand only."""
    for folder in (source, BUNDLED_DIR):
        try:
            return json.loads((Path(folder) / "theme.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
    return {}


def font_links(theme):
    """The Google Fonts <link> tags, from theme.json fonts.*.css_url, as the JA recipe has them: one per distinct URL.

    Schema 4 names the fonts heading (optional), body and mono; schema 3 called the body font sans."""
    fonts = theme.get("fonts") or {}
    urls = []
    for key in ("heading", "body", "sans", "mono"):
        url = (fonts.get(key) or {}).get("css_url")
        if url and url not in urls:
            urls.append(url)
    return "\n".join(f'<link rel="stylesheet" href="{html.escape(u, quote=True)}">' for u in urls)


def logo_uri(rel, source):
    """A logo file as a data URI, from the source folder, else the bundled copy. None when not found."""
    if not rel or not check_theme_sync.safe_rel(rel):
        return None  # a logo must sit inside the skill folder: never an absolute path or '..'
    mime = MIME.get(Path(rel).suffix.lower())
    if not mime:
        return None
    for folder in (source, BUNDLED_DIR):
        try:
            return f"data:{mime};base64,{base64.b64encode((Path(folder) / rel).read_bytes()).decode('ascii')}"
        except OSError:
            continue
    return None


def brand_parts(theme, source):
    """The brand mark as (html, placement), or ("", "above") when there is none.

    Markup is the recipe's ds-brand with a light and a dark image; alt text, height and placement
    ("above" or "topleft") come from theme.json brand.
    """
    brand = theme.get("brand") or {}
    light = logo_uri(brand.get("logo"), source)
    if not light:
        return "", "above"
    dark = logo_uri(brand.get("logo_dark"), source)
    alt = html.escape(brand.get("alt", ""), quote=True)
    height = int(brand.get("height_px", 28))
    imgs = f'<img class="ds-brand-light" src="{light}" alt="{alt}" height="{height}">'
    if dark:
        imgs += f'<img class="ds-brand-dark" src="{dark}" alt="{alt}" height="{height}">'
    place = brand.get("placement", "above")
    return f'<span class="ds-brand">{imgs}</span>', place if place in ("above", "topleft") else "above"


# The recipe's body rules, then the page's own rules, each one something JA cannot express.
PAGE_CSS = """body {
  margin: 0;
  background: var(--bg);
  color: var(--ink);
  font-family: var(--t-body-f);
  font-size: var(--t-body-s);
  font-weight: var(--t-body-w);
  line-height: var(--t-body-lh);
}
h1, h2, h3, h4, p { margin: 0; }
/* The design system gives some components a display of their own (.ds-textarea is a block), and
   that beats the browser's rule for the hidden attribute: hidden must always win. */
[hidden] { display: none !important; }
.t-display, .ds-prose h1 { overflow-wrap: anywhere; }
/* A preview keeps the shape Envato serves it in: video covers are 16:9, and the cover images of
   templates, fonts and so on are 3:2. Photos keep the design system's 4:3. */
.ds-media-thumb img[data-ratio="wide"] { aspect-ratio: 16 / 9; }
.ds-media-thumb img[data-ratio="cover"] { aspect-ratio: 3 / 2; }
/* The picks bar stays in view while the page scrolls, so the count and Send picks are always at
   hand; it needs the page background so cards do not show through it. */
#picks { position: sticky; top: 0; z-index: 2; background: var(--bg); }
/* A picked card is marked by its border as well as its pressed Pick toggle. */
.ds-media-card.is-picked { border-color: var(--accent); }
/* Frames: with a frame chosen, each preview shows whole (its own shape, not cropped to the grid's)
   and a frame of the chosen shape sits over its centre. The veil outside the frame is translucent,
   so nothing in the preview, its watermark included, is hidden; the preview itself is unchanged. */
.ds-media-thumb { position: relative; overflow: hidden; }
body[data-frame] .ds-media-thumb img[data-ratio] { aspect-ratio: auto; }
.frame { position: absolute; left: 50%; top: 50%; transform: translate(-50%, -50%); aspect-ratio: var(--frame); outline: medium solid var(--accent); box-shadow: 0 0 0 100vmax color-mix(in srgb, var(--bg) 55%, transparent); pointer-events: none; }
.frame.is-wide { width: 100%; }
.frame.is-tall { height: 100%; }
/* Compare fills the overlay: the design system's lightbox is a flex row sized for one figure. */
#cmp > .ds-stack { flex: 1 1 auto; margin: auto 0; }
#cmp .ds-media-thumb img[data-ratio] { aspect-ratio: auto; }
"""

# A section's content starts at the page padding: nothing here sets a width, gap or size.
TEMPLATE = r"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
__KEEP_META__<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Asset search: __TITLE__</title>
__FONT_LINKS__
<style>__CSS__</style>
</head>
<body>
<main class="ds-page ds-stack is-loose">
  <header class="ds-row is-between">
    __BRAND_TOPLEFT__<div class="ds-theme-switch" role="group" aria-label="Colour mode">
      <button type="button" data-mode="light" aria-pressed="false" aria-label="Light" title="Light"><svg viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><circle cx="8" cy="8" r="3"/><path d="M8 1v1.5M8 13.5V15M1 8h1.5M13.5 8H15M3.05 3.05l1.05 1.05M11.9 11.9l1.05 1.05M12.95 3.05L11.9 4.1M4.1 11.9l-1.05 1.05"/></svg></button>
      <button type="button" data-mode="dark" aria-pressed="false" aria-label="Dark" title="Dark"><svg viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M13.5 9.5A5.5 5.5 0 0 1 6.5 2.5a5.5 5.5 0 1 0 7 7z"/></svg></button>
      <button type="button" data-mode="system" aria-pressed="true" aria-label="System" title="System"><svg viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><rect x="1.75" y="2.5" width="12.5" height="8.5" rx="1"/><path d="M8 11v2.5M5 13.5h6"/></svg></button>
    </div>
  </header>
  <section class="ds-section ds-stack is-loose">
    __BRAND_ABOVE__<div class="ds-stack is-tight">
      <p class="t-eyebrow">Envato &middot; __EYEBROW__</p>
      <h1 class="t-display">__HEADING__</h1>
      __BRIEF__
      <div class="ds-row t-label ds-muted">
        __META__
      </div>
    </div>
  </section>
  <section class="ds-section ds-stack is-tight" id="tools" aria-label="Choosing tools">
    <p class="ds-help">Pick what you like, then press Send picks and tell the agent you are done.</p>
    <div class="ds-row is-between">
      <div class="ds-row">
        <span class="t-label ds-muted" id="frameLabel">Frame</span>
        <div class="ds-segmented" role="group" aria-labelledby="frameLabel" id="frames">
          <button type="button" data-frame="" aria-pressed="true">Off</button>
          <button type="button" data-frame="16 / 9" aria-pressed="false">16:9</button>
          <button type="button" data-frame="4 / 5" aria-pressed="false">4:5</button>
          <button type="button" data-frame="1 / 1" aria-pressed="false">1:1</button>
          <button type="button" data-frame="9 / 16" aria-pressed="false">9:16</button>
        </div>
      </div>
      <div class="ds-row">
        <button type="button" class="ds-btn-ghost" id="comparePicks" disabled>Compare</button>
        <button type="button" class="ds-btn-ghost" id="copyLinks" disabled>Copy links</button>
        <button type="button" class="ds-btn-ghost" id="downloadCsv" disabled>Download CSV</button>
      </div>
    </div>
  </section>
  <section class="ds-section ds-stack is-tight" id="picks" aria-label="Picks">
    <div class="ds-row is-between">
      <p class="t-label"><strong id="pickCount">0</strong> picked</p>
      <div class="ds-row" id="pickActions">
        <button type="button" class="ds-btn" id="sendPicks" disabled>Send picks</button>
        <button type="button" class="ds-btn-ghost" id="clearPicks" disabled>Clear</button>
      </div>
    </div>
    <p class="ds-help" id="pickNote" role="status" aria-live="polite" hidden></p>
    <textarea class="ds-textarea" id="pickText" readonly hidden aria-label="Your picks, to copy into the chat"></textarea>
  </section>
  __SECTIONS__
  __FILTERS__
  <footer class="ds-section">
    <p class="t-caption ds-muted">Previews are loaded from Envato and are for choosing only: they may not be used in any finished work.
    Click an image to enlarge it, then use &ldquo;View on Envato&rdquo; to license and download the original on
    elements.envato.com. Music and sound effects have no preview here: listen on Envato.
    Unofficial tool, not affiliated with or endorsed by Envato.</p>
  </footer>
</main>

<div class="ds-lightbox" id="lb" role="dialog" aria-modal="true" aria-label="Image preview">
  <button type="button" class="ds-icon-btn ds-lightbox-close" id="lbClose" aria-label="Close"><svg viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" aria-hidden="true"><path d="M4 4l8 8M12 4l-8 8"/></svg></button>
  <button type="button" class="ds-icon-btn ds-lightbox-prev" id="lbPrev" aria-label="Previous image"><svg viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M10 3.5L5.5 8l4.5 4.5"/></svg></button>
  <figure class="ds-lightbox-figure">
    <img id="lbImg" alt="" referrerpolicy="no-referrer">
    <figcaption>
      <p class="ds-media-title" id="lbTitle"></p>
      <p class="ds-media-meta" id="lbAuthor"></p>
      <div class="ds-row">
        <a class="ds-btn" id="lbLink" target="_blank" rel="noopener">View on Envato</a>
        <button type="button" class="ds-btn-ghost" id="lbMore">More like this</button>
      </div>
    </figcaption>
  </figure>
  <button type="button" class="ds-icon-btn ds-lightbox-next" id="lbNext" aria-label="Next image"><svg viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M6 3.5L10.5 8 6 12.5"/></svg></button>
</div>

<div class="ds-lightbox" id="cmp" role="dialog" aria-modal="true" aria-label="Compare picks">
  <button type="button" class="ds-icon-btn ds-lightbox-close" id="cmpClose" aria-label="Close"><svg viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" aria-hidden="true"><path d="M4 4l8 8M12 4l-8 8"/></svg></button>
  <div class="ds-stack">
    <p class="t-label ds-muted" id="cmpNote"></p>
    <div class="ds-media-grid" id="cmpGrid"></div>
  </div>
</div>

<script type="application/json" id="data">__DATA__</script>
<script type="application/json" id="sections">__SECTIONS_DATA__</script>
<script>
  (function () {
    var root = document.documentElement;
    var buttons = document.querySelectorAll(".ds-theme-switch button");
    function apply(mode) {
      if (mode === "light" || mode === "dark") {
        root.setAttribute("data-theme", mode);
      } else {
        root.removeAttribute("data-theme");
      }
      Array.prototype.forEach.call(buttons, function (b) {
        b.setAttribute("aria-pressed", String(b.getAttribute("data-mode") === mode));
      });
    }
    var saved = "system";
    try { saved = localStorage.getItem("theme") || "system"; } catch (e) {}
    apply(saved);
    Array.prototype.forEach.call(buttons, function (b) {
      b.addEventListener("click", function () {
        var mode = b.getAttribute("data-mode");
        apply(mode);
        try { localStorage.setItem("theme", mode); } catch (e) {}
      });
    });
  })();
</script>
<script>
  var items = JSON.parse(document.getElementById('data').textContent);
  var lb = document.getElementById('lb'), lbImg = document.getElementById('lbImg');
  var views = [], failed = {}, current = -1, opener = null;

  function viewLink(it, cls, text) {
    var l = document.createElement('a'); l.className = cls; l.href = it.link; l.target = '_blank';
    l.rel = 'noopener'; l.textContent = text; return l;
  }

  function card(it, i) {
    var grid = document.querySelector('[data-grid="' + it.s + '"]');
    var fig = document.createElement('figure'); fig.className = 'ds-media-card'; fig.setAttribute('data-item', i);
    var thumb = document.createElement('button'); thumb.className = 'ds-media-thumb'; thumb.type = 'button';
    thumb.setAttribute('aria-label', 'Enlarge: ' + it.title);
    var img = document.createElement('img'); img.src = it.src; img.alt = it.title; img.loading = 'lazy'; img.referrerPolicy = 'no-referrer';
    img.setAttribute('data-ratio', it.ratio);
    img.addEventListener('error', function () {
      failed[i] = true;
      var note = document.createElement('p'); note.className = 'ds-help';
      note.textContent = 'Preview did not load. Its link may have expired: ask for the search again.';
      thumb.replaceWith(note);
    });
    thumb.appendChild(img);
    var pos = views.length; views.push(i);
    thumb.addEventListener('click', function () { openAt(pos, thumb); });
    var cap = document.createElement('figcaption');
    var t = document.createElement('p'); t.className = 'ds-media-title'; t.textContent = it.title;
    cap.appendChild(t);
    if (it.author) {
      var a = document.createElement('p'); a.className = 'ds-media-meta'; a.textContent = 'By ' + it.author;
      cap.appendChild(a);
    }
    var row = document.createElement('div'); row.className = 'ds-row'; row.setAttribute('data-actions', '');
    row.appendChild(viewLink(it, 'ds-btn', 'View on Envato'));
    pickButton(it, i, row);
    cap.appendChild(row);
    fig.append(thumb, cap); grid.appendChild(fig);
  }

  function listRow(it, i) {
    var body = document.querySelector('[data-rows="' + it.s + '"]');
    var tr = document.createElement('tr'); tr.setAttribute('data-item', i);
    var title = document.createElement('td'); title.textContent = it.title;
    var by = document.createElement('td'); by.textContent = it.author;
    var act = document.createElement('td');
    var row = document.createElement('div'); row.className = 'ds-row'; row.setAttribute('data-actions', '');
    row.appendChild(viewLink(it, 'ds-btn-ghost', 'Listen on Envato'));
    pickButton(it, i, row);
    act.appendChild(row);
    tr.append(title, by, act); body.appendChild(tr);
  }

  // ---- picks: kept in this browser per page, sent to the local server on request ----
  var PAGE = decodeURIComponent(location.pathname.split('/').pop() || '');
  var KEY = 'picks:' + PAGE, picked = {};
  var count = document.getElementById('pickCount'), send = document.getElementById('sendPicks');
  var clear = document.getElementById('clearPicks'), pickNote = document.getElementById('pickNote');
  var pickText = document.getElementById('pickText');
  try { JSON.parse(localStorage.getItem(KEY) || '[]').forEach(function (l) { picked[l] = true; }); } catch (e) {}
  function say(text) { pickNote.textContent = text; pickNote.hidden = !text; }
  function savePicks() { try { localStorage.setItem(KEY, JSON.stringify(Object.keys(picked))); } catch (e) {} }
  // the same rule the server applies: only an Envato item link can be picked and sent
  var ITEM_LINK = /^https:\/\/elements\.envato\.com\/[A-Za-z0-9._~%\/-]+(\?[A-Za-z0-9._~%&=-]*)?$/;
  function pickButton(it, i, holder) {
    if (!ITEM_LINK.test(it.link)) return;
    var b = document.createElement('button'); b.type = 'button'; b.className = 'ds-toggle';
    b.setAttribute('data-pick', i); b.textContent = 'Pick'; b.setAttribute('aria-label', 'Pick ' + it.title);
    b.setAttribute('aria-pressed', 'false');
    b.addEventListener('click', function () {
      if (picked[it.link]) delete picked[it.link]; else picked[it.link] = true;
      savePicks(); refreshPicks();
    });
    holder.appendChild(b);
  }
  function chosen() { return items.filter(function (it) { return ITEM_LINK.test(it.link) && picked[it.link]; }); }
  function refreshPicks() {
    Array.prototype.forEach.call(document.querySelectorAll('[data-pick]'), function (b) {
      var on = !!picked[items[+b.getAttribute('data-pick')].link];
      b.setAttribute('aria-pressed', String(on));
      b.classList.toggle('is-pressed', on);  // the design system's pressed look
      var host = b.closest('[data-item]');
      if (host) host.classList.toggle(host.tagName === 'TR' ? 'is-selected' : 'is-picked', on);
    });
    var n = chosen().length;
    count.textContent = n; send.disabled = !n; clear.disabled = !n;
    if (!n) { pickText.hidden = true; }
    if (window.onPicksChanged) window.onPicksChanged(chosen());
  }
  function pickList() {
    return chosen().map(function (it) {
      return {title: it.title, author: it.author, link: it.link, section: it.section, type: it.type};
    });
  }
  // titles, authors and headings are not trusted: one line each, Markdown characters escaped
  function mdText(v) {
    return String(v || '').replace(/[\u0000-\u001f\u007f\s]+/g, ' ').trim().replace(/[\\`*_\[\]()<>#!|~]/g, '\\$&');
  }
  function pickMarkdown(list) {
    return list.map(function (p) {
      return '- [' + (mdText(p.title) || 'Envato item') + '](' + p.link + ')' + (p.author ? ' by ' + mdText(p.author) : '') +
        (p.section ? ' (' + mdText(p.section) + ')' : '');
    }).join('\n');
  }
  function sendFallback(list, reason) {
    var md = pickMarkdown(list);
    pickText.value = md; pickText.hidden = false;
    var done = function (copied) {
      say((reason ? reason + ' ' : '') + (copied
        ? 'Your picks were copied: paste them into the chat.'
        : 'Copy your picks from the box below and paste them into the chat.'));
    };
    if (navigator.clipboard && navigator.clipboard.writeText) {
      navigator.clipboard.writeText(md).then(function () { done(true); }, function () { done(false); });
    } else { done(false); }
  }
  send.addEventListener('click', function () {
    var list = pickList();
    if (!list.length) return;
    if (location.protocol !== 'http:') { sendFallback(list, 'This page is not on the local server.'); return; }
    send.disabled = true;
    fetch('/api/picks', {method: 'POST', headers: {'Content-Type': 'application/json'},
                         body: JSON.stringify({page: PAGE, picks: list})})
      .then(function (r) { return r.json().then(function (j) { return {ok: r.ok, body: j}; }); })
      .then(function (res) {
        if (res.ok) {
          pickText.hidden = true;
          say('Sent ' + list.length + (list.length === 1 ? ' pick' : ' picks') +
            '. Tell the agent you are done.');
        } else {
          sendFallback(list, 'The local server refused the picks (' + (res.body.error || 'error') + ').');
        }
      }, function () { sendFallback(list, 'The local server is not running.'); })
      .then(function () { send.disabled = !chosen().length; });
  });
  clear.addEventListener('click', function () {
    picked = {}; savePicks(); refreshPicks();
    say('Picks cleared.');
  });

  // ---- frames: a shape laid over every preview, to judge a crop ----
  var frame = '';
  function frameFits(img) {
    var holder = img.parentNode, box = holder.querySelector('.frame');
    if (!frame) { if (box) box.remove(); return; }
    if (!box) { box = document.createElement('span'); box.className = 'frame'; box.setAttribute('aria-hidden', 'true'); holder.appendChild(box); }
    box.style.setProperty('--frame', frame);
    var parts = frame.split('/'), want = parseFloat(parts[0]) / parseFloat(parts[1]);
    var have = img.naturalWidth && img.naturalHeight ? img.naturalWidth / img.naturalHeight : 4 / 3;
    box.classList.toggle('is-wide', want >= have);
    box.classList.toggle('is-tall', want < have);
  }
  function applyFrame() {
    if (frame) document.body.setAttribute('data-frame', frame); else document.body.removeAttribute('data-frame');
    Array.prototype.forEach.call(document.querySelectorAll('.ds-media-thumb img'), frameFits);
  }
  Array.prototype.forEach.call(document.querySelectorAll('#frames button'), function (b) {
    b.addEventListener('click', function () {
      frame = b.getAttribute('data-frame');
      Array.prototype.forEach.call(document.querySelectorAll('#frames button'), function (o) {
        o.setAttribute('aria-pressed', String(o === b));
      });
      applyFrame();
    });
  });
  document.addEventListener('load', function (e) {
    if (frame && e.target.tagName === 'IMG' && e.target.parentNode.classList.contains('ds-media-thumb')) frameFits(e.target);
  }, true);

  // ---- compare, copy and download: picks only, links only ----
  var cmp = document.getElementById('cmp'), cmpGrid = document.getElementById('cmpGrid');
  var compareBtn = document.getElementById('comparePicks'), copyBtn = document.getElementById('copyLinks');
  var csvBtn = document.getElementById('downloadCsv'), cmpOpener = null;
  function comparable() { return chosen().filter(function (it) { return it.kind === 'card' && !failed[items.indexOf(it)]; }); }
  window.onPicksChanged = function (list) {
    compareBtn.disabled = comparable().length < 2;
    copyBtn.disabled = csvBtn.disabled = !list.length;
  };
  function openCompare() {
    var list = comparable(), shown = list.slice(0, 4);
    cmpGrid.textContent = '';
    shown.forEach(function (it) {
      var fig = document.createElement('figure'); fig.className = 'ds-media-card';
      var holder = document.createElement('div'); holder.className = 'ds-media-thumb';
      var img = document.createElement('img'); img.src = it.src; img.alt = it.title; img.referrerPolicy = 'no-referrer';
      img.setAttribute('data-ratio', it.ratio);
      holder.appendChild(img);
      var cap = document.createElement('figcaption');
      var t = document.createElement('p'); t.className = 'ds-media-title'; t.textContent = it.title;
      var row = document.createElement('div'); row.className = 'ds-row';
      row.appendChild(viewLink(it, 'ds-btn', 'View on Envato'));
      cap.append(t, row); fig.append(holder, cap); cmpGrid.appendChild(fig);
    });
    document.getElementById('cmpNote').textContent = 'Comparing ' + shown.length + ' picks' +
      (list.length > 4 ? ' (the first 4 of ' + list.length + ')' : '') + '. Escape closes.';
    cmpOpener = document.activeElement;
    cmp.classList.add('is-open');
    applyFrame();
    document.getElementById('cmpClose').focus();
  }
  function closeCompare() { cmp.classList.remove('is-open'); cmpGrid.textContent = ''; if (cmpOpener) cmpOpener.focus(); }
  compareBtn.addEventListener('click', openCompare);
  document.getElementById('cmpClose').addEventListener('click', closeCompare);
  cmp.addEventListener('click', function (e) { if (e.target === cmp) closeCompare(); });
  document.addEventListener('keydown', function (e) {
    if (e.key === 'Escape' && cmp.classList.contains('is-open')) closeCompare();
  });
  copyBtn.addEventListener('click', function () {
    var list = pickList();
    if (list.length) sendFallback(list, '');
  });
  function csvCell(v) {
    v = String(v == null ? '' : v);
    if (/^[=+\-@\t\r]/.test(v)) v = "'" + v;  // a spreadsheet must not read a cell as a formula
    return '"' + v.replace(/"/g, '""') + '"';
  }
  csvBtn.addEventListener('click', function () {
    var list = pickList();
    if (!list.length) return;
    var lines = [['section', 'title', 'author', 'link', 'type'].join(',')];
    list.forEach(function (p) { lines.push([p.section, p.title, p.author, p.link, p.type].map(csvCell).join(',')); });
    var blob = new Blob([lines.join('\r\n') + '\r\n'], {type: 'text/csv'});
    var a = document.createElement('a'); a.href = URL.createObjectURL(blob);
    a.download = (PAGE.replace(/\.html$/, '') || 'picks') + '-picks.csv';
    document.body.appendChild(a); a.click(); a.remove();
    setTimeout(function () { URL.revokeObjectURL(a.href); }, 1000);
    say('Downloaded ' + list.length + (list.length === 1 ? ' pick' : ' picks') + ' as CSV: links only, no previews.');
  });

  // ---- refine: the page never searches; it copies a ready request for the agent ----
  var sections = JSON.parse(document.getElementById('sections').textContent);
  var PAGE_LABEL = PAGE || 'this page';
  // Every value in a request is flattened to one short line with no quotes, so text from a search
  // result or an input cannot pose as an instruction in the user's own chat message. Titles and
  // authors are never put in a request: an item is named by its link and section number.
  function clean(v, n) {
    return String(v == null ? '' : v).replace(/[\u0000-\u001f\u007f"'`\\<>{}]+/g, ' ')
      .replace(/\s+/g, ' ').trim().slice(0, n || 60);
  }
  function describe(sec) {
    var bits = [clean(sec.type_name, 30) + ' search "' + clean(sec.query) + '"', 'sorted by ' + clean(sec.sort, 20)];
    var f = Object.keys(sec.filters || {}).slice(0, 8);
    if (f.length) bits.push('filters ' + f.map(function (k) { return clean(k, 40) + ' = ' + clean(sec.filters[k], 40); }).join(', '));
    return bits.join(', ');
  }
  function where(sec) {
    var n = sections.indexOf(sec) + 1;
    return (sections.length > 1 ? 'section ' + n + (sec.heading ? ' ("' + clean(sec.heading, 40) + '")' : '') + ' of ' : '') + PAGE_LABEL;
  }
  function ask(text) {
    var full = 'Using the stock-asset-gallery skill: ' + text + ' Keep within the 60-result limit.';
    pickText.value = full; pickText.hidden = false;
    var done = function (copied) {
      say(copied ? 'Request copied: paste it into the chat.' : 'Copy the request from the box below and paste it into the chat.');
    };
    if (navigator.clipboard && navigator.clipboard.writeText) {
      navigator.clipboard.writeText(full).then(function () { done(true); }, function () { done(false); });
    } else { done(false); }
  }
  sections.forEach(function (sec, i) {
    var holder = document.querySelector('[data-refine="' + i + '"]');
    if (!holder || !sec.query) return;
    var next = document.createElement('button'); next.type = 'button'; next.className = 'ds-btn-ghost';
    next.textContent = 'Next page'; next.setAttribute('aria-label', 'Copy a request for the next page of ' + (sec.heading || sec.query));
    next.addEventListener('click', function () {
      ask('add page ' + (sec.page + 1) + ' of the ' + describe(sec) + ', to ' + where(sec) + ', and rebuild the page.');
    });
    holder.appendChild(next);
  });
  document.getElementById('lbMore').addEventListener('click', function () {
    if (current < 0) return;
    var it = items[views[current]], sec = sections[it.s];
    if (!ITEM_LINK.test(it.link)) return;
    ask('search ' + clean(sec.type_name, 30) + ' for more like the item ' + it.link + ' (take the search words from its ' +
        'title in the page input), and add them to ' + where(sec) + ', then rebuild the page.');
  });
  Array.prototype.forEach.call(document.querySelectorAll('[data-filter-name]'), function (chip) {
    chip.addEventListener('click', function () {
      var sec = sections[0];
      ask('run the ' + describe(sec) + ', again with the filter ' + clean(chip.getAttribute('data-filter-name'), 40) + ' = ' +
          clean(chip.getAttribute('data-filter-value'), 40) + ', and rebuild ' + PAGE_LABEL + '.');
    });
  });

  items.forEach(function (it, i) { if (it.kind === 'card') card(it, i); else listRow(it, i); });
  refreshPicks();

  function step(from, dir) {
    for (var n = 0; n < views.length; n++) {
      from = (from + dir + views.length) % views.length;
      if (!failed[views[from]]) return from;
    }
    return -1;
  }
  function show(pos) {
    if (pos < 0 || failed[views[pos]]) pos = step(pos < 0 ? 0 : pos, 1);
    if (pos < 0) { closeLb(); return; }
    current = pos;
    var it = items[views[current]];
    lbImg.src = it.src; lbImg.alt = it.title;
    document.getElementById('lbTitle').textContent = it.title;
    var author = document.getElementById('lbAuthor');
    author.textContent = it.author ? 'By ' + it.author : '';
    author.hidden = !it.author;
    document.getElementById('lbLink').href = it.link;
  }
  function isOpen() { return lb.classList.contains('is-open'); }
  function openAt(pos, from) { opener = from; show(pos); lb.classList.add('is-open'); document.getElementById('lbClose').focus(); }
  function closeLb() { lb.classList.remove('is-open'); if (opener && opener.isConnected) opener.focus(); }
  lbImg.addEventListener('error', function () {
    if (!isOpen() || current < 0) return;
    failed[views[current]] = true;
    show(step(current, 1));
  });
  document.getElementById('lbClose').addEventListener('click', closeLb);
  document.getElementById('lbPrev').addEventListener('click', function () { show(step(current, -1)); });
  document.getElementById('lbNext').addEventListener('click', function () { show(step(current, 1)); });
  lb.addEventListener('click', function (e) { if (e.target === lb) closeLb(); });
  document.addEventListener('keydown', function (e) {
    if (!isOpen()) return;
    if (e.key === 'Escape') closeLb();
    else if (e.key === 'ArrowLeft') show(step(current, -1));
    else if (e.key === 'ArrowRight') show(step(current, 1));
  });
</script>
<script>
  (function () {
    var FLOOR = 24;
    var titles = document.querySelectorAll(".t-display, .ds-prose h1");
    function fit() {
      Array.prototype.forEach.call(titles, function (h) {
        h.style.fontSize = "";
        h.style.overflowWrap = "normal";
        var size = parseFloat(getComputedStyle(h).fontSize);
        while (h.scrollWidth > h.clientWidth + 0.5 && size > FLOOR) {
          size -= 1;
          h.style.fontSize = size + "px";
        }
        h.style.overflowWrap = "";
      });
    }
    fit();
    if (document.fonts && document.fonts.ready) { document.fonts.ready.then(fit); }
    window.addEventListener("resize", fit);
  })();
</script>
</body>
</html>
"""


def inline_json(value):
    """JSON safe inside a <script> block: no '<', '>' or '&' at all, so neither '</script>' nor
    '<!--' in a title can end or swallow the block."""
    return (json.dumps(value, ensure_ascii=False)
            .replace("<", "\\u003c").replace(">", "\\u003e").replace("&", "\\u0026"))


def fill(template, values):
    """Replace each __NAME__ once, in one pass, so inserted text is never scanned for more names."""
    return re.sub(r"__([A-Z_]+)__", lambda m: values.get(m.group(1), m.group(0)), template)


def slug(text):
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")[:48] or "results"


def type_name(asset_type):
    return NAMES.get(asset_type) or LEGACY_NAMES.get(asset_type, asset_type)


def filters_text(applied):
    return ("filters: " + ", ".join(f"{k} = {v}" for k, v in applied.items())) if applied else "no filters applied"


def section_html(index, sec, board):
    """One section: a heading line on a board, then a grid for cards and a table for rows."""
    parts = []
    if board:
        meta = [html.escape(type_name(sec["asset_type"]))]
        if sec["query"]:
            meta.append(f"&ldquo;{html.escape(sec['query'])}&rdquo;")
        meta.append(f"sorted by {html.escape(sec['sort'])}")
        meta.append(html.escape(filters_text(sec["filters"])))
        note = f'<p>{html.escape(sec["note"])}</p>' if sec["note"] else ""
        parts.append(
            '<div class="ds-stack is-tight"><h2>{}</h2><p class="t-caption ds-muted">{}</p>{}</div>'.format(
                html.escape(sec["heading"] or sec["query"] or type_name(sec["asset_type"])), " &middot; ".join(meta), note)
        )
    if sec["cards"]:
        parts.append(f'<div class="ds-media-grid" data-grid="{index}"></div>')
    if sec["rows"]:
        parts.append(
            '<div class="ds-table-wrap"><table class="ds-table"><thead><tr><th scope="col">Title</th>'
            '<th scope="col">By</th><th scope="col"><span class="ds-muted">Link</span></th></tr></thead>'
            f'<tbody data-rows="{index}"></tbody></table></div>'
        )
    if not sec["cards"] and not sec["rows"]:
        parts.append('<p class="ds-help">No results to show for this search.</p>')
    parts.append(f'<div class="ds-row" data-refine="{index}"></div>')
    return f'<section class="ds-section ds-stack" data-section="{index}">{"".join(parts)}</section>'


def collect(sections, base):
    """The page's items, in order, and the notes to print. Keeps MAX_RESULTS and drops repeats."""
    items, failures, seen = [], [], set()
    dropped = repeats = 0
    for si, sec in enumerate(sections):
        sec["cards"] = sec["rows"] = 0
        for item in sec["results"]:
            link = (item.get("link") or "").strip()
            if not gallery_server.ITEM_LINK.fullmatch(link):
                link = ""  # only an Envato item link goes in an href: never javascript:, data: or elsewhere
            if link and link in seen:
                repeats += 1
                continue
            if len(items) >= MAX_RESULTS:
                dropped += 1
                continue
            if link:
                seen.add(link)
            kind = kind_of(sec["asset_type"], item)
            src = ""
            if kind == "card":
                try:
                    src = preview_src(item, base)
                except Exception as exc:  # report every failure, not just the first
                    failures.append(f"  - {gallery_server.plain(item.get('title', '?'))[:60]}: {exc}")
                    continue
            items.append({
                "s": si, "kind": kind, "ratio": ratio_of(sec["asset_type"]),
                "title": item.get("title", ""), "author": item.get("author", ""),
                "link": link or "#", "src": src,
                "section": sec["heading"] or sec["query"], "type": sec["asset_type"],
            })
            sec["cards" if kind == "card" else "rows"] += 1
    notes = []
    if dropped:
        notes.append(f"note: kept the first {MAX_RESULTS} results and dropped {dropped}; "
                     f"one request is limited to {MAX_RESULTS}")
    if repeats:
        notes.append(f"note: {repeats} result(s) already on the page were shown once")
    return items, failures, notes


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("input", help="results JSON file, or - for stdin")
    ap.add_argument("--out", help="output HTML path (default: the gallery cache folder, served locally)")
    ap.add_argument("--open", action="store_true", help="also open the page in the default browser")
    ap.add_argument("--no-serve", action="store_true", help="do not start the local server; print a file:// link")
    ap.add_argument("--keep", action="store_true", help="keep the page past the 7-day clean-up")
    ap.add_argument("--no-open", action="store_true", help=argparse.SUPPRESS)  # old flag, now the default
    args = ap.parse_args()

    source, source_line = resolve_source()
    print(source_line)
    if source == BUNDLED_DIR:
        # the live skill is not usable, but a partly present one can still be compared
        note = check_theme_sync.behind_note()
        if note:
            print(f"warning: {note}", file=sys.stderr)
    raw = sys.stdin.read() if args.input == "-" else Path(args.input).read_text()
    spec = json.loads(raw)
    input_base = Path.cwd() if args.input == "-" else Path(args.input).resolve().parent
    sections = sections_of(spec)
    if not any(sec["results"] for sec in sections):
        sys.exit("error: no results in input")

    items, failures, notes = collect(sections, input_base)
    if not items:
        sys.exit("error: no usable results\n" + "\n".join(failures))

    board = isinstance(spec.get("sections"), list) and bool(spec.get("sections"))
    project = str(spec.get("project") or "").strip()[:60]
    keep = bool(args.keep or spec.get("keep") is True)
    types = []
    for sec in sections:
        name = type_name(sec["asset_type"])
        if name not in types:
            types.append(name)
    if board:
        title = spec.get("title") or "Board"
        heading = html.escape(title)
        eyebrow = "board &middot; " + html.escape(", ".join(types))
        if project:
            eyebrow = html.escape(project) + " &middot; " + eyebrow
        meta = [f"<span><strong>{len(items)}</strong> results in <strong>{len(sections)}</strong> sections</span>"]
        brief = f'<p>{html.escape(spec["brief"])}</p>' if spec.get("brief") else ""
        filters = ""
    else:
        sec = sections[0]
        title = sec["query"] or "search"
        heading = f"&ldquo;{html.escape(title)}&rdquo;"
        eyebrow = html.escape(sec["asset_type"])
        if project:
            eyebrow = html.escape(project) + " &middot; " + eyebrow
        meta = [f"<span><strong>{len(items)}</strong> results</span>",
                f"<span>sorted by <strong>{html.escape(sec['sort'])}</strong></span>",
                f"<span>{html.escape(filters_text(sec['filters']))}</span>"]
        brief = ""
        filters = filters_panel(sec["asset_type"], sec["filters"])

    # "</" inside inline JSON would end the script tag early
    data_json = inline_json(items)
    sections_json = inline_json([
        {"heading": sec["heading"], "query": sec["query"], "type": sec["asset_type"],
         "type_name": type_name(sec["asset_type"]), "sort": sec["sort"], "filters": sec["filters"],
         "page": sec["page"]}
        for sec in sections
    ])
    if keep:
        meta.append("<span>kept past the 7-day clean-up</span>")

    theme = read_theme_json(source)
    brand_html, place = brand_parts(theme, source)
    tokens = (source / "tokens.css").read_text(encoding="utf-8")
    components = (source / "components.css").read_text(encoding="utf-8")
    page = fill(TEMPLATE, {
        "TITLE": html.escape(title),
        "FONT_LINKS": font_links(theme),
        "CSS": "\n" + tokens + "\n" + components + "\n" + PAGE_CSS,
        "BRAND_TOPLEFT": brand_html if place == "topleft" else "",
        "BRAND_ABOVE": brand_html if place == "above" else "",
        "EYEBROW": eyebrow,
        "HEADING": heading,
        "BRIEF": brief,
        # a middle dot between statements, so on a wide screen "sorted by popular" and "filters: ..."
        # do not read as one phrase; the dot is hidden from screen readers, which pause at each span
        "META": '\n        <span aria-hidden="true">&middot;</span>\n        '.join(meta),
        "SECTIONS": "\n  ".join(section_html(i, sec, board) for i, sec in enumerate(sections)),
        "FILTERS": filters,
        "DATA": data_json,
        "SECTIONS_DATA": sections_json,
        "KEEP_META": gallery_server.KEEP_META.decode("ascii") + "\n" if keep else "",
    })

    cache = gallery_server.DEFAULT_DIR
    name = slug(f"{project} {title}" if project else title)
    if args.out:
        out = Path(args.out)
        out.parent.mkdir(parents=True, exist_ok=True)
    else:
        gallery_server.private_dir(cache)
        # A rebuild from a page's saved input (inputs/<page>.json) keeps that page's name, suffix
        # and all, and so its picks. Any other build that would land on an existing page gets a new
        # name, so two searches never overwrite each other.
        inputs_dir = (cache / gallery_server.INPUTS_DIR).resolve()
        source_path = None if args.input == "-" else Path(args.input).resolve()
        if source_path and source_path.parent == inputs_dir and gallery_server.PAGE_NAME.fullmatch(source_path.stem + ".html"):
            name = source_path.stem
        out = cache / f"{name}.html"
        if out.exists() and not (source_path and source_path.parent == inputs_dir and source_path.stem == name):
            n = 2
            while (cache / f"{name}-{n}.html").exists():
                n += 1
            out = cache / f"{name}-{n}.html"
    gallery_server.write_private(out, page)
    if not args.out:
        # the input beside the page, so a later request (Next page, More like this) can add to it and rebuild
        inputs = gallery_server.private_dir(cache / gallery_server.INPUTS_DIR)
        gallery_server.write_private(inputs / f"{out.stem}.json", json.dumps(spec, ensure_ascii=False))
        prune(cache)
        gone = gallery_server.remove_legacy()
        if gone:
            print(f"removed {gone} page(s) with embedded previews that an older version left in {gallery_server.LEGACY_DIR}")

    cards = sum(1 for it in items if it["kind"] == "card")
    print(f"wrote {out} ({out.stat().st_size // 1024} KB, {cards} images, {len(items) - cards} list rows)")
    link = out.resolve().as_uri()
    if not args.no_serve and out.resolve().parent == cache.resolve():
        try:
            port = gallery_server.ensure(cache, gallery_server.DEFAULT_IDLE)
        except Exception as exc:
            port = None
            print(f"note: local server failed ({exc})")
        if port:
            link = f"http://127.0.0.1:{port}/{out.name}"
        else:
            print("note: local server unavailable; using a file:// link, which may need copying into a browser")
    print(f"open: {link}")
    if not args.out:
        print(f"input: {cache / gallery_server.INPUTS_DIR / (out.stem + '.json')}")
    if keep:
        print("kept: the 7-day clean-up skips this page and its picks; delete it from the gallery folder when done")
    for note in notes:
        print(note)
    if failures:
        print(f"{len(failures)} preview(s) skipped:\n" + "\n".join(failures))
    if args.open:
        webbrowser.open(link)


def prune(folder):
    """Delete gallery pages older than KEEP_DAYS so the cache folder does not grow.

    One rule, kept in gallery_server.prune(): only pages this builder made are removed, so other
    files served from the same folder (option pages, for instance) are left alone.
    """
    return gallery_server.prune(folder)


if __name__ == "__main__":
    main()
