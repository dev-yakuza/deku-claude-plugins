"""1.3.0 E2 commit 6: `engine.py evidence run` (evidencehelper) — the TTY check (a real pty pair and pipes), the
typed request id, the temporary worktree and its overlay, the runs outside the sandbox (runner.run_plain) under the
heavy lock with the credential variables removed, and the sealed envelope verify accepts. The "runner" is a fake shell
script that prints E1's measured Playwright outputs — no browser, no claude, no sandbox."""

import io
import os
import re
import pty
import shutil
import stat
import tempfile
import time
import unittest
from unittest import mock

from gxengine import cli, evidencehelper as eh, gitops, humanevidence as he, paths as pathsmod
from tests.helpers.gitrepo import GitRepo

REPO, ISSUE = "acme/app", 230
SPEC_FILE = "e2e/header.spec.ts"
FIX = os.path.join(os.path.dirname(__file__), "fixtures", "evidence")
FAKE = """#!/bin/sh
# a fake e2e runner: prints a measured Playwright output with the spec named, exits like it
mode="$1"
[ -n "$GH_TOKEN$ANTHROPIC_API_KEY$CLAUDE_CONFIG_DIR" ] && echo "CREDENTIAL LEAKED"
echo "cwd=$(pwd)"
[ -f e2e/header.spec.ts ] && echo "spec present"
case "$mode" in
  red) sed "s#e2e/red.spec.ts#{spec}#" "{fix}/pw-m2-red.txt"; exit 1 ;;
  green) sed "s#e2e/launch.spec.ts#{spec}#" "{fix}/pw-m2-green.txt"; exit 0 ;;
  eperm) cat "{fix}/pw-m2-webserver-eperm-srt.txt"; exit 1 ;;
  dirty) echo x > stray.txt; sed "s#e2e/red.spec.ts#{spec}#" "{fix}/pw-m2-red.txt"; exit 1 ;;
esac
"""


class Base(unittest.TestCase):
    def setUp(self):
        self.root = os.path.realpath(tempfile.mkdtemp(prefix="gx-hec-"))
        self.addCleanup(shutil.rmtree, self.root, True)
        self.repo = GitRepo.create(self.root, files={"README.md": "init\n"})
        self.base = self.repo.head()
        self.ctx = gitops.create_issue_worktree(self.repo.path, os.path.join(self.root, ".gld-app-230"), "gld/230",
                                                self.base, base_env=self.repo.env)
        self.repo.write(SPEC_FILE, "test('header', () => { /* a role wrote this */ });\n", cwd=self.ctx.work_tree)
        self.head = self.repo.commit("reproduce", cwd=self.ctx.work_tree)
        self.home = os.path.join(self.root, "eng")
        os.makedirs(os.path.join(self.home, "records"))
        self.paths = pathsmod.EnginePaths(self.home, REPO, ISSUE)
        os.makedirs(self.paths.issue_dir)
        self.fake = os.path.join(self.root, "fake-e2e.sh")
        with open(self.fake, "w", encoding="utf-8") as f:
            f.write(FAKE.replace("{spec}", SPEC_FILE).replace("{fix}", FIX))
        os.chmod(self.fake, 0o755)
        self.environ = dict(self.repo.env, GLD_ENGINE_HOME=self.home, GH_TOKEN="secret", ANTHROPIC_API_KEY="k",
                            CLAUDE_CONFIG_DIR="/x")

    def request(self, mode="red", expect="red"):
        mode_, blob, _ = gitops.blob(self.ctx, self.head, SPEC_FILE)
        files = ([{"path": SPEC_FILE, "blob": blob, "base_blob": None, "mode": mode_}] if expect == "red"
                 else [{"path": SPEC_FILE, "blob": blob}])
        spec = {"command": f"{self.fake} {mode}", "files": [SPEC_FILE], "source": "config", "no_tests_exit": []}
        return he.new_request(issue=ISSUE, step_id="repro-red" if expect == "red" else "test", attempt=2,
                              expect=expect, base_sha=self.base, head_sha=self.head, files=files, setup=None,
                              spec=spec, check="e2e", timeout_s=60, now=time.time() - 5)

    def state(self, request):
        st = {"stop": {"reason": "human-evidence", "status": "needs_human", "step": request["step"]},
              "human_evidence": request}
        st.update(self.ctx.state_fields())
        return st

    def run_helper(self, request, typed, tty=True, attach=None):
        out = io.StringIO()
        with mock.patch.object(eh.store, "load_state", return_value=self.state(request) if request else {}):
            rc = eh.run(REPO, ISSUE, self.environ, out, stdin=io.StringIO(typed), tty=lambda: tty,
                        engine_version="1.3.0-test", attach=attach)
        return rc, out.getvalue()


