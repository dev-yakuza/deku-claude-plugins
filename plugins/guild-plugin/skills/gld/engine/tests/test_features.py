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
# 1.2.0 K1 (v120/k1-switch-table.md "K1 — 1.2.0 기본값"): the switches on by default, in KNOWN order; every other is off
K1_ON = ("disclosure", "slim-review-diff", "allow-test-change", "allow-foreign-file", "risk-to-leader", "role-text-v2",
         "leader-limits", "delta-review")
C1_ON = ("code-comments",)     # 1.3.0 C1 (coordinator decision 12-08): on by default from the dev version
# 1.3.0 C2 (v130-c2-report.md): test-files-not-irreversible on by default too, after code-comments in KNOWN order
C2_ON = ("test-files-not-irreversible",)
E1_ON = ("evidence-facts",)    # 1.3.0 E1 (coordinator decision D1 12-08): on by default; e2e-evidence off
B157_ON = ("board-cards",)     # 1.5.7 B (user decision 12-24): on by default — a board set up is its opt-in
E157_ON = ("transient-infra-stop",)   # 1.5.7 E P8 (user decision 12-24): on by default — a misclassification fix
D2_ON = ("bug-route",)         # 1.5.7 D2 P7 (user decision 12-24): on by default; additive-schema (P1b) off
W159_ON = ("worktree-cleanup",)  # 1.5.9 W (the user's request of 12-28): on by default — local folders, the branch stays
DEFAULT_ON = K1_ON + C1_ON + C2_ON + E1_ON + B157_ON + E157_ON + D2_ON + W159_ON
K1_ALL_OFF = dict(BASE, features=dict.fromkeys(K1_ON + C2_ON, False))  # a repository that turned every one of them off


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

    def test_disclosure_is_on_by_default_and_in_this_version(self):
        """1.2.0 D2 (plan-1-2 §2): every behaviour change of ② is behind the disclosure switch — 1.2.0 K1: on by
        default; a repository that wrote false keeps it off."""
        self.assertEqual((features.KNOWN["disclosure"]["default"], features.KNOWN["disclosure"]["built"]),
                         (True, True))
        self.assertIs(features.enabled(None, "disclosure"), True)
        self.assertIs(features.enabled(BASE, "disclosure"), True)
        self.assertIs(features.enabled(dict(BASE, features={"disclosure": False}), "disclosure"), False)
        self.assertIs(features.enabled(dict(BASE, features={"disclosure": True}), "disclosure"), True)
        self.assertEqual(features.off_reason(dict(BASE, features={"disclosure": False}), "disclosure"),
                         "disclosure are switched off for this repository (features.disclosure in "
                         ".claude/guild/config.json)")

    def test_slim_review_diff_is_on_by_default_and_in_this_version(self):
        """1.2.0 D6s (d6-design §7): the review roles' review.diff without this Issue's docs/specs/<N>/ — 1.2.0 K1: on
        by default, off when the repository says so."""
        self.assertEqual((features.KNOWN["slim-review-diff"]["default"], features.KNOWN["slim-review-diff"]["built"]),
                         (True, True))
        self.assertIs(features.enabled(None, "slim-review-diff"), True)
        self.assertIs(features.enabled(dict(BASE, features={"slim-review-diff": True}), "slim-review-diff"), True)
        self.assertIs(features.enabled(dict(BASE, features={"slim-review-diff": False}), "slim-review-diff"), False)

    def test_the_k1_defaults(self):
        """1.2.0 K1: exactly the eight switches of the K1 table are on by default (1.3.0: and code-comments,
        test-files-not-irreversible, evidence-facts), and each is in effect with no settings (what it requires is on
        by default too — K1's condition ⓓ); every one of them is off again when the repository writes false, and
        none of the rest is on by default."""
        self.assertEqual(tuple(n for n, spec in features.KNOWN.items() if spec["default"]), DEFAULT_ON)
        st = features.state(None)
        for name in features.KNOWN:
            if name in C1_ON + E1_ON + B157_ON + E157_ON + W159_ON:
                continue                                          # 1.3.0: test_code_comments_on_by_default, test_the_e1_switches;
                                                                  # 1.5.7 B: tests/test_boardcards.py; 1.5.7 E:
                                                                  # tests/test_transient_infra.py; 1.5.9 W:
                                                                  # tests/test_worktrees.py
            with self.subTest(name=name):
                self.assertIs(features.enabled(None, name), name in DEFAULT_ON)
                self.assertEqual(st["known"][name]["on"], name in DEFAULT_ON)
                self.assertEqual(st["known"][name]["source"], "default")
                if name in DEFAULT_ON:
                    self.assertLessEqual(set(features.KNOWN[name].get("requires", ())), set(DEFAULT_ON))
                    self.assertIsNone(features.off_reason(None, name))
                    self.assertIs(features.enabled(dict(BASE, features={name: False}), name), False)
                    self.assertIs(features.enabled(K1_ALL_OFF, name), False)
        off = features.state(K1_ALL_OFF)
        self.assertFalse(features.is_default(off))
        self.assertEqual([n for n, s in off["known"].items() if s["on"]], list(C1_ON + E1_ON + B157_ON + E157_ON + D2_ON + W159_ON))
        self.assertEqual([n for n, s in off["known"].items() if s["source"] == "repository"], list(K1_ON + C2_ON))

    def test_the_e1_switches(self):
        """1.3.0 E1: evidence-facts on by default, e2e-evidence off and needs it — the two switches right after D1's
        (1.3.0 V, L, K and E2 come after them)."""
        self.assertEqual(list(features.KNOWN)[19:21], ["evidence-facts", "e2e-evidence"])
        self.assertEqual((features.KNOWN["evidence-facts"]["default"], features.KNOWN["evidence-facts"].get("requires")),
                         (True, None))
        self.assertEqual((features.KNOWN["e2e-evidence"]["default"], features.KNOWN["e2e-evidence"]["requires"]),
                         (False, ("evidence-facts",)))
        self.assertIs(features.enabled(None, "evidence-facts"), True)
        self.assertIs(features.enabled(None, "e2e-evidence"), False)
        self.assertIs(features.enabled(dict(BASE, features={"e2e-evidence": True}), "e2e-evidence"), True)
        self.assertIs(features.enabled(dict(BASE, features={"e2e-evidence": True, "evidence-facts": False}),
                                       "e2e-evidence"), False)

    def test_the_e2_switch(self):
        """1.3.0 E2: human-evidence is off by default, and needs evidence-facts (1.4.0 P4: repo-contracts comes right after
        it)."""
        self.assertEqual(list(features.KNOWN)[list(features.KNOWN).index("human-evidence") + 1], "repo-contracts")
        self.assertEqual((features.KNOWN["human-evidence"]["default"], features.KNOWN["human-evidence"]["requires"]),
                         (False, ("evidence-facts",)))
        self.assertIs(features.enabled(None, "human-evidence"), False)
        self.assertIs(features.enabled(dict(BASE, features={"human-evidence": True}), "human-evidence"), True)
        self.assertIs(features.enabled(dict(BASE, features={"human-evidence": True, "evidence-facts": False}),
                                       "human-evidence"), False)

    def test_repo_contracts(self):
        """1.4.0 P4: repo-contracts is P's switch (G1's two come right after it), built, off by default, needing
        nothing."""
        known = list(features.KNOWN)
        self.assertEqual(known[known.index("repo-contracts") + 1], "goal-proposals")
        spec = features.KNOWN["repo-contracts"]
        self.assertEqual((spec["default"], spec["built"], spec.get("requires")), (False, True, None))
        self.assertIs(features.enabled(None, "repo-contracts"), False)
        self.assertIs(features.enabled(dict(BASE, features={"repo-contracts": True}), "repo-contracts"), True)

    def test_the_g1_switch(self):
        """1.4.0 G1 (decision G-8): goal-proposals and watch-issues come after repo-contracts (F1's flow after them —
        1.4.0 merge 2), off by default, built, need nothing."""
        known = list(features.KNOWN)
        i = known.index("goal-proposals")
        self.assertEqual(known[i:i + 3], ["goal-proposals", "watch-issues", "flow"])
        spec = features.KNOWN["goal-proposals"]
        self.assertEqual((spec["default"], spec["built"], spec.get("requires")), (False, True, None))
        self.assertIs(features.enabled(None, "goal-proposals"), False)
        self.assertIs(features.enabled(dict(BASE, features={"goal-proposals": True}), "goal-proposals"), True)
        spec = features.KNOWN["watch-issues"]
        self.assertEqual((spec["default"], spec["built"], spec.get("requires")), (False, True, None))
        self.assertIs(features.enabled(None, "watch-issues"), False)
        self.assertIs(features.enabled(dict(BASE, features={"watch-issues": True}), "watch-issues"), True)

    def test_the_flow_switch(self):
        """1.4.0 F1-4 (FL-16): flow is off by default, needs nothing, and is in this version."""
        spec = features.KNOWN["flow"]
        self.assertEqual((spec["default"], spec["built"], spec.get("requires")), (False, True, None))
        self.assertIs(features.enabled(None, "flow"), False)
        self.assertIs(features.enabled(dict(BASE, features={"flow": True}), "flow"), True)

    def test_the_flow_evolve_switch(self):
        """1.4.0 F1-11 (FL-7, the user's decision of 12-09): flow-evolve comes after flow, is off by default, is in this
        version, and needs flow — on alone it has no effect (not a refusal)."""
        self.assertEqual(list(features.KNOWN)[list(features.KNOWN).index("flow") + 1], "flow-evolve")
        spec = features.KNOWN["flow-evolve"]
        self.assertEqual((spec["default"], spec["built"], spec["requires"]), (False, True, ("flow",)))
        self.assertIs(features.enabled(None, "flow-evolve"), False)
        self.assertIs(features.enabled(dict(BASE, features={"flow-evolve": True}), "flow-evolve"), False)
        self.assertIs(features.enabled(dict(BASE, features={"flow-evolve": True, "flow": True}), "flow-evolve"), True)
        self.assertIn("flow-evolve has no effect without flow",
                      features.off_reason(dict(BASE, features={"flow-evolve": True}), "flow-evolve"))

    def test_the_retro_tune_switch(self):
        """1.5.0 item 1 (decision RT-5): retro-tune comes after maintenance (1.5.0 merge 4: item 2's switch sits between
        knowledge-usage and it), off by default, built, and needs flow."""
        known = list(features.KNOWN)
        self.assertEqual(known[known.index("maintenance") + 1], "retro-tune")
        spec = features.KNOWN["retro-tune"]
        self.assertEqual((spec["default"], spec["built"], spec["requires"]), (False, True, ("flow",)))
        self.assertIs(features.enabled(None, "retro-tune"), False)
        self.assertIs(features.enabled(dict(BASE, features={"retro-tune": True}), "retro-tune"), False)
        self.assertIs(features.enabled(dict(BASE, features={"retro-tune": True, "flow": True}), "retro-tune"), True)

    def test_the_h1_switch(self):
        """1.4.0 H1: health-facts then health-propose come after F1's flow-evolve (1.4.0 merge 2), off by default
        (decision H-2); health-propose needs health-facts (H1-9)."""
        known = list(features.KNOWN)
        i = known.index("flow-evolve")
        self.assertEqual(known[i + 1:i + 3], ["health-facts", "health-propose"])
        self.assertEqual((features.KNOWN["health-facts"]["default"], features.KNOWN["health-facts"].get("requires")),
                         (False, None))
        self.assertIs(features.enabled(None, "health-facts"), False)
        self.assertIs(features.enabled(dict(BASE, features={"health-facts": True}), "health-facts"), True)
        self.assertEqual((features.KNOWN["health-propose"]["default"], features.KNOWN["health-propose"]["requires"]),
                         (False, ("health-facts",)))
        self.assertIs(features.enabled(None, "health-propose"), False)
        self.assertIs(features.enabled(dict(BASE, features={"health-propose": True}), "health-propose"), False)
        self.assertIs(features.enabled(dict(BASE, features={"health-propose": True, "health-facts": True}),
                                       "health-propose"), True)

    def test_the_evolve_method_switch(self):
        """1.4.0 merge 2 H1-10 (decision H-2): evolve-method comes after health-propose, off by default, built, and
        needs repo-contracts (its method proposals are repository contract overrides)."""
        known = list(features.KNOWN)
        self.assertEqual(known[known.index("health-propose") + 1], "evolve-method")
        spec = features.KNOWN["evolve-method"]
        self.assertEqual((spec["default"], spec["built"], spec["requires"]), (False, True, ("repo-contracts",)))
        self.assertIs(features.enabled(None, "evolve-method"), False)
        self.assertIs(features.enabled(dict(BASE, features={"evolve-method": True}), "evolve-method"), False)
        self.assertIs(features.enabled(dict(BASE, features={"evolve-method": True, "repo-contracts": True}),
                                       "evolve-method"), True)

    def test_the_review_lean_switch(self):
        """1.4.1 lean ③: review-lean comes after evolve-method (1.4.1 merge: know's two follow it), off by default,
        built, needs nothing."""
        self.assertEqual(list(features.KNOWN)[list(features.KNOWN).index("evolve-method") + 1], "review-lean")
        spec = features.KNOWN["review-lean"]
        self.assertEqual((spec["default"], spec["built"], spec.get("requires")), (False, True, None))
        self.assertIs(features.enabled(None, "review-lean"), False)
        self.assertIs(features.enabled(dict(BASE, features={"review-lean": True}), "review-lean"), True)

    def test_the_maintenance_switch(self):
        """1.5.0 item 2 (MT-9): maintenance comes right after knowledge-usage (the neighbour check — 1.5.0 F1t's
        retro-tune follows it after their merge), is off by default, built, and needs flow — on alone it has no
        effect (not a refusal)."""
        known = list(features.KNOWN)
        self.assertEqual(known[known.index("knowledge-usage") + 1], "maintenance")
        spec = features.KNOWN["maintenance"]
        self.assertEqual((spec["default"], spec["built"], spec["requires"]), (False, True, ("flow",)))
        self.assertIs(features.enabled(None, "maintenance"), False)
        self.assertIs(features.enabled(dict(BASE, features={"maintenance": True}), "maintenance"), False)
        self.assertIs(features.enabled(dict(BASE, features={"maintenance": True, "flow": True}), "maintenance"), True)
        self.assertIn("maintenance has no effect without flow",
                      features.off_reason(dict(BASE, features={"maintenance": True}), "maintenance"))

    def test_code_comments_on_by_default(self):
        """1.3.0 C1: code-comments is the first switch after the 1.2.0 ones (1.3.0 C2, D1, E1, V, L and K come after it), on by
        default, and needs disclosure and role-text-v2 (the check text is in the v2 task only; the facts ride on the
        disclosure record) — off with either of them; a repository that writes false turns it off. Until its code is in (`built`), never enabled."""
        name = "code-comments"
        spec = features.KNOWN[name]
        self.assertEqual(list(features.KNOWN)[15], name)
        self.assertEqual((spec["default"], spec["requires"]), (True, ("disclosure", "role-text-v2")))
        self.assertIs(features.enabled(None, name), spec["built"])
        self.assertIs(features.enabled(dict(BASE, features={name: False}), name), False)
        for need in ("disclosure", "role-text-v2"):
            with self.subTest(without=need):
                self.assertIs(features.enabled(dict(BASE, features={need: False}), name), False)
        self.assertEqual(features.state(None)["known"][name]["on"], True)

    RULES = ("allow-test-change", "allow-config-change", "allow-foreign-file", "risk-to-leader")

    FOUR_FIVE = ("role-text-v2", "code-mode", "work-notes", "methods", "leader-limits", "stage-select", "delta-review")

    def test_the_seven_switches_of_four_and_five(self):
        """1.2.0 W0 (plan-4-5 §2): the seven ④⑤ switches are in the table, after the ③ ones — 1.2.0 K1: role-text-v2,
        leader-limits and delta-review on by default, the rest off; role-text-v2 needs disclosure, stage-select (1.2.0
        FR1) role-text-v2 and so disclosure. One not built yet is never enabled, whatever the settings say."""
        self.assertEqual(list(features.KNOWN)[8:15], list(self.FOUR_FIVE))       # 1.3.0 C1 / C2 / D1 come after
        needs = {"role-text-v2": ("disclosure",), "stage-select": ("disclosure", "role-text-v2")}
        for name in self.FOUR_FIVE:
            with self.subTest(name=name):
                spec = features.KNOWN[name]
                self.assertIs(spec["default"], name in K1_ON)
                self.assertEqual(spec.get("requires"), needs.get(name))
                on = dict(BASE, features={name: True, "disclosure": True, "role-text-v2": True})
                self.assertIs(features.enabled(on, name), spec["built"])
                if not spec["built"]:
                    self.assertIn("not supported yet", features.off_reason(on, name))

    def test_the_four_rule_switches_need_disclosure(self):
        """1.2.0 A2 (plan-e-3 §2.1): the four ③ switches, in this version, and in effect only with `disclosure` on —
        on without it (1.2.0 K1: disclosure is on by default, so the repository wrote it false): not enabled, the
        status line says so, the settings are not refused. 1.2.0 K1: on by default but allow-config-change."""
        self.assertEqual(list(features.KNOWN)[4:8], list(self.RULES))
        for name in self.RULES:
            with self.subTest(name=name):
                spec, default = features.KNOWN[name], name in K1_ON
                self.assertEqual((spec["default"], spec["built"], spec["requires"]), (default, True, ("disclosure",)))
                self.assertIs(features.enabled(None, name), default)
                alone = dict(BASE, features={name: True, "disclosure": False})
                both = dict(BASE, features={name: True, "disclosure": True})
                self.assertIs(features.enabled(alone, name), False)
                self.assertIs(features.enabled(dict(BASE, features={name: True}), name), True, "disclosure by default")
                self.assertIs(features.enabled(both, name), True)
                self.assertIs(features.enabled(dict(BASE, features={name: False, "disclosure": True}), name), False)
                self.assertIs(features.enabled(dict(BASE, features={name: False}), name), False)
                self.assertIs(repoconfig.RepoConfig(alone).feature(name), False, "accepted, not in effect")
                self.assertIs(repoconfig.RepoConfig(both).feature(name), True)
                self.assertEqual(features.state(alone)["known"][name], {"on": True, "source": "repository", "built": True,
                                                                        "enabled": False, "requires": ["disclosure"]})
                self.assertEqual(features.state(both)["known"][name]["enabled"], True)
                self.assertEqual(features.state(None)["known"][name], {"on": default, "source": "default",
                                                                       "built": True, "enabled": default,
                                                                       "requires": ["disclosure"]})
                self.assertEqual(features.off_reason(alone, name),
                                 f"{name} has no effect without disclosure (features.{name} is on, features.disclosure "
                                 "is off in .claude/guild/config.json)")
                if default:
                    self.assertIsNone(features.off_reason(BASE, name))
                    self.assertEqual(features.off_reason(dict(BASE, features={"disclosure": False}), name),
                                     f"{name} has no effect without disclosure (features.{name} is on, "
                                     "features.disclosure is off in .claude/guild/config.json)")
                else:
                    self.assertEqual(features.off_reason(BASE, name), f"{name} are switched off for this repository "
                                     f"(features.{name} in .claude/guild/config.json)")
                self.assertEqual(features.off_reason(dict(BASE, features={name: False}), name),
                                 f"{name} are switched off for this repository (features.{name} in "
                                 ".claude/guild/config.json)")
                self.assertIsNone(features.off_reason(both, name))
        self.assertNotIn("requires", features.state(None)["known"]["disclosure"], "the switches of before keep their keys")

    def test_every_requires_is_known_and_lists_what_it_requires(self):
        """1.2.0 FR1: a requires is a tuple of known switches other than itself, and it names what each of them
        requires too — the list alone is what a repository turns on with the switch (K1's condition ⓓ reads it)."""
        for name, spec in features.KNOWN.items():
            need = spec.get("requires", ())
            with self.subTest(name=name):
                self.assertIsInstance(need, tuple)
                self.assertNotIn(name, need)
                self.assertLessEqual(set(need), set(features.KNOWN))
                for n in need:
                    self.assertLessEqual(set(features.KNOWN[n].get("requires", ())), set(need), n)
                every = dict(BASE, features=dict.fromkeys((name,) + need, True))
                self.assertIs(features.enabled(every, name), spec["built"])
                for n in need:
                    self.assertIs(features.enabled(dict(BASE, features=dict(every["features"], **{n: False})), name),
                                  False, f"without {n}")

    def test_stage_select_needs_role_text_v2_and_disclosure(self):
        """1.2.0 FR1 (K1 mismatch 4): stage-select's analysis sentences are only in the v2 texts and design-format
        needs both — on without role-text-v2 (or without disclosure, which role-text-v2 needs) it is not in effect;
        the reason and the status line name the switches that are off."""
        sel = "stage-select"
        for feats, off in (({sel: True, "disclosure": False, "role-text-v2": False}, ["disclosure", "role-text-v2"]),
                           ({sel: True, "disclosure": True, "role-text-v2": False}, ["role-text-v2"]),
                           ({sel: True, "role-text-v2": True, "disclosure": False}, ["disclosure"]),
                           ({sel: True, "role-text-v2": False}, ["role-text-v2"])):   # 1.2.0 K1: both on by default
            cfg = dict(BASE, features=feats)
            with self.subTest(features=feats):
                self.assertIs(features.enabled(cfg, sel), False)
                self.assertIs(repoconfig.RepoConfig(cfg).feature(sel), False, "accepted, not in effect")
                self.assertEqual(features.state(cfg)["known"][sel], {
                    "on": True, "source": "repository", "built": True, "enabled": False,
                    "requires": ["disclosure", "role-text-v2"]})
                self.assertEqual(features.off_reason(cfg, sel),
                                 f"stage-select has no effect without {' and '.join(off)} (features.stage-select is "
                                 f"on, {', '.join('features.' + n for n in off)} {'is' if len(off) == 1 else 'are'} "
                                 "off in .claude/guild/config.json)")
                self.assertIn(f"stage-select on (repository; needs {' and '.join(off)} on — no effect)",
                              features.describe(features.state(cfg)))
        every = dict(BASE, features={sel: True, "disclosure": True, "role-text-v2": True})
        self.assertIs(features.enabled(every, sel), True)
        self.assertIs(features.enabled(dict(BASE, features={sel: True}), sel), True, "1.2.0 K1: what it needs is on")
        self.assertIsNone(features.off_reason(every, sel))
        self.assertIn("stage-select on (repository),", features.describe(features.state(every)))

    def test_the_status_line_warns_of_a_rule_switch_without_disclosure(self):
        line = features.describe(features.state({"features": {"allow-test-change": True, "risk-to-leader": True,
                                                              "disclosure": False}}))
        self.assertIn("disclosure off (repository)", line)
        self.assertIn("allow-test-change on (repository; needs disclosure on — no effect)", line)
        self.assertIn("risk-to-leader on (repository; needs disclosure on — no effect)", line)
        self.assertIn("allow-config-change off (default),", line)
        line = features.describe(features.state({"features": {"allow-test-change": True, "disclosure": True}}))
        self.assertIn("disclosure on (repository)", line)
        self.assertIn("allow-test-change on (repository),", line)
        self.assertNotIn("no effect", line)
        line = features.describe(features.state({"features": {"disclosure": False}}))      # 1.2.0 K1: on by default
        for name in ("allow-test-change", "allow-foreign-file", "risk-to-leader", "role-text-v2"):
            self.assertIn(f"{name} on (default; needs disclosure on — no effect)", line)
        self.assertIn("allow-config-change off (default),", line)
        self.assertIn("stage-select off (default),", line)

    def test_every_known_name_fits_the_settings_schema(self):
        """A name the schema refuses could never be switched on (the settings would be refused whole)."""
        for name in features.KNOWN:
            with self.subTest(name=name):
                need = features.KNOWN[name].get("requires", ())                 # 1.2.0 A2: with what it needs
                self.assertIs(repoconfig.RepoConfig(dict(BASE, features=dict({name: True}, **dict.fromkeys(need, True)))
                                                    ).feature(name), features.KNOWN[name]["built"])   # 1.2.0 W0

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
        self.assertEqual(features.describe(st), "epics off (default), triage off (default), disclosure on (default), slim-review-diff on (default), allow-test-change on (default), allow-config-change off (default), allow-foreign-file on (default), risk-to-leader on (default), role-text-v2 on (default), code-mode off (default), work-notes off (default), methods off (default), leader-limits on (default), stage-select off (default), delta-review on (default), code-comments on (default), test-files-not-irreversible on (default), dashboard off (default), review-feed off (default), evidence-facts on (default), e2e-evidence off (default), evolve-aftermath off (default), local-llm off (default), knowledge off (default), human-evidence off (default), repo-contracts off (default), goal-proposals off (default), watch-issues off (default), flow off (default), flow-evolve off (default), health-facts off (default), health-propose off (default), evolve-method off (default), review-lean off (default), knowledge-triggers off (default), knowledge-usage off (default), maintenance off (default), retro-tune off (default), delete-orphan-goldens off (default), flow-aftercare off (default), board-cards on (default), triage-auto off (default), transient-infra-stop on (default), prerequisite-wait off (default), plan-decision-reuse off (default), plan-notes-to-done-gate off (default), bug-route on (default), additive-schema off (default), test-change-reuse off (default), done-approval-reuse off (default), worktree-cleanup on (default), local-test-cases off (default); "
                         "unknown: epcis, triag (ignored)")
        with built(False):
            self.assertEqual(features.describe(st), "epics off (default), triage off (default), disclosure on "
                             "(default), slim-review-diff on (default), allow-test-change on (default), allow-config-change off (default), allow-foreign-file on (default), risk-to-leader on (default), role-text-v2 on (default), code-mode off (default), work-notes off (default), methods off (default), leader-limits on (default), stage-select off (default), delta-review on (default), code-comments on (default), test-files-not-irreversible on (default), dashboard off (default), review-feed off (default), evidence-facts on (default), e2e-evidence off (default), evolve-aftermath off (default), local-llm off (default), knowledge off (default), human-evidence off (default), repo-contracts off (default), goal-proposals off (default), watch-issues off (default), flow off (default), flow-evolve off (default), health-facts off (default), health-propose off (default), evolve-method off (default), review-lean off (default), knowledge-triggers off (default), knowledge-usage off (default), maintenance off (default), retro-tune off (default), delete-orphan-goldens off (default), flow-aftercare off (default), board-cards on (default), triage-auto off (default), transient-infra-stop on (default), prerequisite-wait off (default), plan-decision-reuse off (default), plan-notes-to-done-gate off (default), bug-route on (default), additive-schema off (default), test-change-reuse off (default), done-approval-reuse off (default), worktree-cleanup on (default), local-test-cases off (default); unknown: epcis, triag (ignored)", "a state keeps what it was made with")
            self.assertEqual(features.describe(features.state(cfg)), "epics off (default; not in this version), "
                             "triage off (default), disclosure on (default), slim-review-diff on (default), allow-test-change on (default), allow-config-change off (default), allow-foreign-file on (default), risk-to-leader on (default), role-text-v2 on (default), code-mode off (default), work-notes off (default), methods off (default), leader-limits on (default), stage-select off (default), delta-review on (default), code-comments on (default), test-files-not-irreversible on (default), dashboard off (default), review-feed off (default), evidence-facts on (default), e2e-evidence off (default), evolve-aftermath off (default), local-llm off (default), knowledge off (default), human-evidence off (default), repo-contracts off (default), goal-proposals off (default), watch-issues off (default), flow off (default), flow-evolve off (default), health-facts off (default), health-propose off (default), evolve-method off (default), review-lean off (default), knowledge-triggers off (default), knowledge-usage off (default), maintenance off (default), retro-tune off (default), delete-orphan-goldens off (default), flow-aftercare off (default), board-cards on (default), triage-auto off (default), transient-infra-stop on (default), prerequisite-wait off (default), plan-decision-reuse off (default), plan-notes-to-done-gate off (default), bug-route on (default), additive-schema off (default), test-change-reuse off (default), done-approval-reuse off (default), worktree-cleanup on (default), local-test-cases off (default); unknown: epcis, triag (ignored)")

    def test_describe_and_text(self):
        self.assertEqual(features.describe(features.state(None)),
                         "epics off (default), triage off (default), disclosure on (default), slim-review-diff on (default), allow-test-change on (default), allow-config-change off (default), allow-foreign-file on (default), risk-to-leader on (default), role-text-v2 on (default), code-mode off (default), work-notes off (default), methods off (default), leader-limits on (default), stage-select off (default), delta-review on (default), code-comments on (default), test-files-not-irreversible on (default), dashboard off (default), review-feed off (default), evidence-facts on (default), e2e-evidence off (default), evolve-aftermath off (default), local-llm off (default), knowledge off (default), human-evidence off (default), repo-contracts off (default), goal-proposals off (default), watch-issues off (default), flow off (default), flow-evolve off (default), health-facts off (default), health-propose off (default), evolve-method off (default), review-lean off (default), knowledge-triggers off (default), knowledge-usage off (default), maintenance off (default), retro-tune off (default), delete-orphan-goldens off (default), flow-aftercare off (default), board-cards on (default), triage-auto off (default), transient-infra-stop on (default), prerequisite-wait off (default), plan-decision-reuse off (default), plan-notes-to-done-gate off (default), bug-route on (default), additive-schema off (default), test-change-reuse off (default), done-approval-reuse off (default), worktree-cleanup on (default), local-test-cases off (default)")
        self.assertEqual(features.describe(features.state({"features": {"epics": True}})),
                         "epics on (repository), triage off (default), disclosure on (default), slim-review-diff on (default), allow-test-change on (default), allow-config-change off (default), allow-foreign-file on (default), risk-to-leader on (default), role-text-v2 on (default), code-mode off (default), work-notes off (default), methods off (default), leader-limits on (default), stage-select off (default), delta-review on (default), code-comments on (default), test-files-not-irreversible on (default), dashboard off (default), review-feed off (default), evidence-facts on (default), e2e-evidence off (default), evolve-aftermath off (default), local-llm off (default), knowledge off (default), human-evidence off (default), repo-contracts off (default), goal-proposals off (default), watch-issues off (default), flow off (default), flow-evolve off (default), health-facts off (default), health-propose off (default), evolve-method off (default), review-lean off (default), knowledge-triggers off (default), knowledge-usage off (default), maintenance off (default), retro-tune off (default), delete-orphan-goldens off (default), flow-aftercare off (default), board-cards on (default), triage-auto off (default), transient-infra-stop on (default), prerequisite-wait off (default), plan-decision-reuse off (default), plan-notes-to-done-gate off (default), bug-route on (default), additive-schema off (default), test-change-reuse off (default), done-approval-reuse off (default), worktree-cleanup on (default), local-test-cases off (default)")
        self.assertEqual(features.describe(features.state({"features": {"triage": True}})),
                         "epics off (default), triage on (repository), disclosure on (default), slim-review-diff on (default), allow-test-change on (default), allow-config-change off (default), allow-foreign-file on (default), risk-to-leader on (default), role-text-v2 on (default), code-mode off (default), work-notes off (default), methods off (default), leader-limits on (default), stage-select off (default), delta-review on (default), code-comments on (default), test-files-not-irreversible on (default), dashboard off (default), review-feed off (default), evidence-facts on (default), e2e-evidence off (default), evolve-aftermath off (default), local-llm off (default), knowledge off (default), human-evidence off (default), repo-contracts off (default), goal-proposals off (default), watch-issues off (default), flow off (default), flow-evolve off (default), health-facts off (default), health-propose off (default), evolve-method off (default), review-lean off (default), knowledge-triggers off (default), knowledge-usage off (default), maintenance off (default), retro-tune off (default), delete-orphan-goldens off (default), flow-aftercare off (default), board-cards on (default), triage-auto off (default), transient-infra-stop on (default), prerequisite-wait off (default), plan-decision-reuse off (default), plan-notes-to-done-gate off (default), bug-route on (default), additive-schema off (default), test-change-reuse off (default), done-approval-reuse off (default), worktree-cleanup on (default), local-test-cases off (default)")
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
        self.assertIn("- features: epics on (repository), triage off (default), disclosure on (default), slim-review-diff on (default), allow-test-change on (default), allow-config-change off (default), allow-foreign-file on (default), risk-to-leader on (default), role-text-v2 on (default), code-mode off (default), work-notes off (default), methods off (default), leader-limits on (default), stage-select off (default), delta-review on (default), code-comments on (default), test-files-not-irreversible on (default), dashboard off (default), review-feed off (default), evidence-facts on (default), e2e-evidence off (default), evolve-aftermath off (default), local-llm off (default), knowledge off (default), human-evidence off (default), repo-contracts off (default), goal-proposals off (default), watch-issues off (default), flow off (default), flow-evolve off (default), health-facts off (default), health-propose off (default), evolve-method off (default), review-lean off (default), knowledge-triggers off (default), knowledge-usage off (default), maintenance off (default), retro-tune off (default), delete-orphan-goldens off (default), flow-aftercare off (default), board-cards on (default), triage-auto off (default), transient-infra-stop on (default), prerequisite-wait off (default), plan-decision-reuse off (default), plan-notes-to-done-gate off (default), bug-route on (default), additive-schema off (default), test-change-reuse off (default), done-approval-reuse off (default), worktree-cleanup on (default), local-test-cases off (default)\n", cli._format_status(rep) + "\n")
        rep["features"] = features.state(None)
        self.assertNotIn("features", cli._format_status(rep))


