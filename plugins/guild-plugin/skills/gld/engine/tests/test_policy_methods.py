"""1.2.0 R8a: policy.methods — the method lists of data/methods/<kind>.json and the engine's narrowing.

  class        what is checked
  Table        the four kinds of plan-4-5 §3.1 R8a with their defaults and alternatives; every method has its
               procedure file and every procedure file a method; a bad table is a ValueError (no `when` on an
               alternative, a `when` on the default, a signal the file lacks, an id twice, a procedure missing or left
               over, a bad condition)
  Signals      repo.<signal> from tracked paths (globs), dependency names and tags — true / false / unknown
  Candidates   the default always first; an alternative only on a true `when` (unknown and false: skip, a reason row
               each); a kind with `applies_if` only for its analysis type
  Text         the procedure of a method, KeyError for an unknown id

No LLM, no network, no git.
"""

import json
import os
import shutil
import tempfile
import unittest
from unittest import mock

from gxengine.policy import methods as M

FACTS = {"paths": ["lib/main.dart", "test/widgets/goldens/home.png"], "dependencies": ["glados", "flutter_bloc"],
         "tags": ["v1.2.0", "nightly"]}
NONE = {"paths": ["lib/main.dart", "test/a_test.dart"], "dependencies": ["http"], "tags": []}


class Table(unittest.TestCase):
    def test_the_kinds_and_their_methods(self):
        t = M.table()
        self.assertEqual({k: (v["default"], [m["id"] for m in v["methods"]]) for k, v in t.items()}, {
            "test": ("tdd", ["tdd", "golden", "property-based"]),
            "bug": ("repro-first", ["repro-first", "git-bisect"]),
            "refactor": ("safety-net-first", ["safety-net-first", "parallel-change"]),
            "design": ("skeleton", ["skeleton", "state-transition"]),
        })

    def test_every_method_has_its_procedure_and_back(self):
        ids = {m["id"] for t in M.table().values() for m in t["methods"]}
        mds = {f[:-3] for f in os.listdir(M.METHODS_DIR) if f.endswith(".md")}
        self.assertEqual(ids, mds)
        for mid in sorted(ids):
            with self.subTest(mid):
                self.assertTrue(M.text(mid).startswith("# Method: "), mid)


class BadTable(unittest.TestCase):
    """A table the engine cannot use is a ValueError when it is read, never a silent default."""

    def setUp(self):
        self.d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.d, ignore_errors=True)
        for mid in ("a", "b"):
            with open(os.path.join(self.d, mid + ".md"), "w", encoding="utf-8") as f:
                f.write("# Method: x\n")
        p = mock.patch.object(M, "METHODS_DIR", self.d)
        p.start()
        self.addCleanup(p.stop)
        self.addCleanup(M._TABLE.clear)
        M._TABLE.clear()

    def write(self, kind, t):
        with open(os.path.join(self.d, kind + ".json"), "w", encoding="utf-8") as f:
            json.dump(t, f)

    def good(self):
        return {"format": 1, "default": "a", "signals": {"s": {"paths": ["**/x/**"]}},
                "methods": [{"id": "a", "why": "w"}, {"id": "b", "why": "w", "when": {"field": "repo.s", "in": [True]}}]}

    def test_the_good_one_reads(self):
        self.write("k", self.good())
        self.assertEqual(list(M.table()), ["k"])

    def test_refusals(self):
        bad = []
        t = self.good(); t["format"] = 2; bad.append(("format", t))                                      # noqa: E702
        t = self.good(); del t["methods"][1]["when"]; bad.append(("alternative without when", t))        # noqa: E702
        t = self.good(); t["methods"][0]["when"] = {"field": "type", "in": ["bug"]}                      # noqa: E702
        bad.append(("default with when", t))
        t = self.good(); t["default"] = "c"; bad.append(("default not a method", t))                     # noqa: E702
        t = self.good(); t["methods"][1]["when"] = {"field": "repo.t", "in": [True]}                     # noqa: E702
        bad.append(("unknown signal", t))
        t = self.good(); t["methods"][1]["when"] = {"field": "type"}; bad.append(("bad condition", t))   # noqa: E702
        t = self.good(); t["methods"][1]["id"] = "a"; bad.append(("id twice", t))                        # noqa: E702
        t = self.good(); t["methods"][1]["why"] = ""; bad.append(("no why", t))                          # noqa: E702
        t = self.good(); t["signals"]["s"] = {"files": ["x"]}; bad.append(("unknown source", t))         # noqa: E702
        t = self.good(); t["signals"]["s"] = {"paths": ["/abs"]}; bad.append(("bad glob", t))            # noqa: E702
        t = self.good(); t["applies_if"] = {"ref": "x"}; bad.append(("applies_if ref", t))               # noqa: E702
        for name, t in bad:
            with self.subTest(name):
                M._TABLE.clear()
                self.write("k", t)
                with self.assertRaises(ValueError):
                    M.table()

    def test_an_id_twice_over_two_kinds(self):
        self.write("j", self.good())
        self.write("k", self.good())
        with self.assertRaises(ValueError):
            M.table()

    def test_a_procedure_missing_or_left_over(self):
        self.write("k", self.good())
        os.remove(os.path.join(self.d, "b.md"))
        with self.assertRaises(ValueError):
            M.table()
        M._TABLE.clear()
        for f in ("b.md", "c.md"):
            with open(os.path.join(self.d, f), "w", encoding="utf-8") as fh:
                fh.write("# Method: x\n")
        with self.assertRaises(ValueError):
            M.table()


