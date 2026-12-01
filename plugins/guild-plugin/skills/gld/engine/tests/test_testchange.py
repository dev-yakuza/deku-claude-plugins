"""E9-2 (stage-4 scope §2.10 H21, VB5): base verification files a human allows an Issue to modify — TT1–TT4.

Git facts on a temporary repository; no process of the repository, no LLM, no network.
"""

import copy
import os
import unittest

from gxengine import cli, codes, gitops, procedure, repoconfig, runner, schema, testchange
from tests import test_runner_stage3 as S3

NOW = "2026-11-25T01:02:03Z"
NOTE = "the signature of fetch() changed (human: JK)"
TEST = "test/a_test.sh"
R = testchange.Refused


class Args(unittest.TestCase):
    def test_a_plain_request(self):
        self.assertIsNone(testchange.args_problem("rerun", "transform", [TEST, "goldens/b.png"], NOTE))

    def test_plan_and_replan_name_no_step(self):
        """1.0.4 (audit C, #1946): the human gives the allowance with the plan / replan answer, before the work step."""
        for answer in ("plan", "replan"):
            with self.subTest(answer=answer):
                self.assertIsNone(testchange.args_problem(answer, None, [TEST], NOTE))
                self.assertIn("--step", testchange.args_problem(answer, "transform", [TEST], NOTE))
                self.assertTrue(testchange.args_problem(answer, None, ["test/*.sh"], NOTE))
                self.assertTrue(testchange.args_problem(answer, None, [TEST], " "))

    def test_tt3_anything_else_is_refused_before_detaching(self):
        for answer, step, paths, note in (
                ("escalate", "transform", [TEST], NOTE), ("continue", "transform", [TEST], NOTE), (None, "transform", [TEST], NOTE),
                ("approve", None, [TEST], NOTE), ("close-as-decided", None, [TEST], NOTE), ("skip", None, [TEST], NOTE),
                ("rerun", None, [TEST], NOTE), ("rerun", "", [TEST], NOTE), ("rerun", "transform", [TEST], ""),
                ("rerun", "transform", [TEST], "  \n"), ("rerun", "transform", [], NOTE),
                ("rerun", "transform", ["test/*.sh"], NOTE), ("rerun", "transform", ["test/a?_test.sh"], NOTE),
                ("rerun", "transform", ["test/"], NOTE), ("rerun", "transform", ["/etc/hosts"], NOTE),
                ("rerun", "transform", ["../a"], NOTE), ("rerun", "transform", ["test//a"], NOTE),
                ("rerun", "transform", ["./test/a"], NOTE), ("rerun", "transform", [""], NOTE),
                ("rerun", "transform", ["a\\b"], NOTE), ("rerun", "transform", ["a\nb"], NOTE),
                ("rerun", "transform", [TEST, TEST], NOTE)):
            with self.subTest(answer=answer, step=step, paths=paths, note=note):
                self.assertTrue(testchange.args_problem(answer, step, paths, note))

    def test_tt4_a_leader_field_only_where_a_leader_decides_a_rerun(self):
        """TT4 until 1.1.2: no leader field at all. 1.1.3 (jli #274, human decision 2026-12-01): `allow_test_changes`
        in exactly the answer schemas of codes.TEST_CHANGE_SITUATIONS (the envelope also serves other needs_leader
        calls, where `{test_change_bases}` comes out empty and drops it)."""
        def keys(x):
            if isinstance(x, dict):
                for k, v in x.items():
                    yield k
                    yield from keys(v)
            elif isinstance(x, list):
                for v in x:
                    yield from keys(v)
        with_field = {codes.leader_answer_schemas(4)[s] for s in codes.TEST_CHANGE_SITUATIONS}
        for name in set(codes.leader_answer_schemas(4).values()):
            got = [k for k in keys(schema.load_schema(name)) if "allow" in k or "test_change" in k]
            self.assertEqual(got, ["allow_test_changes"] if name in with_field else [], name)

    def test_leader_entries(self):
        ok = [{"path": TEST, "basis": "moved", "ac": None, "reason": "moved to test/b_test.sh"},
              {"path": "test/c_test.sh", "basis": "issue-requires", "ac": 3, "reason": "AC 3 removes the old API"}]
        self.assertIsNone(testchange.leader_problem("rerun", ok))
        for answer in ("replan", "plan"):
            self.assertIsNone(testchange.leader_problem(answer, ok[:1]))
        for answer, grants in (("escalate", ok), ("approve", ok), ("rerun", []), ("rerun", None),
                               ("rerun", [dict(ok[0], ac=1)]), ("rerun", [dict(ok[1], ac=None)]),
                               ("rerun", [dict(ok[1], ac=True)]), ("rerun", [dict(ok[1], ac="3")]),
                               ("rerun", [dict(ok[0], basis="dismissed")]), ("rerun", [dict(ok[0], reason=" ")]),
                               ("rerun", [dict(ok[0], path="test/*.sh")]), ("rerun", [dict(ok[0], path="/etc/x")]),
                               ("rerun", [ok[0], ok[0]])):
            with self.subTest(answer=answer, grants=grants):
                self.assertTrue(testchange.leader_problem(answer, grants))


