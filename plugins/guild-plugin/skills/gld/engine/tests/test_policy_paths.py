"""1.2.0 S5 / B1: policy.paths answers what the engine's separate path judgments answered (S5: in the shadow; B1: the
one definition, runner's flaky rule and testchange ask it).

The matrix: real paths of word_app and jli (japanlifeinfo/service) and boundary paths (dot folders, docs/specs/<N>/,
goldens, scripts, settings, test helpers and mocks, generated files, other languages' test names), each against the
two repositories' real path rules (tests/fixtures/policy/*-config.json, copied from their .claude/guild/config.json
without the notes) and against no settings. Every field of classify is compared with the judgment it repeats, called
the way the engine calls it. Rows where today's judgments already disagree with EACH OTHER are listed, not fixed.
"""

import importlib.util
import json
import os
import re
import unittest
from unittest import mock

from gxengine import codes, defaults, globs, leader, repoconfig, runner, testchange
from gxengine.policy import paths as P
from tests import test_testchange as TT
from tests.test_runner_stage3 import CF, ISSUE, Base as _RunnerBase

ENGINE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FIX = os.path.join(ENGINE, "tests", "fixtures", "policy")
GATE = os.path.join(os.path.dirname(ENGINE), "gates", "gate_precommit.py")


def load_gate():
    spec = importlib.util.spec_from_file_location("gx_gate_for_policy_test", GATE)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def config(name):
    with open(os.path.join(FIX, f"{name}-config.json"), encoding="utf-8") as f:
        return repoconfig.RepoConfig(json.load(f))


WORD_APP = [
    "lib/controller/app_review_controller.dart",                                   # production
    "lib/helpers/db_helper.dart",                                                  # risk + irreversible
    "lib/env/env.dart",                                                            # risk (glob)
    "lib/models/word.g.dart",                                                      # generated
    "lib/l10n/app_localizations.dart",                                             # generated
    "test/controller/app_review_controller_test.dart",                             # test-code
    "test/controller/app_review_controller_test.mocks.dart",                       # mock (F16)
    "test/helpers/analytics_helper_test.dart",
    "test/helpers/load_font.dart",                                                 # comparison-config + test
    "test/helpers/fake_clock.dart",                                                # test helper
    "test/bin/fixtures/first_screen_dump.dart",                                    # fixture
    "test/fixtures/hanzi/expected_pinyin.json",
    "test/features/collection_screen/goldens/bookmark_part_screen_bookmark_tab.png",   # golden
    "test/flutter_test_config.dart",                                               # comparison-config
    "test/bin/change_project_settings_safety_net_test.dart",                       # safety-net
    "integration_test/app_test.dart",
    "integration_test/flows/bookmark_flow.dart",
    "dart_test.yaml",                                                              # runner + comparison-config
    "pubspec.yaml", "analysis_options.yaml", "lefthook.yml", ".fvmrc",             # runner settings
    "scripts/check_test_coverage_wiring.sh",                                       # runner script
    "scripts/check_timezone_test_wiring.sh",                                       # script, no rule
    "bin/release_app.dart",                                                        # irreversible
    ".github/workflows/release_android.yml",                                       # ci + irreversible
    ".github/workflows/test.yml",
    ".github/actions/setup/action.yml",
    "android/fastlane/Fastfile",
    "docs/specs/2016/skeleton.md",                                                 # this Issue's specs
    "docs/specs/2016/procedure.yaml",                                              # control file
    "docs/specs/1001/test-cases.md",                                               # another Issue's specs
    ".claude/guild/gates/scripts/test_gate_precommit.py",                          # dot folder, pytest name
    ".claude/skills/crashlytics-triage/test/filter-by-version.test.mjs",
    ".claude/skills/crashlytics-triage/test/helpers/fakeGh.mjs",
    ".claude/agents/tester.md",
    "CLAUDE.md", "packages/a/AGENTS.md",
]
JLI = [
    "apps/field-editor/src/components/__tests__/DraggableField.test.tsx",
    "apps/field-editor/src/hooks/useAuth.ts",                                      # risk
    "apps/field-editor/src/App.tsx",
    "apps/visa-home/e2e/brand.spec.ts",
    "apps/visa-home/e2e/assert-e2e-dist.ts",                                       # e2e helper
    "apps/visa-home/e2e/fixtures/detail-baseline.json",                            # golden
    "apps/visa-home/e2e-baseline/capture-detail-baseline.test.ts",
    "apps/visa-home/e2e-baseline/capture-detail-baseline.ts",
    "apps/visa-home/src/utils/form-submit/submit.ts",
    "apps/visa-home/src/lib/x.safety-net.test.ts",                                 # safety-net
    "apps/visa-home/playwright.config.ts", "apps/visa-home/vitest.config.ts",
    "infra/gas/src/bootstrap.ts", "infra/gas/src/bootstrap.test.ts",               # risk + irreversible + test
    "infra/gas/appsscript.json",
    "packages/lib/src/__mocks__/fetch.ts",
    "packages/lib/src/test-utils.ts",
    "package.json", "apps/visa-home/package.json", "pnpm-workspace.yaml", "turbo.json", ".nvmrc",
    "docs/specs/283/analysis.md",
    ".github/workflows/ci.yml",
]
BOUNDARY = [
    "Test/FooTests.cs", "src/FooTests.cs", "src/footests.cs", "src/Foo_TEST.go", "src/foo_test.go",
    "Tests/a.swift", "tests/test_.py", "pkg/test_.py", "pkg/test_x.py", "pkg/Test_x.py", "pkg/test_x.pyc",
    "spec/models/user_spec.rb", "cypress/e2e/a.cy.ts", "src/contest.ts", "src/latest.dart",
    ".github/dependabot.yml", ".env.example", "a/.hidden/test/x.ts", "README.md", "docs/guide.md",
]
SAMPLES = sorted(set(WORD_APP + JLI + BOUNDARY))
SETTINGS = (("word_app", 2016), ("jli", 283), (None, 7))


