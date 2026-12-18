"""1.5.1 SW-B1 (word_app #2149, 12-15): a feature switch a person turned on in the default branch after an Issue started
is not this Issue's — the engine reads the settings of the Issue's base commit for its whole run (features.py, by
design). The Issue stayed blocked, and the leader recommended what the engine cannot do ("put the config change on the
branch or the recorded base"). Now a stop says which switches are on in the default branch's latest settings and off in
the base's — in the person's stop comment and terminal line, and in the leader's `stopped` section — with the way that
works (`/gld rollback N`, then start again), and the leader's task text says the settings are the base's.

Real git (a base, the Issue worktree, the default branch moved on with the switch on), no model call."""

import json
import os
import tempfile
import types
import unittest

from gxengine import codes, driver, features, gitops, instructions, leader, lifecycle, repoconfig, schema
from tests.helpers.gitrepo import GitRepo
from tests import test_leader_stage3 as LS3

SR = codes.StopReason
BASE_CFG = {"format": 1, "commands": {"test": {"cmd": "true"}}}
ON_CFG = dict(BASE_CFG, features={"delete-orphan-goldens": True})


class AfterBase(unittest.TestCase):
    def test_the_switches_on_in_the_latest_settings_only(self):
        self.assertEqual(features.after_base(BASE_CFG, ON_CFG), ["delete-orphan-goldens"])
        self.assertEqual(features.after_base(ON_CFG, ON_CFG), [])
        self.assertEqual(features.after_base(ON_CFG, BASE_CFG), [], "turned off later: nothing to say")
        self.assertEqual(features.after_base(BASE_CFG, dict(BASE_CFG, features={"delete-orphan-goldens": True,
                                                                               "allow-test-change": False})), [],
                         "on but not enabled (a switch it requires is off) runs nothing there either")
        self.assertEqual(features.after_base(repoconfig.RepoConfig(BASE_CFG), ON_CFG), ["delete-orphan-goldens"])

    def test_the_note(self):
        note = features.after_base_note(2149, {"base": "7225cd7" + "0" * 33, "branch": "main",
                                               "tip": "a4da574" + "0" * 33, "switches": ["delete-orphan-goldens"]})
        self.assertIn("delete-orphan-goldens", note)
        self.assertIn("main (a4da57400000)", note)
        self.assertIn("base 7225cd700000", note)
        self.assertIn("`/gld rollback 2149`", note)
        self.assertIn("the Issue branch", note)


