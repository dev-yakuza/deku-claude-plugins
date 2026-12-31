"""1.2.0 EV2·EV3 — the repository's summary ledger records/<o>/<r>/digest.jsonl (readiness/v110/evolve-monitoring.md
§4.1, §4.2, §5).

EV2: the issue line of a finished / stopped run (one per stop), state.procedure's template, a failing ledger that
changes nothing, two processes appending together, prune, and that `records prune` / `records stale` leave it alone.
EV3: `engine.py records digest` (--since, --issue, --kind, --json with the incidents), --backfill from earlier
engines' records (the vw2 / vw3 #1938 fixtures), --prune-older-than.
"""

import io
import json
import multiprocessing
import os
import shutil
import tempfile
import time
import unittest
from unittest import mock

from gxengine import cli, digest, driver, paths as pathsmod, retention, schema, store, triage
from tests import c_world as W
from tests import s3_world as S


def ledger(w):
    lines, broken = digest.read(os.path.realpath(w.engine_home), W.REPO)
    return lines, broken


class IssueLines(S.Stage3):
    def test_a_finished_run_leaves_one_issue_line_with_its_template(self):
        self.ok(self.run3(self.leader()))
        st = self.state()
        self.assertEqual((st["procedure"]["template"], st["procedure"]["new_template_candidate"]), ("feature", False))
        self.assertTrue(st["procedure"]["template_version"])
        lines, broken = ledger(self.w)
        self.assertEqual((len(lines), broken), (1, 0))
        line = lines[0]
        schema.validate(line, "digest-line")
        self.assertEqual((line["kind"], line["issue"], line["outcome"], line["template"]), ("issue", W.ISSUE, "done", "feature"))
        self.assertEqual(line["key"], f"done@{st['last_head']}")
        self.assertEqual([s["id"] for s in line["steps"]], [s["id"] for s in st["steps"]])
        self.assertIn("plan-gate", [c["situation"] for c in line["leader"]])
        self.assertTrue(line["roles"])
        self.assertIsNone(line["stop"])
        self.assertAlmostEqual(line["cost"]["role"] + line["cost"]["leader"], line["cost"]["total"], places=6)
        # the same run again (nothing new to do) is the same key — still one line
        self.ok(self.run3(self.leader()))
        self.assertEqual(len(ledger(self.w)[0]), 1)

    def test_a_stop_is_one_line_however_often_it_is_reported(self):
        ld = self.leader({"plan-gate": [S.LA("escalate", recommendation={"answer": "escalate", "step": None, "note": ""})]})
        self.assertEqual(self.run3(ld), driver.EXIT_NEEDS_HUMAN)
        stop = self.state()["stop"]
        self.assertEqual(self.run3(self.leader()), driver.EXIT_NEEDS_HUMAN)       # the same stop, shown again
        lines, _ = ledger(self.w)
        self.assertEqual(len(lines), 1)
        line = lines[0]
        self.assertEqual((line["outcome"], line["key"]), ("needs_human", f"needs_human@{stop['at']}"))
        self.assertEqual((line["stop"]["reason"], line["stop"]["step"]), (stop["reason"], stop["step"]))
        self.assertIsNone(line["template"])                                         # no plan yet: start procedure

    def test_a_human_answer_then_the_end_is_a_second_line_carrying_the_answer(self):
        ld = self.leader({"plan-gate": [S.LA("escalate", recommendation={"answer": "escalate", "step": None, "note": ""})]})
        self.assertEqual(self.run3(ld), driver.EXIT_NEEDS_HUMAN)
        self.ok(self.run3(self.leader(), answer={"answer": "plan", "template": "feature", "reason": "other", "note": ""}))
        lines, _ = ledger(self.w)
        self.assertEqual([l["outcome"] for l in lines], ["needs_human", "done"])
        self.assertEqual([(a["answer"], a["stop_reason"]) for a in lines[1]["human_answers"]], [("plan", "plan-gate")])
        self.assertEqual(lines[1]["template"], "feature")

    def test_a_failing_ledger_changes_neither_the_result_nor_the_exit(self):
        with mock.patch.object(digest, "record_issue", side_effect=OSError("disk full")):
            self.ok(self.run3(self.leader()))
        self.assertIn("digest line not recorded: OSError: disk full", self.w.out.getvalue())
        self.assertEqual(ledger(self.w), ([], 0))
        self.assertTrue(all(s["status"] == "done" for s in self.state()["steps"]))

    def ok(self, rc):
        self.assertEqual(rc, driver.EXIT_OK, self.w.out.getvalue()[-2000:])


