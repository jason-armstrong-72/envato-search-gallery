"""Issue 78: the asset-slots overlay in a real headless browser (agent-browser; skipped without it).

A small fixture page is served on one local port and the helper on another, so the overlay's
cross-origin calls are the real thing. Previews are made-up envatousercontent.com URLs: the test reads
attributes and never needs the images to load. The browser session is named slots-* and closed.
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
<style>body{margin:0;font-family:sans-serif}.box{width:400px;height:300px;margin:60px;position:relative}
#bg{width:400px;height:300px;margin:60px;background:#888 url(data:image/gif;base64,R0lGODlhAQABAAAAACw=) center/cover}</style>
<div class=box><img id=a data-envato-slot="one" src="data:image/gif;base64,R0lGODlhAQABAAAAACw=" style="width:100%;height:100%"></div>
<div id=bg role=img data-envato-slot="two" data-envato-slot-kind="background"></div>
<div class=box><img id=c data-envato-slot="three" src="/own.jpg" style="width:100%;height:100%"></div>
<script src="http://127.0.0.1:HELPER/overlay.js" defer></script>"""


class Quiet(http.server.SimpleHTTPRequestHandler):
    def log_message(self, *a):
        pass


@unittest.skipUnless(BROWSER, "agent-browser is not installed: the overlay browser test is skipped")
class OverlayInBrowser(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        d = Path(cls.tmp.name)
        cls.file = d / "envato-slots.json"
        site = d / "site"
        site.mkdir()
        slots.save(cls.file, {"version": 1, "slots": {}})
        data = slots.load(cls.file)
        for sid in ("one", "two", "three"):
            s = slots.new_slot("fixture " + sid, "q", "photos", {})
            cs = [make(i) for i in range(1, 5)]
            for c in cs:
                c["id"] = slots.item_id(c["link"])
            s["candidates"] = cs
            data["slots"][sid] = s
        three = data["slots"]["three"]
        three.update(state="licensed", file="own.jpg", source="o.jpg", licensed_at="2026-01-01")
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
        cls.env = {**os.environ, "AGENT_BROWSER_SESSION": f"slots-test-{os.getpid()}"}
        cls.run_browser("open", f"http://127.0.0.1:{cls.page_port}/index.html")
        time.sleep(1.5)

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

    def saved(self, sid):
        time.sleep(0.9)  # the overlay saves 300 ms after the last change
        return json.loads(self.file.read_text())["slots"][sid]

    def test_overlay_flow(self):
        first = self.js("""JSON.stringify({src: document.getElementById('a').getAttribute('src'),
            rp: document.getElementById('a').referrerPolicy,
            bg: document.getElementById('bg').style.backgroundImage,
            own: document.getElementById('c').getAttribute('src'),
            panel: document.querySelector('.aslots-panel').textContent})""")
        self.assertIn("envatousercontent.com", first["src"])
        self.assertEqual(first["rp"], "no-referrer")
        self.assertIn("envatousercontent.com", first["bg"])
        self.assertEqual(first["own"], "/own.jpg")  # a licensed slot is left alone
        self.assertIn("three: licensed", first["panel"])

        # open the toolbar, cycle
        after = self.js("""(function(){ var a = document.getElementById('a'); a.click();
            var bar = document.querySelector('.aslots-bar'); var s0 = a.getAttribute('src');
            var btn = function(t){ return [...bar.querySelectorAll('button')].filter(function(b){return b.textContent===t})[0] };
            btn('Next').click(); var s1 = a.getAttribute('src');
            return JSON.stringify({on: bar.classList.contains('aslots-on'), changed: s0 !== s1,
              count: bar.textContent.indexOf('2 of 4') >= 0, label: bar.textContent.indexOf('Draft: watermarked Envato preview') >= 0}) })()""")
        self.assertEqual(after, {"on": True, "changed": True, "count": True, "label": True})
        self.assertEqual(self.saved("one")["index"], 1)

        # focus drag and zoom
        crop = self.js("""(function(){ var a = document.getElementById('a'), r = a.getBoundingClientRect();
            var bar = document.querySelector('.aslots-bar');
            [...bar.querySelectorAll('button')].filter(function(b){return b.textContent==='Set focus'})[0].click();
            function ev(t, x, y){ a.dispatchEvent(new PointerEvent(t, {bubbles:true, clientX: r.left + r.width*x, clientY: r.top + r.height*y, pointerId: 1})) }
            ev('pointerdown', .2, .8); ev('pointermove', .25, .75); ev('pointerup', .25, .75);
            var z = bar.querySelector('input[type=range]'); z.value = '2'; z.dispatchEvent(new Event('input', {bubbles:true}));
            return JSON.stringify({pos: a.style.objectPosition, tf: a.style.transform, over: a.parentElement.style.overflow}) })()""")
        self.assertEqual(crop, {"pos": "25% 75%", "tf": "scale(2)", "over": "hidden"})
        s = self.saved("one")
        self.assertEqual(s["crop"], {"x": 25, "y": 75, "zoom": 2})

        # lock then accept
        self.js("""(function(){ var bar = document.querySelector('.aslots-bar'); window.open = function(){};
            [...bar.querySelectorAll('button')].filter(function(b){return b.textContent==='Lock'})[0].click(); return '1' })()""")
        self.assertEqual(self.saved("one")["state"], "locked")
        self.js("""(function(){ window.open = function(){ window.__opened = arguments[0]; arguments[1]; };
            var bar = document.querySelector('.aslots-bar');
            [...bar.querySelectorAll('button')].filter(function(b){return b.textContent==='Accept'})[0].click(); return '1' })()""")
        self.assertEqual(self.saved("one")["state"], "accepted")
        self.assertIn("elements.envato.com", self.js("JSON.stringify(window.__opened)"))

        # the background slot takes a crop too, and the licensed slot is untouched on disk and page
        bg = self.js("""(function(){ var b = document.getElementById('bg'); b.click();
            var bar = document.querySelector('.aslots-bar');
            [...bar.querySelectorAll('button')].filter(function(x){return x.textContent==='Next'})[0].click();
            return JSON.stringify({pos: b.style.backgroundPosition, img: b.style.backgroundImage}) })()""")
        self.assertEqual(bg["pos"], "50% 50%")
        self.assertEqual(self.saved("two")["index"], 1)
        self.assertEqual(self.saved("three")["state"], "licensed")
        self.assertEqual(self.js("JSON.stringify(document.getElementById('c').getAttribute('src'))"), "/own.jpg")

    def test_overlay_refuses_non_localhost(self):
        js = (ROOT / "skills" / "asset-slots" / "scripts" / "overlay.js").read_text()
        self.assertIn("host !== 'localhost' && host !== '127.0.0.1'", js)


if __name__ == "__main__":
    unittest.main()
