"""Issue 78: the asset-slots strip overlay in a real headless browser (agent-browser; skipped without it).

A small fixture page is served on one local port and the helper on another, so the overlay's
cross-origin calls are the real thing. Previews are made-up envatousercontent.com URLs: the test reads
attributes and never needs the images to load. The browser session is named strip-* and closed.
"""
import functools
import http.server
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "skills" / "asset-slots" / "scripts"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import slots  # noqa: E402
from test_asset_slots import make  # noqa: E402

BROWSER = shutil.which("agent-browser")

PAGE = """<!doctype html><meta charset=utf-8><title>fixture</title>
<script>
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
  qa: function (s) { return Array.prototype.slice.call(document.querySelectorAll(s)); },
  tool: function (n) { document.querySelector('#asp-root [data-tool="' + n + '"]').click(); },
  act: function (n) { document.querySelector('#asp-root [data-act="' + n + '"]').click(); },
  set: function (k, v) { var i = document.querySelector('#asp-root input[data-k="' + k + '"]'); i.value = String(v); i.dispatchEvent(new Event('input', {bubbles: true})); },
  btn: function (v) { document.querySelector('#asp-root [data-set="' + v + '"]').click(); },
  esc: function () { document.dispatchEvent(new KeyboardEvent('keydown', {key: 'Escape', bubbles: true})); },
  ptr: function (el, t, x, y) { var r = el.getBoundingClientRect(); el.dispatchEvent(new PointerEvent(t, {bubbles: true, clientX: r.left + r.width * x, clientY: r.top + r.height * y, pointerId: 1, pointerType: 'mouse'})); },
  strip: function () { var s = document.querySelector('#asp-root .asp-strip'); return {hidden: s.hidden, state: s.dataset.state}; },
  trace: function (ms) { var el = document.querySelector('#asp-root .asp-exp'); var out = []; var t0 = performance.now();
    window.__trace = out; (function f() { out.push(+el.getBoundingClientRect().height.toFixed(3)); if (performance.now() - t0 < ms) requestAnimationFrame(f); })(); }
};
document.addEventListener('click', function (e) { if (e.target.closest && e.target.closest('.asp-env')) e.preventDefault(); }, true);
window.__copied = null;
Object.defineProperty(navigator, 'clipboard', {value: {writeText: function (t) { window.__copied = t; return Promise.resolve(); }}, configurable: true});
'1'"""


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
            pill: T.q('#asp-root .asp-pill').textContent, hidden: T.strip().hidden,
            own: T.q('#c').getAttribute('src'), cls: T.q('#c').className, op: T.q('#c').style.opacity,
            rp: T.q('#asp-root .asp-mbox, .asp-mbox img').referrerPolicy,
            srcs: T.qa('.asp-mbox > img').map(function (i) { return i.getAttribute('src'); })})""")
        self.assertIsNotNone(r["first"])
        self.assertGreaterEqual(r["first"], r["load"])  # nothing touched the page before it had loaded
        self.assertEqual(r["pill"], "3 slots")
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
            pill: getComputedStyle(T.q('#asp-root .asp-slots')).opacity,
            left: T.q('#asp-root .asp-strip').getBoundingClientRect().left, al: T.q('#a').getBoundingClientRect().left,
            top: T.q('#asp-root .asp-strip').getBoundingClientRect().top, ab: T.q('#a').getBoundingClientRect().bottom})""")
        self.assertEqual(r["s"], {"hidden": False, "state": "open"})
        self.assertTrue(r["open"] and r["sel"])
        self.assertEqual(r["tool"], "true")
        self.assertEqual(r["pill"], "0")  # the slots pill is hidden while a strip is open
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

    def test_03_images_thumbnails_more_and_copy_fallback(self):
        self.open_slot("a")
        count = lambda: self.js("JSON.stringify([T.qa('#asp-root .asp-th').length, T.q('#asp-root .asp-more').textContent])")
        self.assertEqual(count(), [6, "6 more"])
        self.js("T.act('more'); '1'"); self.wait(0.3)
        self.assertEqual(count(), [12, "2 more"])
        self.js("T.act('more'); '1'"); self.wait(0.3)
        self.assertEqual(count(), [14, "More"])
        self.js("T.act('more'); '1'"); self.wait(0.3)
        r = self.js("JSON.stringify({c: window.__copied, cap: T.q('#asp-root .asp-capt').textContent})")
        self.assertEqual(r, {"c": "More candidates for slot one", "cap": "Ask Claude for more: copied"})
        # hover caption: title and author
        self.js("T.q('#asp-root .asp-th[data-pick=\"2\"]').dispatchEvent(new PointerEvent('pointerover', {bubbles: true, pointerType: 'mouse'})); '1'")
        self.wait(2.8)
        self.js("T.q('#asp-root .asp-th[data-pick=\"2\"]').dispatchEvent(new PointerEvent('pointerover', {bubbles: true, pointerType: 'mouse'})); '1'")
        self.assertIn("Photo number 3 by Author3", self.js("JSON.stringify(T.q('#asp-root .asp-capt').textContent)"))
        # pick, then next
        self.js("T.q('#asp-root .asp-th[data-pick=\"3\"]').click(); '1'")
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
        self.assertTrue(self.js("JSON.stringify(T.qa('#asp-root .asp-th').every(function (b) { return b.disabled; }))"))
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

        def check(samples, final, what):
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
        self.js("T.trace(1000); T.tool('images'); '1'")
        self.wait(1.3)
        final = self.js("JSON.stringify(T.q('#asp-root .asp-exp-in').getBoundingClientRect().height)")
        self.assertLess(final, full)
        check(self.js("JSON.stringify(window.__trace)"), final, "switch to a shorter drawer")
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


if __name__ == "__main__":
    unittest.main()
