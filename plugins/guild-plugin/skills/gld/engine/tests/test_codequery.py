"""gxengine/codequery.py + scripts/gldq (1.2.0 R4a): the read-only code query tool of a judge / writer session.

Answers ≤ 40 lines, paths outside the working tree / under .git / under the engine home / secret refused, secret files
left out of every search and patch, git's extension points off, nothing written. The srt half (gldq answering inside a
write-denied judge boundary) is tests/test_gate_query.py SrtCanary.
"""

import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

from gxengine import codequery as Q
from tests.helpers.gitrepo import GitRepo

ENGINE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
GLDQ = os.path.join(ENGINE, "scripts", "gldq")

APP = "class Foo {\n  void bar() {}\n}\n\nvoid main() {\n  return bar();\n}\n"


def tree_state(root):
    """Every file and folder under root with its size and mtime (the .git folder included)."""
    out = {}
    for d, dirs, files in os.walk(root):
        for n in dirs + files:
            p = os.path.join(d, n)
            st = os.lstat(p)
            out[os.path.relpath(p, root)] = (st.st_size, st.st_mtime_ns)
    return out


def make_repo(test):
    tmp = os.path.realpath(tempfile.mkdtemp(prefix="gx-cq-"))
    test.addCleanup(shutil.rmtree, tmp, True)
    repo = GitRepo.create(tmp, files={
        "lib/app.dart": APP,
        "lib/util.py": "def helper(x):\n    return x\n\nhelper = None\n",
        "big.txt": "".join(f"needle {i}\n" for i in range(1, 101)),
        ".env": "SECRET=needle-in-env\n",
        "keys/server.pem": "needle-in-pem\n",
        "private/notes.txt": "needle-in-private\n",
        ".claude/guild/config.json": json.dumps({"secret_paths": ["private/**"]}),
        ".gitignore": "build/\n",
    }, with_remote=False)
    repo.write("lib/app.dart", APP + "// needle change\n")
    repo.write(".env", "SECRET=needle-changed\n")
    repo.commit("second: needle change")
    repo.write("lib/new.dart", "class Fresh {}\n// needle untracked\n")
    repo.write("build/out.dart", "needle ignored\n")
    outside = os.path.join(tmp, "outside.txt")
    with open(outside, "w") as f:
        f.write("needle outside\n")
    os.symlink(outside, os.path.join(repo.path, "lib", "out-link"))
    os.symlink(os.path.join(repo.path, ".env"), os.path.join(repo.path, "lib", "env-link"))
    home = os.path.join(tmp, "engine-home")
    os.makedirs(os.path.join(home, "records"))
    env = dict(repo.env, GLD_ENGINE_HOME=home)
    env.pop(Q.ENV_ROOT, None)
    env.pop(Q.ENV_SECRETS, None)
    return tmp, repo, env


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp, self.repo, self.env = make_repo(self)

    def q(self, *argv, env=None, cwd=None):
        out, err = io.StringIO(), io.StringIO()
        rc = Q.main(list(argv), env or self.env, cwd or self.repo.path, out, err)
        return rc, out.getvalue().splitlines(), err.getvalue()

    def ok(self, *argv, **kw):
        rc, out, err = self.q(*argv, **kw)
        self.assertEqual(rc, 0, err)
        self.assertLessEqual(len(out), Q.MAX_LINES)
        return out

    def refused(self, *argv, **kw):
        rc, out, err = self.q(*argv, **kw)
        self.assertEqual(rc, 2, (out, err))
        self.assertEqual(out, [])
        return err


