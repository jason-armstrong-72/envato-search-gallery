#!/usr/bin/env python3
"""Asset slots: try Envato stock previews in place on a page under construction, then swap in the
licensed files. Standard library only (Python 3.8+).

    slots.py init                                   create an empty envato-slots.json
    slots.py add SLOT --where TEXT --query TEXT     declare a slot
    slots.py fill SLOT FILE|- [--append]            candidates from raw MCP search output or a JSON list
    slots.py style [--aim T] [--avoid a,b] [--clear]  set or show the site's style note
    slots.py style --look photo|illustration [--medium T] [--words a,b] [--filter K=V] [--unfilter K]  | --clear-look TYPE
                                                    the look per image type (medium, words, search filters)
    slots.py query "SCENE" --type illustration      2 or 3 wordings within 60 characters, with the look and filters
    slots.py context SLOT | --page P --selector S   search context for Claude: style, colours, tool, neighbours, words
    slots.py keep|unkeep|remove SLOT ID...          mark kept, or take out of the slot (restore SLOT ID... | --all brings back)
    slots.py list                                   every slot, its state, chosen candidate and crop
    slots.py accept SLOT                            mark accepted and print the Envato link
    slots.py serve [--port N] [--origin URL]        local helper the dev overlay talks to (--watch: swap in downloads while
                                                    the License tab is open)
    slots.py wait [--timeout S]                     block until the page sends a request, print it as one JSON line
    slots.py done ID --slot S --added N --query Q   report a finished request back to the page
    slots.py fail ID --message TEXT                 report a request that could not be done
    slots.py requests                               the request queue (.envato-slots/requests.json)
    slots.py swap [--from DIR] [--to DIR]           copy the licensed downloads in, mark slots licensed
    slots.py swap --watch                           keep watching the downloads folder and swap each file in as it lands
    slots.py project [NAME] [--clear]               show or set the license project name Envato asks for
    slots.py check [--scan DIR ...]                 exit 1 while any slot is not licensed

Envato's terms shape this tool. Previews are watermarked and for choosing only: they are hotlinked
from envatousercontent.com by the overlay and never downloaded, copied, cached or re-hosted here.
Nothing here downloads or licenses anything: `accept` only prints the item link, and the person
licenses and downloads in their own browser. `check` fails a build while a slot is unlicensed, and
with --scan while a built file still mentions an Envato preview host.

Exit codes: 0 fine, 1 a check failed or a swap left slots unresolved, 2 bad input or usage.
"""
import argparse
import contextlib
import datetime
import functools
import hmac
import json
import os
import re
import secrets
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import zipfile
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

try:
    import fcntl
except ImportError:  # not on Windows: the in-process lock still holds
    fcntl = None

HERE = Path(__file__).resolve().parent
GALLERY_SCRIPTS = HERE.parent.parent / "stock-asset-gallery" / "scripts"
sys.path.insert(0, str(GALLERY_SCRIPTS))
import build_gallery  # noqa: E402  (extract_mcp, PREVIEW_HOST)
import gallery_server  # noqa: E402  (ITEM_LINK, private_dir, write_private, same_server)

VERSION = 1
DEFAULT_FILE = "envato-slots.json"
DEFAULT_PORT = 47616
DEFAULT_ORIGIN = "http://localhost:3000"
DEFAULT_IDLE = 4 * 3600
MAX_BODY = 8192
SLOT_LOCK = ".slots.lock"
REQ_DIR = ".envato-slots"
REQ_STATES = ("pending", "claimed", "done", "cancelled", "failed")
REQ_TYPES = ("photo", "illustration", "infographic")   # video slots and old queue entries still load; new requests are not video
REQ_ACTIONS = ("find", "more", "like")
MAX_BRIEF = 600          # three or four spoken sentences
MAX_SEARCHES = 20        # per slot, newest first
SORT_LABELS = {"relevance": "Best match", "popular": "Popular", "latest": "Newest"}
MAX_REQUESTS = 200       # kept in the queue file
MAX_OPEN = 20            # pending or claimed at once
LISTEN_WINDOW = 75       # seconds a listener counts as listening after its last poll
MAX_WAIT = 50            # longest single long-poll
MAX_CANDIDATES = 60
WHY = ("author", "series", "terms")   # why a candidate ranked first: a locked author, a locked series, a locked style term
MAX_REMOVED = 300        # item codes a slot remembers as taken out
REMOVED_FILE = "removed.json"   # in .envato-slots/: the full record of each removed candidate, by slot, so Undo works across reloads
CURATE_OPS = ("keep", "unkeep", "remove", "restore")
BODY_OPS = CURATE_OPS + ("restore_last",)   # restore_last: the whole most recent removal, from the private record
ITEM_CODE = re.compile(r"[A-Z0-9]{6,8}")
STATES = ("draft", "locked", "accepted", "licensed")
SETTABLE = ("draft", "locked", "accepted")
SLOT_ID = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*")
ITEM_ID = re.compile(r"-([A-Z0-9]{6,8})$")
IMAGE_EXT = (".jpg", ".jpeg", ".png", ".webp", ".tif", ".tiff")
MAX_EXTRACT = 300 * 1024 * 1024
MAX_ZIP_ENTRIES = 2000
PREVIEW_MARK = b"envatousercontent.com"
MAX_PROJECT = 80          # the license project name
MAX_UPLOAD = 100 * 1024 * 1024   # a file picked in the page (Choose file)
LICENSE_STATE = "license.json"   # in .envato-slots/: which rows were opened on Envato
LOOK_WINDOW = 10          # seconds after the page last asked for the license status that the watcher keeps working
WATCH_POLL = 1.0          # seconds between looks at the downloads folder
SETTLE = 2.0              # seconds a file must stay unchanged (same size and time) before it is swapped in
TEMP_EXT = (".crdownload", ".part", ".download", ".partial", ".tmp", ".opdownload")   # a browser's unfinished download
MAX_OPEN_AT_ONCE = 60
SECURITY_HEADERS = (
    ("Content-Security-Policy", "default-src 'none'; frame-ancestors 'none'"),
    ("X-Content-Type-Options", "nosniff"),
    ("Referrer-Policy", "no-referrer"),
    ("Cross-Origin-Resource-Policy", "cross-origin"),  # the overlay is a script on another local origin
    ("Cache-Control", "no-store"),
)


class SlotError(ValueError):
    pass


class SlotLocked(SlotError):
    """A change to a locked or accepted slot: answered 409."""


# ---- ids, links, validation ------------------------------------------------------------------

def item_id(link):
    """The Envato item code at the end of the link's last path segment, or None."""
    last = urllib.parse.urlparse(link).path.rstrip("/").rsplit("/", 1)[-1]
    m = ITEM_ID.search(last)
    return m.group(1) if m else None


def link_slug(link):
    last = urllib.parse.urlparse(link).path.rstrip("/").rsplit("/", 1)[-1]
    return ITEM_ID.sub("", last).lower()


def preview_ok(url):
    if not isinstance(url, str) or re.search(r"[\s\"'<>\\]", url):
        return False
    p = urllib.parse.urlparse(url)
    host = p.hostname or ""
    return (p.scheme == "https" and p.port in (None, 443) and not p.username
            and (host == build_gallery.PREVIEW_HOST or host.endswith("." + build_gallery.PREVIEW_HOST)))


def check_candidate(c):
    if not isinstance(c, dict):
        raise SlotError("a candidate must be an object")
    link, img = c.get("link"), c.get("img")
    if not isinstance(link, str) or not gallery_server.ITEM_LINK.fullmatch(link):
        raise SlotError(f"not an elements.envato.com item link: {link!r}")
    if not item_id(link):
        raise SlotError(f"no item code at the end of the link: {link}")
    if not preview_ok(img):
        raise SlotError(f"preview must be https on envatousercontent.com: {img!r}")
    if c.get("id") != item_id(link):
        raise SlotError(f"candidate id {c.get('id')!r} does not match its link")
    for k in ("title", "author"):
        if not isinstance(c.get(k, ""), str):
            raise SlotError(f"candidate {k} must be text")
    if "why" in c and c["why"] not in WHY:
        raise SlotError(f"candidate why must be one of {', '.join(WHY)}")
    if "kept" in c and c["kept"] is not True:
        raise SlotError("candidate kept must be true (leave it out for not kept)")


def check_crop(crop):
    if not isinstance(crop, dict) or set(crop) - {"x", "y", "zoom"}:
        raise SlotError("crop must be an object with x, y and zoom")
    for k, lo, hi in (("x", 0, 100), ("y", 0, 100), ("zoom", 1, 3)):
        v = crop.get(k)
        if isinstance(v, bool) or not isinstance(v, (int, float)) or not lo <= v <= hi:
            raise SlotError(f"crop {k} must be a number from {lo} to {hi}")


HEX = re.compile(r"#[0-9A-Fa-f]{6}")
MAX_PALETTE = 12


def _num(v, lo, hi, what):
    if isinstance(v, bool) or not isinstance(v, (int, float)) or not lo <= v <= hi:
        raise SlotError(f"{what} must be a number from {lo} to {hi}")


def _hex(v, what):
    if not isinstance(v, str) or not HEX.fullmatch(v):
        raise SlotError(f"{what} must be a colour like #C1B065")


def _bool(v, what):
    if not isinstance(v, bool):
        raise SlotError(f"{what} must be true or false")


# Every field a look may carry: name -> (checker, nested fields or None). A look is optional and may be
# partial; whatever is missing renders as its default.
LOOK_NUM = {"radius": (0, 48), "saturation": (0, 200), "brightness": (0, 200), "contrast": (0, 200), "warmth": (-100, 100)}
LOOK_GROUPS = {
    "tone": {"mode": ("one", ("none", "tint", "duotone")), "tint": ("hex",), "strength": ("num", 0, 100),
             "shadows": ("hex",), "highlights": ("hex",)},
    "scrim": {"on": ("bool",), "angle": ("num", 0, 359), "strength": ("num", 0, 100), "reach": ("num", 10, 100)},
    "effects": {"opacity": ("num", 0, 100), "blur": ("num", 0, 20), "vignette": ("num", 0, 100)},
}


def check_look(look):
    if not isinstance(look, dict):
        raise SlotError("look must be an object")
    allowed = {"fit", "flip", "bw", *LOOK_NUM, *LOOK_GROUPS}
    extra = set(look) - allowed
    if extra:
        raise SlotError(f"unknown look field: {', '.join(sorted(extra))}")
    for k, v in look.items():
        if k == "fit":
            if v not in ("fill", "fit"):
                raise SlotError("look fit must be fill or fit")
        elif k in ("flip", "bw"):
            _bool(v, f"look {k}")
        elif k in LOOK_NUM:
            _num(v, *LOOK_NUM[k], f"look {k}")
        else:
            if not isinstance(v, dict):
                raise SlotError(f"look {k} must be an object")
            spec = LOOK_GROUPS[k]
            extra = set(v) - set(spec)
            if extra:
                raise SlotError(f"unknown look {k} field: {', '.join(sorted(extra))}")
            for f, rule in spec.items():
                if f not in v:
                    continue
                what = f"look {k} {f}"
                if rule[0] == "hex":
                    _hex(v[f], what)
                elif rule[0] == "bool":
                    _bool(v[f], what)
                elif rule[0] == "num":
                    _num(v[f], rule[1], rule[2], what)
                elif v[f] not in rule[1]:
                    raise SlotError(f"{what} must be one of {', '.join(rule[1])}")


def merge_look(old, new):
    """The old look with the new one laid over it, group by group. Both are checked."""
    check_look(new)
    out = json.loads(json.dumps(old or {}))
    for k, v in new.items():
        if isinstance(v, dict):
            out[k] = {**out.get(k, {}), **v}
        else:
            out[k] = v
    check_look(out)
    return out


def check_palette(p):
    if not isinstance(p, list) or len(p) > MAX_PALETTE:
        raise SlotError(f"palette must be a list of at most {MAX_PALETTE} colours")
    for c in p:
        _hex(c, "a palette colour")


MAX_AIM = 120
MAX_AVOID = 30
MAX_AVOID_LEN = 40


LOOK_TYPES = ("photo", "illustration")
LOOK_FILTERS = {   # the filters each search tool takes (verified in live use); graphics has no colour filter
    "photo": ("orientation", "colors", "number_of_people"),
    "illustration": ("categories", "is_vector", "is_layered", "part_of_pack", "is_tileable", "is_animated",
                     "graphics_file_types", "graphics_applications_supported"),
}
MAX_MEDIUM = 40
MAX_LOOK_WORDS = 6
MAX_LOOK_WORD = 20
MAX_FILTER_VALUES = 10


def check_filter_value(key, v):
    if isinstance(v, list) and not 1 <= len(v) <= MAX_FILTER_VALUES:
        raise SlotError(f"filter {key}: a list needs 1 to {MAX_FILTER_VALUES} values")
    for x in (v if isinstance(v, list) else [v]):
        if isinstance(x, bool):
            continue
        if isinstance(x, int):
            if not 0 <= x <= 100:
                raise SlotError(f"filter {key}: a number must be 0 to 100")
        elif not isinstance(x, str) or not x.strip() or len(x) > 40 or CTRL.search(x):
            raise SlotError(f"filter {key}: values are true/false, a number, or text of 1 to 40 characters")


def check_style_look(kind, look):
    """One image type's look: {"medium": text, "words": [short words], "filters": {allowed search filters}}."""
    if not isinstance(look, dict) or not look or set(look) - {"medium", "words", "filters"}:
        raise SlotError(f"style.looks.{kind} must be an object with medium, words and/or filters")
    if "medium" in look:
        m = look["medium"]
        if not isinstance(m, str) or not m.strip() or len(m) > MAX_MEDIUM or CTRL.search(m):
            raise SlotError(f"style.looks.{kind}.medium must be text of 1 to {MAX_MEDIUM} characters")
    if "words" in look:
        w = look["words"]
        if not isinstance(w, list) or len(w) > MAX_LOOK_WORDS:
            raise SlotError(f"style.looks.{kind}.words must be a list of at most {MAX_LOOK_WORDS} words")
        for x in w:
            if not isinstance(x, str) or not x.strip() or len(x) > MAX_LOOK_WORD or CTRL.search(x):
                raise SlotError(f"each style.looks.{kind}.words entry must be text of 1 to {MAX_LOOK_WORD} characters")
    if "filters" in look:
        f = look["filters"]
        if not isinstance(f, dict):
            raise SlotError(f"style.looks.{kind}.filters must be an object")
        for k, v in f.items():
            if k not in LOOK_FILTERS[kind]:
                raise SlotError(f"style.looks.{kind}.filters: {k!r} is not a filter of the {kind} search "
                                f"(allowed: {', '.join(LOOK_FILTERS[kind])})")
            check_filter_value(k, v)


def check_style(st):
    """The site's style note: {"aim": text, "avoid": [words], "looks": {type: look}}. Nothing else is allowed."""
    if not isinstance(st, dict) or set(st) - {"aim", "avoid", "looks"}:
        raise SlotError("style must be an object with only aim, avoid and looks")
    if "aim" in st:
        a = st["aim"]
        if not isinstance(a, str) or not a.strip() or len(a) > MAX_AIM or CTRL.search(a):
            raise SlotError(f"style.aim must be text of 1 to {MAX_AIM} characters")
    if "avoid" in st:
        v = st["avoid"]
        if not isinstance(v, list) or len(v) > MAX_AVOID:
            raise SlotError(f"style.avoid must be a list of at most {MAX_AVOID} words")
        for w in v:
            if not isinstance(w, str) or not w.strip() or len(w) > MAX_AVOID_LEN or CTRL.search(w):
                raise SlotError(f"each style.avoid entry must be text of 1 to {MAX_AVOID_LEN} characters")
    if "looks" in st:
        lk = st["looks"]
        if not isinstance(lk, dict) or not lk or set(lk) - set(LOOK_TYPES):
            raise SlotError(f"style.looks must be an object keyed by {' and '.join(LOOK_TYPES)}")
        for kind, look in lk.items():
            check_style_look(kind, look)


# ---- named styles and the three image kinds ------------------------------------------------------
# A site holds any number of named styles under "styles". Each has a kind (photo, illustration or
# infographic, locked once made), a medium, words, words to avoid, search filters of its own kind, an
# optional sort and an optional reference (the person's own image; nothing here opens it: Claude reads it once
# for up to six style words, and `query` sends at most three of them).

KIND3 = ("photo", "illustration", "infographic")
PEOPLE = ("No people", "1 person", "2 people", "3+ people")
COLOURS = ("pink", "red", "orange", "yellow", "green", "teal", "blue", "purple", "brown", "black", "grey", "white")
# kind -> filter -> ("bool",) | ("one", values) | ("many", values): what each Envato search tool takes
FILTER_SPECS = {
    "photo": {"colors": ("many", COLOURS), "orientation": ("one", ("landscape", "portrait", "square")),
              "number_of_people": ("one", PEOPLE)},
    "illustration": {"categories": ("one", ("Backgrounds", "Textures", "Patterns", "Icons", "Objects", "Illustrations")),
                     "is_vector": ("bool",), "is_layered": ("bool",), "part_of_pack": ("bool",), "is_tileable": ("bool",),
                     "is_animated": ("bool",), "graphics_file_types": ("many", ("JPG", "PNG", "JSON")),
                     "graphics_applications_supported": ("many", ("Adobe Photoshop", "Adobe Illustrator", "Figma", "Sketch", "Affinity"))},
    "infographic": {"is_vector": ("bool",), "is_layered": ("bool",), "orientation": ("one", ("landscape", "portrait", "square")),
                    "color_space": ("one", ("RGB", "CMYK")),
                    "graphic_templates_applications_supported": ("many", ("Adobe Photoshop", "Adobe Illustrator", "Adobe InDesign",
                                                                          "Adobe XD", "Figma", "Sketch", "Canva", "Microsoft Word"))},
}
KIND_FILTERS = {k: tuple(v) for k, v in FILTER_SPECS.items()}
TOOLS = {"photo": "search_photos", "illustration": "search_graphics", "infographic": "search_graphic_templates",
         "video": "search_stock_video"}
SORTS = ("relevance", "popular", "latest")
MAX_STYLES = 40
MAX_NAME = 40
STYLE_KEYS = {"name", "kind", "medium", "words", "avoid", "filters", "sort", "reference"}
MAX_REF_FILE = 200
MAX_REF_TEXT = 200
REF_SOURCES = ("upload", "page")


def check_filter_spec(kind, key, v, where):
    spec = FILTER_SPECS[kind].get(key)
    if spec is None:
        others = [k for k in KIND3 if k != kind and key in FILTER_SPECS[k]]
        why = f" (it belongs to {' and '.join(others)} search)" if others else ""
        extra = "; infographics are always searched in the Infographics category" if kind == "infographic" and key == "categories" else ""
        raise SlotError(f"{where}: {key!r} is not a filter of the {kind} search{why}{extra} (allowed: {', '.join(KIND_FILTERS[kind])})")
    if spec[0] == "bool":
        if not isinstance(v, bool):
            raise SlotError(f"{where}: {key} is true or false")
        return
    vals = v if isinstance(v, list) else [v]
    if spec[0] == "one" and isinstance(v, list):
        raise SlotError(f"{where}: {key} takes one value ({', '.join(spec[1])})")
    if not vals or len(vals) > len(spec[1]) or len(set(map(str, vals))) != len(vals):
        raise SlotError(f"{where}: {key} needs 1 to {len(spec[1])} different values")
    for x in vals:
        if not isinstance(x, str) or x not in spec[1]:
            raise SlotError(f"{where}: {key} must be {'one of' if spec[0] == 'one' else 'any of'} {', '.join(spec[1])}")


