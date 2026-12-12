"""The security pass after #68: each test pins one fix. Run from the repo root:
python3 -m unittest discover -s tests

Uses temporary folders only (a temporary HOME where a build needs the gallery folder). No network.
"""
import json
import os
import re
import signal
import stat
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCRIPTS = ROOT / "skills" / "stock-asset-gallery" / "scripts"
sys.path.insert(0, str(SCRIPTS))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import check_theme_sync  # noqa: E402
import gallery_server  # noqa: E402
from test_offline_build import SIG, build_spec, card, mcp  # noqa: E402


def build_in_home(home, input_path):
    """Build into <home>/.cache/stock-asset-gallery, with no server."""
    env = {**os.environ, "HOME": str(home)}
    return subprocess.run([sys.executable, str(SCRIPTS / "build_gallery.py"), str(input_path), "--no-serve"],
                          capture_output=True, text=True, timeout=60, env=env)


class Requests(unittest.TestCase):
    """A copied request becomes the user's own chat message: no search-result text may reach it."""

    def test_more_like_this_names_the_item_by_link_not_title(self):
        _, page, _ = build_spec({"query": "q", "mcp": mcp([card(1)])})
        self.assertIn("for more like the item ' + it.link", page)
        start = page.index("getElementById('lbMore')")
        handler = page[start:page.index("});", start)]
        self.assertNotIn("it.title", handler)
        self.assertNotIn("it.author", handler)

    def test_values_in_requests_are_flattened(self):
        _, page, _ = build_spec({"query": "q", "mcp": mcp([card(1)])})
        self.assertIn("function clean(v, n)", page)
        self.assertIn("clean(sec.query)", page)
        self.assertIn("clean(sec.heading, 40)", page)


class PageInjection(unittest.TestCase):
    def test_unknown_asset_type_is_refused(self):
        for bad in ("<img src=x onerror=alert(1)>", "videos", ""):
            proc, page, _ = build_spec({"sections": [{"query": "q", "asset_type": bad or None, "mcp": mcp([card(1)])}]})
            if bad:
                self.assertNotEqual(proc.returncode, 0, bad)
                self.assertNotIn("onerror=alert", page)
        proc, _, _ = build_spec({"sections": [{"query": "q", "asset_type": "photos", "mcp": mcp([card(1)])}]})
        self.assertEqual(proc.returncode, 0)

    def test_comment_open_in_a_title_cannot_swallow_the_scripts(self):
        evil = mcp([card(1)])
        evil["view"]["children"][0]["children"][1]["children"][0]["children"][1]["children"][0]["label"] = "<!--<script>x"
        proc, page, items = build_spec({"sections": [{"heading": "<!--<script>", "query": "q", "mcp": evil}]})
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertNotIn("<!--<script>", page)
        self.assertEqual(items[0]["title"], "<!--<script>x")
        self.assertIn('<script type="application/json" id="sections">', page)


class Hosts(unittest.TestCase):
    def test_previews_only_from_envatos_image_host(self):
        spec = {"query": "q", "results": [
            {"title": "tracker", "link": "https://elements.envato.com/a", "img": "https://evil.example/p.png?s=1"},
            {"title": "lookalike", "link": "https://elements.envato.com/b",
             "img": "https://envatousercontent.com.evil.example/p.png?s=1"},
            {"title": "real", "link": "https://elements.envato.com/c", "img": SIG.format("c")}]}
        proc, page, items = build_spec(spec)
        self.assertEqual([i["title"] for i in items], ["real"])
        self.assertIn("2 preview(s) skipped", proc.stdout)
        self.assertNotIn("evil.example", page)

    def test_view_on_envato_only_links_to_envato_items(self):
        spec = {"query": "q", "asset_type": "music", "results": [
            {"title": "phish", "link": "https://evil.example/login"},
            {"title": "real", "link": "https://elements.envato.com/track-X1"}]}
        _, page, items = build_spec(spec)
        self.assertEqual([i["link"] for i in items], ["#", "https://elements.envato.com/track-X1"])
        self.assertNotIn("evil.example", page)

    def test_content_policy_limits_images_to_envato(self):
        csp = dict(gallery_server.SECURITY_HEADERS)["Content-Security-Policy"]
        self.assertIn("img-src https://*.envatousercontent.com data:", csp)


