"""Issues 78, 81 and 85: the asset-slots overlay (strip, live link, side panel) in a real headless browser (agent-browser; skipped without it).

A small fixture page is served on one local port and the helper on another, so the overlay's
cross-origin calls are the real thing. Previews are made-up envatousercontent.com URLs: the test reads
attributes and never needs the images to load. The browser session is named strip-* and closed.
"""
import contextlib
import functools
import io
import http.server
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import urllib.request
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "skills" / "asset-slots" / "scripts"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import slots  # noqa: E402
from test_asset_slots import make  # noqa: E402

BROWSER = shutil.which("agent-browser")

# Issue 104: counts what the overlay holds on page objects. Installed before the overlay loads; only calls made
# from overlay.js (found in the stack) are recorded, and each listener is wrapped so its runs can be counted.
PROBE = """<script>
(function () {
  var mine = function () { return /overlay\\.js/.test(new Error().stack || ''); };
  var L = [], runs = {}, timers = {}, obs = [];
  var add = EventTarget.prototype.addEventListener, rem = EventTarget.prototype.removeEventListener;
  var capOf = function (o) { return typeof o === 'object' && o ? !!o.capture : !!o; };
  EventTarget.prototype.addEventListener = function (type, fn, o) {
    if (fn && mine()) {
      if (L.some(function (r) { return r.t === this && r.type === type && r.fn === fn && r.cap === capOf(o); }, this)) return add.call(this, type, fn, o);
      var w = function (ev) { runs[type] = (runs[type] || 0) + 1; return fn.call(this, ev); };
      L.push({ t: this, type: type, fn: fn, cap: capOf(o), w: w });
      return add.call(this, type, w, o);
    }
    return add.call(this, type, fn, o);
  };
  EventTarget.prototype.removeEventListener = function (type, fn, o) {
    for (var i = 0; i < L.length; i++) if (L[i].t === this && L[i].type === type && L[i].fn === fn && L[i].cap === capOf(o)) { var w = L[i].w; L.splice(i, 1); return rem.call(this, type, w, o); }
    return rem.call(this, type, fn, o);
  };
  var st = window.setTimeout, ct = window.clearTimeout, si = window.setInterval, ci = window.clearInterval;
  window.setTimeout = function (fn, ms) { if (!mine()) return st.apply(window, arguments); var id = st(function () { delete timers[id]; fn(); }, ms); timers[id] = 't'; return id; };
  window.clearTimeout = function (id) { delete timers[id]; return ct(id); };
  window.setInterval = function (fn, ms) { if (!mine()) return si.apply(window, arguments); var id = si(fn, ms); timers[id] = 'i'; return id; };
  window.clearInterval = function (id) { delete timers[id]; return ci(id); };
  ['MutationObserver', 'ResizeObserver', 'IntersectionObserver'].forEach(function (n) {
    var Orig = window[n]; if (!Orig) return;
    window[n] = function (cb, o) {
      var inst = new Orig(cb, o);
      if (mine()) { var rec = { n: n, live: true }, d = inst.disconnect; obs.push(rec); inst.disconnect = function () { rec.live = false; return d.call(inst); }; }
      return inst;
    };
    window[n].prototype = Orig.prototype;
  });
  window.__probe = {
    counts: function () {
      // only listeners on page objects count: window, document, html, body, media queries and the page's slot elements.
      // Listeners on the overlay's own nodes go with those nodes.
      var by = {}, n = 0;
      L.forEach(function (r) {
        var t = r.t, page = t === window || t === document || t === document.body || t === document.documentElement || (window.MediaQueryList && t instanceof MediaQueryList) || (t.hasAttribute && t.hasAttribute('data-envato-slot'));
        if (!page) return;
        var k = (t === window ? 'window' : t === document ? 'document' : 'page') + ':' + r.type; by[k] = (by[k] || 0) + 1; n++;
      });
      return { listeners: n, by: by, intervals: Object.keys(timers).filter(function (k) { return timers[k] === 'i'; }).length,
        timeouts: Object.keys(timers).filter(function (k) { return timers[k] === 't'; }).length, observers: obs.filter(function (r) { return r.live; }).length };
    },
    runs: function () { return JSON.parse(JSON.stringify(runs)); }, reset: function () { runs = {}; }
  };
})();
</script>"""


PAGE = """<!doctype html><meta charset=utf-8><title>fixture</title>
<script>
window.__ASP_TEST__ = true;   // lets a test start the overlay's height animations directly (window.__aspTest)
// hydration safety: nothing in the document may change before the page has loaded
window.__first = null; window.__loadAt = null;
addEventListener('load', function () { window.__loadAt = performance.now(); });
new MutationObserver(function (ms, ob) {
  if (document.querySelector('#asp-root,.asp-slot,.asp-mbox')) { window.__first = performance.now(); ob.disconnect(); }
}).observe(document, {childList: true, subtree: true, attributes: true});
</script>
<style>body{margin:0;font-family:sans-serif}.box{width:400px;height:300px;margin:60px;position:relative}
#bg{width:400px;height:300px;margin:60px;background:#888 url(data:image/gif;base64,R0lGODlhAQABAAAAACw=) center/cover}
.tall{height:1400px}</style>
<div class=box><img id=a data-envato-slot="one" src="data:image/gif;base64,R0lGODlhAQABAAAAACw=" style="width:100%;height:100%"></div>
<div id=bg role=img data-envato-slot="two" data-envato-slot-kind="background"></div>
<div class=box><img id=c data-envato-slot="three" src="/own.jpg" style="width:100%;height:100%"></div>
<div class=tall></div>
<script src="http://127.0.0.1:HELPER/overlay.js" defer></script>"""

HELPERS = """window.T = {
  q: function (s) { return document.querySelector(s); },
  qa: function (s, r) { return Array.prototype.slice.call((r || document).querySelectorAll(s)); },
  tool: function (n) { document.querySelector('#asp-root [data-tool="' + n + '"]').click(); },
  act: function (n) { document.querySelector('#asp-root [data-act="' + n + '"]').click(); },
  set: function (k, v) { var i = document.querySelector('#asp-root input[data-k="' + k + '"]'); i.value = String(v); i.dispatchEvent(new Event('input', {bubbles: true})); },
  btn: function (v) { document.querySelector('#asp-root [data-set="' + v + '"]').click(); },
  esc: function () { document.dispatchEvent(new KeyboardEvent('keydown', {key: 'Escape', bubbles: true})); },
  ptr: function (el, t, x, y) { var r = el.getBoundingClientRect(); el.dispatchEvent(new PointerEvent(t, {bubbles: true, clientX: r.left + r.width * x, clientY: r.top + r.height * y, pointerId: 1, pointerType: 'mouse'})); },
  strip: function () { var s = document.querySelector('#asp-root .asp-strip'); return {hidden: s.hidden, state: s.dataset.state}; },
  ftrace: function (ms) { var d = document.querySelector('#asp-root .asp-drw'), h = document.documentElement, n = document.getElementById('fixednav'), out = [], t0 = performance.now();
    window.__ft = out; (function f() { out.push([Math.round(performance.now() - t0), +d.getBoundingClientRect().right.toFixed(3), +h.getBoundingClientRect().left.toFixed(3), n ? +n.getBoundingClientRect().left.toFixed(3) : +h.getBoundingClientRect().left.toFixed(3)]);
      if (performance.now() - t0 < ms) requestAnimationFrame(f); })(); },
  trace: function (ms) { var el = document.querySelector('#asp-root .asp-exp'); var out = []; var t0 = performance.now();
    window.__trace = out; (function f() { out.push(+el.getBoundingClientRect().height.toFixed(3)); if (performance.now() - t0 < ms) requestAnimationFrame(f); })(); }
};
document.addEventListener('click', function (e) { if (e.target.closest && e.target.closest('.asp-env')) e.preventDefault(); }, true);
window.__copied = null;
Object.defineProperty(navigator, 'clipboard', {value: {writeText: function (t) { window.__copied = t; return Promise.resolve(); }}, configurable: true});
'1'"""


def tip_state():
    return "JSON.stringify({on: T.q('#asp-root .asp-tip').classList.contains('asp-on'), text: T.q('#asp-root .asp-tip').textContent})"


def over(sel):
    return f"var e = T.q({json.dumps(sel)}); e.dispatchEvent(new PointerEvent('pointerover', {{bubbles: true, pointerType: 'mouse'}})); '1'"


def out(sel):
    return f"var e = T.q({json.dumps(sel)}); e.dispatchEvent(new PointerEvent('pointerout', {{bubbles: true, pointerType: 'mouse', relatedTarget: document.body}})); '1'"


class Quiet(http.server.SimpleHTTPRequestHandler):
    def log_message(self, *a):
        pass


