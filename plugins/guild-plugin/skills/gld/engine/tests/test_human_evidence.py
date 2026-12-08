"""1.3.0 E2 commit 5: humanevidence — the request, the key, the envelope's MAC and tree, the run plan, verify (V1-V8)
and the verdict (V9). A temporary git repository, synthetic Playwright logs (E1's measured fixtures), no run, no
browser, no claude."""

import hashlib
import json
import os
import shutil
import tempfile
import time
import unittest

from gxengine import gitops, humanevidence as he, paths as pathsmod, runner, schema
from tests.helpers.gitrepo import GitRepo

REPO, ISSUE = "acme/app", 230
SPEC_FILE = "e2e/header.spec.ts"
FIX = os.path.join(os.path.dirname(__file__), "fixtures", "evidence")


def fixture(name):
    with open(os.path.join(FIX, name), "rb") as f:
        return f.read()


RED = fixture("pw-m2-red.txt").replace(b"e2e/red.spec.ts", SPEC_FILE.encode())
GREEN = fixture("pw-m2-green.txt").replace(b"e2e/launch.spec.ts", SPEC_FILE.encode())
EPERM = fixture("pw-m2-webserver-eperm-srt.txt")


class Base(unittest.TestCase):
    def setUp(self):
        self.root = os.path.realpath(tempfile.mkdtemp(prefix="gx-he-"))
        self.addCleanup(shutil.rmtree, self.root, True)
        self.repo = GitRepo.create(self.root, files={"README.md": "init\n", "e2e/old.spec.ts": "old\n"})
        self.base = self.repo.head()
        self.ctx = gitops.create_issue_worktree(self.repo.path, os.path.join(self.root, ".gld-app-230"), "gld/230",
                                                self.base, base_env=self.repo.env)
        self.repo.write(SPEC_FILE, "test('header', () => {});\n", cwd=self.ctx.work_tree)
        self.repo.write("src/fix.ts", "x\n", cwd=self.ctx.work_tree)
        self.head = self.repo.commit("reproduce", cwd=self.ctx.work_tree)
        self.home = os.path.join(self.root, "eng")
        os.makedirs(os.path.join(self.home, "records"))
        self.paths = pathsmod.EnginePaths(self.home, REPO, ISSUE)
        os.makedirs(self.paths.issue_dir)
        mode, blob, _ = gitops.blob(self.ctx, self.head, SPEC_FILE)
        self.files = [{"path": SPEC_FILE, "blob": blob, "base_blob": None, "mode": mode}]
        self.spec = {"command": f"pnpm exec playwright test {SPEC_FILE}", "files": [SPEC_FILE], "source": "config",
                     "no_tests_exit": []}
        self.now = time.time()

    def request(self, expect="red", base_command=None, files=None):
        if expect == "green":
            files = [{"path": SPEC_FILE, "blob": self.files[0]["blob"]}]
        return he.new_request(issue=ISSUE, step_id="repro-red" if expect == "red" else "test", attempt=3,
                              expect=expect, base_sha=self.base, head_sha=self.head, files=files or self.files,
                              setup="pnpm install", spec=self.spec, check="e2e", timeout_s=600,
                              base_command=base_command, now=self.now - 60)

    def envelope(self, request, logs, *, end_clean=True, codes=None, tree=None, **over):
        """What the helper writes: the logs and the sealed envelope in the request's folder."""
        folder = he.request_dir(self.paths, request["request"])
        os.makedirs(folder, exist_ok=True)
        runs = []
        for i, (name, data) in enumerate(logs):
            with open(os.path.join(folder, f"{name}.log"), "wb") as f:
                f.write(data)
            code = (codes or {}).get(name, 0 if data is GREEN else 1)
            runs.append({"name": name, "ran": "test", "started_at": time.strftime(
                "%Y-%m-%dT%H:%M:%SZ", time.gmtime(self.now - 50 + i)), "finished_at": time.strftime(
                "%Y-%m-%dT%H:%M:%SZ", time.gmtime(self.now - 40 + i)), "exit_code": code, "timed_out": False,
                         "tree_clean": end_clean, "log": f"{name}.log", "log_sha256": hashlib.sha256(data).hexdigest()})
        env = {"format": 1, "kind": he.KIND, "request": request["request"], "nonce": request["nonce"],
               "repo": REPO, "issue": ISSUE, "step": request["step"], "expect": request["expect"],
               "base_sha": request["base_sha"], "head_sha": request["head_sha"],
               "tree": tree or he.expected_tree(self.ctx, request),
               "files": [{"path": f["path"], "blob": f.get("blob")} for f in request["files"]],
               "setup": request["setup"], "command": request["command"], "runs": runs, "end_clean": end_clean,
               "machine": {"os": "Darwin arm64", "outside_sandbox": True},
               "helper": {"engine_version": "1.3.0-dev.1", "tty": True}}
        env.update(over)
        sealed = he.seal(he.key(self.home, create=True), env)
        path = he.envelope_path(self.paths, request["request"])
        with open(path, "w", encoding="utf-8") as f:
            json.dump(sealed, f)
        return path, sealed

    def verify(self, request, path):
        return he.verify(self.paths, self.ctx, request, path, REPO, ISSUE, now=self.now)

    def rewrite(self, path, change, reseal=True):
        with open(path, encoding="utf-8") as f:
            env = json.load(f)
        change(env)
        if reseal:
            env = he.seal(he.key(self.home), env)
        with open(path, "w", encoding="utf-8") as f:
            json.dump(env, f)


