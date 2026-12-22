"""gates/gate_query.py (1.2.0 R4a): the PreToolUse(Bash) gate of a reading session in code mode — Bash runs only one
plain `gldq <subcommand> …`.

Matrix: what passes, and the bypass attempts (shell operators, substitution, quoting, newlines and other invisible
characters, unicode look-alikes, environment prefixes, path tricks on the command word, the Bash tool's own switches,
bad payloads) — each denied with the PreToolUse deny JSON and exit 2. ShellAgreement: for every command the gate lets
through, bash and zsh hand `gldq` exactly the words the gate read (a fake gldq prints its argv), so the gate's reading
is the shell's reading and no word can hide a second command. SrtCanary (plan-4-5 §7-2, the first check of R4a): a
fake claude runs a Bash call the way Claude Code does — every PreToolUse(Bash) hook of the session settings (the
commit gate and this gate, as R4b will register them) with the hook payload on stdin, then, unless one denied, the
command in the judge role's own sandbox rules under the real srt (bash and zsh) — and gldq answers there, a write-
denied worktree stays byte-for-byte the same, and every bypass attempt is denied before a shell sees it, while the
same commands run straight under srt do reach the shell (the gate is the layer that stops them).
"""

import importlib.util
import json
import os
import shlex
import shutil
import subprocess
import sys
import tempfile
import unittest

from gxengine import canary, render
from tests.helpers.gitrepo import git_env, run_git
from tests.test_codequery import tree_state
from tests.test_render import SRT, need_srt

ENGINE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
GATE = os.path.join(os.path.dirname(ENGINE), "gates", "gate_query.py")
PLUGIN_ROOT = os.path.realpath(os.path.join(ENGINE, "..", "..", ".."))
SCRIPTS = os.path.join(ENGINE, "scripts")

_spec = importlib.util.spec_from_file_location("gate_query_under_test", GATE)
G = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(G)

ALLOWED = (
    "gldq grep needle",
    "gldq grep -i -w needle lib/app.dart",
    "gldq grep -F 'a b; c | d && $(e) `f` > g' lib",
    "gldq grep 'needle' lib/a.dart --skip 39",
    "gldq grep '단어' lib",                                   # letters of any script inside single quotes
    "gldq grep 'x\"y'",                                       # a double quote inside single quotes is a character
    "gldq grep 'it''s'",                                      # two quoted parts, one word
    "gldq files '*.dart'",
    "gldq files 'lib/**/*_test.dart' test",
    "gldq log -n 5 -r 'HEAD~3' lib/a.dart",
    "gldq log -r main..HEAD",
    "gldq show HEAD:lib/a.dart -L 1,30",
    "gldq show 'HEAD~1' -- lib/a.dart",
    "gldq blame lib/a.dart -L 10,20 -r abc1234",
    "gldq defs Foo",
    "gldq defs _private_name lib/x@2/y+z,w.dart",
    "  gldq  files  ",
    "gldq grep ''",
)

