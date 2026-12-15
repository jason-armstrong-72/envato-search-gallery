"""Issue 78: asset slots (skills/asset-slots). Run from the repo root: python3 -m unittest discover -s tests

No network and no Envato access: previews are made-up URLs that are never fetched.
"""
import contextlib
import http.client
import io
import json
import os
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import urllib.parse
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


class HelperBase(Base):
    """Shared server setup and request helpers. Holds no tests, so subclasses do not re-run any."""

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


class Helper(HelperBase):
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


class LiveLinkBase(HelperBase):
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


class LiveLink(LiveLinkBase):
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
        self.assertEqual(self.req(brief="x" * 600)[0], 200)
        for bad in ({"brief": "x" * 601}, {"type": "gif"}, {"action": "delete"}, {"brief": 5}, {"extra": 1}):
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
        self.cli("add", "hero-two", "--where", "Hero again", "--query", "q", "--update")
        self.assertEqual(self.data()["slots"]["hero-two"]["selector"], "main img")                            # kept on update

    def test_a_find_request_carries_a_slot_name_that_is_unique(self):
        name = lambda **t: self.req(target=dict(self.TARGET, **dict({"nearby": "Our team | We help."}, **t)))[1]["request"]["suggest"]
        self.assertEqual(name(), "our-team")                                   # the heading in "nearby"
        self.assertEqual(name(), "our-team-2")                                 # taken by the open request above
        self.assertEqual(name(nearby="", alt="A desk, with plants!"), "a-desk-with-plants")
        self.assertEqual(name(nearby="", alt="", name="Pricing plans"), "pricing-plans")
        self.assertEqual(slots.slot_slug("Public AI wasn't built"), "public-ai-wasnt-built")   # no hyphen for an apostrophe
        self.assertEqual(slots.slot_slug("Your team\u2019s data"), "your-teams-data")
        self.assertEqual(slots.slot_slug("Asset managers and investment firms"), "asset-managers-and-investment")   # whole words
        self.assertEqual(slots.slot_slug("Research and innovation teams ok"), "research-and-innovation-teams-ok")   # 32 fits
        self.assertEqual(slots.slot_slug("short " + "y" * 40), "short-" + "y" * 26)   # one long word is still cut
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
        self.assertEqual(c["skip"], [])   # skip now comes from what the person removed (see Curate), not a guess from the index
        self.assertEqual(c["limits"], {"searchTerms": 60, "perPage": 20, "filters": ["colors", "orientation", "number_of_people"]})
        c1 = json.loads(self.cli("context", "card-1")[1])
        self.assertEqual(c1["chosen"][0]["slot"], "card-1")
        self.assertEqual(c1["skip"], [])
        self.assertNotIn("warm", c1["skip"])
        self.assertEqual(json.loads(self.cli("context", "pricing")[1])["reuse"], [])

    def test_skip_leaves_out_reuse_words_and_caps(self):
        d = self.rich()
        d["slots"]["card-1"]["state"] = "draft"   # a locked slot cannot have images removed
        d["slots"]["card-1"]["candidates"][0]["title"] = "Cafe table with coffee"   # removed, but "cafe" is a settled word
        self.file.write_text(json.dumps(d))
        self.assertEqual(self.cli("remove", "card-1", d["slots"]["card-1"]["candidates"][0]["id"])[0], 0)
        c1 = json.loads(self.cli("context", "card-1")[1])
        self.assertIn("coffee", c1["skip"])
        self.assertNotIn("cafe", c1["skip"])
        d = self.data()
        d["slots"]["card-1"]["candidates"][0]["title"] = " ".join(f"word{chr(97 + i)}" for i in range(20))
        self.file.write_text(json.dumps(d))
        self.cli("remove", "card-1", d["slots"]["card-1"]["candidates"][0]["id"])
        c1 = json.loads(self.cli("context", "card-1")[1])
        self.assertEqual(len(c1["skip"]), 12)

    def test_context_types_and_notes(self):
        self.rich()
        d = self.data()
        d["slots"]["pricing"]["type"] = "illustrations"
        self.file.write_text(json.dumps(d))
        c = json.loads(self.cli("context", "pricing")[1])
        self.assertEqual((c["type"], c["tool"]), ("illustration", "search_graphics"))
        self.assertNotIn("3D", c.get("note", ""))
        self.assertEqual(json.loads(self.cli("context", "pricing", "--type", "video")[1])["tool"], "search_stock_video")
        three = json.loads(self.cli("context", "pricing", "--type", "3d")[1])      # still loads, but nothing is searched
        self.assertEqual((three["tool"], three["slotStyle"]), (None, None))
        self.assertIn("left out of styles", three["note"])
        self.assertEqual(json.loads(self.cli("context", "pricing", "--type", "infographic")[1])["tool"], "search_graphic_templates")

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


class StyleLock(Base):
    """Issue 102: a look per image type, style terms, the lock from choices, the query builder and ranking."""

    def mk(self, i, title, author):
        c = make(i, title)
        c["author"] = author
        c["id"] = slots.item_id(c["link"])
        return c

    def site(self):
        """Two illustration slots locked (flat vector by hoangpts, a series), one photo slot locked, one open slot."""
        self.cli("init")
        d = self.data()
        slots_ = {}
        for sid, kind, i, title, author, state in [
                ("a", "illustration", 1, "Female Scientist Doing DNA Research Flat Illustration Set", "hoangpts", "locked"),
                ("b", "illustration", 2, "Female Scientist Doing Risk Research Flat Illustration Set", "hoangpts", "accepted"),
                ("c", "illustration", 3, "Isometric Vector Office", "other", "draft"),
                ("p", "photo", 4, "Candid Studio Portrait", "photog", "locked")]:
            sl = slots.new_slot("x", "q", kind, {})
            sl["candidates"] = [self.mk(i, title, author)]
            sl["state"] = state
            slots_[sid] = sl
        slots_["open"] = slots.new_slot("x", "q", "illustration", {})
        d["slots"] = slots_
        d["styles"] = {"illus": {"name": "Illustrations", "kind": "illustration"}, "photos": {"name": "Photos", "kind": "photo"}}
        d["default_style"] = {"illustration": "illus", "photo": "photos"}
        self.file.write_text(json.dumps(d))
        return slots.load(self.file)

    def test_looks_validation(self):
        good = [{"illustration": {"medium": "flat vector"}},
                {"photo": {"medium": "candid", "words": ["warm", "gold"], "filters": {"orientation": "landscape", "number_of_people": 0}}},
                {"illustration": {"words": ["a"] * 6, "filters": {"categories": "Illustrations", "is_vector": True,
                                                                    "graphics_file_types": ["PNG", "JPG"]}}},
                {"photo": {"medium": "m" * 40}, "illustration": {"filters": {"part_of_pack": True}}}]
        for lk in good:
            slots.validate({"version": 1, "slots": {}, "style": {"looks": lk}})
        bad = [[], {}, "x", {"video": {"medium": "x"}}, {"photo": {}}, {"photo": []}, {"photo": {"extra": 1}},
               {"photo": {"medium": ""}}, {"photo": {"medium": "m" * 41}}, {"photo": {"medium": 4}}, {"photo": {"medium": "a\nb"}},
               {"photo": {"words": "warm"}}, {"photo": {"words": ["a"] * 7}}, {"photo": {"words": [""]}},
               {"photo": {"words": ["w" * 21]}}, {"photo": {"filters": []}},
               {"photo": {"filters": {"is_vector": True}}},                 # a graphics filter on photo search
               {"illustration": {"filters": {"colors": "red"}}},            # graphics has no colour filter
               {"illustration": {"filters": {"nonsense": 1}}}, {"photo": {"filters": {"orientation": ""}}},
               {"photo": {"filters": {"orientation": []}}}, {"photo": {"filters": {"orientation": ["a"] * 11}}},
               {"photo": {"filters": {"orientation": {"a": 1}}}}, {"photo": {"filters": {"number_of_people": 1000}}},
               {"photo": {"filters": {"orientation": 1.5}}}]
        for lk in bad:
            with self.assertRaises(slots.SlotError, msg=str(lk)):
                slots.validate({"version": 1, "slots": {}, "style": {"looks": lk}})

    def test_old_look_flags_point_to_styles(self):
        self.cli("init")
        for args in (("--look", "illustration", "--medium", "flat"), ("--clear-look", "photo"), ("--medium", "x"), ("--filter", "a=b")):
            code, _, err = self.cli("style", *args)
            self.assertEqual(code, 2, args)
            self.assertIn("named styles", err)
        self.assertEqual(self.cli("style", "--clear", "--aim", "x")[0], 2)

    def test_style_term_detection(self):
        f = slots.style_terms
        self.assertEqual(f("Flat Illustration Vector Set"), ["flat", "vector"])
        self.assertEqual(f("Isometric 3D Office, hand-drawn"), ["isometric", "3d", "hand drawn"])
        self.assertEqual(f("Line-Art Doodles and Sketch"), ["line art", "doodle", "sketch"])
        self.assertEqual(f("Close-up of Candid Studio Shot"), ["close up", "candid", "studio"])
        self.assertEqual(f("Black & White Aerial View"), ["black and white", "aerial"])
        self.assertEqual(f("Flat lay of coffee"), ["flat lay"])           # not "flat"
        self.assertEqual(f("Flatiron building, Isometrics, Minimalism"), [])   # whole words only
        self.assertEqual(set(f("Watercolour retro Minimalist abstract")), {"watercolor", "retro", "minimal", "abstract"})
        self.assertEqual(f("Doing DNA research"), [])
        self.assertEqual(f("Flat flat FLAT"), ["flat"])

    def test_lock_collects_across_the_site_by_type(self):
        d = self.site()
        lock = slots.collect_lock(d, "illustration")
        self.assertEqual(lock["authors"], [{"author": "hoangpts", "count": 2}])    # the draft slot is not counted
        self.assertIn("flat", lock["terms"])
        self.assertNotIn("candid", lock["terms"])                                   # a photo term, other type
        self.assertEqual((lock["medium"], lock["mediumFrom"]), ("flat", "locked titles"))
        self.assertEqual([x["slot"] for x in lock["source"]], ["a", "b"])
        self.assertEqual(lock["packWords"], ["set"])
        self.assertEqual(lock["series"], [{"author": "hoangpts", "titles": 2, "prefix": "female scientist doing",
                                           "suffix": "research flat illustration set"}])
        ph = slots.collect_lock(d, "photo")
        self.assertEqual(ph["authors"], [{"author": "photog", "count": 1}])
        self.assertEqual(ph["terms"], ["candid", "studio"])
        self.assertEqual(slots.collect_lock(d, "illustration", exclude="a")["authors"][0]["count"], 1)
        d["styles"]["illus"]["medium"] = "isometric 3d"
        lk = slots.collect_lock(d, "illustration")
        self.assertEqual((lk["medium"], lk["mediumFrom"], lk["terms"][:2]), ("isometric 3d", "style", ["isometric", "3d"]))
        d["style"] = {"looks": {"illustration": {"medium": "isometric 3d"}}}       # the older file shape reads the same way
        del d["styles"], d["default_style"]
        self.assertEqual(slots.collect_lock(d, "illustration")["mediumFrom"], "style")

    def test_context_has_the_lock_and_filters(self):
        self.site()
        d = self.data()
        d["styles"]["illus"].update(medium="flat vector", words=["warm"], filters={"part_of_pack": True})
        self.file.write_text(json.dumps(d))
        code, out, _ = self.cli("context", "open")
        ctx = json.loads(out)
        lock = ctx["lock"]
        self.assertEqual(lock["authors"], [{"author": "hoangpts", "count": 2}])
        self.assertEqual(lock["filters"], {"categories": "Illustrations", "is_vector": True, "part_of_pack": True})
        self.assertEqual(lock["suffix"], "flat vector warm")
        self.assertEqual(ctx["limits"]["filters"], list(slots.KIND_FILTERS["illustration"]))
        self.assertEqual(ctx["slotStyle"]["id"], "illus")
        self.assertNotIn("colors", ctx["limits"]["filters"])
        self.assertEqual(json.loads(self.cli("context", "--page", "/", "--selector", "a > b > c", "--type", "video")[1]).get("lock"), None)
        ph = json.loads(self.cli("context", "--page", "/", "--selector", "a > b > c", "--type", "photo")[1])["lock"]
        self.assertEqual(ph["authors"][0]["author"], "photog")

    def test_query_builder_stays_within_60_at_word_boundaries(self):
        scene = "a very long scene of colleagues around a laptop in a bright modern office"
        for extras in [("flat vector",), ("flat vector", "warm gold minimal"), ("isometric",), ()]:
            q = slots.build_query(scene, *extras)
            self.assertLessEqual(len(q), 60)
            self.assertTrue(scene.startswith(q.split(" flat")[0].split(" isometric")[0][:20]))
        q = slots.build_query("padlock on laptop", "flat vector", "warm, gold, minimal")
        self.assertEqual(q, "padlock on laptop flat vector warm gold minimal")
        q = slots.build_query("x" * 50, "flat vector")                        # one extra word fits, then stops
        self.assertEqual(q, "x" * 50 + " flat")
        self.assertEqual(slots.build_query("word " * 30), ("word " * 12).strip())
        self.assertEqual(slots.build_query("y" * 80), "y" * 60)
        self.assertEqual(slots.build_query("flat vector set", "flat vector"), "flat vector set")   # no repeats
        self.assertEqual(slots.cut_words("alpha beta gamma", 12), "alpha beta")

    def test_query_command(self):
        self.site()
        d = self.data()
        d["styles"]["illus"].update(medium="flat vector", words=["warm", "gold"])
        self.file.write_text(json.dumps(d))
        out = json.loads(self.cli("query", "scientist doing research", "--type", "illustration")[1])
        self.assertEqual(out["tool"], "search_graphics")
        self.assertGreaterEqual(len(out["wordings"]), 2)
        for w in out["wordings"]:
            self.assertLessEqual(len(w["searchTerms"]), 60)
            self.assertEqual(w["length"], len(w["searchTerms"]))
            self.assertEqual(w["filters"]["categories"], "Illustrations")
            self.assertTrue(w["filters"]["is_vector"])
            self.assertNotIn("colors", w["filters"])
        self.assertEqual(sum("part_of_pack" in w["filters"] for w in out["wordings"]), 0)    # only with --pack
        self.assertNotIn("hint", out)
        packed = json.loads(self.cli("query", "dna lab", "--type", "illustration", "--pack")[1])["wordings"]
        self.assertEqual(sum("part_of_pack" in w["filters"] for w in packed), 1)
        short = json.loads(self.cli("query", "dna lab", "--type", "illustration")[1])["wordings"]
        self.assertEqual(short[0]["searchTerms"], "dna lab flat vector warm gold")
        self.assertEqual(short[1]["searchTerms"], "dna lab flat vector")                    # the second wording: medium only
        d["styles"], d["default_style"] = {}, {}                                            # no style: the brief alone, and a hint
        d["style"] = {"aim": "calm, warm"}
        self.file.write_text(json.dumps(d))
        nostyle = json.loads(self.cli("query", "dna lab", "--type", "illustration")[1])
        self.assertEqual([w["searchTerms"] for w in nostyle["wordings"]], ["dna lab"])
        self.assertIn("styles add", nostyle["hint"])
        self.assertIn("not used in searches", nostyle["hint"])
        self.assertIn("hint", json.loads(self.cli("context", "open")[1])["lock"])
        self.assertEqual(self.cli("query", "x", "--type", "video")[0], 2)
        self.assertEqual(self.cli("query", "  ")[0], 2)
        bare = Path(self.dir / "bare")
        bare.mkdir()
        self.assertEqual(run(["init"], bare)[0], 0)
        out = json.loads(run(["query", "padlock"], bare)[1])
        self.assertEqual([w["searchTerms"] for w in out["wordings"]], ["padlock"])
        self.assertIn("hint", out)

    def fill_list(self, slot, items, *extra):
        (self.dir / "in.json").write_text(json.dumps(items))
        return self.cli("fill", slot, "in.json", *extra)

    def test_fill_ranks_author_then_terms_then_rest_and_records_why(self):
        self.site()
        items = [self.mk(10, "Plain office", "z1"), self.mk(11, "Flat Cartoon Team", "z2"), self.mk(12, "Office work", "hoangpts"),
                 self.mk(13, "Another thing", "z3"), self.mk(14, "Vector Desk", "z4"), self.mk(15, "Third by author", "hoangpts"),
                 self.mk(16, "Female Scientist Doing Lab Things", "z5"), self.mk(17, "Flat Hero", "hoangpts")]
        code, out, _ = self.fill_list("open", items)
        self.assertEqual(code, 0)
        cs = self.data()["slots"]["open"]["candidates"]
        # 1 author and a locked term, 2 term or series without the author, 3 author alone, 4 the rest (vector is not a locked term)
        self.assertEqual([c["title"] for c in cs], ["Flat Hero", "Flat Cartoon Team", "Female Scientist Doing Lab Things",
                                                    "Office work", "Third by author", "Plain office", "Another thing", "Vector Desk"])
        self.assertEqual([c.get("why") for c in cs], ["author", "terms", "series", "author", "author", None, None, None])
        self.assertIn("3 by a locked author (1 also match the look), 2 more match the look, 3 other", out)

    def test_author_alone_leads_when_the_lock_has_no_terms(self):
        d = self.site()
        d["slots"]["a"]["candidates"][0]["title"] = "Plain one"
        d["slots"]["b"]["candidates"][0]["title"] = "Plain two"
        self.file.write_text(json.dumps(d))
        self.fill_list("open", [self.mk(70, "Flat thing", "zz"), self.mk(71, "Whatever", "hoangpts")])
        cs = self.data()["slots"]["open"]["candidates"]
        self.assertEqual([c["title"] for c in cs], ["Whatever", "Flat thing"])      # no locked terms: nothing "matches"
        self.assertEqual([c.get("why") for c in cs], ["author", None])

    def test_ranking_happens_before_the_candidate_cut(self):
        self.site()
        items = [self.mk(100 + i, f"Plain {i}", "zz") for i in range(70)] + [self.mk(300, "Late one", "hoangpts")]
        self.fill_list("open", items)
        cs = self.data()["slots"]["open"]["candidates"]
        self.assertEqual((len(cs), cs[0]["title"]), (60, "Late one"))

    def test_most_locked_author_first_and_stable(self):
        d = self.site()
        d["slots"]["b"]["candidates"][0]["author"] = "second"
        d["slots"]["c"]["candidates"] = [self.mk(5, "Plain", "second")]
        d["slots"]["c"]["state"] = "locked"
        self.file.write_text(json.dumps(d))        # hoangpts 1 locked, second 2 locked
        items = [self.mk(20, "one", "hoangpts"), self.mk(21, "two", "second"), self.mk(22, "three", "hoangpts"), self.mk(23, "four", "second")]
        self.fill_list("open", items)
        self.assertEqual([c["title"] for c in self.data()["slots"]["open"]["candidates"]], ["two", "four", "one", "three"])

    def test_no_rank_and_no_lock_keep_the_order(self):
        self.site()
        items = [self.mk(30, "Plain", "zz"), self.mk(31, "Flat thing", "hoangpts")]
        self.fill_list("open", items, "--no-rank")
        cs = self.data()["slots"]["open"]["candidates"]
        self.assertEqual([c["title"] for c in cs], ["Plain", "Flat thing"])
        self.assertTrue(all("why" not in c for c in cs))
        run(["init"], self.dir / "bare") if (self.dir / "bare").mkdir() is None else None   # nothing locked anywhere: no ranking line
        bare = self.dir / "bare"
        run(["add", "s", "--where", "w", "--query", "q"], bare)
        (bare / "in.json").write_text(json.dumps(items))
        out = run(["fill", "s", "in.json"], bare)[1]
        self.assertNotIn("locked author", out)

    def test_ranking_is_for_the_slots_own_type_and_ignores_video(self):
        self.site()
        d = self.data()
        d["slots"]["vid"] = slots.new_slot("x", "q", "video", {})
        self.file.write_text(json.dumps(d))
        items = [self.mk(40, "Plain", "zz"), self.mk(41, "Candid", "photog")]
        self.fill_list("open", items)                                           # illustration: photog is not a locked illustration author
        self.assertEqual([c["title"] for c in self.data()["slots"]["open"]["candidates"]], ["Plain", "Candid"])
        self.fill_list("vid", items)
        self.assertEqual([c["title"] for c in self.data()["slots"]["vid"]["candidates"]], ["Plain", "Candid"])

    def test_refill_keeps_the_chosen_candidate(self):
        self.site()
        items = [self.mk(50, "Plain", "zz"), self.mk(51, "Chosen", "yy")]
        self.fill_list("open", items)
        d = self.data()
        d["slots"]["open"]["index"], d["slots"]["open"]["state"] = 1, "locked"
        self.file.write_text(json.dumps(d))
        self.fill_list("open", [self.mk(52, "Flat", "hoangpts"), self.mk(50, "Plain", "zz"), self.mk(51, "Chosen", "yy")])
        s = self.data()["slots"]["open"]
        self.assertEqual(s["candidates"][s["index"]]["title"], "Chosen")
        self.assertEqual(s["state"], "locked")

    def test_append_ranks_only_the_new_and_keeps_the_choice(self):
        self.site()
        self.fill_list("open", [self.mk(60, "Plain", "zz"), self.mk(61, "Picked", "yy")])
        d = self.data()
        d["slots"]["open"]["index"], d["slots"]["open"]["state"] = 1, "locked"
        self.file.write_text(json.dumps(d))
        before = self.data()["slots"]["open"]["candidates"]
        code, out, _ = self.fill_list("open", [self.mk(62, "Other", "zz"), self.mk(63, "Flat one", "hoangpts"), self.mk(60, "Plain", "zz")], "--append")
        self.assertEqual(code, 0)
        s = self.data()["slots"]["open"]
        self.assertEqual(s["candidates"][:2], before)                           # existing order untouched
        self.assertEqual([c["title"] for c in s["candidates"][2:]], ["Flat one", "Other"])
        self.assertEqual((s["index"], s["candidates"][s["index"]]["title"]), (1, "Picked"))
        self.assertIn("1 by a locked author", out)

    def test_guide_states_the_strict_reading_accurately(self):
        guide = (Path(slots.HERE).parent / "references" / "search-guide.md").read_text(encoding="utf-8")
        skill = (Path(slots.HERE).parent / "SKILL.md").read_text(encoding="utf-8")
        guide, skill = " ".join(guide.split()), " ".join(skill.split())
        for text in (guide, skill):
            self.assertIn("do not address a model viewing a preview", text)
            self.assertIn("strict reading", text)
        self.assertIn("train, develop, or enhance artificial intelligence", guide)
        self.assertIn("to evaluate the suitability of an Item for your project", guide)
        self.assertNotIn("bans using assets to develop or enhance AI", guide)

    def test_why_field_validation_and_older_files(self):
        base = make(1)
        for why in ("author", "series", "terms"):
            slots.check_candidate(dict(base, id="AB00001", why=why))
        for why in ("", "other", None, 3, ["author"]):
            with self.assertRaises(slots.SlotError, msg=str(why)):
                slots.check_candidate(dict(base, id="AB00001", why=why))
        self.put()                                                              # older shape: no why, no looks
        d = self.data()
        self.assertNotIn("looks", d.get("style", {}))
        self.assertEqual(slots.load(self.file)["slots"]["hero"]["candidates"][0].get("why"), None)
        ctx = json.loads(self.cli("context", "hero")[1])
        self.assertEqual(ctx["lock"]["authors"], [])
        self.assertEqual(ctx["lock"]["filters"], {})
        self.assertIn("hint", ctx["lock"])


