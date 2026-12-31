"""1.2.0 M1: engine.py metrics (gxengine/measure.py) on the small fake records of tests/fixtures/records/acme/app.

  #10  1.1.13, done: plan-gate and two done-gate stops to the leader, a soft budget, a done-gate rerun, reverify,
       review-design / qa findings, a review-tests block, a canary
  #11  1.1.0, stopped needs_human: a D9 risk-high plan-gate a human answered, a leader escalate, the leader cap,
       an unknown stop code no human answered yet, a broken log line, no cost split
  11.rolled-back-…  counted only · #12 has a lock (running) · #13 an epic parent (skipped) · digest.jsonl: two lines for #10, a stale one for #11
"""

import io
import json
import os
import shutil
import tempfile
import unittest

from gxengine import cli, codes, github, measure

HERE = os.path.dirname(os.path.abspath(__file__))
RECORDS = os.path.join(HERE, "fixtures", "records")
REPO = "acme/app"


def _scan(**kw):
    return measure.scan(RECORDS, repos=[REPO], **kw)[REPO]


def _report(**kw):
    rep = measure.report(measure.scan(RECORDS, repos=[REPO], **kw), records=RECORDS, now=0)
    return rep["repos"][REPO]


class Scan(unittest.TestCase):
    def test_issue_folders_rolled_back_and_running(self):
        r = _scan()
        self.assertEqual(sorted(i["issue"] for i in r["issues"]), [10, 11])
        self.assertEqual(r["rolled_back"], ["11.rolled-back-20261128T120000Z"])
        self.assertEqual(r["running"], [12])
        self.assertEqual(r["skipped"], [{"folder": "13", "why": "an epic parent (epic.json, no state.json)"}])

    def test_window_is_the_start_day(self):
        r = _scan(since="2026-12-01")
        self.assertEqual([i["issue"] for i in r["issues"]], [10])
        self.assertEqual(r["rolled_back"], [])
        self.assertEqual([i["issue"] for i in _scan(until="2026-11-30")["issues"]], [11])

    def test_bad_date_and_missing_records(self):
        with self.assertRaises(measure.MeasureError):
            measure.scan(RECORDS, since="12/01")
        with self.assertRaises(measure.MeasureError):
            measure.scan(os.path.join(RECORDS, "nope"))

    def test_per_issue_values(self):
        by = {i["issue"]: i for i in _scan()["issues"]}
        i10, i11 = by[10], by[11]
        self.assertEqual((i10["outcome"], i11["outcome"]), ("done", "needs_human"))
        self.assertEqual((i10["template"], i11["template"]), ("feature", "bug"))   # #11: procedure-written origin
        self.assertEqual((i10["size"], i11["size"]), ("small", None))
        self.assertEqual(i10["cost"], {"total": 5.0, "role": 4.0, "leader": 1.0, "split": "totals"})
        self.assertEqual(i11["cost"], {"total": 3.0, "role": 2.0, "leader": 1.0, "split": "leader_calls"})
        self.assertEqual(i11["log_bad_lines"], 1)
        self.assertEqual(i10["attempt_duration_s"], 4900.0)
        self.assertIsNone(i11["attempt_duration_s"])                 # no attempt facts.json: 없음, not 0
        self.assertEqual((i10["elapsed_s"], i11["elapsed_s"]), (18000.0, 36000.0))