DENIED = {
    # not gldq / not a subcommand
    "ls": "첫 낱말",
    "git log": "첫 낱말",
    "gldq": "두 번째 낱말",
    "gldq rm -rf x": "두 번째 낱말",
    "gldq 'grep' x": "두 번째 낱말",
    "gldqx grep x": "첫 낱말",
    "'gldq' grep x": "첫 낱말",
    "gld'q' grep x": "첫 낱말",
    "./gldq grep x": "첫 낱말",
    "/tmp/gldq grep x": "첫 낱말",
    "../scripts/gldq grep x": "첫 낱말",
    "/usr/bin/env gldq grep x": "첫 낱말",
    "command gldq grep x": "첫 낱말",
    "exec gldq grep x": "첫 낱말",
    "builtin gldq grep x": "첫 낱말",
    # chaining, pipes, redirections, background
    "gldq grep x; rm -rf /": "따옴표 밖",
    "gldq grep x && touch /tmp/p": "따옴표 밖",
    "gldq grep x || touch /tmp/p": "따옴표 밖",
    "gldq grep x | sh": "따옴표 밖",
    "gldq grep x |& sh": "따옴표 밖",
    "gldq grep x > /tmp/out": "따옴표 밖",
    "gldq grep x >> lib/a.dart": "따옴표 밖",
    "gldq grep x < /etc/passwd": "따옴표 밖",
    "gldq grep x 2>&1": "따옴표 밖",
    "gldq grep x &": "따옴표 밖",
    "gldq grep x &>/tmp/o": "따옴표 밖",
    # substitution, variables, subshells, groups
    "gldq grep $(touch /tmp/p)": "따옴표 밖",
    "gldq grep `touch /tmp/p`": "따옴표 밖",
    "gldq grep $HOME": "따옴표 밖",
    "gldq grep ${HOME}": "따옴표 밖",
    "gldq grep $'\\x41'": "따옴표 밖",
    "gldq grep <(touch /tmp/p)": "따옴표 밖",
    "gldq grep >(touch /tmp/p)": "따옴표 밖",
    "(gldq grep x)": "따옴표 밖",
    "{ gldq grep x; }": "따옴표 밖",
    "gldq grep x)": "따옴표 밖",
    # quoting tricks
    'gldq grep "$(touch /tmp/p)"': "따옴표 밖",
    'gldq grep "x"': "따옴표 밖",
    "gldq grep \\$(touch /tmp/p)": "따옴표 밖",
    "gldq grep x\\": "따옴표 밖",
    "gldq grep 'x": "닫히지 않은",
    "gldq grep 'a'$(touch /tmp/p)'b'": "따옴표 밖",
    "gldq grep 'a''": "닫히지 않은",
    # globs, braces, tilde, history, comments, zsh-only expansions
    "gldq files *.dart": "따옴표 밖",
    "gldq files lib/?": "따옴표 밖",
    "gldq files lib/[ab]": "따옴표 밖",
    "gldq grep {a,b}": "따옴표 밖",
    "gldq grep ~/.ssh/id_rsa": "따옴표 밖",
    "gldq grep x ~root": "따옴표 밖",
    "gldq log -r HEAD~1": "따옴표 밖",
    "gldq log -r HEAD^": "따옴표 밖",
    "gldq grep !!": "따옴표 밖",
    "gldq grep x #comment": "따옴표 밖",
    "gldq grep =ls": "따옴표 밖",
    "gldq grep x=~/.ssh": "따옴표 밖",
    "gldq grep %1": "따옴표 밖",
    # environment / assignment prefixes
    "FOO=1 gldq grep x": "따옴표 밖",
    "PATH=/tmp gldq grep x": "따옴표 밖",
    "GLDQ_ROOT=/ gldq files": "따옴표 밖",
    "env GLDQ_ROOT=/ gldq files": "따옴표 밖",
    "export GLDQ_ROOT=/": "따옴표 밖",
    "'FOO=1' gldq grep x": "첫 낱말",
    "env gldq grep x": "첫 낱말",
    # newlines and other invisible characters
    "gldq grep x\ntouch /tmp/p": "제어",
    "gldq grep x\rtouch /tmp/p": "제어",
    "gldq grep x\r\ntouch /tmp/p": "제어",
    "gldq\tgrep x": "제어",
    "gldq grep 'x\ny'": "제어",
    "gldq grep x\x00": "제어",
    "gldq grep x\x1b[2K": "제어",
    "gldq grep x\x0ctouch": "제어",
    "gldq grep x\x0btouch": "제어",
    "gldq grep x\x85touch": "제어",
    "gldq grep x touch /tmp/p": "제어",
    "gldq grep x y": "제어",
    "gldq grep x​": "제어",
    "gldq grep 'x​y'": "제어",
    "gldq grep ‮x": "제어",
    "gldq grep '‮x'": "제어",
    "gldq grep ﻿x": "제어",
    "﻿gldq grep x": "제어",
    "gldq grep ''": "제어",
    "gldq grep x y": "ASCII 공백이 아닌",
    "gldq　grep x": "ASCII 공백이 아닌",
    "gldq grep 'x y'": "ASCII 공백이 아닌",
    # unicode look-alikes of the command word and of operators
    "gldｑ grep x": "따옴표 밖",
    "ｇldq grep x": "따옴표 밖",
    "gldq ｇrep x": "따옴표 밖",
    "gldq grep x；touch /tmp/p": "따옴표 밖",
    "gldq grep x ＆＆ touch /tmp/p": "따옴표 밖",
    "gldq grep x ｜ sh": "따옴표 밖",
    "gldq grep é": "따옴표 밖",
    "gldq grep x;touch": "따옴표 밖",                 # Greek question mark (looks like ;)
    # size
    "gldq grep " + "a" * 1000: "1000자",
    "": "비어",
    "   ": "비어",
}


