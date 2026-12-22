"""Stage 3 plugin runs under the REAL srt in a temporary git repository (scope §5.2 TB, TR; review-q0 D1, D10; K3).

repro-red and safety-net-proof on the overlay tree (recorded base + the HEAD blobs of the files the
authoring step owns); verification-frozen and no-production-change from git facts.
The repository `test` command is a small shell loop: it runs every test/*_test.sh.
No LLM, no network. A missing srt is a FAILURE (tests/test_runner.Base).
"""

import copy
import os
from unittest import mock

from gxengine import codes, gitops, procedure, repoconfig, results, runner, schema
from tests import test_runner as TR
from tests.helpers.defects import fixes_defect

CF = codes.CheckFailedReason
ISSUE = TR.ISSUE

# a runner names the file that failed (K8-2, 1.0.4: in whole-command mode a red counts for the reproduction only
# when the output names one of its files)
RUN_TESTS = ("for f in test/*_test.sh; do [ -e \"$f\" ] || continue; sh \"$f\" || { echo \"FAILED: $f\"; exit 1; }; "
             "done")
CONFIG = {
    "format": 1,
    "commands": {
        "setup": {"cmd": "test ! -e test/breaks_setup_test.sh"},
        "test": {"cmd": RUN_TESTS},
        "ac-format": {"plugin": "ac-format"},
        "repro-red": {"plugin": "repro-red"},
        "safety-net-proof": {"plugin": "safety-net-proof"},
        "verification-frozen": {"plugin": "verification-frozen"},
        "no-production-change": {"plugin": "no-production-change"},
    },
    "path_rules": [
        {"kind": "test-code", "globs": ["test/**/*_test.sh"]},
        {"kind": "safety-net", "globs": ["test/**/*_net_test.sh"]},
        {"kind": "verification", "category": "test", "globs": ["test/**", "tests/**"]},
        {"kind": "verification", "category": "golden", "globs": ["goldens/**"]},
        {"kind": "verification", "category": "comparison-config", "globs": ["compare.json"]},
    ],
}
STEPS = [
    {"id": "reproduce", "role": "developer", "outputs": ["test/**/*_test.sh"], "on_fail": {"back_to": "reproduce", "max": 2}},
    {"id": "repro-red", "run": "repro-red", "on_fail": {"back_to": "reproduce", "max": 2}},
    {"id": "safety-net", "role": "developer", "outputs": ["test/**/*_net_test.sh"]},
    {"id": "safety-net-proof", "run": "safety-net-proof", "on_fail": {"back_to": "safety-net", "max": 2}},
    {"id": "fix", "role": "developer", "outputs": [], "on_fail": {"back_to": "fix", "max": 2}},
    {"id": "verification-frozen", "run": "verification-frozen"},
    {"id": "no-production-change", "run": "no-production-change"},
    {"id": "ac-format", "run": "ac-format"},
]
# red while the bug is there (src/a.txt says "bug" on the base), green after the fix
REGRESSION = "grep -q fixed src/a.txt\n"


class ShortTest(repoconfig.RepoConfig):
    """The schema's smallest limit is one minute; the timeout test needs seconds."""

    def command(self, name):
        c = super().command(name)
        if name == "test":
            c["timeout_s"] = 12      # 1.5.6: well under the tests' `sleep 31`; 3 s was too short for the green rerun (srt start + the command) at load 50-70
        return c


class Base(TR.Base):
    BASE_FILES = {"src/a.txt": "bug\n"}

    def setUp(self):
        super().setUp()
        # a new recorded base that holds BASE_FILES: the Issue branch starts over from it
        for rel, text in self.BASE_FILES.items():
            self.repo.write(rel, text)
        self.base = self.repo.commit("base files")
        self.repo.git("reset", "-q", "--hard", self.base, cwd=self.wt)
        self.ctx.base_sha = self.base
        self.procedure = procedure.Procedure({"format": 1, "issue": ISSUE, "revision": 1,
                                              "origin": {"template": "bug", "version": "1", "start": "1"},
                                              "steps": copy.deepcopy(STEPS)})

    def put(self, **files):
        """Write and commit files on the Issue branch (None = delete); `__` is `/`, see names below."""
        return self.put_files(files)

    def put_files(self, files, message="work"):
        for rel, text in files.items():
            if text is None:
                os.unlink(os.path.join(self.wt, rel))
            else:
                self.repo.write(rel, text, cwd=self.wt)
        return self.repo.commit(message, cwd=self.wt)

    def files_of(self, owned, outside=(), step="reproduce"):
        return {"step": step, "attempts": [1], "net": {p: [None, "a" * 40] for p in list(owned) + list(outside)},
                "owned": list(owned), "outside": list(outside)}

    def config(self, cls=repoconfig.RepoConfig, **over):
        raw = copy.deepcopy(CONFIG)
        for name, cmd in over.items():
            if cmd is None:
                del raw["commands"][name]
            else:
                raw["commands"][name] = cmd
        return cls(raw)

    def run_s3(self, name, owned=None, outside=(), attempt=1, config=None, stage=3, author=None, **kw):
        if owned is not None:
            author = author or ("reproduce" if name == "repro-red" else "safety-net")
            kw["step_files"] = self.files_of(owned, outside, author)
        r = self.run_step(name, attempt=attempt, config=config or self.config(), stage=stage, **kw)
        if r.run is not None:
            sch = schema.load_schema("facts")
            self.assertEqual(schema.errors(r.run, dict(sch["properties"]["run"]["anyOf"][1], **{"$defs": sch["$defs"]})), [])
        return r

    def logs(self):
        """1.5.6 B: the tail of every run log of this test (an outcome message names the log files, not their text —
        1.4.3 saw one green repro check exit 1 under load, and what srt or the command printed was not kept)."""
        out = []
        for d, _, files in sorted(os.walk(os.path.join(self.records, "acme", "repo", str(ISSUE), "runs"))):
            for f in sorted(files):
                if f.endswith(".log"):
                    with open(os.path.join(d, f), encoding="utf-8", errors="replace") as fh:
                        out.append(f"--- {os.path.relpath(os.path.join(d, f), self.records)}\n{fh.read()[-1500:]}")
        return "\n".join(out)

    def assertDone(self, r):
        self.assertEqual(r.outcome, {"status": "done", "code": None, "detail": None, "stop": None},
                         (r.run, r.notes, self.logs()))
        self.assertEqual(r.run["exit_code"], 0)

    def assertFailed(self, r, detail):
        self.assertEqual((r.outcome["status"], r.outcome["code"], r.outcome["detail"]),
                         ("failed", "check-failed", detail.value), (r.run, r.notes, self.logs()))
        self.assertEqual(r.run["exit_code"], 1)

    def assertNothingLeft(self):
        self.assertNotIn("overlay-tree", self.worktrees())
        self.assertNotIn("base-tree", self.worktrees())
        self.assertTrue(gitops.tree_state(self.ctx)["clean"])


class HeavyEvidence(Base):
    """Stage 4 (H22): an evidence run's setup, overlay and base commands take the machine-wide lock."""

    def test_every_command_of_an_evidence_run_waits(self):
        self.put_files({"test/a_test.sh": REGRESSION})
        lock, seen, real = os.path.join(self.eng, "heavy-run.lock"), [], runner.run_named

        def spy(*a, heavy_lock=None, **kw):
            seen.append((kw.get("label"), type(heavy_lock)))
            return real(*a, heavy_lock=heavy_lock, **kw)
        with mock.patch.object(runner, "run_named", spy):
            r = self.run_s3("repro-red", ["test/a_test.sh"], stage=4, heavy_lock=lock)
        self.assertDone(r)
        self.assertEqual([n for n, _ in seen], ["overlay-setup", "overlay", "overlay-rerun", "base-setup", "base"])
        self.assertEqual({t for _, t in seen}, {runner.HeavyQueue})
        self.assertIsInstance(r.run["queue_wait_s"], float)


class ReproRed(Base):
    def test_tb1_red_twice_on_the_overlay_and_green_on_the_base(self):
        head = self.put_files({"test/a_test.sh": REGRESSION})
        r = self.run_s3("repro-red", ["test/a_test.sh"])
        self.assertDone(r)
        run = r.run
        self.assertEqual(run["head"], {"exit_code": 1, "timed_out": False, "log_file": "run-head.log"})
        self.assertEqual(run["head_rerun"], {"exit_code": 1, "timed_out": False, "log_file": "run-head-rerun.log"})
        self.assertEqual(run["base_run"], {"exit_code": 0, "timed_out": False, "log_file": "run-base.log"})
        ev = run["evidence"]
        self.assertEqual(ev["scope"], {"ok": True, "step": "reproduce", "attempts": [1], "outside": []})
        self.assertEqual((ev["overlay"]["base_sha"], ev["overlay"]["head_sha"], ev["overlay"]["existed"]),
                         (self.base, head, []))
        self.assertEqual([(f["path"], f["base_blob"]) for f in ev["overlay"]["files"]], [("test/a_test.sh", None)])
        self.assertEqual(ev["end_tree"], {"clean": True, "dirty_files": []})
        self.assertIn("[gld engine] repro-red: ok", self.log("repro-red"))
        self.assertNothingLeft()

    def test_d1_the_fix_commit_does_not_change_the_verdict(self):
        """§4.4-3 / I3 / rerun: the step runs again after the fix, on the overlay tree — same verdict."""
        self.put_files({"test/a_test.sh": REGRESSION})
        self.assertDone(self.run_s3("repro-red", ["test/a_test.sh"]))
        self.put_files({"src/a.txt": "fixed\n", "test/other_test.sh": "true\n"}, "fix")
        r = self.run_s3("repro-red", ["test/a_test.sh"], attempt=2)
        self.assertDone(r)
        self.assertEqual([f["path"] for f in r.run["evidence"]["overlay"]["files"]], ["test/a_test.sh"])

    def test_tb2_a_green_test_is_no_reproduction(self):
        self.put_files({"test/a_test.sh": "true\n"})
        r = self.run_s3("repro-red", ["test/a_test.sh"])
        self.assertFailed(r, CF.REPRO_NOT_RED)
        self.assertEqual(r.run["head"]["exit_code"], 0)
        self.assertIsNone(r.run["head_rerun"])
        self.assertIsNone(r.run["base_run"])

    def test_tb3_a_change_outside_the_globs_is_repro_scope_and_nothing_runs(self):
        self.put_files({"test/a_test.sh": REGRESSION, "src/a.txt": "other\n"})
        r = self.run_s3("repro-red", ["test/a_test.sh"], outside=["src/a.txt"])
        self.assertFailed(r, CF.REPRO_SCOPE)
        self.assertIsNone(r.run["head"])
        self.assertIsNone(r.run["evidence"]["end_tree"])
        self.assertEqual(r.run["evidence"]["scope"]["outside"], ["src/a.txt"])
        self.assertIn("src/a.txt", self.log("repro-red"))
        self.assertFalse(os.path.exists(os.path.join(self.attempt_dir("repro-red"), "run-head.log")))

    def test_d10_one_red_run_is_not_enough(self):
        self.put_files({"test/a_test.sh": "[ -f \"$TMPDIR/seen\" ] && exit 0; touch \"$TMPDIR/seen\"; exit 1\n"})
        r = self.run_s3("repro-red", ["test/a_test.sh"])
        self.assertFailed(r, CF.REPRO_NOT_RED)
        self.assertEqual((r.run["head"]["exit_code"], r.run["head_rerun"]["exit_code"]), (1, 0))

    def test_tb6_a_timeout_is_never_red(self):
        self.put_files({"test/a_test.sh": "sleep 31\n"})
        r = self.run_s3("repro-red", ["test/a_test.sh"], config=self.config(ShortTest))
        self.assertFailed(r, CF.RUN_TIMEOUT)
        self.assertTrue(r.run["head"]["timed_out"])
        self.assertIsNone(r.run["head_rerun"])
        self.assertEqual(r.run["base_run"]["exit_code"], 0)

    def test_tb6_base_red_stops(self):
        self.put_files({"test/a_test.sh": REGRESSION})
        r = self.run_s3("repro-red", ["test/a_test.sh"], config=self.config(test={"cmd": "test -f absent"}))
        self.assertEqual(r.outcome, {"status": "needs_human", "code": None, "detail": None, "stop": "base-red"})
        self.assertEqual(r.run["base_run"]["exit_code"], 1)
        self.assertTrue(any("base red" in n for n in r.notes))

    def test_a_red_run_that_leaves_files_is_run_dirty_tree(self):
        self.put_files({"test/a_test.sh": "echo x > snapshot.txt; exit 1\n"})
        r = self.run_s3("repro-red", ["test/a_test.sh"])
        self.assertFailed(r, CF.RUN_DIRTY_TREE)
        self.assertEqual(r.run["evidence"]["end_tree"], {"clean": False, "dirty_files": ["snapshot.txt"]})
        self.assertIsNone(r.run["base_run"])
        self.assertNothingLeft()

    def test_a_run_that_rewrites_an_overlay_file_is_dirty_too(self):
        self.put_files({"test/a_test.sh": "echo '# x' >> test/a_test.sh; git add -A; exit 1\n"})
        r = self.run_s3("repro-red", ["test/a_test.sh"])
        self.assertFailed(r, CF.RUN_DIRTY_TREE)
        self.assertEqual(r.run["evidence"]["end_tree"]["dirty_files"], ["test/a_test.sh"])

    def test_no_file_of_its_own_is_no_reproduction(self):
        r = self.run_s3("repro-red", [])
        self.assertFailed(r, CF.REPRO_NOT_RED)
        self.assertIsNone(r.run["head"])

    def test_a_red_setup_is_not_a_red_test(self):
        self.put_files({"test/breaks_setup_test.sh": "exit 1\n"})
        r = self.run_s3("repro-red", ["test/breaks_setup_test.sh"])
        self.assertFailed(r, CF.REPRO_NOT_RED)
        self.assertEqual(r.run["head"]["log_file"], "run-head-setup.log")
        self.assertEqual(r.run["base_run"]["exit_code"], 0)

    def test_paths_are_literal(self):
        """`[i]_test.sh` is a file name, not a pattern: i_test.sh (not owned) stays out of the overlay."""
        self.put_files({"test/[i]_test.sh": REGRESSION, "test/i_test.sh": "echo x > leak.txt; exit 1\n"})
        self.assertDone(self.run_s3("repro-red", ["test/[i]_test.sh"]))

    def test_a_link_is_never_overlaid(self):
        os.makedirs(os.path.join(self.wt, "test"))
        os.symlink("/etc/hosts", os.path.join(self.wt, "test", "a_test.sh"))
        self.repo.commit("link", cwd=self.wt)
        self.assertFailed(self.run_s3("repro-red", ["test/a_test.sh"]), CF.REPRO_SCOPE)

    def test_the_failure_log_ends_with_the_engine_lines(self):
        self.put_files({"test/a_test.sh": "echo the-runner-said; true\n"})
        self.run_s3("repro-red", ["test/a_test.sh"])
        text = self.log("repro-red")
        self.assertLess(text.index("the-runner-said"), text.index("[gld engine] repro-red: repro-not-red"))

    def test_a_worktree_that_cannot_be_made_is_infra(self):
        self.put_files({"test/a_test.sh": REGRESSION})
        with mock.patch.object(runner.gitops, "detached_worktree", side_effect=gitops.GitError("no space")):
            r = self.run_s3("repro-red", ["test/a_test.sh"])
        self.assertEqual((r.outcome["code"], r.outcome["detail"]), ("infra", "fact-collection"))

    def test_the_author_is_found_in_the_procedure(self):
        self.assertEqual(runner.evidence_author(self.procedure, "repro-red"), "reproduce")
        self.assertEqual(runner.evidence_author(self.procedure, "safety-net-proof"), "safety-net")
        with self.assertRaises(runner.RunnerError):
            runner.evidence_author(self.procedure, "reproduce")

    def test_refusals(self):
        self.put_files({"test/a_test.sh": REGRESSION})
        for kw in ({"stage": 2}, {"config": self.config(test=None)}, {"path_globs": []}, {"path_globs": {"safety-net": ["x"]}}):
            with self.subTest(kw=kw), self.assertRaises(runner.RunnerError):
                self.run_s3("repro-red", ["test/a_test.sh"], **kw)
        with self.assertRaises(runner.RunnerError):
            self.run_s3("repro-red")                                # no step_files
        raw = copy.deepcopy(CONFIG)
        raw["path_rules"] = raw["path_rules"][1:]
        with self.assertRaises(runner.RunnerError):
            self.run_s3("repro-red", ["test/a_test.sh"], config=repoconfig.RepoConfig(raw))