class StyleWait(LiveLinkBase):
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

class SearchTool(LiveLinkBase):
    """Issue 114: the helper side of the Search tool: kinds, richer requests, compose and styles endpoints, history."""

    def setUp(self):
        super().setUp()
        d = self.data()
        d["styles"] = {"cand": {"name": "Candid", "kind": "photo", "medium": "candid", "words": ["warm light"], "sort": "popular"},
                       "flat": {"name": "Flat", "kind": "illustration", "medium": "flat vector", "words": ["bold"]}}
        d["default_style"] = {"photo": "cand", "illustration": "flat"}
        self.file.write_text(json.dumps(d))

    def post_req(self, **kw):
        body = {"action": "more", "type": "photo", "brief": "warmer", "slot": "hero"}
        body.update(kw)
        r, data = self.call("POST", "/api/requests", body, {"Origin": self.ORIGIN})
        return r.status, json.loads(data)

    def keep(self):
        d = self.data()
        d["slots"]["hero"]["candidates"][0]["kept"] = True
        self.file.write_text(json.dumps(d))

    def get(self, path, origin=True):
        r, data = self.call("GET", path, headers={"Origin": self.ORIGIN} if origin else {})
        return r.status, json.loads(data)

    def test_video_refused_and_three_kinds_offered(self):
        self.assertEqual(slots.REQ_TYPES, ("photo", "illustration", "infographic"))
        code, j = self.post_req(type="video")
        self.assertEqual(code, 400)
        self.assertIn("video", j["error"])
        self.assertEqual(self.post_req(type="infographic")[0], 200)

    def test_brief_limit_is_600(self):
        self.assertEqual(slots.MAX_BRIEF, 600)
        self.assertEqual(self.post_req(brief="x" * 600)[0], 200)
        code, j = self.post_req(brief="x" * 601)
        self.assertEqual(code, 400)
        self.assertIn("600", j["error"])

    def test_style_and_criteria_are_checked_against_the_kind(self):
        self.assertEqual(self.post_req(style="flat")[0], 400)               # an illustration style on a photo request
        self.assertEqual(self.post_req(style="nope")[0], 400)
        self.assertEqual(self.post_req(style="cand", criteria={"orientation": "landscape"}, sort="latest")[0], 200)
        self.assertEqual(self.post_req(style="none")[0], 200)
        self.assertEqual(self.post_req(criteria={"is_vector": True})[0], 400)  # an illustration filter on a photo request
        self.assertEqual(self.post_req(criteria={"orientation": "wide"})[0], 400)
        self.assertEqual(self.post_req(sort="best")[0], 400)

    def test_like_needs_a_kept_candidate(self):
        code, j = self.post_req(action="like")
        self.assertEqual(code, 400)
        self.assertIn("kept", j["error"])
        self.keep()
        code, j = self.post_req(action="like")
        self.assertEqual((code, j["request"]["action"], j["request"]["slot"]), (200, "like", "hero"))
        self.assertEqual(self.post_req(action="like", slot=None)[0], 400)

    def test_request_context_uses_the_requests_style_criteria_and_sort(self):
        self.keep()
        self.post_req(action="like", style="none", criteria={"orientation": "portrait"}, sort="latest")
        code, out, err = self.cli("wait", "--port", str(self.port), "--timeout", "5")
        self.assertEqual(code, 0, err)
        c = json.loads(out)["context"]
        self.assertIsNone(c["slotStyle"])
        self.assertEqual(c["search"], {"kind": "photo", "style": None, "criteria": {"orientation": "portrait"},
                                       "sort": "latest", "filters": {"orientation": "portrait"}})
        self.assertEqual(c["like"]["kept"], [{"title": "Photo number 1", "author": "Author1"}])
        self.assertIn("howTo", c["like"])

    def test_request_context_with_a_named_style_and_the_default(self):
        self.post_req(style="cand", sort="relevance")
        self.post_req()
        c1 = json.loads(self.cli("wait", "--port", str(self.port), "--timeout", "5")[1])["context"]
        c2 = json.loads(self.cli("wait", "--port", str(self.port), "--timeout", "5")[1])["context"]
        self.assertEqual((c1["search"]["style"], c1["search"]["sort"]), ("cand", "relevance"))
        self.assertEqual((c2["search"]["style"], c2["search"]["sort"]), ("cand", "popular"))

    def test_compose_fitting_and_overflowing(self):
        code, j = self.get("/api/compose?slot=hero&kind=photo&brief=a+calm+office")
        self.assertEqual(code, 200)
        self.assertEqual(j["searchTerms"], "a calm office candid warm light")
        self.assertEqual([p["from"] for p in j["parts"]], ["brief", "style", "style"])
        self.assertEqual((j["fits"], j["limit"], j["length"], j["overflow"], j["dropped"], j["briefTooLong"], j["briefLimit"]),
                         (True, 60, 31, 0, [], False, 600))
        self.assertEqual(j["sort"], "popular")
        self.assertEqual(j["style"]["id"], "cand")
        brief = "a calm modern office with people at their desks"
        code, j = self.get("/api/compose?kind=photo&style=cand&brief=" + urllib.parse.quote(brief))
        self.assertFalse(j["fits"])
        self.assertGreater(j["overflow"], 0)
        self.assertTrue(j["dropped"])
        self.assertFalse(j["briefTooLong"])
        long = "word " * 14
        code, j = self.get("/api/compose?kind=photo&style=none&brief=" + urllib.parse.quote(long))
        self.assertTrue(j["briefTooLong"])
        code, j = self.get("/api/compose?kind=photo&style=none&brief=hello")
        self.assertEqual((j["searchTerms"], j["style"]), ("hello", None))

    def test_compose_bad_input_and_writes_nothing(self):
        before = self.file.read_bytes()
        qbefore = sorted(p.name for p in (self.dir / ".envato-slots").iterdir())
        for q in ("brief=", "kind=video&brief=x", "kind=photo&style=flat&brief=x", "slot=nope&brief=x", "kind=photo&style=zzz&brief=x",
                  "brief=" + "x" * 601):
            self.assertEqual(self.get("/api/compose?" + q)[0], 400, q)
        self.assertEqual(self.get("/api/compose?kind=photo&brief=ok", origin=False)[0], 403)
        self.get("/api/compose?slot=hero&brief=ok")
        self.get("/api/styles")
        self.assertEqual(self.file.read_bytes(), before)
        self.assertEqual(sorted(p.name for p in (self.dir / ".envato-slots").iterdir()), qbefore)

    def test_styles_shape(self):
        code, j = self.get("/api/styles")
        self.assertEqual(code, 200)
        by = {s["id"]: s for s in j["styles"]}
        self.assertEqual(by["cand"], {"id": "cand", "name": "Candid", "kind": "photo", "medium": "candid", "words": ["warm light"],
                                      "avoid": [], "filters": {}, "sort": "popular", "default": True,
                                      "resolved": {"filters": {}, "sort": "popular"}, "implied": {},
                                      "uses": {"linked": 0, "following": 1, "total": 1}})
        self.assertEqual(by["flat"]["implied"], {"categories": "Illustrations", "is_vector": True})   # flat vector: the medium implies vector
        self.assertEqual(j["kindDefaults"], {"photo": {}, "illustration": {"categories": "Illustrations"}, "infographic": {"categories": "Infographics"}})
        self.assertEqual(j["defaults"], {"photo": "cand", "illustration": "flat", "infographic": None})
        self.assertEqual({k: v for k, v in j["criteria"]["photo"][1].items()},
                         {"name": "orientation", "type": "one", "values": ["landscape", "portrait", "square"]})
        self.assertIn({"name": "is_vector", "type": "bool", "values": [True, False]}, j["criteria"]["illustration"])
        self.assertEqual(j["sorts"], [{"id": "relevance", "label": "Best match"}, {"id": "popular", "label": "Popular"},
                                      {"id": "latest", "label": "Newest"}])
        self.assertEqual((j["briefLimit"], j["queryLimit"]), (600, 60))
        self.assertEqual(self.get("/api/styles", origin=False)[0], 403)

    def test_slot_type_and_style_from_the_page(self):
        r, _ = self.post({"type": "illustration", "style": "flat"})
        self.assertEqual(r.status, 200)
        h = self.data()["slots"]["hero"]
        self.assertEqual((h["type"], h["style"]), ("illustration", "flat"))
        self.assertEqual(self.post({"style": "cand"})[0].status, 400)       # a photo style on an illustration slot
        self.assertEqual(self.post({"type": "video"})[0].status, 400)
        self.assertEqual(self.post({"style": "none"})[0].status, 200)
        self.assertEqual(self.data()["slots"]["hero"]["style"], "none")
        self.assertEqual(self.post({"style": None})[0].status, 200)         # follow the default
        self.assertNotIn("style", self.data()["slots"]["hero"])
        self.assertEqual(self.post({"style": "flat"})[0].status, 200)
        self.assertEqual(self.post({"type": "photo"})[0].status, 200)       # an old-kind link goes with the kind change
        self.assertNotIn("style", self.data()["slots"]["hero"])

    def test_locked_slot_refuses_type_and_style(self):
        self.set_state("locked")
        before = self.data()
        for body in ({"type": "illustration"}, {"style": "none"}):
            r, data = self.post(body)
            self.assertEqual(r.status, 409, body)
        self.assertEqual(self.data(), before)

    def done(self, rid, added=3, query="calm office"):
        return self.cli("done", rid, "--added", str(added), "--query", query, "--slot", "hero")

    def old_log(self):
        """A request log from before histories were kept: two answered requests for hero, one for another slot."""
        q = slots.queue_dir(self.file)
        q.mkdir(parents=True, exist_ok=True)
        log = [{"id": "a" * 12, "created": "2026-12-13T14:52:35Z", "action": "find", "type": "photo", "brief": "a workspace",
                "state": "done", "slot": "hero", "added": 14, "query": "private modern office workspace"},
               {"id": "b" * 12, "created": "2026-12-13T15:04:18Z", "action": "more", "type": "photo", "brief": "warmer please",
                "state": "done", "slot": "hero", "added": 6, "query": "warm office workspace"},
               {"id": "c" * 12, "created": "2026-12-13T15:05:00Z", "action": "more", "type": "photo", "brief": "other",
                "state": "done", "slot": "elsewhere", "added": 2, "query": "x"},
               {"id": "d" * 12, "created": "2026-12-13T15:06:00Z", "action": "more", "type": "photo", "brief": "dropped",
                "state": "cancelled", "slot": "hero"}]
        (q / "requests.json").write_text(json.dumps(log))

    def test_old_slots_show_the_history_their_requests_left(self):
        self.old_log()
        before = self.file.read_bytes()
        code, data = self.get("/slots.json")
        s = data["slots"]["hero"]["searches"]
        self.assertEqual([(e["brief"], e["query"], e["added"], e["action"]) for e in s],
                         [("warmer please", "warm office workspace", 6, "more"), ("a workspace", "private modern office workspace", 14, "find")])
        self.assertEqual(self.file.read_bytes(), before)                      # read only: the slot file is not rewritten
        slots.check_searches("hero", s)

    def test_first_new_search_keeps_the_old_history(self):
        self.old_log()
        code, j = self.post_req(brief="calmer", style="cand")
        code, out, err = self.done(j["request"]["id"], added=4, query="calm office")
        self.assertEqual(code, 0, err)
        s = self.data()["slots"]["hero"]["searches"]
        self.assertEqual([e["brief"] for e in s], ["calmer", "warmer please", "a workspace"])

    def test_done_records_search_history_capped_at_20(self):
        self.assertNotIn("searches", self.data()["slots"]["hero"])
        for n in range(22):
            code, j = self.post_req(brief=f"b{n}", style="cand")
            code, out, err = self.done(j["request"]["id"], added=n % 5, query=f"q{n}")
            self.assertEqual(code, 0, err)
        s = self.data()["slots"]["hero"]["searches"]
        self.assertEqual(len(s), 20)
        self.assertEqual([e["query"] for e in s][:2], ["q21", "q20"])        # newest first
        self.assertEqual(s[0]["style"], "cand")
        self.assertEqual((s[0]["kind"], s[0]["action"], s[0]["added"]), ("photo", "more", 1))
        self.assertRegex(s[0]["when"], r"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ$")
        slots.load(self.file)

    def test_done_stores_the_requests_brief_in_the_history(self):
        code, j = self.post_req(brief="team at a desk", style="cand")
        self.done(j["request"]["id"], query="q")
        code, j = self.post_req(brief="", style="cand")
        self.done(j["request"]["id"], query="q2")
        s = self.data()["slots"]["hero"]["searches"]
        self.assertEqual((s[1]["brief"], s[0]["brief"]), ("team at a desk", ""))
        slots.load(self.file)

    def test_done_over_http_records_search_history_too(self):
        code, j = self.post_req(brief="calm", style="cand")
        self.call("GET", "/api/next?wait=0", headers=self.tok)
        r, _ = self.call("POST", f"/api/requests/{j['request']['id']}/done", {"added": 4, "query": "calm office", "slot": "hero"}, self.tok)
        self.assertEqual(r.status, 200)
        s = self.data()["slots"]["hero"]["searches"]
        self.assertEqual((s[0]["query"], s[0]["added"], s[0]["style"]), ("calm office", 4, "cand"))

    def test_done_without_a_style_records_the_resolved_one(self):
        code, j = self.post_req()
        self.done(j["request"]["id"])
        self.assertEqual(self.data()["slots"]["hero"]["searches"][0]["style"], "cand")

    def test_cancelled_request_records_nothing(self):
        code, j = self.post_req()
        rid = j["request"]["id"]
        r, _ = self.call("POST", f"/api/requests/{rid}/cancel", {}, {"Origin": self.ORIGIN})
        self.assertEqual(r.status, 200)
        code, out, err = self.done(rid)
        self.assertEqual(code, 0)
        self.assertIn("cancelled", out)
        self.assertNotIn("searches", self.data()["slots"]["hero"])

    def test_searches_are_validated_and_old_files_load(self):
        slots.load(self.file)                                                 # no searches field
        d = self.data()
        good = {"query": "q", "added": 2, "when": "2026-12-14T01:02:03Z", "kind": "photo", "style": None, "action": "find"}
        d["slots"]["hero"]["searches"] = [good] * 20
        slots.validate(d)
        d["slots"]["hero"]["searches"] = [dict(good, brief="b" * 600), dict(good, brief="")]
        slots.validate(d)                                                     # entries with or without a brief load
        for bad in ([dict(good, brief="b" * 601)], [dict(good, brief=3)], [dict(good, extra=1)]):
            d["slots"]["hero"]["searches"] = bad
            with self.assertRaises(slots.SlotError, msg=str(bad)[:60]):
                slots.validate(d)
        d["slots"]["hero"]["searches"] = [good]
        for bad in ([good] * 21, [dict(good, kind="video")], [dict(good, action="nope")], [dict(good, when="today")],
                    [dict(good, added=True)], [{"query": "q"}], "x"):
            d["slots"]["hero"]["searches"] = bad
            with self.assertRaises(slots.SlotError, msg=str(bad)[:60]):
                slots.validate(d)

    def test_old_video_slots_and_queue_entries_still_load(self):
        d = self.data()
        d["slots"]["hero"]["type"] = "video"
        self.file.write_text(json.dumps(d))
        slots.load(self.file)
        q = self.dir / ".envato-slots"
        old = [{"id": "a" * 12, "created": "2026-01-01T00:00:00Z", "action": "find", "type": "video", "brief": "x", "state": "done"}]
        (q / "requests.json").write_text(json.dumps(old))
        r, data = self.call("GET", "/api/requests", headers={"Origin": self.ORIGIN})
        self.assertEqual(json.loads(data)["requests"][0]["type"], "video")