class LocalFiles(unittest.TestCase):
    def test_a_local_image_outside_the_offline_folder_is_refused(self):
        with tempfile.TemporaryDirectory() as tmp:
            secret = Path(tmp) / "secret.png"
            secret.write_bytes(b"\x89PNG\r\n\x1a\nSECRET")
            spec = {"query": "q", "results": [{"title": "s", "link": "https://elements.envato.com/s", "img": str(secret)},
                                              {"title": "f", "link": "https://elements.envato.com/f",
                                               "img": f"file://{secret}"}]}
            proc, page, _ = build_spec(spec)
            self.assertNotEqual(proc.returncode, 0)
            self.assertIn("offline-images", proc.stdout + proc.stderr)
            self.assertNotIn("U0VDUkVU", page)  # base64 of SECRET

    def test_theme_logo_paths_stay_in_their_folder(self):
        for bad in ("../escape/pwn.svg", "/etc/hosts.svg", "~/x.svg", "a/../../b.svg"):
            self.assertFalse(check_theme_sync.safe_rel(bad), bad)
        self.assertTrue(check_theme_sync.safe_rel("assets/mark.svg"))
        with tempfile.TemporaryDirectory() as tmp:
            theme = Path(tmp) / "theme.json"
            theme.write_text(json.dumps({"brand": {"logo": "../x.svg", "logo_dark": "assets/mark-dark.svg"}}))
            self.assertEqual(check_theme_sync.logo_paths(theme), ["assets/mark-dark.svg"])


class CacheFolder(unittest.TestCase):
    def test_files_are_private_and_a_search_never_overwrites_another(self):
        with tempfile.TemporaryDirectory() as home:
            path = Path(home) / "in.json"
            path.write_text(json.dumps({"query": "same words", "mcp": mcp([card(1)])}))
            first = build_in_home(home, path)
            second = build_in_home(home, path)
            cache = Path(home) / ".cache" / "stock-asset-gallery"
            self.assertIn("same-words.html", first.stdout)
            self.assertIn("same-words-2.html", second.stdout)
            rebuild = build_in_home(home, cache / "inputs" / "same-words.json")
            self.assertIn("same-words.html", rebuild.stdout)
            self.assertNotIn("same-words-3", rebuild.stdout)
            self.assertEqual(stat.S_IMODE(cache.stat().st_mode), 0o700)
            self.assertEqual(stat.S_IMODE((cache / "inputs").stat().st_mode), 0o700)
            self.assertEqual(stat.S_IMODE((cache / "same-words.html").stat().st_mode), 0o600)
            self.assertEqual(stat.S_IMODE((cache / "inputs" / "same-words.json").stat().st_mode), 0o600)

    def test_prune_never_follows_a_symlinked_folder(self):
        with tempfile.TemporaryDirectory() as tmp:
            cache, elsewhere = Path(tmp) / "cache", Path(tmp) / "elsewhere"
            cache.mkdir()
            elsewhere.mkdir()
            victim = elsewhere / "important-notes.json"
            victim.write_text("{}")
            old = time.time() - 30 * 86400
            os.utime(victim, (old, old))
            (cache / "picks").symlink_to(elsewhere)
            gallery_server.prune(cache)
            self.assertTrue(victim.exists())

    def test_stop_never_kills_a_process_that_is_not_the_server(self):
        with tempfile.TemporaryDirectory() as tmp:
            sleeper = subprocess.Popen(["sleep", "30"])
            try:
                (Path(tmp) / ".server.json").write_text(json.dumps({"pid": sleeper.pid, "port": 1}))
                self.assertFalse(gallery_server.stop(Path(tmp)))
                time.sleep(0.2)
                self.assertIsNone(sleeper.poll(), "the unrelated process was killed")
                for pid in (-1, 0, 1, os.getpid()):
                    (Path(tmp) / ".server.json").write_text(json.dumps({"pid": pid, "port": 1}))
                    self.assertFalse(gallery_server.stop(Path(tmp)), pid)
            finally:
                sleeper.send_signal(signal.SIGTERM)
                sleeper.wait()

    def test_printed_titles_have_no_control_characters(self):
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / "x.html").write_text("<title>Asset search: a\x1b[31mred\x07</title>")
            out = subprocess.run([sys.executable, str(SCRIPTS / "gallery_server.py"), "list", "--dir", tmp],
                                 capture_output=True, text=True, timeout=30).stdout
            self.assertNotIn("\x1b", out)
            self.assertNotIn("\x07", out)


class Rebuilds(unittest.TestCase):
    def test_rebuilding_a_suffixed_page_keeps_its_name(self):
        with tempfile.TemporaryDirectory() as home:
            path = Path(home) / "in.json"
            path.write_text(json.dumps({"query": "same words", "mcp": mcp([card(1)])}))
            build_in_home(home, path)
            build_in_home(home, path)  # same-words-2
            inputs = Path(home) / ".cache" / "stock-asset-gallery" / "inputs"
            for _ in range(2):
                out = build_in_home(home, inputs / "same-words-2.json").stdout
                self.assertIn("same-words-2.html", out)
                self.assertNotIn("same-words-3", out)


class Links(unittest.TestCase):
    def test_links_are_printed_as_127_0_0_1(self):
        source = (SCRIPTS / "build_gallery.py").read_text() + (SCRIPTS / "gallery_server.py").read_text()
        self.assertNotIn("http://localhost:{port}", source)
        self.assertIn("http://127.0.0.1:{port}", source)


if __name__ == "__main__":
    unittest.main()