# base tree only (the overlay has the regression test and is always red): red once, then green
ONCE = "[ -f \"$TMPDIR/seen\" ] && exit 0; touch \"$TMPDIR/seen\"; "


class WholeCommandNamesTheFile(Base):
    """K8-2 (1.0.4): the whole `test` command ran (no single-file runner), so a red overlay run counts for the
    reproduction only when its output names a reproduce file — the suite's own flake is red without it (word_app
    #2016: repro-red 3 passed on two red runs of another test)."""

    def test_a_red_that_names_no_reproduce_file_is_not_red(self):
        silent = "for f in test/*_test.sh; do [ -e \"$f\" ] || continue; sh \"$f\" || exit 1; done"
        self.put_files({"test/a_test.sh": REGRESSION})
        r = self.run_s3("repro-red", ["test/a_test.sh"], config=self.config(test={"cmd": silent}))
        self.assertFailed(r, CF.REPRO_NOT_RED)
        self.assertTrue(r.run["unnamed_red"])
        self.assertIsNone(r.run["evidence"]["targeted"])
        self.assertEqual((r.run["head"]["exit_code"], r.run["head_rerun"]["exit_code"]), (1, 1))
        self.assertEqual(r.run["base_run"]["exit_code"], 0)           # the base runs: base-red would come first
        self.assertIn("names none of", self.log("repro-red"))

    def test_an_unnamed_red_on_a_red_base_is_still_base_red(self):
        self.put_files({"test/a_test.sh": REGRESSION})
        r = self.run_s3("repro-red", ["test/a_test.sh"], config=self.config(test={"cmd": "test -f absent"}))
        self.assertEqual(r.outcome["stop"], "base-red")

    def test_another_tests_red_is_not_the_reproduction(self):
        self.put_files({"test/a_test.sh": REGRESSION})
        flaky = "[ -e test/a_test.sh ] || exit 0; echo \"FAILED: test/other_flaky_test.sh\"; exit 1"
        r = self.run_s3("repro-red", ["test/a_test.sh"], config=self.config(test={"cmd": flaky}))
        self.assertFailed(r, CF.REPRO_NOT_RED)

    def test_the_file_name_alone_is_enough(self):
        self.put_files({"test/a_test.sh": REGRESSION})
        named = ("for f in test/*_test.sh; do [ -e \"$f\" ] || continue; sh \"$f\" || { echo \"x ${f##*/} failed\"; "
                 "exit 1; }; done")
        r = self.run_s3("repro-red", ["test/a_test.sh"], config=self.config(test={"cmd": named}))
        self.assertDone(r)
        self.assertNotIn("unnamed_red", r.run)


class BaseTwice(Base):
    """K8-2: a red (or timed out) base run of an evidence run is judged twice on the same base tree."""
    ON_HEAD = ("[ -e test/a_test.sh ] && { echo FAILED: test/a_test.sh; exit 1; }; "
               "[ -e test/a_net_test.sh ] && exit 1; ")

    def repro(self, cmd, cls=repoconfig.RepoConfig, **over):
        self.put_files({"test/a_test.sh": REGRESSION})
        return self.run_s3("repro-red", ["test/a_test.sh"], config=self.config(cls, test={"cmd": self.ON_HEAD + cmd}, **over))

    def test_a_base_that_is_green_the_second_time_is_green(self):
        r = self.repro(ONCE + "exit 1")
        self.assertDone(r)
        self.assertEqual(r.run["base_run"], {"exit_code": 1, "timed_out": False, "log_file": "run-base.log"})
        self.assertEqual(r.run["base_rerun"], {"exit_code": 0, "timed_out": False, "log_file": "run-base-rerun.log"})
        self.assertTrue(any("base flaky" in n for n in r.notes))
        self.assertIn("`test` exit 1, again exit 0", self.log("repro-red"))
        self.assertNothingLeft()

    def test_a_base_that_is_red_twice_is_base_red(self):
        r = self.repro("exit 7")
        self.assertEqual((r.outcome["status"], r.outcome["stop"]), ("needs_human", "base-red"))
        self.assertEqual((r.run["base_run"]["exit_code"], r.run["base_rerun"]["exit_code"]), (7, 7))
        self.assertTrue(any("red on the recorded base" in n and "twice" in n for n in r.notes))
        self.assertNothingLeft()

    def test_a_green_base_runs_once(self):
        r = self.repro("exit 0")
        self.assertDone(r)
        self.assertIsNone(r.run["base_rerun"])
        self.assertFalse(os.path.exists(os.path.join(self.attempt_dir("repro-red"), "run-base-rerun.log")))

    def test_a_base_timeout_gets_the_second_run_too(self):
        r = self.repro(ONCE + "sleep 31", ShortTest)
        self.assertDone(r)
        self.assertTrue(r.run["base_run"]["timed_out"])
        self.assertEqual(r.run["base_rerun"]["exit_code"], 0)

    def test_two_base_timeouts_are_base_red(self):
        r = self.repro("sleep 31", ShortTest)
        self.assertEqual(r.outcome["stop"], "base-red")
        self.assertTrue(r.run["base_run"]["timed_out"] and r.run["base_rerun"]["timed_out"])

    def test_red_then_timeout_is_base_red(self):
        r = self.repro("[ -f \"$TMPDIR/seen\" ] && sleep 31; touch \"$TMPDIR/seen\"; exit 1", ShortTest)
        self.assertEqual(r.outcome["stop"], "base-red")
        self.assertEqual((r.run["base_run"]["timed_out"], r.run["base_rerun"]["timed_out"]), (False, True))

    def test_a_dirty_base_tree_is_not_run_again(self):
        """The second run would not judge the recorded base any more: the first red stands."""
        r = self.repro("[ -e left.txt ] && exit 0; echo x > left.txt; exit 1")
        self.assertEqual(r.outcome["stop"], "base-red")
        self.assertIsNone(r.run["base_rerun"])
        self.assertTrue(any("left the base tree dirty" in n and "left.txt" in n for n in r.notes))
        self.assertNothingLeft()

    def test_a_setup_that_is_red_once_is_part_of_the_first_run(self):
        setup = {"cmd": "[ -e test/a_test.sh ] && exit 0; " + ONCE + "exit 1"}
        r = self.repro("exit 0", setup=setup)
        self.assertDone(r)
        self.assertEqual(r.run["base_run"]["log_file"], "run-base-setup.log")
        self.assertEqual(r.run["base_rerun"], {"exit_code": 0, "timed_out": False, "log_file": "run-base-rerun.log"})
        self.assertTrue(os.path.exists(os.path.join(self.attempt_dir("repro-red"), "run-base-setup-rerun.log")))

    def test_safety_net_proof_judges_the_base_twice_too(self):
        net = "test/a_net_test.sh"
        self.put_files({net: "exit 1\n"})
        r = self.run_s3("safety-net-proof", [net], config=self.config(test={"cmd": self.ON_HEAD + ONCE + "exit 1"}))
        self.assertFailed(r, CF.NET_RED_ON_BASE)
        self.assertEqual((r.run["base_run"]["exit_code"], r.run["base_rerun"]["exit_code"]), (1, 0))
        r = self.run_s3("safety-net-proof", [net], config=self.config(test={"cmd": self.ON_HEAD + "exit 1"}), attempt=2)
        self.assertEqual(r.outcome["stop"], "base-red")

    def test_the_mark(self):
        red, green = {"exit_code": 1, "timed_out": False}, {"exit_code": 0, "timed_out": False}
        for first, second, want in ((red, None, True), (red, red, True), (red, green, False), (green, None, False),
                                    (None, None, False), (red, {"exit_code": 0, "timed_out": True}, True)):
            with self.subTest(first=first, second=second):
                run = {"base_run": first, "base_rerun": second}
                self.assertIs(runner.is_base_red(run), want)
                facts = {"run": dict(run, exit_code=1, timed_out=False), "end_tree": {"clean": True, "dirty_files": []},
                         "start_head": "a", "end_head": "a", "control_files": {"ok": True, "changed": []},
                         "ownership": {"ok": True, "violations": []}}
                self.assertEqual(results.judge_run("repro-red", facts).stop == "base-red", want)