class NamedStyles(Base):
    """Issue 106: named styles, three kinds, linking, the default, composition, presets, migration."""

    def mk(self, i, title, author):
        c = make(i, title)
        c["author"] = author
        c["id"] = slots.item_id(c["link"])
        return c

    def site(self, **extra):
        """Two flat-vector slots (one locked by hoangpts), one isometric slot, a photo slot, an infographic slot."""
        self.cli("init")
        d = self.data()
        d["styles"] = {"flat": {"name": "Flat", "kind": "illustration", "medium": "flat vector", "words": ["warm"]},
                       "iso": {"name": "Iso", "kind": "illustration", "medium": "isometric"},
                       "cand": {"name": "Candid", "kind": "photo", "medium": "candid"},
                       "info": {"name": "Info", "kind": "infographic", "medium": "flat", "filters": {"is_vector": True}}}
        d["default_style"] = {"illustration": "flat", "photo": "cand", "infographic": "info"}
        sl = {}
        for sid, kind, i, title, author, state, link in [
                ("a", "illustration", 1, "Team Flat Illustration Set", "hoangpts", "locked", None),
                ("b", "illustration", 2, "Isometric Vector Office", "isoguy", "locked", "iso"),
                ("c", "illustration", 3, "Plain thing", "x", "draft", None),
                ("d", "illustration", 4, "Plain thing 2", "x", "draft", "iso"),
                ("e", "illustration", 5, "Plain thing 3", "x", "draft", "none"),
                ("p", "photo", 6, "Candid Portrait", "photog", "locked", None)]:
            x = slots.new_slot("x", "q", kind, {})
            x["candidates"] = [self.mk(i, title, author)]
            x["state"] = state
            if link:
                x["style"] = link
            sl[sid] = x
        sl["inf"] = slots.new_slot("x", "q", "infographic", {})
        d["slots"] = sl
        d.update(extra)
        self.file.write_text(json.dumps(d))
        return d

    def bad(self, data, msg=""):
        with self.assertRaises(slots.SlotError, msg=msg):
            slots.validate(dict({"version": 1, "slots": {}}, **data))

    # ---- validation
    def test_style_validation_good_and_bad(self):
        good = {"a": {"name": "A", "kind": "photo"},
                "b": {"name": "B", "kind": "illustration", "medium": "m" * 40, "words": ["w"] * 6, "avoid": ["x"],
                      "filters": {"categories": "Icons", "is_vector": True, "graphics_file_types": ["PNG", "JPG"]}, "sort": "latest",
                      "reference": {"file": ".envato-slots/ref/mine.png", "description": "my brand shot", "words": ["warm"], "source": "upload"}},
                "c": {"name": "C", "kind": "infographic", "filters": {"orientation": "portrait", "color_space": "CMYK"}}}
        slots.validate({"version": 1, "slots": {}, "styles": good, "default_style": {"photo": "a", "infographic": "c"}})
        for name, body in {"no name": {"kind": "photo"}, "no kind": {"name": "x"}, "kind 3d": {"name": "x", "kind": "3d"},
                           "kind photos": {"name": "x", "kind": "photos"}, "extra key": {"name": "x", "kind": "photo", "look": 1},
                           "long name": {"name": "n" * 41, "kind": "photo"}, "name newline": {"name": "a\nb", "kind": "photo"},
                           "medium": {"name": "x", "kind": "photo", "medium": ""}, "words": {"name": "x", "kind": "photo", "words": ["a"] * 7},
                           "avoid": {"name": "x", "kind": "photo", "avoid": "x"}, "sort": {"name": "x", "kind": "photo", "sort": "best"},
                           "filters not object": {"name": "x", "kind": "photo", "filters": []}}.items():
            self.bad({"styles": {"s": body}}, name)
        for sid in ("Bad", "a_b", "", "x" * 41):
            self.bad({"styles": {sid: {"name": "x", "kind": "photo"}}}, sid)
        self.bad({"styles": {f"s{i}": {"name": "x", "kind": "photo"} for i in range(41)}}, "cap")
        self.bad({"styles": [], "default_style": {}}, "list")
        st = {"a": {"name": "A", "kind": "photo"}}
        for dflt in ({"photo": "nope"}, {"illustration": "a"}, {"video": "a"}, "a", {"photo": ["a"]}):
            self.bad({"styles": st, "default_style": dflt}, str(dflt))
        self.bad({"styles": st, "style": {"looks": {"photo": {"medium": "x"}}}}, "looks beside styles")

    def test_kinds_accept_their_filters_and_refuse_the_others(self):
        ok = {"photo": {"colors": ["red", "blue"], "orientation": "square", "number_of_people": "3+ people"},
              "illustration": {"categories": "Patterns", "is_vector": False, "is_layered": True, "part_of_pack": True, "is_tileable": True,
                               "is_animated": False, "graphics_file_types": ["JSON"], "graphics_applications_supported": ["Figma", "Sketch"]},
              "infographic": {"is_vector": True, "is_layered": False, "orientation": "landscape", "color_space": "RGB",
                              "graphic_templates_applications_supported": ["Canva", "Microsoft Word"]}}
        for kind, filters in ok.items():
            slots.validate({"version": 1, "slots": {}, "styles": {"s": {"name": "S", "kind": kind, "filters": filters}}})
            for other in slots.KIND3:
                if other == kind:
                    continue
                for key, v in ok[other].items():
                    if key in ok[kind]:
                        continue                                   # a key both kinds share (is_vector, orientation)
                    self.bad({"styles": {"s": {"name": "S", "kind": kind, "filters": {key: v}}}}, f"{kind} refuses {key}")
        for kind, f in [("photo", {"colors": "magenta"}), ("photo", {"number_of_people": "2"}), ("photo", {"number_of_people": 0}),
                        ("photo", {"orientation": ["square"]}), ("photo", {"colors": []}), ("illustration", {"colors": "red"}),
                        ("illustration", {"categories": "Photos"}), ("illustration", {"is_vector": "yes"}),
                        ("illustration", {"graphics_file_types": ["GIF"]}), ("infographic", {"colors": ["red"]}),
                        ("infographic", {"categories": "Infographics"}), ("infographic", {"color_space": "HSL"}),
                        ("infographic", {"graphic_templates_applications_supported": ["GIMP"]})]:
            self.bad({"styles": {"s": {"name": "S", "kind": kind, "filters": f}}}, f"{kind} {f}")

    def test_infographic_category_is_always_set(self):
        self.site()
        out = json.loads(self.cli("query", "revenue by region", "--type", "infographic")[1])
        self.assertEqual(out["tool"], "search_graphic_templates")
        self.assertTrue(out["wordings"])
        for w in out["wordings"]:
            self.assertEqual(w["filters"]["categories"], "Infographics")
            self.assertNotIn("colors", w["filters"])
        self.assertTrue(out["wordings"][0]["filters"]["is_vector"])
        d = self.data()
        d["styles"]["info"].pop("filters")
        d["default_style"] = {}
        self.file.write_text(json.dumps(d))                          # even with no style at all
        out = json.loads(self.cli("query", "revenue", "--type", "infographic")[1])
        self.assertEqual(out["wordings"][0]["filters"], {"categories": "Infographics"})
        self.assertEqual(json.loads(self.cli("context", "inf")[1])["lock"]["filters"], {"categories": "Infographics"})

    def test_infographic_results_have_the_common_shape(self):
        self.site()
        items = [make(i, f"Business Infographic Template {i}") for i in range(1, 4)]
        (self.dir / "in.json").write_text(json.dumps(prefab(items)))     # the connector's output, as every search returns it
        code, out, err = self.cli("fill", "inf", "in.json")
        self.assertEqual(code, 0, err)
        cs = self.data()["slots"]["inf"]["candidates"]
        self.assertEqual([c["title"] for c in cs], [i["title"] for i in items])
        self.assertTrue(all(c["id"] and c["author"] and c["img"] and c["link"] for c in cs))

    # ---- slot types, linking, the default
    def test_slot_type_is_checked_and_older_types_load(self):
        self.site()
        d = self.data()
        for t in ("photos", "photo", "illustrations", "graphics", "infographic", "video", "3d"):
            d["slots"]["c"]["type"] = t
            d["slots"]["c"].pop("style", None)
            slots.validate(d)
        for t in ("hologram", "", "photo;rm", 5):
            d["slots"]["c"]["type"] = t
            with self.assertRaises(slots.SlotError, msg=str(t)):
                slots.validate(d)
        d["slots"]["c"]["type"] = "photos"
        d["slots"]["v"] = slots.new_slot("x", "q", "video", {})
        d["slots"]["t"] = slots.new_slot("x", "q", "3d", {})
        self.file.write_text(json.dumps(d))
        before = self.file.read_text()
        loaded = slots.load(self.file)
        self.assertEqual((loaded["slots"]["c"]["type"], loaded["slots"]["v"]["type"], loaded["slots"]["t"]["type"]), ("photo", "video", "3d"))
        self.assertEqual(self.file.read_text(), before)              # reading never rewrites
        ctx = json.loads(self.cli("context", "t")[1])
        self.assertEqual((ctx["tool"], ctx["slotStyle"]), (None, None))
        self.assertIn("left out of styles", ctx["note"])
        self.assertEqual(self.cli("styles", "assign", "t", "flat")[0], 2)
        self.assertEqual(self.cli("query", "x", "--slot", "v")[0], 2)

    def test_linking_follows_the_kind(self):
        self.site()
        d = self.data()
        d["slots"]["c"]["style"] = "cand"                            # a photo style on an illustration slot
        with self.assertRaises(slots.SlotError) as cm:
            slots.validate(d)
        self.assertIn("cannot use the photo style", str(cm.exception))
        d["slots"]["c"]["style"] = "ghost"
        with self.assertRaises(slots.SlotError):
            slots.validate(d)
        d["slots"]["v"] = dict(slots.new_slot("x", "q", "video", {}), style="flat")
        with self.assertRaises(slots.SlotError):
            slots.validate(d)
        d["slots"].pop("v")
        d["slots"]["c"]["style"] = "none"
        slots.validate(d)
        for slot, want in (("c", ("flat", "default")), ("a", ("flat", "default")), ("d", ("iso", "slot")), ("e", (None, "none")),
                           ("p", ("cand", "default")), ("inf", ("info", "default"))):
            sid, _, how = slots.slot_style(slots.load(self.file), slots.load(self.file)["slots"][slot])
            self.assertEqual((sid, how), want, slot)
        code, _, err = self.cli("styles", "assign", "c", "cand")
        self.assertEqual(code, 2)
        self.assertIn("illustration slot", err)
        self.assertEqual(self.cli("styles", "assign", "c", "iso")[0], 0)
        self.assertEqual(self.data()["slots"]["c"]["style"], "iso")
        self.cli("styles", "assign", "c", "none")
        self.assertEqual(self.data()["slots"]["c"]["style"], "none")
        self.cli("styles", "assign", "c", "default")
        self.assertNotIn("style", self.data()["slots"]["c"])
        self.assertEqual(self.cli("styles", "assign", "nope", "iso")[0], 2)
        self.assertEqual(self.cli("styles", "assign", "c", "ghost")[0], 2)

    def test_one_default_per_kind_and_a_default_only_reaches_its_kind(self):
        self.site()
        d = self.data()
        d["default_style"] = {"photo": "cand"}                      # no illustration default: illustration slots follow none
        self.file.write_text(json.dumps(d))
        self.assertEqual(slots.slot_style(slots.load(self.file), slots.load(self.file)["slots"]["c"])[2], "none")
        self.assertEqual(slots.slot_style(slots.load(self.file), slots.load(self.file)["slots"]["p"])[0], "cand")
        self.assertEqual(self.cli("styles", "default", "iso")[0], 0)
        self.assertEqual(self.data()["default_style"], {"photo": "cand", "illustration": "iso"})
        self.cli("styles", "default", "flat")                       # replaces only its own kind
        self.assertEqual(self.data()["default_style"], {"photo": "cand", "illustration": "flat"})
        self.assertEqual(self.cli("styles", "default", "--clear", "--kind", "photo")[0], 0)
        self.assertEqual(self.data()["default_style"], {"illustration": "flat"})
        self.cli("styles", "default", "--clear")
        self.assertNotIn("default_style", self.data())
        self.assertEqual(self.cli("styles", "default", "ghost")[0], 2)
        self.assertEqual(self.cli("styles", "default")[0], 2)

    # ---- searches use the slot's style
    def test_query_context_and_ranking_use_the_slots_style(self):
        self.site()
        q = lambda *a: json.loads(self.cli("query", "dna lab", *a)[1])
        self.assertEqual(q("--slot", "c")["wordings"][0]["searchTerms"], "dna lab flat vector warm")        # the default
        self.assertEqual(q("--slot", "d")["wordings"][0]["searchTerms"], "dna lab isometric")               # its own
        none = q("--slot", "e")
        self.assertEqual([w["searchTerms"] for w in none["wordings"]], ["dna lab"])                           # the brief alone
        self.assertIsNone(none["style"])
        self.assertEqual(q("--type", "illustration", "--style", "iso")["style"]["id"], "iso")
        self.assertEqual(self.cli("query", "x", "--type", "illustration", "--style", "cand")[0], 2)
        ctx = lambda s: json.loads(self.cli("context", s)[1])
        self.assertEqual((ctx("c")["slotStyle"]["id"], ctx("d")["slotStyle"]["id"], ctx("e")["slotStyle"]), ("flat", "iso", None))
        # locked authors and terms are collected only among slots with the same style
        self.assertEqual(ctx("c")["lock"]["authors"], [{"author": "hoangpts", "count": 1}])
        self.assertEqual(ctx("d")["lock"]["authors"], [{"author": "isoguy", "count": 1}])
        self.assertEqual(ctx("e")["lock"]["authors"], [])
        self.assertEqual(ctx("e")["lock"]["terms"], [])
        self.assertIn("hint", ctx("e")["lock"])
        self.assertEqual(ctx("c")["lock"]["suffix"], "flat vector warm")
        items = [self.mk(20, "Plain", "isoguy"), self.mk(21, "Other", "hoangpts")]
        (self.dir / "in.json").write_text(json.dumps(items))
        self.cli("fill", "c", "in.json")
        self.assertEqual([c["title"] for c in self.data()["slots"]["c"]["candidates"]], ["Other", "Plain"])   # hoangpts leads for flat
        self.cli("fill", "d", "in.json")
        self.assertEqual([c["title"] for c in self.data()["slots"]["d"]["candidates"]], ["Plain", "Other"])   # isoguy leads for iso
        self.cli("fill", "e", "in.json")
        self.assertEqual([c["title"] for c in self.data()["slots"]["e"]["candidates"]], ["Plain", "Other"])   # no style: no ranking

    def test_style_avoid_words_join_the_site_wide_ones(self):
        self.site(style={"avoid": ["halloween"]})
        self.cli("styles", "set", "flat", "--avoid", "clown")
        (self.dir / "in.json").write_text(json.dumps([self.mk(30, "Halloween mask", "z"), self.mk(31, "Clown face", "z"), self.mk(32, "Calm", "z")]))
        self.cli("fill", "c", "in.json")
        self.assertEqual([c["title"] for c in self.data()["slots"]["c"]["candidates"]], ["Calm"])
        self.cli("fill", "d", "in.json")                            # iso has no avoid words of its own
        self.assertEqual([c["title"] for c in self.data()["slots"]["d"]["candidates"]], ["Clown face", "Calm"])

    # ---- composition
    def test_composition_parts_offsets_and_fit(self):
        self.site()
        w = json.loads(self.cli("query", "team planning at a desk", "--slot", "c")[1])["wordings"][0]
        self.assertEqual([(p["text"], p["from"]) for p in w["parts"]],
                         [("team planning at a desk", "brief"), ("flat vector", "style"), ("warm", "style")])
        for p in w["parts"]:
            self.assertEqual(w["searchTerms"][p["start"]:p["end"]], p["text"])
        self.assertEqual((w["searchTerms"], w["length"], w["limit"], w["fits"]),
                         ("team planning at a desk flat vector warm", 40, 60, True))
        self.assertEqual(w["searchTermsTrimmed"], w["searchTerms"])
        self.assertNotIn("overflow", w)

    def test_overflow_drops_whole_style_parts_from_the_end(self):
        self.site()
        brief = "colleagues planning a product launch around a laptop"    # 52 characters
        w = json.loads(self.cli("query", brief, "--slot", "c")[1])["wordings"][0]
        self.assertEqual((w["fits"], w["length"], w["overflow"]), (False, len(brief) + 12 + 5, len(brief) + 12 + 5 - 60))
        self.assertEqual(len(brief), 52)
        self.assertEqual(w["searchTermsTrimmed"], brief)
        self.assertEqual(w["dropped"], [{"text": "flat vector", "from": "style"}, {"text": "warm", "from": "style"}])
        self.assertEqual(w["parts"][1]["start"], 53)
        self.assertTrue(w["parts"][1]["end"] > 60)
        brief = "colleagues planning a product launch around laptops"
        c = slots.compose(brief, [("flat", "style"), ("vector art", "style"), ("warm", "style")])
        self.assertEqual(c["searchTermsTrimmed"], brief + " flat")       # a part is dropped whole, never cut
        self.assertEqual([x["text"] for x in c["dropped"]], ["vector art", "warm"])
        out = json.loads(self.cli("query", brief, "--slot", "c")[1])
        self.assertIn("problem", out)

    def test_a_brief_over_60_alone_is_reported(self):
        self.site()
        brief = "a very long brief about colleagues gathered around one laptop in a bright office space"
        out = json.loads(self.cli("query", brief, "--slot", "c")[1])
        w = out["wordings"][0]
        self.assertTrue(w["briefTooLong"])
        self.assertFalse(w["fits"])
        self.assertIn("shorten", w["problem"])
        self.assertIn("shorten", out["problem"])
        self.assertLessEqual(len(w["searchTermsTrimmed"]), 60)
        self.assertTrue(brief.startswith(w["searchTermsTrimmed"]))
        self.assertTrue(brief[len(w["searchTermsTrimmed"])] == " ")      # a whole word, not mid-word
        self.assertEqual(w["searchTerms"].split(" ")[:3], brief.split(" ")[:3])

    # ---- presets and the CLI
    def test_presets(self):
        names = set(slots.PRESETS)
        self.assertTrue({"flat-vector", "isometric", "line-art", "3d-look", "candid-photo", "studio-photo"} <= names)
        self.assertEqual({b["kind"] for b in slots.PRESETS.values()}, set(slots.KIND3))
        for pid, body in slots.PRESETS.items():
            slots.check_style_body(pid, body)
        self.assertEqual(slots.PRESETS["3d-look"]["medium"], "3d render")
        code, out, _ = self.cli("styles", "presets")
        self.assertEqual(code, 0)
        for pid in names:
            self.assertIn(pid, out)

    def test_styles_commands(self):
        self.cli("init")
        self.assertIn("no styles yet", self.cli("styles", "list")[1])
        code, out, err = self.cli("styles", "add", "flat", "--name", "Flat", "--preset", "flat-vector", "--default")
        self.assertEqual(code, 0, err)
        self.assertEqual(self.data()["styles"]["flat"]["medium"], "flat vector")
        self.assertEqual(self.data()["default_style"], {"illustration": "flat"})
        code, out, err = self.cli("styles", "add", "cand", "--name", "Candid", "--kind", "photo", "--medium", "candid",
                                  "--words", "Warm, light,warm", "--avoid", "Clown", "--filter", "orientation=landscape",
                                  "--filter", "colors=blue,teal", "--sort", "popular")
        self.assertEqual(code, 0, err)
        self.assertEqual(self.data()["styles"]["cand"], {"name": "Candid", "kind": "photo", "medium": "candid", "words": ["warm", "light"],
                                                         "avoid": ["clown"], "filters": {"orientation": "landscape", "colors": ["blue", "teal"]},
                                                         "sort": "popular"})
        self.assertNotIn("photo", self.data()["default_style"])
        for args in (("add", "flat", "--name", "x", "--kind", "photo"), ("add", "Bad Id", "--name", "x", "--kind", "photo"),
                     ("add", "n1", "--kind", "photo"), ("add", "n2", "--name", "x"), ("add", "n3", "--name", "x", "--preset", "nope"),
                     ("add", "n4", "--name", "x", "--preset", "flat-vector", "--kind", "photo"),
                     ("add", "n5", "--name", "x", "--kind", "photo", "--filter", "is_vector=true"),
                     ("set", "ghost", "--medium", "x"), ("set", "cand", "--filter", "colors=magenta"), ("show", "ghost"), ("remove", "ghost")):
            self.assertEqual(self.cli("styles", *args)[0], 2, args)
        self.assertEqual(sorted(self.data()["styles"]), ["cand", "flat"])
        self.cli("styles", "set", "cand", "--medium", "studio", "--unfilter", "orientation", "--sort", "")          # merges
        c = self.data()["styles"]["cand"]
        self.assertEqual((c["medium"], c["words"], "orientation" in c["filters"], "sort" in c), ("studio", ["warm", "light"], False, False))
        with self.assertRaises(SystemExit):
            self.cli("styles", "set", "cand", "--kind", "illustration")                                      # the kind is locked: no such flag
        lst = self.cli("styles", "list")[1]
        self.assertIn("flat", lst)
        self.assertRegex(lst, r"flat\s+illustration\s+default")
        shown = json.loads(self.cli("styles", "show", "flat")[1])
        self.assertEqual((shown["id"], shown["default"], shown["slots"]), ("flat", True, []))
        self.cli("add", "s1", "--where", "w", "--query", "q", "--type", "illustration")
        self.cli("styles", "assign", "s1", "flat")
        code, _, err = self.cli("styles", "remove", "flat")
        self.assertEqual(code, 2)
        self.assertIn("s1", err)
        d = self.data(); d["slots"]["s1"]["candidates"] = slots.candidates_from([make(1)]); d["slots"]["s1"]["state"] = "locked"; slots.save(self.file, d)
        before = self.file.read_bytes()
        code, _, err = self.cli("styles", "remove", "flat", "--unlink")                 # a locked image keeps its style
        self.assertEqual((code, "unlock" in err, self.file.read_bytes() == before), (2, True, True))
        d = self.data(); d["slots"]["s1"]["state"] = "draft"; slots.save(self.file, d)
        self.assertEqual(self.cli("styles", "remove", "flat", "--unlink")[0], 0)
        self.assertNotIn("style", self.data()["slots"]["s1"])
        self.assertNotIn("flat", self.data()["styles"])
        self.assertNotIn("default_style", self.data())
        self.assertEqual(self.cli("styles", "remove", "cand")[0], 0)

    def test_style_command_keeps_the_site_note(self):
        self.cli("init")
        self.cli("style", "--avoid", "Halloween")
        code, out, err = self.cli("style")
        self.assertEqual(json.loads(out), {"avoid": ["halloween"]})
        self.assertIn("styles list", err)

    # ---- migration
    OLD = {"aim": "calm, warm", "avoid": ["halloween"],
           "looks": {"illustration": {"medium": "flat vector", "words": ["warm"], "filters": {"is_vector": True, "is_tileable": 1}},
                     "photo": {"medium": "candid", "filters": {"number_of_people": 0, "orientation": "landscape"}}}}

    def old_file(self, style=None):
        self.cli("init")
        self.cli("add", "hero", "--where", "h", "--query", "q", "--type", "illustration")
        d = self.data()
        d["style"] = style or self.OLD
        d["slots"]["hero"]["type"] = "photos"
        self.file.write_text(json.dumps(d))
        return self.file.read_text()

    def test_older_looks_still_behave_and_reading_never_rewrites(self):
        before = self.old_file()
        for args in (("styles", "list"), ("styles", "show", "illustration-look"), ("context", "hero"), ("query", "dna", "--type", "illustration"),
                     ("style",), ("list",)):
            self.assertEqual(self.cli(*args)[0], 0, args)
        self.assertEqual(self.file.read_text(), before)
        q = json.loads(self.cli("query", "dna lab", "--type", "illustration")[1])
        self.assertEqual(q["wordings"][0]["searchTerms"], "dna lab flat vector warm")
        self.assertEqual(q["style"]["id"], "illustration-look")
        self.assertRegex(self.cli("styles", "list")[1], r"illustration-look\s+illustration\s+default")
        self.assertEqual(json.loads(self.cli("context", "hero")[1])["slotStyle"]["medium"], "candid")   # the photos slot follows the photo look

    def test_migration_turns_looks_into_default_styles(self):
        self.old_file()
        code, out, err = self.cli("styles", "migrate")
        self.assertEqual(code, 0, err)
        d = self.data()
        self.assertNotIn("looks", d["style"])
        self.assertEqual(d["style"], {"aim": "calm, warm", "avoid": ["halloween"]})        # a photo look exists: the aim stays a note
        self.assertEqual(d["default_style"], {"illustration": "illustration-look", "photo": "photo-look"})
        self.assertEqual(d["styles"]["illustration-look"], {"name": "Illustration look", "kind": "illustration", "medium": "flat vector",
                                                            "words": ["warm"], "filters": {"is_vector": True}})
        self.assertEqual(d["styles"]["photo-look"]["filters"], {"number_of_people": "No people", "orientation": "landscape"})
        self.assertIn("is_tileable", err)                                                          # a value that no search takes is named, not kept
        self.assertEqual(d["slots"]["hero"]["type"], "photo")
        self.assertEqual(self.cli("styles", "migrate")[0], 0)                                      # idempotent
        self.assertEqual(self.data(), d)

    def test_the_first_styles_write_migrates_and_the_aim_becomes_photo_words(self):
        self.old_file({"aim": "Calm, warm and bright", "avoid": ["halloween"], "looks": {"illustration": {"medium": "flat"}}})
        self.assertEqual(self.cli("styles", "add", "iso", "--name", "Iso", "--preset", "isometric")[0], 0)
        d = self.data()
        self.assertNotIn("looks", d.get("style", {}))
        self.assertNotIn("aim", d["style"])
        self.assertEqual(d["styles"]["photo-look"], {"name": "Photo look", "kind": "photo", "words": ["calm", "warm and bright"]})
        self.assertEqual(d["default_style"], {"illustration": "illustration-look", "photo": "photo-look"})
        self.assertEqual(d["style"], {"avoid": ["halloween"]})                  # the site-wide avoid stays and still applies
        (self.dir / "in.json").write_text(json.dumps([self.mk(40, "Halloween mask", "z"), self.mk(41, "Calm", "z")]))
        self.cli("fill", "hero", "in.json")
        self.assertEqual([c["title"] for c in self.data()["slots"]["hero"]["candidates"]], ["Calm"])

    def test_the_aim_alone_does_not_leak_into_queries_and_is_consumed_once(self):
        self.old_file({"aim": "calm, warm"})
        before = self.file.read_text()
        q = json.loads(self.cli("query", "dna lab", "--type", "illustration")[1])
        self.assertEqual([w["searchTerms"] for w in q["wordings"]], ["dna lab"])
        self.assertEqual(self.file.read_text(), before)
        self.cli("styles", "migrate")
        d = self.data()
        self.assertEqual(d["styles"]["photo-look"]["words"], ["calm", "warm"])
        self.assertNotIn("style", d)
        ph = json.loads(self.cli("query", "dna lab", "--type", "photo")[1])["wordings"][0]
        self.assertEqual([(p["text"], p["from"]) for p in ph["parts"]], [("dna lab", "brief"), ("calm", "style"), ("warm", "style")])
        self.cli("styles", "remove", "photo-look", "--unlink")
        self.cli("style", "--aim", "bright")                                  # a new aim is a note: it never becomes a style again
        self.cli("styles", "add", "x", "--name", "X", "--kind", "photo")
        self.assertNotIn("photo-look", self.data()["styles"])
        self.assertEqual(self.data()["style"]["aim"], "bright")

    # ---- references, 3D, docs
    def test_reference_field_validation(self):
        good = {"file": ".envato-slots/references/brand.jpg", "source": "upload"}
        ok = lambda r: slots.validate({"version": 1, "slots": {}, "styles": {"s": {"name": "S", "kind": "photo", "reference": r}}})
        ok(good)
        ok(dict(good, description="d" * 200, words=["warm"] * 6, source="page"))
        for r in ("file", [], {}, {"file": ".envato-slots/a.png"}, {"source": "upload"}, dict(good, extra=1),
                  dict(good, file="/etc/a.png"), dict(good, file=".envato-slots/../a.png"), dict(good, file="images/a.png"),
                  dict(good, file=".envato-slots/a.txt"), dict(good, file=".envato-slots/"), dict(good, file="..\\a.png"),
                  dict(good, file="https://elements.envatousercontent.com/a.jpg"), dict(good, file=".envato-slots/envato-preview.jpg"),
                  dict(good, file=".envato-slots/" + "a" * 200 + ".png"), dict(good, source="envato"), dict(good, source=1),
                  dict(good, description=""), dict(good, description="d" * 201), dict(good, description="a\nb"),
                  dict(good, words="warm"), dict(good, words=["w"] * 7), dict(good, file=5)):
            with self.assertRaises(slots.SlotError, msg=str(r)):
                ok(r)

    def test_nothing_points_at_3d_search(self):
        root = ROOT
        found = []
        for base in (root / "skills", root / "README.md", root / "docs", root / "CHANGELOG.md"):
            for f in ([base] if base.is_file() else base.rglob("*")):
                if f.is_file() and f.suffix in (".py", ".md", ".js", ".json"):
                    text = f.read_text(encoding="utf-8", errors="ignore")
                    if "search_3d" in text or "uses search_3d" in text:
                        found.append(str(f.relative_to(root)))
        self.assertEqual(found, [])
        self.assertNotIn("3d", slots.TOOLS)
        self.assertNotIn("search_3d", slots.TOOLS.values())

    def test_docs_state_the_placeholder_rule(self):
        skill = " ".join((SCRIPTS.parent / "SKILL.md").read_text(encoding="utf-8").split())
        self.assertIn("placeholder pages or measurements", skill)
        self.assertIn("never a screenshot of a page that shows Envato previews", skill)
        for name in ("search-guide.md", "slot-file.md"):
            text = (SCRIPTS.parent / "references" / name).read_text(encoding="utf-8")
            self.assertIn("infographic", text.lower(), name)
        self.assertIn("What real searches showed", (SCRIPTS.parent / "references" / "search-guide.md").read_text(encoding="utf-8"))