class RequestKeyTree(Base):
    def test_request_fields_and_id(self):
        r = self.request()
        self.assertEqual(r["request"], "he-230-repro-red-3")
        self.assertRegex(r["nonce"], "^[0-9a-f]{32}$")
        self.assertNotEqual(r["nonce"], self.request()["nonce"])
        self.assertEqual((r["command"], r["check"], r["expect"]), (self.spec["command"], "e2e", "red"))
        with self.assertRaises(ValueError):
            he.request_id(ISSUE, "../x", 1)

    def test_key_is_made_once_0600_inside_the_records(self):
        k = he.key(self.home, create=True)
        path = he.key_path(self.home)
        self.assertTrue(path.startswith(os.path.join(self.home, "records") + "/"))
        self.assertEqual(os.stat(path).st_mode & 0o777, 0o600)
        self.assertEqual(he.key(self.home), k)
        os.unlink(path)
        with self.assertRaises(he.Refused):
            he.key(self.home)                                   # verify never makes one

    def test_overlay_tree_is_the_engine_overlay_worktree_tree(self):
        """The tree from git objects alone equals runner._overlay_apply's write-tree on a base worktree."""
        self.repo.write("e2e/old.spec.ts", "changed\n", cwd=self.ctx.work_tree)
        os.chmod(os.path.join(self.ctx.work_tree, "e2e/old.spec.ts"), 0o755)
        gitops.git(self.ctx, "rm", "-q", "README.md")
        head = self.repo.commit("more", cwd=self.ctx.work_tree)
        files = []
        for p in (SPEC_FILE, "e2e/old.spec.ts", "README.md"):
            h, b = gitops.blob(self.ctx, head, p), gitops.blob(self.ctx, self.base, p)
            files.append({"path": p, "blob": h[1] if h else None, "base_blob": b[1] if b else None,
                          "mode": h[0] if h else None})
        wt = gitops.detached_worktree(self.ctx, os.path.join(self.root, "ov"), self.base)
        self.assertEqual(he.overlay_tree(self.ctx, self.base, files), runner._overlay_apply(wt, head, files))
        self.assertNotEqual(he.overlay_tree(self.ctx, self.base, files), he.head_tree(self.ctx, head))

    def test_schema_example_and_helper_line(self):
        self.assertIn("he-230-repro-red-3", he.envelope_path(self.paths, "he-230-repro-red-3"))
        self.assertEqual(he.helper_line("/p/engine.py", REPO, ISSUE),
                         "python3 -I /p/engine.py evidence run --repo acme/app --issue 230")


