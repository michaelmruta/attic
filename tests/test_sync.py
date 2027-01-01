"""Sync, undo, one-button clean-up and remote access. Uses throwaway folders."""
import json, os, shutil, ssl, sys, threading, time, unittest, urllib.error, urllib.request
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from test_attic import H, TMP, BIN, Job, fake_trash, put
import easy, history, remote, server, store, sync, util

sync.trash = fake_trash


class Sync(unittest.TestCase):
    n = 0

    def setUp(self):
        Sync.n += 1
        self.src, self.drive = os.path.join(H, "Work/p%d" % self.n), os.path.join(TMP, "drive%d" % self.n)
        os.makedirs(self.drive)
        for k, v in {"a.txt": b"a", "sub/b.txt": b"b", "sub/deep/c.txt": b"c", "node_modules/x.js": b"x"}.items():
            put("Work/p%d/%s" % (self.n, k), v)
        os.symlink("a.txt", self.src + "/link")
        os.makedirs(self.src + "/empty")
        store.set_dest(self.drive)
        self.item = {"id": "i%d" % self.n, "name": "p%d" % self.n, "category": "projects", "members": [self.src], "group": "~/Work"}
        self.p = sync.add(self.item, util.settings.get("dest"), True)
        self.there = sync.remote(self.p)
        self.go()

    def tearDown(self):
        sync.drop(self.p["id"])

    def go(self, **kw):
        return sync.run(self.p["id"], Job(), **kw)

    def at(self, side, rel, data=None):
        p = os.path.join(self.src if side == "mac" else self.there, rel)
        if data is None:
            return open(p, "rb").read() if os.path.lexists(p) else None
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "wb") as f:
            f.write(data)

    def saved(self):
        """Everything set aside on the drive."""
        out = []
        for d, _, fs in os.walk(os.path.join(self.drive, ".attic/Synced/_replaced")):
            out += [open(os.path.join(d, f), "rb").read() for f in fs]
        return out

    def test_first_sync(self):
        self.assertEqual(self.at("drive", "sub/deep/c.txt"), b"c")
        self.assertEqual(os.readlink(self.there + "/link"), "a.txt")
        self.assertTrue(os.path.isdir(self.there + "/empty"))
        self.assertFalse(os.path.exists(self.there + "/node_modules"))
        self.assertEqual(self.go()["bytes"], 0)
        self.assertFalse(sync.due(sync.get(self.p["id"])))

    def test_both_directions(self):
        self.at("mac", "a.txt", b"mac edit")
        self.at("drive", "sub/b.txt", b"drive edit")
        self.at("drive", "new/d.txt", b"d")
        self.assertTrue(sync.due(sync.get(self.p["id"])))
        r = self.go()
        self.assertEqual((r["up"], r["down"], r["conflicts"]), (1, 2, 0))
        self.assertEqual((self.at("drive", "a.txt"), self.at("mac", "sub/b.txt"), self.at("mac", "new/d.txt")), (b"mac edit", b"drive edit", b"d"))

    def test_conflict_mac_wins_and_other_is_kept(self):
        self.at("mac", "a.txt", b"from mac")
        self.at("drive", "a.txt", b"from drive")
        self.assertEqual(self.go()["conflicts"], 1)
        self.assertEqual((self.at("mac", "a.txt"), self.at("drive", "a.txt")), (b"from mac", b"from drive".replace(b"drive", b"mac")))
        self.assertIn(b"from drive", self.saved())
        self.assertEqual(sync.get(self.p["id"])["conflicts"][0]["path"], "a.txt")

    def test_removed_on_mac_edited_on_drive(self):
        os.remove(self.src + "/a.txt")
        self.at("drive", "a.txt", b"edited there")
        self.go()
        self.assertIsNone(self.at("mac", "a.txt"))
        self.assertIsNone(self.at("drive", "a.txt"))
        self.assertIn(b"edited there", self.saved())

    def test_removed_on_drive_edited_on_mac(self):
        os.remove(self.there + "/a.txt")
        self.at("mac", "a.txt", b"still working")
        self.go()
        self.assertEqual(self.at("drive", "a.txt"), b"still working")

    def test_removals_travel_and_are_recoverable(self):
        shutil.rmtree(self.there + "/sub")
        before = set(os.listdir(BIN))
        self.go()
        self.assertFalse(os.path.exists(self.src + "/sub"))
        new = [n for n in os.listdir(BIN) if n not in before]
        self.assertEqual(len(new), 1)
        self.assertEqual(open(os.path.join(BIN, new[0], "sub/deep/c.txt"), "rb").read(), b"c")

    def test_folder_removed_there_but_used_here_stays(self):
        shutil.rmtree(self.there + "/sub")
        self.at("mac", "sub/new.txt", b"n")
        self.go()
        self.assertEqual((self.at("mac", "sub/new.txt"), self.at("drive", "sub/new.txt")), (b"n", b"n"))
        self.assertIsNone(self.at("mac", "sub/b.txt"))

    def test_file_becomes_folder(self):
        os.remove(self.src + "/a.txt")
        self.at("mac", "a.txt/inner", b"i")
        self.go()
        self.assertEqual(self.at("drive", "a.txt/inner"), b"i")

    def test_missing_side_is_never_a_removal(self):
        os.rename(self.src, self.src + "-moved")
        with self.assertRaises(util.Problem):
            self.go()
        self.assertEqual(self.at("drive", "a.txt"), b"a")
        os.rename(self.src + "-moved", self.src)
        os.rename(self.there, self.there + "-moved")
        with self.assertRaises(util.Problem):
            self.go()
        self.assertEqual(self.at("mac", "a.txt"), b"a")
        os.rename(self.there + "-moved", self.there)

    def test_unreadable_folder_stops_the_sync(self):
        os.chmod(self.src + "/sub", 0)
        self.addCleanup(os.chmod, self.src + "/sub", 0o755)
        with self.assertRaises(util.Problem):
            self.go()
        self.assertEqual(self.at("drive", "sub/b.txt"), b"b")

    def test_mass_removal_asks_first(self):
        for n in range(30):
            self.at("mac", "many/%d" % n, b"%d" % n)
        self.go()
        shutil.rmtree(self.there + "/many")
        with self.assertRaises(util.Problem):
            self.go()
        self.assertEqual(sync.get(self.p["id"])["state"], "ask")
        self.assertEqual(self.at("mac", "many/3"), b"3")
        self.go(force=True)
        self.assertIsNone(self.at("mac", "many/3"))

    def test_copy_back(self):
        fake_trash(self.src)
        self.go(back=True)
        self.assertEqual((self.at("mac", "a.txt"), self.at("mac", "sub/deep/c.txt")), (b"a", b"c"))

    def test_left_out_folder_is_not_a_removal(self):
        self.at("mac", "venv/keep.txt", b"k")
        self.go()
        self.assertEqual(self.at("drive", "venv/keep.txt"), b"k")
        self.at("mac", "venv/pyvenv.cfg", b"now it is rebuildable")
        self.go()
        self.assertEqual((self.at("mac", "venv/keep.txt"), self.at("drive", "venv/keep.txt")), (b"k", b"k"))

    def test_stopped_half_way_carries_on(self):
        class Stop(Job):
            left = 3
            def check(self):
                self.left -= 1
                if self.left < 0:
                    raise KeyboardInterrupt
        for n in range(6):
            self.at("mac", "f%d" % n, b"%d" % n)
        with self.assertRaises(KeyboardInterrupt):
            sync.run(self.p["id"], Stop())
        self.go()
        self.assertEqual([self.at("drive", "f%d" % n) for n in range(6)], [b"%d" % n for n in range(6)])
        self.assertEqual([n for _, _, fs in os.walk(self.there) for n in fs if n.startswith(".attic-")], [])

    def test_overlap_is_refused(self):
        with self.assertRaises(util.Problem):
            sync.add(dict(self.item, id="inner", members=[self.src + "/sub"]), self.p["dest"], False)


