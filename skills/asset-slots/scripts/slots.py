#!/usr/bin/env python3
"""Asset slots: try Envato stock previews in place on a page under construction, then swap in the
licensed files. Standard library only (Python 3.8+).

    slots.py init                                   create an empty envato-slots.json
    slots.py add SLOT --where TEXT --query TEXT     declare a slot
    slots.py fill SLOT FILE|- [--append]            candidates from raw MCP search output or a JSON list
    slots.py list                                   every slot, its state, chosen candidate and crop
    slots.py accept SLOT                            mark accepted and print the Envato link
    slots.py serve [--port N] [--origin URL]        local helper the dev overlay talks to
    slots.py swap [--from DIR] [--to DIR]           copy the licensed downloads in, mark slots licensed
    slots.py check [--scan DIR ...]                 exit 1 while any slot is not licensed

Envato's terms shape this tool. Previews are watermarked and for choosing only: they are hotlinked
from envatousercontent.com by the overlay and never downloaded, copied, cached or re-hosted here.
Nothing here downloads or licenses anything: `accept` only prints the item link, and the person
licenses and downloads in their own browser. `check` fails a build while a slot is unlicensed, and
with --scan while a built file still mentions an Envato preview host.

Exit codes: 0 fine, 1 a check failed or a swap left slots unresolved, 2 bad input or usage.
"""
import argparse
import datetime
import json
import os
import re
import shutil
import subprocess
import sys
import threading
import time
import urllib.parse
import zipfile
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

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
MAX_BODY = 4096
MAX_CANDIDATES = 60
STATES = ("draft", "locked", "accepted", "licensed")
SETTABLE = ("draft", "locked", "accepted")
SLOT_ID = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*")
ITEM_ID = re.compile(r"-([A-Z0-9]{6,8})$")
IMAGE_EXT = (".jpg", ".jpeg", ".png", ".webp", ".tif", ".tiff")
MAX_EXTRACT = 300 * 1024 * 1024
MAX_ZIP_ENTRIES = 2000
PREVIEW_MARK = b"envatousercontent.com"
SECURITY_HEADERS = (
    ("Content-Security-Policy", "default-src 'none'; frame-ancestors 'none'"),
    ("X-Content-Type-Options", "nosniff"),
    ("Referrer-Policy", "no-referrer"),
    ("Cross-Origin-Resource-Policy", "cross-origin"),  # the overlay is a script on another local origin
    ("Cache-Control", "no-store"),
)


class SlotError(ValueError):
    pass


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


def validate(data):
    if not isinstance(data, dict) or data.get("version") != VERSION or not isinstance(data.get("slots"), dict):
        raise SlotError(f"not a version {VERSION} slot file")
    if "palette" in data:
        check_palette(data["palette"])
    for sid, s in data["slots"].items():
        if not SLOT_ID.fullmatch(sid):
            raise SlotError(f"bad slot id {sid!r}: use lowercase letters, digits and hyphens")
        if not isinstance(s, dict):
            raise SlotError(f"slot {sid} must be an object")
        for k in ("where", "query", "type"):
            if not isinstance(s.get(k), str):
                raise SlotError(f"slot {sid}: {k} must be text")
        if not isinstance(s.get("filters"), dict):
            raise SlotError(f"slot {sid}: filters must be an object")
        cands = s.get("candidates")
        if not isinstance(cands, list) or len(cands) > MAX_CANDIDATES:
            raise SlotError(f"slot {sid}: candidates must be a list of at most {MAX_CANDIDATES}")
        for c in cands:
            check_candidate(c)
        if len({c["id"] for c in cands}) != len(cands):
            raise SlotError(f"slot {sid}: duplicate candidate")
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
    return validate(data)


def save(path, data):
    validate(data)
    path = Path(path)
    gallery_server.write_private(path, json.dumps(data, indent=2, ensure_ascii=False) + "\n")


def new_slot(where, query, kind, filters):
    return {"where": where, "query": query, "type": kind, "filters": filters, "candidates": [],
            "index": 0, "crop": {"x": 50, "y": 50, "zoom": 1}, "state": "draft"}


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