class Terminal(Base):
    def test_a_pty_is_a_terminal_and_a_pipe_is_not(self):
        master, slave = pty.openpty()
        self.addCleanup(os.close, master)
        with os.fdopen(slave, "r+b", buffering=0) as s:
            self.assertTrue(eh.is_tty(s, s))
        r, w = os.pipe()
        with os.fdopen(r, "rb") as rf, os.fdopen(w, "wb") as wf:
            self.assertFalse(eh.is_tty(rf, wf))
        self.assertFalse(eh.is_tty(io.StringIO(), io.StringIO()))

    def test_without_a_terminal_nothing_runs(self):
        r = self.request()
        rc, text = self.run_helper(r, r["request"] + "\n", tty=False)
        self.assertEqual(rc, eh.EXIT_REFUSED)
        self.assertIn("only in a terminal", text)
        self.assertFalse(os.path.exists(he.request_dir(self.paths, r["request"])))

    def test_the_request_id_must_be_typed(self):
        r = self.request()
        rc, text = self.run_helper(r, "y\n")
        self.assertEqual(rc, eh.EXIT_REFUSED)
        self.assertIn("not run", text)
        self.assertIn("a role wrote this", text)                    # the file in full
        self.assertIn("OUTSIDE the sandbox", text)
        self.assertFalse(os.path.exists(he.envelope_path(self.paths, r["request"])))

    def test_nothing_waits(self):
        rc, text = self.run_helper(None, "")
        self.assertEqual(rc, eh.EXIT_OK)
        self.assertIn("nothing waits", text)


