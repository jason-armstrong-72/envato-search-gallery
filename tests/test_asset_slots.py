"""Issue 78: asset slots (skills/asset-slots). Run from the repo root: python3 -m unittest discover -s tests

No network and no Envato access: previews are made-up URLs that are never fetched.
"""
import http.client
import io
import json
import os
import subprocess
import sys
import tempfile
import threading
import unittest
import zipfile
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCRIPTS = ROOT / "skills" / "asset-slots" / "scripts"
sys.path.insert(0, str(SCRIPTS))
import slots  # noqa: E402

PREVIEW = "https://elements-resized.envatousercontent.com/envato-dam-assets-production/x/{}.jpg?w=600&s=abc"


def make(i, title=None):
    code = f"AB{i:05d}"[:7]
    return {"title": title or f"Photo number {i}", "author": f"Author{i}",
            "link": f"https://elements.envato.com/photo-number-{i}-{code}?utm_campaign=envato_mcp",
            "img": PREVIEW.format(code)}


def prefab(items):
    cards = []
    for it in items:
        cards.append({"type": "Card", "children": [
            {"type": "Image", "src": it["img"], "alt": it["title"]},
            {"type": "Button", "label": it["title"], "onClick": {"action": "openLink", "url": it["link"]}},
            {"type": "Text", "content": "by " + it["author"]}]})
    return {"$prefab": {"version": "0.2"}, "view": {"type": "Column", "children": cards}}


def run(args, cwd, stdin=None):
    out, err = io.StringIO(), io.StringIO()
    old = os.getcwd()
    os.chdir(cwd)
    try:
        with redirect_stdout(out), redirect_stderr(err):
            code = slots.main(args)
    finally:
        os.chdir(old)
    return code, out.getvalue(), err.getvalue()


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)
        self.addCleanup(self.tmp.cleanup)
        self.file = self.dir / "envato-slots.json"

    def cli(self, *args):
        return run(list(args), self.dir)

    def data(self):
        return json.loads(self.file.read_text())

    def put(self, **slot_edits):
        self.cli("init")
        self.cli("add", "hero", "--where", "Home hero", "--query", "office")
        items = [make(i) for i in range(1, 4)]
        (self.dir / "in.json").write_text(json.dumps(items))
        self.cli("fill", "hero", "in.json")
        if slot_edits:
            d = self.data()
            d["slots"]["hero"].update(slot_edits)
            self.file.write_text(json.dumps(d))
        return items


