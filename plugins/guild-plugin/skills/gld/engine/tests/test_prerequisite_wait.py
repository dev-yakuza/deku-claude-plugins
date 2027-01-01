"""1.5.7 P5 (ops/v157-q-report.md §3 P5, user decision 12-24): features.prerequisite-wait — the plan gate of an Issue
whose prerequisite is open waits for it instead of asking a person, and starts analyze again once it is merged.

The cases: word_app #1960 / #2167, poc-service #276 / #397 (the leader escalated `needs-human-decision` because a
prerequisite was open), and #1620 / #2070 (D9: no leader call, a person reran analyze once the prerequisite merged).

  units      acparse.prerequisite_numbers (the `#N` after `prerequisite: open`), github.prerequisite_state (one
             issues/<n> read: an Issue or a pull request), the stop's codes (WAITING_STOPS, the plan gate's row for a
             person), memberrun.continue_argv (a resume without an answer), the stop comment, flow.local_of, the stage-4 analyze task (its numbers sentence only with the switch).
  engine     the fake gh (tests/fakes rules, in process) and the stage-3 world at stage 4: wait → still open →
             merged → analyze again on the moved base → the plan → a pull request; closed as not planned → a person's
             plan gate (label, comment); the `Depends on:` line when the analysis names no number; switch off → the
             leader as before; a person answers the waiting stop; `engine.py status` lists the wait.
No paid call, no real gh.
"""

import io
import json
import os
import types
import unittest

from gxengine import (acparse, cli, codes, defaults, driver, features, flow, github, instructions, lifecycle,
                      memberrun, store)
from gxengine.policy import allowance as policyallowance
from tests import c_world as W
from tests import s3_world as S
from tests.test_stage4_wiring import Stage4World

SR = codes.StopReason
P = codes.PrerequisiteState
SWITCH = "prerequisite-wait"
REPO, ISSUE, DEP = W.REPO, W.ISSUE, 7


def waiting_analysis(line="prerequisite: open — #7"):
    return S.analysis(risk="high").replace("prerequisite: none", line + "\nrisk_kinds: prerequisite-open")


MET = S.analysis().replace("prerequisite: none", "prerequisite: met")


def dep_row(state="open", reason=None, n=DEP, pr=None):
    row = {"number": n, "state": state, "state_reason": reason, "labels": []}
    if pr is not None:
        row["pull_request"] = pr
    return row


def gh_with(dep=None, body=None, dep_rule=True):
    """c_world's rules for #42 (its body `body`) and the one read of the prerequisite #7 (`dep`, a REST issue row)."""
    rules = W.gh_rules()
    if body is not None:
        rules["rules"][1]["json"]["body"] = body
    if dep_rule:
        rules["rules"].insert(0, {"args": ["api", f"repos/{REPO}/issues/{DEP}"], "json": dep or dep_row()})
    return rules


class FakeGh:
    """github.Gh's `api` / `path` over a {path: answer} table (an Exception answer is raised)."""

    def __init__(self, rows):
        self.rows, self.repo = rows, REPO

    def path(self, *parts):
        return "repos/" + REPO + "/" + "/".join(str(p) for p in parts)

    def api(self, method, path, fields=None, paginate=False):
        got = self.rows[path]
        if isinstance(got, Exception):
            raise got
        return got