@unittest.skipUnless(BROWSER, "agent-browser is not installed: the overlay browser test is skipped")
class StripInBrowser(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        d = Path(cls.tmp.name)
        cls.file = d / "envato-slots.json"
        site = d / "site"
        site.mkdir()
        slots.save(cls.file, {"version": 1, "slots": {}, "palette": ["#112233", "#445566", "#C1B065"]})
        data = slots.load(cls.file)
        for sid, n in (("one", 14), ("two", 4), ("three", 4)):
            s = slots.new_slot("fixture " + sid, "q", "photos", {})
            cs = [make(i) for i in range(1, n + 1)]
            for c in cs:
                c["id"] = slots.item_id(c["link"])
            s["candidates"] = cs
            data["slots"][sid] = s
        data["slots"]["three"].update(state="licensed", file="own.jpg", source="o.jpg", licensed_at="2026-01-01")
        slots.save(cls.file, data)
        cls.page_port = cls._free()
        cls.helper_port = cls._free()
        origin = f"http://127.0.0.1:{cls.page_port}"
        cls.helper = slots.serve(cls.file, cls.helper_port, {origin}, 3600)
        threading.Thread(target=cls.helper.serve_forever, daemon=True).start()
        (site / "index.html").write_text(PAGE.replace("HELPER", str(cls.helper_port)))
        (site / "own.jpg").write_bytes(b"x")
        cls.web = http.server.ThreadingHTTPServer(("127.0.0.1", cls.page_port), functools.partial(Quiet, directory=str(site)))
        threading.Thread(target=cls.web.serve_forever, daemon=True).start()
        cls.env = {**os.environ, "AGENT_BROWSER_SESSION": f"strip-test-{os.getpid()}"}
        cls.run_browser("open", f"http://127.0.0.1:{cls.page_port}/index.html")
        time.sleep(2)
        cls.run_browser("eval", HELPERS)

    @staticmethod
    def _free():
        import socket
        s = socket.socket()
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
        s.close()
        return port

    @classmethod
    def tearDownClass(cls):
        subprocess.run([BROWSER, "close"], capture_output=True, env=cls.env, timeout=30)
        cls.web.shutdown(); cls.web.server_close()
        cls.helper.shutdown(); cls.helper.server_close()
        cls.tmp.cleanup()

    @classmethod
    def run_browser(cls, *args):
        out = subprocess.run([BROWSER, *args], capture_output=True, text=True, env=cls.env, timeout=60)
        assert out.returncode == 0, out.stdout + out.stderr
        return out.stdout

    def js(self, code):
        last = self.run_browser("eval", code).strip().splitlines()[-1]
        value = json.loads(last)
        return json.loads(value) if isinstance(value, str) else value

    def wait(self, secs=0.45):
        time.sleep(secs)

    def saved(self, sid):
        time.sleep(0.8)  # the overlay saves 300 ms after the last change
        return json.loads(self.file.read_text())["slots"][sid]

    def open_slot(self, el_id, tool=None):
        self.js(f"document.getElementById('{el_id}').click(); '1'")
        self.wait(0.3)
        if tool:
            self.js(f"T.tool('{tool}'); '1'")
            self.wait(0.5)

    def close_strip(self):
        self.js("T.qa('#asp-root .asp-strip').length; document.body.dispatchEvent(new PointerEvent('pointerdown', {bubbles: true})); '1'")
        self.wait(0.4)

    # ---- the tests run in order: the page keeps its state between them ----

    def test_01_starts_after_load_and_leaves_licensed_slots_alone(self):
        r = self.js("""JSON.stringify({first: window.__first, load: window.__loadAt,
            rail: T.q('#asp-root .asp-rail-n').textContent, hidden: T.strip().hidden,
            own: T.q('#c').getAttribute('src'), cls: T.q('#c').className, op: T.q('#c').style.opacity,
            rp: T.q('#asp-root .asp-mbox, .asp-mbox img').referrerPolicy,
            srcs: T.qa('.asp-mbox > img').map(function (i) { return i.getAttribute('src'); })})""")
        self.assertIsNotNone(r["first"])
        self.assertGreaterEqual(r["first"], r["load"])  # nothing touched the page before it had loaded
        self.assertEqual(r["rail"], "3")
        self.assertTrue(r["hidden"])
        self.assertEqual((r["own"], r["cls"], r["op"]), ("/own.jpg", "", ""))  # licensed: the site draws it
        self.assertEqual(r["rp"], "no-referrer")
        self.assertEqual(len(r["srcs"]), 2)
        self.assertTrue(all("envatousercontent.com" in x for x in r["srcs"]))
        self.assertEqual(self.js("JSON.stringify(T.q('#bg').style.backgroundImage)"), "none")
        self.js("T.q('#c').click(); '1'")
        self.wait(0.3)
        self.assertTrue(self.js("JSON.stringify(T.strip().hidden)"))

    def test_02_open_close_one_at_a_time(self):
        self.open_slot("a")
        r = self.js("""JSON.stringify({s: T.strip(), open: T.q('#asp-root').classList.contains('asp-open'),
            sel: T.q('#a').classList.contains('asp-sel'), tool: T.q('[data-tool=images]').getAttribute('aria-expanded'),
            rail: getComputedStyle(T.q('#asp-root .asp-rail')).opacity,
            left: T.q('#asp-root .asp-strip').getBoundingClientRect().left, al: T.q('#a').getBoundingClientRect().left,
            top: T.q('#asp-root .asp-strip').getBoundingClientRect().top, ab: T.q('#a').getBoundingClientRect().bottom})""")
        self.assertEqual(r["s"], {"hidden": False, "state": "open"})
        self.assertTrue(r["open"] and r["sel"])
        self.assertEqual(r["tool"], "true")
        self.assertEqual(r["rail"], "1")  # the tab on the edge stays while a strip is open (the strip keeps clear of it)
        self.assertAlmostEqual(r["left"], r["al"], delta=1)  # anchored to the image's left edge
        self.assertAlmostEqual(r["top"], r["ab"] + 8, delta=2)
        self.js("T.q('#bg').click(); '1'")  # one strip at a time
        self.wait(0.4)
        r = self.js("JSON.stringify({a: T.q('#a').classList.contains('asp-sel'), b: T.q('#bg').classList.contains('asp-sel'), n: T.qa('#asp-root .asp-strip').length})")
        self.assertEqual(r, {"a": False, "b": True, "n": 1})
        # Escape closes the drawer first, then the strip, and focus returns to the slot
        self.js("T.esc(); '1'"); self.wait(0.5)
        self.assertEqual(self.js("JSON.stringify([T.strip().hidden, T.q('[data-tool=images]').getAttribute('aria-expanded')])"), [False, "false"])
        self.js("T.esc(); '1'"); self.wait(0.5)
        self.assertEqual(self.js("JSON.stringify([T.strip().hidden, document.activeElement.id])"), [True, "bg"])
        # click outside closes
        self.open_slot("bg")
        self.js("document.body.dispatchEvent(new PointerEvent('pointerdown', {bubbles: true})); '1'"); self.wait(0.4)
        self.assertTrue(self.js("JSON.stringify(T.strip().hidden)"))

    def test_03_images_grid_search_again_and_copy_fallback(self):
        self.open_slot("a")
        count = lambda: self.js("JSON.stringify([T.qa('#asp-root .asp-tile').length, T.q('#asp-root [data-act=\"more\"]').textContent.trim(), !!T.q('#asp-root .asp-more')])")
        self.assertEqual(count(), [14, "Search again", False])     # every fetched image is in the grid: no paging, no More tile
        self.js("T.act('more'); '1'"); self.wait(0.9)               # Search again opens the Search tool
        self.assertEqual(self.js("JSON.stringify([!!T.q('#asp-root #asp-sin'), T.q('#asp-root [data-tool=\"search\"]').getAttribute('aria-expanded')])"), [True, "true"])
        self.js("""var i = T.q('#asp-root #asp-sin'); i.value = 'warmer'; i.dispatchEvent(new Event('input', {bubbles: true})); T.act('send'); '1'""")
        self.wait(0.8)                                    # no Claude session is listening: Send copies the request instead
        r = self.js("JSON.stringify({c: window.__copied, st: T.q('#asp-root .asp-stx').textContent, dot: document.getElementById('asp-root').dataset.conn})")
        self.assertEqual(r, {"c": "More candidates for slot one (photo): warmer", "st": "Copied: paste it into Claude", "dot": "off"})
        self.js("T.tool('images'); '1'"); self.wait(0.9)
        # hover caption: title and author of the tile under the pointer
        self.js("T.q('#asp-root .asp-tile[data-id=\"AB00003\"]').dispatchEvent(new PointerEvent('pointerover', {bubbles: true, pointerType: 'mouse'})); '1'")
        self.assertIn("Photo number 3 by Author3", self.js("JSON.stringify(T.q('#asp-root .asp-capt').textContent)"))
        # pick, then next
        self.js("T.q('#asp-root .asp-tile[data-id=\"AB00004\"] .asp-try').click(); '1'")
        self.assertEqual(self.saved("one")["index"], 3)
        src0 = self.js("JSON.stringify(T.q('#a').previousElementSibling.querySelector('img').getAttribute('src'))")
        self.js("T.act('next'); '1'")
        r = self.js("JSON.stringify({n: T.q('#asp-root .asp-n').textContent, src: T.q('#a').previousElementSibling.querySelector('img').getAttribute('src')})")
        self.assertEqual(r["n"], "5 of 14")
        self.assertNotEqual(r["src"], src0)
        self.assertEqual(self.saved("one")["index"], 4)
        self.assertEqual(self.js("JSON.stringify(T.q('#asp-root .asp-env').href.indexOf('elements.envato.com') > 0)"), True)

    def test_04_position_puck_zoom_fit_flip_radius(self):
        self.js("T.tool('position'); '1'"); self.wait(0.6)
        self.js("T.ptr(T.q('#a'), 'pointerdown', .2, .8); T.ptr(T.q('#a'), 'pointermove', .25, .75); T.ptr(T.q('#a'), 'pointerup', .25, .75); '1'")
        img = "T.q('#a').previousElementSibling.querySelector('img')"
        r = self.js(f"JSON.stringify({{pos: {img}.style.objectPosition, puck: getComputedStyle(T.q('.asp-puck')).opacity}})")
        self.assertEqual(r, {"pos": "25% 75%", "puck": "1"})
        self.js("T.set('zoom', 200); T.btn('fit:contain'); T.btn('flip:toggle'); T.set('radius', 24); '1'")
        r = self.js(f"JSON.stringify({{tf: {img}.style.transform, fit: {img}.style.objectFit, clip: {img}.parentNode.style.clipPath}})")
        self.assertEqual(r, {"tf": "scale(2) scaleX(-1)", "fit": "contain", "clip": "inset(0px round 24px)"})
        s = self.saved("one")
        self.assertEqual(s["crop"], {"x": 25, "y": 75, "zoom": 2})
        self.assertEqual((s["look"]["fit"], s["look"]["flip"], s["look"]["radius"]), ("fit", True, 24))

    def test_05_colour_swatches_tint_and_duotone(self):
        self.js("T.tool('colour'); '1'"); self.wait(0.6)
        img = "T.q('#a').previousElementSibling.querySelector('img')"
        self.js("T.btn('mono:toggle'); T.set('sat', 150); T.set('warmth', 40); '1'")
        self.js("T.btn('tone:tint'); '1'"); self.wait(0.4)
        r = self.js("""JSON.stringify({sw: T.qa('#asp-root [data-set^="tint:"]').map(function (b) { return b.dataset.sw; }),
            tint: T.q('#a').previousElementSibling.querySelector('.asp-tint').style.display})""")
        self.assertEqual(r["sw"], ["#112233", "#445566", "#C1B065"])  # the slot file's palette
        self.assertEqual(r["tint"], "block")
        self.js("T.btn('tint:#445566'); T.set('tintStrength', 55); '1'")
        self.js("T.btn('tone:duo'); '1'"); self.wait(0.4)
        self.js("T.btn('duoS:#112233'); T.btn('duoH:#C1B065'); '1'")
        r = self.js(f"""JSON.stringify({{filter: {img}.style.filter, f: !!document.getElementById('asp-duo-one'),
            tv: T.qa('#asp-duo-one feFuncR, #asp-duo-one feFuncB').map(function (n) {{ return n.getAttribute('tableValues'); }})}})""")
        self.assertRegex(r["filter"], r'url\("?#asp-duo-one"?\)')
        self.assertNotIn("grayscale", r["filter"])  # duotone replaces black and white
        self.assertTrue(r["f"])
        self.assertEqual(r["tv"], ["0.0667 0.7569", "0.2000 0.3961"])
        look = self.saved("one")["look"]
        self.assertEqual((look["bw"], look["saturation"], look["warmth"]), (True, 150, 40))
        self.assertEqual(look["tone"], {"mode": "duotone", "tint": "#445566", "strength": 55, "shadows": "#112233", "highlights": "#C1B065"})
        self.js("T.act('reset'); '1'"); self.wait(0.4)  # the drawer's own Reset
        self.assertEqual(self.js(f"JSON.stringify({img}.style.filter)"), "saturate(100%) brightness(100%) contrast(100%)")

    def test_06_scrim_dial_and_effects(self):
        self.js("T.tool('scrim'); '1'"); self.wait(0.6)
        scrim = "T.q('#a').previousElementSibling.querySelector('.asp-scrim').style.background"
        self.assertEqual(self.js(f"JSON.stringify({scrim})"), "none")
        self.js("T.q('#asp-root .asp-dial').focus(); T.q('#asp-root .asp-dial').dispatchEvent(new KeyboardEvent('keydown', {key: 'End', bubbles: true})); '1'")
        before = self.js(f"JSON.stringify({scrim})")
        self.assertIn("linear-gradient(90deg", before)  # dark end at 270 -> gradient direction 90
        self.js("T.q('#asp-root .asp-dial').dispatchEvent(new KeyboardEvent('keydown', {key: 'ArrowRight', bubbles: true})); '1'")
        after = self.js(f"JSON.stringify({scrim})")
        self.assertNotEqual(before, after)
        self.assertIn("linear-gradient(95deg", after)
        self.assertEqual(self.js("JSON.stringify(T.q('#asp-root .asp-dial').getAttribute('aria-valuenow'))"), "275")
        self.js("T.set('scrimStrength', 80); T.set('scrimReach', 70); '1'")
        s = self.saved("one")["look"]["scrim"]
        self.assertEqual(s, {"on": True, "angle": 275, "strength": 80, "reach": 70})
        self.js("T.tool('effects'); '1'"); self.wait(0.6)
        self.js("T.set('opacity', 60); T.set('blur', 4); T.set('vignette', 30); '1'")
        r = self.js("JSON.stringify({op: T.q('#a').previousElementSibling.style.opacity, f: T.q('#a').previousElementSibling.querySelector('img').style.filter, v: T.q('#a').previousElementSibling.querySelector('.asp-vig').style.background})")
        self.assertEqual(r["op"], "0.6")
        self.assertIn("blur(4px)", r["f"])
        self.assertIn("rgba(0, 0, 0, 0.3)", r["v"])
        self.assertEqual(self.saved("one")["look"]["effects"], {"opacity": 60, "blur": 4, "vignette": 30})

    def test_07_compare_lock_and_envato(self):
        self.js("T.act('compare'); '1'"); self.wait(0.4)
        r = self.js("""JSON.stringify({pressed: T.q('[data-act=compare]').getAttribute('aria-pressed'),
            f: getComputedStyle(T.q('#a').previousElementSibling.querySelector('img')).filter,
            badge: getComputedStyle(T.q('#a').nextElementSibling.querySelector('.asp-orig')).opacity,
            op: getComputedStyle(T.q('#a').previousElementSibling).opacity})""")
        self.assertEqual(r, {"pressed": "true", "f": "none", "badge": "1", "op": "1"})
        self.js("T.act('compare'); '1'"); self.wait(0.4)
        self.assertEqual(self.js("JSON.stringify(getComputedStyle(T.q('#a').nextElementSibling.querySelector('.asp-orig')).opacity)"), "0")
        self.js("T.act('lock'); '1'")
        self.assertEqual(self.saved("one")["state"], "locked")
        self.assertEqual(self.js("JSON.stringify(T.q('[data-act=lock]').getAttribute('aria-pressed'))"), "true")
        self.js("T.tool('images'); '1'"); self.wait(0.7)
        self.assertTrue(self.js("JSON.stringify(T.qa('#asp-root .asp-try').every(function (b) { return b.disabled; }))"))
        r = self.js("""JSON.stringify({t: T.q('#asp-root .asp-env').target, rel: T.q('#asp-root .asp-env').rel,
            tip: T.q('#asp-root .asp-env').dataset.tip, dl: T.q('#asp-root .asp-env').dataset.dl,
            href: T.q('#asp-root .asp-env').href.slice(0, 28)})""")
        self.assertEqual((r["t"], r["dl"], r["href"]), ("_blank", "0", "https://elements.envato.com/"))
        self.assertIn("noopener", r["rel"])
        self.assertIn("Watermarked preview, for choosing only", r["tip"])
        self.js("T.act('download'); '1'")
        self.assertEqual(self.saved("one")["state"], "accepted")
        self.assertEqual(self.js("JSON.stringify(T.q('#asp-root .asp-env').dataset.dl)"), "1")
        self.js("T.act('lock'); '1'")  # unlocking returns an accepted slot to draft
        self.assertEqual(self.saved("one")["state"], "draft")

    def test_08_drawer_height_eases_to_its_end(self):
        self.open_slot("bg", "colour")
        self.wait(0.6)

        def check(samples, final, what, rising=False):
            self.assertGreaterEqual(len(samples), 8, f"{what}: the motion should span several frames")
            self.assertAlmostEqual(samples[-1], final, delta=0.6, msg=what)
            n = next(i for i, v in enumerate(samples) if abs(v - final) < 0.01)  # first frame at the end value
            steps = [abs(samples[i] - samples[i - 1]) for i in range(1, n + 1)]
            if os.environ.get("STRIP_TRACE"):
                print(f"\n{what}: {len(samples)} frames, motion ends at frame {n}: {samples[max(0, n - 6):n + 1]}, steps {[round(x, 2) for x in steps[-5:]]}")
            self.assertGreater(len(steps), 4, what)
            self.assertLessEqual(steps[-1], steps[-2] + 0.75, f"{what}: a step at the very end ({steps[-4:]})")
            self.assertLess(steps[-1], 2.0, f"{what}: the last frame still moves a lot ({steps[-3:]})")
            moving = [s for s in samples[: n + 1]]
            if rising:
                downs = [i for i in range(1, len(moving)) if moving[i] < moving[i - 1] - 0.01]
                self.assertEqual(downs, [], f"{what}: the height should only rise")
            else:
                ups = [i for i in range(1, len(moving)) if moving[i] > moving[i - 1] + 0.01]
                self.assertEqual(ups, [], f"{what}: the height should only fall")

        # close the Colour drawer
        full = self.js("JSON.stringify(T.q('#asp-root .asp-exp').getBoundingClientRect().height)")
        self.assertGreater(full, 120)
        self.js("T.trace(900); T.tool('colour'); '1'")
        self.wait(1.2)
        check(self.js("JSON.stringify(window.__trace)"), 0, "close")
        # open Colour again, then switch to the shorter Images drawer
        self.js("T.tool('colour'); '1'"); self.wait(0.7)
        self.js("T.trace(1000); T.tool('position'); '1'")
        self.wait(1.3)
        final = self.js("JSON.stringify(T.q('#asp-root .asp-exp-in').getBoundingClientRect().height)")
        self.assertLess(final, full)
        check(self.js("JSON.stringify(window.__trace)"), final, "switch to a shorter drawer")
        # and to the taller Images drawer (the shortlist): the height only rises, and ends gently
        self.js("T.trace(1000); T.tool('images'); '1'")
        self.wait(1.3)
        final2 = self.js("JSON.stringify(T.q('#asp-root .asp-exp-in').getBoundingClientRect().height)")
        self.assertGreater(final2, final)
        check(self.js("JSON.stringify(window.__trace)"), final2, "switch to the taller Images drawer", rising=True)
        # the drawer's height is back to auto, with its padding inside the animating element
        self.assertEqual(self.js("JSON.stringify([T.q('#asp-root .asp-exp').style.height, getComputedStyle(T.q('#asp-root .asp-exp')).paddingTop])"), ["auto", "0px"])
        self.close_strip()

    def test_09_phone_sheet_and_keep_in_view(self):
        self.run_browser("set", "viewport", "390", "800")
        self.wait(0.8)
        self.open_slot("a", "colour")
        self.wait(0.6)
        r = self.js("""JSON.stringify({pos: getComputedStyle(T.q('#asp-root .asp-strip')).position,
            bottom: T.q('#asp-root .asp-strip').getBoundingClientRect().bottom, h: innerHeight,
            expTop: T.q('#asp-root .asp-exp').getBoundingClientRect().top, rowTop: T.q('#asp-root .asp-row').getBoundingClientRect().top})""")
        self.assertEqual(r["pos"], "fixed")
        self.assertAlmostEqual(r["bottom"], r["h"], delta=1.5)  # pinned to the bottom
        self.assertLess(r["expTop"], r["rowTop"])  # the drawer grows upward, above the icon row
        self.close_strip()
        self.run_browser("set", "viewport", "1280", "720")
        self.wait(0.8)
        # a drawer that would open past the window bottom scrolls the page just enough
        self.js("T.q('#c').scrollIntoView(); window.scrollBy(0, 0); document.getElementById('bg').scrollIntoView({block: 'end'}); '1'")
        self.wait(0.3)
        self.open_slot("bg", "colour")
        self.wait(1.2)
        self.assertLessEqual(self.js("JSON.stringify(T.q('#asp-root .asp-strip').getBoundingClientRect().bottom)"), 720 - 15)
        self.close_strip()

    def test_09a_phone_tool_row_fits_and_compare_lock_live_in_a_menu(self):
        """Issue 136: on a phone the row holds the tools, a More menu and Envato inside the screen; Compare and Lock sit in the menu."""
        row_fit = """JSON.stringify({w: innerWidth, kids: T.qa('#asp-root .asp-row > *, #asp-root .asp-row > .asp-mw > *').filter(function (n) { return n.offsetParent !== null && !n.classList.contains('asp-menu'); }).map(function (n) { var r = n.getBoundingClientRect(); return [n.className, Math.round(r.left * 10) / 10, Math.round(r.right * 10) / 10]; }),
            more: getComputedStyle(T.q('#asp-root .asp-mw')).display, cmp: getComputedStyle(T.q('#asp-root .asp-row > [data-act=compare]')).display})"""
        for width in (390, 360):
            self.run_browser("set", "viewport", str(width), "800")
            self.wait(0.8)
            self.open_slot("a")
            r = self.js(row_fit)
            self.assertEqual(r["more"], "block")
            self.assertEqual(r["cmp"], "none")
            names = [k[0] for k in r["kids"]]
            self.assertIn("asp-env", " ".join(names))
            self.assertIn("asp-mbtn", " ".join(names))
            for cls, left, right in r["kids"]:
                self.assertGreaterEqual(left, 0, f"{width}px {cls}")
                self.assertLessEqual(right, width - 4, f"{width}px: {cls} reaches {right}")
            self.close_strip()
        self.run_browser("set", "viewport", "390", "800")
        self.wait(0.8)
        self.open_slot("a")
        more = "T.q('#asp-root .asp-mbtn')"
        menu = "T.q('#asp-root .asp-menu')"
        state = f"JSON.stringify({{open: {menu}.dataset.open, exp: {more}.getAttribute('aria-expanded'), vis: getComputedStyle({menu}).visibility}})"
        self.assertEqual(self.js(state), {"exp": "false", "vis": "hidden"})
        self.assertEqual(self.js(f"JSON.stringify([{more}.getAttribute('aria-haspopup'), T.qa('#asp-root .asp-mi').map(function (n) {{ return n.getAttribute('role'); }})])"), ["menu", ["menuitemcheckbox", "menuitemcheckbox"]])
        # Compare from the menu does what the row button does
        self.js(f"{more}.click(); '1'"); self.wait(0.4)
        self.assertEqual(self.js(state), {"open": "1", "exp": "true", "vis": "visible"})
        self.js("T.q('#asp-root .asp-mi[data-act=compare]').click(); '1'"); self.wait(0.4)
        r = self.js("""JSON.stringify({row: T.q('#asp-root .asp-row > [data-act=compare]').getAttribute('aria-pressed'), mi: T.q('#asp-root .asp-mi[data-act=compare]').getAttribute('aria-checked'),
            txt: T.q('#asp-root .asp-mi[data-act=compare] .asp-ms').textContent, badge: getComputedStyle(T.q('#a').nextElementSibling.querySelector('.asp-orig')).opacity,
            open: T.q('#asp-root .asp-menu').dataset.open})""")
        self.assertEqual(r, {"row": "true", "mi": "true", "txt": "Original shown", "badge": "1", "open": "0"})
        self.js(f"{more}.click(); T.q('#asp-root .asp-mi[data-act=compare]').click(); '1'"); self.wait(0.4)
        self.assertEqual(self.js("JSON.stringify(T.q('#asp-root .asp-row > [data-act=compare]').getAttribute('aria-pressed'))"), "false")
        # Lock from the menu freezes the slot, the menu shows it, and the row button agrees
        self.js(f"{more}.click(); T.q('#asp-root .asp-mi[data-act=lock]').click(); '1'")
        self.assertEqual(self.saved("one")["state"], "locked")
        self.js(f"{more}.click(); '1'"); self.wait(0.4)
        r = self.js("""JSON.stringify({mi: T.q('#asp-root .asp-mi[data-act=lock]').getAttribute('aria-checked'), t: T.q('#asp-root .asp-mi[data-act=lock] .asp-mt').textContent,
            s: T.q('#asp-root .asp-mi[data-act=lock] .asp-ms').textContent, row: T.q('#asp-root .asp-row > [data-act=lock]').getAttribute('aria-pressed')})""")
        self.assertEqual(r, {"mi": "true", "t": "Unlock", "s": "Locked", "row": "true"})
        # by keyboard: arrows move, Escape closes and returns the focus to the button, a second Escape leaves the strip alone
        self.js(f"{more}.focus(); document.activeElement.dispatchEvent(new KeyboardEvent('keydown', {{key: 'Escape', bubbles: true}})); '1'"); self.wait(0.4)
        self.assertEqual(self.js(state)["open"], "0")
        self.assertEqual(self.js("JSON.stringify(T.strip().hidden)"), False)
        key = "document.activeElement.dispatchEvent(new KeyboardEvent('keydown', {key: '%s', bubbles: true}));"
        self.js(f"{more}.dispatchEvent(new MouseEvent('click', {{bubbles: true, detail: 0}})); '1'"); self.wait(0.4)
        act = "JSON.stringify(document.activeElement.dataset.act)"
        self.assertEqual(self.js(act), "compare")
        self.js(key % "ArrowDown" + " '1'"); self.assertEqual(self.js(act), "lock")
        self.js(key % "ArrowDown" + " '1'"); self.assertEqual(self.js(act), "compare")
        self.js(key % "ArrowUp" + " '1'"); self.assertEqual(self.js(act), "lock")
        self.js(key % "Escape" + " '1'"); self.wait(0.4)
        self.assertEqual(self.js(state), {"open": "0", "exp": "false", "vis": "hidden"})
        self.assertEqual(self.js("JSON.stringify(document.activeElement.className.indexOf('asp-mbtn') >= 0)"), True)
        self.assertEqual(self.js("JSON.stringify(T.strip().hidden)"), False)
        # outside tap closes it
        self.js(f"{more}.click(); '1'"); self.wait(0.4)
        self.js("T.q('#asp-root .asp-row').dispatchEvent(new PointerEvent('pointerdown', {bubbles: true})); '1'"); self.wait(0.4)
        self.assertEqual(self.js(state)["open"], "0")
        self.assertEqual(self.js("JSON.stringify(T.strip().hidden)"), False)
        self.js(f"{more}.click(); '1'"); self.wait(0.4)
        self.js("document.body.dispatchEvent(new PointerEvent('pointerdown', {bubbles: true})); '1'"); self.wait(0.6)
        self.assertEqual(self.js(state)["open"], "0")
        self.open_slot("a")
        # open and close ease out with no step at the end, and the menu never changes size
        for what, start in (("close", True), ("open", False)):
            if start:
                self.js(f"{more}.click(); '1'"); self.wait(0.5)
            self.js(f"""window.__m = []; var m = {menu}, t0 = performance.now(); {more}.click();
                (function f() {{ var cs = getComputedStyle(m); window.__m.push([+cs.opacity, cs.visibility, m.offsetHeight]); if (performance.now() - t0 < 500) requestAnimationFrame(f); }})(); '1'""")
            self.wait(0.9)
            m = self.js("JSON.stringify(window.__m)")
            ops = [x[0] for x in m]
            self.assertEqual({x[2] for x in m}, {m[0][2]}, f"{what}: the menu changed size")
            self.assertTrue(all(abs(ops[i] - ops[i - 1]) < 0.5 for i in range(1, len(ops))), f"{what}: {ops}")
            if what == "close":
                n = next(i for i, x in enumerate(m) if x[1] == "hidden")
                self.assertLess(ops[n], 0.03, f"close: hidden while still showing at {ops[n]}")
                self.assertEqual(ops[-1], 0)
            else:
                self.assertEqual(ops[-1], 1)
        self.js(f"{more}.click(); '1'"); self.wait(0.5)
        self.js("T.act('lock'); '1'"); self.assertEqual(self.saved("one")["state"], "draft")
        self.close_strip()
        # desktop: no menu button, Compare and Lock stay in the row
        self.run_browser("set", "viewport", "1280", "720")
        self.wait(0.8)
        self.open_slot("a")
        r = self.js("""JSON.stringify({more: getComputedStyle(T.q('#asp-root .asp-mw')).display, cmp: getComputedStyle(T.q('#asp-root .asp-row > [data-act=compare]')).display,
            lock: getComputedStyle(T.q('#asp-root .asp-row > [data-act=lock]')).display, seps: T.qa('#asp-root .asp-row > .asp-sep').filter(function (n) { return n.offsetParent !== null; }).length})""")
        self.assertEqual(r, {"more": "none", "cmp": "flex", "lock": "flex", "seps": 3})
        self.close_strip()

    def test_09b_preview_mark_tooltips_and_the_cleaner_panes(self):
        """Issue 101: a Preview mark on every preview (never on a licensed slot), one tooltip system, less small text."""
        self.close_strip()
        r = self.js("""JSON.stringify({n: T.qa('.asp-pv').length, labels: T.qa('.asp-pv').map(function (p) { return p.getAttribute('aria-label'); }), txt: T.qa('.asp-pv').map(function (p) { return p.textContent; }),
            licensed: !!T.q('#c').parentNode.querySelector('.asp-pv'), boxes: T.qa('.asp-pv').map(function (p) { var h = p.parentNode.getBoundingClientRect(), r = p.getBoundingClientRect();
              return [r.left > h.left + h.width / 2, r.top > h.top + h.height / 2, r.right <= h.right, r.bottom <= h.bottom]; })})""")
        self.assertEqual(r["n"], 2)                                                  # slots one and two are previews; three is licensed
        self.assertFalse(r["licensed"])
        self.assertEqual(r["txt"], ["Preview", "Preview"])
        self.assertTrue(all(x.startswith("Preview: Watermarked Envato preview, for choosing only") for x in r["labels"]))
        self.assertEqual(r["boxes"], [[True, True, True, True]] * 2)                 # the bottom right corner; Original sits top left
        self.js(over(".asp-pv")); self.wait(0.7)
        t = self.js(tip_state())
        self.assertTrue(t["on"]); self.assertIn("Watermarked Envato preview, for choosing only", t["text"])
        self.js(out(".asp-pv")); self.wait(0.3)
        self.assertFalse(self.js(tip_state())["on"])
        # compare shows the original, so the mark steps aside
        self.open_slot("a")
        self.js("T.act('compare'); '1'"); self.wait(0.4)
        self.assertEqual(self.js("JSON.stringify(getComputedStyle(T.q('.asp-pv')).opacity)"), "0")
        self.js("T.act('compare'); '1'"); self.wait(0.3)
        # the phone sheet: the mark is there too
        self.close_strip()
        self.run_browser("set", "viewport", "390", "800"); self.wait(0.8)
        r = self.js("""JSON.stringify(T.qa('.asp-pv').map(function (p) { var s = getComputedStyle(p), r = p.getBoundingClientRect(), h = p.parentNode.getBoundingClientRect(); return [s.display !== 'none', s.opacity, r.width > 20 && r.right <= h.right && r.bottom <= h.bottom]; }))""")
        self.assertEqual(r, [[True, "1", True]] * 2)
        self.run_browser("set", "viewport", "1280", "720"); self.wait(0.8)
        # a tooltip for controls outside the toolbar: an info mark and Reset, by hover, focus and Escape
        self.open_slot("a", "position")
        r = self.js("""JSON.stringify({info: T.q('#asp-root .asp-pane .asp-info').getAttribute('aria-label'), tip: T.q('#asp-root .asp-pane .asp-info').dataset.tip,
            rst: [T.q('#asp-root [data-act=reset]').getAttribute('aria-label'), T.q('#asp-root [data-act=reset]').dataset.tip, T.q('#asp-root [data-act=reset]').innerText],
            lbs: T.qa('#asp-root .asp-pane .asp-lb').map(function (b) { return b.textContent; }), text: T.q('#asp-root .asp-exp').innerText, titles: T.qa('#asp-root [title]').length})""")
        self.assertEqual(r["info"], "Drag the puck or click the image"); self.assertEqual(r["tip"], r["info"])
        self.assertEqual(r["rst"], ["Reset", "Reset to defaults", ""])               # icon only on a pointer device, named for assistive tech
        self.assertEqual(r["lbs"], [])
        self.assertIn("Radius", r["text"]); self.assertNotIn("Corner radius", r["text"]); self.assertNotIn("Drag the puck", r["text"])
        self.assertEqual(r["titles"], 0)                                             # no browser title tooltips left
        self.js(over("#asp-root .asp-pane .asp-info")); self.wait(0.7)
        t = self.js(tip_state()); self.assertTrue(t["on"]); self.assertEqual(t["text"], "Drag the puck or click the image")
        self.js(out("#asp-root .asp-pane .asp-info")); self.wait(0.3)
        self.assertFalse(self.js(tip_state())["on"])
        self.js(over("#asp-root [data-act=reset]")); self.wait(0.7)
        self.assertEqual(self.js(tip_state()), {"on": True, "text": "Reset to defaults"})
        self.js("T.esc(); '1'"); self.wait(0.2)
        self.assertFalse(self.js(tip_state())["on"])                                 # Escape dismisses it
        self.js("T.tool('position'); '1'"); self.wait(0.7)                           # Escape closed the drawer
        self.js("var i = T.q('#asp-root .asp-pane .asp-info'); i.focus(); '1'"); self.wait(0.4)
        if self.js("JSON.stringify(T.q('#asp-root .asp-pane .asp-info').matches(':focus-visible'))"):
            self.assertTrue(self.js(tip_state())["on"])                              # keyboard focus shows it
        self.js("document.activeElement.blur(); '1'"); self.wait(0.3)
        self.assertFalse(self.js(tip_state())["on"])
        # Reset sits at the right end of a row that has other controls, in every pane: no footer row holds only Reset or an info mark
        for tool in ("colour", "scrim", "effects", "position"):
            self.js(f"T.tool('{tool}'); '1'"); self.wait(0.7)
            r = self.js("""JSON.stringify((function () { var b = T.q('#asp-root [data-act=reset]'), p = T.q('#asp-root .asp-pane').getBoundingClientRect(), r = b.getBoundingClientRect(), f = b.closest('.asp-foot');
              return {right: p.right - r.right, sibs: b.parentNode.children.length, lone: !!f && f.querySelectorAll('button,input').length < 2}; })())""")
            self.assertLess(r["right"], 20, tool); self.assertGreater(r["sibs"], 1, tool); self.assertFalse(r["lone"], tool)
        self.js("T.tool('colour'); '1'"); self.wait(0.6)
        r = self.js("JSON.stringify({lbs: T.qa('#asp-root .asp-pane .asp-lb').filter(function (b) { return b.offsetParent; }).map(function (b) { return b.textContent; })})")
        self.assertEqual(r["lbs"], [])                                               # Tone, Colour: gone (Shadows and Highlights show only for Duotone)
        self.close_strip()

    def test_10_look_persists_in_the_slot_file(self):
        one = json.loads(self.file.read_text())["slots"]["one"]
        self.assertEqual(one["crop"], {"x": 25, "y": 75, "zoom": 2})
        look = one["look"]
        self.assertEqual((look["fit"], look["flip"], look["radius"]), ("fit", True, 24))
        self.assertEqual(look["effects"], {"opacity": 60, "blur": 4, "vignette": 30})
        self.assertEqual(look["scrim"]["angle"], 275)
        self.assertEqual(json.loads(self.file.read_text())["slots"]["three"]["state"], "licensed")
        slots.load(self.file)  # and the whole file still validates

    def test_11_overlay_refuses_non_localhost(self):
        js = (ROOT / "skills" / "asset-slots" / "scripts" / "overlay.js").read_text()
        self.assertIn("host !== 'localhost' && host !== '127.0.0.1'", js)


KEEP_JS = """window.K = { st: function () { var q = T.q, qa = T.qa, on = q('#asp-root .asp-tile[data-on="1"]');
  return JSON.stringify({ cnt: q('#asp-root .asp-cnt').textContent,
    flt: qa('#asp-root [data-flt]').map(function (b) { return b.textContent + (b.getAttribute('aria-pressed') === 'true' ? '*' : ''); }),
    shown: qa('#asp-root .asp-tile').filter(function (d) { return !d.hidden; }).map(function (d) { return d.dataset.id; }),
    all: qa('#asp-root .asp-tile').map(function (d) { return d.dataset.id; }),
    kept: qa('#asp-root .asp-tile[data-kept="1"]').map(function (d) { return d.dataset.id; }),
    cur: on ? on.dataset.id : null, n: q('#asp-root .asp-n').textContent, cap: q('#asp-root .asp-capt').textContent,
    rm: q('#asp-root .asp-rmt').textContent, undo: q('#asp-root [data-act="undo"]').disabled, restoreAll: q('#asp-root [data-act="restoreall"]').disabled,
    clr: q('#asp-root [data-act="clear"]').textContent.trim(), clrOff: q('#asp-root [data-act="clear"]').getAttribute('aria-disabled'),
    clrTip: q('#asp-root [data-act="clear"]').dataset.tip }); },
  tile: function (id) { return document.querySelector('#asp-root .asp-tile[data-id="' + id + '"]'); },
  pin: function (id) { K.tile(id).querySelector('.asp-pin').click(); },
  x: function (id) { K.tile(id).querySelector('.asp-x').click(); },
  flt: function (f) { document.querySelector('#asp-root [data-flt="' + f + '"]').click(); },
  post: function (body) { return fetch(location.origin.replace(/:\\d+$/, ':HELPER') + '/api/slots/one', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) }).then(function (r) { window.__post = r.status; }); } };
'1'"""

WHYS = {"AB00001": "author", "AB00002": "series", "AB00003": "terms"}
KEPT0 = ["AB00002", "AB00004", "AB00006"]


@unittest.skipUnless(BROWSER, "agent-browser is not installed: the overlay browser test is skipped")
class KeepersInBrowser(unittest.TestCase):
    """Issue 107: the Images drawer as a shortlist (keep, filter, remove, undo, search again), by mouse, keyboard and on a phone."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        d = Path(cls.tmp.name)
        cls.file = d / "envato-slots.json"
        site = d / "site"
        site.mkdir()
        slots.save(cls.file, {"version": 1, "slots": {}})
        data = slots.load(cls.file)
        for sid, n in (("one", 18), ("two", 4)):
            s = slots.new_slot("fixture " + sid, "q", "photos", {})
            cs = [make(i) for i in range(1, n + 1)]
            for c in cs:
                c["id"] = slots.item_id(c["link"])
                if sid == "one" and c["id"] in WHYS:
                    c["why"] = WHYS[c["id"]]
                if sid == "one" and c["id"] in KEPT0:
                    c["kept"] = True
            s["candidates"] = cs
            data["slots"][sid] = s
        data["slots"]["one"]["index"] = 1
        slots.save(cls.file, data)
        cls.page_port, cls.helper_port = StripInBrowser._free(), StripInBrowser._free()
        origin = f"http://127.0.0.1:{cls.page_port}"
        cls.helper = slots.serve(cls.file, cls.helper_port, {origin}, 3600)
        threading.Thread(target=cls.helper.serve_forever, daemon=True).start()
        (site / "index.html").write_text(PAGE.replace("HELPER", str(cls.helper_port)))
        (site / "own.jpg").write_bytes(b"x")
        cls.web = http.server.ThreadingHTTPServer(("127.0.0.1", cls.page_port), functools.partial(Quiet, directory=str(site)))
        threading.Thread(target=cls.web.serve_forever, daemon=True).start()
        cls.env = {**os.environ, "AGENT_BROWSER_SESSION": f"keepers-test-{os.getpid()}"}
        cls.run_browser("open", f"http://127.0.0.1:{cls.page_port}/index.html")
        time.sleep(2)
        cls.run_browser("eval", HELPERS)
        cls.run_browser("eval", KEEP_JS.replace("HELPER", str(cls.helper_port)))

    tearDownClass = classmethod(StripInBrowser.tearDownClass.__func__)
    run_browser = classmethod(StripInBrowser.run_browser.__func__)
    js = StripInBrowser.js
    saved = StripInBrowser.saved
    open_slot = StripInBrowser.open_slot
    close_strip = StripInBrowser.close_strip

    # Issue 150: on a busy machine a fixed sleep can end before the drawer settles, and the tests share one page in order.
    # Every wait now also waits for the overlay to be still, and once a test fails the later ones are skipped by name
    # rather than run on the state it left behind.
    broken = None

    def setUp(self):
        if type(self).broken:
            self.skipTest(f"{type(self).broken} failed, and this test starts from the state it leaves")

    def run(self, result=None):
        # counted on the result, which every Python version keeps; _outcome.success no longer says whether a test failed
        before = (len(result.failures) + len(result.errors)) if result is not None else 0
        result = super().run(result)
        if result is not None and len(result.failures) + len(result.errors) > before:
            type(self).broken = self._testMethodName
        return result

    QUIET = """JSON.stringify((function () { var x = T.q('#asp-root .asp-exp'), s = T.q('#asp-root .asp-strip'), open = !!s && !s.hidden;
        var moving = document.getAnimations().filter(function (a) { var t = a.effect && a.effect.target;
            return a.playState === 'running' && t && t.closest && t.closest('#asp-root') && a.effect.getComputedTiming().iterations !== Infinity; }).length;
        return [open && x && x.style.visibility !== 'hidden' ? x.style.height || 'auto' : 'auto', moving, open ? Math.round(s.getBoundingClientRect().top) : -1, Math.round(scrollY), innerWidth, innerHeight]; })())"""

    def quiet(self, secs=10):
        """Wait until the overlay is still: the drawer back at its natural height, no animation of its own running,
        and the strip, the page scroll and the window size unchanged across two reads."""
        end, last = time.time() + secs, None
        while time.time() < end:
            now = self.js(self.QUIET)
            if now[0] == "auto" and now[1] == 0 and now == last:
                return
            last = now
            time.sleep(0.1)
        self.fail(f"the overlay never settled: {last}")

    def wait(self, secs=0.45):
        time.sleep(secs)
        self.quiet()

    def viewport(self, w, h):
        self.run_browser("set", "viewport", str(w), str(h))
        end = time.time() + 10
        while self.js("JSON.stringify([innerWidth, innerHeight])") != [w, h]:
            if time.time() > end:
                self.fail(f"the window never became {w} x {h}")
            time.sleep(0.1)
        self.wait(0.3)

    def st(self):
        return self.js("K.st()")

    def key(self, name):
        self.run_browser("press", name)
        time.sleep(0.35)

    def focused(self):
        return self.js("JSON.stringify(document.activeElement.closest('.asp-tile') ? document.activeElement.closest('.asp-tile').dataset.id + ':' + document.activeElement.className : document.activeElement.tagName)")

    def trace_check(self, samples, what, rising):
        final = samples[-1]
        self.assertGreaterEqual(len(samples), 8, f"{what}: the motion should span several frames")
        n = next(i for i, v in enumerate(samples) if abs(v - final) < 0.01)
        steps = [abs(samples[i] - samples[i - 1]) for i in range(1, n + 1)]
        self.assertGreater(len(steps), 3, what)
        self.assertLessEqual(steps[-1], steps[-2] + 0.75, f"{what}: a step at the very end ({steps[-4:]})")
        self.assertLess(steps[-1], 2.0, f"{what}: the last frame still moves a lot ({steps[-3:]})")
        moving = samples[: n + 1]
        wrong = [i for i in range(1, len(moving)) if (moving[i] < moving[i - 1] - 0.01 if rising else moving[i] > moving[i - 1] + 0.01)]
        self.assertEqual(wrong, [], f"{what}: the height should only {'rise' if rising else 'fall'}")
        if os.environ.get("STRIP_TRACE"):
            print(f"\n{what}: {len(samples)} frames, ends at frame {n}: {samples[max(0, n - 6):n + 1]}, steps {[round(x, 2) for x in steps[-5:]]}")

    def settle_trace(self, code, secs=1.6):
        # traced for 1.5 s, well past the motion, so a slow frame cannot end the trace before the drawer settles
        self.js(f"T.trace(1500); {code}; '1'")
        time.sleep(secs)
        self.quiet()
        return self.js("JSON.stringify(window.__trace)")

    # ---- in order: the page keeps its state between the tests ----

    def test_01_big_thumbnails_three_across_and_the_header(self):
        self.viewport(1280, 720)
        self.open_slot("a")
        r = self.js("""JSON.stringify({tiles: T.qa('#asp-root .asp-tile').map(function (d) { var b = d.getBoundingClientRect(); return [Math.round(b.left), Math.round(b.top), b.width]; }).slice(0, 6),
            n: T.qa('#asp-root .asp-tile').length, g: T.q('#asp-root .asp-grid').getBoundingClientRect().height, sh: T.q('#asp-root .asp-grid').scrollHeight, ch: T.q('#asp-root .asp-grid').clientHeight,
            oy: getComputedStyle(T.q('#asp-root .asp-grid')).overflowY, strip: T.q('#asp-root .asp-strip').getBoundingClientRect().toJSON(), img: T.q('#a').getBoundingClientRect().toJSON(),
            ih: innerHeight, pv: !!T.q('.asp-pv'), pvTip: T.q('.asp-pv').dataset.tip.length > 10, old: T.qa('#asp-root .asp-th, #asp-root .asp-more').length})""")
        w = [t[2] for t in r["tiles"]]
        self.assertTrue(all(105 <= x <= 114 for x in w), w)                   # about 110 px wide
        self.assertEqual(len({t[1] for t in r["tiles"][:3]}), 1)               # three on the first row ...
        self.assertGreater(r["tiles"][3][1], r["tiles"][0][1])                 # ... and the fourth on the next
        self.assertEqual((r["n"], r["oy"], r["old"]), (18, "auto", 0))
        self.assertGreater(r["sh"], r["ch"])                                   # the grid scrolls inside a taller drawer
        self.assertGreater(r["g"], 200)
        self.assertGreaterEqual(r["strip"]["top"], r["img"]["bottom"])         # the strip still sits below the image ...
        self.assertLessEqual(r["strip"]["bottom"], r["ih"])                    # ... and in view
        self.assertTrue(r["pv"] and r["pvTip"])                                # the Preview mark stays on the page image
        s = self.st()
        self.assertEqual(s["cnt"], "3 kept of 18")
        self.assertEqual(s["flt"], ["All18*", "Kept3", "Not kept15"])
        self.assertEqual((s["cur"], s["n"], s["rm"]), ("AB00002", "2 of 18", "Nothing removed"))
        self.assertEqual(s["clr"], "Clear the rest (15)")
        self.assertEqual(self.js("JSON.stringify(T.q('#asp-root .asp-tile[data-id=\"AB00002\"] .asp-onp').offsetWidth > 0)"), True)   # the one showing is marked
        why = self.js("JSON.stringify(T.qa('#asp-root .asp-rsn').filter(function (e) { return !e.hidden; }).map(function (e) { return e.parentNode.dataset.id + ':' + e.textContent; }))")
        self.assertEqual(why, ["AB00001:Same author", "AB00002:Matches style", "AB00003:Matches style"])   # series and terms both read Matches style
        # every icon-only control has an accessible name and a tooltip
        bad = self.js("""JSON.stringify(T.qa('#asp-root .asp-pane button:not(.asp-try)').filter(function (b) { return !b.textContent.trim() && (!b.getAttribute('aria-label') || !b.dataset.tip); }).map(function (b) { return b.className; }))""")
        self.assertEqual(bad, [])
        self.js(over("#asp-root .asp-tile[data-id=\"AB00004\"] .asp-pin"))
        time.sleep(0.6)
        self.assertEqual(self.js(tip_state()), {"on": True, "text": "Kept (K to undo)"})
        self.js(out("#asp-root .asp-tile[data-id=\"AB00004\"] .asp-pin"))

    def test_02_click_a_thumbnail_tries_it(self):
        src0 = self.js("JSON.stringify(T.q('#a').previousElementSibling.querySelector('img').getAttribute('src'))")
        self.js("K.tile('AB00005').querySelector('.asp-try').click(); '1'")
        self.wait(0.3)
        s = self.st()
        self.assertEqual((s["cur"], s["n"], s["cap"]), ("AB00005", "5 of 18", "Photo number 5 by Author5"))
        self.assertNotEqual(self.js("JSON.stringify(T.q('#a').previousElementSibling.querySelector('img').getAttribute('src'))"), src0)
        self.assertEqual(self.saved("one")["index"], 4)

    def test_03_keep_toggles_and_counts(self):
        self.js("K.pin('AB00005'); '1'")
        s = self.st()
        self.assertEqual((s["cnt"], s["flt"], s["clr"]), ("4 kept of 18", ["All18*", "Kept4", "Not kept14"], "Clear the rest (14)"))
        self.assertEqual(s["kept"], ["AB00002", "AB00004", "AB00005", "AB00006"])
        self.assertEqual(self.js("JSON.stringify(K.tile('AB00005').querySelector('.asp-pin').getAttribute('aria-pressed'))"), "true")
        cs = self.saved("one")["candidates"]
        self.assertEqual([c["id"] for c in cs if c.get("kept")], ["AB00002", "AB00004", "AB00005", "AB00006"])
        self.js("K.pin('AB00004'); '1'")
        self.assertEqual(self.st()["cnt"], "3 kept of 18")
        self.assertNotIn("kept", [c for c in self.saved("one")["candidates"] if c["id"] == "AB00004"][0])   # absent, never false
        self.js("K.pin('AB00004'); '1'")

    def test_04_filter_counts_within_it_and_the_height_eases(self):
        up = self.settle_trace("K.flt('kept')")
        s = self.st()
        self.assertEqual((s["shown"], s["n"], s["flt"]), (["AB00002", "AB00004", "AB00005", "AB00006"], "3 of 4", ["All18", "Kept4*", "Not kept14"]))
        self.trace_check(up, "filter to Kept (fewer rows)", rising=False)
        self.assertEqual(self.js("JSON.stringify(T.q('#asp-root .asp-exp').style.height)"), "auto")
        self.js("T.act('next'); '1'"); self.wait(0.3)                          # next walks the kept ones: 5 -> 6
        self.assertEqual(self.st()["cur"], "AB00006")
        rise = self.settle_trace("K.flt('all')")
        self.trace_check(rise, "filter back to All (more rows)", rising=True)
        self.js("K.flt('rest'); '1'"); self.wait(0.5)
        s = self.st()
        self.assertEqual((len(s["shown"]), s["n"]), (14, "0 of 14"))           # the one showing is not in this list
        self.js("T.act('next'); '1'"); self.wait(0.3)
        self.assertEqual(self.st()["cur"], "AB00007")              # the first of them after it
        self.js("K.flt('all'); '1'"); self.wait(0.5)
        self.js("K.tile('AB00006').querySelector('.asp-try').click(); '1'"); self.wait(0.3)
        self.assertEqual(self.st()["cur"], "AB00006")

    def test_05_remove_one_and_undo(self):
        self.js("K.x('AB00018'); '1'"); self.wait(0.5)
        s = self.st()
        self.assertEqual((len(s["all"]), s["cnt"], s["rm"], s["undo"]), (17, "4 kept of 17", "1 removed from this slot", False))
        sv = self.saved("one")
        self.assertEqual((sv["removed"], len(sv["candidates"])), (["AB00018"], 17))
        self.js("T.act('undo'); '1'"); self.wait(0.8)
        s = self.st()
        self.assertEqual((len(s["all"]), s["all"][-1], s["rm"], s["undo"]), (18, "AB00018", "Nothing removed", True))
        self.assertNotIn("removed", self.saved("one"))
        # the one showing goes: the next one that is left is shown, and the page follows
        self.js("K.x('AB00006'); '1'"); self.wait(0.5)
        s = self.st()
        self.assertEqual((s["cur"], s["n"], s["cap"]), ("AB00007", "6 of 17", "Photo number 7 by Author7"))
        sv = self.saved("one")
        self.assertEqual(sv["candidates"][sv["index"]]["id"], "AB00007")
        self.js("T.act('undo'); '1'"); self.wait(0.8)
        s = self.st()
        self.assertEqual((s["cur"], len(s["all"]), s["all"][5]), ("AB00007", 18, "AB00006"))
        sv = self.saved("one")
        self.assertEqual(sv["candidates"][sv["index"]]["id"], "AB00007")

    def test_06_clear_the_rest_is_undoable_and_eases(self):
        self.js("K.tile('AB00005').querySelector('.asp-try').click(); '1'"); self.wait(0.3)
        fall = self.settle_trace("T.act('clear')")
        s = self.st()
        self.assertEqual((s["all"], s["rm"], s["cnt"], s["clr"], s["clrOff"]), (["AB00002", "AB00004", "AB00005", "AB00006"], "14 removed from this slot", "4 kept of 4", "Clear the rest (0)", "true"))
        self.assertEqual(s["cur"], "AB00005")
        self.trace_check(fall, "Clear the rest (the drawer shrinks)", rising=False)
        self.assertEqual(self.js("JSON.stringify(document.activeElement.dataset.act)"), "undo")   # focus waits on Undo
        self.assertEqual(len(self.saved("one")["removed"]), 14)
        rise = self.settle_trace("T.act('undo')")
        s = self.st()
        self.assertEqual((len(s["all"]), s["rm"], s["cnt"]), (18, "Nothing removed", "4 kept of 18"))
        self.trace_check(rise, "Undo of Clear the rest (the drawer grows)", rising=True)
        self.assertEqual(s["all"], ["AB%05d" % i for i in range(1, 19)])         # every one back in its place
        # remove two, then another, then Restore all
        self.js("K.x('AB00017'); '1'"); self.wait(0.4)
        self.js("K.x('AB00016'); '1'"); self.wait(0.4)
        s = self.st()
        self.assertEqual((s["rm"], s["restoreAll"], s["undo"]), ("2 removed from this slot", False, False))
        self.js("T.act('restoreall'); '1'"); self.wait(0.8)
        s = self.st()
        self.assertEqual((len(s["all"]), s["rm"], s["restoreAll"]), (18, "Nothing removed", True))

    def test_07_clear_is_disabled_with_nothing_kept(self):
        for i in ("AB00002", "AB00004", "AB00005", "AB00006"):
            self.js(f"K.pin('{i}'); '1'")
        self.wait(0.3)
        s = self.st()
        self.assertEqual((s["cnt"], s["clrOff"], s["clrTip"]), ("0 kept of 18", "true", "Keep at least one image first"))
        self.js("T.act('clear'); '1'"); self.wait(0.4)
        self.assertEqual(len(self.st()["all"]), 18)               # nothing was removed
        self.js(over("#asp-root [data-act=\"clear\"]")); time.sleep(0.7)
        self.assertEqual(self.js(tip_state()), {"on": True, "text": "Keep at least one image first"})
        self.js("K.flt('kept'); '1'"); self.wait(0.4)
        self.assertEqual(self.js("JSON.stringify(T.q('#asp-root .asp-empty').hidden)"), False)
        self.js("K.flt('all'); '1'"); self.wait(0.4)
        for i in ("AB00002", "AB00004", "AB00006"):
            self.js(f"K.pin('{i}'); '1'")
        self.assertEqual(self.st()["cnt"], "3 kept of 18")

    def test_08_a_locked_slot_cannot_be_curated(self):
        self.js("T.act('lock'); '1'"); self.wait(0.7)
        r = self.js("""JSON.stringify({pins: T.qa('#asp-root .asp-pin').every(function (b) { return b.disabled; }), xs: T.qa('#asp-root .asp-x').every(function (b) { return b.disabled; }),
            undo: T.q('#asp-root [data-act="undo"]').disabled, ra: T.q('#asp-root [data-act="restoreall"]').disabled, clr: T.q('#asp-root [data-act="clear"]').getAttribute('aria-disabled'),
            tip: T.q('#asp-root [data-act="clear"]').dataset.tip, more: T.q('#asp-root [data-act="more"]').getAttribute('aria-disabled')})""")
        self.assertEqual(r, {"pins": True, "xs": True, "undo": True, "ra": True, "clr": "true", "tip": "Unlock this image to remove images", "more": "true"})
        before = self.st()
        self.js("T.act('clear'); K.tile('AB00003').querySelector('.asp-pin').click(); K.tile('AB00003').querySelector('.asp-x').click(); '1'"); self.wait(0.4)
        self.assertEqual(self.st(), before)
        # the helper enforces it too
        for body in ({"keep": ["AB00003"]}, {"unkeep": ["AB00002"]}, {"remove": ["AB00003"]}, {"restore": ["AB00003"]}):
            self.js("window.__post = 0; K.post(%s); '1'" % json.dumps(body)); self.wait(0.4)
            self.assertEqual(self.js("JSON.stringify(window.__post)"), 409, body)
        self.js("T.act('lock'); '1'"); self.wait(0.7)
        self.assertEqual(self.js("JSON.stringify([T.q('#asp-root .asp-pin').disabled, T.q('#asp-root [data-act=\"clear\"]').getAttribute('aria-disabled')])"), [False, "false"])

    def test_09_search_again_opens_the_search_tool_and_typing_is_never_taken(self):
        before = self.st()
        self.js("T.act('more'); '1'"); self.wait(0.9)
        self.assertEqual(self.js("JSON.stringify([!!T.q('#asp-root #asp-sin'), document.activeElement.id, T.q('#asp-root [data-tool=\"search\"]').getAttribute('aria-expanded')])"), [True, "asp-sin", "true"])
        self.js("""var i = T.q('#asp-root #asp-sin'); i.focus(); i.value = ''; window.__dp = [];
            ['k', 'z', 'Delete', 'Backspace', 'ArrowRight'].forEach(function (k) { var e = new KeyboardEvent('keydown', {key: k, bubbles: true, cancelable: true}); i.dispatchEvent(e); window.__dp.push(e.defaultPrevented); }); '1'""")
        self.assertEqual(self.js("JSON.stringify(window.__dp)"), [False] * 5)
        self.run_browser("keyboard", "type", "kz")                              # real keystrokes land in the field
        self.assertEqual(self.js("JSON.stringify(T.q('#asp-root #asp-sin').value)"), "kz")
        self.js("T.tool('images'); '1'"); self.wait(0.9)
        self.assertEqual(self.st(), before)

    def test_10_keyboard(self):
        self.js("K.tile('AB00001').querySelector('.asp-try').focus(); '1'")
        self.assertEqual(self.js("JSON.stringify(T.qa('#asp-root .asp-try').filter(function (b) { return b.tabIndex === 0; }).length)"), 1)   # roving: one tab stop
        self.key("ArrowRight")
        self.assertEqual(self.focused(), "AB00002:asp-try")
        self.key("ArrowDown")
        self.assertEqual(self.focused(), "AB00005:asp-try")                      # three across: down is +3
        self.key("ArrowLeft"); self.key("ArrowUp")
        self.assertEqual(self.focused(), "AB00001:asp-try")
        self.key("Enter")
        self.assertEqual(self.st()["cur"], "AB00001")                 # Enter tries it
        self.key("ArrowRight"); self.key("Space")
        self.assertEqual(self.st()["cur"], "AB00002")                 # and so does Space
        self.key("ArrowRight"); self.key("k")
        s = self.st()
        self.assertIn("AB00003", s["kept"])                                       # K keeps the one focused, not the one showing
        self.key("k")
        self.assertNotIn("AB00003", self.st()["kept"])
        self.key("Delete")
        s = self.st()
        self.assertEqual((len(s["all"]), s["rm"]), (17, "1 removed from this slot"))
        self.assertEqual(self.focused(), "AB00004:asp-try")                        # focus moves on to the next thumbnail
        self.key("z")
        s = self.st()
        self.assertEqual((len(s["all"]), s["rm"]), (18, "Nothing removed"))
        self.key("Backspace")
        self.assertEqual(len(self.st()["all"]), 17)
        self.js("T.act('undo'); '1'"); self.wait(0.7)

    def test_11_phone_sheet(self):
        self.viewport(390, 800)
        self.close_strip()
        self.open_slot("a")
        self.wait(0.5)
        r = self.js("""JSON.stringify({pos: getComputedStyle(T.q('#asp-root .asp-strip')).position, tiles: T.qa('#asp-root .asp-tile').slice(0, 4).map(function (d) { var b = d.getBoundingClientRect(); return [Math.round(b.top), b.width]; }),
            x: getComputedStyle(T.q('#asp-root .asp-tile .asp-x')).opacity, pin: getComputedStyle(T.q('#asp-root .asp-tile .asp-pin')).opacity,
            pinW: T.q('#asp-root .asp-pin').getBoundingClientRect().width, bottom: T.q('#asp-root .asp-strip').getBoundingClientRect().bottom, h: innerHeight,
            ov: T.q('#asp-root .asp-exp-in').scrollHeight > T.q('#asp-root .asp-exp-in').clientHeight, gm: getComputedStyle(T.q('#asp-root .asp-grid')).maxHeight,
            seg: T.q('#asp-root .asp-seg').getBoundingClientRect().right <= innerWidth})""")
        self.assertEqual(len({t[0] for t in r["tiles"][:3]}), 1)                   # three across on the phone
        self.assertTrue(all(100 <= t[1] <= 125 for t in r["tiles"]), r["tiles"])
        self.assertEqual((r["pos"], r["x"], r["pin"], r["gm"], r["seg"]), ("fixed", "1", "1", "none", True))   # controls always visible
        self.assertGreaterEqual(r["pinW"], 28)
        self.assertAlmostEqual(r["bottom"], r["h"], delta=1.5)
        self.assertTrue(r["ov"])                                                   # the sheet's drawer scrolls
        self.js("K.pin('AB00009'); '1'"); self.wait(0.3)
        self.assertEqual(self.st()["cnt"], "4 kept of 18")
        self.js("K.pin('AB00009'); '1'")
        self.close_strip()

    def test_12_short_window_keeps_the_strip_in_view(self):
        self.viewport(1280, 520)
        self.js("window.scrollTo(0, 0); '1'")
        self.open_slot("a")
        self.wait(0.9)
        r = self.js("""JSON.stringify({strip: T.q('#asp-root .asp-strip').getBoundingClientRect().toJSON(), img: T.q('#a').getBoundingClientRect().toJSON(), ih: innerHeight,
            g: T.q('#asp-root .asp-grid').clientHeight, row: T.q('#asp-root .asp-row').getBoundingClientRect().toJSON()})""")
        self.assertGreaterEqual(r["strip"]["top"], r["img"]["bottom"])             # still below the image
        self.assertLessEqual(r["strip"]["bottom"], r["ih"] - 8)                    # the whole strip is in the window
        self.assertGreaterEqual(r["row"]["top"], 0)
        self.assertGreaterEqual(r["g"], 120)
        self.assertLess(r["g"], 272)                                               # the grid gave way to the short window
        self.close_strip()
        self.run_browser("set", "viewport", "1280", "720")

    def reload_page(self):
        """A real reload: the page's in-memory undo stack is gone, the helper's record is not."""
        self.run_browser("open", f"http://127.0.0.1:{self.page_port}/index.html")
        time.sleep(2)
        self.run_browser("eval", HELPERS)
        self.run_browser("eval", KEEP_JS.replace("HELPER", str(self.helper_port)))
        self.images_open()

    def images_open(self):
        """The Images pane open on slot one, whatever the last test left (T.tool toggles a pane that is already open)."""
        if not self.js("JSON.stringify(!!T.q('#asp-root .asp-strip:not([hidden])'))"):
            self.js("document.getElementById('a').click(); '1'"); self.wait(0.4)
        if not self.js("JSON.stringify(!!T.q('#asp-root .asp-grid'))"):
            self.js("T.tool('images'); '1'")
        self.until_grid()

    def until_grid(self, secs=8):
        end = time.time() + secs
        while time.time() < end:
            if self.js("JSON.stringify(!!T.q('#asp-root .asp-grid') && !!T.q('#asp-root .asp-rmt'))"):
                self.wait(0.3)
                return
            time.sleep(0.2)
        self.fail("the Images pane never opened")

    def test_13_undo_after_a_reload_restores_the_whole_last_removal(self):
        """Issue 111: Clear the rest, reload, one Undo brings all back; then a single removal, reload, Undo restores just that one."""
        self.images_open()
        if self.st()["rm"] != "Nothing removed":
            self.js("T.act('restoreall'); '1'"); self.wait(0.8)
        if not self.st()["kept"]:
            self.js("K.pin('AB00002'); '1'"); self.wait(0.4)
        kept = len(self.st()["kept"])
        self.js("T.act('clear'); '1'"); self.wait(0.6)
        self.assertEqual(len(self.st()["all"]), kept)
        self.saved("one")
        self.reload_page()
        s = self.st()
        self.assertEqual((len(s["all"]), s["undo"]), (kept, False))
        self.js("T.act('undo'); '1'"); self.wait(0.9)
        s = self.st()
        self.assertEqual((len(s["all"]), s["rm"]), (18, "Nothing removed"))
        self.assertEqual(s["all"], ["AB%05d" % i for i in range(1, 19)])
        # a single removal, then a reload: Undo puts back only that one
        self.js("K.x('AB00017'); '1'"); self.wait(0.5)
        self.saved("one")
        self.reload_page()
        self.assertEqual(self.st()["rm"], "1 removed from this slot")
        self.js("T.act('undo'); '1'"); self.wait(0.9)
        s = self.st()
        self.assertEqual((len(s["all"]), s["rm"]), (18, "Nothing removed"))


LIVE_PAGE = """<!doctype html><meta charset=utf-8><title>live fixture</title>
<style>body{margin:0;font-family:sans-serif}.sec{margin:40px}#plain{display:block;width:400px;height:240px;background:#789}
#icon{width:100px;height:100px}#tiny,#icon{margin-left:600px}.box{width:400px;height:300px;margin:40px;position:relative}</style>
<section class=sec><h2>Our team</h2><p>We help regulated teams keep their data private.</p><img id=plain src="/plain.jpg" alt="Team at a desk"></section>
<img id=tiny src="/plain.jpg" width=30 height=30><img id=icon src="/icon.svg">
<div class=box><img id=a data-envato-slot="one" src="/plain.jpg" style="width:100%;height:100%"></div>
<div class=box style="height:1200px;width:400px"><img id=big data-envato-slot="two" src="/plain.jpg" style="width:100%;height:100%"></div>
<div style="height:600px"></div>
<main tabindex=-1><section class=sec><h2>Pricing plans</h2><img id=kb src="/plain.jpg" alt="x" style="display:block;width:300px;height:200px"></section></main>
<section class=sec><a id=lnk href="#linked"><img id=linked src="/plain.jpg" alt="" style="display:block;width:300px;height:200px"></a></section>
<section class=sec><h2>Banner</h2><div id=bgd style="width:300px;height:200px;background-image:url(/plain.jpg)"></div></section>
<section class=sec><h2>One</h2><img id=dup src="/plain.jpg" alt="Another" style="display:block;width:300px;height:200px"></section>
<section class=sec><h2>Touch</h2><img id=tap src="/plain.jpg" style="display:block;width:300px;height:200px"><p id=elsewhere>Some words to tap on.</p></section>
<section class=sec><h2>Hot reload</h2><img id=rel src="/plain.jpg" alt="Reload" style="display:block;width:300px;height:200px"></section>
<div style="height:600px"></div>
<script src="http://127.0.0.1:HELPER/overlay.js" defer></script>"""


@unittest.skipUnless(BROWSER, "agent-browser is not installed: the overlay browser test is skipped")
class TeardownInBrowser(unittest.TestCase):
    """Issue 104: asp-teardown lets go of every listener, timer and observer the overlay holds on the page."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        d = Path(cls.tmp.name)
        cls.file = d / "envato-slots.json"
        site = d / "site"
        site.mkdir()
        slots.save(cls.file, {"version": 1, "slots": {}, "palette": ["#112233"]})
        data = slots.load(cls.file)
        s = slots.new_slot("fixture one", "q", "photos", {})
        cs = [make(i) for i in range(1, 5)]
        for c in cs:
            c["id"] = slots.item_id(c["link"])
        s["candidates"] = cs
        data["slots"]["one"] = s
        bg = slots.new_slot("fixture two", "q", "photos", {})             # a background slot too (issue 138)
        bg["candidates"] = [dict(c) for c in cs]
        data["slots"]["two"] = bg
        slots.save(cls.file, data)
        cls.page_port = StripInBrowser._free()
        cls.helper_port = StripInBrowser._free()
        origin = f"http://127.0.0.1:{cls.page_port}"
        cls.helper = slots.serve(cls.file, cls.helper_port, {origin}, 3600)
        threading.Thread(target=cls.helper.serve_forever, daemon=True).start()
        page = PAGE.replace("HELPER", str(cls.helper_port)).replace("<style>", PROBE + "<style>", 1)
        (site / "index.html").write_text(page)
        cls.web = http.server.ThreadingHTTPServer(("127.0.0.1", cls.page_port), functools.partial(Quiet, directory=str(site)))
        threading.Thread(target=cls.web.serve_forever, daemon=True).start()
        cls.env = {**os.environ, "AGENT_BROWSER_SESSION": f"teardown-test-{os.getpid()}"}
        cls.run_browser("open", f"http://127.0.0.1:{cls.page_port}/index.html")
        time.sleep(2.5)
        cls.run_browser("eval", HELPERS)

    tearDownClass = classmethod(StripInBrowser.tearDownClass.__func__)
    run_browser = classmethod(StripInBrowser.run_browser.__func__)
    js = StripInBrowser.js

    def test_teardown_releases_everything_and_a_restart_is_not_doubled(self):
        first = self.js("JSON.stringify(__probe.counts())")
        self.assertGreater(first["listeners"], 10)
        self.assertGreaterEqual(first["intervals"], 1)
        self.assertGreaterEqual(first["observers"], 1)
        self.js("__probe.reset(); document.dispatchEvent(new KeyboardEvent('keydown', {key: 'Escape', bubbles: true})); '1'")
        esc_once = self.js("JSON.stringify(__probe.runs())")["keydown"]
        self.assertEqual(esc_once, first["by"]["document:keydown"])

        self.js("window.dispatchEvent(new Event('asp-teardown')); '1'")
        time.sleep(0.3)
        gone = self.js("JSON.stringify({c: __probe.counts(), root: !!document.getElementById('asp-root')})")
        self.assertFalse(gone["root"])
        self.assertEqual((gone["c"]["listeners"], gone["c"]["intervals"], gone["c"]["timeouts"], gone["c"]["observers"]), (0, 0, 0, 0), gone["c"])

        self.js("var s = document.createElement('script'); s.src = 'http://127.0.0.1:%d/overlay.js?again=1'; document.body.appendChild(s); '1'" % self.helper_port)
        time.sleep(2.5)
        again = self.js("JSON.stringify(__probe.counts())")
        first["by"].pop("window:load", None)   # added only while the page was still loading
        self.assertEqual(again["by"], first["by"])
        self.assertEqual(again["intervals"], first["intervals"])
        self.assertEqual(again["observers"], first["observers"])
        self.js("__probe.reset(); document.dispatchEvent(new KeyboardEvent('keydown', {key: 'Escape', bubbles: true})); '1'")
        self.assertEqual(self.js("JSON.stringify(__probe.runs())")["keydown"], esc_once)
        self.js("__probe.reset(); " + over("#asp-root .asp-pv, #asp-root [data-tip]"))
        self.assertEqual(self.js("JSON.stringify(__probe.runs())")["pointerover"], first["by"]["document:pointerover"])

    PAGE_STATE = """JSON.stringify({nodes: document.querySelectorAll('.asp-mbox,.asp-hud,.asp-pvh').length,
        els: ['a', 'bg'].map(function (i) { var el = document.getElementById(i);
            return {cls: el.getAttribute('class'), style: el.hasAttribute('style') ? el.style.cssText : null, tab: el.getAttribute('tabindex'), role: el.getAttribute('role'), label: el.getAttribute('aria-label'), title: el.getAttribute('title')}; })})"""

    def test_teardown_restores_every_slot_element_and_a_restart_attaches_once(self):
        """Issue 138: teardown takes out the per-slot nodes and puts each slot element back as the page had it."""
        self.assertEqual(self.js(self.PAGE_STATE)["nodes"], 6, "both slots should be attached: a frame, a HUD and a preview each")
        # dirty both slots the way a session does: one open, compared and selected
        self.js("document.getElementById('a').click(); '1'"); time.sleep(0.5)
        self.js("T.q('#asp-root .asp-row > [data-act=compare]').click(); '1'"); time.sleep(0.3)
        self.assertIn("asp-compare", self.js("JSON.stringify(document.getElementById('a').className)"))
        self.js("window.dispatchEvent(new Event('asp-teardown')); '1'")
        time.sleep(0.3)
        st = self.js(self.PAGE_STATE)
        self.assertEqual(st["nodes"], 0, "frame, HUD or preview nodes were left on the page")
        none = {"cls": None, "tab": None, "label": None, "title": None}
        self.assertEqual(st["els"][0], dict(none, style="width: 100%; height: 100%;", role=None), "the image slot was not put back as the page had it")
        self.assertEqual(st["els"][1], dict(none, style=None, role="img"), "the background slot was not put back as the page had it")
        # a restart attaches once, on a clean page
        self.js("var s = document.createElement('script'); s.src = 'http://127.0.0.1:%d/overlay.js?again=2'; document.body.appendChild(s); '1'" % self.helper_port)
        time.sleep(2.5)
        self.assertEqual(self.js(self.PAGE_STATE)["nodes"], 6)
        self.assertEqual(self.js("JSON.stringify(document.getElementById('a').previousElementSibling.className)"), "asp-mbox")


class Claude(threading.Thread):
    """A stand-in for a Claude session: listens through the helper's endpoints, answers each request."""

    def __init__(self, port, file, token, hold=2.4):
        super().__init__(daemon=True)
        self.port, self.file, self.token, self.hold = port, file, token, hold
        self.stop, self.paused, self.seen = threading.Event(), threading.Event(), []

    def poll(self):
        req = urllib.request.Request(f"http://127.0.0.1:{self.port}/api/next?wait=1", headers={"X-Slots-Token": self.token})
        with urllib.request.urlopen(req, timeout=10) as r:
            return json.loads(r.read())["request"] if r.status == 200 else None

    def cli(self, *args):
        with contextlib.redirect_stdout(io.StringIO()):
            assert slots.main([*args, "--slots-file", str(self.file)]) == 0, args

    def run(self):
        d = self.file.parent
        while not self.stop.is_set():
            if self.paused.is_set():
                time.sleep(0.1)
                continue
            try:
                req = self.poll()
            except OSError:
                time.sleep(0.2)
                continue
            if not req:
                continue
            self.seen.append(req)
            time.sleep(self.hold)                      # "searching Envato"
            if req["action"] == "find":
                t, items = req["target"], [make(i) for i in range(1, 5)]
                sid = "plain-img" if t["selector"] == "#plain" else req["suggest"]
                (d / "f.json").write_text(json.dumps(items))
                self.cli("add", sid, "--where", t["nearby"][:60], "--query", "calm office team", "--selector", t["selector"], "--page", t["page"])
                self.cli("fill", sid, str(d / "f.json"))
                self.cli("done", req["id"], "--slot", sid, "--added", "4", "--query", "calm office team")
            else:
                (d / "m.json").write_text(json.dumps([make(i) for i in range(20, 28)]))
                self.cli("fill", req["slot"], str(d / "m.json"), "--append")
                self.cli("done", req["id"], "--slot", req["slot"], "--added", "8", "--query", "warmer team photos")


@unittest.skipUnless(BROWSER, "agent-browser is not installed: the overlay browser test is skipped")
class LiveInBrowser(unittest.TestCase):
    """Issue 81: Find options on any image, Find more on a slot, the live link to a listening Claude."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        d = Path(cls.tmp.name)
        cls.file = d / "envato-slots.json"
        site = d / "site"
        site.mkdir()
        slots.save(cls.file, {"version": 1, "slots": {}})
        data = slots.load(cls.file)
        s = slots.new_slot("fixture one", "q", "photos", {})
        s["candidates"] = [dict(make(i), id=slots.item_id(make(i)["link"])) for i in range(1, 5)]
        data["slots"]["one"] = s
        data["slots"]["two"] = json.loads(json.dumps(s))
        slots.save(cls.file, data)
        cls.page_port, cls.helper_port = StripInBrowser._free(), StripInBrowser._free()
        cls.helper = slots.serve(cls.file, cls.helper_port, {f"http://127.0.0.1:{cls.page_port}"}, 3600)
        threading.Thread(target=cls.helper.serve_forever, daemon=True).start()
        (site / "index.html").write_text(LIVE_PAGE.replace("HELPER", str(cls.helper_port)))
        (site / "plain.jpg").write_bytes(b"GIF89a")
        cls.web = http.server.ThreadingHTTPServer(("127.0.0.1", cls.page_port), functools.partial(Quiet, directory=str(site)))
        threading.Thread(target=cls.web.serve_forever, daemon=True).start()
        cls.claude = Claude(cls.helper_port, cls.file, cls.helper.token)
        cls.env = {**os.environ, "AGENT_BROWSER_SESSION": f"live-test-{os.getpid()}"}
        cls.run_browser("open", f"http://127.0.0.1:{cls.page_port}/index.html")
        time.sleep(2)
        cls.run_browser("eval", HELPERS)

    @classmethod
    def tearDownClass(cls):
        cls.claude.stop.set()
        subprocess.run([BROWSER, "close"], capture_output=True, env=cls.env, timeout=30)
        cls.web.shutdown(); cls.web.server_close()
        cls.helper.shutdown(); cls.helper.server_close()
        cls.tmp.cleanup()

    run_browser = classmethod(StripInBrowser.run_browser.__func__)
    js = StripInBrowser.js
    wait = StripInBrowser.wait

    def hover(self, el_id):
        self.js(f"var r = document.getElementById('{el_id}').getBoundingClientRect(); document.dispatchEvent(new PointerEvent('pointermove', {{bubbles: true, clientX: r.left + r.width / 2, clientY: r.top + r.height / 2, pointerType: 'mouse'}})); '1'")
        self.wait(0.4)

    def chip(self):
        return self.js("JSON.stringify(!T.q('#asp-root .asp-fchip').hidden)")

    def until(self, expr, secs=12):
        end = time.time() + secs
        while time.time() < end:
            if self.js(f"JSON.stringify(!!({expr}))"):
                return True
            time.sleep(0.3)
        self.fail(f"never became true: {expr}")

    def test_01_chip_only_on_images_that_are_not_slots(self):
        self.js("window.scrollTo(0, 0); '1'")
        self.hover("plain")
        self.assertTrue(self.chip())
        self.assertEqual(self.js("JSON.stringify(T.q('#asp-root .asp-fchip').textContent)"), "Find options")
        self.assertEqual(self.js("JSON.stringify(!T.q('#asp-root .asp-fbox').hidden)"), True)   # the dashed outline
        for el_id in ("tiny", "icon", "a"):                                  # under 64 px, an SVG, and a slot
            self.hover("plain"); self.hover(el_id)
            self.wait(0.4)
            self.assertFalse(self.chip(), el_id)
        self.assertEqual(self.js("JSON.stringify(document.getElementById('plain').className + '|' + document.getElementById('plain').getAttribute('style'))"), "|null")   # the page is untouched

    def test_01b_the_chip_is_an_icon_with_a_name_and_a_tooltip(self):
        self.js("T.esc(); T.esc(); document.getElementById('plain').scrollIntoView({block: 'center'}); '1'"); self.wait(0.6)
        self.hover("plain")
        self.until("!T.q('#asp-root .asp-fchip').hidden", 4)
        r = self.js("""JSON.stringify({label: T.q('#asp-root .asp-fchip').getAttribute('aria-label'), tip: T.q('#asp-root .asp-fchip').dataset.tip, text: T.q('#asp-root .asp-fchip').innerText,
            w: T.q('#asp-root .asp-fchip').getBoundingClientRect().width, h: T.q('#asp-root .asp-fchip').getBoundingClientRect().height, rad: getComputedStyle(T.q('#asp-root .asp-fchip')).borderRadius})""")
        self.assertEqual((r["label"], r["tip"], r["text"]), ("Find options for this image", "Find options for this image", ""))
        self.assertGreaterEqual(min(r["w"], r["h"]), 28)                              # easy to hit
        self.assertEqual(r["rad"], "999px")                                           # still a pill
        self.js(over("#asp-root .asp-fchip")); self.wait(0.7)
        self.assertEqual(self.js(tip_state()), {"on": True, "text": "Find options for this image"})
        self.js("T.q('#asp-root .asp-fchip').click(); '1'"); self.wait(0.5)
        r = self.js("""JSON.stringify({text: T.q('#asp-root .asp-exp').innerText, lbl: T.q('#asp-root .asp-in').getAttribute('aria-label'), info: T.q('#asp-root .asp-typ .asp-info').dataset.tip})""")
        for gone in ("What should this image show?", "Claude reads the page", "Type"):
            self.assertNotIn(gone, r["text"])
        self.assertEqual(r["lbl"], "What should this image show?")
        self.assertEqual(r["info"], "Claude reads the page around this image and searches Envato.")
        self.js(over("#asp-root .asp-typ .asp-info")); self.wait(0.7)
        self.assertEqual(self.js(tip_state())["text"], "Claude reads the page around this image and searches Envato.")
        self.js("T.esc(); '1'"); self.wait(0.5)

    def test_02_without_a_listener_send_copies_the_request(self):
        self.hover("plain")
        self.js("T.q('#asp-root .asp-fchip').click(); '1'")
        self.wait(0.4)
        r = self.js("JSON.stringify({mode: T.q('#asp-root .asp-strip').dataset.mode, label: T.q('#asp-root .asp-in').getAttribute('aria-label'), flb: !!T.q('#asp-root .asp-flb'), ph: T.q('#asp-root .asp-in').placeholder, "
                    "types: T.qa('#asp-root [data-type]').map(function (b) { return b.textContent; }), conn: document.getElementById('asp-root').dataset.conn})")
        self.assertEqual((r["mode"], r["label"], r["ph"], r["conn"]), ("find", "What should this image show?", 'For "Our team"', "off"))
        self.assertEqual(r["types"], ["Photo", "Illustration", "Infographic"])
        self.assertFalse(r["flb"])                                                  # the visible label is gone; the field keeps its accessible name
        self.js("T.q('#asp-root .asp-in').value = 'a calm office'; T.q('#asp-root .asp-in').dispatchEvent(new Event('input', {bubbles: true})); T.q('#asp-root [data-type=\"infographic\"]').click(); T.act('send'); '1'")
        self.wait(0.8)
        r = self.js("JSON.stringify({c: window.__copied, st: T.q('#asp-root .asp-stx').textContent})")
        self.assertEqual(r["st"], "Copied: paste it into Claude")
        for part in ("Asset slots request", "Page: /index.html", "Type: infographic", "Brief: a calm office", "Text nearby: Our team | We help regulated teams", "(img, 400x240)"):
            self.assertIn(part, r["c"])
        self.js("T.esc(); '1'"); self.wait(0.4)
        self.assertEqual(self.js("JSON.stringify(T.strip().hidden)"), True)

    def test_03_find_options_end_to_end_with_a_listening_claude(self):
        self.claude.start()
        end = time.time() + 8
        while time.time() < end and not self.helper.listening():
            time.sleep(0.1)
        self.assertTrue(self.helper.listening())
        time.sleep(5.3)                                                         # the copied note from the last test has gone
        self.js("window.__seen = []; new MutationObserver(function () { var e = document.querySelector('#asp-root .asp-stx'); if (e && window.__seen[window.__seen.length - 1] !== e.textContent) window.__seen.push(e.textContent); }).observe(document.getElementById('asp-root'), {childList: true, subtree: true, characterData: true}); '1'")
        self.hover("plain")
        self.js("T.q('#asp-root .asp-fchip').click(); '1'"); self.wait(0.4)
        self.until("document.getElementById('asp-root').dataset.conn === 'on'")      # the dot follows the listener
        self.assertEqual(self.js("JSON.stringify(T.q('#asp-root .asp-in').value)"), "a calm office")      # the draft was kept
        self.js("T.act('send'); '1'")
        self.until("window.__seen.indexOf('Sent to Claude') >= 0")
        self.until("window.__seen.indexOf('4 added') >= 0", 20)
        seen = self.js("JSON.stringify(window.__seen)")
        self.assertEqual(seen[0], "Sent to Claude")
        self.assertLess(seen.index("Searching Envato"), seen.index("4 added"))
        req = self.claude.seen[0]
        self.assertEqual((req["action"], req["type"], req["brief"], req["target"]["page"], req["target"]["kind"]), ("find", "infographic", "a calm office", "/index.html", "img"))
        # the slot exists in the file, with where it came from; the page marks the image (a hot reload would)
        sl = json.loads(self.file.read_text())["slots"]["plain-img"]
        self.assertEqual((sl["page"], len(sl["candidates"])), ("/index.html", 4))
        self.assertEqual(self.js("JSON.stringify(document.querySelectorAll(%s).length)" % json.dumps(sl["selector"])), 1)
        self.js("document.getElementById('plain').setAttribute('data-envato-slot', 'plain-img'); '1'")
        self.until("T.strip().state === 'open' && T.q('#asp-root .asp-strip').dataset.mode === 'slot'", 15)
        r = self.js("JSON.stringify({thumbs: T.qa('#asp-root .asp-tile').length, note: T.q('#asp-root .asp-qn') && T.q('#asp-root .asp-qn').textContent, rail: T.q('#asp-root .asp-rail-n').textContent, tile: T.q('#asp-root [data-act=\"more\"]').textContent.trim()})")
        self.assertEqual((r["thumbs"], r["rail"], r["tile"]), (4, "3", "Search again"))
        self.assertEqual(r["note"], "calm office team")

    def test_04_find_more_badge_label_and_height(self):
        more = lambda: self.js("JSON.stringify({w: T.q('#asp-root [data-act=\"more\"]').scrollWidth <= T.q('#asp-root [data-act=\"more\"]').clientWidth, t: T.q('#asp-root [data-act=\"more\"]').textContent.trim()})")
        self.assertEqual(more(), {"w": True, "t": "Search again"})              # the label is not clipped
        # send from the Search tool while Position is open, so the badge counts the new images
        self.js("T.act('more'); '1'"); self.wait(0.9)
        self.js("""var i = T.q('#asp-root #asp-sin'); i.value = 'warmer'; i.dispatchEvent(new Event('input', {bubbles: true})); T.act('send'); '1'""")
        self.until("T.q('#asp-root .asp-stx') && /Sent|Searching/.test(T.q('#asp-root .asp-stx').textContent)")
        self.js("T.tool('position'); '1'"); self.wait(0.5)
        self.until("T.q('#asp-root [data-tool=\"images\"] .asp-badge') && !T.q('#asp-root [data-tool=\"images\"] .asp-badge').hidden", 20)
        self.assertEqual(self.js("JSON.stringify(T.q('#asp-root [data-tool=\"images\"] .asp-badge').textContent)"), "8")
        self.assertEqual(self.js("JSON.stringify(T.q('#asp-root [data-tool=\"images\"]').getAttribute('aria-label'))"), "Images, 8 new")
        self.js("T.tool('images'); '1'"); self.wait(0.7)
        self.until("T.q('#asp-root .asp-qn')", 6)                                 # "8 added" gives way to the note
        r = self.js("JSON.stringify({badge: T.q('#asp-root [data-tool=\"images\"] .asp-badge').hidden, tiles: T.qa('#asp-root .asp-tile').length, note: T.q('#asp-root .asp-qn') && T.q('#asp-root .asp-qn').textContent})")
        self.assertEqual(r["badge"], True)
        self.assertEqual(r["tiles"], 12)                                           # the 8 new images simply join the grid: no paging at six
        self.assertEqual(r["note"], "warmer team photos")
        self.assertEqual(more()["w"], True)

    def test_05_cancel_a_pending_request(self):
        self.claude.paused.set()
        time.sleep(1.5)                                                          # the last long-poll finishes
        self.js("if (!T.q('#asp-root #asp-sin')) { T.tool('search'); } '1'"); self.wait(0.9)
        self.js("""var i = T.q('#asp-root #asp-sin'); i.value = 'to cancel'; i.dispatchEvent(new Event('input', {bubbles: true})); T.act('send'); '1'""")
        self.until("T.q('#asp-root .asp-stx') && T.q('#asp-root .asp-stx').textContent === 'Sent to Claude'")
        self.js("T.act('cancel'); '1'")
        self.until("!T.q('#asp-root .asp-sst .asp-stx') && !T.q('#asp-root #asp-sgo').hidden")
        q = json.loads((Path(self.tmp.name) / ".envato-slots" / "requests.json").read_text())
        self.assertEqual([r["state"] for r in q if r["brief"] == "to cancel"], ["cancelled"])
        self.claude.paused.clear()

    def test_07_lock_freezes_everything_and_unlock_restores_it(self):
        self.js("T.esc(); T.esc(); T.esc(); document.getElementById('a').click(); '1'"); self.wait(0.6)
        self.js("T.tool('position'); '1'"); self.wait(0.6)
        state = lambda: self.js("JSON.stringify({zoomOff: T.q('#asp-root input[data-k=\"zoom\"]').disabled, resetOff: T.q('#asp-root [data-act=\"reset\"]').disabled, "
                                "line: !T.q('#asp-root .asp-lockn').hidden, puck: !!T.q('.asp-hud.asp-pos'), cmp: T.q('#asp-root [data-act=\"compare\"]').disabled})")
        self.assertEqual(state(), {"zoomOff": False, "resetOff": False, "line": False, "puck": True, "cmp": False})
        self.js("T.act('lock'); '1'"); self.wait(0.7)
        self.assertEqual(state(), {"zoomOff": True, "resetOff": True, "line": True, "puck": False, "cmp": False})   # Compare stays usable
        self.assertEqual(self.js("JSON.stringify(T.q('#asp-root .asp-lockn').textContent)"), "Locked")
        self.js("T.set('zoom', 200); T.ptr(T.q('#a'), 'pointerdown', 0.2, 0.2); T.ptr(T.q('#a'), 'pointerup', 0.2, 0.2); '1'"); self.wait(1.0)
        s = json.loads(self.file.read_text())["slots"]["one"]
        self.assertEqual((s["state"], s["crop"]), ("locked", {"x": 50, "y": 50, "zoom": 1}))                          # a dispatched input changed nothing
        self.js("T.tool('images'); '1'"); self.wait(0.6)
        self.assertEqual(self.js("JSON.stringify([T.qa('#asp-root .asp-try').every(function (b) { return b.disabled; }), T.q('#asp-root [data-act=\"more\"]').getAttribute('aria-disabled'), T.q('#asp-root [data-act=\"next\"]').disabled])"), [True, "true", True])
        self.js("T.act('lock'); '1'"); self.wait(0.7)                                                                  # unlock, no reload
        self.assertEqual(self.js("JSON.stringify([T.q('#asp-root .asp-lockn').hidden, T.q('#asp-root [data-act=\"more\"]').getAttribute('aria-disabled')])"), [True, "false"])
        self.js("T.tool('position'); '1'"); self.wait(0.6)
        self.js("T.set('zoom', 200); '1'"); self.wait(1.0)
        self.assertEqual(json.loads(self.file.read_text())["slots"]["one"]["crop"]["zoom"], 2)

    def test_08_strip_is_always_below_the_image(self):
        self.run_browser("set", "viewport", "1440", "900"); self.wait(1.0)
        geo = lambda el: self.js("JSON.stringify({i: [T.q('#%s').getBoundingClientRect().top, T.q('#%s').getBoundingClientRect().bottom], "
                                 "s: [T.q('#asp-root .asp-strip').getBoundingClientRect().top, T.q('#asp-root .asp-strip').getBoundingClientRect().bottom], h: innerHeight})" % (el, el))
        try:
            for what, move in (("half off the bottom", "r.top - (innerHeight - 150)"), ("half off the top", "r.bottom - 150")):
                self.js("T.esc(); T.esc(); T.esc(); var r = T.q('#a').getBoundingClientRect(); window.scrollBy(0, %s); '1'" % move); self.wait(0.6)
                self.js("T.q('#a').click(); '1'"); self.wait(1.4)
                g = geo("a")
                self.assertGreaterEqual(g["s"][0], g["i"][1] - 1, what)
                self.assertLessEqual(g["s"][1], g["h"], what)
                self.assertGreaterEqual(g["i"][0], 0, what)                     # the whole image is visible too
            self.js("T.esc(); T.esc(); T.esc(); var r = T.q('#big').getBoundingClientRect(); window.scrollBy(0, r.top - 100); '1'"); self.wait(0.6)
            self.js("T.q('#big').click(); '1'"); self.wait(1.6)
            g = geo("big")
            self.assertGreaterEqual(g["s"][0], g["i"][1] - 1)
            self.assertAlmostEqual(g["s"][1], g["h"] - 16, delta=2)             # a tall image: the strip's bottom 16 px above the window's
            self.assertLess(g["i"][0], 0)
            self.js("T.tool('colour'); '1'"); self.wait(1.2)                    # a drawer that grows keeps its bottom in view
            g = geo("big")
            self.assertGreaterEqual(g["s"][0], g["i"][1] - 1)
            self.assertLessEqual(g["s"][1], g["h"])
        finally:
            self.js("T.esc(); T.esc(); T.esc(); '1'")
            self.run_browser("set", "viewport", "1280", "633"); self.wait(0.8)

    def test_06_activity_log_and_connection_dot(self):
        self.js("T.esc(); T.esc(); T.esc(); '1'"); self.wait(0.5)
        self.js("T.q('#asp-root .asp-rail').click(); '1'"); self.wait(0.7)
        self.js("T.qa('#asp-root [role=tab]')[1].click(); '1'"); self.wait(0.5)
        items = self.js("JSON.stringify(T.qa('#asp-root .asp-ar').map(function (li) { return li.textContent; }))")
        text = " | ".join(items)
        for part in ("a calm office", "4 added", "warmer", "8 added", "to cancel", "Cancelled", "Copied", "calm office team", "warmer team photos"):
            self.assertIn(part, text)
        self.assertEqual(self.js("JSON.stringify(T.q('#asp-root [data-n=act]').textContent)"), str(len(items)))
        self.assertEqual(self.js("JSON.stringify(T.q('#asp-root .asp-dconn').dataset.tip)"), "Claude is listening")
        self.assertEqual(self.js("JSON.stringify(T.q('#asp-root .asp-dconn').textContent)"), "Listening")
        self.assertEqual(self.js("JSON.stringify(T.q('#asp-root .asp-dconn').getAttribute('aria-label'))"), "Claude is listening")   # the full sentence stays the accessible name
        self.assertEqual(self.js("JSON.stringify(document.getElementById('asp-root').dataset.conn)"), "on")   # the rail's dot follows the listener too
        self.js("T.esc(); '1'"); self.wait(0.7)
        self.assertEqual(self.js("JSON.stringify(T.q('#asp-root .asp-rail').getAttribute('aria-expanded'))"), "false")


    # ---- keyboard and touch reach Find options; labels; a hot reload during creation ----

    def show(self, el_id):
        self.js(f"document.getElementById('{el_id}').scrollIntoView({{block: 'center'}}); '1'")
        self.wait(0.3)

    def key(self, el_id, key):
        self.js(f"document.getElementById('{el_id}').dispatchEvent(new KeyboardEvent('keydown', {{key: {json.dumps(key)}, bubbles: true, cancelable: true}})); '1'")
        self.wait(0.5)

    def strip_mode(self):
        return self.js("JSON.stringify(T.strip().hidden ? '' : T.q('#asp-root .asp-strip').dataset.mode)")

    def active(self):
        return self.js("JSON.stringify(document.activeElement.id || document.activeElement.className)")

    def tap(self, el_id, y=0.5):
        self.js(f"var r = document.getElementById('{el_id}').getBoundingClientRect(); window.__click = null; "
                f"var x = r.left + r.width * 0.9, y = r.top + r.height * {y}; document.dispatchEvent(new PointerEvent('pointerdown', {{bubbles: true, clientX: x, clientY: y, pointerType: 'touch'}})); "
                f"var t = document.elementFromPoint(x, y); var c = new MouseEvent('click', {{bubbles: true, cancelable: true, clientX: x, clientY: y}}); t.dispatchEvent(c); window.__click = c.defaultPrevented; '1'")
        self.wait(0.4)

    def test_09_keyboard_focus_shows_the_chip_and_enter_or_space_opens_it(self):
        self.js("T.esc(); T.esc(); T.esc(); '1'"); self.wait(0.5)
        self.show("kb")
        self.assertEqual(self.js("JSON.stringify(['kb', 'bgd'].map(function (i) { var e = document.getElementById(i); return e.getAttribute('tabindex') + ':' + e.hasAttribute('data-asp-fk'); }))"), ["0:true", "0:true"])
        self.assertEqual(self.js("JSON.stringify(['a', 'tiny', 'icon', 'linked'].map(function (i) { return document.getElementById(i).hasAttribute('data-asp-fk'); }))"), [False] * 4)   # slots, small, svg, inside a link
        self.js("document.getElementById('kb').focus(); '1'"); self.wait(0.4)
        self.assertTrue(self.chip())
        self.assertEqual(self.js("JSON.stringify(getComputedStyle(document.getElementById('kb')).outlineStyle)"), "solid")   # a visible focus ring
        self.key("kb", "Enter")
        self.assertEqual(self.strip_mode(), "find")
        self.assertEqual(self.js("JSON.stringify(T.q('#asp-root .asp-fid').textContent)"), "pricing-plans")
        self.js("T.esc(); '1'"); self.wait(0.5)
        self.assertEqual(self.strip_mode(), "")
        self.assertEqual(self.active(), "kb")                                    # Escape gives the focus back to the image
        self.js("document.getElementById('bgd').focus(); '1'"); self.wait(0.4)     # a background image, opened with Space
        self.assertTrue(self.chip())
        self.key("bgd", " ")
        self.assertEqual(self.strip_mode(), "find")
        self.js("T.esc(); '1'"); self.wait(0.5)
        self.js("document.getElementById('tap').focus(); document.body.focus(); document.activeElement.blur(); '1'"); self.wait(0.5)
        self.assertFalse(self.chip())                                            # focus leaving hides the chip

    def test_10_an_image_in_a_link_keeps_its_link_and_tab_reaches_the_chip(self):
        self.show("lnk")
        self.js("document.getElementById('lnk').focus(); '1'"); self.wait(0.4)
        self.assertTrue(self.chip())
        self.key("lnk", "Enter")                                                 # Enter on the link is the link's own
        self.assertEqual(self.strip_mode(), "")
        self.key("lnk", "Tab")
        self.assertEqual(self.active(), "asp-fchip")
        self.js("T.q('#asp-root .asp-fchip').click(); '1'"); self.wait(0.5)
        self.assertEqual(self.strip_mode(), "find")
        self.js("T.esc(); '1'"); self.wait(0.5)
        self.assertEqual(self.active(), "lnk")

    def test_11_touch_first_tap_shows_the_chip_second_opens_and_a_tap_elsewhere_hides(self):
        self.show("tap")
        self.tap("tap")
        self.assertTrue(self.chip())
        self.assertEqual(self.strip_mode(), "")
        self.assertEqual(self.js("JSON.stringify(window.__click)"), False)       # the first tap is not swallowed
        self.tap("tap")
        self.assertEqual(self.strip_mode(), "find")
        self.assertEqual(self.js("JSON.stringify(window.__click)"), True)
        self.js("T.esc(); document.activeElement.blur(); '1'"); self.wait(0.6)
        self.tap("tap"); self.assertTrue(self.chip())
        self.tap("elsewhere")
        self.assertFalse(self.chip())
        self.show("lnk")                                                         # in a link: both taps reach the link, the chip opens Find options
        self.tap("linked"); self.tap("linked")
        self.assertEqual(self.js("JSON.stringify(window.__click)"), False)
        self.assertEqual(self.strip_mode(), "")
        self.assertTrue(self.chip())
        self.js("T.q('#asp-root .asp-fchip').click(); '1'"); self.wait(0.5)
        self.assertEqual(self.strip_mode(), "find")
        self.js("T.esc(); '1'"); self.wait(0.5)

    def test_12_a_new_slot_is_named_from_its_heading_and_never_clashes(self):
        self.show("dup")
        self.js("document.getElementById('dup').focus(); '1'"); self.wait(0.4)
        self.key("dup", "Enter")
        self.assertEqual(self.js("JSON.stringify(T.q('#asp-root .asp-fid').textContent)"), "one-2")      # "one" is taken
        self.js("T.esc(); '1'"); self.wait(0.5)

    def test_13_a_hot_reload_that_replaces_the_image_while_a_slot_is_made(self):
        self.show("rel")
        self.js("document.getElementById('rel').focus(); '1'"); self.wait(0.4)
        self.key("rel", "Enter")
        self.js("T.q('#asp-root .asp-in').value = 'reload'; T.q('#asp-root .asp-in').dispatchEvent(new Event('input', {bubbles: true})); T.act('send'); '1'")
        self.until("T.q('#asp-root .asp-stx') && /Sent|Searching/.test(T.q('#asp-root .asp-stx').textContent)")
        self.js("var o = document.getElementById('rel'); o.replaceWith(o.cloneNode(true)); '1'")       # the framework swaps the element
        self.until("/added/.test(T.q('#asp-root .asp-stx') ? T.q('#asp-root .asp-stx').textContent : '')", 20)
        self.assertEqual(self.claude.seen[-1]["suggest"], "hot-reload")
        self.js("var o = document.getElementById('rel'); o.replaceWith(o.cloneNode(true)); document.getElementById('rel').setAttribute('data-envato-slot', 'hot-reload'); '1'")   # and again, now marked
        t0 = time.time()
        self.until("T.strip().state === 'open' && T.q('#asp-root .asp-strip').dataset.mode === 'slot'", 15)
        self.assertLess(time.time() - t0, 10)
        self.js("T.esc(); T.esc(); '1'"); self.wait(0.4)

    def test_14_teardown_takes_the_added_attributes_off(self):
        self.js("window.dispatchEvent(new Event('asp-teardown')); '1'"); self.wait(0.4)
        self.assertEqual(self.js("JSON.stringify([document.querySelectorAll('[data-asp-fk]').length, document.getElementById('kb').hasAttribute('tabindex'), !!document.getElementById('asp-root')])"), [0, False, False])

PANEL_PAGE = """<!doctype html><meta charset=utf-8><title>panel fixture</title>
<style>html{scroll-behavior:smooth}body{margin:0;font-family:sans-serif}
#fixednav{position:fixed;top:0;left:0;right:0;height:40px;background:#ddd;z-index:50;transition:all .5s}
#fixedside{position:fixed;left:10px;bottom:10px;width:80px;height:30px;background:#cdf}
#fixedright{position:fixed;right:10px;bottom:10px;width:80px;height:30px;background:#fcd}
#sticky{position:sticky;top:40px;height:30px;background:#ffd;z-index:40}
.box{width:min(400px,calc(100% - 120px));height:300px;margin:60px;position:relative}.gap{height:900px}.tall{height:1400px}</style>
<nav id=fixednav>fixed header</nav><div id=fixedside>fs</div><div id=fixedright>fr</div><div id=sticky>sticky header</div>
<div class=box><img id=a data-envato-slot="one" src="data:image/gif;base64,R0lGODlhAQABAAAAACw=" style="width:100%;height:100%"></div>
<div class=gap></div>
<div class=box><img id=b data-envato-slot="two" src="data:image/gif;base64,R0lGODlhAQABAAAAACw=" style="width:100%;height:100%"></div>
<div class=gap></div>
<div class=box><img id=c data-envato-slot="three" src="/own.jpg" style="width:100%;height:100%"></div>
<div class=tall></div>
<script src="http://127.0.0.1:HELPER/overlay.js" defer></script>"""

GEO = """JSON.stringify({dr: T.q('#asp-root .asp-drw').getBoundingClientRect().right, dw: T.q('#asp-root .asp-drw').getBoundingClientRect().width,
  hl: document.documentElement.getBoundingClientRect().left, bl: document.body.getBoundingClientRect().left, bw: document.body.getBoundingClientRect().width,
  nav: [T.q('#fixednav').getBoundingClientRect().left, T.q('#fixednav').getBoundingClientRect().width], side: T.q('#fixedside').getBoundingClientRect().left,
  right: T.q('#fixedright').getBoundingClientRect().right, sticky: T.q('#sticky').getBoundingClientRect().left, cw: document.documentElement.clientWidth,
  sw: document.documentElement.scrollWidth, y: window.scrollY, marks: document.querySelectorAll('[data-asp-fx]').length})"""


BRIEF_A = "a calm harbour at dawn with wooden boats"      # 40 characters
STYLE_FILE = {
    "styles": {
        "cand": {"name": "Candid", "kind": "photo", "medium": "candid", "words": ["warm light", "natural colour"], "avoid": ["stock smiles", "staged"], "sort": "popular"},
        "moody": {"name": "Moody", "kind": "photo", "medium": "moody", "words": ["low key"], "avoid": [], "filters": {"orientation": "landscape"}},
        "flat": {"name": "Flat", "kind": "illustration", "medium": "flat vector", "words": ["bold shapes"], "avoid": ["gradients"]},
        "tile": {"name": "Tile", "kind": "illustration", "medium": "seamless pattern", "words": ["repeat"], "avoid": [], "filters": {"is_tileable": True}},
    },
    "default_style": {"photo": "cand", "illustration": "flat"},
}


@unittest.skipUnless(BROWSER, "agent-browser is not installed: the overlay browser test is skipped")
class SearchInBrowser(unittest.TestCase):
    """Issue 114, part A: the Search tool in the drawer (kind, brief, style, what is searched, Search again, lock)."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        d = Path(cls.tmp.name)
        cls.file = d / "envato-slots.json"
        site = d / "site"
        site.mkdir()
        slots.save(cls.file, {"version": 1, "slots": {}})
        data = slots.load(cls.file)
        data.update(json.loads(json.dumps(STYLE_FILE)))
        for sid in ("one", "two"):
            s = slots.new_slot("fixture " + sid, BRIEF_A, "photo", {})
            s["candidates"] = [dict(make(i), id=slots.item_id(make(i)["link"])) for i in range(1, 5)]
            data["slots"][sid] = s
        data["slots"]["one"]["searches"] = [{"query": "harbour boats dawn", "added": 2, "when": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(time.time() - 86400 * 2)),
                                             "kind": "photo", "style": "cand", "action": "more", "brief": BRIEF_A}]
        bare = json.loads(json.dumps(data["slots"]["one"]))                   # slot three: no searches, none kept
        bare.pop("searches")
        data["slots"]["three"] = bare
        two = data["slots"]["two"]                                            # two kept, and two past searches
        two["candidates"][0]["kept"] = two["candidates"][1]["kept"] = True
        now = time.time()
        stamp = lambda ago: time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(now - ago))
        two["searches"] = [
            {"query": "team at a desk flat vector warm gold", "added": 12, "when": stamp(7200), "kind": "illustration", "style": "flat", "action": "more", "brief": "team at a desk"},
            {"query": "old search without a brief", "added": 3, "when": stamp(3 * 86400), "kind": "photo", "style": "cand", "action": "find"}]
        two["searches"].insert(0, {"query": "harbour dawn", "added": 5, "when": stamp(300), "kind": "photo", "style": "moody", "action": "more", "brief": "the harbour at dawn"})
        slots.save(cls.file, data)
        cls.page_port, cls.helper_port = StripInBrowser._free(), StripInBrowser._free()
        origin = f"http://127.0.0.1:{cls.page_port}"
        cls.helper = slots.serve(cls.file, cls.helper_port, {origin}, 3600)
        threading.Thread(target=cls.helper.serve_forever, daemon=True).start()
        (site / "index.html").write_text(PAGE.replace("HELPER", str(cls.helper_port)))
        (site / "own.jpg").write_bytes(b"x")
        cls.web = http.server.ThreadingHTTPServer(("127.0.0.1", cls.page_port), functools.partial(Quiet, directory=str(site)))
        threading.Thread(target=cls.web.serve_forever, daemon=True).start()
        cls.claude = Claude(cls.helper_port, cls.file, cls.helper.token, hold=60)    # listens, takes a request and keeps it
        cls.claude.start()
        cls.env = {**os.environ, "AGENT_BROWSER_SESSION": f"search-test-{os.getpid()}"}
        cls.run_browser("open", f"http://127.0.0.1:{cls.page_port}/index.html")
        time.sleep(2)
        cls.run_browser("eval", HELPERS)

    @classmethod
    def tearDownClass(cls):
        cls.claude.stop.set()
        StripInBrowser.tearDownClass.__func__(cls)

    run_browser = classmethod(StripInBrowser.run_browser.__func__)
    js = StripInBrowser.js
    wait = StripInBrowser.wait
    open_slot = StripInBrowser.open_slot
    trace_check = KeepersInBrowser.trace_check
    settle_trace = KeepersInBrowser.settle_trace
    QUIET, quiet = KeepersInBrowser.QUIET, KeepersInBrowser.quiet           # settle_trace waits for the overlay to be still

    def saved(self, sid):
        time.sleep(0.6)
        return json.loads(self.file.read_text())["slots"][sid]

    def until(self, expr, secs=10):
        end = time.time() + secs
        while time.time() < end:
            if self.js(f"JSON.stringify(!!({expr}))"):
                return True
            time.sleep(0.2)
        self.fail(f"never became true: {expr}")

    def key(self, name):
        self.run_browser("press", name)
        time.sleep(0.4)

    def ensure(self):
        """The Search pane open on the first slot, whatever the last test left."""
        self.js("if (!T.q('#asp-root #asp-sin')) { if (!T.q('#asp-root .asp-strip') || T.q('#asp-root .asp-strip').hidden) { document.getElementById('a').click(); } T.tool('search'); } '1'")
        self.wait(0.9)

    def type_brief(self, text):
        self.js(f"var i = T.q('#asp-root #asp-sin'); i.value = {json.dumps(text)}; i.dispatchEvent(new Event('input', {{bubbles: true}})); '1'")
        time.sleep(0.7)

    def pane(self):
        return self.js("""JSON.stringify({open: T.q('#asp-root [data-tool="search"]').getAttribute('aria-expanded'),
            kinds: T.qa('#asp-root [data-kind]').map(function (b) { return b.textContent + (b.getAttribute('aria-checked') === 'true' ? '*' : ''); }),
            style: T.q('#asp-root #asp-ssel').value, opts: T.qa('#asp-root #asp-ssel option').map(function (o) { return o.textContent; }),
            chips: T.qa('#asp-root .asp-chip').map(function (c) { return c.textContent; }), avoid: T.q('#asp-root .asp-avoid').textContent,
            words: T.q('#asp-root .asp-qtx').textContent, marked: T.qa('#asp-root .asp-qtx .asp-s').map(function (c) { return c.textContent; }),
            len: T.q('#asp-root .asp-slen').textContent, brief: T.q('#asp-root #asp-sin').value, num: T.q('#asp-root .asp-snum').textContent})""")

    def test_01_the_search_button_opens_and_closes_the_pane(self):
        self.run_browser("set", "viewport", "1280", "800")
        self.open_slot("a")
        self.assertEqual(self.js("JSON.stringify(T.qa('#asp-root .asp-row [data-tool]').map(function (b) { return b.dataset.tool; }))"), ["images", "search", "position", "colour", "scrim", "effects"])
        self.assertEqual(self.js("JSON.stringify(T.q('#asp-root [data-tool=\"search\"]').dataset.tip)"), "Search")
        self.js("T.tool('search'); '1'"); self.wait(0.8)
        p = self.pane()
        self.assertEqual((p["open"], p["kinds"], p["style"]), ("true", ["Photo*", "Illustration", "Infographic"], "cand"))
        self.assertEqual(p["opts"], ["Candid (Default)", "Moody", "No style"])
        self.assertEqual((p["chips"], p["avoid"], p["brief"], p["num"]), (["warm light", "natural colour"], "Avoids stock smiles, staged", BRIEF_A, "40/600"))
        self.assertEqual(self.js("JSON.stringify(T.q('#asp-root .asp-exp').getAttribute('aria-label'))"), "Search")
        self.js("T.tool('search'); '1'"); self.wait(0.6)
        self.assertEqual(self.js("JSON.stringify([T.q('#asp-root [data-tool=\"search\"]').getAttribute('aria-expanded'), T.q('#asp-root .asp-exp').getBoundingClientRect().height, T.qa('#asp-root [data-pane]').length])"), ["false", 0, 0])

    def test_02_the_drawer_eases_to_its_end_on_open_and_close(self):
        self.js("T.tool('search'); '1'"); self.wait(0.8)              # warm: the styles and words are cached
        self.js("T.tool('search'); '1'"); self.wait(0.6)
        self.trace_check(self.settle_trace("T.tool('search')"), "open", True)
        self.wait(0.4)
        self.trace_check(self.settle_trace("T.tool('search')"), "close", False)

    def test_03_the_words_mark_what_comes_from_the_style_and_count_them(self):
        self.ensure()
        p = self.pane()
        self.assertEqual(p["words"], BRIEF_A + " candid warm light natural colour")      # every word is shown, even past 60
        n = len(BRIEF_A + " candid warm light natural colour")
        self.assertEqual(p["len"], f"{n} of 60")
        self.assertEqual(self.js("JSON.stringify(T.q('#asp-root .asp-qtx').childNodes[0].nodeType)"), 3)   # the brief is plain text ...
        self.assertTrue(p["marked"] and "candid" in p["marked"][0])                                          # ... the style's words are marked
        self.assertEqual(self.js("JSON.stringify(getComputedStyle(T.q('#asp-root .asp-qtx .asp-s')).textDecorationLine + ' ' + getComputedStyle(T.q('#asp-root .asp-qtx .asp-s')).textDecorationStyle)"), "underline dotted")
        self.assertEqual(self.js("JSON.stringify(T.qa('#asp-root .asp-leg span').map(function (s) { return s.textContent; }).slice(0, 2))"), ["Yours", "From the style"])
        self.type_brief("harbour at dawn")
        self.assertEqual(self.pane()["words"], "harbour at dawn candid warm light natural colour")
        self.assertEqual(self.pane()["len"], f"{len('harbour at dawn candid warm light natural colour')} of 60")
        self.assertEqual(self.pane()["num"], "15/600")

    def test_04_overflow_is_coloured_and_every_word_stays_visible(self):
        self.ensure()
        self.type_brief("a calm harbour at dawn with wooden boats and gulls")     # 50 characters, the style words do not fit
        full = "a calm harbour at dawn with wooden boats and gulls candid warm light natural colour"
        r = self.js("""JSON.stringify({text: T.q('#asp-root .asp-qtx').textContent, over: T.qa('#asp-root .asp-qtx .asp-e').map(function (e) { return e.textContent; }),
            col: getComputedStyle(T.q('#asp-root .asp-qtx .asp-e')).color, plain: getComputedStyle(T.q('#asp-root .asp-qtx')).color,
            len: T.q('#asp-root .asp-slen').textContent, lenCol: getComputedStyle(T.q('#asp-root .asp-slen')).color, bar: T.q('#asp-root .asp-meter').dataset.over})""")
        self.assertEqual(r["text"], full)                                    # nothing dropped from view
        self.assertEqual("".join(r["over"]).replace(" ", ""), full[60:].replace(" ", ""))                       # exactly the words past 60 are marked
        self.assertEqual((r["col"], r["lenCol"], r["bar"]), ("rgb(232, 161, 90)", "rgb(232, 161, 90)", "1"))
        self.assertNotEqual(r["plain"], r["col"])
        self.assertEqual(r["len"], f"{len(full)} of 60")
        self.type_brief("one " * 25)                                          # the brief alone is over 60
        self.assertTrue(self.js("JSON.stringify(!T.q('#asp-root .asp-swarn').hidden)"))
        self.assertIn("Shorten", self.js("JSON.stringify(T.q('#asp-root .asp-swarn').textContent)"))
        self.type_brief(BRIEF_A)

    def test_05_a_brief_over_600_disables_search_and_is_never_cut(self):
        self.ensure()
        long = "x" * 601
        self.type_brief(long)
        r = self.js("""JSON.stringify({n: T.q('#asp-root #asp-sin').value.length, num: T.q('#asp-root .asp-snum').textContent, col: getComputedStyle(T.q('#asp-root .asp-snum')).color,
            dis: T.q('#asp-root #asp-sgo').getAttribute('aria-disabled'), tip: T.q('#asp-root #asp-sgo').dataset.tip})""")
        self.assertEqual((r["n"], r["num"], r["col"], r["dis"]), (601, "601/600", "rgb(232, 161, 90)", "true"))
        self.assertIn("600", r["tip"])
        self.js("T.q('#asp-root #asp-sin').focus(); '1'"); self.key("Enter")
        self.assertEqual(len(self.claude.seen), 0)                            # Enter sends nothing while it is too long
        self.type_brief(BRIEF_A)
        self.assertEqual(self.js("JSON.stringify(T.q('#asp-root #asp-sgo').getAttribute('aria-disabled'))"), "false")

    def test_06_kind_switch_saves_the_type_and_offers_the_new_default_style(self):
        self.ensure()
        self.js("var b = T.q('#asp-root [data-kind=\"illustration\"]'); if (b) b.click(); '1'"); self.wait(0.6)
        p = self.pane()
        self.assertEqual((p["kinds"], p["style"], p["opts"], p["chips"]), (["Photo", "Illustration*", "Infographic"], "flat", ["Flat (Default)", "Tile", "No style"], ["bold shapes"]))
        s = self.saved("one")
        self.assertEqual((s["type"], s["style"]), ("illustration", "flat"))
        self.assertEqual(p["words"], BRIEF_A + " flat vector bold shapes")
        self.js("T.q('#asp-root [data-kind=\"infographic\"]').click(); '1'"); self.wait(0.6)
        p = self.pane()
        self.assertEqual((p["style"], p["opts"], p["avoid"], p["chips"]), ("none", ["No style"], "Only your words are searched", []))
        s = self.saved("one")
        self.assertEqual((s["type"], s["style"]), ("infographic", "none"))
        # arrow keys move the switch (and save), Tab reaches it
        self.js("T.q('#asp-root [data-kind=\"infographic\"]').focus(); '1'"); self.key("ArrowLeft")
        self.assertEqual(self.js("JSON.stringify([document.activeElement.dataset.kind, T.q('#asp-root [data-kind=\"illustration\"]').getAttribute('aria-checked')])"), ["illustration", "true"])
        self.key("ArrowLeft")
        self.assertEqual(self.js("JSON.stringify(document.activeElement.dataset.kind)"), "photo")
        s = self.saved("one")
        self.assertEqual((s["type"], s["style"]), ("photo", "cand"))
        self.assertEqual(self.js("JSON.stringify(T.qa('#asp-root [data-kind]').map(function (b) { return b.tabIndex; }))"), [0, -1, -1])

    def test_07_a_style_choice_is_saved(self):
        self.ensure()
        self.js("var s = T.q('#asp-root #asp-ssel'); s.value = 'moody'; s.dispatchEvent(new Event('change', {bubbles: true})); '1'"); self.wait(0.7)
        self.assertEqual(self.saved("one")["style"], "moody")
        p = self.pane()
        self.assertEqual((p["chips"], p["avoid"], p["words"]), (["low key"], "", BRIEF_A + " moody low key"))
        self.js("var s = T.q('#asp-root #asp-ssel'); s.value = 'none'; s.dispatchEvent(new Event('change', {bubbles: true})); '1'"); self.wait(0.7)
        self.assertEqual(self.saved("one")["style"], "none")
        self.assertEqual(self.pane()["words"], BRIEF_A)
        self.js("var s = T.q('#asp-root #asp-ssel'); s.value = 'cand'; s.dispatchEvent(new Event('change', {bubbles: true})); '1'"); self.wait(0.7)
        self.assertEqual(self.saved("one")["style"], "cand")

    def test_08_search_again_from_the_images_pane_opens_search_and_sends_a_more_request(self):
        self.js("T.tool('images'); '1'"); self.wait(0.8)
        self.assertEqual(self.js("JSON.stringify(!!T.q('#asp-root .asp-fld'))"), False)
        self.js("T.act('more'); '1'"); self.wait(0.8)                         # the Images pane's button now opens the Search tool
        self.assertEqual(self.js("JSON.stringify([T.q('#asp-root [data-tool=\"search\"]').getAttribute('aria-expanded'), !!T.q('#asp-root #asp-sin'), !!T.q('#asp-root .asp-fld .asp-in')])"), ["true", True, False])
        self.type_brief("warmer harbour")
        self.js("T.q('#asp-root #asp-sin').focus(); '1'"); self.key("Enter")
        self.until("T.q('#asp-root .asp-sst .asp-stx') && /Sent|Searching/.test(T.q('#asp-root .asp-sst .asp-stx').textContent)")
        self.assertEqual(self.js("JSON.stringify(T.q('#asp-root #asp-sgo').hidden)"), True)
        q = json.loads((Path(self.tmp.name) / ".envato-slots" / "requests.json").read_text())
        r = [x for x in q if x["brief"] == "warmer harbour"][0]
        self.assertEqual((r["action"], r["type"], r["style"], r["slot"], r["sort"]), ("more", "photo", "cand", "one", "popular"))
        self.js("T.act('cancel'); '1'")
        self.until("!T.q('#asp-root .asp-sst .asp-stx') && !T.q('#asp-root #asp-sgo').hidden")

    def test_09_a_locked_slot_has_a_fully_disabled_search_pane(self):
        self.ensure()
        self.js("T.act('lock'); '1'"); self.wait(0.8)
        r = self.js("""JSON.stringify({off: T.qa('#asp-root [data-pane="search"] input, #asp-root [data-pane="search"] select, #asp-root [data-pane="search"] .asp-seg button').map(function (b) { return b.disabled; }),
            go: T.q('#asp-root #asp-sgo').getAttribute('aria-disabled'), tip: T.q('#asp-root #asp-sgo').dataset.tip, note: !T.q('#asp-root .asp-lockn').hidden, text: T.q('#asp-root .asp-lockn').textContent})""")
        self.assertEqual(r["off"], [True] * 5)                                # 3 kinds, the brief, the style
        self.assertEqual((r["go"], r["note"], r["text"], r["tip"]), ("true", True, "Locked", "Unlock this image to search again"))
        self.js("T.act('lock'); '1'"); self.wait(0.8)
        self.assertEqual(self.js("JSON.stringify(T.qa('#asp-root [data-pane=\"search\"] input, #asp-root [data-pane=\"search\"] select').map(function (b) { return b.disabled; }))"), [False, False])

    # ---- part B2: history and "more like the kept"
    def hist(self):
        return self.js("""JSON.stringify({head: T.q('#asp-root .asp-hh').textContent, hidden: T.q('#asp-root .asp-hist').hidden, brief: T.q('#asp-root #asp-sin').value,
            ph: T.q('#asp-root #asp-sin').placeholder, like: T.q('#asp-root #asp-slike').textContent, likeOff: T.q('#asp-root #asp-slike').getAttribute('aria-disabled'),
            likeTip: T.q('#asp-root #asp-slike').dataset.tip, kind: T.qa('#asp-root [data-kind]').filter(function (b) { return b.getAttribute('aria-checked') === 'true'; })[0].dataset.kind,
            style: T.q('#asp-root #asp-ssel').value, note: T.q('#asp-root .asp-snote').textContent,
            rows: T.qa('#asp-root .asp-he').map(function (b) { return [b.querySelector('.asp-hq').textContent, b.querySelector('.asp-hm').textContent, b.dataset.tip, b.disabled]; })})""")

    def to_slot(self, el):
        self.js("var s = T.q('#asp-root .asp-strip'); if (s && !s.hidden) document.body.dispatchEvent(new PointerEvent('pointerdown', {bubbles: true})); '1'")
        self.wait(0.5)
        self.js(f"document.getElementById('{el}').click(); '1'"); self.wait(0.4)
        self.js("if (!T.q('#asp-root #asp-sin')) T.tool('search'); '1'"); self.wait(0.9)

    def test_10a_the_brief_starts_from_the_last_search_not_the_envato_query(self):
        self.to_slot("c")                                                     # slot three: no searches; its query is BRIEF_A but is not used
        h = self.hist()
        self.assertEqual((h["brief"], h["hidden"]), ("", True))
        self.assertTrue(h["ph"])
        self.to_slot("bg")                                                    # slot two: its latest search's brief
        h = self.hist()
        self.assertEqual(h["brief"], "the harbour at dawn")
        self.assertNotIn("\u2014", h["note"])
        self.assertEqual(h["note"], "Claude runs the search and adds what it finds to this image. An image holds up to 60.")

    def test_10b_the_like_button_shows_the_kept_count_and_is_off_at_zero(self):
        self.to_slot("c")
        h = self.hist()
        self.assertEqual((h["like"], h["likeOff"]), ("Find more like the kept", "true"))
        self.assertIn("Keep", h["likeTip"])
        self.js("T.act('like'); '1'"); time.sleep(0.8)
        self.assertEqual(len([r for r in self.claude.seen if r["action"] == "like"]), 0)   # off: nothing sent
        self.to_slot("bg")
        h = self.hist()
        self.assertEqual((h["like"], h["likeOff"]), ("Find more like the 2 kept", "false"))

    def test_10c_history_lists_newest_first_with_counts_and_times(self):
        self.to_slot("bg")
        h = self.hist()
        self.assertEqual(h["head"], "History for this image (3)")
        self.assertEqual([r[0] for r in h["rows"]], ["harbour dawn", "team at a desk flat vector warm gold", "old search without a brief"])
        self.assertEqual([r[1] for r in h["rows"]][:2], ["5 added \u00b7 5 min ago", "12 added \u00b7 2 h ago"])
        self.assertRegex(h["rows"][2][1], r"^3 added \u00b7 \d+ \w+$")
        self.assertEqual(h["rows"][1][2], "team at a desk flat vector warm gold")   # the full text is the tooltip
        one = self.js("JSON.stringify(getComputedStyle(T.q('#asp-root .asp-hq')).textOverflow)")
        self.assertEqual(one, "ellipsis")

    def test_10d_clicking_an_entry_restores_its_brief_kind_and_style(self):
        self.to_slot("bg")
        self.js("T.qa('#asp-root .asp-he')[1].click(); '1'"); self.wait(1.0)
        h = self.hist()
        self.assertEqual((h["brief"], h["kind"], h["style"]), ("team at a desk", "illustration", "flat"))
        self.js("T.qa('#asp-root .asp-he')[2].click(); '1'"); self.wait(1.0)      # no brief: empty
        h = self.hist()
        self.assertEqual((h["brief"], h["kind"], h["style"]), ("", "photo", "cand"))
        self.js("T.qa('#asp-root .asp-he')[0].click(); '1'"); self.wait(1.0)
        self.assertEqual(self.hist()["style"], "moody")

    def test_10e_like_sends_a_like_request_with_the_panes_choices_and_the_history_refreshes(self):
        self.to_slot("bg")
        self.js("T.qa('#asp-root .asp-he')[0].click(); '1'"); self.wait(0.8)
        self.pill("Portrait"); self.pill("Newest")
        self.js("T.act('like'); '1'")
        self.until("T.q('#asp-root .asp-sst .asp-stx') && /Sent|Searching/.test(T.q('#asp-root .asp-sst .asp-stx').textContent)")
        self.assertEqual(self.js("JSON.stringify([T.q('#asp-root #asp-sgo').hidden, T.q('#asp-root #asp-slike').hidden])"), [True, True])
        q = json.loads((Path(self.tmp.name) / ".envato-slots" / "requests.json").read_text())
        r = [x for x in q if x["action"] == "like"][-1]
        self.assertEqual((r["slot"], r["type"], r["style"], r["brief"], r["sort"], r["criteria"]["orientation"]), ("two", "photo", "moody", "the harbour at dawn", "latest", "portrait"))
        data = json.loads(self.file.read_text())                              # the request finishes: a new entry reaches the page
        data["slots"]["two"]["searches"].insert(0, {"query": "like the kept", "added": 4, "when": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                                                   "kind": "photo", "style": "moody", "action": "like", "brief": "the harbour at dawn"})
        slots.save(self.file, data)
        self.until("T.q('#asp-root .asp-hh').textContent === 'History for this image (4)'", 15)
        self.assertEqual(self.js("JSON.stringify(T.q('#asp-root .asp-hm').textContent)"), "4 added \u00b7 just now")
        self.js("T.act('cancel'); '1'")
        self.until("!T.q('#asp-root .asp-sst .asp-stx') && !T.q('#asp-root #asp-sgo').hidden")

    def test_10f_locked_disables_like_and_history(self):
        self.to_slot("bg")
        self.js("T.act('lock'); '1'"); self.wait(0.8)
        h = self.hist()
        self.assertEqual(h["likeOff"], "true")
        self.assertTrue(all(r[3] for r in h["rows"]) and h["rows"])
        n = len(self.claude.seen)
        self.js("T.qa('#asp-root .asp-he')[2].click(); T.act('like'); '1'"); time.sleep(0.8)
        self.assertEqual(self.hist()["brief"], h["brief"])
        self.assertEqual(len(self.claude.seen), n)
        self.js("T.act('lock'); '1'"); self.wait(0.8)
        self.assertEqual(self.hist()["likeOff"], "false")
        self.to_slot("a")                                                     # leave the pane on slot one for the tests after

    def test_10_no_dashes_in_the_words(self):
        self.assertEqual(self.js("JSON.stringify(T.q('#asp-root').textContent.match(/[\\u2013\\u2014]/))"), None)

    # ---- part B1: criteria and sort pills ----

    def rows(self):
        """Each pill row as [label, [pill names], [pressed names]], plus the colour note."""
        return self.js("""JSON.stringify(T.qa('#asp-root .asp-crit .asp-pills').map(function (d) { return [d.getAttribute('aria-label'),
            [].map.call(d.querySelectorAll('.asp-pill'), function (b) { return b.textContent; }), [].map.call(d.querySelectorAll('.asp-pill[aria-pressed="true"]'), function (b) { return b.textContent; })]; }).concat([T.qa('#asp-root .asp-cnote').map(function (n) { return n.textContent; })]))""")

    def kind(self, k):
        self.js(f"T.q('#asp-root [data-kind=\"{k}\"]').click(); '1'")
        self.wait(0.8)

    def pill(self, label):
        self.js(f"T.qa('#asp-root .asp-pill').filter(function (b) {{ return b.textContent === {json.dumps(label)}; }})[0].click(); '1'")
        time.sleep(0.2)

    def style(self, v):
        self.js(f"var s = T.q('#asp-root #asp-ssel'); s.value = {json.dumps(v)}; s.dispatchEvent(new Event('change', {{bubbles: true}})); '1'")
        self.wait(0.8)

    def test_11_the_pills_follow_the_kind_and_start_from_the_styles_filters(self):
        self.ensure()
        self.kind("photo")
        r = self.rows()
        self.assertEqual([x[0] for x in r[:-1]], ["Colour", "Orientation", "People", "Sort"])
        self.assertEqual(r[1], ["Orientation", ["Any", "Landscape", "Portrait", "Square"], ["Any"]])           # Candid sets no filter
        self.assertEqual(r[2][1], ["Any", "No people", "1 person", "2 people", "3+ people"])
        self.assertEqual(r[3], ["Sort", ["Best match", "Popular", "Newest"], ["Popular"]])                    # the style's sort
        self.style("moody")
        self.assertEqual(self.rows()[1][2], ["Landscape"])                                                     # the style's filter
        self.assertEqual(self.rows()[3][2], ["Best match"])
        self.style("cand")
        self.kind("illustration")
        r = self.rows()
        self.assertEqual([x[0] for x in r[:-1]], ["Category", "Sort", "Only"])
        self.assertEqual(r[0][2], ["Illustrations"])
        self.assertEqual(r[2], ["Only", ["Vector only", "Layered", "Part of a pack"], ["Vector only"]])        # "flat vector" medium
        self.assertEqual(r[3], ["No colour filter for illustrations. Put the colour in the words."])
        self.kind("infographic")
        r = self.rows()
        self.assertEqual([x[0] for x in r[:-1]], ["Orientation", "Sort", "Only"])
        self.assertEqual((r[2][1], r[3]), (["Vector only", "Layered"], []))
        self.kind("photo")

    def test_12_pressed_pills_and_sort_are_sent_with_search_again(self):
        self.ensure()
        self.kind("photo")
        self.pill("Portrait"); self.pill("Blue"); self.pill("Green"); self.pill("2 people"); self.pill("Newest")
        r = self.rows()
        self.assertEqual((r[0][2], r[1][2], r[2][2], r[3][2]), (["Green", "Blue"], ["Portrait"], ["2 people"], ["Newest"]))
        self.pill("Green")                                                    # a second press takes it off
        self.assertEqual(self.rows()[0][2], ["Blue"])
        self.type_brief("pills harbour")
        self.assertEqual(self.rows()[1][2], ["Portrait"])                     # the person's choices survive new words
        self.js("T.q('#asp-root #asp-sin').focus(); '1'"); self.key("Enter")
        self.until("T.q('#asp-root .asp-sst .asp-stx') && /Sent|Searching/.test(T.q('#asp-root .asp-sst .asp-stx').textContent)")
        q = json.loads((Path(self.tmp.name) / ".envato-slots" / "requests.json").read_text())
        r = [x for x in q if x["brief"] == "pills harbour"][0]
        self.assertEqual((r["criteria"]["orientation"], r["criteria"]["number_of_people"], r["sort"]), ("portrait", "2 people", "latest"))
        self.assertEqual(r["criteria"]["colors"], ["blue"])
        self.js("T.act('cancel'); '1'")
        self.until("!T.q('#asp-root .asp-sst .asp-stx') && !T.q('#asp-root #asp-sgo').hidden")
        self.pill("Any")                                                      # Any clears a one-of row (the first Any: Colour has none)
        self.kind("illustration")                                             # a kind change drops the choices
        self.kind("photo")
        r = self.rows()
        self.assertEqual((r[0][2], r[1][2], r[3][2]), ([], ["Any"], ["Popular"]))
        self.type_brief(BRIEF_A)

    def test_13_pills_are_buttons_a_bool_toggles_and_a_lock_disables_them(self):
        self.ensure()
        self.kind("illustration")
        self.assertEqual(self.js("JSON.stringify([...new Set(T.qa('#asp-root .asp-pill').map(function (b) { return b.tagName + b.type + b.hasAttribute('aria-pressed'); }))])"), ["BUTTONbuttontrue"])
        self.pill("Layered"); self.pill("Vector only")
        self.assertEqual(self.rows()[2][2], ["Layered"])
        self.js("T.q('#asp-root .asp-pill').focus(); '1'"); self.key("Tab")
        self.assertEqual(self.js("JSON.stringify(document.activeElement.className)"), "asp-pill")
        self.js("T.act('lock'); '1'"); self.wait(0.8)
        self.assertEqual(self.js("JSON.stringify([...new Set(T.qa('#asp-root .asp-pill').map(function (b) { return b.disabled; }))])"), [True])
        self.pill("Part of a pack")
        self.assertEqual(self.rows()[2][2], ["Layered"])                      # a press on a locked slot changes nothing
        self.js("T.act('lock'); '1'"); self.wait(0.8)
        self.assertEqual(self.js("JSON.stringify([...new Set(T.qa('#asp-root .asp-pill').map(function (b) { return b.disabled; }))])"), [False])
        self.kind("photo")

    def test_14_adding_rows_eases_the_drawer_to_its_end(self):
        self.ensure()
        self.kind("photo")
        # photo and illustration panes can come out the same height; infographic has fewer rows, so the drawer moves
        self.trace_check(self.settle_trace("T.q('#asp-root [data-kind=\"infographic\"]').click()"), "photo to infographic", False)
        self.wait(0.4)
        self.trace_check(self.settle_trace("T.q('#asp-root [data-kind=\"photo\"]').click()"), "infographic to photo", True)


    # ---- part B3: pills start from the style, a style resets them, extra criteria, the lock guard
    def sent(self):
        f = Path(self.tmp.name) / ".envato-slots" / "requests.json"
        return json.loads(f.read_text()) if f.exists() else []

    def go_and_cancel(self, brief, style):
        """Search again from the pane with this brief, return the request it sent, then cancel it."""
        self.js("T.q('#asp-root #asp-sgo').click(); '1'")
        self.until("T.q('#asp-root .asp-sst .asp-stx') && /Sent|Searching/.test(T.q('#asp-root .asp-sst .asp-stx').textContent)")
        r = [x for x in self.sent() if x["brief"] == brief and x["style"] == style][-1]
        self.js("T.act('cancel'); '1'")
        self.until("!T.q('#asp-root .asp-sst .asp-stx') && !T.q('#asp-root #asp-sgo').hidden")
        return r

    def test_15_with_an_empty_brief_the_pills_start_from_the_style_and_are_sent(self):
        self.ensure()
        self.kind("photo"); self.style("moody")
        self.type_brief("")
        self.assertEqual(self.js("JSON.stringify(T.q('#asp-root .asp-qtx').textContent)"), "Type what this image shows")
        r = self.rows()
        self.assertEqual((r[1][2], r[3][2]), (["Landscape"], ["Best match"]))   # no compose reply exists, the style still sets them
        sent = self.go_and_cancel("", "moody")
        self.assertEqual(sent["criteria"], {"orientation": "landscape"})
        self.style("cand")
        sent = self.go_and_cancel("", "cand")
        self.assertEqual((sent["criteria"], sent["sort"]), ({}, "popular"))
        self.type_brief(BRIEF_A)

    def test_16_picking_a_style_resets_the_pills_to_that_style(self):
        self.ensure()
        self.kind("photo"); self.style("cand")
        self.pill("Portrait"); self.pill("Blue"); self.pill("Newest")
        r = self.rows()
        self.assertEqual((r[0][2], r[1][2], r[3][2]), (["Blue"], ["Portrait"], ["Newest"]))
        self.style("moody")
        r = self.rows()
        self.assertEqual((r[0][2], r[1][2], r[3][2]), ([], ["Landscape"], ["Best match"]))
        self.pill("Square")
        self.style("cand")
        r = self.rows()
        self.assertEqual((r[1][2], r[3][2]), (["Any"], ["Popular"]))

    def test_17_a_criterion_the_style_sets_gets_its_row_pressed_and_is_sent(self):
        self.ensure()
        self.kind("illustration")
        self.assertNotIn("Tileable", self.rows()[2][1])                       # the default style does not set it, so it stays hidden
        self.style("tile")
        r = self.rows()
        self.assertEqual(r[0][2], ["Illustrations"])
        self.assertEqual((r[2][0], r[2][1][-1], r[2][2]), ("Only", "Tileable", ["Tileable"]))
        self.type_brief("")
        sent = self.go_and_cancel("", "tile")
        self.assertEqual((sent["criteria"].get("is_tileable"), "is_vector" in sent["criteria"]), (True, False))   # "seamless pattern" is not a vector medium
        self.pill("Tileable")                                                 # the person can switch it off
        self.assertEqual(self.rows()[2][2], [])
        self.style("flat")
        r = self.rows()
        self.assertEqual((r[2][1], r[2][2]), (["Vector only", "Layered", "Part of a pack"], ["Vector only"]))
        self.assertEqual(self.js("JSON.stringify(T.qa('.asp-pill', T.q('#asp-root')).length > 0 && T.qa('.asp-pill', T.q('#asp-sin')).length === 0)"), True)   # T.qa honours its root
        self.kind("photo")
        self.type_brief(BRIEF_A)

    def test_18_search_again_on_a_locked_slot_sends_nothing_even_when_clicked(self):
        self.ensure()
        self.type_brief("locked words")
        before = len(self.sent())
        self.js("T.act('lock'); '1'"); self.wait(0.8)
        self.js("T.q('#asp-root #asp-sgo').click(); T.q('#asp-root #asp-sgo').dispatchEvent(new MouseEvent('click', {bubbles: true})); '1'")
        self.js("var i = T.q('#asp-root #asp-sin'); i.disabled = false; i.focus(); i.dispatchEvent(new KeyboardEvent('keydown', {key: 'Enter', bubbles: true})); i.disabled = true; '1'")
        time.sleep(1.5)
        self.assertEqual(len(self.sent()), before)
        self.assertEqual(self.js("JSON.stringify(!!T.q('#asp-root .asp-sst .asp-stx'))"), False)
        self.js("T.act('lock'); '1'"); self.wait(0.8)
        self.type_brief(BRIEF_A)

    # ---- part B4: motion and layout checks ----

    EDGE_JS = ("var s = T.q('#asp-root .asp-strip'), out = [], t0 = performance.now(); window.__edge = out; "
               "(function f() { var r = s.getBoundingClientRect(); out.push([+r.left.toFixed(3), +r.right.toFixed(3)]); if (performance.now() - t0 < 700) requestAnimationFrame(f); })(); '1'")

    def edge_check(self, what, rising_right):
        time.sleep(0.9)
        e = self.js("JSON.stringify(window.__edge)")
        left, right = [round(x[0], 1) for x in e], [round(x[1], 1) for x in e]      # tenths: the two sides are eased separately, so hundredths wobble
        if os.environ.get("STRIP_TRACE"):
            print(f"\n{what}: left tail {left[-40:][::4]}, right tail {right[-40:][::4]}")
        self.assertGreater(abs(left[0] - left[-1]), 8, f"{what}: the left edge should move (it started at {left[0]}, ended at {left[-1]})")
        self.trace_check(left, what + " (left edge)", not rising_right)
        self.trace_check(right, what + " (right edge)", rising_right)

    def test_19_the_strip_edges_ease_when_search_widens_it_near_the_window_edge(self):
        self.run_browser("set", "viewport", "700", "800")
        self.js("T.qa('#asp-root .asp-strip').length; document.body.dispatchEvent(new PointerEvent('pointerdown', {bubbles: true})); '1'")
        self.wait(0.5)
        self.open_slot("a", "images")
        self.wait(0.6)
        self.js(self.EDGE_JS + "; T.tool('search'); '1'")
        self.edge_check("strip widens for Search", True)
        self.js(self.EDGE_JS + "; T.tool('images'); '1'")
        self.edge_check("strip narrows when leaving Search", False)
        self.run_browser("set", "viewport", "1280", "800")

    def test_20_the_very_first_open_eases_once_and_again_without_a_step_when_the_styles_arrive(self):
        self.run_browser("open", f"http://127.0.0.1:{self.page_port}/index.html")
        time.sleep(2)
        self.run_browser("eval", HELPERS)
        self.run_browser("set", "viewport", "1280", "800")
        # the styles come late, 300 ms after Search is opened, as on a slow link
        self.js("var of = window.fetch; window.fetch = function (u) { var a = arguments; if (String(u).indexOf('/api/styles') >= 0) return new Promise(function (ok) { setTimeout(function () { ok(of.apply(window, a)); }, 900); }); return of.apply(window, a); }; '1'")
        self.js("document.getElementById('a').click(); '1'")
        self.wait(0.6)
        self.js("T.trace(1600); T.tool('search'); '1'")
        time.sleep(2.0)
        samples = self.js("JSON.stringify(window.__trace)")
        final = samples[-1]
        if os.environ.get("STRIP_TRACE"):
            print(f"\nfirst open: {len(samples)} frames, distinct heights {[samples[i] for i in range(len(samples)) if i == 0 or samples[i] != samples[i - 1]]}")
        self.assertEqual(self.js("JSON.stringify(T.q('#asp-root .asp-exp').style.height)"), "auto")
        # one continuous ease: the height moves on every frame until it ends, with no pause and a second start
        moves = [i for i in range(1, len(samples)) if abs(samples[i] - samples[i - 1]) > 0.01]
        self.assertGreater(len(moves), 8)
        steps = [abs(samples[i] - samples[i - 1]) for i in moves]
        gaps = [moves[k] - moves[k - 1] for k in range(1, len(moves))]
        self.assertLessEqual(max(gaps), 3, f"first open: the height paused and moved again ({[(i, samples[i]) for i in moves]})")
        self.assertIn("Candid", self.js("JSON.stringify(T.q('#asp-root #asp-ssel').textContent)"))
        self.assertLess(steps[-1], 2.0, f"first open: the last frame still moves a lot ({steps[-4:]})")
        self.assertLessEqual(steps[-1], steps[-2] + 0.75, f"first open: a step at the very end ({steps[-4:]})")
        self.assertGreater(final, 100)

    def test_21_on_a_phone_the_search_columns_stack_and_fit(self):
        self.run_browser("set", "viewport", "390", "800")
        self.js("T.qa('#asp-root .asp-strip').length; document.body.dispatchEvent(new PointerEvent('pointerdown', {bubbles: true})); '1'")
        self.wait(0.5)
        self.js("document.getElementById('a').click(); '1'"); self.wait(0.6)
        self.js("if (!T.q('#asp-root #asp-sin')) T.tool('search'); '1'"); self.wait(1.2)
        m = self.js("""JSON.stringify((function () {
            var p = T.q('#asp-root [data-pane="search"]'), left = T.q('#asp-root .asp-sl'), side = T.q('#asp-root .asp-sside'), pr = p.getBoundingClientRect(), l = left.getBoundingClientRect(), s = side.getBoundingClientRect();
            return {leftBottom: l.bottom, sideTop: s.top, sideLeft: s.left, leftLeft: l.left, paneRight: pr.right, vw: document.documentElement.clientWidth,
                    stripRight: T.q('#asp-root .asp-strip').getBoundingClientRect().right, stripLeft: T.q('#asp-root .asp-strip').getBoundingClientRect().left, paneSw: p.scrollWidth, paneCw: p.clientWidth, font: parseFloat(getComputedStyle(T.q('#asp-root #asp-sin')).fontSize)};
        })())""")
        self.assertGreaterEqual(m["sideTop"], m["leftBottom"] - 0.5, f"the right column should sit below the left one: {m}")
        self.assertLessEqual(m["paneRight"], m["vw"] + 0.5, m)
        self.assertLessEqual(m["stripRight"], m["vw"] + 0.5, f"the sheet fits the window: {m}")
        self.assertGreaterEqual(m["stripLeft"], -0.5, m)
        self.assertLessEqual(m["paneSw"], m["paneCw"] + 1, f"the pane does not overflow itself: {m}")
        self.assertGreaterEqual(m["font"], 16, m)
        self.run_browser("set", "viewport", "1280", "800")

    SPY = """var x = T.q('#asp-root .asp-exp'), add = x.addEventListener, rem = x.removeEventListener; window.__live = 0;
        x.addEventListener = function (t, f, o) { if (t === 'transitionend') window.__live++; return add.call(x, t, f, o); };
        x.removeEventListener = function (t, f, o) { if (t === 'transitionend') window.__live--; return rem.call(x, t, f, o); };
        window.__grow = function (px) { var d = document.createElement('div'); d.className = 'asp-spacer'; d.style.height = px + 'px'; window.__aspTest.expIn().appendChild(d); }; '1'"""

    def drawer_open(self, tool="images"):
        self.run_browser("set", "viewport", "1280", "800")
        self.js("T.qa('#asp-root .asp-strip').length; document.body.dispatchEvent(new PointerEvent('pointerdown', {bubbles: true})); '1'")
        self.wait(0.5)
        self.js("if (!T.q('#asp-root .asp-strip') || T.q('#asp-root .asp-strip').hidden) document.getElementById('a').click(); '1'")
        self.wait(0.5)
        sel = json.dumps(f'#asp-root [data-tool="{tool}"]')
        self.js(f"var b = T.q({sel}); if (b.getAttribute('aria-expanded') !== 'true') b.click(); '1'")
        self.wait(0.9)
        self.assertEqual(self.js(f"JSON.stringify(T.q({sel}).getAttribute('aria-expanded'))"), "true")
        self.js("T.qa('#asp-root .asp-spacer').forEach(function (d) { d.remove(); }); '1'")
        self.js("var x = T.q('#asp-root .asp-exp'); delete x.addEventListener; delete x.removeEventListener; '1'")
        self.js("T.q('#asp-root .asp-exp').style.height = 'auto'; '1'")
        self.assertTrue(self.js("JSON.stringify(!!window.__aspTest)"), "the test hook is missing: the page sets __ASP_TEST__ before the overlay loads")
        self.js(self.SPY)

    def settled(self, what):
        self.assertEqual(self.js("JSON.stringify(T.q('#asp-root .asp-exp').style.height)"), "auto", f"{what}: the drawer kept a fixed height")
        self.assertEqual(self.js("JSON.stringify(window.__live)"), 0, f"{what}: a transitionend listener was left on the drawer")

    def drawer_done(self):
        self.js("T.qa('#asp-root .asp-spacer').forEach(function (d) { d.remove(); }); var x = T.q('#asp-root .asp-exp'); delete x.addEventListener; delete x.removeEventListener; x.style.height = 'auto'; '1'")

    def test_22_overlapping_height_animations_still_settle_to_auto(self):
        # (a) a second animation replaces one that is still running: only the second one's listener may be left, and it ends
        self.drawer_open()
        self.js("var A = window.__aspTest; A.animateHeight(400, 200, 'ease', A.gen(), A.settle); A.animateHeight(260, 200, 'ease', A.gen(), A.settle); '1'")
        time.sleep(0.7)
        self.settled("a second height animation replaced a running one")
        # and again, three in a row, each 40 ms after the last
        self.js("var A = window.__aspTest; A.animateHeight(380, 200, 'ease', A.gen(), A.settle); setTimeout(function () { A.animateHeight(300, 200, 'ease', A.gen(), A.settle); }, 40); setTimeout(function () { A.animateHeight(340, 200, 'ease', A.gen(), A.settle); }, 80); '1'")
        time.sleep(0.9)
        self.settled("three overlapping height animations")
        self.drawer_done()

    def test_22b_a_resize_started_inside_another_resize_still_settles(self):
        self.drawer_open()
        # inside the callback that changes the content, as a pane redraw does
        self.js("var A = window.__aspTest; A.softReflow(function () { window.__grow(40); A.softReflow(function () { window.__grow(30); }); }); '1'")
        time.sleep(0.9)
        self.settled("a resize inside a resize's content callback")
        self.drawer_done()
        # inside the end callback of the first animation
        self.js("var A = window.__aspTest; var n = 0; A.animateHeight(T.q('#asp-root .asp-exp').getBoundingClientRect().height + 30, 200, 'ease', A.gen(), function () { A.softReflow(function () { window.__grow(25); }); }); '1'")
        time.sleep(1.0)
        self.settled("a resize inside an end callback")
        self.drawer_done()
        # the ease still ends without a step
        self.js("T.qa('#asp-root .asp-spacer').forEach(function (d) { d.remove(); }); '1'")
        samples = self.settle_trace("var A = window.__aspTest; A.softReflow(function () { window.__grow(30); A.softReflow(function () { window.__grow(40); }); })")
        self.trace_check(samples, "nested resize", True)
        self.settled("the nested resize after its trace")
        self.drawer_done()

    def test_22c_a_resize_while_a_tool_switch_fades_still_settles_and_the_switch_completes(self):
        self.drawer_open("images")
        # in one page call, so the 20 ms gap does not depend on the browser's round trip: the old pane is fading out (80 ms)
        self.js("var A = window.__aspTest; T.tool('search'); setTimeout(function () { A.softReflow(function () { window.__grow(40); }); }, 20); '1'")
        time.sleep(1.2)
        self.settled("a resize while a tool switch fades")
        self.assertEqual(self.js("JSON.stringify(T.q('#asp-root [data-tool=\"search\"]').getAttribute('aria-expanded'))"), "true")
        self.assertTrue(self.js("JSON.stringify(!!T.q('#asp-root [data-pane=\"search\"]'))"), "the switch to Search never completed")
        self.assertEqual(self.js("JSON.stringify(getComputedStyle(T.q('#asp-root [data-pane=\"search\"]')).opacity)"), "1")
        self.drawer_done()
        # the real thing: the Search pane's own redraws during a switch, at several moments
        for gap in (0, 30, 70, 110, 150, 200, 260, 330):
            self.js("T.tool('images'); '1'")
            time.sleep(0.9)
            self.js("T.tool('search'); '1'")
            time.sleep(gap / 1000)
            self.js("var b = T.q('#asp-root [data-kind=\"illustration\"]'); if (b) b.click(); '1'")
            time.sleep(gap / 2000)
            self.js("var b = T.q('#asp-root [data-kind=\"photo\"]'); if (b) b.click(); '1'")
            time.sleep(1.3)
            self.settled(f"a second change {gap} ms into a tool switch")
        self.drawer_done()

    def test_22d_a_tone_resize_while_a_tool_switch_fades_does_not_cancel_it(self):
        """Issue 139: a Tone resize on the old pane while a tool switch fades it out leaves the switch to finish."""
        for gap in (0, 20, 50):
            self.drawer_open("colour")
            # in one page call, so the gap does not depend on the browser's round trip: the old pane is fading out (80 ms)
            self.js(f"var A = window.__aspTest; T.tool('effects'); setTimeout(function () {{ A.resizePane(); }}, {gap}); '1'")
            time.sleep(1.2)
            self.settled(f"a Tone resize {gap} ms into a tool switch")
            self.assertEqual(self.js("JSON.stringify(T.q('#asp-root [data-tool=\"effects\"]').getAttribute('aria-expanded'))"), "true")
            self.assertTrue(self.js("JSON.stringify(!!T.q('#asp-root [data-pane=\"effects\"]'))"), f"{gap} ms: the switch to Effects never completed")
            self.assertEqual(self.js("JSON.stringify(getComputedStyle(T.q('#asp-root [data-pane=\"effects\"]')).opacity)"), "1")
            self.drawer_done()

    def test_23_the_chosen_kind_shows_and_each_label_sits_on_its_control_s_first_line(self):
        self.run_browser("set", "viewport", "1280", "900")
        self.js("var x = T.q('#asp-root .asp-exp'); delete x.addEventListener; delete x.removeEventListener; '1'")
        self.ensure()
        measure = """JSON.stringify((function () {
            function flat(list) { var r = []; list.forEach(function (k) { if (getComputedStyle(k).display === 'contents') r = r.concat(flat(Array.prototype.slice.call(k.children))); else r.push(k); }); return r; }
            var kids = flat(Array.prototype.slice.call(T.q('#asp-root .asp-sform').children)), out = [];
            for (var i = 0; i < kids.length - 1; i++) {
              var l = kids[i]; if (!l.classList.contains('asp-sl')) continue;
              var c = kids[i + 1], lr = l.getBoundingClientRect(), top, h;
              if (c.classList.contains('asp-qbox')) { top = c.querySelector('.asp-qtx').getBoundingClientRect().top; h = 18; }
              else if (c.classList.contains('asp-fld')) { var r = c.getBoundingClientRect(); top = r.top; h = r.height; }
              else if (c.classList.contains('asp-cnote')) { top = c.getBoundingClientRect().top + parseFloat(getComputedStyle(c).paddingTop); h = 16; }
              else { var f = c.querySelector('button,select,.asp-pill') || c, fr = f.getBoundingClientRect(); top = fr.top; h = fr.height; }
              out.push([l.textContent.trim(), +((lr.top + lr.height / 2) - (top + h / 2)).toFixed(1)]);
            }
            var on = T.q('#asp-root [data-kind][aria-checked="true"]'), off = T.q('#asp-root [data-kind][aria-checked="false"]');
            return {rows: out, on: on && getComputedStyle(on).backgroundColor, off: off && getComputedStyle(off).backgroundColor};
        })())"""
        for kind in ("photo", "illustration", "infographic", "photo"):
            self.js("T.q('#asp-root [data-kind=\"" + kind + "\"]').click(); '1'"); self.wait(1.0)
            m = self.js(measure)
            self.assertNotEqual(m["on"], m["off"], f"{kind}: the chosen kind should look chosen")
            self.assertNotEqual(m["on"], "rgba(0, 0, 0, 0)", kind)
            bad = [r for r in m["rows"] if abs(r[1]) > 0.75]
            self.assertEqual(bad, [], f"{kind}: labels off their control's first line (px): {m['rows']}")


