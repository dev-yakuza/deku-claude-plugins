"""1.2.0 L4: policy.stages.select — the step selection rules of data/policy/stage-select.json.

  class        what is checked
  Table        the table reads and is checked: every rule step is a step of a plugin template or a data/steps
               contract, none of `always` or a step without a role, a bad condition is a ValueError
  PathKinds    test / code / docs / config and the screen flag of typical paths
  Rules        each row of plan-4-5 §3.2 L4 on the plugin templates: always kept, review-design by size or structure,
               qa by surfaces or a screen path, design dropped when small, the short path for documents /
               configuration only (review-tests back with a test change), ac-coverage follows test-cases, the #2150
               template rule
  Unknown      a missing analysis field or an unknown change keeps the step (three-valued logic)

No LLM, no network, no git.
"""

import copy
import glob
import json
import os
import unittest
from unittest import mock

from gxengine.policy import stages as S

ENGINE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def template(name):
    with open(os.path.join(ENGINE, "data", "templates", f"{name}.json"), encoding="utf-8") as fh:
        return json.load(fh)


def dropped(name, analysis, changed, issue=None):
    t = template(name)
    steps, reasons = S.select(t, analysis, changed, issue=issue)
    return None if steps is None else [s["id"] for s in t["steps"] if s["id"] not in steps], reasons


SMALL = {"size": "small"}
MEDIUM = {"size": "medium"}
CODE = [{"path": "lib/src/a.dart", "change": "modified"}]
SCREEN = [{"path": "lib/features/home_screen/home_screen.dart", "change": "modified"}]
DOCS = [{"path": "README.md", "change": "modified"}, {"path": "docs/specs/185/ux.md", "change": "modified"}]
CONFIG = [{"path": ".github/workflows/ci.yml", "change": "modified"}]


class Table(unittest.TestCase):
    def test_reads(self):
        t = S.table()
        self.assertEqual(t["format"], S.FORMAT)
        self.assertTrue(t["rules"])

    def test_rule_steps_are_steps(self):
        known = {s["id"] for f in glob.glob(os.path.join(ENGINE, "data", "templates", "*.json"))
                 for s in json.load(open(f, encoding="utf-8"))["steps"]}
        known |= {os.path.basename(f)[:-5] for f in glob.glob(os.path.join(ENGINE, "data", "steps", "*.json"))}
        t = S.table()
        named = {s for r in t["rules"] for s in r["steps"]} | set(t["follows"]) | set(t["follows"].values()) \
            | set(t["always"])
        self.assertEqual(named - known, set())
        templates = {os.path.basename(f)[:-5] for f in glob.glob(os.path.join(ENGINE, "data", "templates", "*.json"))}
        self.assertEqual({r["template"] for r in t["template_rules"]} - templates, set())

    def test_rule_steps_have_roles_and_follows_do_not(self):
        for f in glob.glob(os.path.join(ENGINE, "data", "templates", "*.json")):
            steps = {s["id"]: s for s in json.load(open(f, encoding="utf-8"))["steps"]}
            for r in S.table()["rules"]:
                for s in r["steps"]:
                    if s in steps:
                        self.assertTrue(steps[s].get("role"), (f, s))
            for s in S.table()["follows"]:
                if s in steps:
                    self.assertFalse(steps[s].get("role"), (f, s))

    def _bad(self, change):
        t = copy.deepcopy(S.table())
        change(t)
        with self.assertRaises(ValueError):
            S._check(t)

    def test_fail_closed(self):
        self._bad(lambda t: t["rules"][0]["steps"].append(t["always"][0]))
        self._bad(lambda t: t["rules"][0].update(keep_if={"field": "size", "in": ["small"]}))
        self._bad(lambda t: t["rules"][0].update(drop_if={"field": "size", "at_least": "huge"}))
        self._bad(lambda t: t["rules"][0].update(drop_if={"ref": "nope"}))
        self._bad(lambda t: t["rules"][0].update(drop_if={"paths": "some", "kinds": ["docs"]}))
        self._bad(lambda t: t["rules"][0].update(drop_if={"paths": "any", "kinds": ["test"], "changes": ["moved"]}))
        self._bad(lambda t: t["rules"][0].update(drop_if={"field": "size", "in": ["small"], "absent": "true"}))
        self._bad(lambda t: t["rules"][0].update(drop_if={"whatever": 1}))
        self._bad(lambda t: t["rules"][1].update(id=t["rules"][0]["id"]))
        self._bad(lambda t: t["rules"][0].pop("why"))
        self._bad(lambda t: t.update(format=2))


