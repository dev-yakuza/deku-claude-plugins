"""1.5.7 K2: no detached `git maintenance run --auto` from a test's git — on either side of a local push.

git 2.54 starts one after a commit and in the bare remote's receive-pack after every local push (geometric repack,
reflog expiry, worktree prune); it outlives the call and works on the repository the test or the engine under test is
using (1.5.6 run_all-3: it wrote into a repository a tearDown was removing). 0a12266c turned it off for the engine's
own calls (-c) and for run_all's jobs (GIT_CONFIG_PARAMETERS); neither reached tests/helpers/gitrepo (git_env drops
every GIT_* variable) nor a receive-pack (git clears both for a local push). The tests' global config file carries
`[maintenance] auto = false` (gitrepo._GITCONFIG) — the engine of a test world inherits it — and a test git env of its
own with GIT_CONFIG_GLOBAL=/dev/null carries gitrepo.NO_MAINTENANCE_ENV.
"""

import glob
import os
import re
import shutil
import tempfile
import unittest

from tests.helpers import gitrepo

ENGINE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
MAINT = "argv:[git maintenance run --auto"
DEVNULL_GLOBAL = re.compile(r"""GIT_CONFIG_GLOBAL["']?\s*[:=,]\s*(?:os\.devnull|["']/dev/null["'])""")


def maintenance_children(trace):
    if not os.path.exists(trace):
        return 0
    with open(trace, encoding="utf-8", errors="replace") as f:
        return sum(1 for line in f if MAINT in line)


class CommitAndPush(unittest.TestCase):
    def setUp(self):
        self.tmp = os.path.realpath(tempfile.mkdtemp(prefix="gld-maint-"))
        self.addCleanup(shutil.rmtree, self.tmp, True)

    def commit_and_push(self, name, cfg=None):
        """A GitRepo with a bare remote: one commit and one push, traced (the trace reaches the receive-pack too)."""
        root = os.path.join(self.tmp, name)
        os.makedirs(root)
        repo = gitrepo.GitRepo.create(root, files={"a.txt": "a\n"})
        trace = os.path.join(root, "trace2.txt")
        repo.env["GIT_TRACE2_PERF"] = trace
        if cfg:
            repo.env["GIT_CONFIG_GLOBAL"] = cfg
        repo.write("b.txt", "b\n")
        repo.commit("b")
        repo.push("main")
        return maintenance_children(trace)

    def test_a_test_repository_starts_no_maintenance(self):
        # the control: the same config with maintenance on — in the foreground (autoDetach off), so nothing it starts
        # outlives the call and races this test's cleanup
        control_cfg = os.path.join(self.tmp, "gitconfig-maintenance-on")
        with open(control_cfg, "w", encoding="utf-8") as f:
            f.write(gitrepo._GITCONFIG.replace("[maintenance]\n\tauto = false\n", "")
                    + "[maintenance]\n\tautoDetach = false\n[gc]\n\tautoDetach = false\n")
        control = self.commit_and_push("control", control_cfg)
        if control == 0:
            self.skipTest("this git starts no auto maintenance after a commit or a push")
        self.assertGreaterEqual(control, 2, "the control: the commit and the remote's receive-pack each start one")
        self.assertEqual(self.commit_and_push("test"), 0)


class Sweep(unittest.TestCase):
    def test_every_devnull_global_config_carries_no_maintenance(self):
        """A test env with GIT_CONFIG_GLOBAL=/dev/null has no file to turn maintenance off in: it carries
        NO_MAINTENANCE_ENV in the same statement (the line or the two after it)."""
        missing = []
        for p in sorted(glob.glob(os.path.join(ENGINE, "tests", "**", "*.py"), recursive=True)):
            if os.path.abspath(p) == os.path.abspath(__file__):
                continue
            with open(p, encoding="utf-8") as f:
                lines = f.read().splitlines()
            for n, line in enumerate(lines):
                if DEVNULL_GLOBAL.search(line) and not any("NO_MAINTENANCE_ENV" in x for x in lines[n:n + 3]):
                    missing.append(f"{os.path.relpath(p, ENGINE)}:{n + 1} {line.strip()}")
        self.assertEqual(missing, [])

    def test_the_rule_itself(self):
        for text in ('env = dict(os.environ, GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM="1")',
                     '"GIT_CONFIG_GLOBAL": os.devnull,', 'GIT_CONFIG_GLOBAL="/dev/null"'):
            self.assertTrue(DEVNULL_GLOBAL.search(text), text)
        self.assertFalse(DEVNULL_GLOBAL.search('env["GIT_CONFIG_GLOBAL"] = cfg'))
        self.assertIn("[maintenance]\n\tauto = false\n", gitrepo._GITCONFIG)


if __name__ == "__main__":
    unittest.main()