def cmd_add(a):
    data = load(a.file)
    if not SLOT_ID.fullmatch(a.slot):
        raise SlotError("slot ids use lowercase letters, digits and hyphens")
    try:
        filters = json.loads(a.filters)
    except ValueError:
        raise SlotError("--filters must be a JSON object")
    old = data["slots"].get(a.slot)
    if old and old["state"] == "licensed":
        raise SlotError(f"{a.slot} is licensed; it cannot be changed")
    slot = new_slot(plain(a.where), plain(a.query), a.type, filters)
    if old:  # re-adding updates the description and keeps the candidates and choice
        for k in ("candidates", "index", "crop", "state", "look"):
            if k in old:
                slot[k] = old[k]
    data["slots"][a.slot] = slot
    save(a.file, data)
    print(f"{'updated' if old else 'added'} slot {a.slot}")


def candidates_from(raw):
    """Candidates from a JSON list of {title, author, link, img}, or raw MCP search output."""
    if isinstance(raw, dict) and isinstance(raw.get("candidates"), list):
        raw = raw["candidates"]
    if isinstance(raw, list) and raw and all(isinstance(r, dict) and "link" in r for r in raw):
        items = raw
    else:
        items = build_gallery.extract_mcp(raw)
    out, seen = [], set()
    for it in items:
        link = str(it.get("link", "")).strip()
        c = {"id": item_id(link) or "", "title": plain(it.get("title", "")), "author": plain(it.get("author", "")),
             "link": link, "img": str(it.get("img", "")).strip()}
        check_candidate(c)
        if c["id"] not in seen:
            seen.add(c["id"])
            out.append(c)
    if not out:
        raise SlotError("no results with a link and a preview found in that input")
    return out[:MAX_CANDIDATES]


def cmd_fill(a):
    data = load(a.file)
    slot = data["slots"].get(a.slot)
    if slot is None:
        raise SlotError(f"no slot {a.slot}: add it first")
    if slot["state"] == "licensed":
        raise SlotError(f"{a.slot} is licensed; it cannot be refilled")
    text = sys.stdin.read() if a.input == "-" else Path(a.input).read_text(encoding="utf-8")
    try:
        cands = candidates_from(json.loads(text))
    except (ValueError, AttributeError, TypeError, RecursionError) as exc:
        if isinstance(exc, SlotError):
            raise
        raise SlotError(f"could not read that input: {exc}")
    if a.append:  # more pages for the same slot: add the new ones, change nothing else
        have = {c["id"] for c in slot["candidates"]}
        new = [c for c in cands if c["id"] not in have]
        room = MAX_CANDIDATES - len(slot["candidates"])
        slot["candidates"] = slot["candidates"] + new[:max(0, room)]
        save(a.file, data)
        print(f"{a.slot}: added {len(new[:max(0, room)])} candidates ({len(new) - len(new[:max(0, room)])} over the "
              f"limit of {MAX_CANDIDATES}, {len(cands) - len(new)} already there), {len(slot['candidates'])} in all")
        return
    keep = chosen(slot)
    ids = [c["id"] for c in cands]
    if keep and keep["id"] in ids:
        slot["index"] = ids.index(keep["id"])
    else:
        slot["index"], slot["state"] = 0, "draft"
        slot["crop"] = {"x": 50, "y": 50, "zoom": 1}
    slot["candidates"] = cands
    save(a.file, data)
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


# ---- the helper the overlay talks to ---------------------------------------------------------

def apply_update(slot, body):
    """Apply a POSTed change to one slot in place. Raises SlotError.

    A licensed slot may still change its crop and look (they are CSS on the licensed file), but never
    its index or state: those are settled by swap.
    """
    if not isinstance(body, dict) or not body or set(body) - {"index", "crop", "state", "look"}:
        raise SlotError("send an object with any of index, crop, state, look")
    if slot["state"] == "licensed" and set(body) & {"index", "state"}:
        raise SlotError("this slot is licensed: only its crop and look can change here")
    if "index" in body:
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
    if "index" in body:
        slot["index"] = body["index"]
    if "crop" in body:
        slot["crop"] = {k: body["crop"][k] for k in ("x", "y", "zoom")}
    if "state" in body:
        slot["state"] = body["state"]
    if look is not None:
        slot["look"] = look


