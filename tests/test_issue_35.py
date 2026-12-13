"""Issue 35: the page is the JA design system and nothing else. Run from the repo root:
python3 -m unittest discover -s tests

The tests pass whether $JA_SKILL points at a real skill or at a missing folder (the bundled copy is then
used), and they never use the network.
"""
import html
import json
import re
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SKILL = ROOT / "skills" / "stock-asset-gallery"
sys.path.insert(0, str(SKILL / "scripts"))
sys.path.insert(0, str(ROOT / "tests"))
import check_theme_sync  # noqa: E402
from test_offline_build import build, source_dir  # noqa: E402


class BuiltPage(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        proc, out = build(cls.tmp.name)
        assert proc.returncode == 0, proc.stdout + proc.stderr
        cls.page = out.read_text(encoding="utf-8")
        cls.src = source_dir()
        cls.tokens = (cls.src / "tokens.css").read_text(encoding="utf-8")
        cls.components = (cls.src / "components.css").read_text(encoding="utf-8")

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def test_inlines_tokens_then_components_verbatim(self):
        self.assertIn(self.tokens, self.page)
        self.assertIn(self.components, self.page)
        self.assertLess(self.page.index(self.tokens), self.page.index(self.components))

    # The page's own rules beyond the recipe's body rules, as the builder writes them (a selector that a
    # media query repeats is listed once for each time it is written). Each one is something JA cannot
    # express, and each is written in its variables only: add one here only with a comment in PAGE_CSS
    # saying why.
    OWN_RULES = [
        "body", "h1, h2, h3, h4, p", "[hidden]", ":root", "html", ".vh", ".ico", ".ico *", "body.no-scroll",
        ".mob-only", '.ds-media-thumb img[data-ratio="wide"]', '.ds-media-thumb img[data-ratio="cover"]',
        ".ds-media-thumb, .frame-host", "body[data-frame] .ds-media-thumb img[data-ratio]", ".frame",
        ".frame.is-wide", ".frame.is-tall", ".shell.ds-page", ".t-h2", ".pagehead", ".pagehead .ds-stack",
        ".brief-line", ".layout", ".rail", "body.has-dock .rail", ".rail-block", ".rail-nav",
        ".rail-link.ds-nav-link", ".rail-link.ds-nav-link.is-current", ".rail-name", ".rail-meta",
        ".rail-count, .rail-picks, .chip-count, .chip-picks", ".rail-count", ".rail-picks, .chip-picks",
        ".dot", ".crop-seg.is-grid", ".crop-seg.is-grid button", ".switch-row", ".rail-filters",
        ".filter-body, .filter-group", ".filter-group", ".board-sec", ".board-sec + .board-sec", ".sec-head",
        ".sec-head .ds-stack", ".sec-head > .ds-row", ".next-btn.ds-btn-ghost", ".ds-media-grid", ".thumb-wrap",
        ".ds-media-card:has(.ds-media-thumb:focus-visible)", ".ds-media-thumb:focus-visible",
        ".ds-media-card.is-picked", ".badge", ".is-picked .badge", ".ds-media-card figcaption", ".title-row",
        ".title-row .ds-media-title", ".ext.ds-icon-btn", ".pick-strip.ds-btn-ghost",
        ".pick-strip.ds-btn-ghost:focus-visible", ".pick-strip.ds-btn-ghost:hover",
        '.pick-strip.ds-btn-ghost[aria-pressed="true"]:hover',
        '.pick-strip.ds-btn-ghost[aria-pressed="true"]', ".audio-list", ".audio-row",
        ".audio-row + .audio-row", ".audio-row.is-picked", ".note-tile", ".audio-title, .audio-author",
        ".listen.ds-btn-ghost", ".pick-chip.ds-chip.is-action",
        ".pick-chip.ds-chip.is-action.is-selected, .pick-chip.ds-chip.is-action.is-selected:is(:hover, :focus-visible)",
        ".page-foot", ".dock", ".dock.is-hidden", ".dock", ".dock.is-hidden", ".dock-count", ".dock-strip",
        ".dock-group", ".dock-group + .dock-group", ".dock-group-label", ".dock-thumb",
        ".dock-thumb > button:first-child", ".dock-thumb > button:first-child img",
        ".dock-thumb > button:first-child:focus-visible", ".dock-x", ".dock-x .ico",
        ".dock-thumb:hover .dock-x, .dock-thumb:focus-within .dock-x", ".dock-x:focus-visible", ".dock-x",
        ".dock-actions", ".dock-actions .ds-btn-ghost", ".dock-actions .clear-btn",
        ".dock-actions .ds-status", ".dock-actions .ds-btn, .sheet-actions .ds-btn, .lb-actions .ds-btn",
        ".more-btn.ds-icon-btn", ".toasts", "body.has-dock .toasts.page-host", ".toasts .ds-toast",
        ".ds-toast.is-rich", ".ds-toast .toast-body", ".toast-code, .ds-toast code.inline", ".toast-code",
        ".ds-toast code.inline", ".overlay-host", "#lb, #cmp", ".ov-head", ".ov-head .ds-row",
        ".ov-close.ds-icon-btn", ".lb-stage", ".lb-stage > .ds-icon-btn", ".lb-stage > .ds-lightbox-prev",
        ".lb-stage > .ds-lightbox-next", ".lb-img", "#lb .ds-lightbox-figure", "#lb .ds-lightbox-figure img",
        "#lb .ds-lightbox-figure figcaption", ".lb-actions", ".lb-actions .ds-btn-ghost",
        '.lb-pick[aria-pressed="true"]', ".cmp-grid", ".cmp-col", ".cmp-thumb", ".cmp-thumb img",
        ".cmp-col .ds-media-title", ".cmp-col .ds-btn-ghost", ".cmp-note", ".cmp-dots", ".cmp-dots button",
        ".cmp-dots button::before", '.cmp-dots button[aria-current="true"]::before',
        ".cmp-dots button:focus-visible", ".sheet.ds-modal", ".sheet-actions",
        ".sheet-actions .ds-btn, .sheet-actions .ds-btn-ghost", ".chipbar", ":root", ".desk-only",
        ".mob-only", ".more-btn.mob-only", ".brief-line", ".shell.ds-page", ".pagehead", ".layout", ".rail",
        ".chipbar", ".chipbar-in", ".chipbar-in::-webkit-scrollbar", ".chipbar .ds-chip", ".chipbar .sep",
        ".chip-count", ".board-sec", ".board-sec + .board-sec", ".sec-head", ".next-btn .hint",
        ".ds-media-grid", ".ds-media-card", ".ds-media-card .ds-media-title", ".ds-media-card figcaption",
        ".ds-media-card .ds-media-meta", ".pick-strip.ds-btn-ghost", ".audio-row", ".note-tile",
        ".audio-title", ".audio-author", ".listen.ds-btn-ghost", ".pick-chip.ds-chip.is-action", ".dock",
        ".dock.is-hidden", ".dock-count, .dock-group-label", ".dock-strip", ".dock-group",
        ".dock-group + .dock-group", ".dock-thumb", ".dock-actions", ".toasts",
        "body.has-dock .toasts.page-host", ".overlay-host", ".ov-head", ".ov-head > .ds-row",
        ".ov-head > :first-child", ".ov-head .ov-close", ".ov-head .crop-wrap",
        ".ov-head .crop-wrap .ds-segmented", ".lb-stage", ".lb-stage > .ds-icon-btn", ".keys-hint",
        ".cmp-note", ".cmp-grid", ".cmp-grid::-webkit-scrollbar", ".cmp-col", ".cmp-dots",
        ".sheet-bd.ds-backdrop", ".sheet.ds-modal",
    ]
    # A media query condition cannot hold a variable, so the phone breakpoint is the one literal size.
    MEDIA = [
        "@media (hover: hover)", "@media (max-width: 809px)", "@media (pointer: coarse)",
        "@media (prefers-reduced-motion: no-preference)",
    ]

    def test_no_css_of_its_own_beyond_the_recipe_and_the_justified_rules(self):
        blocks = re.findall(r"<style>(.*?)</style>", self.page, re.S)
        self.assertEqual(len(blocks), 1)
        own = blocks[0].replace(self.tokens, "").replace(self.components, "")
        own = re.sub(r"/\*.*?\*/", "", own, flags=re.S)
        medias = re.findall(r"(@media[^{]*)\{", own)
        self.assertEqual(sorted(set(m.strip() for m in medias)), sorted(self.MEDIA))
        own = re.sub(r"@media[^{]*\{", "", own)  # the conditions are checked above; their rules are checked below
        selectors = sorted(s.strip() for s in re.findall(r"([^{}]+)\{", own))
        self.assertEqual(selectors, sorted(self.OWN_RULES))
        self.assertNotRegex(own, r"#[0-9a-fA-F]{3,8}\b", "no literal colour")
        self.assertNotRegex(own, r"\d\s*(px|em|rem)\b", "no literal size")
        self.assertNotRegex(own, r"font-family:[ \t]*(?!var\(|[ \t])\S", "no literal font")
        self.assertNotIn("rgba(", own)
        for gone in ("gallery-muted", "btn-arrow", "lb-bg", "-on-dark", "themebar", "data-open", "@font-face"):
            self.assertNotIn(gone, self.page.replace(self.tokens, "").replace(self.components, ""))

    def test_uses_the_media_and_lightbox_components(self):
        self.assertIn('<div class="ds-media-grid" data-grid="0">', self.page)
        self.assertIn("'ds-media-card'", self.page)
        self.assertIn("'ds-media-thumb'", self.page)
        self.assertIn('class="ds-lightbox" id="lb"', self.page)
        self.assertIn("ds-lightbox-figure", self.page)
        self.assertIn("classList.add('is-open')", self.page)
        self.assertIn('class="ds-theme-switch"', self.page)
        self.assertIn('<div class="ds-page is-app shell" id="app">', self.page)

    def test_links_the_fonts_from_theme_json(self):
        theme = json.loads((self.src / "theme.json").read_text(encoding="utf-8"))
        urls = {f["css_url"] for k, f in theme["fonts"].items() if k in ("heading", "body", "sans", "mono")}
        self.assertTrue({"body", "mono"} <= set(theme["fonts"]) or {"sans", "mono"} <= set(theme["fonts"]))
        for url in urls:
            self.assertIn(f'<link rel="stylesheet" href="{html.escape(url, quote=True)}">', self.page)
        self.assertEqual(self.page.count('<link rel="stylesheet"'), len(urls))

    def test_brand_logo_follows_the_theme(self):
        # a theme with a logo shows it, light and dark; JA Brand has none, so its page shows no mark
        brand = json.loads((self.src / "theme.json").read_text(encoding="utf-8")).get("brand") or {}
        if brand.get("logo"):
            self.assertIn('class="ds-brand-light"', self.page)
            if brand.get("logo_dark"):
                self.assertIn('class="ds-brand-dark"', self.page)
        else:
            self.assertNotIn('class="ds-brand-light"', self.page)

    def test_bundled_copy_follows_its_own_theme_for_the_logo(self):
        with tempfile.TemporaryDirectory() as tmp:
            proc, out = build(tmp, env={"JA_SKILL": str(Path(tmp) / "no-such-skill")})
            page = out.read_text(encoding="utf-8")
            theme = json.loads((check_theme_sync.BUNDLED / "theme.json").read_text(encoding="utf-8"))
            self.assertEqual('class="ds-brand-light"' in page, bool((theme.get("brand") or {}).get("logo")))


class Fallback(unittest.TestCase):
    def test_missing_skill_folder_uses_the_bundled_copy(self):
        with tempfile.TemporaryDirectory() as tmp:
            proc, out = build(tmp, env={"JA_SKILL": str(Path(tmp) / "no-such-skill")})
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
            self.assertIn("theme: bundled copy in themes/ja", proc.stdout)
            page = out.read_text(encoding="utf-8")
            bundled = check_theme_sync.BUNDLED
            self.assertIn((bundled / "tokens.css").read_text(encoding="utf-8"), page)
            self.assertIn((bundled / "components.css").read_text(encoding="utf-8"), page)

    def test_folder_missing_one_css_file_uses_the_bundled_copy(self):
        with tempfile.TemporaryDirectory() as tmp:
            live = Path(tmp) / "skill"
            live.mkdir()
            (live / "tokens.css").write_text(":root{--x:1}")
            proc, out = build(tmp, env={"JA_SKILL": str(live)})
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
            self.assertIn("theme: bundled copy in themes/ja", proc.stdout)
            self.assertNotIn("--x:1", out.read_text(encoding="utf-8"))

    def test_a_usable_skill_folder_is_used(self):
        with tempfile.TemporaryDirectory() as tmp:
            live = Path(tmp) / "skill"
            live.mkdir()
            (live / "tokens.css").write_text(":root{--marker-tokens:1}")
            (live / "components.css").write_text(".marker-components{color:var(--ink)}")
            proc, out = build(tmp, env={"JA_SKILL": str(live)})
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
            self.assertIn("theme: JA skill at", proc.stdout)
            page = out.read_text(encoding="utf-8")
            self.assertIn(":root{--marker-tokens:1}", page)
            self.assertIn(".marker-components{color:var(--ink)}", page)
            # no theme.json in that folder: fonts and the brand come from the bundled copy
            bundled = json.loads((check_theme_sync.BUNDLED / "theme.json").read_text(encoding="utf-8"))
            urls = {f["css_url"] for k, f in (bundled.get("fonts") or {}).items()
                    if k in ("heading", "body", "sans", "mono") and f.get("css_url")}
            self.assertEqual(page.count('<link rel="stylesheet"'), len(urls))
            self.assertEqual('class="ds-brand-light"' in page, bool((bundled.get("brand") or {}).get("logo")))


class BundledCopy(unittest.TestCase):
    def test_bundled_copy_is_in_step_with_the_installed_skill(self):
        # Issue 51: a JA release that leaves the bundled fallback behind fails here, so nobody has
        # to remember to look. Skipped when the JA Brand skill is not installed on this machine.
        live = check_theme_sync.live_dir()
        if not check_theme_sync.live_usable(live):
            self.skipTest(f"no JA skill at {live}")
        behind = check_theme_sync.differences(live)
        self.assertEqual(behind, [], "the bundled JA copy is behind the installed skill: run "
                         "python3 skills/stock-asset-gallery/scripts/check_theme_sync.py --update and commit")

    def test_bundled_copy_has_what_the_build_needs(self):
        b = check_theme_sync.BUNDLED
        rels = ["tokens.css", "components.css", "GENERATED", "theme.json"]
        rels += check_theme_sync.logo_paths(b / "theme.json")  # JA Brand names none
        for rel in rels:
            self.assertTrue((b / rel).is_file(), rel)

    def test_old_own_values_are_gone(self):
        self.assertEqual(sorted(p.name for p in (SKILL / "themes").iterdir()), ["ja"])
        self.assertFalse((SKILL / "fonts").exists())


if __name__ == "__main__":
    unittest.main()