class Apply(S3.Base):
    BASE_FILES = {TEST: "true\n", "goldens/b.txt": "b\n", "src/a.txt": "bug\n", "test/old_net_test.sh": "true\n"}

    def setUp(self):
        super().setUp()
        self.cfg = self.config()
        self.state = {"format": 1, "stop": {"status": "needs_human", "reason": "blocked", "step": "fix", "attempt": 1,
                                             "at": NOW, "note": ""}}

    def apply(self, paths, note=NOTE, step="fix", state=None, owned=None, proc=None, config=None, **kw):
        return testchange.apply(self.state if state is None else state, paths, note, step=step,
                                procedure=proc or self.procedure, config=config or self.cfg, ctx=self.ctx,
                                owned=owned or {"reproduce": {}, "safety-net": {}}, now=NOW, **kw)

    def refused(self, paths, **kw):
        before = copy.deepcopy(self.state)
        with self.assertRaises(R):
            self.apply(paths, **kw)
        self.assertEqual(self.state, before, "TT3: the state is unchanged")

    def test_tt1_the_state_and_the_log(self):
        events = self.apply([TEST, "goldens/b.txt"])
        self.assertEqual([e for e, _ in events], ["test-change-allowed"])
        self.assertEqual((events[0][1]["who"], events[0][1]["data"]["paths"]), ("human", ["goldens/b.txt", TEST]))
        rows = self.state["allowed_test_changes"]
        self.assertEqual([r["path"] for r in rows], [TEST, "goldens/b.txt"])
        self.assertEqual({r["at"] for r in rows}, {NOW})
        self.assertNotIn(NOTE, str(rows), "the text is in leader-decision.md, the state has its hash")
        self.assertEqual(testchange.allowed(self.state), ["goldens/b.txt", TEST])
        sch = schema.load_schema("state")
        self.assertEqual(schema.errors(rows, dict(sch["properties"]["allowed_test_changes"], **{"$defs": sch["$defs"]})), [])

    def test_a_second_allowance_adds_and_keeps_the_first(self):
        self.apply([TEST])
        first = copy.deepcopy(self.state["allowed_test_changes"][0])
        self.apply([TEST, "goldens/b.txt"], note="again")
        self.assertEqual(self.state["allowed_test_changes"][0], first)
        self.assertEqual(testchange.allowed(self.state), ["goldens/b.txt", TEST])

    def test_both_stops_and_nothing_else(self):
        self.state["stop"]["reason"] = "on-fail-exceeded"
        self.apply([TEST])
        for over in ({"reason": "base-red"}, {"reason": "infra-stop"}, {"status": "needs_leader"}):
            with self.subTest(over=over):
                st = {"stop": dict(self.state["stop"], **over)}
                with self.assertRaises(R):
                    self.apply([TEST], state=st)
                self.assertNotIn("allowed_test_changes", st)
        with self.assertRaises(R):
            self.apply([TEST], state={})

    def test_plan_at_a_plan_gate_and_replan_at_a_blocked_stop(self):
        """1.0.4 (audit C, word_app #1946): the files a human allows with the plan / replan answer are registered —
        the same checks per file; only the stop each answer answers differs, and no step is named."""
        for answer, reason, step in (("plan", "plan-gate", "plan"), ("replan", "blocked", "fix"),
                                     ("replan", "on-fail-exceeded", "fix")):
            with self.subTest(answer=answer, reason=reason):
                st = {"stop": dict(self.state["stop"], reason=reason, step=step)}
                events = self.apply([TEST], step=None, state=st, answer=answer)
                self.assertEqual(testchange.allowed(st), [TEST])
                self.assertEqual((events[0][1]["step"], events[0][1]["data"]["answer"]), (step, answer))
        for answer, reason in (("plan", "blocked"), ("plan", "on-fail-exceeded"), ("replan", "plan-gate"),
                               ("rerun", "plan-gate"), ("plan", "base-red")):
            with self.subTest(answer=answer, reason=reason):
                st = {"stop": dict(self.state["stop"], reason=reason)}
                with self.assertRaises(R):
                    self.apply([TEST], step=None if answer != "rerun" else "fix", state=st, answer=answer)
                self.assertNotIn("allowed_test_changes", st)
        st = {"stop": dict(self.state["stop"], reason="plan-gate", status="needs_leader")}
        with self.assertRaises(R):
            self.apply([TEST], step=None, state=st, answer="plan")
        st = {"stop": dict(self.state["stop"], reason="plan-gate")}
        for path in ("src/a.txt", "test/none_test.sh"):              # the per-file checks are the same
            with self.subTest(path=path), self.assertRaises(R):
                self.apply([path], step=None, state=st, answer="plan")
        raw = self.procedure.to_json()
        raw["steps"] = [s for s in raw["steps"] if s["id"] != "verification-frozen"]
        # 1.1.6 (F4): a plan onto a template without verification-frozen takes it too (the gate freezes tests there)
        self.apply([TEST], step=None, state=st, answer="plan", proc=procedure.Procedure(raw))
        self.assertEqual(testchange.allowed(st), [TEST])

    def test_tt3_files_that_cannot_be_allowed(self):
        os.symlink("a_test.sh", os.path.join(self.wt, "test", "link_test.sh"))
        self.put_files({"test/new_test.sh": "true\n"})
        for path, why in (("test/none_test.sh", "absent"), ("test/new_test.sh", "only on the branch"),
                          ("src/a.txt", "no verification rule"), ("test", "a folder"), ("test/*_test.sh", "a glob"),
                          ("test/link_test.sh", "not on the base")):
            with self.subTest(why=why):
                self.refused([path])
        self.refused([TEST, "src/a.txt"])        # one bad path refuses them all

    def test_a_link_of_the_base_is_no_regular_file(self):
        os.symlink("a_test.sh", os.path.join(self.repo.path, "test", "link_test.sh"))
        self.ctx.base_sha = self.repo.commit("link on the base")
        self.refused(["test/link_test.sh"])

    def test_tt3_a_safety_net_file_is_never_allowed(self):
        self.refused(["test/old_net_test.sh"], owned={"reproduce": {}, "safety-net": {"test/old_net_test.sh": "a" * 40}})
        # an ordinary test under the same glob that the safety-net step does not own is no safety net
        self.apply(["test/old_net_test.sh"])

    def test_only_a_work_step(self):
        for step in ("verification-frozen", "no-such-step", "repro-red"):
            with self.subTest(step=step):
                self.refused([TEST], step=step)

    def test_f4_a_procedure_without_the_frozen_run_takes_a_humans_allowance(self):
        """1.1.6 (F4): the commit gate and the safety-net checks freeze base tests in every template — a human's
        allowance on feature / bug / safety-net is no longer refused for "its tests are not frozen"."""
        raw = self.procedure.to_json()
        raw["steps"] = [s for s in raw["steps"] if s["id"] != "verification-frozen"]
        self.apply([TEST], proc=procedure.Procedure(raw))
        self.assertEqual(testchange.allowed(self.state), [TEST])

    def test_f4_a_human_allowance_at_the_done_gate(self):
        st = {"stop": dict(self.state["stop"], reason="done-gate", step="done-gate")}
        self.apply([TEST], state=st)
        self.assertEqual(testchange.allowed(st), [TEST])
        self.assertIsNone(testchange.args_problem("rerun", "fix", [TEST], NOTE))
        st = {"stop": dict(self.state["stop"], reason="done-gate", step="done-gate")}
        with self.assertRaises(R):
            self.apply([TEST], step=None, state=st, answer="replan")

    def test_f4_a_test_the_gate_lists_without_a_verification_rule(self):
        self.refused(["src/a.txt"])
        self.apply(["src/a.txt"], removals={"src/a.txt": {"removed": 3, "unmoved": 0}})
        self.assertEqual(testchange.allowed(self.state), ["src/a.txt"])

    def test_f7_a_file_deleted_on_the_branch_is_refused_at_once(self):
        self.put_files({TEST: None}, "the whole test file goes")
        with self.assertRaises(R) as cm:
            self.apply([TEST])
        self.assertIn("deleted on the branch", str(cm.exception))
        self.assertIn("never delete it", str(cm.exception))

    def test_a_reason_is_needed_here_too(self):
        self.refused([TEST], note=" ")