class Grep(Base):
    def test_hits_are_path_line_text_and_cover_untracked_not_ignored_nor_secret(self):
        out = self.ok("grep", "needle", "lib")
        self.assertIn("lib/app.dart:8: // needle change", out)
        self.assertIn("lib/new.dart:2: // needle untracked", out)
        self.assertFalse([x for x in out if "build/" in x or "env" in x or "outside" in x], out)

    def test_whole_tree_leaves_out_every_secret_file(self):
        out = self.ok("grep", "needle-", "--skip", "0")
        self.assertEqual(out, ["(no hit)"])

    def test_flags_and_no_hit(self):
        self.assertEqual(self.ok("grep", "-F", "-i", "CLASS FOO", "lib"), ["lib/app.dart:1: class Foo {"])
        self.assertEqual(self.ok("grep", "nothing-like-this"), ["(no hit)"])
        self.assertIn("-F and -E", self.refused("grep", "-F", "-E", "x"))

    def test_forty_lines_at_most_with_the_truncation_line_and_paging(self):
        out = self.ok("grep", "needle [0-9]", "big.txt")
        self.assertEqual(len(out), Q.MAX_LINES)
        self.assertEqual(out[0], "big.txt:1: needle 1")
        self.assertEqual(out[-1], "… truncated: 61 more lines not shown (40-line limit) — narrow the query or "
                                  "add --skip 39")
        page = self.ok("grep", "needle [0-9]", "big.txt", "--skip", "39")
        self.assertEqual(page[0], "big.txt:40: needle 40")
        self.assertIn("--skip 78", page[-1])
        self.assertEqual(self.ok("grep", "needle [0-9]", "big.txt", "--skip", "95"),
                         [f"big.txt:{i}: needle {i}" for i in range(96, 101)])

    def test_a_long_line_is_cut(self):
        self.repo.write("long.txt", "needle " + "x" * 1000 + "\n")
        out = self.ok("grep", "needle", "long.txt")
        self.assertEqual(len(out[0]), Q.LINE_WIDTH)
        self.assertTrue(out[0].endswith("…"))

    def test_relative_paths_follow_the_current_folder_inside_the_tree(self):
        out = self.ok("grep", "Foo", "app.dart", cwd=os.path.join(self.repo.path, "lib"))
        self.assertEqual(out, ["lib/app.dart:1: class Foo {"])