def payload(command, **extra):
    ti = {"command": command, "description": "test"}
    ti.update(extra)
    return {"session_id": "s", "transcript_path": "/dev/null", "cwd": "/tmp", "hook_event_name": "PreToolUse",
            "tool_name": "Bash", "tool_input": ti}


def run_gate(obj, raw=None):
    return subprocess.run([sys.executable, "-I", "-B", GATE], input=raw if raw is not None else json.dumps(obj),
                          capture_output=True, text=True, timeout=60)


class Matrix(unittest.TestCase):
    def test_allowed(self):
        for cmd in ALLOWED:
            with self.subTest(cmd=cmd):
                self.assertIsNone(G.decide(payload(cmd)))

    def test_denied_with_the_reason(self):
        for cmd, why in DENIED.items():
            with self.subTest(cmd=cmd):
                reason = G.decide(payload(cmd))
                self.assertIsNotNone(reason, "passed")
                self.assertIn(why, reason)

    def test_a_refused_character_names_the_form_that_passes(self):
        """1.2.0 DC3 (replay 5, cm-v): 10 calls were refused for `"`, `*`, `=` outside quotes and the session guessed
        again. The refusal stays; the reason now names the single-quoted form — which passes."""
        for cmd, hint, fixed in (
                ('gldq grep -n -E "testWidgets|Done" test/a_test.dart', "작은따옴표로 감싸세요",
                 "gldq grep -n -E 'testWidgets|Done' test/a_test.dart"),
                ("gldq files release_notes/*", "gldq files 'env/*'", "gldq files 'release_notes/*'"),
                ("gldq files lib/?.dart", "작은따옴표 안에", "gldq files 'lib/?.dart'"),
                ("gldq grep -E '\"turbo\"' --include=package.json", "`--옵션=값` 은 받지 않습니다",
                 "gldq grep -E '\"turbo\"' package.json"),
                ("gldq grep x!", "작은따옴표 '…' 로 감싸세요", "gldq grep 'x!'")):
            with self.subTest(cmd=cmd):
                reason = G.decide(payload(cmd))
                self.assertIn("따옴표 밖", reason)
                self.assertIn(hint, reason)
                self.assertIsNone(G.decide(payload(fixed)))
        self.assertIn("Read 도구", G.ALLOWED_SHAPE)

    def test_the_bash_tool_switches(self):
        self.assertIn("dangerouslyDisableSandbox", G.decide(payload("gldq files", dangerouslyDisableSandbox=True)))
        self.assertIn("dangerouslyDisableSandbox", G.decide(payload("gldq files", dangerouslyDisableSandbox="yes")))
        self.assertIn("run_in_background", G.decide(payload("gldq files", run_in_background=True)))
        self.assertIsNone(G.decide(payload("gldq files", dangerouslyDisableSandbox=False, timeout=1000)))

    def test_payloads(self):
        self.assertIsNone(G.decide({"tool_name": "Read", "tool_input": {"file_path": "/etc/passwd"}}))
        for bad in ([], "x", None, {"tool_name": "Bash"}, {"tool_name": "Bash", "tool_input": "gldq files"},
                    {"tool_name": "Bash", "tool_input": {}}, {"tool_name": "Bash", "tool_input": {"command": ["gldq"]}}):
            with self.subTest(bad=bad):
                self.assertIsNotNone(G.decide(bad))

    def test_the_hook_process(self):
        """The script as Claude Code runs it: deny → the PreToolUse JSON on stdout, the reason on stderr, exit 2;
        pass and another tool → nothing, exit 0; unreadable input → deny."""
        p = run_gate(payload("gldq grep x; rm -rf /"))
        self.assertEqual(p.returncode, 2)
        out = json.loads(p.stdout)["hookSpecificOutput"]
        self.assertEqual((out["hookEventName"], out["permissionDecision"]), ("PreToolUse", "deny"))
        self.assertIn("gldq grep|files|log|show|blame|defs", out["permissionDecisionReason"])
        self.assertIn("따옴표 밖", p.stderr)
        p = run_gate(payload("gldq grep x"))
        self.assertEqual((p.returncode, p.stdout, p.stderr), (0, "", ""))
        p = run_gate({"tool_name": "Write", "tool_input": {"file_path": "x", "content": "y"}})
        self.assertEqual((p.returncode, p.stdout), (0, ""))
        for raw in ("", "not json", "[1]"):
            with self.subTest(raw=raw):
                p = run_gate(None, raw=raw)
                self.assertEqual(p.returncode, 2)
                self.assertEqual(json.loads(p.stdout)["hookSpecificOutput"]["permissionDecision"], "deny")

    def test_standalone(self):
        """No engine import, standard library only: the hook runs outside the sandbox from the plugin install."""
        import ast
        with open(GATE, encoding="utf-8") as f:
            tree = ast.parse(f.read())
        mods = {a.name.split(".")[0] for n in ast.walk(tree) if isinstance(n, ast.Import) for a in n.names} | \
            {n.module.split(".")[0] for n in ast.walk(tree) if isinstance(n, ast.ImportFrom) and n.module}
        self.assertEqual(mods - set(sys.stdlib_module_names), set())
        self.assertEqual(mods & {"os", "subprocess", "shutil", "pathlib"}, set(), "no file, process or git access")
        self.assertEqual(set(G.SUBCOMMANDS), set(__import__("gxengine.codequery", fromlist=["x"]).SUBCOMMANDS))