PLUGIN_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))))
OLD_DART = "void main() {\n  test('old', () {\n    expect(a(), 1);\n    expect(b(), 2);\n    expect(c(), 3);\n  });\n" \
           "  test('stays', () {\n    expect(d(), 4);\n  });\n}\n"
MOVED_CASE = "  test('old', () {\n    expect(a(), 1);\n    expect(b(), 2);\n    expect(c(), 3);\n  });\n"


class LeaderApply(S3.Base):
    """1.1.3 (jli #274): the leader's allowance, checked on the branch — `moved` with the commit gate's own
    `--test-removals`, `issue-requires` against the analysis' AC ids — through the same apply()."""
    BASE_FILES = {"test/old_test.dart": OLD_DART, "src/a.txt": "bug\n", "test/c_test.dart": OLD_DART}

    def setUp(self):
        super().setUp()
        self.cfg = self.config()
        self.state = {"format": 1, "stop": {"status": "needs_leader", "reason": "on-fail-exceeded", "step": "fix",
                                             "attempt": 1, "at": NOW, "note": ""}}

    def grant(self, path="test/old_test.dart", basis="moved", ac=None, reason="moved into test/url_test.dart"):
        return {"path": path, "basis": basis, "ac": ac, "reason": reason}

    def apply(self, grants, answer="rerun", acs=(), state=None, proc=None):
        removals = testchange.test_removals(self.ctx, PLUGIN_ROOT) if any(g["basis"] == "moved" for g in grants) else {}
        return testchange.apply(self.state if state is None else state, [g["path"] for g in grants], "the note",
                                step=None, procedure=proc or self.procedure, config=self.cfg, ctx=self.ctx,
                                owned={"reproduce": {}, "safety-net": {}}, now=NOW, answer=answer,
                                who=codes.Actor.LEADER.value, grants=grants, removals=removals, acs=list(acs))

    def refused(self, grants, text, **kw):
        before = copy.deepcopy(self.state)
        with self.assertRaises(R) as cm:
            self.apply(grants, **kw)
        self.assertIn(text, str(cm.exception))
        self.assertEqual(self.state, before, "nothing changed")

    def move(self, copy_text=MOVED_CASE):
        self.put_files({"test/url_test.dart": "void main() {\n" + copy_text + "}\n"}, "the copies")
        self.put_files({"test/old_test.dart": OLD_DART.replace(MOVED_CASE, "")}, "the originals go")

    def test_274_a_verified_move_is_recorded_with_the_leader_as_source(self):
        """No needs_human stop and no verification-frozen run are needed: the leader decides at its own call."""
        self.move()
        raw = self.procedure.to_json()
        raw["steps"] = [s for s in raw["steps"] if s["id"] != "verification-frozen"]
        events = self.apply([self.grant()], proc=procedure.Procedure(raw))
        self.assertEqual(testchange.allowed(self.state), ["test/old_test.dart"])
        row = self.state["allowed_test_changes"][0]
        self.assertEqual((row["by"], row["basis"], row["ac"], row["reason"]),
                         ("leader", "moved", None, "moved into test/url_test.dart"))
        self.assertEqual((events[0][0], events[0][1]["who"]), ("test-change-allowed", "leader"))
        self.assertEqual(events[0][1]["data"]["grants"], [{"path": "test/old_test.dart", "basis": "moved", "ac": None}])
        self.assertEqual(testchange.leader_grants(self.state), [{"path": "test/old_test.dart", "basis": "moved",
                                                                 "ac": None, "reason": "moved into test/url_test.dart"}])
        sch = schema.load_schema("state")
        self.assertEqual(schema.errors(self.state["allowed_test_changes"],
                                       dict(sch["properties"]["allowed_test_changes"], **{"$defs": sch["$defs"]})), [])

    def test_moved_is_refused_when_a_deleted_assertion_has_no_copy(self):
        self.move(MOVED_CASE.replace("    expect(c(), 3);\n", ""))
        self.refused([self.grant()], "1 of the 3 assertion line(s)")

    def test_moved_is_refused_when_nothing_was_removed_yet(self):
        self.refused([self.grant()], "no assertion line of it was removed")

    def test_issue_requires_needs_an_ac_of_the_analysis(self):
        self.put_files({"test/c_test.dart": "void main() {\n}\n"}, "AC 2 drops the old API's tests")
        g = self.grant("test/c_test.dart", "issue-requires", 9, "AC 9 says so")
        self.refused([g], "acceptance criterion #9 is not in the analysis", acs=[1, 2])
        self.apply([dict(g, ac=2, reason="AC 2 removes the old API")], acs=[1, 2])
        self.assertEqual(self.state["allowed_test_changes"][0]["ac"], 2)

    def test_a_leader_allows_verification_files_only(self):
        for path in ("src/a.txt", "test/none_test.dart", "test/new_test.dart"):
            with self.subTest(path=path):
                self.refused([self.grant(path, "issue-requires", 1, "r")], path, acs=[1])

    def test_f3_issue_requires_covers_any_verification_file_moved_tests_only(self):
        """1.1.6 (F3): W#1946's goldens, J#232 / J#233's ci.yml — an acceptance criterion that requires the change of
        a golden / runner / CI file is the leader's to allow (issue-requires); `moved` stays a test-file basis."""
        self.put_files({"goldens/b.txt": "b\n", "compare.json": "{}\n"}, "more verification files")
        self.ctx.base_sha = gitops.head(self.ctx)
        cfg = self.cfg
        for path in ("goldens/b.txt", "compare.json"):
            with self.subTest(path=path):
                st = {"stop": self.state["stop"]}
                testchange.apply(st, [path], "n", step=None, procedure=self.procedure, config=cfg, ctx=self.ctx,
                                 owned={"reproduce": {}, "safety-net": {}}, now=NOW, answer="rerun",
                                 who=codes.Actor.LEADER.value, grants=[self.grant(path, "issue-requires", 1, "AC 1")],
                                 acs=[1])
                self.assertEqual(testchange.allowed(st), [path])
                with self.assertRaises(R) as cm:
                    testchange.apply({"stop": self.state["stop"]}, [path], "n", step=None, procedure=self.procedure,
                                     config=cfg, ctx=self.ctx, owned={"reproduce": {}, "safety-net": {}}, now=NOW,
                                     answer="rerun", who=codes.Actor.LEADER.value, grants=[self.grant(path)],
                                     removals={})
                self.assertIn("`moved` is for test files", str(cm.exception))

    def test_f7_moved_for_a_deleted_file_is_refused_at_once(self):
        self.put_files({"test/url_test.dart": "void main() {\n" + MOVED_CASE + "}\n"}, "the copies")
        self.put_files({"test/old_test.dart": None}, "the whole file goes")
        self.refused([self.grant()], "deleted on the branch")

    def test_no_gate_no_verdict(self):
        self.move()
        for root in ("/nonexistent", "relative", None):
            with self.subTest(root=root), self.assertRaises(R):
                testchange.test_removals(self.ctx, root)


