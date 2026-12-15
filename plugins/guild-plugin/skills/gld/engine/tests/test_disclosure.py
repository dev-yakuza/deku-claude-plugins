"""1.2.0 D1: policy.disclosure — the items a role must disclose, computed from a change (shadow: recorded only).

The matrix: one change per kind, the same change where the kind does not apply, and the boundaries (a new test file,
a moved assertion, a comment-only assertion, a prose file with a marker, a rename of a test, a path without settings).
Paths and settings are word_app's (tests/fixtures/policy/word_app-config.json, as test_policy_paths uses them).
"""

import importlib.util
import json
import os
import shutil
import tempfile
import unittest
from types import SimpleNamespace as NS
from unittest import mock

from gxengine import codes, comments, complexity, driver, gitops, paths as pathsmod, repoconfig, schema, store
from gxengine.policy import disclosure as D
from tests.helpers.switches import pinned

ENGINE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
GATE = os.path.join(os.path.dirname(ENGINE), "gates", "gate_precommit.py")
FIX = os.path.join(ENGINE, "tests", "fixtures", "policy")
ISSUE = 2016


def word_app():
    with open(os.path.join(FIX, "word_app-config.json"), encoding="utf-8") as f:
        return repoconfig.RepoConfig(json.load(f))


CFG = word_app()
OFF = repoconfig.RepoConfig(dict(CFG.raw, features=pinned()))   # 1.2.0 K1: every switch on by default written off


def ctx(**kw):
    kw.setdefault("settings", CFG)
    kw.setdefault("issue", ISSUE)
    kw.setdefault("bugfix", False)
    kw.setdefault("cost", {"spent": 1.0, "soft": 18.44})
    kw.setdefault("owners", {})
    return D.Context(**kw)


def fc(path, change="modified", added=(), removed=(), src=None):
    return D.FileChange(path, change, src, list(added), list(removed))


def kinds(changes, **kw):
    items, _ = D.sensitive(changes, ctx(**kw))
    return [(i["kind"], i["path"]) for i in items]


class GateCopies(unittest.TestCase):
    """The line rules are the commit gate's, pattern and flags."""

    def test_equal(self):
        spec = importlib.util.spec_from_file_location("gx_gate_for_disclosure_test", GATE)
        gate = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(gate)
        for name in ("ASSERT_RE", "COMMENT_LINE_RE", "SKIP_RE"):
            with self.subTest(name=name):
                self.assertEqual((getattr(D, name).pattern, getattr(D, name).flags),
                                 (getattr(gate, name).pattern, getattr(gate, name).flags))


class Matrix(unittest.TestCase):
    T = "test/controller/app_review_controller_test.dart"

    def test_test_deleted(self):
        self.assertEqual(kinds([fc(self.T, "deleted", removed=["  expect(a, b);", "x"])]),
                         [(D.TEST_DELETED, self.T)])
        items, _ = D.sensitive([fc(self.T, "deleted", removed=["  expect(a, b);"])], ctx())
        self.assertEqual(items[0]["detail"], {"assertions_removed": 1})
        self.assertIn("gate", items[0]["basis"])
        self.assertEqual(kinds([fc("lib/a.dart", "deleted", removed=["expect(x);"])]), [])          # not a test

    def test_test_modified_and_assertion_decrease(self):
        self.assertEqual(kinds([fc(self.T, added=["  expect(a, 2);"], removed=["  expect(a, 1);"])]),
                         [(D.TEST_MODIFIED, self.T)])                                             # same count
        self.assertEqual(kinds([fc(self.T, removed=["  expect(a, 1);", "  expect(b, 1);"], added=["  expect(a, 1);"])]),
                         [(D.ASSERTION_DECREASE, self.T), (D.TEST_MODIFIED, self.T)])
        # a comment line is no assertion (the gate's COMMENT_LINE_RE)
        self.assertEqual(kinds([fc(self.T, removed=["  // expect(a, 1);"])]), [(D.TEST_MODIFIED, self.T)])

    def test_moved_assertion_is_no_decrease(self):
        other = "test/controller/other_test.dart"
        got = kinds([fc(self.T, removed=["  expect(a, 1);"]), fc(other, "added", added=["  expect(a, 1);"])])
        self.assertEqual(got, [(D.TEST_MODIFIED, self.T)])
        items, _ = D.sensitive([fc(self.T, removed=["  expect(a, 1);", "  expect(z, 9);"]),
                                fc(other, "added", added=["expect(a, 1);"])], ctx())
        dec = [i for i in items if i["kind"] == D.ASSERTION_DECREASE][0]
        self.assertEqual(dec["detail"], {"removed": 2, "added": 0, "moved": 1})

    def test_test_extended_with_the_switch_on_only(self):
        """jli #269: a describe appended to an existing e2e file (353 added, 0 removed) was `test-modified`, undeclared,
        the PR's first 「리뷰어가 볼 것」. extended (features.disclosure on): a modified base test file with lines added
        and none removed is `test-extended`; off, the item of before."""
        add = fc(self.T, added=["  test('new', () {", "    expect(a, 1);", "  });"])
        self.assertEqual(kinds([add]), [(D.TEST_MODIFIED, self.T)])                              # off
        self.assertEqual(kinds([add], extended=True), [(D.TEST_EXTENDED, self.T)])
        items, _ = D.sensitive([add], ctx(extended=True))
        self.assertEqual(items[0]["detail"], {"change": "modified", "added": 3, "removed": 0})
        self.assertEqual(items[0]["basis"], D.sensitive([add], ctx())[0][0]["basis"])

    def test_anything_else_stays_test_modified(self):
        """One removed line (a blank one too), a rename, a type change, a mode change only (no line) or lines the patch
        does not show: `test-modified` as before, the switch on or not."""
        rows = [fc(self.T, added=["expect(a, 1);"], removed=[""]),
                fc(self.T, added=["expect(a, 2);"], removed=["expect(a, 1);"]),
                fc("test/b_test.dart", "renamed", added=["expect(a, 1);"], src=self.T),
                fc(self.T, "type-changed", added=["x"]),
                fc(self.T),
                D.FileChange(self.T, "modified", None, None, None)]
        for row in rows:
            with self.subTest(row=row):
                self.assertIn(D.TEST_MODIFIED, [k for k, _ in kinds([row], extended=True)])
                self.assertNotIn(D.TEST_EXTENDED, [k for k, _ in kinds([row], extended=True)])

    def test_test_extended_keeps_the_other_kinds_of_its_lines(self):
        """Only the test-modified item is replaced: a skip or a marker the addition carries is its own item."""
        add = fc(self.T, added=["  test('x', () {}, skip: true);", "  // TODO: flaky on CI"])
        self.assertEqual(kinds([add], extended=True),
                         [(D.SKIP_ADDED, self.T), (D.TEST_EXTENDED, self.T), (D.EXCEPTION_COMMENT, self.T)])

    def test_new_test_file_is_not_sensitive(self):
        self.assertEqual(kinds([fc("test/new_thing_test.dart", "added", added=["expect(a, 1);"])]), [])

    def test_skip_added(self):
        self.assertEqual(kinds([fc("test/new_thing_test.dart", "added", added=["  test('x', () {}, skip: true);"])]),
                         [(D.SKIP_ADDED, "test/new_thing_test.dart")])
        self.assertEqual(kinds([fc("test/new_thing_test.dart", "added", added=["  // skip: true"])]),
                         [(D.EXCEPTION_COMMENT, "test/new_thing_test.dart")])     # a comment: a marker, no skip
        self.assertEqual(kinds([fc("lib/a.dart", "added", added=["list.skip(2);"])]), [])           # Dart skip(n)

    def test_renamed_test(self):
        got = kinds([fc("test/b_test.dart", "renamed", src=self.T)])
        self.assertEqual(got, [(D.TEST_MODIFIED, "test/b_test.dart")])
        items, _ = D.sensitive([fc("test/b_test.dart", "renamed", src=self.T)], ctx())
        self.assertEqual(items[0]["from"], self.T)

    def test_verification_categories(self):
        rows = {"test/features/x/goldens/a.png": D.GOLDEN_CHANGE, ".github/workflows/ci.yml": D.CI_CHANGE,
                "scripts/verify_test_coverage.sh": D.CONFIG_CHANGE, "test/flutter_test_config.dart": D.CONFIG_CHANGE}
        for path, kind in rows.items():
            with self.subTest(path=path):
                got = kinds([D.FileChange(path, "added", None, None, None)])
                self.assertIn((kind, path), got)
        self.assertEqual(kinds([fc("lib/main.dart", added=["x"])]), [])

    def test_a_golden_under_test_is_no_test_file(self):
        """word_app #2142: goldens under test/ match the gate's test pattern and the test category glob; the golden
        category is theirs — one golden-change, not test-modified too. So is a comparison-config file under test/."""
        for path, kind in (("test/features/a/goldens/b.png", D.GOLDEN_CHANGE),
                           ("test/flutter_test_config.dart", D.CONFIG_CHANGE)):
            for change in ("modified", "deleted"):
                with self.subTest(path=path, change=change):
                    self.assertEqual(kinds([D.FileChange(path, change, None, [], [])]), [(kind, path)])

    def test_golden_added_too(self):
        self.assertEqual(kinds([D.FileChange("test/a/goldens/b.png", "added", None, None, None)]),
                         [(D.GOLDEN_CHANGE, "test/a/goldens/b.png")])

    def test_other_role_file(self):
        p = "test/bin/x_safety_net_test.dart"
        got = kinds([fc(p, added=["// a"])], owners={p: "safety-net"})
        self.assertIn((D.OTHER_ROLE_FILE, p), got)
        self.assertNotIn(D.OTHER_ROLE_FILE, [k for k, _ in kinds([fc(p, added=["// a"])], owners={})])

    def test_rule_doc(self):
        for p in ("CLAUDE.md", ".claude/agents/developer.md", "docs/standards/dart.md"):
            with self.subTest(path=p):
                items, _ = D.sensitive([fc(p, added=["- 예외: golden 은 갱신하지 않는다", "- plain rule"])], ctx())
                self.assertEqual([(i["kind"], i["path"]) for i in items], [(D.RULE_DOC, p)])
                self.assertEqual(items[0]["detail"]["marker_lines"], 1)
        self.assertEqual(kinds([fc("README.md", added=["TODO: later"])]), [])          # prose: no marker read

    def test_exception_comment(self):
        rows = ["  // TODO: remove after the API is fixed", "# workaround for flaky CI", "  // ignore: avoid_print",
                "x = 1  # noqa: E501", "foo(); // FIXME", "  /* temporary: until #12 */", "  // 一時的な回避",
                "  // 임시 우회"]
        for line in rows:
            with self.subTest(line=line):
                self.assertEqual(kinds([fc("lib/a.dart", added=[line])]), [(D.EXCEPTION_COMMENT, "lib/a.dart")])
        for line in ("  // Returns the word list.", "final todoList = [];", "print('skip');", "  // the skipper"):
            with self.subTest(line=line):
                self.assertEqual(kinds([fc("lib/a.dart", added=[line])]), [])
        self.assertEqual(kinds([fc(f"docs/specs/{ISSUE}/design.md", added=["TODO"])]), [])        # the Issue's docs

    def test_risk(self):
        self.assertEqual(kinds([fc("lib/controller/iap_controller.dart", added=["x"])]),
                         [(D.HIGH_RISK, "lib/controller/iap_controller.dart")])
        self.assertEqual(kinds([fc("lib/helpers/db_helper.dart", added=["x"])]),       # risk + irreversible
                         [(D.IRREVERSIBLE, "lib/helpers/db_helper.dart")])
        self.assertEqual(kinds([fc("bin/release_app.dart", added=["x"])]), [(D.IRREVERSIBLE, "bin/release_app.dart")])

    def test_fix_without_repro(self):
        self.assertEqual(kinds([], bugfix=True, reproduced=False), [(D.FIX_WITHOUT_REPRO, None)])
        self.assertEqual(kinds([], bugfix=True, reproduced=True), [])
        self.assertEqual(kinds([], bugfix=False, reproduced=False), [])
        _, unknown = D.sensitive([], ctx(bugfix=True, reproduced=None))
        self.assertIn("reproduction", unknown)

    def test_soft_cost_cap(self):
        self.assertEqual(kinds([], cost={"spent": 18.44, "soft": 18.44}), [(D.SOFT_COST_CAP, None)])   # boundary
        self.assertEqual(kinds([], cost={"spent": 18.43, "soft": 18.44}), [])
        _, unknown = D.sensitive([], ctx(cost=None))
        self.assertIn("cost", unknown)

    def test_none_applies(self):
        items, unknown = D.sensitive([fc("lib/main.dart", added=["void main() {}"], removed=["void main(){}"])], ctx())
        self.assertEqual((items, unknown), ([], []))

    def test_without_settings_only_names(self):
        items, unknown = D.sensitive([fc(self.T, removed=["expect(a);"]), fc(".github/workflows/ci.yml")],
                                     D.Context(issue=ISSUE, bugfix=False, cost={"spent": 0, "soft": 1}))
        self.assertEqual([(i["kind"], i["path"]) for i in items],
                         [(D.ASSERTION_DECREASE, self.T), (D.TEST_MODIFIED, self.T)])
        self.assertIn("settings", unknown)
        self.assertIn("owners", unknown)                                        # owners None = unknown

    def test_unknown_lines_and_paths(self):
        items, unknown = D.sensitive([D.FileChange("test/a_test.dart", "modified", None, None, None),
                                      fc("/abs/bad.dart")], ctx())
        self.assertEqual([i["kind"] for i in items], [D.TEST_MODIFIED])
        self.assertEqual(unknown, ["lines:test/a_test.dart", "path:/abs/bad.dart"])

    def test_order_is_kinds_then_path(self):
        items, _ = D.sensitive([fc("lib/b.dart", added=["// TODO"]), fc("lib/a.dart", added=["// TODO"]),
                                fc(self.T, "deleted")], ctx(bugfix=True, reproduced=False))
        self.assertEqual([(i["kind"], i["path"]) for i in items],
                         [(D.FIX_WITHOUT_REPRO, None), (D.TEST_DELETED, self.T),
                          (D.EXCEPTION_COMMENT, "lib/a.dart"), (D.EXCEPTION_COMMENT, "lib/b.dart")])


