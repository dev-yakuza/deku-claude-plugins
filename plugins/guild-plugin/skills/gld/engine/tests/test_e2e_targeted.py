"""1.3.0 E1: runner.e2e_targeted — the single-file command of the repository `e2e` command, read from real settings
in a temporary git repository (no run, no browser). jli's package.json and harness `e2e` as they are (Playwright behind
`pnpm --filter visa-home test:e2e`, `pnpm build:e2e` before it), Cypress, flutter integration_test (word_app: one entry
file importing the flows), `flutter drive` (not read)."""

from gxengine import repoconfig, runner, schema
from tests import test_runner as TR

JLI_ROOT = ('{"name": "visa-service", "packageManager": "pnpm@8.15.0", "scripts": {"build:e2e": '
            '"pnpm --filter visa-home build:e2e", "lint": "turbo run lint"}}')
JLI_HOME = ('{"name": "visa-home", "scripts": {"build:e2e": "E2E_FAKE=1 astro build", "test": "vitest run", '
            '"test:e2e": "playwright test", "test:e2e:fixture": "playwright test -c playwright.fixture.config.ts"}}')
JLI_FILES = {"package.json": JLI_ROOT, "apps/visa-home/package.json": JLI_HOME,
             "packages/lib/package.json": '{"name": "lib", "scripts": {"test": "vitest run"}}'}
SPEC = "apps/visa-home/e2e/header-large-font.spec.ts"
JLI_COLLECTS = ["apps/visa-home/e2e/**/*.spec.ts"]


class E2eTargeted(TR.Base):
    def settings(self, e2e, files=None):
        for rel, text in (files or {}).items():
            self.repo.write(rel, text)
        base = self.repo.commit("settings")
        raw = {"format": 1, "commands": {"test": {"cmd": "pnpm exec turbo run test"}}}
        if e2e is not None:
            raw["commands"]["e2e"] = e2e
        return base, repoconfig.RepoConfig(raw)

    def spec(self, e2e, files, repo_files=None):
        base, cfg = self.settings(e2e, repo_files)
        return runner.e2e_targeted(self.ctx, cfg, base, files)

    def test_jli_playwright_behind_a_filtered_package_script(self):
        spec, why = self.spec({"cmd": "pnpm build:e2e && pnpm --filter visa-home test:e2e", "collects": JLI_COLLECTS},
                              [SPEC], JLI_FILES)
        self.assertIsNone(why)
        self.assertEqual(spec, {
            "command": "pnpm build:e2e && (cd apps/visa-home && CI=1 pnpm exec playwright test --reporter=line "
                       "--retries=0 e2e/header-large-font.spec.ts)",
            "files": [SPEC], "source": "auto:playwright", "no_tests_exit": [], "command_name": "e2e"})

    def test_the_other_package_manager_forms(self):
        for cmd, want in (
                ("pnpm -C apps/visa-home run test:e2e", "(cd apps/visa-home && CI=1 pnpm exec playwright test "
                                                        "--reporter=line --retries=0 e2e/x.spec.ts)"),
                ("pnpm --filter visa-home test:e2e:fixture", "(cd apps/visa-home && CI=1 pnpm exec playwright test -c "
                 "playwright.fixture.config.ts --reporter=line --retries=0 e2e/x.spec.ts)"),
                ("cd_never=1; pnpm --filter visa-home test:e2e --project=chromium",
                 "cd_never=1; (cd apps/visa-home && CI=1 pnpm exec playwright test --project=chromium --reporter=line "
                 "--retries=0 e2e/x.spec.ts)"),
                ("npx playwright test", "CI=1 npx playwright test --reporter=line --retries=0 apps/visa-home/e2e/x.spec.ts")):
            with self.subTest(cmd=cmd):
                spec, why = self.spec({"cmd": cmd, "collects": JLI_COLLECTS}, ["apps/visa-home/e2e/x.spec.ts"], JLI_FILES)
                self.assertIsNone(why)
                self.assertEqual(spec["command"], want)

    def test_cypress(self):
        spec, why = self.spec({"cmd": "npx cypress run --browser electron", "collects": ["cypress/e2e/**"]},
                              ["cypress/e2e/b.cy.ts", "cypress/e2e/a.cy.ts"])
        self.assertIsNone(why)
        self.assertEqual(spec["command"], "npx cypress run --browser electron --spec cypress/e2e/a.cy.ts,cypress/e2e/b.cy.ts")
        self.assertEqual(spec["source"], "auto:cypress")

    def test_flutter_integration_test(self):
        e2e = {"cmd": "fvm flutter test integration_test/app_test.dart -d macos",
               "collects": ["integration_test/**/*_test.dart"]}
        spec, why = self.spec(e2e, ["integration_test/header_test.dart"])
        self.assertIsNone(why)
        self.assertEqual(spec["command"], "fvm flutter test -d macos integration_test/header_test.dart")
        self.assertEqual((spec["source"], spec["no_tests_exit"]), ("auto:flutter-integration", [79]))
        # word_app: a flow file under integration_test/flows/ is no test of its own — not run (collected nothing)
        spec, why = self.spec(dict(e2e, collects=["integration_test/**"]), ["integration_test/flows/header_flow.dart"])
        self.assertIsNone(spec)
        self.assertTrue(why.startswith(runner.UNRUNNABLE), why)

    def test_files_cmd_wins(self):
        spec, why = self.spec({"cmd": "flutter drive", "files_cmd": "tool/e2e.sh {files}",
                               "collects": ["integration_test/**"]}, ["integration_test/a_test.dart"])
        self.assertIsNone(why)
        self.assertEqual((spec["command"], spec["source"]), ("tool/e2e.sh integration_test/a_test.dart", "config"))

    def test_nothing_to_run_with(self):
        for e2e, files, part in (
                (None, [SPEC], "no 'e2e' command"),
                ({"cmd": "pnpm --filter visa-home test:e2e"}, [SPEC], "has no `collects`"),
                ({"cmd": "pnpm --filter visa-home test:e2e", "collects": JLI_COLLECTS},
                 [SPEC, "apps/visa-home/src/a.test.ts"], "not inside commands.e2e.collects: apps/visa-home/src/a.test.ts"),
                ({"cmd": "flutter drive --target integration_test/app.dart", "collects": ["integration_test/**"]},
                 ["integration_test/a_test.dart"], "no known test runner in the command"),
                ({"cmd": "pnpm --filter nowhere test:e2e", "collects": JLI_COLLECTS}, [SPEC], "no package named 'nowhere' in the workspace"),
                ({"cmd": "pnpm --filter visa-home test:e2e", "collects": JLI_COLLECTS}, [], "no file to run")):
            with self.subTest(e2e=e2e, files=files):
                spec, why = self.spec(e2e, files, JLI_FILES)
                self.assertIsNone(spec)
                self.assertIn(part, why)

    def test_every_spec_fits_the_facts_schema(self):
        s = schema.load_schema("facts")
        targeted = dict(s["$defs"]["targeted"], **{"$defs": s["$defs"]})
        for e2e, files, repo in (({"cmd": "pnpm build:e2e && pnpm --filter visa-home test:e2e", "collects": JLI_COLLECTS},
                                  [SPEC], JLI_FILES),
                                 ({"cmd": "flutter test integration_test", "collects": ["integration_test/**"]},
                                  ["integration_test/a_test.dart"], None),
                                 ({"cmd": "x", "files_cmd": "x {files}", "collects": ["e2e/**"]}, ["e2e/a.ts"], None)):
            with self.subTest(cmd=e2e["cmd"]):
                self.assertEqual(schema.errors(self.spec(e2e, files, repo)[0], targeted), [])

    def test_split(self):
        _, cfg = self.settings({"cmd": "x", "collects": JLI_COLLECTS})
        self.assertEqual(runner.e2e_split(cfg, [SPEC, "apps/visa-home/src/a.test.ts"]),
                         ([SPEC], ["apps/visa-home/src/a.test.ts"]))
        _, none = self.settings(None)
        self.assertEqual(runner.e2e_split(none, [SPEC]), ([], [SPEC]))
        self.assertEqual(runner.e2e_collects(none), ())


