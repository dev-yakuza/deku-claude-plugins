"""Feature switches (the 11-28 distribution decision ④, readiness/transition/single-name.md §4): the switch table,
defaults, "not in this version", unknown names, the settings schema, the epic guard and the sprint block that ask the
switch, and where init and status show it. 1.1.0 E1: this version has the epic switch (built); the supervisor is E4 —
until then an epic with the switch on is refused saying so."""

import json
import shutil
import os
import subprocess
import tempfile
import types
import unittest
from unittest import mock

from gxengine import cli, codes, driver, features, repoconfig, sprint
from tests import test_sprint as sprint_case
from tests.helpers.gitrepo import GitRepo
from tests.test_initconfig import World

BASE = {"format": 1, "commands": {"test": {"cmd": "make test"}}}


def built(on=True):
    """Pretend this version has the epic capability (the epic work flips KNOWN["epics"]["built"])."""
    return mock.patch.dict(features.KNOWN, {"epics": dict(features.KNOWN["epics"], built=on)})


def default_on():
    return mock.patch.dict(features.KNOWN, {"epics": dict(features.KNOWN["epics"], default=True)})


class Table(unittest.TestCase):
    def test_epics_is_off_and_in_this_version(self):
        self.assertEqual(features.KNOWN["epics"]["default"], False)
        self.assertEqual(features.KNOWN["epics"]["built"], True)
        with self.assertRaises(KeyError):
            features.enabled(None, "epcis")

    def test_triage_is_off_and_in_this_version(self):
        """1.2.0 TR1 (triage.md §2.10): the triage switch, off by default."""
        self.assertEqual((features.KNOWN["triage"]["default"], features.KNOWN["triage"]["built"]), (False, True))
        self.assertIs(features.enabled(None, "triage"), False)
        self.assertIs(features.enabled(dict(BASE, features={"triage": True}), "triage"), True)
        self.assertEqual(features.off_reason(BASE, "triage"),
                         "triage are switched off for this repository (features.triage in .claude/guild/config.json)")
        self.assertEqual(features.state(None)["known"]["triage"],
                         {"on": False, "source": "default", "built": True, "enabled": False})

    def test_absent_settings_mean_every_default(self):
        for cfg in (None, {}, BASE, dict(BASE, features={})):
            with self.subTest(cfg=cfg):
                st = features.state(cfg)
                self.assertEqual(st["known"]["epics"], {"on": False, "source": "default", "built": True, "enabled": False})
                self.assertTrue(features.is_default(st))
                self.assertIs(features.enabled(cfg, "epics"), False)

    def test_a_switch_on_for_a_capability_this_version_lacks_changes_nothing(self):
        cfg = dict(BASE, features={"epics": True})
        with built(False):
            self.lacking(cfg)

    def lacking(self, cfg):
        st = features.state(cfg)
        self.assertEqual(st["known"]["epics"], {"on": True, "source": "repository", "built": False, "enabled": False})
        self.assertFalse(features.is_default(st))
        self.assertIs(features.enabled(cfg, "epics"), False)
        self.assertEqual(features.off_reason(cfg, "epics"),
                         "epics are not supported yet (features.epics is on, but this version has no epics support)")
        self.assertEqual(features.off_reason(None, "epics"), "epics are not supported yet")

    def test_once_built_the_repository_decides(self):
        with built():
            self.assertIs(features.enabled(dict(BASE, features={"epics": True}), "epics"), True)
            self.assertIsNone(features.off_reason(dict(BASE, features={"epics": True}), "epics"))
            self.assertIs(features.enabled(BASE, "epics"), False, "off by default")
            self.assertEqual(features.off_reason(BASE, "epics"),
                             "epics are switched off for this repository (features.epics in .claude/guild/config.json)")
            with default_on():
                self.assertIs(features.enabled(BASE, "epics"), True, "checked, then on by default")
                self.assertIs(features.enabled(dict(BASE, features={"epics": False}), "epics"), False,
                              "a repository that wrote false keeps it off")

    def test_unknown_names_are_ignored_and_shown(self):
        cfg = dict(BASE, features={"triag": True, "epcis": True})
        st = features.state(cfg)
        self.assertEqual(st["unknown"], ["epcis", "triag"])
        self.assertIs(features.enabled(cfg, "epics"), False)
        self.assertEqual(features.describe(st),
                         "epics off (default), triage off (default); unknown: epcis, triag (ignored)")
        with built(False):
            self.assertEqual(features.describe(st), "epics off (default), triage off (default); unknown: epcis, triag "
                             "(ignored)", "a state keeps what it was made with")
            self.assertEqual(features.describe(features.state(cfg)), "epics off (default; not in this version), "
                             "triage off (default); unknown: epcis, triag (ignored)")

    def test_describe_and_text(self):
        self.assertEqual(features.describe(features.state(None)), "epics off (default), triage off (default)")
        self.assertEqual(features.describe(features.state({"features": {"epics": True}})),
                         "epics on (repository), triage off (default)")
        self.assertEqual(features.describe(features.state({"features": {"triage": True}})),
                         "epics off (default), triage on (repository)")
        self.assertIsNone(features.from_text("not json"))
        self.assertIsNone(features.from_text("[1]"))
        self.assertEqual(features.from_text(json.dumps(dict(BASE, features={"epics": True})))["known"]["epics"]["on"],
                         True)