PATCH = '''diff --git a/lib/a.dart b/lib/a.dart
index 1111111..2222222 100644
--- a/lib/a.dart
+++ b/lib/a.dart
@@ -1,3 +1,3 @@
 keep
-old line
+new line
--- not a header inside a hunk
diff --git a/test/gone_test.dart b/test/gone_test.dart
deleted file mode 100644
index 3333333..0000000
--- a/test/gone_test.dart
+++ /dev/null
@@ -1,2 +0,0 @@
-expect(a, 1);
-x
diff --git a/test/old_test.dart b/test/new_test.dart
similarity index 100%
rename from test/old_test.dart
rename to test/new_test.dart
diff --git a/test/goldens/a.png b/test/goldens/a.png
index 4444444..5555555 100644
Binary files a/test/goldens/a.png and b/test/goldens/a.png differ
diff --git "a/lib/sp ace\\303\\251.dart" "b/lib/sp ace\\303\\251.dart"
index 6666666..7777777 100644
--- "a/lib/sp ace\\303\\251.dart"
+++ "b/lib/sp ace\\303\\251.dart"
@@ -0,0 +1 @@
+// TODO quoted
diff --git a/run.sh b/run.sh
old mode 100644
new mode 100755
'''


class Loosening(unittest.TestCase):
    """1.2.0 B2: config-loosening — with Context.loosening (features.allow-config-change in effect) a CI / runner /
    comparison-config file whose lines loosen a check (data/policy/loosening.json) is that kind instead of its
    category's; off it is never computed. Paths are word_app's: .github/workflows/ci.yml (ci), pubspec.yaml and
    analysis_options.yaml (runner), dart_test.yaml (comparison-config and runner), a golden (no lines read)."""

    CI = ".github/workflows/ci.yml"

    def rules(self, added=(), removed=()):
        return [h["rule"] for h in D.loosening(list(added), list(removed))]

    def test_each_rule(self):
        rows = [
            ("command-removed", [], ["      - run: flutter test", "        run: dart analyze"]),
            ("command-removed", [], ['    "test": "vitest run",']),
            ("command-removed", ["      - run: flutter test"], ["      - run: flutter test", "      - run: dart format ."]),
            ("skip", ["      - run: flutter test --skip-tests"], []),
            ("skip", ["  skip: true"], []),
            ("skip", ["    commit: '[skip ci] x'"], []),
            ("exclude", ["  exclude:"], []),
            ("exclude", ['  "coverageExclude": ["lib/**"],'], []),
            ("ignore", ["    paths-ignore:"], []),
            ("ignore", ['  "testPathIgnorePatterns": ["/e2e/"],'], []),
            ("continue-on-error", ["    continue-on-error: true"], []),
            ("continue-on-error", ["    continue-on-error: ${{ matrix.experimental }}"], []),
            ("allow-failure", ["  allow_failure: true"], []),
            ("check-off", ["    if: false"], []),
            ("check-off", ["    if: ${{ false }}"], []),
            ("check-off", ["  when: manual"], []),
            ("failure-swallowed", ["      - run: flutter test || true"], []),
            ("failure-swallowed", ["      set +e"], []),
            ("failure-swallowed", ["  run: vitest --passWithNoTests"], []),
            ("minimum-lowered", ["    fail_under: 70"], ["    fail_under: 80"]),
            ("minimum-lowered", ["        lines: 60,"], ["        lines: 80,"]),
            ("tolerance-raised", ["   maxDiffPixels: 50"], ["   maxDiffPixels: 10"]),
            ("tolerance-raised", ["  retries: 3"], ["  retries: 0"]),
            ("threshold-moved", ["  threshold: 0.2"], ["  threshold: 0.1"]),
            ("threshold-moved", ["  threshold: 0.05"], ["  threshold: 0.1"]),
        ]
        for rule, added, removed in rows:
            with self.subTest(rule=rule, added=added, removed=removed):
                self.assertIn(rule, self.rules(added, removed))

    def test_what_does_not_loosen(self):
        rows = [
            (["      - run: flutter test --coverage"], ["      - run: flutter test"]),   # a command changed
            (["      - run: flutter test"], ["  - run: flutter test"]),                 # re-indented
            (["    continue-on-error: false"], []),
            (["  allow_failure: false"], []),
            (["    fail_under: 90"], ["    fail_under: 80"]),                          # stricter
            (["   maxDiffPixels: 5"], ["   maxDiffPixels: 10"]),
            (["  threshold: 0.1"], ["  threshold: 0.1"]),
            (["# skip the slow job, ignore it"], []),                                    # a comment line
            (["engine-strict=true"], []),
            (["  PUPPETEER_SKIP_DOWNLOAD: true"], []),
            (["  skipper: x", "  ignorable: y", "  excluder: z"], []),
            (["    runs-on: ubuntu-latest"], ["    runs-on: macos-latest"]),
            ([], []),
        ]
        for added, removed in rows:
            with self.subTest(added=added, removed=removed):
                self.assertEqual(self.rules(added, removed), [])

    def test_the_kind_replaces_the_category_s_with_the_switch_only(self):
        ch = [fc(self.CI, added=["    continue-on-error: true"]), fc("pubspec.yaml", removed=["  test: x"]),
              fc("dart_test.yaml", added=["  retry: 3"], removed=["  retry: 0"]),
              fc("test/features/a/goldens/b.png", added=["skip"]), fc("lib/a.dart", added=["  skip: true"])]
        self.assertEqual(kinds(ch), [(D.GOLDEN_CHANGE, "test/features/a/goldens/b.png"), (D.CI_CHANGE, self.CI),
                                     (D.CONFIG_CHANGE, "dart_test.yaml"), (D.CONFIG_CHANGE, "pubspec.yaml")])
        self.assertEqual(kinds(ch, loosening=False), kinds(ch))
        self.assertEqual(kinds(ch, loosening=True),
                         [(D.GOLDEN_CHANGE, "test/features/a/goldens/b.png"), (D.CONFIG_LOOSENING, self.CI),
                          (D.CONFIG_LOOSENING, "dart_test.yaml"), (D.CONFIG_LOOSENING, "pubspec.yaml")])
        items, _ = D.sensitive(ch[:1], ctx(loosening=True))
        self.assertEqual(items[0]["basis"], ["category:ci", "loosening:continue-on-error"])
        self.assertEqual(items[0]["detail"], {"change": "modified", "rules": ["continue-on-error"], "lines": 1,
                                              "samples": ["continue-on-error: true"]})

    def test_a_change_that_loosens_nothing_keeps_its_kind(self):
        ch = [fc(self.CI, added=["      - run: flutter test --coverage"], removed=["      - run: flutter test"]),
              D.FileChange("pubspec.yaml", "modified", None, None, None)]                # lines unknown
        self.assertEqual(kinds(ch, loosening=True), [(D.CI_CHANGE, self.CI), (D.CONFIG_CHANGE, "pubspec.yaml")])

    def test_a_deleted_workflow_loses_its_commands(self):
        ch = [fc(self.CI, "deleted", removed=["jobs:", "  test:", "    steps:", "      - run: flutter test"])]
        self.assertEqual(kinds(ch, loosening=True), [(D.CONFIG_LOOSENING, self.CI)])

    def test_the_table(self):
        t = D.loosening_table()
        self.assertEqual(t["categories"], ("ci", "runner", "comparison-config"))
        self.assertLessEqual(set(t["categories"]), set(D.CATEGORY_KIND))
        self.assertEqual([r for r, _, _ in t["numbers"]], ["minimum-lowered", "tolerance-raised", "threshold-moved"])
        self.assertEqual({lo for _, _, lo in t["numbers"]}, {"lower", "higher", "any"})
        self.assertIn(D.CONFIG_LOOSENING, D.HIGH_KINDS)
        self.assertEqual(D.SWITCH_DECLARABLE, {"allow-config-change": (D.CONFIG_LOOSENING,),
                                               "delete-orphan-goldens": (D.GOLDEN_ORPHANED,)})   # 1.5.0

    def test_the_result_schema_offers_it_with_the_switch_only(self):
        from gxengine import results
        def enum(x):
            sch = results.result_schema("work", 3, (), (), x)
            return sch["properties"]["exceptions"]["items"]["properties"]["kind"]["enum"]
        before = [k for k in D.DECLARABLE if k not in (D.CONFIG_LOOSENING, D.GOLDEN_ORPHANED)]
        self.assertEqual(enum(True), before)
        self.assertEqual(enum(("allow-test-change",)), before)
        self.assertEqual(enum(("allow-test-change", "allow-config-change")),
                         [k for k in D.DECLARABLE if k != D.GOLDEN_ORPHANED])
        self.assertEqual(enum(("allow-test-change", "allow-config-change", "delete-orphan-goldens")),
                         list(D.DECLARABLE))                                  # 1.5.0: golden-orphaned with its switch
        self.assertEqual(enum(True), before)                                  # the cached schema is untouched
        self.assertNotIn("exceptions", results.result_schema("work", 3, (), (), False)["properties"])


