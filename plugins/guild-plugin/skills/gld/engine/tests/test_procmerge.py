"""1.5.14 U (D2) — procmerge: a repository's procedure copy merged from the plugin edition it names into the plugin's
current one, by step id, never losing a value the repository changed; and data/template-history, the editions the
plugin shipped (ops/v1514-u-report.md §1)."""

import copy
import json
import os
import re
import unittest

from gxengine import defaults, instructions, procmerge as pm, schema

HIST = os.path.join(instructions.DATA_DIR, "template-history")


def step(sid, **kw):
    return dict({"id": sid}, **kw)


def tpl(steps, version="v1", **kw):
    return dict({"format": 1, "template": "feature", "version": version, "steps": steps}, **kw)


BASE = tpl([step("design", role="tech-lead", inputs=["a.md"]), step("implement", role="developer"),
            step("lint", run="lint"), step("test", run="test"), step("review", role="tester", checks=["q"])])


class Merge(unittest.TestCase):
    def theirs(self, fn):
        t = copy.deepcopy(BASE)
        t["version"] = "v2"
        fn(t)
        return t

    def test_an_unchanged_copy_becomes_the_plugins_new_edition(self):
        new = self.theirs(lambda t: t["steps"][0]["inputs"].append("b.md"))
        m = pm.merge(BASE, copy.deepcopy(BASE), new)
        self.assertEqual(m["conflicts"], [])
        self.assertEqual(m["result"], new)
        self.assertIn("step design: changed", m["changes"])

    def test_the_repositorys_own_step_and_change_are_kept_beside_the_plugins_change(self):
        ours = copy.deepcopy(BASE)
        ours["steps"].insert(3, step("wiring", run="wiring", on_fail={"back_to": "implement", "max": 2}))
        ours["steps"][5]["role"] = "qa"                              # review: the repository's own change
        new = self.theirs(lambda t: t["steps"][0]["inputs"].append("b.md"))
        m = pm.merge(BASE, ours, new)
        self.assertEqual(m["conflicts"], [])
        r = m["result"]
        self.assertEqual([s["id"] for s in r["steps"]], ["design", "implement", "lint", "wiring", "test", "review"])
        self.assertEqual(r["steps"][0]["inputs"], ["a.md", "b.md"])
        self.assertEqual(r["steps"][5]["role"], "qa")
        self.assertEqual(r["version"], "v2")

    def test_a_step_changed_on_both_sides_is_a_conflict_and_no_result(self):
        ours = copy.deepcopy(BASE)
        ours["steps"][0]["inputs"].append("mine.md")
        new = self.theirs(lambda t: t["steps"][0]["inputs"].append("theirs.md"))
        m = pm.merge(BASE, ours, new)
        self.assertIsNone(m["result"])
        self.assertEqual(m["conflicts"], ["step design: changed in the copy and in the plugin"])

    def test_the_same_change_on_both_sides_is_no_conflict(self):
        ours = copy.deepcopy(BASE)
        ours["steps"][0]["inputs"].append("b.md")
        new = self.theirs(lambda t: t["steps"][0]["inputs"].append("b.md"))
        self.assertEqual(pm.merge(BASE, ours, new)["result"], new)

    def test_a_new_plugin_step_goes_after_the_step_it_follows(self):
        new = self.theirs(lambda t: t["steps"].insert(2, step("typecheck", run="typecheck")))
        ours = copy.deepcopy(BASE)
        ours["steps"].insert(2, step("mine", run="mine"))            # the repository's step after implement
        m = pm.merge(BASE, ours, new)
        self.assertEqual([s["id"] for s in m["result"]["steps"]],
                         ["design", "implement", "typecheck", "mine", "lint", "test", "review"])
        self.assertIn("step typecheck: added", m["changes"])

    def test_a_step_the_plugin_removed_goes_only_when_the_copy_kept_it_as_it_was(self):
        new = self.theirs(lambda t: t["steps"].pop(2))               # lint removed
        self.assertNotIn("lint", [s["id"] for s in pm.merge(BASE, copy.deepcopy(BASE), new)["result"]["steps"]])
        ours = copy.deepcopy(BASE)
        ours["steps"][2]["on_fail"] = {"back_to": "implement", "max": 3}
        m = pm.merge(BASE, ours, new)
        self.assertIsNone(m["result"])
        self.assertEqual(m["conflicts"], ["step lint: changed in the copy, removed by the plugin"])

    def test_a_step_the_copy_does_not_have_stays_out_and_is_named_when_the_plugin_changed_it(self):
        """The copy may lack it because the repository dropped it — or because init left it out for a command the
        settings did not have then (review of 1.5.14 U: a false conflict held the version). Either way the copy's side
        is kept and nothing of it is lost; the change names the step for a person."""
        ours = copy.deepcopy(BASE)
        ours["steps"].pop(2)                                          # no lint in the copy
        new = self.theirs(lambda t: t["steps"][0]["inputs"].append("b.md"))
        self.assertNotIn("lint", [s["id"] for s in pm.merge(BASE, ours, new)["result"]["steps"]])
        new = self.theirs(lambda t: t["steps"][2].update(on_fail={"back_to": "implement", "max": 2}))
        m = pm.merge(BASE, ours, new)
        self.assertEqual(m["conflicts"], [])
        self.assertNotIn("lint", [s["id"] for s in m["result"]["steps"]])
        self.assertTrue(any(c.startswith("step lint: not in the copy, changed by the plugin") for c in m["changes"]))

    def test_a_reorder_by_the_plugin_is_a_conflict(self):
        new = self.theirs(lambda t: t["steps"].__setitem__(slice(2, 4), [t["steps"][3], t["steps"][2]]))
        m = pm.merge(BASE, copy.deepcopy(BASE), new)
        self.assertIsNone(m["result"])
        self.assertTrue(m["conflicts"][0].startswith("the plugin changed the order of steps"))

    def test_the_same_reorder_on_both_sides_is_no_conflict(self):
        new = self.theirs(lambda t: t["steps"].__setitem__(slice(2, 4), [t["steps"][3], t["steps"][2]]))
        ours = copy.deepcopy(BASE)
        ours["steps"][2:4] = [ours["steps"][3], ours["steps"][2]]
        self.assertEqual(pm.merge(BASE, ours, new)["result"], new)

    def test_a_new_plugin_step_running_a_command_the_copy_runs_in_its_own_step_is_a_conflict(self):
        ours = copy.deepcopy(BASE)
        ours["steps"].insert(4, step("typecheck-run", run="typecheck"))   # init put it in for the settings' command
        new = self.theirs(lambda t: t["steps"].insert(3, step("typecheck", run="typecheck")))
        m = pm.merge(BASE, ours, new)
        self.assertIsNone(m["result"])
        self.assertIn("runs `typecheck` as the copy's step typecheck-run already does", m["conflicts"][0])
        new = self.theirs(lambda t: t["steps"].insert(3, step("test-again", run="test")))   # the plugin's own twice
        self.assertEqual(pm.merge(BASE, copy.deepcopy(BASE), new)["result"], new)

    def test_a_top_level_key_follows_the_same_rule(self):
        new = self.theirs(lambda t: t.update(description="new"))
        self.assertEqual(pm.merge(BASE, copy.deepcopy(BASE), new)["result"]["description"], "new")
        ours = dict(copy.deepcopy(BASE), description="ours")
        self.assertEqual(pm.merge(BASE, ours, new)["conflicts"], ["`description`: changed in the copy and in the plugin"])

    def test_duplicate_or_missing_ids_are_no_merge(self):
        ours = copy.deepcopy(BASE)
        ours["steps"].append(step("lint", run="lint"))
        self.assertIsNone(pm.merge(BASE, ours, BASE)["result"])
        self.assertIsNone(pm.merge(BASE, tpl([{"run": "x"}]), BASE)["result"])

    def test_runnable_drops_the_run_steps_the_settings_lack_as_init_does(self):
        self.assertEqual([s["id"] for s in pm.runnable(BASE, ["test"])["steps"]],
                         ["design", "implement", "test", "review"])

    def test_a_copy_value_changes_only_where_it_equals_the_base(self):
        """The safety property: whatever the two sides did, every step of the copy that differs from the base is in
        the result unchanged, or there is no result."""
        ours = copy.deepcopy(BASE)
        ours["steps"][1]["inputs"] = ["x.md"]
        ours["steps"].append(step("own", run="own"))
        edits = [lambda t: t["steps"][1].update(role="tech-lead"), lambda t: t["steps"].pop(1),
                 lambda t: t["steps"].insert(0, step("own", run="other")), lambda t: t["steps"][0].update(role="qa")]
        for fn in edits:
            m = pm.merge(BASE, ours, self.theirs(fn))
            if m["result"] is None:
                continue
            got = {s["id"]: s for s in m["result"]["steps"]}
            for s in ours["steps"]:
                if s not in BASE["steps"]:
                    self.assertEqual(got.get(s["id"]), s)


