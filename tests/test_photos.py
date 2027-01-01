"""Photo collections: clues, grouping, sorting and undo. Uses tiny generated pictures in a throwaway folder."""
import datetime, json, os, shutil, struct, sys, tempfile, time, unittest, zlib
TMP = os.path.realpath(tempfile.mkdtemp(prefix="attic-photos-"))
os.environ.setdefault("ATTIC_HOME", os.path.join(TMP, "home"))
os.makedirs(os.environ["ATTIC_HOME"], exist_ok=True)
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "engine"))
import clues, media, util
N = [0]


def png(path, when=None, data=None):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    N[0] += 1
    raw = b"".join(b"\0" + bytes((x * 7 + y * N[0]) % 256 for x in range(48)) for y in range(16))
    chunk = lambda t, d: struct.pack(">I", len(d)) + t + d + struct.pack(">I", zlib.crc32(t + d))
    with open(path, "wb") as f:
        f.write(data or b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", 16, 16, 8, 2, 0, 0, 0)) + chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b""))
    t = time.mktime((when or datetime.date(2022, 5, 5)).timetuple()) + 43200
    os.utime(path, (t, t))
    return path


class Job:
    part = freed = 0
    stage = ""
    def check(self): pass


def tree(root):
    return sorted(os.path.relpath(os.path.join(d, f), root) for d, _, fs in os.walk(root) for f in fs if not f.startswith("."))


class Photos(unittest.TestCase):
    def lib(self, files):
        root = tempfile.mkdtemp(dir=TMP)
        for f, *when in files:
            png(os.path.join(root, f), *(datetime.date(*w) for w in when))
        lib = media.Library(root)
        lib.read()
        return lib

    def by_name(self, lib):
        return {s["where"] + ("" if s["whole"] else "|" + s["name"]): s for s in lib.sets.values()}

    def test_path_says_it_all(self):
        s = self.by_name(self.lib([("stephanie/iphone 2025-15-12/IMG_%d.png" % i,) for i in range(3)]))["stephanie/iphone 2025-15-12"]
        self.assertEqual((s["person"], s["source"], s["year"], s["count"]), ("Stephanie", "iPhone", "2025", 3))
        self.assertEqual(time.strftime("%Y-%m-%d", time.localtime(s["start"])), "2025-12-15")

    def test_storage_words_are_not_people_or_events(self):
        for name in ("old drive", "new stuff", "IG saves", "random things", "backup"):
            f = clues.folder(name)
            self.assertEqual((f["person"], f["title"]), (None, None), name)
        self.assertEqual(clues.folder("old")["person"], None)
        self.assertEqual(clues.folder("Stephanie Cruz")["person"], "Stephanie Cruz")
        self.assertEqual(clues.folder("20190812")["date"], datetime.date(2019, 8, 12))

    def test_screenshot_time(self):
        ts, source = clues.from_name("Screenshot 2026-08-05 at 7.03.02 PM.png")
        self.assertEqual((time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(ts)), source), ("2026-08-05 19:03:02", "Screenshots"))

    def test_claude_is_never_sent_private_pictures(self):
        import llm
        lib = self.lib([("private scans/%d.png" % i,) for i in range(12)] + [("misc thing/%d.png" % i,) for i in range(12)])
        lib.q("update files set looked=1")
        lib.rebuild()
        for s in lib.sets.values():
            s["category"] = s["event"] = None
        asked, old, lib.thumb = [], llm.ask, lambda f, n: b"x"
        media.llm.ask = lambda model, text, *a: asked.append(text) or {"title": "Lunch", "category": "Food", "nsfw": False}
        try:
            lib.ask("claude:haiku", list(lib.sets))
        finally:
            media.llm.ask = old
        self.assertEqual(len(asked), 1)
        self.assertNotIn("private", asked[0].split("Date:")[0])

    def test_mixed_collection_is_never_split(self):
        lib = self.lib([("IG saves/IMG_%d.png" % i, (2018 + i % 5, 1 + i % 12, 3)) for i in range(20)] + [("IG saves/edits/x.png",)])
        self.assertEqual([(s["where"], s["count"]) for s in lib.sets.values()], [("IG saves", 21)])
        self.assertIsNone(list(lib.sets.values())[0]["person"])

    def test_camera_dump_groups_by_date(self):
        lib = self.lib([("DCIM/100APPLE/IMG_%d.png" % i, (2021, 7, 1 if i < 5 else 9)) for i in range(10)])
        self.assertEqual(sorted((s["name"], s["count"]) for s in lib.sets.values()), [("2021-07-01", 5), ("2021-07-09", 5)])

    def test_same_date_shares_the_event(self):
        lib = self.lib([("Boracay trip 2023-04-02/a%d.png" % i,) for i in range(4)] + [("whatsapp 2023-04-02/b%d.png" % i,) for i in range(4)])
        self.assertEqual(self.by_name(lib)["whatsapp 2023-04-02"]["event"], "Boracay trip")

    def test_code_projects_are_ignored(self):
        lib = self.lib([("site/package.json.png",), ("trip/a.png",)])
        open(os.path.join(lib.root, "site/package.json"), "w").close()
        lib.read()
        self.assertEqual(list(self.by_name(lib)), ["trip"])

    def test_parent_moves_as_one_and_undoes(self):
        lib = self.lib([("old/stephanie/iphone 2025-15-12/a.png",), ("old/stephanie/tiktok/b.png",), ("old/stephanie/c.png",), ("random things/d.png",),
                        ("old/maria/e.png",), ("maria/f.png",), ("nsfw stuff/g.png",)])
        with open(os.path.join(lib.root, "old/stephanie/notes.txt"), "w") as f:
            f.write("keep me")
        before = tree(lib.root)
        plan = lib.plan(["person"])
        self.assertIn(("old/stephanie", "Stephanie", "folder"), [(m["from"], m["to"], m["kind"]) for m in plan["moves"]])
        r = lib.apply(Job(), plan)
        now = tree(lib.root)
        self.assertEqual(len(now), len(before))
        for f in ("Stephanie/iphone 2025-15-12/a.png", "Stephanie/notes.txt", "random things/d.png", "maria/f.png", "NSFW/nsfw stuff/g.png"):
            self.assertIn(f, now)
        self.assertEqual(lib.plan(["person"])["moves"], [])  # already sorted, so nothing left to do
        lib.undo(Job(), r["undo"])
        self.assertEqual(tree(lib.root), before)

    def test_dump_sorts_by_year_with_sidecars(self):
        lib = self.lib([("DCIM/IMG_%d.png" % i, (2021, 7, 1)) for i in range(5)] + [("DCIM/Screenshot 2022-03-04 at 10.11.12.png",)])
        open(os.path.join(lib.root, "DCIM/IMG_1.aae"), "w").close()
        before = tree(lib.root)
        lib.q("update files set weak=0")
        lib.rebuild()
        r = lib.apply(Job(), lib.plan(["year"]))
        self.assertIn("2021/2021-07-01/IMG_1.aae", tree(lib.root))
        lib.undo(Job(), r["undo"])
        self.assertEqual(tree(lib.root), before)

    def test_corrections_survive_moving_and_rereading(self):
        lib = self.lib([("trip a/%d.png" % i,) for i in range(3)])
        lib.edit(list(lib.sets), {"person": "Mia", "private": False})
        lib.apply(Job(), lib.plan(["person"]))
        lib.read()
        self.assertEqual([(s["where"], s["person"], s["why"]["person"]) for s in lib.sets.values()], [("Mia/trip a", "Mia", "you")])

    def test_google_photos_sidecar(self):
        lib = self.lib([("Takeout/Photos from 2017/x%d.png" % i,) for i in range(4)])
        for i in range(4):
            with open(os.path.join(lib.root, "Takeout/Photos from 2017/x%d.png.json" % i), "w") as f:
                json.dump({"photoTakenTime": {"timestamp": "1496275200"}, "people": [{"name": "Lena Park"}]}, f)
        lib.q("delete from files")
        lib.read()
        s = list(lib.sets.values())[0]
        self.assertEqual((s["person"], s["year"]), ("Lena Park", "2017"))

    def test_duplicates_keep_the_described_copy(self):
        lib = self.lib([("stephanie/a.png",), ("stephanie/b.png",), ("stephanie/c.png",)])
        for d in ("backup copy", "Downloads"):
            os.makedirs(os.path.join(lib.root, d))
        for n in "ab":
            shutil.copy2(os.path.join(lib.root, "stephanie/%s.png" % n), os.path.join(lib.root, "backup copy/%s.png" % n))
        shutil.copy2(os.path.join(lib.root, "stephanie/c.png"), os.path.join(lib.root, "Downloads/c.png"))
        lib.read()
        lib.find_duplicates()
        d = lib.view_duplicates()
        self.assertEqual([(c["name"], c["keepName"]) for c in d["copies"]], [("backup copy", "stephanie")])
        self.assertEqual([(l["name"], l["extraNames"]) for l in d["loose"]], [("stephanie/c.png", ["Downloads/c.png"])])
        bin_, media.trash = [], lambda p: (bin_.append(p), os.remove(p))
        lib.drop_duplicates(Job(), {c["set"] for c in d["copies"]}, True)
        self.assertEqual(tree(lib.root), ["stephanie/a.png", "stephanie/b.png", "stephanie/c.png"])


if __name__ == "__main__":
    try:
        unittest.main(exit=False)
    finally:
        shutil.rmtree(TMP, ignore_errors=True)