class Metrics(unittest.TestCase):
    def setUp(self):
        self.r = _report()
        self.all = self.r["groups"]["전체"]

    def test_human_questions(self):
        hq = self.all["human-questions"]
        self.assertEqual(hq["stops"], 4)
        self.assertEqual(hq["by_code"], {"plan-gate": 1, "blocked": 1, "absolute-limit": 1, "mystery-stop": 1})
        self.assertEqual(hq["by_cause"], {"label": 3, "unknown": 1})
        self.assertEqual(hq["human_answers"], 3)
        self.assertEqual(hq["test_change_allowed"], 1)

    def test_a_prerequisite_wait_is_no_human_question(self):
        """1.5.7 P5: a `prerequisite-wait` stop (needs_human, nobody asked) is not counted as a question, and no human
        wait opens at it; the plan gate a person gets after it is."""
        import copy
        issues = copy.deepcopy(_scan()["issues"])
        before = measure.metrics(issues)["human-questions"]["stops"]
        issues[0]["stops"].append({"ts": "2026-12-24T00:00:00Z", "to": measure.NEEDS_HUMAN, "code": "prerequisite-wait",
                                   "step": "plan-gate", "cause": "issue", "class": "machine", "basis": "", "key": ""})
        got = measure.metrics(issues)["human-questions"]
        self.assertEqual(got["stops"], before)
        self.assertNotIn("prerequisite-wait", got["by_code"])
        stop = {"event": codes.LogEvent.STOP.value, "to": measure.NEEDS_HUMAN, "ts": "2026-12-24T00:00:00Z"}
        human = {"event": codes.LogEvent.ANSWER.value, "who": codes.Actor.HUMAN.value, "ts": "2026-12-24T01:00:00Z"}
        self.assertEqual(measure._human_wait([dict(stop, code="prerequisite-wait"), human]), ([], False))
        self.assertEqual(measure._human_wait([dict(stop, code="plan-gate"), human]), ([3600.0], False))

    def test_rule_stops(self):
        rs = self.all["rule-stops"]
        self.assertEqual(rs["stops"], 9)
        self.assertEqual(rs["by_class"], {"gate": 3, "rule-candidate": 3, "tier3-leader-claim": 1, "env": 1,
                                          "unclassified": 1})
        self.assertEqual(rs["by_class_to"]["needs_human"],
                         {"rule-candidate": 2, "tier3-leader-claim": 1, "unclassified": 1})
        # #11's blocked stop to the leader: the line has no cause, its attempt's result.json says blocked_by env
        self.assertEqual(rs["by_class_to"]["needs_leader"], {"gate": 3, "rule-candidate": 1, "env": 1})
        self.assertEqual([(u["code"], u["key"]) for u in rs["unclassified"]],
                         [("mystery-stop", "mystery-stop · unknown-code")])

    def test_cost(self):
        c = self.all["cost"]
        self.assertEqual((c["total"]["median"], c["total"]["q1"], c["total"]["q3"], c["total"]["n"]), (4.0, 3.5, 4.5, 2))
        self.assertEqual(c["role"]["median"], 3.0)
        self.assertEqual(c["leader"]["median"], 1.0)
        self.assertEqual((c["done_total"]["median"], c["done_total"]["n"]), (5.0, 1))
        self.assertEqual(c["split_from_leader_calls"], 1)
        self.assertEqual(c["canary"], {"runs": 1, "cost_usd": 0.05})

    def test_reruns(self):
        rr = self.all["reruns"]
        self.assertEqual(rr["leader_rerun"], {"soft-budget": 1, "done-gate": 1})
        self.assertEqual(rr["back_to"], 3)
        self.assertEqual(rr["back_to_by_cause"], {"soft-budget": 1, "done-gate": 1, "answer": 1})
        self.assertEqual(rr["reverify"], 2)
        self.assertEqual(rr["on_fail_sum"], 3)
        self.assertEqual(rr["done_gate"], {"sessions": 2, "rerun": 1, "ratio": 0.5,
                                           "answers": {"rerun": 1, "approve": 1}})

    def test_time(self):
        t = self.all["time"]
        self.assertEqual(t["human_wait_s"]["sum"], 7200 + 1800 + 3600)
        self.assertEqual(t["human_wait_s"]["n"], 3)
        self.assertEqual(t["human_wait_open"], 1)
        self.assertEqual(t["attempt_duration_s"]["n"], 1)
        self.assertEqual(t["elapsed_s"]["median"], 27000.0)
        self.assertEqual(t["done_elapsed_s"]["median"], 18000.0)

    def test_review_effect(self):
        e = self.all["review-effect"]["findings_to_change"]
        self.assertEqual(e["review-design"], {"findings": 3, "no_file": 1, "no_next": 0, "in_next": 2, "matched": 1,
                                              "ratio": 0.5})
        self.assertEqual(e["qa"], {"findings": 1, "no_file": 0, "no_next": 1, "in_next": 0, "matched": 0,
                                   "ratio": None})
        b = self.all["review-effect"]["block_ratio"]
        self.assertEqual(b["review-tests"], {"pass": 1, "block": 1, "ratio": 0.5})
        self.assertEqual(b["review-design"]["ratio"], 0.0)

    def test_turns_prediction_and_m5(self):
        t = self.all["turns"]
        self.assertEqual((t["all"]["n"], t["all"]["median"]), (8, 5.0))
        self.assertEqual(sorted(t["by_kind"]), ["check", "leader", "role:judge", "role:work"])
        self.assertEqual(self.all["pr-review-fix"], "M5")
        p = self.r["prediction"]
        self.assertEqual([(x["template"], x["size"], x["issues"], x["cost"]["median"]) for x in p],
                         [("feature", "small", 1, 5.0)])

    def test_version_groups(self):
        g = self.r["groups"]
        self.assertEqual((g["<1.1.6"]["issues"], g["≥1.1.6"]["issues"]), (1, 1))
        self.assertEqual(sorted(self.r["by_version"]), ["1.1.0", "1.1.13"])
        self.assertEqual(g["≥1.1.6"]["human-questions"]["stops"], 0)

    def test_empty_values_are_none_not_zero(self):
        empty = measure.metrics([])
        self.assertIsNone(empty["cost"]["total"]["median"])
        self.assertIsNone(empty["reruns"]["done_gate"]["ratio"])
        md = measure.to_markdown({"generated_at": "x", "records": "r", "since": None, "until": None, "window": "w",
                                  "repos": {REPO: {"issues": [], "rolled_back": [], "running": [], "skipped": [],
                                                   "groups": {"전체": empty}, "by_version": {}, "prediction": [],
                                                   "digest_check": measure.digest_check([], ([], 0))}}})
        self.assertIn(f"| {REPO} | 전체 | 0 | 없음 | 없음 |", md)

    def test_the_local_seat_s_fallbacks_are_reruns(self):
        """1.5.11 R2: reruns.local_fallback — Σ the Issues' local seat fallbacks (by code, the Claude cost that took
        over), the tries and the answers; records without a local seat keep the report of before (no key in the facts
        or the metrics, no column, the definition of before)."""
        import copy
        scanned = measure.scan(RECORDS, repos=[REPO])
        self.assertFalse([i for i in scanned[REPO]["issues"] if "local" in i])
        self.assertNotIn("local_fallback", measure.metrics(scanned[REPO]["issues"])["reruns"])
        md = measure.to_markdown(measure.report(copy.deepcopy(scanned), records=RECORDS, now=0))
        self.assertNotIn("로컬 대체", md)
        scanned[REPO]["issues"][0]["local"] = {
            "tried": 2, "answered": 1, "fallbacks": 1, "skipped": 1, "fallback_codes": {"context-overflow": 1},
            "skip_codes": {"lock-busy": 1}, "seconds": 300.0, "fallback_usd": 0.8, "steps": ["test-cases"]}
        lf = measure.metrics(scanned[REPO]["issues"])["reruns"]["local_fallback"]
        self.assertEqual(lf, {"count": 1, "codes": {"context-overflow": 1}, "usd": 0.8, "tried": 2, "answered": 1})
        md = measure.to_markdown(measure.report(scanned, records=RECORDS, now=0))
        self.assertIn("| done-gate rerun | 로컬 대체(코드별) |", md)
        self.assertIn("1/2 (context-overflow 1; $0.80)", md)
        self.assertIn(measure.LOCAL_FALLBACK_DEFINITION, md)
        self.assertEqual(measure._local_fallback(lf), "1/2 (context-overflow 1; $0.80)")
        self.assertEqual(measure._local_fallback({"count": 0, "tried": 0}), measure.NONE)

    def test_digest_is_only_compared(self):
        d = self.r["digest_check"]
        self.assertEqual((d["lines"], d["broken"], d["issues_with_lines"], d["issues_multi_line"]), (3, 1, 2, 1))
        self.assertEqual(d["no_line"], [])
        self.assertEqual(d["cost_mismatch"], [{"issue": 11, "digest_latest": 2.5, "state": 3.0, "digest_lines": 1,
                                               "digest_sum": 2.5}])
        self.assertEqual(d["human_answer_mismatch"], [{"issue": 11, "digest_latest": 4, "log_answer_human": 3,
                                                       "log_test_change_allowed": 1}])
        self.assertEqual(_report(since="2026-12-01")["digest_check"]["lines"], 2)     # #10's lines only
        # #10: two growing lines; the canonical cost is state's, not the lines' sum
        self.assertEqual({p["issue"]: p["cost"]["total"] for p in self.r["per_issue"]}, {10: 5.0, 11: 3.0})


