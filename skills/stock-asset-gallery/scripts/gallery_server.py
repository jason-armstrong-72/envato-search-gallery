#!/usr/bin/env python3
"""A tiny local web server for the gallery pages, so a chat can hand back an http:// link.

Usage:
    gallery_server.py ensure [--dir DIR] [--idle SECONDS]   start it if needed, print the port
    gallery_server.py status [--dir DIR]                    print the port, or "not running"
    gallery_server.py stop   [--dir DIR]                    stop it now (only a server that answers;
                                                            a hung one needs its pid killed by hand)
    gallery_server.py list   [--dir DIR]                    the gallery pages here: age, kept, title
    gallery_server.py run    [--dir DIR] [--idle SECONDS]   run in the foreground (used by ensure)

One server is shared by every session on the machine. It answers only requests whose Host names it
on localhost or 127.0.0.1 (so a website using DNS rebinding cannot read it), serves only gallery pages
and its own state file (never the inputs/ or picks/ folders, and no directory listing), and sends a
strict Content-Security-Policy and no-framing headers with every response. It serves DIR (default
~/.cache/stock-asset-gallery) on 127.0.0.1 only, and shuts itself down after --idle seconds
(default 3600) with no request. The pid and port live in DIR/.server.json.

The port is 47615 unless STOCK_ASSET_GALLERY_PORT says otherwise, so a link and the browser's saved
settings for a page (such as the light or dark choice) survive the server restarting. If that port
is taken by something else, the OS picks a free one instead.

When it starts it also deletes gallery pages in DIR that are older than 7 days (only pages the
builder made; any other file is left alone), and picks and input files older than 7 days. A page
built with keep, and its picks and input, are never removed.

Picks: a page's "Send picks" button POSTs its shortlist to /api/picks. The server keeps it as
DIR/picks/<page>.json, for picks.py to read. It accepts a POST only when the Host and Origin headers
name this server on localhost or 127.0.0.1 (so no other website, and no DNS rebinding, can write
there), the body is JSON of at most MAX_PICKS_BYTES, the page is one the builder made and still
exists, and every link is an https://elements.envato.com/ item link. Nothing else is written.

Standard library only.
"""
import argparse
import json
import os
import re
import signal
import subprocess
import sys
import threading
import time
import urllib.parse
import urllib.request
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

DEFAULT_DIR = Path.home() / ".cache" / "stock-asset-gallery"
DEFAULT_IDLE = 3600
STATE_NAME = ".server.json"
DEFAULT_PORT = 47615
KEEP_DAYS = 7  # the age rule for gallery pages; build_gallery.prune() uses it through prune()
# What build_gallery.py writes: <slug>.html, whose <title> starts with this text. The file name alone
# is not enough (an option page such as ja-tuner.html has the same shape), so both must match.
PAGE_NAME = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*\.html")
PAGE_SIGNATURE = b"<title>Asset search: "
# A page built with keep carries this near the top; the clean-up skips it and its picks.
KEEP_META = b'<meta name="stock-asset-gallery" content="keep">'
PICKS_DIR = "picks"
INPUTS_DIR = "inputs"  # each page's input, kept so a refine request can add to it and rebuild
# Sent with every response. The page's scripts and styles are inline; its previews are https images
# (or data: for local and logo images), its fonts come from Google Fonts, and its one request is
# Send picks to this server. Only VS Code's own panels may frame a page (its Simple Browser shows a
# link in a frame); no website can. No response is sniffed as another type.
SECURITY_HEADERS = (
    ("Content-Security-Policy", "default-src 'none'; script-src 'unsafe-inline'; "
     "style-src 'unsafe-inline' https://fonts.googleapis.com; font-src https://fonts.gstatic.com; "
     "img-src https://*.envatousercontent.com data:; connect-src 'self'; base-uri 'none'; form-action 'none'; "
     "frame-ancestors vscode-webview: vscode-file:"),
    ("X-Content-Type-Options", "nosniff"),
    ("Referrer-Policy", "no-referrer"),
    ("Cross-Origin-Resource-Policy", "same-origin"),
    ("Cache-Control", "no-store"),
)
PICKS_PATH = "/api/picks"
MAX_PICKS = 60
MAX_PICKS_BYTES = 64 * 1024
# An Envato item link: the host, a plain path and an optional plain query. No brackets, quotes,
# spaces or other characters that could break out of a Markdown link or an HTML attribute.
ITEM_LINK = re.compile(r"https://elements\.envato\.com/[A-Za-z0-9._~%/-]+(?:\?[A-Za-z0-9._~%&=-]*)?")
CONTROL = re.compile(r"[\x00-\x1f\x7f\s]+")
# Before 0.10.0 the builder wrote pages with embedded copies of the previews to this folder, under
# this title. remove_legacy() deletes them, so no copy of a preview outlives the change.
LEGACY_DIR = Path.home() / ".cache" / "envato-gallery"
LEGACY_SIGNATURE = b"<title>Envato results: "


