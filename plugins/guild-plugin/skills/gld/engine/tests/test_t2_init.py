"""Readiness T2 — init (design/guild/24-redesign/readiness/promote/t2-init.md).

R4-3 / parity P6: which role files init §2 writes — the channel value `writes_role_files` decides (on only in the
stable channel), an existing role file is never written over and its differences are reported. Every rule is tested
with the value on AND off (the table is patched; the shipped table is checked as it is). Real git, no GitHub."""

import io
import json
import os
import tempfile
import unittest
from unittest import mock

from gxengine import channel, cli, initharness, roles
from tests.helpers.gitrepo import GitRepo

ENGINE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PLUGIN_ROOT = os.path.realpath(os.path.join(ENGINE, "..", "..", ".."))
REPO = "acme/app"


def turned(name, on):
    """Patch this edition's row of the value table: `name` on / off (the off branch is kept, the shipped value is on)."""
    row = dict(channel.VALUES[channel.SELF], **{name: on})
    return mock.patch.dict(channel.VALUES, {channel.SELF: row})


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
        self.environ = dict(self.repo.env, HOME=self.home, GLD_ENGINE_HOME=os.path.join(self.tmp, "gld"))

    def put(self, rel, text="{}\n"):
        path = os.path.join(self.top, rel)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            f.write(text)
        return path

    def read(self, rel):
        with open(os.path.join(self.top, rel), encoding="utf-8") as f:
            return f.read()

    def cli(self, *argv):
        out = io.StringIO()
        rc = cli.main(list(argv), environ=self.environ, out=out)
        return rc, out.getvalue()

    def role(self, role, text=None):
        """A role file filled from this plugin's template (placeholders replaced, as init §2 leaves it)."""
        if text is None:
            text = initharness.template_text(PLUGIN_ROOT, role).replace("{{", "<").replace("}}", ">")
        return self.put(f"{initharness.AGENTS_DIR}/{role}.md", text)


class EditionValues(unittest.TestCase):
    def test_the_shipped_table(self):
        """Single name (11-28): one row, both on — this edition writes role files and the shared knowledge."""
        self.assertEqual(channel.VALUES, {"gld": {"writes_role_files": True, "writes_knowledge": True}})
        self.assertIs(channel.value("writes_role_files"), True)
        with self.assertRaises(KeyError):
            channel.value("writes_everything")


