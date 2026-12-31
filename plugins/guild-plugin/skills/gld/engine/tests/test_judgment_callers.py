"""1.2.0 D1 (plan-e-3 §2.3 D1, migration-plan ③-d): the steps / apps places that judged the level themselves call
policy.judgment now — leader.allowed_answers (the narrowing, both seats' rows, the risk-high lift, close-risk),
driver._leader_turn (not-reproduced, D9) and driver._detect_* (the irreversible grade).

Same behaviour, checked two ways:
  * Before: tests/test_policy_judgment's matrices ask the call path (leader.allowed_answers, driver._is_not_reproduced
    …) and policy.judgment the same questions. Their rows — every question with the call path's answer — are pinned
    here as one sha256 per matrix, computed on the engine before D1 (feat/gld-1.2.0 832e0e37). A changed digest is an
    answer of the call path that is not the one of before (or a matrix that changed: then recompute it on a commit
    before the change and say so).
  * Beside: the core / infra copies the policy layer may not be imported from (lifecycle.allowed_answers,
    statemachine.stop_status / escalate_only, RepoConfig.irreversible_level) stay, and the driver's new calls give
    their answers (Grade, ToHuman).
No LLM, no network, no git. The digests take about 20 s (the P-d matrices).
"""

import ast
import hashlib
import inspect
import json
import textwrap
import unittest
from types import SimpleNamespace

from gxengine import codes, driver, leader, repoconfig, statemachine
from gxengine.policy import judgment as J
from tests import test_policy_judgment as PJ

SR = codes.StopReason

BEFORE_D1 = {
    "leader": (54423, "63c47d2711df113d65822142120e216781cdac7fd292fb4c2a38b6f0a405b14b"),
    "human": (5328, "90615b63411cb9b02d0e4efecbc3acbe9089ae2391db99bb7274ad0b5832800d"),
    "stops": (272, "91490929c1d7736bcd310edcf7df174bf5b27135f914dadf26561e868f0bcfba"),
    "not-reproduced": (144, "3a64b324f6955f50d52560b437518bd26affb532bdeae22250c64f39fade448c"),
    "kinds": (80, "5f1b819f1eeae16c6c751fa2729fa4030729c4db1ae9207d02e154a8882bf17f"),
    "grade": (140, "8345bfb9799b566123c6c2b501154fa65fb1366c3ef39f147b4e16f9ce4f58be"),
    "irreversible": (12528, "c58cf7f28d914d8078b5ab201a0a143240fd282e91895c2985507ea9f3bcb368"),
}
"""(rows, sha256 of the rows) of each test_policy_judgment matrix on the engine before D1."""
AFTER_L2 = {
    "leader": (54767, "f12f47d172919d9101a563b3e098c401067c983ca12aaf6e9b699047858ff33f"),
    "human": (5472, "1c21a05d3078a9dcb2949fc7dabef76fd2d1ba1b02b95fa971227023155e1381"),
    "stops": (278, "20fbc56fef0436a76968391760124891528bb9a0f280c6aa821ba4b388246ca5"),
}
"""1.2.0 L2: the matrices that grew by the new situation limit-reached (stage 3+). Without its rows they are the
ones of BEFORE_D1 (_without_limit_reached), so every answer of before stays."""
AFTER_H1 = {
    "leader": (54767, "0815ae663ab17831e6b47043576aeddb755cb8a63774b9c9643393f15c4e3f80"),
    "human": (5480, "c92e3c9f60e072eff1cf0093882a70346a2e71bd1b19e9892d7f524d3a582f55"),
}
"""1.2.0 H1: the human's step-removal-request row has no `skip` when no step may be skipped (a removal request of a
template step — the human's skip names one, else resume refuses it), in both places (lifecycle, Allowed.human_answers);
the human matrix has 8 removal-request rows more (a catalog step, a template step, a mandatory one). Without the
human's step-removal-request rows (_without_removal_human) the matrices are KEPT_H1 — the same digest on the engine
before H1 (feat/gld-1.2.0 3047363c, whose matrices were AFTER_L2 / BEFORE_D1), so every other answer stays."""
KEPT_H1 = {
    "leader": (54689, "7e72c93ecb9021e195748e146f8ab3d07b97489d4dce2e17b5aeb8aadc88085a"),
    "human": (5328, "ce4d3b4cf0ae8ce045b4c6e6d4cad3e89105a4c40308970289860ffe3fe90dd1"),
}


AFTER_E2 = {
    "human": (5624, "f1d855837649abe727e1397816f3012295dc84ae6658941f34469ca4a205097f"),
    "stops": (286, "b80d39a591461d5a150560b8f7ee7dc50981695319a6065343c966c12621555c"),
}
"""1.3.0 E2: the human and stops matrices grew by the new stop reason human-evidence (a human's row rerun / replan, no
leader seat). Without its rows (_without_human_evidence) they are AFTER_H1 / AFTER_L2 — every answer of before stays."""


