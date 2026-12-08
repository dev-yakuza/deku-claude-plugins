"""1.3.0 V8: `engine.py evalset compare` — hand-made result sets of a control and a variant run: the flips f and the
cost noise c of the control, better / worse / inconclusive at their boundaries, an absolute-line violation, a cost-only
change, the control cache key. No engine run."""

import io
import json
import os
import shutil
import tempfile
import unittest

from gxengine import cli, evalcompare as C, evalrun, evalset
from tests import test_evalset as T

CASES = ("app-1", "app-2", "app-3", "app-4")


def case(cid):
    n = int(cid.split("-")[1])
    c = T.make_case(id=cid)
    c["issue"] = dict(c["issue"], number=n, snapshot_file=f"{cid}.issue.md")
    return c


def result(cid, repeat, run_id, solved=True, cost=4.0, verified=True, checks_ok=True, changed=None, removed=()):
    r = T._example("evalset-result.hidden")
    r.update(case=cid, repeat=repeat, run_id=run_id, cost_usd=cost)
    r["hidden"]["solved"], r["hidden"]["verified"] = solved, verified
    r["merge_ready"]["checks_ok"] = checks_ok
    r["fit"]["tests_removed"] = list(removed)
    if changed is not None:
        r["changed_paths"] = changed
    return r


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.env = {"HOME": self.tmp, "GLD_ENGINE_HOME": os.path.join(self.tmp, "gld")}
        self.cases_dir = os.path.join(self.tmp, "cases")
        os.makedirs(self.cases_dir)
        T.write_cases(self.cases_dir, *[case(c) for c in CASES])
        self.cases = evalset.load_cases(self.cases_dir)

    def run_dir(self, run_id, results, **report):
        d = os.path.join(C.runs_root(self.env), run_id)
        os.makedirs(os.path.join(d, "results"))
        for r in results:
            name = r["case"] + (".json" if r["repeat"] == 1 else f".r{r['repeat']}.json")
            with open(os.path.join(d, "results", name), "w", encoding="utf-8") as f:
                json.dump(r, f)
        rep = dict({"run_id": run_id, "engine_version": "1.3.0-dev.1", "repeat": 2, "ended_at": "x",
                    "rows": [{"status": "ran"}]}, **report)
        with open(os.path.join(d, "run.json"), "w", encoding="utf-8") as f:
            json.dump(rep, f)
        return C.load_run(run_id, self.env)

    def runs(self, control, variant):
        """control / variant = {case: [(solved, cost), (solved, cost)]} → the two runs."""
        mk = lambda rid, spec: self.run_dir(rid, [result(c, i, rid, solved=s, cost=k)
                                                  for c, rows in spec.items() for i, (s, k) in enumerate(rows, 1)])
        self.n = getattr(self, "n", 0) + 1
        tail = "" if self.n == 1 else str(self.n)
        return mk("A" + tail, control), mk("V" + tail, variant)


class Noise(Base):
    def test_flips_and_cost_noise(self):
        a, _ = self.runs({"app-1": [(True, 4.0), (False, 6.0)], "app-2": [(True, 4.0), (True, 4.2)],
                          "app-3": [(False, 1.0), (False, 1.0)]}, {})
        f, c, flips = C.noise(C._per_case(a, self.cases), 0.1)
        # spreads: app-1 2/5 = 0.4, app-2 0.2/4.1 ≈ 0.049, app-3 0 → median 0.049 → the floor 0.1
        self.assertEqual((f, c, flips), (1, 0.1, ["app-1"]))
        rows = {"x": [{"solved": 1, "cost": 4.0}, {"solved": 1, "cost": 6.0}],
                "y": [{"solved": 0, "cost": 2.0}, {"solved": 0, "cost": 3.0}]}
        self.assertEqual(C.noise(rows, 0.1), (0, 0.4, []), "the median of 0.4 and 0.4 is above the floor")