class Matrix(unittest.TestCase):
    """classify == today's judgments, field by field (paths × settings)."""

    @classmethod
    def setUpClass(cls):
        cls.gate = load_gate()
        cls.cfgs = {name: (config(name) if name else None) for name, _ in SETTINGS}
        cls.rows = 0

    def each(self):
        for name, issue in SETTINGS:
            cfg = self.cfgs[name]
            for p in SAMPLES:
                with self.subTest(settings=name, path=p):
                    yield cfg, issue, p, P.classify(p, cfg, issue=issue)

    def test_the_copies_are_the_sources(self):
        self.assertEqual((P.GATE_TEST_PATH_RE.pattern, P.GATE_TEST_PATH_RE.flags),
                         (self.gate.TEST_PATH_RE.pattern, self.gate.TEST_PATH_RE.flags))

    def test_the_name_rule_is_runners_old_one(self):
        """1.2.0 B1: runner.TEST_FILE_RE moved into policy.paths — the same pattern and flags it had (no case fold)."""
        self.assertEqual(P.NAME_TEST_RE.pattern,
                         r"(^|/)(test|tests|__tests__|spec|e2e|cypress|integration_test)/|_test\.|\.test\.|"
                         r"\.spec\.|\.cy\.|(^|/)test_[^/]*\.py$|[A-Za-z0-9]Tests?\.(cs|swift|java|kt)$")
        self.assertEqual(P.NAME_TEST_RE.flags, re.compile("").flags)
        self.assertFalse(hasattr(runner, "TEST_FILE_RE"))

    def test_matrix(self):
        n = 0
        for cfg, issue, p, c in self.each():
            n += 1
            # the commit gate (no visual.tests globs); the name rule is policy's own since B1
            self.assertEqual(c.gate_test, self.gate.is_test_path(p))
            # every path rule kind, as RepoConfig.matches answers
            for kind in codes.PathRuleKind.values():
                self.assertEqual(c.has(kind), bool(cfg.matches(kind, p)) if cfg else False, kind)
            self.assertEqual(c.category, cfg.verification_category(p) if cfg else None)
            # runner.PATH_KINDS: the globs that bound each command (_kind_globs + _matches)
            for command, kind in runner.PATH_KINDS.items():
                try:
                    want = runner._matches(runner._kind_globs(cfg, command, None), p) if cfg else False
                except runner.RunnerError:          # no rule of that kind: the command refuses, nothing is inside
                    want = False
                self.assertEqual(c.has(kind), want, command)
            # runner.frozen_violations: covered by a verification rule (one rule's globs at a time)
            if cfg:
                rules = [r["globs"] for r in cfg.path_rules(codes.PathRuleKind.VERIFICATION.value)]
                self.assertEqual(c.verification, any(runner._matches(g, p) for g in rules))
            # testchange.apply: `moved` asks the category, the other bases ask any verification rule
            self.assertEqual(c.base_test, bool(cfg) and cfg.verification_category(p) == "test")
            self.assertEqual(c.verification, bool(cfg) and bool(cfg.matches("verification", p)))
            # control files (§7.6) and this Issue's specs folder (runner.production_violations)
            self.assertEqual(c.control, globs.is_control_file(p, issue))
            self.assertEqual(c.specs, p.startswith(f"docs/specs/{issue}/"))
        self.assertEqual(n, len(SAMPLES) * len(SETTINGS))
        self.assertGreaterEqual(len(SAMPLES), 80)

    def test_without_an_issue(self):
        c = P.classify("docs/specs/2016/procedure.yaml")
        self.assertEqual((c.control, c.specs, c.rules, c.category), (None, None, frozenset(), None))

    def test_a_path_globs_cannot_read_raises_as_repoconfig_does(self):
        cfg = self.cfgs["word_app"]
        for bad in ("test/", "/abs/x_test.dart"):
            with self.assertRaises(ValueError):
                cfg.matches("verification", bad)
            with self.assertRaises(ValueError):
                P.classify(bad, cfg)