class Frozen(S3.Base):
    """The run: only the CONTENT of an allowed file may change."""
    BASE_FILES = {TEST: "true\n", "test/b_test.sh": "true\n", "goldens/b.txt": "b\n"}

    def frozen(self, allowed=(), stage=4):
        self.n = getattr(self, "n", 0) + 1
        return self.run_s3("verification-frozen", attempt=self.n, stage=stage, allowed_test_changes=tuple(allowed))

    def violations(self, r):
        return [(v["change"], v["path"]) for v in r.run["paths_check"]["violations"]]

    def test_tt1_an_allowed_content_change_passes(self):
        self.put_files({TEST: "true # new signature\n"})
        self.assertFailed(self.frozen(), S3.CF.VERIFICATION_CHANGED)
        r = self.frozen([TEST])
        self.assertDone(r)
        self.assertIn("content changes a human allowed (E9-2):", self.log("verification-frozen", attempt=2))
        self.assertNotIn("queue_wait_s", r.run, "git facts never wait")

    def test_tt2_another_file_is_still_a_violation(self):
        self.put_files({TEST: "x\n", "test/b_test.sh": "x\n"})
        r = self.frozen([TEST])
        self.assertFailed(r, S3.CF.VERIFICATION_CHANGED)
        self.assertEqual(self.violations(r), [("modified", "test/b_test.sh")])

    def test_tt2_deleted_renamed_retyped_remade(self):
        self.put_files({TEST: None})
        self.assertEqual(self.violations(self.frozen([TEST])), [("deleted", TEST)])
        self.repo.git("reset", "-q", "--hard", self.base, cwd=self.wt)
        self.repo.git("mv", TEST, "src_a_test.sh", cwd=self.wt)
        self.repo.commit("move", cwd=self.wt)
        self.assertEqual(self.violations(self.frozen([TEST, "src_a_test.sh"])), [("renamed", "src_a_test.sh")])
        self.repo.git("reset", "-q", "--hard", self.base, cwd=self.wt)
        os.unlink(os.path.join(self.wt, TEST))
        os.symlink("b_test.sh", os.path.join(self.wt, TEST))
        self.repo.commit("link", cwd=self.wt)
        self.assertEqual(self.violations(self.frozen([TEST])), [("type-changed", TEST)])
        self.repo.git("reset", "-q", "--hard", self.base, cwd=self.wt)
        os.chmod(os.path.join(self.wt, TEST), 0o755)
        self.repo.commit("mode", cwd=self.wt)
        self.assertEqual(self.violations(self.frozen([TEST])), [("modified", TEST)], "a mode is not the content")

    def test_the_list_changes_nothing_below_it(self):
        self.put_files({"test/new_test.sh": "true\n"})
        self.assertDone(self.frozen([TEST]))
        self.assertEqual(runner.frozen_violations(self.ctx, self.config(), gitops.head(self.ctx), allowed=["test/none"]), [])