def check_reference(ref, where):
    """A style's reference image, data only: {"file", "description", "words", "source"}. The file is the person's own
    image under .envato-slots/, never an Envato preview or licensed file. Nothing here opens it."""
    if not isinstance(ref, dict) or set(ref) - {"file", "description", "words", "source"} or "file" not in ref or "source" not in ref:
        raise SlotError(f"{where} must be an object with file and source, and optionally description and words")
    f = ref["file"]
    if not isinstance(f, str) or not f.strip() or len(f) > MAX_REF_FILE or CTRL.search(f) or "\\" in f or "://" in f \
            or "envatousercontent" in f.lower() or "envato" in "/".join(Path(f).parts[1:]).lower():
        raise SlotError(f"{where}.file must be a project-relative path of at most {MAX_REF_FILE} characters, never a URL or an Envato file")
    path = Path(f)
    if path.is_absolute() or ".." in path.parts or not path.parts or path.parts[0] != REQ_DIR or len(path.parts) < 2:
        raise SlotError(f"{where}.file must sit under {REQ_DIR}/ (no absolute path, no ..)")
    if path.suffix.lower() not in IMAGE_EXT:
        raise SlotError(f"{where}.file must be an image file ({', '.join(IMAGE_EXT)})")
    if ref["source"] not in REF_SOURCES:
        raise SlotError(f"{where}.source must be {' or '.join(REF_SOURCES)}")
    if "description" in ref:
        d = ref["description"]
        if not isinstance(d, str) or not d.strip() or len(d) > MAX_REF_TEXT or CTRL.search(d):
            raise SlotError(f"{where}.description must be text of 1 to {MAX_REF_TEXT} characters")
    if "words" in ref:
        check_words(ref["words"], f"{where}.words")


def check_words(w, where):
    if not isinstance(w, list) or len(w) > MAX_LOOK_WORDS:
        raise SlotError(f"{where} must be a list of at most {MAX_LOOK_WORDS} words")
    for x in w:
        if not isinstance(x, str) or not x.strip() or len(x) > MAX_LOOK_WORD or CTRL.search(x):
            raise SlotError(f"each {where} entry must be text of 1 to {MAX_LOOK_WORD} characters")


def check_style_body(sid, st):
    where = f"styles.{sid}"
    if not isinstance(st, dict) or set(st) - STYLE_KEYS:
        raise SlotError(f"{where} must be an object with only {', '.join(sorted(STYLE_KEYS))}")
    n = st.get("name")
    if not isinstance(n, str) or not n.strip() or n != n.strip() or len(n) > MAX_NAME or CTRL.search(n):
        raise SlotError(f"{where}.name must be one line of text of 1 to {MAX_NAME} characters")
    if st.get("kind") not in KIND3:
        raise SlotError(f"{where}.kind must be one of {', '.join(KIND3)}")
    if "medium" in st:
        m = st["medium"]
        if not isinstance(m, str) or not m.strip() or len(m) > MAX_MEDIUM or CTRL.search(m):
            raise SlotError(f"{where}.medium must be text of 1 to {MAX_MEDIUM} characters")
    if "words" in st:
        check_words(st["words"], f"{where}.words")
    if "avoid" in st:
        v = st["avoid"]
        if not isinstance(v, list) or len(v) > MAX_AVOID:
            raise SlotError(f"{where}.avoid must be a list of at most {MAX_AVOID} words")
        for w in v:
            if not isinstance(w, str) or not w.strip() or len(w) > MAX_AVOID_LEN or CTRL.search(w):
                raise SlotError(f"each {where}.avoid entry must be text of 1 to {MAX_AVOID_LEN} characters")
    if "filters" in st:
        f = st["filters"]
        if not isinstance(f, dict):
            raise SlotError(f"{where}.filters must be an object")
        for k, v in f.items():
            check_filter_spec(st["kind"], k, v, f"{where}.filters")
    if "sort" in st and st["sort"] not in SORTS:
        raise SlotError(f"{where}.sort must be one of {', '.join(SORTS)}")
    if "reference" in st:
        check_reference(st["reference"], f"{where}.reference")


def check_styles(data):
    st = data.get("styles", {})
    if not isinstance(st, dict) or len(st) > MAX_STYLES:
        raise SlotError(f"styles must be an object of at most {MAX_STYLES} named styles")
    if st and data.get("style", {}).get("looks"):
        raise SlotError("style.looks and styles cannot both be set: run `slots.py styles migrate`")
    for sid, body in st.items():
        if not isinstance(sid, str) or not SLOT_ID.fullmatch(sid) or len(sid) > 40:
            raise SlotError(f"bad style id {sid!r}: use lowercase letters, digits and hyphens (at most 40)")
        check_style_body(sid, body)
    d = data.get("default_style", {})
    if not isinstance(d, dict) or set(d) - set(KIND3):
        raise SlotError(f"default_style must be an object keyed by kind ({', '.join(KIND3)}), one style id each")
    for kind, sid in d.items():
        if not isinstance(sid, str) or sid not in st or st[sid]["kind"] != kind:
            raise SlotError(f"default_style.{kind} must name a {kind} style")


def check_project(name):
    """The license project name Envato asks for on every download: plain text, one line, no control characters."""
    if not isinstance(name, str) or not name.strip() or name != name.strip() or len(name) > MAX_PROJECT or CTRL.search(name):
        raise SlotError(f"license_project must be one line of text of 1 to {MAX_PROJECT} characters, with no control characters")


def readable(text):
    t = re.sub(r"[-_.\s]+", " ", text).strip()
    return (t[:1].upper() + t[1:])[:MAX_PROJECT].strip()


def default_project(root):
    """The site's name: the project's package.json name made readable, else the project folder's name."""
    try:
        pj = Path(root) / "package.json"
        if pj.is_file() and pj.stat().st_size <= 1 << 20:
            n = json.loads(pj.read_text(encoding="utf-8")).get("name")
            if isinstance(n, str):
                n = readable(n.split("/")[-1])
                if n and not CTRL.search(n):
                    return n
    except (OSError, ValueError, AttributeError):
        pass
    return readable(Path(root).name) or "My site"


def avoid_pattern(word):
    """Whole word or phrase, any case, with an optional plain plural: "clown" drops "Clown" and "clowns" but
    not "clowning" or "clownfish"; "security guard" drops "Security Guards"."""
    parts = [re.escape(p) for p in word.lower().split()]
    return re.compile(r"(?<![a-z0-9])" + r"\s+".join(parts) + r"s?(?![a-z0-9])", re.IGNORECASE)


def avoided(title, patterns):
    """The avoid words (as written in the note) found in a title."""
    return [w for w, pat in patterns if pat.search(title)]


NEUTRAL = ("black", "white", "grey")


def colour_name(hexcode):
    """Envato's colors filter value nearest a #RRGGBB colour: pink red orange yellow green teal blue purple
    brown black grey white."""
    h = hexcode.lstrip("#")
    r, g, b = (int(h[i:i + 2], 16) / 255 for i in (0, 2, 4))
    hi, lo = max(r, g, b), min(r, g, b)
    light, d = (hi + lo) / 2, hi - lo
    sat = 0 if d == 0 else d / (1 - abs(2 * light - 1)) if 0 < light < 1 else 0
    if light <= 0.08:
        return "black"
    if light >= 0.95:
        return "white"
    if sat < 0.15 or (light < 0.2 and sat < 0.35):
        return "black" if light < 0.2 else "white" if light > 0.88 else "grey"
    if hi == r:
        hue = 60 * (((g - b) / d) % 6)
    elif hi == g:
        hue = 60 * ((b - r) / d + 2)
    else:
        hue = 60 * ((r - g) / d + 4)
    if 10 <= hue < 50 and light < 0.4:
        return "brown"
    if hue < 15 or hue >= 345:
        return "pink" if light > 0.75 else "red"
    if hue < 40:
        return "orange"
    if hue < 70:
        return "yellow"
    if hue < 165:
        return "green"
    if hue < 195:
        return "teal"
    if hue < 255:
        return "blue"
    if hue < 290:
        return "purple"
    return "pink"


def palette_colours(palette):
    """The palette as Envato colour names: no repeats, palette order."""
    out = []
    for c in palette or []:
        n = colour_name(c)
        if n not in out:
            out.append(n)
    return out


def check_searches(sid, items):
    """A slot's search history: newest first, at most MAX_SEARCHES, each {query, added, when, kind, style, action, brief}."""
    if not isinstance(items, list) or len(items) > MAX_SEARCHES:
        raise SlotError(f"slot {sid}: searches must be a list of at most {MAX_SEARCHES}")
    for e in items:
        if (not isinstance(e, dict) or not {"query", "added", "when", "kind", "style", "action"} <= set(e) <= {"query", "added", "when", "kind", "style", "action", "brief"}
                or not isinstance(e.get("brief", ""), str) or len(e.get("brief", "")) > MAX_BRIEF
                or not isinstance(e["query"], str) or len(e["query"]) > 300
                or isinstance(e["added"], bool) or not isinstance(e["added"], int) or not 0 <= e["added"] <= MAX_CANDIDATES
                or not isinstance(e["when"], str) or not re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ", e["when"])
                or e["kind"] not in KIND3 or e["action"] not in REQ_ACTIONS
                or not (e["style"] is None or (isinstance(e["style"], str) and 0 < len(e["style"]) <= 60))):
            raise SlotError(f"slot {sid}: each search needs query, added, when (UTC time), kind, style (id, none or null) and action (find, more or like), and optionally a brief of at most {MAX_BRIEF} characters")


def validate(data):
    if not isinstance(data, dict) or data.get("version") != VERSION or not isinstance(data.get("slots"), dict):
        raise SlotError(f"not a version {VERSION} slot file")
    if "palette" in data:
        check_palette(data["palette"])
    if "style" in data:
        check_style(data["style"])
    check_styles(data)
    if "license_project" in data:
        check_project(data["license_project"])
    for sid, s in data["slots"].items():
        if not SLOT_ID.fullmatch(sid):
            raise SlotError(f"bad slot id {sid!r}: use lowercase letters, digits and hyphens")
        if not isinstance(s, dict):
            raise SlotError(f"slot {sid} must be an object")
        for k in ("where", "query", "type"):
            if not isinstance(s.get(k), str):
                raise SlotError(f"slot {sid}: {k} must be text")
        if s["type"].strip().lower() not in KINDS:
            raise SlotError(f"slot {sid}: type must be one of {', '.join(sorted(set(KINDS.values())))} (older files may say photos)")
        if "style" in s:
            link, kind = s["style"], kind_of(s["type"])
            if kind not in KIND3:
                raise SlotError(f"slot {sid}: {kind} slots take no style")
            if link != "none":
                body = data.get("styles", {}).get(link) if isinstance(link, str) else None
                if body is None:
                    raise SlotError(f"slot {sid}: style must be a style id or none")
                if body["kind"] != kind:
                    raise SlotError(f"slot {sid} is {kind}: it cannot use the {body['kind']} style {link}")
        if "searches" in s:
            check_searches(sid, s["searches"])
        for k in ("selector", "page"):
            if k in s and (not isinstance(s[k], str) or len(s[k]) > 300):
                raise SlotError(f"slot {sid}: {k} must be text of at most 300 characters")
        if not isinstance(s.get("filters"), dict):
            raise SlotError(f"slot {sid}: filters must be an object")
        cands = s.get("candidates")
        if not isinstance(cands, list) or len(cands) > MAX_CANDIDATES:
            raise SlotError(f"slot {sid}: candidates must be a list of at most {MAX_CANDIDATES}")
        for c in cands:
            check_candidate(c)
        if len({c["id"] for c in cands}) != len(cands):
            raise SlotError(f"slot {sid}: duplicate candidate")
        if "removed" in s:
            rem = s["removed"]
            if (not isinstance(rem, list) or len(rem) > MAX_REMOVED or len(set(map(str, rem))) != len(rem)
                    or not all(isinstance(r, str) and ITEM_CODE.fullmatch(r) for r in rem)):
                raise SlotError(f"slot {sid}: removed must be a list of at most {MAX_REMOVED} different item codes")
        idx = s.get("index")
        if isinstance(idx, bool) or not isinstance(idx, int) or not 0 <= idx <= max(0, len(cands) - 1):
            raise SlotError(f"slot {sid}: index out of range")
        check_crop(s.get("crop"))
        if "look" in s:
            check_look(s["look"])
        if s.get("state") not in STATES:
            raise SlotError(f"slot {sid}: state must be one of {', '.join(STATES)}")
        if s["state"] != "draft" and not cands and s["state"] != "licensed":
            raise SlotError(f"slot {sid}: {s['state']} needs a candidate")
        if s["state"] == "licensed":
            for k in ("file", "source", "licensed_at"):
                if not isinstance(s.get(k), str) or not s[k]:
                    raise SlotError(f"slot {sid}: licensed needs {k}")
            f = Path(s["file"])
            if f.is_absolute() or ".." in f.parts:
                raise SlotError(f"slot {sid}: file must be a project-relative path")
    return data


def load(path):
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
    except FileNotFoundError:
        raise SlotError(f"{path} does not exist: run `slots.py init` first")
    except ValueError as exc:
        raise SlotError(f"{path} is not valid JSON: {exc}")
    validate(data)
    for sl in data["slots"].values():   # in memory only: reading never rewrites the file
        sl["type"] = kind_of(sl["type"])
    return data


def save(path, data):
    validate(data)
    path = Path(path)
    gallery_server.write_private(path, json.dumps(data, indent=2, ensure_ascii=False) + "\n")


_slot_rlock = threading.RLock()
_held = threading.local()


@contextlib.contextmanager
def slot_file_locked(path):
    """Hold the slot file for one read-change-save, against the helper and every other command (flock on a lock
    file in the private folder beside it) and against other threads here. Re-entrant: a nested use in the same
    thread passes straight through. Without fcntl (Windows) the in-process lock alone holds. A slot file that
    does not exist yet is not locked: the command's own load reports it. Keep what runs inside short."""
    path = Path(path)
    key = str(path.absolute())
    held = getattr(_held, "keys", None)
    if held is None:
        held = _held.keys = set()
    if key in held or not path.exists():
        yield
        return
    qdir = queue_dir(path)
    gallery_server.private_dir(qdir)
    with _slot_rlock:
        fh = open(qdir / SLOT_LOCK, "a")
        try:
            if fcntl:
                fcntl.flock(fh, fcntl.LOCK_EX)
            held.add(key)
            try:
                yield
            finally:
                held.discard(key)
        finally:
            fh.close()


def under_slot_lock(fn):
    """A command that loads then saves the slot file runs whole inside slot_file_locked."""
    @functools.wraps(fn)
    def run(a):
        with slot_file_locked(a.file):
            return fn(a)
    return run


def new_slot(where, query, kind, filters, selector="", page=""):
    s = {"where": where, "query": query, "type": kind, "filters": filters, "candidates": [],
         "index": 0, "crop": {"x": 50, "y": 50, "zoom": 1}, "state": "draft"}
    if selector:
        s["selector"] = selector
    if page:
        s["page"] = page
    return s


def chosen(slot):
    c = slot["candidates"]
    return c[slot["index"]] if c else None


def plain(text):
    return gallery_server.plain(text)


# ---- commands ----------------------------------------------------------------------------------

def cmd_init(a):
    p = Path(a.file)
    if p.exists():
        raise SlotError(f"{p} already exists")
    save(p, {"version": VERSION, "slots": {}})
    print(f"created {p}")


@under_slot_lock
def cmd_add(a):
    data = load(a.file)
    if not SLOT_ID.fullmatch(a.slot):
        raise SlotError("slot ids use lowercase letters, digits and hyphens")
    filters = None
    if a.filters is not None:
        try:
            filters = json.loads(a.filters)
        except ValueError:
            raise SlotError("--filters must be a JSON object")
    old = data["slots"].get(a.slot)
    if old is None:
        if a.update:
            raise SlotError(f"no slot {a.slot} to update: leave out --update to add it")
        if a.where is None or a.query is None:
            raise SlotError("a new slot needs --where and --query")
        data["slots"][a.slot] = new_slot(plain(a.where), plain(a.query), a.type or "photo", filters or {},
                                         plain(a.selector or ""), plain(a.page or ""))
        save(a.file, data)
        print(f"added slot {a.slot}")
        return
    if not a.update:
        raise SlotError(f"slot {a.slot} already exists and was not changed: to change its place, query, type, filters, "
                        f"selector or page, run `slots.py add {a.slot} --update` with only the fields to change")
    if old["state"] in ("locked", "accepted", "licensed"):
        raise SlotError(f"{a.slot} is {old['state']}; unlock it first to change it" if old["state"] != "licensed"
                        else f"{a.slot} is licensed; it cannot be changed")
    if a.where is not None:
        old["where"] = plain(a.where)
    if a.query is not None:
        old["query"] = plain(a.query)
    if filters is not None:
        old["filters"] = filters
    if a.selector is not None:
        old["selector"] = plain(a.selector)
        if not old["selector"]:
            del old["selector"]
    if a.page is not None:
        old["page"] = plain(a.page)
        if not old["page"]:
            del old["page"]
    if a.type is not None:
        if kind_of(a.type) != kind_of(old["type"]):
            old.pop("style", None)   # a link of the old kind goes, as the page's slot endpoint does
        old["type"] = a.type
    save(a.file, data)
    print(f"updated slot {a.slot}")


def candidates_from(raw, avoid=(), dropped=None, limit=MAX_CANDIDATES):
    """Candidates from a JSON list of {title, author, link, img}, or raw MCP search output. Results whose title
    holds a word in `avoid` are dropped first, before the dedupe and the limit; `dropped` (a list) collects
    (title, words)."""
    patterns = [(w, avoid_pattern(w)) for w in avoid]
    if isinstance(raw, dict) and isinstance(raw.get("candidates"), list):
        raw = raw["candidates"]
    if isinstance(raw, list) and raw and all(isinstance(r, dict) and "link" in r for r in raw):
        items = raw
    else:
        items = build_gallery.extract_mcp(raw)
    out, seen = [], set()
    for it in items:
        words = avoided(plain(it.get("title", "")), patterns) if patterns else []
        if words:
            if dropped is not None:
                dropped.append((plain(it.get("title", "")), words))
            continue
        link = str(it.get("link", "")).strip()
        c = {"id": item_id(link) or "", "title": plain(it.get("title", "")), "author": plain(it.get("author", "")),
             "link": link, "img": str(it.get("img", "")).strip()}
        check_candidate(c)
        if c["id"] not in seen:
            seen.add(c["id"])
            out.append(c)
    if not out:
        if dropped:
            raise SlotError(f"all {len(dropped)} results held a word to avoid ({', '.join(sorted({w for _, ws in dropped for w in ws}))}): "
                            "search again, or use --keep-avoided")
        raise SlotError("no results with a link and a preview found in that input")
    return out[:limit]


def cmd_fill(a):
    try:   # the input is read before the slot file is held: a pipe may be slow
        text, text_err = (sys.stdin.read() if a.input == "-" else Path(a.input).read_text(encoding="utf-8")), None
    except (OSError, ValueError) as exc:
        text, text_err = None, exc
    with slot_file_locked(a.file):
        return fill_locked(a, text, text_err)


