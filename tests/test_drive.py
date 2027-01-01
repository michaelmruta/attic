"""Looking after drives: checking, moving between them, two copies, room, single files, adopting. Uses throwaway folders and disk images."""
import json, os, shutil, subprocess, sys, time, unittest
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from test_attic import H, TMP, BIN, Job, fake_trash, facts, put
import drive, history, scan, server, store, sync, util

drive.trash = sync.trash = fake_trash


class Base(unittest.TestCase):
    n = 0

    def setUp(self):
        Base.n += 1
        util.settings.set(dests={}, routes={}, waiting=[], twice=[], dest=None)
        self.a, self.b = self.target("a"), self.target("b")
        self.root = {i: store.dest_info(i) for i in (self.a, self.b)}

    def target(self, name):
        d = os.path.join(TMP, "dr%d%s" % (Base.n, name))
        os.makedirs(d)
        store.set_dest(d)
        return util.settings.get("dest")

    def thing(self, name, cat="projects", dest=None, **kw):
        put("Desktop/%s/src/main ü.py" % name, os.urandom(200000))
        put("Desktop/%s/[odd] *name?.txt" % name, b"odd")
        put("Desktop/%s/sub/deep/x.txt" % name, b"x")
        p = os.path.join(H, "Desktop", name)
        if not os.path.lexists(p + "/link"):
            os.symlink("src/main ü.py", p + "/link")
        it = scan.item(cat, p, shelf=["Projects", "Desktop"])
        return p, it, store.archive(it, Job(), dest=dest or self.a, **dict({"after": "trash", "compress": "auto"}, **kw))

    def payload(self, rec):
        return store.payload_of(rec, store.dest_info(rec["dest"]))


class Verify(Base):
    def test_good_then_damaged(self):
        for mode in ("always", "never"):
            with self.subTest(mode):
                _, it, rec = self.thing("v" + mode, compress=mode)
                drive.verify(rec["id"], Job())
                got = store.record(rec["id"])
                self.assertEqual(got["bad"], "")
                self.assertEqual(len(drive.spots()[it["id"]]), 1)
                f = self.payload(rec) if mode == "always" else self.payload(rec) + "/src/main ü.py"
                with open(f, "r+b") as x:
                    x.seek(150000)
                    old = x.read(1)
                    x.seek(150000)
                    x.write(bytes([old[0] ^ 255]))
                with self.assertRaises(util.Problem):
                    drive.verify(rec["id"], Job())
                self.assertTrue(store.record(rec["id"])["bad"])
                self.assertTrue(util.read_json(os.path.join(store.SPARE, rec["id"] + ".item.json"), {})["bad"])
                self.assertEqual(len(drive.spots()[it["id"]]), 0)

    def test_missing_and_disconnected(self):
        _, _, rec = self.thing("gone1")
        os.rename(self.payload(rec), self.payload(rec) + "x")
        with self.assertRaisesRegex(util.Problem, "missing"):
            drive.verify(rec["id"], Job())
        os.rename(os.path.dirname(self.root[self.a]), os.path.dirname(self.root[self.a]) + "-off")
        with self.assertRaisesRegex(util.Problem, "Connect"):
            drive.verify(rec["id"], Job())
        self.assertIn("missing", store.record(rec["id"])["bad"])  # being unplugged changes nothing

    def test_synced_folder(self):
        put("Work/sv%d/a.txt" % Base.n, b"same")
        src = os.path.join(H, "Work/sv%d" % Base.n)
        p = sync.add({"id": "sv%d" % Base.n, "name": "sv", "category": "projects", "members": [src]}, self.a, False)
        sync.run(p["id"], Job())
        sync.verify(sync.get(p["id"]), Job())
        f = sync.remote(p) + "/a.txt"
        t = os.stat(f).st_mtime_ns
        with open(f, "r+b") as x:
            x.write(b"SAME")
        os.utime(f, ns=(t, t))  # a bit flipped on the disk, nobody edited it
        with self.assertRaises(util.Problem):
            sync.verify(sync.get(p["id"]), Job())
        sync.drop(p["id"])