class Parse(unittest.TestCase):
    def test_parse(self):
        ns = [("modified", "lib/a.dart", None), ("deleted", "test/gone_test.dart", None),
              ("renamed", "test/new_test.dart", "test/old_test.dart"), ("modified", "test/goldens/a.png", None),
              ("modified", "lib/sp aceé.dart", None), ("type-changed", "run.sh", None), ("added", "missing.txt", None)]
        got = {c.path: c for c in D.parse(ns, PATCH)}
        self.assertEqual(got["lib/a.dart"].added, ["new line"])
        self.assertEqual(got["lib/a.dart"].removed, ["old line", "-- not a header inside a hunk"])
        self.assertEqual(got["test/gone_test.dart"].removed, ["expect(a, 1);", "x"])
        self.assertEqual((got["test/new_test.dart"].added, got["test/new_test.dart"].from_path),
                         ([], "test/old_test.dart"))
        self.assertEqual(got["test/goldens/a.png"].added, [])            # binary: shown, no lines
        self.assertEqual(got["lib/sp aceé.dart"].added, ["// TODO quoted"])
        self.assertEqual(got["run.sh"].added, [])
        self.assertIsNone(got["missing.txt"].added)                     # not in the patch → unknown
        self.assertEqual(len(D.parse(ns, "")), 7)

    def test_unquote(self):
        self.assertEqual(D.unquote('"a\\tb\\"c\\\\d"'), 'a\tb"c\\d')
        self.assertEqual(D.unquote('"\\346\\227\\245.dart"'), "日.dart")
        self.assertEqual(D.unquote("plain/path"), "plain/path")


class CrossCheck(unittest.TestCase):
    def test_nothing_declared_all_undeclared(self):
        items, _ = D.sensitive([fc("lib/a.dart", added=["// TODO"])], ctx())
        rows, nf, _ = D.cross_check([], items)
        self.assertEqual([r["status"] for r in rows], [D.UNDECLARED])
        self.assertEqual(nf, [])

    def test_declared_and_not_found(self):
        items, _ = D.sensitive([fc("lib/a.dart", added=["// TODO"]), fc("lib/b.dart", added=["// TODO"])],
                               ctx(bugfix=True, reproduced=False))
        rows, nf, _ = D.cross_check([{"kind": D.EXCEPTION_COMMENT, "paths": ["lib/a.dart", "lib/zzz.dart"]},
                                  {"kind": D.FIX_WITHOUT_REPRO}, "junk"], items)
        self.assertEqual([(r["kind"], r["path"], r["status"]) for r in rows],
                         [(D.FIX_WITHOUT_REPRO, None, D.DECLARED), (D.EXCEPTION_COMMENT, "lib/a.dart", D.DECLARED),
                          (D.EXCEPTION_COMMENT, "lib/b.dart", D.UNDECLARED)])
        self.assertEqual(nf, [{"kind": D.EXCEPTION_COMMENT, "path": "lib/zzz.dart"}])

    def test_a_declared_kind_nothing_computes_is_recorded_never_not_found(self):
        """D2: design-deviation / other are the role's own word — compared with nothing, never not_found."""
        items, _ = D.sensitive([fc("lib/a.dart", added=["// TODO"])], ctx())
        rows, nf, _ = D.cross_check([{"kind": D.DESIGN_DEVIATION, "paths": ["lib/a.dart"]},
                                  {"kind": D.OTHER, "paths": ["x"]}], items)
        self.assertEqual([r["status"] for r in rows], [D.UNDECLARED])
        self.assertEqual(nf, [])

    def test_declared_or_not_per_kind_and_path(self):
        """D2: the developer's exceptions ({kind, what, why, evidence, paths}) split the items declared / undeclared."""
        items, _ = D.sensitive([fc("test/a_test.dart", removed=["expect(a, 1);"]), fc("lib/b.dart", added=["// HACK"])],
                               ctx())
        declared = [{"kind": D.TEST_MODIFIED, "what": "w", "why": "y", "evidence": "e", "paths": ["test/a_test.dart"]},
                    {"kind": D.ASSERTION_DECREASE, "what": "w", "why": "y", "evidence": "e", "paths": []}]
        rows, nf, _ = D.cross_check(declared, items)
        self.assertEqual([(r["kind"], r["path"], r["status"]) for r in rows], [
            (D.ASSERTION_DECREASE, "test/a_test.dart", D.UNDECLARED),          # the kind without its path
            (D.TEST_MODIFIED, "test/a_test.dart", D.DECLARED),
            (D.EXCEPTION_COMMENT, "lib/b.dart", D.UNDECLARED)])
        self.assertEqual(nf, [])

    def test_test_extended_is_exempt_declared_or_not(self):
        """Nothing to declare: exempt whatever the role wrote; a declaration of test-modified naming its path (the
        instruction of before) is not `not_found`, one of another path still is."""
        t = "test/a_test.dart"
        items, _ = D.sensitive([fc(t, added=["expect(a, 1);"])], ctx(extended=True))
        for declared in ([], [{"kind": D.TEST_MODIFIED, "paths": [t]}]):
            with self.subTest(declared=declared):
                rows, nf, _ = D.cross_check(declared, items)
                self.assertEqual([(r["kind"], r["status"]) for r in rows], [(D.TEST_EXTENDED, D.EXEMPT)])
                self.assertEqual(nf, [])
        _, nf, _ = D.cross_check([{"kind": D.TEST_MODIFIED, "paths": ["test/zzz_test.dart"]}], items)
        self.assertEqual(nf, [{"kind": D.TEST_MODIFIED, "path": "test/zzz_test.dart"}])
        r = D.report([fc(t, added=["expect(a, 1);"]), fc("lib/a.dart", added=["// TODO"])], ctx(extended=True),
                     issue=ISSUE, step="implement", attempt=1, base="a" * 40, head="b" * 40)
        self.assertEqual((r["undeclared"], r["counts"]), (1, {D.TEST_EXTENDED: 1, D.EXCEPTION_COMMENT: 1}))
        schema.validate(r, "disclosure")
        s = D.summary(r)
        self.assertEqual(s["counts"], {"items": 2, "declared": 0, "undeclared": 1, "not_found": 0, "exempt": 1})
        self.assertEqual([(i["kind"], i["status"]) for i in s["items"]],
                         [(D.EXCEPTION_COMMENT, D.UNDECLARED), (D.TEST_EXTENDED, D.EXEMPT)])        # exempt last
        self.assertEqual(s["kinds"][0], {"kind": D.TEST_EXTENDED, "items": 1, "declared": 0, "undeclared": 0})
        self.assertIn(t, D.covered(s))                                     # shown once: not a verification path line
        self.assertNotIn("exempt", D.summary(D.report([fc("lib/a.dart", added=["// TODO"])], ctx(), issue=ISSUE,
                                                      step="s", attempt=1, base="a" * 40, head="b" * 40))["counts"])

    def test_declarable_is_every_kind_and_the_role_s_own(self):
        self.assertEqual(D.DECLARABLE, tuple(k for k in D.KINDS if k != D.TEST_EXTENDED) + ("design-deviation", "other"))
        self.assertEqual(D.EXEMPT_KINDS, {D.TEST_EXTENDED: D.TEST_MODIFIED})
        self.assertEqual(len(set(D.DECLARABLE)), len(D.DECLARABLE))


