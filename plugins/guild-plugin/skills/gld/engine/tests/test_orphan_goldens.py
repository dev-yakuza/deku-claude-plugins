"""1.5.0 features.delete-orphan-goldens (design v143/delete-dead-tests-design.md §3 A / §6, user decision 12-12) — word
_app #2149: dead code's golden harness test could be deleted (allow-test-change), the four golden PNGs only it compared
against could not (verification-frozen: deleted). A deleted golden is disclosed `golden-orphaned` when no tracked file at
HEAD names it and, at the base, only test files the branch deleted or changed did (the engine's docs/specs/ documents
are no reference); anything else keeps the verdict of before.

A fake repository in real git (#2149's shape: test/**/goldens/** under a golden rule AND the test/** rule, a computed
name `stats_times_${mode}.png`, an older Issue's evidence naming the images under docs/specs/), judged by
runner.frozen_violations, leader._base_deletions, the disclosure report's Context.orphaned, the PR line and the texts.
"""

import os
import tempfile
import types
import unittest
from unittest import mock

from gxengine import features, gitops, instructions, leader, prbody, repoconfig, results, runner
from gxengine.policy import allowance, disclosure
from tests.helpers.gitrepo import GitRepo
from tests import test_runner_stage3 as S3

BRANCH = "gld/42"
GOLDENS = "test/features/stats/goldens/"
MIXED, DARK, LIGHT = GOLDENS + "stats_mixed.png", GOLDENS + "stats_times_dark.png", GOLDENS + "stats_times_light.png"
HARNESS = "test/features/stats/stats_golden_test.dart"
KEPT = "test/features/stats/stats_test.dart"
PNG = b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x01\x02\x00"          # binary: git grep -I never reads it
CONFIG = dict(S3.CONFIG, path_rules=[
    {"kind": "verification", "category": "golden", "globs": ["test/**/goldens/**"]},
    {"kind": "verification", "category": "comparison-config", "globs": ["**/flutter_test_config.dart"]},
    {"kind": "verification", "category": "test", "globs": ["test/**"]},
    {"kind": "verification", "category": "ci", "globs": [".github/workflows/**"]},
])
HARNESS_TEXT = ("void main() {\n"
                "  for (final mode in Mode.values) {\n"
                "    expectLater(find.byKey(k), matchesGoldenFile('goldens/stats_times_${mode.name}.png'));\n"
                "  }\n"
                "  expectLater(find.byKey(k), matchesGoldenFile('goldens/stats_mixed.png'));\n"
                "}\n")
ON = (allowance.TEST_CHANGE, allowance.ORPHAN_GOLDENS)


class World(unittest.TestCase):
    """The base: the harness test and its three PNGs, a kept test, an older Issue's evidence naming the PNGs."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory(prefix="gx-orphan-")
        self.tmp = os.path.realpath(self._tmp.name)
        self.addCleanup(self._tmp.cleanup)
        self.repo = GitRepo.create(self.tmp, files={
            "README.md": "app\n", HARNESS: HARNESS_TEXT, KEPT: "void main() { expect(1, 1); }\n",
            "docs/specs/1623/execute-evidence.md": "| V1 | `goldens/stats_times_light.png` `stats_mixed.png` |\n",
            "test/flutter_test_config.dart": "// comparison\n", ".github/workflows/ci.yml": "on: push\n",
            "lib/stats_row.dart": "class StatsRow {}\n"})
        for p in (MIXED, DARK, LIGHT, GOLDENS + "old_unused.png"):
            self.binary(p)
        self.base = self.repo.commit("goldens")
        self.ctx = gitops.create_issue_worktree(self.repo.path, os.path.join(self.tmp, ".gld-repo-42"), BRANCH,
                                                self.base, base_env=self.repo.env)
        self.wt = self.ctx.work_tree
        self.cfg = repoconfig.RepoConfig(CONFIG)

    def binary(self, rel, cwd=None):
        full = os.path.join(cwd or self.repo.path, rel)
        os.makedirs(os.path.dirname(full), exist_ok=True)
        with open(full, "wb") as f:
            f.write(PNG)

    def change(self, write=None, delete=()):
        for rel, text in (write or {}).items():
            self.repo.write(rel, text, cwd=self.wt)
        for rel in delete:
            os.remove(os.path.join(self.wt, rel))
        return self.repo.commit("work", cwd=self.wt)

    def dead_code(self, **extra):
        """#2149: the widget, its golden harness and the three PNGs go; this Issue's analysis names the PNGs."""
        write = {"docs/specs/42/analysis.md": "AC #7: delete stats_mixed.png, stats_times_dark.png, "
                                              "stats_times_light.png\n"}
        write.update(extra.pop("write", {}))
        return self.change(write, ["lib/stats_row.dart", HARNESS, MIXED, DARK, LIGHT] + list(extra.pop("delete", ())))

    def frozen(self, head, switches=ON):
        disclosed = []
        bad = runner.frozen_violations(self.ctx, self.cfg, head, disclosed=disclosed, switches=switches)
        return [(v["change"], v["path"]) for v in bad], {d["path"]: d for d in disclosed}