class Refused(unittest.TestCase):
    def test_a_refused_or_locked_run_writes_no_line(self):
        with tempfile.TemporaryDirectory() as tmp:
            w = W.World(tmp)
            rc = w.run(W.units(w), answer={"answer": "rerun"})                       # no state to resume
            self.assertEqual(rc, driver.EXIT_REFUSED)
            self.assertEqual(digest.read(os.path.realpath(w.engine_home), W.REPO), ([], 0))


def _append_many(home, start, n):
    for i in range(start, start + n):
        digest.append(home, "acme/app", digest.rollback_line("acme/app", 1, digest.REVERTED, revert_pr=i))


class Ledger(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.home = os.path.join(os.path.realpath(self._tmp.name), "gld")

    def tearDown(self):
        self._tmp.cleanup()

    def test_two_processes_appending_together_break_no_line(self):
        ctx = multiprocessing.get_context("fork")
        ps = [ctx.Process(target=_append_many, args=(self.home, 1 + k * 1000, 60)) for k in range(2)]
        for p in ps:
            p.start()
        for p in ps:
            p.join(60)
            self.assertEqual(p.exitcode, 0)
        lines, broken = digest.read(self.home, "acme/app")
        self.assertEqual((len(lines), broken), (120, 0))
        self.assertEqual(len({l["key"] for l in lines}), 120)

    def test_the_same_key_twice_is_written_once(self):
        line = digest.rollback_line("acme/app", 7, digest.ROLLED_BACK, archived="7.rolled-back-x", pr=3)
        self.assertTrue(digest.append(self.home, "acme/app", line))
        self.assertFalse(digest.append(self.home, "acme/app", dict(line, at="2030-01-01T00:00:00Z")))
        self.assertEqual(len(digest.read(self.home, "acme/app")[0]), 1)

    def test_a_line_of_another_repository_or_a_bad_line_is_refused(self):
        line = digest.rollback_line("other/x", 7, digest.ROLLED_BACK, archived="7.rolled-back-x")
        with self.assertRaises(ValueError):
            digest.append(self.home, "acme/app", line)
        with self.assertRaises(schema.ValidationError):
            digest.append(self.home, "acme/app", dict(line, repo="acme/app", note="free text"))

    def test_a_broken_line_is_counted_never_guessed(self):
        _append_many(self.home, 1, 2)
        with open(pathsmod.digest_file(self.home, "acme/app"), "a", encoding="utf-8") as f:
            f.write("{not json\n" + json.dumps({"format": 1, "kind": "issue"}) + "\n")
        lines, broken = digest.read(self.home, "acme/app")
        self.assertEqual((len(lines), broken), (2, 2))

    def test_prune_removes_old_lines_only_when_applied(self):
        now = time.time()
        for i, age in enumerate((400, 10)):
            digest.append(self.home, "acme/app", digest.rollback_line("acme/app", 1, digest.REVERTED, revert_pr=i + 1,
                                                                      now=now - age * 86400))
        got = digest.prune(self.home, "acme/app", 365, now=now)
        self.assertEqual((got["removed"], got["kept"], got["applied"]), (1, 1, False))
        self.assertEqual(len(digest.read(self.home, "acme/app")[0]), 2)
        digest.prune(self.home, "acme/app", 365, apply=True, now=now)
        self.assertEqual([l["revert_pr"] for l in digest.read(self.home, "acme/app")[0]], [2])
        with self.assertRaises(ValueError):
            digest.prune(self.home, "acme/app", 0)

    def test_records_prune_and_stale_leave_the_ledger(self):
        _append_many(self.home, 1, 1)
        p = pathsmod.EnginePaths(self.home, "acme/app", 5)
        os.makedirs(p.issue_dir)
        with open(p.log, "w", encoding="utf-8") as f:
            f.write("")
        old = time.time() - 400 * 86400
        os.utime(p.log, (old, old))
        rows = retention.stale(self.home)["items"]
        self.assertEqual([(r["repo"], r["issue"]) for r in rows], [("acme/app", 5)])
        retention.remove_stale(self.home, ["acme/app#5"])
        self.assertFalse(os.path.exists(p.issue_dir))
        self.assertEqual(len(digest.read(self.home, "acme/app")[0]), 1)


class Lines(unittest.TestCase):
    def test_an_earlier_engines_state_has_no_template_unless_the_worktree_says_so(self):
        st = {"issue": 9, "steps": [{"id": "plan-gate", "status": "done", "latest_attempt": 1}],
              "procedure": {"path": "docs/specs/9/procedure.yaml", "commit": None}, "last_head": "a" * 40}
        self.assertEqual(digest._template(st), (None, None, None))
        proc = {"origin": {"template": "bug", "version": "3", "start": "1"}, "new_template_candidate": True}
        self.assertEqual(digest._template(st, proc), ("bug", "3", True))
        self.assertEqual(digest._template(st, {"origin": {"template": "start"}}), (None, None, None))

    def test_outcomes(self):
        done = [{"id": "a", "status": "done"}, {"id": "b", "status": "skipped"}]
        self.assertEqual(digest.outcome_of({"steps": done}), "done")
        self.assertEqual(digest.outcome_of({"steps": done, "closed": {"reason": "completed"}}), "closed-as-decided")
        self.assertEqual(digest.outcome_of({"steps": done, "stop": {"status": "needs_leader"}}), "stopped")
        self.assertEqual(digest.outcome_of({"steps": done, "stop": {"status": "needs_human"}}), "needs_human")
        self.assertEqual(digest.outcome_of({"steps": done, "stop": {"status": "needs_human", "reason": "prerequisite-wait"}}),
                         "stopped", "1.5.7 P5: a prerequisite wait asks nobody")
        self.assertIsNone(digest.outcome_of({"steps": [{"id": "a", "status": "pending"}]}))

    def test_the_triage_line_counts_the_decisions(self):
        rec = {"repo": "acme/app", "meeting": 2, "trigger": "manual", "dry_run": True, "held": True, "failure": None,
               "candidates": [5, 6, 7], "decisions": [{"id": 5, "decision": "backlog"}, {"id": 6, "decision": "backlog"},
                                                      {"id": 7, "decision": "close"}],
               "applied": [{}, {}, {}], "cost_usd": 1.5}
        line = digest.triage_line(rec)
        schema.validate(line, "digest-line")
        self.assertEqual((line["key"], line["candidates"], line["decisions"], line["applied"]),
                         ("meeting@2", 3, {"backlog": 2, "close": 1}, 3))
        failed = digest.triage_line(dict(rec, held=False, failure={"code": "canary", "detail": "x"}, decisions=None,
                                         applied=[]))
        self.assertEqual((failed["failure"], failed["decisions"]), ("canary", {}))

    def test_a_triage_meeting_that_cannot_write_its_line_still_ends(self):
        said = []
        with mock.patch.object(digest, "append", side_effect=OSError("disk full")):
            triage._digest(mock.Mock(engine_home="/nowhere", repo="acme/app"),
                           {"repo": "acme/app", "meeting": 1, "candidates": []}, said.append)
        self.assertIn("digest line not recorded", said[0])


FIX = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fixtures", "incidents")
APP = "owner/app_a"


class Cli(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = os.path.realpath(self._tmp.name)
        self.home = os.path.join(self.tmp, "gld")
        os.makedirs(self.home)
        self.environ = {"HOME": self.tmp, "GLD_ENGINE_HOME": self.home, "PATH": os.environ.get("PATH", "/usr/bin:/bin")}

    def tearDown(self):
        self._tmp.cleanup()

    def put(self, name, issue):
        """The fixture (an Issue #1938 record) as Issue `issue`: every record's `issue` field follows the folder."""
        paths = pathsmod.EnginePaths(self.home, APP, issue)
        shutil.copytree(os.path.join(FIX, name), paths.issue_dir)
        for d, _, names in os.walk(paths.issue_dir):
            for n in names:
                if n.endswith((".json", ".jsonl")):
                    p = os.path.join(d, n)
                    with open(p, encoding="utf-8") as f:
                        text = f.read()
                    with open(p, "w", encoding="utf-8") as f:
                        f.write(text.replace('"issue": 1938', f'"issue": {issue}').replace('"issue":1938', f'"issue":{issue}'))
        return paths, store.load_state(paths)

    def run_cli(self, *argv):
        out = io.StringIO()
        rc = cli.main(list(argv), environ=self.environ, out=out)
        return rc, out.getvalue()

    def test_backfill_writes_one_line_per_stopped_state_once(self):
        _, s1 = self.put("vw2_1938", 1938)
        _, s2 = self.put("vw3_1938", 1939)
        os.makedirs(pathsmod.EnginePaths(self.home, APP, 1940).issue_dir)          # a folder without state.json
        rc, text = self.run_cli("records", "digest", "--repo", APP, "--backfill", "--json")
        self.assertEqual(rc, 0, text)
        rep = json.loads(text)
        self.assertEqual((rep["added"], rep["present"]), ([1938, 1939], []))
        self.assertEqual(rep["skipped"], [{"issue": 1940, "why": "no state.json"}])
        lines, broken = digest.read(self.home, APP)
        self.assertEqual((len(lines), broken), (2, 0))
        by = {l["issue"]: l for l in lines}
        self.assertEqual(by[1938]["at"], s1["updated_at"])                          # the state's time, not now
        self.assertEqual((by[1938]["outcome"], by[1938]["stop"]["reason"]), ("needs_human", s1["stop"]["reason"]))
        self.assertEqual(by[1938]["sprint"], 1979)
        self.assertIsNone(by[1938]["template"])                                     # no worktree, earlier engine
        total, _ = __import__("gxengine.budget", fromlist=["x"]).issue_cost(pathsmod.EnginePaths(self.home, APP, 1938), s1)
        self.assertAlmostEqual(by[1938]["cost"]["total"], total, places=6)          # = the facts' sum
        rc, text = self.run_cli("records", "digest", "--repo", APP, "--backfill")
        self.assertIn("added 0, already there 2, skipped 1", text)
        self.assertEqual(len(digest.read(self.home, APP)[0]), 2)

    def test_read_filters_and_the_text_summary(self):
        self.put("vw2_1938", 1938)
        self.put("vw3_1938", 1939)
        self.run_cli("records", "digest", "--repo", APP, "--backfill")
        digest.append(self.home, APP, digest.rollback_line(APP, 1939, digest.ROLLED_BACK, archived="1939.rolled-back-x"))
        rc, text = self.run_cli("records", "digest", "--repo", APP, "--json", "--issue", "1939")
        got = json.loads(text)
        self.assertEqual(sorted(l["kind"] for l in got["lines"]), ["issue", "rollback"])
        self.assertEqual(got["summary"]["rollback"], {"rolled_back": 1, "reverted": 0})
        self.assertEqual(got["incidents"], [])
        rc, text = self.run_cli("records", "digest", "--repo", APP, "--json", "--kind", "rollback")
        self.assertEqual([l["issue"] for l in json.loads(text)["lines"]], [1939])
        rc, text = self.run_cli("records", "digest", "--repo", APP, "--since", "2000-01-01")
        self.assertEqual(rc, 0)
        self.assertIn(f"digest {APP} since 2000-01-01: 2 Issue(s), 2 line(s)", text)
        self.assertIn("outcome: needs_human 2", text)
        self.assertIn("rollback: 1 rolled back", text)
        before = time.time()
        rc, text = self.run_cli("records", "digest", "--repo", APP)                 # default: the last 30 days
        # 1.5.6 B: the day of the clock before or after the call (a run across UTC midnight — 09:00 JST — has two)
        days = {time.strftime('%Y-%m-%d', time.gmtime(t - 30 * 86400)) for t in (before, time.time())}
        self.assertTrue(any(f"since {d}:" in text for d in days), (days, text))
        rc, text = self.run_cli("records", "digest", "--repo", APP, "--since", "2999-01-01")
        self.assertIn("0 Issue(s), 0 line(s)", text)
        rc, text = self.run_cli("records", "digest", "--repo", APP, "--since", "yesterday")
        self.assertEqual(rc, 4)

    def test_prune_and_refusals(self):
        self.put("vw2_1938", 1938)
        self.run_cli("records", "digest", "--repo", APP, "--backfill")
        rc, text = self.run_cli("records", "digest", "--repo", APP, "--prune-older-than", "1")
        self.assertIn("would remove 1 line(s) older than 1 days, kept 0", text)
        rc, text = self.run_cli("records", "digest", "--repo", APP, "--prune-older-than", "1", "--apply", "--json")
        self.assertEqual(json.loads(text)["removed"], 1)
        self.assertEqual(digest.read(self.home, APP), ([], 0))
        for argv in (("--apply",), ("--backfill", "--prune-older-than", "3"), ("--prune-older-than", "0")):
            with self.subTest(argv=argv):
                rc, text = self.run_cli("records", "digest", "--repo", APP, *argv)
                self.assertEqual(rc, 4, text)
                self.assertIn("refused", text)

    def test_an_empty_ledger_reads_as_nothing(self):
        rc, text = self.run_cli("records", "digest", "--repo", APP, "--json")
        self.assertEqual((rc, json.loads(text)["lines"]), (0, []))
        self.assertFalse(os.path.exists(pathsmod.digest_file(self.home, APP)))      # reading writes nothing


class HumanRuns(unittest.TestCase):
    """1.5.0: summary.issues.human_runs — each Issue's latest line (the line counts its whole log), summed."""

    def test_sum_of_the_latest_lines(self):
        def line(issue, **more):
            return {"kind": digest.KIND_ISSUE, "issue": issue, "outcome": "done", "cost": {}, **more}
        lines = [line(1, human_runs=1), line(1, human_runs=2), line(2, human_runs=3), line(3)]   # #3: of before E2
        self.assertEqual(digest.summary(lines)["issues"]["human_runs"], 5)
        self.assertEqual(digest.summary(lines)["issues"]["automated"], 0)
        self.assertEqual(digest.summary([])["issues"]["human_runs"], 0)


class LocalSeat(unittest.TestCase):
    """1.5.11 R2: summary.issues.local — the latest issue line's `local` (localprovider.seat_summary) of each Issue,
    summed; no key when no line has one (the summary of before)."""

    def test_sum_of_the_latest_lines(self):
        def local(answered, fallbacks, usd):
            return {"tried": answered + fallbacks, "answered": answered, "fallbacks": fallbacks, "skipped": 0,
                    "fallback_codes": {"check-failed": fallbacks} if fallbacks else {}, "skip_codes": {},
                    "seconds": 60.0, "fallback_usd": usd, "steps": ["test-cases"]}

        def line(issue, **more):
            return {"kind": digest.KIND_ISSUE, "issue": issue, "outcome": "done", "cost": {}, **more}
        lines = [line(1, local=local(0, 1, 0.5)), line(1, local=local(1, 1, 0.5)), line(2, local=local(0, 1, 1.25)),
                 line(3)]
        got = digest.summary(lines)["issues"]["local"]
        self.assertEqual((got["issues"], got["tried"], got["answered"], got["fallbacks"], got["fallback_codes"],
                          got["fallback_usd"], got["seconds"]), (2, 3, 1, 2, {"check-failed": 2}, 1.75, 120.0))
        self.assertNotIn("local", digest.summary([line(3)])["issues"])
        self.assertNotIn("local", digest.summary([])["issues"])


class HumanAnswersAreThePersons(unittest.TestCase):
    """1.5.8 D (ops/v158-a-report.md, a defect seen by the way): an issue line's human_answers held every
    test-change-allowed log line — the leader's allowances too (14 of the records) and a person's allowance a second
    time beside their answer. The rule now: a person's answer = an answer line with who human; a test-change-allowed
    line rides on an answer line of the same seat (driver.apply_answer) and is none. A line written before is read
    through digest.human_answers_of."""

    LOG = [
        {"event": "answer", "who": "leader", "ts": "t1", "code": "blocked", "step": "implement",
         "data": {"answer": "rerun", "target": "implement"}},
        {"event": "test-change-allowed", "who": "leader", "ts": "t1", "step": "implement",
         "data": {"paths": ["test/a_test.dart"]}},
        {"event": "answer", "who": "human", "ts": "t2", "code": "blocked", "step": "implement",
         "data": {"answer": "rerun", "target": "implement"}},
        {"event": "test-change-allowed", "who": "human", "ts": "t2", "step": "implement",
         "data": {"paths": ["test/b_test.dart"]}},
        {"event": "answer", "who": "sprint", "ts": "t3", "code": "infra-stop", "data": {"answer": "rerun"}},
        {"event": "answer", "who": "human", "ts": "t4", "code": "on-fail-exceeded", "step": "review-tests",
         "data": {"dismiss": "review-tests"}},
    ]

    def test_only_a_person_s_answer_lines(self):
        self.assertEqual([(a["answer"], a["at"]) for a in digest._human_answers(self.LOG)],
                         [("rerun", "t2"), ("dismiss", "t4")])

    def test_a_leader_s_allowance_alone_is_no_human_answer(self):
        self.assertEqual(digest._human_answers(self.LOG[:2]), [])

    def test_a_line_of_before_is_read_without_its_allowance_entries(self):
        def a(answer, at):
            return {"answer": answer, "step": "implement", "stop_reason": None, "at": at}
        old = {"kind": digest.KIND_ISSUE, "issue": 1, "outcome": "done", "pr": 3, "cost": {},
               "human_answers": [a(digest.LEGACY_ALLOWANCE, "t1")]}                      # a leader's allowance
        both = dict(old, issue=2, human_answers=[a("rerun", "t2"), a(digest.LEGACY_ALLOWANCE, "t2")])
        self.assertEqual(digest.human_answers_of(old), [])
        self.assertEqual([x["answer"] for x in digest.human_answers_of(both)], ["rerun"])
        self.assertEqual(digest.human_answers_of({"kind": digest.KIND_ISSUE}), [])
        self.assertEqual(digest.summary([old, both])["issues"]["automated"], 1)         # #1 was automated


class Overrides(unittest.TestCase):
    """1.4.0 P9: the line's `ov` — the first 12 of the contract overrides' manifest blob; none without one."""

    def test_ov(self):
        rec = {"switch": True, "commit": "c" * 40, "manifest_blob": "ab12cd34ef56" + "0" * 28, "applied": ["ov-1", "ov-2"],
               "skipped": [{"id": "ov-3", "reason": "unknown-target"}], "plugin_version": "1.4.0", "stale": ["ov-2"]}
        self.assertEqual(digest._overrides({"overrides": rec}), {"ov": "ab12cd34ef56"})
        self.assertEqual(digest._overrides({"overrides": dict(rec, manifest_blob=None)}), {})
        self.assertEqual(digest._overrides({}), {})
        props = schema.load_schema("digest-line")["$defs"]
        self.assertTrue(any("ov" in (d.get("properties") or {}) for d in props.values()))


if __name__ == "__main__":
    unittest.main()
