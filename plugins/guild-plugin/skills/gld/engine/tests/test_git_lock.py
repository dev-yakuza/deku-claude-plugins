"""1.0.1 C2 (repo-lock §2-1~3, T3): the checkout's shared git lock `<common dir>/gld-git.lock` around worktree
add / remove / prune and fetch, and the one retry when git's own lock files were held by another git.

Real git in temporary repositories; the other holder of the lock is another PROCESS (flock is per open file);
a git that fails on its own lock file is a shim first on PATH."""

import os
import subprocess
import sys
import tempfile
import threading
import time
import unittest

from gxengine import gitops
from tests.helpers.gitrepo import GitRepo

BRANCH = "gld/42-feature"
HOLDER = r"""
import fcntl, os, sys
fd = os.open(sys.argv[1], os.O_RDWR | os.O_CREAT, 0o644)
fcntl.flock(fd, fcntl.LOCK_EX)
print("held", flush=True)
sys.stdin.read()
"""
SHIM = r"""#!/bin/sh
# fails the first FAILS calls whose arguments contain WHAT with git's own lock message, then is the real git
count="$SHIM_DIR/count"
n=$(cat "$count" 2>/dev/null || echo 0)
case " $* " in
  *" $SHIM_WHAT "*)
    if [ "$n" -lt "$SHIM_FAILS" ]; then
      echo $((n + 1)) > "$count"
      echo "$SHIM_MESSAGE" >&2
      exit 1
    fi;;
esac
exec "$SHIM_REAL" "$@"
"""
LOCK_MESSAGE = ("error: cannot lock ref 'refs/remotes/origin/main': Unable to create "
                "'/x/.git/refs/remotes/origin/main.lock': File exists.")