class Units(unittest.TestCase):
    def test_the_numbers_after_open(self):
        for text, want in (("prerequisite: open — #2008, #2007\n", [2008, 2007]),
                           ("prerequisite: open (#5, **#6**) other/repo#9 #42\n", [5, 6]),
                           ("- **prerequisite**: open - #12 #12 #13\n", [12, 13]),
                           ("prerequisite: open\n", []), ("prerequisite: met — #3\n", []),
                           ("prerequisite: none\n", []), ("## A\nprerequisite: open #3\n", []),
                           ("prerequisite: maybe #3\n", []), (None, [])):
            with self.subTest(text=text):
                self.assertEqual(acparse.prerequisite_numbers(text, own=42), want)
        # the analysis itself still reads `open` (the detail after the dash was always allowed)
        self.assertTrue(acparse.parse_analysis(waiting_analysis(), stage=4)["prerequisite_open"])

    def test_the_state_of_one_prerequisite(self):
        nf = github.GhError("not found", stderr="HTTP 404")
        gone = github.GhError("gone", stderr="HTTP 410")
        rows = {"open": dep_row(), "done": dep_row("closed", "completed"), "old": dep_row("closed", None),
                "np": dep_row("closed", "not_planned"), "dup": dep_row("closed", "duplicate"),
                "prm": dep_row("closed", None, pr={"merged_at": "2026-12-20T00:00:00Z"}),
                "prc": dep_row("closed", None, pr={"merged_at": None}), "pro": dep_row("open", None, pr={})}
        want = {"open": P.OPEN.value, "done": P.DONE.value, "old": P.DONE.value, "np": P.DROPPED.value,
                "dup": P.DROPPED.value, "prm": P.DONE.value, "prc": P.DROPPED.value, "pro": P.OPEN.value}
        for key, row in rows.items():
            with self.subTest(key=key):
                self.assertEqual(github.prerequisite_state(FakeGh({f"repos/{REPO}/issues/{DEP}": row}), DEP),
                                 want[key])
        for err in (nf, gone):
            self.assertEqual(github.prerequisite_state(FakeGh({f"repos/{REPO}/issues/{DEP}": err}), DEP),
                             P.MISSING.value)
        with self.assertRaises(github.GhError):
            github.prerequisite_state(FakeGh({f"repos/{REPO}/issues/{DEP}": github.GhError("HTTP 502")}), DEP)
        with self.assertRaises(github.GhError):
            github.prerequisite_state(FakeGh({f"repos/{REPO}/issues/{DEP}": dep_row(n=8)}), DEP)

    def test_the_stop_codes(self):
        self.assertEqual(codes.WAITING_STOPS, {SR.PREREQUISITE_WAIT.value, SR.EPIC_WAITING.value})   # 1.5.13 D X2
        self.assertNotIn(SR.PREREQUISITE_WAIT.value, codes.leader_situations(4))
        self.assertEqual(codes.stop_cause(SR.PREREQUISITE_WAIT.value), codes.StopCause.ISSUE.value)
        # a person who does not want to wait answers the plan gate itself
        self.assertEqual(lifecycle.allowed_answers(SR.PREREQUISITE_WAIT.value, {}, stage=4),
                         lifecycle.allowed_answers(SR.PLAN_GATE.value, {}, stage=4))
        wait = {"status": "needs_human", "reason": SR.PREREQUISITE_WAIT.value}
        self.assertFalse(codes.waits_for_person(wait))
        self.assertTrue(codes.waits_for_person(dict(wait, reason=SR.PLAN_GATE.value)))
        self.assertFalse(codes.waits_for_person(dict(wait, status="needs_leader", reason=SR.PLAN_GATE.value)))
        self.assertFalse(codes.waits_for_person(None))
        self.assertFalse(features.KNOWN[SWITCH]["default"])
        self.assertNotIn("requires", features.KNOWN[SWITCH])

    def test_a_supervisor_continues_it_without_an_answer(self):
        """memberrun (the sprint and the flow): the waiting member's command is a resume without an answer and
        without a seat flag (--sprint / --epic go with --answer rerun only) — the engine looks itself."""
        me = types.SimpleNamespace(o=types.SimpleNamespace(repo=REPO), member_flags=lambda: ["--sprint", "700"],
                                   u=types.SimpleNamespace(now=lambda: 0.0))
        state = {"stop": {"status": "needs_human", "reason": SR.PREREQUISITE_WAIT.value, "prerequisites": [DEP]}}
        self.assertEqual(memberrun.MemberRunner.continue_argv(me, {"issue": ISSUE}, state),
                         ["resume", "--repo", REPO, "--issue", str(ISSUE), "--foreground"])

    def test_the_comment_says_nobody_has_to_answer(self):
        stop = {"status": "needs_human", "reason": SR.PREREQUISITE_WAIT.value, "step": "plan", "prerequisites": [7, 9]}
        q = {"allowed_answers": ["plan", "rerun", "close-as-decided", "escalate"]}
        text = lifecycle.stop_comment(42, stop, q)
        self.assertIn("#7, #9", text)
        self.assertIn("Nobody has to answer", text)
        self.assertIn("`/gld resume 42`", text)
        self.assertIn("plan, rerun, close-as-decided, escalate", text)
        self.assertNotIn("stopped — needs_human", text)