class SafetyNetProof(Base):
    NET = "test/a_net_test.sh"

    def test_tr5_green_on_the_base(self):
        """The net describes the behaviour of the code BEFORE the change: it is proved on the base tree."""
        self.put_files({self.NET: "grep -q bug src/a.txt\n"})
        r = self.run_s3("safety-net-proof", [self.NET])
        self.assertDone(r)
        self.assertEqual(r.run["head"]["exit_code"], 0)
        self.assertEqual((r.run["head_rerun"], r.run["base_run"]), (None, None))
        self.assertEqual(r.run["evidence"]["kind"], "safety-net-proof")
        self.assertNothingLeft()
        # the transform changes production code: proved again, the verdict stays (D1)
        self.put_files({"src/a.txt": "changed\n"}, "transform")
        self.assertDone(self.run_s3("safety-net-proof", [self.NET], attempt=2))

    def test_tr6_red_on_base(self):
        self.put_files({self.NET: "grep -q fixed src/a.txt\n"})
        r = self.run_s3("safety-net-proof", [self.NET])
        self.assertFailed(r, CF.NET_RED_ON_BASE)
        self.assertEqual(r.run["base_run"]["exit_code"], 0)          # K3: the base alone is green
        # VW4 O1: red twice on the same overlay tree before the base is asked
        self.assertEqual(r.run["head_rerun"], {"exit_code": 1, "timed_out": False, "log_file": "run-head-rerun.log"})
        self.assertIs(r.run["head_flaky"], False)

    def test_222_a_released_path_is_recorded_not_outside(self):
        """1.0.5: facts.release_replaced moved a restored file of a replaced step out of `outside`."""
        self.put_files({self.NET: "grep -q bug src/a.txt\n"})
        sf = dict(self.files_of([self.NET], step="safety-net"), released=["test/e2e/old_test.sh"])
        r = self.run_s3("safety-net-proof", step_files=sf)
        self.assertDone(r)
        self.assertEqual(r.run["evidence"]["scope"]["released"], ["test/e2e/old_test.sh"])
        self.assertTrue(r.run["evidence"]["scope"]["ok"])
        self.assertIn("test/e2e/old_test.sh", self.log("safety-net-proof"))
        r2 = self.run_s3("safety-net-proof", [self.NET], attempt=2)            # none released: no key, as before
        self.assertNotIn("released", r2.run["evidence"]["scope"])

    def test_k3_a_red_base_is_not_the_nets_fault(self):
        self.put_files({self.NET: "true\n"})
        r = self.run_s3("safety-net-proof", [self.NET], config=self.config(test={"cmd": "test -f absent"}))
        self.assertEqual(r.outcome["stop"], codes.StopReason.BASE_RED.value)

    def test_tr7_a_snapshot_written_by_the_run(self):
        self.put_files({self.NET: "echo snap > test/snapshot.txt\n"})
        r = self.run_s3("safety-net-proof", [self.NET])
        self.assertFailed(r, CF.RUN_DIRTY_TREE)
        self.assertEqual(r.run["evidence"]["end_tree"]["dirty_files"], ["test/snapshot.txt"])
        self.assertIn("test/snapshot.txt", self.log("safety-net-proof"))

    def test_tr8_an_existing_test_file_changed(self):
        self.put_files({self.NET: "true\n", "tests/test_a.py": "def test_a():\n    pass\n"})
        r = self.run_s3("safety-net-proof", [self.NET], outside=["tests/test_a.py"])
        self.assertFailed(r, CF.NET_SCOPE)
        self.assertIsNone(r.run["head"])

    def test_no_net_is_not_a_proof(self):
        r = self.run_s3("safety-net-proof", [])
        self.assertFailed(r, CF.NET_SCOPE)
        self.assertIsNone(r.run["head"])

    def test_timeout(self):
        self.put_files({self.NET: "sleep 31\n"})
        r = self.run_s3("safety-net-proof", [self.NET], config=self.config(ShortTest))
        self.assertFailed(r, CF.RUN_TIMEOUT)

    def test_a_setup_broken_by_the_net(self):
        self.put_files({"test/breaks_setup_test.sh": "true\n"})
        raw = copy.deepcopy(CONFIG)
        raw["path_rules"][1]["globs"] = ["test/*_test.sh"]
        r = self.run_s3("safety-net-proof", ["test/breaks_setup_test.sh"], config=repoconfig.RepoConfig(raw))
        self.assertFailed(r, CF.NET_RED_ON_BASE)
        self.assertEqual((r.run["head"]["log_file"], r.run["head_rerun"]["log_file"]),
                         ("run-head-setup.log", "run-head-setup-rerun.log"))


class SafetyNetFlaky(Base):
    """VW4 O1 (K8-2's rule, as E1's control): a net run that is not green is run once more on the same
    overlay tree; green the second time passes with the mark, anything else takes the old path."""
    NET = "test/a_net_test.sh"
    # the net is green; another test of the repository fails once (a performance assertion, #1938)
    OTHER = "test/perf_test.sh"

    def flaky_repo(self, other, cls=repoconfig.RepoConfig):
        """`other` is a test on the recorded base (green there alone); the net is new and green."""
        # it only fails beside the net (the base alone is green, so a red overlay is the net's: K3)
        self.repo.write(self.OTHER, "[ -e test/a_net_test.sh ] || exit 0\n" + other)
        self.base = self.repo.commit("perf test")
        self.repo.git("reset", "-q", "--hard", self.base, cwd=self.wt)
        self.ctx.base_sha = self.base
        self.put_files({self.NET: "grep -q bug src/a.txt\n"})
        return self.run_s3("safety-net-proof", [self.NET], config=self.config(cls))

    @fixes_defect("O1", "silent @ runner._overlay_runs")
    def test_red_then_green_passes_with_the_mark(self):
        r = self.flaky_repo(ONCE + "echo perf-too-slow; exit 1\n")
        self.assertDone(r)
        run = r.run
        self.assertEqual(run["head"], {"exit_code": 1, "timed_out": False, "log_file": "run-head.log"})
        self.assertEqual(run["head_rerun"], {"exit_code": 0, "timed_out": False, "log_file": "run-head-rerun.log"})
        self.assertIs(run["head_flaky"], True)
        self.assertIs(run["timed_out"], False)
        self.assertEqual((run["base_run"], run["base_rerun"]), (None, None))   # green: the base is not asked
        self.assertTrue(any("safety net flaky" in n and "red (exit 1)" in n and "run-head.log" in n for n in r.notes))
        text = self.log("safety-net-proof")
        self.assertIn("[gld engine] safety-net-proof: ok", text)
        self.assertIn("`test` exit 1, `test again` exit 0", text)
        self.assertIn("flaky: not green, then green on the same overlay tree", text)
        self.assertIn("first run's log is run-head.log", text)
        self.assertLess(text.index("perf-too-slow"), text.index("[gld engine]"))    # the first run's tail
        self.assertNothingLeft()

    def test_a_timeout_then_green_passes_too(self):
        """E1 / K8-2: a timeout gets the second run like a red."""
        r = self.flaky_repo(ONCE + "sleep 31\n", ShortTest)
        self.assertDone(r)
        self.assertTrue(r.run["head"]["timed_out"])
        self.assertEqual(r.run["head_rerun"]["exit_code"], 0)
        self.assertIs(r.run["head_flaky"], True)
        self.assertIs(r.run["timed_out"], False)
        self.assertTrue(any("safety net flaky" in n and "timed out" in n for n in r.notes))

    def test_red_twice_is_still_red(self):
        r = self.flaky_repo("exit 1\n")
        self.assertFailed(r, CF.NET_RED_ON_BASE)
        self.assertEqual((r.run["head"]["exit_code"], r.run["head_rerun"]["exit_code"]), (1, 1))
        self.assertIs(r.run["head_flaky"], False)
        self.assertFalse(any("safety net flaky" in n for n in r.notes))

    def test_red_then_timeout_is_still_not_a_pass(self):
        r = self.flaky_repo("[ -f \"$TMPDIR/seen\" ] && sleep 31; touch \"$TMPDIR/seen\"; exit 1\n", ShortTest)
        self.assertFailed(r, CF.RUN_TIMEOUT)
        self.assertEqual((r.run["head"]["timed_out"], r.run["head_rerun"]["timed_out"]), (False, True))
        self.assertIs(r.run["head_flaky"], False)
        self.assertIs(r.run["timed_out"], True)

    def test_two_timeouts_are_a_timeout(self):
        r = self.flaky_repo("sleep 31\n", ShortTest)
        self.assertFailed(r, CF.RUN_TIMEOUT)
        self.assertTrue(r.run["head"]["timed_out"] and r.run["head_rerun"]["timed_out"])
        self.assertIs(r.run["head_flaky"], False)

    def test_a_red_run_that_leaves_the_tree_dirty_is_not_run_again(self):
        """The second run would not judge base + net any more: the first red stands (as K8-2's base)."""
        r = self.flaky_repo("[ -e left.txt ] && exit 0; echo x > left.txt; exit 1\n")
        self.assertFailed(r, CF.RUN_DIRTY_TREE)
        self.assertIsNone(r.run["head_rerun"])
        self.assertIs(r.run["head_flaky"], False)
        self.assertEqual(r.run["evidence"]["end_tree"]["dirty_files"], ["left.txt"])
        self.assertTrue(any("left the overlay tree dirty" in n for n in r.notes))
        self.assertFalse(os.path.exists(os.path.join(self.attempt_dir("safety-net-proof"), "run-head-rerun.log")))
        self.assertNothingLeft()

    def test_green_then_dirty_is_dirty(self):
        """A second run that writes a file does not pass, even green."""
        r = self.flaky_repo("[ -f \"$TMPDIR/seen\" ] && { echo x > left.txt; exit 0; }; touch \"$TMPDIR/seen\"; exit 1\n")
        self.assertFailed(r, CF.RUN_DIRTY_TREE)
        self.assertEqual(r.run["head_rerun"]["exit_code"], 0)
        self.assertEqual(r.run["evidence"]["end_tree"]["dirty_files"], ["left.txt"])

    def test_a_setup_red_once_is_run_again_with_the_tests(self):
        setup = {"cmd": "[ -e test/a_net_test.sh ] || exit 0; " + ONCE + "exit 1"}
        self.put_files({self.NET: "grep -q bug src/a.txt\n"})
        r = self.run_s3("safety-net-proof", [self.NET], config=self.config(setup=setup))
        self.assertDone(r)
        self.assertEqual(r.run["head"]["log_file"], "run-head-setup.log")
        self.assertEqual(r.run["head_rerun"], {"exit_code": 0, "timed_out": False, "log_file": "run-head-rerun.log"})
        self.assertIs(r.run["head_flaky"], True)
        self.assertTrue(os.path.exists(os.path.join(self.attempt_dir("safety-net-proof"), "run-head-setup-rerun.log")))

    def test_repro_red_is_unchanged(self):
        """D10: repro-red never runs a timeout or a red setup again, and never has the mark."""
        self.put_files({"test/a_test.sh": "sleep 31\n"})
        r = self.run_s3("repro-red", ["test/a_test.sh"], config=self.config(ShortTest))
        self.assertIsNone(r.run["head_rerun"])
        self.assertIs(r.run["head_flaky"], False)

    def test_the_lock_takes_the_second_run_too(self):
        lock, seen, real = os.path.join(self.eng, "heavy-run.lock"), [], runner.run_named

        def spy(*a, heavy_lock=None, **kw):
            seen.append(kw.get("label"))
            return real(*a, heavy_lock=heavy_lock, **kw)
        self.repo.write(self.OTHER, ONCE + "exit 1\n")
        self.base = self.repo.commit("perf test")
        self.repo.git("reset", "-q", "--hard", self.base, cwd=self.wt)
        self.ctx.base_sha = self.base
        self.put_files({self.NET: "true\n"})
        with mock.patch.object(runner, "run_named", spy):
            r = self.run_s3("safety-net-proof", [self.NET], stage=4, heavy_lock=lock)
        self.assertDone(r)
        self.assertEqual(seen, ["overlay-setup", "overlay", "overlay-rerun"])


class SafetyNetExisting(Base):
    BASE_FILES = {"src/a.txt": "bug\n", "test/old_net_test.sh": "true\n"}

    def test_d1_a_net_file_that_existed_on_base(self):
        """D3: the name fits the rule, but only files base did not have count."""
        self.put_files({"test/old_net_test.sh": "true # weaker\n"})
        r = self.run_s3("safety-net-proof", ["test/old_net_test.sh"])
        self.assertFailed(r, CF.NET_SCOPE)
        self.assertEqual(r.run["evidence"]["overlay"]["existed"], ["test/old_net_test.sh"])
        self.assertIsNone(r.run["head"])

    def test_deleting_one_is_net_scope_too(self):
        self.put_files({"test/old_net_test.sh": None})
        r = self.run_s3("safety-net-proof", ["test/old_net_test.sh"])
        self.assertFailed(r, CF.NET_SCOPE)


class SafetyNetExistingDisclosed(Base):
    """1.2.0 A3: with run_step disclose_test_changes (features.allow-test-change in effect) a safety net's file that
    exists on the base is disclosed (policy.allowance.switched scope.existed, category test) — no net-scope; the
    overlay still lists it as existed; `outside` stays a failure (absolute line 10)."""
    BASE_FILES = {"src/a.txt": "bug\n", "test/old_net_test.sh": "true\n"}

    def test_a_modified_net_file_of_the_base_is_disclosed(self):
        self.put_files({"test/old_net_test.sh": "true # weaker\n"})
        r = self.run_s3("safety-net-proof", ["test/old_net_test.sh"], disclose_test_changes=True)
        self.assertDone(r)
        self.assertEqual(r.run["evidence"]["overlay"]["existed"], ["test/old_net_test.sh"])
        self.assertIn(runner.DISCLOSED_LINE, self.log("safety-net-proof"))
        self.assertIn("test-modified: test/old_net_test.sh", self.log("safety-net-proof"))

    def test_outside_is_still_net_scope(self):
        self.put_files({"test/old_net_test.sh": "true # weaker\n", "src/a.txt": "fixed\n"})
        r = self.run_s3("safety-net-proof", ["test/old_net_test.sh"], outside=["src/a.txt"],
                        disclose_test_changes=True)
        self.assertFailed(r, CF.NET_SCOPE)
        self.assertEqual(r.run["evidence"]["scope"]["outside"], ["src/a.txt"])

    def test_off_is_net_scope_as_before(self):
        self.put_files({"test/old_net_test.sh": "true # weaker\n"})
        r = self.run_s3("safety-net-proof", ["test/old_net_test.sh"], disclose_test_changes=False)
        self.assertFailed(r, CF.NET_SCOPE)
        self.assertNotIn(runner.DISCLOSED_LINE, self.log("safety-net-proof"))


