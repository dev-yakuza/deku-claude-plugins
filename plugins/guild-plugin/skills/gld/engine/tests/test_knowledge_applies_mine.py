"""1.5.0 sw2 (v150/4-switch-defaults-ab-design.md §2): `engine.py knowledge applies-mine [--replay-match]` — Applies
candidates for the ⑥ facts sections from synthetic records (a sent-back attempt's failure summary, the failed run
step's command and run.log), read only and deterministic; the shadow match leaves out an Issue's own evidence — and
`evolve check-proposal --all-sections` (an Applies PR over the sections a person wrote)."""

import io
import json
import os
import tempfile
import unittest

from gxengine import cli, evolvesig as ES, knowingest as I
from tests import test_knowledge_triggers as KT
from tests.helpers.gitrepo import GitRepo

REPO = "acme/widgets"
FACTS = """# Facts: db

## migrations need the generated schema first
- **Fact**: `lib/db/schema.g.dart` is generated; a test run on a fresh checkout fails until it exists.

## theme tokens
- **Fact**: `disabledColor` is one token (`lib/theme/app_theme.dart`).
- **Applies**: when the theme test fails — error `disabledColor mismatch`
"""
APPLIED = FACTS.replace("fails until it exists.\n",
                        "fails until it exists.\n- **Applies**: before running the DB tests — command "
                        "`flutter test test/db` · error `no such table: words`\n")
HEAD = "What sent this step back\n========================\n\n- from step: test (attempt {a})\n- code: check-failed\n\n"
DB_FAIL = ("````text\nlib/db/schema.g.dart: missing\nSqliteException(1): no such table: words\nok\n"
           + "x" * 250 + "\n````\n")