class Engine(Stage4World):
    """The stage-3 world at stage 4 with the switch on; the prerequisite #7 is read through the fake gh."""

    cfg = S.config(features={SWITCH: True})

    def setUp(self):
        super().setUp()
        self.w.set_gh(gh_with())

    def session_for(self, *texts):
        return self.sess(analyze=[{"write": {f"{S.SPECS}/analysis.md": t}, "structured": S.result()} for t in texts])

    def plan_gate_calls(self, ld):
        return [c for c in ld.calls if c["situation"] == SR.PLAN_GATE.value]

    def labels_set(self):
        return [c for c in self.gh.calls if c["fn"] == "add_label" and c.get("name") == github.NEEDS_HUMAN_LABEL]

    def dep_reads(self):
        """The reads of #7 by the last run (c_world makes one gh per run)."""
        return [c for c in self.w.gh_calls() if c["argv"][:2] == ["api", f"repos/{REPO}/issues/{DEP}"]]

    def parked(self, ld, session):
        rc = self.run4(ld, session=session)
        self.assertEqual(rc, driver.EXIT_NEEDS_HUMAN, self.w.out.getvalue())
        stop = self.state()["stop"]
        self.assertEqual((stop["status"], stop["reason"], stop["step"], stop["prerequisites"]),
                         ("needs_human", SR.PREREQUISITE_WAIT.value, "plan", [DEP]))
        return stop

    def test_wait_then_merged_then_analyze_again(self):
        ld = self.leader()
        session = self.session_for(waiting_analysis(), MET)
        stop = self.parked(ld, session)
        # nobody was asked: no leader session, no guild:needs-human label, one engine comment that says so
        self.assertEqual(self.plan_gate_calls(ld), [])
        self.assertEqual(self.labels_set(), [])
        self.assertEqual(self.sstep("plan")["status"], "needs_human")
        self.assertEqual(stop["allowed_answers"], ["plan", "rerun", "close-as-decided", "escalate"])
        self.assertIn("checked_at", stop)
        line = [l for l in self.log("stop") if l.get("code") == SR.PREREQUISITE_WAIT.value]
        self.assertEqual([l["data"]["prerequisites"] for l in line], [[DEP]])
        self.assertIn("waiting for #7", self.w.out.getvalue())
        self.assertEqual(len(self.dep_reads()), 1)
        # a resume without an answer: #7 still open → the same stop, looked at again, still nobody asked
        rc = self.run4(ld, session=session)
        self.assertEqual(rc, driver.EXIT_NEEDS_HUMAN, self.w.out.getvalue())
        again = self.state()["stop"]
        self.assertEqual((again["reason"], again["at"]), (SR.PREREQUISITE_WAIT.value, stop["at"]))
        self.assertEqual(len(self.dep_reads()), 1, "this run's one read (each run has its own gh)")
        self.assertGreater(again["checked_at"], stop["checked_at"]) if again["checked_at"] != stop["checked_at"] else None
        self.assertEqual((self.plan_gate_calls(ld), self.labels_set()), ([], []))
        self.assertIn("#7 still open", self.w.out.getvalue())
        # #7 is merged (closed as completed) → analyze again, the plan gate with the new analysis, the pull request
        self.w.set_gh(gh_with(dep_row("closed", "completed")))
        rc = self.run4(ld, session=session)
        self.ok(rc)
        st = self.state()
        self.assertIsNone(st["stop"])
        self.assertEqual(self.sstep("analyze")["latest_attempt"], 2)
        back = [l for l in self.log("back-to") if (l.get("data") or {}).get("reason") == driver.PREREQUISITE_MERGED]
        self.assertEqual([(l["data"]["target"], l["data"]["prerequisites"]) for l in back], [("analyze", [DEP])])
        self.assertEqual(len(self.plan_gate_calls(ld)), 1)
        self.assertEqual(st["github"]["pr_number"], 77)
        decision = lifecycle.read_leader_decision(self.w.paths())
        self.assertIn("engine: the prerequisite(s) #7 are merged", decision)
        self.assertEqual(self.labels_set(), [])

    def test_closed_as_not_planned_goes_to_a_person(self):
        ld = self.leader()
        session = self.session_for(waiting_analysis())
        stop = self.parked(ld, session)
        self.w.set_gh(gh_with(dep_row("closed", "not_planned")))
        rc = self.run4(ld, session=session)
        self.assertEqual(rc, driver.EXIT_NEEDS_HUMAN, self.w.out.getvalue())
        now = self.state()["stop"]
        self.assertEqual((now["status"], now["reason"], now["step"], now["prerequisites"]),
                         ("needs_human", SR.PLAN_GATE.value, "plan", [DEP]))
        self.assertNotEqual(now["at"], stop["at"])
        self.assertIn("#7 (dropped) was closed without being merged", now["note"])
        self.assertEqual(now["allowed_answers"], ["plan", "rerun", "close-as-decided", "escalate"])
        self.assertEqual(len(self.labels_set()), 1, "a person's plan gate now: guild:needs-human")
        self.assertEqual(self.plan_gate_calls(ld), [], "no leader session — a person's, as before the switch")
        self.assertEqual(self.sstep("analyze")["latest_attempt"], 1)

    def test_a_merged_pull_request_is_merged_and_a_closed_one_is_not(self):
        ld = self.leader()
        session = self.session_for(waiting_analysis(), MET)
        self.parked(ld, session)
        self.w.set_gh(gh_with(dep_row("closed", None, pr={"merged_at": None})))
        self.run4(ld, session=session)
        self.assertEqual(self.state()["stop"]["reason"], SR.PLAN_GATE.value)

    def test_the_depends_on_line_when_the_analysis_names_no_number(self):
        self.w.set_gh(gh_with(body="Please show the quiz type.\n\nDepends on: #7\n"))
        ld = self.leader()
        self.parked(ld, self.session_for(waiting_analysis("prerequisite: open")))
        self.assertEqual(self.plan_gate_calls(ld), [])

    def test_no_number_anywhere_is_the_plan_gate_of_before(self):
        ld = self.leader({"plan-gate": [S.plan_ok()]})
        self.ok(self.run4(ld, session=self.session_for(waiting_analysis("prerequisite: open"))))
        self.assertEqual(len(self.plan_gate_calls(ld)), 1)

    def test_already_merged_or_unreadable_is_the_plan_gate_of_before(self):
        for dep in (dep_row("closed", "completed"), dep_row("closed", "not_planned")):
            with self.subTest(dep=dep):
                self.setUp()
                self.w.set_gh(gh_with(dep))
                ld = self.leader({"plan-gate": [S.plan_ok()]})
                self.ok(self.run4(ld, session=self.session_for(waiting_analysis())))
                self.assertEqual(len(self.plan_gate_calls(ld)), 1)
                self.tearDown()
        self.setUp()

    def test_a_person_may_answer_the_waiting_stop(self):
        ld = self.leader()
        session = self.session_for(waiting_analysis())
        self.parked(ld, session)
        rc = self.run4(ld, session=session, answer={"answer": "plan", "step": None, "reason": None,
                                                    "note": "#7 does not block the app side"})
        self.ok(rc)
        self.assertEqual(self.procedure()["origin"]["template"], "feature")
        self.assertEqual(self.plan_gate_calls(ld), [])
        answers = [l for l in self.log("answer") if l.get("who") == "human"]
        self.assertEqual([(a["code"], a["data"]["answer"]) for a in answers], [(SR.PREREQUISITE_WAIT.value, "plan")])

    def test_status_shows_the_wait(self):
        self.parked(self.leader(), self.session_for(waiting_analysis()))
        rep = cli.status_report(self.w.paths(), stage=4)
        self.assertEqual([(w["issue"], w["prerequisites"]) for w in rep["prerequisite_waits"]], [(ISSUE, [DEP])])
        text = cli._format_status(rep)
        self.assertIn("- waiting for #7 to be merged since", text)
        self.assertIn(f"- waiting for a prerequisite in {REPO} on this machine (1):", text)
        self.assertIn(f"  #{ISSUE} waits for #7 since", text)
        # the flow's local fact names what it waits for; it is not a human wait of the flow
        loc = flow.local_of(os.path.realpath(self.w.engine_home), REPO, ISSUE)
        self.assertEqual((loc["stop"]["reason"], loc["prerequisites"]), (SR.PREREQUISITE_WAIT.value, [DEP]))