class Roles(Base):
    def test_the_roster_is_the_templates(self):
        names = sorted(f[:-3] for f in os.listdir(os.path.join(PLUGIN_ROOT, initharness.TEMPLATES)) if f.endswith(".md"))
        self.assertEqual(sorted(initharness.ROSTER), names)
        self.assertEqual(len(initharness.ROSTER), 16)

    def test_on_writes_the_missing_ones_only(self):
        self.role("leader")
        self.role("developer")
        with turned("writes_role_files", True):
            rep = initharness.roles(self.top, PLUGIN_ROOT)
        self.assertTrue(rep["writes_role_files"])
        self.assertEqual(rep["write"], [r for r in initharness.ROSTER if r not in ("leader", "developer")])
        self.assertNotIn("leader", rep["write"])
        self.assertEqual([e["role"] for e in rep["existing"]], ["leader", "developer"])
        self.assertEqual(rep["roles"], list(initharness.ROSTER))

    def test_off_writes_none(self):
        self.role("leader")
        with turned("writes_role_files", False):
            rep = initharness.roles(self.top, PLUGIN_ROOT)
        self.assertFalse(rep["writes_role_files"])
        self.assertEqual(rep["write"], [])
        self.assertEqual(rep["missing"], [r for r in initharness.ROSTER if r != "leader"])
        self.assertEqual(rep["roles"], ["leader"], "harness.json lists what exists")
        self.assertEqual(rep["existing"][0]["differences"], [], "nothing compared when this channel writes none")
        self.assertIn("this edition (gld) writes no role file", initharness.format_roles(rep))

    def test_an_existing_file_as_the_template_has_no_difference(self):
        self.role("qa")
        with turned("writes_role_files", True):
            rep = initharness.roles(self.top, PLUGIN_ROOT)
        self.assertEqual(rep["existing"], [{"role": "qa", "path": ".claude/agents/qa.md", "differences": []}])
        self.assertIn("  qa: as the template", initharness.format_roles(rep))

    def test_differences_are_reported_and_the_file_is_kept(self):
        tpl = initharness.template_text(PLUGIN_ROOT, "developer")
        text = (tpl.replace("name: developer", "name: dev")
                .replace(initharness.PERSONA_HABITS + "\n", "")
                .replace("최소·명확한 구현.", "최소 구현."))
        path = self.role("developer", text)
        with turned("writes_role_files", True):
            rep = initharness.roles(self.top, PLUGIN_ROOT)
        diff = rep["existing"][0]["differences"]
        self.assertIn("frontmatter name: 'dev' (template 'developer')", diff)
        self.assertTrue(any(d.startswith(initharness.PERSONA_HABITS + " appears 0 time(s)") for d in diff), diff)
        self.assertTrue(any(d.startswith("the persona region differs") for d in diff), diff)
        self.assertIn("a `{{…}}` placeholder is left in the file", diff)
        self.assertNotIn("developer", rep["write"])
        with open(path, encoding="utf-8") as f:
            self.assertEqual(f.read(), text, "the engine wrote nothing")

    def test_no_template_names_a_model_and_a_local_model_line_is_no_difference(self):
        """1.2.0 R3: the engine's model is the role profile's — the templates carry no `model:`; a repository's line
        (an old command's persona spawn reads it) is local."""
        for r in initharness.ROSTER:
            self.assertNotIn("model", initharness._frontmatter(initharness.template_text(PLUGIN_ROOT, r)), r)
        tpl = initharness.template_text(PLUGIN_ROOT, "qa").replace("{{", "<").replace("}}", ">")
        self.role("qa", tpl.replace("\nname: qa\n", "\nname: qa\nmodel: opus\n", 1))
        with turned("writes_role_files", True):
            rep = initharness.roles(self.top, PLUGIN_ROOT)
        self.assertEqual(rep["existing"][0]["differences"], [])

    def test_a_file_of_the_other_channel_lacks_this_channels_markers(self):
        """A role file whose markers are not this channel's (a 0.98.7 file in the development channel) is kept and
        named — `update` keys on this channel's markers."""
        tpl = initharness.template_text(PLUGIN_ROOT, "tester").replace(channel.SELF, "x")
        text = tpl.replace(initharness.PERSONA_START, "<!-- other:persona:start -->")
        self.role("tester", text)
        with turned("writes_role_files", True):
            rep = initharness.roles(self.top, PLUGIN_ROOT)
        self.assertTrue(any("appears 0 time(s)" in d for d in rep["existing"][0]["differences"]))

    def test_other_role_files_are_kept_and_listed(self):
        self.role("leader")
        self.put(".claude/agents/mobile.md", "---\nname: mobile\n---\n")
        for on in (True, False):
            with self.subTest(on=on), turned("writes_role_files", on):
                rep = initharness.roles(self.top, PLUGIN_ROOT)
                self.assertEqual(rep["others"], ["mobile"])
                self.assertEqual(rep["roles"][-1], "mobile")
                self.assertNotIn("mobile", rep["write"])

    def test_a_linked_folder_is_refused(self):
        os.makedirs(os.path.join(self.tmp, "elsewhere"))
        os.makedirs(os.path.join(self.top, ".claude"))
        os.symlink(os.path.join(self.tmp, "elsewhere"), os.path.join(self.top, initharness.AGENTS_DIR))
        with self.assertRaises(initharness.Refused):
            initharness.roles(self.top, PLUGIN_ROOT)
        rc, text = self.cli("init", "roles", "--repo", REPO, "--checkout", self.top)
        self.assertEqual(rc, 4)
        self.assertIn("is not a plain folder", text)

    def test_cli(self):
        self.role("leader")
        for on in (True, False):
            with self.subTest(on=on), turned("writes_role_files", on):
                rc, text = self.cli("init", "roles", "--repo", REPO, "--checkout", self.top, "--json")
                self.assertEqual(rc, 0, text)
                rep = json.loads(text)
                self.assertEqual(rep["writes_role_files"], on)
                self.assertEqual(len(rep["write"]), 15 if on else 0)
                rc, text = self.cli("init", "roles", "--repo", REPO, "--checkout", self.top)
                self.assertEqual(rc, 0)
                self.assertTrue(text.startswith("role files (.claude/agents/): 1 of 16 exist"), text)
                self.assertEqual("write (missing): " in text, on)

    def test_not_a_checkout(self):
        rc, text = self.cli("init", "roles", "--repo", REPO, "--checkout", self.home)
        self.assertEqual(rc, 4)
        self.assertIn("is not a git checkout", text)

    def test_the_old_channel_file_is_no_refusal(self):
        self.put(channel.CHANNEL_FILE, channel.OLD_CHANNEL + "\n")
        rc, text = self.cli("init", "roles", "--repo", REPO, "--checkout", self.top)
        self.assertEqual(rc, 0, text)
        self.assertTrue(text.startswith("role files (.claude/agents/):"), text)