class DigestCheckHumanAnswers(unittest.TestCase):
    """1.5.8 D: a ledger line of before held its test-change-allowed lines as allow-test-change answers; the check
    compares the person's answers (digest.human_answers_of) with the log's answer lines who=human."""

    def test_an_allowance_entry_is_no_mismatch(self):
        issue = dict(_scan()["issues"][0], issue=99, human_answers=1, test_change_allowed=1)
        a = {"answer": "rerun", "step": "implement", "stop_reason": "blocked", "at": "t"}
        line = {"kind": "issue", "issue": 99, "cost": {"total": issue["cost"]["total"]},
                "human_answers": [a, dict(a, answer="allow-test-change")]}
        self.assertEqual(measure.digest_check([issue], ([line], 0))["human_answer_mismatch"], [])
        line["human_answers"] = [dict(a, answer="allow-test-change")]
        self.assertEqual(measure.digest_check([issue], ([line], 0))["human_answer_mismatch"],
                         [{"issue": 99, "digest_latest": 0, "log_answer_human": 1, "log_test_change_allowed": 1}])


class Classify(unittest.TestCase):
    def setUp(self):
        self.t = measure.load_classes()

    def stop(self, code, to="needs_human", note=None, data=None):
        return measure.classify({"code": code, "to": to, "note": note, "data": data}, self.t)[0]

    def test_rows(self):
        self.assertEqual(self.stop("plan-gate", "needs_leader"), "gate")
        self.assertEqual(self.stop("done-gate", "needs_leader"), "gate")
        self.assertEqual(self.stop("secret-detected"), "absolute-line")
        self.assertEqual(self.stop("absolute-limit", note="issue cost $37.47, attempts 53"), "absolute-line")
        self.assertEqual(self.stop("blocked", note="6 leader calls reached the cap 5 (D14) — no leader call; the "
                                                  "blocked stop is a human's"), "rule-candidate")
        self.assertEqual(self.stop("base-red"), "unclassified-base-red")
        self.assertEqual(self.stop("engine-error"), "engine-defect")
        self.assertEqual(self.stop("judge-wrote-outside-outputs"), "machine")
        self.assertEqual(self.stop("on-fail-exceeded", "needs_leader"), "machine")
        self.assertEqual(self.stop("blocked", "needs_leader"), "unclassified")

    def test_d9_narrowings_from_the_same_line(self):
        n = "only escalate is left for the leader — no leader call (D9) Narrowed for the leader: "
        self.assertEqual(measure.narrowings_of(n + "risk-high (plan, rerun, close-as-decided), prerequisite-open "
                                                  "(plan)"),
                         [("risk-high", {"plan", "rerun", "close-as-decided"}), ("prerequisite-open", {"plan"})])
        self.assertEqual(self.stop("plan-gate", note=n + "risk-high (plan, rerun, close-as-decided), "
                                                         "prerequisite-open (plan)"), "rule-candidate")
        # word_app #1619: unattended-no-decision-marker (machine) only repeats what risk-high removes — risk-high decides
        word_app_1619 = n + "risk-high (plan, rerun, close-as-decided), unattended-no-decision-marker (close-as-decided)"
        self.assertEqual(self.stop("plan-gate", note=word_app_1619), "rule-candidate")
        self.assertEqual(measure.classify({"code": "plan-gate", "to": "needs_human", "note": word_app_1619}, self.t)[2],
                         "plan-gate · narrowed:risk-high,unattended-no-decision-marker → risk-high")
        # none alone removes everything, and their classes differ: unclassified
        self.assertEqual(self.stop("plan-gate", note=n + "split-proposed (plan), plan-rerun-used (rerun)"),
                         "unclassified")
        self.assertEqual(self.stop("plan-gate", note=n + "split-proposed (plan), prerequisite-open (plan)"),
                         "rule-candidate")
        self.assertEqual(self.stop("plan-gate", note=n + "made-up (plan)"), "unclassified")
        self.assertEqual(self.stop("plan-gate", note="only escalate is left for the leader — no leader call (D9)"),
                         "unclassified")

    def test_a_d9_note_without_narrowings_from_before_1_0_4_is_an_old_record(self):
        """word_app 1950·2039 (1.0.2), jli 256 (1.0.3): the engine named no narrowings before 1.0.4 (audit C)."""
        line = {"code": "plan-gate", "to": "needs_human", "note": "only escalate is left for the leader — no leader call (D9)"}
        self.assertEqual(measure.classify(line, self.t, {"version": "1.0.2"})[:3:2], ("old-record", "plan-gate · old-d9"))
        self.assertEqual(measure.classify(line, self.t, {"version": "1.0.3"})[0], "old-record")
        self.assertEqual(measure.classify(line, self.t, {"version": "1.0.4"})[0], "unclassified")
        self.assertEqual(measure.classify(line, self.t, {"version": None})[0], "unclassified")
        narrowed = dict(line, note=line["note"] + " Narrowed for the leader: risk-high (plan, rerun, close-as-decided)")
        self.assertEqual(measure.classify(narrowed, self.t, {"version": "1.0.2"})[0], "rule-candidate")

    def test_leader_reason_on_the_same_line(self):
        rec = lambda r: {"recommendation": {"answer": "rerun", "reason": r}}
        self.assertEqual(self.stop("blocked", data=rec("needs-human-decision")), "tier3-leader-claim")
        self.assertEqual(self.stop("done-gate", data=rec("env-problem")), "env")
        self.assertEqual(self.stop("blocked", data=rec("not-a-reason")), "unclassified")