class PathKinds(unittest.TestCase):
    def test_kinds(self):
        rows = {
            "test/features/a_test.dart": ("test", False),
            "apps/web/src/a.test.tsx": ("test", False),
            "crawler/hanzi/tests/test_hanja.py": ("test", False),
            "lib/controller/a.dart": ("code", False),
            "lib/features/wrong_words_screen/widgets/row.dart": ("code", True),
            "apps/web/src/components/layout/Footer.astro": ("code", True),
            "README.md": ("docs", False),
            "docs/specs/185/ux.md": ("docs", False),
            ".github/workflows/ci.yml": ("config", False),
            "lefthook.yml": ("config", False),
            "package.json": ("code", False),
            "apps/web/package.json": ("code", False),
            "pubspec.yaml": ("code", False),
            "pnpm-lock.yaml": ("code", False),
            "scripts/run.sh": ("code", False),
        }
        for path, want in rows.items():
            with self.subTest(path=path):
                self.assertEqual(S.path_kind(path), want)


class Rules(unittest.TestCase):
    def test_always_kept(self):
        for name in ("feature", "bug", "refactor", "refactor-net", "safety-net"):
            for analysis, changed in ((SMALL, DOCS), (SMALL, CONFIG), (SMALL, CODE), (MEDIUM, SCREEN), (None, None)):
                gone, _ = dropped(name, analysis, changed)
                t = template(name)
                kept_ids = {s["id"] for s in t["steps"] if not s.get("role")} - set(S.table()["follows"])
                kept_ids |= {s["id"] for s in t["steps"] if s.get("role") == "developer"}
                kept_ids |= set(S.table()["always"]) & {s["id"] for s in t["steps"]}
                with self.subTest(template=name, analysis=analysis, changed=changed):
                    self.assertEqual(set(gone) & kept_ids, set())

    def test_small_code_change(self):
        gone, reasons = dropped("feature", dict(SMALL, changes="production"), CODE)
        self.assertEqual(gone, ["design", "review-design", "qa"])
        why = {(r["step"], r["rule"]): r["action"] for r in reasons if "step" in r}
        self.assertEqual(why[("design", "design-small")], S.DROP)
        self.assertEqual(why[("review-design", "review-design-size")], S.DROP)
        self.assertEqual(why[("qa", "qa-surfaces")], S.DROP)

    def test_medium_screen_change_keeps_all(self):
        gone, _ = dropped("feature", MEDIUM, SCREEN)
        self.assertEqual(gone, [])

    def test_review_design_structure_decision(self):
        gone, _ = dropped("feature", dict(SMALL, structure="tidy-first"), CODE)
        self.assertNotIn("review-design", gone)
        gone, _ = dropped("feature", dict(SMALL, structure="keep"), CODE)
        self.assertIn("review-design", gone)

    def test_qa_surfaces(self):
        self.assertNotIn("qa", dropped("feature", dict(MEDIUM, surfaces=["api", "flow"]), CODE)[0])
        self.assertIn("qa", dropped("feature", dict(MEDIUM, surfaces=["api"]), CODE)[0])
        self.assertNotIn("qa", dropped("feature", MEDIUM, SCREEN)[0])

    def test_short_path(self):
        for changed in (DOCS, CONFIG, DOCS + CONFIG):
            with self.subTest(changed=changed):
                gone, _ = dropped("feature", MEDIUM, changed)
                self.assertEqual(gone, ["test-cases", "ac-coverage", "design", "review-design", "review-tests", "qa"])
        gone, _ = dropped("bug", MEDIUM, DOCS)
        self.assertEqual(gone, ["test-cases", "ac-coverage", "diagnose", "review-design", "review-tests", "qa"])

    def test_short_path_review_tests_back_with_a_test(self):
        changed = DOCS + [{"path": "test/a_test.dart", "change": "added"}]
        gone, _ = dropped("feature", dict(MEDIUM, changes="docs-only"), changed)
        self.assertEqual(gone, ["qa"])              # a test in the change: not documents only — no short path

    def test_short_path_claim_before_the_change(self):
        gone, _ = dropped("feature", dict(MEDIUM, changes="docs-only"), None)
        self.assertEqual(gone, ["test-cases", "ac-coverage", "design", "review-design", "review-tests", "qa"])
        gone, _ = dropped("feature", dict(MEDIUM, changes="config-only"), CODE)
        self.assertEqual(gone, ["qa"])              # the change, when known, wins over the claim

    def test_own_specs_are_left_out(self):
        changed = CODE + [{"path": "docs/specs/7/analysis.md", "change": "added"}]
        self.assertEqual(dropped("feature", MEDIUM, [{"path": "docs/specs/7/analysis.md", "change": "added"}],
                                 issue=7)[0], ["qa"])  # nothing left: not documents only, no screen
        self.assertEqual(dropped("feature", MEDIUM, changed, issue=7)[0], ["qa"])
        self.assertEqual(dropped("feature", MEDIUM, [{"path": "docs/specs/7/analysis.md", "change": "added"}])[0],
                         ["test-cases", "ac-coverage", "design", "review-design", "review-tests", "qa"])

    def test_plain_paths(self):
        self.assertEqual(dropped("feature", MEDIUM, ["README.md"])[0],
                         ["test-cases", "ac-coverage", "design", "review-design", "review-tests", "qa"])

    def test_safety_net_template_rule(self):
        existing = [{"path": "test/a_golden_test.dart", "change": "modified"}]
        steps, reasons = S.select(template("safety-net"), {"changes": "tests-only"}, existing)
        self.assertIsNone(steps)
        self.assertEqual(reasons[-1]["rule"], "tests-only-existing-tests")
        self.assertEqual(reasons[-1]["action"], S.EXCLUDE)
        added = [{"path": "test/a_safety_net_test.dart", "change": "added"}]
        self.assertIsNotNone(S.select(template("safety-net"), {"changes": "tests-only"}, added)[0])
        self.assertIsNotNone(S.select(template("safety-net"), {"changes": "tests-only"}, None)[0])
        self.assertIsNotNone(S.select(template("feature"), {"changes": "tests-only"}, existing)[0])


