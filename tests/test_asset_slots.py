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

    def set_state(self, st):
        d = self.data(); d["slots"]["hero"]["state"] = st; self.file.write_text(json.dumps(d))

    def test_locked_and_accepted_slots_refuse_changes_with_409(self):
        for st in ("locked", "accepted"):
            self.set_state(st)
            before = self.data()
            for body in ({"index": 1}, {"crop": {"x": 10, "y": 10, "zoom": 1}}, {"look": {"radius": 4}}, {"index": 1, "state": st}):
                r, data = self.post(body)
                self.assertEqual(r.status, 409, (st, body))
                self.assertIn(st, json.loads(data)["error"])
            self.assertEqual(self.data(), before)                       # nothing was written
            r, _ = self.post({"state": "locked"})                        # a state change alone is fine
            self.assertEqual(r.status, 200)

    def test_unlock_in_the_same_request_is_applied_first(self):
        for st in ("locked", "accepted"):
            self.set_state(st)
            r, data = self.post({"state": "draft", "index": 2, "look": {"radius": 6}})
            self.assertEqual(r.status, 200, data)
            s = self.data()["slots"]["hero"]
            self.assertEqual((s["state"], s["index"], s["look"]["radius"]), ("draft", 2, 6))

    def test_a_draft_slot_still_changes_freely(self):
        r, _ = self.post({"index": 1})
        self.assertEqual(r.status, 200)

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
        full = {"crop": {"x": 10, "y": 20, "zoom": 2}, "look": self.FULL_LOOK, "index": 1, "state": "draft"}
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