OLD = "tests/old_test.py"
NET = "test/a_net_test.sh"


def grant(path, basis="moved", ac=None, by="leader"):
    row = {"path": path, "at": NOW, "note_sha256": "e" * 64}
    if by == "leader":
        row.update(by="leader", basis=basis, ac=ac, reason="the cases moved")
    return row


class RemovalAllowances(unittest.TestCase):
    """1.1.4 (jli #274): which allowances of THIS Issue the safety-net path checks may leave out."""

    def test_bases_humans_and_moved_while_still_a_move(self):
        state = {"allowed_test_changes": [grant("a.test.ts"), grant("b.test.ts", "issue-requires", 2),
                                          grant("c.test.ts", by="human"), grant("d.test.ts")]}
        removals = {"a.test.ts": {"removed": 3, "unmoved": 0}, "d.test.ts": {"removed": 3, "unmoved": 1}}
        # 1.1.6 (F4): a human's allowance counts too (the check still asks removed_only)
        self.assertEqual(testchange.removal_allowances(state, removals), ["a.test.ts", "b.test.ts", "c.test.ts"])
        self.assertEqual(testchange.removal_allowances(state, {}), ["b.test.ts", "c.test.ts"],
                         "no verdict: moved does not hold")
        self.assertEqual(testchange.removal_allowances({}, removals), [], "another Issue's state: nothing")