class Region(unittest.TestCase):
    S, E = defaults.MARKER_PREFIX + "persona:start -->", defaults.MARKER_PREFIX + "persona:end -->"

    def test_only_the_region_is_replaced(self):
        mine = f"# L\n\n{self.S}\nold\n{self.E}\n\n## 프로젝트 특화\nmine\n"
        plugin = f"# L\n\n{self.S}\nnew\nmore\n{self.E}\n\n## Project\n- (none yet)\n"
        self.assertEqual(pm.with_region(mine, plugin, self.S, self.E),
                         f"# L\n\n{self.S}\nnew\nmore\n{self.E}\n\n## 프로젝트 특화\nmine\n")

    def test_the_copys_line_ends_are_kept(self):
        mine = f"# L\r\n{self.S}\r\nold\r\n{self.E}\r\nmine\r\n"
        plugin = f"# L\n{self.S}\nnew\n{self.E}\n"
        self.assertEqual(pm.with_region(mine, plugin, self.S, self.E), f"# L\r\n{self.S}\r\nnew\r\n{self.E}\r\nmine\r\n")
        self.assertEqual(pm.text_digest(f"{self.S}\r\nnew\r\n{self.E}\r\n"), pm.text_digest(f"{self.S}\nnew\n{self.E}\n"))

    def test_no_region_without_exactly_one_ordered_pair(self):
        for t in ("x", f"{self.S}\n{self.S}\n{self.E}\n", f"{self.E}\n{self.S}\n"):
            self.assertIsNone(pm.region(t, self.S, self.E))