class Git(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory(prefix="gx-sab-")
        self.tmp = os.path.realpath(self._tmp.name)
        self.addCleanup(self._tmp.cleanup)
        self.repo = GitRepo.create(self.tmp, files={"README.md": "x\n",
                                                     repoconfig.CONFIG_PATH: json.dumps(BASE_CFG)})
        self.repo.push("main")
        self.base = self.repo.head()
        self.ctx = gitops.create_issue_worktree(self.repo.path, os.path.join(self.tmp, ".gld-repo-42"), "gld/42",
                                                self.base, base_env=self.repo.env)

    def env(self, **over):
        e = types.SimpleNamespace(ctx=self.ctx, config=repoconfig.RepoConfig(BASE_CFG), default_branch="main",
                                  base_branch="main", issue=42, gh=None, repo="acme/app")
        for k, v in over.items():
            setattr(e, k, v)
        return e

    def turn_on_in_main(self):
        self.repo.write(repoconfig.CONFIG_PATH, json.dumps(ON_CFG))
        tip = self.repo.commit("turn delete-orphan-goldens on")
        self.repo.push("main")
        return tip

    def test_nothing_while_the_default_branch_has_the_same_switches(self):
        self.assertIsNone(driver._settings_after_base(self.env()))

    def test_the_default_branch_turned_one_on(self):
        tip = self.turn_on_in_main()
        got = driver._settings_after_base(self.env())
        self.assertEqual(got, {"base": self.base, "branch": "main", "tip": tip, "switches": ["delete-orphan-goldens"]})
        self.assertEqual(driver._settings_after_base(self.env(config=repoconfig.RepoConfig(ON_CFG))), None)

    def test_a_stacked_member_reads_the_default_branch_not_its_base(self):
        self.turn_on_in_main()
        got = driver._settings_after_base(self.env(base_branch="gld/41", default_branch=None,
                                                   gh=types.SimpleNamespace(call=lambda *a: '{"defaultBranchRef": '
                                                                                            '{"name": "main"}}')))
        self.assertEqual(got["branch"], "main")

    def test_nothing_readable_is_nothing_said(self):
        self.turn_on_in_main()
        self.assertIsNone(driver._settings_after_base(self.env(default_branch="nowhere", base_branch="nowhere")))
        self.assertIsNone(driver._settings_after_base(self.env(ctx=None)))


class Texts(unittest.TestCase):
    SAB = {"base": "1" * 40, "branch": "main", "tip": "2" * 40, "switches": ["delete-orphan-goldens"]}

    def test_the_stop_comment_says_it(self):
        stop = {"status": "needs_human", "reason": SR.BLOCKED.value, "step": "transform", "attempt": 5,
                "at": "2026-12-15T07:55:08Z"}
        q = {"allowed_answers": ["rerun", "replan", "escalate"]}
        text = lifecycle.stop_comment(2149, stop, q, settings=self.SAB)
        self.assertIn("- settings: " + features.after_base_note(2149, self.SAB), text)
        self.assertEqual(lifecycle.stop_comment(2149, stop, q, settings=None), lifecycle.stop_comment(2149, stop, q))

    def test_the_leaders_stopped_section_carries_it(self):
        sch = schema.load_schema("leader-input")
        stopped = dict(sch["properties"]["stopped"]["anyOf"][1], **{"$defs": sch["$defs"]})
        base = {"step": "transform", "kind": "role", "name": "developer", "attempts": 3, "on_fail_count": 1,
                "on_fail_max": 2, "blocked": None, "format_errors": [], "session": None, "run": None}
        self.assertEqual(schema.errors(dict(base, settings_after_base=self.SAB), stopped), [])
        self.assertNotEqual(schema.errors(dict(base, settings_after_base=dict(self.SAB, extra=1)), stopped), [])
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        w = LS3.stopped_world(tmp.name)
        for sab in (self.SAB, None):
            with self.subTest(given=bool(sab)):
                got = leader._stopped_section(LS3.stopped_request(w, settings_after_base=sab))
                self.assertEqual(got.get("settings_after_base"), sab)

    def test_the_leaders_task_text_says_the_settings_are_the_bases(self):
        for sit in (SR.BLOCKED.value, SR.ON_FAIL_EXCEEDED.value, SR.SESSION_LIMIT.value):
            for stage in (3, 4):
                with self.subTest(situation=sit, stage=stage):
                    text = instructions.leader_task_text(sit, stage)
                    self.assertIn("The settings are the base's", text)
                    self.assertIn("stopped.settings_after_base", text)
                    self.assertIn("/gld rollback", text)
                    self.assertIn("Never recommend editing the settings", text)


BASE_IS_THE_ISSUES = (
    "**The base is this Issue's.** This Issue runs on the base commit it started from and reads the settings of that "
    "commit (`.claude/guild/config.json`); no role and no answer moves the base. A change the base lacks — a "
    "prerequisite merged into the default branch after the start, a fix of a red base, a switch turned on since — "
    "reaches this Issue only when a person rolls it back (`/gld rollback N`) and starts it again: when the work needs "
    "one, `escalate` and say so in the `recommendation` note. Never recommend that a person rebase the Issue branch, "
    "move its base or merge another branch into it by hand.")
"""1.5.1 D2-B (jli #276, 12-11): the plan gate recommended moving gld/276's base onto main (a rebase); a person did it by
hand and the next run stopped on a control file. The one sentence every stage-3/4 leader text that can recommend a
person's step carries: the plan gate and every needs-leader situation (a red base, a request for settings)."""


class BaseIsTheIssues(unittest.TestCase):
    SWITCHES = ((), ("risk-to-leader",))

    def test_the_plan_gate_says_it_once(self):
        for stage in (3, 4):
            for sw in self.SWITCHES:
                with self.subTest(stage=stage, switches=sw):
                    text = instructions.leader_task_text(SR.PLAN_GATE.value, stage, sw)
                    self.assertEqual(text.count(BASE_IS_THE_ISSUES), 1)

    def test_every_needs_leader_situation_says_it_once(self):
        for stage in (3, 4):
            for sit in sorted(codes.leader_answer_schemas(stage)):
                if sit in instructions.LEADER_TASK_FILES:
                    continue
                with self.subTest(stage=stage, situation=sit):
                    try:
                        text = instructions.leader_task_text(sit, stage)
                    except ValueError:
                        continue
                    self.assertEqual(text.count(BASE_IS_THE_ISSUES), 1)

    def test_the_answers_stay_the_codes(self):
        """A text change only: the plan gate's answers are what the schema lists, nothing added for a rebase."""
        for stage in (3, 4):
            self.assertNotIn("rebase", json.dumps(codes.leader_answer_schemas(stage)[SR.PLAN_GATE.value]))


if __name__ == "__main__":
    unittest.main()