class Settings(unittest.TestCase):
    """schemas/repo-config: any lower-case name, boolean values; the rest refuses the settings."""

    def test_accepted(self):
        cfg = repoconfig.RepoConfig(dict(BASE, features={"epics": True, "future-thing": False}))
        self.assertIs(cfg.feature("epics"), True)
        with built(False):
            self.assertIs(cfg.feature("epics"), False, "on, but not in that version")
        self.assertIs(repoconfig.RepoConfig(dict(BASE)).feature("epics"), False)

    def test_refused(self):
        for bad in ({"epics": "yes"}, {"epics": 1}, {"Epics": True}, {"": True}, ["epics"], True):
            with self.subTest(bad=bad), self.assertRaises(repoconfig.ConfigError):
                repoconfig.RepoConfig(dict(BASE, features=bad))


class EpicGuard(unittest.TestCase):
    """driver._epic_guard asks the switch (dev and resume, stage 4)."""
    EPIC = {"labels": [{"name": "guild:children"}], "body": ""}

    def env(self, cfg, state=None):
        home = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, home, True)
        return types.SimpleNamespace(config=None if cfg is None else repoconfig.RepoConfig(cfg),
                                     mode=codes.RunMode.UNATTENDED.value, state=state, start=None, repo="acme/app",
                                     issue=42, paths=types.SimpleNamespace(engine_home=os.path.realpath(home)))

    def refusal(self, cfg):
        with self.assertRaises(driver.Refused) as cm:
            driver._epic_guard(self.env(cfg), self.EPIC)
        self.assertEqual(cm.exception.reason, "unsupported-epic")
        return str(cm.exception)

    def test_off_refuses_unsupported_epic(self):
        for cfg in (None, BASE, dict(BASE, features={"epics": False})):
            with self.subTest(cfg=cfg):
                self.assertEqual(self.refusal(cfg), "the Issue is an epic (guild:children) — epics are switched off for "
                                 "this repository (features.epics in .claude/guild/config.json): develop its children "
                                 "one by one (/gld dev <child>)")

    def test_on_goes_to_the_epic_route(self):
        """E1 → E4: the switch on routes the epic (driver._epic_route) to the supervisor (driver.EpicRoute, caught by
        run_issue under the parent's lock); an Issue with a single-Issue run of its own is refused."""
        on = dict(BASE, features={"epics": True})
        with self.assertRaises(driver.EpicRoute) as cm:
            driver._epic_guard(self.env(on), self.EPIC)
        self.assertEqual(cm.exception.data, self.EPIC)
        with self.assertRaises(driver.Refused) as cm:
            driver._epic_guard(self.env(on, state={"stop": None}), self.EPIC)
        self.assertEqual(cm.exception.reason, "unsupported-epic")
        self.assertIn("has a single-Issue engine run", str(cm.exception))
        routed = []
        with mock.patch.object(driver, "_epic_route", lambda env, data: routed.append(data)):
            driver._epic_guard(self.env(on), self.EPIC)
            with self.assertRaises(driver.Refused):
                driver._epic_guard(self.env(BASE), self.EPIC)
        self.assertEqual(routed, [self.EPIC])

    def test_not_in_this_version(self):
        with built(False):
            self.assertIn("epics are not supported yet: develop", self.refusal(None))
            self.assertIn("this version has no epics support): develop", self.refusal(dict(BASE, features={"epics": True})))

    def test_a_plain_issue_never_asks(self):
        driver._epic_guard(self.env(None), {"labels": [], "body": ""})


class SprintBlock(unittest.TestCase):
    def test_the_base_settings_carry_the_switches(self):
        text = json.dumps(dict(BASE, features={"epics": True})).encode()
        self.assertEqual(sprint._raw_config((None, None, text))["features"], {"epics": True})
        for got in (None, (None, None, None), (None, None, b"{"), (None, None, b"[]")):
            self.assertIsNone(sprint._raw_config(got))


