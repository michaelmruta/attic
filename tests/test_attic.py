"""Runs against a throwaway home folder. Never touches real files."""
import json, os, shutil, subprocess, sys, tempfile, unicodedata, unittest
TMP = os.path.realpath(tempfile.mkdtemp(prefix="attic-test-"))
os.environ["ATTIC_HOME"] = os.path.join(TMP, "home")
os.makedirs(os.environ["ATTIC_HOME"])
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "engine"))
import aar, makers, models, scan, store, tidy, util

H = util.HOME
BIN = os.path.join(TMP, "trash")
os.makedirs(BIN)


def fake_trash(p):
    if os.path.lexists(p):
        shutil.move(p, util.unique(os.path.join(BIN, os.path.basename(p))))


store.trash = fake_trash


class Job:
    freed = part = 0
    stage = ""
    def check(self): pass


def put(rel, data=b"hello", base=H):
    p = os.path.join(base, rel)
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p, "wb") as f:
        f.write(data)
    return p


def facts(path):
    parent, name = os.path.split(path)
    t = aar.walk(parent, [name])
    same = lambda k: unicodedata.normalize("NFC", k)
    return {same(k): (e[0], e[1], e[3]) for k, e in t.items()}, {same(k): v for k, v in aar.hash_tree(parent, t, lambda n: None).items()}


