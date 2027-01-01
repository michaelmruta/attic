"""Uninstalling: what counts as an app's own files, and that nothing else can go."""
import os, plistlib, shutil, sys, tempfile, unittest
H = os.environ["ATTIC_HOME"] = tempfile.mkdtemp(prefix="attic-uninstall-")
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "../engine"))
import history, scan, uninstall, util
from util import Problem, trail

LIB = os.path.join(H, "Library")
went = []


def bin_it(path):
    """Stands in for the Trash, so tests leave nothing in the real one."""
    to = os.path.join(H, "bin", str(len(went)) + os.path.basename(path))
    os.makedirs(os.path.dirname(to), exist_ok=True)
    number = os.lstat(path).st_ino
    os.rename(path, to)
    went.append(path)
    trail.log.append([path, to, number])


def app(name, bid, folder=""):
    p = os.path.join(H, "Applications", folder, name + ".app")
    os.makedirs(p + "/Contents")
    with open(p + "/Contents/Info.plist", "wb") as f:
        plistlib.dump({"CFBundleIdentifier": bid} if bid else {}, f)
    return p


def lib(*rels):
    for r in rels:
        p = os.path.join(LIB, r)
        os.makedirs(os.path.dirname(p), exist_ok=True)
        if r.endswith((".plist", ".binarycookies")):
            open(p, "w").close()
        else:
            os.makedirs(p, exist_ok=True)


class Job:
    def __init__(self):
        self.freed, self.errors, self.log, self.kind, self.undo = 0, [], {}, "uninstall", []


class Uninstall(unittest.TestCase):
    def setUp(self):
        for d in ("Applications", "Library", "bin"):
            shutil.rmtree(os.path.join(H, d), ignore_errors=True)
        os.makedirs(util.SUPPORT)
        went.clear()
        trail.log = []
        self.real, uninstall.trash = uninstall.trash, bin_it

    def tearDown(self):
        uninstall.trash = self.real

    def item(self, path):
        return scan.item("apps", path, name=os.path.basename(path).replace(".app", ""), size=10, frees=10)

    def found(self, path, going=()):
        return sorted(os.path.relpath(p, LIB) for p in uninstall.leftovers(self.item(path), going))

    def test_finds_its_own_files_only(self):
        p = app("Paint", "com.maker.paint")
        mine = ["Application Support/Paint", "Caches/com.maker.paint", "Caches/com.maker.paint.helper", "Containers/com.maker.paint", "Group Containers/TEAM1.com.maker.paint",
                "Group Containers/group.com.maker.paint", "Preferences/com.maker.paint.plist", "Preferences/ByHost/com.maker.paint.ABC.plist", "Saved Application State/com.maker.paint.savedState"]
        lib(*mine, "Application Support/Paintings", "Caches/com.maker.painter", "Caches/com.maker", "Preferences/com.maker.plist", "Group Containers/TEAM1.com.maker")
        self.assertEqual(self.found(p), sorted(mine))

    def test_leaves_what_another_app_uses(self):
        p = app("Paint", "com.maker.paint")
        beta = app("Paint Beta", "com.maker.paint.beta")
        lib("Caches/com.maker.paint", "Caches/com.maker.paint.beta", "Caches/com.maker.paint.beta.helper", "Caches/com.maker.paint.helper")
        self.assertEqual(self.found(p), ["Caches/com.maker.paint", "Caches/com.maker.paint.helper"])
        self.assertIn("Caches/com.maker.paint.beta", self.found(p, [p, beta]))  # unless both are going
        app("Paint", "com.maker.paint", "Old")  # a second copy of the same app stays
        self.assertEqual(self.found(p), [])

    def test_strange_ids_match_nothing(self):
        for n, bid in enumerate(("", "..", "../..", "com", ".", "a/../../b.c")):
            lib("Caches/com", "Preferences/x.plist")
            self.assertEqual(self.found(app("Odd%d" % n, bid)), [], bid)

    def test_links_and_attic_are_left(self):
        p = app("Linked", "com.maker.linked")
        lib("Caches")
        os.symlink(H, os.path.join(LIB, "Caches/com.maker.linked"))
        self.assertEqual(self.found(p), [])
        self.assertEqual(self.found(app("Attic", "org.other.attic")), [])

    def test_only_ticked_files_go_and_undo_brings_them_back(self):
        p = app("Paint", "com.maker.paint")
        lib("Caches/com.maker.paint", "Application Support/Paint", "Caches/com.other")
        i, job = self.item(p), Job()
        cache, data, other = (os.path.join(LIB, r) for r in ("Caches/com.maker.paint", "Application Support/Paint", "Caches/com.other"))
        uninstall.remove(i, [cache, other, H], job, i["members"])  # files that are not the app's are ignored
        self.assertEqual(went, [p, cache])
        self.assertTrue(os.path.isdir(data) and os.path.isdir(other))
        history.step(job, "Paint", job.freed, trail.log)
        self.assertEqual([(r["name"], r["now"]) for r in history.deleted()], [("Paint, uninstalled", "trash")])
        self.assertEqual(history.undo(job.undo)["back"], 1)
        self.assertTrue(os.path.isdir(p) and os.path.isdir(cache))

    def test_app_that_will_not_move_keeps_its_files(self):
        p = app("Paint", "com.maker.paint")
        lib("Caches/com.maker.paint", "Logs/Paint")
        cache, log = os.path.join(LIB, "Caches/com.maker.paint"), os.path.join(LIB, "Logs/Paint")

        def refuse(what):
            def t(path):
                if path == what:
                    raise Problem("no")
                bin_it(path)
            return t
        uninstall.trash = refuse(p)
        with self.assertRaises(Problem):
            uninstall.remove(self.item(p), [cache, log], Job(), [p])
        self.assertEqual(went, [])
        uninstall.trash, job = refuse(cache), Job()
        uninstall.remove(self.item(p), [cache, log], job, [p])
        self.assertEqual(went, [p, log])
        self.assertIn("Caches/com.maker.paint", job.errors[0]["text"])

    def test_documents_are_pointed_out(self):
        p = app("Paint", "com.maker.paint")
        lib("Containers/com.maker.paint/Data/Documents/My drawing", "Caches/com.maker.paint")
        a = uninstall.look([self.item(p)])[0]
        self.assertEqual({f["where"]: f["documents"] for f in a["files"]}, {"~/Library/Containers/com.maker.paint": True, "~/Library/Caches/com.maker.paint": False})


if __name__ == "__main__":
    unittest.main()
