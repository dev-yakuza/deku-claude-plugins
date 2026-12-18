"""1.5.1 D5 (K6 jli #314, jli #276 / #344 / #233, evalset 254): the sandbox's write marks.

Claude Code's sandboxed Bash makes an empty `.claude/.cc-writes` folder in the folder each command starts in (the shell's
cwd — measured with Claude Code 2.1.345: the first command makes `<root>/.claude/.cc-writes`, a command after `cd pkg/dist`
makes `pkg/dist/.claude/.cc-writes`). Every session and run renders `<worktree>/**/.claude` write-denied (render), so
nothing inside the sandbox can remove it: a build whose script starts with `rm -rf dist` fails with `Operation not
permitted` once a session left its shell in `dist`, in the session and in the engine's own `build` run.

  Marks    runner.drop_sandbox_marks: removes exactly an empty `.cc-writes` folder whose parent is a `.claude` folder
           below the worktree root (and that `.claude` once empty); the root's `.claude` and everything else stay
  Driver   before every role session and every run the engine removes them and the attempt's facts.json says what
           (`sandbox_marks`)
  Texts    every role session is told not to start commands in an output folder; the leader is told that such a
           blocked `env` is a one-off the next attempt does not meet
"""

import json
import os
import subprocess
import tempfile
import unittest

from gxengine import codes, instructions, runner, schema
from tests import c_world as W


def _mark(root, rel):
    os.makedirs(os.path.join(root, rel, ".claude", ".cc-writes"), exist_ok=True)