class Transfer(Base):
    def test_move_and_copy(self):
        for mode in ("always", "never"):
            with self.subTest(mode):
                p, it, rec = self.thing("t" + mode, compress=mode)
                old = self.payload(rec)
                two = drive.transfer(rec["id"], self.b, False, Job())
                self.assertTrue(os.path.lexists(old))
                self.assertEqual(len(drive.spots()[it["id"]]), 2)
                with self.assertRaisesRegex(util.Problem, "already has"):
                    drive.transfer(rec["id"], self.b, False, Job())
                self.assertEqual(drive.transfer(rec["id"], self.b, True, Job())["id"], two["id"])  # already there, so only the old one goes
                self.assertFalse(os.path.lexists(old))
                with self.assertRaises(util.Problem):
                    store.record(rec["id"])
                store.restore(two["id"], Job())
                self.assertEqual(os.readlink(p + "/link"), "src/main ü.py")

    def test_damaged_copy_is_never_moved(self):
        _, _, rec = self.thing("tbad", compress="never")
        with open(self.payload(rec) + "/sub/deep/x.txt", "w") as f:
            f.write("y")
        with self.assertRaisesRegex(util.Problem, "old copy stays"):
            drive.transfer(rec["id"], self.b, True, Job())
        self.assertTrue(os.path.lexists(self.payload(rec)))
        self.assertEqual(drive.on(self.b), [])
        self.assertEqual([n for d, _, fs in os.walk(self.root[self.b]) for n in fs if n.endswith(".partial")], [])

    def test_retire(self):
        _, _, r1 = self.thing("ret1")
        put("Work/ret%d/a.txt" % Base.n, b"s")
        p = sync.add({"id": "ret%d" % Base.n, "name": "ret", "category": "projects", "members": [os.path.join(H, "Work/ret%d" % Base.n)]}, self.a, False)
        sync.run(p["id"], Job())
        there = sync.remote(p)
        store.set_route("projects", self.a)
        for _, step in drive.retire_steps(self.a, self.b):
            j = Job()
            j.log = {}
            step(j)
        self.assertEqual(list(util.settings.get("dests")), [self.b])
        self.assertEqual(util.settings.get("routes"), {"projects": self.b})
        self.assertEqual(len(drive.on(self.b)), 1)
        self.assertFalse(os.path.lexists(there))
        now = sync.pairs()[0]
        self.assertEqual(open(sync.remote(now) + "/a.txt").read(), "s")
        sync.drop(now["id"])

    def test_retire_keeps_the_drive_when_something_failed(self):
        _, _, rec = self.thing("retbad")
        steps = drive.retire_steps(self.a, self.b)
        os.truncate(self.payload(rec), 50)
        with self.assertRaises(util.Problem):
            steps[0][1](Job())
        with self.assertRaisesRegex(util.Problem, "stays on the list"):
            steps[-1][1](Job())
        self.assertIn(self.a, util.settings.get("dests"))


class Room(Base):
    def test_groups_and_what_is_left(self):
        p, it, r1 = self.thing("old1", after="keep")
        put("Desktop/old1/new.txt", b"n")
        r2 = store.archive(it, Job(), after="keep", dest=self.a)
        shutil.copytree(p, p + " twin", symlinks=True)
        r3 = store.archive(scan.item("projects", p + " twin"), Job(), after="trash", dest=self.a)
        aside = os.path.join(self.root[self.a], "Synced/_replaced/thing/2026-01-01 000000")
        os.makedirs(aside)
        put("f", b"12345", aside)
        rows = {i["key"]: i for i in drive.spare_copies(self.a)}
        self.assertEqual({k: i["group"] for k, i in rows.items()}, {"rec:" + r1["id"]: "older", "rec:" + r2["id"]: "same", "aside:thing": "aside"})
        self.assertEqual([i["tick"] for i in rows.values() if i["group"] == "same"], [False])
        j = Job()
        for k in ("rec:" + r1["id"], "aside:thing"):
            drive.clear(self.a, k, j)
        self.assertEqual({r["id"] for r in drive.on(self.a)}, {r2["id"], r3["id"]})
        with self.assertRaises(util.Problem):
            drive.clear(self.a, "rec:" + r3["id"], j)  # the one being kept

    def test_damaged_newest_does_not_cost_the_older_one(self):
        p, it, r1 = self.thing("old2", after="keep")
        put("Desktop/old2/new.txt", b"n")
        r2 = store.archive(it, Job(), after="keep", dest=self.a)
        store.save(dict(r2, bad="damaged"), self.root[self.a])
        self.assertNotIn("older", [i["group"] for i in drive.spare_copies(self.a)])

    def test_spare_and_types(self):
        drive.configure(self.a, {"nick": "  Big  blue ", "spare": 10 ** 9, "only": ["files"]})
        self.assertEqual(store.dest_state(self.a)["name"], "Big blue")
        util.settings.set(dest=self.a)
        self.assertEqual(store.route("/x/y", "projects"), self.b)
        self.assertEqual(store.route("/x/y", "files"), self.a)
        with self.assertRaisesRegex(util.Problem, "Not enough room"):
            self.thing("full")
        with self.assertRaisesRegex(util.Problem, "not set to take projects"):
            store.must_accept(self.a, "projects")
        with self.assertRaises(util.Problem):
            drive.configure(self.a, {"only": []})
        store.set_dest(os.path.dirname(self.root[self.a]))
        self.assertEqual(store.conf(self.a)["nick"], "Big blue")  # choosing it again keeps its settings