class AttemptEvidence(unittest.TestCase):
    """A stop line without a cause: the stop's own attempt files (read only) — result.json blocked_by, facts.json run."""

    def setUp(self):
        self.t = measure.load_classes()
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.dir = self.tmp.name

    def put(self, step, n, name, obj):
        d = os.path.join(self.dir, "runs", step, str(n))
        os.makedirs(d, exist_ok=True)
        with open(os.path.join(d, name), "w", encoding="utf-8") as f:
            json.dump(obj, f)

    def cls(self, code, step, n=1, to="needs_leader", repo=None, issue=None):
        line = {"code": code, "to": to, "step": step, "attempt": n, "issue": issue}
        return measure.classify(line, self.t, {"dir": self.dir, "repo": repo})[::2]

    def test_blocked_by_kind(self):
        for i, (kind, want) in enumerate([("env", "env"), ("missing-input", "tier3-role-claim"),
                                          ("ambiguous", "tier3-role-claim"), ("other", "unclassified"),
                                          ("made-up", "unclassified"),
                                          # 1.2.0 R9: the kinds `other` held
                                          ("rule-conflict", "rule-candidate"), ("tool-missing", "env"),
                                          ("missing-input-file", "engine-defect"),
                                          ("out-of-scope", "tier3-role-claim")], 1):
            self.put("implement", i, "result.json", {"status": "blocked", "blocked_by": {"kind": kind, "note": "x"}})
            with self.subTest(kind=kind):
                self.assertEqual(self.cls("blocked", "implement", i), (want, f"blocked · blocked_by:{kind}"))
        # 1.2.0 R9: an `other` keys with its category (spaces folded); another kind's category is not read
        self.put("fix", 1, "result.json", {"status": "blocked",
                                           "blocked_by": {"kind": "other", "note": "x", "category": " split  needed "}})
        self.assertEqual(self.cls("blocked", "fix", 1), ("unclassified", "blocked · blocked_by:other/split needed"))
        self.put("fix", 2, "result.json", {"status": "blocked",
                                           "blocked_by": {"kind": "env", "note": "x", "category": "disk"}})
        self.assertEqual(self.cls("blocked", "fix", 2), ("env", "blocked · blocked_by:env"))
        # no result.json, or one without blocked_by: stays unclassified
        self.assertEqual(self.cls("blocked", "implement", 19), ("unclassified", "blocked · needs_leader"))
        self.put("analyze", 1, "result.json", {"status": "blocked", "blocked_by": None})
        self.assertEqual(self.cls("blocked", "analyze", 1)[0], "unclassified")
        # a leader's escalate reason on the line comes first
        line = {"code": "blocked", "to": "needs_human", "step": "implement", "attempt": 1,
                "data": {"recommendation": {"answer": "rerun", "reason": "needs-human-decision"}}}
        self.assertEqual(measure.classify(line, self.t, {"dir": self.dir})[0], "tier3-leader-claim")

    def test_base_red_flaky_from_facts(self):
        red, green = {"exit_code": 1, "timed_out": False}, {"exit_code": 0, "timed_out": False}
        self.put("test", 4, "facts.json", {"run": dict(red, rerun=green, base_run=red, base_rerun=None)})   # W#2016
        self.put("lint", 1, "facts.json", {"run": dict(red, rerun=red, base_run=red, base_rerun=None)})     # W#2070
        self.assertEqual(self.cls("base-red", "test", 4, "needs_human"), ("env", "base-red · flaky"))
        self.assertEqual(self.cls("base-red", "lint", 1, "needs_human"), ("unclassified-base-red", "base-red · needs_human"))
        self.assertEqual(self.cls("base-red", "lint", 1, "needs_human", "deku-word-app/word_app", 2070),
                         ("env", "base-red · case"))                                  # the audited case
        self.assertEqual(self.cls("base-red", "lint", 1, "needs_human", "acme/app", 2070)[0], "unclassified-base-red")

    def test_only_a_step_folder_of_the_line_is_read(self):
        self.put("implement", 1, "result.json", {"blocked_by": {"kind": "env"}})
        for step, n in (("../implement", 1), ("implement", "1"), ("implement", 0), (None, 1), ("implement", True)):
            with self.subTest(step=step, n=n):
                line = {"code": "blocked", "to": "needs_leader", "step": step, "attempt": n}
                self.assertEqual(measure.classify(line, self.t, {"dir": self.dir})[0], "unclassified")


class ClassesFile(unittest.TestCase):
    """data/measure/stop-classes.json against codes: no code missing, none unknown, every row with a source."""

    def setUp(self):
        self.t = measure.load_classes()

    def test_codes_match_the_stop_reasons(self):
        have, want = set(self.t["codes"]), set(codes.StopReason.values())
        self.assertEqual(sorted(want - have), [], "stop codes missing from stop-classes.json")
        self.assertEqual(sorted(have - want), [], "stop-classes.json names codes codes.StopReason does not have")

    def test_narrowings_and_reasons_match(self):
        self.assertEqual(set(self.t["narrowings"]), set(codes.NarrowReason.values()))
        self.assertEqual(set(self.t["recommendation_reasons"]), set(codes.LeaderReason.values()))

    def test_every_row_has_a_known_class_and_a_basis(self):
        rows = [r for c in self.t["codes"].values() for k, r in c.items() if k != "blocked_by"]
        rows += list(self.t["narrowings"].values()) + list(self.t["recommendation_reasons"].values())
        rows += self.t["notes"] + self.t["cases"] + [self.t["old_d9"]]
        rows += [r for c in self.t["codes"].values() for r in (c.get("blocked_by") or {}).values()]
        for r in rows:
            with self.subTest(r=r):
                self.assertIn(r["class"], self.t["classes"])
                self.assertTrue(r["basis"].strip())
        for c in self.t["codes"].values():
            self.assertIn("default", c)
            self.assertLessEqual(set(c), {"default", "needs_leader", "blocked_by", "flaky"})
        self.assertEqual(set(self.t["codes"]["blocked"]["blocked_by"]), set(codes.BlockedKind.values()))
        for c in self.t["cases"]:
            self.assertIn(c["code"], self.t["codes"])


def _tree(root):
    out = {}
    for d, dirs, files in os.walk(root):
        for n in dirs + files:
            p = os.path.join(d, n)
            st = os.lstat(p)
            out[os.path.relpath(p, root)] = (st.st_mtime_ns, st.st_size, st.st_mode)
    return out


class ReadOnly(unittest.TestCase):
    def test_a_run_changes_nothing_in_the_records(self):
        with tempfile.TemporaryDirectory() as tmp:
            rec = os.path.join(tmp, "records")
            shutil.copytree(RECORDS, rec)
            before = _tree(rec)
            out_md, out_json = os.path.join(tmp, "m.md"), os.path.join(tmp, "m.json")
            buf = io.StringIO()
            rc = cli.main(["metrics", "--records", rec, "--repo", REPO, "--md", out_md, "--json", out_json],
                          environ={"HOME": tmp}, out=buf)
            self.assertEqual(rc, 0, buf.getvalue())
            self.assertEqual(_tree(rec), before)
            with open(out_json, encoding="utf-8") as f:
                rep = json.load(f)
            self.assertEqual(rep["repos"][REPO]["issues"], [10, 11])
            with open(out_md, encoding="utf-8") as f:
                self.assertIn("## 미분류 정지 목록", f.read())

    def test_an_output_under_the_records_is_refused(self):
        with tempfile.TemporaryDirectory() as tmp:
            rec = os.path.join(tmp, "records")
            shutil.copytree(RECORDS, rec)
            before = _tree(rec)
            buf = io.StringIO()
            rc = cli.main(["metrics", "--records", rec, "--md", os.path.join(rec, "x.md")], environ={"HOME": tmp},
                          out=buf)
            self.assertEqual(rc, cli.EXIT_REFUSED)
            self.assertIn("refused", buf.getvalue())
            self.assertEqual(_tree(rec), before)

    def test_stdout_without_outputs(self):
        buf = io.StringIO()
        self.assertEqual(cli.main(["metrics", "--records", RECORDS, "--since", "2026-12-01"], environ={"HOME": "/x"},
                                  out=buf), 0)
        self.assertIn("# engine.py metrics", buf.getvalue())
        self.assertEqual(cli.main(["metrics", "--records", RECORDS, "--since", "bad"], environ={"HOME": "/x"},
                                  out=io.StringIO()), cli.EXIT_REFUSED)


