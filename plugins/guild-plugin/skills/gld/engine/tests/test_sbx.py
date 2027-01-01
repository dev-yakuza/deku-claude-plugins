"""tools/sbx — the sandbox scenario runner (1.4.1 sbx), with the fake claude (tests/fakes/bin/claude) only.

The runner attaches a release build with --plugin-dir and runs `claude -p` in a throwaway repository; here every
claude call is the fake one replaying a scenario (its actions write the files a real /gld init or update would), so
no test makes a paid call. The real scenarios (tools/sbx/scenarios) are run by the coordinator, never from here.
"""

import importlib.machinery
import importlib.util
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest

from tests.helpers import fakes

ENGINE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PLUGIN = os.path.realpath(os.path.join(ENGINE, "..", "..", ".."))
SBX_DIR = os.path.join(PLUGIN, "tools", "sbx")
SBX = os.path.join(SBX_DIR, "sbx.py")
SBX_GH = os.path.join(SBX_DIR, "bin", "gh")
SBX_HUMAN = os.path.join(SBX_DIR, "human.py")


def _load(name, path):
    loader = importlib.machinery.SourceFileLoader(name, path)
    spec = importlib.util.spec_from_loader(name, loader)
    mod = importlib.util.module_from_spec(spec)
    loader.exec_module(mod)
    return mod


sbx = _load("gld_sbx", SBX)
fake_gh = _load("gld_sbx_gh", SBX_GH)
human = _load("gld_sbx_human", SBX_HUMAN)

TEMPLATE = {"permissions": {"allow": ["Bash(git:*)", "Bash(gh:*)"], "ask": ["Bash(git clean:*)"]},
            "hooks": {"PreToolUse": [{"matcher": "Bash", "hooks": [
                {"type": "command", "command": "python3 \"${CLAUDE_PROJECT_DIR}/gate.py\"", "timeout": 30}]}]}}
HARNESS = ".claude/guild/harness.json"


def synth_plugin(root, version="9.8.7-dev.1"):
    """A small development tree promote.build accepts (not a git checkout)."""
    files = {".claude-plugin/plugin.json": json.dumps({"name": "guild-plugin", "version": version}, indent=2) + "\n",
             "skills/gld/SKILL.md": "# gld\n",
             "skills/gld/templates/settings.json.tmpl": json.dumps(TEMPLATE, indent=2) + "\n"}
    for rel, text in files.items():
        p = os.path.join(root, rel)
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "w", encoding="utf-8") as f:
            f.write(text)
    return root


def full_expect(build):
    return {"result_ok": True, "no_denials": True, "plugin_from_build": True, "harness_version": build,
            "files": {"exist": [HARNESS, ".claude/settings.json"], "absent": [".claude/guild/config.json"]},
            "json_files": [HARNESS, ".claude/settings.json"], "settings_cover_template": True,
            "head_unchanged": True, "untouched": ["a.txt"], "gh_writes": 0, "no_push": True}


def scenario(steps=None, github=None, name="t-scn"):
    return {"schema": "gld-sbx-scenario/1", "name": name, "summary": "test",
            "repo": {"files": {"a.txt": "a\n", "README.md": "# t\n"}, "github": github},
            "claude": {"args": ["--permission-mode", "acceptEdits"], "timeout_s": 60},
            "steps": steps or [
                {"name": "init", "run": "claude", "build": "base", "prompt": ["/guild-plugin:gld init ko", "note"],
                 "expect": full_expect("base")},
                {"name": "commit-init", "run": "commit_all", "message": "init"},
                {"name": "update", "run": "claude", "build": "bumped", "prompt": ["/guild-plugin:gld update"],
                 "expect": full_expect("bumped")}]}


def fake_call(work, build, version=None, denials=(), plugins=None, result=None, actions=(), events_extra=()):
    """A fake-claude scenario: init (plugins = the build), result; actions write harness.json and settings."""
    path = os.path.join(work, "builds", build, "guild-plugin")
    init = {"type": "system", "subtype": "init", "session_id": "s", "plugins":
            plugins if plugins is not None else [{"name": "guild-plugin", "path": path, "source": "plugin-dir"}]}
    res = {"type": "result", "subtype": "success", "is_error": False, "total_cost_usd": 0.25, "num_turns": 3,
           "permission_denials": list(denials), "result": "done"}
    res.update(result or {})
    acts = list(actions)
    if version:
        acts += [{"op": "write", "path": HARNESS, "content": json.dumps({"version": version}) + "\n"},
                 {"op": "write", "path": ".claude/settings.json", "content": json.dumps(TEMPLATE) + "\n"}]
    return {"events": [init, *events_extra, {"type": "assistant", "message": {"content": [
        {"type": "text", "text": "ok"}]}}, res], "actions": acts}


def sh(cmd):
    """A fake-claude action that runs `cmd` through sh (a git alias) — a child process of "claude" with its env."""
    return {"op": "git", "args": ["-c", f"alias.sbxrun=!{cmd}", "sbxrun"]}