class SprintSwitch(sprint_case.Case):
    """1.1.0 E1 × sprint run: the supervisor asks the base commit's switch (sprint.py, unchanged). Off: an epic member is
    blocked `unsupported-epic` and never started. On: it is started like any member and its child engine decides —
    in this build `dev <epic>` refuses (exit 4, driver._epic_route) → `refused`, its dependents `dep-failed`. The
    epic member's own run (epic.md §4.10, E6) and `sprint check` reading the settings come with the sprint work after
    the 1.0.1 merge. 1.1.0 E6: on, the member runs as `dev --epic-run T` and is judged from its epic.json."""
    ON = b'{"format": 1, "features": {"epics": true}}\n'

    def run_epic(self, config_text):
        self.tracker.issues = {101: {"labels": ["guild:children"]}}
        self.git.config = ("100644", "x", config_text)
        self.script[101] = [(driver.EXIT_REFUSED, None)]
        self.run_sprint()

    def test_off_by_default(self):
        self.run_epic(sprint_case.CONFIG)
        self.assertEqual(self.outcomes(), {101: "unsupported-epic", 102: "upstream", 103: "done"})
        self.assertNotIn(101, self.started())

    def test_off_in_the_repository(self):
        self.run_epic(b'{"format": 1, "features": {"epics": false}}\n')
        self.assertEqual(self.outcomes()[101], "unsupported-epic")
        self.assertNotIn(101, self.started())

    def test_on_runs_the_epic_engine_and_its_answer_counts(self):
        """1.1.0 E6: the epic member is `dev --epic-run T` (no base input — its engine gives each child its own)."""
        self.run_epic(self.ON)
        self.assertEqual(self.outcomes(), {101: "refused", 102: "dep-failed", 103: "done"})
        self.assertEqual(self.spawned[0][1][:5], ["dev", "--repo", sprint_case.REPO, "--issue", "101"])
        self.assertIn("--epic-run", self.spawned[0][1])
        self.assertNotIn("--base-sha", self.spawned[0][1])

    def test_check_asks_the_switch_it_is_given(self):
        """member_blocks: the switch in `config` decides the epic line; `sprint check` passes none yet (the default)."""
        facts = {"number": 101, "state": "OPEN", "state_reason": None, "labels": ["guild:children"]}
        with mock.patch.object(sprint.github, "open_closing_map", return_value={}), \
                mock.patch.object(sprint.sprinttracker, "engine_branches", return_value=[]), \
                mock.patch.object(sprint.sprinttracker, "issue_facts", return_value=facts):
            off = sprint.member_blocks(None, [101], None)
            on = sprint.member_blocks(None, [101], None, config=json.loads(self.ON))
        self.assertEqual([(i, b) for i, b, _ in off], [(101, True)])
        self.assertIn("(unsupported-epic)", off[0][2])
        self.assertEqual([(i, b) for i, b, _ in on], [(101, False)])            # 1.1.0 E6: a note, never a block
        self.assertIn("epic — its children were not read", on[0][2])


class StatusLine(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.tmp = os.path.realpath(self._tmp.name)

    def state_of(self, cfg):
        repo = GitRepo.create(self.tmp, name=f"app{len(os.listdir(self.tmp))}",
                              files={repoconfig.CONFIG_PATH: json.dumps(cfg) + "\n", "README.md": "x\n"})
        sha = subprocess.run(["git", "rev-parse", "HEAD"], cwd=repo.path, capture_output=True, text=True,
                             env=repo.env).stdout.strip()
        return {"base_sha": sha, "git": {"main_checkout": repo.path}}

    def test_the_run_base_settings_are_read(self):
        st = cli._base_features(self.state_of(dict(BASE, features={"epics": True})))
        self.assertEqual(st["known"]["epics"]["source"], "repository")
        self.assertTrue(features.is_default(cli._base_features(self.state_of(BASE))))
        self.assertIsNone(cli._base_features({"base_sha": "0" * 40, "git": {"main_checkout": self.tmp + "/none"}}))

    def test_the_text_shows_only_what_differs_from_the_defaults(self):
        rep = {"repo": "acme/app", "issue": 42, "running": False, "rc": None, "lock": None, "notices": [],
               "state": None, "last_events": [], "records": "/r", "engine_log": "/r/engine.log",
               "features": features.state({"features": {"epics": True}})}
        self.assertIn("- features: epics on (repository), triage off (default)\n", cli._format_status(rep) + "\n")
        rep["features"] = features.state(None)
        self.assertNotIn("features", cli._format_status(rep))


class InitShows(World):
    def test_doctor_and_propose_name_the_switches(self):
        d = self.init("doctor")
        self.assertEqual(d["features"]["known"]["epics"], {"on": False, "source": "default", "built": True,
                                                           "enabled": False})
        text = self.init("doctor", json_out=False)
        self.assertIn("    features: epics off (default), triage off (default)\n", text)
        p = self.init("propose")
        self.assertTrue(features.is_default(p["features"]))
        self.assertIn("features: epics off (default), triage off (default) —", self.init("propose", json_out=False))

    def test_doctor_reads_the_committed_switches(self):
        self.repo.write(repoconfig.CONFIG_PATH, json.dumps(dict(BASE, features={"epics": True, "x": False})) + "\n")
        self.repo.commit("settings")
        d = self.init("doctor", want=4)                    # settings exist: `no-settings` says so (init.md P2.9-0)
        self.assertEqual(d["features"]["known"]["epics"]["source"], "repository")
        self.assertEqual(d["features"]["unknown"], ["x"])


if __name__ == "__main__":
    unittest.main()