class Options(Base):
    """1.2.0 DC3 (replay 5, cm-v): 49 of 134 Bash calls failed, 27 of them on an option gldq did not take. The options
    the record shows a session reaching for are taken; one gldq does not take names the ones it does."""

    RECORD = (            # (the option of the record, calls, errored calls) — ops/v120-dc3-report.md
        ("grep -E", 26, 4), ("grep -n", 25, 25), ("grep -F", 20, 2), ("show -L", 7, 4), ("grep -i", 6, 1),
        ("log -n", 4, 1), ("grep -c", 2, 2), ("show --stat", 1, 1), ("log --stat", 1, 1), ("grep -A", 1, 1),
        ("grep -l", 1, 1), ("grep --include", 1, 1))

    def test_the_record_s_failing_calls_answer_now(self):
        for argv, want in (
                (["grep", "-n", "class Foo", "lib"], ["lib/app.dart:1: class Foo {"]),
                (["grep", "-n", "-E", "class (Foo|Fresh)", "lib"], ["lib/app.dart:1: class Foo {",
                                                                     "lib/new.dart:1: class Fresh {}"]),
                (["grep", "-n", "foo", "-i", "lib/app.dart"], ["lib/app.dart:1: class Foo {"]),
                (["grep", "-r", "-R", "class Foo", "lib"], ["lib/app.dart:1: class Foo {"]),
                (["grep", "-c", "needle", "big.txt", "lib"], ["big.txt: 100", "lib/app.dart: 1", "lib/new.dart: 1"]),
                (["grep", "-l", "needle", "lib"], ["lib/app.dart", "lib/new.dart"]),
                (["grep", "-n", "-A", "1", "void bar", "lib/app.dart"], ["lib/app.dart:2:   void bar() {}",
                                                                         "lib/app.dart:3: }"]),
                (["grep", "-B", "1", "void bar", "lib/app.dart"], ["lib/app.dart:1: class Foo {",
                                                                              "lib/app.dart:2:   void bar() {}"]),
                (["log", "-n", "1", "--stat"], None), (["log", "--oneline", "-n", "1"], None),
                (["show", "HEAD", "--stat"], None)):
            with self.subTest(argv=argv):
                out = self.ok(*argv)
                if want is not None:
                    self.assertEqual(out, want)
        stat = self.ok("show", "HEAD", "--stat")
        self.assertTrue(any("lib/app.dart" in x and "|" in x for x in stat), stat)
        self.assertFalse([x for x in stat if x.startswith(("diff --git", "@@"))], "--stat: no patch")
        self.assertTrue([x for x in self.ok("show", "HEAD") if x.startswith("diff --git")], "without it: the patch")
        log = self.ok("log", "-n", "1", "--stat")
        self.assertTrue(log[0].endswith("second: needle change") and any("lib/app.dart" in x for x in log[1:]), log)
        self.assertEqual(self.ok("log", "--oneline", "-n", "1"), self.ok("log", "-n", "1"))

    def test_context_keeps_the_group_separator_and_secrets_stay_out(self):
        out = self.ok("grep", "-A", "1", "needle [0-9]$", "big.txt")
        self.assertEqual(out[:3], ["big.txt:1: needle 1", "big.txt:2: needle 2", "big.txt:3: needle 3"])
        self.assertEqual(self.ok("grep", "-l", "needle"), ["big.txt", "lib/app.dart", "lib/new.dart"])
        self.assertNotIn(".env", " ".join(self.ok("grep", "-c", "needle")))

    def test_an_l_window_wider_than_one_answer_is_capped_not_refused(self):
        self.repo.write("lib/long.txt", "".join(f"row {i}\n" for i in range(1, 91)))
        out = self.ok("show", "HEAD:big.txt", "-L", "1,70")
        self.assertEqual(out[0], " 1: needle 1")
        self.assertEqual(len(out), Q.MAX_LINES)
        self.assertIn("--skip 39", out[-1])
        self.assertEqual(self.ok("show", "HEAD:big.txt", "-L", "1,70", "--skip", "39")[0], "40: needle 40")

    def test_an_option_it_does_not_take_names_the_ones_it_does(self):
        for sub, opt in (("grep", "--include"), ("grep", "-v"), ("log", "-p"), ("show", "--name-only"),
                         ("files", "-a"), ("blame", "-w"), ("defs", "-i")):
            with self.subTest(sub=sub, opt=opt):
                err = self.refused(sub, opt, "x")
                self.assertIn(f"gldq {sub}: unknown option {opt!r} — gldq {sub} takes ", err)
                for o in Q.OPTIONS[sub]:
                    self.assertIn(o, err)
                self.assertIn("--skip K", err)

    def test_bad_values(self):
        for argv, why in ((["grep", "-A", "21", "x"], "bad -A"), (["grep", "-C", "x", "y"], "bad -C"),
                          (["grep", "-B"], "-B needs a value"), (["grep", "-l", "-c", "x"], "-l and -c"),
                          (["show", "HEAD:big.txt", "--stat"], "--stat belongs to show REV")):
            with self.subTest(argv=argv):
                self.assertIn(why, self.refused(*argv))

    def test_blame_r_is_still_the_revision(self):
        self.assertEqual(Q.parse(["blame", "lib/app.dart", "-r", "HEAD~1"])[1], {"skip": 0, "rev": "HEAD~1"})
        self.assertEqual(Q.parse(["grep", "-r", "-n", "x"])[1], {"skip": 0})

    def test_every_option_is_in_the_table_and_read_only(self):
        self.assertEqual(set(Q.OPTIONS), set(Q.SUBCOMMANDS))
        taken = {f"{sub} {o.split(' ')[0]}" for sub in Q.SUBCOMMANDS for o in Q.OPTIONS[sub]}
        for opt, _calls, _errors in self.RECORD:
            if opt != "grep --include":                      # `--include=GLOB`: the gate refuses `=`; a path does it
                self.assertIn(opt, taken)
        self.assertNotIn("grep --include", taken)

    def test_the_engine_home_refusal_says_to_read_in_files(self):
        home = self.env["GLD_ENGINE_HOME"]
        os.makedirs(os.path.join(home, "replay", "in"))
        self.assertIn("with the Read tool", self.refused("grep", "x", os.path.join(home, "replay", "in")))