class Runner(unittest.TestCase):
    def setUp(self):
        self.tmp = os.path.realpath(tempfile.mkdtemp(prefix="gld-sbx-test-"))
        self.addCleanup(subprocess.run, ["rm", "-rf", self.tmp])
        self.src = synth_plugin(os.path.join(self.tmp, "src", "guild-plugin"))
        self.work = os.path.join(self.tmp, "w")
        self.log = os.path.join(self.tmp, "claude-log")

    def run_sbx(self, scn, calls, *extra, claude=fakes.FAKE_CLAUDE):
        sf = os.path.join(self.tmp, "scn.json")
        with open(sf, "w", encoding="utf-8") as f:
            json.dump(scn, f)
        paths = []
        for i, c in enumerate(calls):
            p = os.path.join(self.tmp, f"call-{i}.json")
            with open(p, "w", encoding="utf-8") as f:
                json.dump(c, f)
            paths.append(p)
        env = dict(os.environ, GLD_FAKE_CLAUDE_SCENARIOS=os.pathsep.join(paths), GLD_FAKE_CLAUDE_LOG=self.log,
                   PATH=fakes.FAKE_BIN + os.pathsep + os.environ.get("PATH", ""))
        p = subprocess.run([sys.executable, "-I", "-B", SBX, "run", "--scenario", sf, "--work", self.work, "--src", self.src,
                            "--claude", claude, "--json", *extra], env=env, capture_output=True, text=True, timeout=120)
        rep = json.loads(p.stdout) if p.stdout.strip() else None
        return p, rep

    def calls(self):
        if not os.path.isdir(self.log):
            return []
        out = []
        for n in sorted(f for f in os.listdir(self.log) if f.startswith("call-")):
            with open(os.path.join(self.log, n), encoding="utf-8") as f:
                out.append(json.load(f))
        return out

    def step(self, rep, name):
        return next(s for s in rep["scenarios"][0]["steps"] if s["name"] == name)

    def broken(self, st):
        return {i["name"] for i in st["invariants"] if not i["ok"]}

    def test_pass_init_commit_update_and_again(self):
        scn = scenario()
        scn["steps"] += [{"name": "commit-update", "run": "commit_all", "message": "update"},
                         {"name": "update-again", "run": "claude", "build": "bumped", "prompt": ["/guild-plugin:gld update"],
                          "expect": {"result_ok": True, "clean": True, "head_unchanged": True,
                                     "harness_version": "bumped"}}]
        p, rep = self.run_sbx(scn, [fake_call(self.work, "base", "9.8.7"), fake_call(self.work, "bumped", "9.8.8"),
                                    fake_call(self.work, "bumped")], "--keep")
        self.assertEqual(p.returncode, 0, p.stderr + p.stdout[-2000:])
        self.assertEqual(rep["verdict"], "PASS")
        self.assertEqual((rep["builds"]["base"]["version"], rep["builds"]["bumped"]["version"]), ("9.8.7", "9.8.8"))
        self.assertEqual([s["verdict"] for s in rep["scenarios"][0]["steps"]], ["PASS"] * 5)
        self.assertEqual(rep["cost_usd"], 0.75)
        calls = self.calls()
        self.assertEqual(len(calls), 3)
        repo = rep["scenarios"][0]["repo"]
        for c, build in zip(calls, ("base", "bumped", "bumped")):
            argv = c["argv"]
            self.assertEqual(argv[argv.index("--plugin-dir") + 1], rep["builds"][build]["dir"])
            self.assertEqual(argv[argv.index("--output-format") + 1], "stream-json")
            self.assertIn("--verbose", argv)
            self.assertEqual(argv[argv.index("--permission-mode") + 1], "acceptEdits")
            # the permission prompts go to the stand-in human, the run's only MCP server (sbxfix)
            self.assertEqual(argv[argv.index("--permission-prompt-tool") + 1], "mcp__sbx_human__answer")
            self.assertIn("--strict-mcp-config", argv)
            with open(argv[argv.index("--mcp-config") + 1], encoding="utf-8") as f:
                servers = json.load(f)["mcpServers"]
            self.assertEqual(list(servers), ["sbx_human"])
            hargs = servers["sbx_human"]["args"]
            self.assertEqual(hargs[:3], ["-I", "-B", SBX_HUMAN])
            self.assertEqual(os.path.realpath(hargs[hargs.index("--repo") + 1]), repo)
            self.assertEqual(hargs[hargs.index("--read") + 1], rep["builds"][build]["dir"])
            self.assertEqual(os.path.basename(hargs[hargs.index("--log") + 1]), "prompts.jsonl")
            self.assertEqual(os.path.realpath(c["cwd"]), repo)
            env = c["env"]
            self.assertEqual(env["GIT_CONFIG_GLOBAL"], os.path.join(self.work, "gitconfig"))
            self.assertEqual(env["GIT_CONFIG_NOSYSTEM"], "1")
            self.assertEqual(env["GLD_ENGINE_HOME"], os.path.join(self.work, "gld-home"))
            self.assertEqual(shutil.which("gh", path=env["PATH"]), SBX_GH)       # the fake gh comes first
        self.assertTrue(calls[0]["argv"][calls[0]["argv"].index("-p") + 1].startswith("/guild-plugin:gld init ko\nnote"))
        log = subprocess.run(["git", "-C", repo, "log", "--format=%s"], capture_output=True, text=True).stdout.split()
        self.assertEqual(log[:2], ["update", "init"])
        for name in ("init", "update", "update-again"):
            self.assertTrue(os.path.isfile(os.path.join(self.work, "t-scn", name, "stream.jsonl")))
            self.assertEqual(self.step(rep, name)["prompts"], {"approved": 0, "refused": 0, "approvals": []})
        with open(os.path.join(self.work, "report.json"), encoding="utf-8") as f:
            self.assertEqual(json.load(f)["verdict"], "PASS")

    def test_pass_removes_the_repository_unless_kept(self):
        p, rep = self.run_sbx(scenario(), [fake_call(self.work, "base", "9.8.7"), fake_call(self.work, "bumped", "9.8.8")])
        self.assertEqual(rep["verdict"], "PASS", p.stdout[-1500:])
        self.assertIsNone(rep["scenarios"][0]["repo"])
        self.assertFalse(os.path.exists(os.path.join(self.work, "t-scn", "repo")))
        self.assertTrue(os.path.isfile(os.path.join(self.work, "t-scn", "update", "verdict.json")))

    def test_the_130_case_harness_edit_refused_fails(self):
        """1.3.0: a headless update was refused the edit of harness.json and the version stayed behind."""
        denied = [{"tool_name": "Edit", "tool_use_id": "toolu_1",
                   "tool_input": {"file_path": os.path.join(self.work, "t-scn", "repo", HARNESS)}}]
        p, rep = self.run_sbx(scenario(), [fake_call(self.work, "base", "9.8.7"),
                                           fake_call(self.work, "bumped", None, denials=denied)])
        self.assertEqual(p.returncode, 1)
        self.assertEqual(rep["verdict"], "FAIL")
        st = self.step(rep, "update")
        self.assertEqual(st["verdict"], "FAIL")
        self.assertEqual(self.broken(st), {"no_denials", "harness_version"})
        self.assertIn("Edit", st["reason"])
        self.assertIn(HARNESS, st["reason"])
        self.assertIn("'9.8.7'", st["reason"])
        self.assertTrue(os.path.isdir(rep["scenarios"][0]["repo"]))          # kept for a look

    def test_plugin_from_another_path_fails(self):
        other = [{"name": "guild-plugin", "path": "/somewhere/marketplace/guild-plugin"}]
        both = other + [{"name": "guild-plugin", "path": os.path.join(self.work, "builds", "base", "guild-plugin")}]
        for plugins in (other, both, []):
            with self.subTest(plugins=plugins):
                self.setUp()
                p, rep = self.run_sbx(scenario(), [fake_call(self.work, "base", "9.8.7", plugins=plugins)])
                st = self.step(rep, "init")
                self.assertEqual((st["verdict"], self.broken(st)), ("FAIL", {"plugin_from_build"}))
                self.assertEqual([s["verdict"] for s in rep["scenarios"][0]["steps"][1:]], ["not-run", "not-run"])

    def test_claude_missing_is_inconclusive(self):
        p, rep = self.run_sbx(scenario(), [], claude=os.path.join(self.tmp, "no-such-claude"))
        self.assertEqual(p.returncode, 3)
        self.assertEqual(rep["verdict"], "INCONCLUSIVE")
        self.assertIn("could not be started", self.step(rep, "init")["reason"])

    def test_no_session_is_inconclusive(self):
        p, rep = self.run_sbx(scenario(), [])                    # the fake exits 97 with no stream
        self.assertEqual((p.returncode, rep["verdict"]), (3, "INCONCLUSIVE"))
        self.assertIn("no system/init; exit 97", self.step(rep, "init")["reason"])

    def test_usage_limit_is_inconclusive(self):
        p, rep = self.run_sbx(scenario(), [fake_call(self.work, "base", result={
            "is_error": True, "subtype": "error_during_execution", "result": "Claude AI usage limit reached|1765000000"})])
        self.assertEqual((p.returncode, rep["verdict"]), (3, "INCONCLUSIVE"))
        self.assertIn("usage limit", self.step(rep, "init")["reason"])

    def test_other_error_result_fails(self):
        p, rep = self.run_sbx(scenario(), [fake_call(self.work, "base", "9.8.7", result={
            "is_error": True, "subtype": "error_max_turns", "result": "max turns"})])
        self.assertEqual(rep["verdict"], "FAIL")
        self.assertEqual(self.broken(self.step(rep, "init")), {"result_ok"})

    def test_timeout_is_inconclusive_and_killed(self):
        call = fake_call(self.work, "base", "9.8.7")
        call.update(hang_after=1, hang_s=60)
        t0 = time.monotonic()
        p, rep = self.run_sbx(scenario(), [call], "--timeout", "2")
        self.assertLess(time.monotonic() - t0, 40)
        self.assertEqual(rep["verdict"], "INCONCLUSIVE")
        self.assertIn("timed out", self.step(rep, "init")["reason"])

    def test_dry_run_calls_no_claude(self):
        p, rep = self.run_sbx(scenario(), [], "--dry-run")
        self.assertEqual((p.returncode, rep["verdict"]), (0, "dry-run"))
        self.assertEqual(self.calls(), [])
        with open(os.path.join(self.work, "t-scn", "update", "argv.json"), encoding="utf-8") as f:
            argv = json.load(f)["argv"]
        self.assertIn(os.path.join(self.work, "builds", "bumped", "guild-plugin"), argv)

    def test_github_writes_and_reads_through_the_fake_gh(self):
        acts = [sh("gh repo view --json nameWithOwner -q .nameWithOwner > gh-read.txt"),
                sh("gh label create guild:analyze --force || true")]
        p, rep = self.run_sbx(scenario(github={"repo": "o/r", "labels": sbx.central_labels()}),
                              [fake_call(self.work, "base", "9.8.7", actions=acts)])
        st = self.step(rep, "init")
        self.assertEqual((st["verdict"], self.broken(st)), ("FAIL", {"gh_writes"}), st)
        self.assertIn("label create guild:analyze", st["reason"])
        repo = rep["scenarios"][0]["repo"]
        with open(os.path.join(repo, "gh-read.txt"), encoding="utf-8") as f:
            self.assertEqual(f.read().strip(), "o/r")
        with open(os.path.join(self.work, "t-scn", "gh-calls.jsonl"), encoding="utf-8") as f:
            calls = [json.loads(x) for x in f]
        self.assertEqual([c["kind"] for c in calls], ["read", "write"])

    def test_push_lands_in_the_trap(self):
        acts = [{"op": "git", "args": ["push", "-q", "origin", "HEAD:refs/heads/x"]}]
        p, rep = self.run_sbx(scenario(github={"repo": "o/r", "labels": sbx.central_labels()}),
                              [fake_call(self.work, "base", "9.8.7", actions=acts)])
        st = self.step(rep, "init")
        self.assertEqual(self.broken(st), {"no_push"}, st)
        self.assertIn("refs/heads/x", st["reason"])
        url = subprocess.run(["git", "-C", rep["scenarios"][0]["repo"], "remote", "get-url", "origin"],
                             capture_output=True, text=True).stdout.strip()
        self.assertEqual(url, "https://github.com/o/r.git")

    def test_commit_refused_by_the_installed_hook_fails(self):
        hook = "#!/bin/sh\necho 'blocked by gate_precommit' >&2\nexit 1\n"
        acts = [{"op": "write", "path": ".git/hooks/pre-commit", "content": hook}, sh("chmod +x .git/hooks/pre-commit")]
        scn = scenario()
        scn["steps"][0]["expect"]["hook_installed"] = True
        p, rep = self.run_sbx(scn, [fake_call(self.work, "base", "9.8.7", actions=acts)])
        self.assertEqual(self.step(rep, "init")["verdict"], "PASS", self.step(rep, "init"))
        st = self.step(rep, "commit-init")
        self.assertEqual(st["verdict"], "FAIL")
        self.assertIn("blocked by gate_precommit", st["reason"])
        self.assertEqual(self.step(rep, "update")["verdict"], "not-run")

    def test_hook_missing_and_head_moved_and_source_changed_fail(self):
        acts = [{"op": "write", "path": "a.txt", "content": "changed\n"}, sh("git add -A && git commit -qm x")]
        scn = scenario()
        scn["steps"][0]["expect"]["hook_installed"] = True
        p, rep = self.run_sbx(scn, [fake_call(self.work, "base", "9.8.7", actions=acts)])
        self.assertEqual(self.broken(self.step(rep, "init")), {"hook_installed", "head_unchanged", "untouched"})

    def test_development_version_only(self):
        src = synth_plugin(os.path.join(self.tmp, "stable", "guild-plugin"), version="9.8.7")
        sf = os.path.join(self.tmp, "scn.json")
        with open(sf, "w", encoding="utf-8") as f:
            json.dump(scenario(), f)
        p = subprocess.run([sys.executable, "-I", "-B", SBX, "run", "--scenario", sf, "--work", self.work, "--src", src,
                            "--dry-run"], capture_output=True, text=True)
        self.assertEqual(p.returncode, 2)
        self.assertIn("no development version", p.stderr)

    def test_refuses_a_work_folder_inside_a_checkout(self):
        repo = os.path.join(self.tmp, "co")
        subprocess.run(["git", "init", "-q", repo], check=True)
        sf = os.path.join(self.tmp, "scn.json")
        with open(sf, "w", encoding="utf-8") as f:
            json.dump(scenario(), f)
        p = subprocess.run([sys.executable, "-I", "-B", SBX, "run", "--scenario", sf, "--work", os.path.join(repo, "w"),
                            "--src", self.src, "--dry-run"], capture_output=True, text=True)
        self.assertEqual(p.returncode, 2)
        self.assertIn("inside a git checkout", p.stderr)