class CrossCheckCombos(unittest.TestCase):
    """DC1 (jli #279, PR #293 「신고했지만 변경에서 찾지 못한 예외 3건」 for files the branch did change): every pairing of
    a declaration with the computed items — `not_found` only for a declared path the change does not have, a declared
    path the change has but no rule of the kind covers is `not_computed`, and an Issue-level kind is never paired by
    paths. Paths and rules are word_app's (package.json is runner, pnpm-lock.yaml has no verification rule — jli's
    split exactly)."""

    def check(self, changes, declared, **kw):
        c = ctx(**kw)
        items, unknown = D.sensitive(changes, c)
        rows, nf, nc = D.cross_check(declared, items, D.changed_paths(changes),
                                     lambda k, p: D.engine_judged(k, p, c, unknown))       # as report() does
        return [(r["kind"], r["path"], r["status"]) for r in rows], nf, nc

    def test_jli_279(self):
        """The record's own declaration and change: all declared, nothing not found, the lockfile outside the rules."""
        changes = [fc("package.json", added=['"turbo": "^2.11.13"'], removed=['"turbo": "latest"']),
                   fc("pnpm-lock.yaml", added=["specifier: ^2.11.13"], removed=["specifier: latest"]),
                   fc("docs/specs/279/analysis.md", "added", added=["x"], removed=[])]
        declared = [{"kind": D.CONFIG_CHANGE, "paths": ["package.json"]},
                    {"kind": D.CONFIG_CHANGE, "paths": ["pnpm-lock.yaml"]},
                    {"kind": D.FIX_WITHOUT_REPRO, "paths": ["package.json", "pnpm-lock.yaml"]}]
        rows, nf, nc = self.check(changes, declared, bugfix=True, reproduced=False)
        self.assertEqual(rows, [(D.FIX_WITHOUT_REPRO, None, D.DECLARED), (D.CONFIG_CHANGE, "package.json", D.DECLARED)])
        self.assertEqual(nf, [])
        self.assertEqual(nc, [{"kind": D.CONFIG_CHANGE, "path": "pnpm-lock.yaml", "reason": D.NO_RULE}])
        before = [{"kind": D.CONFIG_CHANGE, "path": "pnpm-lock.yaml"},
                  {"kind": D.FIX_WITHOUT_REPRO, "path": "package.json"},
                  {"kind": D.FIX_WITHOUT_REPRO, "path": "pnpm-lock.yaml"}]
        self.assertEqual([r for r in before if r in nf], [], "PR #293's three lines are gone")

    def test_path_kind_combinations(self):
        """(declared path in the change?, an item of the kind on it?) → status. Table order of the report."""
        runner, lock, gone = "package.json", "pnpm-lock.yaml", "lib/zzz.dart"
        changes = [fc(runner, added=["a"]), fc(lock, added=["b"])]
        cases = [
            # declared paths                     not_found                 not_computed
            ([runner],                            [],                        []),           # item there: declared
            ([lock],                              [],                        [lock]),       # in the change, no rule
            ([gone],                              [gone],                    []),           # not in the change
            ([runner, lock, gone],                [gone],                    [lock]),       # one entry, three paths
            ([],                                  [],                        []),           # no paths: nothing paired
        ]
        for paths, want_nf, want_nc in cases:
            with self.subTest(paths=paths):
                rows, nf, nc = self.check(changes, [{"kind": D.CONFIG_CHANGE, "paths": paths}])
                self.assertEqual(rows, [(D.CONFIG_CHANGE, runner, D.DECLARED if runner in paths else D.UNDECLARED)])
                self.assertEqual(nf, [{"kind": D.CONFIG_CHANGE, "path": p} for p in want_nf])
                self.assertEqual(nc, [{"kind": D.CONFIG_CHANGE, "path": p, "reason": D.NO_RULE} for p in want_nc])

    def test_another_kind_on_a_computed_path_is_not_computed(self):
        """A path the change has, declared under a kind the engine computed nothing of there (runner file declared
        as ci-change): the declaration stands, nothing bears it out — not 'not found'."""
        rows, nf, nc = self.check([fc("package.json", added=["a"])], [{"kind": D.CI_CHANGE, "paths": ["package.json"]}])
        self.assertEqual(rows, [(D.CONFIG_CHANGE, "package.json", D.UNDECLARED)])
        self.assertEqual((nf, nc), ([], [{"kind": D.CI_CHANGE, "path": "package.json", "reason": D.NO_RULE}]))

    def test_issue_kinds_are_never_paired_by_paths(self):
        """fix-without-repro / soft-cost-cap have no path: any declaration of the kind declares the item, its paths
        are pointers; declared with no item (the engine did not find the condition or could not judge it) →
        not_computed with path None, once per kind."""
        a = [fc("lib/a.dart", added=["x"])]
        for paths in ([], ["lib/a.dart"], ["lib/a.dart", "lib/zzz.dart"]):
            with self.subTest(paths=paths, item=True):
                rows, nf, nc = self.check(a, [{"kind": D.FIX_WITHOUT_REPRO, "paths": paths}], bugfix=True,
                                          reproduced=False)
                self.assertEqual((rows, nf, nc), ([(D.FIX_WITHOUT_REPRO, None, D.DECLARED)], [], []))
            for kw, why in (({"bugfix": False}, D.NOT_FOUND_BY_ENGINE),
                            ({"bugfix": True, "reproduced": True}, D.NOT_FOUND_BY_ENGINE),
                            ({"bugfix": True, "reproduced": None}, D.NO_RULE)):          # DC1b: unknown → no-rule
                with self.subTest(paths=paths, item=False, **kw):
                    rows, nf, nc = self.check(a, [{"kind": D.FIX_WITHOUT_REPRO, "paths": paths}], **kw)
                    self.assertEqual((rows, nf, nc),
                                     ([], [], [{"kind": D.FIX_WITHOUT_REPRO, "path": None, "reason": why}]))
        rows, nf, nc = self.check(a, [{"kind": D.SOFT_COST_CAP, "paths": ["x"]},
                                      {"kind": D.SOFT_COST_CAP, "paths": []}],
                                  cost={"spent": 20.0, "soft": 18.0})
        self.assertEqual((rows, nf, nc), ([(D.SOFT_COST_CAP, None, D.DECLARED)], [], []))
        rows, nf, nc = self.check(a, [{"kind": D.SOFT_COST_CAP, "paths": ["x"]}])
        self.assertEqual((rows, nf, nc), ([], [], [{"kind": D.SOFT_COST_CAP, "path": None,
                                                     "reason": D.NOT_FOUND_BY_ENGINE}]))
        rows, nf, nc = self.check(a, [{"kind": D.SOFT_COST_CAP, "paths": ["x"]}], cost=None)
        self.assertEqual((rows, nf, nc), ([], [], [{"kind": D.SOFT_COST_CAP, "path": None, "reason": D.NO_RULE}]))
        self.assertEqual(set(D.ISSUE_KINDS), {k for k in D.KINDS if k in (D.FIX_WITHOUT_REPRO, D.SOFT_COST_CAP)})

    def test_renamed_file(self):
        """A rename: the item names the new path and `from`; a declaration of either is the item's; the source of a
        rename with no item of the declared kind is in the change (not_computed), not not_found."""
        t_old, t_new = "test/old_test.dart", "test/new_test.dart"
        ch = [fc(t_new, "renamed", added=["expect(a, 1);"], removed=["expect(a, 1);"], src=t_old)]
        for p in (t_new, t_old):
            with self.subTest(declared=p):
                rows, nf, nc = self.check(ch, [{"kind": D.TEST_MODIFIED, "paths": [p]}])
                self.assertEqual(rows, [(D.TEST_MODIFIED, t_new, D.DECLARED)])
                self.assertEqual((nf, nc), ([], []))
        rows, nf, nc = self.check(ch, [{"kind": D.SKIP_ADDED, "paths": [t_old, t_new]}])
        self.assertEqual(rows, [(D.TEST_MODIFIED, t_new, D.UNDECLARED)])
        self.assertEqual((nf, nc), ([], [{"kind": D.SKIP_ADDED, "path": t_new, "reason": D.NOT_FOUND_BY_ENGINE},
                                         {"kind": D.SKIP_ADDED, "path": t_old, "reason": D.NOT_FOUND_BY_ENGINE}]))

    def test_deleted_file(self):
        """A deleted file is in the change: declared as its computed kind → declared; as another kind → not_computed."""
        t = "test/controller/app_review_controller_test.dart"
        ch = [fc(t, "deleted", removed=["expect(a, b);"]), fc("lib/gone.dart", "deleted", removed=["x"])]
        rows, nf, nc = self.check(ch, [{"kind": D.TEST_DELETED, "paths": [t]},
                                       {"kind": D.CONFIG_CHANGE, "paths": ["lib/gone.dart"]}])
        self.assertEqual(rows, [(D.TEST_DELETED, t, D.DECLARED)])
        self.assertEqual((nf, nc), ([], [{"kind": D.CONFIG_CHANGE, "path": "lib/gone.dart", "reason": D.NO_RULE}]))

    def test_exempt_and_role_kinds(self):
        """Unchanged by DC1: an exempt item's older kind is found; design-deviation / other are in neither list."""
        t = "test/a_test.dart"
        rows, nf, nc = self.check([fc(t, added=["expect(a, 1);"])],
                                  [{"kind": D.TEST_MODIFIED, "paths": [t]},
                                   {"kind": D.DESIGN_DEVIATION, "paths": ["x"]},
                                   {"kind": D.OTHER, "paths": [t]}], extended=True)
        self.assertEqual((rows, nf, nc), ([(D.TEST_EXTENDED, t, D.EXEMPT)], [], []))

    def test_unknown_change_keeps_the_old_reading(self):
        """changed None (no path list): an unpaired declared path of a path kind is not_found, as before DC1; the
        Issue-level kinds are still never paired."""
        items, _ = D.sensitive([fc("package.json", added=["a"])], ctx(bugfix=True, reproduced=False))
        _, nf, nc = D.cross_check([{"kind": D.CONFIG_CHANGE, "paths": ["pnpm-lock.yaml"]},
                                   {"kind": D.FIX_WITHOUT_REPRO, "paths": ["package.json"]}], items)
        self.assertEqual((nf, nc), ([{"kind": D.CONFIG_CHANGE, "path": "pnpm-lock.yaml"}], []))

    def test_report_and_summary_carry_it_only_when_there_is_one(self):
        changes = [fc("package.json", added=["a"]), fc("pnpm-lock.yaml", added=["b"])]
        kw = dict(issue=ISSUE, step="implement", attempt=2, base="a" * 40, head="b" * 40)
        r = D.report(changes, ctx(bugfix=True, reproduced=False), declared=[
            {"kind": D.CONFIG_CHANGE, "what": "w", "why": "y", "evidence": "e",
             "paths": ["package.json", "pnpm-lock.yaml"]},
            {"kind": D.FIX_WITHOUT_REPRO, "what": "w", "why": "y", "evidence": "e", "paths": ["package.json"]}], **kw)
        schema.validate(r, "disclosure")
        self.assertEqual((r["not_found"], r["not_computed"]),
                         ([], [{"kind": D.CONFIG_CHANGE, "path": "pnpm-lock.yaml", "reason": D.NO_RULE,
                                "basis": {"rule": "no-path-rule"}}]))
        s = D.summary(r)
        self.assertEqual(s["counts"], {"items": 2, "declared": 2, "undeclared": 0, "not_found": 0, "not_computed": 1})
        self.assertEqual(s["not_computed"], r["not_computed"])
        plain = D.report(changes, ctx(), **kw)
        self.assertNotIn("not_computed", plain)
        self.assertNotIn("not_computed", D.summary(plain))
        self.assertNotIn("not_computed", D.summary(plain)["counts"])

    def test_reason_tables_cover_every_kind(self):
        """DC1b: every kind is either computed by the engine somewhere (ENGINE_SCOPE) or a path rule's (RULE_KINDS)."""
        self.assertEqual(set(D.ENGINE_SCOPE) | set(D.RULE_KINDS), set(D.KINDS))
        self.assertEqual(set(D.ENGINE_SCOPE) & set(D.RULE_KINDS), set())
        self.assertLessEqual(set(D.ISSUE_KINDS), set(D.ENGINE_SCOPE))
        self.assertEqual(set(D.ENGINE_SCOPE.values()),
                         {"test", "test-lines", "code-lines", "loosening-lines", "reproduction", "cost"})

    def test_word_app_2184(self):
        """DC1b (word_app #2184): assertion-decrease declared on two test files whose `expect(` count the engine
        counted and saw not fall — not-found-by-engine, not 'the engine did not compare'."""
        k, i = "test/env/kanji_detail_flag_test.dart", "test/env/interstitial_ad_unit_id_test.dart"
        changes = [fc(k, added=["    expect(_nameSetProblems(a, b), isEmpty);"],
                      removed=["    expect(envFiles, hasLength(21));"]),
                   fc(i, added=["    expect(_otherAppProblems(a), isEmpty);"],
                      removed=["    expect(flavorFiles, hasLength(21));"])]
        rows, nf, nc = self.check(changes, [{"kind": D.ASSERTION_DECREASE, "paths": [k, i]},
                                            {"kind": D.TEST_MODIFIED, "paths": [k, i]}])
        self.assertEqual(rows, [(D.TEST_MODIFIED, i, D.DECLARED), (D.TEST_MODIFIED, k, D.DECLARED)])
        self.assertEqual((nf, nc), ([], [{"kind": D.ASSERTION_DECREASE, "path": i, "reason": D.NOT_FOUND_BY_ENGINE},
                                         {"kind": D.ASSERTION_DECREASE, "path": k, "reason": D.NOT_FOUND_BY_ENGINE}]))

    def test_reason_by_scope(self):
        """DC1b: (kind, path, context) → reason — in the kind's scope the engine computed it (not-found-by-engine),
        outside it did not (no-rule)."""
        t, lib, md, lock, runner = ("test/a_test.dart", "lib/a.dart", "docs/a.md", "pnpm-lock.yaml", "package.json")
        changes = [fc(t, added=["x"]), fc(lib, added=["x"]), fc(md, "added", added=["x"]), fc(lock, added=["x"]),
                   fc(runner, added=["x"]), D.FileChange("test/b_test.dart", "modified", None, None, None)]
        cases = [
            # kind                  path                  context            reason
            (D.ASSERTION_DECREASE, t,                    {},                D.NOT_FOUND_BY_ENGINE),
            (D.ASSERTION_DECREASE, lib,                  {},                D.NO_RULE),          # not a test file
            (D.ASSERTION_DECREASE, "test/b_test.dart",   {},                D.NO_RULE),          # lines not read
            (D.TEST_DELETED,       t,                    {},                D.NOT_FOUND_BY_ENGINE),
            (D.TEST_DELETED,       "test/b_test.dart",   {},                D.NOT_FOUND_BY_ENGINE),  # file judged
            (D.SKIP_ADDED,         t,                    {},                D.NOT_FOUND_BY_ENGINE),
            (D.EXCEPTION_COMMENT,  lib,                  {},                D.NOT_FOUND_BY_ENGINE),
            (D.EXCEPTION_COMMENT,  md,                   {},                D.NO_RULE),          # prose: not read
            (D.CONFIG_LOOSENING,   runner,               {},                D.NO_RULE),          # switch off
            (D.CONFIG_LOOSENING,   runner,               {"loosening": True}, D.NOT_FOUND_BY_ENGINE),
            (D.CONFIG_LOOSENING,   lock,                 {"loosening": True}, D.NO_RULE),        # no category
            (D.GOLDEN_CHANGE,      t,                    {},                D.NO_RULE),
            (D.CI_CHANGE,          runner,               {},                D.NO_RULE),
            (D.HIGH_RISK,          lib,                  {},                D.NO_RULE),
            (D.IRREVERSIBLE,       lib,                  {},                D.NO_RULE),
            (D.RULE_DOC,           lib,                  {},                D.NO_RULE),
            (D.OTHER_ROLE_FILE,    lib,                  {},                D.NO_RULE),
            (D.VERIFICATION_CHANGE, lib,                 {},                D.NO_RULE),
        ]
        for kind, path, kw, want in cases:
            with self.subTest(kind=kind, path=path, **kw):
                _, nf, nc = self.check(changes, [{"kind": kind, "paths": [path]}], **kw)
                self.assertEqual((nf, nc), ([], [{"kind": kind, "path": path, "reason": want}]))

    def test_poc_service_274_moved_assertions(self):
        """DC2 (EV2 poc-service #274): assertion-decrease declared on the test file three assertions left and on the
        new file they moved to — the entries say why the rule found nothing: removed 3, moved 3, added 0 (removed −
        moved > added is false), and a new file (no base assertions). Assertions were removed; the basis says so."""
        old, new = "test/i18n/utils_test.dart", "test/utils/url_test.dart"
        moved = ["    expect(withBase('/'), '/');", "    expect(withBase('/a/'), '/a/');",
                 "    expect(withBase('/c?a=1#b'), '/c?a=1#b');"]
        changes = [fc(old, removed=moved + ["  test('x', () {", "  });"]),
                   fc(new, "added", added=["  test('y', () {"] + moved + ["    expect(withBase(''), '');", "  });"])]
        kw = dict(issue=ISSUE, step="implement", attempt=3, base="a" * 40, head="b" * 40)
        r = D.report(changes, ctx(), declared=[
            {"kind": D.TEST_MODIFIED, "what": "w", "why": "y", "evidence": "e", "paths": [old]},
            {"kind": D.ASSERTION_DECREASE, "what": "w", "why": "y", "evidence": "e", "paths": [old, new]}], **kw)
        schema.validate(r, "disclosure")
        self.assertEqual(r["not_computed"], [
            {"kind": D.ASSERTION_DECREASE, "path": old, "reason": D.NOT_FOUND_BY_ENGINE,
             "basis": {"rule": "net-assertions", "removed": 3, "added": 0, "moved": 3}},
            {"kind": D.ASSERTION_DECREASE, "path": new, "reason": D.NOT_FOUND_BY_ENGINE,
             "basis": {"rule": "new-file"}}])
        self.assertEqual(D.summary(r)["not_computed"], r["not_computed"])
        # one assertion more removed than moved: an item, no entry
        r2 = D.report([fc(old, removed=moved + ["    expect(gone, 1);"]), changes[1]], ctx(), declared=[
            {"kind": D.ASSERTION_DECREASE, "what": "w", "why": "y", "evidence": "e", "paths": [old]}], **kw)
        self.assertEqual([(i["kind"], i["detail"]) for i in r2["items"] if i["kind"] == D.ASSERTION_DECREASE],
                         [(D.ASSERTION_DECREASE, {"removed": 4, "added": 0, "moved": 3})])
        self.assertNotIn("not_computed", r2)

    def test_basis_by_scope(self):
        """DC2: (kind, path, context) → the basis of the entry — the rule the engine computed and found nothing in
        (not-found-by-engine), or why it did not compare (no-rule). Every rule is one of BASIS_RULES[reason]."""
        t, lib, md, lock, runner, new, gone = ("test/a_test.dart", "lib/a.dart", "docs/a.md", "pnpm-lock.yaml",
                                               "package.json", "test/n_test.dart", "test/g_test.dart")
        changes = [fc(t, added=["    expect(a, 1);"], removed=["    expect(a, 2);"]), fc(lib, added=["x"]),
                   fc(md, "added", added=["x"]), fc(lock, added=["x"]), fc(runner, added=["x"]),
                   fc(new, "added", added=["x"]), fc(gone, "deleted", removed=["    expect(g, 1);"]),
                   D.FileChange("test/b_test.dart", "modified", None, None, None)]
        cases = [
            # kind                  path                 context                       basis
            (D.ASSERTION_DECREASE, t,    {}, {"rule": "net-assertions", "removed": 1, "added": 1, "moved": 0}),
            (D.ASSERTION_DECREASE, new,  {}, {"rule": "new-file"}),
            (D.ASSERTION_DECREASE, gone, {}, {"rule": "deleted-file"}),
            (D.ASSERTION_DECREASE, lib,  {}, {"rule": "not-test-file"}),
            (D.ASSERTION_DECREASE, "test/b_test.dart", {}, {"rule": "lines-unread"}),
            (D.TEST_DELETED,       t,    {}, {"rule": "not-deleted", "change": "modified"}),
            (D.TEST_DELETED,       new,  {}, {"rule": "new-file"}),
            (D.TEST_MODIFIED,      new,  {}, {"rule": "new-file"}),
            (D.TEST_MODIFIED,      lib,  {}, {"rule": "not-test-file"}),
            (D.SKIP_ADDED,         t,    {}, {"rule": "no-skip-line"}),
            (D.EXCEPTION_COMMENT,  lib,  {}, {"rule": "no-marker"}),
            (D.EXCEPTION_COMMENT,  md,   {}, {"rule": "not-code"}),
            (D.CONFIG_LOOSENING,   runner, {}, {"rule": "loosening-off"}),
            (D.CONFIG_LOOSENING,   runner, {"loosening": True}, {"rule": "no-loosening-line"}),
            (D.CONFIG_LOOSENING,   lock, {"loosening": True}, {"rule": "not-loosening-file"}),
            (D.CONFIG_CHANGE,      lock, {}, {"rule": "no-path-rule"}),
            (D.CONFIG_CHANGE,      lock, {"settings": None}, {"rule": "settings-unknown"}),
            (D.OTHER_ROLE_FILE,    lib,  {}, {"rule": "no-owner"}),
            (D.OTHER_ROLE_FILE,    lib,  {"owners": None}, {"rule": "owners-unknown"}),
            (D.HIGH_RISK,          lib,  {}, {"rule": "no-path-rule"}),
        ]
        kw = dict(issue=ISSUE, step="implement", attempt=1, base="a" * 40, head="b" * 40)
        for kind, path, c, want in cases:
            with self.subTest(kind=kind, path=path, **{k: str(v) for k, v in c.items()}):
                r = D.report(changes, ctx(**c), declared=[
                    {"kind": kind, "what": "w", "why": "y", "evidence": "e", "paths": [path]}], **kw)
                schema.validate(r, "disclosure")
                [e] = r["not_computed"]
                self.assertEqual(e["basis"], want)
                self.assertIn(want["rule"], D.BASIS_RULES[e["reason"]])

    def test_basis_of_the_issue_kinds(self):
        """DC2: fix-without-repro / soft-cost-cap declared with no item — not a bug fix, reproduced, under the soft cap
        (with the numbers), or the fact unknown."""
        kw = dict(issue=ISSUE, step="implement", attempt=1, base="a" * 40, head="b" * 40)
        changes = [fc("lib/a.dart", added=["x"])]
        for kind, c, want in (
                (D.FIX_WITHOUT_REPRO, {"bugfix": False}, {"rule": "not-bugfix"}),
                (D.FIX_WITHOUT_REPRO, {"bugfix": True, "reproduced": True}, {"rule": "reproduced"}),
                (D.FIX_WITHOUT_REPRO, {"bugfix": None}, {"rule": "fact-unknown"}),
                (D.SOFT_COST_CAP, {}, {"rule": "under-soft-cap", "spent": 1.0, "soft": 18.44}),
                (D.SOFT_COST_CAP, {"cost": None}, {"rule": "fact-unknown"})):
            with self.subTest(kind=kind, **{k: str(v) for k, v in c.items()}):
                r = D.report(changes, ctx(**c), declared=[{"kind": kind, "what": "w", "why": "y", "evidence": "e"}],
                             **kw)
                schema.validate(r, "disclosure")
                self.assertEqual([e["basis"] for e in r["not_computed"]], [want])
                self.assertIn(want["rule"], D.BASIS_RULES[r["not_computed"][0]["reason"]])

    def test_basis_rules_match_the_schemas(self):
        """DC2: schemas/disclosure and leader-input offer the same basis rules as BASIS_RULES (one not_computed
        entry each)."""
        rules = set(D.BASIS_RULES[D.NOT_FOUND_BY_ENGINE]) | set(D.BASIS_RULES[D.NO_RULE])

        def enums(n):
            if isinstance(n, dict):
                props = n.get("properties")
                if isinstance(props, dict) and "basis" in props and "reason" in props:
                    yield props["basis"]["properties"]["rule"]["enum"]
                for v in n.values():
                    yield from enums(v)
            elif isinstance(n, list):
                for v in n:
                    yield from enums(v)
        for name in ("disclosure", "leader-input"):
            with self.subTest(schema=name), open(os.path.join(ENGINE, "schemas", name + ".schema.json"),
                                                 encoding="utf-8") as f:
                self.assertEqual([set(e) for e in enums(json.load(f))], [rules])

    def test_without_judged_the_kind_decides(self):
        """cross_check with no `judged`: by the kind alone (ENGINE_SCOPE)."""
        _, _, nc = D.cross_check([{"kind": D.ASSERTION_DECREASE, "paths": ["lib/a.dart"]},
                                  {"kind": D.CONFIG_CHANGE, "paths": ["lib/a.dart"]}], [], {"lib/a.dart"})
        self.assertEqual([(r["kind"], r["reason"]) for r in nc],
                         [(D.ASSERTION_DECREASE, D.NOT_FOUND_BY_ENGINE), (D.CONFIG_CHANGE, D.NO_RULE)])

    def test_reason_of_a_dc1_report_and_counts(self):
        """An entry without `reason` (a report DC1 wrote) reads as no-rule and still validates; the counts by reason."""
        self.assertEqual(D.not_computed_reason({"kind": D.CONFIG_CHANGE, "path": "x"}), D.NO_RULE)
        entries = [{"kind": D.CONFIG_CHANGE, "path": "x"}, {"kind": D.TEST_MODIFIED, "path": "t", "reason": D.NO_RULE},
                   {"kind": D.ASSERTION_DECREASE, "path": "t", "reason": D.NOT_FOUND_BY_ENGINE}]
        self.assertEqual(D.not_computed_counts(entries), {D.NO_RULE: 2, D.NOT_FOUND_BY_ENGINE: 1})
        self.assertEqual(list(D.not_computed_counts(entries[2:])), [D.NOT_FOUND_BY_ENGINE])
        self.assertEqual(D.not_computed_counts(()), {})
        kw = dict(issue=ISSUE, step="implement", attempt=2, base="a" * 40, head="b" * 40)
        r = D.report([fc("pnpm-lock.yaml", added=["b"])], ctx(), declared=[
            {"kind": D.CONFIG_CHANGE, "what": "w", "why": "y", "evidence": "e", "paths": ["pnpm-lock.yaml"]}], **kw)
        old = dict(r, not_computed=[{"kind": D.CONFIG_CHANGE, "path": "pnpm-lock.yaml"}])
        schema.validate(old, "disclosure")
        with self.assertRaises(Exception):
            schema.validate(dict(r, not_computed=[dict(r["not_computed"][0], reason="other")]), "disclosure")

    def test_disclosure_check_line(self):
        """The disclosure-check run's line names the count only when there is one (the line of before otherwise)."""
        from gxengine.steps import disclosure_check as DCK
        row = {"step": "implement", "attempt": 2, "status": "ok", "head": "b" * 40, "files": 7, "items": 3,
               "counts": {D.CONFIG_CHANGE: 1}, "undeclared": 0, "declared": 3, "not_found": 0, "unknown": 0}
        self.assertNotIn("beyond the engine's rules", DCK._line(row))
        self.assertIn("declared but not found 0, declared beyond the engine's rules 1, not judged 0",
                      DCK._line(dict(row, not_computed=1)))
        both = dict(row, not_computed=3, not_computed_reasons={D.NO_RULE: 1, D.NOT_FOUND_BY_ENGINE: 2})
        self.assertIn("declared but not found 0, declared beyond the engine's rules 1, declared but the engine "
                      "computed none 2, not judged 0", DCK._line(both))
        self.assertNotIn("beyond the engine's rules",
                         DCK._line(dict(row, not_computed=2, not_computed_reasons={D.NOT_FOUND_BY_ENGINE: 2})))

    def test_disclosure_check_row(self):
        """DC1b: the row counts not_computed by reason (a DC1 entry: no-rule); without one, no such keys."""
        from gxengine.steps import disclosure_check as DCK
        kw = dict(issue=ISSUE, step="implement", attempt=2, base="a" * 40, head="b" * 40)
        t = "test/a_test.dart"
        rep = D.report([fc("pnpm-lock.yaml", added=["b"]), fc(t, added=["expect(a, 2);"], removed=["expect(a, 1);"])],
                       ctx(), declared=[
                           {"kind": D.CONFIG_CHANGE, "what": "w", "why": "y", "evidence": "e", "paths": ["pnpm-lock.yaml"]},
                           {"kind": D.ASSERTION_DECREASE, "what": "w", "why": "y", "evidence": "e", "paths": [t]}], **kw)

        class Inp:
            def attempts(self, step_id):
                return [2]

            def read_record(self, *a):
                return self.rep
        inp = Inp()
        for r, want in ((rep, {D.NO_RULE: 1, D.NOT_FOUND_BY_ENGINE: 1}),
                        (dict(rep, not_computed=[{"kind": D.CONFIG_CHANGE, "path": "pnpm-lock.yaml"}]), {D.NO_RULE: 1})):
            inp.rep = r
            row = DCK._row(inp, "implement")
            self.assertEqual((row["not_computed"], row["not_computed_reasons"]), (sum(want.values()), want))
        inp.rep = D.report([fc("lib/a.dart", added=["x"])], ctx(), **kw)
        self.assertNotIn("not_computed_reasons", DCK._row(inp, "implement"))


