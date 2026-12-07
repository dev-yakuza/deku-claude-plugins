"""1.2.0 L4: engine.py stages simulate (gxengine/stagesim.py) on small records written by the test.

  #1  1.1.13 feature, small, a code change: design, review-design and qa drop; review-design's major finding on the
      file the next developer attempt changed is missed
  #2  1.1.13 feature, documents only: the short path — test-cases, ac-coverage (follows), review-tests drop too
  #3  1.1.13 safety-net then feature, tests-only changing an existing test: the safety-net template is excluded, the
      cost of its own steps saved
  #4  1.0.3 feature, no analysis, a screen change: nothing drops, design / review-design unknown

No LLM, no network, no git.
"""

import io
import json
import os
import shutil
import tempfile
import unittest

from gxengine import cli, codes, stagesim

REPO = "acme/app"
DEV = {"role": "developer", "role_class": "work", "kind": "role"}
JUDGE = {"role": "tech-lead", "role_class": "judge", "kind": "role"}


def _w(path, obj):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        f.write(json.dumps(obj) if not isinstance(obj, str) else obj)


def _attempt(d, step, n, *, start, end, cost=0.0, brief=JUDGE, result=None, changed=None, files=None):
    a = os.path.join(d, "runs", step, str(n))
    facts = {"step": step, "attempt": n, "kind": "role", "started_at": start, "ended_at": end,
             "session": {"cost_usd": cost}}
    if changed is not None:
        facts["changed_files"] = changed
    if files is not None:
        facts["attempt_files"] = [{"path": p} for p in files]
    _w(os.path.join(a, "facts.json"), facts)
    _w(os.path.join(a, "brief.json"), brief)
    if result is not None:
        _w(os.path.join(a, "result.json"), result)


def _issue(root, n, *, version, template, analysis, templates=None, cost=10.0):
    d = os.path.join(root, "acme", "app", str(n))
    _w(os.path.join(d, "state.json"), {"issue": n, "plugin_version": version, "created_at": "2026-12-01T09:00:00Z",
                                       "updated_at": "2026-12-01T12:00:00Z", "totals": {"cost_usd": cost},
                                       "procedure": {"template": template}, "steps": []})
    log = [{"ts": "2026-12-01T09:00:00Z", "event": codes.LogEvent.PROCEDURE_WRITTEN.value, "issue": n,
            "data": {"origin": {"template": t}}} for t in (templates or ["start", template])]
    _w(os.path.join(d, "log.jsonl"), "".join(json.dumps(l) + "\n" for l in log))
    if analysis is not None:
        _w(os.path.join(d, "runs", "plan", "1", "in", "leader-input.json"), {"plan_gate": {"analysis": analysis}})
    return d


def _records(root):
    d = _issue(root, 1, version="1.1.13", template="feature", analysis={"size": "small", "changes": "production"})
    code = [{"path": "lib/src/a.dart", "change": "modified"}, {"path": "docs/specs/1/analysis.md", "change": "added"}]
    _attempt(d, "design", 1, start="2026-12-01T09:10:00Z", end="2026-12-01T09:20:00Z", cost=0.5)
    _attempt(d, "implement", 1, start="2026-12-01T09:30:00Z", end="2026-12-01T09:40:00Z", cost=2.0, brief=DEV,
             files=["lib/src/a.dart"])
    _attempt(d, "review-design", 1, start="2026-12-01T09:50:00Z", end="2026-12-01T10:00:00Z", cost=0.3,
             result={"verdict": "pass", "findings": [{"file": "lib/src/a.dart", "severity": "major"},
                                                     {"file": "lib/src/b.dart", "severity": "minor"}]})
    _attempt(d, "implement", 2, start="2026-12-01T10:10:00Z", end="2026-12-01T10:20:00Z", cost=1.0, brief=DEV,
             files=["lib/src/a.dart"])
    _attempt(d, "qa", 1, start="2026-12-01T10:30:00Z", end="2026-12-01T10:40:00Z", cost=0.2,
             result={"verdict": "pass", "findings": []}, changed=code)

    d = _issue(root, 2, version="1.1.13", template="feature", analysis={"size": "medium", "changes": "production"})
    _attempt(d, "test-cases", 1, start="2026-12-01T09:10:00Z", end="2026-12-01T09:11:00Z", cost=0.1)
    _attempt(d, "review-tests", 1, start="2026-12-01T09:20:00Z", end="2026-12-01T09:21:00Z", cost=0.15,
             changed=[{"path": "README.md", "change": "modified"}])

    d = _issue(root, 3, version="1.1.13", template="feature", templates=["start", "safety-net", "feature"],
               analysis={"size": "medium", "changes": "tests-only"})
    _attempt(d, "safety-net", 1, start="2026-12-01T09:10:00Z", end="2026-12-01T09:11:00Z", cost=0.4, brief=DEV)
    _attempt(d, "implement", 1, start="2026-12-01T09:20:00Z", end="2026-12-01T09:21:00Z", cost=0.6, brief=DEV,
             changed=[{"path": "test/a_test.dart", "change": "modified"}])

    d = _issue(root, 4, version="1.0.3", template="feature", analysis=None)
    _attempt(d, "qa", 1, start="2026-12-01T09:10:00Z", end="2026-12-01T09:11:00Z", cost=0.2,
             changed=[{"path": "lib/features/home_screen/home_screen.dart", "change": "modified"}])


def _tree(root):
    out = {}
    for d, _, files in os.walk(root):
        for f in files:
            p = os.path.join(d, f)
            with open(p, "rb") as fh:
                out[os.path.relpath(p, root)] = fh.read()
    return out