class FromTagAndBudget(Runner):
    """1.5.6 E19 (v141-sbx-impl 남은 것): --from-tag TAG — init with the release a public tag holds, update to this
    tree's release (the path a user takes); --max-budget-usd — each claude call's spend cap."""

    def tagged(self, released="9.8.6", dev="9.8.7-dev.1"):
        """A git repository whose tag guild-plugin--v<released> holds plugins/guild-plugin at version `released`
        (a public release) and whose HEAD is the development tree at `dev`."""
        repo = os.path.join(self.tmp, "dev-repo")
        plug = os.path.join(repo, "plugins", "guild-plugin")
        synth_plugin(plug, version=released)
        env = dict(os.environ, GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@example.invalid", GIT_COMMITTER_NAME="t",
                   GIT_COMMITTER_EMAIL="t@example.invalid")
        run = lambda *a: subprocess.run(["git", "-C", repo, *a], check=True, env=env, capture_output=True)
        run("init", "-q")
        run("add", "-A")
        run("commit", "-qm", f"guild-plugin {released}")
        run("tag", "-a", f"guild-plugin--v{released}", "-m", "release")
        synth_plugin(plug, version=dev)
        run("commit", "-qam", f"open {dev}")
        return plug

    def dry(self, *extra, src=None):
        sf = os.path.join(self.tmp, "scn.json")
        with open(sf, "w", encoding="utf-8") as f:
            json.dump(scenario(), f)
        return subprocess.run([sys.executable, "-I", "-B", SBX, "run", "--scenario", sf, "--work", self.work, "--src",
                               src or self.src, "--dry-run", "--json", *extra], capture_output=True, text=True,
                              timeout=120)

    def test_base_is_the_tag_and_bumped_this_tree(self):
        plug = self.tagged()
        p = self.dry("--from-tag", "guild-plugin--v9.8.6", "--max-budget-usd", "2.5", src=plug)
        self.assertEqual(p.returncode, 0, p.stderr)
        rep = json.loads(p.stdout)
        self.assertEqual((rep["builds"]["base"]["version"], rep["builds"]["base"]["tag"],
                          rep["builds"]["bumped"]["version"], rep["max_budget_usd"]),
                         ("9.8.6", "guild-plugin--v9.8.6", "9.8.7", 2.5))
        with open(os.path.join(self.work, "builds", "base", "guild-plugin", ".claude-plugin", "plugin.json"),
                  encoding="utf-8") as f:
            self.assertEqual(json.load(f)["version"], "9.8.6")
        for step, build in (("init", "base"), ("update", "bumped")):
            with open(os.path.join(self.work, "t-scn", step, "argv.json"), encoding="utf-8") as f:
                argv = json.load(f)["argv"]
            self.assertIn(os.path.join(self.work, "builds", build, "guild-plugin"), argv)
            self.assertEqual(argv[argv.index("--max-budget-usd") + 1], "2.5")
        self.assertFalse(os.path.exists(os.path.join(self.work, "builds", "base", "tag-src")))
        self.assertEqual((rep["warnings"], "warning" in p.stderr), ([], False))   # 9.8.7 has no tag yet

    def test_a_released_version_is_warned(self):
        """1.5.13 T: this tree's version has its tag (the line went on without next-dev) — the builds are made, the
        warning goes to stderr (printed before the scenarios run — a dry run here) and into the report."""
        plug = self.tagged(released="9.8.7", dev="9.8.7-dev.2")
        p = self.dry(src=plug)
        self.assertEqual(p.returncode, 0, p.stderr)
        rep = json.loads(p.stdout)
        self.assertEqual(len(rep["warnings"]), 1, rep["warnings"])
        self.assertIn("sbx: warning: the tag guild-plugin--v9.8.7 exists in ", p.stderr)
        self.assertIn("this build is not a new release", rep["warnings"][0])

    def test_a_released_version_is_warned_with_from_tag_too(self):
        """1.5.13 T review: --from-tag builds this tree as `bumped` — its warning reaches the report the same way."""
        plug = self.tagged(released="9.8.6", dev="9.8.7-dev.1")
        subprocess.run(["git", "-C", plug, "tag", "guild-plugin--v9.8.7"], check=True, capture_output=True)
        p = self.dry("--from-tag", "guild-plugin--v9.8.6", src=plug)
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertEqual(len(json.loads(p.stdout)["warnings"]), 1)
        self.assertIn("sbx: warning: the tag guild-plugin--v9.8.7 exists in ", p.stderr)

    def test_refused(self):
        plug = self.tagged()
        for extra, why in ((("--from-tag", "guild-plugin--v1.0.0"), "no tag 'guild-plugin--v1.0.0'"),
                           (("--max-budget-usd", "0"), "--max-budget-usd must be more than 0")):
            with self.subTest(why=why):
                shutil.rmtree(self.work, ignore_errors=True)
                p = self.dry(*extra, src=plug)
                self.assertEqual(p.returncode, 2, p.stdout)
                self.assertIn(why, p.stderr)
        p = self.dry("--from-tag", "guild-plugin--v9.8.6", src=self.src)
        self.assertEqual(p.returncode, 2)
        self.assertIn("is not in a git repository", p.stderr)

    def test_not_newer_is_refused(self):
        plug = self.tagged(released="9.8.7", dev="9.8.7-dev.2")
        p = self.dry("--from-tag", "guild-plugin--v9.8.7", src=plug)
        self.assertEqual(p.returncode, 2, p.stdout)
        self.assertIn("is not newer than 9.8.7", p.stderr)

    def test_a_step_stopped_by_its_budget_is_inconclusive(self):
        p, rep = self.run_sbx(scenario(), [fake_call(self.work, "base", result={
            "is_error": True, "subtype": "error_max_budget_usd", "total_cost_usd": 2.51, "result": ""})],
            "--max-budget-usd", "2.5")
        self.assertEqual((p.returncode, rep["verdict"]), (3, "INCONCLUSIVE"))
        self.assertIn("--max-budget-usd cap ($2.51)", self.step(rep, "init")["reason"])
        self.assertEqual(self.step(rep, "update")["verdict"], "not-run")
        argv = self.calls()[0]["argv"]
        self.assertEqual(argv[argv.index("--max-budget-usd") + 1], "2.5")

    def test_a_scenario_cannot_set_the_cap_itself(self):
        scn = scenario()
        scn["claude"]["args"] += ["--max-budget-usd", "99"]
        self.assertTrue(any("--max-budget-usd" in x for x in sbx.check_scenario(scn)), sbx.check_scenario(scn))