class Exceptions(unittest.TestCase):
    """results.exceptions — what a work result declared, read for the record (D2), never judged."""

    E = {"kind": "test-modified", "what": "w", "why": "y", "evidence": "e", "paths": ["test/a_test.dart"]}

    def test_read(self):
        from gxengine import results
        self.assertEqual(results.exceptions({"exceptions": [self.E]}), [self.E])
        for none in (None, [], {}, {"exceptions": None}, {"exceptions": "x"}, {"exceptions": []}):
            self.assertEqual(results.exceptions(none), [])

    def test_bad_entries_are_skipped(self):
        from gxengine import results
        bad = [dict(self.E, kind="nonsense"), dict(self.E, why=None), dict(self.E, paths="a"), dict(self.E, paths=[1]),
               {k: v for k, v in self.E.items() if k != "evidence"}, "junk"]
        self.assertEqual(results.exceptions({"exceptions": bad + [self.E]}), [self.E])

    def test_clipped(self):
        from gxengine import results
        long = dict(self.E, what="x" * 5000, paths=["p"] * 80 + [""])
        got = results.exceptions({"exceptions": [long] * 70})
        self.assertEqual(len(got), results.EXCEPTIONS_MAX)
        self.assertEqual((len(got[0]["what"]), len(got[0]["paths"])),
                         (results.EXCEPTION_TEXT_MAX, results.EXCEPTION_PATHS_MAX))