class Simulate(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.rec = os.path.join(self.tmp, "records")
        _records(self.rec)

    def tearDown(self):
        shutil.rmtree(self.tmp)

    def report(self):
        out = io.StringIO()
        rc = cli.main(["stages", "simulate", "--records", self.rec, "--json", "-"], environ={"HOME": self.tmp}, out=out)
        self.assertEqual(rc, 0, out.getvalue())
        return json.loads(out.getvalue())

    def rows(self):
        return {r["issue"]: r for r in self.report()["repos"][REPO]["rows"]}

    def test_small_code_change(self):
        r = self.rows()[1]
        got = {d["step"]: d for d in r["dropped"]}
        self.assertEqual(set(got), {"design", "review-design", "qa"})
        self.assertEqual(got["design"]["rules"], ["design-small"])
        self.assertEqual((got["design"]["cost"], got["design"]["missed"]), (0.5, 0))
        rd = got["review-design"]
        self.assertEqual((rd["rules"], rd["attempts"], rd["cost"], rd["findings"], rd["missed"]),
                         (["review-design-size"], 1, 0.3, 2, 1))
        self.assertEqual(rd["missed_by_severity"], {"major": 1})
        self.assertEqual(r["change"], 1)                    # the Issue's own docs/specs/1/ left out
        self.assertEqual(r["unknown"], [])

    def test_short_path(self):
        r = self.rows()[2]
        got = {d["step"]: d["rules"] for d in r["dropped"]}
        self.assertEqual(got, {"test-cases": ["docs-config-short-path"], "ac-coverage": ["follows"],
                               "design": ["docs-config-short-path"],
                               "review-design": ["docs-config-short-path"], "review-tests": ["docs-config-short-path-tests"],
                               "qa": ["docs-config-short-path", "qa-surfaces"]})
        self.assertEqual(sum(d["cost"] for d in r["dropped"]), 0.25)

    def test_template_excluded(self):
        r = self.rows()[3]
        self.assertEqual(len(r["excluded"]), 1)
        e = r["excluded"][0]
        self.assertEqual((e["template"], e["rule"], e["cost"]), ("safety-net", "tests-only-existing-tests", 0.4))
        self.assertEqual(e["steps"], ["safety-net", "safety-net-proof", "no-production-change"])

    def test_no_analysis_is_unknown(self):
        r = self.rows()[4]
        self.assertEqual(r["dropped"], [])
        self.assertFalse(r["analysis"])
        self.assertEqual(r["unknown"], ["design-small", "review-design-size"])

    def test_totals(self):
        rep = self.report()
        g = rep["groups"]["all"]
        self.assertEqual((g["issues"], g["with_drops"], g["cost"]), (4, 3, 40.0))
        self.assertEqual(g["saved"], round(0.5 + 0.3 + 0.2 + 0.1 + 0.15 + 0.4, 4))
        self.assertEqual(g["by_step"]["review-design"]["missed"], 1)
        self.assertEqual(g["by_step"]["qa"]["issues"], 3)            # counted once per step
        self.assertEqual(g["by_rule"]["qa-surfaces"]["issues"], 3)   # #1, #2 and #3
        self.assertEqual(g["by_rule"]["docs-config-short-path"]["issues"], 4)
        self.assertEqual(g["by_rule"]["tests-only-existing-tests"]["cost"], 0.4)
        self.assertEqual(g["unknown_by_rule"], {"design-small": 1, "review-design-size": 1})
        self.assertEqual(rep["groups"]["new"]["issues"], 3)          # #4 is 1.0.3
        self.assertEqual(g["by_rule"]["review-design-size"]["missed_issues"],
                         [{"repo": REPO, "issue": 1, "step": "review-design", "missed": 1, "findings": 2,
                           "by_severity": {"major": 1}}])

    def test_markdown_and_read_only(self):
        before = _tree(self.rec)
        md, js = os.path.join(self.tmp, "s.md"), os.path.join(self.tmp, "s.json")
        out = io.StringIO()
        rc = cli.main(["stages", "simulate", "--records", self.rec, "--repo", REPO, "--md", md, "--json", js],
                      environ={"HOME": self.tmp}, out=out)
        self.assertEqual(rc, 0, out.getvalue())
        self.assertEqual(_tree(self.rec), before)
        self.assertIn("4 Issue(s), 3 with a dropped step", out.getvalue())
        with open(md, encoding="utf-8") as f:
            text = f.read()
        self.assertIn("| review-design-size | acme/app | #1 | review-design | 1/2 | major 1 |", text)
        self.assertIn("| acme/app | #3 | safety-net | tests-only-existing-tests |", text)
        with open(js, encoding="utf-8") as f:
            self.assertEqual(json.load(f)["format"], stagesim.FORMAT)

    def test_output_under_the_records_is_refused(self):
        out = io.StringIO()
        rc = cli.main(["stages", "simulate", "--records", self.rec, "--md", os.path.join(self.rec, "x.md")],
                      environ={"HOME": self.tmp}, out=out)
        self.assertEqual(rc, cli.EXIT_REFUSED)
        self.assertFalse(os.path.exists(os.path.join(self.rec, "x.md")))

    def test_missing_records_refused(self):
        out = io.StringIO()
        rc = cli.main(["stages", "simulate", "--records", os.path.join(self.tmp, "none")], environ={"HOME": self.tmp},
                      out=out)
        self.assertEqual(rc, cli.EXIT_REFUSED)


if __name__ == "__main__":
    unittest.main()