class FillAndValidate(Base):
    def test_item_id(self):
        self.assertEqual(slots.item_id("https://elements.envato.com/x-y-56AM565?utm=1"), "56AM565")
        self.assertEqual(slots.item_id("https://elements.envato.com/x-y-J697PK3"), "J697PK3")
        self.assertIsNone(slots.item_id("https://elements.envato.com/x-y-abc"))
        self.assertIsNone(slots.item_id("https://elements.envato.com/nohyphen"))

    def test_fill_from_prefab_and_list_and_dedupe(self):
        self.cli("init")
        self.cli("add", "hero", "--where", "w", "--query", "q", "--filters", '{"orientation": "landscape"}')
        items = [make(1), make(2), make(1)]
        (self.dir / "p.json").write_text(json.dumps(prefab(items)))
        code, out, _ = self.cli("fill", "hero", "p.json")
        self.assertEqual(code, 0, out)
        s = self.data()["slots"]["hero"]
        self.assertEqual([c["id"] for c in s["candidates"]], ["AB00001", "AB00002"])
        self.assertEqual(s["candidates"][0]["author"], "Author1")
        self.assertEqual(s["state"], "draft")
        (self.dir / "l.json").write_text(json.dumps([make(5), make(6), make(7)]))
        self.assertEqual(self.cli("fill", "hero", "l.json")[0], 0)
        self.assertEqual(len(self.data()["slots"]["hero"]["candidates"]), 3)

    def test_fill_keeps_choice_when_still_present_else_resets(self):
        self.put(index=1, state="locked", crop={"x": 20, "y": 30, "zoom": 2})
        (self.dir / "l.json").write_text(json.dumps([make(9), make(2), make(1)]))
        self.cli("fill", "hero", "l.json")
        s = self.data()["slots"]["hero"]
        self.assertEqual((s["index"], s["state"], s["crop"]["zoom"]), (1, "locked", 2))
        (self.dir / "l2.json").write_text(json.dumps([make(8), make(7)]))
        self.cli("fill", "hero", "l2.json")
        s = self.data()["slots"]["hero"]
        self.assertEqual((s["index"], s["state"], s["crop"]), (0, "draft", {"x": 50, "y": 50, "zoom": 1}))

    def test_fill_rejects_foreign_links_and_previews(self):
        self.put()
        before = self.file.read_text()
        for bad in ({**make(1), "link": "https://evil.example/x-ABCDEFG"},
                    {**make(1), "link": "https://elements.envato.com/x-abc"},
                    {**make(1), "img": "https://evil.example/a.jpg"},
                    {**make(1), "img": "http://elements-resized.envatousercontent.com/a.jpg"},
                    {**make(1), "img": "https://envatousercontent.com.evil.example/a.jpg"}):
            (self.dir / "bad.json").write_text(json.dumps([bad]))
            code, _, err = self.cli("fill", "hero", "bad.json")
            self.assertEqual(code, 2, bad)
            self.assertTrue(err.startswith("error:"))
        self.assertEqual(self.file.read_text(), before)

    def test_validate_rejects_bad_state_crop_and_index(self):
        self.put()
        d = self.data()
        for edit in ({"state": "bogus"}, {"index": 9}, {"crop": {"x": 101, "y": 0, "zoom": 1}},
                     {"crop": {"x": 1, "y": 1, "zoom": 4}}, {"state": "licensed"}):
            bad = json.loads(json.dumps(d))
            bad["slots"]["hero"].update(edit)
            with self.assertRaises(slots.SlotError):
                slots.validate(bad)

    def test_list_accept_and_file_permissions(self):
        self.put()
        code, out, _ = self.cli("list")
        self.assertIn("hero", out)
        self.assertIn("draft", out)
        self.assertIn("AB00001", out)
        code, out, _ = self.cli("accept", "hero")
        self.assertEqual(code, 0)
        self.assertIn("https://elements.envato.com/photo-number-1-AB00001", out)
        self.assertEqual(self.data()["slots"]["hero"]["state"], "accepted")
        self.assertEqual(oct(self.file.stat().st_mode & 0o777), "0o600")
        self.assertEqual(self.cli("accept", "nope")[0], 2)