class TwoCopies(Base):
    def test_warns_until_there_are_two(self):
        class S: items, away = {}, {}
        _, it, rec = self.thing("two")
        drive.set_two(it["id"], True)
        care = lambda: drive.care(S, drive.spots(), store.records())
        self.assertEqual([c["item"] for c in care()["single"]], [it["id"]])
        drive.transfer(rec["id"], self.b, False, Job())
        self.assertEqual(care()["single"], [])
        store.save(dict(store.record(rec["id"]), bad="damaged", checked=time.time() - 100 * 86400), self.root[self.a])
        c = care()
        self.assertEqual((len(c["single"]), [b["id"] for b in c["bad"] if b["dest"] == self.a], c["due"]), (1, [rec["id"]], [self.a]))

    def test_damaged_copy_does_not_count_as_a_backup(self):
        p, it, rec = self.thing("trust", after="keep")
        store.save(dict(rec, bad="damaged"), self.root[self.a])
        server.scanner.items[it["id"]] = it
        with self.assertRaisesRegex(util.Problem, "no copy"):
            server.post_trash({"ids": [it["id"]]})


class Inside(Base):
    def test_browse_and_take_out(self):
        for mode, fmt in (("always", "aar"), ("always", "zip"), ("always", "tar.gz"), ("never", "aar")):
            with self.subTest(mode + fmt):
                name = "in" + mode + fmt.replace(".", "")
                _, _, rec = self.thing(name, compress=mode, fmt=fmt)
                top = drive.inside(rec["id"], "")["rows"][0]
                self.assertEqual((top["name"], top["count"]), (name, 3))
                rows = drive.inside(rec["id"], name)["rows"]
                self.assertEqual([r["name"] for r in rows if r["folder"]], ["src", "sub"])
                out = drive.take_out(rec["id"], name + "/[odd] *name?.txt", Job())["path"]
                self.assertEqual(open(out).read(), "odd")
                folder = drive.take_out(rec["id"], name + "/sub", Job())["path"]
                self.assertEqual(open(folder + "/deep/x.txt").read(), "x")
                with self.assertRaises(util.Problem):
                    drive.take_out(rec["id"], "../../etc", Job())