class SourcesDisagree(unittest.TestCase):
    """Today's judgments that already answer differently for the same path. classify keeps each answer in its own
    field; these rows are the list for ③-b (one definition), not something S5 changes."""

    def test_gate_and_runner_names(self):
        rows = sorted(p for p in SAMPLES if bool(P.GATE_TEST_PATH_RE.search(p)) != bool(P.NAME_TEST_RE.search(p)))
        # the gate folds case, the runner does not; the gate's pytest name needs one character after test_
        self.assertEqual(rows, ["Tests/a.swift", "pkg/Test_x.py", "pkg/test_.py", "src/Foo_TEST.go",
                                "src/footests.cs"])

    def test_names_and_settings(self):
        """The name rules vs the repository's test rules (verification category test / test-code) — F16's shape."""
        out = {}
        for name, _ in SETTINGS[:2]:
            cfg = config(name)
            for p in (WORD_APP if name == "word_app" else JLI):
                c = P.classify(p, cfg)
                settings_test = c.category == "test" or c.has("test-code")
                if c.gate_test != settings_test:
                    out.setdefault(name, []).append((p, c.gate_test, c.category, c.has("test-code")))
        self.assertEqual(out, {
            "word_app": [
                ("test/helpers/load_font.dart", True, "comparison-config", False),
                ("test/features/collection_screen/goldens/bookmark_part_screen_bookmark_tab.png", True, "golden",
                 False),
                ("test/flutter_test_config.dart", True, "comparison-config", False),
                ("dart_test.yaml", True, "comparison-config", False),           # the gate: `_test.` in the name
                (".claude/skills/crashlytics-triage/test/helpers/fakeGh.mjs", True, None, False),
            ],
            "jli": [("apps/visa-home/e2e/fixtures/detail-baseline.json", True, "golden", False)],
        })

    def test_verification_test_and_test_code(self):
        """A verification `test` file the `test-code` rule (repro-red's scope) does not hold — F16 (mocks, helpers,
        fixtures) — and the reverse."""
        out = {}
        for name, _ in SETTINGS[:2]:
            cfg = config(name)
            for p in (WORD_APP if name == "word_app" else JLI):
                c = P.classify(p, cfg)
                if (c.category == "test") != c.has("test-code"):
                    out.setdefault(name, []).append(p)
        self.assertEqual(out, {"word_app": [
            "test/controller/app_review_controller_test.mocks.dart", "test/helpers/fake_clock.dart",
            "test/bin/fixtures/first_screen_dump.dart", "test/fixtures/hanzi/expected_pinyin.json",
            ".claude/guild/gates/scripts/test_gate_precommit.py",
            ".claude/skills/crashlytics-triage/test/filter-by-version.test.mjs"]})


