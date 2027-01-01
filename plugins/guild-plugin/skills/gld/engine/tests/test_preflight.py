"""1.5.14 N10 — `engine.py preflight --repo O/R` (gxengine/preflight.py): can this machine's gh read the repository
before a flow or a dev run starts? The fake gh (tests/fakes/bin) answers; no real gh, no network. And 1.5.14 N11
`--checkout` / `--local`: the checkout's Guild setup said (harnesswrite.setup_checks), never installed — real git,
temporary repositories (test_harnesswrite.Base: the hooks folder is the repository's own).

What is held: the verdict is the repository's (`gh repo view O/R --json name`), `gh auth status` counts by its exit
code only and is called with no other argument, each failure names one fix, an environment credential is looked at
by its presence only (its value never reaches the output), and exactly these reads are made — nothing else."""

import io
import json
import os
import tempfile
import unittest

from gxengine import cli, github, harnesswrite as hw, preflight
from tests.helpers.fakes import fake_env, gh_calls
from tests.test_harnesswrite import PLUGIN_ROOT, VERSION, Base, harness

REPO = "acme/app"
AUTH = ["auth", "status"]
VIEW = ["repo", "view", REPO, "--json", "name,viewerPermission"]
USER = ["api", "user", "--jq", ".login"]
SECRET = "fake-value-never-printed-7f3a"


