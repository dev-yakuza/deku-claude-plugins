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


def fit_result(cid, repeat, run_id, prod=10, new=2, minutes=20, changed=("src/greet.py",), outcome="done",
               stop=None, dg=0, cost=4.0, hidden=False):
    """1.5.0 oe2: a result without hidden tests (the 26 cases' kind) carrying the fit and ending numbers."""
    r = result(cid, repeat, run_id, cost=cost, changed=list(changed))
    if not hidden:
        r.pop("hidden")
        r["fit"].pop("outside", None)
        r["fit"]["outside_pr"] = [p for p in changed if p.startswith("extra/")]
    r["fit"]["run"] = dict(r["fit"].get("run") or {}, prod_added=prod)
    r["fit"]["new_files"] = new
    r.update(outcome=outcome, stop_step=stop, duration_s=minutes * 60)
    if dg is not None:
        r["done_gate_reruns"] = dg
    return evalset.check_result(r, "fit result")


class FitTable(Base):
    """1.5.0 oe2 (O1): the 적합·결말 table — its values, the control's range and ↑/↓, never the verdict."""

    def arms(self, control, variant):
        """control / variant = {case: [fit_result kwargs, …]} → the two runs."""
        mk = lambda rid, spec: self.run_dir(rid, [fit_result(c, i, rid, **kw) for c, rows in spec.items()
                                                  for i, kw in enumerate(rows, 1)])
        return mk("A", control), mk("V", variant)

    def test_values_ranges_and_marks(self):
        a, v = self.arms({"app-1": [dict(prod=10, minutes=10, dg=1), dict(prod=30, minutes=20, outcome="needs_human",
                                                                          stop="done-gate", dg=2)]},
                         {"app-1": [dict(prod=50, minutes=15, changed=("src/greet.py", "extra/x.py"), dg=0),
                                    dict(prod=40, minutes=16, dg=1)]})
        rep = C.compare(a, v, self.cases)
        row = rep["fit_rows"][0]
        self.assertEqual(row["control"]["ending"], {"done": 1, "runs": 2, "stops": ["done-gate"]})
        self.assertEqual(row["variant"]["ending"], {"done": 2, "runs": 2, "stops": []})
        self.assertEqual(row["control"]["prod_added"], {"value": 20, "mean": 20, "range": [10, 30]})
        self.assertEqual((row["variant"]["prod_added"]["value"], row["marks"]["prod_added"]), (45, "↑"))
        self.assertEqual((row["variant"]["duration_min"]["value"], row["marks"]["duration_min"]), (15.5, ""))
        self.assertEqual((row["control"]["dg_reruns"]["value"], row["variant"]["dg_reruns"]["value"]), (3, 1))
        self.assertEqual(row["marks"]["dg_reruns"], "↓", "the variant's mean 0.5 is below the control's 1~2")
        md = C.to_markdown(rep)
        self.assertIn("## 적합·결말 (표시만 — 판정에 들어가지 않음)", md)
        self.assertIn("| app-1 | 1/2 (done-gate) → 2/2 | 15 (10~20) → 15.5 | 20 (10~30) → 45 ↑ |", md)
        self.assertEqual((row["control"]["outside"]["value"], row["variant"]["outside"]["value"]), (0, 0.5))

    def test_a_cost_with_a_cut_part_is_marked(self):
        """1.5.0 oe5: a result whose cost holds a cut attempt's sessions (cost_usd_partial) — the arm's cost is A* / V*."""
        a, v = self.arms({"app-1": [dict()]}, {"app-1": [dict()]})
        v["results"][0]["cost_usd_partial"] = 1.5
        md = C.to_markdown(C.compare(a, v, self.cases))
        self.assertIn("| $4.00 → $4.00 V* |", md)
        self.assertNotIn(" A* |", md)
        v["results"][0]["resumed"] = 1                                       # 1.5.0 oe6: went on after a cut
        self.assertIn("| app-1 | 1/1 → 1/1 ↻1 |", C.to_markdown(C.compare(a, v, self.cases)))

    def test_the_verdict_does_not_read_the_table(self):
        """The same Solved and costs with wildly other fit numbers: the report without the table is byte for byte the
        same (OE-1)."""
        base = {"app-1": [dict(), dict()], "app-2": [dict(), dict()]}
        a, v = self.arms(base, base)
        one = C.compare(a, v, self.cases)
        for r in v["results"]:
            r["fit"]["run"]["prod_added"], r["fit"]["new_files"], r["duration_s"] = 999, 99, 99999
            r["done_gate_reruns"] = 7
        two = C.compare(a, v, self.cases)
        strip = lambda rep: json.dumps({k: x for k, x in rep.items() if not k.startswith("fit_")}, sort_keys=True)
        self.assertEqual(strip(one), strip(two))
        self.assertNotEqual(one["fit_rows"], two["fit_rows"])

    def test_an_older_result_reads_dg_from_its_case_folder_and_outside_from_the_case(self):
        a, v = self.arms({"app-1": [dict(dg=None, changed=("src/greet.py", "README.md"))]},
                         {"app-1": [dict(dg=None)]})
        for r in a["results"] + v["results"]:
            r["fit"].pop("outside_pr")
        rep = os.path.join(a["dir"], "run.json")
        with open(rep, encoding="utf-8") as f:
            obj = json.load(f)
        obj["rows"] = [{"n": 1, "case": "app-1", "status": "ran", "dir": "cases/1-app-1"}]
        with open(rep, "w", encoding="utf-8") as f:
            json.dump(obj, f)
        issue = os.path.join(a["dir"], "cases", "1-app-1", "gld", "records", "acme", "app", "1")
        for n, answer in ((1, "rerun"), (2, "rerun"), (3, "approve")):
            d = os.path.join(issue, "runs", "done-gate", str(n))
            os.makedirs(d)
            with open(os.path.join(d, "result.json"), "w", encoding="utf-8") as f:
                json.dump({"answer": answer, "ac_verdicts": []}, f)
        a = C.load_run("A", self.env)
        a["results"][0]["fit"].pop("outside_pr")
        row = C.compare(a, v, self.cases)["fit_rows"][0]
        self.assertEqual((row["control"]["dg_reruns"]["value"], row["variant"]["dg_reruns"]["value"]), (2, None))
        self.assertEqual(row["control"]["outside"]["value"], 1, "README.md is outside must_change")