class RuleDoc(unittest.TestCase):
    """1.2.0 D1: rule_doc = a control file other than the Issue's procedure.yaml, or a REPO_FACTS_RULE_DOCS path."""

    def test_rows(self):
        rows = {"CLAUDE.md": True, "lib/CLAUDE.md": True, "AGENTS.md": True, "pkg/CLAUDE.local.md": True,
                ".claude/agents/developer.md": True, ".claude/guild/roles/qa.md": True,
                ".claude/settings.json": True, "app/.claude/x.md": True,
                "docs/standards/flutter.md": True, "docs/standards/sub/x.md": True,
                f"docs/specs/{ISSUE}/procedure.yaml": False, f"docs/specs/{ISSUE}/analysis.md": False,
                "docs/specs/7/procedure.yaml": False,        # another Issue's: not a control file of this Issue
                "docs/standards.md": False, "docs/standardsx/a.md": False, "README.md": False,
                "lib/claude_md.dart": False, "test/a_test.dart": False}
        for path, want in rows.items():
            with self.subTest(path=path):
                self.assertIs(P.classify(path, None, issue=ISSUE).rule_doc, want)
        self.assertTrue(P.classify(f"docs/specs/{ISSUE}/procedure.yaml", None, issue=ISSUE).control)   # left out

    def test_made_of_the_two_lists(self):
        for d in defaults.REPO_FACTS_RULE_DOCS:
            p = d + "x.md" if d.endswith("/") else d
            with self.subTest(path=p):
                self.assertTrue(P.classify(p, None, issue=ISSUE).rule_doc)

    def test_without_an_issue_none(self):
        self.assertIsNone(P.classify("CLAUDE.md").rule_doc)


class L10n(unittest.TestCase):
    """1.5.10 C1: l10n(path) — a translation file: a translation format anywhere, a data file in a translations folder,
    a data file named by a locale right in an assets folder. The one definition (policy.reviewdiff's diet keeps them)."""

    def test_rows(self):
        rows = {
            # a translation format, anywhere
            "lib/l10n/app_en.arb": True, "assets/app_ko.arb": True, "locale/de/LC_MESSAGES/django.po": True,
            "po/messages.pot": True, "ios/Runner/en.lproj/Localizable.strings": True,
            "ios/Localizable.stringsdict": True, "ios/Localizable.xcstrings": True, "src/Resources/App.resx": True,
            "app/messages.xlf": True, "web/l/en.xliff": True, "locales/en-US/main.ftl": True,
            # a data file in a translations folder
            "assets/translations/en.json": True, "assets/translations/langs.csv": True,
            "src/assets/i18n/ja.json": True, "assets/flutter_i18n/en.yaml": True, "public/locales/en/common.json": True,
            "assets/lang/ko.yml": True, "assets/langs/en-US.json": True, "resources/lang/en/auth.php": False,
            "assets/l10n/intl_en.json": True, "app/src/main/res/values-ja/strings.xml": False,
            "config/locale/en.toml": True, "Assets/Translations/EN.JSON": True,
            # a data file named by a locale
            "assets/ko.json": True, "assets/en-US.json": True, "assets/zh_Hant.json": True, "assets/pt-br.yaml": True,
            "app/assets/es-419.json": True, "assets/maps/us.json": False, "assets/lottie/ok.json": False,
            # none
            "assets/translations/flags/en.png": False, "assets/i18n/loader.js": False, "lib/l10n/l10n.dart": False,
            "lib/generated/intl/messages_en.dart": False, "assets/data/words.json": False, "assets/app.json": False,
            "assets/test.db": False, "assets/en.png": False, "assets/index-BAeUX663.js": False, "package.json": False,
            "src/i18n.ts": False, "assets/translationsx/words.json": False, "assets/eng.json": False,
            "assets/EN.json": False, ".github/workflows/ci.yml": False, "src/db.json": False, "web/ko.json": False,
            "": False, None: False,
        }
        for path, want in rows.items():
            with self.subTest(path=path):
                self.assertIs(P.l10n(path), want)