class Archive(unittest.TestCase):
    def setUp(self):
        self.drive = tempfile.mkdtemp(dir=TMP)
        store.set_dest(self.drive)
        self.root = store.current()[1]

    def project(self, name):
        put("Desktop/%s/src/main ü.py" % name, os.urandom(300000))
        put("Desktop/%s/package.json" % name, b"{}")
        put("Desktop/%s/node_modules/x/i.js" % name, b"x" * 9000)
        p = os.path.join(H, "Desktop", name)
        if not os.path.lexists(p + "/link"):
            os.symlink("src/main ü.py", p + "/link")
        os.makedirs(p + "/empty", exist_ok=True)
        os.chmod(p + "/package.json", 0o755)
        subprocess.run(["xattr", "-w", "com.attic.test", "tagged", p + "/package.json"], check=True)
        return p, scan.item("projects", p, shelf=["Projects", "Desktop"])

    def test_round_trip_is_identical(self):
        for mode in ("auto", "never", "always"):
            with self.subTest(mode):
                p, it = self.project("rt-" + mode)
                before = facts(p)
                rec = store.archive(it, Job(), "trash", mode)
                self.assertFalse(os.path.exists(p))
                self.assertEqual(rec["mode"], "plain" if mode == "never" else "packed")
                store.restore(rec["id"], Job())
                self.assertEqual(facts(p), before)
                self.assertTrue(os.access(p + "/package.json", os.X_OK))
                self.assertIn(b"tagged", subprocess.run(["xattr", "-p", "com.attic.test", p + "/package.json"], stdout=subprocess.PIPE).stdout)

    def test_keep_leaves_original(self):
        p, it = self.project("keep")
        store.archive(it, Job(), "keep")
        self.assertTrue(os.path.exists(p))

    def test_damaged_copy_never_costs_the_original(self):
        p, it = self.project("damage")
        real = aar.pack

        def bad(base, rel, out, *a):
            real(base, rel, out, *a)
            with open(out, "r+b") as f:
                f.seek(os.path.getsize(out) // 2)
                f.write(b"\0" * 64)
        store.aar.pack = bad
        try:
            with self.assertRaises(util.Problem):
                store.archive(it, Job(), "trash")
        finally:
            store.aar.pack = real
        self.assertTrue(os.path.exists(p + "/package.json"))
        self.assertFalse([r for r in store.records() if r["item"] == it["id"]])
        left = [f for _, _, fs in os.walk(self.root) for f in fs if "partial" in f]
        self.assertEqual(left, [])

    def test_change_during_copy_keeps_original(self):
        p, it = self.project("busy")
        real = store.save

        def late(*a):
            real(*a)
            put("Desktop/busy/new.txt", b"written while copying")
        store.save = late
        try:
            with self.assertRaisesRegex(util.Problem, "changed while copying"):
                store.archive(it, Job(), "trash")
        finally:
            store.save = real
        self.assertTrue(os.path.exists(p + "/new.txt"))

    def test_restore_rejects_damaged_archive(self):
        p, it = self.project("rot")
        rec = store.archive(it, Job(), "trash")
        f = os.path.join(self.root, rec["payload"])
        with open(f, "r+b") as fh:
            fh.seek(os.path.getsize(f) // 2)
            fh.write(b"\1" * 64)
        with self.assertRaises(util.Problem):
            store.restore(rec["id"], Job())
        self.assertFalse(os.path.exists(p))

    def test_restore_never_overwrites(self):
        p, it = self.project("clash")
        rec = store.archive(it, Job(), "keep")
        put("Desktop/clash/package.json", b"newer work")
        store.restore(rec["id"], Job())
        self.assertEqual(open(p + "/package.json").read(), "newer work")
        self.assertTrue(os.path.exists(os.path.join(H, "Desktop/Restored clash/package.json")))

    def test_skip_rebuildable(self):
        p, it = self.project("slim")
        rec = store.archive(it, Job(), "trash", skip_rebuildable=True)
        store.restore(rec["id"], Job())
        self.assertTrue(os.path.exists(p + "/src"))
        self.assertFalse(os.path.exists(p + "/node_modules"))

    def test_same_name_twice_keeps_both(self):
        p, it = self.project("twice")
        a, b = store.archive(it, Job(), "keep"), store.archive(it, Job(), "keep")
        self.assertNotEqual(a["payload"], b["payload"])

    def test_catalog_survives_reinstall(self):
        p, it = self.project("reinstall")
        rec = store.archive(it, Job(), "trash")
        shutil.rmtree(store.CATALOG)
        self.assertIn(rec["id"], [r["id"] for r in store.records()])  # comes back from the second copy
        shutil.rmtree(store.SPARE)
        store.open_catalog()
        self.assertTrue(os.path.exists(os.path.join(store.SPARE, rec["id"] + ".files.gz")))  # and the other way round
        store.restore(rec["id"], Job())
        self.assertTrue(os.path.exists(p))

    def test_nothing_but_a_marker_on_the_drive(self):
        p, it = self.project("clean")
        store.archive(it, Job(), "keep")
        root = store.current()[1]
        self.assertEqual([n for n in os.listdir(root) if n.startswith((".", "_")) or os.path.isfile(os.path.join(root, n))], [".attic.json"])
        with open(os.path.join(store.CATALOG, "Inventory.csv"), encoding="utf-8-sig") as f:
            self.assertIn("clean", f.read())

    def test_old_catalog_moves_off_the_drive(self):
        ident, root = store.current()
        p, it = self.project("old")
        rec = store.archive(it, Job(), "trash")

        def older(extra=False, broken=False):
            c = os.path.join(root, "_catalog")
            os.makedirs(c)
            for n in (rec["id"] + ".item.json", rec["id"] + ".files.gz"):
                shutil.copyfile(os.path.join(store.LOCAL, n), os.path.join(c, n))
                if not broken:
                    for d in (store.LOCAL, store.SPARE):
                        os.remove(os.path.join(d, n))
            if os.path.exists(os.path.join(root, ".attic.json")):
                os.rename(os.path.join(root, ".attic.json"), os.path.join(c, "attic.json"))
            with open(os.path.join(root, "Inventory.csv"), "w", encoding="utf-8-sig") as f:
                f.write("Item,Category,Original location,Archived on\n")
            with open(os.path.join(root, "How to open these files.txt"), "w") as f:
                f.write("my own notes")
            if extra:
                with open(os.path.join(c, "mine.txt"), "w") as f:
                    f.write("x")
            return c
        c = older()
        self.assertEqual(store.dest_info(ident), root)  # still known by its old marker
        store.fetch_catalogs()
        self.assertFalse(os.path.exists(c) or os.path.exists(os.path.join(root, "Inventory.csv")))
        self.assertTrue(os.path.exists(os.path.join(root, "How to open these files.txt")))  # not Attic's text, so it stays
        self.assertEqual(store.dest_info(ident), root)
        c = older(extra=True)
        store.fetch_catalogs()
        self.assertEqual(os.listdir(c), ["mine.txt"])
        shutil.rmtree(c)
        with open(os.path.join(store.LOCAL, rec["id"] + ".files.gz"), "rb") as f:
            good = f.read()
        c = older(broken=True)
        with open(os.path.join(store.LOCAL, rec["id"] + ".files.gz"), "wb") as f:
            f.write(good[:20])
        store.fetch_catalogs()
        self.assertEqual(len(os.listdir(c)), 3)  # the copy here is unreadable, so the drive keeps its own
        with open(os.path.join(store.LOCAL, rec["id"] + ".files.gz"), "wb") as f:
            f.write(good)
        store.fetch_catalogs()
        self.assertFalse(os.path.exists(c))
        store.restore(rec["id"], Job())
        self.assertTrue(os.path.exists(p))

    def test_folder_is_hidden_and_old_ones_get_hidden(self):
        ident, root = store.current()
        self.assertEqual(os.path.basename(root), ".attic")
        self.assertFalse([n for n in os.listdir(os.path.dirname(root)) if n == "Attic"])
        p, it = self.project("hid")
        rec = store.archive(it, Job(), "trash")
        old = os.path.join(os.path.dirname(root), "Attic")
        os.rename(root, old)
        store.settings.set(dests={**store.settings.get("dests"), ident: dict(store.conf(ident), root=old)})
        self.assertIn((ident, old), store.visible())
        os.mkdir(root)  # a folder with the hidden name is already there: both stay as they are
        self.assertNotIn((ident, old), store.visible())
        os.rmdir(root)
        store.set_dest(os.path.dirname(root))  # choosing the same place again finds the old folder
        self.assertEqual(store.current(), (ident, old))
        store.hide(ident, old)
        self.assertEqual((store.current(), store.conf(ident)["root"]), ((ident, root), root))
        self.assertFalse(store.visible() or os.path.exists(old))
        store.restore(rec["id"], Job())
        self.assertTrue(os.path.exists(p))

    def test_beside_the_app(self):
        was, store.TEST = store.TEST, False
        try:
            for f, want in (("/x/attic/dist/Attic.app/Contents/Resources/engine/store.py", "/x/attic"), ("/Applications/Attic.app/Contents/Resources/engine/store.py", "/Applications"), ("/x/attic/engine/store.py", "/x/attic")):
                store.__file__, keep = f, store.__file__
                self.assertEqual(store.beside_app(), want)
                store.__file__ = keep
            kept = tempfile.mkdtemp(dir=H)
            store.settings.set(catalog=kept)
            self.assertNotEqual(store.beside_app(), kept)  # no catalog in there any more
            os.mkdir(os.path.join(kept, "Attic Catalog"))
            self.assertEqual(store.beside_app(), kept)
        finally:
            store.TEST = was
            store.settings.set(catalog=None)
        self.assertEqual(store.open_catalog("/System"), (store.SPARE, store.SPARE))

    def test_restore_stays_inside_home(self):
        self.assertTrue(store.safe_target("/etc/passwd").startswith(H + "/"))
        self.assertTrue(store.safe_target(H + "/../../etc/x").startswith(H + "/"))

    def test_ollama_shared_files_stay(self):
        for d, b in (("aaa", b"A" * 2000), ("bbb", b"B" * 2000), ("common", b"C" * 2000)):
            put(".ollama/models/blobs/sha256-" + d, b)
        for n, own in (("one", "aaa"), ("two", "bbb")):
            put(".ollama/models/manifests/registry.ollama.ai/library/%s/latest" % n,
                json.dumps({"layers": [{"digest": "sha256:" + own}, {"digest": "sha256:common"}]}).encode())
        one = next(m for m in models.ollama() if m["name"] == "one:latest")
        rec = store.archive(one, Job(), "trash")
        blobs = os.path.join(H, ".ollama/models/blobs/")
        self.assertEqual(sorted(os.listdir(blobs)), ["sha256-bbb", "sha256-common"])
        self.assertIn("two:latest", [m["name"] for m in models.ollama()])
        os.remove(blobs + "sha256-common")
        store.restore(rec["id"], Job())
        self.assertEqual(sorted(os.listdir(blobs)), ["sha256-aaa", "sha256-bbb", "sha256-common"])

    def test_hugging_face_shared_store(self):
        hub = ".cache/huggingface/hub/"
        put(hub + "blobs/aa/w1", b"W" * 5000)
        put(hub + "blobs/bb/both", b"S" * 5000)
        for n, own in (("a", "aa/w1"), ("b", None)):
            snap = os.path.join(H, hub, "models--org--%s/snapshots/1" % n)
            os.makedirs(snap)
            os.symlink("../../../blobs/bb/both", snap + "/shared.safetensors")
            if own:
                os.symlink("../../../blobs/" + own, snap + "/model.safetensors")
        a = next(m for m in models.hugging_face() if m["name"] == "org/a")
        rec = store.archive(a, Job(), "trash")
        self.assertFalse(os.path.exists(os.path.join(H, hub, "blobs/aa/w1")))
        self.assertTrue(os.path.exists(os.path.join(H, hub, "models--org--b/snapshots/1/shared.safetensors")))
        store.restore(rec["id"], Job())
        self.assertEqual(os.path.getsize(os.path.join(H, hub, "models--org--a/snapshots/1/model.safetensors")), 5000)


class Important(unittest.TestCase):
    def test_unbacked_projects_are_important(self):
        put("Sites/notes only/plan.dat")
        got = {i["name"]: i for i in scan.scan_projects([])}
        self.assertTrue(got["notes only"]["important"])


class Pack(unittest.TestCase):
    def folder(self, name):
        p = os.path.join(H, "Desktop", name)
        put("Desktop/%s/src/caf\u00e9.txt" % name, b"data" * 5000)
        put("Desktop/%s/package.json" % name, b"{}")
        put("Desktop/%s/node_modules/x/i.js" % name, b"x" * 9000)
        put("Desktop/%s/api/venv/pyvenv.cfg" % name)
        os.link(p + "/package.json", p + "/hard.json")
        os.symlink("src", p + "/link")
        os.makedirs(p + "/empty")
        os.chmod(p + "/package.json", 0o755)
        return p

    def test_zip_and_tar_round_trip(self):
        for fmt in ("zip", "tar.gz"):
            with self.subTest(fmt):
                p = self.folder("pk-" + fmt[:3])
                before = facts(p)
                r = store.pack_folder(p, Job(), fmt, False, True)
                self.assertFalse(os.path.exists(p))
                aar.unpack(r["path"], os.path.dirname(p), lambda: None)
                self.assertEqual(facts(p), before)
                self.assertTrue(os.access(p + "/package.json", os.X_OK))

    def test_leaves_out_only_what_is_really_rebuildable(self):
        p = self.folder("pk-skip")
        put("Desktop/pk-skip/.git/refs/heads/venv", b"abc")
        for fmt in ("zip", "tar.gz"):
            r = store.pack_folder(p, Job(), fmt, True, False)
            got = aar.contents(r["path"], lambda n: None, fmt)
            self.assertFalse([g for g in got if "node_modules" in g])
            self.assertIn("pk-skip/.git/refs/heads/venv", got)  # the branch survives, so venv folders are kept too
            self.assertIn("pk-skip/api/venv/pyvenv.cfg", got)

    def test_damage_is_noticed(self):
        for fmt in ("zip", "tar.gz"):
            p = self.folder("pk-bad" + fmt[:3])
            real = aar.pack

            def bad(base, rel, out, *a):
                real(base, rel, out, *a)
                with open(out, "r+b") as f:
                    f.seek(os.path.getsize(out) // 3)
                    f.write(b"\7" * 40)
            aar.pack = bad
            try:
                with self.assertRaises(util.Problem):
                    store.pack_folder(p, Job(), fmt, False, True)
            finally:
                aar.pack = real
            self.assertTrue(os.path.exists(p + "/package.json"))
            self.assertFalse(os.path.exists(p + "." + fmt))

    def test_clear_only_removes_rebuildable(self):
        p = self.folder("pk-clear")
        put("Desktop/pk-clear/Pods/mine.txt")  # no Podfile beside it, so not CocoaPods
        store.clear_rebuildable(p, Job())
        self.assertFalse(os.path.exists(p + "/node_modules"))
        self.assertFalse(os.path.exists(p + "/api/venv"))
        self.assertTrue(os.path.exists(p + "/Pods/mine.txt") and os.path.exists(p + "/src"))

    def test_protected_folders(self):
        for f in (H, H + "/Library", "/etc"):
            os.makedirs(H + "/Library", exist_ok=True)
            with self.assertRaises(util.Problem):
                store.check_folder(f)
        with self.assertRaises(util.Problem):
            store.check_folder(H + "/Desktop", removing=True)

    def test_archive_formats_restore_and_replace_old(self):
        store.set_dest(tempfile.mkdtemp(dir=TMP))
        for fmt in ("zip", "tar.gz"):
            p = self.folder("fm-" + fmt[:3])
            it, before = scan.item("projects", p, shelf=["Projects"]), facts(p)
            a = store.archive(it, Job(), "keep", fmt=fmt)
            b = store.archive(it, Job(), "trash", fmt=fmt, newest=True)
            self.assertTrue(b["payload"].endswith("." + fmt))
            self.assertEqual([r["id"] for r in store.records() if r["item"] == it["id"]], [b["id"]])
            self.assertFalse(os.path.exists(os.path.join(store.current()[1], a["payload"])))
            store.restore(b["id"], Job())
            self.assertEqual(facts(p), before)


class Makers(unittest.TestCase):
    def test_company_and_category(self):
        def who(authority, bid, credit="", cat=""):
            real, makers.run = makers.run, lambda *a: (0, "", "Authority=" + authority)
            try:
                return makers.describe("x", {"CFBundleIdentifier": bid, "NSHumanReadableCopyright": credit, "LSApplicationCategoryType": cat}, "Thing")
            finally:
                makers.run = real
        self.assertEqual(who("Developer ID Application: Hilary Stout (VDXQ22DGB9)", "com.x.y", "Copyright © 2026 Anysphere. All rights reserved."), ("Anysphere", ""))
        self.assertEqual(who("Developer ID Application: Docker Inc (9BNSXJN65R)", "com.x.y", "Copyright © 2015-2024 Docker Inc.All Rights Reserved.", "public.app-category.developer-tools"), ("Docker", "Developer tools"))
        self.assertEqual(who("TNT", "com.panic.Transmit", "Copyright © 1997-2021 Panic Inc.")[0], "Panic")
        self.assertEqual(who("Developer ID Application: GEORGE NACHMAN (H7V7XYVQ7D)", "a.b.c", "GPL v2")[0], "George Nachman")


class Page(unittest.TestCase):
    @unittest.skipUnless(shutil.which("node"), "needs node")
    def test_scripts_load_together(self):
        """Every script shares one page, so the same name declared twice would stop a whole file."""
        import re
        web = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "web")
        with open(os.path.join(web, "index.html")) as f:
            names = re.findall(r'<script src="/([^"]+)"', f.read())
        self.assertIn("keys.js", names)
        with tempfile.TemporaryDirectory() as d:
            joined = os.path.join(d, "all.js")
            with open(joined, "w") as out:
                for n in names:
                    with open(os.path.join(web, n)) as f:
                        out.write(f.read() + "\n")
            with open(joined) as f:
                named = re.findall(r"^(?:async )?(?:function|const|let) (\w+)", f.read(), re.M)
            self.assertEqual(sorted({n for n in named if named.count(n) > 1}), [])
            r = subprocess.run(["node", "--check", joined], capture_output=True, text=True)
            self.assertEqual(r.returncode, 0, r.stderr)


class Remember(unittest.TestCase):
    def test_list_follows_files_without_a_scan(self):
        p = put("Sites/keepme/a.txt")
        s = scan.Scanner()
        it = scan.item("projects", os.path.dirname(p), size=5, frees=5)
        s.items, s.finished = {it["id"]: it}, 1
        shutil.move(os.path.dirname(p), H + "/elsewhere")
        s.reconcile()
        again = scan.Scanner()  # as after quitting and reopening
        self.assertEqual((again.items, again.finished), ({}, 1))
        shutil.move(H + "/elsewhere", os.path.dirname(p))
        again.reconcile()
        self.assertIn(it["id"], scan.Scanner().items)


class Models(unittest.TestCase):
    def test_same_model_matches(self):
        for a, b in (("gemma-4-26B-A4B-it-GGUF", "gemma4:26b"), ("Qwen3.6-35B-A3B-GGUF", "qwen3.6:35b-a3b-mtp-q4_K_M-20260824"),
                     ("mlx-community/whisper-large-v3-mlx", "openai/whisper-large-v3")):
            self.assertEqual(models.identity(a), models.identity(b))

    def test_different_models_do_not(self):
        for a, b in (("Qwen3-ASR-1.7B-8bit", "qwen3:1.7b"), ("Qwen2.5-7B", "Qwen2.5-7B-Instruct"), ("gemma-4-31B", "gemma-4-26B"),
                     ("whisper-large-v3", "whisper-large-v3-turbo"), ("VibeVoice-ASR", "VibeVoice-7B")):
            self.assertNotEqual(models.identity(a), models.identity(b))


class HomeFolder(unittest.TestCase):
    def setUp(self):
        import home
        self.m, self.d = home, os.path.realpath(tempfile.mkdtemp(dir=H))
        for n, v in (("HOME", self.d), ("h", lambda p: os.path.join(self.d, p)), ("programs", lambda: ({"cursor"}, {"npm", "zed"})), ("busy_paths", lambda: self.d + "/.hermes/bin/x")):
            self.addCleanup(setattr, home, n, getattr(home, n))
            setattr(home, n, v)
        for p in (".ssh/id_rsa", ".npm/_cacache/a", ".cursor/x", ".trae/chat", ".serverless/a", ".serverless/releases/b", ".hermes/bin/x", ".mystery/a", ".zshrc", ".zsh_history", ".DS_Store", ".zshrc.backup", "Desktop/a", "Games/g",
                  ".cache/uv/a", ".cache/huggingface/m", ".cache/puppeteer/c", ".swt/lib/auth.json", ".byobu/a", ".my-api-token"):
            q = os.path.join(self.d, p)
            os.makedirs(os.path.dirname(q), exist_ok=True)
            with open(q, "w") as f:
                f.write("export PATH=$HOME/.byobu/bin:$PATH\n# ~/.serverless is gone\n" if p == ".zshrc" else "x")
        for v in ("v18.1.0", "v20.1.0", "v22.3.0", "v22.14.0", "v24.1.0"):
            os.makedirs(self.d + "/.nvm/versions/node/%s/bin" % v)
        os.makedirs(self.d + "/.nvm/alias")
        with open(self.d + "/.nvm/alias/default", "w") as f:
            f.write("22\n")
        os.makedirs(self.d + "/.void/a/b")
        os.symlink("/nowhere", self.d + "/dead")
        for n in os.listdir(self.d):
            if n != "dead":
                os.utime(os.path.join(self.d, n), (1, 1))
        self.i = {os.path.relpath(i["members"][0], self.d): i for i in home.find()}

    def test_secrets_and_shell_are_locked(self):
        for n in (".ssh", ".zshrc", ".zsh_history", ".my-api-token"):
            self.assertTrue(self.i[n]["locked"], n)
            self.assertFalse(self.i[n]["suggest"])

    def test_groups(self):
        want = {".npm/_cacache": "Safe to clear", ".cache/uv": "Safe to clear", ".cache/puppeteer": "Your call", ".cursor": "Your call", ".trae": "Left behind", ".serverless": "Left behind", ".mystery": "Not recognised",
                ".void": "Junk", ".DS_Store": "Junk", "dead": "Junk", "Games": "Your call", ".zshrc.backup": "Your call"}
        self.assertEqual({k: self.i[k]["group"] for k in want}, want)
        for n in ("Desktop", ".cache", ".cache/huggingface"):
            self.assertNotIn(n, self.i)

    def test_only_sure_things_are_suggested(self):
        self.assertEqual({k for k, i in self.i.items() if i["suggest"]}, {".npm/_cacache", ".cache/uv", ".serverless", ".serverless/releases", ".void", ".DS_Store", "dead"})

    def test_unreadable_folder_is_not_called_empty(self):
        p = self.d + "/.sealed"
        os.mkdir(p)
        os.chmod(p, 0)
        self.addCleanup(os.chmod, p, 0o700)
        i = next(i for i in self.m.find() if i["members"][0] == p)
        self.assertEqual((i["group"], i["suggest"]), ("Not recognised", False))
        os.chmod(p, 0o700)
        os.makedirs(p + "/inner")
        os.chmod(p + "/inner", 0)
        self.addCleanup(os.chmod, p + "/inner", 0o700)
        self.assertFalse(self.m.empty(p))

    def test_default_and_newest_node_stay(self):
        self.assertEqual(sorted(i["name"] for i in self.i.values() if i["group"] == "Old versions"), ["Node 18.1.0", "Node 20.1.0", "Node 22.3.0"])

    def test_locked_and_running_cannot_go(self):
        c = self.m.Home()
        c.items = {i["id"]: i for i in self.i.values()}
        with self.assertRaises(util.Problem):
            c.get(self.i[".ssh"]["id"])
        with self.assertRaises(util.Problem):
            c.check(self.i[".hermes"])
        old = store.holds_archive
        self.addCleanup(setattr, store, "holds_archive", old)
        store.holds_archive = lambda p: p.endswith("/Games")
        with self.assertRaises(util.Problem):
            c.check(self.i["Games"])
        self.assertTrue(next(i for i in self.m.find() if i["name"] == "Games")["locked"])


class Routes(unittest.TestCase):
    def test_folder_beats_type_beats_preferred(self):
        old = {k: util.settings.get(k) for k in ("dests", "dest", "routes")}
        self.addCleanup(lambda: util.settings.set(**{k: v if v is not None else {} for k, v in old.items() if k != "dest"}, dest=old["dest"]))
        util.settings.set(dests={"a": {}, "b": {}, "c": {}}, dest="a", routes={})
        store.set_route("projects", "b")
        store.set_route("folder:/x/Sites", "c")
        store.set_route("folder:/x/Sites/big", "a")
        self.assertEqual([store.route(p, c) for p, c in (("/x/one", "files"), ("/x/one", "projects"), ("/x/Sites/p", "projects"), ("/x/Sites/big/p", "projects"), ("/x/Sitesy", "projects"), (None, "home"))], ["a", "b", "c", "a", "b", "a"])
        with self.assertRaises(util.Problem):
            store.set_route("files", "nope")
        store.set_route("projects", None)
        self.assertEqual(store.route("/x/one", "projects"), "a")


class History(unittest.TestCase):
    def test_deleted_list_follows_each_file(self):
        import history
        from util import trail, trash

        def bin_it(name, kind="trash"):
            p = put("Gone/" + name + "/f.txt", name.encode())
            job = Job()
            job.kind, job.log, job.undo, trail.log = kind, {"category": "files"}, [], []
            trash(os.path.dirname(p))
            history.step(job, name, 4, trail.log)
            return os.path.dirname(p), job, trail.log
        row = lambda n: next(r for r in history.deleted() if r["name"] == n)
        a, job, moved = bin_it("gone-a")
        self.assertEqual((row("gone-a")["now"], row("gone-a")["canUndo"], row("gone-a")["paths"]), ("trash", True, ["~/Gone/gone-a"]))
        os.makedirs(a)
        self.assertTrue(row("gone-a")["again"])
        os.rmdir(a)
        history.undo(job.undo)
        self.assertEqual(row("gone-a")["now"], "back")
        _, _, moved = bin_it("gone-b")
        shutil.rmtree(moved[0][1])  # the Trash was emptied
        self.assertEqual((row("gone-b")["now"], row("gone-b")["canUndo"]), ("gone", False))
        _, job, moved = bin_it("gone-c", "merge")
        self.assertEqual((row("gone-c")["now"], row("gone-c")["canUndo"], job.undo), ("trash", False, []))  # a merge has its own Undo
        shutil.rmtree(moved[0][1])
        self.assertIn("gone-b", history.deleted_csv())

    def test_actions_are_logged_with_date_and_size(self):
        import history, server, time
        if os.path.exists(history.FILE):
            os.remove(history.FILE)
        def work(job):
            job.freed += 500
            job.log = {"category": "files"}
        def fail(job):
            raise util.Problem("no")
        job = server.Job("trash", "x", [("a", work), ("b", fail), ("c", work)])
        server.queue.add(job)
        for _ in range(100):
            if job.state == "done":
                break
            time.sleep(.02)
        v = history.view()
        mine = [e for e in v["entries"] if e["did"] == "trashed"]
        self.assertEqual(sorted((e["name"], e["bytes"], e["category"]) for e in mine), [("a", 500, "files"), ("c", 500, "files")])
        self.assertEqual((v["totals"]["trashed"], v["cleaned"]), ({"count": 2, "bytes": 1000}, 1000))
        self.assertLess(time.time() - mine[0]["t"], 60)

    def test_days_and_sessions(self):
        import history, time
        noon = time.mktime((2026, 5, 4, 12, 0, 0, 0, 0, -1))
        e = lambda t, s, did, n: {"t": noon + t, "s": s, "did": did, "name": "x", "bytes": n, "freed": n if did in ("archived", "trashed") else 0}
        every = sorted([e(0, 1, "archived", 10), e(60, 1, "trashed", 5), e(5 * 3600, 1, "trashed", 7), e(5 * 3600 + 9, 2, "restored", 4), e(86400, 2, "deleted", 3)], key=lambda x: -x["t"])
        pick = lambda rows: [(r["archived"], r["trashed"], r["deleted"], r["restored"]) for r in rows]
        self.assertEqual(pick(history.steps(every, history.same_session)), [(10, 5, 0, 0), (0, 7, 0, 0), (0, 0, 0, 4), (0, 0, 3, 0)])
        self.assertEqual(pick(history.steps(every, lambda e, _: int((e["t"] - noon) // 86400))), [(10, 12, 0, 4), (0, 0, 3, 0)])


class Leftovers(unittest.TestCase):
    def test_sweep_takes_only_old_attic_temporaries(self):
        root = tempfile.mkdtemp(dir=H)
        os.makedirs(root + "/Apps/.0123456789ab.partial/x")
        for n in ("Apps/.aaaaaaaaaaaa.partial", "Apps/mine.partial", "Apps/.bbbbbbbbbbbb.partial", "Apps/keep.aar"):
            open(os.path.join(root, n), "w").close()
        for n in ("Apps/.0123456789ab.partial", "Apps/.aaaaaaaaaaaa.partial", "Apps/mine.partial", "Apps/keep.aar"):
            os.utime(os.path.join(root, n), (1, 1))
        store.sweep(root)
        self.assertEqual(sorted(os.listdir(root + "/Apps")), [".bbbbbbbbbbbb.partial", "keep.aar", "mine.partial"])


class Simulators(unittest.TestCase):
    """simctl is replaced throughout: these tests must never touch a real simulator."""
    def setUp(self):
        import sims
        self.sims, self.calls = sims, []
        R = "com.apple.CoreSimulator.SimRuntime."
        T = "com.apple.CoreSimulator.SimDeviceType."
        types = {"iPhone-17": "iPhone 17", "iPhone-17-Pro": "iPhone 17 Pro", "iPhone-16": "iPhone 16", "iPad-mini-A17-Pro": "iPad mini (A17 Pro)", "iPad-mini-6th-generation": "iPad mini (6th generation)", "iPad-A16": "iPad (A16)"}
        dev = lambda u, n, t, last=None, ok=True, state="Shutdown": {"udid": u, "name": n, "deviceTypeIdentifier": T + t, "isAvailable": ok, "state": state, "lastBootedAt": last, "dataPathSize": 0}
        self.data = {"devices": {R + "iOS-26-5": [dev("a", "iPhone 17 Pro", "iPhone-17-Pro"), dev("b", "iPhone 17", "iPhone-17", "2026-01-01T00:00:00Z"), dev("c", "Shots iPhone", "iPhone-17", "2026-12-01T00:00:00Z"),
                                                  dev("d", "iPad mini (6th generation)", "iPad-mini-6th-generation"), dev("e", "iPad mini (A17 Pro)", "iPad-mini-A17-Pro"), dev("f", "iPad (A16)", "iPad-A16", state="Booted")],
                                 R + "iOS-9-3": [dev("g", "iPhone 16", "iPhone-16")], R + "iOS-27-0": [dev("h", "iPhone 17", "iPhone-17", ok=False)]}}
        images = {"new": {"runtimeIdentifier": R + "iOS-26-5", "version": "26.5", "deletable": True}, "old": {"runtimeIdentifier": R + "iOS-9-3", "version": "9.3", "deletable": True}}

        def simctl(*a, timeout=0):
            self.calls.append(a)
            if a[0] in ("delete",) or a[:2] == ("runtime", "delete"):
                return ""
            return json.dumps(self.data if a[:2] == ("list", "devices") else images if a[0] == "runtime" else {"devicetypes": [{"identifier": T + k, "name": v} for k, v in types.items()]})
        self.real = sims.simctl
        for name, new in (("simctl", simctl), ("run", lambda *a: (0, "", "")), ("TEST", False)):
            self.addCleanup(setattr, sims, name, getattr(sims, name))
            setattr(sims, name, new)

    def test_keeps_one_iphone_and_one_ipad_on_the_newest_ios(self):
        r = self.sims.listing()
        self.assertEqual((r["newest"], r["keep"]), ("iOS 26.5", ["b", "e", "new"]))
        self.assertEqual([d["id"] for d in r["devices"] if d["renamed"]], ["c"])

    def test_running_one_is_left_alone(self):
        with self.assertRaises(util.Problem):
            self.sims.remove_device(type("J", (), {"freed": 0})(), "f")
        self.assertFalse([c for c in self.calls if c[0] == "delete"])

    def test_a_test_home_never_reaches_real_simulators(self):
        self.sims.TEST = True
        with self.assertRaises(util.Problem):
            self.real("delete", "anything")
        self.assertEqual(self.sims.listing()["devices"], [])

    def test_no_data_folder_means_no_delete(self):
        with self.assertRaises(util.Problem):
            self.sims.remove_device(type("J", (), {"freed": 0})(), "a")
        self.assertFalse([c for c in self.calls if c[0] == "delete"])

    def test_server_refuses_what_is_kept(self):
        import server
        for ids in (["b"], ["new"], ["unknown"]):
            with self.assertRaises(util.Problem):
                server.post_sims({"ids": ids, "keep": ["b", "e"]})


class Tidy(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp(dir=H, prefix="Downloads")
        for n in ("a.pdf", "b.mp4", "c.zip.download", ".hidden", "d.dmg"):
            p = put(n, base=self.d)
            os.utime(p, (1, 1))
        os.mkdir(self.d + "/documents")
        real = tidy.time.time
        tidy.time.time = lambda: real() + 100
        tidy.llm.pick = lambda: (None, [])
        self.addCleanup(setattr, tidy.time, "time", real)

    def test_plan_apply_undo(self):
        plan = tidy.plan(self.d, Job())
        self.assertEqual({m["name"]: m["to"] for m in plan["moves"]}, {"a.pdf": "documents", "b.mp4": "Videos", "d.dmg": "Apps"})
        put("documents/a.pdf", b"already here", base=self.d)
        before = sorted(os.listdir(self.d))
        r = tidy.apply(self.d, plan["moves"])
        self.assertEqual(r["moved"], 3)
        self.assertEqual(open(self.d + "/documents/a.pdf").read(), "already here")
        self.assertTrue(os.path.exists(self.d + "/documents/a (2).pdf"))
        tidy.undo(r["id"])
        self.assertEqual(sorted(os.listdir(self.d)), before)

    def test_bad_names_are_contained(self):
        out = os.path.join(TMP, "outside.txt")
        put("outside.txt", base=TMP)
        r = tidy.apply(self.d, [{"name": "../../outside.txt", "to": "x"}, {"name": "a.pdf", "to": "../../evil"}])
        self.assertTrue(os.path.exists(out))
        self.assertEqual(r["failed"], 1)
        self.assertFalse(os.path.exists(os.path.join(TMP, "evil")))
        self.assertEqual(len(os.listdir(self.d)), 6)

    def test_refuses_projects_and_library(self):
        put("package.json", base=self.d)
        for p in (self.d, H, H + "/Library", "/etc"):
            os.makedirs(H + "/Library", exist_ok=True)
            with self.assertRaises(util.Problem):
                tidy.allowed(p)


if __name__ == "__main__":
    try:
        unittest.main(exit=False)
    finally:
        shutil.rmtree(TMP, ignore_errors=True)