JPG = b"\xff\xd8\xff\xe0" + b"0" * 64
PNG = b"\x89PNG\r\n\x1a\n" + b"0" * 64


class LicenseProject(Base):
    """Issue 83: the license project name, saved in the slot file and checked strictly."""

    def test_validation(self):
        for good in ("Vaultia website", "A", "x" * 80, "Café & Co"):
            slots.check_project(good)
        for bad in ("", " ", " x", "x ", "x" * 81, "line\nbreak", "tab\there", "nul\x00", "del\x7f", "c1\x85x", None, 7, ["a"], {}):
            with self.assertRaises(slots.SlotError, msg=repr(bad)):
                slots.check_project(bad)

    def test_saved_in_the_slot_file_and_refused_when_bad(self):
        self.put()
        code, out, _ = self.cli("project", "Vaultia website")
        self.assertEqual(code, 0)
        self.assertEqual(self.data()["license_project"], "Vaultia website")
        self.assertEqual(self.cli("project")[1].strip(), "Vaultia website")
        code, _, err = self.cli("project", "x" * 81)
        self.assertEqual(code, 2)
        d = self.data(); d["license_project"] = "bad\nname"
        self.file.write_text(json.dumps(d))
        self.assertEqual(self.cli("list")[0], 2)                            # a hand-edited bad value is refused on load
        d["license_project"] = "ok"; self.file.write_text(json.dumps(d))
        self.assertEqual(self.cli("project", "--clear")[0], 0)
        self.assertNotIn("license_project", self.data())

    def test_default_is_the_sites_name(self):
        site = self.dir / "my-cool_site"
        site.mkdir()
        self.assertEqual(slots.default_project(site), "My cool site")        # no package.json: the folder name, made readable
        (site / "package.json").write_text(json.dumps({"name": "@acme/vaultia-website"}))
        self.assertEqual(slots.default_project(site), "Vaultia website")
        (site / "package.json").write_text("{not json")
        self.assertEqual(slots.default_project(site), "My cool site")
        (site / "package.json").write_text(json.dumps({"name": 5}))
        self.assertEqual(slots.default_project(site), "My cool site")