class RemovedOnly(S3.Base):
    BASE_FILES = {"src/a.txt": "bug\n", OLD: "a\nb\nc\nd\n"}

    def test_a_removal_and_nothing_else(self):
        head = lambda: gitops.head(self.ctx)                                    # noqa: E731
        self.assertFalse(gitops.removed_only(self.ctx, OLD, head()), "unchanged is no removal")
        self.put_files({OLD: "a\nd\n"})
        self.assertTrue(gitops.removed_only(self.ctx, OLD, head()))
        for text in ("a\nX\n", "a\nb\nc\nd\ne\n", "d\na\n", "a\nb\nc\nd\n\n"):
            with self.subTest(text=text):
                self.put_files({OLD: text})
                self.assertFalse(gitops.removed_only(self.ctx, OLD, head()))
        self.put_files({OLD: None})
        self.assertFalse(gitops.removed_only(self.ctx, OLD, head()), "a deletion is not a content removal")
        self.assertFalse(gitops.removed_only(self.ctx, "tests/absent.py", head()))
        self.repo.git("reset", "-q", "--hard", self.base, cwd=self.wt)
        self.repo.write(OLD, "a\n", cwd=self.wt)
        os.chmod(os.path.join(self.wt, OLD), 0o755)
        self.repo.commit("mode", cwd=self.wt)
        self.assertFalse(gitops.removed_only(self.ctx, OLD, head()), "another mode")

    def test_f10_an_import_line_may_change_with_the_removal(self):
        """1.1.6 (F10): `import { t, withBase }` → `import { t }` (jli: the removed tests were withBase's last use) —
        the commit gate and verification-frozen took it, removed_only alone refused it."""
        path = "src/i18n/__tests__/utils.test.ts"
        base = ("import { describe, expect, it } from 'vitest';\nimport { t, withBase } from '../utils';\n\n"
                "describe('t', () => {\n  it('a', () => expect(t('a')).toBe('a'));\n});\n"
                "describe('withBase', () => {\n  it('b', () => expect(withBase('/x')).toBe('/b/x'));\n});\n")
        self.put_files({path: base}, "the base test")
        self.ctx.base_sha = gitops.head(self.ctx)
        moved = base.replace("import { t, withBase } from '../utils';", "import { t } from '../utils';").replace(
            "describe('withBase', () => {\n  it('b', () => expect(withBase('/x')).toBe('/b/x'));\n});\n", "")
        self.put_files({path: moved})
        self.assertTrue(gitops.removed_only(self.ctx, path, gitops.head(self.ctx)))
        for bad in (moved + "it('new', () => expect(1).toBe(1));\n",                   # an added non-import line
                    moved.replace("toBe('a')", "toBe('b')")):                           # a changed assertion
            with self.subTest(bad=bad[-40:]):
                self.put_files({path: bad})
                self.assertFalse(gitops.removed_only(self.ctx, path, gitops.head(self.ctx)))
        for line, imp in (("import 'package:x/y.dart';", True), ("export { a } from './a';", True),
                          ("from os import path", True), ("export 'src/a.dart';", True),
                          ("expect(importer()).toBe(1);", False), ("const fromage = 1;", False),
                          ("export const x = 1;", False)):
            self.assertEqual(bool(gitops.IMPORT_LINE_RE.match(line.encode())), imp, line)