class FrozenDisclosed(Base):
    """1.2.0 A3: verification-frozen with run_step disclose_test_changes — a category-test file modified, renamed with
    changes or deleted is disclosed (in the log, not a violation); a type change, a golden, a comparison config stay
    violations. Without the flag: class Frozen."""
    BASE_FILES = {"src/a.txt": "bug\n", "test/one_test.sh": "one\n", "test/two_test.sh": "two\n",
                  "goldens/a.png": "img\n", "compare.json": "{}\n"}

    def frozen(self):
        return self.run_s3("verification-frozen", disclose_test_changes=True)

    def test_test_files_changed_or_deleted_are_disclosed(self):
        self.put_files({"test/one_test.sh": "weaker\n", "test/two_test.sh": None})
        r = self.frozen()
        self.assertDone(r)
        self.assertEqual(r.run["paths_check"], {"ok": True, "violations": []})
        log = self.log("verification-frozen")
        self.assertIn(runner.DISCLOSED_LINE, log)
        self.assertIn("test-modified: test/one_test.sh", log)
        self.assertIn("test-deleted: test/two_test.sh", log)

    def test_a_type_change_a_golden_and_a_comparison_config_stay(self):
        os.unlink(os.path.join(self.wt, "test", "two_test.sh"))
        os.symlink("one_test.sh", os.path.join(self.wt, "test", "two_test.sh"))
        self.put_files({"goldens/a.png": "other\n", "compare.json": "{\"tolerance\": 1}\n"}, "type, golden, config")
        r = self.frozen()
        self.assertFailed(r, CF.VERIFICATION_CHANGED)
        self.assertEqual(sorted((v["change"], v["path"]) for v in r.run["paths_check"]["violations"]),
                         [("modified", "compare.json"), ("modified", "goldens/a.png"),
                          ("type-changed", "test/two_test.sh")])

    def test_a_file_under_a_test_rule_and_another_rule_stays(self):
        raw = copy.deepcopy(CONFIG)
        raw["path_rules"].append({"kind": "verification", "category": "runner", "globs": ["test/one_test.sh"]})
        self.put_files({"test/one_test.sh": "weaker\n"})
        r = self.run_s3("verification-frozen", config=repoconfig.RepoConfig(raw), disclose_test_changes=True)
        self.assertFailed(r, CF.VERIFICATION_CHANGED)


class FrozenConfigDisclosed(Base):
    """1.2.0 B2: verification-frozen with run_step disclose_config_changes — a golden or comparison-config file
    modified / deleted / renamed is disclosed under DISCLOSED_CONFIG_LINE; a test file stays a violation (that is
    allow-test-change's); a fenced file (gate wiring, a secret path) under a runner rule stays; a path under a test rule
    and a runner rule stays (mixed). With both flags each goes under its own heading."""
    BASE_FILES = {"src/a.txt": "bug\n", "test/one_test.sh": "one\n", "goldens/a.png": "img\n",
                  "goldens/b.png": "b\n", "compare.json": "{}\n", "lefthook.yml": "pre-commit: {}\n",
                  ".env.ci": "X=1\n", "ci.yml": "run: x\n"}

    def cfg(self):
        raw = copy.deepcopy(CONFIG)
        raw["path_rules"] += [{"kind": "verification", "category": "runner", "globs": ["lefthook.yml", ".env.ci"]},
                              {"kind": "verification", "category": "ci", "globs": ["ci.yml"]}]
        return repoconfig.RepoConfig(raw)

    def frozen(self, **kw):
        return self.run_s3("verification-frozen", config=self.cfg(), **kw)

    def test_golden_ci_and_comparison_changes_are_disclosed(self):
        self.put_files({"goldens/a.png": "other\n", "goldens/b.png": None, "compare.json": "{\"tolerance\": 9}\n",
                        "ci.yml": "run: y\n"})
        r = self.frozen(disclose_config_changes=True)
        self.assertDone(r)
        self.assertEqual(r.run["paths_check"], {"ok": True, "violations": []})
        log = self.log("verification-frozen")
        self.assertIn(runner.DISCLOSED_CONFIG_LINE, log)
        self.assertNotIn(runner.DISCLOSED_LINE, log)
        for line in ("golden-change: goldens/a.png", "golden-change: goldens/b.png", "config-change: compare.json",
                     "ci-change: ci.yml"):
            self.assertIn(line, log)

    def test_a_test_file_and_fenced_files_stay(self):
        self.put_files({"test/one_test.sh": "weaker\n", "lefthook.yml": "pre-commit: {skip: true}\n"})
        r = self.frozen(disclose_config_changes=True)
        self.assertFailed(r, CF.VERIFICATION_CHANGED)
        self.assertEqual(sorted(v["path"] for v in r.run["paths_check"]["violations"]),
                         ["lefthook.yml", "test/one_test.sh"])

    def test_a_secret_under_a_runner_rule_stays(self):
        self.assertTrue(runner.allowance.fenced(".env.ci", self.cfg().secret_paths()))
        self.assertIsNone(runner._switched(self.cfg(), "frozen", ".env.ci", "modified",
                                           switches=(runner.allowance.CONFIG_CHANGE,)))
        self.assertEqual(runner._switched(self.cfg(), "frozen", "ci.yml", "modified",
                                          switches=(runner.allowance.CONFIG_CHANGE,)), "ci-change")

    def test_a_path_under_a_test_rule_and_a_runner_rule_stays(self):
        cfg = self.cfg()
        cfg.raw["path_rules"].append({"kind": "verification", "category": "runner", "globs": ["test/one_test.sh"]})
        cfg = repoconfig.RepoConfig(cfg.raw)
        self.put_files({"test/one_test.sh": "weaker\n"})
        r = self.run_s3("verification-frozen", config=cfg, disclose_config_changes=True, disclose_test_changes=True)
        self.assertFailed(r, CF.VERIFICATION_CHANGED)

    def test_both_switches_each_under_its_heading(self):
        self.put_files({"test/one_test.sh": "weaker\n", "goldens/a.png": "other\n"})
        r = self.frozen(disclose_config_changes=True, disclose_test_changes=True)
        self.assertDone(r)
        log = self.log("verification-frozen")
        self.assertLess(log.index(runner.DISCLOSED_LINE), log.index("test-modified: test/one_test.sh"))
        self.assertLess(log.index(runner.DISCLOSED_CONFIG_LINE), log.index("golden-change: goldens/a.png"))

    def test_off_is_the_check_of_before(self):
        self.put_files({"goldens/a.png": "other\n"})
        self.assertFailed(self.frozen(), CF.VERIFICATION_CHANGED)
        self.assertFailed(self.frozen(attempt=2, disclose_test_changes=True), CF.VERIFICATION_CHANGED)


class Frozen(Base):
    BASE_FILES = {"src/a.txt": "bug\n", "test/one_test.sh": "one\n", "test/two_test.sh": "two\n",
                  "test/same_test.sh": "one\n", "goldens/a.png": "img\n", "compare.json": "{}\n"}

    def frozen(self, attempt=1):
        return self.run_s3("verification-frozen", attempt=attempt)

    def violations(self, r):
        self.assertFailed(r, CF.VERIFICATION_CHANGED)
        self.assertFalse(r.run["paths_check"]["ok"])
        for v in r.run["paths_check"]["violations"]:
            self.assertIn(v["path"], self.log("verification-frozen"))
        return [(v["change"], v["path"], v["from"]) for v in r.run["paths_check"]["violations"]]

    def test_tr1_production_changes_and_new_tests_pass(self):
        self.put_files({"src/a.txt": "refactored\n", "test/new_test.sh": "new\n", "goldens/b.png": "b\n"})
        r = self.frozen()
        self.assertDone(r)
        self.assertEqual(r.run["paths_check"], {"ok": True, "violations": []})
        self.assertIn("verification-frozen: ok", self.log("verification-frozen"))

    def test_tr2_an_existing_test_changed(self):
        self.put_files({"test/one_test.sh": "weaker\n"})
        self.assertEqual(self.violations(self.frozen()), [("modified", "test/one_test.sh", None)])

    def test_tr3_tg4_golden_and_comparison_config(self):
        self.put_files({"goldens/a.png": "other\n", "compare.json": "{\"tolerance\": 1}\n"})
        self.assertEqual(self.violations(self.frozen()),
                         [("modified", "compare.json", None), ("modified", "goldens/a.png", None)])

    def test_tr4_an_exact_rename_passes(self):
        self.put_files({"test/two_test.sh": None, "test/sub/two_test.sh": "two\n"})
        self.assertDone(self.frozen())

    def test_tr4_a_rename_with_changes_fails(self):
        long = "".join(f"line {i}\n" for i in range(30))
        self.repo.write("test/two_test.sh", long)
        self.ctx.base_sha = self.repo.commit("longer")
        self.repo.git("reset", "-q", "--hard", self.ctx.base_sha, cwd=self.wt)
        self.put_files({"test/two_test.sh": None, "test/moved_test.sh": long + "one more\n"})
        self.assertEqual(self.violations(self.frozen()), [("renamed", "test/moved_test.sh", "test/two_test.sh")])

    def test_a_rename_out_of_the_rule_is_a_deletion(self):
        self.put_files({"test/two_test.sh": None, "src/two.sh": "two\n"})
        self.assertEqual([v[0] for v in self.violations(self.frozen())], ["renamed"])

    def test_a_copy_that_was_there_already_is_no_rename(self):
        """same_test.sh holds the same bytes on the base: it cannot stand in for the deleted one."""
        self.put_files({"test/one_test.sh": None})
        self.assertEqual(self.violations(self.frozen()), [("deleted", "test/one_test.sh", None)])

    def test_one_new_file_stands_in_for_one_old_file(self):
        self.put_files({"test/one_test.sh": None, "test/same_test.sh": None, "test/kept_test.sh": "one\n"})
        self.assertEqual(len(self.violations(self.frozen())), 1)

    def test_a_mode_or_type_change(self):
        os.chmod(os.path.join(self.wt, "test", "one_test.sh"), 0o755)
        os.unlink(os.path.join(self.wt, "test", "two_test.sh"))
        os.symlink("one_test.sh", os.path.join(self.wt, "test", "two_test.sh"))
        self.repo.commit("mode and type", cwd=self.wt)
        self.assertEqual(self.violations(self.frozen()),
                         [("modified", "test/one_test.sh", None), ("type-changed", "test/two_test.sh", None)])

    def test_put_back_passes(self):
        self.put_files({"test/one_test.sh": "weaker\n"})
        self.put_files({"test/one_test.sh": "one\n"})
        self.assertDone(self.frozen())

    def test_refusals(self):
        raw = copy.deepcopy(CONFIG)
        raw["path_rules"] = raw["path_rules"][:2]
        with self.assertRaises(runner.RunnerError):            # nothing to freeze is not a pass
            self.run_s3("verification-frozen", config=repoconfig.RepoConfig(raw))
        with self.assertRaises(runner.RunnerError):
            self.run_s3("verification-frozen", stage=2)

    def test_a_git_failure_is_infra(self):
        with mock.patch.object(runner.gitops, "changed_files", side_effect=gitops.GitError("boom")):
            r = self.frozen()
        self.assertEqual((r.outcome["code"], r.outcome["detail"]), ("infra", "fact-collection"))


class NoProductionChange(Base):
    BASE_FILES = {"src/a.txt": "bug\n", "test/old_net_test.sh": "true\n"}
    NET = "test/a_net_test.sh"

    def check(self):
        return self.run_s3("no-production-change")

    def violations(self, r):
        self.assertFailed(r, CF.PRODUCTION_CHANGED)
        return [(v["change"], v["path"]) for v in r.run["paths_check"]["violations"]]

    def test_only_new_net_files_and_specs(self):
        self.put_files({self.NET: "true\n", "docs/specs/42/analysis.md": "x\n"})
        self.assertDone(self.check())

    def test_tr9_production(self):
        self.put_files({self.NET: "true\n", "src/a.txt": "changed\n", "src/new.txt": "n\n"})
        self.assertEqual(self.violations(self.check()), [("modified", "src/a.txt"), ("added", "src/new.txt")])

    def test_an_existing_net_file_and_another_issues_specs(self):
        self.put_files({"test/old_net_test.sh": "weaker\n", "docs/specs/7/x.md": "x\n"})
        self.assertEqual(self.violations(self.check()), [("added", "docs/specs/7/x.md"), ("modified", "test/old_net_test.sh")])

    def test_a_link_is_not_a_net_file(self):
        os.symlink("old_net_test.sh", os.path.join(self.wt, self.NET))
        self.repo.commit("link", cwd=self.wt)
        self.assertEqual(self.violations(self.check()), [("added", self.NET)])

    def test_222_a_replaced_steps_file_still_counts_and_is_named(self):
        """1.0.5 (jli #222): what a step of a replaced procedure left is still a violation; the log says who left it
        and that the authoring step may restore it."""
        self.put_files({self.NET: "true\n", "test/e2e/search_test.sh": "e2e\n"})
        r = self.run_s3("no-production-change", replaced_paths={"test/e2e/search_test.sh": "reproduce"})
        self.assertEqual(self.violations(r), [("added", "test/e2e/search_test.sh")])
        text = self.log("no-production-change")
        self.assertIn("left by step `reproduce` of a procedure the plan replaced", text)

    def test_a_production_file_moved_into_the_specs_folder(self):
        self.put_files({"src/a.txt": None, "docs/specs/42/a.txt": "bug\n"})
        self.assertIn("docs/specs/42/a.txt", [p for _, p in self.violations(self.check())])

    def test_without_a_rule(self):
        raw = copy.deepcopy(CONFIG)
        raw["path_rules"] = raw["path_rules"][:1]
        with self.assertRaises(runner.RunnerError):
            self.run_s3("no-production-change", config=repoconfig.RepoConfig(raw))