def preferred_port():
    """The port to try first: STOCK_ASSET_GALLERY_PORT if it is a valid number, else DEFAULT_PORT."""
    try:
        port = int(os.environ.get("STOCK_ASSET_GALLERY_PORT", DEFAULT_PORT))
    except ValueError:
        return DEFAULT_PORT
    return port if 1 <= port <= 65535 else DEFAULT_PORT


def remove_legacy(folder=None):
    """Delete the pages an older version left in its own cache folder. Returns how many.

    Those pages hold embedded copies of previews. Only a page that version's builder made is removed
    (same name and title test as prune()), whatever its age. The folder goes too if that empties it.
    """
    folder = LEGACY_DIR if folder is None else folder
    removed = 0
    try:
        pages = list(folder.glob("*.html"))
    except OSError:
        return 0
    for page in pages:
        try:
            if not PAGE_NAME.fullmatch(page.name) or not page.is_file() or page.is_symlink():
                continue
            with page.open("rb") as fh:
                if LEGACY_SIGNATURE not in fh.read(1024):
                    continue
            page.unlink()
            removed += 1
        except OSError:
            pass
    try:
        folder.rmdir()  # only succeeds when nothing else is left in it
    except OSError:
        pass
    return removed


def prune(folder):
    """Delete gallery pages older than KEEP_DAYS from the cache folder. Returns how many.

    The only pruning rule: build_gallery.prune() calls this. Only a file the builder made is
    removed, judged by its name and by the title near the top of the page. Other files, such as
    option pages, are left alone.
    """
    cutoff = time.time() - KEEP_DAYS * 86400
    removed = 0
    try:
        pages = list(folder.glob("*.html"))
    except OSError:
        return 0
    for page in pages:
        try:
            if not PAGE_NAME.fullmatch(page.name) or not page.is_file() or page.is_symlink():
                continue
            if page.stat().st_mtime >= cutoff:
                continue
            with page.open("rb") as fh:
                head = fh.read(1024)
            if PAGE_SIGNATURE not in head or KEEP_META in head:
                continue
            page.unlink()
            removed += 1
        except OSError:
            pass
    picks = []
    for sub in (PICKS_DIR, INPUTS_DIR):
        if (folder / sub).is_symlink():
            continue  # never follow a folder out of the cache
        try:
            picks += list((folder / sub).glob("*.json"))
        except OSError:
            pass
    for pick in picks:
        try:
            if PAGE_NAME.fullmatch(pick.stem + ".html") and pick.is_file() and not pick.is_symlink() \
                    and pick.stat().st_mtime < cutoff and not is_kept(folder / (pick.stem + ".html")):
                pick.unlink()
                removed += 1
        except OSError:
            pass
    return removed


def plain(value):
    """One line of plain text: control characters and runs of whitespace become one space."""
    return CONTROL.sub(" ", str(value)).strip()[:300]


def private_dir(path):
    """Make a folder only this user can open (0700), and return it. A symlink is refused."""
    path.mkdir(mode=0o700, parents=True, exist_ok=True)
    if path.is_symlink():
        raise OSError(f"{path} is a symlink; refusing to use it")
    try:
        os.chmod(path, 0o700)
    except OSError:
        pass
    return path