class Arms(Base):
    """1.5.0 oe3: an arm of several runs — pooled, the repeats numbered again, a mixed condition refused."""

    def test_runs_pooled_and_repeats_numbered_again(self):
        self.run_dir("A-r1", [result("app-1", 1, "A-r1", cost=2.0), result("app-2", 1, "A-r1")], repeat=1)
        self.run_dir("A-r2", [result("app-1", 1, "A-r2", solved=False, cost=6.0)], repeat=1)
        self.run_dir("V", [result(c, i, "V") for c in ("app-1", "app-2") for i in (1, 2)])
        arm = C.load_arm("A-r1,A-r2", self.env)
        self.assertEqual(sorted((r["case"], r["repeat"], r["run_id"]) for r in arm["results"]),
                         [("app-1", 1, "A-r1"), ("app-1", 2, "A-r2"), ("app-2", 1, "A-r1")])
        rep = C.compare(arm, C.load_arm("V", self.env), self.cases)
        self.assertEqual((rep["control"]["run"], rep["f"], rep["flips"], rep["repeats"]), ("A-r1,A-r2", 1, ["app-1"], [2, 2]))
        self.assertEqual(rep["rows"][0]["cost_mean"][0], 4.0)
        buf = io.StringIO()
        rc = cli.main(["evalset", "compare", "A-r1,A-r2", "V", "--cases", self.cases_dir], environ=self.env, out=buf)
        self.assertEqual(rc, 0, buf.getvalue())
        self.assertIn("대조군 A-r1,A-r2 vs 변형 V", buf.getvalue())

    def test_a_mixed_condition_is_refused(self):
        self.run_dir("A-r1", [result("app-1", 1, "A-r1")], engine_commit="a" * 40)
        self.run_dir("A-r2", [result("app-1", 1, "A-r2")], engine_commit="b" * 40)
        self.run_dir("A-p", [result("app-1", 1, "A-p")], engine_commit="a" * 40, config_patch={"sha256": "p" * 64})
        self.run_dir("A-v", [result("app-1", 1, "A-v")], engine_commit="a" * 40, variant="persona-lean")
        for spec, what in (("A-r1,A-r2", "engine_commit"), ("A-r1,A-p", "config_patch"), ("A-r1,A-v", "variant")):
            with self.subTest(spec=spec):
                with self.assertRaisesRegex(C.CompareError, f"differ in {what} .* one arm must be one condition"):
                    C.load_arm(spec, self.env)
        with self.assertRaisesRegex(C.CompareError, "named twice"):
            C.load_arm("A-r1,A-r1", self.env)
        buf = io.StringIO()
        self.assertEqual(cli.main(["evalset", "compare", "A-r1,A-r2", "A-p", "--cases", self.cases_dir],
                                  environ=self.env, out=buf), cli.EXIT_REFUSED)
        self.assertIn("one arm must be one condition", buf.getvalue())