class SwitchOff(Stage4World):
    """Off (the default): the plan gate calls the leader as before — nothing is read for the wait."""

    def test_the_leader_as_before(self):
        self.w.set_gh(gh_with())
        ld = self.leader({"plan-gate": [W.leader_answer("escalate", reason="needs-human-decision",
                                                        note="#7 is still open")]})
        session = self.sess(analyze=[{"write": {f"{S.SPECS}/analysis.md": waiting_analysis()},
                                      "structured": S.result()}])
        rc = self.run4(ld, session=session)
        self.assertEqual(rc, driver.EXIT_NEEDS_HUMAN, self.w.out.getvalue())
        self.assertEqual(self.state()["stop"]["reason"], SR.PLAN_GATE.value)
        self.assertEqual(len([c for c in ld.calls if c["situation"] == SR.PLAN_GATE.value]), 1)
        self.assertEqual([c for c in self.w.gh_calls() if c["argv"][:2] == ["api", f"repos/{REPO}/issues/{DEP}"]],
                         [])

    def test_below_stage_4_nothing_waits(self):
        env = types.SimpleNamespace(stage=3, config=S.config(features={SWITCH: True}))
        self.assertFalse(driver._prerequisite_wait_on(env))
        self.assertTrue(driver._prerequisite_wait_on(types.SimpleNamespace(stage=4, config=env.config)))

    def test_the_analyze_task_names_the_numbers_only_with_the_switch(self):
        """The stage-4 analyze task asks for `prerequisite: open — #d` only with the switch in effect (its
        {{allowance:analyze.prerequisite-numbers}} is empty off: the text of before, byte for byte)."""
        off, on = instructions.task_text("analyze", 4), instructions.task_text("analyze", 4, (SWITCH,))
        self.assertNotIn("{{", off + on)
        self.assertNotIn("prerequisite: open — #d", off)
        self.assertIn("prerequisite: open — #d, #e", on)
        self.assertEqual(on.replace(policyallowance.explain("analyze.prerequisite-numbers", {"switches": (SWITCH,)}),
                                    ""), off)
        self.assertEqual(instructions.task_text("analyze", 3, (SWITCH,)), instructions.task_text("analyze", 3))
        cfg = S.config(features={SWITCH: True})
        self.assertIn(SWITCH, driver._text_switches(types.SimpleNamespace(stage=4, config=cfg)))
        self.assertNotIn(SWITCH, driver._text_switches(types.SimpleNamespace(stage=3, config=cfg)))
        self.assertNotIn(SWITCH, driver._text_switches(types.SimpleNamespace(stage=4, config=S.config())))


if __name__ == "__main__":
    unittest.main()