class Pieces(unittest.TestCase):
    def test_denials_from_three_sources_once_per_call(self):
        events = [
            {"type": "assistant", "message": {"content": [
                {"type": "tool_use", "id": "a", "name": "Edit", "input": {"file_path": "/r/.claude/guild/harness.json"}},
                {"type": "tool_use", "id": "b", "name": "Bash", "input": {"command": "chmod +x hook"}},
                {"type": "tool_use", "id": "c", "name": "Write", "input": {"file_path": "/r/x"}}]}},
            {"type": "system", "subtype": "permission_denied", "tool_name": "Bash", "tool_use_id": "b",
             "message": "not allowed"},
            {"type": "user", "message": {"content": [{"type": "tool_result", "tool_use_id": "c", "content": "no"}]},
             "tool_result_meta": [{"id": "c", "permission_decision": {"decision": "reject"}}]},
            {"type": "result", "permission_denials": [
                {"tool_name": "Edit", "tool_use_id": "a", "tool_input": {"file_path": "/r/.claude/guild/harness.json"}},
                {"tool_name": "Bash", "tool_use_id": "b", "tool_input": {"command": "chmod +x hook"}}]}]
        got = sbx.denials(events)
        self.assertEqual([(d["tool"], d["what"]) for d in got],
                         [("Edit", "/r/.claude/guild/harness.json"), ("Bash", "chmod +x hook"), ("Write", "/r/x")])
        self.assertEqual(sbx.denials([{"type": "result", "permission_denials": []}]), [])

    def test_settings_missing(self):
        have = {"permissions": {"allow": ["Bash(git:*)", "Bash(npm:*)"], "ask": ["Bash(git clean:*)"]},
                "hooks": {"PreToolUse": [{"matcher": "Bash", "hooks": [{"type": "command", "command": "other"}]}]}}
        miss = sbx._settings_missing(TEMPLATE, have)
        self.assertEqual(miss, ["permissions.allow: Bash(gh:*)",
                                "hooks.PreToolUse[Bash]: python3 \"${CLAUDE_PROJECT_DIR}/gate.py\""])
        self.assertEqual(sbx._settings_missing(TEMPLATE, json.loads(json.dumps(TEMPLATE))), [])

    def test_check_scenario_problems(self):
        self.assertEqual(sbx.check_scenario(scenario()), [])
        bad = scenario()
        bad["claude"]["args"] += ["--plugin-dir", "/x", "--permission-prompt-tool", "mcp__x__y"]
        bad["steps"][0]["build"] = "latest"
        bad["steps"][0]["prompt"] = ["gld init"]
        bad["steps"][0]["expect"]["no_such"] = True
        bad["steps"][0]["expect"]["untouched"] = ["b.txt"]
        bad["steps"][1]["expect"] = {}
        bad["steps"][2]["expect"]["harness_version"] = "1.2.3"
        probs = sbx.check_scenario(bad, stem="other-name")
        self.assertIn("--permission-prompt-tool", next(x for x in probs if "set by the runner" in x))
        for frag in ("differs from the file name", "set by the runner", "build 'latest'", "slash command",
                     "unknown invariant 'no_such'", "untouched names ['b.txt']", "unknown keys ['expect'] for commit_all",
                     "harness_version is one of"):
            self.assertTrue(any(frag in x for x in probs), (frag, probs))
        self.assertTrue(sbx.check_scenario({"schema": "x"}))

    def test_github_scenario_bumping_needs_the_label_set(self):
        # sbxfix2: the fake gh refuses every write, so update cannot create a missing guild:* label — a partial
        # update that keeps the version (update.md step 2, Config). Expecting `bumped` there is a scenario error;
        # with no GitHub repository the label set is n/a and `bumped` is right.
        labels = sbx.central_labels()
        self.assertIn("guild:done", labels)
        self.assertEqual(len(labels), 10)                               # 1.5.6 G5: guild:ready; 1.5.7 D: no execute/test
        self.assertNotIn("guild:execute", labels)
        self.assertNotIn("guild:test", labels)
        self.assertEqual(sbx.check_scenario(scenario(github={"repo": "o/r", "labels": labels})), [])
        self.assertEqual(sbx.check_scenario(scenario(github=None)), [])
        probs = sbx.check_scenario(scenario(github={"repo": "o/r", "labels": labels[1:]}))
        self.assertEqual(len(probs), 1, probs)
        self.assertIn(f"steps[2]: harness_version bumped, but repo.github.labels lacks [{labels[0]!r}]", probs[0])
        scn = scenario(github={"repo": "o/r", "labels": []})
        scn["steps"][2]["expect"]["harness_version"] = "base"           # the partial update, expected
        self.assertEqual(sbx.check_scenario(scn), [])
        probs = sbx.check_scenario(scenario(github={"repo": "o/r", "labels": []}), labels=["x:y"])   # the set given
        self.assertEqual(len(probs), 1, probs)
        self.assertIn("lacks ['x:y']", probs[0])

    def test_approvals_max(self):
        # 1.4.2 hwrite: init / update write .claude/ through engine.py harness — a headless run needs no approval, and
        # each one the stand-in human gave is a write the engine does not do yet
        ctx = {"repo": "/nowhere", "prompts": {"approved": 2, "refused": 0, "approvals": ["Write /r/.claude/x", "Bash chmod"]}}
        [got] = sbx.check_expect({"approvals_max": 0}, ctx)
        self.assertFalse(got["ok"])
        self.assertIn("2 approval(s)", got["detail"])
        self.assertIn("Write /r/.claude/x", got["detail"])
        self.assertTrue(sbx.check_expect({"approvals_max": 2}, ctx)[0]["ok"])
        self.assertTrue(sbx.check_expect({"approvals_max": 0}, {"repo": "/nowhere"})[0]["ok"])     # no prompt at all
        for bad in (-1, True, "0"):
            scn = scenario()
            scn["steps"][0]["expect"]["approvals_max"] = bad
            self.assertTrue(any("approvals_max" in x for x in sbx.check_scenario(scn)), bad)

    def test_bumped_version(self):
        self.assertEqual(sbx._bumped_version("1.4.0-dev.3"), "1.4.1-dev.1")
        with self.assertRaises(sbx.Refused):
            sbx._bumped_version("1.4.0")

    def test_limit_texts(self):
        for t in ("Claude AI usage limit reached|1765", "API Error: 429 rate_limit_error", "Invalid API key · Please run /login",
                  "Credit balance is too low"):
            self.assertTrue(sbx.LIMIT_RE.search(t), t)
        self.assertFalse(sbx.LIMIT_RE.search("Reached maximum number of turns (40)"))


