"""1.4.0 H1-6: gxengine/methodstats.py — template x step statistics of the engine records (v140/h1-method-health-
design.md §3.2, §3.4, §9): the per-Issue rows from synthetic records and digest lines (step cost, review effect, rule
drops, escapes, prefix), the pure statistics (window, sample-short, drop / add / retry flags and their boundaries,
template candidates) and the engine-level judgment over two repositories."""

import copy
import json
import os
import shutil
import tempfile
import unittest

from gxengine import codes, health, methodstats as M
from tests import test_stagesim as SS

REPO = SS.REPO


def digest_line(n, template, steps, at="2026-12-01T12:00:00Z", cost=10.0, candidate=None):
    return {"format": 1, "kind": "issue", "issue": n, "at": at, "template": template, "cost": {"total": cost},
            "new_template_candidate": candidate,
            "steps": [{"id": s, "attempts": a, "returns": r, "on_fail_count": o} for s, (a, r, o) in steps.items()]}


class IssueRows(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        SS._records(self.tmp)
        d = os.path.join(self.tmp, "acme", "app")
        with open(os.path.join(d, "1", "log.jsonl"), "a", encoding="utf-8") as f:
            f.write(json.dumps({"ts": "2026-12-01T11:00:00Z", "event": codes.LogEvent.ANSWER.value, "who": "leader",
                                "code": codes.StopReason.DONE_GATE.value, "issue": 1,
                                "data": {"answer": "rerun", "target": "implement"}}) + "\n")
            f.write(json.dumps({"ts": "2026-12-01T11:10:00Z", "event": codes.LogEvent.ANSWER.value, "who": "human",
                                "code": "plan-gate", "issue": 1, "data": {"answer": "rerun", "target": "analyze"}}) + "\n")
        lines = [digest_line(1, "feature", {"design": (1, 0, 0), "implement": (2, 1, 0), "review-design": (1, 0, 0),
                                            "qa": (1, 0, 0)}, at="2026-12-01T10:00:00Z"),
                 digest_line(1, "feature", {"design": (1, 0, 0), "implement": (2, 1, 0), "review-design": (1, 0, 0),
                                            "qa": (1, 0, 0), "plan": (0, 0, 0)}, candidate="data-migration"),
                 digest_line(2, "feature", {"test-cases": (1, 0, 0), "review-tests": (1, 0, 0)}),
                 digest_line(5, None, {"analyze": (1, 0, 0)}),                        # stopped before the plan
                 digest_line(6, "bug", {"fix": (3, 0, 1)}),                           # no records folder
                 {"format": 1, "kind": "triage", "issue": 7, "at": "2026-12-01T12:00:00Z"}]
        with open(os.path.join(d, "digest.jsonl"), "w", encoding="utf-8") as f:
            f.write("".join(json.dumps(l) + "\n" for l in lines))

    def tearDown(self):
        shutil.rmtree(self.tmp, True)

    def test_rows(self):
        rows = {r["issue"]: r for r in M.issue_rows(self.tmp, REPO)}
        self.assertEqual(sorted(rows), [1, 2, 5, 6])
        one = rows[1]
        self.assertEqual(one["template"], "feature")
        self.assertEqual(set(one["steps"]), {"design", "implement", "review-design", "qa"})     # plan: 0 attempts
        self.assertEqual(one["step_cost"]["implement"], 3.0)
        self.assertEqual(one["effect"]["review-design"], {"findings": 2, "in_next": 2, "matched": 1})
        self.assertEqual(one["escapes"], [{"step": "implement", "code": "done-gate", "ts": "2026-12-01T11:00:00Z"}])
        self.assertEqual((one["prefix"], one["candidate"], one["records"]), ("lib/src", "data-migration", True))
        self.assertEqual((rows[6]["records"], rows[6]["step_cost"], rows[5]["template"]), (False, {}, None))
        self.assertIn("review-tests", rows[2]["rule_drops"])                       # docs-only: the L5 rule drops it

    def test_metrics_methods(self):
        """1.4.0 H1-7: `engine.py metrics methods` — markdown / --json / --md (not under the records), other metrics
        flags refused, an unknown --repo refused."""
        import io
        from gxengine import cli
        out = io.StringIO()
        rc = cli.main(["metrics", "methods", "--records", self.tmp], environ={}, out=out)
        self.assertEqual(rc, 0, out.getvalue())
        self.assertIn("## acme/app", out.getvalue())
        self.assertIn("표본 부족 (이슈 < 8, 보고만): bug/fix, feature/design", out.getvalue())
        js = os.path.join(tempfile.mkdtemp(), "m.json")
        self.addCleanup(shutil.rmtree, os.path.dirname(js), True)
        out = io.StringIO()
        self.assertEqual(cli.main(["metrics", "methods", "--records", self.tmp, "--json", js], environ={}, out=out), 0)
        with open(js, encoding="utf-8") as f:
            rep = json.load(f)
        self.assertEqual((rep["kind"], sorted(rep["repos"]), rep["engine_level"]), ("methods", [REPO], []))
        self.assertIn("metrics methods: 1 repositories", out.getvalue())
        for extra in (["--git", self.tmp], ["--github"], ["--window-days", "3"], ["--repo", "o/none"],
                      ["--json", os.path.join(self.tmp, "x.json")]):
            with self.subTest(extra=extra):
                self.assertEqual(cli.main(["metrics", "methods", "--records", self.tmp, *extra], environ={},
                                          out=io.StringIO()), cli.EXIT_REFUSED)

    def test_read_only(self):
        before = SS._tree(self.tmp)
        M.issue_rows(self.tmp, REPO)
        self.assertEqual(SS._tree(self.tmp), before)


def row(n, template="feature", at="2026-12-01T00:00:00Z", steps=None, cost=10.0, step_cost=None, effect=None,
        escapes=(), prefix=None, candidate=None):
    return {"repo": REPO, "issue": n, "at": at, "template": template, "cost": cost,
            "steps": steps or {"review-x": {"attempts": 1, "returns": 0, "on_fail": 0}},
            "step_cost": step_cost or {}, "effect": effect or {}, "rule_drops": {},
            "escapes": [{"step": s, "code": "done-gate", "ts": at} for s in escapes], "prefix": prefix,
            "candidate": candidate, "methods": False, "records": True}


def rule(**methods):
    r = copy.deepcopy(health.load_rule())
    r["methods"].update(methods)
    return r


class Stats(unittest.TestCase):
    def find(self, st, step, template="feature"):
        return next(r for r in st["steps"] if r["step"] == step and r["template"] == template)

    def test_window(self):
        rows = [row(i, at=f"2026-0{m}-01T00:00:00Z") for i, m in enumerate((5, 6, 7, 8, 9), 1)]
        got = M.window(rows, rule(window_days=100, window_issues=2), "2026-09-30")
        self.assertEqual([r["issue"] for r in got["feature"]], [3, 4, 5])          # within 100 days
        got = M.window(rows, rule(window_days=40, window_issues=3), "2026-09-30")
        self.assertEqual([r["issue"] for r in got["feature"]], [3, 4, 5])          # too few: the last 3

    def test_sample_short_and_drop(self):
        eff = {"review-x": {"findings": 3, "in_next": 3, "matched": 0}}
        rows = [row(i, step_cost={"review-x": 0.6}, effect=eff) for i in range(1, 9)]
        st = M.stats(rows, rule(), "2026-12-09")
        r = self.find(st, "review-x")
        self.assertEqual((r["issues"], r["cost_share"], r["effect"], r["flags"]), (8, 0.06, 0.0, ["drop-candidate"]))
        st = M.stats(rows[:7], rule(), "2026-12-09")
        self.assertEqual(self.find(st, "review-x")["flags"], ["sample-short"])
        acted = [row(i, step_cost={"review-x": 0.6}, effect={"review-x": {"findings": 3, "in_next": 3,
                                                                          "matched": 1 if i == 1 else 0}})
                 for i in range(1, 9)]
        self.assertEqual(self.find(M.stats(acted, rule(), "2026-12-09"), "review-x")["flags"], [])
        cheap = [row(i, step_cost={"review-x": 0.4}, effect=eff) for i in range(1, 9)]
        self.assertEqual(self.find(M.stats(cheap, rule(), "2026-12-09"), "review-x")["flags"],
                         ["drop-candidate"])                                     # effect 0 < 10%
        author = [row(i, steps={"design": {"attempts": 1, "returns": 0, "on_fail": 0}}, step_cost={"design": 5.0})
                  for i in range(1, 9)]
        self.assertEqual(self.find(M.stats(author, rule(), "2026-12-09"), "design")["flags"], [])   # no findings

    def test_add_candidate_boundary(self):
        steps = {"implement": {"attempts": 1, "returns": 0, "on_fail": 0}}
        three = [row(1, steps=steps, escapes=["implement"], prefix="lib/a"),
                 row(2, steps=steps, escapes=["implement"], prefix="lib/a"),
                 row(3, steps=steps, escapes=["implement"], prefix="lib/b")]
        st = M.stats(three, rule(), "2026-12-09")
        r = self.find(st, "implement")
        self.assertEqual((r["escapes"], r["escape_prefixes"]), (3, {"lib/a": 2, "lib/b": 1}))
        self.assertIn("add-candidate", r["flags"])
        spread = three[:2] + [row(3, steps=steps, escapes=["implement"], prefix="lib/c")]
        spread[1] = row(2, steps=steps, escapes=["implement"], prefix="lib/b")
        self.assertNotIn("add-candidate", self.find(M.stats(spread, rule(), "2026-12-09"), "implement")["flags"])
        self.assertNotIn("add-candidate", self.find(M.stats(three[:2], rule(), "2026-12-09"), "implement")["flags"])

    def test_retry_and_template_candidates(self):
        steps = lambda a: {"ac-format": {"attempts": a, "returns": 0, "on_fail": 0}}
        rows = [row(i, steps=steps(2 if i <= 7 else 1), candidate="migration" if i <= 3 else None)
                for i in range(1, 9)]
        st = M.stats(rows, rule(), "2026-12-09")
        self.assertEqual(self.find(st, "ac-format")["retry_share"], 0.875)
        self.assertEqual(self.find(st, "ac-format")["flags"], ["retry-high"])
        self.assertEqual(st["template_candidates"], [{"name": "migration", "issues": [1, 2, 3]}])
        rows = [row(i, steps=steps(2 if i <= 6 else 1), candidate="migration" if i <= 2 else None)
                for i in range(1, 9)]
        st = M.stats(rows, rule(), "2026-12-09")
        self.assertEqual((self.find(st, "ac-format")["flags"], st["template_candidates"]), ([], []))

    def test_engine_level(self):
        steps = {"ac-format": {"attempts": 2, "returns": 0, "on_fail": 0}}
        a = M.stats([row(i, steps=steps) for i in range(1, 9)], rule(), "2026-12-09")
        b = M.stats([row(i, steps=steps) for i in range(1, 9)], rule(), "2026-12-09")
        c = M.stats([row(i, template="bug", steps=steps) for i in range(1, 9)], rule(), "2026-12-09")
        level = M.engine_level({"o/a": a, "o/b": b, "o/c": c}, rule())
        self.assertEqual(level, {("feature", "ac-format", "retry-high")})
        self.assertEqual((a["steps"][0]["engine_level"], a["steps"][0]["apply"]), (["retry-high"],
                                                                                   {"retry-high": "engine"}))
        self.assertEqual((c["steps"][0]["engine_level"], c["steps"][0]["apply"]), ([], {"retry-high": None}))
        eff = {"review-x": {"findings": 1, "in_next": 1, "matched": 0}}
        d = M.stats([row(i, step_cost={"review-x": 1.0}, effect=eff) for i in range(1, 9)], rule(), "2026-12-09")
        M.engine_level({"o/d": d}, rule())
        self.assertEqual(d["steps"][0]["apply"], {"drop-candidate": "p1-unsupported"})       # H-12: no override

    def test_deterministic(self):
        rows = [row(i, escapes=["review-x"] if i % 2 else (), prefix="lib/a") for i in range(1, 12)]
        self.assertEqual(M.stats(rows, rule(), "2026-12-09"), M.stats(list(reversed(rows)), rule(), "2026-12-09"))


class Followup(unittest.TestCase):
    """1.4.0 merge 2 H1-11 (§3.3 ⑤, §6 M4): the method ledger — evolve pr's `proposed` lines, the PRs' states read
    with --github (merged / closed lines), and the follow-up of a merged change: the template's last N Issues before
    the merge against the first N after it."""

    PROP = {"id": "qa-reads", "kind": "method", "evidence": ["method:feature:qa:add-candidate"],
            "override": {"entries": [{"id": "ov-9", "target": "step:qa.reads"}]},
            "prediction": {"text": "qa 탈출 2건 줄어듦", "escapes_fewer": 2}}

    def setUp(self):
        self.home = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.home, True)

    def test_the_ledger(self):
        un = {"id": "drop", "kind": "method", "evidence": [], "unsupported": {"reason": "p1-unsupported"}}
        other = {"id": "o", "kind": "override", "evidence": []}
        self.assertEqual(M.record_proposed(self.home, REPO, 4, 77, [self.PROP, un, other]), 1)
        led = M.read_ledger(self.home, REPO)
        self.assertEqual(list(led), ["4:qa-reads"])
        e = led["4:qa-reads"]
        self.assertEqual((e["pr"], e["entries"], e["targets"], e["state"]), (77, ["ov-9"], ["step:qa.reads"], "open"))
        from gxengine import evolvesig
        self.assertEqual(M.EVOLVE_DIR, evolvesig.EVOLVE_DIR)
        self.assertEqual(os.path.dirname(M.ledger_path(self.home, REPO)),
                         os.path.dirname(evolvesig.consumed_path(self.home, REPO)))

    def test_pr_states(self):
        M.record_proposed(self.home, REPO, 4, 77, [self.PROP])
        M.record_proposed(self.home, REPO, 5, 78, [dict(self.PROP, id="b")])
        M.record_proposed(self.home, REPO, 6, 79, [dict(self.PROP, id="c")])

        class Gh:
            calls = []

            def call(self, *args, **kw):
                self.calls.append(args)
                n = int(args[2])
                if n == 79:
                    from gxengine import github
                    raise github.GhError("down", (), 1, "x")
                return json.dumps({77: {"state": "MERGED", "mergedAt": "2026-12-05T00:00:00Z",
                                        "mergeCommit": {"oid": "a" * 40}},
                                   78: {"state": "CLOSED", "mergedAt": None, "mergeCommit": None}}[n])
        gh = Gh()
        led = M.read_pr_states(gh, self.home, REPO, M.read_ledger(self.home, REPO))
        self.assertEqual([(k, e["state"]) for k, e in sorted(led.items())],
                         [("4:qa-reads", "merged"), ("5:b", "closed"), ("6:c", "open")])
        self.assertTrue(all(c[:2] == ("pr", "view") for c in gh.calls), "reads only")
        again = M.read_ledger(self.home, REPO)
        self.assertEqual((again["4:qa-reads"]["merged_at"], again["4:qa-reads"]["merge_sha"]),
                         ("2026-12-05T00:00:00Z", "a" * 40))

    def test_followup(self):
        e = dict(M.read_ledger(self.home, REPO).get("x") or {}, id="qa-reads", run=4, pr=77, state="merged",
                 merged_at="2026-12-05T00:00:00Z", evidence=["method:feature:qa:add-candidate"],
                 prediction={"text": "t", "escapes_fewer": 2})
        qa = {"qa": {"attempts": 1, "returns": 0, "on_fail": 0}}
        before = [row(n, at=f"2026-11-{n:02d}T00:00:00Z", steps=qa, escapes=("qa",) if n % 2 else ())
                  for n in range(1, 11)]                                        # 5 escapes to qa
        after = [row(20 + n, at=f"2026-12-{10 + n:02d}T00:00:00Z", steps=qa, escapes=("qa",) if n < 3 else ())
                 for n in range(1, 11)]                                         # 2 escapes
        got = M.followup(e, before + after, 10)
        self.assertEqual((got["template"], got["step"], got["before"]["escapes"], got["after"]["escapes"],
                          got["status"], got["flags"]), ("feature", "qa", 5, 2, "met", []))
        self.assertEqual(M.followup(e, before + after[:4], 10)["status"], "waiting 4/10")
        worse = [dict(r, escapes=[{"step": "qa", "code": "done-gate", "ts": r["at"]}]) for r in after]
        got = M.followup(e, before + worse, 10)
        self.assertEqual((got["status"], got["flags"]), ("not-met", ["revert-candidate"]))
        self.assertEqual(M.followup(dict(e, prediction={"text": "t", "escapes_fewer": 4}), before + after, 10)["status"],
                         "not-met")
        self.assertEqual(M.followup(dict(e, state="open"), before + after, 10)["status"], "open")

    def test_the_cli(self):
        import io
        from gxengine import cli
        recs = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, recs, True)
        SS._records(recs)
        M.record_proposed(self.home, REPO, 4, 77, [self.PROP])
        out = io.StringIO()
        rc = cli.main(["metrics", "methods", "--records", recs, "--followup"], environ={"GLD_ENGINE_HOME": self.home},
                      out=out)
        self.assertEqual(rc, 0, out.getvalue())
        self.assertIn("## 방법론 변경 사후 대조", out.getvalue())
        self.assertIn("| `qa-reads` (#4) | #77 | feature/qa | qa 탈출 2건 줄어듦 | — | — | PR 열림 |", out.getvalue())
        for argv in (["metrics", "methods", "--records", recs, "--github"], ["metrics", "--followup"],
                     ["metrics", "fitness", "--records", recs, "--followup"]):
            with self.subTest(argv=argv):
                self.assertEqual(cli.main(argv, environ={"GLD_ENGINE_HOME": self.home}, out=io.StringIO()),
                                 cli.EXIT_REFUSED)


if __name__ == "__main__":
    unittest.main()