class Exclude(Base):
    """1.5.6 E10: `--exclude RUN:CASE[:N]` — a void repeat left out of the verdict and the fit table before the
    pooling; one naming no result refused; the left-out results listed."""

    def test_a_void_repeat_left_out_of_the_control(self):
        # m2-C2 / m2-C3 2146 (v150-measure2): a disk-full engine error and a runner that died collecting — both void
        self.run_dir("A-r1", [result("app-1", 1, "A-r1", cost=4.0), result("app-2", 1, "A-r1", cost=0.5,
                                                                            solved=False)], repeat=1)
        self.run_dir("A-r2", [result("app-1", 1, "A-r2", cost=4.0), result("app-2", 1, "A-r2", cost=4.0)], repeat=1)
        self.run_dir("V", [result(c, i, "V") for c in ("app-1", "app-2") for i in (1, 2)])
        before = C.compare(C.load_arm("A-r1,A-r2", self.env), C.load_arm("V", self.env), self.cases)
        self.assertEqual((before["f"], before["rows"][1]["control"]), (1, [0, 1]))
        used = set()
        arm = C.load_arm("A-r1,A-r2", self.env, [C.parse_exclude("A-r1:app-2")], used)
        self.assertEqual(used, {0})
        self.assertEqual(sorted((r["case"], r["repeat"], r["run_id"]) for r in arm["results"]),
                         [("app-1", 1, "A-r1"), ("app-1", 2, "A-r2"), ("app-2", 1, "A-r2")])
        rep = C.compare(arm, C.load_arm("V", self.env), self.cases)
        self.assertEqual((rep["f"], rep["rows"][1]["control"], rep["rows"][1]["cost_mean"][0]), (0, [1], 4.0))
        self.assertEqual(rep["excluded"], [{"run": "A-r1", "case": "app-2", "repeat": 1}])
        fit = {r["case"]: r for r in rep["fit_rows"]}["app-2"]["control"]
        self.assertEqual((fit["ending"]["runs"], fit["cost"]["value"]), (1, 4.0), "the fit table without it too")
        buf, js = io.StringIO(), os.path.join(self.tmp, "c.json")
        rc = cli.main(["evalset", "compare", "A-r1,A-r2", "V", "--cases", self.cases_dir, "--exclude", "A-r1:app-2",
                       "--json", js, "--md", os.path.join(self.tmp, "c.md")], environ=self.env, out=buf)
        self.assertEqual(rc, 0, buf.getvalue())
        with open(js, encoding="utf-8") as f:
            self.assertEqual(json.load(f)["excluded"], [{"run": "A-r1", "case": "app-2", "repeat": 1}])
        with open(os.path.join(self.tmp, "c.md"), encoding="utf-8") as f:
            self.assertIn("뺀 결과(--exclude, 판정·적합 표 모두에서 빠짐): A-r1 app-2 r1", f.read())

    def test_one_repeat_only_and_the_variant_side(self):
        self.run_dir("A", [result(c, i, "A") for c in ("app-1",) for i in (1, 2)])
        self.run_dir("V", [result(c, i, "V", solved=i == 1) for c in ("app-1",) for i in (1, 2)])
        used = set()
        ex = [C.parse_exclude("V:app-1:2")]
        a, v = C.load_arm("A", self.env, ex, used), C.load_arm("V", self.env, ex, used)
        self.assertEqual((len(a["results"]), [r["repeat"] for r in v["results"]], used), (2, [1], {0}))
        self.assertEqual(C.compare(a, v, self.cases)["rows"][0]["variant"], [1])

    def test_refused(self):
        self.run_dir("A", [result("app-1", 1, "A")])
        self.run_dir("V", [result("app-1", 1, "V")])
        for bad in ("A", "A:app-1:0", "A:app-1:x", ":app-1", "A:app-1:1:2"):
            with self.subTest(bad=bad):
                with self.assertRaisesRegex(C.CompareError, "not RUN:CASE or RUN:CASE:N"):
                    C.parse_exclude(bad)
        self.assertEqual(C.parse_exclude("A:app-1:2"), ("A", "app-1", 2))
        for idle in ("A:app-2", "A:app-1:2", "Z:app-1"):
            with self.subTest(idle=idle):
                buf = io.StringIO()
                rc = cli.main(["evalset", "compare", "A", "V", "--cases", self.cases_dir, "--exclude", idle],
                              environ=self.env, out=buf)
                self.assertEqual(rc, cli.EXIT_REFUSED, buf.getvalue())
                self.assertIn(f"--exclude names no result of the two arms: {idle}", buf.getvalue())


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