class History(unittest.TestCase):
    """data/template-history holds every shipped edition: a template whose content changes without a new `version`
    (and its old content kept here) would make /gld update take the new content for the old base."""

    def setUp(self):
        with open(os.path.join(HIST, "index.json"), encoding="utf-8") as f:
            self.ix = json.load(f)

    def test_every_template_is_indexed_under_its_version_with_its_digest(self):
        names = instructions.default_template_names(3)
        self.assertEqual(sorted(self.ix["templates"]), names)
        for n in names:
            t = instructions.load_default_template(n, stage=3)
            self.assertEqual(self.ix["templates"][n].get(t["version"]), pm.digest(t),
                             f"data/templates/{n}.json changed: give it a new `version`, keep the old file as "
                             f"data/template-history/{n}@<old version>.json and index both")

    def test_every_earlier_edition_is_kept_whole(self):
        kept = {f for f in os.listdir(HIST) if f != "index.json"}
        want = set()
        for n, eds in self.ix["templates"].items():
            cur = instructions.load_default_template(n, stage=3)["version"]
            for v, d in eds.items():
                self.assertRegex(v, r"^[A-Za-z0-9][A-Za-z0-9._-]*$")
                if v == cur:
                    continue
                want.add(f"{n}@{v}.json")
                with open(os.path.join(HIST, f"{n}@{v}.json"), encoding="utf-8") as f:
                    old = json.load(f)
                schema.validate(old, "template")
                self.assertEqual((old["template"], old["version"], pm.digest(old)), (n, v, d))
            self.assertEqual(instructions.template_editions(n)[0], cur)
        self.assertEqual(kept, want)

    def test_every_plugin_role_regions_current_digest_is_indexed(self):
        s, e = defaults.MARKER_PREFIX + "persona:start -->", defaults.MARKER_PREFIX + "persona:end -->"
        self.assertEqual(sorted(self.ix["role_regions"]), sorted(instructions.PLUGIN_ROLES))
        for r in instructions.PLUGIN_ROLES:
            reg = pm.region(instructions.default_role_file(r), s, e)
            self.assertIsNotNone(reg, r)
            self.assertIn(pm.text_digest(reg[1]), self.ix["role_regions"][r],
                          f"data/roles/{r}.md's persona region changed: add its digest (never remove one)")

    def test_the_rule_is_written_beside_the_index(self):
        self.assertTrue(re.search(r"new `version`", self.ix["about"]))


if __name__ == "__main__":
    unittest.main()