class Preflight(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.tmp = self._tmp.name
        self.log = os.path.join(self.tmp, "gh-log")

    def env(self, rules, **extra):
        fx = os.path.join(self.tmp, "gh.json")
        with open(fx, "w", encoding="utf-8") as f:
            json.dump({"rules": rules}, f)
        base = {k: v for k, v in os.environ.items() if k not in preflight.TOKEN_VARS}
        base["GLD_ENGINE_HOME"] = os.path.join(self.tmp, "gld")
        base.update(extra)
        return fake_env(base=base, gh_fixtures=fx, gh_log=self.log)

    def run_cli(self, environ, *more):
        out = io.StringIO()
        rc = cli.main(["preflight", "--repo", REPO, *more], environ=environ, out=out)
        return rc, out.getvalue()

    def calls(self):
        return [c["argv"] for c in gh_calls(self.log)]

    def test_readable_repository_passes_with_exactly_two_reads(self):
        rc, text = self.run_cli(self.env([{"args": AUTH, "stdout": ""}, {"args": VIEW, "json": {"name": "app"}}]))
        self.assertEqual(rc, 0, text)
        self.assertEqual(text.splitlines()[0], f"preflight {REPO}: ok")
        self.assertIn("- gh-auth: ok", text)
        self.assertIn("- repo: ok", text)
        self.assertNotIn("fix:", text)
        self.assertEqual(self.calls(), [AUTH, VIEW])

    def test_auth_status_failing_beside_a_readable_repository_only_warns(self):
        """`gh auth status` exits 1 when any known account expired, an inactive one too (sprint/run.md Phase 0b)."""
        rc, text = self.run_cli(self.env([{"args": AUTH, "exit_code": 1, "stderr": "X expired"},
                                          {"args": VIEW, "json": {"name": "app"}}]))
        self.assertEqual(rc, 0, text)
        self.assertIn("- gh-auth: warn", text)
        self.assertNotIn("X expired", text)                 # the output of gh auth status is never shown
        self.assertEqual(self.calls(), [AUTH, VIEW])

    def test_not_logged_in_blocks_with_the_login_fix(self):
        rc, text = self.run_cli(self.env([{"args": AUTH, "exit_code": 1},
                                          {"args": VIEW, "exit_code": 1, "stderr": "HTTP 401: Bad credentials"}]))
        self.assertEqual(rc, 4, text)
        self.assertEqual(text.splitlines()[0], f"preflight {REPO}: blocked")
        self.assertIn("- repo: fail", text)
        self.assertIn("`gh auth login` with an account that can read acme/app", text)
        self.assertEqual(self.calls(), [AUTH, VIEW])

    def test_logged_in_without_access_names_the_account_and_the_owner(self):
        rc, text = self.run_cli(self.env([
            {"args": AUTH}, {"args": VIEW, "exit_code": 1, "stderr": "GraphQL: Could not resolve to a Repository"},
            {"args": USER, "stdout": "someone\n"}]))
        self.assertEqual(rc, 4, text)
        self.assertIn("- gh-auth: ok", text)
        self.assertIn("the gh account `someone` cannot read acme/app — `gh auth switch`", text)
        self.assertIn("access to acme", text)
        self.assertEqual(self.calls(), [AUTH, VIEW, USER])

    def test_an_environment_credential_is_named_by_presence_never_by_value(self):
        rc, text = self.run_cli(self.env([{"args": AUTH}, {"args": VIEW, "exit_code": 1, "stderr": "HTTP 401"}],
                                         GH_TOKEN=SECRET))
        self.assertEqual(rc, 4, text)
        self.assertIn("GH_TOKEN is set in the environment — gh uses it instead of its login", text)
        self.assertIn("`gh auth login` does not change it", text)
        self.assertNotIn(SECRET, text)
        rc, js = self.run_cli(self.env([{"args": AUTH}, {"args": VIEW, "exit_code": 1, "stderr": "HTTP 401"}],
                                       GH_TOKEN=SECRET), "--json")
        self.assertNotIn(SECRET, js)
        self.assertFalse(json.loads(js)["ok"])

    def test_github_not_answering_says_so(self):
        rc, text = self.run_cli(self.env([{"args": AUTH},
                                          {"args": VIEW, "exit_code": 1, "stderr": "HTTP 503: Service Unavailable"}]))
        self.assertEqual(rc, 4, text)
        self.assertIn("GitHub did not answer — check the network and run it again", text)
        self.assertEqual(self.calls(), [AUTH, VIEW])         # one try (no retry waits in a preflight)

    def test_a_wrong_answer_is_not_the_repository(self):
        rc, text = self.run_cli(self.env([{"args": AUTH}, {"args": VIEW, "json": {"name": "other"}},
                                          {"args": USER, "stdout": "someone\n"}]))
        self.assertEqual(rc, 4, text)
        self.assertIn("answered for 'other'", text)

    def test_gh_missing(self):
        environ = {"PATH": os.path.join(self.tmp, "empty"), "GLD_ENGINE_HOME": os.path.join(self.tmp, "gld"),
                   "HOME": self.tmp}
        os.makedirs(environ["PATH"])
        rc, text = self.run_cli(environ)
        self.assertEqual(rc, 4, text)
        self.assertIn("install the GitHub CLI (gh)", text)

    def test_a_local_repository_asks_github_nothing(self):
        out = io.StringIO()
        rc = cli.main(["preflight", "--repo", "local/app"], environ=self.env([]), out=out)
        self.assertEqual(rc, 0, out.getvalue())
        self.assertIn("- gh-auth: skip", out.getvalue())
        self.assertEqual(self.calls(), [])

    def test_write_permission_is_asked_in_the_same_read(self):
        """Readable is not writable: a public repository answers any account; the engine pushes and labels."""
        rc, text = self.run_cli(self.env([{"args": AUTH}, {"args": VIEW, "json": {"name": "app",
                                                                                "viewerPermission": "READ"}},
                                          {"args": USER, "stdout": "someone\n"}]))
        self.assertEqual(rc, 0, text)                        # a warning, not a block: an app token's answer
        self.assertIn("may only read acme/app (READ)", text)
        self.assertIn("write access to acme", text)
        for perm in ("WRITE", "ADMIN", None):                # None: an app token's answer has no permission
            answer = {"name": "app"} if perm is None else {"name": "app", "viewerPermission": perm}
            rc, text = self.run_cli(self.env([{"args": AUTH}, {"args": VIEW, "json": answer}]))
            self.assertEqual(rc, 0, (perm, text))

    def test_an_answer_that_is_not_an_object_is_not_the_repository(self):
        for answer in ([], [1], "x", None):
            rc, text = self.run_cli(self.env([{"args": AUTH}, {"args": VIEW, "json": answer},
                                              {"args": USER, "stdout": "someone\n"}]))
            self.assertEqual(rc, 4, (answer, text))
            self.assertIn("answered for None", text)

    def test_a_renamed_repository_says_its_new_name(self):
        rc, text = self.run_cli(self.env([{"args": AUTH}, {"args": VIEW, "json": {"name": "app2"}}]))
        self.assertEqual(rc, 4, text)
        self.assertIn("GitHub answers for `app2` — the repository was renamed or moved", text)

    def test_the_rate_limit_says_wait(self):
        rc, text = self.run_cli(self.env([{"args": AUTH}, {"args": VIEW, "exit_code": 1,
                                                           "stderr": "HTTP 403: API rate limit exceeded"}]))
        self.assertEqual(rc, 4, text)
        self.assertIn("rate limit — wait a few minutes", text)

    def test_github_token_alone_is_named_too(self):
        rc, text = self.run_cli(self.env([{"args": AUTH}, {"args": VIEW, "exit_code": 1, "stderr": "HTTP 401"}],
                                         GITHUB_TOKEN=SECRET))
        self.assertEqual(rc, 4, text)
        self.assertIn("GITHUB_TOKEN is set in the environment", text)
        self.assertNotIn(SECRET, text)

    def test_a_timeout_and_a_gh_that_does_not_start(self):
        """Gh.call turns a timeout into GhError(returncode None, stderr "timeout") and a failed exec into returncode
        None with the OS error — the one answers "GitHub did not answer", the other "reinstall"."""
        class Stub:
            def __init__(self, err):
                self.err = err

            def call(self, *args, **kw):
                raise self.err
        timeout = preflight.github_checks(REPO, {}, lambda: Stub(github.GhError("t", (), None, "timeout")))
        self.assertEqual([c["status"] for c in timeout], ["fail", "fail"])
        self.assertIn("GitHub did not answer", timeout[1]["fix"])
        broken = preflight.github_checks(REPO, {}, lambda: Stub(github.GhError("x", (), None, "Exec format error")))
        self.assertIn("reinstall the GitHub CLI", broken[1]["fix"])

    def test_without_repo_a_checkout_is_needed(self):
        out = io.StringIO()
        self.assertEqual(cli.main(["preflight"], environ=self.env([]), out=out), 2)
        self.assertEqual(self.calls(), [])

    def test_json_shape(self):
        rc, js = self.run_cli(self.env([{"args": AUTH}, {"args": VIEW, "json": {"name": "app"}}]), "--json")
        obj = json.loads(js)
        self.assertEqual((rc, obj["command"], obj["repo"], obj["ok"]), (0, "preflight", REPO, True))
        self.assertEqual([c["id"] for c in obj["checks"]], ["gh-auth", "repo"])
        self.assertEqual({tuple(c) for c in obj["checks"]}, {("id", "status", "detail", "fix")})

    def test_the_auth_call_is_exactly_gh_auth_status(self):
        """No argument is ever added to `gh auth status` (a flag that shows the token is forbidden)."""
        self.assertEqual(preflight.AUTH_ARGS, ("auth", "status"))


class SetupNotices(Base):
    """N11: `/gld status` (--local) and the start of a dev / flow / resume (--checkout) say what the clone lacks."""

    def setUp(self):
        super().setUp()
        self.log = os.path.join(self.tmp, "gh-log")
        fx = os.path.join(self.tmp, "gh.json")
        with open(fx, "w", encoding="utf-8") as f:
            json.dump({"rules": [{"args": AUTH}, {"args": VIEW, "json": {"name": "app"}}]}, f)
        base = {k: v for k, v in self.environ.items() if k not in preflight.TOKEN_VARS}
        self.env = fake_env(base=base, gh_fixtures=fx, gh_log=self.log)

    def run_cli(self, *more):
        out = io.StringIO()
        rc = cli.main(["preflight", "--repo", REPO, *more], environ=self.env, out=out)
        return rc, out.getvalue()

    def run_cli_bare(self, *more):
        out = io.StringIO()
        rc = cli.main(["preflight", *more], environ=self.env, out=out)
        return rc, out.getvalue()

    def local(self):
        rc, js = self.run_cli("--checkout", self.top, "--local", "--json")
        self.assertEqual(gh_calls(self.log), [], "--local asks gh nothing")
        obj = json.loads(js)
        return rc, {c["id"]: c for c in obj["checks"]}, obj

    def test_a_fresh_clone_without_the_hook_is_told_update_and_nothing_is_installed(self):
        self.put_file(".claude/guild/harness.json", harness())
        rc, checks, obj = self.local()
        self.assertEqual((rc, obj["ok"]), (0, True))                 # a notice never blocks
        self.assertEqual(list(checks), ["hook", "harness-version"])
        self.assertEqual(checks["hook"]["status"], "warn")
        self.assertIn(": missing)", checks["hook"]["detail"])
        self.assertIn("`.git/hooks/` is not tracked", checks["hook"]["detail"])
        self.assertTrue(checks["hook"]["fix"].startswith("/gld update"))
        self.assertEqual(checks["harness-version"]["status"], "ok")
        self.assertFalse(os.path.lexists(os.path.join(self.top, ".git", "hooks", "pre-commit")), "nothing installed")

    def test_after_update_reinstalled_the_hook_nothing_is_said(self):
        self.put_file(".claude/guild/harness.json", harness())
        self.install("update", only=["hook"])                        # the path the notice names
        rc, checks, _ = self.local()
        self.assertEqual((rc, checks["hook"]["status"], checks["harness-version"]["status"]), (0, "ok", "ok"))
        rc, text = self.run_cli("--checkout", self.top, "--local")
        self.assertNotIn("fix:", text)

    def test_a_hook_manager_without_the_gate_needs_a_person(self):
        self.put_file(".claude/guild/harness.json", harness())
        self.put_file("lefthook.yml", "pre-commit:\n  commands:\n    lint:\n      run: make lint\n")
        _, checks, _ = self.local()
        self.assertEqual(checks["hook"]["status"], "warn")
        self.assertIn("needs a person", checks["hook"]["fix"])

    def test_an_older_harness_is_told_update(self):
        self.put_file(".claude/guild/harness.json", harness(version="1.0.0"))
        self.install("update", only=["hook"])
        _, checks, _ = self.local()
        self.assertEqual(checks["harness-version"]["status"], "warn")
        self.assertIn(f"harness is 1.0.0, the installed plugin {VERSION}", checks["harness-version"]["detail"])
        self.assertTrue(checks["harness-version"]["fix"].startswith("/gld update"))

    def test_a_newer_harness_means_a_newer_plugin_exists(self):
        """(b) without a network call: a plugin newer than this machine's updated the repository."""
        self.put_file(".claude/guild/harness.json", harness(version="99.0.0"))
        self.install("update", only=["hook"])
        _, checks, _ = self.local()
        self.assertEqual(checks["harness-version"]["status"], "warn")
        self.assertIn("newer than the installed plugin", checks["harness-version"]["detail"])
        self.assertIn("marketplace update", checks["harness-version"]["fix"])

    def test_no_harness_is_told_init_only(self):
        _, checks, _ = self.local()
        self.assertEqual(list(checks), ["harness"])
        self.assertEqual(checks["harness"]["fix"], "/gld init")

    def test_a_folder_that_is_not_a_checkout(self):
        plain = os.path.join(self.tmp, "plain")
        os.makedirs(plain)
        rc, js = self.run_cli("--checkout", plain, "--local", "--json")
        self.assertEqual(rc, 0, js)
        self.assertIn("not a git checkout", json.loads(js)["checks"][0]["detail"])

    def test_the_start_check_is_github_then_the_setup(self):
        self.put_file(".claude/guild/harness.json", harness())
        rc, text = self.run_cli("--checkout", self.top)
        self.assertEqual(rc, 0, text)
        self.assertEqual([l.split(":")[0] for l in text.splitlines() if l.startswith("- ")],
                         ["- gh-auth", "- repo", "- hook", "- harness-version"])
        self.assertEqual([c["argv"] for c in gh_calls(self.log)], [AUTH, VIEW])

    def test_without_repo_the_origin_on_github_is_the_repository(self):
        """The commands run it without --repo when their own `gh repo view` failed — the case it is for."""
        self.put_file(".claude/guild/harness.json", harness())
        self.repo.git("remote", "add", "origin", "git@github.com:acme/app.git")
        rc, text = self.run_cli_bare("--checkout", self.top)
        self.assertEqual(rc, 0, text)
        self.assertEqual(text.splitlines()[0], f"preflight {REPO}: ok")
        self.assertEqual([c["argv"] for c in gh_calls(self.log)], [AUTH, VIEW])

    def test_an_origin_not_on_github_asks_for_repo_and_never_prints_a_credential(self):
        self.put_file(".claude/guild/harness.json", harness())
        self.repo.git("remote", "add", "origin", f"https://someone:{SECRET}@gitlab.example/a/b.git")
        rc, text = self.run_cli_bare("--checkout", self.top)
        self.assertEqual(rc, 4, text)
        self.assertIn("is not a github.com repository", text)
        self.assertIn("run it with --repo OWNER/REPO", text)
        self.assertNotIn(SECRET, text)
        self.assertEqual(gh_calls(self.log), [])
        self.assertTrue(text.startswith("preflight -: blocked"), text)

    def test_no_origin(self):
        self.put_file(".claude/guild/harness.json", harness())
        rc, text = self.run_cli_bare("--checkout", self.top)
        self.assertEqual(rc, 4, text)
        self.assertIn("the checkout has no readable origin", text)

    def test_a_manager_that_registers_the_gate_but_is_not_installed_in_this_clone(self):
        """The fresh clone of a lefthook repository: the config names the gate, `lefthook install` never ran."""
        self.put_file(".claude/guild/harness.json", harness())
        self.put_file("lefthook.yml", "pre-commit:\n  commands:\n    guild-gate:\n      run: python3 "
                                      ".claude/guild/gates/scripts/gate_precommit.py --git-hook\n")
        self.commit()
        _, checks, _ = self.local()
        self.assertEqual(checks["hook"]["status"], "warn", checks)
        self.assertIn("lefthook registers the commit gate but is not installed in this clone", checks["hook"]["detail"])
        self.assertTrue(checks["hook"]["fix"].startswith("lefthook install"))
        self.assertFalse(os.path.lexists(os.path.join(self.top, ".git", "hooks", "pre-commit")))

    def test_a_harness_json_that_is_a_link_is_a_notice_not_a_traceback(self):
        self.put_file("elsewhere.json", harness())
        os.makedirs(os.path.join(self.top, ".claude", "guild"), exist_ok=True)
        os.symlink(os.path.join(self.top, "elsewhere.json"), os.path.join(self.top, ".claude", "guild", "harness.json"))
        rc, checks, _ = self.local()
        self.assertEqual((rc, list(checks)), (0, ["harness"]))
        self.assertIn("cannot be read", checks["harness"]["detail"])

    def test_a_hooks_path_folder_is_not_called_untracked(self):
        self.put_file(".claude/guild/harness.json", harness())
        self.repo.git("config", "core.hooksPath", ".githooks")
        _, checks, _ = self.local()
        self.assertEqual(checks["hook"]["status"], "warn")
        self.assertIn("core.hooksPath sends git to that folder", checks["hook"]["detail"])
        self.assertNotIn("not tracked", checks["hook"]["detail"])

    def test_local_needs_a_checkout(self):
        rc, text = self.run_cli("--local")
        self.assertEqual(rc, 2, text)
        self.assertEqual(gh_calls(self.log), [])


if __name__ == "__main__":
    unittest.main()