AFTER_P5 = {
    "human": (5768, "d04377799f28e54402921da3913d664b41f95e8e72a4cd8ad5cde47637961a91"),
    "stops": (294, "bc8621563e3827cd21b731fa4a54efdcd89f23e86647c8fad6bc925d58e2da51"),
}
"""1.5.7 P5: the human and stops matrices grew by the new stop reason prerequisite-wait (a human's row — the plan
gate's — no leader seat). Without its rows (_without_prerequisite_wait) they are AFTER_E2 — every answer of before
stays."""


def _without_prerequisite_wait(rows):
    """The rows of a matrix less those that name the stop reason prerequisite-wait (1.5.7 P5)."""
    return [r for r in rows if SR.PREREQUISITE_WAIT.value not in json.dumps(_norm(r[1]), default=repr)]


AFTER_S = {
    "human": (5912, "5b6c9717c0584ca3d6022f32876b6e9e96c19bb4db839c6ed892a48486a79f89"),
    "stops": (302, "4bac601eaf8fab8e5ad4a59a7b57d7c175aadddb87760faa45a3ea64f240f14f"),
}
"""1.5.11 S: the human and stops matrices grew by the new stop reason base-pr-closed (a person's `dev --base` pull
request closed without a merge — a human's row rerun / escalate, no leader seat). Without its rows
(_without_base_pr_closed) they are AFTER_P5 — every answer of before stays."""


def _without_base_pr_closed(rows):
    """The rows of a matrix less those that name the stop reason base-pr-closed (1.5.11 S)."""
    return [r for r in rows if SR.BASE_PR_CLOSED.value not in json.dumps(_norm(r[1]), default=repr)]


AFTER_P1B = {
    "kinds": (84, "3f40643d0d20f71fa79305f1c9cec5c455a61e2d5a0cefd24e9cd49736c02ea4"),
}
"""1.5.7 D2 P1b: the kinds matrix grew by the new risk kind additive-schema (level 3 at every stage — without its
switch a human's like data-migration). Without its rows (_without_additive_schema) it is BEFORE_D1 — every answer of
before stays."""


def _without_additive_schema(rows):
    """The rows of a matrix less those that name the risk kind additive-schema (1.5.7 D2 P1b)."""
    return [r for r in rows if codes.RiskKind.ADDITIVE_SCHEMA.value not in json.dumps(_norm(r[1]), default=repr)]


def _without_human_evidence(rows):
    """The rows of a matrix less those that name the stop reason human-evidence (1.3.0 E2)."""
    return [r for r in rows if SR.HUMAN_EVIDENCE.value not in json.dumps(_norm(r[1]), default=repr)]


def _without_removal_human(rows):
    """The rows of a matrix less the human seat's step-removal-request answers (1.2.0 H1)."""
    return [r for r in rows if not (r[0] == "answers" and r[1][0] == SR.STEP_REMOVAL_REQUEST.value
                                    and r[1][1].get("seat") == J.HUMAN)]


def _without_limit_reached(name, rows):
    """The rows of a matrix as before 1.2.0 L2: a leader cell of limit-reached is its answers, narrowed, human answers
    and level rows (answers and narrowed only when the call path raised); a human / stops row names the reason."""
    out, i = [], 0
    while i < len(rows):
        r = rows[i]
        if name == "leader" and r[0] == "answers" and r[1][0] == SR.LIMIT_REACHED.value:
            i += 2 if isinstance(r[2], Exception) else 4
            continue
        if name != "leader" and SR.LIMIT_REACHED.value in json.dumps(_norm(r[1]), default=repr):
            i += 1
            continue
        out.append(r)
        i += 1
    return out


def _norm(x):
    if isinstance(x, Exception):
        return {"error": type(x).__name__}
    if isinstance(x, (list, tuple)):
        return [_norm(v) for v in x]
    if isinstance(x, dict):
        return {str(k): _norm(v) for k, v in x.items()}
    return x


def digest(rows):
    """sha256 over (function, arguments, the call path's answer) of every row, in order."""
    h = hashlib.sha256()
    for name, args, want in rows:
        h.update(json.dumps([name, _norm(args), _norm(want)], sort_keys=True, ensure_ascii=False,
                            default=repr).encode())
        h.update(b"\n")
    return h.hexdigest()


