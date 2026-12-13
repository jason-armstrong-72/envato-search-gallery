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
# cover images of templates, fonts, 3D and so on are 3:2.
WIDE_TYPES = {"stock-video", "video-templates"}
NAMES = {
    "photos": "Photos", "stock-video": "Stock video", "music": "Music", "sound-effects": "Sound effects",
    "graphics": "Graphics", "graphic-templates": "Graphic templates", "fonts": "Fonts",
    "presentation-templates": "Presentation templates", "video-templates": "Video templates",
    "web-templates": "Web templates", "3d": "3D", "add-ons": "Add-ons", "wordpress": "WordPress",
    "cms-templates": "CMS templates",
}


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
        if asset_type not in NAMES:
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


# The wording of a filter chip: a change to the search, not a bare value.
FILTER_NAMES = {"colors": "Colour", "number_of_people": "Number of people"}


def filter_title(name):
    return FILTER_NAMES.get(name) or name.replace("_", " ").capitalize()


def filter_label(name, value):
    """A chip's words: 'Switch to portrait', 'Colour: blue', 'Number of people: no people'."""
    if name == "orientation":
        return f"Switch to {value}"
    return f"{filter_title(name)}: {value[:1].lower() + value[1:]}"


def filters_panel(asset_type, applied):
    """The filters available for the asset type, as groups of chips, or "" when there are none.

    Each chip copies a request for the same search with that filter; the page never searches."""
    available = load_filters(asset_type)
    if not available:
        return ""
    groups = []
    for name, values in available.items():
        is_applied = name in applied
        if isinstance(values, list):
            chips = "".join(
                '<button type="button" class="ds-chip is-action{}" data-filter-name="{}" data-filter-value="{}"'
                ' aria-pressed="{}">{}</button>'.format(
                    " is-selected" if is_applied and str(applied[name]) == v else "",
                    html.escape(name, quote=True), html.escape(v, quote=True),
                    "true" if is_applied and str(applied[name]) == v else "false", html.escape(filter_label(name, v)),
                )
                for v in values
            )
            body = f'<div class="ds-row">{chips}</div>'
        else:
            body = f'<p class="t-caption ds-muted">{html.escape(str(values))}</p>'
        groups.append(f'<div class="filter-group"><p class="t-eyebrow ds-muted">{html.escape(filter_title(name))}</p>{body}</div>')
    return ('<p class="t-caption ds-muted">This page cannot search again by itself. Each chip copies a request for '
            'this search to paste into your Claude chat.</p>' + "".join(groups))


def rail_filters(asset_type, inner):
    if not inner:
        return ""
    return ('<div class="ds-accordion rail-filters"><details><summary>Filters ({})</summary>'
            '<div class="filter-body">{}</div></details></div>'.format(html.escape(type_name(asset_type).lower()), inner))


def sheet_filters(asset_type, inner):
    if not inner:
        return ""
    return ('<div class="ds-backdrop sheet-bd" id="sheetFilters" hidden><div class="ds-modal sheet" role="dialog" '
            'aria-modal="true" aria-labelledby="sheetFiltersTitle"><button type="button" class="ds-icon-btn" data-close '
            'aria-label="Close"><span data-ico="x"></span></button><h3 id="sheetFiltersTitle">Filters ({})</h3>'
            '<div class="filter-body">{}</div></div></div>'.format(html.escape(type_name(asset_type).lower()), inner))


CROPS = "".join(
    f'<button type="button" data-frame="{v}" aria-pressed="{"true" if not v else "false"}">{label}</button>'
    for v, label in (("", "Off"), ("16 / 9", "16:9"), ("4 / 5", "4:5"), ("1 / 1", "1:1"), ("9 / 16", "9:16")))


def section_label(sec):
    return sec["heading"] or sec["query"] or type_name(sec["asset_type"])


def rail_sections(sections):
    """The rail's section list on a board: each section with its count and a dot when it holds picks."""
    links = "".join(
        '<a class="ds-nav-link rail-link" href="#sec-{i}" data-nav="sec-{i}"><span class="rail-name">{name}</span>'
        '<span class="rail-meta"><span class="rail-picks" hidden><span class="dot" aria-hidden="true"></span>'
        '<span class="n"></span><span class="vh"> picked,</span></span><span class="rail-count">{n}</span>'
        '<span class="vh"> results</span></span></a>'.format(i=i, name=html.escape(section_label(sec)), n=sec["cards"] + sec["rows"])
        for i, sec in enumerate(sections))
    return ('<div class="rail-block"><p class="t-eyebrow ds-muted">Sections</p>'
            f'<nav class="rail-nav" aria-label="Sections">{links}</nav></div>')


def chip_bar(sections, board, has_filters):
    """The phone's sticky chip bar: filters, crop, picks only, then the sections."""
    chips = []
    if has_filters:
        chips.append('<button type="button" class="ds-chip is-action" data-action="sheet" data-sheet="sheetFilters" '
                     'aria-haspopup="dialog"><span data-ico="sliders"></span><span>Filters</span></button>')
    chips.append('<button type="button" class="ds-chip is-action" data-action="sheet" data-sheet="sheetCrop" '
                 'aria-haspopup="dialog" id="cropChip"><span data-ico="crop"></span><span class="lbl">Crop: off</span></button>')
    chips.append('<button type="button" class="ds-chip is-action" data-action="picks-only" aria-pressed="false" '
                 'id="poChip">Picks only</button>')
    if board:
        chips.append('<span class="sep" aria-hidden="true"></span>')
        for i, sec in enumerate(sections):
            chips.append(
                '<a class="ds-chip is-action" href="#sec-{i}" data-nav="sec-{i}"><span>{name}</span>'
                '<span class="chip-count">{n}</span><span class="chip-picks" hidden><span class="dot" aria-hidden="true"></span>'
                '<span class="n"></span></span></a>'.format(i=i, name=html.escape(section_label(sec)), n=sec["cards"] + sec["rows"]))
    return "".join(chips)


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


# The recipe's body rules, then the page's own rules, each one something JA cannot express. Every size
# is a design system token or a calc on tokens; a media query condition cannot hold a variable, so the
# one phone breakpoint is written in it.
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
/* A rule with an author display value beats the hidden attribute, so hidden is made to win. */
[hidden] { display: none !important; }
/* The sizes JA has no token for, each built from tokens: the rail, the dock and the widest preview
   (Envato's previews are about 600 wide, so nothing is shown larger than that). */
:root { --rail-w: calc(var(--sp-mediamin) - var(--size-8)); --dock-h: calc(var(--size-48) + var(--size-24)); --preview-max: calc(var(--sp-maxw) / 2 + var(--size-40)); --pick: var(--focus); }
@media (prefers-reduced-motion: no-preference) { html { scroll-behavior: smooth; } }
/* Text for screen readers only, and an icon that takes its colour and size from the text. */
.vh { position: absolute; width: var(--size-4); height: var(--size-4); overflow: hidden; clip-path: inset(50%); white-space: nowrap; }
.ico { width: var(--icon-s); height: var(--icon-s); flex: none; }
.ico * { vector-effect: non-scaling-stroke; }
/* The page does not scroll behind an open dialog. */
body.no-scroll { overflow: hidden; }
.mob-only { display: none; }
/* A preview keeps the shape Envato serves it in: video covers are 16:9, and the cover images of
   templates, fonts, 3D and so on are 3:2. Photos keep the design system's 4:3. */
.ds-media-thumb img[data-ratio="wide"] { aspect-ratio: 16 / 9; }
.ds-media-thumb img[data-ratio="cover"] { aspect-ratio: 3 / 2; }
/* Frames: with a frame chosen, each preview shows whole (its own shape, not cropped to the grid's)
   and a frame of the chosen shape sits over its centre. The veil outside the frame is translucent,
   so nothing in the preview, its watermark included, is hidden; the preview itself is unchanged. */
.ds-media-thumb, .frame-host { position: relative; overflow: hidden; }
body[data-frame] .ds-media-thumb img[data-ratio] { aspect-ratio: auto; }
.frame { position: absolute; left: 50%; top: 50%; transform: translate(-50%, -50%); aspect-ratio: var(--frame); outline: medium solid var(--accent); box-shadow: 0 0 0 100vmax color-mix(in srgb, var(--bg) 55%, transparent); pointer-events: none; }
.frame.is-wide { width: 100%; }
.frame.is-tall { height: 100%; }