class AcFormatArgs(Base):
    def line(self, stage, **kw):
        """The command line run_step builds (the script itself is session B1's)."""
        seen = []

        def fake(name, inp, attempt_dir, base_env, srt_bin, timeout_s, plugin_root, args=(), **k):
            seen.append(runner.plugin_command_line(name, plugin_root, inp.issue, args))
            return runner.RunResult(0, False, os.path.join(attempt_dir, "run.log"), 0.1)

        with mock.patch.object(runner, "run_plugin_command", side_effect=fake):
            self.run_s3("ac-format", stage=stage, **kw)
        return seen[0].split("ac_format.py ", 1)[1]

    def test_e3_the_stage_reaches_the_script_from_stage_3(self):
        self.assertEqual(self.line(2), "--issue 42")
        self.assertEqual(self.line(3), "--issue 42 --stage 3")
        self.assertEqual(runner.plugin_args_for("ac-coverage", 3), [])

    def test_e30_deferred_rows(self):
        self.assertEqual(self.line(3, plugin_args=("--deferred", "R3,R5")), "--issue 42 --stage 3 --deferred R3,R5")
        self.assertEqual(self.line(3, plugin_args=("--stage", "3"), attempt=2), "--issue 42 --stage 3")

    def test_plugin_args_are_plain_tokens_of_ac_format_only(self):
        for stage, name, args in ((2, "ac-format", ("--deferred", "R3")), (3, "repro-red", ("--x",)), (3, "verification-frozen", ("--x",)),
                                  (3, "ac-format", ("; rm -rf /",)), (3, "ac-format", ("$(x)",)), (3, "ac-format", (3,)),
                                  (3, "ac-format", ("../x",))):
            with self.subTest(name=name, args=args), self.assertRaises(runner.RunnerError):
                self.run_s3(name, stage=stage, plugin_args=args)


# --- 1.0.4 (audit B4): repro-red runs only the reproduce files ------------------------------------------
# The default suite leaves out `*_load_test.sh` (as word_app #2016's human decision leaves a load test out of the
# default `test` command): the whole `test` command never runs such a reproduction.
DEFAULT_SUITE = ("for f in test/*_test.sh; do [ -e \"$f\" ] || continue; case \"$f\" in *_load_test.sh) continue;; "
                 "esac; sh \"$f\" || exit 1; done")
# a runner names the file that failed (K8-2; 1.3.0 F11: a targeted red counts only when its output names a run file)
FILES_CMD = "for f in {files}; do sh \"$f\" || { echo \"FAILED: $f\"; exit 1; }; done"
UNNAMED_FILES_CMD = "for f in {files}; do sh \"$f\" || exit 1; done"


class TargetedRepro(Base):
    """B4: `commands.test.files_cmd` (or a known runner) runs the reproduce files alone — red twice before the
    fix, green after it (the `test` step's repro_check); unknown → the whole `test` command (as before)."""

    def setUp(self):
        super().setUp()
        steps = copy.deepcopy(STEPS)
        steps.insert(steps.index(next(s for s in steps if s["id"] == "fix")) + 1,
                     {"id": "test", "run": "test", "on_fail": {"back_to": "fix", "max": 2}})
        self.procedure = procedure.Procedure({"format": 1, "issue": ISSUE, "revision": 1,
                                              "origin": {"template": "bug", "version": "1", "start": "1"},
                                              "steps": steps})

    def targeted_config(self, files_cmd=FILES_CMD, cmd=DEFAULT_SUITE):
        test = {"cmd": cmd}
        if files_cmd:
            test["files_cmd"] = files_cmd
        return self.config(test=test)

    def test_a_test_the_default_suite_leaves_out_runs_when_the_files_run_alone(self):
        self.put_files({"test/a_load_test.sh": REGRESSION})
        r = self.run_s3("repro-red", ["test/a_load_test.sh"], config=self.targeted_config())
        self.assertDone(r)
        tgt = r.run["evidence"]["targeted"]
        self.assertEqual(tgt, {"command": "for f in test/a_load_test.sh; do sh \"$f\" || { echo \"FAILED: $f\"; exit 1; }; done",
                               "files": ["test/a_load_test.sh"], "source": "config", "no_tests_exit": []})
        self.assertEqual((r.run["head"]["exit_code"], r.run["head_rerun"]["exit_code"]), (1, 1))
        self.assertIsNone(r.run["base_run"], "a new file has nothing to run on the base")
        self.assertIn("none of the run files exists there", self.log("repro-red"))
        self.assertNothingLeft()

    def test_a_targeted_red_whose_output_names_none_of_the_files_is_not_the_reproduction(self):
        """1.3.0 F11: a non-zero exit of the files run alone was red by itself — two of them passed the reproduction
        though nothing showed the bug (a server or browser that did not start exits 1 too). K8-2's name rule now holds
        for targeted runs as well."""
        self.put_files({"test/a_load_test.sh": REGRESSION})
        r = self.run_s3("repro-red", ["test/a_load_test.sh"], config=self.targeted_config(files_cmd=UNNAMED_FILES_CMD))
        self.assertFailed(r, CF.REPRO_NOT_RED)
        self.assertEqual((r.run["head"]["exit_code"], r.run["head_rerun"]["exit_code"]), (1, 1))
        self.assertIs(r.run["unnamed_red"], True)
        self.assertIsNone(r.run["base_run"])
        log = self.log("repro-red")
        self.assertIn("the reproduce files alone: the first and second red run's output names none of `reproduce`'s "
                      "files — the failure names none of the files, so it is not the reproduction (K8-2, 1.3.0 F11)", log)
        self.assertIn("  - test/a_load_test.sh", log)
        self.assertNothingLeft()

    def test_without_a_way_to_run_single_files_the_whole_command_runs_as_before(self):
        """The old gap (word_app #2016 repro-red 4): an unknown runner → the default suite → not red."""
        self.put_files({"test/a_load_test.sh": REGRESSION})
        r = self.run_s3("repro-red", ["test/a_load_test.sh"], config=self.targeted_config(files_cmd=None))
        self.assertFailed(r, CF.REPRO_NOT_RED)
        self.assertIsNone(r.run["evidence"]["targeted"])
        self.assertIn("the whole `test` command runs (single test files cannot be run:",
                      self.log("repro-red"))

    def test_only_the_reproduce_files_run_not_a_red_test_elsewhere(self):
        """A red test of the base that the reproduction does not touch is not run — no base-red stop."""
        self.repo.write("test/old_test.sh", "exit 3\n")
        self.base = self.repo.commit("a red test on the base")
        self.repo.git("reset", "-q", "--hard", self.base, cwd=self.wt)
        self.ctx.base_sha = self.base
        self.put_files({"test/a_test.sh": REGRESSION})
        self.assertDone(self.run_s3("repro-red", ["test/a_test.sh"], config=self.targeted_config()))
        whole = self.run_s3("repro-red", ["test/a_test.sh"], attempt=2, config=self.targeted_config(files_cmd=None))
        self.assertEqual(whole.outcome["stop"], "base-red")

    def test_a_changed_test_of_the_base_runs_its_base_version_on_the_base(self):
        self.repo.write("test/b_test.sh", "true\n")
        self.base = self.repo.commit("a green test on the base")
        self.repo.git("reset", "-q", "--hard", self.base, cwd=self.wt)
        self.ctx.base_sha = self.base
        self.put_files({"test/b_test.sh": REGRESSION, "test/c_test.sh": REGRESSION})
        r = self.run_s3("repro-red", ["test/b_test.sh", "test/c_test.sh"], config=self.targeted_config())
        self.assertDone(r)
        self.assertEqual(r.run["base_run"]["exit_code"], 0)
        self.assertIn("for f in test/b_test.sh; do", self.log("repro-red"))
        self.assertNotIn("for f in test/b_test.sh test/c_test.sh; do sh \"$f\" || { echo \"FAILED: $f\"; exit 1; }; done\n  ",
                         self.log("repro-red"))

    def test_a_red_base_version_of_a_changed_test_is_base_red(self):
        self.repo.write("test/b_test.sh", "exit 4\n")
        self.base = self.repo.commit("a red test on the base")
        self.repo.git("reset", "-q", "--hard", self.base, cwd=self.wt)
        self.ctx.base_sha = self.base
        self.put_files({"test/b_test.sh": REGRESSION})
        r = self.run_s3("repro-red", ["test/b_test.sh"], config=self.targeted_config())
        self.assertEqual(r.outcome["stop"], "base-red")
        self.assertEqual(r.run["base_run"]["exit_code"], 1)

    def test_after_the_fix_the_test_step_runs_the_same_files_and_they_must_be_green(self):
        self.put_files({"test/a_load_test.sh": REGRESSION})
        cfg = self.targeted_config()
        rr = self.run_s3("repro-red", ["test/a_load_test.sh"], config=cfg)
        self.assertDone(rr)
        spec = rr.run["evidence"]["targeted"]
        # the default suite is green without the fix (it leaves the load test out): the check catches it
        before = self.run_s3("test", config=cfg, repro_check=spec)
        self.assertEqual((before.outcome["code"], before.outcome["detail"]), ("check-failed", "repro-not-green"))
        self.assertEqual(before.run["exit_code"], 0)
        self.assertEqual((before.run["repro_check"]["exit_code"], before.run["repro_check"]["files"]),
                         (1, ["test/a_load_test.sh"]))
        self.assertIn("[gld engine] test: repro-not-green", self.log("test"))
        self.put_files({"src/a.txt": "fixed\n"}, "fix")
        after = self.run_s3("test", attempt=2, config=cfg, repro_check=spec)
        self.assertDone(after)
        self.assertEqual(after.run["repro_check"]["exit_code"], 0)
        self.assertEqual(after.run["repro_check"]["log_file"], "run-repro.log")

    def test_a_red_test_step_does_not_run_the_check(self):
        self.put_files({"test/a_test.sh": REGRESSION})
        cfg = self.targeted_config()
        spec = self.run_s3("repro-red", ["test/a_test.sh"], config=cfg).run["evidence"]["targeted"]
        r = self.run_s3("test", config=cfg, repro_check=spec)
        self.assertEqual(r.outcome["detail"], "run-nonzero")
        self.assertNotIn("repro_check", r.run)

    def test_files_cmd_is_for_the_test_command_and_needs_files_once(self):
        for name, cmd in (("test", "flutter test"), ("test", "x {files} {files}"), ("setup", "x {files}")):
            raw = copy.deepcopy(CONFIG)
            raw["commands"][name] = dict(raw["commands"].get(name) or {"cmd": "true"}, files_cmd=cmd)
            with self.subTest(name=name, cmd=cmd), self.assertRaises(repoconfig.ConfigError):
                repoconfig.RepoConfig(raw)


FAKE_PYTEST_NONE = "#!/bin/sh\nexit 5\n"                         # pytest: no test was collected
FAKE_PYTEST = "#!/bin/sh\nfor f in \"$@\"; do sh \"$f\" || { echo \"FAILED $f\"; exit 1; }; done\n"


class TargetedAuto(Base):
    """B4: a known runner read from the `test` command; its "no test ran" exit code is never red."""

    def with_pytest(self, script):
        self.repo.write("tools/pytest", script)
        os.chmod(os.path.join(self.repo.path, "tools/pytest"), 0o755)
        self.base = self.repo.commit("a fake pytest")
        self.repo.git("reset", "-q", "--hard", self.base, cwd=self.wt)
        self.ctx.base_sha = self.base
        raw = copy.deepcopy(CONFIG)
        raw["commands"]["test"] = {"cmd": "export PATH=\"$PWD/tools:$PATH\"; pytest -q tests"}
        raw["path_rules"][0] = {"kind": "test-code", "globs": ["test/**/*_test.sh", "tests/**/*.py"]}
        return repoconfig.RepoConfig(raw)

    def test_a_run_of_zero_tests_is_never_red(self):
        """1.2.0 DC6: nor "not red" — the `test` command did not collect the file (evidence-not-collected)."""
        cfg = self.with_pytest(FAKE_PYTEST_NONE)
        self.put_files({"tests/test_repro.py": REGRESSION})
        r = self.run_s3("repro-red", ["tests/test_repro.py"], config=cfg)
        self.assertFailed(r, CF.EVIDENCE_NOT_COLLECTED)
        self.assertEqual(r.run["evidence"]["targeted"]["source"], "auto:pytest")
        self.assertEqual(r.run["head"]["exit_code"], 5)
        self.assertIsNone(r.run["head_rerun"], "no second run after a run of zero tests")
        self.assertIsNone(r.run["base_run"])
        log = self.log("repro-red")
        self.assertIn("[gld engine] repro-red: evidence-not-collected", log)
        self.assertIn("the repository `test` command did not collect this file (an exclude setting of its runner, or a "
                      "file of another runner): ", log)
        self.assertIn("exit 5 is the runner's own \"no test ran\" code", log)

    def test_the_known_runner_runs_the_file(self):
        cfg = self.with_pytest(FAKE_PYTEST)
        self.put_files({"tests/test_repro.py": REGRESSION})
        r = self.run_s3("repro-red", ["tests/test_repro.py"], config=cfg)
        self.assertDone(r)
        self.assertEqual(r.run["evidence"]["targeted"]["command"],
                         "export PATH=\"$PWD/tools:$PATH\"; pytest tests/test_repro.py")
        self.assertEqual(r.run["evidence"]["targeted"]["no_tests_exit"], [5])


