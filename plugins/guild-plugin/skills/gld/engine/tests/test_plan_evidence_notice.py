"""1.3.0 E1 (features.evidence-facts, design §3.2, coordinator decision D5 "facts only"): the plan answer's note names a
test runner no evidence run on this machine runs → one sentence, given to the steps that write or plan the evidence
(the brief fact "plan and evidence") and logged once as a `warning` (data.kind plan-evidence-notice). The engine never
asks again and never branches on the note. No paid call, no real gh.

jli #230 rc.2's plan note (leader-decision.md, verbatim): "red 테스트는 Playwright e2e(apps/visa-home/e2e/**, dist 대상)로
쓴다" — the `test` command runs vitest, `e2e` is not checked locally.
"""

import unittest

from gxengine import driver, runner
from tests import s3_world as S
from tests.test_evidence_facts import JLI_NOTE

RC2_NOTE = ("bug 템플릿으로 진행한다. 결함은 공용 헤더(apps/visa-home/src/components/layout/Navbar.astro, Logo.astro)에 있고 "
            "packages/lib는 건드리지 않는다.\n- reproduce/repro-red: red 테스트는 Playwright e2e(apps/visa-home/e2e/**, dist "
            "대상)로 쓴다. 320px/200%와 1280px/200% 칸(Issue 실측 552, 1715)이 단언 실패로 red에 들어가야 한다. '파일 없음'이나 "
            "exit 0으로 끝나면 red로 인정하지 않는다. 지난 실행(롤백됨)은 엔진이 e2e 파일을 vitest로 돌리려다 reproduce에서 멈췄다. "
            "같은 러너 매핑 문제가 다시 나면 vitest.config.ts의 exclude를 풀어 우회하지 말고 blocked로 보고한다.")
JLI_EV = {"test": {"cmd": "pnpm exec turbo run test --env-mode=loose", "files_cmd": None,
                   "runners": [{"dir": "apps/visa-home", "runner": "vitest"}]},
          "e2e": {"state": "not-checked-locally", "cmd": None, "collects": [], "note": f"e2e: {JLI_NOTE}"},
          "line": "Evidence runs here: L."}


class Notice(unittest.TestCase):
    def test_rc2(self):
        self.assertEqual(runner.plan_evidence_notice(RC2_NOTE, JLI_EV),
                         "The plan's note names playwright for this Issue; no evidence run on this machine runs it — a "
                         "reproduction there ends evidence-not-collected or evidence-env-failed. Evidence runs here: L.")

    def test_no_notice(self):
        e2e = dict(JLI_EV, e2e={"state": "runnable", "cmd": "x", "collects": ["apps/visa-home/e2e/**"], "note": None})
        for note, ev, on in (("write it as a vitest test under src/", JLI_EV, False),     # a runner that runs here
                             ("no runner named", JLI_EV, False), ("", JLI_EV, False), (RC2_NOTE, None, False),
                             (RC2_NOTE, e2e, True)):                                      # e2e evidence runs it
            with self.subTest(note=note[:30], on=on):
                self.assertIsNone(runner.plan_evidence_notice(note, ev, on))
        self.assertIsNotNone(runner.plan_evidence_notice(RC2_NOTE, e2e, False))          # the switch off: it does not

    def test_words(self):
        flutter = {"test": {"runners": [{"dir": "", "runner": "flutter"}]}, "e2e": {"state": "absent"}, "line": "L"}
        self.assertIsNone(runner.plan_evidence_notice("a `flutter test` widget test", flutter))
        self.assertIn("names flutter-integration", runner.plan_evidence_notice("under integration_test/", flutter))
        self.assertIn("names cypress, jest", runner.plan_evidence_notice("Cypress, or JEST", flutter))
        self.assertIsNone(runner.plan_evidence_notice("jester playwrights", flutter))


class Driver(S.Stage3):
    """The plan answer with rc.2's note: the warning once, the fact in reproduce's brief (not in fix's); off → none."""

    cfg = S.config(not_checked_locally=[{"name": "e2e", "note": JLI_NOTE}])

    def setUp(self):
        super().setUp()
        from tests import test_e4_bug_guard as E4
        self.w.set_gh(E4.gh())

    def go(self):
        from tests import test_evidence_not_collected as N
        ld = self.leader({"plan-gate": [S.plan_ok("bug", note=RC2_NOTE)]})
        self.run3(ld, mode="unattended", session=N.Stop.session_(self))

    def warnings(self):
        return [l for l in self.log("warning") if (l.get("data") or {}).get("kind") == "plan-evidence-notice"]

    def test_notice(self):
        self.go()
        self.assertEqual(len(self.warnings()), 1)
        self.assertTrue(self.warnings()[0]["note"].startswith("The plan's note names playwright, vitest for this Issue"))
        fact = self.brief("reproduce", 1)["facts"][driver.PLAN_EVIDENCE_FACT]
        self.assertTrue(fact.startswith("The plan's note names playwright, vitest for this Issue; no evidence run"), fact)  # `test` is `true` here
        self.assertIn("`e2e` is not checked locally", fact)
        self.assertNotIn(driver.PLAN_EVIDENCE_FACT, self.brief("fix", 1)["facts"])


class DriverOff(Driver):
    cfg = S.config(not_checked_locally=[{"name": "e2e", "note": JLI_NOTE}], features={"evidence-facts": False})

    def test_notice(self):
        self.go()
        self.assertEqual(self.warnings(), [])
        self.assertNotIn(driver.PLAN_EVIDENCE_FACT, self.brief("reproduce", 1)["facts"])


if __name__ == "__main__":
    unittest.main()