class LiveLink(Helper):
    """Issue 81: the request queue, the listener and the CLI Claude uses (wait, done, fail)."""

    def setUp(self):
        Base.setUp(self)
        self.put()
        self.now = [1000.0]
        self.server = slots.serve(self.file, 0, {self.ORIGIN}, 3600, clock=lambda: self.now[0])
        self.port = self.server.server_address[1]
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)
        self.tok = {"X-Slots-Token": self.server.token}

    TARGET = {"page": "/", "selector": "main > section:nth-of-type(1) img", "kind": "img", "src": "/a.jpg", "alt": "A desk",
              "nearby": "Our team. We help.", "width": 400, "height": 300}

    def req(self, **kw):
        body = {"action": "find", "type": "photo", "brief": "a calm office", "target": dict(self.TARGET)}
        body.update(kw)
        r, data = self.call("POST", "/api/requests", body, {"Origin": self.ORIGIN})
        return r.status, json.loads(data)

    def test_create_and_list(self):
        code, j = self.req()
        self.assertEqual(code, 200)
        r = j["request"]
        self.assertEqual((r["state"], r["action"], r["brief"]), ("pending", "find", "a calm office"))
        self.assertRegex(r["id"], r"^[0-9a-f]{12}$")
        self.assertEqual(r["created"], "1970-01-01T00:16:40Z")
        r2, data = self.call("GET", "/api/requests", headers={"Origin": self.ORIGIN})
        self.assertEqual([x["id"] for x in json.loads(data)["requests"]][:1], [r["id"]])
        q = self.dir / ".envato-slots"
        self.assertEqual(oct(q.stat().st_mode & 0o777), "0o700")
        self.assertEqual(oct((q / "requests.json").stat().st_mode & 0o777), "0o600")
        self.assertEqual(oct((q / "token").stat().st_mode & 0o777), "0o600")

    def test_more_needs_a_real_slot_and_find_a_target(self):
        body = {"action": "more", "type": "photo", "brief": "warmer", "slot": "hero"}
        r, data = self.call("POST", "/api/requests", body, {"Origin": self.ORIGIN})
        self.assertEqual((r.status, json.loads(data)["request"]["slot"]), (200, "hero"))
        for bad in ({"slot": "nope"}, {"slot": None}):
            r, _ = self.call("POST", "/api/requests", dict(body, **bad), {"Origin": self.ORIGIN})
            self.assertEqual(r.status, 400)
        r, _ = self.call("POST", "/api/requests", {"action": "find", "type": "photo", "brief": "x"}, {"Origin": self.ORIGIN})
        self.assertEqual(r.status, 400)

    def test_validation_and_caps(self):
        self.assertEqual(self.req(brief="x" * 300)[0], 200)
        for bad in ({"brief": "x" * 301}, {"type": "gif"}, {"action": "delete"}, {"brief": 5}, {"extra": 1}):
            self.assertEqual(self.req(**bad)[0], 400, bad)
        for k, v in (("page", "x"), ("kind", "svg"), ("selector", "s" * 301), ("src", "s" * 501), ("width", -1), ("width", "9"), ("selector", "")):
            t = dict(self.TARGET); t[k] = v
            self.assertEqual(self.req(target=t)[0], 400, (k, v))
        t = dict(self.TARGET, nearby="n" * 900, alt="a\u0000b\n" + "c" * 400)   # scraped text is cleaned and cut, not refused
        code, j = self.req(target=t)
        self.assertEqual(code, 200)
        self.assertLessEqual(len(j["request"]["target"]["nearby"]), 600)
        self.assertNotIn("\x00", j["request"]["target"]["alt"])
        r, _ = self.call("POST", "/api/requests", b"x" * 9000, {"Origin": self.ORIGIN})
        self.assertEqual(r.status, 413)
        r, _ = self.call("POST", "/api/requests", b"{nope", {"Origin": self.ORIGIN})
        self.assertEqual(r.status, 400)

    def test_open_requests_are_limited(self):
        for _ in range(slots.MAX_OPEN):
            self.assertEqual(self.req()[0], 200)
        self.assertEqual(self.req()[0], 429)

    def test_page_endpoints_need_the_allowed_origin(self):
        body = {"action": "find", "type": "photo", "brief": "x", "target": self.TARGET}
        for origin in (None, "http://evil.example"):
            h = {"Origin": origin} if origin else {}
            self.assertEqual(self.call("POST", "/api/requests", body, h)[0].status, 403)
            self.assertEqual(self.call("GET", "/api/requests", headers=h)[0].status, 403)
            self.assertEqual(self.call("GET", "/api/listener", headers=h)[0].status, 403)

    def test_cancel_and_claim_order(self):
        a, b, c = (self.req(brief=n)[1]["request"]["id"] for n in "abc")
        r, data = self.call("POST", f"/api/requests/{a}/cancel", {}, {"Origin": self.ORIGIN})
        self.assertEqual((r.status, json.loads(data)["request"]["state"]), (200, "cancelled"))
        r, data = self.call("GET", "/api/next?wait=0", headers=self.tok)
        self.assertEqual(json.loads(data)["request"]["id"], b)       # the oldest pending one, not the cancelled one
        self.assertEqual(json.loads(data)["request"]["state"], "claimed")
        r, data = self.call("GET", "/api/next?wait=0", headers=self.tok)
        self.assertEqual(json.loads(data)["request"]["id"], c)
        r, data = self.call("GET", "/api/next?wait=0", headers=self.tok)
        self.assertEqual((r.status, data), (204, b""))
        r, _ = self.call("POST", f"/api/requests/{a}/cancel", {}, {"Origin": self.ORIGIN})
        self.assertEqual(r.status, 409)
        r, data = self.call("POST", f"/api/requests/{c}/cancel", {}, {"Origin": self.ORIGIN})   # a claimed one can be cancelled
        self.assertEqual(json.loads(data)["request"]["state"], "cancelled")

    def test_done_and_fail(self):
        a = self.req()[1]["request"]["id"]
        b = self.req()[1]["request"]["id"]
        self.call("GET", "/api/next?wait=0", headers=self.tok)
        r, data = self.call("POST", f"/api/requests/{a}/done", {"added": 14, "query": "calm office", "slot": "hero", "message": "ok"}, self.tok)
        j = json.loads(data)["request"]
        self.assertEqual((r.status, j["state"], j["added"], j["query"], j["slot"], j["message"]), (200, "done", 14, "calm office", "hero", "ok"))
        r, _ = self.call("POST", f"/api/requests/{a}/done", {"added": 1, "query": "q", "slot": "hero"}, self.tok)
        self.assertEqual(r.status, 409)
        for bad in ({"added": -1, "query": "q", "slot": "hero"}, {"added": True, "query": "q", "slot": "hero"},
                    {"added": 1, "query": "q", "slot": "Bad Slot"}, {"added": 1, "query": "q", "slot": "hero", "x": 1}):
            r, _ = self.call("POST", f"/api/requests/{b}/done", bad, self.tok)
            self.assertEqual(r.status, 400, bad)
        r, data = self.call("POST", f"/api/requests/{b}/fail", {"message": "Envato search timed out"}, self.tok)
        self.assertEqual((r.status, json.loads(data)["request"]["state"]), (200, "failed"))
        r, _ = self.call("POST", "/api/requests/000000000000/fail", {"message": "x"}, self.tok)
        self.assertEqual(r.status, 404)

    def test_listener_endpoints_need_the_token_and_refuse_browsers(self):
        a = self.req()[1]["request"]["id"]
        calls = [("GET", "/api/next?wait=0", None), ("POST", f"/api/requests/{a}/done", {"added": 1, "query": "q", "slot": "hero"}),
                 ("POST", f"/api/requests/{a}/fail", {"message": "x"})]
        for method, path, body in calls:
            self.assertEqual(self.call(method, path, body)[0].status, 403)                                   # no token
            self.assertEqual(self.call(method, path, body, {"X-Slots-Token": "wrong"})[0].status, 403)      # wrong token
            self.assertEqual(self.call(method, path, body, {"X-Slots-Token": self.server.token[:-1]})[0].status, 403)
            self.assertEqual(self.call(method, path, body, dict(self.tok, Origin=self.ORIGIN))[0].status, 403)  # a browser, even with the token
            self.assertEqual(self.call(method, path, body, dict(self.tok, Origin="http://evil.example"))[0].status, 403)
        self.assertEqual(self.req()[0], 200)
        data = json.loads((self.dir / ".envato-slots" / "requests.json").read_text())
        self.assertEqual({r["state"] for r in data}, {"pending"})                                            # nothing was claimed or finished

    def test_listener_flag_timing(self):
        listening = lambda: json.loads(self.call("GET", "/api/listener", headers={"Origin": self.ORIGIN})[1])["listening"]
        self.assertFalse(listening())
        self.call("GET", "/api/next?wait=0", headers=self.tok)
        self.assertTrue(listening())
        self.now[0] += 74
        self.assertTrue(listening())
        self.now[0] += 2
        self.assertFalse(listening())

    def test_listening_while_a_long_poll_is_open(self):
        out = []
        t = threading.Thread(target=lambda: out.append(self.call("GET", "/api/next?wait=2", headers=self.tok)[0].status))
        t.start()
        for _ in range(40):
            if self.server.listening():
                break
            threading.Event().wait(0.05)
        self.now[0] += 500                      # far past the window: the open long-poll alone keeps it listening
        self.assertTrue(self.server.listening())
        self.req()                              # the long-poll hands it over without waiting for its timeout
        t.join(5)
        self.assertEqual(out, [200])

    def test_wait_cli_returns_a_request_skips_cancelled_and_times_out(self):
        a = self.req(brief="first")[1]["request"]["id"]
        self.req(brief="second")
        self.call("POST", f"/api/requests/{a}/cancel", {}, {"Origin": self.ORIGIN})
        code, out, err = self.cli("wait", "--port", str(self.port), "--timeout", "5")
        self.assertEqual(code, 0, err)
        self.assertEqual(len(out.strip().splitlines()), 1)
        self.assertEqual(json.loads(out)["brief"], "second")
        code, out, err = self.cli("wait", "--port", str(self.port), "--timeout", "1")
        self.assertEqual((code, out), (3, ""))
        self.assertIn("no request", err)

    def test_wait_without_a_helper_is_an_error(self):
        code, _, err = self.cli("wait", "--port", "1", "--timeout", "2")
        self.assertEqual(code, 2)
        self.assertIn("slots.py serve", err)

    def test_done_fail_and_requests_cli(self):
        a = self.req()[1]["request"]["id"]
        b = self.req()[1]["request"]["id"]
        code, out, err = self.cli("done", a, "--slot", "hero", "--added", "12", "--query", "calm office", "--message", "ok")
        self.assertEqual(code, 0, err)
        code, out, err = self.cli("fail", b, "--message", "no results")
        self.assertEqual(code, 0, err)
        q = json.loads((self.dir / ".envato-slots" / "requests.json").read_text())
        self.assertEqual([(r["state"], r.get("added"), r.get("message")) for r in q], [("done", 12, "ok"), ("failed", None, "no results")])
        code, out, _ = self.cli("requests")
        self.assertIn(a, out)
        self.assertEqual(self.cli("done", "ffffffffffff", "--slot", "hero", "--added", "1", "--query", "q")[0], 2)
        self.assertEqual(self.cli("done", a, "--slot", "hero", "--added", "1", "--query", "q")[0], 2)          # already done
        self.assertEqual(self.cli("done", b, "--slot", "Bad Id", "--added", "1", "--query", "q")[0], 2)
        c = self.req()[1]["request"]["id"]
        self.call("POST", f"/api/requests/{c}/cancel", {}, {"Origin": self.ORIGIN})
        code, out, _ = self.cli("done", c, "--slot", "hero", "--added", "3", "--query", "q")
        self.assertEqual(code, 0)                                                                              # cancelled on the page: told, not an error
        self.assertIn("cancelled", out)

    def test_preflight_covers_requests_and_add_records_where_it_came_from(self):
        r, _ = self.call("OPTIONS", "/api/requests", headers={"Origin": self.ORIGIN})
        self.assertEqual(r.status, 204)
        self.assertIn("GET", r.getheader("Access-Control-Allow-Methods"))
        code, _, err = self.cli("add", "hero-two", "--where", "Hero", "--query", "q", "--selector", "main img", "--page", "/about")
        self.assertEqual(code, 0, err)
        s = self.data()["slots"]["hero-two"]
        self.assertEqual((s["selector"], s["page"]), ("main img", "/about"))
        self.cli("add", "hero-two", "--where", "Hero again", "--query", "q")
        self.assertEqual(self.data()["slots"]["hero-two"]["selector"], "main img")                            # kept on re-add

    def test_a_find_request_carries_a_slot_name_that_is_unique(self):
        name = lambda **t: self.req(target=dict(self.TARGET, **dict({"nearby": "Our team | We help."}, **t)))[1]["request"]["suggest"]
        self.assertEqual(name(), "our-team")                                   # the heading in "nearby"
        self.assertEqual(name(), "our-team-2")                                 # taken by the open request above
        self.assertEqual(name(nearby="", alt="A desk, with plants!"), "a-desk-with-plants")
        self.assertEqual(name(nearby="", alt="", name="Pricing plans"), "pricing-plans")
        self.assertEqual(name(nearby="", alt="div"), "image-1")                # never a bare tag name
        self.assertEqual(name(nearby="", alt=""), "image-2")
        self.assertEqual(name(nearby="x" * 80), "x" * 32)                      # a sensible length
        data = slots.load(self.file)
        data["slots"]["hero-2"] = data["slots"]["hero"]
        self.assertEqual(slots.suggest_slot_id({"nearby": "Hero | text"}, set(data["slots"])), "hero-3")
        self.assertRegex(name(nearby="Caf\u00e9 & bar | x"), slots.SLOT_ID.pattern)