class InitShows(World):
    def test_doctor_and_propose_name_the_switches(self):
        d = self.init("doctor")
        self.assertEqual(d["features"]["known"]["epics"], {"on": False, "source": "default", "built": True,
                                                           "enabled": False})
        text = self.init("doctor", json_out=False)
        self.assertIn("    features: epics off (default), triage off (default), disclosure on (default), slim-review-diff on (default), allow-test-change on (default), allow-config-change off (default), allow-foreign-file on (default), risk-to-leader on (default), role-text-v2 on (default), code-mode off (default), work-notes off (default), methods off (default), leader-limits on (default), stage-select off (default), delta-review on (default), code-comments on (default), test-files-not-irreversible on (default), dashboard off (default), review-feed off (default), evidence-facts on (default), e2e-evidence off (default), evolve-aftermath off (default), local-llm off (default), knowledge off (default), human-evidence off (default), repo-contracts off (default), goal-proposals off (default), watch-issues off (default), flow off (default), flow-evolve off (default), health-facts off (default), health-propose off (default), evolve-method off (default), review-lean off (default), knowledge-triggers off (default), knowledge-usage off (default), maintenance off (default), retro-tune off (default), delete-orphan-goldens off (default), flow-aftercare off (default), board-cards on (default), triage-auto off (default), transient-infra-stop on (default), prerequisite-wait off (default), plan-decision-reuse off (default), plan-notes-to-done-gate off (default), bug-route on (default), additive-schema off (default), test-change-reuse off (default), done-approval-reuse off (default), worktree-cleanup on (default), local-test-cases off (default)\n", text)
        p = self.init("propose")
        self.assertTrue(features.is_default(p["features"]))
        self.assertIn("features: epics off (default), triage off (default), disclosure on (default), slim-review-diff on (default), allow-test-change on (default), allow-config-change off (default), allow-foreign-file on (default), risk-to-leader on (default), role-text-v2 on (default), code-mode off (default), work-notes off (default), methods off (default), leader-limits on (default), stage-select off (default), delta-review on (default), code-comments on (default), test-files-not-irreversible on (default), dashboard off (default), review-feed off (default), evidence-facts on (default), e2e-evidence off (default), evolve-aftermath off (default), local-llm off (default), knowledge off (default), human-evidence off (default), repo-contracts off (default), goal-proposals off (default), watch-issues off (default), flow off (default), flow-evolve off (default), health-facts off (default), health-propose off (default), evolve-method off (default), review-lean off (default), knowledge-triggers off (default), knowledge-usage off (default), maintenance off (default), retro-tune off (default), delete-orphan-goldens off (default), flow-aftercare off (default), board-cards on (default), triage-auto off (default), transient-infra-stop on (default), prerequisite-wait off (default), plan-decision-reuse off (default), plan-notes-to-done-gate off (default), bug-route on (default), additive-schema off (default), test-change-reuse off (default), done-approval-reuse off (default), worktree-cleanup on (default), local-test-cases off (default) —", self.init("propose", json_out=False))

    def test_doctor_reads_the_committed_switches(self):
        self.repo.write(repoconfig.CONFIG_PATH, json.dumps(dict(BASE, features={"epics": True, "x": False})) + "\n")
        self.repo.commit("settings")
        d = self.init("doctor")              # settings exist: `settings: present`, ok (1.5.3 C7; init.md P2.9-0)
        self.assertEqual(d["settings"], "present")
        self.assertEqual(d["features"]["known"]["epics"]["source"], "repository")
        self.assertEqual(d["features"]["unknown"], ["x"])