class SwitchKinds(unittest.TestCase):
    """1.2.0 A2: the kinds each ③ rule switch is about, the undeclared items of them (R) and what the step is told."""

    def test_the_four_switches_and_their_kinds(self):
        from gxengine import features
        self.assertEqual(set(D.SWITCH_KINDS),
                         {n for n, s in features.KNOWN.items() if s.get("requires") == ("disclosure",)}
                         - {"role-text-v2"}         # 1.2.0 W0: an instruction edition, no rule switch — no kinds
                         | {"delete-orphan-goldens"})  # 1.5.0: needs allow-test-change too
        every = [k for ks in D.SWITCH_KINDS.values() for k in ks]
        self.assertEqual(len(every), len(set(every)), "a kind belongs to one switch")
        for k in every:
            self.assertIn(k, D.KINDS)
            self.assertIn(k, D.DECLARABLE, "a role can declare what R sends it back for")
        self.assertEqual(set(D.KINDS) - set(every), {D.TEST_EXTENDED, D.VERIFICATION_CHANGE, D.RULE_DOC,
                                                     D.EXCEPTION_COMMENT, D.IRREVERSIBLE, D.SOFT_COST_CAP})
        self.assertEqual(D.RETURNS_MAX, 1)

    def report(self):
        items = [{"kind": D.TEST_MODIFIED, "path": "test/a_test.dart", "status": D.UNDECLARED},
                 {"kind": D.TEST_MODIFIED, "path": "test/b_test.dart", "status": D.DECLARED},
                 {"kind": D.GOLDEN_CHANGE, "path": "g/new.png", "from": "g/old.png", "status": D.UNDECLARED},
                 {"kind": D.EXCEPTION_COMMENT, "path": "lib/a.dart", "status": D.UNDECLARED},
                 {"kind": D.TEST_EXTENDED, "path": "test/c_test.dart", "status": D.EXEMPT},
                 {"kind": D.FIX_WITHOUT_REPRO, "path": None, "status": D.UNDECLARED}]
        return {"status": "ok", "items": items}

    def test_undeclared_of(self):
        rep = self.report()
        self.assertEqual(D.undeclared_of(rep, D.SWITCH_KINDS["allow-test-change"]),
                         [{"kind": D.TEST_MODIFIED, "path": "test/a_test.dart"}])
        self.assertEqual(D.undeclared_of(rep, D.SWITCH_KINDS["allow-config-change"] + D.SWITCH_KINDS["risk-to-leader"]),
                         [{"kind": D.GOLDEN_CHANGE, "path": "g/new.png", "from": "g/old.png"},
                          {"kind": D.FIX_WITHOUT_REPRO, "path": None}])
        self.assertEqual(D.undeclared_of(rep, ()), [])
        self.assertEqual(D.undeclared_of(rep, (D.TEST_EXTENDED,)), [], "exempt is never undeclared")
        for bad in (None, {"status": "failed", "error": "x"}, {"status": "ok"}):
            self.assertEqual(D.undeclared_of(bad, D.KINDS), [], bad)

    def test_an_allowed_path_counts_as_declared(self):
        """1.2.0 A3: `granted` (testchange.allowed) — an allow-test-change item on such a path (or from it) is declared;
        another kind on that path, and another path, are not; no `granted` = A2's answer."""
        rep = self.report()
        rep["items"].append({"kind": D.ASSERTION_DECREASE, "path": "test/m_test.dart", "from": "test/a_test.dart",
                             "status": D.UNDECLARED})
        rep["items"].append({"kind": D.OTHER_ROLE_FILE, "path": "test/a_test.dart", "status": D.UNDECLARED})
        kinds = D.SWITCH_KINDS["allow-test-change"] + D.SWITCH_KINDS["allow-foreign-file"]
        self.assertEqual(D.undeclared_of(rep, kinds, granted=["test/a_test.dart"]),
                         [{"kind": D.OTHER_ROLE_FILE, "path": "test/a_test.dart"}])
        self.assertEqual(D.undeclared_of(rep, kinds, granted=["test/z_test.dart"]), D.undeclared_of(rep, kinds))
        self.assertEqual(len(D.undeclared_of(rep, kinds)), 3)

    def test_return_errors(self):
        got = D.return_errors([{"kind": D.TEST_MODIFIED, "path": "test/a_test.dart"},
                               {"kind": D.GOLDEN_CHANGE, "path": "g/new.png", "from": "g/old.png"},
                               {"kind": D.FIX_WITHOUT_REPRO, "path": None}])
        self.assertEqual(got, [
            "undeclared exception: test-modified `test/a_test.dart` — the branch carries it and `exceptions` does not "
            "name it",
            "undeclared exception: golden-change `g/new.png` (from `g/old.png`) — the branch carries it and "
            "`exceptions` does not name it",
            "undeclared exception: fix-without-repro — the branch carries it and `exceptions` does not name it",
            "revert each one, or declare it in `exceptions` (kind, what, why, evidence, paths) — the engine sends the "
            "step back for this once; what is still undeclared after that, the done-gate leader judges"])
        many = D.return_errors([{"kind": D.TEST_MODIFIED, "path": f"t/{i}.dart"} for i in range(D.RETURN_LINES_MAX + 3)])
        self.assertEqual(len(many), D.RETURN_LINES_MAX + 2)
        self.assertEqual(many[-2], "… and 3 more undeclared item(s) of the same kinds")


class Report(unittest.TestCase):
    def test_report(self):
        r = D.report([fc("lib/a.dart", added=["// TODO"]), fc("lib/b.dart", added=["// HACK"])],
                     ctx(attempt_paths={"lib/a.dart"}), issue=ISSUE, step="implement", attempt=2,
                     base="a" * 40, head="b" * 40)
        self.assertEqual((r["status"], r["files"], r["undeclared"], r["counts"], r["truncated"]),
                         ("ok", 2, 2, {D.EXCEPTION_COMMENT: 2}, False))
        self.assertEqual([i["in_attempt"] for i in r["items"]], [True, False])

    def test_items_name_their_paths_as_the_declaration_does(self):
        """jli #269: a reader of disclosure.json looked for `paths` (the declaration's word) and found none — every item
        names its paths there too: path, then a rename's source; none for a kind that is not a path."""
        r = D.report([fc("test/b_test.dart", "renamed", src="test/a_test.dart"), fc("lib/a.dart", added=["// TODO"])],
                     ctx(bugfix=True, reproduced=False), issue=ISSUE, step="implement", attempt=1,
                     base="a" * 40, head="b" * 40)
        self.assertEqual([(i["kind"], i["paths"]) for i in r["items"]],
                         [(D.FIX_WITHOUT_REPRO, []), (D.TEST_MODIFIED, ["test/b_test.dart", "test/a_test.dart"]),
                          (D.EXCEPTION_COMMENT, ["lib/a.dart"])])
        schema.validate(r, "disclosure")
        old = dict(r, items=[{k: v for k, v in i.items() if k != "paths"} for i in r["items"]])
        schema.validate(old, "disclosure")                                     # a report written before it
        self.assertEqual([D.item_paths(i) for i in old["items"]], [i["paths"] for i in r["items"]])

    def test_items_capped(self):
        many = [fc(f"lib/f{i:04d}.dart", added=["// TODO"]) for i in range(D.ITEMS_MAX + 5)]
        r = D.report(many, ctx(), issue=1, step="s", attempt=1, base="a" * 40, head="b" * 40)
        self.assertEqual((len(r["items"]), r["truncated"], r["undeclared"]), (D.ITEMS_MAX, True, D.ITEMS_MAX + 5))

    def test_failed(self):
        r = D.failed(issue=1, step="s", attempt=1, error=RuntimeError("x" * 900))
        self.assertEqual((r["status"], len(r["error"])), ("failed", D.ERROR_CHARS))


class Record(unittest.TestCase):
    """store.write_disclosure: schemas/disclosure, this attempt's ids, runs/<step>/<attempt>/disclosure.json."""

    def setUp(self):
        tmp = os.path.realpath(tempfile.mkdtemp(prefix="gx-disclosure-"))
        self.addCleanup(shutil.rmtree, tmp, True)
        self.ep = pathsmod.EnginePaths(os.path.join(tmp, "home"), "acme/app", 42)

    def report(self, changes, **kw):
        return D.report(changes, ctx(**kw), issue=42, step="implement", attempt=1, base="a" * 40, head="b" * 40)

    def test_every_matrix_kind_is_schema_valid(self):
        r = self.report([fc("test/a_test.dart", "deleted", removed=["expect(a);"]),
                         fc("test/b_test.dart", removed=["expect(a);"], added=["test('x', () {}, skip: true);"]),
                         fc("test/c_test.dart", "renamed", src="test/old_test.dart"),
                         D.FileChange("test/x/goldens/a.png", "added", None, None, None),
                         D.FileChange("test/x/goldens/b.png", "deleted", None, None, None),       # 1.5.0
                         fc(".github/workflows/ci.yml"), fc("dart_test.yaml"), fc("CLAUDE.md", added=["TODO"]),
                         fc("lib/a.dart", added=["// TODO"]), fc("lib/controller/iap_controller.dart"),
                         fc("bin/release_app.dart"), fc("test/bin/x_safety_net_test.dart"),
                         fc("test/d_test.dart", added=["expect(d);"]),
                         fc("analysis_options.yaml", added=["  exclude:", "    - lib/gen/**"])],
                        bugfix=True, reproduced=False, cost={"spent": 20.0, "soft": 18.44},
                        owners={"test/bin/x_safety_net_test.dart": "safety-net"}, attempt_paths={"lib/a.dart"},
                        extended=True, loosening=True,
                        orphaned={"test/x/goldens/b.png": {"names": ["b.png"], "base_refs": [
                            {"path": "test/a_test.dart", "change": "deleted"}]}})
        self.assertEqual(set(r["counts"]) - {D.VERIFICATION_CHANGE}, set(D.KINDS) - {D.VERIFICATION_CHANGE})
        schema.validate(r, "disclosure")
        store.write_disclosure(self.ep, "implement", 1, r)
        with open(self.ep.attempt_file("implement", 1, store.DISCLOSURE_FILE), encoding="utf-8") as f:
            self.assertEqual(json.load(f), r)

    def test_failed_is_valid_and_bad_ones_refused(self):
        store.write_disclosure(self.ep, "implement", 1, D.failed(issue=42, step="implement", attempt=1, error="x"))
        r = self.report([fc("lib/a.dart", added=["// TODO"])])
        with self.assertRaises(ValueError):
            store.write_disclosure(self.ep, "implement", 2, r)                  # another attempt's ids
        bad = dict(r, items=[dict(r["items"][0], kind="not-a-kind")])
        with self.assertRaises(schema.ValidationError):
            schema.validate(bad, "disclosure")
        with self.assertRaises(schema.ValidationError):
            schema.validate(dict(r, status="failed"), "disclosure")

    def test_schema_kinds_are_the_modules(self):
        self.assertEqual(schema.load_schema("disclosure")["$defs"]["kind"]["enum"], list(D.KINDS))