class Facts(World):
    def test_the_names_and_who_held_them(self):
        """The file name; for a name no base file holds (a computed one) also the stem before its last `_` / `-`. The
        engine's docs/specs/ documents are no reference — this Issue's analysis and an older Issue's evidence."""
        head = self.dead_code()
        skip = (runner.SPECS_ROOT,)
        got = gitops.orphan_facts(self.ctx, self.base, head, MIXED, skip=skip)
        self.assertEqual(got, {"path": MIXED, "names": ["stats_mixed.png"], "head_refs": [],
                               "base_refs": [{"path": HARNESS, "change": "deleted"}]})
        got = gitops.orphan_facts(self.ctx, self.base, head, DARK, skip=skip)
        self.assertEqual(got["names"], ["stats_times_dark.png", "stats_times_"])
        self.assertEqual(got["base_refs"], [{"path": HARNESS, "change": "deleted"}])
        got = gitops.orphan_facts(self.ctx, self.base, head, LIGHT)
        self.assertIn("docs/specs/1623/execute-evidence.md", [r["path"] for r in got["base_refs"]],
                      "without the skip the older Issue's evidence is a reference")
        self.assertEqual(got["head_refs"], ["docs/specs/1623/execute-evidence.md", "docs/specs/42/analysis.md"])
        self.assertEqual(runner.SPECS_ROOT, "docs/specs/")

    def test_a_longer_name_is_no_reference(self):
        """1.5.13 W2: a file name counts as a whole name — `old_unused.png` (no test names it: an old orphan) is not
        named by a deleted test's `xold_unused.png` / `old_unused.png.bak`; the stem is matched on its left only."""
        base = self.change({"test/other_test.dart": "// 'xold_unused.png' 'old_unused.png.bak' 'old_unused.pngx'\n"})
        head = self.change(delete=["test/other_test.dart", GOLDENS + "old_unused.png"])
        got = gitops.orphan_facts(self.ctx, base, head, GOLDENS + "old_unused.png", skip=(runner.SPECS_ROOT,))
        self.assertEqual((got["base_refs"], got["head_refs"]), ([], []))
        self.assertFalse(allowance.orphaned(got, lambda p: True), "an old orphan, not this Issue's")
        self.assertEqual(gitops.files_naming(self.ctx, base, "old_unused.png"), [])
        self.assertEqual(gitops.files_naming(self.ctx, base, "d_unused", prefix=True), [])
        self.assertEqual(gitops.files_naming(self.ctx, base, "old_unused", prefix=True), ["test/other_test.dart"])
        self.assertEqual(gitops.files_naming(self.ctx, self.base, "stats_mixed.png"),
                         ["docs/specs/1623/execute-evidence.md", HARNESS])
        self.assertEqual(gitops.files_naming(self.ctx, base, "old_unused.png", whole=False), ["test/other_test.dart"])

    def test_a_reference_left_at_head_is_any_holding_of_the_name(self):
        """Review: HEAD's side stays as wide as before (fail-closed) — `xold_unused.png` at HEAD keeps the golden."""
        base = self.change({"test/a_test.dart": "// 'goldens/old_unused.png'\n", "lib/x.dart": "// none\n"})
        head = self.change({"lib/x.dart": "// 'xold_unused.png'\n"}, delete=["test/a_test.dart",
                                                                           GOLDENS + "old_unused.png"])
        got = gitops.orphan_facts(self.ctx, base, head, GOLDENS + "old_unused.png", skip=(runner.SPECS_ROOT,))
        self.assertEqual((got["base_refs"], got["head_refs"]),
                         ([{"path": "test/a_test.dart", "change": "deleted"}], ["lib/x.dart"]))
        self.assertFalse(allowance.orphaned(got, lambda p: p.startswith("test/")))

    def test_the_judgment(self):
        T = lambda p: p.startswith("test/")                                                     # noqa: E731
        ok = {"head_refs": [], "base_refs": [{"path": "test/a_test.dart", "change": "deleted"},
                                             {"path": "test/b_test.dart", "change": "modified"}]}
        self.assertTrue(allowance.orphaned(ok, T))
        for why, facts in (("still named at HEAD", dict(ok, head_refs=["lib/a.dart"])),
                           ("an old orphan: nothing named it", dict(ok, base_refs=[])),
                           ("a test this Issue left alone", dict(ok, base_refs=[{"path": "test/c_test.dart",
                                                                                 "change": "unchanged"}])),
                           ("a script named it", dict(ok, base_refs=[{"path": "tool/gen.sh", "change": "deleted"}])),
                           ("git failed", None)):
            with self.subTest(why):
                self.assertFalse(allowance.orphaned(facts, T))
        self.assertTrue(allowance.golden_only(("golden", "test")))
        self.assertTrue(allowance.golden_only(("golden",)))
        for cats in ((), ("test",), ("golden", "ci"), ("golden", None), ("comparison-config", "test")):
            with self.subTest(cats=cats):
                self.assertFalse(allowance.golden_only(cats))