class NetScopeRemovals(S3.Base):
    """1.1.4 (jli #274): safety-net-proof `net-scope` leaves out a base test file a leader allowance of this Issue
    covers while the branch only removes lines from it — that path only, nothing else of the check changes."""
    BASE_FILES = {"src/a.txt": "bug\n", OLD: "a\nb\nc\n", "tests/other_test.py": "x\ny\n"}

    def proof(self, outside, allowed=(), n=1):
        return self.run_s3("safety-net-proof", [NET], outside=outside, attempt=n, stage=4,
                           allowed_test_removals=tuple(allowed))

    def test_an_allowed_removal_is_not_outside(self):
        self.put_files({NET: "grep -q bug src/a.txt\n", OLD: "a\nc\n"})
        self.assertFailed(self.proof([OLD]), S3.CF.NET_SCOPE)                         # 1.1.3: the wall
        r = self.proof([OLD], [OLD], n=2)
        self.assertDone(r)
        self.assertEqual(r.run["evidence"]["scope"]["test_removals"], [OLD])
        self.assertEqual(r.run["evidence"]["scope"]["outside"], [])
        self.assertIn(OLD, self.log("safety-net-proof", attempt=2))
        self.assertEqual([f["path"] for f in r.run["evidence"]["overlay"]["files"]], [NET], "never overlaid")
        r3 = self.proof([], n=3)
        self.assertNotIn("test_removals", r3.run["evidence"]["scope"])

    def test_another_path_or_another_change_still_fails(self):
        self.put_files({NET: "grep -q bug src/a.txt\n", OLD: "a\nc\n", "tests/other_test.py": "x\n"})
        r = self.proof([OLD, "tests/other_test.py"], [OLD])
        self.assertFailed(r, S3.CF.NET_SCOPE)
        self.assertEqual(r.run["evidence"]["scope"]["outside"], ["tests/other_test.py"])
        self.repo.git("reset", "-q", "--hard", self.base, cwd=self.wt)
        self.put_files({NET: "grep -q bug src/a.txt\n", OLD: "a\nc\nweaker\n"})       # not a removal only
        self.assertFailed(self.proof([OLD], [OLD], n=2), S3.CF.NET_SCOPE)
        self.repo.git("reset", "-q", "--hard", self.base, cwd=self.wt)
        self.put_files({NET: "grep -q bug src/a.txt\n", OLD: None})                       # a deletion
        self.assertFailed(self.proof([OLD], [OLD], n=3), S3.CF.NET_SCOPE)

    def test_a_net_file_on_the_base_still_fails(self):
        self.repo.write("test/old_net_test.sh", "true\n")
        self.ctx.base_sha = self.base = self.repo.commit("old net")
        self.repo.git("reset", "-q", "--hard", self.base, cwd=self.wt)
        self.put_files({"test/old_net_test.sh": "true # weaker\n", OLD: "a\n"})
        r = self.run_s3("safety-net-proof", ["test/old_net_test.sh"], outside=[OLD], stage=4,
                        allowed_test_removals=(OLD,))
        self.assertFailed(r, S3.CF.NET_SCOPE)
        self.assertEqual(r.run["evidence"]["overlay"]["existed"], ["test/old_net_test.sh"])

    def test_repro_red_is_unchanged(self):
        self.put_files({"test/a_test.sh": S3.REGRESSION, OLD: "a\n"})
        r = self.run_s3("repro-red", ["test/a_test.sh"], outside=[OLD], stage=4, allowed_test_removals=(OLD,))
        self.assertFailed(r, S3.CF.REPRO_SCOPE)