class DashboardSwitch(unittest.TestCase):
    """1.3.0 D1 F8 (v130/d1-dashboard-design.md §4, D-4): features.dashboard is built and off by default."""

    def test_built_off_by_default_no_requires(self):
        spec = features.KNOWN["dashboard"]
        self.assertEqual((spec["default"], spec["built"], spec.get("requires")), (False, True, None))
        self.assertFalse(features.enabled(None, "dashboard"))
        self.assertTrue(features.enabled({"features": {"dashboard": True}}, "dashboard"))
        self.assertIn("dashboard off (default), review-feed off (default)", features.describe(features.state(None)))
        self.assertIn("dashboard on (repository)", features.describe(features.state({"features": {"dashboard": True}})))

    def test_review_feed_is_built_and_off_by_default(self):
        """F10 (D-5): the review command's Step 1 reads the feed first only when a repository turns it on."""
        spec = features.KNOWN["review-feed"]
        self.assertEqual((spec["default"], spec["built"], spec.get("requires")), (False, True, None))
        self.assertFalse(features.enabled(None, "review-feed"))
        self.assertTrue(features.enabled({"features": {"review-feed": True}}, "review-feed"))

    def test_local_llm_is_built_and_off_by_default(self):
        """1.3.0 L6 (L-1): off by default, no requires — the machine's llm.json must turn the local model on too."""
        spec = features.KNOWN["local-llm"]
        self.assertEqual((spec["default"], spec["built"], spec.get("requires")), (False, True, None))
        self.assertFalse(features.enabled(None, "local-llm"))
        self.assertTrue(features.enabled({"features": {"local-llm": True}}, "local-llm"))
        self.assertEqual(list(features.KNOWN)[22], "local-llm")                     # after E1's two and V13's


if __name__ == "__main__":
    unittest.main()