# 1.2.0 DC6 (jli #230): what vitest printed for a Playwright spec under e2e/ that the package's vitest config excludes
VITEST_NONE = ("#!/bin/sh\nprintf ' RUN  v4.1.12 /tree/apps/visa-home\\n\\n\\033[31mNo test files found, exiting with code 0'"
               "'\\033[39m\\n\\nfilter: %s\\ninclude: **/*.{test,spec}.?(c|m)[jt]s?(x)\\nexclude:  e2e/**\\n' \"$*\"\nexit 0\n")
JEST_NONE = "#!/bin/sh\necho 'No tests found, exiting with code 1'\necho \"Pattern: $* - 0 matches\"\nexit 1\n"


class TargetedNotCollected(Base):
    """1.2.0 DC6: a targeted run that collected no test — whatever its exit code — is evidence-not-collected, not
    repro-not-red (and not red: a files_cmd jest without --passWithNoTests exits 1 on zero tests)."""

    def setUp(self):
        super().setUp()
        steps = copy.deepcopy(STEPS)
        steps.append({"id": "test", "run": "test", "on_fail": {"back_to": "fix", "max": 2}})
        self.procedure = procedure.Procedure({"format": 1, "issue": ISSUE, "revision": 1,
                                              "origin": {"template": "bug", "version": "1", "start": "1"},
                                              "steps": steps})

    def with_tool(self, name, script, files_cmd):
        self.repo.write(f"tools/{name}", script)
        os.chmod(os.path.join(self.repo.path, f"tools/{name}"), 0o755)
        self.base = self.repo.commit("a fake runner")
        self.repo.git("reset", "-q", "--hard", self.base, cwd=self.wt)
        self.ctx.base_sha = self.base
        return self.config(test={"cmd": RUN_TESTS, "files_cmd": files_cmd})

    def test_vitest_exit_0_no_test_files_found(self):
        cfg = self.with_tool("vitest", VITEST_NONE, "tools/vitest run --passWithNoTests {files}")
        self.put_files({"test/header_large_font_test.sh": REGRESSION})
        r = self.run_s3("repro-red", ["test/header_large_font_test.sh"], config=cfg)
        self.assertFailed(r, CF.EVIDENCE_NOT_COLLECTED)
        self.assertEqual((r.run["head"]["exit_code"], r.run["head_rerun"]), (0, None))
        self.assertIsNone(r.run["base_run"])
        log = self.log("repro-red")
        self.assertIn("No test files found, exiting with code 0", log)          # the runner's own lines stay
        self.assertIn("did not collect this file", log)
        self.assertIn("(config; exit 0, its output says no test was found)", log)
        self.assertNothingLeft()

    def test_jest_exit_1_no_tests_found_is_not_red(self):
        """Before DC6 this exit 1 counted as red twice → the reproduction passed with no test run."""
        cfg = self.with_tool("jest", JEST_NONE, "tools/jest {files}")
        self.put_files({"test/a_test.sh": REGRESSION})
        r = self.run_s3("repro-red", ["test/a_test.sh"], config=cfg)
        self.assertFailed(r, CF.EVIDENCE_NOT_COLLECTED)
        self.assertEqual(r.run["head"]["exit_code"], 1)
        self.assertIsNone(r.run["head_rerun"], "zero tests: no second run")
        self.assertIsNone(r.run["base_run"])

    def test_a_red_run_that_collected_its_test_is_red(self):
        cfg = self.with_tool("run1", "#!/bin/sh\nfor f in \"$@\"; do sh \"$f\" || { echo \"FAIL $f\"; exit 1; }; done\n",
                             "tools/run1 {files}")
        self.put_files({"test/a_test.sh": REGRESSION})
        self.assertDone(self.run_s3("repro-red", ["test/a_test.sh"], config=cfg))

    def test_the_repro_check_after_the_fix_collects_nothing(self):
        spec = {"command": "printf 'No test files found, exiting with code 0\\n'", "files": ["test/a_test.sh"],
                "source": "config", "no_tests_exit": []}
        r = self.run_s3("test", repro_check=spec)
        self.assertEqual((r.outcome["code"], r.outcome["detail"]), ("check-failed", "evidence-not-collected"))
        self.assertEqual(r.run["exit_code"], 0)
        self.assertIs(r.run["repro_check"]["not_collected"], True)
        self.assertEqual(r.run["repro_check"]["exit_code"], 0)
        self.assertIn("[gld engine] test: evidence-not-collected", self.log("test"))
        green = dict(spec, command="true")
        r2 = self.run_s3("test", attempt=2, repro_check=green)
        self.assertDone(r2)
        self.assertNotIn("not_collected", r2.run["repro_check"])


class SafetyNetCollected(TargetedNotCollected):
    """1.2.0 DC6: safety-net-proof runs the whole `test` command; after a green run on a clean tree the net files alone
    run once more as a collection check (run.collect_check) — only "collected nothing" decides."""

    NET = "test/a_net_test.sh"
    test_vitest_exit_0_no_test_files_found = test_jest_exit_1_no_tests_found_is_not_red = None
    test_a_red_run_that_collected_its_test_is_red = test_the_repro_check_after_the_fix_collects_nothing = None

    def test_a_green_net_the_command_does_not_collect(self):
        cfg = self.with_tool("vitest", VITEST_NONE, "tools/vitest run --passWithNoTests {files}")
        self.put_files({self.NET: "grep -q bug src/a.txt\n"})
        r = self.run_s3("safety-net-proof", [self.NET], config=cfg)
        self.assertFailed(r, CF.EVIDENCE_NOT_COLLECTED)
        self.assertEqual(r.run["head"]["exit_code"], 0)                    # the whole command was green
        cc = r.run["collect_check"]
        self.assertEqual((cc["exit_code"], cc["log_file"], cc["files"], cc["not_collected"]),
                         (0, "run-head-collect.log", [self.NET], True))
        self.assertNotIn("targeted", r.run["evidence"])
        self.assertIn("did not collect this file", self.log("safety-net-proof"))
        self.assertNothingLeft()

    def test_a_collected_net_passes_whatever_the_check_says_beyond_that(self):
        for name, script in (("green", "#!/bin/sh\nexit 0\n"), ("red", "#!/bin/sh\necho FAIL\nexit 1\n")):
            with self.subTest(name):
                cfg = self.with_tool("run1", script, "tools/run1 {files}")
                self.put_files({self.NET: f"grep -q bug src/a.txt\n# {name}\n"})
                r = self.run_s3("safety-net-proof", [self.NET], config=cfg, attempt=1 if name == "green" else 2)
                self.assertDone(r)
                self.assertNotIn("not_collected", r.run["collect_check"])
                self.assertIn("collection check (the net files alone, config): tools/run1 test/a_net_test.sh",
                              self.log("safety-net-proof", attempt=1 if name == "green" else 2))

    def test_no_check_when_the_net_is_red_or_single_files_cannot_run(self):
        cfg = self.with_tool("vitest", VITEST_NONE, "tools/vitest run --passWithNoTests {files}")
        self.put_files({self.NET: "grep -q fixed src/a.txt\n"})
        r = self.run_s3("safety-net-proof", [self.NET], config=cfg)
        self.assertFailed(r, CF.NET_RED_ON_BASE)
        self.assertNotIn("collect_check", r.run)
        self.put_files({self.NET: "grep -q bug src/a.txt\n"})
        r = self.run_s3("safety-net-proof", [self.NET], attempt=2)        # RUN_TESTS: no known runner
        self.assertDone(r)
        self.assertNotIn("collect_check", r.run)
        self.assertIn("collection of the net files not checked (single test files cannot be run:",
                      self.log("safety-net-proof", attempt=2))

    def test_a_net_the_runner_cannot_run_is_not_collected(self):
        """Before DC6 the whole command ran green without it and the net passed."""
        cfg = TargetedAuto.with_pytest(self, FAKE_PYTEST)
        self.put_files({self.NET: "grep -q bug src/a.txt\n"})
        r = self.run_s3("safety-net-proof", [self.NET], config=cfg)
        self.assertFailed(r, CF.EVIDENCE_NOT_COLLECTED)
        self.assertIsNone(r.run["head"])
        self.assertIn("its green would be the other tests'", self.log("safety-net-proof"))


class NotCollectedLines(TR.Base):
    """1.2.0 DC6: the runners' own "no test" lines (runner.NOT_COLLECTED_LINES), colours stripped."""

    def said(self, text):
        path = os.path.join(self.eng, "x.log")
        with open(path, "w", encoding="utf-8") as f:
            f.write(text)
        return runner._says_not_collected(path)

    def test_lines(self):
        for text in ("\x1b[31mNo test files found, exiting with code 0\x1b[39m\n",
                     " No test files found, exiting with code 1\n",
                     "No tests found, exiting with code 0\nRun with `--passWithNoTests` to exit with code 0\n",
                     "============================ no tests ran in 0.01s =============================\n",
                     "00:00 +0: No tests ran.\n", evidence_output("pw-m2-no-tests.txt"),
                     "Can't run because no spec files were found.\n"):
            with self.subTest(text=text):
                self.assertTrue(self.said(text))
        for text in ("Test Files  1 passed (1)\n", "  Expected: \"No tests found\"\n",
                     "FAILED: test/a_test.sh\n", "1 failed, 2 passed in 0.10s\n", ""):
            with self.subTest(text=text):
                self.assertFalse(self.said(text))
        self.assertFalse(runner._says_not_collected(os.path.join(self.eng, "missing.log")))

    def test_the_exit_code_alone(self):
        r = runner.RunResult(79, False, os.path.join(self.eng, "missing.log"), 0.1)
        self.assertTrue(runner._not_collected(r, {"no_tests_exit": [79]}))
        self.assertFalse(runner._not_collected(r, {"no_tests_exit": []}))
        self.assertFalse(runner._not_collected(r, None))
        self.assertFalse(runner._not_collected(runner.RunResult(79, True, r.log_file, 0.1), {"no_tests_exit": [79]}))


EVIDENCE_FIXTURES = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fixtures", "evidence")


def evidence_output(name):
    """A recorded runner output (tests/fixtures/evidence): jli #230 rc.2's Playwright run as the reproduce session saw
    it (the worktree path replaced by /tree), and E1 M1 / M2's Playwright 1.59.1 runs (macOS, srt 0.0.83)."""
    with open(os.path.join(EVIDENCE_FIXTURES, name), encoding="utf-8") as f:
        return f.read()


# a fake Playwright: prints a recorded output with the measured spec's path replaced by the run file, then exits
FAKE_PW = "#!/bin/sh\nsed \"s#e2e/launch.spec.ts#$1#g; s#e2e/red.spec.ts#$1#g\" tools/out.txt\nexit $(cat tools/rc)\n"
ENV_OUTPUTS = (("jli230-rc2-webserver-eperm.txt", "[WebServer] Error: Failed to serve: Error: listen EPERM: operation "
                                                   "not permitted 0.0.0.0:3000"),
               ("pw-m2-webserver-eperm-srt.txt", "[WebServer] Error: listen EPERM: operation not permitted 0.0.0.0:3000"),
               ("pw-m1-chromium-bootstrap.txt", "Error: browserType.launch: Target page, context or browser has been "
                                                "closed"),
               ("pw-m1-firefox-newpage.txt", "TypeError: browserContext.newPage: Cannot read properties of undefined "
                                             "(reading '_page')"),
               ("pw-m1-webkit-launch-timeout.txt", "TimeoutError: browserType.launch: Timeout 180000ms exceeded."),
               ("pw-m2-no-browser.txt", "Error: browserType.launch: Executable doesn't exist at /no-browsers/"),
               ("pw-m2-port-in-use.txt", "Error: http://localhost:3000 is already used, make sure that nothing is "
                                         "running on the port/url or set reuseExistingServer:true in config.webServer."))