class CallPathAsBefore(unittest.TestCase):
    """The answers of the call path, cell by cell, are the ones of the engine before D1."""

    def test_every_matrix_digest(self):
        self.assertEqual(set(PJ.MATRICES), set(BEFORE_D1))
        for name, fn in PJ.MATRICES.items():
            rows = fn()
            with self.subTest(matrix=name):
                if name in AFTER_S:
                    self.assertEqual((len(rows), digest(rows)), AFTER_S[name])
                    rows = _without_base_pr_closed(rows)
                if name in AFTER_P5:
                    self.assertEqual((len(rows), digest(rows)), AFTER_P5[name])
                    rows = _without_prerequisite_wait(rows)
                if name in AFTER_P1B:
                    self.assertEqual((len(rows), digest(rows)), AFTER_P1B[name])
                    rows = _without_additive_schema(rows)
                if name in AFTER_E2:
                    self.assertEqual((len(rows), digest(rows)), AFTER_E2[name])
                    rows = _without_human_evidence(rows)
                if name in AFTER_H1:
                    self.assertEqual((len(rows), digest(rows)), AFTER_H1[name])
                    kept = _without_removal_human(rows)
                    self.assertEqual((len(kept), digest(kept)), KEPT_H1[name])
                    continue
                self.assertEqual((len(rows), digest(rows)), AFTER_L2.get(name, BEFORE_D1[name]))
                if name in AFTER_L2:
                    old = _without_limit_reached(name, rows)
                    self.assertEqual((len(old), digest(old)), BEFORE_D1[name])


class Grade(unittest.TestCase):
    """driver._grade (policy.judgment.grade) = RepoConfig.irreversible_level, on every cell of the grade matrix."""

    def test_same_as_repoconfig(self):
        n = 0
        for _, (cat, rule, levels), _ in PJ.grade_rows():
            cfg = repoconfig.RepoConfig.__new__(repoconfig.RepoConfig)
            cfg.raw = {} if levels is None else {"irreversible_levels": levels}
            want = PJ._try(cfg.irreversible_level, cat, rule)
            got = PJ._try(driver._grade, SimpleNamespace(config=cfg), cat, rule)
            with self.subTest(cat=cat, rule=rule, levels=levels):
                self.assertTrue(PJ.same(want, got), (want, got))
            n += 1
        self.assertEqual(n, BEFORE_D1["grade"][0])


class ToHuman(unittest.TestCase):
    """driver._leader_turn's D9 rule of before: statemachine.escalate_only or no answer schema in the stage."""

    def test_no_call_as_before(self):
        for stage in (2, 3, 4):
            for reason in sorted(codes.leader_situations(stage)):
                old = statemachine.escalate_only(reason, stage) or reason not in codes.leader_answer_schemas(stage)
                for mode in codes.RunMode.values():
                    got = J.to_human(reason, {"stage": stage, "mode": mode, "repro_not_red": False})
                    with self.subTest(stage=stage, reason=reason, mode=mode):
                        self.assertEqual(got == J.NO_CALL, old)
                        self.assertIn(got, (None, J.NO_CALL))

    def test_not_reproduced(self):
        for stage, mode in ((3, "attended"), (4, "unattended"), (2, "attended")):
            got = J.to_human(SR.ON_FAIL_EXCEEDED.value, {"stage": stage, "mode": mode, "repro_not_red": True})
            self.assertEqual(got, SR.NOT_REPRODUCED.value if stage >= 3 else None)


def code_of(*fns):
    """The source of the functions without their docstrings (ast.unparse)."""
    out = []
    for fn in fns:
        tree = ast.parse(textwrap.dedent(inspect.getsource(fn)))
        body = tree.body[0].body
        if body and isinstance(body[0], ast.Expr) and isinstance(getattr(body[0], "value", None), ast.Constant):
            tree.body[0].body = body[1:]
        out.append(ast.unparse(tree))
    return "\n".join(out)


class OnePlace(unittest.TestCase):
    """The narrowing loop and the risk / close-risk rules are not in leader any more."""

    def test_allowed_answers_reads_no_narrowing_table(self):
        src = code_of(leader.allowed_answers, leader._narrow_conditions, leader._narrow_conditions_s3)
        for name in ("codes.NARROWING.items", "_human_drop", "plan_rule_reasons", "risk_after_merge_only",
                     "risk_is_leaders", "CLOSE_RISK", "UNATTENDED_NO_DECISION", "PLAN_NOT_DONE",
                     "SOFT_BUDGET_RERUN_USED"):
            self.assertNotIn(name, src)
        self.assertFalse(hasattr(leader, "_human_drop"))

    def test_driver_asks_the_policy(self):
        src = code_of(driver._leader_turn)
        self.assertNotIn("escalate_only", src)
        self.assertIn("_to_human", src)
        for fn in (driver._detect_codes, driver._detect_paths):
            self.assertNotIn("irreversible_level", code_of(fn))


if __name__ == "__main__":
    unittest.main()