class Complexity(unittest.TestCase):
    """1.2.0 D5: the report keeps the caller's complexity.row as `complexity`, the summary passes it on; absent, the
    record and the summary of before."""

    def setUp(self):
        self.changes = [fc("lib/a.dart", added=["// TODO"])]
        self.rule = complexity.load_rule()

    def report(self, row=None):
        return D.report(self.changes, ctx(), issue=42, step="implement", attempt=1, base="a" * 40, head="b" * 40,
                        **({"complexity": row} if row is not None else {}))

    def test_absent_is_the_record_of_before(self):
        r = self.report()
        self.assertNotIn("complexity", r)
        self.assertEqual(r, D.report(self.changes, ctx(), issue=42, step="implement", attempt=1, base="a" * 40,
                                     head="b" * 40, complexity=None))
        self.assertNotIn("complexity", D.summary(r))

    def test_kept_valid_and_passed_on(self):
        large = complexity.judge({"prod_added": 100, "deep_lines": 40, "max_depth": 14, "function_len_max": None,
                                  "dup_lines": 0}, "deku-word-app/word_app", self.rule)
        failed = complexity.row("diff --git a/lib/a.dart b/lib/a.dart\n", lambda p: 1 / 0, None, self.rule)
        self.assertEqual(failed["status"], "failed")
        for row in (large, failed):
            with self.subTest(status=row["status"]):
                r = self.report(row)
                self.assertIs(r["complexity"], row)
                schema.validate(r, "disclosure")
                self.assertEqual(D.summary(r)["complexity"], row)
        with self.assertRaises(schema.ValidationError):
            schema.validate(self.report(dict(large, over=["nesting"])), "disclosure")
        with self.assertRaises(schema.ValidationError):
            schema.validate(self.report(dict(large, kind="test-deleted")), "disclosure")

    def test_the_schemas_hold_the_module_s_row(self):
        cdef = schema.load_schema("disclosure")["$defs"]["complexity"]
        ok = cdef["oneOf"][0]["properties"]
        self.assertEqual(ok["over"]["items"]["enum"], list(complexity.METRICS))
        self.assertEqual(ok["metrics"]["required"], list(complexity.METRICS))
        self.assertEqual(ok["kind"]["const"], complexity.KIND)
        lead = schema.load_schema("leader-input")["properties"]["done_gate"]["anyOf"][1]["properties"]
        self.assertEqual(lead["disclosure"]["properties"]["complexity"], cdef, "one shape in both schemas")

    def test_is_test_is_the_items_judgment(self):
        for path, want in (("test/a_test.dart", True), ("lib/a.dart", False), ("../x", False)):
            with self.subTest(path=path):
                self.assertIs(D.is_test(path, ctx()), want)
        self.assertIs(D.is_test("test/a_test.dart"), True)


class Comments(unittest.TestCase):
    """1.3.0 C1: the report keeps the caller's comments.row as `comments`; the summary passes it on only when asked
    (features.code-comments, the caller's); absent, the record and the summary of before."""

    ROW = comments.row("diff --git a/lib/a.dart b/lib/a.dart\n--- a/lib/a.dart\n+++ b/lib/a.dart\n@@ -1,0 +1,2 @@\n"
                       "+// see #12\n+// final x = f();\n")

    def report(self, row=None):
        return D.report([fc("lib/a.dart", added=["// see #12"])], ctx(), issue=42, step="implement", attempt=1,
                        base="a" * 40, head="b" * 40, **({"comments": row} if row is not None else {}))

    def test_absent_is_the_record_of_before(self):
        r = self.report()
        self.assertNotIn("comments", r)
        self.assertNotIn("comments", D.summary(r, comments=True))

    def test_kept_valid_and_passed_on_only_when_asked(self):
        failed = comments.row("", rule={"format": 1})
        self.assertEqual((self.ROW["prod"]["tracking"]["strong"], self.ROW["prod"]["commented_out"]), (1, 1))
        for row in (self.ROW, failed):
            with self.subTest(status=row["status"]):
                r = self.report(row)
                self.assertIs(r["comments"], row)
                schema.validate(r, "disclosure")
                self.assertEqual(D.summary(r, comments=True)["comments"], row)
                self.assertNotIn("comments", D.summary(r))
                self.assertEqual(D.summary(r), D.summary(self.report()), "off: the summary of before")
        with self.assertRaises(schema.ValidationError):
            schema.validate(self.report(dict(self.ROW, kind="complexity-increase")), "disclosure")
        with self.assertRaises(schema.ValidationError):
            schema.validate(self.report(dict(self.ROW, prod=dict(self.ROW["prod"], ratio=2))), "disclosure")

    def test_the_schema_holds_the_module_s_row(self):
        ok = schema.load_schema("disclosure")["$defs"]["comments"]["oneOf"][0]["properties"]
        self.assertEqual(ok["kind"]["const"], comments.KIND)
        self.assertEqual(ok["shown"]["required"], list(comments.SHOWN_KINDS))
        self.assertEqual(ok["shown"]["properties"]["commented_out"]["maxItems"], comments.SHOWN_MAX)
        self.assertEqual(ok["prod"]["required"], list(comments.measure("")["prod"]))
        self.assertEqual(sorted(ok["langs"]["properties"]), sorted(set(comments.COMMENT_LANGS.values())))