class Labels(unittest.TestCase):
    def test_disk_and_path(self):
        self.assertEqual([store.label(p) for p in ("/Volumes/Backup/Music/Attic", "/Volumes/Backup/Attic", "/Volumes/Backup/Music", util.HOME + "/Backups/.attic")], ["Backup / Music", "Backup", "Backup / Music", "This Mac / Backups"])


class Undo(unittest.TestCase):
    def test_puts_back_once(self):
        old, where = put("undo/me.txt"), os.path.join(BIN, "me.txt")
        os.rename(old, where)
        job = type("J", (), {"kind": "trash", "log": {}, "undo": []})()
        history.step(job, "me", 5, [[old, where, os.lstat(where).st_ino]])
        e = next(e for e in history.view()["entries"] if e["name"] == "me")
        self.assertTrue(e["canUndo"])
        self.assertNotIn("moves", e)
        self.assertEqual(history.undo(job.undo)["back"], 1)
        self.assertTrue(os.path.exists(old))
        with self.assertRaises(util.Problem):
            history.undo(job.undo)

    def test_never_overwrites(self):
        old, where = put("undo/busy.txt"), os.path.join(BIN, "busy.txt")
        os.rename(old, where)
        put("undo/busy.txt", b"newer")
        job = type("J", (), {"kind": "trash", "log": {}, "undo": []})()
        history.step(job, "busy", 5, [[old, where, os.lstat(where).st_ino]])
        with self.assertRaises(util.Problem):
            history.undo(job.undo)
        self.assertEqual(open(old, "rb").read(), b"newer")