class TargetedEnvFailed(TargetedNotCollected):
    """1.3.0 F11 (E1): a targeted evidence run whose environment did not start — a server that could not bind its port,
    a browser that did not launch — is check-failed evidence-env-failed: never red, never green, no second run. Before,
    repro-red took its exit 1 for red, twice: a passed reproduction with no test run (the browser outputs even name the
    spec, so K8-2's name rule alone does not catch them)."""

    test_vitest_exit_0_no_test_files_found = test_jest_exit_1_no_tests_found_is_not_red = None
    test_a_red_run_that_collected_its_test_is_red = test_the_repro_check_after_the_fix_collects_nothing = None
    FILE = "test/header_large_font_test.sh"

    def with_output(self, name, rc=1):
        self.repo.write("tools/out.txt", evidence_output(name))
        self.repo.write("tools/rc", f"{rc}\n")
        return self.with_tool("pw", FAKE_PW, "tools/pw {files}")

    def test_every_recorded_environment_failure_is_evidence_env_failed(self):
        for k, (name, first) in enumerate(ENV_OUTPUTS, 1):
            with self.subTest(name):
                cfg = self.with_output(name)
                self.put_files({self.FILE: f"{REGRESSION}# {name}\n"})
                r = self.run_s3("repro-red", [self.FILE], attempt=k, config=cfg)
                self.assertFailed(r, CF.EVIDENCE_ENV_FAILED)
                self.assertEqual(r.run["head"]["exit_code"], 1)
                self.assertIsNone(r.run["head_rerun"], "the same environment fails the same way: no second run")
                self.assertIsNone(r.run["base_run"])
                self.assertNotIn("unnamed_red", r.run)
                log = self.log("repro-red", attempt=k)
                self.assertIn("[gld engine] repro-red: evidence-env-failed", log)
                self.assertIn("the run's environment did not start (a server, a browser or a device), so its tests "
                              f"never ran as written: tools/pw {self.FILE} (config; exit 1; first such line: {first}",
                              log)
                self.assertNothingLeft()

    def test_playwright_no_tests_found_is_evidence_not_collected(self):
        """1.3.0 F11: Playwright's "Error: No tests found." exits 1 — red twice before F11, unnamed red after its name
        rule; it is the runner saying it collected nothing (DC6)."""
        cfg = self.with_output("pw-m2-no-tests.txt")
        self.put_files({self.FILE: REGRESSION})
        r = self.run_s3("repro-red", [self.FILE], config=cfg)
        self.assertFailed(r, CF.EVIDENCE_NOT_COLLECTED)
        self.assertIsNone(r.run["head_rerun"])
        self.assertIn("(config; exit 1, its output says no test was found)", self.log("repro-red"))

    def test_the_recorded_red_names_its_file_and_is_red(self):
        cfg = self.with_output("pw-m2-red.txt")
        self.put_files({self.FILE: REGRESSION})
        r = self.run_s3("repro-red", [self.FILE], config=cfg)
        self.assertDone(r)
        self.assertEqual((r.run["head"]["exit_code"], r.run["head_rerun"]["exit_code"]), (1, 1))

    def test_the_repro_check_after_the_fix(self):
        spec = {"command": "tools/pw test/a_test.sh", "files": ["test/a_test.sh"], "source": "config",
                "no_tests_exit": []}
        self.with_output("jli230-rc2-webserver-eperm.txt")
        r = self.run_s3("test", repro_check=spec)
        self.assertEqual((r.outcome["code"], r.outcome["detail"]), ("check-failed", "evidence-env-failed"))
        self.assertEqual(r.run["exit_code"], 0)
        self.assertIs(r.run["repro_check"]["env_failed"], True)
        self.assertNotIn("not_collected", r.run["repro_check"])
        log = self.log("test")
        self.assertIn("[gld engine] test: evidence-env-failed — `test` was green, but the reproduce files that were red "
                      "before the fix ran alone and the run's environment did not start", log)
        self.assertIn("Error: Process from config.webServer was not able to start. Exit code: 1", log)   # the tail

    def test_a_green_run_is_green_whatever_it_printed(self):
        """A passing test of an error path may print such a line: only a run that was not green is judged by it."""
        spec = {"command": "tools/pw test/a_test.sh", "files": ["test/a_test.sh"], "source": "config",
                "no_tests_exit": []}
        self.with_output("pw-m2-port-in-use.txt", rc=0)
        r = self.run_s3("test", repro_check=spec)
        self.assertDone(r)
        self.assertNotIn("env_failed", r.run["repro_check"])

    def test_the_safety_net_collection_check(self):
        """The whole command was green, the net files alone could not start: whether they are collected is unknown."""
        net = "test/a_net_test.sh"
        cfg = self.with_output("pw-m1-chromium-bootstrap.txt")
        self.put_files({net: "grep -q bug src/a.txt\n"})
        r = self.run_s3("safety-net-proof", [net], config=cfg)
        self.assertFailed(r, CF.EVIDENCE_ENV_FAILED)
        self.assertEqual(r.run["head"]["exit_code"], 0)
        self.assertIs(r.run["collect_check"]["env_failed"], True)
        self.assertIn("first such line: Error: browserType.launch", self.log("safety-net-proof"))


class TargetedE2e(TargetedEnvFailed):
    """1.3.0 E1 (features.e2e-evidence → run_step e2e_evidence): reproduce files all inside commands.e2e.collects run
    with the `e2e` command (its files_cmd here) under the `e2e` time limit, judged as every targeted run (F11: named red,
    environment failed, collected nothing); files of both runners are evidence-not-collected; off → the `test`
    command's single-file run, as before."""

    test_the_repro_check_after_the_fix = test_a_green_run_is_green_whatever_it_printed = None
    test_the_safety_net_collection_check = test_playwright_no_tests_found_is_evidence_not_collected = None
    test_every_recorded_environment_failure_is_evidence_env_failed = None
    FILE = "test/e2e/header_large_font_test.sh"

    def with_output(self, name, rc=1):
        cfg = super().with_output(name, rc)
        raw = copy.deepcopy(cfg.raw)
        raw["commands"]["test"] = {"cmd": RUN_TESTS, "files_cmd": "echo the test runner {files}; exit 0"}
        raw["commands"]["e2e"] = {"cmd": "true", "files_cmd": "tools/pw {files}", "collects": ["test/e2e/**"],
                                  "timeout_min": 7}
        return repoconfig.RepoConfig(raw)

    def test_the_recorded_red_names_its_file_and_is_red(self):
        cfg = self.with_output("pw-m2-red.txt")
        self.put_files({self.FILE: REGRESSION})
        r = self.run_s3("repro-red", [self.FILE], config=cfg, e2e_evidence=True)
        self.assertDone(r)
        self.assertEqual(r.run["evidence"]["targeted"], {"command": f"tools/pw {self.FILE}", "files": [self.FILE],
                                                          "source": "config", "no_tests_exit": [],
                                                          "command_name": "e2e"})
        self.assertEqual((r.run["head"]["exit_code"], r.run["head_rerun"]["exit_code"]), (1, 1))
        self.assertIn(f"only the reproduce files run, with the `e2e` command (config): tools/pw {self.FILE}",
                      self.log("repro-red"))

    def test_the_rc2_output_is_evidence_env_failed(self):
        cfg = self.with_output("jli230-rc2-webserver-eperm.txt")
        self.put_files({self.FILE: REGRESSION})
        r = self.run_s3("repro-red", [self.FILE], config=cfg, e2e_evidence=True)
        self.assertFailed(r, CF.EVIDENCE_ENV_FAILED)
        self.assertIsNone(r.run["head_rerun"])

    def test_the_e2e_time_limit(self):
        cfg = self.with_output("pw-m2-red.txt")
        seen = []
        real = runner._tree_command

        def spy(cfg_, raw, step_id, attempt, issue, tpaths, name, *a, **kw):
            seen.append(name)
            return real(cfg_, raw, step_id, attempt, issue, tpaths, name, *a, **kw)
        self.put_files({self.FILE: REGRESSION})
        with mock.patch.object(runner, "_tree_command", spy):
            self.assertDone(self.run_s3("repro-red", [self.FILE], config=cfg, e2e_evidence=True))
        self.assertEqual(seen, ["setup", "e2e", "e2e"])

    def test_after_the_fix_the_check_runs_the_e2e_spec_under_its_time_limit(self):
        """design §5.2 commit 8: the `test` step's repro_check runs the last repro-red's spec — an e2e one under the
        `e2e` command's time limit, judged as every targeted run (here rc.2's output: evidence-env-failed)."""
        cfg = self.with_output("jli230-rc2-webserver-eperm.txt")
        spec = {"command": f"tools/pw {self.FILE}", "files": [self.FILE], "source": "config", "no_tests_exit": [],
                "command_name": "e2e"}
        seen = []
        real = runner.run_named

        def spy(inp, attempt_dir, base_env, srt_bin, timeout_s, **kw):
            seen.append((kw.get("label"), timeout_s))
            return real(inp, attempt_dir, base_env, srt_bin, timeout_s, **kw)
        with mock.patch.object(runner, "run_named", spy):
            r = self.run_s3("test", config=cfg, repro_check=spec)
        self.assertEqual((r.outcome["code"], r.outcome["detail"]), ("check-failed", "evidence-env-failed"))
        self.assertIn(("repro", 7 * 60), seen)
        test_spec = dict(spec)
        del test_spec["command_name"]
        seen.clear()
        with mock.patch.object(runner, "run_named", spy):
            self.run_s3("test", attempt=2, config=cfg, repro_check=test_spec)
        self.assertNotIn(("repro", 7 * 60), seen)

    def test_files_of_both_runners(self):
        cfg = self.with_output("pw-m2-red.txt")
        self.put_files({self.FILE: REGRESSION, "test/a_test.sh": REGRESSION})
        r = self.run_s3("repro-red", [self.FILE, "test/a_test.sh"], config=cfg, e2e_evidence=True)
        self.assertFailed(r, CF.EVIDENCE_NOT_COLLECTED)
        self.assertIsNone(r.run["head"])
        self.assertIn("the reproduce files belong to two runners — inside commands.e2e.collects: "
                      f"{self.FILE}; outside: test/a_test.sh", self.log("repro-red"))

    def test_off_the_test_command_runs_them(self):
        cfg = self.with_output("pw-m2-red.txt")
        self.put_files({self.FILE: REGRESSION})
        r = self.run_s3("repro-red", [self.FILE], config=cfg)
        self.assertEqual(r.run["evidence"]["targeted"]["command"], f"echo the test runner {self.FILE}; exit 0")
        self.assertFailed(r, CF.REPRO_NOT_RED)


class HumanEvidenceWayA(Base):
    """1.3.0 E2 (features.human-evidence → run_step human_check): reproduce files all inside an outside check's
    `collects` run nowhere here — the outside check's single-file command is evidence.targeted (outside_check), the
    command of the files that exist on the base is evidence.human, the outcome the human-evidence stop; files of both
    sides and a command that cannot run them alone are evidence-not-collected; without human_check, as before."""

    FILE = "test/e2e/header_large_font_test.sh"
    CHECK = {"name": "e2e", "what": "browser e2e", "cmd": "pnpm test:e2e", "files_cmd": "tools/pw {files}",
             "collects": ["test/e2e/**"]}

    def run_h(self, owned, check=CHECK, **kw):
        return self.run_s3("repro-red", owned, human_check=dict(check), **kw)

    def test_a_new_file_stops_for_a_persons_run_without_running(self):
        self.put_files({self.FILE: REGRESSION})
        r = self.run_h([self.FILE])
        self.assertEqual(r.outcome, {"status": "needs_human", "code": None, "detail": None, "stop": "human-evidence"})
        self.assertIsNone(r.run["head"])
        self.assertIsNone(r.run["exit_code"])
        self.assertEqual(r.run["evidence"]["targeted"], {"command": f"tools/pw {self.FILE}", "files": [self.FILE],
                                                          "source": "config", "no_tests_exit": [],
                                                          "outside_check": "e2e"})
        self.assertEqual(r.run["evidence"]["human"], {"check": "e2e", "base_command": None, "base_files": []})
        log = self.log("repro-red")
        self.assertIn("[gld engine] repro-red: human-evidence", log)
        self.assertIn("the files are new, so the recorded base is not run", log)
        self.assertNothingLeft()

    def test_a_file_that_exists_on_the_base_gets_its_base_command(self):
        self.repo.write(self.FILE, "true\n")
        self.base = self.repo.commit("base file")
        self.repo.git("reset", "-q", "--hard", self.base, cwd=self.wt)
        self.ctx.base_sha = self.base
        self.put_files({self.FILE: REGRESSION})
        r = self.run_h([self.FILE])
        self.assertEqual(r.run["evidence"]["human"], {"check": "e2e", "base_command": f"tools/pw {self.FILE}",
                                                       "base_files": [self.FILE]})

    def test_files_of_both_sides_and_a_command_that_cannot_run_them(self):
        self.put_files({self.FILE: REGRESSION, "test/a_test.sh": REGRESSION})
        r = self.run_h([self.FILE, "test/a_test.sh"])
        self.assertFailed(r, CF.EVIDENCE_NOT_COLLECTED)
        self.assertIn("the reproduce files belong to two runners — inside outside_checks.e2e.collects (a person's run): "
                      f"{self.FILE}; outside: test/a_test.sh", self.log("repro-red"))
        check = {k: v for k, v in self.CHECK.items() if k != "files_cmd"}
        check["cmd"] = "make e2e"
        r = self.run_h([self.FILE], check=check, attempt=2)
        self.assertFailed(r, CF.EVIDENCE_NOT_COLLECTED)

    def test_outside_the_collects_or_without_the_check_it_runs_as_before(self):
        self.put_files({"test/a_test.sh": REGRESSION})
        r = self.run_h(["test/a_test.sh"])
        self.assertNotEqual(r.outcome.get("stop"), "human-evidence")
        self.assertIsNotNone(r.run["head"])
        self.assertNotIn("human", r.run["evidence"])