class RunPlan(Base):
    def done(self, *runs):
        out = []
        for name, data, code, clean in runs:
            path = os.path.join(self.root, f"{name}-{len(out)}.log")
            with open(path, "wb") as f:
                f.write(data)
            out.append(({"name": name, "ran": "test", "tree_clean": clean}, runner.RunResult(code, False, path, 1)))
        return out

    def test_red_twice_then_the_base_twice_while_red(self):
        r = self.request(base_command="pnpm exec playwright test e2e/old.spec.ts")
        self.assertEqual(he.next_run(r, []), "run-1")
        self.assertEqual(he.next_run(r, self.done(("run-1", RED, 1, True))), "run-2")
        self.assertEqual(he.next_run(r, self.done(("run-1", RED, 1, True), ("run-2", RED, 1, True))), "base-1")
        self.assertEqual(he.next_run(r, self.done(("run-1", RED, 1, True), ("run-2", RED, 1, True),
                                                  ("base-1", RED, 1, True))), "base-2")
        self.assertIsNone(he.next_run(r, self.done(("run-1", RED, 1, True), ("run-2", RED, 1, True),
                                                   ("base-1", GREEN, 0, True))))

    def test_no_second_run_after_green_env_failed_or_a_dirty_tree_and_no_base_for_new_files(self):
        r = self.request()
        self.assertIsNone(he.next_run(r, self.done(("run-1", GREEN, 0, True))))
        self.assertIsNone(he.next_run(r, self.done(("run-1", EPERM, 1, True))))
        self.assertIsNone(he.next_run(r, self.done(("run-1", RED, 1, False))))
        self.assertIsNone(he.next_run(r, self.done(("run-1", RED, 1, True), ("run-2", RED, 1, True))))
        self.assertIsNone(he.next_run(self.request("green"), self.done(("run-1", RED, 1, True))))


class Verify(Base):
    """V1-V8: the good envelope passes; each forgery or mistake is refused (the design's 14 kinds and more)."""

    def good(self, **kw):
        r = self.request()
        path, env = self.envelope(r, [("run-1", RED), ("run-2", RED)], **kw)
        return r, path, env

    def refused(self, r, path, why):
        with self.assertRaises(he.Refused) as cm:
            self.verify(r, path)
        self.assertIn(why, str(cm.exception))

    def test_the_helpers_envelope_passes(self):
        r, path, env = self.good()
        got = self.verify(r, path)
        self.assertEqual([e["name"] for e, _ in got["runs"]], ["run-1", "run-2"])
        self.assertEqual(got["envelope"], env)
        schema.validate(env, "human-evidence")

    def test_01_a_log_with_one_byte_changed(self):
        r, path, _ = self.good()
        log = os.path.join(os.path.dirname(path), "run-2.log")
        with open(log, "r+b") as f:
            f.seek(10)
            b = f.read(1)
            f.seek(10)
            f.write(bytes([b[0] ^ 1]))
        self.refused(r, path, "the log was changed")

    def test_02_an_exit_code_changed(self):
        r, path, _ = self.good()
        self.rewrite(path, lambda e: e["runs"][0].update(exit_code=0), reseal=False)
        self.refused(r, path, "MAC")

    def test_03_another_command(self):
        r, path, _ = self.good(command="pnpm exec playwright test e2e/other.spec.ts")
        self.refused(r, path, "another command")

    def test_04_another_nonce(self):
        r, path, _ = self.good(nonce="0" * 32)
        self.refused(r, path, "nonce")

    def test_05_another_tree(self):
        r, path, _ = self.good(tree=he.head_tree(self.ctx, self.head))
        self.refused(r, path, "another tree")

    def test_06_another_issue_or_an_old_request(self):
        r, path, _ = self.good(issue=231)
        self.refused(r, path, "issue")
        old = dict(r, request="he-230-repro-red-2")
        self.refused(old, path, "read only from the Issue's records")

    def test_07_a_run_before_the_request(self):
        r, path, _ = self.good()
        self.rewrite(path, lambda e: e["runs"][0].update(started_at="2020-01-01T00:00:00Z"))
        self.refused(r, path, "times")

    def test_08_no_mac_or_a_wrong_one(self):
        r, path, _ = self.good()
        self.rewrite(path, lambda e: e.pop("mac"), reseal=False)
        self.refused(r, path, "schemas/human-evidence")
        r, path, _ = self.good()
        self.rewrite(path, lambda e: e.update(mac="f" * 64), reseal=False)
        self.refused(r, path, "MAC")

    def test_09_a_log_that_is_a_link(self):
        r, path, _ = self.good()
        log = os.path.join(os.path.dirname(path), "run-1.log")
        target = os.path.join(self.root, "elsewhere.log")
        os.replace(log, target)
        os.symlink(target, log)
        self.refused(r, path, "run-1.log")

    def test_10_a_log_too_large(self):
        r = self.request()
        big = RED + b"x" * (he.LOG_MAX_BYTES + 1)
        path, _ = self.envelope(r, [("run-1", big), ("run-2", RED)])
        self.refused(r, path, "larger than")

    def test_11_broken_json(self):
        r, path, _ = self.good()
        with open(path, "w", encoding="utf-8") as f:
            f.write("{\"format\": 1,")
        self.refused(r, path, "not valid JSON")

    def test_12_an_old_head(self):
        r, path, _ = self.good()
        self.repo.write("src/later.ts", "y\n", cwd=self.ctx.work_tree)
        self.repo.commit("later", cwd=self.ctx.work_tree)
        self.refused(r, path, "stale request")

    def test_13_runs_that_are_not_the_rule(self):
        r = self.request()
        path, _ = self.envelope(r, [("run-1", RED)])                           # red once: run-2 is missing
        self.refused(r, path, "run-2 is missing")
        path, _ = self.envelope(r, [("run-1", GREEN), ("run-2", GREEN)])       # green: no second run
        self.refused(r, path, "not the engine's rule")

    def test_14_another_setup_files_or_a_key_of_another_home(self):
        r, path, _ = self.good(setup="true")
        self.refused(r, path, "another command")
        r, path, _ = self.good(files=[{"path": "src/fix.ts", "blob": None}])
        self.refused(r, path, "files")
        r, path, _ = self.good()
        os.unlink(he.key_path(self.home))
        he.key(self.home, create=True)                                          # another key
        self.refused(r, path, "MAC")

    def test_15_an_envelope_path_outside_the_records(self):
        r, path, _ = self.good()
        copy = os.path.join(self.root, "envelope.json")
        shutil.copy(path, copy)
        self.refused(r, copy, "read only from the Issue's records")