class Easy(unittest.TestCase):
    def setUp(self):
        G, old = 1 << 30, time.time() - 300 * 86400
        row = lambda i, cat, size, **k: dict({"id": i, "name": i, "category": cat, "members": ["/x/" + i], "where": i, "size": size, "frees": size, "tags": [], "why": "", "last": old}, **k)
        self.sc = type("S", (), {"items": {i["id"]: i for i in [row("dep", "rebuildable", 2 * G, suggest=True, canTrash=True, members=["/x/proj/node_modules"]), row("model", "models", 5 * G, verdict="go", canTrash=True),
                                                                row("kept", "models", 50 * G, verdict="keep", canTrash=True), row("proj", "projects", 10 * G), row("fresh", "projects", 90 * G, last=time.time())]}})()
        self.sc.get = lambda i: self.sc.items[i]
        self.cl = type("C", (), {"items": {}})()
        easy._sims.update(when=time.time(), list={"devices": []})
        for name, v in (("dest_state", lambda i=None: {"id": "d", "name": "D", "connected": True, "same": False, "free": 999 * G}), ("route", lambda p, c: "d"), ("records", lambda: [])):
            self.addCleanup(setattr, store, name, getattr(store, name))
            setattr(store, name, v)

    def names(self, gb):
        return [i["name"] for i in easy.reach(gb << 30, self.sc, self.cl)["items"]]

    def test_least_intrusive_first(self):
        self.assertEqual(self.names(1), ["dep"])
        self.assertEqual(self.names(6), ["dep", "model"])
        self.assertEqual(self.names(14), ["dep", "model", "proj"])
        r = easy.reach(100 << 30, self.sc, self.cl)
        self.assertEqual(r["total"] >> 30, 15)  # node_modules inside the project is counted once
        self.assertGreater(r["short"], 0)

    def test_simulators_are_listed_but_never_picked_for_a_goal(self):
        easy._sims["list"] = {"devices": [{"id": "s", "name": "iPhone 8", "os": "iOS 15.2", "size": 9 << 30, "usable": False, "running": False, "renamed": False, "last": None}]}
        self.assertIn("sim:s", [i["key"] for i in easy.safe(self.sc, self.cl)])
        self.assertNotIn("iPhone 8", self.names(500))

    def test_only_what_was_offered(self):
        for what in ({"key": "mac:proj", "do": "trash"}, {"key": "nope:1", "do": "trash"}):
            with self.assertRaises(util.Problem):
                easy.check(what, self.sc, self.cl)