# --- 1.2.0 M5: GitHub quality of the engine PRs -------------------------------------------------------------------

def sha(c):
    return (c * 40)[:40]


def line(ts, event, **kw):
    return dict({"format": 1, "ts": ts, "issue": 7, "who": kw.pop("who", "engine"), "event": event}, **kw)


def pr_log(number=70, review=False, answer=False, ff=None):
    """An Issue's log: commits a, b; push b; PR created; then, as asked, a pr-review stop (with a fast-forward of
    people's commits) and an engine rerun pushing e, or a human answer and a push of e."""
    log = [line("2026-12-01T10:00:00Z", "commit", data={"sha": sha("a"), "paths": ["docs/specs/7/procedure.yaml"]}),
           line("2026-12-01T11:00:00Z", "commit", step="implement", attempt=1, data={"sha": sha("b"), "kind": "x"}),
           line("2026-12-01T12:00:00Z", "push", step="pr", attempt=1, data={"sha": sha("b"), "branch": "gld/7"}),
           line("2026-12-01T12:00:05Z", "pr-created", step="pr", attempt=1, data={"number": number, "url": "u"}),
           line("2026-12-01T12:00:09Z", "pr-updated", step="followups", attempt=1, data={"number": number,
                                                                                        "head": sha("b")})]
    if review:
        log += [line("2026-12-02T09:00:00Z", "stop", step="pr", attempt=1, to="needs_leader", code="pr-review",
                     data={"fast_forward": ff, "items": [{"id": "review:1"}]}),
                line("2026-12-02T09:01:00Z", "answer", who="leader", step="pr", code="pr-review",
                     data={"answer": "rerun"})]
    if answer:
        log += [line("2026-12-02T09:00:00Z", "answer", who="human", code="new-collaborator-comment",
                     data={"answer": "rerun"})]
    if review or answer:
        log += [line("2026-12-02T10:00:00Z", "commit", step="implement", attempt=2, data={"sha": sha("e")}),
                line("2026-12-02T10:30:00Z", "push", step="pr", attempt=2, data={"sha": sha("e")})]
    return log


def commit(c, *parents, date="2026-12-01T11:00:00Z"):
    return {"sha": sha(c), "parents": [sha(p) for p in parents], "date": date}


BASE_COMMITS = [commit("a"), commit("b", "a")]
PR_ROW = {"state": "closed", "merged_at": "2026-12-02T12:00:05Z", "created_at": "2026-12-01T12:00:05Z"}


class QualityRecords(unittest.TestCase):
    def test_the_records_name_the_pr_its_first_head_and_the_engine_heads(self):
        (rec,) = measure.engine_prs(pr_log(), {"github": {"engine_comment_ids": [5, "x"]}})
        self.assertEqual((rec["number"], rec["created_at"], rec["creation_head"]), (70, "2026-12-01T12:00:05Z", sha("b")))
        self.assertEqual([h[1:] for h in rec["heads"]], [(sha("a"), "engine"), (sha("b"), "engine"),
                                                         (sha("b"), "engine"), (sha("b"), "engine")])
        self.assertEqual(rec["engine_comment_ids"], [5])
        self.assertEqual(rec["pr_review"], {"rounds": [], "answers": {}})

    def test_a_pr_review_resume_and_a_human_answer_mark_the_later_engine_heads(self):
        ff = {"from": sha("b"), "to": sha("c"), "commits": 1}
        (rec,) = measure.engine_prs(pr_log(review=True, ff=ff), {"human_commits": [{"from": sha("b"), "to": sha("c")}]})
        self.assertEqual(rec["heads"][-1][1:], (sha("e"), "engine-pr-review"))
        self.assertEqual(rec["human_ranges"], [(sha("b"), sha("c"))])      # state and the stop name the same range
        self.assertEqual(rec["pr_review"]["rounds"], [{"ts": "2026-12-02T09:00:00Z", "items": ["review:1"],
                                                       "fast_forward": ff}])
        self.assertEqual(rec["pr_review"]["answers"], {"leader:rerun": 1})
        (rec,) = measure.engine_prs(pr_log(answer=True), {})
        self.assertEqual(rec["heads"][-1][1:], (sha("e"), "engine-human-answer"))

    def test_no_pr_no_rows_and_a_repeated_number_once(self):
        self.assertEqual(measure.engine_prs(pr_log()[:3], {}), [])
        log = pr_log() + [line("2026-12-03T00:00:00Z", "pr-created", data={"number": 70})]
        self.assertEqual(len(measure.engine_prs(log, {})), 1)

    def test_the_fixture_issue_has_no_pr(self):
        self.assertEqual({i["issue"]: i["prs"] for i in _scan()["issues"]}, {10: [], 11: []})