class Profiles(Base):
    """1.2.0 R3: the repository's role profiles `.claude/guild/roles/<role>.md` — the plugin profile, pointing to the
    role file; an existing one keeps the repository's keys."""

    def read_profile(self, role):
        return roles.parse(self.read(roles.repo_path(role)), roles.repo_path(role), roles.REPO, role)

    def test_the_roles_are_the_plugin_profiles_that_point_to_a_role_file(self):
        names = set(initharness.profile_roles())
        self.assertEqual(names, set(roles.plugin_profiles()) - {"leader", "auditor", "requirements-engineer"})
        self.assertLessEqual(names, set(initharness.ROSTER))

    def test_a_missing_profile_is_written_for_a_role_file_that_exists(self):
        self.role("developer")
        self.role("qa")
        self.role("leader")
        with turned("writes_role_files", True):
            rep = initharness.profiles(self.top)
            self.assertEqual([(w["role"], w["action"]) for w in rep["write"]], [("developer", "write"), ("qa", "write")])
            self.assertIn({"role": "tester", "why": "no .claude/agents/tester.md — the plugin profile answers"},
                          rep["none"])
            self.assertFalse(os.path.exists(os.path.join(self.top, initharness.PROFILES_DIR)), "a dry run")
            initharness.apply_profiles(self.top, rep)
        got = self.read_profile("developer")
        plugin = roles.plugin_profiles()["developer"]
        self.assertEqual((got.source, got.instructions, got.body), ("repo", ".claude/agents/developer.md", ""))
        self.assertEqual((got.model, got.writes, got.tools), (plugin.model, plugin.writes, plugin.tools))
        self.assertEqual(self.read(roles.repo_path("qa")), initharness._plugin_profile_text("qa"), "byte for byte")
        self.assertFalse(os.path.exists(os.path.join(self.top, roles.repo_path("leader"))))
        self.assertTrue(initharness.format_profiles(rep).startswith("role profiles (.claude/guild/roles/): 2 to write"))
        with turned("writes_role_files", True):
            again = initharness.profiles(self.top)
        self.assertEqual(again["write"], [], "idempotent")
        self.assertEqual([k["line"] for k in again["kept"]], ["as the plugin profile"] * 2)

    def test_an_existing_profile_keeps_the_local_keys_and_takes_the_rest(self):
        self.role("developer")
        head, _ = roles.split(initharness._plugin_profile_text("developer"), "x")
        mine = dict(head, model={"default": ["opus", "high"]}, session_budget_usd=20.0, writes=["old"], judgment=2)
        path = self.put(roles.repo_path("developer"), roles.HEAD + json.dumps(mine) + roles.END)
        with turned("writes_role_files", True):
            rep = initharness.profiles(self.top)
            self.assertEqual([(w["role"], w["action"], w["line"]) for w in rep["write"]],
                             [("developer", "refresh", "the plugin's keys refreshed — local: model, session_budget_usd")])
            initharness.apply_profiles(self.top, rep)
        got = self.read_profile("developer")
        self.assertEqual((got.model["default"], got.session_budget_usd), (("opus", "high"), 20.0), "the repository's")
        self.assertEqual((got.writes, got.judgment), (tuple(head["writes"]), head["judgment"]), "the plugin's")
        with open(path, encoding="utf-8") as f:
            self.assertEqual(list(roles.split(f.read(), "x")[0]), list(head), "the plugin's key order")

    def test_a_profile_with_its_own_text_keeps_it(self):
        self.role("qa")
        head, _ = roles.split(initharness._plugin_profile_text("qa"), "x")
        del head["instructions"]
        self.put(roles.repo_path("qa"), roles.HEAD + json.dumps(head, indent=2) + roles.END + "# QA\nown text\n")
        with turned("writes_role_files", True):
            rep = initharness.profiles(self.top)
            self.assertEqual(rep["write"], [])
            self.assertEqual(rep["kept"][0]["line"], "as the plugin profile — local: instructions")
            initharness.apply_profiles(self.top, rep)
        self.assertEqual(self.read_profile("qa").body, "# QA\nown text\n")

    def test_a_file_that_is_no_profile_or_does_not_parse_is_kept(self):
        self.role("qa")
        self.role("tester")
        self.put(roles.repo_path("qa"), "# old role text\n")
        self.put(roles.repo_path("tester"), roles.HEAD + '{"format": 1}' + roles.END)
        with turned("writes_role_files", True):
            rep = initharness.profiles(self.top)
        self.assertEqual(rep["write"], [])
        lines = {k["role"]: k["line"] for k in rep["kept"]}
        self.assertTrue(lines["qa"].startswith("not a profile"), lines)
        self.assertTrue(lines["tester"].startswith("does not parse"), lines)
        self.assertEqual(self.read(roles.repo_path("qa")), "# old role text\n")

    def test_off_writes_none(self):
        self.role("developer")
        with turned("writes_role_files", False):
            rep = initharness.profiles(self.top)
        self.assertEqual(rep["write"], [])
        self.assertEqual(rep["kept"][0]["line"], "would write — this edition writes no role file")

    def test_a_linked_folder_is_refused(self):
        os.makedirs(os.path.join(self.tmp, "elsewhere"))
        os.makedirs(os.path.join(self.top, ".claude", "guild"))
        os.symlink(os.path.join(self.tmp, "elsewhere"), os.path.join(self.top, initharness.PROFILES_DIR))
        rc, text = self.cli("init", "profiles", "--repo", REPO, "--checkout", self.top, "--apply")
        self.assertEqual(rc, 4)
        self.assertIn("is not a plain folder", text)

    def test_cli(self):
        self.role("developer")
        rc, text = self.cli("init", "profiles", "--repo", REPO, "--checkout", self.top, "--json")
        self.assertEqual(rc, 0, text)
        rep = json.loads(text)
        self.assertEqual(rep["write"], [{"role": "developer", "path": ".claude/guild/roles/developer.md",
                                         "action": "write",
                                         "line": "the plugin profile (text: .claude/agents/developer.md)"}])
        self.assertFalse(os.path.exists(os.path.join(self.top, roles.repo_path("developer"))))
        rc, text = self.cli("init", "profiles", "--repo", REPO, "--checkout", self.top, "--apply")
        self.assertEqual(rc, 0, text)
        self.assertIn("written: commit them", text)
        self.assertEqual(self.read_profile("developer").source, "repo")