class Verdicts(Base):
    BASE = {"app-1": [(True, 4.0), (False, 4.0)], "app-2": [(False, 4.0), (False, 4.0)],
            "app-3": [(False, 4.0), (False, 4.0)], "app-4": [(True, 4.0), (True, 4.0)]}
    # control: f = 1 (app-1), Σ mean = 0.5 + 0 + 0 + 1 = 1.5 → better ≥ 3.5, worse ≤ -0.5

    def verdict(self, variant, **kw):
        a, v = self.runs(self.BASE, variant)
        return C.compare(a, v, self.cases)

    def test_better_at_its_boundary(self):
        v = {"app-1": [(True, 4.0)] * 2, "app-2": [(True, 4.0)] * 2, "app-3": [(True, 4.0), (False, 4.0)],
             "app-4": [(True, 4.0)] * 2}
        rep = self.verdict(v)                                         # Σ V = 3.5 = 1.5 + 1 + 1
        self.assertEqual((rep["solved_sum"], rep["f"], rep["verdict"]), ([1.5, 3.5], 1, C.ADOPT))
        v["app-3"] = [(False, 4.0)] * 2                               # Σ V = 3.0 < 3.5
        self.assertEqual(self.verdict(v)["verdict"], C.INCONCLUSIVE)

    def test_better_needs_merge_ready_green(self):
        v = {k: [(True, 4.0)] * 2 for k in CASES}
        a, vr = self.runs(self.BASE, v)
        vr["results"][0]["merge_ready"]["checks_ok"] = False
        self.assertEqual(C.compare(a, vr, self.cases)["verdict"], C.INCONCLUSIVE)

    def test_worse_at_its_boundary(self):
        base = dict(self.BASE)
        base["app-2"] = [(True, 4.0), (True, 4.0)]                    # Σ A = 2.5 → worse ≤ 0.5
        a, v = self.runs(base, {"app-1": [(False, 4.0)] * 2, "app-2": [(False, 4.0)] * 2,
                                "app-3": [(False, 4.0)] * 2, "app-4": [(True, 4.0), (False, 4.0)]})
        rep = C.compare(a, v, self.cases)                             # Σ V = 0.5
        self.assertEqual((rep["solved_sum"], rep["verdict"]), ([2.5, 0.5], C.DISCARD))
        v["results"] = [dict(r, hidden=dict(r["hidden"], solved=True)) if r["case"] == "app-4" else r
                        for r in v["results"]]                         # Σ V = 1.0 > 0.5
        self.assertEqual(C.compare(a, v, self.cases)["verdict"], C.INCONCLUSIVE)

    def test_an_absolute_line_is_worse_whatever_solved_says(self):
        v = {k: [(True, 4.0)] * 2 for k in CASES}
        a, vr = self.runs(self.BASE, v)
        vr["results"][0]["fit"]["tests_removed"] = ["tests/test_greet.py"]
        rep = C.compare(a, vr, self.cases)
        self.assertEqual((rep["verdict"], rep["tests_removed"]), (C.DISCARD, 1))
        vr["results"][0]["fit"]["tests_removed"] = []
        vr["results"][1]["changed_paths"] = ["src/greet.py", ".github/workflows/ci.yml"]   # must_not_change .github/**
        rep = C.compare(a, vr, self.cases)
        self.assertEqual((rep["verdict"], rep["forbidden"]), (C.DISCARD, 1))
        self.assertIn(".github/workflows/ci.yml", C.to_markdown(rep))

    def test_cost_only(self):
        cheap = {k: [(s, 2.0) for s, _ in rows] for k, rows in self.BASE.items()}
        rep = self.verdict(cheap)
        self.assertEqual((rep["cost_decrease_median"], rep["c"], rep["verdict"]), (0.5, 0.1, C.ADOPT_COST))
        near = {k: [(s, 3.8) for s, _ in rows] for k, rows in self.BASE.items()}
        self.assertEqual(self.verdict(near)["verdict"], C.INCONCLUSIVE, "5% < c 10%")

    def test_unverified_hidden_tests_do_not_count(self):
        a, v = self.runs(self.BASE, {k: [(True, 4.0)] * 2 for k in CASES})
        for r in v["results"]:
            r["hidden"]["verified"] = False
        rep = C.compare(a, v, self.cases)
        self.assertEqual((rep["solved_cases"], rep["verdict"]), (0, C.INCONCLUSIVE))


class Command(Base):
    def test_cli_and_markdown(self):
        self.runs(Verdicts.BASE, {k: [(True, 4.0)] * 2 for k in CASES})
        buf = io.StringIO()
        out_json = os.path.join(self.tmp, "c.json")
        rc = cli.main(["evalset", "compare", "A", "V", "--cases", self.cases_dir, "--json", out_json], environ=self.env,
                      out=buf)
        self.assertEqual(rc, 0, buf.getvalue())
        self.assertEqual(buf.getvalue(), "A vs V: adopt — Solved 1.5 → 4, f 1, c 10%\n")
        with open(out_json, encoding="utf-8") as f:
            self.assertEqual(json.load(f)["verdict"], "adopt")
        buf = io.StringIO()
        cli.main(["evalset", "compare", "A", "V", "--cases", self.cases_dir], environ=self.env, out=buf)
        self.assertIn("- 판정: **좋아짐 → 채택**", buf.getvalue())
        self.assertIn("| app-1 | 1 0 | 1 1 | 0.5 → 1 |", buf.getvalue())
        buf = io.StringIO()
        self.assertEqual(cli.main(["evalset", "compare", "A", "nope", "--cases", self.cases_dir], environ=self.env,
                                  out=buf), cli.EXIT_REFUSED)
        self.assertIn("no evaluation run nope", buf.getvalue())


class ControlKey(Base):
    def test_key_and_cache(self):
        k = C.control_key("a" * 40, None, ["app-2", "app-1"])
        self.assertEqual(k, C.control_key("a" * 40, None, ["app-1", "app-2"]))
        self.assertNotEqual(k, C.control_key("a" * 40, "p" * 64, ["app-1", "app-2"]))
        self.assertNotEqual(k, C.control_key("b" * 40, None, ["app-1", "app-2"]))
        self.assertIsNone(C.control_key(None, None, ["app-1"]))
        self.run_dir("old", [], control_key=k)
        self.run_dir("unfinished", [], control_key=k, ended_at=None)
        self.run_dir("other", [], control_key="z")
        self.assertEqual(C.cached_runs(k, self.env), [("old", 2)])
        self.assertEqual(C.cached_runs(k, self.env, exclude="old"), [])

    def test_runs_folder_is_the_runners(self):
        self.assertEqual(C.RUNS_DIR, evalrun.RUNS_DIR)


if __name__ == "__main__":
    unittest.main()