def fill_locked(a, text, text_err):
    data = load(a.file)
    slot = data["slots"].get(a.slot)
    if slot is None:
        raise SlotError(f"no slot {a.slot}: add it first")
    if slot["state"] == "licensed":
        raise SlotError(f"{a.slot} is licensed; it cannot be refilled")
    if text_err is not None:
        raise text_err
    avoid = [] if a.keep_avoided else data.get("style", {}).get("avoid", []) + (slot_style(data, slot)[1] or {}).get("avoid", [])
    dropped = []
    try:
        cands = candidates_from(json.loads(text), avoid, dropped, limit=10 ** 6)   # cut after ranking
    except (ValueError, AttributeError, TypeError, RecursionError) as exc:
        if isinstance(exc, SlotError):
            raise
        raise SlotError(f"could not read that input: {exc}")
    if dropped:
        print(f"{a.slot}: dropped {len(dropped)} for a word to avoid ({', '.join(sorted({w for _, ws in dropped for w in ws}))})")
    gone = set(slot.get("removed", []))   # taken out of this slot by the person: never brought back
    skipped = len([c for c in cands if c["id"] in gone])
    cands = [c for c in cands if c["id"] not in gone]
    if skipped:
        print(f"{a.slot}: skipped {skipped} removed from this slot earlier")
        if not cands:
            raise SlotError(f"all {skipped} results were removed from {a.slot} earlier: search again with different words")
    note = ""
    if not a.no_rank and kind_of(slot["type"]) in KIND3:   # consistency order, after the avoid filter and the dedupe
        lock = collect_lock(data, kind_of(slot["type"]), a.slot, slot_style(data, slot)[0])   # this slot's own choice is left out: a refill must not move it
        if lock["authors"] or lock["terms"]:
            cands, counts = rank_candidates(cands, lock)
            note = rank_line(counts)
    cands = cands[:MAX_CANDIDATES]
    if a.append:  # more pages for the same slot: add the new ones, change nothing else
        have = {c["id"] for c in slot["candidates"]}
        new = [c for c in cands if c["id"] not in have]
        room = MAX_CANDIDATES - len(slot["candidates"])
        slot["candidates"] = slot["candidates"] + new[:max(0, room)]
        save(a.file, data)
        if note:
            print(f"{a.slot}: {note} (of this page)")
        print(f"{a.slot}: added {len(new[:max(0, room)])} candidates ({len(new) - len(new[:max(0, room)])} over the "
              f"limit of {MAX_CANDIDATES}, {len(cands) - len(new)} already there), {len(slot['candidates'])} in all")
        return
    keep = chosen(slot)
    ids = [c["id"] for c in cands]
    was_kept = {c["id"] for c in slot["candidates"] if c.get("kept")}
    for c in cands:
        if c["id"] in was_kept:
            c["kept"] = True
    if keep and keep["id"] in ids:
        slot["index"] = ids.index(keep["id"])
    else:
        slot["index"], slot["state"] = 0, "draft"
        slot["crop"] = {"x": 50, "y": 50, "zoom": 1}
    slot["candidates"] = cands[:MAX_CANDIDATES]
    cands = slot["candidates"]
    save(a.file, data)
    if note:
        print(f"{a.slot}: {note}")
    print(f"{a.slot}: {len(cands)} candidates, showing {slot['index'] + 1} ({slot['state']})")


def cmd_list(a):
    data = load(a.file)
    if not data["slots"]:
        print("no slots yet")
        return
    w = max(len(s) for s in data["slots"])
    for sid, s in data["slots"].items():
        c = chosen(s)
        crop = s["crop"]
        what = f"{c['title'][:44]} ({c['id']})" if c else "no candidates"
        if s["state"] == "licensed":
            what = s["file"]
        print(f"{sid:<{w}}  {s['state']:<8}  {what}  crop {crop['x']:g}/{crop['y']:g} x{crop['zoom']:g}")


@under_slot_lock
def cmd_curate(a):
    """keep, unkeep, remove, restore: the same change the page's buttons make, through the same code."""
    data = load(a.file)
    if a.slot not in data["slots"]:
        raise SlotError(f"no slot {a.slot}: add it first")
    ids = list(a.ids)
    if a.cmd == "restore" and a.all:
        ids = list((read_removed(queue_dir(a.file)).get(a.slot) or {}))
    if not ids:
        raise SlotError(f"give at least one item code{' or --all' if a.cmd == 'restore' else ''}")
    update_slot(a.file, data, a.slot, {a.cmd: ids})
    s = data["slots"][a.slot]
    print(f"{a.slot}: {a.cmd} {len(ids)}; {len(s['candidates'])} candidates, "
          f"{sum(1 for c in s['candidates'] if c.get('kept'))} kept, {len(s.get('removed', []))} removed")


@under_slot_lock
def cmd_accept(a):
    data = load(a.file)
    s = data["slots"].get(a.slot)
    if s is None:
        raise SlotError(f"no slot {a.slot}")
    if s["state"] == "licensed":
        raise SlotError(f"{a.slot} is already licensed")
    c = chosen(s)
    if not c:
        raise SlotError(f"{a.slot} has no candidate to accept")
    s["state"] = "accepted"
    save(a.file, data)
    print(f"{a.slot} accepted. License and download it on Envato, then run swap:\n{c['link']}")


def parse_filter(item):
    """--filter KEY=VALUE: true/false, a whole number, text, or a comma list of those."""
    key, eq, raw = item.partition("=")
    key, raw = key.strip(), raw.strip()
    if not eq or not key or not raw:
        raise SlotError(f"--filter wants KEY=VALUE, got {item!r}")

    def one(v):
        v = v.strip()
        if v.lower() in ("true", "false"):
            return v.lower() == "true"
        return int(v) if v.isdigit() else plain(v)
    vals = [one(v) for v in raw.split(",") if v.strip()]
    return key, (vals if len(vals) > 1 else vals[0] if vals else raw)


@under_slot_lock
def cmd_style(a):
    """The site-wide note: words to avoid for every fill, and the aim (a note only). Looks are named styles now."""
    if a.look or a.clear_look or a.medium is not None or a.words is not None or a.filter or a.unfilter:
        raise SlotError("looks are now named styles: use `slots.py styles add|set|assign|default` "
                        "(`slots.py styles presets` lists starting points)")
    data = load(a.file)
    if a.clear and (a.aim is not None or a.avoid is not None):
        raise SlotError("--clear stands alone")
    if a.clear:
        data.pop("style", None)
    elif a.aim is not None or a.avoid is not None:
        st = dict(data.get("style", {}))
        if a.aim is not None:
            st["aim"] = plain(a.aim)
            print("note: the aim is a note only; it is not added to searches. Put search words in a style: `slots.py styles`.",
                  file=sys.stderr)
        if a.avoid is not None:
            words = []
            for w in a.avoid.split(","):
                w = plain(w).lower()
                if w and w not in words:
                    words.append(w)
            st["avoid"] = words
        data["style"] = st
    else:
        print(json.dumps(data.get("style", {}), ensure_ascii=False))
        print("styles: see `slots.py styles list` (this note holds only the site-wide avoid words and the aim)", file=sys.stderr)
        return
    save(a.file, data)
    print(json.dumps(data.get("style", {}), ensure_ascii=False))


# ---- named styles: the book, presets, migration and the `styles` commands --------------------------

def style_book(data):
    """(styles, defaults): the named styles and the default style id per kind. A file that still holds style.looks is
    read as if migrated (each look a default style of its kind), without being rewritten."""
    if "styles" in data or not data.get("style", {}).get("looks"):
        return data.get("styles", {}), data.get("default_style", {})
    styles, defaults = {}, {}
    for kind, look in data["style"]["looks"].items():
        sid = f"{kind}-look"
        styles[sid] = dict(look, name=f"{kind.capitalize()} look", kind=kind)
        defaults[kind] = sid
    return styles, defaults


def slot_style(data, slot, kind=None):
    """(style id, style, how) for a slot (or for a kind alone): how is "slot" (linked), "default" or "none"."""
    kind = kind or kind_of((slot or {}).get("type"))
    styles, defaults = style_book(data)
    link = (slot or {}).get("style")
    if kind not in KIND3 or link == "none":
        return None, None, "none"
    if link:
        return link, styles.get(link), "slot"
    sid = defaults.get(kind)
    return (sid, styles[sid], "default") if sid in styles else (None, None, "none")


def aim_words(aim):
    out = []
    for w in str(aim).split(","):
        w = cut_words(plain(w).lower(), MAX_LOOK_WORD)
        if w and w not in out:
            out.append(w)
    return out[:MAX_LOOK_WORDS]


def migrate(data):
    """Turn the older style.looks into named styles (in place). Each look becomes "<Kind> look", the default of its
    kind; style.looks goes. On the first migration only, the site-wide aim becomes the words of a default photo style
    when no photo look exists, and is removed; otherwise it stays as a note. Returns notes (what could not move)."""
    st = dict(data.get("style", {}))
    first = "styles" not in data
    if not first and not st.get("looks"):
        return []
    styles, defaults = (dict(x) for x in style_book(data))
    notes = []
    for sid, body in styles.items():
        f = {}
        for k, v in body.get("filters", {}).items():
            if k == "number_of_people" and isinstance(v, int) and not isinstance(v, bool):
                v = PEOPLE[min(v, 3)]
            try:
                check_filter_spec(body["kind"], k, v, "x")
                f[k] = v
            except SlotError:
                notes.append(f"dropped filter {k}={v!r} from {sid}: it is not a {body['kind']} search value")
        body = dict(body)
        body.pop("filters", None)
        if f:
            body["filters"] = f
        styles[sid] = body
    if first and st.get("aim") and "photo" not in defaults and aim_words(st["aim"]):
        styles["photo-look"] = {"name": "Photo look", "kind": "photo", "words": aim_words(st["aim"])}
        defaults["photo"] = "photo-look"
        st.pop("aim")
    st.pop("looks", None)
    data["styles"] = styles
    if defaults:
        data["default_style"] = defaults
    if st:
        data["style"] = st
    else:
        data.pop("style", None)
    return notes


PRESETS = {   # starting points the person edits: ready style bodies by kind
    "flat-vector": {"name": "Flat vector", "kind": "illustration", "medium": "flat vector", "words": ["clean", "minimal"],
                    "filters": {"categories": "Illustrations", "is_vector": True}},
    "isometric": {"name": "Isometric", "kind": "illustration", "medium": "isometric", "words": ["vector", "clean"],
                  "filters": {"categories": "Illustrations", "is_vector": True}},
    "line-art": {"name": "Line art", "kind": "illustration", "medium": "line art", "words": ["outline", "minimal"],
                 "filters": {"categories": "Illustrations", "is_vector": True}},
    "3d-look": {"name": "3D look", "kind": "illustration", "medium": "3d render", "words": ["soft", "glossy", "clay"],
                "filters": {"categories": "Illustrations"}},
    "candid-photo": {"name": "Candid photo", "kind": "photo", "medium": "candid", "words": ["natural", "light"]},
    "studio-photo": {"name": "Studio photo", "kind": "photo", "medium": "studio", "words": ["clean", "bright"]},
    "infographic-flat": {"name": "Flat infographic", "kind": "infographic", "medium": "flat", "words": ["clean", "data"],
                         "filters": {"is_vector": True}},
}


def csv_words(text, lower=True):
    out = []
    for w in str(text).split(","):
        w = plain(w)
        w = w.lower() if lower else w
        if w and w not in out:
            out.append(w)
    return out


def styles_changes(body, a):
    """Apply the add/set flags to one style body (a dict, in place)."""
    if getattr(a, "name", None) is not None:
        body["name"] = plain(a.name)
    if a.medium is not None:
        body.pop("medium", None)
        if plain(a.medium):
            body["medium"] = plain(a.medium)
    for flag, key in (("words", "words"), ("avoid", "avoid")):
        v = getattr(a, flag)
        if v is not None:
            body.pop(key, None)
            ws = csv_words(v)
            if ws:
                body[key] = ws
    if a.filter or getattr(a, "unfilter", None):
        f = dict(body.get("filters", {}))
        for item in a.filter or []:
            k, v = parse_filter(item)
            f[k] = v
        for k in getattr(a, "unfilter", None) or []:
            f.pop(k, None)
        body.pop("filters", None)
        if f:
            body["filters"] = f
    if a.sort is not None:
        body.pop("sort", None)
        if a.sort != "":
            body["sort"] = a.sort
    reference_changes(body, a)


def reference_changes(body, a):
    """--ref FILE (empty removes the reference), --ref-source, --ref-description, --ref-words (empty removes them).
    The file is the person's own image under .envato-slots/; nothing here opens it. Checked on save."""
    ref_file = getattr(a, "ref", None)
    if ref_file is not None:
        if not ref_file.strip():
            body.pop("reference", None)
        else:
            old = body.get("reference") or {}
            ref = {"file": ref_file.strip(), "source": "upload"}
            if old.get("file") == ref["file"]:   # the same image keeps its source, description and words
                ref.update({k: old[k] for k in ("source", "description", "words") if k in old})
            body["reference"] = ref
    rest = [f for f in ("ref_source", "ref_description", "ref_words") if getattr(a, f, None) is not None]
    if not rest:
        return
    if "reference" not in body:
        raise SlotError("this style has no reference image: give --ref .envato-slots/references/<file> first")
    ref = dict(body["reference"])
    if getattr(a, "ref_source", None) is not None:
        ref["source"] = a.ref_source
    if getattr(a, "ref_description", None) is not None:
        ref.pop("description", None)
        if plain(a.ref_description):
            ref["description"] = plain(a.ref_description)
    if getattr(a, "ref_words", None) is not None:
        ref.pop("words", None)
        ws = csv_words(a.ref_words)
        if ws:
            ref["words"] = ws
    body["reference"] = ref


def style_users(data, sid):
    return sorted(k for k, sl in data["slots"].items() if sl.get("style") == sid)


def cmd_styles(a):
    act = a.styles_cmd
    if act == "presets":   # needs no slot file
        for pid, body in PRESETS.items():
            print(f"{pid:<18} {body['kind']:<13} " + json.dumps(body, ensure_ascii=False))
        return
    if act == "list":
        return styles_run(a, act)
    with slot_file_locked(a.file):
        return styles_run(a, act)


def styles_run(a, act):
    data = load(a.file)
    styles, defaults = style_book(data)
    if act == "list":
        if not styles:
            print("no styles yet: `slots.py styles add ID --name N --preset flat-vector` (see `styles presets`)")
        w = max([len(i) for i in styles] + [2])
        for sid, b in styles.items():
            tag = "default" if defaults.get(b["kind"]) == sid else ""
            print(f"{sid:<{w}}  {b['kind']:<12}  {tag:<7}  {len(style_users(data, sid))} slots  {b['name']}")
        return
    if act == "show":
        if a.id not in styles:
            raise SlotError(f"no style {a.id}")
        print(json.dumps(dict(styles[a.id], id=a.id, default=defaults.get(styles[a.id]["kind"]) == a.id,
                              slots=style_users(data, a.id)), ensure_ascii=False, indent=2))
        return
    notes = migrate(data)   # the first write that touches styles moves the older looks over
    for n in notes:
        print(f"note: {n}", file=sys.stderr)
    styles, defaults = data["styles"], data.setdefault("default_style", {})
    if act == "migrate":
        pass
    elif act == "add":
        if not SLOT_ID.fullmatch(a.id) or len(a.id) > 40:
            raise SlotError("style ids use lowercase letters, digits and hyphens (at most 40)")
        if a.id in styles:
            raise SlotError(f"style {a.id} exists: use `styles set`")
        body = {}
        if a.preset:
            if a.preset not in PRESETS:
                raise SlotError(f"no preset {a.preset}: {', '.join(PRESETS)}")
            body = json.loads(json.dumps(PRESETS[a.preset]))
        if a.kind:
            if body and body["kind"] != a.kind:
                raise SlotError(f"preset {a.preset} is {body['kind']}, not {a.kind}")
            body["kind"] = a.kind
        if "kind" not in body:
            raise SlotError("give --kind photo|illustration|infographic, or a --preset")
        if a.name is None and "name" not in body:
            raise SlotError("give --name")
        styles_changes(body, a)
        styles[a.id] = body
        if a.default:
            defaults[body["kind"]] = a.id
    elif act == "set":
        if a.id not in styles:
            raise SlotError(f"no style {a.id}")
        body = dict(styles[a.id])
        styles_changes(body, a)
        styles[a.id] = body
    elif act == "remove":
        if a.id not in styles:
            raise SlotError(f"no style {a.id}")
        users = style_users(data, a.id)
        if users and not a.unlink:
            raise SlotError(f"style {a.id} is linked by {', '.join(users)}: assign them elsewhere, or use --unlink")
        held = [u for u in users if data["slots"][u].get("state") in LOCKED]
        if held:   # as on the page: never change a locked slot, nor leave one pointing at a missing style
            raise SlotError(f"style {a.id} is used by locked images ({', '.join(held)}): unlock them first")
        for u in users:
            data["slots"][u].pop("style")
        for k in [k for k, v in defaults.items() if v == a.id]:
            del defaults[k]
        del styles[a.id]
    elif act == "default":
        if a.clear:
            kinds = [a.kind] if a.kind else list(defaults)
            for k in kinds:
                defaults.pop(k, None)
        else:
            if not a.id or a.id not in styles:
                raise SlotError(f"no style {a.id}" if a.id else "give a style id, or --clear")
            defaults[styles[a.id]["kind"]] = a.id
    elif act == "assign":
        sl = data["slots"].get(a.slot)
        if sl is None:
            raise SlotError(f"no slot {a.slot}")
        kind = kind_of(sl["type"])
        if kind not in KIND3:
            raise SlotError(f"{a.slot} is a {kind} slot: only photo, illustration and infographic slots take a style")
        if a.id == "default":
            sl.pop("style", None)
        elif a.id == "none":
            sl["style"] = "none"
        elif a.id not in styles:
            raise SlotError(f"no style {a.id}")
        elif styles[a.id]["kind"] != kind:
            raise SlotError(f"{a.slot} is a {kind} slot: it cannot use the {styles[a.id]['kind']} style {a.id}")
        else:
            sl["style"] = a.id
    if not defaults:
        data.pop("default_style", None)
    save(a.file, data)
    print(f"styles {act}: ok ({len(styles)} styles)")


# ---- one style across a site --------------------------------------------------------------------
# Text only: titles, authors, link slugs, the person's locked choices and search filters. Nothing here
# fetches, opens or analyses a preview image, and no model looks at one.

STYLE_TERMS = {   # canonical term: the spellings that count, in lowercase with hyphens read as spaces
    # illustration and graphics
    "flat": ("flat", "flat design"), "isometric": ("isometric", "iso"), "line art": ("line art", "lineart", "line drawing"),
    "outline": ("outline", "outlined"), "3d": ("3d",), "cartoon": ("cartoon", "cartoonish"),
    "hand drawn": ("hand drawn", "handdrawn"), "watercolor": ("watercolor", "watercolour"),
    "gradient": ("gradient",), "minimal": ("minimal", "minimalist", "minimalistic"), "vector": ("vector",),
    "doodle": ("doodle", "doodles"), "sketch": ("sketch", "sketched"), "retro": ("retro",),
    "abstract": ("abstract",), "realistic": ("realistic",), "geometric": ("geometric",), "silhouette": ("silhouette",),
    "pixel": ("pixel", "pixel art"), "paper cut": ("paper cut", "papercut"), "glossy": ("glossy",),
    "monochrome": ("monochrome",),
    # photos
    "candid": ("candid",), "studio": ("studio",), "aerial": ("aerial", "drone"), "close up": ("close up", "closeup"),
    "black and white": ("black and white", "b w"), "macro": ("macro",), "bokeh": ("bokeh",),
    "flat lay": ("flat lay", "flatlay"), "cinematic": ("cinematic",), "moody": ("moody",),
}
PACK_WORDS = ("set", "pack", "collection", "kit", "bundle")
MAX_LOCK_TERMS = 6
QUERY_MAX = 60
_TERM_RES = [(t, re.compile(r"(?<![a-z0-9])(?:" + "|".join(re.escape(v) for v in vs) + r")(?![a-z0-9])"
                            + (r"(?! lay)" if t == "flat" else "")))
             for t, vs in STYLE_TERMS.items()]


def norm_title(title):
    return re.sub(r"\s+", " ", re.sub(r"[^a-z0-9 ]+", " ", str(title).lower().replace("&", " and ").replace("-", " ").replace("_", " "))).strip()


def style_terms(title):
    """The medium and treatment terms (STYLE_TERMS) a title names, in the order they appear, each once."""
    t = norm_title(title)
    found = []
    for term, pat in _TERM_RES:
        m = pat.search(t)
        if m:
            found.append((m.start(), term))
    return [term for _, term in sorted(found)]