def write_private(path, text):
    """Write a file only this user can read (0600), through a temp file of its own."""
    tmp = path.with_name(f".{path.name}.{os.getpid()}.{threading.get_ident()}.tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as fh:
        fh.write(text)
    os.replace(tmp, path)


def page_head(page):
    try:
        with page.open("rb") as fh:
            return fh.read(1024)
    except OSError:
        return b""


def is_kept(page):
    """True when a gallery page exists and was built with keep."""
    head = page_head(page)
    return PAGE_SIGNATURE in head and KEEP_META in head


def pages(folder):
    """The gallery pages in a folder, newest first, as dicts: name, title, kept, age_days, picks."""
    out = []
    try:
        candidates = list(folder.glob("*.html"))
    except OSError:
        return out
    for page in candidates:
        if not PAGE_NAME.fullmatch(page.name) or not page.is_file() or page.is_symlink():
            continue
        head = page_head(page)
        if PAGE_SIGNATURE not in head:
            continue
        m = re.search(rb"<title>Asset search: (.*?)</title>", head)
        out.append({
            "name": page.name,
            "title": m.group(1).decode("utf-8", "replace") if m else page.stem,
            "kept": KEEP_META in head,
            "age_days": round((time.time() - page.stat().st_mtime) / 86400, 1),
            "picks": (folder / PICKS_DIR / (page.stem + ".json")).is_file(),
        })
    return sorted(out, key=lambda p: p["age_days"])


def clean_picks(picks):
    """The picks to keep, or raise ValueError. Only Envato item links, and only plain text fields."""
    if not isinstance(picks, list) or not picks:
        raise ValueError("no picks")
    if len(picks) > MAX_PICKS:
        raise ValueError(f"more than {MAX_PICKS} picks")
    out = []
    for p in picks:
        if not isinstance(p, dict):
            raise ValueError("a pick is not an object")
        link = str(p.get("link", ""))
        if not ITEM_LINK.fullmatch(link):
            raise ValueError("a pick's link is not an Envato item link")
        kept = {k: plain(p.get(k, "")) for k in ("title", "author", "section", "type")}
        kept["link"] = link
        out.append(kept)
    return out


def save_picks(directory, page, picks):
    """Write DIR/picks/<page>.json for a page the builder made. Returns the path."""
    if not isinstance(page, str) or not PAGE_NAME.fullmatch(page):
        raise ValueError("not a gallery page name")
    target = directory / page
    try:
        with target.open("rb") as fh:
            if PAGE_SIGNATURE not in fh.read(1024):
                raise ValueError("not a gallery page")
    except OSError:
        raise ValueError("no such gallery page")
    kept = clean_picks(picks)
    folder = private_dir(directory / PICKS_DIR)
    path = folder / (page[:-len(".html")] + ".json")
    # write_private uses a temp name of its own, so two sends at once never share one
    write_private(path, json.dumps({"page": page, "sent_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
                                    "picks": kept}, ensure_ascii=False, indent=1))
    return path


def same_server(value, port):
    """True when a Host or Origin header value names this server on this machine."""
    value = (value or "").strip().lower()
    for scheme in ("http://", ""):
        for host in ("localhost", "127.0.0.1"):
            if value == f"{scheme}{host}:{port}":
                return True
    return False


def running_port(directory):
    """The port of a live server for this directory, or None. Checks the pid it answers with,
    so a stale state file, or another program that reused the port, is not mistaken for ours."""
    try:
        state = json.loads((directory / STATE_NAME).read_text())
        url = f"http://127.0.0.1:{state['port']}/{STATE_NAME}"
        with urllib.request.urlopen(url, timeout=2) as resp:
            if json.load(resp).get("pid") == state["pid"]:
                return state["port"]
    except Exception:
        pass
    return None


def ensure(directory, idle):
    port = running_port(directory)
    if port:
        return port
    directory.mkdir(parents=True, exist_ok=True)
    try:
        (directory / STATE_NAME).unlink()
    except FileNotFoundError:
        pass
    detach = (
        {"creationflags": 0x00000008 | 0x00000200}  # DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP
        if os.name == "nt"
        else {"start_new_session": True}
    )
    subprocess.Popen(
        [sys.executable, str(Path(__file__).resolve()), "run", "--dir", str(directory), "--idle", str(idle)],
        stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, **detach,
    )
    for _ in range(50):  # up to 5 seconds
        time.sleep(0.1)
        port = running_port(directory)
        if port:
            return port
    return None


def run(directory, idle):
    private_dir(directory)
    prune(directory)
    last_request = [time.time()]

    class Handler(SimpleHTTPRequestHandler):
        timeout = 10  # a request that stalls mid-body cannot hold a thread for ever

        def __init__(self, *args, **kwargs):
            super().__init__(*args, directory=str(directory), **kwargs)

        def handle(self):
            last_request[0] = time.time()
            super().handle()

        def log_message(self, *args):
            pass

        def end_headers(self):
            for name, value in SECURITY_HEADERS:
                self.send_header(name, value)
            super().end_headers()

        def answer(self, code, body, head_only=False):
            data = json.dumps(body).encode("utf-8")
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            if not head_only:
                self.wfile.write(data)

        def readable(self):
            """None when the request may read the file it names, else (code, error)."""
            if not same_server(self.headers.get("Host"), self.server.server_address[1]):
                return 403, "this server answers only on localhost"
            name = urllib.parse.unquote(self.path.split("?", 1)[0].split("#", 1)[0]).lstrip("/")
            if name == STATE_NAME:
                return None
            if PAGE_NAME.fullmatch(name) and PAGE_SIGNATURE in page_head(directory / name):
                return None  # only a page the builder made, judged as the clean-up judges it
            return 404, "not found"

        def do_GET(self):
            refused = self.readable()
            if refused:
                return self.answer(refused[0], {"ok": False, "error": refused[1]})
            return super().do_GET()

        def do_HEAD(self):
            refused = self.readable()
            if refused:
                return self.answer(refused[0], {"ok": False, "error": refused[1]}, head_only=True)
            return super().do_HEAD()

        def list_directory(self, path):  # never list a folder, even if a check above changes
            self.answer(404, {"ok": False, "error": "not found"})
            return None

        def do_POST(self):
            port = self.server.server_address[1]
            if self.path.split("?")[0] != PICKS_PATH:
                return self.answer(404, {"ok": False, "error": "not found"})
            if not same_server(self.headers.get("Host"), port) or not same_server(self.headers.get("Origin"), port):
                return self.answer(403, {"ok": False, "error": "only this server's own pages may send picks"})
            if self.headers.get_content_type() != "application/json":
                return self.answer(415, {"ok": False, "error": "send JSON"})
            try:
                length = int(self.headers.get("Content-Length", "0"))
            except ValueError:
                length = -1
            if length <= 0 or length > MAX_PICKS_BYTES:
                return self.answer(413, {"ok": False, "error": "body missing or too large"})
            try:
                body = json.loads(self.rfile.read(length).decode("utf-8"))
                path = save_picks(directory, body.get("page"), body.get("picks"))
            except (ValueError, AttributeError, UnicodeDecodeError, RecursionError) as exc:
                return self.answer(400, {"ok": False, "error": str(exc) or "bad request"})
            except OSError as exc:
                return self.answer(500, {"ok": False, "error": f"could not save the picks: {exc.strerror or exc}"})
            return self.answer(200, {"ok": True, "count": len(body["picks"]), "file": path.name})

    try:
        server = ThreadingHTTPServer(("127.0.0.1", preferred_port()), Handler)
    except OSError:  # the port is taken by another program: let the OS pick a free one
        server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    state = {"pid": os.getpid(), "port": server.server_address[1]}
    write_private(directory / STATE_NAME, json.dumps(state))

    def watchdog():
        while time.time() - last_request[0] < idle:
            time.sleep(min(30, max(1, idle / 10)))
        server.shutdown()

    threading.Thread(target=watchdog, daemon=True).start()
    try:
        server.serve_forever()
    finally:
        try:
            if json.loads((directory / STATE_NAME).read_text()).get("pid") == os.getpid():
                (directory / STATE_NAME).unlink()
        except Exception:
            pass


def stop(directory):
    """Stop the server, but only a live gallery server: the pid in the state file must answer on its
    port (running_port checks), so a stale or edited file cannot make this kill another process."""
    try:
        state = json.loads((directory / STATE_NAME).read_text())
        pid = int(state["pid"])
    except Exception:
        return False
    if pid <= 1 or pid == os.getpid() or not running_port(directory):
        return False
    try:
        os.kill(pid, signal.SIGTERM)
    except OSError:
        return False
    try:
        (directory / STATE_NAME).unlink()
    except OSError:
        pass
    return True


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("command", choices=["ensure", "status", "stop", "run", "list"])
    ap.add_argument("--dir", default=str(DEFAULT_DIR), help="folder to serve")
    ap.add_argument("--idle", type=int, default=DEFAULT_IDLE, help="seconds without a request before it exits")
    args = ap.parse_args()
    directory = Path(args.dir).expanduser()

    if args.command == "run":
        run(directory, args.idle)
    elif args.command == "ensure":
        port = ensure(directory, args.idle)
        if not port:
            sys.exit("error: could not start the local server")
        print(port)
    elif args.command == "list":
        port = running_port(directory)
        found = pages(directory)
        if not found:
            print(f"no gallery pages in {directory}")
        for p in found:
            where = f"http://127.0.0.1:{port}/{p['name']}" if port else str(directory / p["name"])
            flags = ", ".join(f for f, on in (("kept", p["kept"]), ("picks sent", p["picks"])) if on)
            print(f"{p['age_days']:>5} days  {plain(p['title'])[:80]}  {where}" + (f"  ({flags})" if flags else ""))
    elif args.command == "status":
        port = running_port(directory)
        print(port if port else "not running")
    else:
        print("stopped" if stop(directory) else "not running")


if __name__ == "__main__":
    main()
