"""Refine requests, project names and kept pages. Run from the repo root:
python3 -m unittest discover -s tests

Uses temporary folders only, never ~/.cache/stock-asset-gallery. No network.
"""
import json
import os
import re
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parent.parent / "skills" / "stock-asset-gallery" / "scripts"
sys.path.insert(0, str(SCRIPTS))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import gallery_server  # noqa: E402
from test_offline_build import build, build_spec, card, mcp  # noqa: E402


def sections_data(page):
    return json.loads(re.search(r'id="sections">(.*?)</script>', page, re.S).group(1))


class Refine(unittest.TestCase):
    def test_sections_carry_what_a_request_needs(self):
        spec = {"sections": [
            {"heading": "Hero", "query": "pharmacist", "asset_type": "photos", "sort": "relevance",
             "filters": {"orientation": "landscape"}, "mcp": [mcp([card(1)]), mcp([card(2)])]},
            {"heading": "B-roll", "query": "pills", "asset_type": "stock-video", "page": 3, "mcp": mcp([card(3)])},
        ]}
        _, page, _ = build_spec(spec)
        data = sections_data(page)
        self.assertEqual([(d["heading"], d["page"], d["type_name"]) for d in data],
                         [("Hero", 2, "Photos"), ("B-roll", 3, "Stock video")])
        self.assertEqual(data[0]["filters"], {"orientation": "landscape"})
        self.assertIn('data-refine="1"', page)

    def test_page_only_copies_requests_and_never_searches(self):
        _, page, _ = build_spec({"query": "q", "asset_type": "photos", "mcp": mcp([card(1)])})
        self.assertIn('id="lbMore"', page)
        self.assertIn("'Using the stock-asset-gallery skill: '", page)
        script = page.split("<script>", 1)[1]
        self.assertNotIn("envato.com/mcp", script)
        self.assertEqual(page.count("fetch("), 1)  # the one fetch is Send picks to the local server
        self.assertIn("fetch('/api/picks'", page)

    def test_filter_values_are_buttons(self):
        _, page, _ = build_spec({"query": "q", "asset_type": "photos", "filters": {"orientation": "portrait"},
                                 "mcp": mcp([card(1)])})
        self.assertIn('class="ds-chip is-action is-selected" data-filter-name="orientation" '
                      'data-filter-value="portrait" aria-pressed="true">Switch to portrait</button>', page)
        self.assertIn('data-filter-value="landscape" aria-pressed="false"', page)

    def test_sections_data_cannot_close_its_script(self):
        _, page, _ = build_spec({"sections": [{"heading": "</script><b>x", "query": "q", "mcp": mcp([card(1)])}]})
        self.assertNotIn("</script><b>x", page)


class ProjectAndKeep(unittest.TestCase):
    def test_project_names_the_page(self):
        with tempfile.TemporaryDirectory() as tmp:
            spec = {"project": "Acme Pharmacy", "title": "Launch kit", "sections": [{"query": "q", "mcp": mcp([card(1)])}]}
            path = Path(tmp) / "in.json"
            path.write_text(json.dumps(spec))
            proc, out = build(tmp, path)
            page = out.read_text()
            self.assertIn("Acme Pharmacy &middot; board", page)
            self.assertNotIn(gallery_server.KEEP_META.decode(), page)

    def test_keep_marks_the_page_and_the_clean_up_skips_it(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            for name, keep in (("kept-board", True), ("old-board", False)):
                spec = {"title": name, "keep": keep, "sections": [{"query": "q", "mcp": mcp([card(1)])}]}
                path = folder / f"{name}.json"
                path.write_text(json.dumps(spec))
                proc = subprocess.run([sys.executable, str(SCRIPTS / "build_gallery.py"), str(path),
                                       "--out", str(folder / f"{name}.html"), "--no-serve"],
                                      capture_output=True, text=True, timeout=60)
                self.assertEqual(proc.returncode, 0, proc.stderr)
            for sub in ("picks", "inputs"):
                (folder / sub).mkdir()
                for stem in ("kept-board", "old-board"):
                    (folder / sub / f"{stem}.json").write_text("{}")
            old = time.time() - 30 * 86400
            for f in folder.rglob("*-board.*"):
                os.utime(f, (old, old))
            gallery_server.prune(folder)
            self.assertTrue((folder / "kept-board.html").exists())
            self.assertTrue((folder / "picks" / "kept-board.json").exists())
            self.assertFalse((folder / "old-board.html").exists())
            self.assertFalse((folder / "picks" / "old-board.json").exists())
            self.assertTrue((folder / "inputs" / "kept-board.json").exists())
            self.assertFalse((folder / "inputs" / "old-board.json").exists())
            listed = gallery_server.pages(folder)
            self.assertEqual([(p["name"], p["kept"], p["picks"]) for p in listed],
                             [("kept-board.html", True, True)])

    def test_keep_flag_on_the_command_line(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "in.json"
            path.write_text(json.dumps({"query": "q", "mcp": mcp([card(1)])}))
            out = Path(tmp) / "x.html"
            proc = subprocess.run([sys.executable, str(SCRIPTS / "build_gallery.py"), str(path), "--out", str(out),
                                   "--no-serve", "--keep"], capture_output=True, text=True, timeout=60)
            self.assertIn("kept:", proc.stdout)
            self.assertTrue(gallery_server.is_kept(out))

    def test_list_command(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = subprocess.run([sys.executable, str(SCRIPTS / "gallery_server.py"), "list", "--dir", tmp],
                                 capture_output=True, text=True, timeout=30)
            self.assertIn("no gallery pages", out.stdout)


if __name__ == "__main__":
    unittest.main()