class Base(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory(prefix="gx-gitlock-")
        self.addCleanup(self._tmp.cleanup)
        self.tmp = os.path.realpath(self._tmp.name)
        self.repo = GitRepo.create(self.tmp, files={"README.md": "init\n"})
        self.base = self.repo.head()
        self.ctx = gitops.create_issue_worktree(self.repo.path, os.path.join(self.tmp, ".gld-repo-42"), BRANCH,
                                                self.base, base_env=self.repo.env)
        self.lock = os.path.join(self.ctx.common_dir, gitops.SHARED_GIT_LOCK)
        self.procs = []
        self.addCleanup(self._stop)
        old = (gitops.NETWORK_TIMEOUT_S, gitops.SHARED_GIT_RETRY_S)
        gitops.SHARED_GIT_RETRY_S = 0
        self.waits = []
        say, gitops._say_wait = gitops._say_wait, self.waits.append
        self.addCleanup(setattr, gitops, "_say_wait", say)

        def back():
            gitops.NETWORK_TIMEOUT_S, gitops.SHARED_GIT_RETRY_S = old
        self.addCleanup(back)

    def _stop(self):
        for p in self.procs:
            if p.poll() is None:
                p.kill()
            p.wait()
            if p.stdin:
                p.stdin.close()
            if p.stdout:
                p.stdout.close()

    def hold(self):
        """Another process takes the shared git lock; returns a function that releases it."""
        p = subprocess.Popen([sys.executable, "-I", "-B", "-c", HOLDER, self.lock], stdin=subprocess.PIPE,
                             stdout=subprocess.PIPE, text=True)
        self.procs.append(p)
        self.assertEqual(p.stdout.readline().strip(), "held")

        def release():
            p.stdin.close()
            p.wait()
        return release


class Waits(Base):
    def test_the_lock_file_is_in_the_common_dir_and_stays(self):
        gitops.fetch(self.ctx)
        self.assertTrue(os.path.isfile(self.lock), "created by the first shared call, never removed")
        self.assertEqual(os.path.dirname(self.lock), self.ctx.common_dir)
        self.assertNotIn(gitops.SHARED_GIT_LOCK, self.repo.git("status", "--porcelain", "--ignored"))

    def test_waits_for_another_process_then_runs(self):
        release = self.hold()
        threading.Timer(0.6, release).start()
        start = time.monotonic()
        tree = gitops.detached_worktree(self.ctx, os.path.join(self.tmp, "tmp-tree"), self.base)
        self.assertGreaterEqual(time.monotonic() - start, 0.5, "the add waited for the other holder")
        self.assertEqual(self.waits, [self.lock], "one wait line")
        self.assertEqual(gitops.head(tree), self.base)
        gitops.remove_worktree(self.ctx, tree.work_tree)
        self.assertFalse(os.path.exists(tree.work_tree))

    def test_past_the_limit_is_a_git_error_and_nothing_ran(self):
        gitops.NETWORK_TIMEOUT_S = 0.5
        self.hold()
        path = os.path.join(self.tmp, "tmp-tree")
        with self.assertRaises(gitops.GitError) as cm:
            gitops.detached_worktree(self.ctx, path, self.base)
        self.assertIn("gld-git.lock", str(cm.exception))
        self.assertFalse(os.path.lexists(path))
        for call in (lambda: gitops.fetch(self.ctx), lambda: gitops.prune_worktrees(self.ctx),
                     lambda: gitops.fetch_branches(self.ctx, ["main"])):
            with self.assertRaises(gitops.GitError):
                call()

    def test_reentrant_in_one_thread(self):
        with gitops.shared_git(self.ctx.common_dir):
            with gitops.shared_git(self.ctx.common_dir):
                tree = gitops.detached_worktree(self.ctx, os.path.join(self.tmp, "tmp-tree"), self.base)
                gitops.remove_worktree(self.ctx, tree.work_tree)
            gitops.prune_worktrees(self.ctx)

    def test_another_thread_waits(self):
        got = []

        def other():
            try:
                with gitops.shared_git(self.ctx.common_dir, wait=0.3):
                    got.append("in")
            except gitops.GitError:
                got.append("timed out")
        with gitops.shared_git(self.ctx.common_dir):
            t = threading.Thread(target=other)
            t.start()
            t.join()
        self.assertEqual(got, ["timed out"], "the other thread did not get in")

    def test_a_link_as_the_lock_file_is_refused(self):
        os.unlink(self.lock)                     # made by the Issue worktree's add
        os.symlink(os.path.join(self.tmp, "elsewhere"), self.lock)
        with self.assertRaises(gitops.GitError):
            gitops.fetch(self.ctx)


class Retry(Base):
    def shim(self, what, fails, message=LOCK_MESSAGE):
        d = os.path.join(self.tmp, "shim")
        os.makedirs(d, exist_ok=True)
        real = subprocess.run(["/usr/bin/env", "which", "git"], capture_output=True, text=True,
                              env=self.repo.env).stdout.strip()
        with open(os.path.join(d, "git"), "w") as f:
            f.write(SHIM)
        os.chmod(os.path.join(d, "git"), 0o755)
        env = dict(self.repo.env, PATH=d + os.pathsep + self.repo.env.get("PATH", ""), SHIM_DIR=d, SHIM_WHAT=what,
                   SHIM_FAILS=str(fails), SHIM_MESSAGE=message, SHIM_REAL=real)
        self.ctx.base_env = env
        def count():
            try:
                with open(os.path.join(d, "count")) as f:
                    return int(f.read())
            except FileNotFoundError:
                return 0
        return count

    def test_a_git_lock_message_is_tried_once_more(self):
        for what, call in (("fetch", lambda: gitops.fetch(self.ctx)),
                           ("fetch", lambda: gitops.fetch_branches(self.ctx, ["main"])),
                           ("add", lambda: gitops.remove_worktree(
                               self.ctx, gitops.detached_worktree(self.ctx, os.path.join(self.tmp, "t1"), self.base).work_tree))):
            with self.subTest(what=what):
                count = self.shim(what, 1)
                call()
                self.assertEqual(count(), 1)
                os.unlink(os.path.join(self.tmp, "shim", "count"))

    def test_the_second_failure_is_the_error(self):
        count = self.shim("fetch", 2)
        with self.assertRaises(gitops.GitError) as cm:
            gitops.fetch(self.ctx)
        self.assertIn("cannot lock ref", cm.exception.stderr)
        self.assertEqual(count(), 2)

    def test_another_failure_is_not_retried(self):
        count = self.shim("fetch", 2, message="fatal: could not read from remote repository")
        with self.assertRaises(gitops.GitError):
            gitops.fetch(self.ctx)
        self.assertEqual(count(), 1)

    def test_the_messages(self):
        yes = (LOCK_MESSAGE, "fatal: Unable to create '/r/.git/worktrees/x/index.lock': File exists.")
        no = ("fatal: could not read from remote repository", "fatal: 'x' already exists", "")
        for m in yes:
            self.assertTrue(gitops.is_git_lock_error(gitops.GitError("git", stderr=m)), m)
        for m in no:
            self.assertFalse(gitops.is_git_lock_error(gitops.GitError("git", stderr=m)), m)


if __name__ == "__main__":
    unittest.main()