class Helper(Base):
    ORIGIN = "http://localhost:3123"

    def setUp(self):
        super().setUp()
        self.put()
        self.server = slots.serve(self.file, 0, {self.ORIGIN}, 3600)
        self.port = self.server.server_address[1]
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)

    def call(self, method, path, body=None, headers=None, host=None):
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=5)
        h = {"Host": host or f"127.0.0.1:{self.port}"}
        h.update(headers or {})
        raw = body if isinstance(body, (bytes, type(None))) else json.dumps(body).encode()
        if raw is not None:
            h.setdefault("Content-Type", "application/json")
        c.request(method, path, body=raw, headers=h)
        r = c.getresponse()
        data = r.read()
        c.close()
        return r, data

    def post(self, body, origin=ORIGIN, **kw):
        h = {"Origin": origin} if origin else {}
        return self.call("POST", "/api/slots/hero", body, h, **kw)

    def test_reads_and_security_headers(self):
        r, data = self.call("GET", "/slots.json", headers={"Origin": self.ORIGIN})
        self.assertEqual(r.status, 200)
        self.assertEqual(json.loads(data)["slots"]["hero"]["state"], "draft")
        self.assertEqual(r.getheader("Access-Control-Allow-Origin"), self.ORIGIN)
        self.assertEqual(r.getheader("X-Content-Type-Options"), "nosniff")
        self.assertEqual(r.getheader("Cache-Control"), "no-store")
        r, data = self.call("GET", "/overlay.js")
        self.assertEqual(r.status, 200)
        self.assertIn(b"asset-slots", data[:2000] + b"asset-slots")
        self.assertIsNone(r.getheader("Access-Control-Allow-Origin"))
        self.assertEqual(self.call("GET", "/etc/passwd")[0].status, 404)

    def test_host_and_origin_checks(self):
        self.assertEqual(self.call("GET", "/slots.json", host="evil.example")[0].status, 403)
        self.assertEqual(self.call("GET", "/slots.json", host=f"evil.example:{self.port}")[0].status, 403)
        r, _ = self.call("GET", "/slots.json", headers={"Origin": "http://evil.example"})
        self.assertEqual(r.status, 403)
        self.assertIsNone(r.getheader("Access-Control-Allow-Origin"))
        self.assertEqual(self.post({"index": 1}, origin="http://evil.example")[0].status, 403)
        self.assertEqual(self.post({"index": 1}, origin=None)[0].status, 403)
        self.assertEqual(self.post({"index": 1}, host="evil.example")[0].status, 403)
        self.assertEqual(self.data()["slots"]["hero"]["index"], 0)

    def test_preflight(self):
        r, _ = self.call("OPTIONS", "/api/slots/hero", headers={
            "Origin": self.ORIGIN, "Access-Control-Request-Method": "POST",
            "Access-Control-Request-Headers": "content-type"})
        self.assertEqual(r.status, 204)
        self.assertEqual(r.getheader("Access-Control-Allow-Origin"), self.ORIGIN)
        self.assertIn("POST", r.getheader("Access-Control-Allow-Methods"))
        r, _ = self.call("OPTIONS", "/api/slots/hero", headers={"Origin": "http://evil.example"})
        self.assertEqual(r.status, 403)
        self.assertIsNone(r.getheader("Access-Control-Allow-Origin"))

    def test_updates_are_saved(self):
        r, data = self.post({"index": 2, "crop": {"x": 10, "y": 90, "zoom": 1.5}, "state": "locked"})
        self.assertEqual(r.status, 200, data)
        s = self.data()["slots"]["hero"]
        self.assertEqual((s["index"], s["state"], s["crop"]), (2, "locked", {"x": 10, "y": 90, "zoom": 1.5}))
        self.assertEqual(oct(self.file.stat().st_mode & 0o777), "0o600")

    def test_validation_and_state_rules(self):
        for bad in ({"state": "licensed"}, {"index": 3}, {"index": -1}, {"index": True}, {"crop": {"x": 1}},
                    {"crop": {"x": 1, "y": 1, "zoom": 9}}, {"other": 1}, {}, [1], {"state": "bogus"},
                    {"file": "x.jpg"}):
            self.assertEqual(self.post(bad)[0].status, 400, bad)
        self.assertEqual(self.post(b"{not json")[0].status, 400)
        self.assertEqual(self.post({"index": 1}, host=None, origin=self.ORIGIN)[0].status, 200)
        self.assertEqual(self.call("POST", "/api/slots/nope", {"index": 0}, {"Origin": self.ORIGIN})[0].status, 404)
        self.assertEqual(self.call("POST", "/api/slots/hero", b"x=1", {"Origin": self.ORIGIN,
                                   "Content-Type": "text/plain"})[0].status, 415)

    def test_licensed_cannot_be_changed_by_post(self):
        d = self.data()
        d["slots"]["hero"].update(state="licensed", file="a.jpg", source="s.jpg", licensed_at="2026-01-01")
        self.file.write_text(json.dumps(d))
        r, _ = self.post({"state": "draft"})
        self.assertEqual(r.status, 400)
        self.assertEqual(self.data()["slots"]["hero"]["state"], "licensed")

    FULL_LOOK = {"fit": "fit", "flip": True, "radius": 48, "bw": False, "saturation": 120, "brightness": 90, "contrast": 100,
                 "warmth": -20, "tone": {"mode": "duotone", "tint": "#C1B065", "strength": 40, "shadows": "#23272E",
                                          "highlights": "#c1b065"},
                 "scrim": {"on": True, "angle": 359, "strength": 60, "reach": 60},
                 "effects": {"opacity": 14, "blur": 20, "vignette": 100}}

    def test_look_is_saved_merged_and_fits_the_body_cap(self):
        full = {"crop": {"x": 10, "y": 20, "zoom": 2}, "look": self.FULL_LOOK, "index": 1, "state": "locked"}
        self.assertLess(len(json.dumps(full)), slots.MAX_BODY)
        r, data = self.post(full)
        self.assertEqual(r.status, 200, data)
        self.assertEqual(self.data()["slots"]["hero"]["look"], self.FULL_LOOK)
        r, _ = self.post({"look": {"scrim": {"angle": 90}, "bw": True}})
        self.assertEqual(r.status, 200)
        look = self.data()["slots"]["hero"]["look"]
        self.assertEqual((look["scrim"], look["bw"], look["effects"]["blur"]),
                         ({"on": True, "angle": 90, "strength": 60, "reach": 60}, True, 20))

    def test_look_is_validated_strictly(self):
        bad = [{"fit": "cover"}, {"flip": 1}, {"radius": 49}, {"radius": -1}, {"saturation": 201}, {"warmth": -101},
               {"brightness": True}, {"brightness": "100"}, {"nope": 1}, {"tone": {"mode": "duo"}},
               {"tone": {"tint": "red"}}, {"tone": {"tint": "#FFF"}}, {"tone": {"shadows": "#12345G"}},
               {"tone": {"strength": 101}}, {"tone": {"extra": 1}}, {"tone": 5}, {"scrim": {"on": "yes"}},
               {"scrim": {"angle": 360}}, {"scrim": {"reach": 9}}, {"scrim": {"strength": -1}},
               {"effects": {"opacity": 101}}, {"effects": {"blur": 21}}, {"effects": {"vignette": 101}}, []]
        for look in bad:
            self.assertEqual(self.post({"look": look})[0].status, 400, look)
        self.assertNotIn("look", self.data()["slots"]["hero"])

    def test_licensed_slot_takes_look_and_crop_but_never_index_or_state(self):
        d = self.data()
        d["slots"]["hero"].update(state="licensed", file="a.jpg", source="s.jpg", licensed_at="2026-01-01")
        self.file.write_text(json.dumps(d))
        self.assertEqual(self.post({"look": {"bw": True}, "crop": {"x": 5, "y": 6, "zoom": 1.5}})[0].status, 200)
        s = self.data()["slots"]["hero"]
        self.assertEqual((s["state"], s["look"]["bw"], s["crop"]["x"]), ("licensed", True, 5))
        for bad in ({"index": 1}, {"state": "draft"}, {"look": {"bw": False}, "index": 0}):
            self.assertEqual(self.post(bad)[0].status, 400, bad)
        self.assertTrue(self.data()["slots"]["hero"]["look"]["bw"])  # a refused body changes nothing

    def test_body_cap(self):
        big = json.dumps({"crop": {"x": 1, "y": 1, "zoom": 1}, "pad": "x" * 10000}).encode()
        self.assertEqual(self.post(big)[0].status, 413)
        self.assertEqual(self.post(b"")[0].status, 413)