class Marks(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = os.path.realpath(self._tmp.name)
        subprocess.run(["git", "init", "-q", self.root], check=True)

    def tearDown(self):
        self._tmp.cleanup()

    def exists(self, rel):
        return os.path.lexists(os.path.join(self.root, rel))

    def test_an_output_folder_mark_goes_with_its_empty_claude_folder(self):
        _mark(self.root, "apps/web/dist")
        _mark(self.root, "apps/web")
        _mark(self.root, "apps/web/dist/_astro")
        got = runner.drop_sandbox_marks(self.root)
        self.assertEqual(got["removed"], ["apps/web/.claude/.cc-writes", "apps/web/.claude",
                                          "apps/web/dist/.claude/.cc-writes", "apps/web/dist/.claude",
                                          "apps/web/dist/_astro/.claude/.cc-writes", "apps/web/dist/_astro/.claude"])
        self.assertEqual(got["kept"], [])
        for rel in ("apps/web/.claude", "apps/web/dist/.claude", "apps/web/dist/_astro/.claude"):
            self.assertFalse(self.exists(rel), rel)
        self.assertTrue(self.exists("apps/web/dist/_astro"))

    def test_the_root_claude_folder_is_never_touched(self):
        _mark(self.root, "")
        with open(os.path.join(self.root, ".claude", "settings.json"), "w") as f:
            f.write("{}\n")
        self.assertEqual(runner.drop_sandbox_marks(self.root), {"removed": [], "kept": []})
        self.assertTrue(self.exists(".claude/.cc-writes"))

    def test_a_claude_folder_with_other_files_keeps_them(self):
        _mark(self.root, "pkg")
        with open(os.path.join(self.root, "pkg", ".claude", "settings.json"), "w") as f:
            f.write("{}\n")
        subprocess.run(["git", "-C", self.root, "add", "pkg/.claude/settings.json"], check=True)
        got = runner.drop_sandbox_marks(self.root)
        self.assertEqual(got["removed"], ["pkg/.claude/.cc-writes"])
        self.assertTrue(self.exists("pkg/.claude/settings.json"))

    def test_a_mark_with_content_is_kept_and_named(self):
        _mark(self.root, "dist")
        with open(os.path.join(self.root, "dist", ".claude", ".cc-writes", "x"), "w") as f:
            f.write("x")
        got = runner.drop_sandbox_marks(self.root)
        self.assertEqual(got, {"removed": [], "kept": ["dist/.claude/.cc-writes"]})
        self.assertTrue(self.exists("dist/.claude/.cc-writes/x"))

    def test_links_and_files_are_never_followed_or_removed(self):
        outside = tempfile.mkdtemp()
        self.addCleanup(lambda: subprocess.run(["rm", "-rf", outside]))
        _mark(outside, "o")
        os.symlink(os.path.join(outside, "o"), os.path.join(self.root, "linked"))       # a linked folder
        os.makedirs(os.path.join(self.root, "a", ".claude"))
        os.symlink(os.path.join(outside, "o", ".claude", ".cc-writes"),
                   os.path.join(self.root, "a", ".claude", ".cc-writes"))               # a linked mark
        os.makedirs(os.path.join(self.root, "b", ".claude"))
        open(os.path.join(self.root, "b", ".claude", ".cc-writes"), "w").close()         # a file of that name
        os.makedirs(os.path.join(self.root, "c"))
        os.symlink(os.path.join(outside, "o", ".claude"), os.path.join(self.root, "c", ".claude"))  # a linked .claude
        got = runner.drop_sandbox_marks(self.root)
        self.assertEqual(got, {"removed": [], "kept": []})
        self.assertTrue(os.path.isdir(os.path.join(outside, "o", ".claude", ".cc-writes")))
        for rel in ("a/.claude/.cc-writes", "b/.claude/.cc-writes", "c/.claude"):
            self.assertTrue(self.exists(rel), rel)

    def test_git_folders_are_not_searched(self):
        _mark(self.root, ".git/x")
        self.assertEqual(runner.drop_sandbox_marks(self.root), {"removed": [], "kept": []})
        self.assertTrue(self.exists(".git/x/.claude/.cc-writes"))

    def test_a_missing_tree_is_nothing(self):
        self.assertEqual(runner.drop_sandbox_marks(os.path.join(self.root, "gone")), {"removed": [], "kept": []})


class MarkingRunner(W.FakeRunner):
    """The fake runner, noting whether the `dist` mark is still there when each run starts."""

    def __init__(self, world, codes_by_step=None):
        super().__init__(codes_by_step)
        self.world, self.seen = world, {}

    def run_step(self, ctx, config, procedure, step, attempt_dir, base_env, srt_bin, plugin_root, **kw):
        self.seen.setdefault(step.id, os.path.lexists(os.path.join(ctx.work_tree, "pkg", "dist", ".claude")))
        got = super().run_step(ctx, config, procedure, step, attempt_dir, base_env, srt_bin, plugin_root, **kw)
        if step.id == "test":           # a mark left in the tree before the next role session (the tester's review)
            _mark(ctx.work_tree, "pkg/out")
        return got


class Driver(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.w = W.World(self._tmp.name)

    def tearDown(self):
        self._tmp.cleanup()

    def facts(self, step, attempt=1):
        with open(self.w.paths().attempt_file(step, attempt, "facts.json"), encoding="utf-8") as f:
            return json.load(f)

    def test_marks_are_removed_before_every_run_and_role_session_and_recorded(self):
        seen = {}
        sess = W.FakeSession(self.w)
        orig = sess.run_session

        def spy(inp, attempt_dir, base_env, claude_bin="claude", limits=None, version=None, **kw):
            wt = inp.paths["worktree"]
            seen.setdefault(inp.step, os.path.lexists(os.path.join(wt, "pkg", "out", ".claude")))
            got = orig(inp, attempt_dir, base_env, claude_bin, limits, version)
            if inp.step == "implement":           # the developer's shell was left in the output folder, and at root
                _mark(wt, "pkg/dist")
                _mark(wt, "")
            return got
        sess.run_session = spy
        run = MarkingRunner(self.w)
        rc = self.w.run(W.units(self.w, session=sess, runner=run))
        self.assertEqual(rc, 0, self.w.out.getvalue())
        self.assertFalse(run.seen["test"])                                 # gone before the run
        self.assertFalse(seen["review"])                                   # gone before the role session
        self.assertEqual(self.facts("test")["sandbox_marks"],
                         {"removed": ["pkg/dist/.claude/.cc-writes", "pkg/dist/.claude"], "kept": []})
        self.assertEqual(self.facts("review")["sandbox_marks"],
                         {"removed": ["pkg/out/.claude/.cc-writes", "pkg/out/.claude"], "kept": []})
        self.assertNotIn("sandbox_marks", self.facts("implement"))         # nothing to remove: no field
        self.assertTrue(os.path.isdir(os.path.join(self.w.worktree, ".claude", ".cc-writes")))   # the root's stays
        for step in ("test", "review"):
            schema.validate(self.facts(step), "facts")
        notes = [l.get("note") or "" for l in self.w.log() if l["event"] == codes.LogEvent.WARNING.value]
        self.assertTrue(any("pkg/dist/.claude/.cc-writes" in n and "before test" in n for n in notes), notes)
        self.assertIn("removed the sandbox's write marks before test", self.w.out.getvalue())


class Texts(unittest.TestCase):
    def test_every_role_session_is_told_where_commands_start(self):
        for kind, role, rclass in (("work", "developer", "work"), ("judge", "tester", "judge"),
                                   ("review", "tester", "judge")):
            for stage in (2, 3, 4):
                with self.subTest(kind=kind, stage=stage):
                    text = instructions.frame(kind, role, rclass, stage)
                    self.assertIn("never `cd` into a build or test output folder", text)
                    self.assertIn(".claude/.cc-writes", text)

    def test_the_leader_knows_the_engine_removes_the_marks(self):
        for stage in (2, 3, 4):
            with self.subTest(stage=stage):
                text = instructions.leader_task_text(codes.StopReason.BLOCKED.value, stage)
                self.assertIn("`.claude/.cc-writes`", text)
                self.assertIn("the engine removes those before every role session and run", text)


if __name__ == "__main__":
    unittest.main()