@unittest.skipUnless(BROWSER, "agent-browser is not installed: the overlay browser test is skipped")
class PanelInBrowser(unittest.TestCase):
    """Issue 85: the side panel that pushes the page, in a real headless browser."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        d = Path(cls.tmp.name)
        cls.file = d / "envato-slots.json"
        site = d / "site"
        site.mkdir()
        slots.save(cls.file, {"version": 1, "slots": {}})
        data = slots.load(cls.file)
        for sid, n, where in (("one", 14, "Home, hero, banner"), ("two", 4, "Home, how it works, step 02"), ("three", 4, "Home, footer")):
            s = slots.new_slot(where, "q", "photos", {})
            s["candidates"] = [dict(make(i), id=slots.item_id(make(i)["link"])) for i in range(1, n + 1)]
            data["slots"][sid] = s
        data["slots"]["two"].update(state="locked", crop={"x": 30, "y": 70, "zoom": 1.5})
        data["slots"]["three"].update(state="licensed", file="own.jpg", source="o.jpg", licensed_at="2026-01-01")
        slots.save(cls.file, data)
        cls.page_port, cls.helper_port = StripInBrowser._free(), StripInBrowser._free()
        cls.helper = slots.serve(cls.file, cls.helper_port, {f"http://127.0.0.1:{cls.page_port}"}, 3600)
        threading.Thread(target=cls.helper.serve_forever, daemon=True).start()
        (site / "index.html").write_text(PANEL_PAGE.replace("HELPER", str(cls.helper_port)))
        (site / "own.jpg").write_bytes(b"x")
        cls.web = http.server.ThreadingHTTPServer(("127.0.0.1", cls.page_port), functools.partial(Quiet, directory=str(site)))
        threading.Thread(target=cls.web.serve_forever, daemon=True).start()
        cls.env = {**os.environ, "AGENT_BROWSER_SESSION": f"panel-test-{os.getpid()}"}
        cls.run_browser("open", f"http://127.0.0.1:{cls.page_port}/index.html")
        cls.run_browser("set", "viewport", "1440", "900")
        time.sleep(2)
        cls.run_browser("eval", HELPERS)

    @classmethod
    def tearDownClass(cls):
        subprocess.run([BROWSER, "close"], capture_output=True, env=cls.env, timeout=30)
        cls.web.shutdown(); cls.web.server_close()
        cls.helper.shutdown(); cls.helper.server_close()
        cls.tmp.cleanup()

    run_browser = classmethod(StripInBrowser.run_browser.__func__)
    js = StripInBrowser.js
    wait = StripInBrowser.wait

    def geo(self):
        return self.js(GEO)

    def rail(self):
        self.js("T.q('#asp-root .asp-rail').click(); '1'")

    def key(self, sel, key):
        self.js(f"document.querySelector({json.dumps(sel)}).dispatchEvent(new KeyboardEvent('keydown', {{key: {json.dumps(key)}, bubbles: true, cancelable: true}})); '1'")
        self.wait(0.5)

    def open_panel(self):
        self.rail()
        self.wait(0.7)

    def close_panel(self):
        self.js("T.q('#asp-root .asp-dx').click(); '1'")
        self.wait(0.6)

    def selected(self):
        return self.js("JSON.stringify(T.qa('#asp-root [role=tab]').map(function (t) { return [t.getAttribute('aria-selected'), t.tabIndex]; }))")

    def test_01_closed_state_is_a_slim_tab_on_the_left_edge(self):
        r = self.js("""JSON.stringify({tag: T.q('#asp-root .asp-rail').tagName, n: T.q('#asp-root .asp-rail-n').textContent, l: T.q('#asp-root .asp-rail-l').textContent,
            lh: T.q('#asp-root .asp-rail-l').hidden, exp: T.q('#asp-root .asp-rail').getAttribute('aria-expanded'), label: T.q('#asp-root .asp-rail').getAttribute('aria-label'),
            rect: [T.q('#asp-root .asp-rail').getBoundingClientRect().left, T.q('#asp-root .asp-rail').getBoundingClientRect().width],
            vis: getComputedStyle(T.q('#asp-root .asp-drw')).visibility, inert: T.q('#asp-root .asp-drw').inert, dr: T.q('#asp-root .asp-drw').getBoundingClientRect().right,
            dot: getComputedStyle(T.q('#asp-root .asp-rail .asp-conn')).width, cls: document.documentElement.className, st: document.documentElement.getAttribute('style')})""")
        self.assertEqual((r["tag"], r["n"], r["l"], r["lh"], r["exp"]), ("BUTTON", "3", "1", False, "false"))
        self.assertEqual(r["rect"], [0, 36])
        self.assertIn("3 slots, 1 to license", r["label"])
        self.assertEqual((r["vis"], r["inert"], r["dr"]), ("hidden", True, 0))   # nothing of the drawer shows
        self.assertEqual(r["dot"], "6px")
        self.assertEqual((r["cls"], r["st"]), ("", None))                         # the page is untouched while closed

    def test_02_open_pushes_the_page_and_close_puts_everything_back(self):
        self.js("window.scrollTo({top: 300, behavior: 'instant'}); '1'"); self.wait(0.3)
        before = self.geo()
        self.assertEqual((before["hl"], before["nav"][0], before["marks"]), (0, 0, 0))
        self.open_panel()
        r = self.geo()
        self.assertEqual((r["dr"], r["dw"]), (360, 360))                           # a 360 px drawer
        self.assertEqual((r["hl"], r["bl"]), (360, 360))                           # the page's left edge is the drawer's right edge
        self.assertAlmostEqual(r["bw"], before["bw"] - 360, delta=0.5)             # the layout is narrower, not shifted off screen
        self.assertLessEqual(r["sw"], r["cw"])                                     # no horizontal overflow
        self.assertEqual(r["y"], 300)                                              # the scroll position did not change
        self.assertEqual(r["nav"], [360, before["nav"][1] - 360])                  # the fixed header moved and narrowed with the page
        self.assertEqual(r["side"], 370)                                           # a fixed element on the left moved too
        self.assertEqual(r["right"], before["right"])                              # one anchored on the right stayed
        self.assertEqual(r["sticky"], 360)                                         # a sticky header rides the flow
        self.assertEqual(r["marks"], 2)
        a = self.js("JSON.stringify([document.activeElement.id, T.q('#asp-root .asp-drw').inert, T.q('#asp-root .asp-rail').getAttribute('aria-expanded'), getComputedStyle(T.q('#asp-root .asp-drw')).boxShadow])")
        self.assertEqual(a[:3], ["asp-t0", False, "true"])                         # focus went into the drawer
        self.assertRegex(a[3], r"^rgba\(238, 241, 245, 0\.1\) -?1px 0px 0px 0px inset$")   # a hairline edge, no blurred drop shadow
        self.close_panel()
        r = self.geo()
        self.assertEqual((r["dr"], r["hl"], r["bl"], r["nav"], r["side"], r["sticky"], r["marks"], r["y"]), (0, 0, 0, before["nav"], 10, 0, 0, 300))
        self.assertEqual(self.js("JSON.stringify([document.documentElement.className, document.documentElement.getAttribute('style'), document.getElementById('fixednav').getAttribute('style'), "
                                 "document.activeElement.className, getComputedStyle(T.q('#asp-root .asp-drw')).visibility, T.q('#asp-root .asp-rail').getAttribute('aria-expanded')])"),
                         ["", None, None, "asp-rail", "hidden", "false"])          # restored; focus back on the tab on the edge
        self.js("window.scrollTo({top: 0, behavior: 'instant'}); '1'")

    def test_03_four_tabs_arrow_keys_and_escape(self):
        self.open_panel()
        roles = self.js("""JSON.stringify({list: T.q('#asp-root [role=tablist]').getAttribute('aria-label'), tabs: T.qa('#asp-root [role=tab]').map(function (t) { return t.textContent.replace(/\\s+/g, ' ').trim() + ':' + t.getAttribute('aria-controls'); }),
            panels: T.qa('#asp-root [role=tabpanel]').map(function (p) { return p.id + '<' + p.getAttribute('aria-labelledby') + ':' + p.hidden; })})""")
        self.assertEqual(roles["tabs"], ["Slots 3:asp-p0", "Activity 0:asp-p1", "License 1:asp-p2", "Styles 0:asp-p3"])
        self.assertEqual(roles["panels"], ["asp-p0<asp-t0:false", "asp-p1<asp-t1:true", "asp-p2<asp-t2:true", "asp-p3<asp-t3:true"])
        self.assertEqual(self.selected(), [["true", 0], ["false", -1], ["false", -1], ["false", -1]])
        for key, want in (("ArrowRight", 1), ("ArrowRight", 2), ("ArrowRight", 3), ("ArrowRight", 0), ("ArrowLeft", 3), ("Home", 0), ("End", 3)):
            self.key("#asp-root [role=tab][aria-selected=true]", key)
            sel = self.selected()
            self.assertEqual([s[0] for s in sel], ["true" if i == want else "false" for i in range(4)], key)
            self.assertEqual([s[1] for s in sel], [0 if i == want else -1 for i in range(4)], key)   # roving tabindex
            self.assertEqual(self.js("JSON.stringify([document.activeElement.id, T.qa('#asp-root [role=tabpanel]').map(function (p) { return p.hidden; })])"),
                             [f"asp-t{want}", [i != want for i in range(4)]], key)
        self.js("T.esc(); '1'"); self.wait(0.7)                                    # focus is in the drawer: Escape closes it
        self.assertEqual(self.js("JSON.stringify([T.q('#asp-root .asp-rail').getAttribute('aria-expanded'), document.activeElement.className, document.documentElement.className])"), ["false", "asp-rail", ""])
        self.open_panel()
        self.js("T.qa('#asp-root [role=tab]')[0].click(); '1'"); self.wait(0.5)    # leave it on Slots

    def test_04_slots_list_and_a_row_click_opens_the_strip_beside_the_drawer(self):
        rows = self.js("""JSON.stringify(T.qa('#asp-root .asp-srow').map(function (b) { return {id: b.dataset.slot, place: b.querySelector('.asp-spl').textContent, state: b.querySelector('.asp-chp').textContent,
            n: b.querySelector('.asp-sc').getAttribute('aria-label') + '|' + b.querySelector('.asp-sc').textContent, cur: b.getAttribute('aria-current'), dis: b.disabled, src: !!b.querySelector('img') && b.querySelector('img').getAttribute('src').indexOf('envatousercontent.com') > 0,
            crop: b.querySelector('img') ? b.querySelector('img').style.objectPosition + '|' + b.querySelector('img').style.transform : ''}; }))""")
        self.assertEqual([r["id"] for r in rows], ["one", "two", "three"])
        self.assertEqual([r["place"] for r in rows], ["Home, hero, banner", "Home, how it works, step 02", "Home, footer"])
        self.assertEqual([r["state"] for r in rows], ["Draft", "Locked", "Licensed"])
        self.assertEqual([r["n"] for r in rows], ["14 candidates|14", "4 candidates|4", "4 candidates|4"])
        self.assertTrue(all(r["src"] and not r["dis"] and r["cur"] == "false" for r in rows))
        self.assertEqual(rows[1]["crop"], "30% 70%|scale(1.5)")                   # the thumbnail carries the slot's crop
        self.js("window.scrollTo({top: 0, behavior: 'instant'}); '1'"); self.wait(0.3)
        self.js("T.q('#asp-root [data-slot=two]').click(); '1'"); self.wait(1.6)
        r = self.js("""JSON.stringify({y: window.scrollY, s: T.strip(), cur: T.qa('#asp-root .asp-srow').map(function (b) { return b.getAttribute('aria-current'); }),
            strip: T.q('#asp-root .asp-strip').getBoundingClientRect().toJSON(), img: T.q('#b').getBoundingClientRect().toJSON(), vw: document.documentElement.clientWidth, vh: innerHeight, hl: document.documentElement.getBoundingClientRect().left})""")
        self.assertGreater(r["y"], 500)                                            # the page scrolled to the slot
        self.assertEqual(r["s"], {"hidden": False, "state": "open"})
        self.assertEqual(r["cur"], ["false", "true", "false"])                     # its row is highlighted while the strip is open
        self.assertGreaterEqual(r["strip"]["left"], 360)                           # beside the drawer, never under it
        self.assertLessEqual(r["strip"]["right"], r["vw"])
        self.assertGreaterEqual(r["strip"]["top"], r["img"]["bottom"] - 1)         # below the image
        self.assertLessEqual(r["strip"]["bottom"], r["vh"])
        self.assertGreaterEqual(r["img"]["top"], 0)
        self.assertEqual(r["hl"], 360)
        # Escape order: the strip's tool drawer, then the strip (focus back on the image), then the panel
        self.js("T.esc(); '1'"); self.wait(0.6)
        self.assertEqual(self.js("JSON.stringify([T.q('[data-tool=images]').getAttribute('aria-expanded'), T.strip().hidden, T.q('#asp-root .asp-rail').getAttribute('aria-expanded')])"), ["false", False, "true"])
        self.js("T.esc(); '1'"); self.wait(0.6)
        self.assertEqual(self.js("JSON.stringify([T.strip().hidden, document.activeElement.id, T.qa('#asp-root .asp-srow').map(function (b) { return b.getAttribute('aria-current'); }), T.q('#asp-root .asp-rail').getAttribute('aria-expanded')])"),
                         [True, "b", ["false", "false", "false"], "true"])
        self.js("T.esc(); '1'"); self.wait(0.7)
        self.assertEqual(self.js("JSON.stringify(T.q('#asp-root .asp-rail').getAttribute('aria-expanded'))"), "false")
        # with the focus in the drawer, Escape closes the drawer first and leaves the strip
        self.open_panel()
        self.js("var b = T.q('#asp-root [data-slot=one]'); b.focus(); b.dispatchEvent(new MouseEvent('click', {bubbles: true, detail: 1})); '1'"); self.wait(1.4)
        self.assertEqual(self.js("JSON.stringify([T.strip().hidden, document.activeElement.dataset.slot])"), [False, "one"])
        self.js("T.esc(); '1'"); self.wait(0.7)
        self.assertEqual(self.js("JSON.stringify([T.strip().hidden, T.q('#asp-root .asp-rail').getAttribute('aria-expanded')])"), [False, "false"])
        self.js("T.esc(); '1'"); self.wait(0.5)                                    # now the strip's own tool drawer, then the strip
        self.js("T.esc(); '1'"); self.wait(0.5)
        self.assertTrue(self.js("JSON.stringify(T.strip().hidden)"))

    def test_05_activity_tab_shows_the_request_log(self):
        self.js("window.scrollTo({top: 0, behavior: 'instant'}); document.getElementById('a').click(); '1'"); self.wait(0.6)
        self.js("T.act('more'); '1'"); self.wait(0.9)
        self.js("""var i = T.q('#asp-root #asp-sin'); i.value = 'warmer'; i.dispatchEvent(new Event('input', {bubbles: true})); T.act('send'); '1'"""); self.wait(0.9)
        self.js("T.esc(); T.esc(); '1'"); self.wait(0.5)
        self.open_panel()
        self.key("#asp-root [role=tab][aria-selected=true]", "ArrowRight")
        self.wait(0.4)
        r = self.js("""JSON.stringify({rows: T.qa('#asp-root .asp-ar').map(function (li) { return li.textContent; }), n: T.q('#asp-root [data-n=act]').textContent, cap: T.q('#asp-p1').textContent,
            sel: T.q('#asp-root [role=tab][aria-selected=true]').id, p0: T.q('#asp-p0').hidden})""")
        self.assertEqual((r["sel"], r["p0"], r["n"]), ("asp-t1", True, "1"))
        self.assertEqual(len(r["rows"]), 1)
        for part in ("one", "Copied", "warmer"):                                   # slot, status, brief
            self.assertIn(part, r["rows"][0])
        self.assertRegex(r["rows"][0], r"\d\d?:\d\d")                               # the time
        self.assertNotIn("Requests to Claude", r["cap"]); self.assertNotIn("Newest first", r["cap"])

    def test_06_license_tab_lists_the_locked_and_licensed_slots_with_the_count(self):
        self.key("#asp-root [role=tab][aria-selected=true]", "End")
        self.wait(0.8)
        r = self.js("""JSON.stringify({rows: T.qa('#asp-root .asp-lr').map(function (r) { return [r.dataset.st, r.querySelector('.asp-lchip').textContent]; }),
            list: T.q('#asp-root .asp-lic-list').hidden, empty: T.q('#asp-root .asp-lic-empty').hidden,
            n: T.q('#asp-root [data-n=lic]').textContent, gold: T.q('#asp-root [data-n=lic]').classList.contains('asp-gold'), hdr: T.q('#asp-root .asp-rail').getAttribute('aria-label'),
            conn: T.q('#asp-root .asp-dconn').textContent + '|' + T.q('#asp-root .asp-dconn').getAttribute('aria-label'), all: T.q('#asp-root .asp-drw').textContent + T.q('#asp-root .asp-rail').getAttribute('aria-label')})""")
        self.assertEqual(r["rows"], [["ready", "Ready"], ["placed", "In place"]])        # the locked slot, then the licensed one
        self.assertEqual((r["list"], r["empty"], r["n"], r["gold"]), (False, True, "1", True))   # the one locked slot is not yet licensed
        self.assertIn("3 slots, 1 to license", r["hdr"])                            # the counts live on the tabs and the rail, not in a header line
        self.assertEqual(r["conn"], "Offline|Not listening: requests are copied")
        self.assertNotRegex(r["all"], "[\u2013\u2014]")                             # no em or en dashes in visible text
        self.close_panel()

    def test_07_frame_trace_of_one_open_and_one_close(self):
        def trace(action, ms, final):
            self.js(f"T.ftrace({ms}); {action}; '1'")
            self.wait(ms / 1000 + 0.5)
            s = self.js("JSON.stringify(window.__ft)")
            self.assertGreaterEqual(len(s), 8, "the motion should span several frames")
            for t, dr, hl, nav in s:
                self.assertLessEqual(abs(dr - hl), 1, f"drawer right edge and page left edge differ at {t} ms: {dr} vs {hl}")
                self.assertLessEqual(abs(nav - hl), 1, f"the fixed header's left edge and the page's differ at {t} ms")
            vals = [x[2] for x in s]
            self.assertEqual(vals[-1], final)
            n = next(i for i, v in enumerate(vals) if abs(v - final) < 0.01)    # first frame at the end value
            self.assertTrue(all(abs(v - final) < 0.01 for v in vals[n:]), "something moved after the motion stopped")
            steps = [abs(vals[i] - vals[i - 1]) for i in range(1, n + 1)]
            self.assertGreater(len(steps), 4)
            self.assertLessEqual(steps[-1], steps[-2] + 0.75, f"a step at the very end ({steps[-4:]})")
            self.assertLess(steps[-1], 2.0)
            mono = [vals[i] - vals[i - 1] for i in range(1, n + 1)]
            self.assertTrue(all(m >= -0.01 for m in mono) if final else all(m <= 0.01 for m in mono), "the motion should go one way")
            if os.environ.get("STRIP_TRACE"):
                print(f"\n{action[:30]}: {len(s)} frames, ends at frame {n}: {[[x[0], x[1], x[2]] for x in s[:3]]} ... {[[x[0], x[1], x[2]] for x in s[max(0, n - 3):n + 1]]}, last steps {[round(x, 2) for x in steps[-4:]]}")
        trace("T.q('#asp-root .asp-rail').click()", 700, 360)
        trace("T.q('#asp-root .asp-dx').click()", 700, 0)
        self.assertEqual(self.js("JSON.stringify([document.documentElement.className, document.documentElement.getAttribute('style')])"), ["", None])

    def test_07b_absolute_elements_anchored_to_the_root_move_with_the_push(self):
        """Issue 91: an absolute element placed against the root stays under the drawer unless it is pushed; one in a positioned parent rides the page."""
        self.js("""var h = '<div id=absroot style="position:absolute;left:0;top:200px;width:90px;height:30px;background:#fc9"></div>'
            + '<div id=posparent style="position:relative;height:60px;margin:0 0 0 0"><div id=absin style="position:absolute;left:0;top:0;width:90px;height:30px;background:#9cf"></div></div>';
            var w = document.createElement('div'); w.id = 'abswrap'; w.innerHTML = h; document.body.appendChild(w); '1'""")
        L = "JSON.stringify([+T.q('#absroot').getBoundingClientRect().left.toFixed(3), +T.q('#absin').getBoundingClientRect().left.toFixed(3), +T.q('#fixedside').getBoundingClientRect().left.toFixed(3), +document.documentElement.getBoundingClientRect().left.toFixed(3)])"
        try:
            self.assertEqual(self.js(L), [0, 0, 10, 0])
            self.open_panel()
            self.assertEqual(self.js(L), [360, 360, 370, 360])                     # the root-anchored one clears the drawer; the inner one moved only with the page; the fixed one as before
            self.assertEqual(self.js("JSON.stringify([T.q('#absroot').hasAttribute('data-asp-fx'), T.q('#absin').hasAttribute('data-asp-fx')])"), [True, False])
            self.close_panel()
            self.assertEqual(self.js(L), [0, 0, 10, 0])                            # back exactly where it started
            self.assertEqual(self.js("JSON.stringify([T.q('#absroot').getAttribute('style').indexOf('--asp'), T.q('#absroot').hasAttribute('data-asp-fx')])"), [-1, False])
            def trace(action, ms, final):
                self.js(f"""window.__at = []; (function () {{ var a = T.q('#absroot'), h = document.documentElement, t0 = performance.now();
                    (function f() {{ window.__at.push([Math.round(performance.now() - t0), +a.getBoundingClientRect().left.toFixed(3), +h.getBoundingClientRect().left.toFixed(3)]);
                    if (performance.now() - t0 < {ms}) requestAnimationFrame(f); }})(); }})(); {action}; '1'""")
                self.wait(ms / 1000 + 0.5)
                s = self.js("JSON.stringify(window.__at)")
                self.assertGreaterEqual(len(s), 8)
                for t, a, hl in s:
                    self.assertLessEqual(abs(a - hl), 1, f"the root-anchored element and the page differ at {t} ms: {a} vs {hl}")
                vals = [x[1] for x in s]
                self.assertEqual(vals[-1], final)
                n = next(i for i, v in enumerate(vals) if abs(v - final) < 0.01)
                self.assertTrue(all(abs(v - final) < 0.01 for v in vals[n:]), "something moved after the motion stopped")
                steps = [abs(vals[i] - vals[i - 1]) for i in range(1, n + 1)]
                self.assertGreater(len(steps), 4)
                self.assertLessEqual(steps[-1], steps[-2] + 0.75, f"a step at the very end ({steps[-4:]})")
                self.assertLess(steps[-1], 2.0)
                if os.environ.get("STRIP_TRACE"):
                    print(f"\n{action[:30]}: {len(s)} frames, last frames {s[max(0, n - 3):n + 2]}, last steps {[round(x, 2) for x in steps[-4:]]}")
            trace("T.q('#asp-root .asp-rail').click()", 700, 360)
            trace("T.q('#asp-root .asp-dx').click()", 700, 0)
            self.assertEqual(self.js(L), [0, 0, 10, 0])
        finally:
            self.js("var w = document.getElementById('abswrap'); if (w) w.remove(); '1'")

    def test_08_phone_sheet_does_not_push(self):
        self.run_browser("set", "viewport", "390", "844"); self.wait(0.8)
        r = self.js("JSON.stringify({pos: getComputedStyle(T.q('#asp-root .asp-rail')).bottom, w: T.q('#asp-root .asp-rail').getBoundingClientRect().width, h: T.q('#asp-root .asp-rail').getBoundingClientRect().height})")
        self.assertEqual((r["pos"], r["h"]), ("12px", 40))                          # the capsule, bottom left
        self.assertGreater(r["w"], 60)
        self.open_panel()
        g = self.js("""JSON.stringify({d: T.q('#asp-root .asp-drw').getBoundingClientRect().toJSON(), vh: innerHeight, vw: innerWidth, hl: document.documentElement.getBoundingClientRect().left, cls: document.documentElement.className,
            nav: T.q('#fixednav').getBoundingClientRect().left, sw: document.documentElement.scrollWidth, cw: document.documentElement.clientWidth, marks: document.querySelectorAll('[data-asp-fx]').length})""")
        self.assertAlmostEqual(g["d"]["bottom"], g["vh"], delta=1)                  # a bottom sheet
        self.assertEqual((g["d"]["left"], g["d"]["width"]), (0, g["vw"]))
        self.assertEqual((g["hl"], g["cls"], g["nav"], g["marks"]), (0, "", 0, 0))  # nothing pushed
        self.assertLessEqual(g["sw"], g["cw"])
        self.close_panel()
        self.assertEqual(self.js("JSON.stringify(getComputedStyle(T.q('#asp-root .asp-drw')).visibility)"), "hidden")
        self.run_browser("set", "viewport", "1440", "900"); self.wait(0.8)

    def test_09_reduced_motion_is_instant(self):
        self.run_browser("set", "media", "light", "reduced-motion"); self.wait(0.4)
        self.assertTrue(self.js("JSON.stringify(matchMedia('(prefers-reduced-motion: reduce)').matches)"))
        r = self.js("T.q('#asp-root .asp-rail').click(); JSON.stringify({dr: T.q('#asp-root .asp-drw').getBoundingClientRect().right, hl: document.documentElement.getBoundingClientRect().left, nav: T.q('#fixednav').getBoundingClientRect().left})")
        self.assertEqual((r["dr"], r["hl"], r["nav"]), (360, 360, 360))             # there at once, in the same task
        r = self.js("T.q('#asp-root .asp-dx').click(); JSON.stringify({dr: T.q('#asp-root .asp-drw').getBoundingClientRect().right, hl: document.documentElement.getBoundingClientRect().left, cls: document.documentElement.className})")
        self.assertEqual((r["dr"], r["hl"], r["cls"]), (0, 0, ""))
        self.run_browser("set", "media", "light"); self.wait(0.3)

    def test_09b_tooltips_work_in_the_panel_and_the_counts_show_once(self):
        self.open_panel()
        self.js("T.qa('#asp-root [role=tab]')[0].click(); '1'"); self.wait(0.5)
        r = self.js("""JSON.stringify({text: T.q('#asp-root .asp-drw').innerText, sc: T.q('#asp-root .asp-sc').innerText, ct: !!T.q('#asp-root .asp-dct'), titles: T.qa('#asp-root [title]').length,
            conn: T.q('#asp-root .asp-dconn-t').textContent})""")
        for gone in ("On this site", "candidates", "slots, ", "Requests to Claude", "Newest first"):
            self.assertNotIn(gone, r["text"])
        self.assertEqual((r["ct"], r["titles"], r["conn"]), (False, 0, "Offline"))
        self.assertEqual(r["sc"], "14")
        self.js(over("#asp-root .asp-dconn")); self.wait(0.7)
        t = self.js(tip_state()); self.assertTrue(t["on"]); self.assertEqual(t["text"], "Not listening: requests are copied")
        pos = self.js("""JSON.stringify({tip: T.q('#asp-root .asp-tip').getBoundingClientRect().toJSON(), vw: innerWidth, vh: innerHeight})""")
        self.assertGreaterEqual(pos["tip"]["left"], 0); self.assertLessEqual(pos["tip"]["right"], pos["vw"]); self.assertGreaterEqual(pos["tip"]["top"], 0)
        self.js("T.esc(); '1'"); self.wait(0.8)                                       # Escape dismisses the tip (and, as ever, the panel)
        self.assertFalse(self.js(tip_state())["on"])
        self.open_panel()
        self.js(over("#asp-root [data-slot=one] .asp-sc")); self.wait(0.7)
        self.assertEqual(self.js(tip_state()), {"on": True, "text": "14 candidates"})
        self.js(out("#asp-root [data-slot=one] .asp-sc")); self.wait(0.3)
        self.assertFalse(self.js(tip_state())["on"])
        self.close_panel()

    def test_10_teardown_restores_the_page(self):
        self.open_panel()
        self.assertEqual(self.geo()["marks"], 2)
        self.js("window.dispatchEvent(new Event('asp-teardown')); '1'"); self.wait(0.5)
        r = self.js("""JSON.stringify({root: !!document.getElementById('asp-root'), cls: document.documentElement.className, st: document.documentElement.getAttribute('style'),
            marks: document.querySelectorAll('[data-asp-fx],[data-asp-fw]').length, nav: document.getElementById('fixednav').getAttribute('style'), left: document.getElementById('fixednav').getBoundingClientRect().left,
            hl: document.documentElement.getBoundingClientRect().left, ml: getComputedStyle(document.documentElement).marginLeft, ox: getComputedStyle(document.documentElement).overflowX})""")
        self.assertEqual((r["root"], r["cls"], r["st"], r["marks"], r["nav"], r["left"], r["hl"], r["ml"], r["ox"]), (False, "", None, 0, None, 0, 0, "0px", "visible"))


# ---- Issue 83: the License tab ----

PNG1 = bytes.fromhex("89504e470d0a1a0a0000000d49484452000000010000000108060000001f15c4890000000d4944415478da63f8cfc0f01f0005000201a5f645400000000049454e44ae426082")

LICENSE_PAGE = """<!doctype html><meta charset=utf-8><title>license fixture</title>
<script>
window.__first = null; window.__loadAt = null;
addEventListener('load', function () { window.__loadAt = performance.now(); });
new MutationObserver(function (ms, ob) {
  if (document.querySelector('#asp-root,.asp-slot,.asp-mbox')) { window.__first = performance.now(); ob.disconnect(); }
}).observe(document, {childList: true, subtree: true, attributes: true});
</script>
<style>body{margin:0;font-family:sans-serif}.box{width:min(400px,calc(100% - 120px));height:200px;margin:30px 60px;position:relative;background:#ccc}</style>
<div class=box><img id=a data-envato-slot="alpha" src="data:image/gif;base64,R0lGODlhAQABAAAAACw=" style="width:100%;height:100%"></div>
<div class=box><img id=b data-envato-slot="bravo" src="data:image/gif;base64,R0lGODlhAQABAAAAACw=" style="width:100%;height:100%"></div>
<div class=box><img id=c data-envato-slot="charlie" src="data:image/gif;base64,R0lGODlhAQABAAAAACw=" style="width:100%;height:100%"></div>
<div class=box><img id=d data-envato-slot="delta" src="data:image/gif;base64,R0lGODlhAQABAAAAACw=" style="width:100%;height:100%"></div>
<div class=box><img id=e data-envato-slot="echo" src="data:image/gif;base64,R0lGODlhAQABAAAAACw=" style="width:100%;height:100%"></div>
<div style="height:1200px"></div>
<script src="http://127.0.0.1:HELPER/overlay.js" defer></script>"""

LHELP = """window.R = {
  rows: function () { return Array.prototype.map.call(document.querySelectorAll('#asp-root .asp-lr'), function (r) { return {id: r.dataset.id, st: r.dataset.st, chip: r.querySelector('.asp-lchip').textContent, line: r.querySelector('.asp-lx').textContent, btn: r.querySelector('.asp-lbtn').dataset.lact, code: r.querySelector('code').textContent}; }); },
  opens: [], mode: 'allow',
  q: function (s) { return document.querySelector('#asp-root ' + s); },
  pick: function (id, name, bytes) { R.q('.asp-lr[data-id=' + id + '] .asp-lbtn').click(); var dt = new DataTransfer(); dt.items.add(new File([new Uint8Array(bytes)], name));
    var inp = R.q('.asp-lfile'); inp.files = dt.files; inp.dispatchEvent(new Event('change', {bubbles: true})); }
};
window.open = function (u) { window.R.opens.push(u); return window.R.mode === 'allow' ? {closed: false} : null; };
'1'"""


class Dropper(http.server.SimpleHTTPRequestHandler):
    """The fixture site: serves public/. A request for /img/delta-* is refused, as a site that cannot show a new file yet."""
    def log_message(self, *a):
        pass

    def do_GET(self):
        if self.path.startswith("/img/delta-"):
            self.send_error(404)
            return
        super().do_GET()


@unittest.skipUnless(BROWSER, "agent-browser is not installed: the overlay browser test is skipped")
class StylesTabInBrowser(unittest.TestCase):
    """Issue 118, part A: the Styles tab in the drawer (list, New style, editor, default, remove, the ease)."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        d = Path(cls.tmp.name)
        cls.file = d / "envato-slots.json"
        site = d / "site"
        site.mkdir()
        slots.save(cls.file, {"version": 1, "slots": {}})
        data = slots.load(cls.file)
        data.update(json.loads(json.dumps(STYLE_FILE)))
        for sid, n, where in (("one", 4, "Home, hero, banner"), ("two", 4, "Home, how it works, step 02")):
            s = slots.new_slot(where, "q", "photos", {})
            s["candidates"] = [dict(make(i), id=slots.item_id(make(i)["link"])) for i in range(1, n + 1)]
            data["slots"][sid] = s
        data["slots"]["one"]["style"] = "moody"                      # linked: Moody cannot be removed
        slots.save(cls.file, data)
        cls.page_port, cls.helper_port = StripInBrowser._free(), StripInBrowser._free()
        cls.helper = slots.serve(cls.file, cls.helper_port, {f"http://127.0.0.1:{cls.page_port}"}, 3600)
        threading.Thread(target=cls.helper.serve_forever, daemon=True).start()
        (site / "index.html").write_text(PANEL_PAGE.replace("HELPER", str(cls.helper_port)))
        cls.web = http.server.ThreadingHTTPServer(("127.0.0.1", cls.page_port), functools.partial(Quiet, directory=str(site)))
        threading.Thread(target=cls.web.serve_forever, daemon=True).start()
        cls.env = {**os.environ, "AGENT_BROWSER_SESSION": f"styles-tab-test-{os.getpid()}"}
        cls.run_browser("open", f"http://127.0.0.1:{cls.page_port}/index.html")
        cls.run_browser("set", "viewport", "1440", "900")
        time.sleep(2)
        cls.run_browser("eval", HELPERS)

    @classmethod
    def tearDownClass(cls):
        subprocess.run([BROWSER, "close"], capture_output=True, env=cls.env, timeout=30)
        cls.web.shutdown(); cls.web.server_close()
        cls.helper.shutdown(); cls.helper.server_close()
        cls.tmp.cleanup()

    run_browser = classmethod(StripInBrowser.run_browser.__func__)
    js = StripInBrowser.js
    wait = StripInBrowser.wait
    trace_check = KeepersInBrowser.trace_check

    def styles(self):
        time.sleep(0.8)
        return json.loads(self.file.read_text())["styles"]

    def until(self, expr, secs=8):
        end = time.time() + secs
        while time.time() < end:
            if self.js(f"JSON.stringify(!!({expr}))"):
                return True
            time.sleep(0.2)
        self.fail(f"never became true: {expr}")

    def click(self, sel):
        self.js(f"T.q('#asp-root {sel}').click(); '1'")
        self.wait(0.6)

    def row(self, sid):
        return self.js(f"""JSON.stringify((function () {{ var b = T.q('#asp-root .asp-strw[data-sid="{sid}"]'); if (!b) return null;
            return {{name: b.querySelector('.asp-stnt').textContent, badge: !!b.querySelector('.asp-sdef'), meta: b.querySelector('.asp-stm').textContent, count: b.querySelector('.asp-stc').textContent}}; }})())""")

    def type_in(self, key, text):
        self.js(f"var i = T.q('#asp-root #asp-sf-{key}'); i.value = {json.dumps(text)}; i.dispatchEvent(new Event('input', {{bubbles: true}})); '1'")
        time.sleep(1.0)

    def editing(self):
        return self.js("JSON.stringify(!!T.q('#asp-root [data-v=\"edit\"]:not([hidden])'))")

    def open_styles(self):
        if self.js("JSON.stringify(T.q('#asp-root .asp-rail').getAttribute('aria-expanded'))") != "true":
            self.click(".asp-rail")
            self.wait(0.5)
        if self.js("JSON.stringify(T.q('#asp-root #asp-p3').hidden)"):
            self.click("#asp-t3")
        self.until("!T.q('#asp-root #asp-p3').hidden")

    def open_editor(self, sid):
        if self.editing():
            self.click('[data-sa="back"]')
        self.click(f'.asp-strw[data-sid="{sid}"]')
        self.until("T.q('#asp-root [data-v=\"edit\"]:not([hidden])')")

    def test_01_the_tab_and_its_badge_and_arrow_keys_over_four_tabs(self):
        self.click(".asp-rail")
        self.wait(0.5)
        names = self.js("JSON.stringify(T.qa('#asp-root [role=\"tab\"]').map(function (t) { return t.id + ':' + t.textContent.replace(/\\s+/g, ' ').trim(); }))")
        self.assertEqual(names, ["asp-t0:Slots 2", "asp-t1:Activity 0", "asp-t2:License 0", "asp-t3:Styles 4"])
        self.assertEqual(self.js("JSON.stringify(T.q('#asp-root #asp-t3').getAttribute('aria-controls'))"), "asp-p3")
        fits = self.js("JSON.stringify(T.qa('#asp-root [role=\"tab\"]').map(function (t) { return t.scrollWidth <= t.clientWidth + 1; }))")
        self.assertEqual(fits, [True] * 4)

        def key(k):
            self.js(f"T.q('#asp-root .asp-tabs').dispatchEvent(new KeyboardEvent('keydown', {{key: {json.dumps(k)}, bubbles: true, cancelable: true}})); '1'")
            self.wait(0.5)
            return self.js("JSON.stringify(T.qa('#asp-root [role=\"tab\"]').findIndex(function (t) { return t.getAttribute('aria-selected') === 'true'; }))")
        self.assertEqual(key("End"), 3)
        self.assertEqual(key("ArrowRight"), 0)
        self.assertEqual(key("ArrowLeft"), 3)
        self.assertEqual(key("Home"), 0)
        self.assertEqual(key("ArrowLeft"), 3)
        self.assertFalse(self.js("JSON.stringify(T.q('#asp-root #asp-p3').hidden)"))

    def test_02_the_list_rows(self):
        self.open_styles()
        self.assertIn("A style adds its words and filters", self.js("JSON.stringify(T.q('#asp-root .asp-sintro').textContent)"))
        ids = self.js("JSON.stringify(T.qa('#asp-root .asp-strw').map(function (b) { return b.dataset.sid; }))")
        self.assertEqual(ids, ["cand", "moody", "flat", "tile"])
        self.assertEqual(self.row("cand"), {"name": "Candid", "badge": True, "meta": "Photo · candid, warm light, natural colour", "count": "1 image"})
        self.assertEqual(self.row("moody"), {"name": "Moody", "badge": False, "meta": "Photo · moody, low key", "count": "1 image"})
        self.assertEqual(self.row("flat")["badge"], True)
        self.assertEqual(self.row("tile")["count"], "0 images")
        self.assertEqual(self.js("JSON.stringify(T.qa('#asp-root .asp-stl img').length)"), 0)
        text = self.js("JSON.stringify(T.q('#asp-root #asp-p3').textContent)")
        self.assertNotRegex(text, "[–—]")

    def test_03_new_style_from_a_preset_and_from_blank(self):
        self.open_styles()
        self.click('[data-sa="new"]')
        self.assertEqual(self.js("JSON.stringify(T.q('#asp-root [data-sa=\"new\"]').getAttribute('aria-expanded'))"), "true")
        self.click('.asp-pill[data-sk="illustration"]')
        presets = self.js("JSON.stringify(T.qa('#asp-root [data-g=\"preset\"] .asp-pill').map(function (b) { return b.textContent; }))")
        self.assertEqual(presets, ["Blank", "Flat vector", "Isometric", "Line art", "3D look"])
        self.click('.asp-pill[data-sp="isometric"]')
        self.until("T.q('#asp-root #asp-sf-name')")
        self.assertEqual(self.js("JSON.stringify(T.q('#asp-root #asp-sf-name').value)"), "Isometric")
        self.assertEqual(self.js("JSON.stringify(T.q('#asp-root #asp-sf-medium').value)"), "isometric")
        st = self.styles()
        self.assertEqual((st["isometric"]["kind"], st["isometric"]["medium"]), ("illustration", "isometric"))
        self.click('[data-sa="back"]')
        self.assertEqual(self.row("isometric")["meta"].split(" · ")[0], "Illustration")
        self.assertEqual(self.js("JSON.stringify(T.q('#asp-root #asp-t3 .asp-tn').textContent)"), "5")
        self.click('[data-sa="new"]')
        self.click('.asp-pill[data-sk="infographic"]')
        self.click('.asp-pill[data-sp=""]')
        self.until("T.q('#asp-root #asp-sf-name')")
        self.assertEqual(self.js("JSON.stringify(T.q('#asp-root #asp-sf-name').value)"), "New infographic style")
        st = self.styles()
        self.assertEqual((st["new-infographic-style"]["kind"], st["new-infographic-style"]["name"]), ("infographic", "New infographic style"))
        self.assertEqual(self.js("JSON.stringify(T.q('#asp-root #asp-t3 .asp-tn').textContent)"), "6")
        self.assertEqual(self.js("JSON.stringify(T.q('#asp-root [data-sa=\"def\"]').textContent)"), "Make default")

    def test_04_editor_edits_save_and_show_in_the_list(self):
        self.open_styles()
        self.open_editor("cand")
        self.assertEqual(self.js("JSON.stringify(T.q('#asp-root .asp-fixed').dataset.tip)"), "The kind is fixed once the style is made")
        self.type_in("name", "Candid two")
        self.assertEqual(self.js("JSON.stringify(T.q('#asp-root .asp-fsave').textContent)"), "Saved")
        self.type_in("words", "warm light, soft, golden hour")
        self.js("T.q('#asp-root .asp-pill[data-crit=\"orientation\"][data-val=\"portrait\"]').click(); '1'")
        time.sleep(0.8)
        self.js("T.q('#asp-root .asp-pill[data-sort=\"latest\"]').click(); '1'")
        st = self.styles()["cand"]
        self.assertEqual((st["name"], st["words"], st["sort"], st["filters"]), ("Candid two", ["warm light", "soft", "golden hour"], "latest", {"orientation": "portrait"}))
        pressed = self.js("JSON.stringify(T.qa('#asp-root .asp-spills .asp-pill[aria-pressed=\"true\"]').map(function (b) { return b.textContent; }))")
        self.assertEqual([p for p in pressed if p != "Any"], ["Portrait", "Newest"])
        self.js("T.q('#asp-root .asp-pill[data-crit=\"orientation\"][data-val=\"portrait\"]').click(); '1'")
        self.assertNotIn("filters", self.styles()["cand"])
        self.click('[data-sa="back"]')
        self.assertEqual(self.row("cand")["name"], "Candid two")
        self.assertIn("soft", self.row("cand")["meta"])

    def test_05_a_field_over_its_limit_says_so_and_is_not_saved(self):
        self.open_styles()
        self.open_editor("tile")
        self.type_in("name", "x" * 45)
        self.assertEqual(self.js("JSON.stringify([T.q('#asp-root #asp-sf-name').getAttribute('aria-invalid'), T.q('#asp-root #asp-sfe-name').textContent, T.q('#asp-root #asp-sf-name').value.length])"),
                         ["true", "Up to 40 characters (now 45)", 45])
        self.assertEqual(self.styles()["tile"]["name"], "Tile")
        self.type_in("name", "Tile ok")
        self.assertEqual(self.styles()["tile"]["name"], "Tile ok")
        self.assertTrue(self.js("JSON.stringify(T.q('#asp-root #asp-sfe-name').hidden)"))

    def test_06_make_default_moves_the_badge(self):
        self.open_styles()
        self.open_editor("moody")
        self.assertEqual(self.js("JSON.stringify(T.q('#asp-root [data-sa=\"def\"]').textContent)"), "Make default")
        self.click('[data-sa="def"]')
        self.until("T.q('#asp-root [data-sa=\"def\"]').textContent === 'Default'")
        self.assertEqual(json.loads(self.file.read_text())["default_style"]["photo"], "moody")
        self.click('[data-sa="back"]')
        self.assertEqual((self.row("moody")["badge"], self.row("cand")["badge"], self.row("flat")["badge"]), (True, False, True))

    def test_07_remove_works_when_unused(self):
        self.open_styles()
        self.open_editor("tile")
        self.assertEqual(self.js("JSON.stringify(T.q('#asp-root [data-sa=\"rm\"]').getAttribute('aria-disabled'))"), None)
        self.click('[data-sa="rm"]')
        self.assertIn("tile", self.styles())                                   # the first click only asks
        self.click('[data-sa="rm"]')
        self.assertNotIn("tile", self.styles())
        self.assertIsNone(self.row("tile"))
        self.assertFalse(self.editing())
        self.assertEqual(self.js("JSON.stringify(T.q('#asp-root #asp-t3 .asp-tn').textContent)"), "5")

    def reload_with(self, mutate):
        """Change the slot file, then load the page afresh so it reads the change."""
        before = self.file.read_text()
        self.addCleanup(lambda: (self.file.write_text(before), self.reload()))
        data = json.loads(before)
        mutate(data)
        self.file.write_text(json.dumps(data))
        self.reload()

    def reload(self):
        self.run_browser("open", f"http://127.0.0.1:{self.page_port}/index.html")
        time.sleep(2)
        self.run_browser("eval", HELPERS)
        self.open_styles()

    def test_07b_remove_a_style_in_use_sends_its_images_to_the_default(self):
        def two_linked(d):
            d["styles"]["temp"] = {"name": "Temp", "kind": "photo", "medium": "temp", "words": [], "avoid": []}
            d["slots"]["one"]["style"] = d["slots"]["two"]["style"] = "temp"
        self.reload_with(two_linked)
        self.open_editor("temp")
        rm = '#asp-root [data-sa="rm"]'
        self.assertEqual(self.js(f"JSON.stringify(T.q('{rm}').getAttribute('aria-disabled'))"), None)
        h0 = self.js(f"JSON.stringify(T.q('#asp-root [data-v=\"edit\"]').getBoundingClientRect().height)")
        self.click('[data-sa="rm"]')
        self.assertEqual(self.js(f"JSON.stringify(T.q('{rm}').textContent)"), "Remove? 2 to default")
        self.assertEqual(self.js(f"JSON.stringify(T.q('#asp-root [data-v=\"edit\"]').getBoundingClientRect().height)"), h0)   # the longer label moves nothing
        self.assertTrue(self.js(f"JSON.stringify(T.q('{rm}').scrollWidth <= T.q('{rm}').clientWidth + 1)"))
        self.assertIn("2 linked images", self.js(f"JSON.stringify(T.q('{rm}').dataset.tip)"))
        self.assertIn("temp", self.styles())                                    # the first click only asks
        self.click('[data-sa="rm"]')
        self.assertNotIn("temp", self.styles())
        slots_now = json.loads(self.file.read_text())["slots"]
        self.assertEqual((slots_now["one"].get("style"), slots_now["two"].get("style")), (None, None))
        self.assertIsNone(self.row("temp"))
        self.assertFalse(self.editing())

    def test_07c_a_locked_linked_image_keeps_the_style_and_says_why(self):
        def one_locked(d):
            d["styles"]["held"] = {"name": "Held", "kind": "photo", "medium": "held", "words": [], "avoid": []}
            d["slots"]["one"]["style"] = d["slots"]["two"]["style"] = "held"
            d["slots"]["two"]["state"] = "locked"
        self.reload_with(one_locked)
        self.open_editor("held")
        rm = '#asp-root [data-sa="rm"]'
        self.click('[data-sa="rm"]')
        self.click('[data-sa="rm"]')
        self.until("T.q('#asp-root .asp-fsave').textContent.indexOf('locked') >= 0")
        self.assertIn("two", self.js("JSON.stringify(T.q('#asp-root .asp-fsave').textContent)"))
        self.assertIn("held", self.styles())
        d = json.loads(self.file.read_text())["slots"]
        self.assertEqual((d["one"].get("style"), d["two"].get("style")), ("held", "held"))   # nothing changed
        self.assertTrue(self.editing())
        self.assertEqual(self.js(f"JSON.stringify(T.q('{rm}').textContent)"), "Remove")

    def test_08_list_to_editor_and_back_ease_with_no_step_at_the_end(self):
        self.open_styles()
        if self.editing():
            self.click('[data-sa="back"]')
        trace = ("var el = T.q('#asp-root .asp-panes'), out = [], t0 = performance.now(); window.__trace = out; "
                 "(function f() { out.push(+el.getBoundingClientRect().height.toFixed(3)); if (performance.now() - t0 < 700) requestAnimationFrame(f); })();")
        moved = 0
        for what, action in (("list to editor", "T.q('#asp-root .asp-strw[data-sid=\"flat\"]').click()"),
                             ("editor to list", "T.q('#asp-root [data-sa=\"back\"]').click()")):
            self.js(f"{trace} {action}; '1'")
            time.sleep(1.0)
            samples = self.js("JSON.stringify(window.__trace)")
            self.assertGreaterEqual(len(samples), 8, f"{what}: the motion should span several frames")
            final = samples[-1]
            n = next(i for i, v in enumerate(samples) if abs(v - final) < 0.01)
            self.assertTrue(all(abs(v - final) < 0.01 for v in samples[n:]), f"{what}: something moved after the motion stopped")
            self.assertEqual(self.js("JSON.stringify(T.q('#asp-root .asp-panes').style.height)"), "")
            if abs(samples[0] - final) > 20:
                moved += 1
                self.trace_check(samples, what, final > samples[0])
        self.assertGreaterEqual(moved, 1, "at least one of the two changes should change the height")

    def test_09_editor_rows_never_overlap_and_four_tabs_fit_with_two_digit_counts(self):
        self.open_styles()
        self.open_editor("flat")
        self.wait(0.6)
        m = self.js("""JSON.stringify((function () {
            var rows = T.qa('#asp-root [data-v="edit"] .asp-sxr').filter(function (r) { return r.offsetParent; }), out = [];
            for (var i = 0; i < rows.length; i++) {
              var r = rows[i].getBoundingClientRect(), kids = Array.prototype.slice.call(rows[i].querySelectorAll('*')).filter(function (k) { return k.offsetParent; });
              var bottom = Math.max.apply(null, [r.bottom].concat(kids.map(function (k) { return k.getBoundingClientRect().bottom; })));
              out.push({top: r.top, bottom: r.bottom, content: bottom, next: i + 1 < rows.length ? rows[i + 1].getBoundingClientRect().top : null});
            }
            T.qa('#asp-root .asp-tn').forEach(function (n) { n.textContent = '88'; });
            var bar = T.q('#asp-root .asp-tab').parentNode.getBoundingClientRect();
            return {rows: out, tabs: T.qa('#asp-root .asp-tab').map(function (t) { var r = t.getBoundingClientRect(); return [r.left - bar.left, bar.right - r.right, t.scrollWidth - t.clientWidth]; })};
        })())""")
        self.assertGreater(len(m["rows"]), 5, m)
        for i, r in enumerate(m["rows"]):
            self.assertLessEqual(r["content"], r["bottom"] + 0.5, f"row {i}: its content spills out of it: {r}")
            if r["next"] is not None:
                self.assertLessEqual(r["bottom"], r["next"] + 0.5, f"row {i} overlaps the next: {r}")
        for i, (left, right, spill) in enumerate(m["tabs"]):
            self.assertGreaterEqual(left, -0.5, f"tab {i} starts outside the bar: {m['tabs']}")
            self.assertGreaterEqual(right, -0.5, f"tab {i} ends outside the bar: {m['tabs']}")
            self.assertLessEqual(spill, 0, f"tab {i} cuts its own text: {m['tabs']}")
        if os.environ.get("STYLES_SHOT"):
            self.run_browser("screenshot", os.environ["STYLES_SHOT"])


# Issue 122: one layout check for every overlay pane. It is generic: it walks the visible boxes under a container and reports faults,
# with no coordinates for any one pane. Installs window.LAYOUT(selector) -> a list of faults (an empty list is a clean pane).
LAYOUT_CHECK = r"""window.LAYOUT = function (sel) {
  var root = document.querySelector(sel), faults = [], TOL = 0.5, LTOL = 0.75;
  if (!root) return ['no such container: ' + sel];
  function name(e) { return e.tagName.toLowerCase() + (e.id ? '#' + e.id : '') + (typeof e.className === 'string' && e.className.trim() ? '.' + e.className.trim().split(/\\s+/).join('.') : '') + ' "' + (e.textContent || '').trim().slice(0, 24) + '"'; }
  function cs(e) { return getComputedStyle(e); }
  function shown(e) { var s = cs(e); if (s.display === 'none' || s.visibility === 'hidden' || +s.opacity === 0) return false; var r = e.getBoundingClientRect(); return r.width > 0 && r.height > 0; }
  function visible(e) { for (var n = e; n && n !== root.parentNode; n = n.parentNode) { if (n.nodeType === 1 && (n.hidden || cs(n).display === 'none' && n !== e)) return false; } return shown(e); }
  function inFlow(e) { var p = cs(e).position; return p !== 'absolute' && p !== 'fixed'; }
  function scroller(e) { var s = cs(e); return /(auto|scroll|hidden|clip)/.test(s.overflowX + s.overflowY); }
  function flat(list) { var r = []; list.forEach(function (k) { if (cs(k).display === 'contents') r = r.concat(flat([].slice.call(k.children))); else r.push(k); }); return r; }
  var all = [root].concat([].slice.call(root.querySelectorAll('*'))).filter(function (e) { return !/^(svg|path|circle|rect|g|defs|use|line|polyline)$/i.test(e.tagName) && !e.closest('svg') && visible(e); });
  all.forEach(function (row) {
    var r = row.getBoundingClientRect(), kids = flat([].slice.call(row.children)).filter(function (k) { return inFlow(k) && shown(k) && !k.closest('svg') && !/^(svg|style|script)$/i.test(k.tagName); });
    // 1. a child whose box spills past its row (a row that scrolls or clips on purpose is left alone)
    if (!scroller(row) && row !== root) kids.forEach(function (k) {
      var b = k.getBoundingClientRect(), m = cs(k), g = function (v) { return Math.max(0, -(parseFloat(v) || 0)); };   // a negative margin is a spill on purpose, by exactly that much
      if (b.bottom > r.bottom + g(m.marginBottom) + TOL || b.top < r.top - g(m.marginTop) - TOL || b.right > r.right + g(m.marginRight) + TOL || b.left < r.left - g(m.marginLeft) - TOL) faults.push('spill: ' + name(k) + ' [' + [b.left, b.top, b.right, b.bottom].map(Math.round) + '] out of ' + name(row) + ' [' + [r.left, r.top, r.right, r.bottom].map(Math.round) + ']');
    });
    // 2. a row overlapping the next row it shares a flow with
    for (var i = 0; i + 1 < kids.length; i++) {
      var a = kids[i].getBoundingClientRect(), n = kids[i + 1].getBoundingClientRect();
      if (Math.min(a.right, n.right) - Math.max(a.left, n.left) > TOL && Math.min(a.bottom, n.bottom) - Math.max(a.top, n.top) > TOL) faults.push('overlap: ' + name(kids[i]) + ' and ' + name(kids[i + 1]));
    }
    // 3. text cut off sideways, unless it says so with an ellipsis or is a scroller
    var s = cs(row);
    var own = [].some.call(row.childNodes, function (x) { return x.nodeType === 3 && x.textContent.trim(); });
    if (own && row !== root && !/^(input|textarea|select|svg)$/i.test(row.tagName) && s.display !== 'inline' && row.clientWidth > 0 && row.scrollWidth > row.clientWidth + 1 && !/(auto|scroll)/.test(s.overflowX) && s.textOverflow !== 'ellipsis') {
      faults.push('clipped: ' + name(row) + ' scrollWidth ' + row.scrollWidth + ' > clientWidth ' + row.clientWidth);
    }
    // 4. a label level with the first line of the control beside it (a label stacked above its control is not a pair)
    for (var j = 0; j + 1 < kids.length; j++) {
      var l = kids[j], c = kids[j + 1];
      if (!(l.classList.contains('asp-sl') || l.classList.contains('asp-fl')) || !/grid/.test(s.display)) continue;
      var lr = l.getBoundingClientRect(), cr = c.getBoundingClientRect();
      if (cr.left < lr.right - TOL || cr.top >= lr.bottom) continue;
      var f = c.querySelector('button,select,input,.asp-pill'), top, h;
      if (c.classList.contains('asp-fld')) { f = null; }
      if (f) { var fr = f.getBoundingClientRect(); top = fr.top; h = fr.height; }
      else { var t = c; while (t.firstElementChild && !t.querySelector(':scope > :not(*)') && ![].some.call(t.childNodes, function (x) { return x.nodeType === 3 && x.textContent.trim(); })) t = t.firstElementChild;
             var ts = cs(t), lh = parseFloat(ts.lineHeight) || parseFloat(ts.fontSize) * 1.2, tr = t.getBoundingClientRect();
             if (c.classList.contains('asp-fld')) { top = cr.top; h = cr.height; } else { top = tr.top + parseFloat(ts.paddingTop); h = lh; } }
      var off = (lr.top + lr.height / 2) - (top + h / 2);
      if (Math.abs(off) > LTOL) faults.push('label off its control by ' + off.toFixed(1) + 'px: ' + name(l));
    }
  });
  return faults.filter(function (v, i, a) { return a.indexOf(v) === i; });
};
'1'"""


@unittest.skipUnless(BROWSER, "agent-browser is not installed: the overlay browser test is skipped")
class LayoutInBrowser(unittest.TestCase):
    """Issue 122: every strip pane, drawer tab and the Styles editor, at desktop and phone width, through one generic layout check."""

    # a pane whose fault needs a design decision is named here with the reason: the case is skipped, never hidden
    SKIPS = {}
    # a fault that needs a design decision: (width, the start of the fault text, why). It is left out of the check, named here, never hidden.
    KNOWN = [
    ]

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        d = Path(cls.tmp.name)
        cls.file = d / "envato-slots.json"
        site = d / "site"
        site.mkdir()
        slots.save(cls.file, {"version": 1, "slots": {}, "palette": ["#112233", "#445566", "#C1B065", "#E8A15A", "#EEF1F5"]})
        data = slots.load(cls.file)
        data.update(json.loads(json.dumps(STYLE_FILE)))
        for k in range(5, 14):                                                # thirteen styles: a long list, a two-digit count
            data["styles"][f"extra{k}"] = {"name": f"Extra style number {k}", "kind": "photo" if k % 2 else "illustration", "medium": "a long medium name " * 2, "words": ["warm"], "avoid": []}
        now = time.time()
        for sid, n, where in (("one", 14, "Home, hero, banner"), ("two", 12, "Home, how it works, step 02"), ("three", 4, "Home, footer")):
            s = slots.new_slot(where, BRIEF_A, "photo", {})
            s["candidates"] = [dict(make(i), id=slots.item_id(make(i)["link"])) for i in range(1, n + 1)]
            s["searches"] = [{"query": "harbour dawn " + str(k), "added": 10 + k, "when": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(now - 3600 * k)),
                              "kind": "photo", "style": "moody", "action": "more", "brief": "the harbour at dawn " + str(k)} for k in range(1, 4)]
            data["slots"][sid] = s
        data["slots"]["one"]["style"] = "moody"
        data["slots"]["one"]["candidates"][0]["kept"] = data["slots"]["one"]["candidates"][1]["kept"] = True
        data["slots"]["two"].update(state="locked", crop={"x": 30, "y": 70, "zoom": 1.5})
        data["slots"]["three"].update(state="licensed", file="own.jpg", source="o.jpg", licensed_at="2026-01-01")
        slots.save(cls.file, data)
        cls.page_port, cls.helper_port = StripInBrowser._free(), StripInBrowser._free()
        cls.helper = slots.serve(cls.file, cls.helper_port, {f"http://127.0.0.1:{cls.page_port}"}, 3600)
        threading.Thread(target=cls.helper.serve_forever, daemon=True).start()
        (site / "index.html").write_text(PANEL_PAGE.replace("HELPER", str(cls.helper_port)))
        (site / "own.jpg").write_bytes(b"x")
        cls.web = http.server.ThreadingHTTPServer(("127.0.0.1", cls.page_port), functools.partial(Quiet, directory=str(site)))
        threading.Thread(target=cls.web.serve_forever, daemon=True).start()
        cls.env = {**os.environ, "AGENT_BROWSER_SESSION": f"layout-test-{os.getpid()}"}
        cls.run_browser("open", f"http://127.0.0.1:{cls.page_port}/index.html")
        cls.run_browser("set", "viewport", "1280", "800")
        time.sleep(2)
        cls.run_browser("eval", HELPERS)
        cls.run_browser("eval", LAYOUT_CHECK)

    @classmethod
    def tearDownClass(cls):
        StripInBrowser.tearDownClass.__func__(cls)

    run_browser = classmethod(StripInBrowser.run_browser.__func__)
    js = StripInBrowser.js
    wait = StripInBrowser.wait

    def faults(self, sel):
        return self.js(f"JSON.stringify(window.LAYOUT({json.dumps(sel)}))")

    def check(self, case, sel):
        if case in self.SKIPS:
            return
        bad = [f for f in self.faults(sel) if not any(self.width == w and f.startswith(start) for w, start, why in self.KNOWN)]
        if bad:
            self.found.append(f"{case} at {self.width}px: {bad}")
            self.maxDiff = None

    def two_digits(self):
        self.js("T.qa('#asp-root .asp-tn,#asp-root .asp-badge').forEach(function (n) { if (n.textContent) n.textContent = '88'; }); '1'")

    def closed(self):
        self.js("T.esc(); T.esc(); document.body.dispatchEvent(new PointerEvent('pointerdown', {bubbles: true})); '1'")
        self.wait(0.6)

    def strip_panes(self):
        for tool in ("images", "search", "position", "colour", "scrim", "effects"):
            self.js(f"if (!T.q('#asp-root .asp-strip') || T.q('#asp-root .asp-strip').hidden) {{ document.getElementById('a').click(); }} T.tool({json.dumps(tool)}); '1'")
            self.wait(1.0)
            self.two_digits()
            self.check(f"strip pane {tool}", "#asp-root .asp-strip")

    def drawer_tabs(self):
        self.closed()
        self.js("if (T.q('#asp-root .asp-rail').getAttribute('aria-expanded') !== 'true') T.q('#asp-root .asp-rail').click(); '1'")
        self.wait(1.0)
        self.two_digits()
        for i, tab in enumerate(("Slots", "Activity", "License", "Styles")):
            self.js(f"T.q('#asp-root #asp-t{i}').click(); '1'")
            self.wait(0.8)
            self.two_digits()
            self.check(f"drawer tab {tab}", "#asp-root .asp-drw")
        self.js("T.q('#asp-root .asp-strw[data-sid=\"flat\"]').click(); '1'")
        self.wait(0.8)
        self.assertTrue(self.js("JSON.stringify(!!T.q('#asp-root [data-v=\"edit\"]:not([hidden])'))"), "the Styles editor did not open")
        self.check("Styles editor", "#asp-root .asp-drw")
        self.js("T.q('#asp-root [data-sa=\"back\"]').click(); '1'")
        self.wait(0.6)

    def run_width(self, width):
        self.width, self.found = width, []
        self.run_browser("set", "viewport", str(width), "800")
        self.wait(0.8)
        self.closed()
        self.strip_panes()
        self.drawer_tabs()
        self.assertEqual(self.found, [], "layout faults")

    def test_01_desktop_width(self):
        self.run_width(1280)

    def test_02_phone_width(self):
        self.run_width(390)

    def test_02a_small_phone_width(self):
        """Issue 142: many phones are 360px wide, the narrowest width the overlay is built for."""
        self.run_width(360)

    def slider_boxes(self):
        return (self.js("""JSON.stringify(T.qa('#asp-root .asp-strip .asp-ch').filter(function (h) { return h.offsetParent; }).map(function (h) {
            var l = h.querySelector('span').getBoundingClientRect(), o = h.querySelector('output').getBoundingClientRect(), c = h.parentNode.getBoundingClientRect();
            return {label: h.querySelector('span').textContent, lb: l.bottom, ob: o.bottom, ot: o.top, lt: l.top, ol: o.left, or: o.right, ll: l.left, cl: c.left, cr: c.right}; }))"""))

    def sliders_at(self, width):
        self.run_browser("set", "viewport", str(width), "800")
        self.wait(0.8)
        self.closed()
        seen = 0
        for tool in ("position", "colour", "scrim", "effects"):
            self.js(f"if (!T.q('#asp-root .asp-strip') || T.q('#asp-root .asp-strip').hidden) {{ document.getElementById('a').click(); }} T.tool({json.dumps(tool)}); '1'")
            self.wait(1.0)
            for b in self.slider_boxes():
                seen += 1
                if width <= 640:
                    self.assertGreaterEqual(b["ot"], b["lb"] - 0.5, f"{tool} {b['label']} at {width}: value not under label")
                    self.assertLessEqual(abs(b["ol"] - b["ll"]), 1, f"{tool} {b['label']} at {width}: value not left-aligned")
                    self.assertGreaterEqual(b["ol"], b["cl"] - 0.5)
                    self.assertLessEqual(b["or"], b["cr"] + 0.5, f"{tool} {b['label']} at {width}: value spills")
                else:
                    self.assertLess(b["ot"], b["lb"], f"{tool} {b['label']} at {width}: label and value not on one line")
        self.assertGreater(seen, 4, "no sliders were measured")

    def test_03_slider_values_under_labels(self):
        for w in (390, 360, 1280):
            self.sliders_at(w)