if __name__ == "__main__":
    import unittest
    unittest.main()


class CommandDict(TR.Base):
    """1.3.0 E2 commit 2: e2e_targeted takes another command dict (an outside check a person runs) — the same reading,
    no command_name; commands.e2e as before when none is given."""

    settings = E2eTargeted.settings

    def test_an_outside_check_dict_reads_the_same_command_without_a_command_name(self):
        e2e = {"cmd": "pnpm build:e2e && pnpm --filter visa-home test:e2e", "collects": JLI_COLLECTS}
        base, cfg = self.settings(e2e, JLI_FILES)
        want, _ = runner.e2e_targeted(self.ctx, cfg, base, [SPEC])
        got, why = runner.e2e_targeted(self.ctx, cfg, base, [SPEC], command=dict(e2e, where="outside_checks.e2e"))
        self.assertIsNone(why)
        self.assertEqual(got, {k: v for k, v in want.items() if k != "command_name"})
        got, why = runner.e2e_targeted(self.ctx, cfg, base, [SPEC], command={
            "where": "outside_checks.e2e", "cmd": "x", "collects": JLI_COLLECTS, "files_cmd": "run-e2e {files}"})
        self.assertEqual(got, {"command": f"run-e2e {SPEC}", "files": [SPEC], "source": "config", "no_tests_exit": []})
        self.assertEqual(runner.e2e_targeted(self.ctx, cfg, base, ["src/a.ts"], command=dict(
            e2e, where="outside_checks.e2e")), (None, "not inside outside_checks.e2e.collects: src/a.ts"))
        self.assertEqual(runner.e2e_targeted(self.ctx, cfg, base, [SPEC], command={"where": "outside_checks.e2e",
                                                                                 "cmd": "x"}),
                         (None, "outside_checks.e2e has no `collects`"))