class Signals(unittest.TestCase):
    def test_true_false_unknown(self):
        self.assertEqual(M.signals("test", FACTS), {"repo.goldens": True, "repo.property-library": True})
        self.assertEqual(M.signals("test", NONE), {"repo.goldens": False, "repo.property-library": False})
        self.assertEqual(M.signals("test", None), {"repo.goldens": None, "repo.property-library": None})
        self.assertEqual(M.signals("test", {"paths": ["test/__snapshots__/a.snap"]}),
                         {"repo.goldens": True, "repo.property-library": None})

    def test_tags(self):
        self.assertEqual(M.signals("bug", FACTS), {"repo.release-tags": True})
        self.assertEqual(M.signals("bug", {"tags": ["nightly"]}), {"repo.release-tags": False})
        self.assertEqual(M.signals("bug", {"tags": ["2.4.1"]}), {"repo.release-tags": True})


class Candidates(unittest.TestCase):
    def offered(self, facts, analysis):
        return {k: v["candidates"] for k, v in M.candidates(facts, analysis).items()}

    def test_nothing_known_the_defaults_of_what_applies(self):
        got = M.candidates(None, None)
        self.assertEqual(list(got), ["test"])                    # the other kinds need the analysis type
        self.assertEqual(got["test"]["candidates"], ["tdd"])
        self.assertEqual([(r["method"], r["action"], r["value"]) for r in got["test"]["reasons"]],
                         [("golden", M.SKIP, None), ("property-based", M.SKIP, None)])

    def test_by_type(self):
        self.assertEqual(set(self.offered(NONE, {"type": "bug"})), {"test", "bug"})
        self.assertEqual(set(self.offered(NONE, {"type": "feature"})), {"test", "design"})
        self.assertEqual(set(self.offered(NONE, {"type": "refactor"})), {"test", "refactor", "design"})
        self.assertEqual(set(self.offered(NONE, {"type": "docs"})), {"test"})

    def test_the_defaults_without_a_signal(self):
        self.assertEqual(self.offered(NONE, {"type": "refactor", "risk_kinds": None}),
                         {"test": ["tdd"], "refactor": ["safety-net-first"], "design": ["skeleton"]})

    def test_each_alternative_on_its_signal(self):
        self.assertEqual(self.offered(FACTS, {"type": "bug"}),
                         {"test": ["tdd", "golden", "property-based"], "bug": ["repro-first", "git-bisect"]})
        self.assertEqual(self.offered(NONE, {"type": "refactor", "risk_kinds": ["public-api-break"]})["refactor"],
                         ["safety-net-first", "parallel-change"])
        self.assertEqual(self.offered(NONE, {"type": "refactor", "surfaces": ["data"]})["refactor"],
                         ["safety-net-first", "parallel-change"])
        self.assertEqual(self.offered(NONE, {"type": "feature", "surfaces": ["flow"]})["design"],
                         ["skeleton", "state-transition"])
        self.assertEqual(self.offered(FACTS, {"type": "feature"})["design"], ["skeleton", "state-transition"])

    def test_a_reason_row_per_alternative(self):
        got = M.candidates(FACTS, {"type": "bug"})["bug"]
        self.assertEqual(got["default"], "repro-first")
        self.assertEqual(got["reasons"], [{"method": "git-bisect", "action": M.OFFER, "value": True,
                                           "why": M.table()["bug"]["methods"][1]["why"]}])


class Text(unittest.TestCase):
    def test_unknown(self):
        with self.assertRaises(KeyError):
            M.text("no-such-method")
        with self.assertRaises(KeyError):
            M.text("../tdd")


class Repository(unittest.TestCase):
    """1.4.0 P8: a repository's `method:<kind>` contract overrides add a method among the kind's candidates for the
    Issue this process runs (set_repo_methods): always offered, its text the repository's; empty — the plugin's."""

    ROWS = [{"kind": "bug", "id": "log-first", "why": "our bugs show in the logs first", "text": "# Logs first\n",
             "entry": "ov-7"}]

    def setUp(self):
        self.addCleanup(M.set_repo_methods, [])

    def test_offered_and_its_text(self):
        before = M.candidates(NONE, {"type": "bug"})
        M.set_repo_methods(self.ROWS)
        got = M.candidates(NONE, {"type": "bug"})
        self.assertEqual(got["bug"]["candidates"], ["repro-first", "log-first"])
        self.assertEqual(got["bug"]["reasons"][-1], {"method": "log-first", "action": M.OFFER, "value": True,
                                                     "why": "our bugs show in the logs first", "repository": "ov-7"})
        self.assertEqual(got["test"], before["test"])
        self.assertEqual(M.text("log-first"), "# Logs first\n")
        self.assertEqual(M.kind_methods()["bug"][-1]["id"], "log-first")
        self.assertEqual(M.table()["bug"]["methods"], [m for m in M.kind_methods()["bug"] if "repository" not in m])
        self.assertNotIn("log-first", M.candidates(NONE, {"type": "feature"}).get("bug", {}).get("candidates", []))
        M.set_repo_methods([])
        self.assertEqual(M.candidates(NONE, {"type": "bug"}), before)
        with self.assertRaises(KeyError):
            M.text("log-first")

    def test_refused(self):
        for bad in ([dict(self.ROWS[0], kind="nope")], [dict(self.ROWS[0], id="tdd")], [dict(self.ROWS[0], id="Bad")],
                    self.ROWS + self.ROWS, [dict(self.ROWS[0], text="")]):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                M.set_repo_methods(bad)
        self.assertEqual(M.repo_methods(), [])


if __name__ == "__main__":
    unittest.main()