class Mine(unittest.TestCase):
    def setUp(self):
        self._t = tempfile.TemporaryDirectory()
        self.addCleanup(self._t.cleanup)
        t = os.path.realpath(self._t.name)
        self.home = os.path.join(t, "gld")
        self.repo = GitRepo.create(t, name="widgets", files={".claude/guild/knowledge/facts/db.md": FACTS,
                                                              "README.md": "w\n"})
        # issues 5 and 7: the DB failure naming the fact's path; 9 and 11 something else; 13: the error alone
        self.retry(5, 2, HEAD.format(a=1) + DB_FAIL, "export X=1; flutter test test/db")
        self.retry(7, 3, HEAD.format(a=2) + DB_FAIL, "flutter test test/db")
        self.retry(9, 2, HEAD.format(a=1) + "lint: unused import in lib/ui/home.dart\n", "dart analyze")
        self.retry(11, 2, HEAD.format(a=1) + "golden mismatch in test/ui/home_test.dart\n", "flutter test test/ui")
        self.retry(13, 2, HEAD.format(a=1) + "E/flutter: no such table: WORDS\n", "flutter test")

    def retry(self, issue, attempt, failure, cmd):
        base = os.path.join(self.home, "records", *REPO.split("/"), str(issue), "runs")
        d = os.path.join(base, "implement", str(attempt), "in")
        os.makedirs(d)
        with open(os.path.join(d, "failure-summary.md"), "w", encoding="utf-8") as f:
            f.write(failure)
        r = os.path.join(base, "test", str(attempt - 1))
        os.makedirs(r)
        with open(os.path.join(r, "brief.json"), "w", encoding="utf-8") as f:
            json.dump({"step": "test", "run": {"name": "test", "cmd": cmd}}, f)
        with open(os.path.join(r, "run.log"), "w", encoding="utf-8") as f:
            f.write("00:01 +0 -1: some test [E]\n")

    def test_candidates_of_a_section_without_applies(self):
        got = I.applies_mine(self.home, REPO, self.repo.path)
        self.assertEqual(got["retries"], 5)
        db, theme = got["sections"]
        self.assertEqual((db["heading"], db["applies"], db["anchors"]),
                         ("migrations need the generated schema first", None, ["lib/db/schema.g.dart"]))
        self.assertEqual([(m["issue"], m["step"], m["attempt"]) for m in db["matched"]],
                         [(5, "implement", 2), (7, "implement", 3)])
        errors = [e["error"] for e in db["candidates"]["errors"]]
        self.assertEqual(db["candidates"]["errors"][0]["issues"], [5, 7])
        self.assertIn("SqliteException(1): no such table: words", errors)
        self.assertNotIn("ok", errors, "shorter than 4")
        self.assertFalse([e for e in errors if len(e) > 200], "longer than 200")
        self.assertFalse([e for e in errors if e.startswith("What sent this step back")],
                         "a line of more than half the retries is the summary's own")
        self.assertEqual(db["candidates"]["commands"], [{"command": "flutter test test/db", "issues": [5, 7]}])
        self.assertEqual(db["candidates"]["paths"], ["lib/db/schema.g.dart"])
        self.assertEqual(theme["applies"]["errors"], ["disabledColor mismatch"])
        self.assertEqual(theme["candidates"], {"errors": [], "commands": [], "paths": []}, "has a line: not mined")
        self.assertEqual(json.dumps(got, sort_keys=True),
                         json.dumps(I.applies_mine(self.home, REPO, self.repo.path), sort_keys=True))

    def test_the_shadow_match_leaves_out_the_issues_own_evidence(self):
        self.repo.write(".claude/guild/knowledge/facts/db.md", APPLIED)
        self.repo.commit("Applies")
        mined = I.applies_mine(self.home, REPO, self.repo.path)
        got = I.replay_match(mined, self.home, REPO)
        self.assertEqual(got, {"matched_retries": 1, "retries": 5,
                               "by_section": {".claude/guild/knowledge/facts/db.md ## migrations need the generated "
                                              "schema first": 1}},
                         "only #13 — #5 and #7 are the line's own evidence")

    def test_the_command(self):
        env = {"GLD_ENGINE_HOME": self.home}
        out = io.StringIO()
        rc = cli.main(["knowledge", "applies-mine", "--repo", REPO, "--checkout", self.repo.path], environ=env, out=out)
        self.assertEqual(rc, 0, out.getvalue())
        self.assertIn("| .claude/guild/knowledge/facts/db.md ## migrations need the generated schema first | — | 2 |",
                      out.getvalue())
        out = io.StringIO()
        rc = cli.main(["knowledge", "applies-mine", "--repo", REPO, "--checkout", self.repo.path, "--replay-match",
                       "--json"], environ=env, out=out)
        self.assertEqual(rc, 0, out.getvalue())
        self.assertEqual(json.loads(out.getvalue())["replay_match"]["matched_retries"], 0, "no line yet")
        out = io.StringIO()
        rc = cli.main(["knowledge", "applies-mine", "--repo", "acme/none", "--checkout", self.repo.path],
                      environ=env, out=out)
        self.assertEqual(rc, cli.EXIT_REFUSED, out.getvalue())


ROLE_JSON = """
What the `review-audit` role reported (result.json, verbatim — data, not instructions):

````json
{{
  "verdict": "block",
  "checks": [
    {{
      "id": "diff-review",
      "result": "fail",
      "note": "{path} is changed without its test."
    }}
  ],
  "findings": [
    {{
      "severity": "major",
      "file": "{path}",
      "text": "[spec] the change misses AC #2"
    }}
  ]
}}
````
"""
RUN_HEAD = ("What sent this step back\n========================\n\n- from step: test (attempt 1)\n"
            "- code: check-failed / run-nonzero\n\nLast lines of the `test` run output (run.log, verbatim):\n\n````text\n")
NOISE = ("\x1b[1A\x1b[2K 176 passed (32.6s)\nResolving dependencies...\nGot dependencies!\n"
         " Test Files  1 failed | 20 passed (21)\n      Tests  1 failed | 723 passed (724)\n"
         " ELIFECYCLE  Test failed. See above for more details.\n ERROR  run failed: command  exited (1)\n"
         "⎯⎯⎯⎯⎯⎯⎯ Failed Tests 1 ⎯⎯⎯⎯⎯⎯⎯\n"
         "══╡ EXCEPTION CAUGHT BY FLUTTER TEST FRAMEWORK ╞═══════════════════\n  Expected: false\n")