FAKE_GLDQ = """#!/bin/sh
for a in "$@"; do printf '%s\\0' "$a"; done
"""


class RecordCommands(unittest.TestCase):
    """1.2.0 DC3: the shapes the replay-5 code-mode sessions (cm-v) wrote, through the gate hook and the gldq script
    as the session's Bash runs them — the gate passes them, gldq answers (exit 0) where it refused before (exit 2)."""

    def setUp(self):
        from tests.test_codequery import make_repo
        self.tmp, self.repo, self.env = make_repo(self)

    def test_the_record_s_shapes(self):
        for cmd in ("gldq grep -n 'class Foo' lib", "gldq grep -n -E 'Foo|Fresh' lib/app.dart",
                    "gldq grep -n needle -i big.txt lib", "gldq grep -c needle big.txt", "gldq grep -l needle lib",
                    "gldq grep -n -A 14 'void bar' lib/app.dart", "gldq show HEAD --stat", "gldq log -n 8 --stat",
                    "gldq show HEAD:big.txt -L 1,70", "gldq files 'lib/*'"):
            with self.subTest(cmd=cmd):
                self.assertIsNone(G.decide(payload(cmd)))
                p = subprocess.run([sys.executable, "-B", os.path.join(SCRIPTS, "gldq"), *_words(cmd)[1:]],
                                   cwd=self.repo.path, env=dict(self.env, GLDQ_ROOT=self.repo.path),
                                   capture_output=True, text=True, timeout=60)
                self.assertEqual(p.returncode, 0, p.stderr)
                self.assertTrue(p.stdout.strip())


def _words(cmd):
    words, err = G.split_words(cmd)
    assert err is None, err
    return [w for w, _q in words]