class Plain(unittest.TestCase):
    PATHS =["test/a_test.dart", "", "/abs/a.dart", "a/../b.dart", "./a.dart", "a//b.dart", "a/", "a*b.dart",
             "a?.dart", "a[1].dart", "a{b}.dart", "a\\b.dart", "a\x7fb.dart", "a\tb.dart", "src/a b.ts"]

    def test_plain_is_testchange(self):
        for p in self.PATHS:
            with self.subTest(path=p):
                old = testchange._path_problem(p)
                new = P.plain(p)
                self.assertEqual(new is None, old is None)
                if old is not None:
                    self.assertEqual(old, "--allow-test-change" + (": " if not p else " ") + new)

    def test_other_plain_rules_disagree(self):
        """leader._test_change_rules and the gate's GLD_ALLOWED_TEST_CHANGES reader check other rules (render's
        RenderInput check is a third: it also refuses `{` and `[`, and lets DEL through)."""
        gate = load_gate()

        def leader_ok(p):
            ans = {"answer": codes.LeaderAnswer.RERUN.value,
                   "allow_test_changes": [{"path": p, "basis": codes.TestChangeBasis.MOVED.value, "ac": None,
                                           "reason": "r"}]}
            return not any(f"{p!r}: one plain" in m for _, m in leader._test_change_rules(ans))

        def gate_ok(p):
            gate._BASE_INFO.clear()
            with mock.patch.dict(os.environ, {gate.ALLOWANCE_ENV: json.dumps([p])}):
                return gate.engine_allowance() == {p}

        leader_diff = sorted(p for p in self.PATHS if leader_ok(p) != (P.plain(p) is None))
        gate_diff = sorted(p for p in self.PATHS if gate_ok(p) != (P.plain(p) is None))
        self.assertEqual(leader_diff, ["a\x7fb.dart"])
        self.assertEqual(gate_diff, sorted(["a/../b.dart", "./a.dart", "a//b.dart", "a/", "a*b.dart", "a?.dart",
                                            "a\\b.dart", "a\x7fb.dart", "a\tb.dart"]))


class NoShadow(unittest.TestCase):
    """1.2.0 B1: classify is the one definition — the S5 shadow (shadow / shadow_each / listen, the driver's listener,
    the policy-mismatch log event) is gone with nothing left to compare."""

    def test_gone(self):
        from gxengine import driver
        for name in ("shadow", "shadow_each", "listen", "unlisten", "FIELDS"):
            self.assertFalse(hasattr(P, name), name)
        self.assertFalse(hasattr(driver, "_policy_mismatch_listener"))
        self.assertNotIn("policy-mismatch", codes.LogEvent.values())
        with open(os.path.join(ENGINE, "schemas", "log-line.schema.json"), encoding="utf-8") as f:
            self.assertNotIn("policy-mismatch", f.read())


def answering(**fields):
    """classify replaced by one fixed answer (every path) — to see which sites classify decides (B1) and which the
    repository rules decide themselves."""
    base = dict(gate_test=False, name_test=False, rules=frozenset(), category=None, control=False, specs=False)
    base.update(fields)
    return mock.patch.object(P, "classify", side_effect=lambda path, ctx=None, issue=None: P.PathClass(path, **base))