class Runs(Base):
    def helper(self, mode="red", expect="red"):
        r = self.request(mode, expect)
        rc, text = self.run_helper(r, r["request"] + "\n")
        self.assertEqual(rc, eh.EXIT_OK, text)
        got = he.verify(self.paths, self.ctx, r, he.envelope_path(self.paths, r["request"]), REPO, ISSUE)
        return r, got, text

    def log(self, got, name):
        with open(os.path.join(got["folder"], f"{name}.log"), encoding="utf-8") as f:
            return f.read()

    def test_red_runs_twice_on_the_overlay_in_a_temporary_tree_and_verify_accepts_it(self):
        r, got, text = self.helper()
        self.assertEqual([e["name"] for e, _ in got["runs"]], ["run-1", "run-2"])
        log = self.log(got, "run-1")
        self.assertIn("spec present", log)
        self.assertIn(f"cwd={os.path.join(self.home, 'tmp')}", log)        # never the person's checkout
        self.assertNotIn("CREDENTIAL LEAKED", log)
        env = got["envelope"]
        self.assertEqual((env["machine"]["outside_sandbox"], env["helper"]["tty"], env["end_clean"]), (True, True, True))
        self.assertNotIn(os.path.expanduser("~"), env["machine"]["os"])
        self.assertIsNone(he.judge(r, got["runs"], True)["detail"])
        self.assertIn("attach it: /gld resume 230 --evidence", text)
        self.assertEqual(os.listdir(os.path.join(self.home, "tmp")), [])     # the temporary trees are gone
        self.assertEqual(len(gitops.git(self.ctx, "worktree", "list").splitlines()), 2)   # main + the Issue only

    def test_n5_no_step_name_in_the_temporary_folder(self):
        """1.5.3 N5: the helper's temporary folder was `he-<N>-<step>-<k>-<hex>` (he-230-test-2-…) — a step name
        (`test`) above every file of the temporary tree. Now `he-<12 hex>`."""
        r, got, _ = self.helper("green", "green")
        log = self.log(got, "run-1")
        cwd = re.search(r"^cwd=(.*)$", log, re.M).group(1)
        rel = os.path.relpath(cwd, os.path.join(self.home, "tmp"))
        self.assertRegex(rel, r"\Ahe-[0-9a-f]{12}/tree-(run|base)\Z")
        self.assertEqual(r["step"], "test")

    def test_the_helpers_pid_is_beside_its_trees_while_they_stand(self):
        """1.5.9 E: tmp/he-<hex>/owner.json names the helper's pid before any tree runs — what `records worktrees`
        reads when a helper killed with its terminal leaves its trees; the folder goes with them at the end."""
        import json
        seen, real = [], eh._one

        def spy(request, name, t, *rest):
            from gxengine import worktrees
            owner = os.path.join(os.path.dirname(t.work_tree), eh.OWNER_JSON)
            with open(owner, encoding="utf-8") as f:
                seen.append(json.load(f))
            self.assertTrue(worktrees._owner_locked(owner), "the helper holds owner.json's lock while it runs")
            return real(request, name, t, *rest)
        with mock.patch.object(eh, "_one", side_effect=spy):
            self.helper("green", "green")
        self.assertEqual([(o["pid"], o["repo"], o["issue"]) for o in seen], [(os.getpid(), REPO, ISSUE)])
        self.assertEqual(os.listdir(os.path.join(self.home, "tmp")), [])

    def test_the_command_inherits_the_owner_lock(self):
        """1.5.9 E: the command a helper runs holds owner.json's lock too (runner.run_plain keep_fds) — it runs in its
        own session and may outlive a helper killed with its terminal."""
        import fcntl
        from gxengine import runner
        lock = os.path.join(self.root, "owner.json")
        with open(lock, "w", encoding="utf-8") as f:
            f.write("{}")
        fd = os.open(lock, os.O_RDONLY)
        fcntl.flock(fd, fcntl.LOCK_EX)
        probe = os.path.join(self.root, "probe.py")
        with open(probe, "w", encoding="utf-8") as f:
            f.write("import os, sys\nfd, path = int(sys.argv[1]), sys.argv[2]\ntry:\n"
                    "    same = os.fstat(fd).st_ino == os.stat(path).st_ino\nexcept OSError:\n    same = False\n"
                    "print('inherited' if same else 'not inherited')\n")
        os.makedirs(os.path.join(self.root, "rec"))
        log = os.path.join(self.root, "rec", "a.log")
        for keep, want in (((fd,), "inherited"), ((), "not inherited")):
            r = runner.run_plain(f"python3 {probe} {fd} {lock}", self.root, dict(self.repo.env), 30, log + want[:3],
                                 os.path.join(self.root, "rec"), keep_fds=keep)
            self.assertEqual(r.exit_code, 0)
            with open(log + want[:3], encoding="utf-8") as f:
                self.assertIn(want + "\n", f.read())
        os.close(fd)

    def test_green_once_on_the_head_and_env_failed_once(self):
        r, got, _ = self.helper("green", "green")
        self.assertEqual([e["name"] for e, _ in got["runs"]], ["run-1"])
        self.assertIsNone(he.judge(r, got["runs"], True)["detail"])
        r, got, _ = self.helper("eperm")
        self.assertEqual([e["name"] for e, _ in got["runs"]], ["run-1"])
        self.assertEqual(he.judge(r, got["runs"], True)["stop"], "human-evidence")

    def test_a_run_that_dirties_its_tree_is_not_run_again(self):
        r, got, _ = self.helper("dirty")
        self.assertEqual([e["name"] for e, _ in got["runs"]], ["run-1"])
        self.assertFalse(got["envelope"]["end_clean"])
        self.assertEqual(he.judge(r, got["runs"], False)["detail"], "run-dirty-tree")

    def test_the_heavy_lock_is_taken(self):
        r = self.request()
        held = []
        real = eh.runner.HeavyQueue.hold

        def hold(q):
            held.append(q.path)
            return real(q)
        with mock.patch.object(eh.runner.HeavyQueue, "hold", hold):
            rc, _ = self.run_helper(r, r["request"] + "\n")
        self.assertEqual(rc, eh.EXIT_OK)
        self.assertEqual(held, [pathsmod.heavy_run_lock(self.home)])

    def test_attach_now_is_asked_after_the_run(self):
        r = self.request()
        attached = []
        rc, text = self.run_helper(r, r["request"] + "\n\n", attach=lambda p: attached.append(p) or 0)
        self.assertEqual((rc, attached), (0, [he.envelope_path(self.paths, r["request"])]))
        r = self.request()
        rc, text = self.run_helper(r, r["request"] + "\nn\n", attach=lambda p: attached.append(p) or 0)
        self.assertEqual(len(attached), 1)
        self.assertIn("not attached", text)

    def test_the_cli_parses_and_reaches_the_helper(self):
        self.assertEqual(cli.build_parser().parse_args(["evidence", "run", "--repo", REPO, "--issue", "230"]).action,
                         "run")
        out = io.StringIO()
        with mock.patch.object(cli.evidencehelper, "run", return_value=0) as run:
            self.assertEqual(cli.main(["evidence", "run", "--repo", REPO, "--issue", "230"], self.environ, out), 0)
        self.assertEqual(run.call_args[0][:2], (REPO, 230))

    def test_the_credential_scrub(self):
        env = eh.run_env({"PATH": "/bin", "GH_TOKEN": "x", "ANTHROPIC_API_KEY": "y", "CLAUDE_CONFIG_DIR": "z",
                          "MY_TOKEN": "t", "GLD_ENGINE_HOME": "/h", "HOME": "/u"})
        self.assertEqual(env, {"PATH": "/bin", "HOME": "/u"})


if __name__ == "__main__":
    unittest.main()