class Remote(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        remote.start(server.RemoteHandler)
        cls.url = "https://127.0.0.1:%d" % remote.conf()["port"]
        cls.ctx = ssl._create_unverified_context()  # self-made certificate, loopback only

    @classmethod
    def tearDownClass(cls):
        remote.stop()

    def ask(self, path, body=None, **headers):
        r = urllib.request.Request(self.url + path, None if body is None else json.dumps(body).encode(), dict({"Content-Type": "application/json"}, **headers))
        try:
            with urllib.request.build_opener(urllib.request.HTTPSHandler(context=self.ctx), type("N", (urllib.request.HTTPRedirectHandler,), {"redirect_request": lambda *a: None})).open(r, timeout=10) as f:
                return f.status, f.read(), f.headers
        except urllib.error.HTTPError as e:
            return e.code, e.read(), e.headers

    def key(self, look=False):
        code = remote.new_code(look)["code"]
        s, _, h = self.ask("/api/pair", {"code": code[:4].lower() + " " + code[4:], "name": "iPad <b>"})
        self.assertEqual(s, 200)
        self.assertIn("Secure; HttpOnly; SameSite=Strict", h["Set-Cookie"])
        return h["Set-Cookie"].split(";")[0]

    def test_strangers_get_nothing(self):
        self.assertEqual(self.ask("/")[0], 302)
        for p in ("/api/state", "/api/items", "/app.js", "/photo?f=1", "/checklist.csv"):
            self.assertEqual(self.ask(p)[0], 403, p)
        self.assertEqual(self.ask("/api/trash", {"ids": []})[0], 403)
        self.assertEqual(self.ask("/api/state", Cookie="attic=%s" % server.TOKEN)[0], 403)
        self.assertEqual(self.ask("/pair")[0], 200)

    def test_paired_device(self):
        c = self.key()
        s, body, _ = self.ask("/api/state", Cookie=c)
        self.assertEqual((s, json.loads(body)["device"]["look"]), (200, False))
        self.assertIn(b"data-remote", self.ask("/", Cookie=c)[1])
        for p in ("/api/remote", "/api/qr"):
            self.assertEqual(self.ask(p, Cookie=c)[0], 403)
        for p in ("/api/remote", "/api/reveal"):
            self.assertEqual(self.ask(p, {"do": "off"}, Cookie=c)[0], 403)
        self.assertEqual(self.ask("/api/ui", {"theme": "system"}, Cookie=c)[0], 200)
        self.assertEqual(self.ask("/api/state", Cookie=c, Host="evil.example:%d" % remote.conf()["port"])[0], 403)
        self.assertEqual(self.ask("/api/ui", {}, Cookie=c, Origin="https://evil.example")[0], 403)
        self.assertNotIn(c.split("=", 1)[1], json.dumps(util.settings.data))
        remote.remove(remote.conf()["devices"][-1]["id"])
        self.assertEqual(self.ask("/api/state", Cookie=c)[0], 403)

    def test_look_only(self):
        c = self.key(True)
        self.assertEqual(self.ask("/api/items", Cookie=c)[0], 200)
        self.assertEqual(self.ask("/api/ui", {"theme": "dark"}, Cookie=c)[0], 403)

    def test_codes(self):
        code = remote.new_code()["code"]
        for _ in range(5):
            self.assertEqual(self.ask("/api/pair", {"code": "WRONGONE"})[0], 400)
        self.assertEqual(self.ask("/api/pair", {"code": code})[0], 400)
        code = remote.new_code()["code"]
        self.assertEqual(self.ask("/api/pair", {"code": code})[0], 200)
        self.assertEqual(self.ask("/api/pair", {"code": code})[0], 400)

    def test_certificate_is_the_one_shown(self):
        import hashlib
        pem = ssl.get_server_certificate(("127.0.0.1", remote.conf()["port"]))
        self.assertEqual(hashlib.sha256(ssl.PEM_cert_to_DER_cert(pem)).hexdigest().upper(), remote.fingerprint().replace(":", ""))
        self.assertEqual(os.stat(remote.KEY).st_mode & 0o077, 0)

    def test_only_nearby(self):
        self.assertEqual([remote.nearby(a) for a in ("192.168.1.9", "10.0.0.2", "8.8.8.8", "x")], [True, True, False, False])

    def test_slow_device_blocks_nobody(self):
        import socket
        s = socket.create_connection(("127.0.0.1", remote.conf()["port"]))
        self.addCleanup(s.close)
        t = time.time()
        self.ask("/pair")
        self.assertLess(time.time() - t, 5)


if __name__ == "__main__":
    unittest.main()