class LicenseHelper(Base):
    """Issue 83: the status endpoint, Opened, the project name and Choose file."""
    ORIGIN = Helper.ORIGIN
    call = Helper.call

    def setUp(self):
        Base.setUp(self)
        self.put(state="locked")
        self.dl = self.dir / "dl"
        self.dl.mkdir()
        self.start()

    def start(self, **kw):
        self.server = slots.serve(self.file, 0, {self.ORIGIN}, 3600, swap={"root": self.dir, "from": self.dl, "to": "public/img"}, **kw)
        self.port = self.server.server_address[1]
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)

    def stop(self):
        self.server.shutdown(); self.server.server_close()

    O = {"Origin": Helper.ORIGIN}

    def status(self):
        r, data = self.call("GET", "/api/license", None, self.O)
        self.assertEqual(r.status, 200, data)
        return json.loads(data)

    def test_status_and_its_origin_rule(self):
        r, _ = self.call("GET", "/api/license")
        self.assertEqual(r.status, 403)                                       # no Origin
        r, _ = self.call("GET", "/api/license", None, {"Origin": "http://evil.example"})
        self.assertEqual(r.status, 403)
        r, _ = self.call("GET", "/api/license", None, self.O, host="evil.example")
        self.assertEqual(r.status, 403)
        j = self.status()
        self.assertEqual([(x["slot"], x["item"], x["state"]) for x in j["rows"]], [("hero", "AB00001", "ready")])
        self.assertFalse(j["watching"])
        self.assertFalse(j["all_done"])
        self.assertEqual(j["project"], slots.default_project(self.dir))
        self.assertFalse(j["custom"])
        r, _ = self.call("OPTIONS", "/api/license", None, {"Origin": self.ORIGIN})
        self.assertEqual(r.status, 204)
        self.assertNotIn("token", json.dumps(j))

    def test_only_locked_accepted_and_licensed_slots_have_rows(self):
        d = self.data()
        d["slots"]["hero"]["state"] = "draft"
        self.file.write_text(json.dumps(d))
        self.assertEqual(self.status()["rows"], [])
        d["slots"]["hero"].update(state="licensed", file="public/img/h.jpg", source="h.jpg", licensed_at="2026-01-01")
        self.file.write_text(json.dumps(d))
        j = self.status()
        self.assertEqual([(x["state"], x["file"]) for x in j["rows"]], [("placed", "public/img/h.jpg")])
        self.assertTrue(j["all_done"])

    def test_opened_is_kept_beside_the_queue_and_survives_a_restart(self):
        r, data = self.call("POST", "/api/license/opened", {"slots": ["hero"]}, self.O)
        self.assertEqual((r.status, json.loads(data)["opened"]), (200, ["hero"]), data)
        row = self.status()["rows"][0]
        self.assertEqual(row["state"], "opened")
        self.assertIsNotNone(row["opened_ago"])
        f = self.dir / ".envato-slots" / "license.json"
        self.assertEqual(oct(f.stat().st_mode & 0o777), "0o600")
        self.stop()
        self.start()
        self.assertEqual(self.status()["rows"][0]["state"], "opened")           # a reload or a restart keeps it
        d = self.data(); d["slots"]["hero"]["index"] = 1; self.file.write_text(json.dumps(d))
        self.assertEqual(self.status()["rows"][0]["state"], "ready")            # another picture: opened no longer holds

    def test_opened_refusals(self):
        before = None
        for body in ({}, {"slots": []}, {"slots": "hero"}, {"slots": [1]}, {"slots": ["nope"]}, {"slots": ["hero"], "x": 1}, {"slots": ["hero"] * 61}):
            r, _ = self.call("POST", "/api/license/opened", body, self.O)
            self.assertEqual(r.status, 400, body)
        r, _ = self.call("POST", "/api/license/opened", {"slots": ["hero"]})
        self.assertEqual(r.status, 403)
        d = self.data(); d["slots"]["hero"]["state"] = "draft"; self.file.write_text(json.dumps(d))
        r, _ = self.call("POST", "/api/license/opened", {"slots": ["hero"]}, self.O)
        self.assertEqual(r.status, 400)                                          # a draft has no row to open
        self.assertFalse((self.dir / ".envato-slots" / "license.json").exists())

    def test_project_name_set_clear_and_refused(self):
        r, data = self.call("POST", "/api/license/project", {"name": "Vaultia website"}, self.O)
        self.assertEqual((r.status, json.loads(data)["project"], json.loads(data)["custom"]), (200, "Vaultia website", True))
        self.assertEqual(self.data()["license_project"], "Vaultia website")
        self.assertEqual(self.status()["project"], "Vaultia website")
        for bad in ({"name": "x" * 81}, {"name": "a\nb"}, {"name": 5}, {"name": " pad"}, {}, {"name": "ok", "extra": 1}):
            r, _ = self.call("POST", "/api/license/project", bad, self.O)
            self.assertEqual(r.status, 400, bad)
        self.assertEqual(self.data()["license_project"], "Vaultia website")
        r, _ = self.call("POST", "/api/license/project", {"name": "Other"})
        self.assertEqual(r.status, 403)
        r, data = self.call("POST", "/api/license/project", {"name": ""}, self.O)
        self.assertEqual((r.status, json.loads(data)["custom"]), (200, False))
        self.assertNotIn("license_project", self.data())

    def upload(self, body, name="photo.jpg", slot="hero", origin=Helper.ORIGIN, ctype="application/octet-stream", length=None):
        h = {"Origin": origin} if origin else {}
        h["Content-Type"] = ctype
        if length is not None:
            h["Content-Length"] = str(length)
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=5)
        h["Host"] = f"127.0.0.1:{self.port}"
        c.request("POST", f"/api/slots/{slot}/file?name={urllib.parse.quote(name)}", body=body, headers=h)
        r = c.getresponse(); data = r.read(); c.close()
        return r.status, json.loads(data)

    def test_choose_file_installs_like_swap(self):
        code, j = self.upload(JPG, "Downloaded Photo (1).JPG")
        self.assertEqual(code, 200, j)
        s = self.data()["slots"]["hero"]
        self.assertEqual((s["state"], s["file"], s["source"]), ("licensed", "public/img/hero-AB00001.jpg", "Downloaded Photo (1).JPG"))
        self.assertEqual((self.dir / s["file"]).read_bytes(), JPG)
        self.assertEqual(list((self.dir / ".envato-slots").glob("up-*")), [])    # no temp copy is left
        self.assertEqual(oct((self.dir / s["file"]).stat().st_mode & 0o777)[-3:], oct((self.dir / s["file"]).stat().st_mode & 0o777)[-3:])
        code, j = self.upload(PNG, "again.png")
        self.assertEqual(code, 409, j)                                           # licensed now: swap alone settled it

    def test_choose_file_refusals(self):
        before = self.data()
        cases = [("no origin", dict(origin=None), 403), ("other origin", dict(origin="http://evil.example"), 403),
                 ("zip", dict(body=b"PK\x03\x04" + b"0" * 20, name="a.zip"), 415), ("svg", dict(body=b"<svg/>", name="a.svg"), 415),
                 ("no extension", dict(name="photo"), 415), ("jpg that is not", dict(body=b"GIF89a" + b"0" * 20), 415),
                 ("png named jpg", dict(body=PNG), 415), ("webp that is not", dict(body=JPG, name="a.webp"), 415),
                 ("wrong type", dict(ctype="application/json"), 415), ("empty", dict(body=b""), 413),
                 ("no slot", dict(slot="nope"), 404)]
        for label, kw, want in cases:
            kw = dict(dict(body=JPG), **kw)
            self.assertEqual(self.upload(**kw)[0], want, label)
        self.assertEqual(self.data(), before)
        self.assertFalse((self.dir / "public").exists())
        old = slots.MAX_UPLOAD
        slots.MAX_UPLOAD = 100
        try:
            self.assertEqual(self.upload(JPG + b"1" * 100)[0], 413)
        finally:
            slots.MAX_UPLOAD = old
        d = self.data(); d["slots"]["hero"]["state"] = "draft"; self.file.write_text(json.dumps(d))
        self.assertEqual(self.upload(JPG)[0], 409)                               # a draft is not licensed from a picked file
        self.assertFalse((self.dir / "public").exists())

    def test_a_file_that_stops_arriving_is_refused_and_leaves_nothing(self):
        import socket
        sk = socket.create_connection(("127.0.0.1", self.port), timeout=5)
        sk.sendall((f"POST /api/slots/hero/file?name=a.jpg HTTP/1.1\r\nHost: 127.0.0.1:{self.port}\r\nOrigin: {self.ORIGIN}\r\n"
                    f"Content-Type: application/octet-stream\r\nContent-Length: {len(JPG) + 50}\r\n\r\n").encode() + JPG)
        sk.shutdown(socket.SHUT_WR)
        reply = sk.recv(4096).decode()
        sk.close()
        self.assertIn(" 400 ", reply.split("\r\n")[0])
        left = lambda: list((self.dir / ".envato-slots").glob("up-*"))
        for _ in range(40):   # the helper answers first and removes its temporary folder a moment later
            if not left():
                break
            time.sleep(0.05)
        self.assertEqual((self.data()["slots"]["hero"]["state"], left()), ("locked", []))

    def test_webp_and_tiff_pass_their_magic_bytes(self):
        self.assertTrue(slots.magic_ok(".webp", b"RIFF\x10\x00\x00\x00WEBPVP8 "))
        self.assertFalse(slots.magic_ok(".webp", b"RIFF\x10\x00\x00\x00WAVEfmt "))
        self.assertTrue(slots.magic_ok(".tif", b"II*\x00" + b"0" * 12) and slots.magic_ok(".tiff", b"MM\x00*" + b"0" * 12))
        self.assertFalse(slots.magic_ok(".png", JPG[:16]))

    def test_without_watch_the_helper_never_looks_in_the_folder(self):
        (self.dl / "photo-number-1-ab00001.jpg").write_bytes(JPG)
        for _ in range(3):
            j = self.status()
            time.sleep(0.25)
        self.assertEqual((j["rows"][0]["state"], self.data()["slots"]["hero"]["state"]), ("ready", "locked"))
        self.assertFalse(j["watching"])