def serve(path, port, origins, idle):
    lock = threading.Lock()
    last = [time.time()]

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
            if self.headers.get("Origin") is None or not self.path.startswith("/api/slots/"):
                return self.send(404, {"ok": False, "error": "not found"})
            self.send_response(204)
            self.send_header("Access-Control-Allow-Methods", "POST, OPTIONS")
            self.send_header("Access-Control-Allow-Headers", "Content-Type")
            self.send_header("Access-Control-Max-Age", "600")
            self.send_header("Content-Length", "0")
            self.end_headers()

        def do_GET(self):
            if not self.gate():
                return
            route = self.path.split("?", 1)[0]
            if route == "/overlay.js":
                return self.send(200, (HERE / "overlay.js").read_bytes(), "text/javascript; charset=utf-8")
            if route == "/slots.json":
                try:
                    with lock:
                        data = load(path)
                except SlotError as exc:
                    return self.send(500, {"ok": False, "error": str(exc)})
                return self.send(200, data)
            self.send(404, {"ok": False, "error": "not found"})

        do_HEAD = do_GET

        def do_POST(self):
            if not self.gate():
                return
            m = re.fullmatch(r"/api/slots/([a-z0-9-]+)", self.path.split("?", 1)[0])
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
                with lock:
                    data = load(path)
                    slot = data["slots"].get(m.group(1))
                    if slot is None:
                        return self.send(404, {"ok": False, "error": "no such slot"})
                    apply_update(slot, body)
                    save(path, data)
            except (ValueError, UnicodeDecodeError, RecursionError) as exc:
                return self.send(400, {"ok": False, "error": str(exc) or "bad request"})
            except OSError as exc:
                return self.send(500, {"ok": False, "error": f"could not save: {exc.strerror or exc}"})
            self.send(200, {"ok": True, "slot": slot})

    server = ThreadingHTTPServer(("127.0.0.1", port), Handler)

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
    server = serve(Path(a.file), a.port, set(origins), a.idle)
    print(f"slots helper on http://127.0.0.1:{server.server_address[1]} for {', '.join(origins)} "
          f"(file {a.file}, stops after {a.idle}s idle)", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass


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


def cmd_swap(a):
    data = load(a.file)
    root = project_root(a)
    dest_dir = Path(a.to).expanduser()
    if not dest_dir.is_absolute():
        dest_dir = root / dest_dir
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
    s.add_argument("--where", required=True)
    s.add_argument("--query", required=True)
    s.add_argument("--type", default="photos")
    s.add_argument("--filters", default="{}", help="JSON object")
    s.set_defaults(fn=cmd_add)
    s = sub.add_parser("fill", parents=[common])
    s.add_argument("slot")
    s.add_argument("input", help="a file or - for stdin: raw MCP search output, or a JSON list")
    s.add_argument("--append", action="store_true", help="add these to the slot's candidates (deduped by item code) and change nothing else")
    s.set_defaults(fn=cmd_fill)
    sub.add_parser("list", parents=[common]).set_defaults(fn=cmd_list)
    s = sub.add_parser("accept", parents=[common])
    s.add_argument("slot")
    s.set_defaults(fn=cmd_accept)
    s = sub.add_parser("serve", parents=[common])
    s.add_argument("--port", type=int, default=DEFAULT_PORT)
    s.add_argument("--origin", action="append", help=f"an allowed page origin, repeatable (default {DEFAULT_ORIGIN})")
    s.add_argument("--idle", type=int, default=DEFAULT_IDLE, help="stop after this many idle seconds")
    s.set_defaults(fn=cmd_serve)
    s = sub.add_parser("swap", parents=[common])
    s.add_argument("--from", dest="from_dir", default="~/Downloads")
    s.add_argument("--to", default="public/images/envato")
    s.add_argument("--dry-run", action="store_true")
    s.add_argument("--resize", action="store_true", help="shrink to 2400 px on the long edge with sips (macOS)")
    s.add_argument("--slot")
    s.add_argument("--file", dest="file_path", help="with --slot: the downloaded file or zip to use")
    s.set_defaults(fn=cmd_swap)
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