class Frozen(World):
    def test_2149_the_orphaned_goldens_are_disclosed(self):
        """Allowed: the harness test deleted (test-deleted, allow-test-change) and the three PNGs only it named —
        golden-orphaned with the evidence, nothing left to fail. The computed names (`stats_times_${mode}`) too."""
        head = self.dead_code()
        bad, disclosed = self.frozen(head)
        self.assertEqual(bad, [])
        self.assertEqual({p: d["kind"] for p, d in disclosed.items()},
                         {HARNESS: "test-deleted", MIXED: "golden-orphaned", DARK: "golden-orphaned",
                          LIGHT: "golden-orphaned"})
        self.assertEqual(disclosed[MIXED]["orphan"], {"names": ["stats_mixed.png"],
                                                      "base_refs": [{"path": HARNESS, "change": "deleted"}]})
        self.assertEqual(runner.orphan_line(disclosed[DARK]["orphan"]),
                         f"no file at HEAD names `stats_times_dark.png`, `stats_times_`; at the base only: "
                         f"{HARNESS} (deleted)")

    def test_switch_off_the_deletion_fails_as_before(self):
        head = self.dead_code()
        for switches in ((allowance.TEST_CHANGE,), (allowance.TEST_CHANGE, allowance.CONFIG_CHANGE)):
            with self.subTest(switches=switches):
                bad, disclosed = self.frozen(head, switches)
                self.assertEqual(bad, [("deleted", MIXED), ("deleted", DARK), ("deleted", LIGHT)])
                self.assertNotIn("golden-orphaned", {d["kind"] for d in disclosed.values()})
        bad = runner.frozen_violations(self.ctx, self.cfg, head, disclosed=None, switches=ON)
        self.assertEqual(len(bad), 4, "no disclosure list (no switch reaches the judge): every change, as before")

    def test_a_reference_left_at_head_refuses(self):
        """Refused: a file of the branch still names the golden — a test kept, a source file, a script."""
        for path, text in ((KEPT, "// compares stats_mixed.png too\n"), ("lib/assets.dart", "'stats_mixed.png'\n"),
                           ("tool/regen.sh", "flutter test --update-goldens stats_mixed.png\n")):
            with self.subTest(path=path):
                self.setUp()
                head = self.dead_code(write={path: text})
                bad, disclosed = self.frozen(head)
                self.assertEqual(bad, [("deleted", MIXED)])
                self.assertEqual(disclosed[DARK]["kind"], "golden-orphaned", "the others stay orphans")

    def test_another_test_uses_it_refuses(self):
        """Refused: another test named it at the base and the branch left that test alone (it still names it)."""
        self.repo.write(KEPT, "expectLater(x, matchesGoldenFile('goldens/stats_mixed.png'));\n")
        self.repo.commit("another user")
        self.setUp_from_main()
        head = self.dead_code()
        bad, disclosed = self.frozen(head)
        self.assertEqual(bad, [("deleted", MIXED)], "the kept test still names it")
        self.assertEqual({disclosed[DARK]["kind"], disclosed[LIGHT]["kind"]}, {"golden-orphaned"})

    def test_a_file_other_than_a_test_named_it_refuses(self):
        """Refused (② — a person's to delete): a script named it at the base, even when the branch deletes the
        script too. The computed sibling shares the stem it is looked up by, so it stays as well (fail closed)."""
        self.repo.write("tool/regen.sh", "# stats_times_dark.png\n")
        self.repo.commit("a script")
        self.setUp_from_main()
        head = self.dead_code(delete=["tool/regen.sh"])
        bad, disclosed = self.frozen(head)
        self.assertEqual(bad, [("deleted", DARK), ("deleted", LIGHT)])
        self.assertEqual(disclosed[MIXED]["kind"], "golden-orphaned")

    def setUp_from_main(self):
        self.base = self.repo.head()
        gitops.drop_worktree(self.ctx, self.wt)
        self.ctx = gitops.create_issue_worktree(self.repo.path, os.path.join(self.tmp, ".gld-repo-43"), "gld/43",
                                                self.base, base_env=self.repo.env)
        self.wt = self.ctx.work_tree

    def test_outside_the_golden_category_refuses(self):
        """Refused: a comparison setting or a CI workflow nothing names (not golden), a golden this Issue changed
        (content: not a deletion), an old orphan nothing named at the base."""
        head = self.change({"test/features/stats/goldens/stats_mixed.png": "new image\n"},
                           ["test/flutter_test_config.dart", ".github/workflows/ci.yml", GOLDENS + "old_unused.png"])
        bad, disclosed = self.frozen(head)
        self.assertEqual(bad, [("deleted", ".github/workflows/ci.yml"), ("deleted", GOLDENS + "old_unused.png"),
                               ("modified", MIXED), ("deleted", "test/flutter_test_config.dart")])
        self.assertEqual(disclosed, {})

    def test_the_test_change_must_pass_on_its_own(self):
        """③: the harness deletion is itself a violation (no allow-test-change reaches the judge) → its goldens are
        no orphans either."""
        head = self.dead_code()
        bad, disclosed = self.frozen(head, (allowance.ORPHAN_GOLDENS,))
        self.assertEqual(bad, [("deleted", MIXED), ("deleted", DARK), ("deleted", LIGHT), ("deleted", HARNESS)])
        self.assertEqual(disclosed, {})

    def test_a_git_error_is_no_orphan(self):
        head = self.dead_code()
        with mock.patch.object(gitops, "files_naming", side_effect=gitops.GitError("grep failed")):
            bad, disclosed = self.frozen(head)
        self.assertEqual(bad, [("deleted", MIXED), ("deleted", DARK), ("deleted", LIGHT)])
        self.assertEqual(set(disclosed), {HARNESS})

    def test_the_run_log_names_each_with_its_evidence(self):
        head = self.dead_code()
        _, disclosed = self.frozen(head)
        line = f"golden-orphaned: {MIXED} — " + runner.orphan_line(disclosed[MIXED]["orphan"])
        self.assertIn("stats_golden_test.dart (deleted)", line)
        self.assertTrue(runner.DISCLOSED_ORPHAN_LINE.startswith("disclosed, not counted — orphaned goldens"))


