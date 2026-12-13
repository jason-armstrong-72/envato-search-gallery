"""Issue 66: the gallery page's own behaviour, in a real headless browser. Run from the repo root:
python3 -m unittest discover -s tests

Drives `agent-browser` (https://github.com/vercel-labs/agent-browser) and is skipped, with a message,
when it is not installed. Uses references/offline-input.json, whose images are local placeholder SVGs,
so it needs no network and never loads or looks at an Envato preview. Everything runs on a temporary
folder and its own port; the browser session is closed at the end.
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCRIPTS = ROOT / "skills" / "stock-asset-gallery" / "scripts"
INPUT = ROOT / "skills" / "stock-asset-gallery" / "references" / "offline-input.json"
sys.path.insert(0, str(SCRIPTS))
import gallery_server  # noqa: E402

BROWSER = shutil.which("agent-browser")
PAGE = "offline-test.html"


@unittest.skipUnless(BROWSER, "agent-browser is not installed: the browser test is skipped")
class PageInBrowser(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.dir = Path(cls.tmp.name) / "gallery"
        cls.dir.mkdir()
        cls.env = {**os.environ, "AGENT_BROWSER_SESSION": f"stock-asset-gallery-test-{os.getpid()}"}
        for out in (cls.dir / PAGE, Path(cls.tmp.name) / "file" / "offline.html"):
            proc = subprocess.run([sys.executable, str(SCRIPTS / "build_gallery.py"), str(INPUT), "--out", str(out),
                                   "--no-serve"], capture_output=True, text=True, timeout=60)
            assert proc.returncode == 0, proc.stdout + proc.stderr
        os.environ["STOCK_ASSET_GALLERY_PORT"] = "47697"
        cls.port = gallery_server.ensure(cls.dir, 120)
        assert cls.port, "server did not start"
        cls.items = len(json.loads(INPUT.read_text())["results"])

    @classmethod
    def tearDownClass(cls):
        subprocess.run([BROWSER, "close"], capture_output=True, env=cls.env, timeout=30)
        gallery_server.stop(cls.dir)
        os.environ.pop("STOCK_ASSET_GALLERY_PORT", None)
        cls.tmp.cleanup()

    def run_browser(self, *args):
        out = subprocess.run([BROWSER, *args], capture_output=True, text=True, env=self.env, timeout=60)
        self.assertEqual(out.returncode, 0, out.stdout + out.stderr)
        return out.stdout

    def js(self, code):
        """Run JavaScript in the page; the code must return a JSON string. Returns the decoded value."""
        last = self.run_browser("eval", code).strip().splitlines()[-1]
        value = json.loads(last)
        return json.loads(value) if isinstance(value, str) else value

    def open(self, url):
        self.run_browser("open", url)
        time.sleep(1.5)

    def test_picking_reload_send_frames_and_compare(self):
        self.open(f"http://127.0.0.1:{self.port}/{PAGE}")
        self.js("localStorage.clear(); JSON.stringify(1)")
        self.open(f"http://127.0.0.1:{self.port}/{PAGE}")
        # The copy box is hidden until there is something to copy, and hidden means it takes no space.
        box = self.js("JSON.stringify(document.getElementById('pickText').getBoundingClientRect().height)")
        self.assertEqual(box, 0)
        first = self.js("""(function(){
            var b = document.querySelectorAll('[data-pick]'); b[0].click(); b[1].click();
            return JSON.stringify({cards: document.querySelectorAll('.ds-media-card').length,
              count: document.getElementById('pickCount').textContent,
              pressed: b[0].classList.contains('is-pressed'),
              send: !document.getElementById('sendPicks').disabled});
        })()""")
        self.assertEqual(first, {"cards": self.items, "count": "2", "pressed": True, "send": True})

        self.open(f"http://127.0.0.1:{self.port}/{PAGE}")  # picks are remembered after a reload
        again = self.js("""JSON.stringify({count: document.getElementById('pickCount').textContent,
            pressed: [...document.querySelectorAll('[data-pick]')].filter(b => b.getAttribute('aria-pressed') === 'true').length})""")
        self.assertEqual(again, {"count": "2", "pressed": 2})

        self.js("document.getElementById('sendPicks').click(); JSON.stringify(1)")
        time.sleep(1.5)
        note = self.js("JSON.stringify(document.getElementById('pickNote').textContent)")
        self.assertIn("Sent 2 picks", note)
        saved = json.loads((self.dir / "picks" / "offline-test.json").read_text())
        self.assertEqual(len(saved["picks"]), 2)

        framed = self.js("""(function(){
            document.querySelector('#frames [data-frame="1 / 1"]').click();
            var n = document.querySelectorAll('.ds-media-thumb .frame').length;
            document.getElementById('comparePicks').click();
            var cmp = document.getElementById('cmp'), open = cmp.classList.contains('is-open');
            var figs = cmp.querySelectorAll('figure').length;
            document.dispatchEvent(new KeyboardEvent('keydown', {key: 'Escape'}));
            document.querySelector('#frames [data-frame=""]').click();
            return JSON.stringify({frames: n, open: open, figs: figs, closed: !cmp.classList.contains('is-open'),
              after: document.querySelectorAll('.frame').length});
        })()""")
        self.assertEqual(framed, {"frames": self.items, "open": True, "figs": 2, "closed": True, "after": 0})

    def test_a_file_page_offers_the_copy_box(self):
        self.open(f"file://{Path(self.tmp.name) / 'file' / 'offline.html'}")
        result = self.js("""(function(){
            localStorage.clear();
            document.querySelectorAll('[data-pick]')[0].click();
            document.getElementById('sendPicks').click();
            return JSON.stringify({box: document.getElementById('pickText').getBoundingClientRect().height > 0,
              text: document.getElementById('pickText').value});
        })()""")
        self.assertTrue(result["box"])
        self.assertIn("](https://elements.envato.com/", result["text"])


if __name__ == "__main__":
    unittest.main()