class Refusals(Base):
    def test_paths_outside_the_tree_records_git_and_secrets(self):
        cases = {
            "/etc": "outside the working tree",
            "../": "outside the working tree",
            "lib/../../": "outside the working tree",
            os.path.join(self.tmp, "outside.txt"): "outside the working tree",
            "lib/out-link": "outside the working tree",          # a symlink out of the tree
            "lib/env-link": "secret",                            # a symlink to a secret
            ".env": "secret", "keys/server.pem": "secret", "private/notes.txt": "secret", "private": "secret",
            ".git/config": ".git", ".git": ".git",
            ":(glob)*.dart": "pathspec magic", ":/": "pathspec magic",
            "-rf": "may not start with '-'",
        }
        for arg, why in cases.items():
            with self.subTest(arg=arg):
                self.assertIn(why, self.refused("grep", "x", "--", arg))
        home = self.env["GLD_ENGINE_HOME"]
        self.assertIn("refused", self.refused("grep", "x", os.path.join(home, "records")))

    def test_the_engine_home_is_never_a_root(self):
        env = dict(self.env, GLD_ENGINE_HOME=self.repo.path)
        self.assertIn("engine home", self.refused("files", env=env))
        env = dict(self.env, GLDQ_ROOT=os.path.join(self.env["GLD_ENGINE_HOME"], "records"))
        self.assertIn("engine home", self.refused("files", env=env))

    def test_not_a_working_tree(self):
        self.assertIn("not inside a git working tree", self.refused("files", cwd=self.tmp))

    def test_extra_secret_globs_from_the_environment(self):
        env = dict(self.env, GLDQ_SECRET_PATHS=json.dumps(["lib/util.py"]))
        self.assertIn("secret", self.refused("grep", "x", "lib/util.py", env=env))
        self.assertNotIn("lib/util.py", self.ok("files", env=env))
        self.assertIn("JSON list", self.refused("files", env=dict(self.env, GLDQ_SECRET_PATHS="x")))

    def test_bad_arguments(self):
        for argv, why in ((["rm", "-rf"], "unknown subcommand"), (["grep"], "PATTERN"),
                          (["grep", "--output=/tmp/x", "x"], "unknown option"), (["log", "-n", "41"], "bad -n"),
                          (["log", "-r", "--output=/tmp/x"], "bad revision"), (["log", "-r", "a:b"], "bad revision"),
                          (["show", "HEAD:lib", "-L", "1,50"], "not a file"), (["show", "HEAD", "-L", "1,2"], "-L"),
                          (["blame"], "blame PATH"), (["defs", "a b"], "bad name"), (["grep", "x", "--skip", "-1"], "bad --skip"),
                          ([], "usage"), (["grep", "a\nb"], "one line")):
            with self.subTest(argv=argv):
                self.assertIn(why, self.refused(*argv))


class Files(Base):
    def test_globs_folders_and_what_is_left_out(self):
        self.assertEqual(self.ok("files", "*.dart"), ["lib/app.dart", "lib/new.dart"])
        self.assertEqual(self.ok("files", "lib"), ["lib/app.dart", "lib/env-link", "lib/new.dart", "lib/out-link",
                                                   "lib/util.py"])
        every = self.ok("files")
        for gone in (".env", "keys/server.pem", "private/notes.txt", "build/out.dart"):
            self.assertNotIn(gone, every)
        self.assertIn("bad glob", self.refused("files", "../*.txt"))


class History(Base):
    def test_log_show_blame(self):
        log = self.ok("log", "-n", "1")
        self.assertRegex(log[0], r"^[0-9a-f]{7,} \d{4}-\d\d-\d\d .+ second: needle change$")
        self.assertEqual(len(self.ok("log", "-r", "HEAD~1")), 1)
        self.assertEqual(self.ok("log", "big.txt")[0][-7:], "initial")
        show = self.ok("show", "HEAD")
        self.assertTrue(show[0].startswith("commit "))
        self.assertIn("+// needle change", show)
        self.assertFalse([x for x in show if "SECRET" in x or ".env" in x], show)   # the secret's change left out
        self.assertEqual(self.ok("show", "HEAD~1:lib/app.dart", "-L", "1,2"), ["1: class Foo {", "2:   void bar() {}"])
        self.assertIn("secret", self.refused("show", "HEAD:.env"))
        self.assertIn("not a file", self.refused("show", "HEAD:lib"))
        blame = self.ok("blame", "lib/app.dart", "-L", "8,8")
        self.assertRegex(blame[0], r"\d{4}-\d\d-\d\d +8\) // needle change$")
        self.assertIn("secret", self.refused("blame", ".env"))

    def test_binary_blob(self):
        with open(os.path.join(self.repo.path, "b.bin"), "wb") as f:
            f.write(b"\0\1\2")
        self.repo.commit("bin")
        self.assertEqual(self.ok("show", "HEAD:b.bin"), ["(binary file, 3 bytes)"])