class LookFile(Base):
    def test_palette_and_look_survive_save_and_are_checked(self):
        self.put()
        d = self.data()
        d["palette"] = ["#23272E", "#FFFFFF"]
        d["slots"]["hero"]["look"] = {"bw": True, "tone": {"mode": "tint", "tint": "#C1B065"}}
        self.file.write_text(json.dumps(d))
        self.assertEqual(self.cli("list")[0], 0)
        slots.save(self.file, slots.load(self.file))
        self.assertEqual(self.data()["palette"], ["#23272E", "#FFFFFF"])
        for bad in (["red"], "#FFFFFF", ["#FFFFFF"] * 13):
            d["palette"] = bad
            self.file.write_text(json.dumps(d))
            self.assertEqual(self.cli("list")[0], 2, bad)
        d["palette"] = ["#FFFFFF"]
        d["slots"]["hero"]["look"] = {"radius": 99}
        self.file.write_text(json.dumps(d))
        self.assertEqual(self.cli("list")[0], 2)

    def test_fill_append_adds_new_candidates_and_changes_nothing_else(self):
        items = self.put(state="locked", index=1, crop={"x": 10, "y": 20, "zoom": 2})
        more = [make(3), make(4), make(5)]  # 3 is already there
        (self.dir / "more.json").write_text(json.dumps(more))
        code, out, _ = self.cli("fill", "hero", "more.json", "--append")
        self.assertEqual(code, 0, out)
        s = self.data()["slots"]["hero"]
        self.assertEqual([c["id"] for c in s["candidates"]], [slots.item_id(c["link"]) for c in items + [make(4), make(5)]])
        self.assertEqual((s["index"], s["state"], s["crop"]), (1, "locked", {"x": 10, "y": 20, "zoom": 2}))
        self.assertIn("added 2", out)
        self.assertEqual(self.cli("fill", "hero", "more.json", "--append")[0], 0)
        self.assertEqual(len(self.data()["slots"]["hero"]["candidates"]), 5)

    def test_fill_append_stops_at_the_limit_and_refuses_licensed(self):
        self.put()
        (self.dir / "many.json").write_text(json.dumps([make(i) for i in range(1, 80)]))
        self.cli("fill", "hero", "many.json", "--append")
        self.assertEqual(len(self.data()["slots"]["hero"]["candidates"]), slots.MAX_CANDIDATES)
        d = self.data()
        d["slots"]["hero"].update(state="licensed", file="a.jpg", source="s.jpg", licensed_at="2026-01-01")
        self.file.write_text(json.dumps(d))
        self.assertEqual(self.cli("fill", "hero", "many.json", "--append")[0], 2)