class RunnerSites(_RunnerBase):
    """runner's four S5 sites: the flaky rule's "test file" is classify's (B1); evidence scope, frozen and the specs
    folder are bound by the repository rules / the step's globs / the Issue's folder — classify answering otherwise
    changes nothing there."""

    def test_evidence_scope(self):
        self.put_files({"test/a_test.sh": "true\n", "test/helper.sh": "true\n"})
        r = self.run_s3("repro-red", ["test/a_test.sh", "test/helper.sh"])
        self.assertEqual((r.outcome["detail"], r.run["evidence"]["scope"]["outside"]),
                         (CF.REPRO_SCOPE.value, ["test/helper.sh"]))
        with answering(rules=frozenset({"test-code"})):
            r2 = self.run_s3("repro-red", ["test/a_test.sh", "test/helper.sh"], attempt=2)
        self.assertEqual((r2.outcome, r2.run["evidence"]["scope"]), (r.outcome, r.run["evidence"]["scope"]))

    def test_frozen(self):
        self.repo.write("test/old_test.sh", "true\n")
        self.repo.write("lib/a.txt", "a\n")
        self.base = self.ctx.base_sha = self.repo.commit("more base")
        self.repo.git("reset", "-q", "--hard", self.base, cwd=self.wt)
        head = self.put_files({"test/old_test.sh": "weaker\n", "lib/a.txt": "b\n", "src/a.txt": "x\n"})
        cfg = self.config()
        want = runner.frozen_violations(self.ctx, cfg, head)
        self.assertEqual([v["path"] for v in want], ["test/old_test.sh"])
        with answering():
            self.assertEqual(runner.frozen_violations(self.ctx, cfg, head), want)

    def test_production_specs(self):
        head = self.put_files({f"docs/specs/{ISSUE}/a.md": "x\n", "docs/specs/7/b.md": "y\n", "src/a.txt": "z\n"})
        want = runner.production_violations(self.ctx, ISSUE, head, ["test/**/*_net_test.sh"])
        self.assertEqual([v["path"] for v in want], ["docs/specs/7/b.md", "src/a.txt"])
        with answering(specs=True):
            self.assertEqual(runner.production_violations(self.ctx, ISSUE, head, ["test/**/*_net_test.sh"]), want)

    def test_issue_tests(self):
        head = self.put_files({"test/a_test.sh": "x\n", "src/b_test.go": "y\n", "src/a.txt": "z\n"})
        log = os.path.join(self.wt, "..", "run.log")
        with open(log, "w", encoding="utf-8") as f:
            f.write("FAILED: test/a_test.sh\n")
        cfg = self.config()
        want = runner._issue_tests_named(self.ctx, cfg, head, log)
        self.assertEqual(want, (["src/b_test.go", "test/a_test.sh"], ["test/a_test.sh"]))
        # 1.2.0 B1: classify decides — answering "no test" leaves the Issue with no test file
        with answering():
            self.assertEqual(runner._issue_tests_named(self.ctx, cfg, head, log), ([], []))
        with answering(name_test=True):
            self.assertEqual(runner._issue_tests_named(self.ctx, cfg, head, log)[0],
                             ["src/a.txt", "src/b_test.go", "test/a_test.sh"])


class TestchangeSites(_RunnerBase):
    """testchange.apply's two path judgments (any verification rule; `moved` = category test) — classify's (B1)."""
    BASE_FILES = {"test/old_test.dart": TT.OLD_DART, "goldens/b.txt": "b\n", "src/a.txt": "bug\n"}

    def human(self, paths):
        state = {"format": 1, "stop": {"status": "needs_human", "reason": "blocked", "step": "fix", "attempt": 1,
                                       "at": TT.NOW, "note": ""}}
        testchange.apply(state, paths, TT.NOTE, step="fix", procedure=self.procedure, config=self.config(),
                         ctx=self.ctx, owned={"reproduce": {}, "safety-net": {}}, now=TT.NOW)
        return testchange.allowed(state)

    def move(self):
        self.put_files({"test/url_test.dart": "void main() {\n" + TT.MOVED_CASE + "}\n"}, "the copies")
        self.put_files({"test/old_test.dart": TT.OLD_DART.replace(TT.MOVED_CASE, "")}, "the originals go")

    def leader_moved(self):
        state = {"format": 1, "stop": {"status": "needs_leader", "reason": "on-fail-exceeded", "step": "fix",
                                       "attempt": 1, "at": TT.NOW, "note": ""}}
        grant = {"path": "test/old_test.dart", "basis": "moved", "ac": None, "reason": "moved into test/url_test.dart"}
        testchange.apply(state, ["test/old_test.dart"], "the note", step=None, procedure=self.procedure,
                         config=self.config(), ctx=self.ctx, owned={"reproduce": {}, "safety-net": {}}, now=TT.NOW,
                         answer="rerun", who=codes.Actor.LEADER.value, grants=[grant],
                         removals=testchange.test_removals(self.ctx, TT.PLUGIN_ROOT), acs=[])
        return testchange.allowed(state)

    # 1.2.0 B1: testchange asks classify (verification / base_test) — classify answering otherwise decides now

    def test_human_allowance(self):
        want = self.human(["test/old_test.dart", "goldens/b.txt"])
        self.assertEqual(want, ["goldens/b.txt", "test/old_test.dart"])
        with answering(), self.assertRaises(testchange.Refused):
            self.human(["test/old_test.dart", "goldens/b.txt"])
        with answering(rules=frozenset({"verification"})):
            self.assertEqual(self.human(["test/old_test.dart", "goldens/b.txt"]), want)

    def test_src_refused_unless_classify_says_verification(self):
        with self.assertRaises(testchange.Refused):
            self.human(["src/a.txt"])
        with answering(rules=frozenset({"verification"})):
            self.assertEqual(self.human(["src/a.txt"]), ["src/a.txt"])

    def test_leader_moved(self):
        self.move()
        self.assertEqual(self.leader_moved(), ["test/old_test.dart"])
        with answering():         # not a base test for classify — still allowed: the gate lists its lost assertion
            self.assertEqual(self.leader_moved(), ["test/old_test.dart"])