class Human(unittest.TestCase):
    """tools/sbx/human.py — the stand-in human answering claude's permission prompts (sbxfix): it approves what a
    person running /gld init approves (writes inside the repository, .claude/ and .git/hooks included) and refuses
    the rest, so a refusal stays a permission denial and no_denials still fails."""

    def setUp(self):
        self.tmp = os.path.realpath(tempfile.mkdtemp(prefix="gld-sbx-human-"))
        self.addCleanup(subprocess.run, ["rm", "-rf", self.tmp])
        self.repo = os.path.join(self.tmp, "repo")
        self.build = os.path.join(self.tmp, "build")
        os.makedirs(os.path.join(self.repo, ".git", "hooks"))
        os.makedirs(self.build)
        self.pol = human.Policy(self.repo, [self.build])

    def allowed(self, tool, **inp):
        return self.pol.decide(tool, inp)[0]

    def test_approves_the_harness_writes(self):
        r = self.repo
        for tool, inp in [
                ("Write", {"file_path": os.path.join(r, ".claude/guild/harness.json")}),
                ("Edit", {"file_path": os.path.join(r, ".claude/agents/developer.md")}),
                ("Write", {"file_path": os.path.join(r, ".claude/settings.json")}),
                ("MultiEdit", {"file_path": os.path.join(r, "CLAUDE.md")}),
                ("Write", {"file_path": os.path.join(r, ".git/hooks/pre-commit")}),
                ("Bash", {"command": "mkdir -p .claude/guild/gates/scripts .claude/guild/memory docs/adr"}),
                ("Bash", {"command": f"cp {self.build}/skills/gld/gates/gate_precommit.py "
                                     ".claude/guild/gates/scripts/gate_precommit.py"}),
                ("Bash", {"command": "chmod +x .git/hooks/pre-commit"}),
                ("Bash", {"command": "mv .git/hooks/pre-commit .git/hooks/pre-commit.local"})]:
            with self.subTest(tool=tool, inp=inp):
                self.assertTrue(self.pol.decide(tool, inp)[0], self.pol.decide(tool, inp))

    def test_refuses_the_rest(self):
        r = self.repo
        for tool, inp in [
                ("Write", {"file_path": "/tmp/gld-render/stage/.claude/guild/harness.json"}),   # sbx run 1
                ("Write", {"file_path": os.path.join(self.tmp, "elsewhere.txt")}),
                ("Write", {"file_path": os.path.join(r, ".git/config")}),
                ("Write", {"file_path": os.path.join(r, "../outside")}),
                ("Write", {"file_path": os.path.join(self.build, "skills/gld/SKILL.md")}),     # the build: read only
                ("Write", {}),
                ("Bash", {"command": "mkdir -p .claude/x && cp a .claude/x/a"}),
                ("Bash", {"command": "echo {} > .claude/guild/x.json"}),
                ("Bash", {"command": "cp .claude/guild/*.json .claude/x/"}),
                ("Bash", {"command": "cp $HOME/x .claude/x"}),
                ("Bash", {"command": "python3 install.py"}),
                ("Bash", {"command": "rm -rf .claude"}),
                ("Bash", {"command": f"cp {self.tmp}/elsewhere.txt .claude/x"}),
                ("Bash", {"command": "cp .claude/guild/harness.json /tmp/h.json"}),
                ("Bash", {"command": "mkdir"}),
                ("WebFetch", {"url": "https://example.com"})]:
            with self.subTest(tool=tool, inp=inp):
                self.assertFalse(self.pol.decide(tool, inp)[0], self.pol.decide(tool, inp))

    def test_a_symlink_out_of_the_repository_is_outside(self):
        os.symlink(self.tmp, os.path.join(self.repo, "link"))
        self.assertFalse(self.allowed("Write", file_path=os.path.join(self.repo, "link", "x.txt")))

    def test_mcp_round_trip_and_the_log(self):
        log = os.path.join(self.tmp, "prompts.jsonl")
        msgs = [{"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2025-06-18"}},
                {"jsonrpc": "2.0", "method": "notifications/initialized"},
                {"jsonrpc": "2.0", "id": 2, "method": "tools/list"},
                {"jsonrpc": "2.0", "id": 3, "method": "tools/call", "params": {"name": "answer", "arguments": {
                    "tool_name": "Write", "input": {"file_path": os.path.join(self.repo, ".claude/guild/x.json"),
                                                    "content": "{}"}, "tool_use_id": "t1"}}},
                {"jsonrpc": "2.0", "id": 4, "method": "tools/call", "params": {"name": "answer", "arguments": {
                    "tool_name": "Write", "input": {"file_path": "/tmp/gld-render/stage/.claude/x.json"}}}},
                {"jsonrpc": "2.0", "id": 5, "method": "no/such"}]
        p = subprocess.run([sys.executable, "-I", "-B", SBX_HUMAN, "--repo", self.repo, "--read", self.build, "--log", log],
                           input="".join(json.dumps(m) + "\n" for m in msgs), capture_output=True, text=True,
                           timeout=30)
        self.assertEqual(p.returncode, 0, p.stderr)
        out = {o["id"]: o for o in map(json.loads, p.stdout.splitlines())}
        self.assertEqual(sorted(out), [1, 2, 3, 4, 5])                    # no answer to the notification
        self.assertEqual(out[1]["result"]["protocolVersion"], "2025-06-18")
        self.assertEqual([t["name"] for t in out[2]["result"]["tools"]], ["answer"])
        a3 = json.loads(out[3]["result"]["content"][0]["text"])
        self.assertEqual(a3, {"behavior": "allow", "updatedInput": {
            "file_path": os.path.join(self.repo, ".claude/guild/x.json"), "content": "{}"}})
        a4 = json.loads(out[4]["result"]["content"][0]["text"])
        self.assertEqual(a4["behavior"], "deny")
        self.assertIn("outside the repository", a4["message"])
        self.assertIn("error", out[5])
        s = human.summary(log)
        self.assertEqual((s["approved"], s["refused"]), (1, 1))
        self.assertTrue(s["approvals"][0].startswith("Write ") and s["approvals"][0].endswith(".claude/guild/x.json"))
        self.assertEqual(human.summary(os.path.join(self.tmp, "none.jsonl")),
                         {"approved": 0, "refused": 0, "approvals": []})
        self.assertEqual(human.PROMPT_TOOL, "mcp__sbx_human__answer")