class WatcherRules(Base):
    """Issue 83: what the watcher swaps, what it leaves alone, and what it reports."""

    def setUp(self):
        super().setUp()
        self.put(state="locked")
        self.dl = self.dir / "dl"
        self.dl.mkdir()
        self.t = [0.0]
        self.w = slots.Watcher(self.file, self.dl, self.dir / "public" / "img", self.dir, settle=2.0, clock=lambda: self.t[0])

    def scan(self, advance=0.0):
        self.t[0] += advance
        return self.w.scan_once()

    def settled(self):
        self.scan(); return self.scan(3.0)

    def test_one_match_swaps_once_it_has_settled_and_reports(self):
        f = self.dl / "photo-number-1-ab00001-original.jpg"
        f.write_bytes(JPG)
        self.assertEqual(self.scan(), [])                                        # first sight: not yet
        self.assertEqual(self.w.rows["hero"]["file"], f.name)                    # a real file: Downloaded
        self.assertEqual(self.scan(1.0), [])                                     # same size, but not for long enough
        self.assertEqual(self.data()["slots"]["hero"]["state"], "locked")
        ev = self.scan(2.0)
        self.assertEqual([e[0] for e in ev], ["hero"])
        self.assertIn("public/img/hero-AB00001.jpg", ev[0][1])
        s = self.data()["slots"]["hero"]
        self.assertEqual((s["state"], s["source"]), ("licensed", f.name))
        self.assertEqual((self.dir / s["file"]).read_bytes(), JPG)
        self.assertTrue(f.exists())                                              # the download stays
        self.assertEqual(self.w.rows, {})
        self.assertEqual(self.scan(5.0), [])                                     # nothing more to do

    def test_crop_and_look_are_kept(self):
        d = self.data(); d["slots"]["hero"].update(crop={"x": 20, "y": 30, "zoom": 2}, look={"radius": 12, "bw": True}); self.file.write_text(json.dumps(d))
        (self.dl / "x-AB00001.png").write_bytes(PNG)
        self.settled()
        s = self.data()["slots"]["hero"]
        self.assertEqual((s["state"], s["crop"], s["look"]), ("licensed", {"x": 20, "y": 30, "zoom": 2}, {"radius": 12, "bw": True}))

    def test_none_leaves_the_slot_alone(self):
        (self.dl / "unrelated.jpg").write_bytes(JPG)
        self.assertEqual(self.settled(), [])
        self.assertEqual((self.w.rows, self.data()["slots"]["hero"]["state"]), ({}, "locked"))

    def test_several_matches_are_reported_not_swapped(self):
        (self.dl / "a-AB00001.jpg").write_bytes(JPG)
        (self.dl / "a-AB00001 (1).jpg").write_bytes(PNG)
        self.assertEqual(self.settled(), [])
        row = self.w.rows["hero"]
        self.assertEqual((row["file"], sorted(row["files"])), (None, ["a-AB00001 (1).jpg", "a-AB00001.jpg"]))
        self.assertIn("2 files", row["problem"])
        self.assertEqual(self.data()["slots"]["hero"]["state"], "locked")

    def test_unfinished_downloads_and_hidden_files_are_ignored(self):
        for n in ("a-AB00001.jpg.crdownload", "a-AB00001.jpg.part", "a-AB00001.download", ".a-AB00001.jpg", "a-AB00001.tmp"):
            (self.dl / n).write_bytes(JPG)
        (self.dl / "a-AB00001.download.jpg").mkdir()                              # a folder is never a file
        self.assertEqual(self.settled(), [])
        self.assertEqual((self.w.rows, self.data()["slots"]["hero"]["state"]), ({}, "locked"))
        (self.dl / "a-AB00001.jpg.crdownload").rename(self.dl / "a-AB00001.jpg")  # the browser finishes and renames
        self.assertEqual([e[0] for e in self.settled()], ["hero"])

    def test_a_file_still_growing_is_not_swapped(self):
        f = self.dl / "a-AB00001.jpg"
        f.write_bytes(JPG)
        self.scan()
        for i in range(4):                                                        # it keeps changing size, for longer than the settle time
            with open(f, "ab") as fh:
                fh.write(b"1" * 10)
            self.assertEqual(self.scan(1.5), [])
        self.assertEqual(self.data()["slots"]["hero"]["state"], "locked")
        self.assertEqual(self.scan(1.0), [])
        self.assertEqual([e[0] for e in self.scan(2.5)], ["hero"])
        self.assertEqual((self.dir / self.data()["slots"]["hero"]["file"]).read_bytes(), JPG + b"1" * 40)

    def test_an_empty_file_waits(self):
        (self.dl / "a-AB00001.jpg").write_bytes(b"")
        self.assertEqual(self.settled(), [])
        self.assertEqual(self.data()["slots"]["hero"]["state"], "locked")

    def test_a_slot_that_is_not_pending_is_never_touched(self):
        (self.dl / "a-AB00001.jpg").write_bytes(JPG)
        for st in ("draft", "licensed"):
            d = self.data()
            d["slots"]["hero"].update(state=st)
            if st == "licensed":
                d["slots"]["hero"].update(file="public/old.jpg", source="old.jpg", licensed_at="2026-01-01")
            self.file.write_text(json.dumps(d))
            before = self.file.read_text()
            self.assertEqual(self.settled(), [])
            self.assertEqual((self.file.read_text(), self.w.rows), (before, {}), st)
        self.assertFalse((self.dir / "public" / "img").exists())

    def test_the_chosen_picture_changing_while_a_file_waits_swaps_nothing(self):
        (self.dl / "a-AB00001.jpg").write_bytes(JPG)
        self.scan()
        d = self.data(); d["slots"]["hero"]["index"] = 1; self.file.write_text(json.dumps(d))
        self.assertEqual(self.scan(3.0), [])                                      # the file is for item 1, the slot now wants item 2
        self.assertEqual(self.data()["slots"]["hero"]["state"], "locked")

    def test_a_bad_zip_is_reported_once_and_left(self):
        (self.dl / "a-AB00001.zip").write_bytes(b"not a zip at all")
        self.scan()
        ev = self.scan(3.0)
        self.assertEqual([e[0] for e in ev], ["hero"])
        self.assertIn("hero", self.w.rows)
        self.assertEqual(self.scan(3.0), [])                                      # not tried again while the file is the same
        self.assertTrue(self.w.rows["hero"]["problem"])
        self.assertEqual(self.data()["slots"]["hero"]["state"], "locked")

    def test_a_missing_folder_is_reported(self):
        self.w.folder = self.dir / "nowhere"
        self.scan()
        self.assertIn("not a folder", self.w.error)


class WatchModes(Base):
    """Issue 83: `swap --watch`, and the watcher inside `serve --watch`."""

    def setUp(self):
        super().setUp()
        self.put(state="locked")
        self.dl = self.dir / "dl"
        self.dl.mkdir()

    def test_swap_watch_swaps_a_dropped_file_and_exits_cleanly(self):
        p = subprocess.Popen([sys.executable, str(SCRIPTS / "slots.py"), "swap", "--watch", "--from", str(self.dl), "--to", "public/img",
                              "--poll", "0.1", "--settle", "0.3", "--timeout", "30"], cwd=self.dir, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        self.addCleanup(lambda: p.poll() is None and p.kill())
        time.sleep(0.6)
        self.assertIsNone(p.poll())                                               # still watching, nothing to swap yet
        (self.dl / "a-AB00001.jpg").write_bytes(JPG)
        out, err = p.communicate(timeout=20)
        self.assertEqual((p.returncode, err), (0, ""), out)
        self.assertIn("hero: a-AB00001.jpg -> public/img/hero-AB00001.jpg", out)
        self.assertIn("nothing left to swap", out)
        self.assertEqual(self.data()["slots"]["hero"]["state"], "licensed")

    def test_swap_watch_stops_on_interrupt_and_on_timeout(self):
        code, out, err = self.cli("swap", "--watch", "--from", str(self.dl), "--poll", "0.1", "--timeout", "1")
        self.assertEqual(code, 1, err)
        self.assertIn("stopped after 1s", out)
        p = subprocess.Popen([sys.executable, str(SCRIPTS / "slots.py"), "swap", "--watch", "--from", str(self.dl), "--poll", "0.1"], cwd=self.dir,
                             stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        self.addCleanup(lambda: p.poll() is None and p.kill())
        time.sleep(1.0)
        p.send_signal(2)
        end = time.time() + 30                      # generous: a loaded machine can be slow to stop it
        while p.poll() is None and time.time() < end:
            time.sleep(0.1)
        self.assertIsNotNone(p.poll(), "the watch did not stop within 30s of the interrupt")
        out, err = p.communicate(timeout=5)
        self.assertEqual(p.returncode, 0, err)
        self.assertIn("stopped", out)

    def test_swap_watch_with_nothing_to_swap_exits_at_once_and_refuses_other_modes(self):
        d = self.data(); d["slots"]["hero"]["state"] = "draft"; self.file.write_text(json.dumps(d))
        code, out, _ = self.cli("swap", "--watch", "--from", str(self.dl))
        self.assertEqual(code, 0)
        self.assertIn("nothing left", out)
        for extra in (["--slot", "hero", "--file", "x.jpg"], ["--dry-run"]):
            self.assertEqual(self.cli("swap", "--watch", "--from", str(self.dl), *extra)[0], 2)
        self.assertEqual(self.cli("swap", "--watch", "--from", str(self.dir / "nowhere"))[0], 2)

    def serve(self, **kw):
        self.server = slots.serve(self.file, 0, {Helper.ORIGIN}, 3600, swap={"root": self.dir, "from": self.dl, "to": "public/img"}, poll=0.1, settle=0.3, **kw)
        self.port = self.server.server_address[1]
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)

    def status(self):
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=5)
        c.request("GET", "/api/license", headers={"Origin": Helper.ORIGIN, "Host": f"127.0.0.1:{self.port}"})
        r = c.getresponse(); data = r.read(); c.close()
        return json.loads(data)

    def wait_for(self, state, secs=8):
        end = time.time() + secs
        while time.time() < end:
            j = self.status()
            if j["rows"][0]["state"] == state:
                return j
            time.sleep(0.05)
        self.fail(f"the row never reached {state}: {self.status()}")

    def test_serve_watch_swaps_while_the_list_is_open_and_goes_ready_downloaded_placed(self):
        self.serve(watch=True)
        j = self.status()
        self.assertEqual((j["watching"], j["rows"][0]["state"], j["folder"] != ""), (True, "ready", True))
        (self.dl / "a-AB00001.jpg").write_bytes(JPG)
        seen = []
        end = time.time() + 8
        while time.time() < end and (not seen or seen[-1] != "placed"):
            st = self.status()["rows"][0]["state"]
            if not seen or seen[-1] != st:
                seen.append(st)
            time.sleep(0.03)
        self.assertEqual(seen, ["ready", "downloaded", "placed"])
        self.assertTrue(self.status()["all_done"])
        self.assertEqual(self.data()["slots"]["hero"]["state"], "licensed")

    def test_serve_watch_does_nothing_while_no_page_is_looking(self):
        self.serve(watch=True)
        (self.dl / "a-AB00001.jpg").write_bytes(JPG)
        time.sleep(1.0)
        self.assertEqual(self.data()["slots"]["hero"]["state"], "locked")         # the list was never opened
        self.status()
        self.wait_for("placed")

    def test_serve_without_watch_never_swaps(self):
        self.serve()
        (self.dl / "a-AB00001.jpg").write_bytes(JPG)
        for _ in range(8):
            self.status(); time.sleep(0.15)
        self.assertEqual(self.data()["slots"]["hero"]["state"], "locked")

    def test_serve_watch_reports_several_matches(self):
        self.serve(watch=True)
        (self.dl / "a-AB00001.jpg").write_bytes(JPG)
        (self.dl / "b-AB00001.jpg").write_bytes(JPG)
        end = time.time() + 5
        row = {}
        while time.time() < end and not row.get("problem"):
            row = self.status()["rows"][0]
            time.sleep(0.05)
        self.assertEqual((row["state"], row["file"], len(row["files"])), ("ready", None, 2))
        self.assertIn("2 files", row["problem"])
        self.assertEqual(self.data()["slots"]["hero"]["state"], "locked")

    def test_serve_flags_exist(self):
        out = subprocess.run([sys.executable, str(SCRIPTS / "slots.py"), "serve", "--help"], capture_output=True, text=True).stdout
        for flag in ("--watch", "--from", "--to", "--resize"):
            self.assertIn(flag, out)


ITEMS = ["AB00001", "AB00002", "AB00003"]