class QualityRows(unittest.TestCase):
    def row(self, log, commits, state=None, items=(), threads=None, files=None, pr=PR_ROW, **gh):
        (rec,) = measure.engine_prs(log, state or {})
        got = {"pr": pr, "items": items if isinstance(items, dict) else list(items), "threads": threads or {"total": 0, "human": 0, "more": False},
               "commits": commits, "files": files or {}}
        got.update(gh)
        return measure.pr_quality(7, "1.1.13", rec, got)

    def test_no_review_no_change(self):
        r = self.row(pr_log(), BASE_COMMITS)
        self.assertEqual((r["state"], r["merge_s"], r["human_items"], r["changes_requested"]), ("merged", 86400.0, 0, 0))
        self.assertEqual(r["added"], dict.fromkeys(measure.BUCKETS, 0))
        self.assertIsNone(r["after_review"])
        self.assertIs(r["review_fix"], False)

    def test_changes_requested_then_a_person_pushes_a_fix(self):
        items = [{"id": "review:1", "state": "CHANGES_REQUESTED", "created_at": "2026-12-01T15:00:00Z"},
                 {"id": "comment:2", "state": None, "created_at": "2026-12-01T16:00:00Z"}]
        commits = BASE_COMMITS + [commit("c", "b", date="2026-12-01T17:00:00Z")]
        r = self.row(pr_log(), commits, items=items, files={sha("c"): ["lib/a.dart"]},
                     threads={"total": 2, "human": 1, "more": False})
        self.assertEqual((r["human_items"], r["changes_requested"], r["human_threads"], r["threads"]), (2, 1, 1, 2))
        self.assertEqual(r["added"]["outside"], 1)
        self.assertEqual(r["after_review"]["outside"], 1)
        self.assertEqual((r["outside_code"], r["outside_docs_only"]), (1, 0))
        self.assertEqual(r["items_engine_did_not_read"], 2)        # no pr-review resume read them
        self.assertIs(r["review_fix"], True)

    def test_a_pr_review_resume_the_engine_reruns(self):
        ff = {"from": sha("b"), "to": sha("c"), "commits": 1}
        commits = BASE_COMMITS + [commit("c", "b", date="2026-12-02T08:00:00Z"),
                                  commit("e", "c", date="2026-12-02T10:00:00Z")]
        r = self.row(pr_log(review=True, ff=ff), commits, items=[{"id": "review:1", "created_at": "2026-12-02T07:00:00Z"}],
                     files={sha("c"): ["docs/specs/7/analysis.md"]})
        self.assertEqual(r["added"], {"engine-pr-review": 1, "engine-human-answer": 0, "engine": 0, "outside": 1,
                                      "merge": 0})           # c: the engine's push reaches it, the range says people's
        self.assertEqual((r["outside_code"], r["outside_docs_only"]), (0, 1))
        self.assertEqual(r["items_engine_did_not_read"], 0)
        self.assertEqual((r["pr_review_rounds"], r["pr_review_answers"]), (1, {"leader:rerun": 1}))
        self.assertIs(r["review_fix"], True)

    def test_merged_without_a_request_a_base_merge_is_not_a_fix(self):
        commits = BASE_COMMITS + [commit("d", "b", "f", date="2026-12-01T20:00:00Z")]
        r = self.row(pr_log(), commits, items=[{"id": "review:9", "state": "APPROVED", "created_at": "2026-12-01T19:00:00Z"}])
        self.assertEqual((r["added"]["merge"], r["changes_requested"]), (1, 0))
        self.assertIs(r["review_fix"], False)

    def test_closed_without_merge(self):
        r = self.row(pr_log(), BASE_COMMITS, pr={"state": "closed", "merged_at": None, "created_at": "x"})
        self.assertEqual((r["state"], r["merge_s"]), ("closed", None))
        m = measure.quality_metrics([r])
        self.assertEqual((m["states"], m["review_fix_merged"]["ratio"], m["merge_s"]["n"]), ({"closed": 1}, None, 0))

    def test_what_github_did_not_answer_is_none(self):
        r = self.row(pr_log(), {"error": "읽기 실패 (HTTP 502)"}, items={"error": "x"}, pr={"error": "y"})
        self.assertEqual((r["state"], r["human_items"], r["added"], r["review_fix"]), (None, None, None, None))
        self.assertEqual(sorted(r["errors"]), ["commits", "items", "pr"])
        self.assertEqual(r["why_none"], ["PR 커밋을 읽지 못함"])
        r = self.row(pr_log(), [commit("9")])                  # the first head is not among the PR's commits
        self.assertIsNone(r["review_fix"])
        r = self.row(pr_log(), BASE_COMMITS + [commit("c", "b")])  # a person's commit whose files were not read
        self.assertIsNone(r["review_fix"])
        self.assertEqual(r["why_none"], ["엔진 밖 커밋 1개의 파일을 읽지 못함"])

    def test_a_branch_rewritten_after_the_pr_measures_from_the_first_head_s_author_date(self):
        # a force-push after the PR: a2, b2 are a, b again (same author dates), c a person's later commit
        commits = [dict(commit("1"), authored="2026-12-01T10:00:00Z"), dict(commit("2", "1"), authored="2026-12-01T11:00:00Z"),
                   dict(commit("c", "2", date="2026-12-01T18:00:00Z"), authored="2026-12-01T18:00:00Z")]
        r = self.row(pr_log(), commits, files={sha("c"): ["lib/a.dart"]})
        self.assertIsNone(r["review_fix"])                           # no first head date: 없음
        self.assertEqual(r["why_none"], ["PR 을 만들 때의 head 가 GitHub 의 PR 커밋 목록에 없음 (그 뒤 히스토리를 다시 씀)"])
        r = self.row(pr_log(), commits, files={sha("c"): ["lib/a.dart"]}, creation={"authored": "2026-12-01T11:00:00Z"})
        self.assertEqual((r["rewritten"], r["added"]["outside"], r["review_fix"]), (True, 1, True))
        self.assertEqual(measure.quality_metrics([r])["rewritten"], 1)

    def test_the_group_cell(self):
        rows = [self.row(pr_log(), BASE_COMMITS),
                self.row(pr_log(answer=True), BASE_COMMITS + [commit("e", "b", date="2026-12-02T10:00:00Z")]),
                self.row(pr_log(), {"error": "e"}, pr={"state": "open", "merged_at": None})]
        m = measure.quality_metrics(rows)
        self.assertEqual(m["prs"], 3)
        self.assertEqual(m["states"], {"merged": 2, "open": 1})
        self.assertEqual(m["review_fix"], {"fixed": 1, "known": 2, "ratio": 0.5})
        self.assertEqual(m["review_fix_outside_only"], {"fixed": 0, "known": 2})
        self.assertEqual(m["added"]["engine-human-answer"], 1)
        self.assertEqual((m["merge_s"]["n"], m["errors"]), (2, 1))
        empty = measure.quality_metrics([])
        self.assertEqual((empty["human_items"], empty["review_fix"]["ratio"], empty["added"]), (None, None, None))


