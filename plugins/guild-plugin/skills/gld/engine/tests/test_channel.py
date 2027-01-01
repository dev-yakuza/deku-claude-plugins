"""Single name (11-28, readiness/transition/single-name.md): what is left of readiness T1 R4-14 — the old channel file
is only read (one notice line for the retired development channel, never a refusal), the `channel` command is gone,
and the commit gate plan init and migrate use. Real git, no GitHub."""

import io
import json
import os
import subprocess
import tempfile
import unittest

from gxengine import channel, cli, paths as pathsmod, store
from tests.helpers import fakes
from tests.helpers.gitrepo import GitRepo

ENGINE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PLUGIN_ROOT = os.path.realpath(os.path.join(ENGINE, "..", "..", ".."))
REPO = "acme/app"
OLD = channel.OLD_CHANNEL


class Base(unittest.TestCase):
    files = {"README.md": "app\n"}

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.tmp = os.path.realpath(self._tmp.name)
        self.repo = GitRepo.create(self.tmp, name="app", files=dict(self.files))
        self.top = self.repo.path
        self.home = os.path.join(self.tmp, "home")
        os.makedirs(self.home)
        cfg = os.path.join(self.tmp, "gitconfig-hooks")       # the test config without core.hooksPath=/dev/null
        with open(os.path.join(self.tmp, "gitconfig"), encoding="utf-8") as f:
            text = f.read().replace("\thooksPath = /dev/null\n", "")
        with open(cfg, "w", encoding="utf-8") as f:
            f.write(text)
        self.environ = dict(self.repo.env, HOME=self.home, GIT_CONFIG_GLOBAL=cfg,
                            GLD_ENGINE_HOME=os.path.join(self.tmp, "gld"))

    def put(self, rel, text="{}\n"):
        path = os.path.join(self.top, rel)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            f.write(text)
        return path

    def read(self, rel):
        with open(os.path.join(self.top, rel), encoding="utf-8") as f:
            return f.read()

    def hook(self):
        return subprocess.run(["git", "rev-parse", "--path-format=absolute", "--git-path", "hooks/pre-commit"],
                              cwd=self.top, capture_output=True, text=True, check=True, env=self.environ).stdout.strip()


class LegacyFile(Base):
    """`.claude/guild-channel` of the repositories switched at the first promotion: read, never obeyed."""

    def test_no_file_gld_or_anything_else_says_nothing(self):
        self.assertIsNone(channel.legacy_notice(self.top, self.environ))
        for text in ("gld\n", " gld ", "stable\n", "", "gldx gld\n"):          # old-channel: a two-word file
            with self.subTest(text=text):
                self.put(channel.CHANNEL_FILE, text)
                self.assertIsNone(channel.legacy_notice(self.top, self.environ))

    def test_the_retired_development_channel_says_one_line(self):
        self.put(channel.CHANNEL_FILE, OLD + "\n")
        note = channel.legacy_notice(self.top, self.environ)
        self.assertEqual(note, channel.LEGACY_NOTICE)
        self.assertEqual(len(note.splitlines()), 1)
        self.assertIn("/gld reads .claude/guild/", note)
        self.assertIn("the file can be deleted", note)

    def test_outside_a_checkout_and_a_subfolder(self):
        self.put(channel.CHANNEL_FILE, OLD + "\n")
        os.makedirs(os.path.join(self.top, "src"))
        self.assertEqual(channel.legacy_notice(os.path.join(self.top, "src"), self.environ), channel.LEGACY_NOTICE)
        self.assertIsNone(channel.legacy_notice(self.home, self.environ))
        self.assertIsNone(channel.legacy_notice(os.path.join(self.tmp, "nowhere"), self.environ))

    def notice(self, argv):
        args = cli.build_parser().parse_args(argv)
        err = io.StringIO()
        return cli._legacy_channel_notice(args, self.environ, err), err.getvalue()

    def test_the_write_commands_say_it_on_stderr_and_go_on(self):
        self.put(channel.CHANNEL_FILE, OLD + "\n")
        for argv in (["dev", "--repo", REPO, "--issue", "42", "--checkout", self.top],
                     ["sprint", "run", "--repo", REPO, "--tracker", "700", "--checkout", self.top],
                     ["init", "propose", "--repo", REPO, "--checkout", self.top],
                     ["base-check", "--repo", REPO, "--checkout", self.top]):
            with self.subTest(argv=argv[0]):
                note, err = self.notice(argv)
                self.assertEqual(note, channel.LEGACY_NOTICE)
                self.assertEqual(err, f"notice: {channel.LEGACY_NOTICE}\n")

    def test_resume_looks_at_the_recorded_checkout(self):
        paths = pathsmod.EnginePaths(self.environ["GLD_ENGINE_HOME"], REPO, 42)
        with open(fakes.fixture("contracts", "state.stage4.example.json"), encoding="utf-8") as f:
            state = json.load(f)
        state["git"]["main_checkout"] = self.top
        store.save_state(paths, state)
        self.put(channel.CHANNEL_FILE, OLD + "\n")
        note, _ = self.notice(["resume", "--repo", REPO, "--issue", "42"])
        self.assertEqual(note, channel.LEGACY_NOTICE)

    def test_read_commands_say_nothing_and_are_never_refused(self):
        self.put(channel.CHANNEL_FILE, OLD + "\n")
        for argv in (["status", "--repo", REPO, "--issue", "42"],
                     ["sprint", "status", "--repo", REPO, "--tracker", "700"]):
            with self.subTest(argv=argv[:2]):
                self.assertEqual(self.notice(argv), (None, ""))
        out = io.StringIO()
        self.assertEqual(cli.main(["status", "--repo", REPO, "--issue", "42"], environ=self.environ, out=out), 0)

    def test_the_channel_command_is_gone(self):
        out = io.StringIO()
        self.assertEqual(cli.main(["channel", "show", "--checkout", self.top], environ=self.environ, out=out),
                         cli.EXIT_USAGE)