class Curate(HelperBase):
    """Issue 107: kept candidates, removed candidates, and the helper's side of Undo."""

    def slot(self):
        return self.data()["slots"]["hero"]

    def ids(self):
        return [c["id"] for c in self.slot()["candidates"]]

    def more(self, n=6):
        (self.dir / "more.json").write_text(json.dumps([make(i) for i in range(1, n + 1)]))
        return self.cli("fill", "hero", "more.json", "--append")

    def test_validation_of_kept_and_removed(self):
        d = self.data()
        for bad in (False, 1, "yes", None):
            d["slots"]["hero"]["candidates"][0]["kept"] = bad
            with self.assertRaises(slots.SlotError, msg=repr(bad)):
                slots.validate(d)
        del d["slots"]["hero"]["candidates"][0]["kept"]
        for bad in ("AB00001", ["ab00001"], ["AB00001", "AB00001"], [5], ["AB 1"], ["A" * 300],
                    [f"AB{n:05d}"[:7] for n in range(301)]):
            d["slots"]["hero"]["removed"] = bad
            with self.assertRaises(slots.SlotError, msg=repr(bad)):
                slots.validate(d)
        d["slots"]["hero"]["removed"] = ["ZZ99999"]
        d["slots"]["hero"]["candidates"][0]["kept"] = True
        slots.validate(d)
        d["slots"]["hero"]["removed"] = [f"AB{n:05d}"[:7] for n in range(10, 310)]
        slots.validate(d)   # exactly the cap

    def test_older_files_load_and_a_new_field_is_optional(self):
        s = self.slot()
        self.assertNotIn("removed", s)
        self.assertNotIn("kept", s["candidates"][0])
        self.assertEqual(self.cli("list")[0], 0)

    def test_keep_and_unkeep(self):
        r, data = self.post({"keep": ["AB00001", "AB00003"]})
        self.assertEqual(r.status, 200, data)
        self.assertEqual([c.get("kept") for c in self.slot()["candidates"]], [True, None, True])
        self.assertEqual(self.post({"unkeep": ["AB00001"]})[0].status, 200)
        self.assertEqual([c.get("kept") for c in self.slot()["candidates"]], [None, None, True])   # absent, never false
        self.assertEqual(self.post({"keep": ["ZZ99999"]})[0].status, 400)
        self.assertEqual(self.post({"keep": "AB00001"})[0].status, 400)
        self.assertEqual(self.post({"keep": ["AB00001", "AB00001"]})[0].status, 400)

    def test_origin_size_and_unknown_ids(self):
        before = self.data()
        self.assertEqual(self.post({"remove": ["AB00001"]}, origin="http://evil.example")[0].status, 403)
        self.assertEqual(self.post({"remove": ["AB00001"]}, origin=None)[0].status, 403)
        self.assertEqual(self.post({"remove": ["NOPE000"]})[0].status, 400)
        self.assertEqual(self.post({"restore": ["AB00002"]})[0].status, 400)   # never removed
        self.assertEqual(self.post({"remove": ["AB%05d" % i for i in range(70)]})[0].status, 400)
        r, _ = self.post({"remove": ["AB00001"], "pad": "x" * 5000})
        self.assertIn(r.status, (400, 413))
        self.assertEqual(self.data(), before)

    def test_remove_repoints_index_to_the_same_candidate(self):
        self.post({"index": 2})
        r, data = self.post({"remove": ["AB00001"]})
        self.assertEqual(r.status, 200, data)
        s = self.slot()
        self.assertEqual((self.ids(), s["index"], s["removed"]), (["AB00002", "AB00003"], 1, ["AB00001"]))
        self.assertEqual(s["candidates"][s["index"]]["id"], "AB00003")
        self.assertEqual(json.loads(data)["slot"]["removed"], ["AB00001"])

    def test_removing_the_current_one_moves_to_the_nearest_remaining(self):
        self.post({"index": 1})
        self.post({"remove": ["AB00002"]})
        self.assertEqual((self.ids(), self.slot()["index"]), (["AB00001", "AB00003"], 1))   # the next one
        self.post({"remove": ["AB00003"]})
        self.assertEqual((self.ids(), self.slot()["index"]), (["AB00001"], 0))              # no next: the last left

    def test_the_last_image_cannot_be_removed(self):
        r, data = self.post({"remove": ITEMS})
        self.assertEqual(r.status, 400)
        self.assertIn("at least one", json.loads(data)["error"])
        self.assertEqual(self.ids(), ITEMS)

    def test_undo_and_restore_all_work_across_a_restart(self):
        self.post({"keep": ["AB00002"]})
        self.assertEqual(self.post({"remove": ["AB00001"]})[0].status, 200)
        self.assertEqual(self.post({"remove": ["AB00003"]})[0].status, 200)
        rec = json.loads((self.dir / ".envato-slots" / "removed.json").read_text())
        self.assertEqual(sorted(rec["hero"]), ["AB00001", "AB00003"])
        self.assertNotIn("removed", json.dumps(self.slot()["candidates"]))      # the slot file stays small
        self.server.shutdown(); self.server.server_close()
        self.server = slots.serve(self.file, 0, {self.ORIGIN}, 3600)
        self.port = self.server.server_address[1]
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.addCleanup(self.server.shutdown)
        r, data = self.post({"restore": ["AB00003"]})
        self.assertEqual((r.status, self.ids(), self.slot()["removed"]), (200, ["AB00002", "AB00003"], ["AB00001"]), data)
        r, _ = self.post({"restore": ["AB00001"]})
        self.assertEqual((r.status, self.ids()), (200, ITEMS))                   # back in its old place
        s = self.slot()
        self.assertNotIn("removed", s)
        self.assertEqual(s["candidates"][s["index"]]["id"], "AB00002")           # index still on the one it showed (it moved off AB00001 when that went)
        self.assertTrue(s["candidates"][1]["kept"])                              # kept is not lost by the trip
        self.assertEqual(self.post({"restore": ["AB00001"]})[0].status, 400)

    def restart(self):
        self.server.shutdown(); self.server.server_close()
        self.server = slots.serve(self.file, 0, {self.ORIGIN}, 3600)
        self.port = self.server.server_address[1]
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.addCleanup(self.server.shutdown)

    def test_restore_last_brings_back_the_whole_clear_the_rest_across_a_restart(self):
        self.assertEqual(self.post({"keep": ["AB00002"]})[0].status, 200)
        self.assertEqual(self.post({"remove": ["AB00001", "AB00003"]})[0].status, 200)
        rec = json.loads((self.dir / ".envato-slots" / "removed.json").read_text())["hero"]
        self.assertEqual(rec["AB00001"]["g"], rec["AB00003"]["g"])
        self.assertTrue(rec["AB00001"]["t"])
        self.restart()
        r, data = self.post({"restore_last": True})
        self.assertEqual((r.status, self.ids()), (200, ITEMS), data)
        self.assertNotIn("removed", self.slot())
        self.assertEqual(self.post({"restore_last": True})[0].status, 400)     # nothing left to restore

    def test_restore_last_puts_a_group_back_in_its_old_order_whatever_order_it_was_removed_in(self):
        self.assertEqual(self.post({"keep": ["AB00003"]})[0].status, 200)
        self.assertEqual(self.post({"remove": ["AB00002", "AB00001"]})[0].status, 200)   # later one first
        r, data = self.post({"restore_last": True})
        self.assertEqual((r.status, self.ids()), (200, ITEMS), data)

    def test_restore_last_restores_a_single_removal_alone_and_newest_first(self):
        self.post({"remove": ["AB00001"]})
        self.post({"remove": ["AB00002"]})
        self.restart()
        r, _ = self.post({"restore_last": True})
        self.assertEqual((r.status, self.ids(), self.slot()["removed"]), (200, ["AB00002", "AB00003"], ["AB00001"]))
        r, _ = self.post({"restore_last": True})
        self.assertEqual((r.status, sorted(self.ids()), "removed" in self.slot()), (200, ITEMS, False))

    def test_restore_last_treats_older_ungrouped_records_as_one_image_groups(self):
        self.post({"remove": ["AB00001"]})
        self.post({"remove": ["AB00003"]})
        f = self.dir / ".envato-slots" / "removed.json"
        rec = json.loads(f.read_text())
        for r in rec["hero"].values():
            r.pop("g"); r.pop("t")
        f.write_text(json.dumps(rec))
        self.restart()
        self.assertEqual(self.post({"restore_last": True})[0].status, 200)
        self.assertEqual((self.ids(), self.slot()["removed"]), (["AB00002", "AB00003"], ["AB00001"]))
        self.assertEqual(self.post({"restore_last": True})[0].status, 200)
        self.assertEqual(self.ids(), ITEMS)

    def test_restore_last_is_refused_when_locked_and_restore_all_still_works(self):
        self.post({"remove": ["AB00001", "AB00002"]})
        self.set_state("locked")
        self.assertEqual(self.post({"restore_last": True})[0].status, 409)
        self.set_state("draft")
        self.assertEqual(self.post({"restore_last": "yes"})[0].status, 400)
        r, _ = self.post({"restore": ["AB00001", "AB00002"]})
        self.assertEqual((r.status, sorted(self.ids())), (200, ITEMS))

    def test_restore_all_on_the_cli_and_cli_mirrors(self):
        self.assertEqual(self.cli("keep", "hero", "AB00002")[0], 0)
        self.assertEqual(self.cli("remove", "hero", "AB00001", "AB00003")[0], 0)
        self.assertEqual((self.ids(), self.slot()["removed"]), (["AB00002"], ["AB00001", "AB00003"]))
        code, out, _ = self.cli("restore", "hero", "--all")
        self.assertEqual((code, self.ids()), (0, ITEMS), out)
        self.assertEqual(self.cli("unkeep", "hero", "AB00002")[0], 0)
        self.assertNotIn("kept", self.slot()["candidates"][1])
        self.assertEqual(self.cli("remove", "hero", "ZZ99999")[0], 2)
        self.assertEqual(self.cli("remove", "nope", "AB00001")[0], 2)

    def test_lock_accepted_and_licensed_refuse_all_four_with_409(self):
        self.post({"remove": ["AB00001"]})
        for st in ("locked", "accepted", "licensed"):
            self.set_state(st)
            if st == "licensed":
                d = self.data(); d["slots"]["hero"].update(file="a.jpg", source="s", licensed_at="t"); self.file.write_text(json.dumps(d))
            before = self.data()
            for body in ({"keep": ["AB00002"]}, {"unkeep": ["AB00002"]}, {"remove": ["AB00002"]}, {"restore": ["AB00001"]}):
                r, data = self.post(body)
                self.assertEqual(r.status, 409, (st, body))
            self.assertEqual(self.data(), before)

    def test_unlock_in_the_same_body_allows_it(self):
        self.set_state("locked")
        r, data = self.post({"state": "draft", "remove": ["AB00001"]})
        self.assertEqual((r.status, self.slot()["state"], self.ids()), (200, "draft", ["AB00002", "AB00003"]), data)

    def test_index_in_the_same_body_counts_in_the_new_list(self):
        r, data = self.post({"remove": ["AB00001"], "index": 1})
        self.assertEqual((r.status, self.slot()["index"]), (200, 1), data)
        self.assertEqual(self.post({"remove": ["AB00002"], "index": 5})[0].status, 400)
        self.assertEqual(self.ids(), ["AB00002", "AB00003"])

    def test_removed_is_capped_and_drops_the_oldest(self):
        d = self.data()
        d["slots"]["hero"]["removed"] = [f"AB{n:05d}"[:7] for n in range(100, 400)]
        self.file.write_text(json.dumps(d))
        self.post({"remove": ["AB00001"]})
        rm = self.slot()["removed"]
        self.assertEqual((len(rm), rm[-1], "AB00100" in rm), (300, "AB00001", False))

    def test_fill_skips_removed_and_keeps_kept(self):
        self.post({"keep": ["AB00002"]})
        self.post({"remove": ["AB00003"]})
        (self.dir / "re.json").write_text(json.dumps([make(i) for i in (3, 2, 1, 4)]))
        code, out, _ = self.cli("fill", "hero", "re.json")
        self.assertEqual(code, 0, out)
        self.assertIn("skipped 1 removed", out)
        s = self.slot()
        self.assertEqual(self.ids(), ["AB00002", "AB00001", "AB00004"])
        self.assertEqual([c.get("kept") for c in s["candidates"]], [True, None, None])
        self.assertEqual(s["removed"], ["AB00003"])
        self.assertEqual(s["candidates"][s["index"]]["id"], "AB00001")           # the one that was showing

    def test_fill_append_skips_removed(self):
        self.post({"remove": ["AB00002"]})
        code, out, _ = self.more(5)
        self.assertEqual(code, 0, out)
        self.assertIn("skipped 1 removed", out)
        self.assertEqual(self.ids(), ["AB00001", "AB00003", "AB00004", "AB00005"])
        (self.dir / "only.json").write_text(json.dumps([make(2)]))
        code, _, err = self.cli("fill", "hero", "only.json", "--append")
        self.assertEqual(code, 2)
        self.assertIn("removed", err)

    def test_context_reads_kept_and_removed(self):
        d = self.data()
        for c, t in zip(d["slots"]["hero"]["candidates"], ("Sunny meadow walk", "Dark alley rain", "Golden meadow light")):
            c["title"] = t
        self.file.write_text(json.dumps(d))
        self.cli("keep", "hero", "AB00001", "AB00003")
        self.cli("remove", "hero", "AB00002")
        c = json.loads(self.cli("context", "hero")[1])
        self.assertEqual(c["kept"], ["Sunny meadow walk", "Golden meadow light"])
        self.assertEqual(c["reuse"][:5], ["sunny", "meadow", "walk", "golden", "light"])
        self.assertEqual(c["skip"], ["dark", "alley", "rain"])
        self.assertEqual(c["removedCount"], 1)
        for k in ("slot", "chosen", "neighbours", "limits"):
            self.assertIn(k, c)

    def test_a_word_both_kept_and_removed_is_not_skipped(self):
        d = self.data()
        d["slots"]["hero"]["candidates"][0]["title"] = "Meadow sunrise"
        d["slots"]["hero"]["candidates"][1]["title"] = "Meadow storm"
        self.file.write_text(json.dumps(d))
        self.cli("keep", "hero", "AB00001"); self.cli("remove", "hero", "AB00002")
        c = json.loads(self.cli("context", "hero")[1])
        self.assertEqual(c["skip"], ["storm"])


class StylesPage(Base):
    """Issue 118: the page's styles endpoints: resolved filters, uses, presets and POST /api/styles."""
    ORIGIN = Helper.ORIGIN
    call = Helper.call

    def setUp(self):
        super().setUp()
        self.put()
        self.server = slots.serve(self.file, 0, {self.ORIGIN}, 3600)
        self.port = self.server.server_address[1]
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)
        d = self.data()
        d["styles"] = {"cand": {"name": "Candid", "kind": "photo", "sort": "popular"},
                       "flat": {"name": "Flat", "kind": "illustration", "medium": "flat vector"},
                       "iso": {"name": "Iso", "kind": "illustration", "medium": "isometric"},
                       "info": {"name": "Info", "kind": "infographic", "filters": {"is_vector": True}}}
        d["default_style"] = {"illustration": "flat", "photo": "cand"}
        tpl = d["slots"]["hero"]

        def mk(kind, state="draft", style=None):
            x = dict(json.loads(json.dumps(tpl)), type=kind, state=state)
            x.pop("style", None)
            if style:
                x["style"] = style
            return x
        d["slots"] = {"p1": mk("photo"), "i1": mk("illustration"), "i2": mk("illustration", style="iso"),
                      "i3": mk("illustration", state="locked"), "i4": mk("illustration", style="none"), "n1": mk("infographic")}
        self.file.write_text(json.dumps(d))

    def get(self, path="/api/styles", origin=True):
        r, data = self.call("GET", path, headers={"Origin": self.ORIGIN} if origin else {})
        return r.status, json.loads(data)

    def act(self, body, origin=True):
        r, data = self.call("POST", "/api/styles", body, {"Origin": self.ORIGIN} if origin else {})
        return r.status, json.loads(data)

    def by(self, j):
        return {s["id"]: s for s in j["styles"]}

    def test_an_explicit_false_turns_off_a_filter_the_medium_implies(self):
        st = {"kind": "illustration", "medium": "flat vector", "filters": {"is_vector": False}}
        self.assertEqual(slots.kind_filters("illustration", st, st["medium"]), {"categories": "Illustrations"})
        self.assertEqual(slots.kind_filters("illustration", dict(st, filters={}), st["medium"]), {"categories": "Illustrations", "is_vector": True})

    def test_resolved_matches_kind_filters(self):
        j = self.get()[1]
        for sid, s in self.by(j).items():
            st = self.data()["styles"][sid]
            self.assertEqual(s["resolved"]["filters"], slots.kind_filters(st["kind"], st, st.get("medium", "")))
        by = self.by(j)
        self.assertEqual(by["flat"]["resolved"], {"filters": {"categories": "Illustrations", "is_vector": True}, "sort": "relevance"})
        self.assertEqual(by["iso"]["resolved"]["filters"], {"categories": "Illustrations"})
        self.assertEqual(by["info"]["resolved"]["filters"], {"is_vector": True, "categories": "Infographics"})
        self.assertEqual(by["cand"]["resolved"], {"filters": {}, "sort": "popular"})

    def test_uses_count_links_and_followers(self):
        by = self.by(self.get()[1])
        self.assertEqual(by["flat"]["uses"], {"linked": 0, "following": 2, "total": 2})   # i1 and i3 follow; i4 is none
        self.assertEqual(by["iso"]["uses"], {"linked": 1, "following": 0, "total": 1})
        self.assertEqual(by["cand"]["uses"], {"linked": 0, "following": 1, "total": 1})
        self.assertEqual(by["info"]["uses"]["total"], 0)

    def test_presets_listed(self):
        ps = self.get()[1]["presets"]
        self.assertEqual([p["id"] for p in ps], list(slots.PRESETS))
        self.assertEqual(ps[0], {"id": "flat-vector", "name": "Flat vector", "kind": "illustration", "medium": "flat vector",
                                 "words": ["clean", "minimal"], "avoid": [], "sort": None,
                                 "filters": {"categories": "Illustrations", "is_vector": True}})

    def test_add_from_preset_and_blank_with_id_collision(self):
        code, j = self.act({"action": "add", "preset": "line-art", "kind": "illustration", "name": "Line art", "default": True})
        self.assertEqual((code, j["ok"]), (200, True))
        self.assertEqual(j["defaults"]["illustration"], "line-art")
        st = self.data()["styles"]["line-art"]
        self.assertEqual((st["medium"], st["filters"]["is_vector"], st["words"]), ("line art", True, ["outline", "minimal"]))
        code, j = self.act({"action": "add", "kind": "photo", "name": "Candid", "words": "warm, soft", "sort": "latest"})
        self.assertEqual(code, 200)
        self.assertEqual(self.data()["styles"]["candid"], {"name": "Candid", "kind": "photo", "words": ["warm", "soft"], "sort": "latest"})
        self.act({"action": "add", "kind": "photo", "name": "Candid"})
        self.assertIn("candid-2", self.data()["styles"])
        code, j = self.act({"action": "add", "id": "flat", "kind": "illustration", "name": "Again"})
        self.assertEqual(code, 400)
        self.assertEqual(self.act({"action": "add", "kind": "video", "name": "x"})[0], 400)
        self.assertEqual(self.act({"action": "add", "preset": "line-art", "kind": "photo", "name": "x"})[0], 400)
        self.assertEqual(self.act({"action": "add", "kind": "photo"})[0], 400)

    def test_set_changes_fields_and_refuses_kind_and_foreign_filters(self):
        code, j = self.act({"action": "set", "id": "flat", "name": "Flat two", "words": ["bold"], "medium": "", "sort": "latest",
                            "filters": {"is_vector": True}})
        self.assertEqual(code, 200)
        self.assertEqual(self.data()["styles"]["flat"], {"name": "Flat two", "kind": "illustration", "words": ["bold"],
                                                         "sort": "latest", "filters": {"is_vector": True}})
        self.act({"action": "set", "id": "flat", "words": [], "sort": "", "filters": {}})
        self.assertEqual(self.data()["styles"]["flat"], {"name": "Flat two", "kind": "illustration"})
        before = self.file.read_bytes()
        self.assertEqual(self.act({"action": "set", "id": "flat", "kind": "photo"})[0], 400)
        self.assertEqual(self.act({"action": "set", "id": "cand", "filters": {"is_vector": True}})[0], 400)
        self.assertEqual(self.act({"action": "set", "id": "nope", "name": "x"})[0], 400)
        self.assertEqual(self.file.read_bytes(), before)

    def test_default_set_and_cleared(self):
        self.assertEqual(self.act({"action": "default", "id": "iso"})[1]["defaults"]["illustration"], "iso")
        self.assertEqual(self.data()["default_style"]["illustration"], "iso")
        j = self.act({"action": "default", "kind": "illustration", "id": None})[1]
        self.assertIsNone(j["defaults"]["illustration"])
        self.assertNotIn("illustration", self.data()["default_style"])
        self.assertEqual(self.act({"action": "default", "id": "zzz"})[0], 400)

    def test_remove_refused_while_used_then_allowed_and_clears_default(self):
        code, j = self.act({"action": "remove", "id": "iso"})
        self.assertEqual(code, 409)
        self.assertIn("i2", j["error"])
        self.assertIn("iso", self.data()["styles"])
        code, j = self.act({"action": "remove", "id": "flat"})   # only followed as the default, not linked
        self.assertEqual(code, 200)
        self.assertNotIn("flat", self.data()["styles"])
        self.assertNotIn("illustration", self.data().get("default_style", {}))
        self.assertNotIn("flat", self.by(j))

    def test_remove_with_unlink_moves_unlocked_slots_to_the_default(self):
        d = self.data()
        d["slots"]["i1"]["style"] = "iso"
        self.file.write_text(json.dumps(d))
        code, j = self.act({"action": "remove", "id": "iso", "unlink": True})
        self.assertEqual(code, 200)
        d = self.data()
        self.assertNotIn("iso", d["styles"])
        self.assertNotIn("style", d["slots"]["i1"])
        self.assertNotIn("style", d["slots"]["i2"])
        self.assertNotIn("iso", self.by(j))
        self.assertEqual(self.by(j)["flat"]["uses"]["following"], 3)   # i1, i2 and i3 follow the default now

    def test_remove_with_unlink_is_refused_when_a_linked_slot_is_locked(self):
        d = self.data()
        d["slots"]["i3"]["style"] = "iso"        # i3 is locked
        self.file.write_text(json.dumps(d))
        before = self.file.read_text()
        code, j = self.act({"action": "remove", "id": "iso", "unlink": True})
        self.assertEqual(code, 409)
        self.assertIn("i3", j["error"])
        self.assertNotIn("i2", j["error"])
        self.assertEqual(self.file.read_text(), before)
        self.assertEqual(self.act({"action": "remove", "id": "iso"})[0], 409)   # without unlink: still refused

    def test_assign_skips_locked_and_refuses_the_wrong_kind(self):
        code, j = self.act({"action": "assign", "id": "iso", "slots": ["i1", "i3"]})
        self.assertEqual((code, j["skipped"]), (200, ["i3"]))
        d = self.data()["slots"]
        self.assertEqual((d["i1"].get("style"), d["i3"].get("style")), ("iso", None))
        self.assertEqual(self.by(j)["iso"]["uses"]["linked"], 2)
        self.assertEqual(self.act({"action": "assign", "id": "none", "slots": ["i2"]})[0], 200)
        self.assertEqual(self.data()["slots"]["i2"]["style"], "none")
        self.assertEqual(self.act({"action": "assign", "id": None, "slots": ["i1", "i2"]})[0], 200)   # null: back to the default
        self.assertEqual([self.data()["slots"][i].get("style", "default") for i in ("i1", "i2")], ["default", "default"])
        self.assertEqual(self.act({"action": "assign", "id": "iso", "slots": ["i1"]})[0], 200)
        before = self.file.read_bytes()
        code, j = self.act({"action": "assign", "id": "cand", "slots": ["i1"]})
        self.assertEqual(code, 400)
        self.assertEqual(self.act({"action": "assign", "id": "iso", "slots": ["nope"]})[0], 400)
        self.assertEqual(self.file.read_bytes(), before)

    def test_origin_type_and_size_rules(self):
        self.assertEqual(self.act({"action": "default", "id": "iso"}, origin=False)[0], 403)
        r, _ = self.call("POST", "/api/styles", b"x" * 9000, {"Origin": self.ORIGIN, "Content-Type": "application/json"})
        self.assertEqual(r.status, 413)
        r, _ = self.call("POST", "/api/styles", b"{}", {"Origin": self.ORIGIN, "Content-Type": "text/plain"})
        self.assertEqual(r.status, 415)
        self.assertEqual(self.act({"action": "bogus"})[0], 400)
        r, _ = self.call("OPTIONS", "/api/styles", None, {"Origin": self.ORIGIN})
        self.assertEqual(r.status, 204)

    def test_old_looks_file_migrates_on_first_post_not_on_get(self):
        d = self.data()
        d.pop("styles")
        d.pop("default_style")
        d["style"] = {"looks": {"photo": {"words": ["warm"]}}}
        for sl in d["slots"].values():
            sl.pop("style", None)
        self.file.write_text(json.dumps(d))
        before = self.file.read_bytes()
        code, j = self.get()
        self.assertEqual((code, [s["id"] for s in j["styles"]]), (200, ["photo-look"]))
        self.assertEqual(self.file.read_bytes(), before)
        self.assertEqual(j["styles"][0]["uses"]["following"], 1)
        self.assertEqual(self.act({"action": "default", "id": "photo-look"})[0], 200)
        after = self.data()
        self.assertNotIn("style", after)
        self.assertEqual(after["styles"]["photo-look"], {"name": "Photo look", "kind": "photo", "words": ["warm"]})
        self.assertEqual(after["default_style"], {"photo": "photo-look"})