/* The shell: the design system's page, widened to use a big screen, with room left for the dock. */
.shell.ds-page { max-width: calc(var(--sp-maxw) + 10 * var(--size-48)); padding: var(--sp-pagetop) var(--size-24) calc(var(--sp-pagebot) + var(--dock-h)); }
.t-h2 { overflow-wrap: anywhere; }
.pagehead { display: flex; align-items: flex-end; justify-content: space-between; gap: var(--sp-gap); padding-bottom: var(--sp-gap); margin-bottom: var(--size-24); border-bottom: thin solid var(--border); }
.pagehead .ds-stack { min-width: 0; }
.brief-line { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.layout { display: grid; grid-template-columns: var(--rail-w) minmax(0, 1fr); gap: var(--size-24); align-items: start; }

/* The rail sticks to the top and scrolls on its own when it is taller than the screen. */
.rail { position: sticky; top: var(--size-24); max-height: calc(100vh - var(--size-48)); overflow-y: auto; overscroll-behavior: contain; display: flex; flex-direction: column; gap: var(--size-24); padding: var(--size-4); }
body.has-dock .rail { max-height: calc(100vh - var(--size-48) - var(--dock-h)); }
.rail-block { display: flex; flex-direction: column; gap: var(--size-8); }
.rail-nav { display: flex; flex-direction: column; gap: var(--size-4); }
.rail-link.ds-nav-link { display: flex; justify-content: space-between; align-items: center; gap: var(--size-8); min-height: var(--size-40); padding: 0 var(--sp-chipx); border-radius: var(--sp-rchip); box-shadow: none; }
.rail-link.ds-nav-link.is-current { background: color-mix(in srgb, var(--ink) var(--tint), transparent); color: var(--ink); }
.rail-name { min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.rail-meta { display: inline-flex; align-items: center; gap: var(--size-8); flex: none; }
.rail-count, .rail-picks, .chip-count, .chip-picks { font-family: var(--t-code-f); font-size: var(--t-code-s); }
.rail-count { color: var(--muted); }
.rail-picks, .chip-picks { display: inline-flex; align-items: center; gap: var(--size-4); }
.dot { display: inline-block; width: var(--size-8); height: var(--size-8); border-radius: 50%; background: var(--pick); }
.crop-seg.is-grid { display: grid; grid-template-columns: repeat(5, 1fr); width: 100%; }
.crop-seg.is-grid button { padding: 0 var(--size-4); }
.switch-row { display: flex; align-items: center; justify-content: space-between; gap: var(--size-8); }
.rail-filters { border-top: thin solid var(--border); }
.filter-body, .filter-group { display: flex; flex-direction: column; gap: var(--sp-chipx); }
.filter-group { gap: var(--size-8); }

/* A section: its heading row, with Next page at the right, then a grid or a list. */
.board-sec { scroll-margin-top: var(--size-24); }
.board-sec + .board-sec { margin-top: var(--size-48); }
.sec-head { display: flex; align-items: flex-end; justify-content: space-between; gap: var(--sp-gap); margin-bottom: var(--sp-gap); }
.sec-head .ds-stack { min-width: 0; }
.sec-head > .ds-row { flex: none; }
.next-btn.ds-btn-ghost { padding: 0 var(--sp-chipx); gap: var(--size-8); text-decoration: none; flex: none; }
/* The grid is denser than the design system's default, and Envato's 600 wide previews stay sharp. */
.ds-media-grid { grid-template-columns: repeat(auto-fill, minmax(calc(var(--sp-mediamin) - var(--size-20)), 1fr)); }

/* A card: the image leads, the title takes two lines, and Pick is a full-width strip at the foot. */
.thumb-wrap { position: relative; }
.ds-media-card:has(.ds-media-thumb:focus-visible) { outline: medium solid var(--focus); outline-offset: var(--size-8); }
.ds-media-thumb:focus-visible { outline: none; }
.ds-media-card.is-picked { box-shadow: 0 0 0 calc(var(--size-4) / 2) var(--pick); }
.badge { position: absolute; top: var(--size-8); left: var(--size-8); display: none; place-items: center; width: var(--size-28); height: var(--size-28); border-radius: 50%; background: var(--pick); color: var(--btn-ink); pointer-events: none; }
.is-picked .badge { display: grid; }
.ds-media-card figcaption { padding: var(--sp-chipx) var(--sp-chipx) var(--size-12); gap: var(--size-4); }
.title-row { display: flex; align-items: flex-start; gap: var(--size-4); }
.title-row .ds-media-title { flex: 1; min-width: 0; display: -webkit-box; -webkit-line-clamp: 2; -webkit-box-orient: vertical; overflow: hidden; }
.ext.ds-icon-btn { flex: none; color: var(--muted); }
.pick-strip.ds-btn-ghost { width: 100%; margin-top: auto; min-height: var(--size-40); padding: 0 var(--sp-chipx); gap: var(--size-8); border-radius: 0; border-top: thin solid var(--border); text-decoration: none; color: var(--ink); }
.pick-strip.ds-btn-ghost:focus-visible { outline-offset: calc(-1 * var(--size-4)); }
@media (hover: hover) {
  .pick-strip.ds-btn-ghost:hover { background: color-mix(in srgb, var(--ink) var(--tint), transparent); color: var(--ink); }
  .pick-strip.ds-btn-ghost[aria-pressed="true"]:hover { background: color-mix(in srgb, var(--pick) 86%, var(--bg)); color: var(--btn-ink); }
}
.pick-strip.ds-btn-ghost[aria-pressed="true"] { background: var(--pick); color: var(--btn-ink); border-top-color: var(--pick); }

/* Music and sound effects: one line each, with Pick at the right. */
.audio-list { list-style: none; margin: 0; padding: 0; border: thin solid var(--border); border-radius: var(--size-24); background: var(--surface); overflow: hidden; }
.audio-row { display: grid; grid-template-columns: var(--size-40) minmax(0, 1fr) minmax(0, var(--sp-mediamin)) auto auto; align-items: center; gap: var(--sp-gap); padding: var(--size-8) var(--sp-chipx); }
.audio-row + .audio-row { border-top: thin solid var(--border); }
.audio-row.is-picked { background: color-mix(in srgb, var(--ink) var(--tint), transparent); }
.note-tile { display: grid; place-items: center; width: var(--size-40); height: var(--size-40); border-radius: var(--size-12); background: var(--bg); color: var(--muted); }
.audio-title, .audio-author { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.listen.ds-btn-ghost { padding: 0 var(--size-8); gap: var(--size-8); text-decoration: none; color: var(--muted); }
.pick-chip.ds-chip.is-action { gap: var(--size-8); color: var(--ink); border-color: var(--muted); }
.pick-chip.ds-chip.is-action.is-selected, .pick-chip.ds-chip.is-action.is-selected:is(:hover, :focus-visible) { background: var(--pick); border-color: var(--pick); color: var(--btn-ink); }
.page-foot { margin-top: var(--size-64); padding-top: var(--sp-gap); border-top: thin solid var(--border); }

/* The dock rises from the bottom once something is picked: thumbnails, then the actions. */
.dock { position: fixed; left: 50%; bottom: 0; z-index: 50; box-sizing: border-box; width: min(var(--sp-maxw), calc(100% - var(--size-48))); height: var(--dock-h); display: flex; align-items: center; gap: var(--sp-gap); padding: 0 var(--size-12) 0 var(--size-24); background: var(--surface); border: thin solid var(--border); border-bottom: 0; border-radius: var(--size-24) var(--size-24) 0 0; transform: translate(-50%, 0); visibility: visible; }
.dock.is-hidden { transform: translate(-50%, calc(100% + var(--size-8))); visibility: hidden; }
@media (prefers-reduced-motion: no-preference) {
  .dock { transition: transform var(--motion), visibility 0s; }
  .dock.is-hidden { transition: transform var(--motion), visibility 0s linear 0.2s; }
}
.dock-count { flex: none; display: flex; align-items: baseline; gap: var(--size-8); white-space: nowrap; }
.dock-strip { flex: 1; min-width: 0; display: flex; align-items: center; gap: var(--size-12); overflow-x: auto; padding: var(--size-12) var(--size-8) var(--size-8) var(--size-4); scrollbar-width: thin; }
.dock-group { display: flex; align-items: center; gap: var(--size-8); flex: none; }
.dock-group + .dock-group { padding-left: var(--size-12); border-left: thin solid var(--border); }
.dock-group-label { color: var(--muted); max-width: var(--size-88); overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.dock-thumb { position: relative; flex: none; width: calc(var(--size-40) + var(--size-4)); height: calc(var(--size-40) + var(--size-4)); }
.dock-thumb > button:first-child { display: grid; place-items: center; width: 100%; height: 100%; padding: 0; border: thin solid var(--border); border-radius: var(--size-8); background: var(--bg); color: var(--muted); overflow: hidden; cursor: pointer; }
.dock-thumb > button:first-child img { width: 100%; height: 100%; object-fit: cover; display: block; }
.dock-thumb > button:first-child:focus-visible { outline: medium solid var(--focus); outline-offset: var(--size-4); }
.dock-x { position: absolute; top: calc(-1 * var(--size-8)); right: calc(-1 * var(--size-8)); display: grid; place-items: center; width: var(--size-24); height: var(--size-24); padding: 0; border: 0; border-radius: 50%; background: var(--btn-bg); color: var(--btn-ink); cursor: pointer; opacity: 0; }
.dock-x .ico { width: var(--size-12); height: var(--size-12); }
.dock-thumb:hover .dock-x, .dock-thumb:focus-within .dock-x { opacity: 1; }
.dock-x:focus-visible { outline: medium solid var(--focus); outline-offset: var(--size-4); }
@media (pointer: coarse) { .dock-x { opacity: 1; } }
.dock-actions { flex: none; display: flex; align-items: center; gap: var(--size-4); }
.dock-actions .ds-btn-ghost { padding: 0 var(--size-12); gap: var(--size-8); text-decoration: none; }
.dock-actions .clear-btn { color: var(--muted); text-decoration: underline; text-underline-offset: var(--size-4); }
.dock-actions .ds-status { margin-right: var(--size-8); white-space: nowrap; }
.dock-actions .ds-btn, .sheet-actions .ds-btn, .lb-actions .ds-btn { gap: var(--size-8); }
.more-btn.ds-icon-btn { width: var(--target-coarse); height: var(--target-coarse); border: thin solid var(--border); }

/* Toasts sit beside the control that was pressed: above the dock on the page, inside a dialog when one is open. */
.toasts { position: fixed; left: 50%; bottom: var(--size-24); z-index: 60; transform: translateX(-50%); width: min(var(--preview-max), calc(100% - var(--size-24))); display: flex; flex-direction: column; gap: var(--size-8); pointer-events: none; }
body.has-dock .toasts.page-host { bottom: calc(var(--dock-h) + var(--size-12)); }
.toasts .ds-toast { pointer-events: auto; }
.ds-toast.is-rich { border-radius: var(--size-24); align-items: flex-start; }
.ds-toast .toast-body { flex: 1; min-width: 0; display: flex; flex-direction: column; gap: var(--size-8); }
.toast-code, .ds-toast code.inline { font-family: var(--t-code-f); font-size: var(--t-code-s); line-height: var(--t-code-lh); background: color-mix(in srgb, var(--btn-ink) 14%, transparent); }
.toast-code { display: block; padding: var(--size-8) var(--size-12); border-radius: var(--size-12); overflow-wrap: anywhere; }
.ds-toast code.inline { padding: 0 var(--size-8); border-radius: var(--size-8); }
.overlay-host { position: absolute; z-index: 5; top: var(--size-88); }

/* The enlarged view and Compare fill the screen on the page colour, with a header for the crop guide. */
#lb, #cmp { flex-direction: column; padding: 0; overflow: hidden; background: var(--bg); }
.ov-head { display: flex; align-items: center; justify-content: space-between; gap: var(--sp-gap); flex-wrap: wrap; padding: var(--size-12) var(--size-24); border-bottom: thin solid var(--border); }
.ov-head .ds-row { gap: var(--size-12); }
.ov-close.ds-icon-btn { width: var(--target-coarse); height: var(--target-coarse); border: thin solid var(--border); }
.lb-stage { position: relative; flex: 1; min-height: 0; display: flex; align-items: center; justify-content: center; padding: var(--size-24) calc(var(--size-64) + var(--size-8)); overflow: auto; touch-action: pan-y; }
.lb-stage > .ds-icon-btn { position: absolute; top: 50%; transform: translateY(-50%); width: var(--target-coarse); height: var(--target-coarse); border: thin solid var(--border); background: color-mix(in srgb, var(--bg) 80%, transparent); }
.lb-stage > .ds-lightbox-prev { left: var(--size-12); }
.lb-stage > .ds-lightbox-next { right: var(--size-12); }
.lb-img { width: min(100%, var(--preview-max)); border-radius: var(--size-12); }
#lb .ds-lightbox-figure { margin: 0 auto; }
#lb .ds-lightbox-figure img { width: 100%; max-width: none; border-radius: 0; }
#lb .ds-lightbox-figure figcaption { max-width: var(--preview-max); }
.lb-actions { justify-content: center; }
.lb-actions .ds-btn-ghost { gap: var(--size-8); padding: var(--size-12) var(--sp-chipx); }
.lb-pick[aria-pressed="true"] { background: var(--pick); border-color: var(--pick); color: var(--btn-ink); }
.cmp-grid { flex: 1; min-height: 0; display: grid; grid-template-columns: repeat(var(--n, 2), minmax(0, 1fr)); gap: var(--size-24); align-items: start; padding: var(--size-24); overflow: auto; }
.cmp-col { display: flex; flex-direction: column; align-items: center; gap: var(--size-8); min-width: 0; text-align: center; margin: 0; }
.cmp-thumb { width: min(100%, var(--preview-max)); border-radius: var(--size-12); }
.cmp-thumb img { display: block; width: 100%; height: auto; }
.cmp-col .ds-media-title { display: -webkit-box; -webkit-line-clamp: 2; -webkit-box-orient: vertical; overflow: hidden; max-width: var(--preview-max); }
.cmp-col .ds-btn-ghost { gap: var(--size-8); padding: var(--size-12) var(--sp-chipx); }
.cmp-note { padding: var(--size-12) var(--size-24) 0; }
.cmp-dots { display: none; justify-content: center; gap: var(--size-4); padding: var(--size-8) 0 var(--size-12); }
.cmp-dots button { width: var(--size-32); height: var(--size-32); display: grid; place-items: center; padding: 0; border: 0; background: transparent; cursor: pointer; }
.cmp-dots button::before { content: ""; width: var(--size-8); height: var(--size-8); border-radius: 50%; border: thin solid var(--ink); box-sizing: border-box; }
.cmp-dots button[aria-current="true"]::before { background: var(--ink); }
.cmp-dots button:focus-visible { outline: medium solid var(--focus); border-radius: 50%; }

/* Dialogs: the phone sheets and the clipboard box are the design system's modal, with a scroll limit. */
.sheet.ds-modal { max-height: 85vh; overflow: auto; }
.sheet-actions { display: flex; flex-direction: column; gap: var(--size-8); }
.sheet-actions .ds-btn, .sheet-actions .ds-btn-ghost { width: 100%; justify-content: flex-start; gap: var(--size-12); }

/* The phone chip bar: sections, filters and crop, always in reach at the top. */
.chipbar { display: none; }

@media (max-width: 809px) {
  :root { --dock-h: var(--size-64); }
  .desk-only { display: none !important; }
  .mob-only { display: initial; }
  .more-btn.mob-only { display: inline-flex; }
  .brief-line { white-space: normal; }
  .shell.ds-page { padding: var(--size-32) var(--sp-pagex) calc(var(--sp-pagebot) + var(--dock-h) + env(safe-area-inset-bottom)); }
  .pagehead { align-items: flex-start; margin-bottom: 0; padding-bottom: var(--size-12); border-bottom: 0; }
  .layout { display: block; }
  .rail { display: none; }
  .chipbar { display: block; position: sticky; top: 0; z-index: 40; margin: 0 calc(-1 * var(--sp-pagex)) var(--size-12); background: var(--bg); border-bottom: thin solid var(--border); }
  .chipbar-in { display: flex; gap: var(--size-8); overflow-x: auto; padding: var(--size-8) var(--sp-pagex); scrollbar-width: none; }
  .chipbar-in::-webkit-scrollbar { display: none; }
  .chipbar .ds-chip { flex: none; white-space: nowrap; min-height: var(--size-40); gap: var(--size-8); }
  .chipbar .sep { flex: none; align-self: stretch; margin: var(--size-8) var(--size-4); border-left: thin solid var(--border); }
  .chip-count { opacity: 0.8; }
  .board-sec { scroll-margin-top: calc(var(--size-64) + var(--size-4)); }
  .board-sec + .board-sec { margin-top: var(--size-40); }
  .sec-head { align-items: flex-start; margin-bottom: var(--size-12); }
  .next-btn .hint { display: none; }
  .ds-media-grid { grid-template-columns: repeat(2, minmax(0, 1fr)); gap: var(--size-12); }
  .ds-media-card { border-radius: var(--size-20); }
  .ds-media-card .ds-media-title { font-family: var(--t-label-f); font-size: var(--t-label-s); font-weight: var(--t-label-w); letter-spacing: var(--t-label-tr); line-height: var(--t-label-lh); }
  .ds-media-card figcaption { padding: var(--size-8) var(--size-12); }
  .ds-media-card .ds-media-meta { font-size: var(--t-caption-s); white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
  .pick-strip.ds-btn-ghost { min-height: var(--target-coarse); }
  .audio-row { grid-template-columns: var(--size-40) minmax(0, 1fr) auto; grid-template-areas: "tile title pick" "tile author pick" "tile listen pick"; row-gap: 0; column-gap: var(--size-12); padding: var(--size-12); }
  .note-tile { grid-area: tile; align-self: start; }
  .audio-title { grid-area: title; white-space: normal; }
  .audio-author { grid-area: author; }
  .listen.ds-btn-ghost { grid-area: listen; justify-self: start; padding: 0; min-height: var(--size-32); text-decoration: underline; text-underline-offset: var(--size-4); }
  .pick-chip.ds-chip.is-action { grid-area: pick; min-height: var(--target-coarse); }
  .dock { left: 0; width: 100%; height: auto; min-height: var(--dock-h); padding: var(--size-8) var(--sp-pagex) calc(var(--size-8) + env(safe-area-inset-bottom)); gap: var(--size-8); border-left: 0; border-right: 0; border-radius: var(--size-20) var(--size-20) 0 0; transform: none; }
  .dock.is-hidden { transform: translateY(calc(100% + var(--size-8))); }
  .dock-count, .dock-group-label { display: none; }
  .dock-strip { gap: var(--size-8); max-width: calc(5 * var(--size-40) + 4 * var(--size-8) + var(--size-12)); }
  .dock-group { gap: var(--size-8); }
  .dock-group + .dock-group { padding-left: var(--size-8); }
  .dock-thumb { width: var(--size-40); height: var(--size-40); }
  .dock-actions { margin-left: auto; gap: var(--size-8); }
  .toasts { bottom: calc(var(--size-12) + env(safe-area-inset-bottom)); }
  body.has-dock .toasts.page-host { bottom: calc(var(--dock-h) + var(--size-12) + env(safe-area-inset-bottom)); }
  .overlay-host { top: auto; bottom: calc(var(--size-12) + env(safe-area-inset-bottom)); }
  .ov-head { padding: var(--size-32) var(--sp-pagex) var(--size-8); gap: var(--size-8); }
  .ov-head > .ds-row { display: contents; }
  .ov-head > :first-child { flex: 1; min-width: 0; }
  .ov-head .ov-close { order: 2; }
  .ov-head .crop-wrap { order: 3; width: 100%; }
  .ov-head .crop-wrap .ds-segmented { width: 100%; display: grid; grid-template-columns: repeat(5, 1fr); }
  .lb-stage { padding: var(--size-12) var(--sp-pagex); align-items: flex-start; }
  .lb-stage > .ds-icon-btn { top: calc(var(--size-12) + var(--size-64)); }
  .keys-hint { display: none; }
  .cmp-note { padding: var(--size-8) var(--sp-pagex) 0; }
  .cmp-grid { display: flex; gap: 0; padding: var(--size-12) 0; scroll-snap-type: x mandatory; scrollbar-width: none; }
  .cmp-grid::-webkit-scrollbar { display: none; }
  .cmp-col { flex: 0 0 100%; box-sizing: border-box; padding: 0 var(--sp-pagex); scroll-snap-align: center; }
  .cmp-dots { display: flex; }
  .sheet-bd.ds-backdrop { place-items: end stretch; padding: 0; }
  .sheet.ds-modal { width: 100%; border-radius: var(--size-24) var(--size-24) 0 0; border-bottom: 0; padding-bottom: calc(var(--sp-cardpad) + env(safe-area-inset-bottom)); }
}
"""

# The page. Layout, card anatomy, dock, toasts, enlarged view and Compare follow design B, "Rail and dock".
TEMPLATE = r"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
__KEEP_META__<meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover">
<title>Asset search: __TITLE__</title>
__FONT_LINKS__
<style>__CSS__</style>
</head>
<body>
<div class="ds-page is-app shell" id="app">
  <header class="pagehead">
    <div class="ds-stack is-tight">
      __BRAND__<p class="t-eyebrow ds-muted">Envato &middot; __EYEBROW__</p>
      <h1 class="t-h2">__HEADING__</h1>
      __BRIEF__
      <div class="ds-row t-label ds-muted">
        __META__
      </div>
    </div>
    <div class="ds-theme-switch" role="group" aria-label="Colour mode">
      <button type="button" data-mode="light" aria-pressed="false" aria-label="Light" title="Light"><svg viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><circle cx="8" cy="8" r="3"/><path d="M8 1v1.5M8 13.5V15M1 8h1.5M13.5 8H15M3.05 3.05l1.05 1.05M11.9 11.9l1.05 1.05M12.95 3.05L11.9 4.1M4.1 11.9l-1.05 1.05"/></svg></button>
      <button type="button" data-mode="dark" aria-pressed="false" aria-label="Dark" title="Dark"><svg viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M13.5 9.5A5.5 5.5 0 0 1 6.5 2.5a5.5 5.5 0 1 0 7 7z"/></svg></button>
      <button type="button" data-mode="system" aria-pressed="true" aria-label="System" title="System"><svg viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><rect x="1.75" y="2.5" width="12.5" height="8.5" rx="1"/><path d="M8 11v2.5M5 13.5h6"/></svg></button>
    </div>
  </header>

  <div class="layout">
    <aside class="rail" aria-label="Page tools">
      __RAIL_SECTIONS__
      <div class="rail-block">
        <p class="t-eyebrow ds-muted" id="railCropLabel">Crop guide</p>
        <div class="ds-segmented crop-seg is-grid" role="group" aria-labelledby="railCropLabel" id="frames">__CROPS__</div>
      </div>
      <div class="switch-row">
        <span class="t-label" id="picksOnlyLabel">Show picks only</span>
        <button type="button" role="switch" class="ds-switch" id="picksOnly" aria-checked="false" aria-labelledby="picksOnlyLabel"></button>
      </div>
      __RAIL_FILTERS__
    </aside>

    <nav class="chipbar" aria-label="Sections and tools"><div class="chipbar-in">__CHIPS__</div></nav>

    <main id="main">
      __SECTIONS__
      <div class="ds-empty" id="emptyPicks" hidden>
        <p class="ds-empty-label">No picks yet</p>
        <p>Pick items to see them here.</p>
        <button type="button" class="ds-btn" id="showAll">Show everything</button>
      </div>
      <footer class="page-foot">
        <p class="t-caption ds-muted">Previews are loaded from Envato and are for choosing only: they may not be used in any finished work.
        Click an image to enlarge it, then use &ldquo;View on Envato&rdquo; to license and download the original on
        elements.envato.com. Music and sound effects have no preview here: listen on Envato.
        Unofficial tool, not affiliated with or endorsed by Envato.</p>
      </footer>
    </main>
  </div>
</div>

<div class="toasts page-host" id="toasts" aria-live="polite"></div>

<div class="dock is-hidden" id="dock" role="region" aria-label="Picks" inert>
  <p class="dock-count"><span class="t-title" id="pickCount">0</span><span class="t-label ds-muted">picked</span></p>
  <div class="dock-strip" id="dockStrip" role="list" aria-label="Picked items"></div>
  <div class="dock-actions">
    <span class="ds-status is-positive desk-only" id="sendStatus" hidden></span>
    <button type="button" class="ds-btn-ghost desk-only" id="comparePicks" data-action="compare"><span data-ico="cols"></span><span>Compare</span></button>
    <button type="button" class="ds-btn-ghost desk-only" id="copyLinks" data-action="copy-links"><span data-ico="link"></span><span>Copy links</span></button>
    <button type="button" class="ds-btn-ghost desk-only" id="downloadCsv" data-action="csv"><span data-ico="down"></span><span>CSV</span></button>
    <button type="button" class="ds-btn-ghost clear-btn desk-only" id="clearPicks" data-action="clear">Clear</button>
    <button type="button" class="ds-icon-btn more-btn mob-only" data-action="more" aria-label="More actions" aria-haspopup="dialog"><span data-ico="more"></span></button>
    <button type="button" class="ds-btn" id="sendPicks" data-action="send"><span data-ico="send"></span><span id="sendLabel">Send picks</span></button>
  </div>
</div>

<div class="ds-lightbox" id="lb" role="dialog" aria-modal="true" aria-labelledby="lbTitle">
  <div class="ov-head">
    <p class="t-label" id="lbPos"></p>
    <div class="ds-row">
      <div class="ds-row crop-wrap"><span class="t-eyebrow ds-muted desk-only">Crop guide</span><div class="ds-segmented crop-seg" role="group" aria-label="Crop guide">__CROPS__</div></div>
      <button type="button" class="ds-icon-btn ov-close" id="lbClose" aria-label="Close"><span data-ico="x"></span></button>
    </div>
  </div>
  <div class="lb-stage" id="lbStage">
    <button type="button" class="ds-icon-btn ds-lightbox-prev" id="lbPrev" aria-label="Previous image"><span data-ico="left"></span></button>
    <figure class="ds-lightbox-figure">
      <div class="lb-img frame-host" id="lbWrap"><img id="lbImg" alt="" referrerpolicy="no-referrer"></div>
      <figcaption>
        <p class="ds-media-title" id="lbTitle"></p>
        <p class="ds-media-meta" id="lbAuthor"></p>
        <div class="ds-row lb-actions">
          <button type="button" class="ds-btn lb-pick" id="lbPick" aria-pressed="false"></button>
          <a class="ds-btn-ghost" id="lbLink" target="_blank" rel="noopener"><span data-ico="ext"></span><span>View on Envato</span></a>
          <button type="button" class="ds-btn-ghost" id="lbMore"><span data-ico="clip"></span><span>More like this</span></button>
        </div>
        <p class="t-caption ds-muted keys-hint">Left and right arrows move, P picks, Escape closes.</p>
      </figcaption>
    </figure>
    <button type="button" class="ds-icon-btn ds-lightbox-next" id="lbNext" aria-label="Next image"><span data-ico="right"></span></button>
  </div>
  <div class="toasts overlay-host" aria-live="polite"></div>
</div>

<div class="ds-lightbox" id="cmp" role="dialog" aria-modal="true" aria-labelledby="cmpTitle">
  <div class="ov-head">
    <h2 class="t-h3" id="cmpTitle">Compare</h2>
    <div class="ds-row">
      <div class="ds-row crop-wrap"><span class="t-eyebrow ds-muted desk-only">Crop guide</span><div class="ds-segmented crop-seg" role="group" aria-label="Crop guide">__CROPS__</div></div>
      <button type="button" class="ds-icon-btn ov-close" id="cmpClose" aria-label="Close compare"><span data-ico="x"></span></button>
    </div>
  </div>
  <p class="t-caption ds-muted cmp-note" id="cmpNote" hidden></p>
  <div class="cmp-grid" id="cmpGrid"></div>
  <div class="cmp-dots" id="cmpDots" role="group" aria-label="Picks being compared"></div>
  <div class="toasts overlay-host" aria-live="polite"></div>
</div>

__SHEET_FILTERS__
<div class="ds-backdrop sheet-bd" id="sheetCrop" hidden>
  <div class="ds-modal sheet" role="dialog" aria-modal="true" aria-labelledby="sheetCropTitle">
    <button type="button" class="ds-icon-btn" data-close aria-label="Close"><span data-ico="x"></span></button>
    <h3 id="sheetCropTitle">Crop guide</h3>
    <p class="t-caption ds-muted">Draws the shape over every image. The previews are not cropped.</p>
    <div class="ds-segmented crop-seg is-grid" role="group" aria-labelledby="sheetCropTitle">__CROPS__</div>
  </div>
</div>
<div class="ds-backdrop sheet-bd" id="sheetMore" hidden>
  <div class="ds-modal sheet" role="dialog" aria-modal="true" aria-labelledby="sheetMoreTitle">
    <button type="button" class="ds-icon-btn" data-close aria-label="Close"><span data-ico="x"></span></button>
    <h3 id="sheetMoreTitle">Picks</h3>
    <p class="t-caption ds-muted" id="sheetMoreStatus"></p>
    <div class="sheet-actions">
      <button type="button" class="ds-btn" data-action="compare" id="sheetCompare"></button>
      <button type="button" class="ds-btn" data-action="copy-links"><span data-ico="link"></span><span>Copy links</span></button>
      <button type="button" class="ds-btn" data-action="csv"><span data-ico="down"></span><span>Download CSV</span></button>
      <button type="button" class="ds-btn-ghost" data-action="clear">Clear all picks</button>
    </div>
  </div>
</div>
<div class="ds-backdrop" id="dlgCopy" hidden>
  <div class="ds-modal" role="dialog" aria-modal="true" aria-labelledby="dcTitle">
    <button type="button" class="ds-icon-btn" data-close aria-label="Close"><span data-ico="x"></span></button>
    <h3 id="dcTitle">Copy this text</h3>
    <p id="dcWhy">Select the text, copy it, then paste it into your Claude chat.</p>
    <div class="ds-field">
      <label class="ds-label" for="pickText">Text to copy</label>
      <textarea class="ds-textarea" id="pickText" rows="6" readonly></textarea>
    </div>
    <div class="ds-modal-actions">
      <button type="button" class="ds-btn-ghost" data-close>Close</button>
      <button type="button" class="ds-btn" id="selectCopy">Select all</button>
    </div>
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
  var sections = JSON.parse(document.getElementById('sections').textContent);
  function $(s, r) { return (r || document).querySelector(s); }
  function $$(s, r) { return Array.prototype.slice.call((r || document).querySelectorAll(s)); }
  function esc(s) {
    return String(s == null ? '' : s).replace(/[&<>"']/g, function (c) {
      return {'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'}[c];
    });
  }
  function plural(n, one, many) { return n + ' ' + (n === 1 ? one : (many || one + 's')); }

  // ---- icons (Lucide outline), placed wherever the page has a data-ico marker ----
  var P = {
    plus: '<path d="M5 12h14M12 5v14"/>', check: '<path d="M20 6 9 17l-5-5"/>',
    ext: '<path d="M15 3h6v6"/><path d="M10 14 21 3"/><path d="M18 13v6a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V8a2 2 0 0 1 2-2h6"/>',
    clip: '<rect width="8" height="4" x="8" y="2" rx="1"/><path d="M16 4h2a2 2 0 0 1 2 2v14a2 2 0 0 1-2 2H6a2 2 0 0 1-2-2V6a2 2 0 0 1 2-2h2"/>',
    music: '<path d="M9 18V5l12-2v13"/><circle cx="6" cy="18" r="3"/><circle cx="18" cy="16" r="3"/>',
    wave: '<path d="M2 13a2 2 0 0 0 2-2V7a2 2 0 0 1 4 0v13a2 2 0 0 0 4 0V4a2 2 0 0 1 4 0v13a2 2 0 0 0 4 0v-4a2 2 0 0 1 2-2"/>',
    x: '<path d="M18 6 6 18M6 6l12 12"/>', left: '<path d="m15 18-6-6 6-6"/>', right: '<path d="m9 18 6-6-6-6"/>',
    cols: '<rect width="18" height="18" x="3" y="3" rx="2"/><path d="M12 3v18"/>',
    link: '<path d="M10 13a5 5 0 0 0 7.54.54l3-3a5 5 0 0 0-7.07-7.07l-1.72 1.71"/><path d="M14 11a5 5 0 0 0-7.54-.54l-3 3a5 5 0 0 0 7.07 7.07l1.71-1.71"/>',
    down: '<path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4"/><path d="m7 10 5 5 5-5"/><path d="M12 15V3"/>',
    send: '<path d="m22 2-7 20-4-9-9-4Z"/><path d="M22 2 11 13"/>',
    more: '<circle cx="12" cy="12" r="1"/><circle cx="19" cy="12" r="1"/><circle cx="5" cy="12" r="1"/>',
    sliders: '<path d="M4 21v-7M4 10V3M12 21v-9M12 8V3M20 21v-5M20 12V3M2 14h4M10 8h4M18 16h4"/>',
    crop: '<path d="M6 2v14a2 2 0 0 0 2 2h14"/><path d="M18 22V8a2 2 0 0 0-2-2H2"/>'
  };
  function ico(n) {
    return '<svg class="ico" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">' + P[n] + '</svg>';
  }
  $$('[data-ico]').forEach(function (m) { m.outerHTML = ico(m.getAttribute('data-ico')); });

  var lb = $('#lb'), lbImg = $('#lbImg');
  var views = [], failed = {}, current = -1;
  items.forEach(function (it, i) { it.i = i; });

  function viewLink(it, cls, text) {
    var l = document.createElement('a'); l.className = cls; l.href = it.link; l.target = '_blank';
    l.rel = 'noopener'; l.textContent = text; return l;
  }

  function card(it, i) {
    var grid = $('[data-grid="' + it.s + '"]');
    var fig = document.createElement('figure'); fig.className = 'ds-media-card'; fig.setAttribute('data-item', i);
    var wrap = document.createElement('div'); wrap.className = 'thumb-wrap';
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
    var badge = document.createElement('span'); badge.className = 'badge'; badge.setAttribute('aria-hidden', 'true'); badge.innerHTML = ico('check');
    wrap.append(thumb, badge);
    var cap = document.createElement('figcaption');
    var tr = document.createElement('div'); tr.className = 'title-row';
    var t = document.createElement('p'); t.className = 'ds-media-title'; t.textContent = it.title; t.title = it.title;
    var ext = viewLink(it, 'ds-icon-btn ext', ''); ext.innerHTML = ico('ext');
    ext.setAttribute('aria-label', 'View on Envato: ' + it.title); ext.title = 'View on Envato';
    tr.append(t, ext); cap.appendChild(tr);
    if (it.author) {
      var a = document.createElement('p'); a.className = 'ds-media-meta'; a.textContent = it.author;
      cap.appendChild(a);
    }
    fig.append(wrap, cap);
    pickButton(it, i, fig, 'ds-btn-ghost pick-strip');
    grid.appendChild(fig);
  }

  function listRow(it, i) {
    var list = $('[data-rows="' + it.s + '"]');
    var li = document.createElement('li'); li.className = 'audio-row'; li.setAttribute('data-item', i);
    var tile = document.createElement('span'); tile.className = 'note-tile'; tile.setAttribute('aria-hidden', 'true');
    tile.innerHTML = ico(it.type === 'music' ? 'music' : 'wave');
    var title = document.createElement('p'); title.className = 't-label audio-title'; title.textContent = it.title;
    var by = document.createElement('p'); by.className = 't-caption ds-muted audio-author'; by.textContent = it.author;
    var listen = viewLink(it, 'ds-btn-ghost listen', 'Listen on Envato');
    listen.insertAdjacentHTML('beforeend', ico('ext'));
    li.append(tile, title, by, listen);
    pickButton(it, i, li, 'ds-chip is-action pick-chip');
    list.appendChild(li);
  }

  // ---- layers: the enlarged view, Compare, the phone sheets and the copy box. While one is open the
  // page behind it is inert, so Tab, clicks and screen readers cannot reach it ----
  var layers = [];
  function setInert(el, on) { if (on) el.setAttribute('inert', ''); else el.removeAttribute('inert'); }
  function syncInert() {
    var open = layers.length > 0;
    setInert($('#app'), open); setInert($('#toasts'), open);
    setInert($('#dock'), open || !chosen().length);
    layers.forEach(function (l, k) { setInert(l.el, k < layers.length - 1); });
    document.body.classList.toggle('no-scroll', open);
  }
  function openLayer(el, onClose, focusEl) {
    layers.push({el: el, onClose: onClose, ret: document.activeElement});
    syncInert();
    var f = focusEl || el.querySelector('[data-close], .ov-close');
    if (f) f.focus();
  }
  function closeTop() {
    var l = layers.pop(); if (!l) return;
    l.onClose();
    syncInert();
    if (l.ret && l.ret.isConnected && !l.ret.closest('[inert]')) l.ret.focus();
  }
  function layerOpen(el) { return layers.some(function (l) { return l.el === el; }); }
  function focusables(el) {
    return $$('a[href], button:not([disabled]), textarea, [tabindex]:not([tabindex="-1"])', el)
      .filter(function (x) { return x.offsetParent !== null || x === document.activeElement; });
  }
  document.addEventListener('keydown', function (e) {
    if (!layers.length) return;
    var top = layers[layers.length - 1].el;
    if (e.key === 'Escape') { e.preventDefault(); closeTop(); return; }
    if (e.key === 'Tab') {
      var f = focusables(top); if (!f.length) return;
      var first = f[0], last = f[f.length - 1];
      if (e.shiftKey && (document.activeElement === first || !top.contains(document.activeElement))) { e.preventDefault(); last.focus(); }
      else if (!e.shiftKey && (document.activeElement === last || !top.contains(document.activeElement))) { e.preventDefault(); first.focus(); }
      return;
    }
    if (top === lb && !e.metaKey && !e.ctrlKey && !e.altKey) {
      if (e.key === 'ArrowLeft') { e.preventDefault(); show(step(current, -1)); }
      else if (e.key === 'ArrowRight') { e.preventDefault(); show(step(current, 1)); }
      else if (e.key === 'p' || e.key === 'P') { e.preventDefault(); if (current >= 0) togglePick(views[current]); }
    }
  });
  $$('.ds-backdrop').forEach(function (bd) {
    bd.addEventListener('click', function (e) { if (e.target === bd) closeTop(); });
  });
  $$('[data-close]').forEach(function (b) { b.addEventListener('click', closeTop); });

  // ---- toasts: next to the control that was pressed, inside the open dialog when there is one ----
  function toastHost() {
    if (layerOpen(lb)) return $('#lb .overlay-host');
    if (layerOpen($('#cmp'))) return $('#cmp .overlay-host');
    return $('#toasts');
  }
  function toast(o) {
    var h = toastHost();
    var el = document.createElement('div');
    el.className = 'ds-toast' + (o.code ? ' is-rich' : '');
    el.setAttribute('role', 'status');
    el.innerHTML = '<div class="toast-body"><p class="ds-toast-text">' + (o.html || esc(o.msg)) + '</p>' +
      (o.code ? '<code class="toast-code">' + esc(o.code) + '</code>' : '') + '</div>' +
      (o.actions || []).map(function (a, i) {
        return '<button type="button" class="ds-toast-action" data-i="' + i + '">' + esc(a.label) + '</button>';
      }).join('') +
      '<button type="button" class="ds-icon-btn" data-dismiss aria-label="Dismiss">' + ico('x') + '</button>';
    var timer;
    function kill() { clearTimeout(timer); if (el.parentNode) el.parentNode.removeChild(el); }
    el.addEventListener('click', function (e) {
      var b = e.target.closest('button'); if (!b) return;
      if (b.hasAttribute('data-dismiss')) { kill(); return; }
      var a = (o.actions || [])[+b.getAttribute('data-i')];
      if (a) { a.run(); if (!a.keep) kill(); }
    });
    h.appendChild(el);
    while (h.children.length > 2) h.removeChild(h.firstChild);
    timer = setTimeout(kill, o.ms || 6000);
    return el;
  }

  // ---- the clipboard: a toast when it works, a dialog with the text when the browser refuses ----
  function openCopyDialog(text, why) {
    var d = $('#dlgCopy');
    $('#pickText').value = text;
    $('#dcWhy').textContent = why || 'The browser blocked the clipboard. Select the text, copy it, then paste it into your Claude chat.';
    d.hidden = false;
    if (layerOpen(d)) return;
    openLayer(d, function () { d.hidden = true; }, $('#pickText'));
    $('#pickText').select();
  }
  function copy(text) {
    if (navigator.clipboard && navigator.clipboard.writeText) {
      return navigator.clipboard.writeText(text).then(function () { return true; }, function () { openCopyDialog(text); return false; });
    }
    openCopyDialog(text);
    return Promise.resolve(false);
  }
  $('#selectCopy').addEventListener('click', function () {
    var ta = $('#pickText'); ta.focus(); ta.select();
    try { document.execCommand('copy'); } catch (e) {}
  });

  // ---- picks: kept in this browser per page, sent to the local server on request ----
  var PAGE = decodeURIComponent(location.pathname.split('/').pop() || '');
  var KEY = 'picks:' + PAGE, picked = {}, sentKey = null, picksOnly = false;
  var send = $('#sendPicks'), clear = $('#clearPicks');
  try { JSON.parse(localStorage.getItem(KEY) || '[]').forEach(function (l) { picked[l] = true; }); } catch (e) {}
  function savePicks() { try { localStorage.setItem(KEY, JSON.stringify(Object.keys(picked))); } catch (e) {} }
  // the same rule the server applies: only an Envato item link can be picked and sent
  var ITEM_LINK = /^https:\/\/elements\.envato\.com\/[A-Za-z0-9._~%\/-]+(\?[A-Za-z0-9._~%&=-]*)?$/;
  function pickFace(b, on, title) {
    b.innerHTML = (on ? ico('check') + '<span>Picked</span>' : ico('plus') + '<span>Pick</span>') + '<span class="vh">: ' + esc(title) + '</span>';
  }
  function pickButton(it, i, holder, cls) {
    if (!ITEM_LINK.test(it.link)) return;
    var b = document.createElement('button'); b.type = 'button'; b.className = cls;
    b.setAttribute('data-pick', i); b.setAttribute('aria-pressed', 'false');
    pickFace(b, false, it.title);
    b.addEventListener('click', function () { togglePick(i); });
    holder.appendChild(b);
  }
  function togglePick(i) {
    var it = items[i]; if (!it || !ITEM_LINK.test(it.link)) return;
    if (picked[it.link]) delete picked[it.link]; else picked[it.link] = true;
    savePicks(); refreshPicks();
  }
  function chosen() { return items.filter(function (it) { return ITEM_LINK.test(it.link) && picked[it.link]; }); }
  function pickKey(list) { return list.map(function (p) { return p.link; }).sort().join('|'); }
  function secLabel(s) { var sec = sections[s]; return sec.heading || sec.query || sec.type_name; }

  function refreshPicks() {
    $$('[data-pick]').forEach(function (b) {
      var it = items[+b.getAttribute('data-pick')], on = !!picked[it.link];
      if (b.getAttribute('aria-pressed') !== String(on)) { b.setAttribute('aria-pressed', String(on)); pickFace(b, on, it.title); }
      b.classList.toggle('is-selected', on && b.classList.contains('pick-chip'));
    });
    $$('[data-item]').forEach(function (el) {
      var it = items[+el.getAttribute('data-item')], on = !!picked[it.link] && ITEM_LINK.test(it.link);
      el.classList.toggle('is-picked', on);
      el.hidden = picksOnly && !on;
    });
    var list = chosen();
    sections.forEach(function (sec, s) {
      var k = list.filter(function (it) { return it.s === s; }).length;
      $$('[data-nav="sec-' + s + '"]').forEach(function (a) {
        var p = a.querySelector('.rail-picks, .chip-picks');
        if (p) { p.hidden = !k; p.querySelector('.n').textContent = k; }
        a.hidden = picksOnly && !k;
      });
      var secEl = $('#sec-' + s); if (secEl) secEl.hidden = picksOnly && !k;
    });
    $('#emptyPicks').hidden = !(picksOnly && !list.length);
    $('#picksOnly').setAttribute('aria-checked', String(picksOnly));
    var chip = $('#poChip'); if (chip) { chip.setAttribute('aria-pressed', String(picksOnly)); chip.classList.toggle('is-selected', picksOnly); }
    renderDock(list);
    if (layerOpen(lb) && current >= 0) renderLbPick();
    syncInert();
  }

  // ---- the dock: thumbnails of the picks, grouped by section, each removable ----
  function renderDock(list) {
    var dock = $('#dock'), n = list.length;
    dock.classList.toggle('is-hidden', !n);
    document.body.classList.toggle('has-dock', !!n);
    $('#pickCount').textContent = n;
    var html = '';
    sections.forEach(function (sec, s) {
      var its = list.filter(function (it) { return it.s === s; });
      if (!its.length) return;
      html += '<div class="dock-group" role="group" aria-label="' + esc(secLabel(s)) + '"><span class="t-eyebrow dock-group-label" title="' + esc(secLabel(s)) + '">' + esc(secLabel(s)) + '</span>' +
        its.map(function (it) {
          var row = it.kind !== 'card' || failed[it.i];
          var face = row ? ico(it.type === 'music' ? 'music' : 'wave') : '<img src="' + esc(it.src) + '" alt="" referrerpolicy="no-referrer">';
          return '<div class="dock-thumb" role="listitem"><button type="button" data-dock="' + (row ? 'goto' : 'open') + '" data-id="' + it.i + '" title="' + esc(it.title) + '" aria-label="' + (row ? 'Show ' : 'Enlarge ') + esc(it.title) + '">' + face + '</button>' +
            '<button type="button" class="dock-x" data-dock="remove" data-id="' + it.i + '" aria-label="Remove ' + esc(it.title) + ' from picks">' + ico('x') + '</button></div>';
        }).join('') + '</div>';
    });
    $('#dockStrip').innerHTML = html;
    var imgN = comparable().length;
    $$('[data-action="compare"]').forEach(function (b) {
      b.disabled = imgN < 2;
      b.title = imgN < 2 ? 'Pick at least 2 images to compare' : 'Compare ' + Math.min(imgN, 4) + ' image picks';
    });
    $('#sheetCompare').innerHTML = ico('cols') + '<span>Compare ' + (imgN < 2 ? '(pick 2 images)' : Math.min(imgN, 4) + ' images') + '</span>';
    var key = pickKey(list), st = $('#sendStatus'), label = 'Send picks';
    if (sentKey === null || !n) { st.hidden = true; }
    else if (sentKey === key) { st.hidden = false; st.className = 'ds-status is-positive desk-only'; st.textContent = 'Sent'; }
    else { st.hidden = false; st.className = 'ds-status is-caution desk-only'; st.textContent = 'Picks changed since sending'; label = 'Send again'; }
    $('#sendLabel').textContent = label === 'Send again' ? label : (matchMedia('(max-width: 809px)').matches ? 'Send ' + n : label);
    $('#sheetMoreStatus').textContent = plural(n, 'pick') + (sentKey === null ? ', not sent yet.' : sentKey === key ? ', sent.' : '. Picks changed since sending. Send again.');
    copyBtn.disabled = csvBtn.disabled = clear.disabled = !n;
    if (!sending) send.disabled = !n;
  }
  $('#dockStrip').addEventListener('click', function (e) {
    var b = e.target.closest('[data-dock]'); if (!b) return;
    var id = +b.getAttribute('data-id'), what = b.getAttribute('data-dock');
    if (what === 'remove') removeWithUndo(id);
    else if (what === 'open') openAt(views.indexOf(id), b);
    else {
      var row = $('[data-item="' + id + '"]');
      if (row) { row.scrollIntoView({block: 'center'}); var pb = row.querySelector('[data-pick]'); if (pb) pb.focus({preventScroll: true}); }
    }
  });
  matchMedia('(max-width: 809px)').addEventListener('change', function () { refreshPicks(); });

  // ---- clear and remove both offer Undo ----
  function removeWithUndo(i) {
    var it = items[i]; if (!picked[it.link]) return;
    delete picked[it.link]; savePicks(); refreshPicks();
    if (layerOpen($('#cmp'))) renderCompare();
    toast({msg: 'Removed ' + it.title + '.', ms: 8000, actions: [{label: 'Undo', run: function () {
      picked[it.link] = true; savePicks(); refreshPicks(); if (layerOpen($('#cmp'))) renderCompare();
    }}]});
  }
  function clearAll() {
    var saved = picked, n = chosen().length; if (!n) return;
    picked = {}; savePicks(); refreshPicks();
    toast({msg: 'Cleared ' + plural(n, 'pick') + '.', ms: 8000, actions: [{label: 'Undo', run: function () {
      picked = saved; savePicks(); refreshPicks();
    }}]});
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
  // the copy box, as a dialog: only when Send cannot reach the local server
  function sendFallback(list, reason) {
    var md = pickMarkdown(list);
    if (navigator.clipboard && navigator.clipboard.writeText) navigator.clipboard.writeText(md).then(null, function () {});
    openCopyDialog(md, (reason ? reason + ' ' : '') + 'Copy your picks from the box and paste them into your Claude chat.');
  }
  var sending = false;
  function sendPicks() {
    var list = pickList();
    if (!list.length) return;
    if (location.protocol !== 'http:') { sendFallback(list, 'This page is not on the local server.'); return; }
    sending = true; send.disabled = true;
    fetch('/api/picks', {method: 'POST', headers: {'Content-Type': 'application/json'},
                         body: JSON.stringify({page: PAGE, picks: list})})
      .then(function (r) { return r.json().then(function (j) { return {ok: r.ok, body: j}; }); })
      .then(function (res) {
        if (res.ok) {
          sentKey = pickKey(list);
          toast({html: 'Sent ' + esc(plural(list.length, 'pick')) + '. Now type <code class="inline">done</code> in the Claude chat.', ms: 10000});
        } else {
          sendFallback(list, 'The local server refused the picks (' + (res.body.error || 'error') + ').');
        }
      }, function () { sendFallback(list, 'The local server is not running.'); })
      .then(function () { sending = false; refreshPicks(); });
  }
  function copyLinks() {
    var list = pickList(); if (!list.length) return;
    copy(pickMarkdown(list)).then(function (ok) { if (ok) toast({msg: 'Copied ' + plural(list.length, 'link') + ', grouped by section. Links only, no previews.'}); });
  }
  function csvCell(v) {
    v = String(v == null ? '' : v);
    if (/^[=+\-@\t\r]/.test(v)) v = "'" + v;  // a spreadsheet must not read a cell as a formula
    return '"' + v.replace(/"/g, '""') + '"';
  }
  function downloadCsv() {
    var list = pickList();
    if (!list.length) return;
    var lines = [['section', 'title', 'author', 'link', 'type'].join(',')];
    list.forEach(function (p) { lines.push([p.section, p.title, p.author, p.link, p.type].map(csvCell).join(',')); });
    var blob = new Blob([lines.join('\r\n') + '\r\n'], {type: 'text/csv'});
    var a = document.createElement('a'); a.href = URL.createObjectURL(blob);
    a.download = (PAGE.replace(/\.html$/, '') || 'picks') + '-picks.csv';
    document.body.appendChild(a); a.click(); a.remove();
    setTimeout(function () { URL.revokeObjectURL(a.href); }, 1000);
    toast({msg: 'Downloaded ' + plural(list.length, 'pick') + ' as CSV: links only, no previews.'});
  }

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
    $$('.ds-media-thumb img, .frame-host img').forEach(frameFits);
    $$('.crop-seg [data-frame]').forEach(function (b) { b.setAttribute('aria-pressed', String(b.getAttribute('data-frame') === frame)); });
    var lbl = $('#cropChip .lbl'); if (lbl) lbl.textContent = 'Crop: ' + (frame ? frame.replace(/ /g, '') : 'off');
    var chip = $('#cropChip'); if (chip) chip.classList.toggle('is-selected', !!frame);
  }
  $$('.crop-seg [data-frame]').forEach(function (b) {
    b.addEventListener('click', function () { frame = b.getAttribute('data-frame'); applyFrame(); });
  });
  document.addEventListener('load', function (e) {
    if (frame && e.target.tagName === 'IMG' && e.target.parentNode.matches('.ds-media-thumb, .frame-host')) frameFits(e.target);
  }, true);

  // ---- compare: picked images side by side, with Unpick; audio is left out and says so ----
  var cmp = $('#cmp'), cmpGrid = $('#cmpGrid');
  var copyBtn = $('#copyLinks'), csvBtn = $('#downloadCsv');
  function comparable() { return chosen().filter(function (it) { return it.kind === 'card' && !failed[it.i]; }); }
  function renderCompare() {
    var imgs = comparable(), shown = imgs.slice(0, 4), audioN = chosen().length - imgs.length;
    $('#cmpTitle').textContent = shown.length ? 'Compare ' + plural(shown.length, 'pick') : 'Nothing to compare';
    var notes = [];
    if (audioN) notes.push('Music and sound effects can’t be compared (no preview). ' + plural(audioN, 'audio pick') + (audioN === 1 ? ' is' : ' are') + ' still in your picks.');
    if (imgs.length > 4) notes.push('Showing 4 of ' + imgs.length + ' image picks. Unpick one to see the next.');
    if (shown.length < 2) notes.push('Pick at least 2 images to compare side by side.');
    var note = $('#cmpNote'); note.hidden = !notes.length; note.textContent = notes.join(' ');
    cmpGrid.style.setProperty('--n', Math.max(shown.length, 1));
    cmpGrid.textContent = '';
    shown.forEach(function (it, i) {
      var fig = document.createElement('figure'); fig.className = 'cmp-col';
      fig.setAttribute('role', 'group'); fig.setAttribute('aria-label', (i + 1) + ' of ' + shown.length + ': ' + it.title);
      var holder = document.createElement('div'); holder.className = 'cmp-thumb frame-host';
      var img = document.createElement('img'); img.src = it.src; img.alt = it.title; img.referrerPolicy = 'no-referrer';
      holder.appendChild(img);
      var sec = document.createElement('p'); sec.className = 't-eyebrow ds-muted'; sec.textContent = secLabel(it.s);
      var t = document.createElement('p'); t.className = 'ds-media-title'; t.textContent = it.title;
      var by = document.createElement('p'); by.className = 'ds-media-meta'; by.textContent = it.author ? 'By ' + it.author : '';
      var row = document.createElement('div'); row.className = 'ds-row';
      var un = document.createElement('button'); un.type = 'button'; un.className = 'ds-btn-ghost';
      un.innerHTML = ico('x') + '<span>Unpick</span><span class="vh">: ' + esc(it.title) + '</span>';
      un.addEventListener('click', function () { removeWithUndo(it.i); });
      var view = viewLink(it, 'ds-btn-ghost', ''); view.innerHTML = ico('ext') + '<span>View on Envato</span><span class="vh">: ' + esc(it.title) + '</span>';
      row.append(un, view);
      fig.append(holder, sec, t, by, row); cmpGrid.appendChild(fig);
    });
    $('#cmpDots').innerHTML = shown.length > 1 ? shown.map(function (it, i) {
      return '<button type="button" data-dot="' + i + '" aria-label="Show ' + (i + 1) + ' of ' + shown.length + '"' + (i === 0 ? ' aria-current="true"' : '') + '></button>';
    }).join('') : '';
    cmpGrid.scrollLeft = 0;
    applyFrame();
  }
  cmpGrid.addEventListener('scroll', function () {
    if (!cmpGrid.clientWidth) return;
    var i = Math.round(cmpGrid.scrollLeft / cmpGrid.clientWidth);
    $$('#cmpDots button').forEach(function (b, k) { if (k === i) b.setAttribute('aria-current', 'true'); else b.removeAttribute('aria-current'); });
  }, {passive: true});
  $('#cmpDots').addEventListener('click', function (e) {
    var b = e.target.closest('[data-dot]'); if (!b) return;
    cmpGrid.scrollTo({left: +b.getAttribute('data-dot') * cmpGrid.clientWidth, behavior: matchMedia('(prefers-reduced-motion: reduce)').matches ? 'auto' : 'smooth'});
  });
  function closeSheets() { while (layers.length && layers[layers.length - 1].el.classList.contains('sheet-bd')) closeTop(); }
  function openCompare() {
    if (comparable().length < 2) return;
    closeSheets();
    renderCompare();
    cmp.classList.add('is-open');
    openLayer(cmp, function () { cmp.classList.remove('is-open'); cmpGrid.textContent = ''; $('#cmp .overlay-host').textContent = ''; }, $('#cmpClose'));
  }
  $('#cmpClose').addEventListener('click', closeTop);
  cmp.addEventListener('click', function (e) { if (e.target === cmp) closeTop(); });

  // ---- refine: the page never searches; it copies a ready request for the agent ----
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
  function ask(text, purpose) {
    var full = 'Using the stock-asset-gallery skill: ' + text + ' Keep within the 60-result limit.';
    copy(full).then(function (ok) {
      if (!ok) return;
      toast({msg: 'Request copied. Paste it into your Claude chat ' + purpose + '.', code: full, ms: 12000,
             actions: [{label: 'Copy again', keep: true, run: function () { copy(full); }}]});
    });
  }
  sections.forEach(function (sec, i) {
    var holder = $('[data-refine="' + i + '"]');
    if (!holder || !sec.query) return;
    var next = document.createElement('button'); next.type = 'button'; next.className = 'ds-btn-ghost next-btn';
    next.title = 'Copies a request to paste into your Claude chat';
    next.innerHTML = ico('clip') + '<span>Next page</span>';
    next.setAttribute('aria-label', 'Copy a request for the next page of ' + (sec.heading || sec.query));
    next.addEventListener('click', function () {
      ask('add page ' + (sec.page + 1) + ' of the ' + describe(sec) + ', to ' + where(sec) + ', and rebuild the page.',
          'to get the next page of ' + (sec.heading || sec.query));
    });
    holder.appendChild(next);
  });
  document.getElementById('lbMore').addEventListener('click', function () {
    if (current < 0) return;
    var it = items[views[current]], sec = sections[it.s];
    if (!ITEM_LINK.test(it.link)) return;
    ask('search ' + clean(sec.type_name, 30) + ' for more like the item ' + it.link + ' (take the search words from its ' +
        'title in the page input), and add them to ' + where(sec) + ', then rebuild the page.', 'to get more like this');
  });
  $$('[data-filter-name]').forEach(function (chip) {
    chip.addEventListener('click', function () {
      var sec = sections[0];
      ask('run the ' + describe(sec) + ', again with the filter ' + clean(chip.getAttribute('data-filter-name'), 40) + ' = ' +
          clean(chip.getAttribute('data-filter-value'), 40) + ', and rebuild ' + PAGE_LABEL + '.',
          'to apply “' + clean(chip.textContent, 60) + '”');
    });
  });

  items.forEach(function (it, i) { if (it.kind === 'card') card(it, i); else listRow(it, i); });

  // ---- buttons of the dock, the rail, the chip bar and the sheets ----
  document.addEventListener('click', function (e) {
    var t = e.target.closest('[data-action]'); if (!t) return;
    switch (t.getAttribute('data-action')) {
      case 'compare': openCompare(); break;
      case 'copy-links': closeSheets(); copyLinks(); break;
      case 'csv': closeSheets(); downloadCsv(); break;
      case 'clear': closeSheets(); clearAll(); break;
      case 'send': sendPicks(); break;
      case 'more': openSheetEl($('#sheetMore')); break;
      case 'sheet': openSheetEl(document.getElementById(t.getAttribute('data-sheet'))); break;
      case 'picks-only': picksOnly = !picksOnly; refreshPicks(); break;
    }
  });
  function openSheetEl(s) { s.hidden = false; openLayer(s, function () { s.hidden = true; }); }
  $('#picksOnly').addEventListener('click', function () { picksOnly = !picksOnly; refreshPicks(); });
  $('#showAll').addEventListener('click', function () { picksOnly = false; refreshPicks(); });
  applyFrame();
  refreshPicks();

  // ---- the enlarged view: Pick, previous and next, swipe, and the crop guide ----
  function step(from, dir) {
    for (var n = 0; n < views.length; n++) {
      from = (from + dir + views.length) % views.length;
      if (!failed[views[from]]) return from;
    }
    return -1;
  }
  function renderLbPick() {
    var it = items[views[current]], on = !!picked[it.link], pb = $('#lbPick');
    pb.hidden = !ITEM_LINK.test(it.link);
    pb.setAttribute('aria-pressed', String(on));
    pb.innerHTML = on ? ico('check') + '<span>Picked</span>' : ico('plus') + '<span>Pick</span>';
  }
  function show(pos) {
    if (pos < 0 || failed[views[pos]]) pos = step(pos < 0 ? 0 : pos, 1);
    if (pos < 0) { closeTop(); return; }
    current = pos;
    var it = items[views[current]];
    lbImg.src = it.src; lbImg.alt = it.title;
    $('#lbPos').textContent = secLabel(it.s) + ' · ' + (current + 1) + ' of ' + views.length;
    $('#lbTitle').textContent = it.title;
    var author = $('#lbAuthor');
    author.textContent = it.author ? 'By ' + it.author : '';
    author.hidden = !it.author;
    $('#lbLink').href = it.link;
    $('#lbPrev').disabled = $('#lbNext').disabled = views.length < 2;
    renderLbPick();
    if (frame) frameFits(lbImg);
  }
  function openAt(pos, from) {
    if (pos < 0) return;
    show(pos);
    lb.classList.add('is-open');
    openLayer(lb, function () { lb.classList.remove('is-open'); $('#lb .overlay-host').textContent = ''; }, $('#lbClose'));
  }
  lbImg.addEventListener('error', function () {
    if (!layerOpen(lb) || current < 0) return;
    failed[views[current]] = true;
    show(step(current, 1));
  });
  $('#lbClose').addEventListener('click', closeTop);
  $('#lbPrev').addEventListener('click', function () { show(step(current, -1)); });
  $('#lbNext').addEventListener('click', function () { show(step(current, 1)); });
  $('#lbPick').addEventListener('click', function () { if (current >= 0) togglePick(views[current]); });
  lb.addEventListener('click', function (e) { if (e.target === lb) closeTop(); });
  (function swipe() {
    var st = $('#lbStage'), x0 = null, y0 = 0;
    st.addEventListener('touchstart', function (e) { x0 = e.touches[0].clientX; y0 = e.touches[0].clientY; }, {passive: true});
    st.addEventListener('touchend', function (e) {
      if (x0 === null) return;
      var dx = e.changedTouches[0].clientX - x0, dy = e.changedTouches[0].clientY - y0;
      if (Math.abs(dx) > 50 && Math.abs(dx) > Math.abs(dy)) show(step(current, dx < 0 ? 1 : -1));
      x0 = null;
    }, {passive: true});
  })();

  // ---- the section that is in view lights up in the rail and the chip bar ----
  var inBand = {};
  function setCurrent(id) {
    $$('[data-nav]').forEach(function (a) {
      var on = a.getAttribute('data-nav') === id;
      a.classList.toggle(a.classList.contains('rail-link') ? 'is-current' : 'is-selected', on);
      if (on) a.setAttribute('aria-current', 'true'); else a.removeAttribute('aria-current');
    });
    var chip = $('.chipbar [data-nav="' + id + '"]'), bar = $('.chipbar-in');
    if (window.scrollY < 40) { bar.scrollLeft = 0; }
    else if (chip && bar.offsetParent !== null) {
      var l = chip.offsetLeft, r = l + chip.offsetWidth;
      if (l < bar.scrollLeft || r > bar.scrollLeft + bar.clientWidth) bar.scrollLeft = l - 48;
    }
  }
  function pickCurrent() {
    var vis = sections.map(function (s, k) { return 'sec-' + k; }).filter(function (id) { return !$('#' + id).hidden; });
    if (!vis.length) return;
    if (window.innerHeight + window.scrollY >= document.documentElement.scrollHeight - 4) { setCurrent(vis[vis.length - 1]); return; }
    for (var i = 0; i < vis.length; i++) { if (inBand[vis[i]]) { setCurrent(vis[i]); return; } }
  }
  if ($('[data-nav]') && window.IntersectionObserver) {
    var io = new IntersectionObserver(function (es) {
      es.forEach(function (e) { inBand[e.target.id] = e.isIntersecting; });
      pickCurrent();
    }, {rootMargin: '-12% 0px -55% 0px'});
    sections.forEach(function (s, k) { io.observe($('#sec-' + k)); });
    var ticking = false;
    window.addEventListener('scroll', function () {
      if (ticking) return; ticking = true;
      requestAnimationFrame(function () { ticking = false; pickCurrent(); });
    }, {passive: true});
    setCurrent('sec-0');
  }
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
    return NAMES.get(asset_type, asset_type)


def filters_text(applied):
    return ("filters: " + ", ".join(f"{k} = {v}" for k, v in applied.items())) if applied else "no filters applied"


def section_html(index, sec, board):
    """One section: its heading row (with Next page at the right), then a grid for cards and a list for rows."""
    n = sec["cards"] + sec["rows"]
    if board:
        meta = [html.escape(type_name(sec["asset_type"]))]
        if sec["query"]:
            meta.append(f"&ldquo;{html.escape(sec['query'])}&rdquo;")
        meta.append(f"sorted by {html.escape(sec['sort'])}")
        meta.append(html.escape(filters_text(sec["filters"])))
        title = html.escape(section_label(sec))
        line = " &middot; ".join(meta)
        note = f'<p>{html.escape(sec["note"])}</p>' if sec["note"] else ""
    else:
        title, line, note = "Results", html.escape(type_name(sec["asset_type"])), ""
    parts = [
        '<div class="sec-head"><div class="ds-stack is-tight"><h2 class="t-h3" id="h-{i}">{t}</h2>'
        '<p class="t-caption ds-muted">{l}</p>{n}</div><div class="ds-row" data-refine="{i}"></div></div>'.format(
            i=index, t=title, l=line, n=note)
    ]
    if sec["cards"]:
        parts.append(f'<div class="ds-media-grid" data-grid="{index}"></div>')
    if sec["rows"]:
        parts.append(f'<ul class="audio-list" data-rows="{index}"></ul>')
    if not n:
        parts.append('<p class="ds-help">No results to show for this search.</p>')
    return (f'<section class="board-sec" id="sec-{index}" data-section="{index}" aria-labelledby="h-{index}">'
            f'{"".join(parts)}</section>')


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
        brief = f'<p class="t-body ds-muted brief-line">{html.escape(spec["brief"])}</p>' if spec.get("brief") else ""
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
        "BRAND": brand_html,
        "CROPS": CROPS,
        "RAIL_SECTIONS": rail_sections(sections) if board else "",
        "RAIL_FILTERS": rail_filters(sections[0]["asset_type"], filters),
        "SHEET_FILTERS": sheet_filters(sections[0]["asset_type"], filters),
        "CHIPS": chip_bar(sections, board, bool(filters)),
        "EYEBROW": eyebrow,
        "HEADING": heading,
        "BRIEF": brief,
        # a middle dot between statements, so on a wide screen "sorted by popular" and "filters: ..."
        # do not read as one phrase; the dot is hidden from screen readers, which pause at each span
        "META": '\n        <span aria-hidden="true">&middot;</span>\n        '.join(meta),
        "SECTIONS": "\n      ".join(section_html(i, sec, board) for i, sec in enumerate(sections)),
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
