"""Issue 66 and 77: the gallery page's own behaviour, in a real headless browser. Run from the repo root:
python3 -m unittest discover -s tests

Drives `agent-browser` (https://github.com/vercel-labs/agent-browser) and is skipped, with a message,
when it is not installed. Uses references/offline-input.json, whose images are local placeholder SVGs,
so it needs no network and never loads or looks at an Envato preview. Everything runs on a temporary
folder and its own port; the browser session (named rail-test-<pid>) is closed at the end.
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
SKILL = ROOT / "skills" / "stock-asset-gallery"
SCRIPTS = SKILL / "scripts"
INPUT = SKILL / "references" / "offline-input.json"
IMAGES = SKILL / "references" / "offline-images"
sys.path.insert(0, str(SCRIPTS))
import gallery_server  # noqa: E402

BROWSER = shutil.which("agent-browser")
PAGE = "offline-test.html"
BOARD = "board-test.html"


def board_spec():
    """A board of two sections: three photo cards, then two music rows (no preview)."""
    photos = json.loads(INPUT.read_text())["results"][:3]
    for item in photos:
        item["img"] = str(IMAGES / Path(item["img"]).name)
    track = [{"title": f"Track {n}", "author": f"Composer {n}", "link": f"https://elements.envato.com/track-{n}"}
             for n in (1, 2)]
    return {"title": "Test board", "project": "Rail test", "brief": "A calm board for the rail test.", "sections": [
        {"heading": "Hero photo", "query": "pharmacy", "asset_type": "photos", "results": photos},
        {"heading": "Track", "query": "calm", "asset_type": "music", "results": track}]}


@unittest.skipUnless(BROWSER, "agent-browser is not installed: the browser test is skipped")
class PageInBrowser(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.dir = Path(cls.tmp.name) / "gallery"
        cls.dir.mkdir()
        cls.env = {**os.environ, "AGENT_BROWSER_SESSION": f"rail-test-{os.getpid()}"}
        board_in = Path(cls.tmp.name) / "board.json"
        board_in.write_text(json.dumps(board_spec()))
        for src, out in ((INPUT, cls.dir / PAGE), (INPUT, Path(cls.tmp.name) / "file" / "offline.html"),
                         (board_in, cls.dir / BOARD)):
            proc = subprocess.run([sys.executable, str(SCRIPTS / "build_gallery.py"), str(src), "--out", str(out),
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

    def open(self, url, size=(1440, 900), fresh=True):
        self.run_browser("set", "viewport", str(size[0]), str(size[1]))
        self.run_browser("open", url)
        if fresh:
            self.js("localStorage.clear(); JSON.stringify(1)")
            self.run_browser("open", url)
        time.sleep(1.5)

    def url(self, name):
        return f"http://127.0.0.1:{self.port}/{name}"

    def test_picking_reload_send_frames_and_compare(self):
        self.open(self.url(PAGE))
        first = self.js("""(function(){
            var b = document.querySelectorAll('[data-pick]'); b[0].click(); b[1].click();
            return JSON.stringify({cards: document.querySelectorAll('.ds-media-card').length,
              count: document.getElementById('pickCount').textContent,
              pressed: b[0].getAttribute('aria-pressed') === 'true' && b[0].textContent.indexOf('Picked') === 0,
              ringed: b[0].closest('.ds-media-card').classList.contains('is-picked'),
              send: !document.getElementById('sendPicks').disabled});
        })()""")
        self.assertEqual(first, {"cards": self.items, "count": "2", "pressed": True, "ringed": True, "send": True})

        self.open(self.url(PAGE), fresh=False)  # picks are remembered after a reload
        again = self.js("""JSON.stringify({count: document.getElementById('pickCount').textContent,
            pressed: [...document.querySelectorAll('[data-pick]')].filter(b => b.getAttribute('aria-pressed') === 'true').length})""")
        self.assertEqual(again, {"count": "2", "pressed": 2})

        self.js("document.getElementById('sendPicks').click(); JSON.stringify(1)")
        time.sleep(1.5)
        note = self.js("JSON.stringify(document.getElementById('toasts').textContent)")
        self.assertIn("Sent 2 picks", note)
        self.assertIn("type done in the Claude chat", note)
        saved = json.loads((self.dir / "picks" / "offline-test.json").read_text())
        self.assertEqual(len(saved["picks"]), 2)
        self.assertEqual(self.js("JSON.stringify(document.getElementById('sendStatus').textContent)"), "Sent")

        framed = self.js("""(function(){
            document.querySelector('.crop-seg [data-frame="1 / 1"]').click();
            var n = document.querySelectorAll('.ds-media-thumb .frame').length;
            document.getElementById('comparePicks').click();
            var cmp = document.getElementById('cmp'), open = cmp.classList.contains('is-open');
            var figs = cmp.querySelectorAll('figure').length;
            var unpick = cmp.querySelectorAll('.cmp-col button').length;
            document.dispatchEvent(new KeyboardEvent('keydown', {key: 'Escape'}));
            document.querySelector('.crop-seg [data-frame=""]').click();
            return JSON.stringify({frames: n, open: open, figs: figs, unpick: unpick,
              closed: !cmp.classList.contains('is-open'), after: document.querySelectorAll('.frame').length});
        })()""")
        self.assertEqual(framed, {"frames": self.items, "open": True, "figs": 2, "unpick": 2, "closed": True, "after": 0})

    def test_dock_hidden_until_a_pick_and_clear_has_undo(self):
        self.open(self.url(PAGE))
        vis = "getComputedStyle(document.getElementById('dock')).visibility"
        self.assertEqual(self.js(f"JSON.stringify({vis})"), "hidden")
        self.js("document.querySelectorAll('[data-pick]')[0].click(); document.querySelectorAll('[data-pick]')[1].click(); JSON.stringify(1)")
        time.sleep(0.8)
        shown = self.js(f"""JSON.stringify({{vis: {vis}, thumbs: document.querySelectorAll('.dock-thumb').length,
            remove: document.querySelectorAll('.dock-x').length}})""")
        self.assertEqual(shown, {"vis": "visible", "thumbs": 2, "remove": 2})
        self.js("document.getElementById('clearPicks').click(); JSON.stringify(1)")
        time.sleep(0.8)
        cleared = self.js(f"""JSON.stringify({{n: document.getElementById('pickCount').textContent, vis: {vis},
            toast: document.getElementById('toasts').textContent}})""")
        self.assertEqual((cleared["n"], cleared["vis"]), ("0", "hidden"))
        self.assertIn("Cleared 2 picks", cleared["toast"])
        self.js("document.querySelector('#toasts .ds-toast-action').click(); JSON.stringify(1)")
        time.sleep(0.8)
        back = self.js(f"""JSON.stringify({{n: document.getElementById('pickCount').textContent, vis: {vis}}})""")
        self.assertEqual(back, {"n": "2", "vis": "visible"})
        # removing one thumbnail offers Undo too
        self.js("document.querySelector('.dock-x').click(); JSON.stringify(1)")
        removed = self.js("""JSON.stringify({n: document.getElementById('pickCount').textContent,
            toast: document.getElementById('toasts').textContent})""")
        self.assertEqual(removed["n"], "1")
        self.assertIn("Undo", removed["toast"])

    def test_board_rail_lists_every_section_and_marks_picks(self):
        self.open(self.url(BOARD))
        rail = self.js("""JSON.stringify({links: [...document.querySelectorAll('.rail-link')].map(a => a.querySelector('.rail-name').textContent),
            counts: [...document.querySelectorAll('.rail-link .rail-count')].map(c => c.textContent),
            dots: document.querySelectorAll('.rail-picks:not([hidden])').length, rows: document.querySelectorAll('.audio-row').length,
            hasTable: !!document.querySelector('table'), sticky: getComputedStyle(document.querySelector('.rail')).position})""")
        self.assertEqual(rail, {"links": ["Hero photo", "Track"], "counts": ["3", "2"], "dots": 0, "rows": 2,
                                "hasTable": False, "sticky": "sticky"})
        marked = self.js("""(function(){
            document.querySelectorAll('.audio-row [data-pick]')[0].click();
            var p = document.querySelector('[data-nav="sec-1"] .rail-picks');
            return JSON.stringify({dot: !p.hidden, n: p.querySelector('.n').textContent,
              first: document.querySelector('[data-nav="sec-0"] .rail-picks').hidden});
        })()""")
        self.assertEqual(marked, {"dot": True, "n": "1", "first": True})
        only = self.js("""(function(){
            document.getElementById('picksOnly').click();
            var r = {cards: [...document.querySelectorAll('.ds-media-card')].filter(c => !c.hidden).length,
              rows: [...document.querySelectorAll('.audio-row')].filter(c => !c.hidden).length,
              hero: document.getElementById('sec-0').hidden};
            document.getElementById('picksOnly').click();
            return JSON.stringify(r);
        })()""")
        self.assertEqual(only, {"cards": 0, "rows": 1, "hero": True})

    def test_pick_in_the_lightbox_and_the_page_behind_is_inert(self):
        self.open(self.url(BOARD))
        opened = self.js("""(function(){
            var t = document.querySelector('.ds-media-thumb'); t.focus(); t.click();
            return JSON.stringify({open: document.getElementById('lb').classList.contains('is-open'),
              inertApp: document.getElementById('app').inert, inertDock: document.getElementById('dock').inert,
              inertToasts: document.getElementById('toasts').inert,
              focusInside: document.getElementById('lb').contains(document.activeElement),
              bg: getComputedStyle(document.getElementById('lb')).backgroundColor});
        })()""")
        self.assertTrue(opened["open"] and opened["inertApp"] and opened["inertDock"] and opened["inertToasts"])
        self.assertTrue(opened["focusInside"])
        self.assertNotIn("rgba", opened["bg"], "the backdrop is opaque")
        picked = self.js("""(function(){
            document.dispatchEvent(new KeyboardEvent('keydown', {key: 'p'}));
            var pb = document.getElementById('lbPick');
            var first = {pressed: pb.getAttribute('aria-pressed'), text: pb.textContent,
              n: document.getElementById('pickCount').textContent};
            pb.click();
            first.after = document.getElementById('pickCount').textContent;
            pb.click();
            first.again = document.getElementById('pickCount').textContent;
            return JSON.stringify(first);
        })()""")
        self.assertEqual(picked, {"pressed": "true", "text": "Picked", "n": "1", "after": "0", "again": "1"})
        self.js("document.getElementById('lbMore').click(); JSON.stringify(1)")
        time.sleep(1.0)
        # a copied request: a toast inside the enlarged view when the clipboard works, else the copy dialog
        where = self.js("""JSON.stringify({inLb: document.querySelector('#lb .overlay-host').children.length,
            dialog: !document.getElementById('dlgCopy').hidden})""")
        self.assertTrue(where["inLb"] or where["dialog"], where)
        closed = self.js("""(function(){
            for (var k = 0; k < 3 && document.getElementById('lb').classList.contains('is-open'); k++)
              document.dispatchEvent(new KeyboardEvent('keydown', {key: 'Escape'}));
            return JSON.stringify({open: document.getElementById('lb').classList.contains('is-open'),
              inertApp: document.getElementById('app').inert, dockInert: document.getElementById('dock').inert,
              focusOnThumb: document.activeElement.classList.contains('ds-media-thumb')});
        })()""")
        self.assertEqual(closed, {"open": False, "inertApp": False, "dockInert": False, "focusOnThumb": True})

    def test_first_results_are_on_the_first_screen_with_no_sideways_scroll(self):
        for size in ((1440, 900), (390, 844)):
            for name in (BOARD, PAGE):
                self.open(self.url(name), size=size)
                got = self.js("""(function(){
                    var c = document.querySelector('.ds-media-card').getBoundingClientRect(), d = document.documentElement;
                    return JSON.stringify({top: Math.round(c.top), bottom: Math.round(c.bottom), h: innerHeight,
                      over: d.scrollWidth - innerWidth, rail: getComputedStyle(document.querySelector('.rail')).display,
                      bar: getComputedStyle(document.querySelector('.chipbar')).display});
                })()""")
                label = f"{name} at {size}: {got}"
                self.assertLess(got["top"], got["h"], label)
                self.assertLessEqual(got["bottom"], got["h"], label)
                self.assertLessEqual(got["over"], 0, label)
                self.assertEqual(got["rail"] != "none", size[0] > 800, label)
                self.assertEqual(got["bar"] != "none", size[0] < 800, label)
                print(f"first card {name} {size[0]}x{size[1]}: top {got['top']}, bottom {got['bottom']}, overflow {got['over']}")

    def test_a_file_page_offers_the_copy_box_as_a_dialog_and_only_then(self):
        self.open(f"file://{Path(self.tmp.name) / 'file' / 'offline.html'}")
        before = self.js("JSON.stringify({hidden: document.getElementById('dlgCopy').hidden, textareas: document.querySelectorAll('textarea').length})")
        self.assertEqual(before, {"hidden": True, "textareas": 1})  # inside the closed dialog, never in the page
        result = self.js("""(function(){
            localStorage.clear();
            document.querySelectorAll('[data-pick]')[0].click();
            document.getElementById('sendPicks').click();
            var d = document.getElementById('dlgCopy');
            return JSON.stringify({box: !d.hidden, inDialog: !!d.querySelector('[role=dialog] #pickText'),
              inert: document.getElementById('app').inert, text: document.getElementById('pickText').value});
        })()""")
        self.assertTrue(result["box"] and result["inDialog"] and result["inert"])
        self.assertIn("](https://elements.envato.com/", result["text"])


if __name__ == "__main__":
    unittest.main()