class Judge(Base):
    """V9: the engine's table on verified runs — expect is never the verdict."""

    def judged(self, request, logs, end_clean=True, codes=None):
        path, _ = self.envelope(request, logs, end_clean=end_clean, codes=codes)
        got = self.verify(request, path)
        return he.judge(request, got["runs"], got["envelope"]["end_clean"])

    def test_red_twice_named_passes_and_green_fails_the_red_request(self):
        r = self.request()
        self.assertEqual((self.judged(r, [("run-1", RED), ("run-2", RED)])["detail"],
                          self.judged(r, [("run-1", GREEN)])["detail"]), (None, "repro-not-red"))

    def test_env_failed_keeps_the_stop_and_names_its_line(self):
        got = self.judged(self.request(), [("run-1", EPERM)])
        self.assertEqual(got["stop"], "human-evidence")
        self.assertIn("listen EPERM", got["env_line"])

    def test_green_request(self):
        r = self.request("green")
        self.assertIsNone(self.judged(r, [("run-1", GREEN)])["detail"])
        self.assertEqual(self.judged(r, [("run-1", RED)])["detail"], "repro-not-green")

    def test_base_red_twice_is_base_red_and_a_dirty_tree_is_run_dirty_tree(self):
        r = self.request(base_command="pnpm exec playwright test e2e/old.spec.ts")
        got = self.judged(r, [("run-1", RED), ("run-2", RED), ("base-1", RED), ("base-2", RED)])
        self.assertEqual((got["stop"], got["base_red"]), ("base-red", True))
        got = self.judged(self.request(), [("run-1", RED)], end_clean=False)
        self.assertEqual(got["detail"], "run-dirty-tree")


if __name__ == "__main__":
    unittest.main()