class Adopt(Base):
    def loose(self, name, data=b"old"):
        return os.path.dirname(put(name + "/a.txt", data, os.path.dirname(self.root[self.a])))

    class S:
        def __init__(self, *items): self.items = {i["id"]: i for i in items}

    def test_stays_where_it_is(self):
        p = self.loose("Taxes")
        put("Attic-not/x", b"1", os.path.dirname(self.root[self.a]))
        self.assertEqual([t["name"] for t in drive.loose(self.a, self.root[self.a])], ["Attic-not", "Taxes"])
        rec = drive.adopt(self.a, p, self.S(), Job())
        self.assertEqual(open(p + "/a.txt").read(), "old")
        self.assertEqual([t["name"] for t in drive.loose(self.a, self.root[self.a])], ["Attic-not"])
        drive.verify(rec["id"], Job())
        store.restore(rec["id"], Job())
        self.assertEqual(open(rec["members"][0] + "/a.txt").read(), "old")
        put("Taxes/b.txt", b"b", os.path.dirname(self.root[self.a]))
        put("Taxes/a.txt", b"edited", os.path.dirname(self.root[self.a]))
        with self.assertRaisesRegex(util.Problem, "Accept as it is"):
            drive.verify(rec["id"], Job())
        drive.accept(rec["id"], Job())
        drive.verify(rec["id"], Job())
        store.unlist(store.record(rec["id"]), self.root[self.a])
        self.assertTrue(os.path.exists(p + "/b.txt"))

    def test_a_different_folder_with_the_same_name_is_not_a_copy(self):
        put("Documents/Plans/a.txt", b"mac")
        it = scan.item("files", os.path.join(H, "Documents/Plans"))
        rec = drive.adopt(self.a, self.loose("Plans", b"drive"), self.S(it), Job())
        self.assertNotEqual(rec["item"], it["id"])
        self.assertFalse(os.path.lexists(rec["members"][0]))
        put("Documents/Same/a.txt", b"one")
        it = scan.item("files", os.path.join(H, "Documents/Same"))
        self.assertEqual(drive.adopt(self.a, self.loose("Same", b"one"), self.S(it), Job())["item"], it["id"])

    def test_refuses_what_is_not_loose(self):
        for p in (self.root[self.a], os.path.dirname(self.root[self.a]), H, "/etc"):
            with self.assertRaises(util.Problem):
                drive.adopt(self.a, p, self.S(), Job())

    def test_a_forged_record_cannot_reach_outside(self):
        rec = drive.adopt(self.a, self.loose("Forge"), self.S(), Job())
        for bad in ("../../x", "..", ".", "/etc/hosts", "../.attic"):
            with self.assertRaises(util.Problem):
                store.payload_of(dict(rec, payload=bad), self.root[self.a])
        with self.assertRaises(util.Problem):
            store.payload_of(dict(rec, adopted=False), self.root[self.a])


class RealVolumes(Base):
    """Actual separate disks, one of them exFAT, which cannot hold links."""
    def setUp(self):
        super().setUp()
        self.vols = []
        for name, fs in (("ATTICAPFS", "APFS"), ("ATTICEXFAT", "ExFAT")):
            img, mnt = os.path.join(TMP, "%s%d.dmg" % (name, Base.n)), os.path.join(TMP, "mnt%s%d" % (name, Base.n))
            os.makedirs(mnt)
            if subprocess.run(["hdiutil", "create", "-size", "600m", "-type", "SPARSE", "-fs", fs, "-volname", name, img], capture_output=True).returncode \
                    or subprocess.run(["hdiutil", "attach", "-nobrowse", "-mountpoint", mnt, img + ".sparseimage"], capture_output=True).returncode:
                self.skipTest("disk images are not available here")
            self.addCleanup(subprocess.run, ["hdiutil", "detach", "-force", mnt], capture_output=True)
            store.set_dest(mnt)
            self.vols.append((util.settings.get("dest"), mnt))

    def test_plain_folder_survives_exfat_and_back(self):
        (apfs, _), (ex, mnt) = self.vols
        p, _, rec = self.thing("vol", dest=apfs, compress="never", after="keep")
        before = facts(p)
        shutil.rmtree(p)
        on_ex = drive.transfer(rec["id"], ex, True, Job())
        self.assertEqual(on_ex["mode"], "packed")
        back = drive.transfer(on_ex["id"], apfs, True, Job())
        drive.verify(back["id"], Job())
        store.restore(back["id"], Job())
        self.assertEqual(facts(p), before)
        v = drive.view(ex)
        for _ in range(50):
            if not v["looking"]:
                break
            time.sleep(.1)
            v = drive.view(ex)
        subprocess.run(["hdiutil", "detach", "-force", mnt], capture_output=True)
        v = drive.view(ex)  # unplugged: still says what it knows
        self.assertEqual((v["connected"], bool(v["room"]["total"])), (False, True))
        with self.assertRaisesRegex(util.Problem, "Connect"):
            drive.transfer(back["id"], ex, False, Job())


if __name__ == "__main__":
    unittest.main()