class Values(unittest.TestCase):
    def test_this_edition_writes_role_files_and_knowledge(self):
        self.assertEqual(channel.VALUES, {channel.SELF: {"writes_role_files": True, "writes_knowledge": True}})
        self.assertIs(channel.value("writes_role_files"), True)
        with self.assertRaises(KeyError):
            channel.value("writes_everything")


class CommitGate(Base):
    """The plan init step 6 and `init migrate` apply (they write it — here only the plan)."""
    files = {"README.md": "app\n", channel.gate_path(): "# gate\n"}

    def plan(self):
        return channel.plan_hook(self.top, PLUGIN_ROOT, env=self.environ)

    def test_no_hook_gets_the_shim(self):
        p = self.plan()
        self.assertEqual(p["kind"], "absent")
        [(path, text, mode, _root)] = p["write"]
        self.assertEqual((path, mode), (self.hook(), 0o755))
        self.assertIn(f'GATE="$ROOT/{channel.gate_path()}"', text)
        self.assertEqual(text, channel.shim_text(PLUGIN_ROOT))

    def test_a_hand_written_hook_moves_to_local(self):
        os.makedirs(os.path.dirname(self.hook()), exist_ok=True)
        with open(self.hook(), "w") as f:
            f.write("#!/bin/sh\necho mine\n")
        p = self.plan()
        self.assertEqual((p["kind"], p["move"]), ("none", (self.hook(), self.hook() + ".local")))

    def lefthook(self, yml):
        self.put("lefthook.yml", yml)
        os.makedirs(os.path.dirname(self.hook()), exist_ok=True)
        with open(self.hook(), "w") as f:
            f.write("#!/bin/sh\n# lefthook generated\nlefthook run pre-commit\n")
        return self.plan()

    def test_lefthook_that_runs_the_gate_is_left_alone(self):
        p = self.lefthook(f"pre-commit:\n  commands:\n    guild-gate:\n      run: python3 {channel.gate_path()} --git-hook\n")
        self.assertEqual((p["write"], p["manual"]), ([], False))
        self.assertIn("lefthook.yml: already runs the gate", p["notes"])

    def test_a_longer_name_is_not_the_gate(self):
        """1.5.13 W2: `….py.disabled` is not the gate's path — nothing runs the gate, the human registers it."""
        p = self.lefthook(f"pre-commit:\n  commands:\n    x:\n      run: python3 {channel.gate_path()}.disabled\n")
        self.assertEqual((p["write"], p["manual"]), ([], True))
        self.assertNotIn("lefthook.yml: already runs the gate", p["notes"])

    def test_lefthook_that_runs_the_old_development_gate_is_pointed_here(self):
        yml = f"pre-commit:\n  commands:\n    guild-gate:\n      run: python3 {channel.OLD_GATE} --git-hook\n"
        p = self.lefthook(yml)
        [(path, text, _mode, _root)] = p["write"]
        self.assertEqual(path, os.path.join(self.top, "lefthook.yml"))
        self.assertEqual(text, yml.replace(channel.OLD_GATE, channel.gate_path()))
        both = yml + f"    off:\n      run: python3 {channel.OLD_GATE}.disabled\n"      # 1.5.13 W2 review
        [(_p, text, _m, _r)] = self.lefthook(both)["write"]
        self.assertIn(f"{channel.OLD_GATE}.disabled", text, "a longer name is not rewritten")

    def test_a_manager_without_a_registration_is_left_to_the_human(self):
        os.makedirs(os.path.dirname(self.hook()), exist_ok=True)
        with open(self.hook(), "w") as f:
            f.write("#!/bin/sh\nlefthook run pre-commit\n")
        p = self.plan()
        self.assertTrue(p["manual"])
        self.assertTrue(any("no Guild gate command is registered" in n for n in p["notes"]))


if __name__ == "__main__":
    unittest.main()