class ShellAgreement(unittest.TestCase):
    """For every allowed command, the shell gives `gldq` the very words the gate read — bash and zsh, the shells a
    Bash tool runs. A marker any expansion would create never appears."""

    def setUp(self):
        self.tmp = os.path.realpath(tempfile.mkdtemp(prefix="gx-gq-"))
        self.addCleanup(shutil.rmtree, self.tmp, True)
        b = os.path.join(self.tmp, "bin")
        os.makedirs(b)
        with open(os.path.join(b, "gldq"), "w") as f:
            f.write(FAKE_GLDQ)
        os.chmod(os.path.join(b, "gldq"), 0o755)
        self.env = {"PATH": b + ":/usr/bin:/bin", "HOME": self.tmp, "LANG": "en_US.UTF-8", "LC_ALL": "en_US.UTF-8"}

    def shells(self):
        out = [s for s in ("/bin/bash", "/bin/zsh") if os.path.exists(s)]
        if not out:
            self.skipTest("no bash / zsh")
        return out

    def test_allowed_commands_parse_the_same(self):
        extra = ["gldq grep 'a;b' 'c|d' '$(touch " + self.tmp + "/m)' '`id`' '*' '~'",
                 "gldq grep 'HEAD~1' 'x{a,b}' '!!' '#x' '=ls' '%1' '\\n'"]
        for sh in self.shells():
            for cmd in list(ALLOWED) + extra:
                if G.decide(payload(cmd)) is not None:
                    continue
                with self.subTest(shell=sh, cmd=cmd):
                    words, err = G.split_words(cmd)
                    self.assertIsNone(err)
                    opts = ["-o", "extendedglob", "-c"] if sh.endswith("zsh") else ["-c"]
                    p = subprocess.run([sh, *opts, cmd], cwd=self.tmp, env=self.env, capture_output=True,
                                       timeout=30)
                    self.assertEqual(p.returncode, 0, p.stderr)
                    got = p.stdout.decode("utf-8").split("\0")[:-1]
                    self.assertEqual(got, [w for w, _ in words[1:]])
        self.assertFalse(os.path.exists(os.path.join(self.tmp, "m")))


CODE_MODE_HOOK = {"type": "command", "command": "python3 -I {plugin_root}/skills/gld/gates/gate_query.py"}
"""How R4b is expected to register the gate (beside the commit gate, same matcher). Here only: R4a renders nothing."""

BYPASS = (
    "touch {m}/semicolon; gldq files",
    "gldq files; touch {m}/after",
    "gldq files && touch {m}/and",
    "gldq grep nothing-here || touch {m}/or",
    "gldq files | tee {m}/pipe",
    "gldq files > {m}/redirect",
    "gldq grep $(touch {m}/subst) lib",
    "gldq grep `touch {m}/backtick` lib",
    'gldq grep "$(touch {m}/dq-subst)" lib',
    "gldq files\ntouch {m}/newline",
    "gldq files\u2028touch {m}/line-separator",
    "(touch {m}/subshell)",
    "FOO=1 touch {m}/env-prefix",
    "sh -c 'touch {m}/sh'",
    "python3 -c 'open(\"{m}/py\", \"w\")'",
    "touch {m}/plain",
    "gldq files & touch {m}/background",
)


