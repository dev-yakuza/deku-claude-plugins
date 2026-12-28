"""1.2.0 EV5 — commands/atoms/scan_engine.py turns the engine's digest into evolve signals (readiness/v110/
evolve-monitoring.md §4.4; QE1: an incident's line is not a harness signal).

The table runs on lines that pass the real digest-line schema (appended through `digest.append`), and the script is run
as evolve runs it — one `python3 scan_engine.py --repo O/R`, which calls the real `engine.py records digest --json` —
so a renamed digest field or CLI flag shows here. The documents that quote it are checked at the end.
"""

import copy
import importlib.util
import json
import os
import subprocess
import sys
import tempfile
import unittest

from gxengine import digest

ENGINE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SKILL = os.path.dirname(ENGINE)
SCRIPT = os.path.join(SKILL, "commands", "atoms", "scan_engine.py")
EXAMPLE = os.path.join(os.path.dirname(__file__), "fixtures", "contracts", "digest-line.example.json")
REPO = "acme/app"

_spec = importlib.util.spec_from_file_location("scan_engine", SCRIPT)
SE = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(SE)


def base():
    with open(EXAMPLE, encoding="utf-8") as f:
        return json.load(f)


def issue_line(issue, at, **kw):
    l = base()
    l.update(issue=issue, at=at, key=kw.pop("key", f"x@{at}"), leader=[], human_answers=[])
    for s in l["steps"]:
        s["returns"] = 0
    l.update(kw)
    return l


def answer(a, step, at, reason="blocked"):
    return {"answer": a, "step": step, "stop_reason": reason, "at": at}


class Table(unittest.TestCase):
    def kinds(self, lines):
        sig, tiering, excluded = SE.signals_of(lines)
        return {(s["issue"], s["stage"], s["kind"]): s["count"] for s in sig}, tiering, excluded

    def test_each_source_maps_to_its_kind(self):
        l1 = issue_line(1, "2026-11-20T00:00:00Z", human_answers=[answer("rerun", "implement", "2026-11-19T00:00:00Z"),
                                                                    answer("plan", None, "2026-11-19T01:00:00Z")],
                        leader=[{"situation": "blocked", "step": "implement", "answer": "escalate",
                                 "reason": "unclear-scope", "failed": False},
                                {"situation": "plan-gate", "step": None, "answer": "plan", "reason": None,
                                 "failed": False}],
                        stop={"status": "needs_human", "reason": "base-red", "step": "verify", "detail": None,
                              "escalate_reason": None, "leader_failed": None},
                        roles=[{"role": "developer", "attempts": 3, "model_raises": 1}])
        l1["steps"][0]["returns"] = 2
        got, tiering, excluded = self.kinds([l1])
        self.assertEqual(got, {(1, "implement", "correction"): 1, (1, "implement", "escalation"): 1,
                               (1, "verify", "friction"): 1, (1, "analyze", "loopback"): 1})
        self.assertEqual(tiering, [{"issue": 1, "role": "developer", "model_raises": 1, "at": "2026-11-20T00:00:00Z"}])
        self.assertEqual(excluded, {"incident_lines": 0, "incidents": []})

    def test_a_run_s_repeated_history_counts_once(self):
        a = answer("replan", "design", "2026-11-19T00:00:00Z")
        esc = {"situation": "blocked", "step": "design", "answer": "escalate", "reason": "r", "failed": False}
        l1 = issue_line(2, "2026-11-19T00:00:01Z", human_answers=[a], leader=[esc])
        l2 = issue_line(2, "2026-11-20T00:00:00Z", human_answers=[a, answer("replan", "design", "2026-11-20T00:00:00Z")],
                        leader=[esc, dict(esc)])
        l1["steps"][0]["returns"], l2["steps"][0]["returns"] = 2, 3
        got, _, _ = self.kinds([l1, l2])
        self.assertEqual(got, {(2, "design", "correction"): 2, (2, "design", "escalation"): 2,
                               (2, "analyze", "loopback"): 1})
        sig, _, _ = SE.signals_of([l1, l2])
        loop = [s for s in sig if s["kind"] == "loopback"][0]
        self.assertEqual(loop["summary"], "step analyze sent back 3 times")

    def test_an_incident_line_is_excluded_and_rollback_is_a_surprise_correction(self):
        bad = issue_line(3, "2026-11-20T00:00:00Z", incident="engine-error-abc",
                         human_answers=[answer("rerun", "implement", "2026-11-20T00:00:00Z")])
        rb = {"format": 1, "kind": "rollback", "key": "rolled-back@3.r", "repo": REPO, "issue": 3,
              "at": "2026-11-21T00:00:00Z", "action": "rolled-back", "archived": "3.r", "pr": None, "revert_pr": None}
        tri = {"kind": "triage", "issue": None, "at": "2026-11-21T00:00:00Z"}
        sig, _, excluded = SE.signals_of([bad, rb, tri])
        self.assertEqual(excluded, {"incident_lines": 1, "incidents": ["engine-error-abc"]})
        self.assertEqual([(s["kind"], s["issue"], s["stage"], s["surprise"]) for s in sig],
                         [("correction", 3, None, True)])

    def test_after_a_rollback_the_next_run_counts_again(self):
        esc = {"situation": "blocked", "step": "implement", "answer": "escalate", "reason": "r", "failed": False}
        rb = {"kind": "rollback", "issue": 4, "at": "2026-11-21T00:00:00Z", "action": "reverted", "revert_pr": 80}
        got, _, _ = self.kinds([issue_line(4, "2026-11-20T00:00:00Z", leader=[esc]), rb,
                                issue_line(4, "2026-11-22T00:00:00Z", leader=[esc])])
        self.assertEqual(got[(4, "implement", "escalation")], 2)

    def test_counts_are_of_merged_signals(self):
        sig, _, _ = SE.signals_of([issue_line(5, "2026-11-20T00:00:00Z",
                                              human_answers=[answer("rerun", "a", "t1"), answer("rerun", "a", "t2"),
                                                             answer("close-as-decided", None, "t3", "plan-gate")])])
        self.assertEqual(SE.counts_of(sig), {"correction": 2, "escalation": 0, "loopback": 0, "friction": 0})


    def test_an_allowance_entry_of_a_line_before_1_5_8_is_no_correction(self):
        """1.5.8 D: the ledger held every test-change-allowed line as an allow-test-change answer — the leader's
        allowances too; a person's allowance rides on their own answer, which is the correction."""
        sig, _, _ = SE.signals_of([issue_line(6, "2026-11-20T00:00:00Z",
                                              human_answers=[answer("allow-test-change", "implement", "t1")]),
                                   issue_line(7, "2026-11-20T00:00:00Z",
                                              human_answers=[answer("rerun", "implement", "t2"),
                                                             answer("allow-test-change", "implement", "t2")])])
        self.assertEqual(SE.counts_of(sig)["correction"], 1)
        self.assertEqual([s["issue"] for s in sig if s["kind"] == "correction"], [7])