ROW = "#how-it-works > div > div:nth-of-type(2) > div:nth-of-type({}) > div > div"


class Style(Base):
    """Issue 84: the style note, the avoid filter, the colour mapping and the search context."""

    def style_file(self, style):
        self.cli("init")
        d = self.data()
        d["style"] = style
        return d

    def test_style_validation(self):
        good = [{}, {"aim": "calm, warm"}, {"avoid": ["halloween", "polygraph"]}, {"aim": "x" * 120, "avoid": ["a"] * 30},
                {"avoid": ["y" * 40]}]
        for st in good:
            slots.validate({"version": 1, "slots": {}, "style": st})
        bad = ["text", None, [], {"aim": 5}, {"aim": ""}, {"aim": "x" * 121}, {"aim": "a\nb"}, {"avoid": "halloween"},
               {"avoid": ["a"] * 31}, {"avoid": [""]}, {"avoid": ["  "]}, {"avoid": ["y" * 41]}, {"avoid": [3]},
               {"colour": "red"}, {"aim": "ok", "extra": 1}]
        for st in bad:
            with self.assertRaises(slots.SlotError, msg=str(st)):
                slots.validate({"version": 1, "slots": {}, "style": st})

    def test_style_command_sets_shows_and_clears(self):
        self.cli("init")
        self.assertEqual(self.cli("style")[1].strip(), "{}")
        code, out, _ = self.cli("style", "--aim", "calm and warm", "--avoid", "Halloween, polygraph,halloween,")
        self.assertEqual(code, 0)
        self.assertEqual(self.data()["style"], {"aim": "calm and warm", "avoid": ["halloween", "polygraph"]})
        self.cli("style", "--aim", "bright")          # changes only the aim
        self.assertEqual(self.data()["style"], {"aim": "bright", "avoid": ["halloween", "polygraph"]})
        self.assertEqual(json.loads(self.cli("style")[1])["aim"], "bright")
        code, _, err = self.cli("style", "--aim", "x" * 121)
        self.assertEqual(code, 2)
        self.assertEqual(self.data()["style"]["aim"], "bright")
        self.assertEqual(self.cli("style", "--clear", "--aim", "x")[0], 2)
        self.cli("style", "--clear")
        self.assertNotIn("style", self.data())

    def test_colour_mapping(self):
        cases = {"#23272E": "black", "#C1B065": "yellow", "#98873D": "yellow", "#FFFFFF": "white", "#2E7DE6": "blue",
                 "#000000": "black", "#808080": "grey", "#FF0000": "red", "#00A050": "green", "#6B3A1A": "brown",
                 "#FF8800": "orange", "#8030D0": "purple", "#F4A6C0": "pink", "#10B0B0": "teal", "#FAFAFA": "white"}
        for hexcode, name in cases.items():
            self.assertEqual(slots.colour_name(hexcode), name, hexcode)
        self.assertEqual(slots.palette_colours(["#23272E", "#C1B065", "#98873D", "#FFFFFF", "#000000"]),
                         ["black", "yellow", "white"])
        self.assertEqual(slots.palette_colours(None), [])

    def fill_with(self, titles, *extra):
        (self.dir / "in.json").write_text(json.dumps([make(i + 1, t) for i, t in enumerate(titles)]))
        return self.cli("fill", "hero", "in.json", *extra)

    def test_avoid_drops_whole_words_before_dedupe_and_limit(self):
        self.put()
        self.cli("style", "--avoid", "clown,security guard")
        titles = ["Clown at a party", "Clowning around", "Two CLOWNS", "Security guards at a door", "A calm office", "Desk"]
        code, out, _ = self.fill_with(titles)
        self.assertEqual(code, 0)
        self.assertEqual([c["title"] for c in self.data()["slots"]["hero"]["candidates"]], ["Clowning around", "A calm office", "Desk"])
        self.assertIn("dropped 3", out)
        self.assertIn("clown", out)
        self.assertIn("security guard", out)
        # the keep flag leaves them
        self.fill_with(titles, "--keep-avoided")
        self.assertEqual(len(self.data()["slots"]["hero"]["candidates"]), 6)
        # dropped before the limit: 70 results of which 20 are avoided still fill 50, not 60 minus the drops
        many = [make(i, "Clown" if i % 7 == 0 else f"Office {i}") for i in range(1, 71)]
        (self.dir / "big.json").write_text(json.dumps(many))
        self.cli("fill", "hero", "big.json")
        got = self.data()["slots"]["hero"]["candidates"]
        self.assertEqual(len(got), 60)
        self.assertFalse(any(c["title"] == "Clown" for c in got))

    def test_avoid_applies_to_append_and_all_dropped_is_an_error(self):
        self.put()
        self.cli("style", "--avoid", "polygraph")
        code, out, _ = self.fill_with(["Polygraph test", "Open desk"], "--append")
        self.assertEqual(code, 0)
        self.assertIn("dropped 1", out)
        code, _, err = self.fill_with(["Polygraph test"])
        self.assertEqual(code, 2)
        self.assertIn("polygraph", err)

    def test_no_style_means_nothing_dropped(self):
        self.put()
        code, out, _ = self.fill_with(["Clown", "Desk"])
        self.assertNotIn("dropped", out)

    def test_neighbours_positive_and_negative(self):
        slots_ = {f"card-{n}": {"page": "/", "selector": ROW.format(n)} for n in (1, 2, 3)}
        slots_["pricing"] = {"page": "/", "selector": "#pricing > div > div:nth-of-type(2) > div:nth-of-type(1) > div > div"}
        slots_["other-page"] = {"page": "/about", "selector": ROW.format(1)}
        slots_["shallow"] = {"page": "/", "selector": "#how-it-works > div > div:nth-of-type(2)"}
        slots_["no-selector"] = {"page": "/"}
        self.assertEqual(slots.neighbour_ids(slots_, "/", ROW.format(1), "card-1"), ["card-2", "card-3"])
        self.assertEqual(slots.neighbour_ids(slots_, "/", slots_["pricing"]["selector"], "pricing"), [])
        self.assertEqual(slots.neighbour_ids(slots_, "/about", ROW.format(1), "other-page"), [])
        self.assertEqual(slots.neighbour_ids(slots_, "/", "", None), [])

    def rich(self):
        """Three row slots: card-1 locked, card-2 accepted, card-3 draft, and a pricing slot."""
        self.cli("init")
        self.cli("style", "--aim", "calm", "--avoid", "halloween")
        d = self.data()
        d["palette"] = ["#23272E", "#C1B065", "#FFFFFF"]
        titles = {1: "Warm candid cafe meeting with laptop", 2: "Friends laughing in a cafe", 3: "Hand on dashboard"}
        for n in (1, 2, 3):
            sl = slots.new_slot("Row", "q", "photos", {}, ROW.format(n), "/")
            sl["candidates"] = [slots.candidates_from([make(10 * n + k, t)])[0]
                                for k, t in enumerate([f"Spooky halloween mask {n}", f"Polygraph examiner {n}", titles[n]])]
            sl["index"] = 2
            d["slots"][f"card-{n}"] = sl
        d["slots"]["card-1"]["state"] = "locked"
        d["slots"]["card-2"]["state"] = "accepted"
        d["slots"]["pricing"] = slots.new_slot("Pricing", "q", "photos", {}, "#pricing > div > div > div > div > div", "/")
        self.file.write_text(json.dumps(d))
        return d

    def test_context_reuse_skip_and_tool(self):
        self.rich()
        code, out, err = self.cli("context", "card-3")
        self.assertEqual(code, 0, err)
        c = json.loads(out)
        self.assertEqual((c["slot"], c["type"], c["tool"]), ("card-3", "photo", "search_photos"))
        self.assertEqual(c["style"], {"aim": "calm", "avoid": ["halloween"]})
        self.assertEqual(c["colors"], ["black", "yellow", "white"])
        self.assertEqual(c["colorFilter"], ["yellow"])
        self.assertEqual([n["slot"] for n in c["neighbours"]], ["card-1", "card-2"])
        self.assertEqual([x["slot"] for x in c["chosen"]], ["card-1", "card-2"])
        self.assertEqual(c["reuse"], ["warm", "candid", "cafe", "meeting", "laptop", "friends", "laughing"])
        self.assertEqual(c["skip"], ["spooky", "halloween", "mask", "polygraph", "examiner"])   # card-3 is a draft, but its index moved past two
        self.assertEqual(c["limits"], {"searchTerms": 60, "perPage": 20, "filters": ["orientation", "colors", "number_of_people"]})
        c1 = json.loads(self.cli("context", "card-1")[1])
        self.assertEqual(c1["chosen"][0]["slot"], "card-1")
        self.assertEqual(c1["skip"], ["spooky", "halloween", "mask", "polygraph", "examiner"])
        self.assertNotIn("warm", c1["skip"])
        self.assertEqual(json.loads(self.cli("context", "pricing")[1])["reuse"], [])

    def test_skip_leaves_out_reuse_words_and_caps(self):
        d = self.rich()
        d["slots"]["card-1"]["candidates"][0]["title"] = "Cafe table with coffee"   # passed, but "cafe" is a settled word
        self.file.write_text(json.dumps(d))
        c1 = json.loads(self.cli("context", "card-1")[1])
        self.assertIn("coffee", c1["skip"])
        self.assertNotIn("cafe", c1["skip"])
        d["slots"]["card-1"]["candidates"][0]["title"] = " ".join(f"word{chr(97 + i)}" for i in range(20))
        self.file.write_text(json.dumps(d))
        c1 = json.loads(self.cli("context", "card-1")[1])
        self.assertEqual(len(c1["skip"]), 12)

    def test_context_types_and_notes(self):
        self.rich()
        d = self.data()
        d["slots"]["pricing"]["type"] = "illustrations"
        self.file.write_text(json.dumps(d))
        c = json.loads(self.cli("context", "pricing")[1])
        self.assertEqual((c["type"], c["tool"]), ("illustration", "search_graphics"))
        self.assertIn("search_3d", c["note"])
        self.assertEqual(json.loads(self.cli("context", "pricing", "--type", "video")[1])["tool"], "search_stock_video")
        self.assertEqual(json.loads(self.cli("context", "pricing", "--type", "3d")[1])["tool"], "search_3d")

    def test_context_for_a_slot_not_yet_made_and_unknown_errors(self):
        self.rich()
        code, out, _ = self.cli("context", "--page", "/", "--selector", ROW.format(4), "--type", "photo")
        c = json.loads(out)
        self.assertEqual((code, c["slot"], [n["slot"] for n in c["neighbours"]]), (0, None, ["card-1", "card-2", "card-3"]))
        self.assertIn("warm", c["reuse"])
        self.assertEqual(c["skip"], [])
        code, out, err = self.cli("context", "nope")
        self.assertEqual((code, out), (2, ""))
        self.assertIn("no slot nope", err)
        self.assertEqual(self.cli("context")[0], 2)
        self.assertEqual(self.cli("context", "--page", "/")[0], 2)