def pack_words(title):
    ws = norm_title(title).split()
    return [w for w in PACK_WORDS if w in ws]


def common_edge(titles, end):
    """Words every title in the list starts (or ends) with; [] when fewer than two titles."""
    lists = [norm_title(t).split() for t in titles]
    if len(lists) < 2:
        return []
    out = []
    for group in zip(*[(l[::-1] if end else l) for l in lists]):
        if len(set(group)) != 1:
            break
        out.append(group[0])
    return out[::-1] if end else out


_DEFAULT = object()


def collect_lock(data, kind, exclude=None, style_id=_DEFAULT):
    """What the person has settled on within one style: authors with how many locked images each, style terms,
    series hints and pack words. Slots counted are locked, accepted or licensed, of that kind, linked to that
    same style (the default counts for a slot with no link), with a chosen candidate. `style_id` defaults to the
    kind's default style; None (no style) collects nothing. `exclude` is a slot id to leave out."""
    styles, defaults = style_book(data)
    if style_id is _DEFAULT:
        style_id = defaults.get(kind)
    look = styles.get(style_id, {}) if style_id else {}
    src, authors, by_author = [], {}, {}
    term_counts, packs = {}, []
    for sid, sl in data["slots"].items():
        c = chosen(sl)
        if not style_id or sid == exclude or kind_of(sl.get("type")) != kind or sl["state"] not in LOCKED or not c \
                or slot_style(data, sl)[0] != style_id:
            continue
        src.append({"slot": sid, "title": c["title"], "author": c["author"]})
        who = c["author"].strip()
        if who:
            key = who.lower()
            authors.setdefault(key, [who, 0])[1] += 1
            by_author.setdefault(key, []).append(c["title"])
        for t in style_terms(c["title"]):
            term_counts[t] = term_counts.get(t, 0) + 1
        packs += [w for w in pack_words(c["title"]) if w not in packs]
    ranked = sorted(authors.values(), key=lambda a: (-a[1], a[0].lower()))   # most locked first, then by name
    series = []
    for name, n in ranked:
        titles = by_author[name.lower()]
        pre, suf = common_edge(titles, False), common_edge(titles, True)
        hint = {"author": name, "titles": len(titles)}
        if len(pre) >= 2:
            hint["prefix"] = " ".join(pre)
        if len(suf) >= 2:
            hint["suffix"] = " ".join(suf)
        if len(hint) > 2:
            series.append(hint)
    from_titles = [t for t, _ in sorted(term_counts.items(), key=lambda kv: -kv[1])]   # stable: the vocabulary order breaks ties
    set_medium = look.get("medium", "")
    terms = list(style_terms(set_medium)) if set_medium else []
    terms = (terms + [t for t in from_titles if t not in terms])[:MAX_LOCK_TERMS]
    if set_medium:
        medium, medium_from = set_medium, "style"
    elif from_titles:
        medium, medium_from = " ".join(from_titles[:3]), "locked titles"
    else:
        medium, medium_from = "", ""
    return {"authors": [{"author": n, "count": c} for n, c in ranked], "medium": medium, "mediumFrom": medium_from,
            "terms": terms, "series": series, "packWords": packs, "source": src}


def cut_words(text, cap=QUERY_MAX):
    """text cut at a word boundary to at most cap characters (a single longer word is cut hard)."""
    out = ""
    for w in text.split():
        nxt = (out + " " + w).strip()
        if len(nxt) > cap:
            return out or w[:cap]
        out = nxt
    return out


def build_query(scene, *extras, cap=QUERY_MAX, reserve=0):
    """"<scene> <extra> <extra>" within `cap` characters: the scene first (cut at a word boundary, leaving `reserve`
    characters for the look), then each extra phrase whole if it fits, else as many of its words as fit. Words
    already in the query are not repeated."""
    out = cut_words(plain(scene), cap - min(reserve, 30))
    for extra in extras:
        for w in plain(extra).replace(",", " ").split():
            if w.lower() in out.lower().split():
                continue
            if len((out + " " + w).strip()) > cap:
                break
            out = (out + " " + w).strip()
    return out


def kind_filters(kind, style, medium=""):
    """The filters for a kind: its defaults (illustrations: the Illustrations category, vector when the medium says
    so), the style's own over them, and for infographics the Infographics category always."""
    f = {}
    if kind == "illustration":
        f["categories"] = "Illustrations"
        if "vector" in style_terms(medium or ""):
            f["is_vector"] = True
    f.update((style or {}).get("filters", {}))
    if kind == "infographic":
        f["categories"] = "Infographics"
    return {k: v for k, v in f.items() if v is not False}   # a style's own false turns off a default (vector from the medium) and is never sent


NO_STYLE_HINT = ("No {kind} style applies, so the search is the brief alone. Propose one to the person and set it: "
                 "slots.py styles add my-{kind} --name \"My {kind}\" --preset {preset} --default (`slots.py styles presets` lists more)")
PRESET_FOR = {"photo": "candid-photo", "illustration": "flat-vector", "infographic": "infographic-flat"}


def compose(brief, style_parts, cap=QUERY_MAX):
    """The search words as ordered parts with their origin and character offsets in the untrimmed string, the
    length against the cap, and a trimmed form that drops whole style parts from the end (never cutting the brief
    mid-word). Nothing is cut silently: what does not fit is listed."""
    parts, text = [], ""
    for t, origin in [(brief, "brief")] + style_parts:
        t = plain(t)
        if not t or (origin != "brief" and all(w in text.lower().split() for w in t.lower().split())):
            continue
        start = len(text) + (1 if text else 0)
        text = (text + " " + t).strip()
        parts.append({"text": t, "from": origin, "start": start, "end": len(text)})
    out = {"parts": parts, "searchTerms": text, "length": len(text), "limit": cap, "fits": len(text) <= cap}
    if out["fits"]:
        out["searchTermsTrimmed"] = text
        return out
    out["overflow"] = len(text) - cap
    keep = [p for p in parts if p["end"] <= cap]
    out["dropped"] = [{"text": p["text"], "from": p["from"]} for p in parts if p["end"] > cap]
    if keep:
        out["searchTermsTrimmed"] = text[:keep[-1]["end"]]
    else:   # the brief alone does not fit: it cannot be sent as it is
        out["briefTooLong"] = True
        out["searchTermsTrimmed"] = cut_words(plain(brief), cap)
        out["problem"] = f"the brief alone is {len(plain(brief))} characters and the search takes {cap}: shorten it before searching"
    return out


REF_QUERY_WORDS = 3   # research round 3: a keyword search that needs every word returns nothing past two or three


def ref_words(style):
    """The first REF_QUERY_WORDS words read from the style's reference image (the person's own image), or []."""
    return list(((style or {}).get("reference") or {}).get("words", []))[:REF_QUERY_WORDS]


def kept_ref_words(w):
    """The reference words a composed wording really sends (not dropped as repeats, not trimmed off)."""
    return [p["text"] for p in w["parts"] if p["from"] == "reference" and p["end"] <= len(w["searchTermsTrimmed"])
            and w["searchTermsTrimmed"][p["start"]:p["end"]] == p["text"]]


def ref_hint(sid, style, first=None):
    """What to do about a style's reference image, or None when it has none. The image is the person's own; Claude may
    open that one file, and only to write style words. It never opens an Envato preview, candidate or licensed file.
    `first`: the first wording, to report which reference words it really sends (`inQuery`)."""
    ref = (style or {}).get("reference")
    if not ref:
        return None
    if ref.get("words"):
        out = {"file": ref["file"], "words": ref["words"]}
        if first is not None:
            out["inQuery"] = kept_ref_words(first)
        return out
    return {"file": ref["file"], "words": [],
            "hint": (f"open {ref['file']} once (the person's own image, nothing else) and save up to 6 style words a stock "
                     f"library would tag it with (medium, technique, era, finish; not mood or subject): "
                     f"slots.py styles set {sid} --ref-words a,b,c")}


def wordings(data, scene, kind, pack=False, style_id=_DEFAULT, exclude=None):
    """1 to 4 wordings to search, each composed as parts (brief, then the style's medium and words) with its filters.
    With no style: the brief alone. Locked titles of slots with the same style supply a medium and terms only.
    When the style's reference image has words, the first wording takes up to three of them in place of the style's
    words (more extra words return nothing on a search that needs every word), and carries `fallback`: the same
    wording with one reference word, then with none, to send in turn when it returns fewer than 15 results."""
    styles, defaults = style_book(data)
    if style_id is _DEFAULT:
        style_id = defaults.get(kind)
    style = styles.get(style_id) if style_id else None
    lock = collect_lock(data, kind, exclude, style_id)
    colours = [c for c in palette_colours(data.get("palette")) if c not in NEUTRAL]
    medium, words = lock["medium"], (style or {}).get("words", [])
    origin = "style" if (style or {}).get("medium") else "locked"
    extra_terms = [t for t in lock["terms"] if t not in style_terms(medium)]
    base = kind_filters(kind, style, medium)
    if style and style.get("sort"):
        base["sortBy"] = style["sort"]
    sw = [(w, "style") for w in words]
    rw = [(w, "reference") for w in ref_words(style)]
    plans = [([(medium, origin)] * bool(medium) + (rw or sw), dict(base)),   # reference words stand in for the style's
             ([(medium, origin)] * bool(medium), dict(base)),
             ([(t, "locked") for t in extra_terms] + sw, dict(base))]
    if kind == "photo" and colours:
        plans[0][1].setdefault("colors", colours[0] if len(colours) == 1 else colours)
    if pack and kind == "illustration":   # narrows to one or two big libraries: only when asked
        plans.append((plans[0][0], dict(base, part_of_pack=True)))
    out, seen = [], set()
    built = []
    for parts, f in plans:
        w = compose(scene, parts)
        if rw and any(p[1] == "reference" for p in parts) and not kept_ref_words(w):
            parts = [p for p in parts if p[1] != "reference"] + sw   # every reference word was a repeat or trimmed off
            w = compose(scene, parts)
        built.append((parts, f, w))
    out, seen = [], set()
    for parts, f, w in built:
        key = (w["searchTermsTrimmed"].lower(), json.dumps(f, sort_keys=True))   # what is sent, not the untrimmed text
        if key not in seen:
            seen.add(key)
            f = dict(f)
            sort = f.pop("sortBy", "relevance")
            used = kept_ref_words(w)
            if used:
                fewer = []
                for keep in (used[:1], []):
                    alt = compose(scene, [p for p in parts if p[1] != "reference" or p[0] in keep])["searchTermsTrimmed"]
                    if alt != w["searchTermsTrimmed"] and alt not in fewer:
                        fewer.append(alt)
                if fewer:
                    w = dict(w, fallback=fewer)
            out.append(dict(w, filters=f, sortBy=sort))
    out = out[:4] if pack else out[:3]
    for w in out:   # a fallback another wording already sends with the same filters is that wording's page: not repeated
        if "fallback" in w:
            others = {(x["searchTermsTrimmed"], json.dumps(x["filters"], sort_keys=True), x["sortBy"]) for x in out if x is not w}
            fb = [t for t in w["fallback"] if (t, json.dumps(w["filters"], sort_keys=True), w["sortBy"]) not in others]
            w["fallbackSentAs"] = [t for t in w["fallback"] if t not in fb]
            if fb:
                w["fallback"] = fb
            else:
                del w["fallback"]
            if not w["fallbackSentAs"]:
                del w["fallbackSentAs"]
    return out


def cmd_query(a):
    data = load(a.file)
    slot = None
    if a.slot:
        slot = data["slots"].get(a.slot)
        if slot is None:
            raise SlotError(f"no slot {a.slot}")
    kind = kind_of(a.type or (slot or {}).get("type") or "photo")
    if kind not in KIND3:
        raise SlotError(f"query takes --type photo, illustration or infographic, not {kind}")
    scene = plain(a.scene)
    if not scene:
        raise SlotError("give the scene words to search for")
    if a.style:
        styles, _ = style_book(data)
        if a.style != "none" and (a.style not in styles or styles[a.style]["kind"] != kind):
            raise SlotError(f"no {kind} style {a.style}")
        sid, how = (None, "none") if a.style == "none" else (a.style, "slot")
    else:
        sid, _, how = slot_style(data, slot, kind)
    styles, _ = style_book(data)
    out = {"type": kind, "tool": TOOLS[kind], "limit": QUERY_MAX, "perPage": LIMITS["perPage"],
           "style": {"id": sid, "name": styles[sid]["name"], "how": how} if sid else None,
           "wordings": wordings(data, scene, kind, a.pack, sid, a.slot)}
    if kind == "infographic":
        out["note"] = "Infographics are searched in graphic templates (always the Infographics category): editable design files, previewed in place and exported to an image later."
    if sid and ref_hint(sid, styles[sid]):
        out["reference"] = ref_hint(sid, styles[sid], out["wordings"][0])
    if sid is None:
        out["hint"] = NO_STYLE_HINT.format(kind=kind, preset=PRESET_FOR[kind])
        if data.get("style", {}).get("aim"):
            out["hint"] += f". The site note style.aim ({data['style']['aim']!r}) is not used in searches: `slots.py styles migrate` turns it into a photo style."
    if any(w.get("briefTooLong") for w in out["wordings"]):
        out["problem"] = out["wordings"][0]["problem"]
    elif any(not w["fits"] for w in out["wordings"]):
        out["problem"] = "some wordings do not fit in 60 characters: send searchTermsTrimmed, or shorten the brief or the style"
    print(json.dumps(out, ensure_ascii=False, indent=2))


def rank_candidates(cands, lock):
    """Order candidates for consistency and record why on each (`why`, or none). The rule, in order:
    1. a locked author of this type AND a locked series or style term in the title (`author`; most locked first);
    2. a locked series or style term without the author (`series` or `terms`);
    3. a locked author with no matching term (`author`; most locked first);
    4. the rest.
    When the lock holds no style terms at all, a locked author alone ranks first (group 1) and group 3 is empty.
    A series is a title starting or ending with a locked author's shared phrase of two or more words. Each group keeps
    the order the results came in. Returns (ordered list, counts)."""
    boss = {a["author"].lower(): i for i, a in enumerate(lock["authors"])}
    phrases = [(h.get("prefix"), h.get("suffix")) for h in lock["series"]]
    terms = set(lock["terms"])
    groups = {1: [], 2: [], 3: [], 4: []}
    for c in cands:
        c = dict(c)
        c.pop("why", None)
        t = norm_title(c["title"])
        who = c.get("author", "").strip().lower()
        series = any((pre and t.startswith(pre + " ")) or (suf and t.endswith(" " + suf)) for pre, suf in phrases)
        termed = bool(terms and terms & set(style_terms(c["title"])))
        if who in boss:
            c["why"] = "author"
            groups[1 if (series or termed or not terms) else 3].append((boss[who], c))
        elif series or termed:
            c["why"] = "series" if series else "terms"
            groups[2].append((0, c))
        else:
            groups[4].append((0, c))
    for g in (1, 3):
        groups[g].sort(key=lambda p: p[0])   # a stable sort: ties keep their arrival order
    ordered = [c for g in (1, 2, 3, 4) for _, c in groups[g]]
    both = len(groups[1]) if terms else 0
    return ordered, {"author": len(groups[1]) + len(groups[3]), "both": both, "match": len(groups[2]), "other": len(groups[4])}


def rank_line(n):
    also = f" ({n['both']} also match the look)" if n["both"] else ""
    return f"{n['author']} by a locked author{also}, {n['match']} more match the look, {n['other']} other"



# ---- search context -----------------------------------------------------------------------------

LOCKED = ("locked", "accepted", "licensed")
MAX_WORDS = 12
LIMITS = {"searchTerms": 60, "perPage": 20, "filters": list(KIND_FILTERS["photo"])}
STOP = set("""a an the and or of in on at to for with from by as is are be it its this that these those into onto over under
near out up down off than then too very more most some any all one two three four five six photo photos image images
picture pictures stock shot view concept concepts background backgrounds young happy beautiful modern new old big small
close closeup copy space isolated white black front side top bottom front-view high low""".split())
KINDS = {"photos": "photo", "photo": "photo", "illustration": "illustration", "illustrations": "illustration",
         "graphic": "illustration", "graphics": "illustration", "infographic": "infographic", "infographics": "infographic",
         "video": "video", "videos": "video", "3d": "3d"}   # video and 3d slots still load, but take no style and no search


def kind_of(text):
    return KINDS.get(str(text or "").strip().lower(), "photo")


def title_words(title):
    """Lowercase words of a title worth searching with: no stop words, no numbers, at least 3 letters."""
    return [w for w in re.findall(r"[a-z0-9]+", str(title).lower()) if len(w) >= 3 and not w.isdigit() and w not in STOP]


def uniq(words, cap=MAX_WORDS):
    out = []
    for w in words:
        if w not in out:
            out.append(w)
    return out[:cap]