class Leader(World):
    def deletions(self, feats):
        r = types.SimpleNamespace(config=repoconfig.RepoConfig(dict(CONFIG, features=feats)), ctx=self.ctx, stage=4)
        return {d["path"]: d["disclosed"] for d in leader._base_deletions(r)}

    def test_base_deletions_say_disclosed_for_an_orphan(self):
        """The 1.4.3 fact (#2149: the leader did not know a deletion has no allowance) reads as the switch does."""
        self.dead_code(write={KEPT: "// stats_times_light.png\n"})
        on = {"allow-test-change": True, "delete-orphan-goldens": True}
        self.assertEqual(self.deletions(on), {HARNESS: True, MIXED: True, DARK: False, LIGHT: False},
                         "the kept test still names stats_times_light.png — and so the stem `stats_times_` the "
                         "computed sibling is looked up by: fail closed")
        self.assertEqual(self.deletions({"allow-test-change": True}),
                         {HARNESS: True, MIXED: False, DARK: False, LIGHT: False})
        self.assertEqual(self.deletions({"allow-test-change": False, "delete-orphan-goldens": True}),
                         {HARNESS: False, MIXED: False, DARK: False, LIGHT: False}, "requires allow-test-change")


class Disclosure(World):
    def test_the_report_and_the_pr_line(self):
        """Context.orphaned → golden-orphaned instead of golden-change (detail and summary `orphan`); off → the items
        of before. The PR's line names every deleted golden and why."""
        head = self.dead_code()
        base = gitops.merge_base(self.ctx, head)
        diff = gitops.git(self.ctx, "diff", "--no-ext-diff", "--no-textconv", "-M", base, head)
        changes = disclosure.parse(gitops.name_status(self.ctx, base, head), diff)
        env = types.SimpleNamespace(config=repoconfig.RepoConfig(dict(CONFIG, features={"delete-orphan-goldens": True})),
                                    ctx=self.ctx, stage=4)
        from gxengine import driver
        orphaned = driver._orphaned_goldens(env, changes, head)
        self.assertEqual(sorted(orphaned), [MIXED, DARK, LIGHT])
        kinds = lambda ctx: {i["path"]: i["kind"] for i in disclosure.sensitive(changes, ctx)[0]      # noqa: E731
                             if i["path"] in (MIXED, DARK, LIGHT)}
        off = disclosure.Context(settings=self.cfg, issue=42)
        self.assertEqual(set(kinds(off).values()), {"golden-change"})
        on = off._replace(orphaned=orphaned)
        self.assertEqual(set(kinds(on).values()), {"golden-orphaned"})
        rep = disclosure.report(changes, on, issue=42, step="transform", attempt=1, base=base, head=head,
                                declared=[{"kind": "golden-orphaned", "what": "dead goldens", "why": "AC #7",
                                           "evidence": "AC #7", "paths": [MIXED, DARK, LIGHT]}])
        summ = disclosure.summary(rep, status="ok")
        items = [i for i in summ["items"] if i["kind"] == "golden-orphaned"]
        self.assertEqual([i["status"] for i in items], ["declared"] * 3)
        self.assertEqual(items[0]["orphan"]["base_refs"], [{"path": HARNESS, "change": "deleted"}])
        lines = [d.line for d in prbody._disclosure_items(summ) if "고아 골든" in d.line]
        self.assertEqual(len(lines), 1)
        for want in (MIXED, DARK, LIGHT, "`stats_times_`", f"`{HARNESS}`(삭제)", "docs/specs/ 제외"):
            self.assertIn(want, lines[0])
        self.assertEqual(driver._orphaned_goldens(types.SimpleNamespace(config=self.cfg, ctx=self.ctx, stage=4),
                                                  changes, head), None, "switch off: nothing looked up")

    def test_a_declaration_the_engine_does_not_bear_out(self):
        self.assertEqual(disclosure.not_computed_basis("golden-orphaned", MIXED, False,
                                                       disclosure.Context(settings=self.cfg, orphaned={}),
                                                       facts={MIXED: {"change": "deleted"}}),
                         {"rule": "not-orphaned"})
        self.assertIn("not-orphaned", disclosure.BASIS_RULES[disclosure.NO_RULE])
        self.assertIn("not-orphaned", prbody.BASIS_KO)