class Driver(unittest.TestCase):
    """driver._record_disclosure — a developer attempt's end writes disclosure.json over merge-base..end_head; any
    other step writes nothing; a failure is written as failed; nothing raises; the state is not touched."""

    WORK = NS(id="implement", kind=codes.StepKind.ROLE.value, role_class=codes.RoleClass.WORK.value)

    def setUp(self):
        from tests.helpers.gitrepo import GitRepo
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.repo = GitRepo.create(self._tmp.name, with_remote=False, files={
            "lib/a.dart": "void a() {}\n", "test/a_test.dart": "expect(a, 1);\nexpect(b, 2);\n",
            "test/b_test.dart": "expect(c, 3);\n", "README.md": "x\n"})
        base = self.repo.head()
        self.repo.write("lib/a.dart", "void a() {}\n// TODO: drop after #12\n")
        self.repo.write("test/a_test.dart", "expect(a, 1);\n")
        self.repo.git("rm", "-q", "test/b_test.dart")
        self.repo.write(".github/workflows/ci.yml", "on: push\n")
        self.head = self.repo.commit("work")
        git_dir = os.path.join(self.repo.path, ".git")
        ctx = gitops.GitContext(git_dir, git_dir, self.repo.path, self.repo.path, base, None, None,
                                base_env=self.repo.env)
        self.base = base
        self.env = NS(issue=42, repo="acme/app", ctx=ctx, config=CFG, mode=codes.RunMode.UNATTENDED.value, stage=4,
                      paths=pathsmod.EnginePaths(os.path.join(self._tmp.name, "home"), "acme/app", 42),
                      proc=NS(steps=[NS(id="test-cases", kind="role", outputs=["test/a_test.dart"])]),   # C1: owner() reads it
                      state={"steps": [], "totals": {"cost_usd": 0.0}}, log=mock.Mock())
        self.facts = {"end_head": self.head, "attempt_files": [
            {"path": p, "old_blob": None, "new_blob": None} for p in ("lib/a.dart", "test/a_test.dart")]}

    def written(self, attempt=1):
        with open(self.env.paths.attempt_file("implement", attempt, store.DISCLOSURE_FILE), encoding="utf-8") as f:
            return json.load(f)

    def record(self, step=None, facts=None):
        with mock.patch.object(driver, "_bug_issue", return_value=None), \
                mock.patch.object(driver.resultsmod, "owned_files", return_value={}):
            driver._record_disclosure(self.env, step or self.WORK, 1, self.facts if facts is None else facts)

    def test_a_real_branch(self):
        state = json.dumps(self.env.state)
        self.record()
        r = self.written()
        self.assertEqual((r["status"], r["base"], r["head"], r["files"]), ("ok", self.base, self.head, 4))
        self.assertEqual([(i["kind"], i["path"], i["in_attempt"]) for i in r["items"]], [
            (D.TEST_DELETED, "test/b_test.dart", False),
            (D.ASSERTION_DECREASE, "test/a_test.dart", True),
            (D.TEST_MODIFIED, "test/a_test.dart", True),
            (D.CI_CHANGE, ".github/workflows/ci.yml", False),
            (D.OTHER_ROLE_FILE, "test/a_test.dart", True),
            (D.EXCEPTION_COMMENT, "lib/a.dart", True)])
        self.assertEqual(r["undeclared"], 6)
        self.assertEqual(json.dumps(self.env.state), state)                    # record only
        self.env.log.assert_not_called()

    def declare(self, *exceptions):
        res = {"status": "done", "exceptions": list(exceptions)}
        d = self.env.paths.attempt_dir("implement", 1)
        os.makedirs(d, exist_ok=True)
        with open(os.path.join(d, "result.json"), "w", encoding="utf-8") as f:
            json.dump(res, f)

    def test_switch_on_the_result_s_exceptions_are_declared(self):
        """D2: features.disclosure on — the result's exceptions split the items declared / undeclared, a kind nothing
        computes is kept, a declared path the branch does not have is not_found. Still record only."""
        ci = {"kind": D.CI_CHANGE, "what": "CI runs the new job", "why": "AC 3", "evidence": "AC 3",
              "paths": [".github/workflows/ci.yml"]}
        dev = {"kind": D.DESIGN_DEVIATION, "what": "one table, not two", "why": "the design's join is slow",
               "evidence": "bench in execute-evidence.md", "paths": ["lib/a.dart"]}
        gone = {"kind": D.TEST_DELETED, "what": "w", "why": "y", "evidence": "e", "paths": ["test/zzz_test.dart"]}
        self.declare(ci, dev, gone)
        self.env.config = repoconfig.RepoConfig(dict(CFG.raw, features={"disclosure": True}))
        state = json.dumps(self.env.state)
        self.record()
        r = self.written()
        self.assertEqual([(i["kind"], i["status"]) for i in r["items"]], [
            (D.TEST_DELETED, D.UNDECLARED), (D.ASSERTION_DECREASE, D.UNDECLARED), (D.TEST_MODIFIED, D.UNDECLARED),
            (D.CI_CHANGE, D.DECLARED), (D.OTHER_ROLE_FILE, D.UNDECLARED), (D.EXCEPTION_COMMENT, D.UNDECLARED)])
        self.assertEqual((r["undeclared"], r["declared"], r["not_found"]),
                         (5, [ci, dev, gone], [{"kind": D.TEST_DELETED, "path": "test/zzz_test.dart"}]))
        self.assertEqual(json.dumps(self.env.state), state)
        self.env.log.assert_not_called()
        self.assertTrue(schema.is_valid(r, schema.load_schema("disclosure")))

    def test_switch_off_nothing_is_declared(self):
        self.declare({"kind": D.CI_CHANGE, "what": "w", "why": "y", "evidence": "e",
                      "paths": [".github/workflows/ci.yml"]})
        for cfg in (OFF, repoconfig.RepoConfig(dict(CFG.raw, features={"disclosure": False}))):
            self.env.config = cfg
            self.record()
            r = self.written()
            self.assertEqual((r["undeclared"], r["declared"]), (6, []))
        self.env.config = CFG                                     # 1.2.0 K1: no `features` — on by default
        self.record()
        self.assertEqual(self.written()["undeclared"], 5)
        self.env.config = repoconfig.RepoConfig(dict(CFG.raw, features={"disclosure": True}))
        self.env.stage = 2
        self.record()
        self.assertEqual(self.written()["declared"], [], "stage 1–2 has no exceptions")

    def test_switch_on_a_test_file_only_added_to_is_exempt(self):
        """jli #269: features.disclosure on — a base test file the branch only adds lines to is test-extended, exempt;
        off (or stage 2), test-modified, undeclared, as before."""
        self.repo.write("test/c_test.dart", "expect(e, 5);\n")
        base = self.repo.commit("c")
        self.repo.write("test/c_test.dart", "expect(e, 5);\nexpect(f, 6);\n")
        head = self.repo.commit("extend")
        facts = dict(self.facts, end_head=head)
        with mock.patch.object(driver.gitops, "merge_base", return_value=base):
            for cfg, stage, want in ((OFF, 4, (D.TEST_MODIFIED, D.UNDECLARED, 1)),
                                     (CFG, 4, (D.TEST_EXTENDED, D.EXEMPT, 0)),          # 1.2.0 K1: on by default
                                     (repoconfig.RepoConfig(dict(CFG.raw, features={"disclosure": True})), 2,
                                      (D.TEST_MODIFIED, D.UNDECLARED, 1)),
                                     (repoconfig.RepoConfig(dict(CFG.raw, features={"disclosure": True})), 4,
                                      (D.TEST_EXTENDED, D.EXEMPT, 0))):
                with self.subTest(on=cfg is not OFF, stage=stage):
                    self.env.config, self.env.stage = cfg, stage
                    self.record(facts=facts)
                    r = self.written()
                    self.assertEqual([(i["kind"], i["status"]) for i in r["items"]], [want[:2]])
                    self.assertEqual(r["undeclared"], want[2])

    def test_switch_on_the_complexity_of_the_branch(self):
        """D5: features.disclosure on — `complexity` = complexity.row of the same patch: lib/a.dart's one added
        production line (the test file judged a test), absolute lines for a repository without a baseline, the word_app lines
        for it. Off (or stage 2): no key."""
        self.env.config = repoconfig.RepoConfig(dict(CFG.raw, features={"disclosure": True}))
        self.record()
        cx = self.written()["complexity"]
        self.assertEqual((cx["status"], cx["basis"], cx["prod_added"], cx["large"], cx["over"]),
                         ("ok", "absolute", 1, False, []))
        self.assertEqual(cx["metrics"], {"deep_per_100": 0.0, "max_depth": None, "function_len_max": None,
                                         "dup_lines": 0})                        # the added line is a comment
        self.env.repo = "Deku-Word-App/word_app"
        self.record()
        self.assertEqual(self.written()["complexity"]["basis"], "baseline")
        with mock.patch.object(driver.complexitymod, "measure", side_effect=RuntimeError("boom")):
            self.record()
        r = self.written()
        self.assertEqual((r["status"], r["complexity"]), ("ok", {"kind": "complexity-increase", "status": "failed",
                                                                  "error": "RuntimeError: boom"}))
        self.assertTrue(schema.is_valid(r, schema.load_schema("disclosure")))
        self.env.config, self.env.stage = CFG, 4                  # 1.2.0 K1: no `features` — on by default
        self.record()
        self.assertIn("complexity", self.written())
        for cfg, stage in ((OFF, 4), (repoconfig.RepoConfig(dict(CFG.raw, features={"disclosure": False})), 4),
                           (repoconfig.RepoConfig(dict(CFG.raw, features={"disclosure": True})), 2)):
            self.env.config, self.env.stage = cfg, stage
            self.record()
            self.assertNotIn("complexity", self.written(), (cfg.raw.get("features"), stage))

    def test_switch_on_the_comments_of_the_branch(self):
        """1.3.0 C1: features.disclosure on — `comments` = comments.row of the same patch, whatever
        features.code-comments says: lib/a.dart's added `// TODO: drop after #12` is one implementation comment line,
        a linked TODO (its #12 is no tracking); the test file only lost a line. Off (or stage 2): no key."""
        for cfg in (CFG, repoconfig.RepoConfig(dict(CFG.raw, features={"code-comments": False}))):
            self.env.config, self.env.stage = cfg, 4
            self.record()
            cm = self.written()["comments"]
            self.assertEqual((cm["status"], cm["files"], cm["prod"]["impl"], cm["prod"]["code"]), ("ok", 2, 1, 0))
            self.assertEqual((cm["prod"]["todo"], cm["prod"]["tracking"]), ({"count": 1, "unlinked": 0},
                                                                             {"strong": 0, "weak": 0}))
            self.assertEqual((cm["test"]["code"], cm["test"]["impl"]), (0, 0))      # a line removed only
        with mock.patch.object(driver.commentsmod, "measure", side_effect=RuntimeError("boom")):
            self.record()
        r = self.written()
        self.assertEqual((r["status"], r["comments"]), ("ok", {"kind": "comments", "status": "failed",
                                                                "error": "RuntimeError: boom"}))
        self.assertTrue(schema.is_valid(r, schema.load_schema("disclosure")))
        for cfg, stage in ((OFF, 4), (repoconfig.RepoConfig(dict(CFG.raw, features={"disclosure": False})), 4),
                           (repoconfig.RepoConfig(dict(CFG.raw, features={"disclosure": True})), 2)):
            self.env.config, self.env.stage = cfg, stage
            self.record()
            self.assertNotIn("comments", self.written(), (cfg.raw.get("features"), stage))

    def test_switch_on_without_a_result(self):
        self.env.config = repoconfig.RepoConfig(dict(CFG.raw, features={"disclosure": True}))
        self.record()
        self.assertEqual((self.written()["status"], self.written()["declared"]), ("ok", []))

    def test_only_a_work_step(self):
        for step in (NS(id="review-code", kind=codes.StepKind.ROLE.value, role_class=codes.RoleClass.JUDGE.value),
                     NS(id="tests", kind=codes.StepKind.RUN.value, role_class=None)):
            with self.subTest(step=step.id):
                self.record(step)
                self.assertFalse(os.path.exists(self.env.paths.attempt_file(step.id, 1, store.DISCLOSURE_FILE)))
        driver._record_disclosure(self.env, self.WORK, 1, None)               # no facts: nothing
        self.assertFalse(os.path.exists(self.env.paths.attempt_file("implement", 1, store.DISCLOSURE_FILE)))

    def test_a_failure_is_recorded_as_failed(self):
        with mock.patch.object(driver.gitops, "name_status", side_effect=gitops.GitError("boom")):
            self.record()
        r = self.written()
        self.assertEqual((r["status"], r["error"]), ("failed", "GitError: boom"))

    def test_an_unwritable_report_is_a_warning_never_an_exception(self):
        with mock.patch.object(driver.store, "write_disclosure", side_effect=OSError("disk full")):
            self.record()
        note = self.env.log.call_args.kwargs["note"]
        self.assertEqual(self.env.log.call_args.args[0], codes.LogEvent.WARNING.value)
        self.assertIn("disclosure report not written: OSError: disk full", note)
        self.env.log.side_effect = RuntimeError("log gone")
        with mock.patch.object(driver.store, "write_disclosure", side_effect=OSError("disk full")):
            self.record()                                                       # still no exception

    def test_facts_the_policy_cannot_look_up(self):
        self.assertIsNone(driver._disclosure_owners(self.env, self.WORK, None))
        with mock.patch.object(driver.resultsmod, "owned_files", side_effect=RuntimeError("x")):
            self.assertIsNone(driver._disclosure_owners(self.env, self.WORK, {"a"}))
        with mock.patch.object(driver, "_bug_issue", side_effect=RuntimeError("x")):
            self.assertEqual(driver._disclosure_repro(self.env), (None, None))
        with mock.patch.object(driver, "_bug_issue", return_value=None):
            self.assertEqual(driver._disclosure_repro(self.env), (False, None))
        with mock.patch.object(driver, "_bug_issue", return_value={"evidence": ["label bug"]}):
            self.assertEqual(driver._disclosure_repro(self.env), (True, False))            # no repro-red run
            run = NS(id="repro", kind=codes.StepKind.RUN.value, name="repro")
            self.env.proc.steps = [run]
            with mock.patch.object(driver, "_is_repro_run", return_value=True):
                self.env.state["steps"] = [{"id": "repro", "status": codes.StepStatus.DONE.value}]
                self.assertEqual(driver._disclosure_repro(self.env), (True, True))
                self.env.state["steps"] = [{"id": "repro", "status": codes.StepStatus.PENDING.value}]
                self.assertEqual(driver._disclosure_repro(self.env), (True, None))
        cost = driver._disclosure_cost(self.env)
        self.assertEqual(cost, {"spent": 0.0, "soft": 18.44})
        self.env.mode = "nonsense"
        self.assertIsNone(driver._disclosure_cost(self.env))

    def test_step_once_calls_it_after_the_facts(self):
        import inspect
        src = inspect.getsource(driver.step_once)
        self.assertLess(src.index("_record_facts(env, step_id, attempt, facts, outcome, status)"),
                        src.index("_record_disclosure(env, step, attempt, facts, report)"))


class TestFilesExempt(unittest.TestCase):
    """1.3.0 C2 (jli #278: the done-gate leader judged an undeclared `irreversible` item on
    infra/gas/src/template-manifest-parity.test.ts): with Context.test_files_exempt a test file every matching
    irreversible rule exempts has no item — no high-risk item in its place (the security rule covers it too); a code
    file, an external-side-effect rule, a rename from a code file and a rule naming the test keep the item."""

    GAS = "infra/gas/src/template-manifest-parity.test.ts"

    @classmethod
    def setUpClass(cls):
        with open(os.path.join(FIX, "jli-config.json"), encoding="utf-8") as f:
            raw = json.load(f)
        raw["path_rules"] = raw["path_rules"] + [
            {"kind": "irreversible", "category": "external-side-effect", "globs": ["deploy/**"]},
            {"kind": "irreversible", "category": "human-executed", "globs": ["ops/run.test.ts"]}]
        cls.cfg = repoconfig.RepoConfig(raw)

    def kinds(self, changes, on=True):
        return kinds(changes, settings=self.cfg, issue=278, test_files_exempt=on)

    def test_jli_278(self):
        change = [fc(self.GAS, "added", added=["it('reads', () => {})"])]
        self.assertEqual(self.kinds(change), [])
        self.assertEqual(self.kinds(change, on=False), [(D.IRREVERSIBLE, self.GAS)])
        self.assertEqual(self.kinds(change, on=None), [(D.IRREVERSIBLE, self.GAS)])       # a Context of before

    def test_what_keeps_the_item(self):
        for path, change, src in (("infra/gas/src/handler.ts", "modified", None),
                                  ("deploy/smoke.test.ts", "added", None),
                                  ("ops/run.test.ts", "added", None),
                                  ("infra/gas/src/handler.test.ts", "renamed", "infra/gas/src/handler.ts")):
            with self.subTest(path=path):
                self.assertEqual(self.kinds([fc(path, change, added=["x"], src=src)]), [(D.IRREVERSIBLE, path)])

    def test_a_declaration_on_it_says_why_there_is_no_item(self):
        c = ctx(settings=self.cfg, issue=278, test_files_exempt=True)
        self.assertEqual(D.not_computed_basis(D.IRREVERSIBLE, self.GAS, False, c), {"rule": "test-file-exempt"})
        self.assertEqual(D.not_computed_basis(D.IRREVERSIBLE, "src/x.ts", False, c), {"rule": "no-path-rule"})
        self.assertEqual(D.not_computed_basis(D.IRREVERSIBLE, self.GAS, False, c._replace(test_files_exempt=None)),
                         {"rule": "no-path-rule"})


if __name__ == "__main__":
    unittest.main()
