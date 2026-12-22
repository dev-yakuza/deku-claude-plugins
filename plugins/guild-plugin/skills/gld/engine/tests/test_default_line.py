"""1.5.6 E6: gitops.default_line — the one place a reader of a repository's committed settings resolves the default
line (origin/HEAD, origin/main, origin/master, main, master, HEAD), and the switch readers that use it: the dashboard
(it read the checkout's HEAD), `feed review --repo-dir` (/gld review read the working folder's file), evolve signals,
health, measure, knowledge ingest, contracts check, maintenance.

Real git in temporary repositories (tests/helpers/gitrepo.py)."""

import io
import json
import os
import re
import tempfile
import unittest

from gxengine import cli, dashboard, evolvesig, gitops, healthscan, knowingest, maintscan, measure, overrides
from tests import feed_world as W
from tests.helpers.gitrepo import GitRepo

ENGINE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SETTINGS = ".claude/guild/config.json"


class Base(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory(prefix="gx-defline-")
        self.tmp = os.path.realpath(self._tmp.name)
        self.repo = GitRepo.create(self.tmp, files={"README.md": "hi\n"})            # main, pushed: origin/main
        self.main = self.repo.head()

    def tearDown(self):
        self._tmp.cleanup()

    def settings(self, feats, branch=None):
        """Commit settings with `feats` — on main and pushed (the default line), or on `branch` checked out."""
        if branch:
            self.repo.git("checkout", "-q", "-b", branch)
        self.repo.write(SETTINGS, json.dumps({"features": feats}))
        sha = self.repo.commit("settings")
        if not branch:
            self.repo.push("main")
        return sha


class DefaultLine(Base):
    def test_the_first_line_that_resolves(self):
        self.assertEqual(gitops.default_line(self.repo.path, base_env=self.repo.env), ("origin/main", self.main))
        self.repo.git("remote", "set-head", "origin", "main")
        self.assertEqual(gitops.default_line(self.repo.path, base_env=self.repo.env)[0], "origin/HEAD")
        self.assertEqual(gitops.default_line(self.repo.path, "main", self.repo.env), ("main", self.main))

    def test_a_branch_checked_out_is_not_the_default_line(self):
        self.repo.git("checkout", "-q", "-b", "topic")
        head = self.repo.commit("topic work")
        self.assertNotEqual(head, self.main)
        self.assertEqual(gitops.default_line(self.repo.path, base_env=self.repo.env)[1], self.main)

    def test_no_remote_falls_back_to_local_lines_and_the_remote_refs_do_not(self):
        local = GitRepo.create(self.tmp, name="local", with_remote=False)
        self.assertEqual(gitops.default_line(local.path, base_env=local.env)[0], "main")
        with self.assertRaises(gitops.GitError):
            gitops.default_line(local.path, None, local.env, gitops.REMOTE_LINE_REFS)
        with self.assertRaises(gitops.GitError):
            gitops.default_line(local.path, "no-such-ref", local.env)
        with self.assertRaises(gitops.GitError):
            gitops.default_line(self.tmp, base_env=local.env)                           # not a repository

    def test_settings_are_read_from_the_default_line_only(self):
        self.settings({"dashboard": True})
        self.settings({"dashboard": False}, branch="topic")
        self.repo.write(SETTINGS, "not json")                                           # the working folder: ignored
        ref, sha, raw = gitops.default_line_settings(self.repo.path, None, self.repo.env)
        self.assertEqual((ref, raw), ("origin/main", {"features": {"dashboard": True}}))
        self.assertTrue(gitops.default_line_switch(self.repo.path, "dashboard", self.repo.env))

    def test_no_file_no_json_or_no_regular_file_is_none(self):
        self.assertEqual(gitops.default_line_settings(self.repo.path, None, self.repo.env)[2], None)
        self.repo.write(SETTINGS, "[1, 2]")
        self.repo.commit("a list")
        self.assertIsNone(gitops.default_line_settings(self.repo.path, "main", self.repo.env)[2])
        os.remove(os.path.join(self.repo.path, SETTINGS))
        self.repo.write("real.json", json.dumps({"features": {"dashboard": True}}))
        os.symlink("../../real.json", os.path.join(self.repo.path, SETTINGS))
        self.repo.commit("a link")
        self.assertIsNone(gitops.default_line_file(self.repo.path, SETTINGS, "main", self.repo.env)[2])
        self.assertFalse(gitops.default_line_switch(self.tmp, "dashboard", self.repo.env))  # no line: off
        with self.assertRaises(gitops.UnsafePath):
            gitops.default_line_file(self.repo.path, "../x", None, self.repo.env)


class SwitchReaders(Base):
    """Every switch reader answers from the default line, never the branch checked out or the working folder."""

    def readers(self):
        env = self.repo.env
        return {"dashboard": lambda: dashboard.switch_on(self.repo.path, env),
                "evolve signals": lambda: evolvesig.switch_on(self.repo.path, env, "dashboard"),
                "health": lambda: healthscan.switch_of(self.repo.path, env)[0]}

    def test_off_on_the_line_on_on_the_branch(self):
        self.settings({"dashboard": False, "health-propose": False})
        self.settings({"dashboard": True, "health-propose": True, "health-facts": True}, branch="topic")
        for name, read in self.readers().items():
            with self.subTest(reader=name):
                self.assertFalse(read())

    def test_on_on_the_line_off_on_the_branch(self):
        self.settings({"dashboard": True, "health-propose": True, "health-facts": True})
        self.settings({"dashboard": False, "health-propose": False}, branch="topic")
        for name, read in self.readers().items():
            with self.subTest(reader=name):
                self.assertTrue(read())

    def test_feed_review_repo_dir(self):
        home = os.path.join(self.tmp, "home")
        W.build(home)
        env = dict(W.env(home), **{k: v for k, v in self.repo.env.items() if k.startswith("GIT_")})

        def run(*more):
            out = io.StringIO()
            rc = cli.main(["feed", "review", "--repo", W.REPO, "--issue", "4", "--now", W.NOW, *more], environ=env,
                          out=out)
            return rc, out.getvalue()
        rc, text = run("--repo-dir", self.repo.path)
        self.assertEqual(rc, 0)
        self.assertRegex(text, r"\Aoff: features\.review-feed — no engine settings on origin/main \([0-9a-f]{12}\) "
                               r"\(nothing read\)\n\Z")
        self.settings({"review-feed": False})
        self.settings({"review-feed": True}, branch="topic")                            # the branch: does not count
        self.assertIn("— switched off on origin/main", run("--repo-dir", self.repo.path)[1])
        self.repo.git("checkout", "-q", "main")
        self.settings({"review-feed": True})
        rc, text = run("--repo-dir", self.repo.path)
        self.assertEqual((rc, json.loads(text)["kind"]), (0, "review"))
        self.assertEqual(json.loads(run()[1])["kind"], "review")                       # no --repo-dir: as before
        self.assertIn("no default line in", run("--repo-dir", self.tmp)[1])


class OneResolver(unittest.TestCase):
    """The kind, whole engine: no module keeps its own list of default-line refs."""

    def test_every_reader_uses_the_one_list(self):
        self.assertIs(measure.REFS, gitops.DEFAULT_LINE_REFS)
        self.assertIs(overrides.CHECK_REFS, gitops.DEFAULT_LINE_REFS)
        self.assertIs(maintscan.DEFAULT_REFS, gitops.REMOTE_LINE_REFS)
        self.assertEqual(gitops.REMOTE_LINE_REFS, ("origin/HEAD", "origin/main", "origin/master"))

    def test_no_second_list_in_the_source(self):
        found = []
        pkg = os.path.join(ENGINE, "gxengine")
        for root, _dirs, files in os.walk(pkg):
            for name in files:
                if name.endswith(".py") and name != "gitops.py":
                    with open(os.path.join(root, name), encoding="utf-8") as f:
                        for i, line in enumerate(f, 1):
                            if re.search(r"""["']origin/HEAD["']\s*,""", line):
                                found.append(f"{name}:{i}")
        self.assertEqual(found, [])

    def test_knowledge_ingest_base(self):
        with tempfile.TemporaryDirectory(prefix="gx-defline-k-") as tmp:
            repo = GitRepo.create(os.path.realpath(tmp))
            main = repo.head()
            repo.git("checkout", "-q", "-b", "topic")
            repo.commit("topic")
            old = os.environ.copy()
            try:
                os.environ.update({k: v for k, v in repo.env.items() if k.startswith("GIT_")})
                self.assertEqual(knowingest.base_ref(repo.path), main)
            finally:
                os.environ.clear()
                os.environ.update(old)


if __name__ == "__main__":
    unittest.main()