SKILL = os.path.join(PLUGIN_ROOT, "skills", channel.SELF)


class Knowledge(unittest.TestCase):
    """R4-13 K2: ⑥ knowledge is `.claude/guild/knowledge` — this edition's own folder since the single name."""

    def test_the_path(self):
        from gxengine import defaults
        self.assertEqual(defaults.KNOWLEDGE_DIR, ".claude/" + "guild" + "/knowledge")
        self.assertTrue(defaults.KNOWLEDGE_DIR.startswith(channel.CONFIG_DIR[channel.SELF] + "/"))

    def test_the_role_frames_read_it(self):
        from gxengine import defaults, instructions, codes
        texts = {"work": instructions.frame("work", "developer", codes.RoleClass.WORK.value),
                 "judge": instructions.frame("review", "qa", codes.RoleClass.JUDGE.value),
                 "leader": instructions.leader_frame()}
        for kind, text in texts.items():
            with self.subTest(kind=kind):
                self.assertIn(f"If `{defaults.KNOWLEDGE_DIR}/index.md` exists, read it", text)
                self.assertNotIn(instructions.KNOWLEDGE_TOKEN, text)

    def test_this_edition_writes_it(self):
        self.assertIs(channel.value("writes_knowledge"), True)
        with turned("writes_knowledge", False):
            self.assertIs(channel.value("writes_knowledge"), False)

    def test_no_command_asks_the_removed_channel_command(self):
        """The writers used to ask `engine.py channel show --json` for the value; that command is gone."""
        for dirpath, _, names in os.walk(SKILL):
            for n in names:
                if n.endswith((".md", ".tmpl")):
                    with open(os.path.join(dirpath, n), encoding="utf-8") as f:
                        self.assertNotIn("engine.py channel ", f.read(), n)

    def test_harness_size_measures_the_shared_folder(self):
        import importlib.util
        from gxengine import defaults
        spec = importlib.util.spec_from_file_location("harness_size", os.path.join(SKILL, "commands", "atoms",
                                                                                   "harness_size.py"))
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        self.assertEqual(mod.KNOWLEDGE, defaults.KNOWLEDGE_DIR)


if __name__ == "__main__":
    unittest.main()