@unittest.skipUnless(BROWSER, "agent-browser is not installed: the overlay browser test is skipped")
class StylesPartBInBrowser(unittest.TestCase):
    """Issue 118, part B: the style picker on each image, choosing images from the tab, labels on the page, resolved pills."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        d = Path(cls.tmp.name)
        cls.file = d / "envato-slots.json"
        site = d / "site"
        site.mkdir()
        slots.save(cls.file, {"version": 1, "slots": {}})
        data = slots.load(cls.file)
        data.update(json.loads(json.dumps(STYLE_FILE)))
        for sid, kind in (("one", "photos"), ("two", "photos"), ("three", "illustrations"), ("four", "photos")):
            s = slots.new_slot("Home, " + sid, "q", kind, {})
            s["candidates"] = [dict(make(i), id=slots.item_id(make(i)["link"])) for i in range(1, 5)]
            data["slots"][sid] = s
        data["slots"]["one"]["style"] = "moody"
        data["slots"]["four"]["state"] = "locked"
        slots.save(cls.file, data)
        cls.page_port, cls.helper_port = StripInBrowser._free(), StripInBrowser._free()
        cls.helper = slots.serve(cls.file, cls.helper_port, {f"http://127.0.0.1:{cls.page_port}"}, 3600)
        threading.Thread(target=cls.helper.serve_forever, daemon=True).start()
        page = PANEL_PAGE.replace("HELPER", str(cls.helper_port)).replace(
            "<div class=tall></div>", '<div class=box><img id=d data-envato-slot="four" src="data:image/gif;base64,R0lGODlhAQABAAAAACw=" style="width:100%;height:100%"></div><div class=tall></div>')
        (site / "index.html").write_text(page)
        cls.web = http.server.ThreadingHTTPServer(("127.0.0.1", cls.page_port), functools.partial(Quiet, directory=str(site)))
        threading.Thread(target=cls.web.serve_forever, daemon=True).start()
        cls.env = {**os.environ, "AGENT_BROWSER_SESSION": f"styles-b-test-{os.getpid()}"}
        cls.run_browser("open", f"http://127.0.0.1:{cls.page_port}/index.html")
        cls.run_browser("set", "viewport", "1440", "900")
        time.sleep(2)
        cls.run_browser("eval", HELPERS)

    tearDownClass = classmethod(StylesTabInBrowser.tearDownClass.__func__)
    run_browser = classmethod(StripInBrowser.run_browser.__func__)
    js = StripInBrowser.js
    wait = StripInBrowser.wait
    trace_check = KeepersInBrowser.trace_check
    styles, until, click, editing, open_styles, open_editor = (StylesTabInBrowser.styles, StylesTabInBrowser.until, StylesTabInBrowser.click,
                                                               StylesTabInBrowser.editing, StylesTabInBrowser.open_styles, StylesTabInBrowser.open_editor)

    def open_slot(self, el_id, tool=None):
        self.js(f"document.getElementById('{el_id}').click(); '1'")
        self.wait(0.4)
        if tool:
            self.js(f"T.tool('{tool}'); '1'")
            self.wait(0.6)

    def slot_style(self, sid):
        time.sleep(0.8)
        return json.loads(self.file.read_text())["slots"][sid].get("style", "<follow>")

    def picker(self):
        return self.js("""JSON.stringify((function () { var s = T.q('#asp-root .asp-pks'); return {opts: Array.prototype.map.call(s.options, function (o) { return o.textContent; }), value: s.value,
            disabled: s.disabled, name: T.q('#asp-root .asp-snm').textContent, tip: s.parentNode.dataset.tip || ''}; })())""")

    def choose(self, sel, value):
        self.js(f"var s = T.q('#asp-root {sel}'); s.value = {json.dumps(value)}; s.dispatchEvent(new Event('change', {{bubbles: true}})); '1'")

    def test_01_the_picker_lists_the_kinds_styles_and_saves(self):
        self.open_slot("b")
        p = self.picker()
        self.assertEqual(p["opts"], ["Candid (Default)", "Moody", "Default (Candid)", "No style"])
        self.assertEqual((p["value"], p["name"], p["disabled"]), ("", "Home, two", False))
        self.choose(".asp-pks", "moody")
        self.assertEqual(self.slot_style("two"), "moody")
        self.choose(".asp-pks", "none")
        self.assertEqual(self.slot_style("two"), "none")
        self.choose(".asp-pks", "")
        self.assertEqual(self.slot_style("two"), "<follow>")
        self.assertEqual(self.picker()["value"], "")

    def test_02_the_picker_and_the_search_pane_stay_in_step(self):
        self.open_slot("b", "search")
        self.until("T.q('#asp-root .asp-sel') && T.q('#asp-root .asp-sel').value === 'cand'")
        self.choose(".asp-pks", "moody")
        self.until("T.q('#asp-root .asp-sel').value === 'moody'")
        self.choose(".asp-sel", "none")
        self.until("T.q('#asp-root .asp-pks').value === 'none'")
        self.assertEqual(self.slot_style("two"), "none")
        self.choose(".asp-pks", "")
        self.until("T.q('#asp-root .asp-sel').value === 'cand'")
        self.assertEqual(self.slot_style("two"), "<follow>")

    def test_03_the_picker_is_off_when_the_image_is_locked(self):
        self.open_slot("d")
        p = self.picker()
        self.assertEqual((p["disabled"], p["tip"]), (True, "Locked. Unlock to change the style."))
        self.assertEqual(self.slot_style("four"), "<follow>")

    def test_04_search_starts_from_the_resolved_pills_and_an_inferred_one_can_be_turned_off(self):
        pressed = "JSON.stringify(T.qa('#asp-root .asp-crit .asp-pill[aria-pressed=\"true\"]').map(function (b) { return b.textContent; }))"
        self.open_slot("c", "search")
        self.until("T.q('#asp-root .asp-crit .asp-pill')")
        self.assertIn("Vector only", self.js(pressed))
        self.open_styles()
        self.open_editor("flat")
        self.assertEqual(self.js("JSON.stringify(T.q('#asp-root .asp-spills .asp-pill[data-crit=\"is_vector\"]').getAttribute('aria-pressed'))"), "true")
        self.click('.asp-spills .asp-pill[data-crit="is_vector"]')
        self.assertEqual(self.styles()["flat"]["filters"], {"is_vector": False})
        self.assertEqual(self.js("JSON.stringify(T.q('#asp-root .asp-spills .asp-pill[data-crit=\"is_vector\"]').getAttribute('aria-pressed'))"), "false")
        self.click('[data-sa="back"]')
        self.click("#asp-t0")                                       # away and back: the styles are fetched again
        self.click("#asp-t3")
        self.open_editor("flat")
        self.assertEqual(self.js("JSON.stringify(T.q('#asp-root .asp-spills .asp-pill[data-crit=\"is_vector\"]').getAttribute('aria-pressed'))"), "false")
        self.click('.asp-spills .asp-pill[data-crit="is_vector"]')    # on again: the explicit false goes
        self.assertNotIn("filters", self.styles()["flat"])
        self.click('.asp-spills .asp-pill[data-crit="is_vector"]')
        self.click('[data-sa="back"]')
        self.js("T.tool('search'); T.tool('search'); '1'")                # closed and opened again: built from the styles as they are now
        self.wait(0.8)
        self.until("T.q('#asp-root .asp-crit .asp-pill')")
        self.assertNotIn("Vector only", self.js(pressed))

    def test_05_labels_show_with_the_tab_open_and_move_nothing(self):
        box = "JSON.stringify(['a', 'b', 'c', 'd'].map(function (i) { var r = document.getElementById(i).getBoundingClientRect(); return [r.left, r.top, r.width, r.height].map(function (v) { return +v.toFixed(2); }).concat([document.documentElement.scrollHeight]); }))"
        labels = "JSON.stringify(T.qa('.asp-pgst').map(function (l) { return [l.textContent, getComputedStyle(l).opacity, getComputedStyle(l).position]; }))"
        self.js("T.esc(); '1'")
        self.click("#asp-t0") if self.js("JSON.stringify(!!T.q('#asp-root .asp-rail[aria-expanded=\"true\"]'))") else None
        self.open_styles()
        self.click("#asp-t0")
        time.sleep(0.6)
        before = self.js(box)
        self.assertTrue(all(l[1] == "0" for l in self.js(labels)))
        self.click("#asp-t3")
        time.sleep(0.6)
        on = self.js(labels)
        self.assertEqual([l[0] for l in on], ["Moody", "Candid (Default)", "Flat (Default)", "Candid (Default)"])
        self.assertTrue(all(l[1] == "1" and l[2] == "absolute" for l in on))
        self.assertEqual(self.js(box), before)
        self.click("#asp-t1")
        time.sleep(0.6)
        self.assertTrue(all(l[1] == "0" for l in self.js(labels)))
        self.assertEqual(self.js(box), before)
        self.click("#asp-t3")
        self.click(".asp-rail")
        time.sleep(0.8)
        self.assertTrue(all(l[1] == "0" for l in self.js(labels)))

    def test_06_choose_images_adds_removes_dims_and_leaves_with_done(self):
        self.open_styles()
        self.open_editor("moody")
        self.assertEqual(self.js("JSON.stringify(T.q('#asp-root .asp-simg .asp-sn').textContent)"), "1 image")
        self.assertEqual(self.js("JSON.stringify(T.q('#asp-root [data-sa=\"pick\"]').textContent)"), "Choose images")
        self.click('[data-sa="pick"]')
        self.assertEqual(self.js("JSON.stringify([T.q('#asp-root [data-sa=\"pick\"]').textContent, T.q('#asp-root .asp-sh').hidden, T.q('#asp-root .asp-sh').textContent])"),
                         ["Done", False, "Click images to add or remove them"])
        cls = "JSON.stringify(['a', 'b', 'c', 'd'].map(function (i) { var e = document.getElementById(i); return [e.classList.contains('asp-pk'), e.classList.contains('asp-pkoff'), e.title]; }))"
        state = self.js(cls)
        self.assertEqual([x[:2] for x in state], [[True, False], [True, False], [False, True], [False, True]])
        self.assertIn("illustration", state[2][2])
        self.assertIn("Locked", state[3][2])
        self.assertTrue(self.js("JSON.stringify(T.qa('.asp-mbox').map(function (m) { return m.classList.contains('asp-dim'); }))") == [False, False, True, True])
        self.assertEqual(self.js("JSON.stringify(T.qa('.asp-pvh').map(function (v) { return v.classList.contains('asp-pkon'); }))"), [True, False, False, False])
        self.js("document.getElementById('b').click(); '1'")
        self.assertEqual(self.slot_style("two"), "moody")
        self.until("T.q('#asp-root .asp-simg .asp-sn').textContent === '2 images'")
        self.assertEqual(self.js("JSON.stringify(T.qa('.asp-pvh').map(function (v) { return v.classList.contains('asp-pkon'); }))"), [True, True, False, False])
        self.js("document.getElementById('b').click(); '1'")
        self.assertEqual(self.slot_style("two"), "<follow>")
        self.until("T.q('#asp-root .asp-simg .asp-sn').textContent === '1 image'")
        self.js("document.getElementById('a').click(); '1'")
        self.assertEqual(self.slot_style("one"), "<follow>")
        self.until("T.q('#asp-root .asp-simg .asp-sn').textContent === '0 images'")
        self.js("document.getElementById('c').click(); document.getElementById('d').click(); '1'")
        self.assertEqual((self.slot_style("three"), self.slot_style("four")), ("<follow>", "<follow>"))
        self.click('[data-sa="pick"]')
        self.assertEqual(self.js("JSON.stringify([T.q('#asp-root [data-sa=\"pick\"]').textContent, T.q('#asp-root .asp-sh').hidden])"), ["Choose images", True])
        state = self.js(cls)
        self.assertEqual([x[:2] for x in state], [[False, False]] * 4)
        self.assertEqual(state[2][2], "")

    def test_07_choosing_images_opens_and_closes_with_no_step_at_the_end(self):
        self.open_styles()
        self.open_editor("moody")
        trace = ("var el = T.q('#asp-root .asp-panes'), out = [], t0 = performance.now(); window.__trace = out; "
                 "(function f() { out.push(+el.getBoundingClientRect().height.toFixed(3)); if (performance.now() - t0 < 700) requestAnimationFrame(f); })();")
        for what in ("choose", "done"):
            self.js(f"{trace} T.q('#asp-root [data-sa=\"pick\"]').click(); '1'")
            time.sleep(1.0)
            samples = self.js("JSON.stringify(window.__trace)")
            final = samples[-1]
            n = next(i for i, v in enumerate(samples) if abs(v - final) < 0.01)
            self.assertTrue(all(abs(v - final) < 0.01 for v in samples[n:]), f"{what}: something moved after the motion stopped")
            self.assertEqual(self.js("JSON.stringify(T.q('#asp-root .asp-panes').style.height)"), "")
            if abs(samples[0] - final) > 4:
                self.assertGreaterEqual(len(samples), 8, f"{what}: the motion should span several frames")
                self.trace_check(samples, what, final > samples[0])


@unittest.skipUnless(BROWSER, "agent-browser is not installed: the license browser test is skipped")
class LicenseInBrowser(unittest.TestCase):
    """Issue 83: the License tab, in a real headless browser. The tests run in order and share the page."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        d = cls.d = Path(cls.tmp.name)
        cls.file = d / "envato-slots.json"
        cls.dl = d / "dl"
        cls.dl.mkdir()
        (d / "public").mkdir()
        (d / "package.json").write_text(json.dumps({"name": "fixture-site"}))
        slots.save(cls.file, {"version": 1, "slots": {}})
        data = slots.load(cls.file)
        for i, (sid, where) in enumerate((("alpha", "Home, hero"), ("bravo", "Home, step 2"), ("charlie", "Home, step 3"), ("delta", "Home, footer"), ("echo", "Home, a draft"))):
            s = slots.new_slot(where, "q", "photos", {})
            c = dict(make(i + 1), id=f"AB0000{i + 1}")
            c["title"] = f"Picture {sid}"
            s["candidates"] = [c]
            s["state"] = "draft" if sid == "echo" else "locked"
            s["crop"] = {"x": 30, "y": 70, "zoom": 1.5}
            data["slots"][sid] = s
        slots.save(cls.file, data)
        cls.page_port, cls.helper_port = StripInBrowser._free(), StripInBrowser._free()
        cls.helper = slots.serve(cls.file, cls.helper_port, {f"http://127.0.0.1:{cls.page_port}"}, 3600, watch=True, poll=0.15, settle=0.6,
                                 swap={"root": d, "from": cls.dl, "to": "public/img"})
        threading.Thread(target=cls.helper.serve_forever, daemon=True).start()
        (d / "public" / "index.html").write_text(LICENSE_PAGE.replace("HELPER", str(cls.helper_port)))
        cls.web = http.server.ThreadingHTTPServer(("127.0.0.1", cls.page_port), functools.partial(Dropper, directory=str(d / "public")))
        threading.Thread(target=cls.web.serve_forever, daemon=True).start()
        cls.env = {**os.environ, "AGENT_BROWSER_SESSION": f"license-test-{os.getpid()}"}
        cls.run_browser("open", f"http://127.0.0.1:{cls.page_port}/index.html")
        cls.run_browser("set", "viewport", "1440", "900")
        time.sleep(2)
        cls.run_browser("eval", HELPERS)
        cls.run_browser("eval", LHELP)

    @classmethod
    def tearDownClass(cls):
        subprocess.run([BROWSER, "close"], capture_output=True, env=cls.env, timeout=30)
        cls.web.shutdown(); cls.web.server_close()
        cls.helper.shutdown(); cls.helper.server_close()
        cls.tmp.cleanup()

    run_browser = classmethod(StripInBrowser.run_browser.__func__)
    js = StripInBrowser.js
    wait = StripInBrowser.wait

    def rows(self):
        return {r["id"]: r for r in self.js("JSON.stringify(R.rows())")}

    def until(self, test, secs=10, what="the page"):
        end = time.time() + secs
        while time.time() < end:
            v = test()
            if v:
                return v
            time.sleep(0.15)
        self.fail(f"timed out waiting for {what}: {self.js('JSON.stringify(R.rows())')}")

    def open_license(self):
        if not self.js("JSON.stringify(R.q('.asp-drw').classList.contains('asp-on'))"):
            self.js("R.q('.asp-rail').click(); '1'")
            self.wait(0.7)
        self.js("T.qa('#asp-root [role=tab]')[2].click(); '1'")
        self.wait(0.7)

    def saved(self, sid):
        return json.loads(self.file.read_text())["slots"][sid]

    def age_opened(self, *ids):
        """Make these rows look as if they were opened two minutes ago (the page has no clock of its own to move)."""
        f = self.d / ".envato-slots" / "license.json"
        j = json.loads(f.read_text())
        for i in ids:
            j["opened"][i]["at"] = time.time() - 120
        f.write_text(json.dumps(j))

    def test_01_the_list_has_a_row_per_locked_slot_and_the_header_counts(self):
        self.open_license()
        rows = self.until(lambda: len(self.rows()) == 4 and self.rows(), what="four rows")
        self.assertEqual(list(rows), ["alpha", "bravo", "charlie", "delta"])        # the draft has no row
        self.assertTrue(all(r["st"] == "ready" and r["chip"] == "Ready" and r["btn"] == "open" for r in rows.values()))
        self.assertEqual([r["code"] for r in rows.values()], ["AB00001", "AB00002", "AB00003", "AB00004"])
        r = self.js("""JSON.stringify({pl: T.q('#asp-root .asp-lpl').textContent, ti: T.q('#asp-root .asp-lti').textContent, th: T.q('#asp-root .asp-lth img').getAttribute('src'),
            pos: T.q('#asp-root .asp-lth img').style.objectPosition, sc: T.q('#asp-root .asp-lth img').style.transform, rp: T.q('#asp-root .asp-lth img').referrerPolicy,
            proj: T.q('#asp-root .asp-lnm').textContent, hint: T.q('#asp-root .asp-lproj .asp-info').dataset.tip, nohint: !T.q('#asp-root .asp-lhint'), watch: T.q('#asp-root .asp-lwt').textContent,
            tab: T.q('#asp-root [data-n=lic]').textContent, hdr: T.q('#asp-root .asp-rail').getAttribute('aria-label'), rail: T.q('#asp-root .asp-rail-l').textContent,
            all: T.q('#asp-root .asp-lft').textContent, sw: document.documentElement.scrollWidth, cw: document.documentElement.clientWidth})""")
        self.assertEqual((r["pl"], r["ti"]), ("Home, hero", "Picture alpha"))
        self.assertIn("envatousercontent.com", r["th"])                               # hotlinked preview, never copied
        self.assertEqual((r["pos"], r["sc"], r["rp"]), ("30% 70%", "scale(1.5)", "no-referrer"))   # the thumbnail keeps the crop
        self.assertEqual(r["proj"], "Fixture site")                                   # the default: package.json name, made readable
        self.assertEqual(r["hint"], "Envato asks for a project name when you download. Use the same one each time.")
        self.assertTrue(r["nohint"])
        self.assertEqual(r["watch"], "Watching dl")
        self.assertEqual((r["tab"], r["rail"]), ("4", "4"))
        self.assertIn("5 slots, 4 to license", r["hdr"])
        self.assertIn("Open all", r["all"]); self.assertIn("Open next", r["all"])
        self.assertLessEqual(r["sw"], r["cw"])

    def test_02_no_simulate_or_mark_licensed_and_no_dashes_anywhere(self):
        r = self.js("""JSON.stringify({html: document.getElementById('asp-root').outerHTML.toLowerCase(), text: T.q('.asp-drw').textContent})""")
        for bad in ("simulate", "mark licensed", "mark as licensed", "mockup"):
            self.assertNotIn(bad, r["html"])
        self.assertNotRegex(r["text"] + r["html"], "[–—]")
        src = (ROOT / "skills" / "asset-slots" / "scripts" / "overlay.js").read_text().lower()
        self.assertNotIn("simulate", src); self.assertNotIn("mark licensed", src)

    def test_03_open_marks_only_that_row_opened_and_it_survives_a_reload(self):
        self.js("R.opens.length = 0; R.q('.asp-lr[data-id=alpha] .asp-lbtn').click(); '1'")
        self.wait(0.5)
        self.assertEqual(self.js("JSON.stringify(R.opens)"), ["https://elements.envato.com/photo-number-1-AB00001?utm_campaign=envato_mcp"])
        rows = self.rows()
        self.assertEqual([rows[i]["st"] for i in rows], ["opened", "ready", "ready", "ready"])
        self.assertEqual(rows["alpha"]["line"], "Waiting for the file")
        self.assertEqual(self.saved("alpha")["state"], "locked")                      # a click advances nothing but Opened
        self.assertTrue((self.d / ".envato-slots" / "license.json").exists())
        self.run_browser("reload"); time.sleep(2.5)
        self.run_browser("eval", HELPERS); self.run_browser("eval", LHELP)
        self.open_license()
        self.until(lambda: self.rows().get("alpha", {}).get("st") == "opened", what="Opened after a reload")
        self.assertEqual([r["st"] for r in self.rows().values()], ["opened", "ready", "ready", "ready"])

    def test_04_open_next_opens_one_ready_row_per_click(self):
        self.js("R.opens.length = 0; T.q('#asp-root [data-lact=next]').click(); '1'")
        self.wait(0.4)
        self.assertEqual(self.js("JSON.stringify(R.opens)"), ["https://elements.envato.com/photo-number-2-AB00002?utm_campaign=envato_mcp"])
        self.assertEqual([r["st"] for r in self.rows().values()], ["opened", "opened", "ready", "ready"])

    def test_05_open_all_with_blocked_popups_explains_and_leaves_rows_ready(self):
        self.js("R.mode = 'block'; R.opens.length = 0; '1'")
        self.js("""var pb = T.q('#asp-root .asp-panes'), out = []; window.__tr = out; var t0 = performance.now();
            (function f() { out.push(+pb.getBoundingClientRect().height.toFixed(2)); if (performance.now() - t0 < 700) requestAnimationFrame(f); })();
            T.q('#asp-root [data-lact=all]').click(); '1'""")
        self.wait(1.2)
        r = self.js("""JSON.stringify({note: T.q('#asp-root .asp-lnote').hidden, text: T.q('#asp-root .asp-lnote').textContent, opens: R.opens.length, tr: window.__tr,
            nat: (function () { var pb = T.q('#asp-root .asp-panes'); pb.style.height = ''; return +pb.getBoundingClientRect().height.toFixed(2); })(), st: R.rows().map(function (x) { return x.st; })})""")
        self.assertFalse(r["note"])
        self.assertIn("Allow pop-ups for this site", r["text"])
        self.assertEqual(r["opens"], 2)                                               # it tried both Ready rows
        self.assertEqual(r["st"], ["opened", "opened", "ready", "ready"])             # only rows whose tab really opened become Opened
        tr = [v for i, v in enumerate(r["tr"]) if i == 0 or v != r["tr"][i - 1]]
        self.assertGreater(len(tr), 5, "the pane should grow over several frames")
        self.assertTrue(all(tr[i] <= tr[i + 1] + 0.01 for i in range(len(tr) - 1)), "it should only grow")
        self.assertAlmostEqual(tr[-1], r["nat"], delta=0.5)                            # it ends on the height auto settles at: no step after
        self.assertLess(tr[-1] - tr[-2], 2.0)
        self.assertEqual(self.js("JSON.stringify(window.__tr.slice(-1)[0] === window.__tr.slice(-5)[0])"), True)
        h = self.js("""JSON.stringify(Array.prototype.map.call(document.querySelectorAll('#asp-root .asp-lr'), function (x) { return x.dataset.st; }))""")
        self.assertEqual(h, ["opened", "opened", "ready", "ready"])
        s = json.loads(urllib.request.urlopen(urllib.request.Request(f"http://127.0.0.1:{self.helper_port}/api/license", headers={"Origin": f"http://127.0.0.1:{self.page_port}"})).read())
        self.assertEqual([x["state"] for x in s["rows"]], ["opened", "opened", "ready", "ready"])

    def test_06_open_all_when_allowed_opens_every_ready_row_and_clears_the_note(self):
        self.js("R.mode = 'allow'; R.opens.length = 0; T.q('#asp-root [data-lact=all]').click(); '1'")
        self.wait(0.8)
        self.assertEqual(self.js("JSON.stringify(R.opens.length)"), 2)
        self.assertEqual([r["st"] for r in self.rows().values()], ["opened"] * 4)
        self.assertTrue(self.js("JSON.stringify(T.q('#asp-root .asp-lnote').hidden)"))
        self.assertTrue(self.js("JSON.stringify(T.q('#asp-root [data-lact=all]').disabled && T.q('#asp-root [data-lact=next]').disabled)"))

    def test_07_a_downloaded_file_moves_a_row_to_downloaded_then_in_place_without_a_click(self):
        self.js("""window.__seq = []; new MutationObserver(function () { var r = R.rows().filter(function (x) { return x.id === 'alpha'; })[0]; if (r && window.__seq[window.__seq.length - 1] !== r.st) window.__seq.push(r.st); })
            .observe(T.q('.asp-lic-list'), {subtree: true, attributes: true, childList: true, characterData: true}); window.__seq.push('opened'); '1'""")
        (self.dl / "photo-number-1-AB00001-original.png.crdownload").write_bytes(PNG1)   # still downloading: ignored
        time.sleep(1.2)
        self.assertEqual(self.rows()["alpha"]["st"], "opened")
        (self.dl / "photo-number-1-AB00001-original.png.crdownload").rename(self.dl / "photo-number-1-AB00001-original.png")
        self.until(lambda: self.rows()["alpha"]["st"] == "placed", what="alpha in place")
        seq = self.js("JSON.stringify(window.__seq)")
        # Under load the swap can finish between two observations, so "downloaded" may be seen or skipped.
        self.assertIn(seq, (["opened", "downloaded", "placed"], ["opened", "placed"]))   # in order, ends in place, never a click
        r = self.rows()["alpha"]
        self.assertEqual((r["chip"], r["btn"]), ("In place", "open"))
        s = self.saved("alpha")
        self.assertEqual((s["state"], s["file"], s["crop"]), ("licensed", "public/img/alpha-AB00001.png", {"x": 30, "y": 70, "zoom": 1.5}))
        self.until(lambda: "/img/alpha-AB00001.png" in self.js("JSON.stringify(T.qa('.asp-mbox > img').map(function (i) { return i.getAttribute('src'); }))"), what="the page to show the licensed file")
        self.assertEqual(self.rows()["alpha"]["line"], "")                            # the chip says In place; no second line
        r = self.js("""JSON.stringify({srcs: T.qa('.asp-mbox > img').map(function (i) { return i.getAttribute('src'); }), th: T.q('#asp-root .asp-lr[data-id=alpha] .asp-lth img').getAttribute('src'),
            tab: T.q('#asp-root [data-n=lic]').textContent})""")
        self.assertIn("/img/alpha-AB00001.png", r["srcs"])                              # the licensed file, never the preview, in the slot
        self.assertEqual(r["th"], "/img/alpha-AB00001.png")
        self.assertEqual(r["tab"], "3")
        self.assertEqual(self.js("JSON.stringify(T.q('#asp-root .asp-lr[data-id=bravo]').dataset.st)"), "opened")   # the others are untouched

    def test_08_a_row_with_no_file_after_a_while_offers_choose_file_and_installs_the_picked_one(self):
        self.age_opened("charlie", "delta")                                              # two minutes since Opened, no file
        self.until(lambda: self.rows()["charlie"]["st"] == "notfound", what="Not found")
        r = self.rows()["charlie"]
        self.assertEqual((r["chip"], r["btn"], r["line"]), ("Not found", "choose", "Not found in dl"))
        self.js(f"R.pick('charlie', 'Charlie download.png', {list(PNG1)}); '1'")
        self.until(lambda: self.rows()["charlie"]["st"] == "placed", what="charlie in place")
        s = self.saved("charlie")
        self.assertEqual((s["state"], s["source"], s["file"]), ("licensed", "Charlie download.png", "public/img/charlie-AB00003.png"))

    def test_09_choose_file_refuses_a_zip_and_the_wrong_kind_in_the_page(self):
        # the page refuses before sending anything; the helper's own refusals are tested in test_asset_slots
        self.js("""window.__sent = 0; var f0 = window.fetch; window.fetch = function (u) { if (String(u).indexOf('/file') > 0) window.__sent++; return f0.apply(this, arguments); }; '1'""")
        self.until(lambda: self.rows()["delta"]["btn"] == "choose", what="Choose file on delta")
        for name, line in (("a.zip", "That is a zip. Unzip it and choose the image inside."), ("a.svg", "Choose a JPEG, PNG, WebP or TIFF image.")):
            self.js(f"R.pick('delta', '{name}', [1, 2, 3]); '1'")
            self.wait(0.3)
            self.assertEqual(self.rows()["delta"]["line"], line)
        self.assertEqual(self.js("JSON.stringify(window.__sent)"), 0)
        self.assertEqual(self.saved("delta")["state"], "locked")

    def test_10_a_licensed_file_the_page_cannot_load_keeps_the_preview_and_says_so(self):
        (self.dl / "delta-AB00004.png").write_bytes(PNG1)
        self.until(lambda: self.rows()["delta"]["st"] == "placed", what="delta in place")
        self.until(lambda: "restart the site" in self.rows()["delta"]["line"], what="the restart message")
        self.assertEqual(self.rows()["delta"]["line"], "Reload or restart the site to see it")
        srcs = self.js("JSON.stringify(T.qa('.asp-mbox > img').map(function (i) { return i.getAttribute('src'); }))")
        self.assertTrue(any("envatousercontent.com" in x for x in srcs), "the preview stays when the licensed file cannot load")

    def test_11_when_every_row_is_in_place_the_tab_says_so_and_check_passes(self):
        (self.dl / "bravo-AB00002.png").write_bytes(PNG1)                            # the last download lands
        self.until(lambda: all(r["st"] == "placed" for r in self.rows().values()), what="all in place")
        self.wait(0.6)
        r = self.js("""JSON.stringify({msg: T.q('#asp-root .asp-lmsg').textContent, msgHidden: T.q('#asp-root .asp-lmsg').hidden, btns: T.q('#asp-root [data-lact=all]').hidden, watch: T.q('#asp-root .asp-lwatch').hidden,
            tab: T.q('#asp-root [data-n=lic]').textContent, ok: T.q('#asp-root [data-n=lic]').classList.contains('asp-ok'), hdr: T.q('#asp-root .asp-rail').getAttribute('aria-label'), tip: T.q('#asp-root .asp-lmsg').dataset.tip, rail: T.q('#asp-root .asp-rail-l').textContent})""")
        self.assertEqual((r["msgHidden"], r["btns"], r["watch"], r["ok"], r["tab"]), (False, True, True, True, "Done"))
        self.assertEqual((r["msg"], r["tip"]), ("All 4 in place", "The site can be built."))
        self.assertIn("5 slots, all licensed", r["hdr"])
        self.assertEqual(r["rail"], "✓")
        data = slots.load(self.file)
        data["slots"]["echo"].update(state="licensed", file="public/img/echo.png", source="e.png", licensed_at="2026-01-01")    # the draft would hold the build back
        slots.save(self.file, data)
        (self.d / "public" / "img" / "echo.png").write_bytes(PNG1)
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(slots.main(["check", "--slots-file", str(self.file), "--root", str(self.d)]), 0)
        self.assertIn("All 5 slots licensed", out.getvalue())

    def test_12_project_name_copy_and_edit(self):
        self.js("window.__copied = null; T.q('#asp-root [data-lact=copy]').click(); '1'")
        self.assertEqual(self.js("JSON.stringify([window.__copied, T.q('#asp-root [data-lact=copy]').dataset.tip, T.q('#asp-root [data-lact=copy]').dataset.done])"), ["Fixture site", "Copied", "1"])
        self.js("T.q('#asp-root [data-lact=edit]').click(); '1'"); self.wait(0.3)
        r = self.js("JSON.stringify({vis: !T.q('#asp-root .asp-lin').hidden, val: T.q('#asp-root .asp-lin').value, focus: document.activeElement === T.q('#asp-root .asp-lin'), nm: T.q('#asp-root .asp-lnm').hidden})")
        self.assertEqual(r, {"vis": True, "val": "Fixture site", "focus": True, "nm": True})
        self.js("""var i = T.q('#asp-root .asp-lin'); i.value = 'Cafe Site 2'; i.dispatchEvent(new KeyboardEvent('keydown', {key: 'Escape', bubbles: true})); '1'""")
        self.wait(0.3)
        self.assertEqual(self.js("JSON.stringify([T.q('#asp-root .asp-lnm').textContent, T.q('#asp-root .asp-drw').classList.contains('asp-on')])"), ["Fixture site", True])   # Escape cancels the edit only
        self.assertNotIn("license_project", json.loads(self.file.read_text()))
        self.js("""T.q('#asp-root [data-lact=edit]').click(); var i = T.q('#asp-root .asp-lin'); i.value = 'x'.repeat(81); i.dispatchEvent(new KeyboardEvent('keydown', {key: 'Enter', bubbles: true})); '1'""")
        self.wait(0.6)
        self.assertNotIn("license_project", json.loads(self.file.read_text()))        # too long: refused, still editing
        self.assertTrue(self.js("JSON.stringify(!T.q('#asp-root .asp-lin').hidden)"))
        self.js("""var i = T.q('#asp-root .asp-lin'); i.value = 'Fixture Site, May'; i.dispatchEvent(new KeyboardEvent('keydown', {key: 'Enter', bubbles: true})); '1'""")
        self.wait(0.8)
        self.assertEqual(json.loads(self.file.read_text())["license_project"], "Fixture Site, May")
        self.assertEqual(self.js("JSON.stringify([T.q('#asp-root .asp-lnm').textContent, T.q('#asp-root .asp-lin').hidden])"), ["Fixture Site, May", True])
        self.js("window.__copied = null; T.q('#asp-root [data-lact=copy]').click(); '1'")
        self.assertEqual(self.js("JSON.stringify(window.__copied)"), "Fixture Site, May")

    def test_12b_the_project_hint_is_an_info_mark_and_copy_is_an_icon(self):
        self.wait(1.8)                                                              # the Copied tip from the test before has gone
        r = self.js("""JSON.stringify({text: T.q('#asp-root .asp-drw').innerText, info: T.q('#asp-root .asp-lproj .asp-info').getAttribute('aria-label'),
            cp: [T.q('#asp-root [data-lact=copy]').getAttribute('aria-label'), T.q('#asp-root [data-lact=copy]').innerText, T.q('#asp-root [data-lact=copy]').dataset.tip]})""")
        self.assertNotIn("Envato asks for a project name", r["text"])
        self.assertNotIn("for these files", r["text"]); self.assertNotIn("Swapped in", r["text"])
        self.assertEqual(r["info"], "Envato asks for a project name when you download. Use the same one each time.")
        self.assertEqual(r["cp"], ["Copy the project name", "", "Copy project name"])
        self.js(over("#asp-root .asp-lproj .asp-info")); self.wait(0.7)
        self.assertEqual(self.js(tip_state())["text"], "Envato asks for a project name when you download. Use the same one each time.")
        self.js(out("#asp-root .asp-lproj .asp-info")); self.wait(0.3)
        # touch has no hover: a tap on the mark shows it, a second tap hides it
        tap = "var i = T.q('#asp-root .asp-lproj .asp-info'); i.dispatchEvent(new PointerEvent('pointerdown', {bubbles: true, pointerType: 'touch'})); i.dispatchEvent(new MouseEvent('click', {bubbles: true, detail: 1})); '1'"
        self.js(tap); self.wait(0.3)
        self.assertTrue(self.js(tip_state())["on"])
        self.js(tap); self.wait(0.3)
        self.assertFalse(self.js(tip_state())["on"])
        self.js(over("#asp-root [data-lact=copy]")); self.wait(0.7)
        self.assertEqual(self.js(tip_state())["text"], "Copy project name")
        self.js("T.esc(); '1'"); self.wait(0.2)
        self.assertFalse(self.js(tip_state())["on"])

    def test_13_phone_sheet_has_the_same_list_and_no_overflow(self):
        self.run_browser("set", "viewport", "390", "844"); self.wait(1.0)
        self.open_license()
        r = self.js("""JSON.stringify({rows: T.qa('#asp-root .asp-lr').length, d: T.q('#asp-root .asp-drw').getBoundingClientRect().toJSON(), vh: innerHeight, vw: innerWidth,
            sw: document.documentElement.scrollWidth, cw: document.documentElement.clientWidth, dsw: T.q('#asp-root .asp-dsc').scrollWidth, dcw: T.q('#asp-root .asp-dsc').clientWidth})""")
        self.assertEqual(r["rows"], 5)
        self.assertAlmostEqual(r["d"]["bottom"], r["vh"], delta=1)
        self.assertLessEqual(r["sw"], r["cw"]); self.assertLessEqual(r["dsw"], r["dcw"])
        self.js("R.q('.asp-dx').click(); '1'"); self.wait(0.6)
        self.run_browser("set", "viewport", "1440", "900"); self.wait(0.8)

    def test_14_foot_is_padded_clear_of_the_next_dev_badge(self):
        self.js("var p = document.createElement('nextjs-portal'); document.body.appendChild(p); R.q('.asp-rail').click(); '1'")
        self.wait(0.8)
        self.open_license()
        self.assertTrue(self.js("JSON.stringify(T.q('#asp-root').classList.contains('asp-devgap'))"))
        self.assertGreaterEqual(self.js("JSON.stringify(parseFloat(getComputedStyle(T.q('#asp-root .asp-lft')).paddingBottom))"), 56)
        self.js("T.q('nextjs-portal').remove(); '1'")

    def _foot_gap(self, tab, badge):
        """Open a tab, put a tall last row at its end (License: its footer button), scroll to the end, and give
        the last row's bottom minus the badge's top (zero or less means clear), and the pane's bottom padding."""
        self.js(f"""T.q('#asp-root #asp-t{tab}').click(); '1'""")
        self.wait(0.6)
        return self.js(f"""var pane = T.q('#asp-root #asp-p{tab}'), sc = T.q('#asp-root .asp-dsc'), last;
            if ({tab} === 2) {{ last = T.q('#asp-root .asp-lft .asp-lpri'); }}
            else {{ T.qa('.x-last').forEach(function (n) {{ n.remove(); }}); last = document.createElement('div'); last.className = 'x-last'; last.style.cssText = 'height:300px';
              pane.appendChild(last); }}
            sc.scrollTop = sc.scrollHeight;
            JSON.stringify({{gap: last.getBoundingClientRect().bottom - (innerHeight - {badge}), pad: parseFloat(getComputedStyle(pane).paddingBottom), scrolls: sc.scrollHeight > sc.clientHeight}})""")

    def test_14b_every_tab_scrolls_clear_of_the_next_dev_badge(self):
        self.run_browser("set", "viewport", "1280", "480"); self.wait(0.8)
        self.js("var p = document.createElement('nextjs-portal'); document.body.appendChild(p); R.q('.asp-rail').click(); '1'")
        self.wait(0.8)
        self.js("""var b = document.createElement('div'); b.id = 'x-badge'; b.style.cssText = 'position:fixed;left:16px;bottom:16px;width:40px;height:40px;border-radius:50%;background:#000;pointer-events:none';
            document.body.appendChild(b); '1'""")
        self.open_license()
        self.assertTrue(self.js("JSON.stringify(T.q('#asp-root').classList.contains('asp-devgap'))"))
        self.assertTrue(self.js("JSON.stringify(T.q('#x-badge').getBoundingClientRect().top === innerHeight - 56)"))
        for tab in (0, 1, 2, 3):
            r = self._foot_gap(tab, 56)
            self.assertTrue(r["scrolls"] or tab == 2, (tab, r))
            self.assertLessEqual(r["gap"], 0, (tab, r))
        # without the badge the panes keep their normal 16 px foot
        self.js("T.q('nextjs-portal').remove(); T.q('#x-badge').remove(); R.q('.asp-dx').click(); '1'"); self.wait(0.6)
        self.js("R.q('.asp-rail').click(); '1'"); self.wait(0.8)
        self.assertFalse(self.js("JSON.stringify(T.q('#asp-root').classList.contains('asp-devgap'))"))
        for tab in (0, 1, 3):
            r = self._foot_gap(tab, 56)
            self.assertEqual(r["pad"], 16, (tab, r))
        self.js("R.q('.asp-dx').click(); '1'"); self.wait(0.5)
        self.run_browser("set", "viewport", "1440", "900"); self.wait(0.8)

    def test_15_reduced_motion_is_instant(self):
        self.run_browser("set", "media", "light", "reduced-motion"); self.wait(0.4)
        self.js("R.q('.asp-dx').click(); '1'"); self.wait(0.5)
        r = self.js("""R.q('.asp-rail').click(); T.qa('#asp-root [role=tab]')[2].click(); JSON.stringify({anim: T.q('#asp-root .asp-panes').classList.contains('asp-anim'), h: T.q('#asp-root .asp-panes').style.height})""")
        self.assertEqual((r["anim"], r["h"]), (False, ""))
        self.run_browser("set", "media", "light"); self.wait(0.3)


class LicenseSource(unittest.TestCase):
    def test_overlay_has_no_simulate_control_and_the_license_code_has_no_dashes(self):
        src = (ROOT / "skills" / "asset-slots" / "scripts" / "overlay.js").read_text()
        for bad in ("simulate", "mark licensed", "innerHTML", "–", "—"):
            self.assertNotIn(bad, src.lower() if bad.isascii() else src)
        for f in (ROOT / "skills" / "asset-slots" / "scripts" / "slots.py", ROOT / "skills" / "asset-slots" / "SKILL.md",
                  ROOT / "skills" / "asset-slots" / "references" / "slot-file.md"):
            self.assertNotRegex(f.read_text(), "[–—]", f.name)


if __name__ == "__main__":
    unittest.main()
