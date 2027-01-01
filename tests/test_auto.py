"""Organising a folder from a plan. Claude is replaced by fixed answers, also hostile ones."""
import os, re, sys, unittest
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from test_attic import H, Job, put
import auto, llm, tidy, util


class Auto(unittest.TestCase):
    n = 0

    def setUp(self):
        Auto.n += 1
        self.top = os.path.join(H, "Pile%d" % Auto.n)
        for rel in ("invoice may.pdf", "invoice june.pdf", "beach.jpg", "misc/taxes 2024.pdf", "misc/song.mp3", "Trip to Rome/1.jpg", "Trip to Rome/notes.txt", "site/package.json", "site/a.js", "code/inner/.git/HEAD", ".hidden", "half.crdownload", "Work/plan.txt"):
            put(rel, rel.encode(), self.top)
        self.into = {}
        self.old = llm.ask, llm.claude_path
        llm.claude_path = lambda: "/bin/true"
        llm.ask = self.answer

    def tearDown(self):
        llm.ask, llm.claude_path = self.old

    def answer(self, model, prompt, schema, *a):
        self.assertEqual(model, "claude:sonnet")
        rows = re.findall(r"^(\d+) \| (file|folder) \| ([^|\n]+?)(?: \||$)", prompt, re.M)
        for _, _, name in rows:
            self.assertNotRegex(name, "hidden|crdownload|site|code")
        if "folders" in schema["properties"]:
            return {"folders": [{"path": p, "about": "x"} for p in sorted(set(self.into.values())) if p], "open": [int(n) for n, _, name in rows if name == "misc"]}
        return {"things": [{"n": int(n), "into": self.into.get(name, "")} for n, _, name in rows]}

    def tree(self):
        return sorted(os.path.relpath(os.path.join(d, f), self.top) for d, _, fs in os.walk(self.top) for f in fs if ".git" not in d)

    def test_organise_and_undo(self):
        before = self.tree()
        self.into = {"invoice may.pdf": "Work/Invoices", "invoice june.pdf": "work/Invoices", "beach.jpg": "Photos", "misc/taxes 2024.pdf": "Taxes", "misc/song.mp3": "Music", "Trip to Rome": "Photos/Trips"}
        p = auto.plan(self.top, Job())
        self.assertEqual(self.tree(), before)  # a plan moves nothing
        self.assertEqual(sorted(s[0] for s in p["stay"]), ["code", "site"])
        r = auto.apply(self.top, p["moves"])
        self.assertEqual((r["moved"], r["leftCount"]), (6, 0))
        self.assertEqual(self.tree(), sorted([".hidden", "half.crdownload", "site/a.js", "site/package.json", "Work/plan.txt", "Work/Invoices/invoice may.pdf", "Work/Invoices/invoice june.pdf", "Photos/beach.jpg",
                                              "Photos/Trips/Trip to Rome/1.jpg", "Photos/Trips/Trip to Rome/notes.txt", "Taxes/taxes 2024.pdf", "Music/song.mp3"]))
        self.assertFalse(os.path.exists(self.top + "/misc"))
        u = tidy.undo(r["id"])
        self.assertEqual((u["back"], u["left"], self.tree()), (6, 0, before))
        self.assertFalse(os.path.exists(self.top + "/Photos"))

    def test_bad_answers_cannot_do_harm(self):
        before = self.tree()
        self.into = {"invoice may.pdf": "../../escape", "invoice june.pdf": "/etc", "beach.jpg": "site/src", "misc/song.mp3": "code", "Trip to Rome": "Trip to Rome/inner", "Work": "Work", "misc/taxes 2024.pdf": "beach.jpg"}
        auto.apply(self.top, auto.plan(self.top, Job())["moves"])
        self.assertEqual([f for f in os.listdir(H) if f == "escape"], [])
        t = self.tree()
        self.assertEqual(len(t), len(before))  # everything still inside, in some folder
        self.assertEqual([x for x in t if x.startswith(("site/", "code/"))], ["site/a.js", "site/package.json"])
        r = auto.apply(self.top, [{"rel": "../x", "into": "a"}, {"rel": "site", "into": "a"}, {"rel": ".hidden", "into": "a"}, {"rel": "Work/../../x", "into": "a"}])
        self.assertEqual((r["moved"], r["leftCount"]), (0, 4))

    def test_same_names_do_not_replace(self):
        put("Work/beach.jpg", b"other", self.top)
        self.into = {"beach.jpg": "Work"}
        auto.apply(self.top, auto.plan(self.top, Job())["moves"])
        self.assertEqual(open(self.top + "/Work/beach.jpg").read(), "other")
        self.assertEqual(open(self.top + "/Work/beach (2).jpg").read(), "beach.jpg")

    def test_no_answer_moves_nothing(self):
        before = self.tree()
        def fail(*a): raise util.Problem("Claude said: limit")
        llm.ask = fail
        with self.assertRaisesRegex(util.Problem, "limit"):
            auto.plan(self.top, Job())
        self.assertEqual(self.tree(), before)


if __name__ == "__main__":
    unittest.main()
