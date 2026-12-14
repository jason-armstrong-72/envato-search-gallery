"""Build a gallery from references/offline-input.json (local placeholder images, no network) and check
the page. Run from the repo root:  python3 -m unittest discover -s tests
"""
import json
import os
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SKILL = ROOT / "skills" / "stock-asset-gallery"
SCRIPTS = SKILL / "scripts"
INPUT = SKILL / "references" / "offline-input.json"

sys.path.insert(0, str(SCRIPTS))
import check_theme_sync  # noqa: E402


def source_dir():
    """Where a build reads the design system from: the live skill if usable, else the bundled copy."""
    live = check_theme_sync.live_dir()
    return live if check_theme_sync.live_usable(live) else check_theme_sync.BUNDLED


def build(out_dir, input_path=INPUT, env=None):
    """Run the builder. `env` adds to or replaces variables of this process's environment."""
    out = Path(out_dir) / "gallery.html"
    proc = subprocess.run(
        [sys.executable, str(SCRIPTS / "build_gallery.py"), str(input_path), "--out", str(out), "--no-serve"],
        capture_output=True, text=True, timeout=60, env={**os.environ, **(env or {})},
    )
    return proc, out


class OfflineBuild(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.proc, cls.out = build(cls.tmp.name)
        cls.spec = json.loads(INPUT.read_text(encoding="utf-8"))
        cls.page = cls.out.read_text(encoding="utf-8") if cls.out.exists() else ""

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def test_builds(self):
        self.assertEqual(self.proc.returncode, 0, self.proc.stdout + self.proc.stderr)
        self.assertIn("open:", self.proc.stdout)

    def test_title_and_query(self):
        query = self.spec["query"]
        self.assertIn(f"<title>Asset search: {query}</title>", self.page)
        self.assertIn(f"&ldquo;{query}&rdquo;", self.page)

    def test_one_card_per_item(self):
        data = re.search(r'<script type="application/json" id="data">(.*?)</script>', self.page, re.S)
        items = json.loads(data.group(1))
        self.assertEqual(len(items), len(self.spec["results"]))
        self.assertEqual([i["title"] for i in items], [r["title"] for r in self.spec["results"]])
        for item in items:
            self.assertTrue(item["src"].startswith("data:image/svg+xml;base64,"))
        self.assertIn(f"<strong>{len(items)}</strong> results", self.page)

    def test_prints_which_source_was_used(self):
        self.assertRegex(self.proc.stdout, r"(?m)^theme: (JA skill at|bundled copy in themes/ja)")


class RemotePreviews(unittest.TestCase):
    """A remote preview is linked, never requested: the builder must not copy it."""

    SIGNED = "https://elements-resized.envatousercontent.com/test/a/b.jpg?w=600&q=85&s=0123abcd"

    def build_with(self, imgs):
        with tempfile.TemporaryDirectory() as tmp:
            spec = {"query": "remote", "results": [
                {"title": f"item {n}", "author": "a", "link": f"https://elements.envato.com/x{n}", "img": img}
                for n, img in enumerate(imgs)]}
            path = Path(tmp) / "in.json"
            path.write_text(json.dumps(spec), encoding="utf-8")
            proc, out = build(tmp, path)
            return proc, (out.read_text(encoding="utf-8") if out.exists() else "")

    def test_signed_url_is_linked_as_it_is(self):
        # the builder has no code that downloads (see test_builder_has_no_code_that_downloads)
        proc, page = self.build_with([self.SIGNED])
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        items = json.loads(re.search(r'id="data">(.*?)</script>', page, re.S).group(1))
        self.assertEqual([i["src"] for i in items], [self.SIGNED])
        self.assertNotIn("skipped", proc.stdout)

    def test_unsigned_or_plain_http_url_is_skipped_with_a_reason(self):
        proc, page = self.build_with([self.SIGNED, "https://elements-resized.envatousercontent.com/test/a/b.jpg?w=600",
                                      "http://elements-resized.envatousercontent.com/test/a/b.jpg?s=1"])
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertIn("2 preview(s) skipped", proc.stdout)
        self.assertIn("no signature", proc.stdout)
        self.assertIn("must be an https URL", proc.stdout)
        self.assertIn("<strong>1</strong> results", page)

    def test_builder_has_no_code_that_downloads(self):
        source = (SCRIPTS / "build_gallery.py").read_text(encoding="utf-8")
        for name in ("urllib.request", "urlopen", "http.client", "socket"):
            self.assertNotIn(name, source)

    def test_images_send_no_referrer(self):
        _, page = self.build_with([self.SIGNED])
        self.assertIn("img.referrerPolicy = 'no-referrer'", page)
        self.assertIn('<img id="lbImg" alt="" referrerpolicy="no-referrer">', page)


def build_spec(spec):
    """Build a page from an input object. Returns (process, page text, the page's items)."""
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "in.json"
        path.write_text(json.dumps(spec), encoding="utf-8")
        proc, out = build(tmp, path)
        page = out.read_text(encoding="utf-8") if out.exists() else ""
    m = re.search(r'id="data">(.*?)</script>', page, re.S)
    return proc, page, (json.loads(m.group(1)) if m else [])


SIG = "https://elements-resized.envatousercontent.com/test/{}.jpg?w=600&s=0123abcd"


def card(n, prefix="item"):
    return {"type": "Card", "children": [
        {"type": "Image", "src": SIG.format(f"{prefix}{n}"), "alt": f"{prefix} {n}"},
        {"type": "CardContent", "children": [
            {"type": "Button", "label": f"{prefix} {n}", "onClick": {"action": "openLink",
             "url": f"https://elements.envato.com/{prefix}-{n}?utm_campaign=envato_mcp"}},
            {"type": "Text", "content": f"by author{n}"}]}]}


def audio_row(n):
    return {"type": "Row", "children": [
        {"type": "Text", "content": f"{n}."},
        {"type": "Button", "label": f"track {n}", "onClick": {"action": "openLink",
         "url": f"https://elements.envato.com/track-{n}?utm_campaign=envato_mcp"}},
        {"type": "Text", "content": f"\u2014 by composer{n}"}]}


def mcp(children, count_text="results"):
    return {"$prefab": {"version": "0.2"}, "view": {"type": "Div", "children": [{"type": "Column", "children": [
        {"type": "Text", "content": count_text}, {"type": "Grid", "children": children}]}]}}


class McpOutput(unittest.TestCase):
    """The builder reads the search tool's raw output, so the agent copies nothing by hand."""

    def test_cards_are_read_whole(self):
        proc, page, items = build_spec({"query": "q", "asset_type": "photos", "mcp": mcp([card(1), card(2)])})
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertEqual([i["title"] for i in items], ["item 1", "item 2"])
        self.assertEqual(items[0]["author"], "author1")
        self.assertEqual(items[0]["src"], SIG.format("item1"))
        self.assertEqual(items[0]["link"], "https://elements.envato.com/item-1?utm_campaign=envato_mcp")

    def test_audio_rows_have_no_preview(self):
        proc, page, items = build_spec({"query": "q", "asset_type": "music", "mcp": [mcp([audio_row(1)]), mcp([audio_row(2)])]})
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertEqual([(i["title"], i["author"], i["kind"], i["src"]) for i in items],
                         [("track 1", "composer1", "row", ""), ("track 2", "composer2", "row", "")])
        self.assertIn('<tbody data-rows="0">', page)
        self.assertNotIn('data-grid="0"', page)
        self.assertIn("0 images, 2 list rows", proc.stdout)

    def test_mcp_and_results_add_up(self):
        spec = {"query": "q", "asset_type": "photos", "mcp": mcp([card(1)]),
                "results": [{"title": "by hand", "link": "https://elements.envato.com/x", "img": SIG.format("x")}]}
        _, _, items = build_spec(spec)
        self.assertEqual([i["title"] for i in items], ["by hand", "item 1"])


class MetaLine(unittest.TestCase):
    def test_statements_are_separated(self):
        # issue 50: "sorted by popular" and "filters: ..." must not run together on a wide screen
        _, page, _ = build_spec({"query": "q", "filters": {"orientation": "landscape"}, "mcp": mcp([card(1)])})
        line = re.search(r'<div class="ds-row t-label ds-muted">(.*?)</div>', page, re.S).group(1)
        self.assertEqual(line.count('<span aria-hidden="true">&middot;</span>'), 2)
        self.assertRegex(line, r"popular</strong></span>\s*<span aria-hidden=\"true\">&middot;</span>\s*<span>filters:")


class AssetTypes(unittest.TestCase):
    def test_preview_shape_follows_the_type(self):
        for asset_type, ratio in (("photos", "photo"), ("stock-video", "wide"), ("video-templates", "wide"),
                                  ("fonts", "cover"), ("wordpress", "cover")):
            _, _, items = build_spec({"query": "q", "asset_type": asset_type, "mcp": mcp([card(1)])})
            self.assertEqual(items[0]["ratio"], ratio, asset_type)
            self.assertEqual(items[0]["kind"], "card", asset_type)

    def test_3d_is_not_a_search_type(self):
        self.assertNotIn("3d", json.load(open(Path(__file__).parent.parent / "skills/stock-asset-gallery/references/filters.json")))
        skill = (Path(__file__).parent.parent / "skills/stock-asset-gallery/SKILL.md").read_text()
        self.assertIn("model files (OBJ, GLB", skill)

    def test_an_old_gallery_with_3d_items_still_builds(self):
        proc, page, items = build_spec({"query": "q", "asset_type": "3d", "mcp": mcp([card(1)])})
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(items[0]["kind"], "card")
        self.assertIn("3D", page)

    def test_an_item_with_no_preview_is_a_row(self):
        spec = {"query": "q", "asset_type": "graphics", "results": [
            {"title": "no image", "link": "https://elements.envato.com/a"}]}
        _, page, items = build_spec(spec)
        self.assertEqual(items[0]["kind"], "row")
        self.assertIn("Listen on Envato", page)


class Board(unittest.TestCase):
    SPEC = {"title": "Launch kit", "brief": "A calm pharmacy launch.", "sections": [
        {"heading": "Hero photo", "query": "pharmacist", "asset_type": "photos", "mcp": mcp([card(1), card(2)])},
        {"heading": "Footage", "query": "pills", "asset_type": "stock-video", "mcp": mcp([card(3, "clip")])},
        {"heading": "Track", "query": "calm", "asset_type": "music", "sort": "relevance", "mcp": mcp([audio_row(1)])},
    ]}

    def test_one_section_each_with_heading_and_items(self):
        proc, page, items = build_spec(self.SPEC)
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertIn("<title>Asset search: Launch kit</title>", page)
        self.assertIn("<p>A calm pharmacy launch.</p>", page)
        for heading in ("Hero photo", "Footage", "Track"):
            self.assertIn(f"<h2>{heading}</h2>", page)
        self.assertEqual([i["s"] for i in items], [0, 0, 1, 2])
        self.assertIn('<div class="ds-media-grid" data-grid="1">', page)
        self.assertIn('<tbody data-rows="2">', page)
        self.assertIn("<strong>4</strong> results in <strong>3</strong> sections", page)
        self.assertNotIn("Filters available for", page)

    def test_a_repeat_shows_once(self):
        spec = {"sections": [{"query": "a", "mcp": mcp([card(1)])}, {"query": "b", "mcp": mcp([card(1), card(2)])}]}
        proc, _, items = build_spec(spec)
        self.assertEqual([i["title"] for i in items], ["item 1", "item 2"])
        self.assertIn("1 result(s) already on the page", proc.stdout)

    def test_at_most_sixty_results(self):
        spec = {"sections": [{"query": "a", "mcp": [mcp([card(n) for n in range(k, k + 20)]) for k in (0, 20, 40, 60)]}]}
        proc, _, items = build_spec(spec)
        self.assertEqual(len(items), 60)
        self.assertIn("dropped 20", proc.stdout)


class Links(unittest.TestCase):
    def test_only_https_links_reach_the_page(self):
        spec = {"query": "q", "asset_type": "music", "results": [
            {"title": "bad", "link": "javascript:alert(1)"}, {"title": "data", "link": "data:text/html,x"},
            {"title": "good", "link": "https://elements.envato.com/a"}]}
        _, page, items = build_spec(spec)
        self.assertEqual([i["link"] for i in items], ["#", "#", "https://elements.envato.com/a"])
        self.assertNotIn("javascript:alert", page)


class LightboxSkipsFailedPreviews(unittest.TestCase):
    def test_page_marks_and_skips_failures(self):
        _, page, _ = build_spec({"query": "q", "mcp": mcp([card(1)])})
        self.assertIn("failed[i] = true", page)
        self.assertIn("if (!failed[views[from]]) return from;", page)


class ExampleInput(unittest.TestCase):
    def test_example_placeholder_url_is_legal(self):
        # the example's signature is a placeholder, so its preview will not load, but its URL must be legal
        example = SKILL / "references" / "example-input.json"
        data = json.loads(example.read_text(encoding="utf-8"))
        for item in data["results"]:
            self.assertNotRegex(item["img"], r"[\s<>]", "placeholder URL must be a legal URL")


if __name__ == "__main__":
    unittest.main()