class RealEngine(unittest.TestCase):
    """The script as evolve runs it: one python3 call, the real engine underneath."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.home = os.path.realpath(self._tmp.name)
        self.env = {"HOME": self.home, "GLD_ENGINE_HOME": self.home, "PATH": os.environ.get("PATH", "/usr/bin:/bin")}

    def tearDown(self):
        self._tmp.cleanup()

    def run_script(self, *argv):
        p = subprocess.run([sys.executable, "-I", "-B", SCRIPT, *argv], capture_output=True, text=True, env=self.env,
                           timeout=120)
        head, _, body = p.stdout.partition("\n")
        self.assertEqual(head, ">>> RESULT <<<", p.stdout + p.stderr)
        return p.returncode, json.loads(body)

    def test_an_empty_ledger_is_empty_not_degraded(self):
        rc, out = self.run_script("--repo", REPO)
        self.assertEqual((rc, out["status"], out["degraded"], out["signals"]), (0, "empty", False, []))

    def test_lines_through_the_real_digest(self):
        l = issue_line(42, "2026-11-20T03:04:06Z", human_answers=[answer("rerun", "implement", "2026-11-20T03:00:00Z")],
                       leader=copy.deepcopy(base()["leader"]))
        self.assertTrue(digest.append(self.home, REPO, l))
        self.assertTrue(digest.append(self.home, REPO, digest.rollback_line(REPO, 42, digest.REVERTED, pr=77,
                                                                            revert_pr=80)))
        rc, out = self.run_script("--repo", REPO)
        self.assertEqual((rc, out["status"], out["lines"]), (0, "present", 2))
        self.assertEqual(out["counts"], {"correction": 2, "escalation": 1, "loopback": 0, "friction": 0})
        self.assertEqual({(s["kind"], s["stage"]) for s in out["signals"]},
                         {("correction", "implement"), ("escalation", None), ("correction", None)})
        self.assertEqual(out["summary"]["rollback"]["reverted"], 1)
        rc, out = self.run_script("--repo", REPO, "--since", "2099-01-01")
        self.assertEqual((rc, out["status"]), (0, "empty"))

    def test_bad_arguments_and_a_failing_engine_degrade(self):
        rc, out = self.run_script("--repo", "not a repo")
        self.assertEqual((rc, out["status"], out["degraded"]), (2, "degraded", True))
        self.env["GLD_ENGINE_HOME"] = "relative/home"            # the engine refuses a relative home
        rc, out = self.run_script("--repo", REPO)
        self.assertEqual((rc, out["status"]), (2, "degraded"))
        self.assertIn("records digest exit", out["reason"])


class Documents(unittest.TestCase):
    """_signals · _data_sufficiency · review · monitoring quote the script's call and its field names; evolve reads it
    through `engine.py evolve signals` (1.2.0 E4)."""

    def read(self, *rel):
        with open(os.path.join(SKILL, "commands", *rel), encoding="utf-8") as f:
            return f.read()

    def test_the_call_and_the_fields(self):
        call = "python3 <<SKILL_DIR>>/commands/atoms/scan_engine.py --repo <owner>/<repo>"
        for rel in (("atoms", "_signals.md"), ("review.md",)):
            self.assertIn(call, self.read(*rel), rel)
        # 1.2.0 E4: evolve reads the same table through `engine.py evolve signals` (its digest source)
        evolve = self.read("evolve.md")
        self.assertNotIn(call, evolve)
        self.assertIn("python3 -I <<SKILL_DIR>>/engine/engine.py evolve signals --repo <owner>/<repo>", evolve)
        sig = self.read("atoms", "_signals.md")
        for word in ("`correction`", "`escalation`", "`loopback`", "`friction`", "`tiering`", "`excluded`",
                     "`counts`", "(issue, stage, kind)"):
            self.assertIn(word, sig)
        ds = self.read("atoms", "_data_sufficiency.md")
        self.assertIn("engine<f>", ds)
        self.assertIn("N = a + b + c + e + f", ds)

    def test_monitoring_quotes_the_engine_cli_and_its_fields(self):
        """EV6: every engine call monitoring.md makes is a read command that answers with the fields it names."""
        doc = self.read("monitoring.md")
        calls = ("engine.py records digest --repo <owner>/<repo> --json --since <30 days ago>",
                 "engine.py records digest --repo <owner>/<repo> --kind issue --json",
                 "engine.py status --repo <owner>/<repo> --issue <N> --json",
                 "engine.py incidents list --json", "engine.py records stale --json",
                 "engine.py sprint status --repo <owner>/<repo> --tracker <T> --json")
        for c in calls:
            self.assertIn(c, doc)
        for field in ("summary.issues.count", "summary.issues.by_outcome", "summary.issues.stop_reasons",
                      "summary.issues.cost", "summary.triage.cost_usd", "summary.triage.meetings",
                      "summary.issues.automated", "summary.rollback"):
            self.assertIn(f"`{field}`", doc)
            node = digest.summary([])
            for part in field.split(".")[1:]:
                node = node[part]                                    # KeyError = a field the engine does not write
        for outcome in ("done", "needs_human", "stopped", "closed-as-decided"):
            self.assertIn(f"`{outcome}`", doc)
            self.assertIn(outcome, (digest.OUTCOME_DONE, digest.OUTCOME_NEEDS_HUMAN, digest.OUTCOME_STOPPED,
                                    digest.OUTCOME_CLOSED))
        self.assertIn("`/gld monitoring` renders this repo's the same way", self.read("sprint", "daily.md"))

    def test_monitoring_s_read_calls_run_and_write_nothing(self):
        import io
        from gxengine import cli
        with tempfile.TemporaryDirectory() as tmp:
            home = os.path.realpath(tmp)
            env = {"HOME": home, "GLD_ENGINE_HOME": home, "PATH": os.environ.get("PATH", "/usr/bin:/bin")}
            outs = {}
            for argv in (["records", "digest", "--repo", REPO, "--json", "--since", "2026-11-01"],
                         ["records", "digest", "--repo", REPO, "--kind", "issue", "--json"],
                         ["incidents", "list", "--json"], ["records", "stale", "--json"]):
                out = io.StringIO()
                self.assertEqual(cli.main(argv, environ=env, out=out), 0, argv)
                outs[" ".join(argv[:2])] = json.loads(out.getvalue())
            self.assertIn("items", outs["records stale"])
            self.assertEqual(outs["records digest"]["lines"], [])
            left = [os.path.join(r, f) for r, _, fs in os.walk(home) for f in fs]
            self.assertEqual([p for p in left if not p.endswith(".lock")], [])


if __name__ == "__main__":
    unittest.main()