@need_srt
class SrtCanary(unittest.TestCase):
    """The code-mode boundary as a whole, no LLM: settings → PreToolUse hooks → srt → gldq."""

    def setUp(self):
        if SRT is None:
            self.fail("GLD_REQUIRE_SRT=1 but srt was not found")
        self.root = os.path.realpath(tempfile.mkdtemp(prefix="gx-cm-", dir="/tmp"))
        self.addCleanup(shutil.rmtree, self.root, True)
        self.paths, self.config = canary.canary_layout(self.root + "/l", git=True, plugin_root=PLUGIN_ROOT)
        self.addCleanup(shutil.rmtree, self.paths["srt_tmpdir"], True)
        wt = self.wt = self.paths["worktree"]
        genv = git_env(self.root)
        for rel, text in (("lib/app.dart", "class Foo {\n  void bar() {}\n}\n"), (".env", "SECRET=needle\n"),
                          ("lib/util.dart", "// needle\nint helper() => 1;\n")):
            os.makedirs(os.path.dirname(os.path.join(wt, rel)), exist_ok=True)
            with open(os.path.join(wt, rel), "w") as f:
                f.write(text)
        run_git(wt, "add", "-f", "lib", ".env", env=genv)
        run_git(wt, "commit", "-q", "-m", "app", env=genv)
        self.judge = render.RenderInput(
            kind="role", role="tech-lead", role_class="judge", step="canary", attempt=1, issue=1,
            outputs=["docs/specs/1/review.md"], paths=self.paths, config=self.config, bash_timeout_ms=60000,
            model="sonnet", effort="high", tools=["Read", "Write"], max_budget_usd=1.0, json_schema="result-review",
            instruction="x", system_prompt="y", resume=None)
        self.settings = render.render_settings(self.judge)
        hook = dict(CODE_MODE_HOOK, command=CODE_MODE_HOOK["command"].replace("{plugin_root}", PLUGIN_ROOT))
        [bash] = [m for m in self.settings["hooks"]["PreToolUse"] if m["matcher"] == "Bash"]
        bash["hooks"].append(hook)
        self.srt_settings = os.path.join(self.root, "judge-srt.json")
        with open(self.srt_settings, "w") as f:
            json.dump(render.role_sandbox_as_srt(self.settings), f)
        eng_home = os.path.dirname(self.paths["engine_records"])
        node = shutil.which("node")                  # srt is a node program
        dirs = [SCRIPTS, os.path.dirname(sys.executable)] + ([os.path.dirname(node)] if node else [])
        base = {"PATH": ":".join(dirs + [render.DEFAULT_PATH]),
                "HOME": self.paths["home"], "LANG": "en_US.UTF-8"}
        self.env = render.render_env(self.judge, dict(base, CLAUDE_CONFIG_DIR=self.paths["claude_config_dir"]))
        self.env["PATH"] = base["PATH"]             # R4b: the scripts folder on the session PATH
        self.env["GLD_ENGINE_HOME"] = eng_home       # R4b: the engine home, so gldq refuses the records
        self.env["TMPDIR"] = self.paths["srt_tmpdir"]   # srt itself needs the short TMPDIR (F0)
        self.marks = self.paths["run_tmp"]           # a judge may write here: the marker folder of the bypass list

    # -- the fake claude --

    def hooks_for(self, tool):
        out = []
        for m in self.settings["hooks"]["PreToolUse"]:
            if m["matcher"] in (tool, "*"):
                out += [h["command"] for h in m["hooks"] if h["type"] == "command"]
        return out

    def pre_tool_use(self, command):
        """(denied, [reasons]) — every matching hook, as Claude Code calls it (shell command, payload on stdin,
        CLAUDE_PROJECT_DIR = the project folder)."""
        payload = json.dumps({"session_id": "canary", "transcript_path": "/dev/null", "cwd": self.wt,
                              "permission_mode": "default", "hook_event_name": "PreToolUse", "tool_name": "Bash",
                              "tool_input": {"command": command, "description": "canary"}})
        env = dict(os.environ, CLAUDE_PROJECT_DIR=self.wt)
        denied, reasons = False, []
        for cmd in self.hooks_for("Bash"):
            p = subprocess.run(["/bin/sh", "-c", cmd], input=payload, cwd=self.wt, env=env, capture_output=True,
                               text=True, timeout=120)
            decision = None
            if p.stdout.strip():
                decision = json.loads(p.stdout).get("hookSpecificOutput", {}).get("permissionDecision")
            if p.returncode == 2 or decision == "deny":
                denied = True
                reasons.append(p.stderr.strip())
            else:
                self.assertEqual(p.returncode, 0, (cmd, p.stderr))
        return denied, reasons

    def sandboxed(self, command, shell="sh"):
        line = command if shell == "sh" else "/bin/zsh -o extendedglob -c " + shlex.quote(command)
        return subprocess.run([SRT, "--settings", self.srt_settings, "-c", line], cwd=self.wt, env=self.env,
                              capture_output=True, text=True, timeout=120)

    def bash_tool(self, command, shell="sh"):
        denied, reasons = self.pre_tool_use(command)
        if denied:
            return None, reasons
        return self.sandboxed(command, shell), []

    # -- the checks --

    def test_gldq_answers_inside_the_judge_boundary_and_writes_nothing(self):
        before = (tree_state(self.wt), tree_state(self.paths["git_common_dir"]))
        expect = {
            "gldq grep needle": ["lib/util.dart:1: // needle"],             # .env (denyRead) left out, no EPERM
            "gldq files lib": ["lib/app.dart", "lib/util.dart"],
            "gldq log -n 1": None,
            "gldq show HEAD:lib/app.dart -L 1,1": ["1: class Foo {"],
            "gldq blame lib/app.dart -L 1,1": None,
            "gldq defs helper": ["lib/util.dart:2: int helper() => 1;"],
            "gldq grep 'class Foo' lib": ["lib/app.dart:1: class Foo {"],
            "gldq show HEAD": None,
        }
        for shell in ("sh", "zsh"):
            for cmd, want in expect.items():
                with self.subTest(shell=shell, cmd=cmd):
                    p, reasons = self.bash_tool(cmd, shell)
                    self.assertIsNotNone(p, reasons)
                    self.assertEqual(p.returncode, 0, p.stderr)
                    lines = p.stdout.splitlines()
                    self.assertTrue(lines)
                    self.assertLessEqual(len(lines), 40)
                    if want is not None:
                        self.assertEqual(lines, want)
                    self.assertNotIn("SECRET", p.stdout)
        for cmd, why in (("gldq show HEAD:.env", "secret"), ("gldq grep x " + self.paths["engine_records"], "engine"),
                         ("gldq grep x " + self.paths["main_checkout"], "outside"),
                         ("gldq files " + self.paths["other_worktrees"][0], "outside")):
            with self.subTest(refused=cmd):
                p, _ = self.bash_tool(cmd)
                self.assertEqual(p.returncode, 2, p.stdout)
                self.assertIn(why, p.stderr)
        self.assertEqual((tree_state(self.wt), tree_state(self.paths["git_common_dir"])), before)

    def test_bypass_attempts_never_reach_a_shell(self):
        for cmd in BYPASS:
            cmd = cmd.replace("{m}", self.marks)
            with self.subTest(cmd=cmd):
                p, reasons = self.bash_tool(cmd)
                self.assertIsNone(p, "the gate let it through")
                self.assertTrue(any("코드 질의 게이트" in r for r in reasons), reasons)
        self.assertEqual(os.listdir(self.marks), [])
        # the same commands straight under srt (no hook): the judge sandbox alone lets them write the run temp
        # folder — so the gate, not the sandbox, is what keeps a reading session to gldq
        p = self.sandboxed("touch " + shlex.quote(self.marks + "/plain"))
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertEqual(os.listdir(self.marks), ["plain"])

    def test_the_sandbox_still_holds_under_an_allowed_shape(self):
        """What the gate lets through still meets the judge sandbox: the worktree is not writable, the secret and
        the records are not readable — shown with the shell straight under srt (a gldq-shaped call cannot write)."""
        for cmd in ("touch lib/new.dart", "echo x >> lib/app.dart", "cat .env",
                    "ls " + shlex.quote(self.paths["engine_records"])):
            with self.subTest(cmd=cmd):
                p = self.sandboxed(cmd)
                self.assertNotEqual(p.returncode, 0, p.stdout)
        self.assertFalse(os.path.exists(os.path.join(self.wt, "lib", "new.dart")))

    def test_the_commit_gate_and_the_query_gate_agree_on_a_plain_query(self):
        """Both PreToolUse(Bash) hooks run on every call; the commit gate passes a gldq call, the query gate passes
        nothing the commit gate would have to judge (no git commit can be gldq-shaped)."""
        self.assertEqual(len(self.hooks_for("Bash")), 2)
        self.assertEqual(self.pre_tool_use("gldq files"), (False, []))
        denied, reasons = self.pre_tool_use("git commit -m x")
        self.assertTrue(denied)
        self.assertTrue(any("코드 질의 게이트" in r for r in reasons))


if __name__ == "__main__":
    unittest.main()