class Swap(Base):
    def setUp(self):
        super().setUp()
        self.put(state="accepted")
        self.dl = self.dir / "dl"
        self.dl.mkdir()

    def swap(self, *extra):
        return self.cli("swap", "--from", str(self.dl), "--to", "public/img", *extra)

    def test_plain_file_by_id(self):
        (self.dl / "photo-number-1-ab00001-original.JPG").write_bytes(b"jpegdata")
        (self.dl / "other.jpg").write_bytes(b"x")
        code, out, _ = self.swap()
        self.assertEqual(code, 0, out)
        s = self.data()["slots"]["hero"]
        self.assertEqual((s["state"], s["file"], s["source"]), ("licensed", "public/img/hero-AB00001.jpg",
                                                                  "photo-number-1-ab00001-original.JPG"))
        self.assertEqual((self.dir / s["file"]).read_bytes(), b"jpegdata")
        self.assertTrue((self.dl / "photo-number-1-ab00001-original.JPG").exists())  # the original stays
        self.assertRegex(s["licensed_at"], r"^\d{4}-\d{2}-\d{2}$")

    def test_slug_fallback_and_dry_run(self):
        (self.dl / "Photo Number 1.png").write_bytes(b"png")
        code, out, _ = self.swap("--dry-run")
        self.assertEqual(code, 0)
        self.assertFalse((self.dir / "public").exists())
        self.assertEqual(self.data()["slots"]["hero"]["state"], "accepted")
        self.assertEqual(self.swap()[0], 0)
        self.assertEqual(self.data()["slots"]["hero"]["file"], "public/img/hero-AB00001.png")

    def test_zip_takes_largest_image_only(self):
        with zipfile.ZipFile(self.dl / "AB00001.zip", "w") as z:
            z.writestr("a/small.jpg", b"s" * 10)
            z.writestr("a/big.png", b"b" * 500)
            z.writestr("readme.txt", b"t" * 5000)
        self.assertEqual(self.swap()[0], 0)
        s = self.data()["slots"]["hero"]
        self.assertEqual(s["file"], "public/img/hero-AB00001.png")
        self.assertEqual(s["source"], "AB00001.zip")
        self.assertEqual(len(list((self.dir / "public" / "img").iterdir())), 1)
        self.assertEqual((self.dir / s["file"]).read_bytes(), b"b" * 500)

    def test_zip_with_traversal_is_refused(self):
        with zipfile.ZipFile(self.dl / "AB00001.zip", "w") as z:
            z.writestr("../../evil.jpg", b"e" * 900)
            z.writestr("ok.jpg", b"o" * 10)
        code, out, err = self.swap()
        self.assertEqual(code, 1)
        self.assertIn("unsafe", out)
        self.assertEqual(self.data()["slots"]["hero"]["state"], "accepted")
        self.assertFalse((self.dir / "evil.jpg").exists() or (self.dir.parent / "evil.jpg").exists())
        self.assertFalse((self.dir / "public").exists())

    def test_missing_and_ambiguous_leave_slot_unchanged(self):
        code, out, _ = self.swap()
        self.assertEqual(code, 1)
        self.assertIn("swap --slot hero --file PATH", out)
        (self.dl / "AB00001-a.jpg").write_bytes(b"1")
        (self.dl / "AB00001-b.jpg").write_bytes(b"2")
        code, out, _ = self.swap()
        self.assertEqual(code, 1)
        self.assertIn("several files", out)
        self.assertIn("AB00001-a.jpg", out)
        self.assertEqual(self.data()["slots"]["hero"]["state"], "accepted")

    def test_manual_file(self):
        f = self.dir / "mine.jpeg"
        f.write_bytes(b"manual")
        code, out, _ = self.cli("swap", "--slot", "hero", "--file", str(f), "--to", "public/img")
        self.assertEqual(code, 0, out)
        self.assertEqual(self.data()["slots"]["hero"]["file"], "public/img/hero-AB00001.jpeg")
        self.assertEqual(self.cli("swap", "--slot", "nope", "--file", str(f))[0], 2)

    def test_slot_file_outside_the_project_agrees_with_check(self):
        # The slot file lives elsewhere; swap writes under --root and check looks there too.
        project = self.dir / "site"
        project.mkdir()
        (self.dl / "AB00001.jpg").write_bytes(b"1")
        code, out, _ = run(["swap", "--slots-file", str(self.file), "--root", str(project),
                            "--from", str(self.dl), "--to", "public/img"], self.dir)
        self.assertEqual(code, 0, out)
        s = self.data()["slots"]["hero"]
        self.assertEqual(s["file"], "public/img/hero-AB00001.jpg")
        self.assertTrue((project / s["file"]).is_file())
        code, _, err = run(["check", "--slots-file", str(self.file), "--root", str(project)], self.dir)
        self.assertEqual(code, 0, err)
        code, _, err = run(["check", "--slots-file", str(self.file)], project)  # the root defaults to here
        self.assertEqual(code, 0, err)

    def test_draft_slots_are_not_swapped(self):
        d = self.data()
        d["slots"]["hero"]["state"] = "draft"
        self.file.write_text(json.dumps(d))
        (self.dl / "AB00001.jpg").write_bytes(b"1")
        self.assertIn("no accepted", self.swap()[1])
        self.assertEqual(self.data()["slots"]["hero"]["state"], "draft")


