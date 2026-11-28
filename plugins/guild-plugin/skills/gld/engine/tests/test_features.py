"""Feature switches (the 11-28 distribution decision ④, readiness/transition/single-name.md §4): the switch table,
defaults, "not in this version", unknown names, the settings schema, the epic guard and the sprint block that ask the
switch, and where init and status show it. The epic capability itself is not in this version."""

import json
import os
import subprocess
import tempfile
import types
import unittest
from unittest import mock

from gxengine import cli, codes, driver, features, repoconfig, sprint
from tests.helpers.gitrepo import GitRepo
from tests.test_initconfig import World

BASE = {"format": 1, "commands": {"test": {"cmd": "make test"}}}


def built(on=True):
    """Pretend this version has the epic capability (the epic work flips KNOWN["epics"]["built"])."""
    return mock.patch.dict(features.KNOWN, {"epics": dict(features.KNOWN["epics"], built=on)})


def default_on():
    return mock.patch.dict(features.KNOWN, {"epics": dict(features.KNOWN["epics"], default=True)})


class Table(unittest.TestCase):
    def test_epics_is_off_and_not_in_this_version(self):
        self.assertEqual(features.KNOWN["epics"]["default"], False)
        self.assertEqual(features.KNOWN["epics"]["built"], False)
        with self.assertRaises(KeyError):
            features.enabled(None, "triage")

    def test_absent_settings_mean_every_default(self):
        for cfg in (None, {}, BASE, dict(BASE, features={})):
            with self.subTest(cfg=cfg):
                st = features.state(cfg)
                self.assertEqual(st["known"]["epics"], {"on": False, "source": "default", "built": False, "enabled": False})
                self.assertTrue(features.is_default(st))
                self.assertIs(features.enabled(cfg, "epics"), False)

    def test_a_switch_on_for_a_capability_this_version_lacks_changes_nothing(self):
        cfg = dict(BASE, features={"epics": True})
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
        cfg = dict(BASE, features={"triage": True, "epcis": True})
        st = features.state(cfg)
        self.assertEqual(st["unknown"], ["epcis", "triage"])
        self.assertIs(features.enabled(cfg, "epics"), False)
        self.assertEqual(features.describe(st),
                         "epics off (default; not in this version); unknown: epcis, triage (ignored)")

    def test_describe_and_text(self):
        self.assertEqual(features.describe(features.state(None)), "epics off (default; not in this version)")
        self.assertEqual(features.describe(features.state({"features": {"epics": True}})),
                         "epics on (repository; not in this version)")
        self.assertIsNone(features.from_text("not json"))
        self.assertIsNone(features.from_text("[1]"))
        self.assertEqual(features.from_text(json.dumps(dict(BASE, features={"epics": True})))["known"]["epics"]["on"],
                         True)


class Settings(unittest.TestCase):
    """schemas/repo-config: any lower-case name, boolean values; the rest refuses the settings."""

    def test_accepted(self):
        cfg = repoconfig.RepoConfig(dict(BASE, features={"epics": True, "future-thing": False}))
        self.assertIs(cfg.feature("epics"), False, "on, but not in this version")
        with built():
            self.assertIs(cfg.feature("epics"), True)
        self.assertIs(repoconfig.RepoConfig(dict(BASE)).feature("epics"), False)

    def test_refused(self):
        for bad in ({"epics": "yes"}, {"epics": 1}, {"Epics": True}, {"": True}, ["epics"], True):
            with self.subTest(bad=bad), self.assertRaises(repoconfig.ConfigError):
                repoconfig.RepoConfig(dict(BASE, features=bad))


class EpicGuard(unittest.TestCase):
    """driver._epic_guard asks the switch (dev and resume, stage 4)."""
    EPIC = {"labels": [{"name": "guild:children"}], "body": ""}

    def env(self, cfg):
        return types.SimpleNamespace(config=None if cfg is None else repoconfig.RepoConfig(cfg),
                                     mode=codes.RunMode.UNATTENDED.value)

    def test_off_refuses_unsupported_epic(self):
        for cfg, why in ((None, "epics are not supported yet: develop"),
                         (dict(BASE, features={"epics": True}), "this version has no epics support): develop")):
            with self.subTest(cfg=cfg), self.assertRaises(driver.Refused) as cm:
                driver._epic_guard(self.env(cfg), self.EPIC)
            self.assertEqual(cm.exception.reason, "unsupported-epic")
            self.assertIn(why, str(cm.exception))

    def test_on_and_built_lets_the_epic_through(self):
        with built():
            driver._epic_guard(self.env(dict(BASE, features={"epics": True})), self.EPIC)
            with self.assertRaises(driver.Refused) as cm:
                driver._epic_guard(self.env(BASE), self.EPIC)
            self.assertIn("switched off for this repository", str(cm.exception))

    def test_a_plain_issue_never_asks(self):
        driver._epic_guard(self.env(None), {"labels": [], "body": ""})


class SprintBlock(unittest.TestCase):
    def test_the_base_settings_carry_the_switches(self):
        text = json.dumps(dict(BASE, features={"epics": True})).encode()
        self.assertEqual(sprint._raw_config((None, None, text))["features"], {"epics": True})
        for got in (None, (None, None, None), (None, None, b"{"), (None, None, b"[]")):
            self.assertIsNone(sprint._raw_config(got))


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
        self.assertIn("- features: epics on (repository; not in this version)", cli._format_status(rep))
        rep["features"] = features.state(None)
        self.assertNotIn("features", cli._format_status(rep))


class InitShows(World):
    def test_doctor_and_propose_name_the_switches(self):
        d = self.init("doctor")
        self.assertEqual(d["features"]["known"]["epics"], {"on": False, "source": "default", "built": False,
                                                           "enabled": False})
        text = self.init("doctor", json_out=False)
        self.assertIn("    features: epics off (default; not in this version)", text)
        p = self.init("propose")
        self.assertTrue(features.is_default(p["features"]))
        self.assertIn("features: epics off (default; not in this version)", self.init("propose", json_out=False))

    def test_doctor_reads_the_committed_switches(self):
        self.repo.write(repoconfig.CONFIG_PATH, json.dumps(dict(BASE, features={"epics": True, "x": False})) + "\n")
        self.repo.commit("settings")
        d = self.init("doctor", want=4)                    # settings exist: `no-settings` says so (init.md P2.9-0)
        self.assertEqual(d["features"]["known"]["epics"]["source"], "repository")
        self.assertEqual(d["features"]["unknown"], ["x"])


if __name__ == "__main__":
    unittest.main()