class FakeGh:
    """Answers the read calls of metrics --github from dicts, per PR number; `fail` = (number, part) pairs that fail.
    Every call is kept (args, timeout)."""

    def __init__(self, prs, fail=()):
        self.repo, self.prs, self.fail, self.calls = REPO, prs, set(fail), []

    def call(self, *args, input=None, timeout=None):
        self.calls.append((args, timeout))
        if args[:2] == ("api", "graphql"):
            n = int(args[-1].split("=", 1)[1])
            self._check(n, "threads")
            nodes = [{"comments": {"nodes": [c]}} for c in self.prs[n].get("threads", [])]
            return json.dumps({"data": {"repository": {"pullRequest": {"reviewThreads": {
                "pageInfo": {"hasNextPage": False}, "nodes": nodes}}}}})
        path = args[1]
        parts = path.split("/")
        if parts[3] == "commits":
            for p in self.prs.values():
                if parts[4] in p.get("authored", {}):
                    return json.dumps({"sha": parts[4], "commit": {"author": {"date": p["authored"][parts[4]]}}})
                if parts[4] in p.get("files", {}):
                    return json.dumps({"files": [{"filename": f} for f in p["files"][parts[4]]]})
            raise github.GhError("gh api: rc=1: HTTP 404", args, 1, "HTTP 404")
        n = int(parts[4])
        kind = parts[5] if len(parts) > 5 else "pr"
        kind = "issue-comments" if parts[3] == "issues" else kind
        self._check(n, kind)
        p = self.prs[n]
        if kind == "pr":
            return json.dumps(dict(p["pr"], number=n))
        if kind == "commits":
            return json.dumps([{"sha": c["sha"], "parents": [{"sha": x} for x in c["parents"]],
                                "commit": {"committer": {"date": c["date"]},
                                           "author": {"date": c.get("authored", c["date"])}}} for c in p["commits"]])
        return json.dumps(p.get(kind, []))

    def _check(self, n, part):
        if (n, part) in self.fail or n not in self.prs:
            raise github.GhError(f"gh api: rc=1: HTTP 502 ({part})", (), 1, "HTTP 502")


def review(i, state, at, login="owner", body="please"):
    return {"id": i, "state": state, "submitted_at": at, "author_association": "OWNER", "user": {"login": login},
            "body": body}


def write_issue(root, n, log, state):
    d = os.path.join(root, "acme", "app", str(n))
    os.makedirs(d)
    with open(os.path.join(d, "state.json"), "w") as f:
        json.dump(dict({"issue": n, "plugin_version": "1.1.13", "created_at": "2026-12-01T09:00:00Z",
                        "updated_at": "2026-12-02T12:00:00Z", "totals": {"cost_usd": 1.0}}, **state), f)
    with open(os.path.join(d, "log.jsonl"), "w") as f:
        f.write("".join(json.dumps(dict(l, issue=n)) + "\n" for l in log))