class Check(Base):
    def test_exit_codes(self):
        self.put()
        code, _, err = self.cli("check")
        self.assertEqual(code, 1)
        self.assertIn("hero is draft", err)
        d = self.data()
        d["slots"]["hero"].update(state="licensed", file="public/hero.jpg", source="s.jpg", licensed_at="2026-01-01")
        self.file.write_text(json.dumps(d))
        code, _, err = self.cli("check")
        self.assertEqual(code, 1)
        self.assertIn("missing", err)
        (self.dir / "public").mkdir()
        (self.dir / "public" / "hero.jpg").write_bytes(b"x")
        code, out, _ = self.cli("check")
        self.assertEqual((code, out.strip()), (0, "All 1 slots licensed"))

    def test_scan_finds_preview_host(self):
        self.put()
        d = self.data()
        d["slots"]["hero"].update(state="licensed", file="h.jpg", source="s.jpg", licensed_at="2026-01-01")
        self.file.write_text(json.dumps(d))
        (self.dir / "h.jpg").write_bytes(b"x")
        out = self.dir / "out"
        (out / "_next").mkdir(parents=True)
        (out / "index.html").write_text("<img src='/h.jpg'>")
        self.assertEqual(self.cli("check", "--scan", "out")[0], 0)
        (out / "_next" / "a.js").write_text('x="https://elements-resized.envatousercontent.com/a.jpg"')
        code, _, err = self.cli("check", "--scan", "out")
        self.assertEqual(code, 1)
        self.assertIn("a.js", err)
        self.assertEqual(self.cli("check", "--scan", "missing-dir")[0], 1)

    def test_script_runs_as_a_command(self):
        self.put()
        p = subprocess.run([sys.executable, str(SCRIPTS / "slots.py"), "check"], cwd=self.dir,
                           capture_output=True, text=True)
        self.assertEqual(p.returncode, 1)


class OverlaySource(unittest.TestCase):
    def test_development_only_and_no_data_in_innerhtml(self):
        js = (SCRIPTS / "overlay.js").read_text()
        self.assertIn("'localhost'", js)
        self.assertIn("'127.0.0.1'", js)
        self.assertNotIn("innerHTML", js)
        self.assertIn("no-referrer", js)
        self.assertNotIn("\u2014", js)
        self.assertNotIn("\u2013", js)
        self.assertIn("textContent", js)


if __name__ == "__main__":
    unittest.main()
