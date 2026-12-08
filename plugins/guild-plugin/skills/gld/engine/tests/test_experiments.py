"""1.3.0 V9: the engine's experiment ledger (`engine.py experiment`) — new (patch kept, paths, earlier discarded tries
on the same paths shown), record (a compare file's numbers, a verdict against it needs a reason), list / show, no
email address ever written."""

import io
import json
import os
import shutil
import tempfile
import unittest

from gxengine import cli, experiments as X

PATCH = """diff --git a/plugins/guild-plugin/skills/gld/engine/data/tasks/v2/design.md b/plugins/guild-plugin/skills/gld/engine/data/tasks/v2/design.md
index 1111111..2222222 100644
--- a/plugins/guild-plugin/skills/gld/engine/data/tasks/v2/design.md
+++ b/plugins/guild-plugin/skills/gld/engine/data/tasks/v2/design.md
@@ -1 +1 @@
-old line
+new line
"""
OTHER = PATCH.replace("tasks/v2/design.md", "roles/developer.md")


class Ledger(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.env = {"HOME": self.tmp, "GLD_ENGINE_HOME": os.path.join(self.tmp, "gld")}

    def cli(self, *argv):
        buf = io.StringIO()
        rc = cli.main(list(argv), environ=self.env, out=buf)
        return rc, buf.getvalue()

    def patch(self, text=PATCH, name="p.diff"):
        p = os.path.join(self.tmp, name)
        with open(p, "w", encoding="utf-8") as f:
            f.write(text)
        return p

    def compare_file(self, verdict="inconclusive"):
        p = os.path.join(self.tmp, f"c-{verdict}.json")
        with open(p, "w", encoding="utf-8") as f:
            json.dump({"kind": "evalset-compare", "f": 1, "c": 0.1, "solved_sum": [3, 3.5], "merge_ready_red": [0, 0],
                       "forbidden": 0, "tests_removed": 0, "cost_decrease_median": 0.02, "verdict": verdict,
                       "repeats_short": False, "control": {"run": "a1"}, "variant": {"run": "v1"}}, f)
        return p

    def test_new_keeps_the_patch_and_its_paths(self):
        line, seen = X.new(self.env, "a shorter design task", "instruction", PATCH, evidence=["incident:7"],
                           base="a" * 40, now="2026-12-08T01:00:00Z")
        self.assertEqual((line["id"], line["paths"], line["prior"], seen),
                         ("exp-20261208-1", ["plugins/guild-plugin/skills/gld/engine/data/tasks/v2/design.md"], [], []))
        with open(os.path.join(X.home_dir(self.env), "experiments", "exp-20261208-1", "change.patch")) as f:
            self.assertEqual(f.read(), PATCH)
        self.assertEqual(X.new(self.env, "again", "instruction", OTHER, now="2026-12-08T02:00:00Z")[0]["id"],
                         "exp-20261208-2")
        self.assertEqual(os.path.dirname(X.home_dir(self.env)), os.path.realpath(os.path.join(self.tmp, "gld", "evolve")))

    def test_earlier_discarded_tries_on_the_same_paths_come_first(self):
        X.new(self.env, "first", "instruction", PATCH, now="2026-12-08T01:00:00Z")
        X.record(self.env, "exp-20261208-1", {"verdict": "discard", "reason": "worse on 2 cases"})
        X.new(self.env, "other file", "instruction", OTHER, now="2026-12-08T01:30:00Z")
        X.record(self.env, "exp-20261208-2", {"verdict": "inconclusive", "reason": "no change"})
        rc, out = self.cli("experiment", "new", "--hypothesis", "first again", "--kind", "instruction", "--patch",
                           self.patch())
        self.assertEqual(rc, 0, out)
        self.assertIn("earlier tries on the same paths (discard / inconclusive):\n  exp-20261208-1 discard: worse on "
                      "2 cases", out)
        self.assertNotIn("exp-20261208-2", out)
        exps = X.merged(X.read(self.env)[0])
        last = sorted(exps)[-1]
        self.assertEqual(exps[last]["prior"], ["exp-20261208-1"])

    def test_record_from_a_compare_file(self):
        X.new(self.env, "h", "switch", PATCH)
        eid = next(iter(X.merged(X.read(self.env)[0])))
        rc, out = self.cli("experiment", "record", eid, "--compare", self.compare_file(), "--verdict", "inconclusive",
                           "--approver", "coordinator", "--cost", "301.5", "--control", "a1", "--variant", "v1")
        self.assertEqual(rc, 0, out)
        e = X.merged(X.read(self.env)[0])[eid]
        self.assertEqual((e["verdict"], e["compare"]["f"], e["compare"]["control"], e["cost_usd"], e["kind"]),
                         ("inconclusive", 1, "a1", 301.5, "switch"))
        # a verdict other than the compare's needs a reason — and says it differs
        rc, out = self.cli("experiment", "record", eid, "--compare", self.compare_file(), "--verdict", "adopt")
        self.assertEqual(rc, cli.EXIT_REFUSED, out)
        self.assertIn("give --reason", out)
        rc, out = self.cli("experiment", "record", eid, "--compare", self.compare_file(), "--verdict", "adopt",
                           "--reason", "the user wants it (V-3 exception)", "--json")
        self.assertEqual(rc, 0, out)
        self.assertEqual(json.loads(out)["verdict_differs"], "inconclusive")
        rc, out = self.cli("experiment", "record", "exp-1-1", "--reason", "x")
        self.assertEqual(rc, cli.EXIT_REFUSED)
        self.assertIn("no experiment exp-1-1", out)

    def test_no_email_address_is_written(self):
        X.new(self.env, "h", "model", PATCH)
        eid = next(iter(X.merged(X.read(self.env)[0])))
        path = os.path.join(X.home_dir(self.env), "experiments.jsonl")
        with open(path, encoding="utf-8") as f:
            before = f.read()
        for argv in (("--approver", "someone@example.com", "--reason", "x"), ("--account", "a@b.co", "--reason", "x"),
                     ("--reason", "mail me at x.y@corp.example.jp")):
            rc, out = self.cli("experiment", "record", eid, *argv)
            self.assertEqual(rc, cli.EXIT_REFUSED, argv)
            self.assertIn("no email address", out)
        with open(path, encoding="utf-8") as f:
            self.assertEqual(f.read(), before)
        rc, out = self.cli("experiment", "new", "--hypothesis", "ask dev@example.org", "--kind", "model", "--patch",
                           self.patch())
        self.assertEqual(rc, cli.EXIT_REFUSED, out)
        # the account default is the directory's name, never more
        env = dict(self.env, GLD_ACCOUNT_DIR="/Users/x/.claude-accounts/work-2")
        self.assertEqual(X.account_name(env), "work-2")
        with self.assertRaisesRegex(X.ExperimentError, "NAME"):
            X.account_name(env, "/abs/path")

    def test_list_and_show(self):
        X.new(self.env, "h|with pipe", "threshold", PATCH, now="2026-12-08T01:00:00Z")
        X.record(self.env, "exp-20261208-1", {"verdict": "discard", "reason": "worse", "account": "work-2"})
        rc, out = self.cli("experiment", "list")
        self.assertEqual(rc, 0, out)
        self.assertIn("| exp-20261208-1 | 2026-12-08 | threshold | 1 | h\\|with pipe | discard | worse | — | work-2 |", out)
        rc, out = self.cli("experiment", "show", "exp-20261208-1")
        got = json.loads(out)
        self.assertEqual((got["at"], got["verdict"], len(got["records"])), ("2026-12-08T01:00:00Z", "discard", 1))

    def test_bad_input_is_refused(self):
        for argv, why in ((["--kind", "instruction", "--patch", self.patch("not a diff\n", "n.diff")], "not a diff"),
                          (["--kind", "instruction", "--patch", self.patch(), "--base", "abc"], "full commit sha")):
            rc, out = self.cli("experiment", "new", "--hypothesis", "h", *argv)
            self.assertEqual(rc, cli.EXIT_REFUSED, out)
            self.assertIn(why, out)

    def test_a_patch_of_the_evaluation_itself_is_never_adopted_here(self):
        """1.3.0 V10: a patch touching EVAL_PATHS is `eval_touched` — recorded, but adopt / adopt-cost refused."""
        ev = PATCH.replace("data/tasks/v2/design.md", "gxengine/evalcompare.py")
        rc, out = self.cli("experiment", "new", "--hypothesis", "a kinder rule", "--kind", "threshold", "--patch",
                           self.patch(ev))
        self.assertEqual(rc, 0, out)
        self.assertIn("eval_touched: plugins/guild-plugin/skills/gld/engine/gxengine/evalcompare.py", out)
        eid = next(iter(X.merged(X.read(self.env)[0])))
        for v in ("adopt", "adopt-cost"):
            rc, out = self.cli("experiment", "record", eid, "--verdict", v, "--reason", "x")
            self.assertEqual(rc, cli.EXIT_REFUSED, out)
            self.assertIn("touches the evaluation itself", out)
        rc, out = self.cli("experiment", "record", eid, "--verdict", "discard", "--reason", "not ours to change")
        self.assertEqual(rc, 0, out)
        self.assertEqual(X.eval_touched(["a/b/schemas/evalset-case.schema.json", "data/evalset/deviation.json",
                                         "x/gxengine/evalsetx.py", "gxengine/evalrun.py"]),
                         ["a/b/schemas/evalset-case.schema.json", "data/evalset/deviation.json", "gxengine/evalrun.py"])

    def test_patch_paths_of_a_rename_and_a_new_file(self):
        text = ("diff --git a/x/old.py b/x/new.py\nsimilarity index 90%\nrename from x/old.py\nrename to x/new.py\n"
                "diff --git a/y.py b/y.py\nnew file mode 100644\n--- /dev/null\n+++ b/y.py\n@@ -0,0 +1 @@\n+a\n")
        self.assertEqual(X.patch_paths(text), ["x/new.py", "x/old.py", "y.py"])


if __name__ == "__main__":
    unittest.main()