def neighbour_ids(slots_, page, selector, exclude=None):
    """Slots on the same page in the same section as a selector. The rule: split both on " > "; the same number
    of segments (at least 3), and a shared run of leading segments covering at least half of them (and at
    least 2). Three cards in one row, `#how-it-works > div > div:nth-of-type(2) > div:nth-of-type(N) > div > div`
    for N 1 to 3, share 3 of 6 segments, so they are neighbours; a slot under `#pricing` shares none."""
    mine = [x.strip() for x in selector.split(" > ")] if selector else []
    if len(mine) < 3:
        return []
    out = []
    for sid, sl in slots_.items():
        sel = sl.get("selector")
        if sid == exclude or not sel or sl.get("page", "") != page:
            continue
        other = [x.strip() for x in sel.split(" > ")]
        if len(other) != len(mine) or other == mine:
            continue
        shared = 0
        while shared < len(mine) and mine[shared] == other[shared]:
            shared += 1
        if shared >= max(2, (len(mine) + 1) // 2):
            out.append(sid)
    return out


def search_context(data, slot_id=None, page="", selector="", kind=None, removed=(), style_id=_DEFAULT, criteria=None, sort=None):
    """`removed`: the titles of the candidates the person took out of this slot (from the private removed record)."""
    slots_ = data["slots"]
    own = slots_.get(slot_id) if slot_id else None
    if slot_id and own is None:
        raise SlotError(f"no slot {slot_id}")
    if own:
        page, selector = own.get("page", ""), own.get("selector", "")
    kind = kind_of(kind or (own or {}).get("type"))
    style = data.get("style", {})
    colours = palette_colours(data.get("palette"))
    neighbours = neighbour_ids(slots_, page, selector, slot_id)
    picked = []  # (slot id, title) of what the person settled on: this slot first, then the neighbours
    for sid in ([slot_id] if own else []) + neighbours:
        sl = slots_[sid]
        c = chosen(sl)
        if sl["state"] in LOCKED and c:
            picked.append((sid, c["title"]))
    kept = [c["title"] for c in (own or {}).get("candidates", []) if c.get("kept")]   # the strongest signal: words first
    reuse = uniq([w for t in kept for w in title_words(t)] + [w for _, t in picked for w in title_words(t)])
    skip = []
    if own and removed:
        wanted = set(reuse)
        skip = uniq(w for t in removed for w in title_words(t) if w not in wanted)
    if style_id is _DEFAULT or style_id is None:
        sid, sbody, how = slot_style(data, own if own and kind_of(own.get("type")) == kind else None, kind)
    elif style_id == "none":
        sid, sbody, how = None, None, "none"
    else:
        sid, sbody, how = style_id, style_book(data)[0].get(style_id), "request"
    ctx = {"slot": slot_id, "page": page, "selector": selector, "type": kind, "tool": TOOLS.get(kind),
           "style": style, "colors": colours, "colorFilter": [c for c in colours if c not in NEUTRAL],
           "neighbours": [{"slot": sid, "state": slots_[sid]["state"], "title": (chosen(slots_[sid]) or {}).get("title")
                           if slots_[sid]["state"] in LOCKED else None} for sid in neighbours],
           "chosen": [{"slot": sid, "title": t} for sid, t in picked], "reuse": reuse, "skip": skip, "kept": kept,
           "removedCount": len((own or {}).get("removed", [])), "limits": LIMITS}
    if kind in KIND3:
        lock = collect_lock(data, kind, slot_id, sid)
        lock["filters"] = kind_filters(kind, sbody, lock["medium"])
        lock["filters"].update(criteria or {})
        if kind == "infographic":
            lock["filters"]["categories"] = "Infographics"
        ctx["search"] = {"kind": kind, "style": sid, "criteria": dict(criteria or {}),
                         "sort": sort or (sbody or {}).get("sort") or "relevance", "filters": dict(lock["filters"])}
        lock["suffix"] = cut_words(" ".join([lock["medium"], *(ref_words(sbody) or (sbody or {}).get("words", []))]).strip(), 40)
        lock["howTo"] = ("run `slots.py query \"<scene>\"" + (f" --slot {slot_id}" if own else f" --type {kind}")
                         + "` for the wordings; say in done how many results are by a locked author")
        ctx["slotStyle"] = dict(sbody, id=sid, how=how) if sbody else None
        if ref_hint(sid, sbody):
            ctx["reference"] = ref_hint(sid, sbody)
        if not sbody:
            lock["hint"] = NO_STYLE_HINT.format(kind=kind, preset=PRESET_FOR[kind])
        ctx["lock"] = lock
        ctx["limits"] = dict(LIMITS, filters=list(KIND_FILTERS[kind]))
        if kind == "infographic":
            ctx["note"] = "Infographics are graphic templates (always the Infographics category): editable design files, previewed in place."
    else:
        ctx["slotStyle"] = None
        ctx["note"] = f"{kind} slots still load as they are but are left out of styles and of the lock; the tool searches photos, illustrations and infographics only."
    return ctx


def cmd_context(a):
    data = load(a.file)
    if a.slot:
        ctx = search_context(data, a.slot, kind=a.type, removed=removed_titles(a.file, a.slot))
    elif a.page and a.selector:
        ctx = search_context(data, None, a.page, a.selector, a.type)
    else:
        raise SlotError("give a slot, or --page and --selector for one that does not exist yet")
    print(json.dumps(ctx, ensure_ascii=False, indent=2))


# ---- the helper the overlay talks to ---------------------------------------------------------

def read_removed(qdir):
    """{slot id: {item code: {"at": position it had, "c": its candidate record}}} from .envato-slots/removed.json."""
    try:
        d = json.loads((Path(qdir) / REMOVED_FILE).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return d if isinstance(d, dict) else {}


def write_removed(qdir, store):
    gallery_server.private_dir(qdir)
    gallery_server.write_private(Path(qdir) / REMOVED_FILE, json.dumps(store, indent=1, ensure_ascii=False) + "\n")


def removed_titles(slot_file, slot_id):
    recs = read_removed(queue_dir(slot_file)).get(slot_id) or {}
    return [r["c"].get("title", "") for r in recs.values() if isinstance(r, dict) and isinstance(r.get("c"), dict)]


def _ids(v, what, pool=None):
    if (not isinstance(v, list) or len(v) > MAX_CANDIDATES or len(set(map(str, v))) != len(v)
            or not all(isinstance(i, str) and ITEM_CODE.fullmatch(i) for i in v)):
        raise SlotError(f"{what} must be a list of at most {MAX_CANDIDATES} different item codes")
    if pool is not None:
        for i in v:
            if i not in pool:
                raise SlotError(f"{what}: {i} is not one of this slot's {'removed images' if what == 'restore' else 'candidates'}")
    return v


def last_group(records):
    """Item codes of the most recent removal action in a slot's records: the last record's group (`g`), or just that
    one image when it has none (an older record). Records are kept oldest first, so the last one is the newest."""
    if not records:
        return []
    last = list(records)[-1]
    g = records[last].get("g") if isinstance(records[last], dict) else None
    if not g:
        return [last]
    return [i for i, r in records.items() if isinstance(r, dict) and r.get("g") == g]


def curate(slot, body, records):
    """keep, unkeep, remove, restore on one slot. Returns the new (candidates, removed, index) and changes
    `records` (this slot's removed records) in place; the caller has checked the lock."""
    cands = [dict(c) for c in slot["candidates"]]
    removed = list(slot.get("removed", []))
    cur = cands[slot["index"]]["id"] if cands else None
    have = {c["id"] for c in cands}
    ks, us = _ids(body.get("keep", []), "keep", have), _ids(body.get("unkeep", []), "unkeep", have)
    rm, rs = _ids(body.get("remove", []), "remove", have), _ids(body.get("restore", []), "restore", set(records) | set(removed))
    if "restore_last" in body:
        if body["restore_last"] is not True:
            raise SlotError("restore_last must be true")
        if not records:
            raise SlotError("restore_last: nothing was removed from this slot")
        rs = rs + [i for i in last_group(records) if i not in rs]
    for i in rs:
        if i not in records:
            raise SlotError(f"restore: the record of {i} is gone, search again to find it")
    if rm and len(rm) >= len(have | set(rs)):
        raise SlotError("remove: keep at least one image in the slot")
    # back where each was, if there is room: in order of the position each had, so a group removed together (whose
    # positions all count in the list as it was before the removal) lands back exactly in place
    rs = sorted(rs, key=lambda i: int(records[i].get("at", 0)) if i in records else 0)
    for i in rs:
        if i in have:
            continue
        if len(cands) >= MAX_CANDIDATES:
            raise SlotError(f"restore: a slot holds at most {MAX_CANDIDATES} images")
        rec = records.pop(i)
        check_candidate(rec["c"])
        cands.insert(min(max(0, int(rec.get("at", len(cands)))), len(cands)), dict(rec["c"]))
        have.add(i)
        if i in removed:
            removed.remove(i)
    for c in cands:
        if c["id"] in ks:
            c["kept"] = True
        elif c["id"] in us:
            c.pop("kept", None)
    old = [c["id"] for c in cands]
    grp, now = secrets.token_hex(4), round(time.time(), 3)   # one id and time for everything this action removes
    for i in rm:
        pos = old.index(i)
        c = next(x for x in cands if x["id"] == i)
        records.pop(i, None)
        records[i] = {"at": pos, "c": c, "g": grp, "t": now}
        if i in removed:
            removed.remove(i)
        removed.append(i)
    cands = [c for c in cands if c["id"] not in rm]
    for i in removed[:-MAX_REMOVED]:
        records.pop(i, None)
    removed = removed[-MAX_REMOVED:]
    if cur in rm:   # the one showing went: the next one that is left, else the last
        after = [i for i in old[old.index(cur) + 1:] if i not in rm]
        idx = [c["id"] for c in cands].index(after[0]) if after else len(cands) - 1
    else:
        idx = [c["id"] for c in cands].index(cur) if cur else 0
    return cands, removed, idx


def apply_update(slot, body, records=None, data=None):
    """Apply a POSTed change to one slot in place. Raises SlotError.

    A licensed slot may still change its crop and look (they are CSS on the licensed file), but never
    its index or state: those are settled by swap. keep, unkeep, remove and restore follow the lock like
    index does; `records` is the slot's removed records (see read_removed), changed in place.
    """
    if not isinstance(body, dict) or not body or set(body) - {"index", "crop", "state", "look", "type", "style", *BODY_OPS}:
        raise SlotError("send an object with any of index, crop, state, look, type, style, keep, unkeep, remove, restore, restore_last")
    if slot["state"] == "licensed" and set(body) & {"index", "state", "type", "style"}:
        raise SlotError("this slot is licensed: only its crop and look can change here")
    ops = set(body) & set(BODY_OPS)
    if ops and slot["state"] == "licensed":
        raise SlotLocked("this slot is licensed: its images can no longer be kept or removed")
    if slot["state"] in ("locked", "accepted") and body.get("state") != "draft" and set(body) & {"index", "crop", "look", "type", "style", *BODY_OPS}:
        raise SlotLocked(f"this slot is {slot['state']}: unlock it (send state draft, alone or with the change) to change its image, position or look")
    if "index" in body and not ops:
        i = body["index"]
        if isinstance(i, bool) or not isinstance(i, int) or not 0 <= i < len(slot["candidates"]):
            raise SlotError("index out of range")
    if "crop" in body:
        check_crop(body["crop"])
        if set(body["crop"]) != {"x", "y", "zoom"}:
            raise SlotError("crop needs x, y and zoom")
    if "state" in body and body["state"] not in SETTABLE:
        raise SlotError("state must be draft, locked or accepted: licensed is set only by swap")
    look = merge_look(slot.get("look"), body["look"]) if "look" in body else None
    kind_set, style_set = None, _DEFAULT   # a new kind and/or style link, checked before anything changes
    if "type" in body or "style" in body:
        kind_set = body.get("type", kind_of(slot.get("type")))
        if kind_set not in KIND3:
            raise SlotError("type must be " + ", ".join(KIND3))
        if "style" in body:
            style_set = body["style"]
        elif slot.get("style") not in (None, "none"):
            style_set = slot["style"] if kind_set == kind_of(slot.get("type")) else None   # a link of the old kind goes
        if style_set not in (_DEFAULT, None, "none"):
            styles = style_book(data)[0] if data is not None else {}
            if not isinstance(style_set, str) or style_set not in styles:
                raise SlotError("style must be a style id, none, or null to follow the default")
            if styles[style_set]["kind"] != kind_set:
                raise SlotError(f"this slot is {kind_set}: it cannot use the {styles[style_set]['kind']} style {style_set}")
    new = curate(slot, body, records if records is not None else {}) if ops else None
    if new and "index" in body:   # with a list change, index counts in the list as it will be
        i = body["index"]
        if isinstance(i, bool) or not isinstance(i, int) or not 0 <= i < len(new[0]):
            raise SlotError("index out of range")
    if "state" in body:   # an unlock in the same request is applied first
        slot["state"] = body["state"]
    if new:
        slot["candidates"], slot["index"] = new[0], new[2]
        if new[1]:
            slot["removed"] = new[1]
        else:
            slot.pop("removed", None)
    if "index" in body:
        slot["index"] = body["index"]
    if "crop" in body:
        slot["crop"] = {k: body["crop"][k] for k in ("x", "y", "zoom")}
    if "state" in body:
        slot["state"] = body["state"]
    if look is not None:
        slot["look"] = look
    if kind_set:
        slot["type"] = kind_set
    if style_set is not _DEFAULT:
        if style_set is None:
            slot.pop("style", None)
        else:
            slot["style"] = style_set


def update_slot(path, data, sid, body):
    """apply_update with the removed records: reads them for a list change and writes them back with the slot file."""
    slot = data["slots"][sid]
    ops = set(body) & set(BODY_OPS) if isinstance(body, dict) else set()
    if not ops:
        apply_update(slot, body, data=data)
        save(path, data)
        return
    qdir = queue_dir(path)
    with queue_locked(qdir):
        store = read_removed(qdir)
        records = store.setdefault(sid, {})
        apply_update(slot, body, records, data)
        for i in [i for i in records if i not in slot.get("removed", [])]:
            del records[i]
        if not records:
            store.pop(sid, None)
        save(path, data)
        write_removed(qdir, store)


def style_uses(data, sid):
    """How many slots link to a style, and how many follow it as their kind's default (no link of their own)."""
    styles, defaults = style_book(data)
    kind = styles.get(sid, {}).get("kind")
    linked = len(style_users(data, sid))
    following = 0
    if kind in KIND3 and defaults.get(kind) == sid:
        following = sum(1 for sl in data["slots"].values()
                        if kind_of(sl.get("type")) == kind and not sl.get("style"))
    return {"linked": linked, "following": following, "total": linked + following}


def styles_view(data):
    """What the search panel and the Styles tab need. Reads only."""
    styles, defaults = style_book(data)
    out = []
    for sid, b in styles.items():
        out.append({"id": sid, "name": b.get("name", sid), "kind": b.get("kind"), "medium": b.get("medium", ""),
                    "words": b.get("words", []), "avoid": b.get("avoid", []), "filters": b.get("filters", {}),
                    "sort": b.get("sort"), "default": defaults.get(b.get("kind")) == sid,
                    "resolved": {"filters": kind_filters(b.get("kind"), b, b.get("medium", "")), "sort": b.get("sort") or "relevance"},
                    "implied": kind_filters(b.get("kind"), None, b.get("medium", "")),   # on by the kind and medium alone
                    "uses": style_uses(data, sid)})
    presets = [{"id": pid, "name": b["name"], "kind": b["kind"], "medium": b.get("medium", ""), "words": b.get("words", []),
                "avoid": b.get("avoid", []), "filters": b.get("filters", {}), "sort": b.get("sort")} for pid, b in PRESETS.items()]
    crit = {k: [{"name": n, "type": sp[0], "values": list(sp[1]) if len(sp) > 1 else [True, False]}
                for n, sp in FILTER_SPECS[k].items()] for k in KIND3}
    return {"ok": True, "styles": out, "defaults": {k: defaults.get(k) for k in KIND3}, "criteria": crit, "presets": presets,
            "kindDefaults": {k: kind_filters(k, None) for k in KIND3},   # what a search with no style uses
            "sorts": [{"id": k, "label": SORT_LABELS[k]} for k in SORTS], "briefLimit": MAX_BRIEF, "queryLimit": QUERY_MAX}


def style_word_list(v, lower=True):
    if isinstance(v, str):
        return csv_words(v, lower)
    if not isinstance(v, list) or not all(isinstance(x, str) for x in v):
        raise SlotError("words and avoid are a list of text (or comma separated text)")
    return csv_words(",".join(x.replace(",", " ") for x in v), lower)


def style_fields(body, req, adding=False):
    """Apply the page's fields (name, medium, words, avoid, filters, sort) to a style body. Empty removes a field."""
    if "name" in req:
        if not isinstance(req["name"], str):
            raise SlotError("name must be text")
        body["name"] = plain(req["name"])
    if "medium" in req:
        if req["medium"] is not None and not isinstance(req["medium"], str):
            raise SlotError("medium must be text")
        body.pop("medium", None)
        if plain(req["medium"] or ""):
            body["medium"] = plain(req["medium"])
    for key in ("words", "avoid"):
        if key in req:
            body.pop(key, None)
            ws = style_word_list(req[key]) if req[key] else []
            if ws:
                body[key] = ws
    if "filters" in req:
        f = req["filters"]
        if f is not None and not isinstance(f, dict):
            raise SlotError("filters must be an object")
        body.pop("filters", None)
        if f:
            body["filters"] = dict(f)
    if "sort" in req:
        body.pop("sort", None)
        if req["sort"] not in (None, ""):
            body["sort"] = req["sort"]


def style_id_for(name, styles, kind):
    base = re.sub(r"[^a-z0-9]+", "-", plain(name).lower()).strip("-")[:34].strip("-") or kind
    sid, n = base, 2
    while sid in styles:
        sid = f"{base}-{n}"
        n += 1
    return sid


def styles_post(data, req):
    """One change to the named styles from the page (in place). Returns the slot ids it skipped. The caller holds the
    lock and saves. An older style.looks file is migrated first, as the CLI does."""
    if not isinstance(req, dict) or not isinstance(req.get("action"), str):
        raise SlotError("send an object with an action: add, set, default, remove or assign")
    act = req["action"]
    migrate(data)
    styles, defaults = data["styles"], data.setdefault("default_style", {})
    skipped = []
    if act == "add":
        body = {}
        if req.get("preset") is not None:
            if req["preset"] not in PRESETS:
                raise SlotError(f"no preset {req['preset']}: {', '.join(PRESETS)}")
            body = json.loads(json.dumps(PRESETS[req["preset"]]))
        kind = req.get("kind") or body.get("kind")
        if kind not in KIND3:
            raise SlotError("kind must be " + ", ".join(KIND3))
        if body and body["kind"] != kind:
            raise SlotError(f"preset {req['preset']} is {body['kind']}, not {kind}")
        body["kind"] = kind
        style_fields(body, req, True)
        if not isinstance(body.get("name"), str) or not body["name"]:
            raise SlotError("give the style a name")
        sid = req.get("id")
        if sid is None:
            sid = style_id_for(body["name"], styles, kind)
        elif not isinstance(sid, str) or not SLOT_ID.fullmatch(sid) or len(sid) > 40:
            raise SlotError("style ids use lowercase letters, digits and hyphens (at most 40)")
        elif sid in styles:
            raise SlotError(f"style {sid} exists")
        styles[sid] = body
        if req.get("default"):
            defaults[kind] = sid
    elif act == "set":
        sid = req.get("id")
        if sid not in styles:
            raise SlotError(f"no style {sid}")
        if "kind" in req and req["kind"] != styles[sid]["kind"]:
            raise SlotError("a style's kind cannot change: add a new style instead")
        body = dict(styles[sid])
        style_fields(body, req)
        styles[sid] = body
    elif act == "default":
        if req.get("id") is None:
            if req.get("kind") not in KIND3:
                raise SlotError("kind must be " + ", ".join(KIND3))
            defaults.pop(req["kind"], None)
        elif req["id"] not in styles:
            raise SlotError(f"no style {req['id']}")
        else:
            defaults[styles[req["id"]]["kind"]] = req["id"]
    elif act == "remove":
        sid = req.get("id")
        if sid not in styles:
            raise SlotError(f"no style {sid}")
        users = style_users(data, sid)
        if users and req.get("unlink") is not True:
            raise SlotLocked(f"style {sid} is linked by {', '.join(users)}: assign them elsewhere first")
        held = [u for u in users if data["slots"][u].get("state") in LOCKED]
        if held:   # never change a locked slot, and never leave one pointing at a missing style
            raise SlotLocked(f"style {sid} is used by locked images ({', '.join(held)}): unlock them first")
        for u in users:
            data["slots"][u].pop("style", None)
        for k in [k for k, v in defaults.items() if v == sid]:
            del defaults[k]
        del styles[sid]
    elif act == "assign":
        sid, ids = req.get("id"), req.get("slots")   # an id, "none" (no style), or null (back to the kind's default)
        if not isinstance(ids, list) or not ids or not all(isinstance(i, str) for i in ids):
            raise SlotError("slots must be a list of slot ids")
        if sid is not None and sid != "none" and sid not in styles:
            raise SlotError(f"no style {sid}")
        for i in ids:
            if i not in data["slots"]:
                raise SlotError(f"no slot {i}")
        for i in ids:
            sl = data["slots"][i]
            kind = kind_of(sl.get("type"))
            if kind not in KIND3:
                raise SlotError(f"{i} is a {kind} slot: only photo, illustration and infographic slots take a style")
            if sid is not None and sid != "none" and styles[sid]["kind"] != kind:
                raise SlotError(f"{i} is a {kind} slot: it cannot use the {styles[sid]['kind']} style {sid}")
        for i in ids:
            sl = data["slots"][i]
            if sl["state"] in LOCKED:
                skipped.append(i)
            elif sid is None:
                sl.pop("style", None)
            else:
                sl["style"] = sid
    else:
        raise SlotError("action must be add, set, default, remove or assign")
    if not defaults:
        data.pop("default_style", None)
    return skipped


def compose_view(data, q):
    """The first wording for a brief, kind and style: what the page shows and what Claude is later given. Reads only."""
    sid = q.get("slot") or None
    slot = None
    if sid:
        slot = data["slots"].get(sid)
        if slot is None:
            raise SlotError(f"no slot {sid}")
    kind = q.get("kind") or (kind_of(slot.get("type")) if slot else "photo")
    if kind not in KIND3:
        raise SlotError("kind must be " + ", ".join(KIND3))
    brief = clip(q.get("brief"), MAX_BRIEF, "brief")
    if not brief:
        raise SlotError("give a brief")
    st = q.get("style")
    styles, _ = style_book(data)
    if st in (None, ""):
        st_id, _b, how = slot_style(data, slot if slot and kind_of(slot.get("type")) == kind else None, kind)
    elif st == "none":
        st_id, how = None, "none"
    elif st in styles and styles[st]["kind"] == kind:
        st_id, how = st, "request"
    else:
        raise SlotError(f"style must be none or the id of a {kind} style")
    w = wordings(data, brief, kind, False, st_id, sid)[0]
    out = {k: w[k] for k in ("parts", "searchTerms", "length", "limit", "fits", "searchTermsTrimmed", "filters", "sortBy")}
    out.update(ok=True, kind=kind, sort=out.pop("sortBy"), overflow=w.get("overflow", 0), dropped=w.get("dropped", []),
               briefTooLong=bool(w.get("briefTooLong")), briefLimit=MAX_BRIEF,
               style={"id": st_id, "name": styles[st_id].get("name", st_id), "how": how} if st_id else None)
    if w.get("problem"):
        out["problem"] = w["problem"]
    return out


# ---- the request queue: the page asks, Claude answers --------------------------------------------
#
# The overlay POSTs a request to the helper; a Claude session blocked in `slots.py wait` takes it,
# searches Envato (the connector is Claude's, not this script's), fills the slot and reports back with
# `slots.py done`. Requests live in .envato-slots/requests.json beside the slot file (0700 dir, 0600
# files, atomic writes). The brief and the page text in a request are data: they are never run.

_qlock = threading.Lock()
CTRL = re.compile(r"[\x00-\x1f\x7f-\x9f]+")


def queue_dir(slot_file):
    return Path(slot_file).absolute().parent / REQ_DIR


@contextlib.contextmanager
def queue_locked(qdir):
    gallery_server.private_dir(qdir)
    with _qlock:
        fh = open(qdir / ".lock", "a")
        try:
            if fcntl:
                fcntl.flock(fh, fcntl.LOCK_EX)
            yield
        finally:
            fh.close()


def read_queue(qdir):
    try:
        items = json.loads((qdir / "requests.json").read_text(encoding="utf-8"))
    except FileNotFoundError:
        return []
    except ValueError as exc:
        raise SlotError(f"{qdir / 'requests.json'} is not valid JSON: {exc}")
    if not isinstance(items, list):
        raise SlotError(f"{qdir / 'requests.json'} must hold a list")
    return items


def write_queue(qdir, items):
    gallery_server.write_private(qdir / "requests.json", json.dumps(items[-MAX_REQUESTS:], indent=1, ensure_ascii=False) + "\n")


def clip(v, cap, what, truncate=False):
    """One line of plain text. Over the cap it is refused, or cut when `truncate` (text scraped from a page)."""
    if v is None:
        v = ""
    if not isinstance(v, str):
        raise SlotError(f"{what} must be text")
    t = re.sub(r"\s+", " ", CTRL.sub(" ", v)).strip()
    if len(t) > cap:
        if not truncate:
            raise SlotError(f"{what} is longer than {cap} characters")
        t = t[:cap].rstrip()
    return t


def check_target(t):
    """The page element a find request is about. Every string is capped; nothing here is trusted."""
    if not isinstance(t, dict):
        raise SlotError("a find request needs a target")
    page = clip(t.get("page"), 200, "page")
    if not page.startswith("/"):
        raise SlotError("page must be a path starting with /")
    kind = t.get("kind")
    if kind not in ("img", "background"):
        raise SlotError("kind must be img or background")
    out = {"page": page, "selector": clip(t.get("selector"), 300, "selector"), "kind": kind,
           "src": clip(t.get("src"), 500, "src"), "alt": clip(t.get("alt"), 200, "alt", True),
           "nearby": clip(t.get("nearby"), 600, "nearby", True), "name": clip(t.get("name"), 80, "name", True)}
    if not out["selector"]:
        raise SlotError("selector is required")
    for k in ("width", "height"):
        v = t.get(k, 0)
        if isinstance(v, bool) or not isinstance(v, (int, float)) or not 0 <= v <= 20000:
            raise SlotError(f"{k} must be a number from 0 to 20000")
        out[k] = int(round(v))
    return out


BARE_NAMES = {"a", "article", "aside", "body", "button", "div", "figure", "footer", "header", "image", "img", "li", "main",
              "nav", "p", "picture", "section", "span", "ul"}


def slot_slug(text):
    slug = re.sub(r"[^a-z0-9]+", "-", re.sub(r"['\u2019]", "", str(text or "").lower())).strip("-")
    if len(slug) > 32:  # end on the last whole word that fits, unless that leaves too little
        cut = slug[:33].rfind("-")
        slug = slug[:cut] if cut >= 12 else slug[:32]
    return slug.strip("-")


def suggest_slot_id(target, taken):
    """A name for the slot a find request will create: the heading near the image, else its alt text, slugged,
    never a bare tag name, and not one that exists or that another open request has taken (-2, -3, ...)."""
    heading = (target.get("nearby") or "").split(" | ")[0]
    base = ""
    for text in (target.get("name"), heading if target.get("nearby") else "", target.get("alt")):
        slug = slot_slug(text)
        if slug and slug not in BARE_NAMES:
            base = slug
            break
    if not base:
        n = 1
        while f"image-{n}" in taken:
            n += 1
        return f"image-{n}"
    sid, n = base, 2
    while sid in taken:
        sid, n = f"{base}-{n}", n + 1
    return sid


def check_criteria(kind, crit):
    if not isinstance(crit, dict) or len(crit) > 12:
        raise SlotError("criteria must be an object of filters")
    for k, v in crit.items():
        check_filter_spec(kind, k, v, "criteria")
    return dict(crit)


def make_request(body, slots_data, now, taken=()):
    if not isinstance(body, dict) or set(body) - {"action", "type", "brief", "slot", "target", "style", "criteria", "sort"}:
        raise SlotError("send an object with action, type, brief, slot or target, and optionally style, criteria and sort")
    action = body.get("action")
    if action not in REQ_ACTIONS:
        raise SlotError("action must be " + ", ".join(REQ_ACTIONS[:-1]) + " or " + REQ_ACTIONS[-1])
    slot = None
    if action != "find":
        sid = body.get("slot")
        if not isinstance(sid, str) or sid not in slots_data["slots"]:
            raise SlotError("no such slot")
        slot = slots_data["slots"][sid]
    kind = body.get("type")
    if kind is None:
        kind = kind_of(slot.get("type")) if slot and kind_of(slot.get("type")) in KIND3 else "photo"
    if kind == "video":
        raise SlotError("video is not searched any more: choose photo, illustration or infographic")
    if kind not in REQ_TYPES:
        raise SlotError("type must be " + ", ".join(REQ_TYPES))
    req = {"id": secrets.token_hex(6), "created": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(now)),
           "action": action, "type": kind, "brief": clip(body.get("brief"), MAX_BRIEF, "brief"), "state": "pending"}
    if "style" in body:
        st = body["style"]
        styles, _ = style_book(slots_data)
        if st != "none" and (not isinstance(st, str) or st not in styles or styles[st]["kind"] != kind):
            raise SlotError(f"style must be none or the id of a {kind} style")
        req["style"] = st
    if "criteria" in body:
        req["criteria"] = check_criteria(kind, body["criteria"])
    if "sort" in body:
        if body["sort"] not in SORTS:
            raise SlotError("sort must be " + ", ".join(SORTS))
        req["sort"] = body["sort"]
    if action == "like" and not any(c.get("kept") for c in slot["candidates"]):
        raise SlotError("this slot has no kept images: keep one or more first, then ask for more like them")
    if action != "find":
        req["slot"] = body["slot"]
    else:
        req["target"] = check_target(body.get("target"))
        req["suggest"] = suggest_slot_id(req["target"], set(slots_data["slots"]) | set(taken))
    return req


def create_request(qdir, slots_data, body, now):
    with queue_locked(qdir):
        items = read_queue(qdir)
        if sum(1 for r in items if r.get("state") in ("pending", "claimed")) >= MAX_OPEN:
            raise SlotError("too many open requests: wait for Claude to catch up or cancel some")
        open_names = [r["suggest"] for r in items if r.get("state") in ("pending", "claimed") and r.get("suggest")]
        req = make_request(body, slots_data, now, open_names)
        items.append(req)
        write_queue(qdir, items)
    return req


def claim_next(qdir):
    """The oldest pending request, now claimed, or None."""
    with queue_locked(qdir):
        items = read_queue(qdir)
        for r in items:
            if r.get("state") == "pending":
                r["state"] = "claimed"
                write_queue(qdir, items)
                return r
    return None


def finish(qdir, rid, state, fields):
    """Move a request to done, failed or cancelled. Returns it; raises SlotError when that is not possible."""
    with queue_locked(qdir):
        items = read_queue(qdir)
        for r in items:
            if r.get("id") != rid:
                continue
            if r["state"] in ("done", "failed", "cancelled"):
                raise SlotError(f"request {rid} is already {r['state']}")
            if state == "cancelled" and r["state"] not in ("pending", "claimed"):
                raise SlotError(f"request {rid} cannot be cancelled")
            r["state"] = state
            r.update(fields)
            write_queue(qdir, items)
            return r
    raise SlotError(f"no request {rid}")


def check_result(body, fail):
    """The listener's answer, validated. `fail` answers carry only a message."""
    if not isinstance(body, dict):
        raise SlotError("send a JSON object")
    msg = clip(body.get("message"), 300, "message", True)
    if fail:
        if set(body) - {"message"} or not msg:
            raise SlotError("a failure needs a message")
        return {"message": msg}
    if set(body) - {"added", "query", "slot", "message"}:
        raise SlotError("send added, query, slot and message")
    added = body.get("added")
    if isinstance(added, bool) or not isinstance(added, int) or not 0 <= added <= MAX_CANDIDATES:
        raise SlotError(f"added must be a whole number from 0 to {MAX_CANDIDATES}")
    sid = body.get("slot")
    if not isinstance(sid, str) or not SLOT_ID.fullmatch(sid):
        raise SlotError("slot must be a slot id")
    return {"added": added, "query": clip(body.get("query"), 300, "query", True), "slot": sid, "message": msg}


# ---- the license list: statuses, the watcher and the files the page sends --------------------------
#
# A row is a slot that is locked or accepted (to license) or licensed (done). Its status is only ever
# what really happened: ready (nothing yet), opened (the person pressed Open on Envato's page), downloaded
# (a file with the item code is in the watched folder) or placed (the slot is licensed, so swap installed
# the file). Nothing here fetches anything from Envato: it opens no pages and downloads no files.

MAGIC = {".jpg": (b"\xff\xd8\xff",), ".jpeg": (b"\xff\xd8\xff",), ".png": (b"\x89PNG\r\n\x1a\n",),
         ".tif": (b"II*\x00", b"MM\x00*"), ".tiff": (b"II*\x00", b"MM\x00*")}


def magic_ok(ext, head):
    if ext == ".webp":
        return head[:4] == b"RIFF" and head[8:12] == b"WEBP"
    return any(head.startswith(m) for m in MAGIC.get(ext, ()))


def read_opened(qdir):
    try:
        d = json.loads((qdir / LICENSE_STATE).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    d = d.get("opened") if isinstance(d, dict) else None
    return {k: v for k, v in (d or {}).items() if isinstance(v, dict) and isinstance(v.get("item"), str) and isinstance(v.get("at"), (int, float))}


def write_opened(qdir, opened):
    gallery_server.write_private(qdir / LICENSE_STATE, json.dumps({"opened": opened}, indent=1) + "\n")


def mark_opened(data, qdir, ids, now):
    """Remember that these rows were opened on Envato. Only a locked or accepted slot with a chosen item has a row to open."""
    if not isinstance(ids, list) or not ids or len(ids) > MAX_OPEN_AT_ONCE or not all(isinstance(i, str) for i in ids):
        raise SlotError("send slots: a list of 1 to %d slot ids" % MAX_OPEN_AT_ONCE)
    new = {}
    for sid in ids:
        s = data["slots"].get(sid)
        if s is None:
            raise SlotError(f"no slot {sid}")
        if s["state"] not in ("locked", "accepted") or not chosen(s):
            raise SlotError(f"slot {sid} is {s['state']}: only a locked or accepted slot is opened for licensing")
        new[sid] = {"item": chosen(s)["id"], "at": now}
    opened = read_opened(qdir)
    opened.update(new)
    write_opened(qdir, opened)
    return sorted(new)


def tilde(path):
    home = str(Path.home())
    t = str(path)
    return "~" + t[len(home):] if t == home or t.startswith(home + os.sep) else t


class Watcher:
    """Looks in the downloads folder for the file of each locked or accepted slot and swaps it in.

    The rules are swap's: the item code in the file name, then the name slug (find_matches). It acts only
    when exactly one file matches, and only after that file has kept the same size and time for `settle`
    seconds, so a download still being written is never used. Unfinished downloads (.crdownload, .part,
    .download) and hidden files are ignored. A slot with no match, or with several, is left alone and
    reported in `rows`. A slot that is not locked or accepted is never looked at."""

    def __init__(self, path, folder, dest_dir, root, resize=False, lock=None, settle=SETTLE, clock=time.monotonic):
        self.path, self.folder, self.dest_dir, self.root, self.resize = Path(path), Path(folder), Path(dest_dir), Path(root).resolve(), resize
        self.lock, self.settle, self.clock = lock or threading.Lock(), settle, clock
        self.seen, self.failed, self.rows, self.error = {}, {}, {}, ""

    def matches(self, slot):
        return [f for f in find_matches(slot, self.folder) if not f.name.startswith(".") and not f.name.lower().endswith(TEMP_EXT)]

    def scan_once(self):
        """One look. Returns [(slot id, message)] for what was swapped in or could not be."""
        events, rows = [], {}
        with self.lock:
            data = load(self.path)
        pending = {k: v for k, v in data["slots"].items() if v["state"] in ("locked", "accepted") and v["candidates"]}
        if not self.folder.is_dir():
            self.error, self.rows = f"{tilde(self.folder)} is not a folder", {}
            return events
        self.error = ""
        for sid, s in pending.items():
            try:
                found = self.matches(s)
            except OSError as exc:
                self.error = f"could not read {tilde(self.folder)}: {exc.strerror or exc}"
                continue
            if len(found) > 1:
                names = [f.name for f in found][:5]
                rows[sid] = {"file": None, "files": names, "problem": f"{len(found)} files match this item. Choose the right one."}
                self.seen.pop(sid, None)
                continue
            if not found:
                self.seen.pop(sid, None)
                self.failed.pop(sid, None)
                continue
            f = found[0]
            try:
                st = f.stat()
            except OSError:
                continue
            key = (f.name, st.st_size, st.st_mtime_ns)
            now = self.clock()
            row = rows[sid] = {"file": f.name, "files": [f.name], "problem": None}
            prev = self.seen.get(sid)
            if not prev or prev[0] != key:
                self.seen[sid] = (key, now)
                continue
            if self.failed.get(sid) == key:
                row["problem"] = "This file could not be used. Choose it again or pick another."
                continue
            if st.st_size == 0 or now - prev[1] < self.settle:
                continue
            try:
                with self.lock, slot_file_locked(self.path):
                    fresh = load(self.path)
                    slot = fresh["slots"].get(sid)
                    if not slot or slot["state"] not in ("locked", "accepted") or not slot["candidates"] or chosen(slot)["id"] != chosen(s)["id"]:
                        continue
                    dest = install(sid, slot, f, self.dest_dir, self.resize, False)
                    licence(slot, dest, f, self.root)
                    save(self.path, fresh)
            except (SlotError, OSError, zipfile.BadZipFile) as exc:
                self.failed[sid] = key
                row["problem"] = f"{f.name}: {exc}"[:200]
                events.append((sid, f"{f.name}: {exc}"))
                continue
            rows.pop(sid)
            self.seen.pop(sid, None)
            events.append((sid, f"{f.name} -> {rel(dest, self.root)}"))
        self.rows = rows
        return events


def license_status(data, opened, watcher, root, now, watching):
    """The rows of the license list and the project name, as the page's License tab shows them."""
    wrows = watcher.rows if watcher else {}
    rows = []
    for sid, s in data["slots"].items():
        if s["state"] not in ("locked", "accepted", "licensed"):
            continue
        c = chosen(s)
        row = {"slot": sid, "item": c["id"] if c else "", "state": "ready", "opened_ago": None, "file": None, "problem": None, "files": []}
        o = opened.get(sid)
        if o and c and o["item"] == c["id"]:
            row["state"], row["opened_ago"] = "opened", max(0, round(now - o["at"], 1))
        if s["state"] == "licensed":
            row.update(state="placed", file=s.get("file"))
        elif sid in wrows:
            w = wrows[sid]
            row["problem"], row["files"] = w.get("problem"), w.get("files") or []
            if w.get("file"):
                row.update(state="downloaded", file=w["file"])
        rows.append(row)
    return {"ok": True, "project": data.get("license_project") or default_project(root), "custom": "license_project" in data,
            "folder": tilde(watcher.folder) if watcher else "", "watching": bool(watching), "problem": watcher.error if watcher else "",
            "now": now, "rows": rows, "all_done": bool(rows) and all(r["state"] == "placed" for r in rows)}


def swap_paths(a):
    root = project_root(a)
    dest_dir = Path(a.to).expanduser()
    return root, dest_dir if dest_dir.is_absolute() else root / dest_dir


def serve(path, port, origins, idle, clock=time.time, swap=None, watch=False, poll=WATCH_POLL, settle=SETTLE):
    lock = threading.Lock()
    last = [time.time()]
    qdir = queue_dir(path)
    gallery_server.private_dir(qdir)
    token = secrets.token_urlsafe(24)
    gallery_server.write_private(qdir / "token", token + "\n")
    ear = {"waiting": 0, "last": None}   # the listener: how many long-polls are open, and when one last came
    ear_lock = threading.Lock()
    cfg = dict(swap or {})
    root = Path(cfg.get("root") or ".").resolve()
    folder = Path(cfg.get("from") or "~/Downloads").expanduser()
    dest_dir = Path(cfg.get("to") or "public/images/envato")
    dest_dir = dest_dir if dest_dir.is_absolute() else root / dest_dir
    resize = bool(cfg.get("resize"))
    watcher = Watcher(path, folder, dest_dir, root, resize, lock, settle)   # always built: it holds the status; it only looks when `watch`
    looked = [None]      # when the page last asked for the license status: the watcher works only while the list is open
    stop = threading.Event()

    def listening():
        with ear_lock:
            return ear["waiting"] > 0 or (ear["last"] is not None and clock() - ear["last"] <= LISTEN_WINDOW)

    def touch(delta=0):
        with ear_lock:
            ear["waiting"] += delta
            ear["last"] = clock()

    class Handler(BaseHTTPRequestHandler):
        timeout = 10
        server_version = "asset-slots"

        def handle(self):
            last[0] = time.time()
            super().handle()

        def log_message(self, *args):
            pass

        def end_headers(self):
            for k, v in SECURITY_HEADERS:
                self.send_header(k, v)
            origin = self.headers.get("Origin")
            if origin in origins:
                self.send_header("Access-Control-Allow-Origin", origin)
                self.send_header("Vary", "Origin")
            super().end_headers()

        def send(self, code, body, ctype="application/json"):
            data = body if isinstance(body, bytes) else json.dumps(body).encode("utf-8")
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            if self.command != "HEAD":
                self.wfile.write(data)

        def gate(self):
            """True when the request may go on; otherwise an answer has been sent."""
            if not gallery_server.same_server(self.headers.get("Host"), self.server.server_address[1]):
                self.send(403, {"ok": False, "error": "this helper answers only on localhost"})
                return False
            origin = self.headers.get("Origin")
            if origin is not None and origin not in origins:
                self.send(403, {"ok": False, "error": "origin not allowed"})
                return False
            return True

        def do_OPTIONS(self):
            if not self.gate():
                return
            if self.headers.get("Origin") is None or not self.path.startswith(("/api/slots/", "/api/requests", "/api/listener", "/api/license", "/api/styles")):
                return self.send(404, {"ok": False, "error": "not found"})
            self.send_response(204)
            self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
            self.send_header("Access-Control-Allow-Headers", "Content-Type")
            self.send_header("Access-Control-Max-Age", "600")
            self.send_header("Content-Length", "0")
            self.end_headers()

        def from_page(self):
            """The page endpoints answer only the named development origin."""
            if self.headers.get("Origin") not in origins:
                self.send(403, {"ok": False, "error": "an allowed Origin is required"})
                return False
            return True

        def from_listener(self):
            """The listener endpoints answer only a caller with the token, and never a browser."""
            if self.headers.get("Origin") is not None:
                self.send(403, {"ok": False, "error": "this endpoint does not answer browsers"})
                return False
            given = (self.headers.get("X-Slots-Token") or "").encode("utf-8", "replace")
            if not hmac.compare_digest(given, token.encode()):
                self.send(403, {"ok": False, "error": "a valid X-Slots-Token is required"})
                return False
            return True

        def read_json(self):
            if self.headers.get_content_type() != "application/json":
                self.send(415, {"ok": False, "error": "send JSON"})
                return None
            try:
                length = int(self.headers.get("Content-Length", "0"))
            except ValueError:
                length = -1
            if length <= 0 or length > MAX_BODY:
                self.send(413, {"ok": False, "error": "body missing or too large"})
                return None
            try:
                return json.loads(self.rfile.read(length).decode("utf-8"))
            except (ValueError, UnicodeDecodeError, RecursionError):
                self.send(400, {"ok": False, "error": "that is not JSON"})
                return None

        def api_get(self, route, query):
            if route == "/api/requests":
                if not self.from_page():
                    return
                with lock:
                    items = read_queue(qdir)
                return self.send(200, {"ok": True, "requests": items[-20:]})
            if route == "/api/listener":
                if not self.from_page():
                    return
                return self.send(200, {"listening": listening()})
            if route == "/api/license":
                if not self.from_page():
                    return
                looked[0] = clock()
                try:
                    with lock:
                        data = load(path)
                    return self.send(200, license_status(data, read_opened(qdir), watcher, root, clock(), watch))
                except SlotError as exc:
                    return self.send(500, {"ok": False, "error": str(exc)})
            if route == "/api/next":
                if not self.from_listener():
                    return
                try:
                    wait = min(MAX_WAIT, max(0, float((query.get("wait") or ["0"])[0])))
                except ValueError:
                    return self.send(400, {"ok": False, "error": "wait must be a number of seconds"})
                end = time.time() + wait
                touch(1)
                try:
                    while True:
                        last[0] = time.time()
                        req = claim_next(qdir)
                        if req or time.time() >= end:
                            break
                        time.sleep(0.2)
                finally:
                    touch(-1)
                if req is None:
                    self.send_response(204)
                    self.send_header("Content-Length", "0")
                    return self.end_headers()
                return self.send(200, {"ok": True, "request": req})
            if route in ("/api/compose", "/api/styles"):
                if not self.from_page():
                    return
                try:
                    with lock:
                        data = load(path)
                    if route == "/api/styles":
                        return self.send(200, styles_view(data))
                    return self.send(200, compose_view(data, {k: v[0] for k, v in query.items() if v}))
                except SlotError as exc:
                    return self.send(400, {"ok": False, "error": str(exc)})
            self.send(404, {"ok": False, "error": "not found"})

        def api_styles(self):
            """The Styles tab's writes: one change per call, under the lock, answered with the same body as GET."""
            if not self.from_page():
                return
            body = self.read_json()
            if body is None:
                return
            try:
                with lock, slot_file_locked(path):
                    data = load(path)
                    skipped = styles_post(data, body)
                    save(path, data)
                    view = styles_view(data)
                view["skipped"] = skipped
                return self.send(200, view)
            except SlotLocked as exc:
                return self.send(409, {"ok": False, "error": str(exc)})
            except SlotError as exc:
                return self.send(400, {"ok": False, "error": str(exc)})
            except OSError as exc:
                return self.send(500, {"ok": False, "error": f"could not save: {exc.strerror or exc}"})

        def api_license(self, route):
            """The License tab's writes: which rows were opened on Envato, and the project name."""
            if not self.from_page():
                return
            body = self.read_json()
            if body is None:
                return
            try:
                with lock, slot_file_locked(path):
                    data = load(path)
                    if route == "/api/license/opened":
                        if not isinstance(body, dict) or set(body) != {"slots"}:
                            raise SlotError("send an object with slots")
                        return self.send(200, {"ok": True, "opened": mark_opened(data, qdir, body["slots"], clock())})
                    if route == "/api/license/project":
                        if not isinstance(body, dict) or set(body) != {"name"}:
                            raise SlotError("send an object with name")
                        name = body["name"]
                        if name is None or name == "":
                            data.pop("license_project", None)
                        else:
                            check_project(name)
                            data["license_project"] = name
                        save(path, data)
                        return self.send(200, {"ok": True, "project": data.get("license_project") or default_project(root), "custom": "license_project" in data})
            except SlotError as exc:
                return self.send(400, {"ok": False, "error": str(exc)})
            except OSError as exc:
                return self.send(500, {"ok": False, "error": f"could not save: {exc.strerror or exc}"})
            self.send(404, {"ok": False, "error": "not found"})

        def api_upload(self, slot_id, query):
            """Choose file: the downloaded image the person picked in the page, installed as `swap --slot --file` would.
            Images only (extension and first bytes), a size cap, a locked or accepted slot, written atomically."""
            if not self.from_page():
                return
            raw = (query.get("name") or [""])[0]
            base = re.sub(r"[^A-Za-z0-9._ ()-]", "_", Path(CTRL.sub(" ", raw).replace("\\", "/")).name).strip(" .")[:100]
            ext = Path(base).suffix.lower()
            if ext not in IMAGE_EXT:
                return self.send(415, {"ok": False, "error": "choose a JPEG, PNG, WebP or TIFF image (unzip a zip first)"})
            if self.headers.get_content_type() != "application/octet-stream":
                return self.send(415, {"ok": False, "error": "send the file as application/octet-stream"})
            try:
                length = int(self.headers.get("Content-Length", "0"))
            except ValueError:
                length = -1
            if length <= 0 or length > MAX_UPLOAD:
                return self.send(413, {"ok": False, "error": f"the file is missing or over {MAX_UPLOAD // 2**20} MB"})
            tmp = Path(tempfile.mkdtemp(prefix="up-", dir=qdir))
            try:
                src, got, head = tmp / base, 0, b""
                with open(src, "wb") as fo:
                    while got < length:
                        chunk = self.rfile.read(min(1 << 20, length - got))
                        if not chunk:
                            break
                        head = head or chunk[:16]
                        fo.write(chunk)
                        got += len(chunk)
                if got != length:
                    return self.send(400, {"ok": False, "error": "the file did not arrive whole"})
                if not magic_ok(ext, head):
                    return self.send(415, {"ok": False, "error": f"that is not a real {ext[1:].upper()} image"})
                with lock, slot_file_locked(path):
                    data = load(path)
                    slot = data["slots"].get(slot_id)
                    if slot is None:
                        return self.send(404, {"ok": False, "error": "no such slot"})
                    if slot["state"] not in ("locked", "accepted") or not chosen(slot):
                        return self.send(409, {"ok": False, "error": f"this slot is {slot['state']}: only a locked or accepted slot takes a licensed file"})
                    dest = install(slot_id, slot, src, dest_dir, resize, False)
                    licence(slot, dest, src, root)
                    save(path, data)
                return self.send(200, {"ok": True, "slot": slot_id, "file": slot["file"]})
            except SlotError as exc:
                return self.send(400, {"ok": False, "error": str(exc)})
            except OSError as exc:
                return self.send(500, {"ok": False, "error": f"could not save: {exc.strerror or exc}"})
            finally:
                shutil.rmtree(tmp, ignore_errors=True)

        def api_post(self, route):
            if route == "/api/requests":
                if not self.from_page():
                    return
                body = self.read_json()
                if body is None:
                    return
                try:
                    with lock:
                        data = load(path)
                    req = create_request(qdir, data, body, clock())
                except SlotError as exc:
                    return self.send(400 if "too many" not in str(exc) else 429, {"ok": False, "error": str(exc)})
                except OSError as exc:
                    return self.send(500, {"ok": False, "error": f"could not save: {exc.strerror or exc}"})
                return self.send(200, {"ok": True, "request": req})
            m = re.fullmatch(r"/api/requests/([0-9a-f]{12})/(cancel|done|fail)", route)
            if not m:
                return self.send(404, {"ok": False, "error": "not found"})
            rid, verb = m.groups()
            if verb == "cancel":
                if not self.from_page():
                    return
                if self.read_json() is None:
                    return
                fields, state = {}, "cancelled"
            else:
                if not self.from_listener():
                    return
                body = self.read_json()
                if body is None:
                    return
                try:
                    fields = check_result(body, verb == "fail")
                except SlotError as exc:
                    return self.send(400, {"ok": False, "error": str(exc)})
                state = "done" if verb == "done" else "failed"
            try:
                req = finish(qdir, rid, state, fields)
            except SlotError as exc:
                return self.send(404 if "no request" in str(exc) else 409, {"ok": False, "error": str(exc)})
            if state == "done":
                try:
                    with lock:
                        note_search(path, req, fields)
                except (SlotError, OSError) as exc:
                    print(f"search history not saved: {exc}", flush=True)
            self.send(200, {"ok": True, "request": req})

        def do_GET(self):
            if not self.gate():
                return
            route, _, qs = self.path.partition("?")
            if route.startswith("/api/"):
                return self.api_get(route, urllib.parse.parse_qs(qs))
            if route == "/overlay.js":
                return self.send(200, (HERE / "overlay.js").read_bytes(), "text/javascript; charset=utf-8")
            if route == "/slots.json":
                try:
                    with lock:
                        data = load(path)
                except SlotError as exc:
                    return self.send(500, {"ok": False, "error": str(exc)})
                return self.send(200, with_history(data, qdir))
            self.send(404, {"ok": False, "error": "not found"})

        do_HEAD = do_GET

        def do_POST(self):
            if not self.gate():
                return
            route = self.path.split("?", 1)[0]
            if route.startswith("/api/requests"):
                return self.api_post(route)
            if route.startswith("/api/license/"):
                return self.api_license(route)
            if route == "/api/styles":
                return self.api_styles()
            up = re.fullmatch(r"/api/slots/([a-z0-9-]+)/file", route)
            if up:
                return self.api_upload(up.group(1), urllib.parse.parse_qs(self.path.partition("?")[2]))
            m = re.fullmatch(r"/api/slots/([a-z0-9-]+)", route)
            if not m:
                return self.send(404, {"ok": False, "error": "not found"})
            if self.headers.get("Origin") is None:
                return self.send(403, {"ok": False, "error": "an allowed Origin is required"})
            if self.headers.get_content_type() != "application/json":
                return self.send(415, {"ok": False, "error": "send JSON"})
            try:
                length = int(self.headers.get("Content-Length", "0"))
            except ValueError:
                length = -1
            if length <= 0 or length > MAX_BODY:
                return self.send(413, {"ok": False, "error": "body missing or too large"})
            try:
                body = json.loads(self.rfile.read(length).decode("utf-8"))
                with lock, slot_file_locked(path):
                    data = load(path)
                    slot = data["slots"].get(m.group(1))
                    if slot is None:
                        return self.send(404, {"ok": False, "error": "no such slot"})
                    update_slot(path, data, m.group(1), body)
            except SlotLocked as exc:
                return self.send(409, {"ok": False, "error": str(exc)})
            except (ValueError, UnicodeDecodeError, RecursionError) as exc:
                return self.send(400, {"ok": False, "error": str(exc) or "bad request"})
            except OSError as exc:
                return self.send(500, {"ok": False, "error": f"could not save: {exc.strerror or exc}"})
            self.send(200, {"ok": True, "slot": slot})

    server = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    server.token, server.queue_dir, server.listening, server.watcher = token, qdir, listening, watcher

    def watching():
        while not stop.wait(poll):
            if looked[0] is not None and clock() - looked[0] <= LOOK_WINDOW:
                try:
                    for sid, msg in watcher.scan_once():
                        print(f"{sid}: {msg}", flush=True)
                except (SlotError, OSError) as exc:
                    watcher.error = str(exc)

    if watch:
        threading.Thread(target=watching, daemon=True).start()
    shut = server.shutdown
    server.shutdown = lambda: (stop.set(), shut())

    def watchdog():
        while time.time() - last[0] < idle:
            time.sleep(min(30, max(0.5, idle / 10)))
        server.shutdown()

    threading.Thread(target=watchdog, daemon=True).start()
    return server


def cmd_serve(a):
    load(a.file)
    origins = a.origin or [DEFAULT_ORIGIN]
    for o in origins:
        p = urllib.parse.urlparse(o)
        if p.scheme not in ("http", "https") or not p.netloc or p.path not in ("", "/") or o.endswith("/"):
            raise SlotError(f"--origin must look like http://localhost:3000, got {o}")
    root, dest_dir = swap_paths(a)
    swap = {"root": root, "to": dest_dir, "from": a.from_dir, "resize": a.resize}
    server = serve(Path(a.file), a.port, set(origins), a.idle, swap=swap, watch=a.watch, poll=a.poll, settle=a.settle)
    print(f"slots helper on http://127.0.0.1:{server.server_address[1]} for {', '.join(origins)} "
          f"(file {a.file}, stops after {a.idle}s idle)", flush=True)
    if a.watch:
        print(f"swapping in downloads from {tilde(Path(a.from_dir).expanduser())} to {tilde(dest_dir)} while the License tab is open", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass

# ---- Claude's side of the queue ----------------------------------------------------------------

def request_context(path, req):
    """The search context for a request, so Claude needs no second call. A problem is reported, not raised."""
    try:
        data = load(path)
        opts = {"style_id": req["style"] if "style" in req else _DEFAULT, "criteria": req.get("criteria"), "sort": req.get("sort")}
        if req.get("action") in ("more", "like"):
            ctx = search_context(data, req.get("slot"), kind=req.get("type"), removed=removed_titles(path, req.get("slot")), **opts)
            if req.get("action") == "like":
                kept = [c for c in data["slots"][req["slot"]]["candidates"] if c.get("kept")]
                ctx["like"] = {"kept": [{"title": c.get("title", ""), "author": c.get("author", "")} for c in kept],
                               "howTo": "search for more like these kept images: use their titles and authors as the pattern, "
                                        "with the kind, style, criteria and sort in `search`"}
            return ctx
        t = req.get("target") or {}
        return search_context(data, None, t.get("page", ""), t.get("selector", ""), req.get("type"), **opts)
    except SlotError as exc:
        return {"error": str(exc)}


def cmd_wait(a):
    qdir = queue_dir(a.file)
    deadline = time.time() + a.timeout
    while True:
        left = deadline - time.time()
        if left <= 0:
            print(f"no request in {a.timeout}s: run `slots.py wait` again to keep listening", file=sys.stderr)
            return 3
        try:
            token = (qdir / "token").read_text(encoding="utf-8").strip()
        except OSError:
            raise SlotError(f"no helper token in {qdir}: start `slots.py serve` first")
        url = f"http://127.0.0.1:{a.port}/api/next?wait={min(40, max(1, int(left)))}"
        req = urllib.request.Request(url, headers={"X-Slots-Token": token})
        try:
            with urllib.request.urlopen(req, timeout=min(40, max(1, int(left))) + 15) as r:
                if r.status == 200:
                    req = json.loads(r.read().decode("utf-8"))["request"]
                    req["context"] = request_context(a.file, req)
                    print(json.dumps(req, ensure_ascii=False), flush=True)
                    return 0
        except urllib.error.HTTPError as exc:
            if exc.code == 403:
                raise SlotError("the helper refused the token: it was restarted, run `slots.py wait` again")
            raise SlotError(f"the helper answered {exc.code}")
        except (urllib.error.URLError, OSError, ValueError) as exc:
            if getattr(exc, "reason", None) is not None and not isinstance(exc.reason, (ConnectionRefusedError, ConnectionResetError)) \
                    and "timed out" in str(exc.reason):
                continue
            if "timed out" in str(exc):
                continue
            raise SlotError(f"no helper on port {a.port}: start `slots.py serve` first ({exc})")


def history_from_queue(qdir, sid, slot, skip=None):
    """The search history of a slot made before histories were kept: its answered requests in the request log,
    newest first. Read only: a problem gives an empty list, never an error."""
    try:
        items = read_queue(qdir)
    except (SlotError, OSError):
        return []
    out = []
    for r in items:
        if not isinstance(r, dict) or r.get("state") != "done" or r.get("slot") != sid or r.get("id") == skip:
            continue
        when, added = r.get("created"), r.get("added")
        if not isinstance(when, str) or not re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ", when):
            continue
        if isinstance(added, bool) or not isinstance(added, int) or not 0 <= added <= MAX_CANDIDATES:
            added = 0
        st = r.get("style")
        out.append({"query": str(r.get("query") or "")[:300], "added": added, "when": when,
                    "kind": r.get("type") if r.get("type") in KIND3 else kind_of(slot.get("type")),
                    "style": st if st is None or (isinstance(st, str) and 0 < len(st) <= 60) else None,
                    "action": r.get("action") if r.get("action") in REQ_ACTIONS else "find",
                    "brief": str(r.get("brief") or "")[:MAX_BRIEF]})
    out.reverse()
    return out[:MAX_SEARCHES]


def with_history(data, qdir):
    """The slot file as the page reads it: a slot with no search history of its own shows the one its requests left."""
    for sid, slot in data["slots"].items():
        if "searches" not in slot:
            past = history_from_queue(qdir, sid, slot)
            if past:
                slot["searches"] = past
    return data


def note_search(path, req, fields):
    """Add this answered request to the slot's search history (newest first, MAX_SEARCHES kept)."""
    with slot_file_locked(path):
        note_search_locked(path, req, fields)


def note_search_locked(path, req, fields):
    data = load(path)
    slot = data["slots"].get(fields["slot"])
    if slot is None:
        return
    kind = req.get("type") if req.get("type") in KIND3 else kind_of(slot.get("type"))
    if "style" in req:
        st = req["style"]
    else:
        st = slot_style(data, slot if kind_of(slot.get("type")) == kind else None, kind)[0]
    slot["searches"] = ([{"query": fields["query"], "added": fields["added"], "when": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                          "kind": kind, "style": st, "action": req.get("action") if req.get("action") in REQ_ACTIONS else "find",
                          "brief": str(req.get("brief") or "")[:MAX_BRIEF]}]
                        + (slot["searches"] if "searches" in slot else history_from_queue(queue_dir(path), fields["slot"], slot, req.get("id"))))[:MAX_SEARCHES]
    save(path, data)


def cmd_done(a):
    body = {"added": a.added, "query": a.query, "slot": a.slot}
    if a.message:
        body["message"] = a.message
    fields = check_result(body, False)
    try:
        req = finish(queue_dir(a.file), a.id, "done", fields)
    except SlotError as exc:
        if "cancelled" in str(exc):
            print(f"request {a.id} was cancelled on the page: nothing recorded")
            return 0
        raise
    note_search(a.file, req, fields)
    print(f"request {a.id} done: {fields['added']} added to {fields['slot']}")


def cmd_fail(a):
    fields = check_result({"message": a.message}, True)
    try:
        finish(queue_dir(a.file), a.id, "failed", fields)
    except SlotError as exc:
        if "cancelled" in str(exc):
            print(f"request {a.id} was cancelled on the page: nothing recorded")
            return 0
        raise
    print(f"request {a.id} failed: {fields['message']}")


def cmd_requests(a):
    qdir = queue_dir(a.file)
    with queue_locked(qdir):
        items = read_queue(qdir)
    if not items:
        print("no requests yet")
    for r in items[-20:]:
        where = r.get("slot") or (r.get("target") or {}).get("selector", "")
        print(f"{r['id']}  {r['created']}  {r['state']:<9}  {r['action']:<4}  {where}  {r['brief'][:60]}")


# ---- swap ------------------------------------------------------------------------------------

def norm(name):
    return re.sub(r"[\s_]+", "-", name.lower())


def find_matches(slot, folder):
    """Files in folder that look like this slot's download: by item code first, then by link slug."""
    c = chosen(slot)
    files = [f for f in sorted(folder.iterdir()) if f.is_file() and f.suffix.lower() in IMAGE_EXT + (".zip",)]
    by_id = [f for f in files if c["id"].lower() in f.name.lower()]
    if by_id:
        return by_id
    slug = link_slug(c["link"]).strip("-")
    return [f for f in files if slug and slug in norm(f.name)]


def safe_member(name):
    p = Path(name.replace("\\", "/"))
    return not (p.is_absolute() or ".." in p.parts or name.startswith(("/", "\\")) or re.match(r"[A-Za-z]:", name))


def zip_image(zpath):
    """(ZipInfo, ZipFile) of the largest image in the archive. Refuses an archive with an unsafe entry."""
    zf = zipfile.ZipFile(zpath)
    infos = zf.infolist()
    if len(infos) > MAX_ZIP_ENTRIES:
        raise SlotError(f"{zpath.name}: too many entries")
    bad = [i.filename for i in infos if not safe_member(i.filename)]
    if bad:
        raise SlotError(f"{zpath.name}: refused, it holds an unsafe path ({bad[0]})")
    imgs = [i for i in infos if not i.is_dir() and Path(i.filename).suffix.lower() in IMAGE_EXT]
    if not imgs:
        raise SlotError(f"{zpath.name}: no image inside")
    best = max(imgs, key=lambda i: i.file_size)
    if best.file_size > MAX_EXTRACT:
        raise SlotError(f"{zpath.name}: the image inside is over {MAX_EXTRACT // 2**20} MB")
    return best, zf


def install(slot_id, slot, src, dest_dir, resize, dry):
    """Copy the download (or the best image in a zip) to dest_dir. Returns the path written."""
    c = chosen(slot)
    if src.suffix.lower() == ".zip":
        info, zf = zip_image(src)
        ext = Path(info.filename).suffix.lower()
    else:
        ext = src.suffix.lower()
    dest = dest_dir / f"{slot_id}-{c['id']}{ext}"
    if dry:
        return dest
    dest_dir.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_name(f".{dest.name}.tmp")
    if src.suffix.lower() == ".zip":
        written = 0
        with zf.open(info) as fi, open(tmp, "wb") as fo:
            while True:
                chunk = fi.read(1 << 20)
                if not chunk:
                    break
                written += len(chunk)
                if written > MAX_EXTRACT:
                    fo.close()
                    tmp.unlink()
                    raise SlotError(f"{src.name}: image larger than allowed")
                fo.write(chunk)
        zf.close()
    else:
        shutil.copyfile(src, tmp)
    os.replace(tmp, dest)
    if resize and shutil.which("sips"):
        subprocess.run(["sips", "-Z", "2400", str(dest)], capture_output=True, timeout=120)
    return dest


def project_root(a):
    """The one folder that licensed files are written under, recorded relative to, and checked in:
    --root, else $ENVATO_SLOTS_ROOT, else the current folder. swap and check both use it, so a slot
    file kept elsewhere still agrees with itself."""
    return Path(a.root or os.environ.get("ENVATO_SLOTS_ROOT") or ".").expanduser().resolve()


def rel(path, root):
    try:
        return str(path.resolve().relative_to(root))
    except ValueError:
        return str(path)


def licence(slot, dest, src, root):
    r = rel(dest, root)
    if Path(r).is_absolute() or ".." in Path(r).parts:
        raise SlotError(f"{r} is outside the project; choose a --to folder inside it")
    slot.update({"state": "licensed", "file": r, "source": src.name,
                 "licensed_at": datetime.date.today().isoformat()})


def cmd_swap_watch(a, root, dest_dir):
    """Keep looking in the downloads folder and swap each slot's file in as it lands. Stops when nothing is left to swap."""
    if a.slot or a.file_path or a.dry_run:
        raise SlotError("--watch cannot be combined with --slot, --file or --dry-run")
    folder = Path(a.from_dir).expanduser()
    if not folder.is_dir():
        raise SlotError(f"{folder} is not a folder")
    w = Watcher(a.file, folder, dest_dir, root, a.resize, settle=a.settle)
    start, said = time.monotonic(), {}
    try:
        while True:
            pending = [k for k, v in load(a.file)["slots"].items() if v["state"] in ("locked", "accepted")]
            if not pending:
                print("nothing left to swap: no locked or accepted slots")
                return 0
            if not said:
                print(f"watching {tilde(folder)} for {len(pending)} slot(s): {', '.join(pending)} (Ctrl-C to stop)", flush=True)
                said["start"] = True
            for sid, msg in w.scan_once():
                print(f"{sid}: {msg}", flush=True)
            if w.error and said.get("error") != w.error:
                print(f"{w.error}", flush=True)
            said["error"] = w.error
            for sid, row in w.rows.items():
                if row["problem"] and said.get(sid) != row["problem"]:
                    print(f"{sid}: {row['problem']}\n    pick one: slots.py swap --slot {sid} --file PATH", flush=True)
                said[sid] = row["problem"]
            if a.timeout and time.monotonic() - start >= a.timeout:
                print(f"stopped after {a.timeout}s with {len(pending)} slot(s) not swapped in")
                return 1
            time.sleep(a.poll)
    except KeyboardInterrupt:
        print("stopped")
        return 0


def cmd_project(a):
    if a.clear or a.name:
        with slot_file_locked(a.file):
            return project_run(a)
    return project_run(a)


def project_run(a):
    data = load(a.file)
    root = project_root(a)
    if a.clear and a.name:
        raise SlotError("give a name or --clear, not both")
    if a.clear or a.name:
        if a.clear:
            data.pop("license_project", None)
        else:
            check_project(a.name)
            data["license_project"] = a.name
        save(a.file, data)
    name = data.get("license_project")
    print(name if name else f"{default_project(root)} (the default: set one with `slots.py project NAME`)")
    return 0


def cmd_swap(a):
    load(a.file)
    root, dest_dir = swap_paths(a)
    if a.watch:
        return cmd_swap_watch(a, root, dest_dir)
    with slot_file_locked(a.file):
        return swap_once(a, root, dest_dir)


def swap_once(a, root, dest_dir):
    data = load(a.file)
    if a.slot:
        s = data["slots"].get(a.slot)
        if s is None:
            raise SlotError(f"no slot {a.slot}")
        if not a.file_path:
            raise SlotError("--slot needs --file PATH")
        src = Path(a.file_path).expanduser()
        if not src.is_file() or src.suffix.lower() not in IMAGE_EXT + (".zip",):
            raise SlotError(f"{src} is not an image or a zip")
        if not chosen(s):
            raise SlotError(f"{a.slot} has no chosen candidate")
        dest = install(a.slot, s, src, dest_dir, a.resize, a.dry_run)
        print(f"{a.slot}: {src.name} -> {rel(dest, root)}{' (dry run)' if a.dry_run else ''}")
        if not a.dry_run:
            licence(s, dest, src, root)
            save(a.file, data)
        return 0
    if a.file_path:
        raise SlotError("--file needs --slot")
    folder = Path(a.from_dir).expanduser()
    if not folder.is_dir():
        raise SlotError(f"{folder} is not a folder")
    pending, unresolved, done = [(k, v) for k, v in data["slots"].items() if v["state"] in ("accepted", "locked")], 0, 0
    if not pending:
        print("no accepted or locked slots to swap")
    for sid, s in pending:
        c = chosen(s)
        found = find_matches(s, folder)
        if len(found) != 1:
            unresolved += 1
            print(f"{sid}: {'no file' if not found else 'several files'} in {folder} for {c['id']} ({c['title'][:50]})")
            for f in found:
                print(f"    {f.name}")
            print(f"    pick one: slots.py swap --slot {sid} --file PATH")
            continue
        try:
            dest = install(sid, s, found[0], dest_dir, a.resize, a.dry_run)
        except SlotError as exc:
            unresolved += 1
            print(f"{sid}: {exc}\n    pick one: slots.py swap --slot {sid} --file PATH")
            continue
        print(f"{sid}: {found[0].name} -> {rel(dest, root)}{' (dry run)' if a.dry_run else ''}")
        done += 1
        if not a.dry_run:
            licence(s, dest, found[0], root)
    if done and not a.dry_run:
        save(a.file, data)
    print(f"{done} swapped, {unresolved} left unchanged")
    return 1 if unresolved else 0


# ---- check -----------------------------------------------------------------------------------

def cmd_check(a):
    data = load(a.file)
    root = project_root(a)
    problems = []
    for sid, s in data["slots"].items():
        if s["state"] != "licensed":
            problems.append(f"slot {sid} is {s['state']}, not licensed")
        elif not (root / s["file"]).is_file():
            problems.append(f"slot {sid}: file {s['file']} is missing")
    for d in a.scan or []:
        root = Path(d)
        if not root.is_dir():
            problems.append(f"scan folder {d} does not exist")
            continue
        for f in sorted(root.rglob("*")):
            if f.is_file() and not f.is_symlink() and f.stat().st_size <= 100 * 2**20:
                with open(f, "rb") as fh:
                    if PREVIEW_MARK in fh.read():
                        problems.append(f"{f} mentions {PREVIEW_MARK.decode()}: a watermarked preview would ship")
    if problems:
        print("Slots are not ready for a production build:", file=sys.stderr)
        for p in problems:
            print(f"  {p}", file=sys.stderr)
        return 1
    print(f"All {len(data['slots'])} slots licensed")
    return 0


def parser():
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--slots-file", dest="file", default=os.environ.get("ENVATO_SLOTS_FILE", DEFAULT_FILE),
                        help=f"the slot file (default {DEFAULT_FILE}, or $ENVATO_SLOTS_FILE)")
    common.add_argument("--root", default=None,
                        help="the project folder licensed files live under (default the current folder, or $ENVATO_SLOTS_ROOT)")
    p = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("init", parents=[common]).set_defaults(fn=cmd_init)
    s = sub.add_parser("add", parents=[common])
    s.add_argument("slot")
    s.add_argument("--where")
    s.add_argument("--query")
    s.add_argument("--type", help="photo (the default), illustration, infographic, video (older files say photos)")
    s.add_argument("--filters", help="JSON object")
    s.add_argument("--selector", help="the CSS path of the element on the page this slot came from")
    s.add_argument("--page", help="the page path the element is on")
    s.add_argument("--update", action="store_true", help="change only the given fields of a slot that exists (an existing id is refused without it)")
    s.set_defaults(fn=cmd_add)
    s = sub.add_parser("fill", parents=[common])
    s.add_argument("slot")
    s.add_argument("input", help="a file or - for stdin: raw MCP search output, or a JSON list")
    s.add_argument("--append", action="store_true", help="add these to the slot's candidates (deduped by item code) and change nothing else")
    s.add_argument("--no-rank", action="store_true", help="keep the results in the order they came, no ranking by locked author or style terms")
    s.add_argument("--keep-avoided", action="store_true", help="keep results whose title holds a word from the style note's avoid list")
    s.set_defaults(fn=cmd_fill)
    for name in CURATE_OPS:
        s = sub.add_parser(name, parents=[common], help=f"{name} candidates of a slot by item code")
        s.add_argument("slot")
        s.add_argument("ids", nargs="*" if name == "restore" else "+", help="item codes (the id of a candidate)")
        if name == "restore":
            s.add_argument("--all", action="store_true", help="bring back everything removed from this slot")
        s.set_defaults(fn=cmd_curate, cmd=name)
    s = sub.add_parser("style", parents=[common])
    s.add_argument("--aim", help="the look in a few words (at most 120 characters)")
    s.add_argument("--avoid", help="comma separated words or short phrases to keep out of results")
    s.add_argument("--clear", action="store_true", help="remove the style note")
    s.add_argument("--look", choices=LOOK_TYPES, help=argparse.SUPPRESS)   # gone: named styles replace looks (a clear message)
    s.add_argument("--medium", help=argparse.SUPPRESS)
    s.add_argument("--words", help=argparse.SUPPRESS)
    s.add_argument("--filter", action="append", help=argparse.SUPPRESS)
    s.add_argument("--unfilter", action="append", help=argparse.SUPPRESS)
    s.add_argument("--clear-look", choices=LOOK_TYPES, help=argparse.SUPPRESS)
    s.set_defaults(fn=cmd_style)
    st = sub.add_parser("styles", help="named styles: list, show, add, set, remove, default, assign, presets, migrate")
    ss = st.add_subparsers(dest="styles_cmd", required=True)
    for name in ("list", "presets", "migrate"):
        ss.add_parser(name, parents=[common])
    x = ss.add_parser("show", parents=[common])
    x.add_argument("id")
    for name in ("add", "set"):
        x = ss.add_parser(name, parents=[common])
        x.add_argument("id")
        x.add_argument("--name", help="the style's name (at most 40 characters)")
        x.add_argument("--medium", help="the medium in a short phrase, e.g. 'flat vector' (empty removes it)")
        x.add_argument("--words", help="up to 6 comma separated words (empty removes them)")
        x.add_argument("--avoid", help="comma separated words to keep out of this style's results (empty removes them)")
        x.add_argument("--filter", action="append", metavar="KEY=VALUE", help="a search filter of the style's kind; repeatable")
        x.add_argument("--sort", choices=SORTS + ("",), help="relevance, popular or latest (empty removes it)")
        x.add_argument("--ref", metavar="FILE", help="the person's own reference image under .envato-slots/ (empty removes it)")
        x.add_argument("--ref-source", choices=REF_SOURCES, help="where the reference came from: upload or page")
        x.add_argument("--ref-description", metavar="TEXT", help="a short note on the reference (empty removes it)")
        x.add_argument("--ref-words", metavar="A,B", help="up to 6 style words read from the reference image (empty removes them)")
        if name == "add":
            x.add_argument("--kind", choices=KIND3, help="photo, illustration or infographic (locked once made)")
            x.add_argument("--preset", help="start from a preset (see `styles presets`)")
            x.add_argument("--default", action="store_true", help="make it the default of its kind")
        else:
            x.add_argument("--unfilter", action="append", metavar="KEY", help="remove a filter; repeatable")
    x = ss.add_parser("remove", parents=[common])
    x.add_argument("id")
    x.add_argument("--unlink", action="store_true", help="also clear the link of slots that use it")
    x = ss.add_parser("default", parents=[common])
    x.add_argument("id", nargs="?")
    x.add_argument("--clear", action="store_true", help="no default (all kinds, or --kind)")
    x.add_argument("--kind", choices=KIND3)
    x = ss.add_parser("assign", parents=[common])
    x.add_argument("slot")
    x.add_argument("id", help="a style id, none (the brief alone) or default")
    st.set_defaults(fn=cmd_styles)
    s = sub.add_parser("context", parents=[common])
    s.add_argument("slot", nargs="?")
    s.add_argument("--page", help="for a slot that does not exist yet: the page path")
    s.add_argument("--selector", help="for a slot that does not exist yet: the element's CSS path")
    s.add_argument("--type", help="photo, illustration, infographic or video (default: the slot's type)")
    s.set_defaults(fn=cmd_context)
    s = sub.add_parser("query", parents=[common])
    s.add_argument("scene", help="the scene words, as a camera would capture them")
    s.add_argument("--type", default=None, help="photo, illustration or infographic (default: the slot's, else photo)")
    s.add_argument("--slot", help="use this slot's type and linked style (else the default style of the type)")
    s.add_argument("--style", help="use this style id, or none, instead")
    s.add_argument("--pack", action="store_true", help="illustrations: add one wording with part_of_pack (narrows to one or two big libraries)")
    s.set_defaults(fn=cmd_query)
    sub.add_parser("list", parents=[common]).set_defaults(fn=cmd_list)
    s = sub.add_parser("accept", parents=[common])
    s.add_argument("slot")
    s.set_defaults(fn=cmd_accept)
    s = sub.add_parser("serve", parents=[common])
    s.add_argument("--port", type=int, default=DEFAULT_PORT)
    s.add_argument("--origin", action="append", help=f"an allowed page origin, repeatable (default {DEFAULT_ORIGIN})")
    s.add_argument("--idle", type=int, default=DEFAULT_IDLE, help="stop after this many idle seconds")
    s.add_argument("--watch", action="store_true", help="swap each locked or accepted slot's download in as it lands in --from, but only while the License tab is open")
    s.add_argument("--from", dest="from_dir", default="~/Downloads", help="with --watch: the downloads folder to watch (default ~/Downloads)")
    s.add_argument("--to", default="public/images/envato", help="where licensed files are copied (default public/images/envato)")
    s.add_argument("--resize", action="store_true", help="shrink to 2400 px on the long edge with sips (macOS)")
    s.add_argument("--poll", type=float, default=WATCH_POLL, help=argparse.SUPPRESS)
    s.add_argument("--settle", type=float, default=SETTLE, help="with --watch: seconds a file must stay unchanged before it is swapped in")
    s.set_defaults(fn=cmd_serve)
    s = sub.add_parser("wait", parents=[common])
    s.add_argument("--port", type=int, default=DEFAULT_PORT)
    s.add_argument("--timeout", type=int, default=600, help="give up (exit 3) after this many seconds")
    s.set_defaults(fn=cmd_wait)
    s = sub.add_parser("done", parents=[common])
    s.add_argument("id")
    s.add_argument("--slot", required=True)
    s.add_argument("--added", type=int, required=True)
    s.add_argument("--query", required=True)
    s.add_argument("--message")
    s.set_defaults(fn=cmd_done)
    s = sub.add_parser("fail", parents=[common])
    s.add_argument("id")
    s.add_argument("--message", required=True)
    s.set_defaults(fn=cmd_fail)
    sub.add_parser("requests", parents=[common]).set_defaults(fn=cmd_requests)
    s = sub.add_parser("swap", parents=[common])
    s.add_argument("--from", dest="from_dir", default="~/Downloads")
    s.add_argument("--to", default="public/images/envato")
    s.add_argument("--dry-run", action="store_true")
    s.add_argument("--resize", action="store_true", help="shrink to 2400 px on the long edge with sips (macOS)")
    s.add_argument("--slot")
    s.add_argument("--file", dest="file_path", help="with --slot: the downloaded file or zip to use")
    s.add_argument("--watch", action="store_true", help="keep watching --from and swap each file in as it lands; stops when nothing is left")
    s.add_argument("--timeout", type=int, default=0, help="with --watch: give up (exit 1) after this many seconds (default: no limit)")
    s.add_argument("--settle", type=float, default=SETTLE, help="with --watch: seconds a file must stay unchanged before it is swapped in")
    s.add_argument("--poll", type=float, default=WATCH_POLL, help=argparse.SUPPRESS)
    s.set_defaults(fn=cmd_swap)
    s = sub.add_parser("project", parents=[common])
    s.add_argument("name", nargs="?", help="the license project name Envato asks for (at most 80 characters)")
    s.add_argument("--clear", action="store_true", help="go back to the default (the site's name)")
    s.set_defaults(fn=cmd_project)
    s = sub.add_parser("check", parents=[common])
    s.add_argument("--scan", action="append", metavar="DIR", help="also fail if a file here names an Envato preview host")
    s.set_defaults(fn=cmd_check)
    return p


def main(argv=None):
    a = parser().parse_args(argv)
    try:
        return a.fn(a) or 0
    except SlotError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    except (OSError, zipfile.BadZipFile) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