class NoProductionRemovals(S3.Base):
    """1.1.4 (jli #274): no-production-change leaves out the same path under the same rule; production code and every
    other change still count."""
    BASE_FILES = {"src/a.txt": "bug\n", OLD: "a\nb\nc\n", "tests/other_test.py": "x\ny\n"}

    def check(self, allowed=(), n=1):
        return self.run_s3("no-production-change", attempt=n, stage=4, allowed_test_removals=tuple(allowed))

    def violations(self, r):
        self.assertFailed(r, S3.CF.PRODUCTION_CHANGED)
        return [(v["change"], v["path"]) for v in r.run["paths_check"]["violations"]]

    def test_an_allowed_removal_is_no_production_change(self):
        self.put_files({NET: "true\n", OLD: "a\n"})
        self.assertEqual(self.violations(self.check()), [("modified", OLD)])
        r = self.check([OLD], n=2)
        self.assertDone(r)
        self.assertIn("not counted — lines only removed from base test files", self.log("no-production-change", attempt=2))

    def test_production_and_other_changes_still_count(self):
        self.put_files({NET: "true\n", OLD: "a\n", "src/a.txt": "changed\n", "tests/other_test.py": "x\n"})
        self.assertEqual(self.violations(self.check([OLD])), [("modified", "src/a.txt"), ("modified", "tests/other_test.py")])
        self.put_files({OLD: "a\nnew\n"})
        self.assertIn(("modified", OLD), self.violations(self.check([OLD], n=2)))
        self.put_files({OLD: None})
        self.assertIn(("deleted", OLD), self.violations(self.check([OLD], n=3)))


class Config(unittest.TestCase):
    def test_a_repository_without_rules_has_nothing_to_allow(self):
        raw = copy.deepcopy(S3.CONFIG)
        raw["path_rules"] = [r for r in raw["path_rules"] if r["kind"] != "verification"]
        self.assertEqual(repoconfig.RepoConfig(raw).matches("verification", TEST), [])

    def test_cli_and_engine_agree(self):
        """The same function decides before detaching (cli._stage4_problem) and under the lock."""
        self.assertIs(cli.testchange, testchange)


class Allowances(unittest.TestCase):
    def test_every_applied_allowance_as_the_judges_see_it(self):                     # 1.1.5 (jli #283)
        state = {"allowed_test_changes": [
            {"path": "a.test.ts", "at": "t", "note_sha256": "e" * 64, "by": "leader", "basis": "issue-requires",
             "ac": 1, "reason": "AC 1 deletes them"},
            {"path": "b.test.ts", "at": "t", "note_sha256": "e" * 64}]}
        self.assertEqual(testchange.allowances(state), [
            {"path": "a.test.ts", "by": "leader", "basis": "issue-requires", "ac": 1, "reason": "AC 1 deletes them"},
            {"path": "b.test.ts", "by": "human", "basis": None, "ac": None, "reason": None}])
        self.assertEqual(testchange.allowances({}), [])


if __name__ == "__main__":
    unittest.main()