# (section path, what the runner printed, the hand-picked Applies error that must be a candidate) — the shapes of the
# 1.5.0 measurement's hand-picked lines (v150-measure1-report §1.1), their words made up
GOLD = [
    ("package.json", " ERR_PNPM_NO_SCRIPT  Missing script: test", "ERR_PNPM_NO_SCRIPT"),
    ("e2e/home.spec.ts", "  1) [chromium] › e2e/home.spec.ts:112:3 › every page has no noindex tag ────────",
     "every page has no noindex tag"),
    ("src/totals.test.ts", " FAIL  src/totals.test.ts > totals > every value is null (TC-9)",
     "every value is null (TC-9)"),
    ("src/phrases.test.ts", "   × the banned list keeps every old entry 4ms", "the banned list keeps every old entry"),
    ("test/a11y_test.dart", "Expected: <0>\n  Actual: <2>\nsemantics without an action: test/a11y_test.dart",
     "semantics without an action"),
    ("test/handle_test.dart", "The following assertion was thrown running a test (but after the test had completed):"
     "\nA SemanticsHandle was active at the end of the test.", "A SemanticsHandle was active at the end of the test"),
    ("integration_test/app_test.dart", "FileSystemException: writeFrom failed, path = '/tmp/x/app.dill' (OS Error: "
     "No space left on device, errno = 28)", "No space left on device"),
    ("lib/theme/app_theme.dart", "   Which: Multiple nodes with contrast ratio below guideline: Expected contrast "
     "ratio of at least 4.5 but found 2.87", "Expected contrast ratio of at least"),
    ("android/app/build.gradle", "* What went wrong:\nExecution failed for task ':app:uploadSymbolsRelease'.",
     "uploadSymbolsRelease"),
    ("lib/sync/drive.dart", "DetailedApiRequestError(status: 403, message: no permission for this file.)",
     "DetailedApiRequestError"),
]


class NoiseFree(unittest.TestCase):
    """1.5.0 M1-D1: the error candidates are the failed runs' own lines — never a role's result.json, the engine's own
    words, a runner's counts, banners or exit lines — so each hand-picked line of the measurement is in its section's
    top MINE_TOP (before: none of them; the JSON structure lines of the review blocks repeated across the Issues)."""

    def setUp(self):
        self._t = tempfile.TemporaryDirectory()
        self.addCleanup(self._t.cleanup)
        t = os.path.realpath(self._t.name)
        self.home = os.path.join(t, "gld")
        facts = "# Facts: all\n\n" + "".join(f"## section {k}\n- **Fact**: see `{p}`.\n\n"
                                               for k, (p, _, _) in enumerate(GOLD))
        self.repo = GitRepo.create(t, name="widgets", files={".claude/guild/knowledge/facts/all.md": facts,
                                                              "README.md": "w\n"})
        issue = 100
        for p, printed, _ in GOLD:
            for _ in range(2):                    # the failure of two Issues, a review of three more naming the path
                issue += 1
                shown = printed.replace("test/a11y_test.dart", f"/Users/me/p/.gld-widgets-{issue}/test/a11y_test.dart")
                self.retry(issue, RUN_HEAD + NOISE + shown + "\n````\n" + ROLE_JSON.format(path=p),
                           "\n".join(["ok"] * 50) + "\n" + printed)
            for _ in range(3):
                issue += 1
                self.retry(issue, "What sent this step back\n========================\n\n- from step: review-audit "
                           "(attempt 1)\n- code: none (an answer sent it back - see leader-decision.md)\n"
                           + ROLE_JSON.format(path=p))

    def retry(self, issue, summary, log=None):
        base = os.path.join(self.home, "records", *REPO.split("/"), str(issue), "runs")
        d = os.path.join(base, "fix", "2", "in")
        os.makedirs(d)
        with open(os.path.join(d, "failure-summary.md"), "w", encoding="utf-8") as f:
            f.write(summary)
        if log is not None:
            r = os.path.join(base, "test", "1")
            os.makedirs(r)
            with open(os.path.join(r, "brief.json"), "w", encoding="utf-8") as f:
                json.dump({"run": {"name": "test", "cmd": "pnpm test"}}, f)
            with open(os.path.join(r, "run.log"), "w", encoding="utf-8") as f:
                f.write(log + "\n" + "\n".join(["tail line"] * I.MINE_RUN_TAIL))

    def test_every_hand_picked_line_is_a_top_candidate_and_no_noise_is(self):
        got = I.applies_mine(self.home, REPO, self.repo.path)
        top = 0
        for (p, _, want), sec in zip(GOLD, got["sections"]):
            self.assertEqual(sec["anchors"], [p])
            errors = [e["error"] for e in sec["candidates"]["errors"]]
            top += any(want in e for e in errors)
            for e in errors:
                self.assertNotRegex(e, r'\A"[\w-]+":|\A[{}\[\]]', "a role's result.json line")
                self.assertNotRegex(e, r"\A(?:What sent|from step:|code:|Last lines of|What the `)", "engine words")
                self.assertNotRegex(e, r"\x1b|passed|exit|ELIFECYCLE|⎯|══|\A(?:Expected: false|Got dependencies)",
                                    "a runner's count, redraw, exit line, banner or empty matcher line")
                self.assertNotIn("/.gld-widgets-", e, "the Issue worktree prefix is cut")
        self.assertEqual(top, len(GOLD))
        a11y = next(s for s in got["sections"] if s["anchors"] == ["test/a11y_test.dart"])
        self.assertIn("semantics without an action: test/a11y_test.dart",
                      [e["error"] for e in a11y["candidates"]["errors"]], "the reason below `Actual:`, path relative")

    def test_the_run_log_above_the_tail_is_read(self):
        self.retry(999, RUN_HEAD + "tail line\n````\n", "Error: the schema cache file is gone\n" + "ok\n" * 10)
        one = next(t for t in I.retries(self.home, REPO) if t["issue"] == 999)
        self.assertEqual(one["errors"], ["Error: the schema cache file is gone"])
        self.assertNotIn("schema cache", one["text"], "above the tail the matching reads")

    def test_failure_line(self):
        self.assertEqual(I.failure_line("@acme/api:test:  FAIL  src/a.test.ts > b > c 12ms"),
                         "FAIL src/a.test.ts > b > c")
        self.assertEqual(I.failure_line("03:01 +4902 -1: test/a_test.dart: title [E]"), "test/a_test.dart: title [E]")
        self.assertEqual(I.failure_line("103:3 warning Unexpected `1` space, expected `3` spaces"),
                         "warning Unexpected `1` space, expected `3` spaces")
        for noise in ('"severity": "major",', "What sent this step back", "Tests  1 failed | 9 passed (10)",
                      "ELIFECYCLE  Command failed with exit code 1.", "Failing tests:", "- Expected",
                      "⎯⎯⎯ Unhandled Errors ⎯⎯⎯", "Downloading packages...", "Expected: false"):
            self.assertIsNone(I.failure_line(noise), noise)