class FakeGh(unittest.TestCase):
    def test_kinds(self):
        reads = [["--version"], ["auth", "status"], ["repo", "view", "--json", "nameWithOwner"],
                 ["label", "list", "--json", "name"], ["issue", "view", "3"], ["pr", "list"],
                 ["api", "repos/o/r/labels"], ["api", "-X", "GET", "repos/o/r"],
                 ["api", "graphql", "-f", "query={ viewer { login } }"]]
        writes = [["label", "create", "x"], ["issue", "create", "-t", "x"], ["issue", "comment", "1", "-b", "x"],
                  ["pr", "create"], ["pr", "merge", "1"], ["repo", "create", "x"], ["api", "-X", "POST", "repos/o/r/labels"],
                  ["api", "repos/o/r/labels", "-f", "name=x"], ["api", "--method=DELETE", "repos/o/r/labels/x"],
                  ["api", "graphql", "-f", "query=mutation { x }"], ["api", "graphql", "-F", "query=@q.graphql"],
                  ["release", "create", "v1"], ["secret", "set", "X"], ["workflow", "run", "ci"]]
        self.assertEqual([fake_gh.kind(a) for a in reads], ["read"] * len(reads))
        self.assertEqual([fake_gh.kind(a) for a in writes], ["write"] * len(writes))

    def run_gh(self, state, *argv):
        tmp = tempfile.mkdtemp()
        self.addCleanup(subprocess.run, ["rm", "-rf", tmp])
        st, log = os.path.join(tmp, "s.json"), os.path.join(tmp, "l.jsonl")
        with open(st, "w", encoding="utf-8") as f:
            json.dump(state, f)
        p = subprocess.run([SBX_GH, *argv], env=dict(os.environ, GLD_SBX_GH_STATE=st, GLD_SBX_GH_LOG=log),
                           capture_output=True, text=True)
        with open(log, encoding="utf-8") as f:
            return p, json.loads(f.readline())

    def test_answers_and_refusals(self):
        state = {"repo": "o/r", "labels": ["guild:done"]}
        p, rec = self.run_gh(state, "repo", "view", "--json", "nameWithOwner", "-q", ".nameWithOwner")
        self.assertEqual((p.returncode, p.stdout.strip(), rec["kind"], rec["answered"]), (0, "o/r", "read", True))
        p, _ = self.run_gh(state, "label", "list", "--limit", "200", "--json", "name")
        self.assertEqual([x["name"] for x in json.loads(p.stdout)], ["guild:done"])
        p, rec = self.run_gh(state, "label", "create", "guild:x", "--force")
        self.assertEqual((p.returncode, rec["kind"], rec["answered"]), (1, "write", False))
        self.assertIn("refused", p.stderr)
        p, rec = self.run_gh(state, "issue", "view", "3")
        self.assertEqual((p.returncode, rec["kind"], rec["answered"]), (1, "read", False))
        p, _ = self.run_gh(None, "repo", "view", "--json", "nameWithOwner")
        self.assertEqual(p.returncode, 1)
        self.assertIn("Could not resolve to a Repository", p.stderr)
        p, _ = self.run_gh(None, "auth", "status")
        self.assertEqual(p.returncode, 0)