class HumanEvidenceAfterFix(Base):
    """1.3.0 E2: the `test` step's repro check of a person's reproduction (spec with outside_check) — the whole `test`
    command runs here as always; the check after the fix runs nowhere and is requested (stop human-evidence,
    run.repro_check.requested); a red `test` never asks; without outside_check, as before."""

    SPEC = {"command": "tools/pw test/e2e/a_test.sh", "files": ["test/e2e/a_test.sh"], "source": "config",
            "no_tests_exit": [], "outside_check": "e2e"}

    def setUp(self):
        super().setUp()
        steps = copy.deepcopy(STEPS) + [{"id": "test", "run": "test", "on_fail": {"back_to": "fix", "max": 2}}]
        self.procedure = procedure.Procedure({"format": 1, "issue": ISSUE, "revision": 1,
                                              "origin": {"template": "bug", "version": "1", "start": "1"},
                                              "steps": steps})

    def test_green_test_requests_the_check(self):
        seen = []
        real = runner.run_named

        def spy(inp, attempt_dir, base_env, srt_bin, timeout_s, **kw):
            seen.append(kw.get("label"))
            return real(inp, attempt_dir, base_env, srt_bin, timeout_s, **kw)
        with mock.patch.object(runner, "run_named", spy):
            r = self.run_s3("test", repro_check=dict(self.SPEC))
        self.assertEqual(r.outcome, {"status": "needs_human", "code": None, "detail": None, "stop": "human-evidence"})
        self.assertNotIn("repro", seen)
        self.assertEqual(r.run["repro_check"], {"exit_code": None, "timed_out": False, "log_file": "run.log",
                                                 "command": self.SPEC["command"], "files": self.SPEC["files"],
                                                 "outside_check": "e2e", "requested": True})
        self.assertIn("the check after the fix is requested (expect green)", self.log("test"))

    def test_a_red_test_does_not_ask(self):
        self.put_files({"test/b_test.sh": "exit 1\n"})
        r = self.run_s3("test", repro_check=dict(self.SPEC))
        self.assertNotEqual(r.outcome.get("stop"), "human-evidence")
        self.assertNotIn("repro_check", r.run)


class EnvFailedLines(TR.Base):
    """1.3.0 F11: runner.ENV_FAILED_LINES on the recorded outputs, colours stripped; a run that was green, timed out or
    is not targeted is never judged by them."""

    def result(self, text, rc=1, timed_out=False):
        path = os.path.join(self.eng, "x.log")
        with open(path, "w", encoding="utf-8") as f:
            f.write(text)
        return runner.RunResult(rc, timed_out, path, 0.1)

    def test_the_recorded_outputs(self):
        for name, first in ENV_OUTPUTS:
            with self.subTest(name):
                self.assertTrue(runner._env_failed(self.result(evidence_output(name)), {}).startswith(first))
        for name in ("pw-m2-red.txt", "pw-m2-green.txt", "pw-m2-no-tests.txt"):
            with self.subTest(name):
                self.assertIsNone(runner._env_failed(self.result(evidence_output(name)), {}))

    def test_other_runners_lines(self):
        for text in ("Cypress failed to start.\n", "No version of Cypress is installed in: /x\n",
                     "No supported devices connected.\n", "No devices found.\n",
                     "Error waiting for a debug connection: The log reader stopped unexpectedly.\n",
                     "Error: listen EADDRINUSE: address already in use :::8080\n"):
            with self.subTest(text=text):
                self.assertIsNotNone(runner._env_failed(self.result(text), {}))
        for text in ("FAILED: test/a_test.sh\n", "Expected no devices found\n", "bootstrap_check_in ok\n", ""):
            with self.subTest(text=text):
                self.assertIsNone(runner._env_failed(self.result(text), {}))

    def test_only_a_targeted_run_that_was_not_green(self):
        text = evidence_output("jli230-rc2-webserver-eperm.txt")
        self.assertIsNone(runner._env_failed(self.result(text, rc=0), {}))
        self.assertIsNone(runner._env_failed(self.result(text, timed_out=True, rc=None), {}))
        self.assertIsNone(runner._env_failed(self.result(text), None))
        self.assertIsNone(runner._env_failed(runner.RunResult(1, False, os.path.join(self.eng, "missing.log"), 0.1), {}))


class TargetedCommandText(TR.Base):
    """B4: the single-file command read from real repository settings (no run)."""

    WORD_APP_TEST = ("export PATH=\"$GLD_FLUTTER_ROOT/bin:$PATH\"; export GIT_CONFIG_GLOBAL=\"${GIT_CONFIG_GLOBAL:-$HOME/.gitconfig}\"; "
                     "export HOME=\"$GLD_HOME\"; mkdir -p \"$HOME\"; flutter test --fail-fast --concurrency=6 --file-reporter "
                     "json:build/guild-test-report.json $(find test -name '*_test.dart' ! -path test/bin/smoke_external_steps_test.dart"
                     " | sort) && printf '%s\\n' '{\"type\":\"suite\",\"suite\":{\"path\":\"test/bin/smoke_external_steps_test.dart\"}}'"
                     " > build/guild-quarantine-suites.json && scripts/verify_test_coverage.sh build/guild-test-report.json "
                     "build/guild-quarantine-suites.json")

    def settings(self, test_cmd, files=None):
        for rel, text in (files or {}).items():
            self.repo.write(rel, text)
        base = self.repo.commit("settings")
        raw = {"format": 1, "commands": {"test": {"cmd": test_cmd}}}
        return base, repoconfig.RepoConfig(raw)

    def test_word_app_flutter(self):
        base, cfg = self.settings(self.WORD_APP_TEST)
        f = "test/features/kanji_detail_modal/data/hanzi_first_frame_under_load_test.dart"
        spec, why = runner.targeted_test(self.ctx, cfg, base, [f, "integration_test/app_test.dart", "tests/x.py"])
        self.assertIsNone(why)
        self.assertEqual(spec["command"], "export PATH=\"$GLD_FLUTTER_ROOT/bin:$PATH\"; export GIT_CONFIG_GLOBAL=\"${GIT_CONFIG_GLOBAL:-$HOME/"
                                          ".gitconfig}\"; export HOME=\"$GLD_HOME\"; mkdir -p \"$HOME\"; flutter test " + f)
        self.assertEqual((spec["source"], spec["no_tests_exit"]), ("auto:flutter", [79]))

    def test_jli_turbo_vitest(self):
        pkg = '{"name": "%s", "scripts": {"test": "vitest run"}}'
        base, cfg = self.settings("pnpm exec turbo run test --env-mode=loose", {
            "package.json": '{"name": "visa-service", "packageManager": "pnpm@8.15.0"}',
            "turbo.json": '{"tasks": {"build": {"dependsOn": ["^build"]}, "test": {}}}',
            "apps/visa-home/package.json": pkg % "visa-home",
            "packages/lib/package.json": pkg % "lib"})
        spec, why = runner.targeted_test(self.ctx, cfg, base, [
            "apps/visa-home/src/components/search/SearchModal.test.tsx", "packages/lib/src/a.test.ts"])
        self.assertIsNone(why)
        self.assertEqual(spec["command"],
                         "(cd apps/visa-home && pnpm exec vitest run --passWithNoTests src/components/search/SearchModal.test.tsx)"
                         " && (cd packages/lib && pnpm exec vitest run --passWithNoTests src/a.test.ts)")
        self.assertEqual(spec["source"], "auto:vitest")

    def test_a_turbo_test_that_depends_on_a_build_is_not_run_per_package(self):
        base, cfg = self.settings("pnpm exec turbo run test", {
            "turbo.json": '{"tasks": {"test": {"dependsOn": ["^build"]}}}',
            "apps/a/package.json": '{"scripts": {"test": "vitest run"}}'})
        spec, why = runner.targeted_test(self.ctx, cfg, base, ["apps/a/x.test.ts"])
        self.assertIsNone(spec)
        self.assertIn("depends on other tasks", why)

    def test_package_scripts_and_runners(self):
        base, _ = self.settings("true", {"package.json": '{"scripts": {"test": "jest --ci"}}'})
        cases = {
            "npm test": "npx jest --passWithNoTests 'src/a\\.test\\.ts'",
            "pnpm exec vitest run --coverage": "pnpm exec vitest run --passWithNoTests src/a.test.ts",
            "CI=1 npx vitest": "CI=1 npx vitest run --passWithNoTests src/a.test.ts",
            "python3 -m pytest -x": "python3 -m pytest tests/test_a.py",
            "dart test --exclude-tags load": None,                       # no test/**/*_test.dart among the files
        }
        for cmd, want in cases.items():
            with self.subTest(cmd=cmd):
                spec, why = runner.targeted_test(self.ctx, repoconfig.RepoConfig(
                    {"format": 1, "commands": {"test": {"cmd": cmd}}}), base, ["src/a.test.ts", "tests/test_a.py"])
                self.assertEqual(spec and spec["command"], want, why)

    def test_unknown_or_unsafe_commands_fall_back_to_the_whole_command(self):
        base, _ = self.settings("true")
        for cmd in ("make test", "cd app && pytest", "if true; then pytest; fi", "X=$(pwd) pytest", "echo x | pytest",
                    "(pytest)", "export X=\"$(pwd)\"; pytest", "pytest_wrapper.sh"):
            with self.subTest(cmd=cmd):
                spec, why = runner.targeted_test(self.ctx, repoconfig.RepoConfig(
                    {"format": 1, "commands": {"test": {"cmd": cmd}}}), base, ["tests/test_a.py"])
                self.assertIsNone(spec, spec)
                self.assertTrue(why)

    def test_the_config_template_wins_and_quotes_the_paths(self):
        base, _ = self.settings("pytest")
        cfg = repoconfig.RepoConfig({"format": 1, "commands": {"test": {"cmd": "pytest", "files_cmd": "run-one {files} --x"}}})
        spec, _ = runner.targeted_test(self.ctx, cfg, base, ["t/b c.py", "t/a.py"])
        self.assertEqual(spec, {"command": "run-one t/a.py 't/b c.py' --x", "files": ["t/a.py", "t/b c.py"],
                                "source": "config", "no_tests_exit": []})


class TargetedUnrunnable(TR.Base):
    """B4 (word_app #2016 repro-red 3): a reproduction the `test` command's runner cannot run is never judged by the
    whole command — the default suite's own red (a flaky run) was taken for the reproduction's."""

    def test_a_py_reproduction_in_a_flutter_repository_is_unrunnable(self):
        base = self.repo.commit("settings")
        cfg = repoconfig.RepoConfig({"format": 1, "commands": {"test": {"cmd": TargetedCommandText.WORD_APP_TEST}}})
        spec, why = runner.targeted_test(self.ctx, cfg, base, ["tools/hanzi_load/tests/test_first_frame_under_load.py"])
        self.assertIsNone(spec)
        self.assertTrue(why.startswith(runner.UNRUNNABLE), why)

    def test_a_second_known_runner_that_can_run_them_falls_back_to_the_whole_command(self):
        base = self.repo.commit("settings")
        for cmd, unrunnable in (("flutter test && pytest tools", False), ("flutter test; make py", True),
                                ("npm test", True)):
            with self.subTest(cmd=cmd):
                self.repo.write("package.json", '{"scripts": {"test": "vitest run"}}')
                base = self.repo.commit("pkg")
                spec, why = runner.targeted_test(self.ctx, repoconfig.RepoConfig(
                    {"format": 1, "commands": {"test": {"cmd": cmd}}}), base, ["tools/tests/test_x.py"])
                self.assertIsNone(spec)
                self.assertEqual(why.startswith(runner.UNRUNNABLE), unrunnable, why)


class TargetedUnrunnableRun(Base):
    with_pytest = TargetedAuto.with_pytest

    def test_nothing_runs_and_it_is_not_red(self):
        cfg = self.with_pytest(FAKE_PYTEST)
        self.put_files({"test/a_test.sh": REGRESSION})              # a test-code file, but no .py: pytest cannot run it
        r = self.run_s3("repro-red", ["test/a_test.sh"], config=cfg)
        self.assertFailed(r, CF.EVIDENCE_NOT_COLLECTED)                     # 1.2.0 DC6: was repro-not-red
        self.assertIsNone(r.run["head"])
        self.assertIsNone(r.run["evidence"]["targeted"])
        self.assertIn("did not collect this file (an exclude setting of its runner, or a file of another runner): its "
                      "runner cannot run any of `reproduce`'s files (pytest runs only .py files)", self.log("repro-red"))
        self.assertFalse(os.path.exists(os.path.join(self.attempt_dir("repro-red"), "run-head.log")))