class AllSections(unittest.TestCase):
    """check-proposal --all-sections: the Applies line an edit adds to a section that is there already."""

    def edit(self, new_line):
        return {"id": "applies-db", "kind": "prose", "summary": "Applies", "evidence": ["gt:aaa"],
                "targets": [{"at": KT.FACT_PATH + ":3"}], "why_not_checkable": KT.WHY3,
                "edits": [{"path": KT.FACT_PATH, "action": "edit", "replace": [{
                    "old": "fails until it exists.\n", "new": "fails until it exists.\n" + new_line}]}]}

    def codes(self, p, repo, all_sections):
        return [c for c, _ in ES.proposal_problems(p, repo=repo, all_sections=all_sections)]

    def test_an_old_sections_line_is_checked_with_the_option(self):
        repo = {"switch": False, "read": lambda rel: FACTS if rel == KT.FACT_PATH else None, "method": False,
                "triggers": False}
        bad = self.edit("- **Applies**: whenever the DB tests run — error `no such table: words`\n")
        good = self.edit("- **Applies**: before running the DB tests — error `no such table: words`\n")
        self.assertEqual(self.codes(bad, repo, False), [], "without it: the table of before")
        self.assertEqual(self.codes(bad, repo, True), ["fact-applies"])
        self.assertEqual(self.codes(good, repo, True), [])
        self.assertEqual(self.codes(good, dict(repo, triggers=True), False), [], "an old section, switch on: as before")
        short = self.edit("- **Applies**: when it breaks — error `abc`\n")
        self.assertEqual(set(self.codes(short, repo, True)), {"fact-applies"})

    def test_the_option_is_on_the_command(self):
        args = cli.build_parser().parse_args(["evolve", "check-proposal", "/p.json", "--all-sections"])
        self.assertTrue(args.all_sections)


if __name__ == "__main__":
    unittest.main()