class Defs(Base):
    def test_definitions_not_calls(self):
        self.assertEqual(self.ok("defs", "Foo"), ["lib/app.dart:1: class Foo {"])
        self.assertEqual(self.ok("defs", "bar"), ["lib/app.dart:2:   void bar() {}"])
        self.assertEqual(self.ok("defs", "helper", "lib"), ["lib/util.py:1: def helper(x):"])
        self.assertEqual(self.ok("defs", "Nope"), ["(no definition found)"])


class ReadOnly(Base):
    def test_nothing_is_written_and_git_extension_points_stay_off(self):
        marker = os.path.join(self.tmp, "ran")
        hook = os.path.join(self.tmp, "hook.sh")
        with open(hook, "w") as f:
            f.write(f"#!/bin/sh\necho x >> {marker}\n")
        os.chmod(hook, 0o755)
        for k, v in (("core.fsmonitor", hook), ("core.pager", hook), ("diff.external", hook),
                     ("diff.mark.textconv", hook), ("alias.grep", "!" + hook)):
            self.repo.git("config", k, v)
        self.repo.write(".gitattributes", "*.dart diff=mark\n")
        self.repo.commit("attributes")
        if os.path.exists(marker):
            os.remove(marker)                     # the setup commit itself ran the fsmonitor hook
        before = tree_state(self.repo.path)
        env = dict(self.env, GIT_DIR=os.path.join(self.tmp, "nowhere"), GIT_EXTERNAL_DIFF=hook)
        for argv in (["grep", "needle"], ["files"], ["log"], ["show", "HEAD~1"], ["show", "HEAD:lib/app.dart"],
                     ["blame", "lib/app.dart"], ["defs", "Foo"]):
            with self.subTest(argv=argv):
                rc, out, err = self.q(*argv, env=env)
                self.assertEqual(rc, 0, err)
        self.assertFalse(os.path.exists(marker), "a git extension point ran")
        self.assertEqual(tree_state(self.repo.path), before)

    def test_no_write_call_in_the_module(self):
        """gldq opens nothing for writing (every open() is a read), calls no os / shutil writer and names no git command
        that writes."""
        import ast
        with open(Q.__file__, encoding="utf-8") as f:
            tree = ast.parse(f.read())
        writers = {"write", "remove", "unlink", "rename", "replace", "makedirs", "mkdir", "rmdir", "rmtree", "copy",
                   "copyfile", "move", "chmod", "symlink", "truncate"}
        git_writers = {"commit", "checkout", "reset", "add", "push", "fetch", "gc", "update-index", "config", "status",
                       "stash", "worktree", "merge", "rebase", "tag", "branch", "rm", "mv", "clean", "apply"}
        for node in ast.walk(tree):
            if isinstance(node, ast.Call):
                f = node.func
                if isinstance(f, ast.Name) and f.id == "open":
                    mode = node.args[1].value if len(node.args) > 1 else \
                        next((k.value.value for k in node.keywords if k.arg == "mode"), "r")
                    self.assertNotRegex(mode, r"[wax+]")
                if isinstance(f, ast.Attribute) and isinstance(f.value, ast.Name) and f.value.id in ("os", "shutil"):
                    self.assertNotIn(f.attr, writers)
                if isinstance(f, ast.Attribute) and f.attr == "git" and node.args \
                        and isinstance(node.args[0], ast.Constant):
                    self.assertNotIn(node.args[0].value, git_writers)


class Script(Base):
    def test_the_launcher(self):
        env = dict(self.env, PATH=os.path.dirname(sys.executable) + ":/usr/bin:/bin")
        p = subprocess.run([GLDQ, "defs", "Foo"], cwd=self.repo.path, env=env, capture_output=True, text=True,
                           timeout=60)
        self.assertEqual((p.returncode, p.stdout), (0, "lib/app.dart:1: class Foo {\n"), p.stderr)
        p = subprocess.run([GLDQ, "grep", "x", "/etc"], cwd=self.repo.path, env=env, capture_output=True, text=True,
                           timeout=60)
        self.assertEqual(p.returncode, 2)
        self.assertTrue(p.stderr.startswith("gldq: refused:"), p.stderr)
        self.assertTrue(os.access(GLDQ, os.X_OK))


if __name__ == "__main__":
    unittest.main()