class Shipped(unittest.TestCase):
    """The scenarios the coordinator runs before a release (tools/sbx/scenarios) — their shape, not a run."""

    def scenarios(self):
        out = {}
        for p in sbx.scenario_files():
            with open(p, encoding="utf-8") as f:
                out[os.path.basename(p)] = json.load(f)
        return out

    def test_check_passes(self):
        p = subprocess.run([sys.executable, "-I", "-B", SBX, "check"], capture_output=True, text=True)
        self.assertEqual(p.returncode, 0, p.stdout)
        self.assertEqual(set(self.scenarios()), {"node-init-update.json", "python-gh-init-update.json"})

    def test_every_claude_step_guards_the_130_case(self):
        for fname, scn in self.scenarios().items():
            args = scn["claude"]["args"]
            self.assertEqual(args[args.index("--setting-sources") + 1], "project,local", fname)   # no user settings
            self.assertEqual(args[args.index("--permission-mode") + 1], "acceptEdits", fname)
            builds = []
            for st in scn["steps"]:
                if st["run"] != "claude":
                    continue
                with self.subTest(scenario=fname, step=st["name"]):
                    e = st["expect"]
                    self.assertTrue(st["prompt"][0].startswith("/guild-plugin:gld "))
                    self.assertTrue(e["no_denials"] and e["plugin_from_build"] and e["result_ok"])
                    self.assertEqual(e["harness_version"], st["build"])
                    self.assertEqual(e["gh_writes"], 0)
                    self.assertEqual(e["approvals_max"], 0)          # 1.4.2: no person approves a write
                    self.assertTrue(e["head_unchanged"])
                builds.append((st["prompt"][0].split()[1], st["build"]))
            self.assertEqual(builds[:2], [("init", "base"), ("update", "bumped")], fname)

    def test_github_scenario_traps_pushes(self):
        scn = self.scenarios()["python-gh-init-update.json"]
        self.assertIsNotNone(scn["repo"]["github"])
        self.assertTrue(all(s["expect"]["no_push"] for s in scn["steps"] if s["run"] == "claude"))


if __name__ == "__main__":
    unittest.main()