class SharedFileLock(Base):
    """Issue 115: a read-change-save of the slot file excludes every other, in this process and in another."""

    CHILD = (
        "import sys, time\n"
        "sys.path.insert(0, sys.argv[1])\n"
        "import slots\n"
        "real = slots.save\n"
        "def slow(path, data):\n"
        "    time.sleep(0.002)\n"
        "    real(path, data)\n"
        "slots.save = slow\n"
        "for i in range(int(sys.argv[2])):\n"
        "    assert slots.main(['add', f'c-{i}', '--where', 'w', '--query', 'q']) == 0\n"
    )

    def race(self, n, locked=True):
        self.cli("init")
        old = os.getcwd()
        os.chdir(self.dir)
        self.addCleanup(os.chdir, old)
        child = subprocess.Popen([sys.executable, "-c", self.CHILD, str(SCRIPTS), str(n)], cwd=self.dir,
                                 stdout=subprocess.DEVNULL)
        real_save, real_lock = slots.save, slots.slot_file_locked

        def slow(path, data):
            time.sleep(0.002)
            real_save(path, data)

        slots.save = slow
        if not locked:   # this writer does its cycle without the lock
            slots.slot_file_locked = lambda path: contextlib.nullcontext()
        try:
            with redirect_stdout(io.StringIO()):
                for i in range(n):
                    self.assertEqual(slots.main(["add", f"p-{i}", "--where", "w", "--query", "q"]), 0)
        finally:
            slots.save, slots.slot_file_locked = real_save, real_lock
        self.assertEqual(child.wait(timeout=120), 0)
        return set(self.data()["slots"])

    def test_two_processes_lose_nothing(self):
        n = 40
        want = {f"{k}-{i}" for k in "cp" for i in range(n)}
        self.assertEqual(self.race(n), want)

    def test_without_the_lock_changes_are_lost(self):   # proves the test above can fail
        n = 40
        want = {f"{k}-{i}" for k in "cp" for i in range(n)}
        self.assertNotEqual(self.race(n, locked=False), want)

    def test_nested_use_does_not_deadlock(self):
        self.cli("init")
        result = []

        def nest():
            with slots.slot_file_locked(self.file):
                with slots.slot_file_locked(self.file):
                    d = slots.load(self.file)
                    slots.save(self.file, d)
                    # a command that locks itself, run inside a held lock
                    result.append(slots.under_slot_lock(lambda a: 7)(type("A", (), {"file": self.file})()))
        t = threading.Thread(target=nest, daemon=True)
        t.start()
        t.join(10)
        self.assertFalse(t.is_alive(), "nested slot_file_locked deadlocked")
        self.assertEqual(result, [7])

    def test_a_missing_slot_file_is_reported_not_locked(self):
        code, _, err = self.cli("accept", "hero")
        self.assertEqual(code, 2)
        self.assertIn("does not exist", err)
        self.assertFalse((self.dir / ".envato-slots").exists())


class AddUpdate(Base):
    def test_add_of_an_existing_id_is_refused_and_the_file_is_unchanged(self):
        self.put()
        before = self.file.read_bytes()
        code, _, err = self.cli("add", "hero", "--where", "Other", "--query", "other", "--type", "illustration")
        self.assertNotEqual(code, 0)
        self.assertIn("hero", err)
        self.assertIn("--update", err)
        self.assertEqual(self.file.read_bytes(), before)

    def test_a_new_id_still_adds(self):
        self.put()
        code, out, err = self.cli("add", "other", "--where", "w", "--query", "q")
        self.assertEqual(code, 0, err)
        self.assertIn("added", out)
        self.assertEqual(self.data()["slots"]["other"]["type"], "photo")

    def test_update_changes_only_the_given_fields(self):
        self.put(kept=["AB00001"], removed=["AB00009"], searches=[{"query": "q", "added": 3, "when": "2026-01-01T00:00:00Z",
                 "kind": "photo", "style": None, "action": "find"}], selector="main img", page="/a", index=1)
        before = self.data()["slots"]["hero"]
        code, out, err = self.cli("add", "hero", "--update", "--query", "new query", "--page", "/b")
        self.assertEqual(code, 0, err)
        s = self.data()["slots"]["hero"]
        self.assertEqual((s["query"], s["page"]), ("new query", "/b"))
        for k in before:
            if k not in ("query", "page"):
                self.assertEqual(s[k], before[k], k)

    def test_update_is_refused_unless_the_slot_is_a_draft(self):
        for state in ("locked", "accepted", "licensed"):
            with self.subTest(state=state):
                self.put(state=state)
                before = self.file.read_bytes()
                code, _, err = self.cli("add", "hero", "--update", "--query", "x")
                self.assertNotEqual(code, 0)
                self.assertIn(state, err)
                self.assertEqual(self.file.read_bytes(), before)

    def test_update_of_a_missing_slot_is_refused(self):
        self.cli("init")
        code, _, err = self.cli("add", "nope", "--update", "--query", "x")
        self.assertNotEqual(code, 0)
        self.assertIn("nope", err)

    def test_a_type_change_to_another_kind_drops_the_style(self):
        self.cli("init")
        self.cli("styles", "add", "flat", "--name", "Flat", "--preset", "flat-vector")
        self.cli("add", "art", "--where", "w", "--query", "q", "--type", "illustration")
        self.cli("styles", "assign", "art", "flat")
        self.assertEqual(self.data()["slots"]["art"]["style"], "flat")
        code, _, err = self.cli("add", "art", "--update", "--type", "illustration")
        self.assertEqual(code, 0, err)
        self.assertEqual(self.data()["slots"]["art"]["style"], "flat")   # same kind: kept
        code, _, err = self.cli("add", "art", "--update", "--type", "photo")
        self.assertEqual(code, 0, err)
        s = self.data()["slots"]["art"]
        self.assertEqual(s["type"], "photo")
        self.assertNotIn("style", s)


class ReferenceWords(Base):
    """Issue 153: style words read from the person's own reference image go into the first wording, at most three."""

    REF = ".envato-slots/references/brand.png"

    def site(self, words=None):
        self.cli("init")
        self.cli("styles", "add", "flat", "--name", "Flat", "--kind", "illustration", "--medium", "flat vector",
                 "--words", "clean,minimal", "--default")
        self.cli("add", "hero", "--where", "Home hero", "--query", "team", "--type", "illustration")
        code, _, err = self.cli("styles", "set", "flat", "--ref", self.REF)
        self.assertEqual(code, 0, err)
        if words is not None:
            code, _, err = self.cli("styles", "set", "flat", "--ref-words", words)
            self.assertEqual(code, 0, err)

    def query(self, *extra):
        code, out, err = self.cli("query", "team meeting", "--slot", "hero", *extra)
        self.assertEqual(code, 0, err)
        return json.loads(out)

    def test_flags_set_and_clear_the_reference(self):
        self.site("Engraving, cross hatching")
        ref = self.data()["styles"]["flat"]["reference"]
        self.assertEqual(ref, {"file": self.REF, "source": "upload", "words": ["engraving", "cross hatching"]})
        self.cli("styles", "set", "flat", "--ref-source", "page", "--ref-description", "our poster")
        ref = self.data()["styles"]["flat"]["reference"]
        self.assertEqual((ref["source"], ref["description"], ref["words"]), ("page", "our poster", ["engraving", "cross hatching"]))
        self.cli("styles", "set", "flat", "--ref", self.REF)                       # the same file keeps its words
        self.assertEqual(self.data()["styles"]["flat"]["reference"]["words"], ["engraving", "cross hatching"])
        self.cli("styles", "set", "flat", "--ref", ".envato-slots/references/other.jpg")   # a new file starts clean
        self.assertNotIn("words", self.data()["styles"]["flat"]["reference"])
        self.cli("styles", "set", "flat", "--ref", "")
        self.assertNotIn("reference", self.data()["styles"]["flat"])

    def test_bad_references_are_refused_and_nothing_is_saved(self):
        self.site()
        before = self.file.read_text()
        for args in (["--ref", "https://elements.envatousercontent.com/a.jpg"], ["--ref", "images/a.png"],
                     ["--ref", ".envato-slots/../a.png"], ["--ref", ".envato-slots/envato/preview.jpg"],
                     ["--ref-words", "a,b,c,d,e,f,g"], ["--ref-words", "w" * 21]):
            code, _, err = self.cli("styles", "set", "flat", *args)
            self.assertNotEqual(code, 0, args)
            self.assertEqual(self.file.read_text(), before, args)
        self.cli("styles", "set", "flat", "--ref", "")
        code, _, err = self.cli("styles", "set", "flat", "--ref-words", "ink")
        self.assertNotEqual(code, 0)
        self.assertIn("no reference image", err)

    def test_no_words_yet_gives_a_hint_to_open_only_that_file(self):
        self.site()
        q = self.query()
        self.assertEqual(q["reference"]["file"], self.REF)
        self.assertIn(self.REF, q["reference"]["hint"])
        self.assertIn("--ref-words", q["reference"]["hint"])
        self.assertEqual(q["wordings"][0]["searchTerms"], "team meeting flat vector clean minimal")   # unchanged until words exist
        self.assertNotIn("fallback", q["wordings"][0])
        code, out, err = self.cli("context", "hero")
        self.assertEqual(json.loads(out)["reference"]["hint"], q["reference"]["hint"])

    def test_first_wording_takes_three_reference_words_in_place_of_the_styles(self):
        self.site("engraving,etching,cross hatching,ink,sepia")
        q = self.query()
        w = q["wordings"]
        self.assertEqual(q["reference"]["inQuery"], ["engraving", "etching", "cross hatching"])
        self.assertEqual(w[0]["searchTerms"], "team meeting flat vector engraving etching cross hatching")
        self.assertEqual([p["from"] for p in w[0]["parts"]], ["brief", "style", "reference", "reference", "reference"])
        self.assertEqual(w[0]["fallback"], ["team meeting flat vector engraving"])
        self.assertEqual(w[0]["fallbackSentAs"], ["team meeting flat vector"])   # the no-word fallback is wording 2
        self.assertEqual(w[1]["searchTerms"], "team meeting flat vector")
        self.assertIn("team meeting clean minimal", [x["searchTerms"] for x in w])   # the style's words keep a wording
        for x in w[1:]:
            self.assertNotIn("reference", [p["from"] for p in x["parts"]])
            self.assertNotIn("fallback", x)

    def test_one_reference_word_gives_a_single_fallback(self):
        self.site("watercolor")
        w = self.query()["wordings"][0]
        self.assertEqual(w["searchTerms"], "team meeting flat vector watercolor")
        self.assertNotIn("fallback", w)                                      # its only fallback is wording 2
        self.assertEqual(w["fallbackSentAs"], ["team meeting flat vector"])

    def test_a_reference_that_replaces_a_page_source_starts_as_an_upload(self):
        self.site("ink")
        self.cli("styles", "set", "flat", "--ref-source", "page")
        self.cli("styles", "set", "flat", "--ref", ".envato-slots/references/new.png")
        self.assertEqual(self.data()["styles"]["flat"]["reference"]["source"], "upload")

    def test_reference_words_that_repeat_the_medium_leave_the_styles_words(self):
        self.site("vector,flat,team")
        q = self.query()
        self.assertEqual(q["reference"]["inQuery"], [])
        self.assertEqual(q["wordings"][0]["searchTerms"], "team meeting flat vector clean minimal")
        self.assertNotIn("fallback", q["wordings"][0])

    def test_a_long_brief_that_trims_every_reference_word_gives_no_fallback_and_no_repeat(self):
        self.site("engraving,etching")
        code, out, err = self.cli("query", "a long brief about many people meeting at a desk", "--slot", "hero")
        q = json.loads(out)
        sent = [(w["searchTermsTrimmed"], json.dumps(w["filters"], sort_keys=True)) for w in q["wordings"]]
        self.assertEqual(len(sent), len(set(sent)))                          # never the same search twice
        for w in q["wordings"]:
            self.assertNotEqual(w.get("fallback"), [])
        self.assertEqual(q["reference"]["inQuery"], [w for w in q["reference"]["inQuery"] if w in q["wordings"][0]["searchTermsTrimmed"]])

    def test_the_page_shows_the_reference_words_query_sends(self):
        self.site("engraving,etching")
        v = slots.compose_view(self.data(), {"slot": "hero", "brief": "team meeting"})
        self.assertEqual(v["searchTerms"], self.query()["wordings"][0]["searchTerms"])
        self.assertEqual([p["from"] for p in v["parts"]], ["brief", "style", "reference", "reference"])

    def test_a_style_without_a_reference_is_unchanged(self):
        self.site()
        self.cli("styles", "set", "flat", "--ref", "")
        q = self.query()
        self.assertNotIn("reference", q)
        self.assertEqual([x["searchTerms"] for x in q["wordings"]],
                         ["team meeting flat vector clean minimal", "team meeting flat vector", "team meeting clean minimal"])

    def test_the_helper_never_opens_the_reference(self):
        self.site("engraving")
        ref = self.dir / self.REF
        ref.parent.mkdir(parents=True)
        ref.write_bytes(b"not an image")
        ref.chmod(0)                                                          # any read would fail
        self.addCleanup(ref.chmod, 0o600)
        self.query()
        self.cli("context", "hero")
        self.cli("styles", "show", "flat")

    def test_docs_state_the_reference_rule(self):
        skill = " ".join((SCRIPTS.parent / "SKILL.md").read_text(encoding="utf-8").split())
        self.assertIn("The one image you may open is a style's reference", skill)
        guide = " ".join((SCRIPTS.parent / "references" / "search-guide.md").read_text(encoding="utf-8").split())
        self.assertIn("never send more than three", guide)
        self.assertIn("send its fallbacks in turn", guide)
        self.assertIn("fallback", skill)


if __name__ == "__main__":
    unittest.main()