class QualityGitHub(unittest.TestCase):
    """metrics --github on small records and a fake gh: no review / a request then a fix / merged without request /
    closed; the call and time limits; a failed call is 없음; only read calls."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp)
        self.rec = os.path.join(self.tmp, "records")
        ff = {"from": sha("b"), "to": sha("c"), "commits": 1}
        write_issue(self.rec, 20, pr_log(number=70), {})
        write_issue(self.rec, 21, pr_log(number=71), {})
        write_issue(self.rec, 22, pr_log(number=72, review=True, ff=ff), {"human_commits": [{"from": sha("b"),
                                                                                              "to": sha("c")}]})
        write_issue(self.rec, 23, pr_log(number=73), {"plugin_version": "1.1.0"})
        merged = {"state": "closed", "created_at": "2026-12-01T12:00:05Z", "merged_at": "2026-12-01T14:00:05Z"}
        self.prs = {
            70: {"pr": merged, "commits": BASE_COMMITS},
            71: {"pr": merged, "reviews": [review(1, "CHANGES_REQUESTED", "2026-12-01T13:00:00Z")],
                 "comments": [{"id": 5, "author_association": "OWNER", "body": "rename", "created_at":
                               "2026-12-01T13:00:00Z", "path": "lib/a.dart", "user": {"login": "owner"}}],
                 "threads": [{"author": {"__typename": "User", "login": "owner"}, "body": "rename"},
                             {"author": {"__typename": "Bot", "login": "ci[bot]"}, "body": "lint"}],
                 "commits": BASE_COMMITS + [commit("c", "b", date="2026-12-01T13:30:00Z")],
                 "files": {sha("c"): ["lib/a.dart"]}},
            72: {"pr": merged, "issue-comments": [{"id": 9, "author_association": "MEMBER", "body": "do X",
                                                   "created_at": "2026-12-02T08:00:00Z", "user": {"login": "m"}},
                                                  {"id": 10, "author_association": "MEMBER",
                                                   "body": "<!-- guild:work-log -->\nlog", "created_at": "x"}],
                 "commits": BASE_COMMITS + [commit("c", "b", date="2026-12-02T08:30:00Z"),
                                            commit("e", "c", date="2026-12-02T10:00:00Z"),
                                            commit("d", "e", "f", date="2026-12-02T11:00:00Z")],
                 "files": {sha("c"): ["lib/b.dart"]}},
            73: {"pr": {"state": "closed", "created_at": "2026-12-01T12:00:05Z", "merged_at": None},
                 "reviews": [review(2, "APPROVED", "2026-12-01T13:00:00Z"),
                             review(3, "COMMENTED", "2026-12-01T13:00:00Z", body="")],
                 "commits": BASE_COMMITS}}
        self.prs[72]["pr"] = dict(merged, merged_at="2026-12-02T12:00:05Z")

    def run_metrics(self, gh, **kw):
        scanned = measure.scan(self.rec, repos=[REPO])
        q = measure.quality_scan(scanned, lambda repo: gh, **kw)
        return measure.report(scanned, records=self.rec, now=0, quality=q)

    def test_each_pr_and_the_cells(self):
        gh = FakeGh(self.prs)
        rep = self.run_metrics(gh)
        r = rep["repos"][REPO]
        by = {x["number"]: x for x in r["github"]["prs"]}
        self.assertEqual({n: x["review_fix"] for n, x in by.items()}, {70: False, 71: True, 72: True, 73: False})
        self.assertEqual((by[71]["changes_requested"], by[71]["human_items"], by[71]["human_threads"],
                          by[71]["threads"]), (1, 2, 1, 2))
        self.assertEqual(by[71]["added"]["outside"], 1)
        self.assertEqual(by[72]["added"], {"engine-pr-review": 1, "engine-human-answer": 0, "engine": 0,
                                           "outside": 1, "merge": 1})
        self.assertEqual(by[72]["human_items"], 1)                  # the engine's marked comment is not a person's
        self.assertEqual(by[72]["items_engine_did_not_read"], 1)    # the stop read review:1, GitHub has comment:9
        self.assertEqual((by[73]["state"], by[73]["human_items"], by[73]["merge_s"]), ("closed", 1, None))
        self.assertEqual(by[70]["merge_s"], 7200.0)
        all_ = r["groups"]["전체"]["pr-review-fix"]
        self.assertEqual(all_["review_fix"], {"fixed": 2, "known": 4, "ratio": 0.5})
        self.assertEqual(all_["review_fix_merged"], {"fixed": 2, "known": 3, "ratio": 0.6667})
        self.assertEqual(all_["review_fix_outside_only"], {"fixed": 2, "known": 4})
        self.assertEqual((all_["changes_requested"], all_["prs_with_changes_requested"]), (1, 1))
        self.assertEqual(r["by_version"]["1.1.0"]["pr-review-fix"]["prs"], 1)
        self.assertEqual(r["groups"]["<1.1.6"]["pr-review-fix"]["review_fix"]["known"], 1)
        self.assertEqual(rep["definitions"]["pr-review-fix"]["name"], "PR 리뷰 수정 비율")
        md = measure.to_markdown(rep)
        self.assertIn("| acme/app | 전체 | 4 | 4 | merged 3 · closed 1 | 2/4 (50%) | 2/3 (67%) |", md)
        self.assertIn("| 1 · 4 | 0 | 2.00h (2.00h–13.00h, n=3) |", md)
        self.assertIn("### 엔진 PR 하나씩", md)
        self.assertIn("| acme/app | #22 | #72 | 1.1.13 | merged | 24.00h |", md)
        self.assertIn(f"- gh 호출 {rep['github']['calls']}회 (상한 600회·900초)", md)

    def test_a_rewritten_branch_reads_the_first_head_once(self):
        self.prs[70]["commits"] = [dict(commit("1"), authored="2026-12-01T10:00:00Z"),
                                   dict(commit("2", "1"), authored="2026-12-01T11:00:00Z")]
        self.prs[70]["authored"] = {sha("b"): "2026-12-01T11:00:00Z"}
        gh = FakeGh(self.prs)
        by = {x["number"]: x for x in self.run_metrics(gh)["repos"][REPO]["github"]["prs"]}
        self.assertEqual((by[70]["rewritten"], by[70]["review_fix"], by[70]["added"]["outside"]), (True, False, 0))
        self.assertEqual(len(gh.calls), 4 * 6 + 2 + 1)
        self.assertEqual(gh.calls[6][0][1], f"repos/{REPO}/commits/{sha('b')}")

    def test_only_read_calls(self):
        gh = FakeGh(self.prs)
        self.run_metrics(gh)
        for args, timeout in gh.calls:
            self.assertEqual(args[0], "api")
            self.assertNotIn("-X", args)
            self.assertNotIn("--input", args)
            if args[1] == "graphql":
                self.assertTrue(args[3].startswith("query=query("), args[3])
            self.assertLessEqual(timeout, measure.QUALITY_CALL_TIMEOUT_S)
        # PR, 3 review sources, threads, commits — and one files call per people's commit (71: c, 72: c)
        self.assertEqual(len(gh.calls), 4 * 6 + 2)

    def test_the_call_limit(self):
        gh = FakeGh(self.prs)
        rep = self.run_metrics(gh, budget=measure.GhBudget(calls=8))
        self.assertEqual(len(gh.calls), 8)
        self.assertEqual(rep["github"]["calls"], 8)
        self.assertTrue(rep["github"]["skipped"])
        by = {x["number"]: x for x in rep["repos"][REPO]["github"]["prs"]}
        self.assertIs(by[70]["review_fix"], False)                  # 6 calls: all read
        self.assertIsNone(by[73]["state"])
        self.assertIn("상한", by[73]["errors"]["pr"])
        self.assertEqual(rep["repos"][REPO]["groups"]["전체"]["pr-review-fix"]["review_fix"]["known"], 1)

    def test_the_time_limit(self):
        t = [0.0]

        def clock():
            t[0] += 100.0
            return t[0]
        gh = FakeGh(self.prs)
        rep = self.run_metrics(gh, budget=measure.GhBudget(seconds=450, clock=clock))
        self.assertLess(len(gh.calls), 6)
        self.assertTrue(all(isinstance(x["errors"], dict) for x in rep["repos"][REPO]["github"]["prs"]))
        self.assertTrue(rep["github"]["skipped"])

    def test_a_failed_call_is_none(self):
        gh = FakeGh(self.prs, fail={(71, "commits"), (70, "threads"), (73, "pr")})
        by = {x["number"]: x for x in self.run_metrics(gh)["repos"][REPO]["github"]["prs"]}
        self.assertIsNone(by[71]["review_fix"])
        self.assertEqual(by[71]["changes_requested"], 1)            # what did answer stays
        self.assertIn("HTTP 502", by[71]["errors"]["commits"])
        self.assertEqual((by[70]["threads"], by[70]["review_fix"]), (None, False))
        self.assertEqual((by[73]["state"], by[73]["review_fix"]), (None, False))
        del self.prs[72]["files"][sha("c")]                         # the people's commit's files: 404
        by = {x["number"]: x for x in self.run_metrics(FakeGh(self.prs))["repos"][REPO]["github"]["prs"]}
        self.assertIs(by[72]["review_fix"], True)                   # the pr-review rerun alone decides it

    def test_no_gh_every_pr_is_none_and_the_command_still_answers(self):
        buf = io.StringIO()
        out_json = os.path.join(self.tmp, "q.json")
        rc = cli.main(["metrics", "--records", self.rec, "--repo", REPO, "--github", "--json", out_json],
                      environ={"HOME": self.tmp, "PATH": self.tmp}, out=buf)
        self.assertEqual(rc, 0, buf.getvalue())
        self.assertIn("engine PRs 4, review fix 0/0", buf.getvalue())
        with open(out_json, encoding="utf-8") as f:
            rep = json.load(f)
        g = rep["repos"][REPO]["github"]
        self.assertIn("gh 를 쓸 수 없음", g["error"])
        self.assertEqual([x["review_fix"] for x in g["prs"]], [None] * 4)
        self.assertEqual(rep["github"]["calls"], 0)

    def test_without_github_the_report_is_as_before(self):
        scanned = measure.scan(self.rec, repos=[REPO])
        rep = measure.report(scanned, records=self.rec, now=0)
        self.assertEqual(rep["repos"][REPO]["groups"]["전체"]["pr-review-fix"], "M5")
        self.assertNotIn("github", rep)
        self.assertIn("| acme/app | 전체 | 4 | M5 |", measure.to_markdown(rep))

    def test_complexity_refuses_github(self):
        buf = io.StringIO()
        self.assertEqual(cli.main(["metrics", "complexity", "--git", self.tmp, "--github"], environ={"HOME": "/x"},
                                  out=buf), cli.EXIT_REFUSED)
        self.assertIn("--github", buf.getvalue())


if __name__ == "__main__":
    unittest.main()
