"""Merging one folder into another. Uses throwaway folders."""
import os, shutil, subprocess, sys, unittest
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from test_attic import H, TMP, BIN, Job, put
import merge, store, sync, util


def keep_trash(p):
    """Like the real one: moves it and writes down where it went."""
    n, to = os.lstat(p).st_ino, util.unique(os.path.join(BIN, os.path.basename(p)))
    shutil.move(p, to)
    if isinstance(getattr(util.trail, "log", None), list):
        util.trail.log.append([p, to, os.lstat(to).st_ino])


merge.trash = keep_trash


def tree(top):
    out = {}
    for d, ds, fs in os.walk(top):
        for n in fs + [x for x in ds if os.path.islink(os.path.join(d, x))]:
            p = os.path.join(d, n)
            out[os.path.relpath(p, top)] = os.readlink(p) if os.path.islink(p) else open(p).read()
        if not ds and not fs and d != top:
            out[os.path.relpath(d, top) + "/"] = None
    return out


class Merge(unittest.TestCase):
    n = 0
    far = None

    def setUp(self):
        Merge.n += 1
        util.trail.log = []
        self.s, self.t = os.path.join(H, "Merge%d/New" % Merge.n), os.path.join(self.far or H, "Merge%d/Main" % Merge.n)
        os.makedirs(self.s), os.makedirs(self.t)

    def fill(self, side, **files):
        for k, v in files.items():
            put(k, v.encode(), side)

    def lay(self, side, files):
        for k, v in files.items():
            put(k, v.encode(), side)

    def go(self, **kw):
        plan = merge.Plan(self.s, self.t, Job(), **kw)
        return merge.run(plan, Job())

    def test_the_rules(self):
        self.lay(self.s, {"only.txt": "new", "same.txt": "equal", "clash.txt": "mine", "d/deep/x.txt": "x", "d/same2.txt": "zz", "pic.jpg": "P", "pic copy.jpg": "P", "e/f/g.txt": "g"})
        self.lay(self.t, {"same.txt": "equal", "clash.txt": "theirs", "d/keep.txt": "k", "d/same2.txt": "zz"})
        os.makedirs(self.s + "/hollow")
        os.symlink("only.txt", self.s + "/link")
        before = tree(self.s), tree(self.t)
        r = self.go()
        self.assertEqual(tree(self.t), {"only.txt": "new", "same.txt": "equal", "clash.txt": "theirs", "clash (from New).txt": "mine", "d/deep/x.txt": "x", "d/keep.txt": "k", "d/same2.txt": "zz",
                                        "pic.jpg": "P", "e/f/g.txt": "g", "hollow/": None, "link": "only.txt"})
        self.assertEqual((r["counts"], r["leftCount"], r["gone"]), ({"move": 5, "same": 3, "rename": 1}, 0, True))
        self.assertFalse(os.path.lexists(self.s))
        u = merge.undo(r["id"])
        self.assertEqual(u["left"], 0)
        self.assertEqual((tree(self.s), tree(self.t)), before)
        with self.assertRaises(util.Problem):
            merge.undo(r["id"])

    def test_names_that_are_taken_twice(self):
        self.lay(self.s, {"a.txt": "1", "B.TXT": "upper", "x": "a file", "y/in.txt": "folder"})
        self.lay(self.t, {"a.txt": "2", "a (from New).txt": "3", "b.txt": "lower", "x/in.txt": "folder", "y": "file"})
        self.go()
        self.assertEqual(tree(self.t), {"a.txt": "2", "a (from New).txt": "3", "a (from New 2).txt": "1", "b.txt": "lower", "B (from New).TXT": "upper", "x/in.txt": "folder", "x (from New)": "a file",
                                        "y": "file", "y (from New)/in.txt": "folder"})

    def test_identical_in_another_folder_only_when_asked(self):
        self.lay(self.s, {"sub/p.jpg": "photo", "q.txt": "", "r.txt": ""})
        self.lay(self.t, {"2024/other.jpg": "photo"})
        self.assertEqual(merge.Plan(self.s, self.t, Job()).view()["same"]["count"], 0)
        self.assertEqual(self.go(everywhere=True)["counts"], {"move": 2, "same": 1, "rename": 0})  # empty files are not duplicates
        self.assertNotIn("sub/p.jpg", tree(self.t))

    def test_git_projects_and_packages_stay_whole(self):
        self.lay(self.s, {"proj/.git/HEAD": "a", "proj/x": "1", "App.app/Contents/x": "1", "same/.git/HEAD": "s"})
        self.lay(self.t, {"proj/.git/HEAD": "b", "proj/y": "1", "App.app/Contents/x": "2", "same/.git/HEAD": "s"})
        r = self.go()
        t = tree(self.t)
        self.assertEqual((t["proj/.git/HEAD"], t["proj (from New)/.git/HEAD"], t["proj (from New)/x"], t["App (from New).app/Contents/x"]), ("b", "a", "1", "1"))
        self.assertNotIn("proj/x", t)
        self.assertEqual(r["counts"]["same"], 1)

    def test_changes_after_the_preview_are_left_alone(self):
        self.lay(self.s, {"a.txt": "equal", "b.txt": "bbb", "c.txt": "c"})
        self.lay(self.t, {"a.txt": "equal"})
        plan = merge.Plan(self.s, self.t, Job())
        put("a.txt", b"EQUAL", self.t)        # no longer the same
        put("b.txt", b"changed!", self.s)     # edited in the source
        put("c.txt", b"someone else", self.t)  # the name got taken
        r = merge.run(plan, Job())
        self.assertEqual((r["leftCount"], r["gone"]), (3, False))
        self.assertEqual(tree(self.s), {"a.txt": "equal", "b.txt": "changed!", "c.txt": "c"})
        self.assertEqual(tree(self.t), {"a.txt": "EQUAL", "c.txt": "someone else"})

    def test_stopping_halfway_loses_nothing(self):
        import aar
        self.lay(self.s, {"%02d.txt" % i: "f%d" % i for i in range(20)})
        plan, count = merge.Plan(self.s, self.t, Job()), [0]

        class Stop(Job):
            def check(j):
                count[0] += 1
                if count[0] > 30 if self.far else count[0] > 8:
                    raise aar.Cancelled()
        with self.assertRaises(aar.Cancelled):
            merge.run(plan, Stop())
        both = {**tree(self.s), **tree(self.t)}
        self.assertEqual(both, {"%02d.txt" % i: "f%d" % i for i in range(20)})
        self.assertTrue(0 < len(tree(self.t)) < 20)

    def test_refusals(self):
        self.lay(self.s, {"in/a": "1"})
        for a, b in ((self.s, self.s), (self.s, self.s + "/in"), (self.s + "/in", self.s), ("/etc", self.t), (self.s, "/Library")):
            with self.assertRaises(util.Problem):
                merge.Plan(a, b, Job())
        os.makedirs(self.s + "/.git")
        with self.assertRaises(util.Problem):
            merge.Plan(self.s, self.t, Job())

    def test_desktop_itself_stays(self):
        put("Movies/a.mov", b"m")
        self.s = os.path.join(H, "Movies")
        self.go()
        self.assertTrue(os.path.isdir(self.s))


class Apart(Merge):
    """The same, with the target on another disk."""
    @classmethod
    def setUpClass(cls):
        name = "ATTICM%d" % os.getpid()
        img, cls.far = os.path.join(TMP, "merge.dmg"), "/Volumes/" + name
        if subprocess.run(["hdiutil", "create", "-size", "300m", "-type", "SPARSE", "-fs", "APFS", "-volname", name, img], capture_output=True).returncode \
                or subprocess.run(["hdiutil", "attach", "-nobrowse", img + ".sparseimage"], capture_output=True).returncode:
            raise unittest.SkipTest("disk images are not available here")
        cls.addClassCleanup(subprocess.run, ["hdiutil", "detach", "-force", cls.far], capture_output=True)


if __name__ == "__main__":
    unittest.main()