class Unknown(unittest.TestCase):
    def test_nothing_known_keeps_every_step(self):
        for name in ("feature", "bug", "refactor", "refactor-net", "safety-net"):
            with self.subTest(template=name):
                gone, reasons = dropped(name, None, None)
                self.assertEqual(gone, [])
                self.assertTrue(all(r["action"] == S.KEEP for r in reasons))

    def test_no_size(self):
        gone, reasons = dropped("feature", {"changes": "production"}, CODE)
        self.assertEqual(gone, ["qa"])
        values = {(r["step"], r["rule"]): r["value"] for r in reasons if "step" in r}
        self.assertIsNone(values[("design", "design-small")])
        self.assertIsNone(values[("review-design", "review-design-size")])

    def test_qa_before_the_change(self):
        self.assertNotIn("qa", dropped("feature", MEDIUM, None)[0])

    def test_logic(self):
        ev = S.evaluate
        t, f, u = {"field": "a", "in": [1]}, {"field": "a", "in": [2]}, {"field": "b", "in": [1]}
        an = {"a": 1}
        self.assertIs(ev({"any": [f, u]}, an, None), None)
        self.assertIs(ev({"any": [t, u]}, an, None), True)
        self.assertIs(ev({"all": [t, u]}, an, None), None)
        self.assertIs(ev({"all": [f, u]}, an, None), False)
        self.assertIs(ev({"not": u}, an, None), None)
        self.assertIs(ev({"first_known": [u, f, t]}, an, None), False)
        self.assertIs(ev(dict(u, absent="false"), an, None), False)

    def test_table_is_the_one_read(self):
        with mock.patch.object(S, "_TABLE", [dict(S.table(), rules=[], template_rules=[], follows={})]):
            self.assertEqual(dropped("feature", SMALL, DOCS)[0], [])


if __name__ == "__main__":
    unittest.main()