class StyleWait(LiveLink):
    def test_wait_hands_over_the_context_with_the_request(self):
        self.cli("style", "--aim", "calm")
        d = self.data()
        d["slots"]["hero"].update(selector=ROW.format(1), page="/")
        d["slots"]["hero"]["state"] = "locked"
        self.file.write_text(json.dumps(d))
        body = {"action": "more", "type": "photo", "brief": "more", "slot": "hero"}
        self.call("POST", "/api/requests", body, {"Origin": self.ORIGIN})
        code, out, err = self.cli("wait", "--port", str(self.port), "--timeout", "5")
        self.assertEqual(code, 0, err)
        r = json.loads(out)
        self.assertEqual((r["action"], r["slot"], r["brief"]), ("more", "hero", "more"))   # the old shape is intact
        self.assertEqual(r["context"]["slot"], "hero")
        self.assertEqual(r["context"]["style"], {"aim": "calm"})
        self.assertEqual(r["context"]["chosen"][0]["slot"], "hero")

    def test_find_request_context_comes_from_the_target(self):
        d = self.data()
        d["slots"]["hero"].update(selector=ROW.format(1), page="/", state="locked")
        self.file.write_text(json.dumps(d))
        self.req(target=dict(self.TARGET, selector=ROW.format(2), page="/"), type="illustration")
        code, out, err = self.cli("wait", "--port", str(self.port), "--timeout", "5")
        self.assertEqual(code, 0, err)
        c = json.loads(out)["context"]
        self.assertEqual((c["slot"], c["tool"]), (None, "search_graphics"))
        self.assertEqual([n["slot"] for n in c["neighbours"]], ["hero"])
        self.assertTrue(c["reuse"])


if __name__ == "__main__":
    unittest.main()