class OtherSites(unittest.TestCase):
    """The small same-kind sites S5 also compared (the verification filters of the done-gate input and the PR body,
    review reuse's test-code rule): they ask RepoConfig.matches — classify answering otherwise changes nothing."""

    def test_done_gate_input(self):
        import tempfile
        from tests import test_leader as TL
        with tempfile.TemporaryDirectory() as tmp:
            li = TL.LeaderInput("test_done_gate_snapshot")
            li.tmp = tmp
            w = TL.done_gate_world(tmp)
            inp, _, _ = li.build(w, codes.StopReason.DONE_GATE.value, "check", "done")
            self.assertEqual(inp["done_gate"]["verification_paths_changed"], ["test/settings_test.dart"])
            with answering(rules=frozenset({"verification"})):
                inp2, _, _ = li.build(TL.done_gate_world(os.path.join(tmp, "2")), codes.StopReason.DONE_GATE.value,
                                      "check", "done")
        self.assertEqual(inp2["done_gate"]["verification_paths_changed"], ["test/settings_test.dart"])

    def test_pr_body(self):
        from tests import test_prbody as TP
        b = TP.Body("test_facts_drive_the_review_list")
        b.setUp()
        want = b.body()
        self.assertIn("바뀐 검증 경로: `test/settings_test.dart`", want)
        with answering():
            self.assertEqual(b.body(), want)

    def test_review_reuse_test_code(self):
        """driver._review_reuse hands reviewreuse.decide an is_test_code of the repository's test-code rule."""
        from types import SimpleNamespace as NS
        from gxengine import driver
        got = {}

        def decide(*a, **kw):
            got.update(kw)
            return NS(data={}, reuse=False)       # 1.2.0 S4: _review_reuse reads v.reuse after decide
        env = NS(state={"steps": [{"id": "review-code", "latest_attempt": 1}]}, paths=None, returned={},
                 config=config("word_app"), ctx=NS(base_sha="0" * 40), issue=2016, proc=None)
        with mock.patch.object(driver.store, "read_brief_or_none", return_value=None), \
                mock.patch.object(driver.store, "read_facts", side_effect=FileNotFoundError), \
                mock.patch.object(driver.rules, "step_checks", return_value=([],)), \
                mock.patch.object(driver.reviewreuse, "compared_in_files", return_value=[]), \
                mock.patch.object(driver, "_read_result", return_value=None), \
                mock.patch.object(driver.reviewreuse, "decide", side_effect=decide):
            driver._review_reuse(env, NS(id="review-code"), "1" * 40)
        f = got["is_test_code"]
        paths = ["test/a_test.dart", "test/a_test.mocks.dart", "lib/a.dart"]
        self.assertEqual([f(p) for p in paths], [True, False, False])
        with answering(rules=frozenset({"test-code"})):
            self.assertEqual([f(p) for p in paths], [True, False, False])


if __name__ == "__main__":
    unittest.main()