class Switch(unittest.TestCase):
    def test_the_switch(self):
        spec = features.KNOWN["delete-orphan-goldens"]
        self.assertEqual((spec["default"], spec["built"], spec["requires"]),
                         (False, True, ("disclosure", "allow-test-change")))
        names = list(features.KNOWN)                       # 1.5.7 D2: later switches follow, the order of these stays
        at = names.index("maintenance")
        self.assertEqual(names[at:at + 6], ["maintenance", "retro-tune", "delete-orphan-goldens",
                                            "flow-aftercare", "board-cards", "triage-auto"])   # 1.5.6 G7, 1.5.7 B, M
        self.assertIn("retro-tune off (default), delete-orphan-goldens off (default), flow-aftercare off (default), "
                      "board-cards on (default), triage-auto off (default)", features.describe(features.state({})))
        self.assertFalse(features.enabled({"features": {"delete-orphan-goldens": True, "allow-test-change": False}},
                                          "delete-orphan-goldens"))
        self.assertTrue(features.enabled({"features": {"delete-orphan-goldens": True}}, "delete-orphan-goldens"))
        self.assertEqual(allowance.RULE_SWITCHES[-1], allowance.ORPHAN_GOLDENS)
        self.assertEqual(allowance.switched_checks(allowance.ORPHAN_GOLDENS), ("verification-frozen",))
        self.assertEqual(disclosure.SWITCH_KINDS["delete-orphan-goldens"], ("golden-orphaned",))

    def test_the_result_schema_offers_the_kind_with_the_switch_only(self):
        def kinds(switches):
            sch = results.result_schema("work", stage=4, exceptions=switches)
            return sch["properties"]["exceptions"]["items"]["properties"]["kind"]["enum"]
        self.assertNotIn("golden-orphaned", kinds(True))
        self.assertNotIn("golden-orphaned", kinds((allowance.TEST_CHANGE,)))
        self.assertIn("golden-orphaned", kinds(ON))

    def test_the_texts(self):
        """Off: the texts of before (the 1.4.3 'no allowance covers deleting' sentence stands). On: the leader's
        grant / done-gate grant / transform-blocked sentences add the orphan rule after it, and the developer and the
        done-gate leader get their section."""
        for rule in ("leader.grant", "leader.grant-done-gate", "leader.transform-blocked"):
            with self.subTest(rule=rule):
                test_only = allowance.explain(rule, {"switches": (allowance.TEST_CHANGE,)})
                both = allowance.explain(rule, {"switches": ON})
                self.assertNotIn("delete-orphan-goldens", test_only)
                self.assertTrue(both.startswith(test_only))
                self.assertIn("This repository has delete-orphan-goldens on", both)
                self.assertIn("golden-orphaned", both)
        grant = allowance.explain("leader.grant", {"switches": ON})
        self.assertIn("Deleting one of those other files has no allowance", grant, "the 1.4.3 fact stays for the rest")
        self.assertIn("`stopped.base_deletions` says `disclosed`", grant)
        for rule in (instructions.ORPHAN_GOLDENS_SECTION, instructions.ORPHAN_GOLDENS_REVIEW_SECTION):
            with self.subTest(rule=rule):
                self.assertEqual(allowance.explain(rule, {"switches": (allowance.TEST_CHANGE,)}), "")
                self.assertIn("golden-orphaned", allowance.explain(rule, {"switches": ON}))
        self.assertIn("`'stats_${mode}.png'`", allowance.explain(instructions.ORPHAN_GOLDENS_SECTION,
                                                                 {"switches": ON}))


if __name__ == "__main__":
    unittest.main()
