"""1.4.2 hwrite — `engine.py harness version|install|stage|put` (design/guild/24-redesign/v142/harness-write-design.md,
commands/engine/harness.md): the engine writes what `/gld init` and `/gld update` put under `.claude/` and the git hook,
a closed list, checked before the first write, nothing written on a refusal. Real git, temporary repositories."""

import io
import json
import os
import re
import shutil
import stat
import tempfile
import unittest
from unittest import mock

from gxengine import cli, fsafe, harnesswrite as hw, initharness
from tests.helpers.gitrepo import GitRepo

ENGINE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PLUGIN_ROOT = os.path.realpath(os.path.join(ENGINE, "..", "..", ".."))
SKILL = os.path.join(PLUGIN_ROOT, "skills", "gld")
VERSION = initharness.plugin_version(PLUGIN_ROOT)
GATE = os.path.join(PLUGIN_ROOT, "skills", "gld", "gates", "gate_precommit.py")
hw.bind(initharness.harness_deps())
SHIM = os.path.join(PLUGIN_ROOT, "skills", "gld", "gates", "pre-commit.sh")
TEMPLATE_EDITIONS = hw.instructions.template_editions                  # the real one (Procedures patches it)


def harness(version=VERSION, language="ko", roles=("tester",), **extra):
    obj = {"version": version, "language": language, "roles": list(roles),
           "commands": {"test": "node --test", "lint": ["npx eslint .", "node --check index.js"], "typecheck": None,
                        "build": None, "e2e": None, "vrt": None},
           "automation": {"evolve_nudge": True},
           "sprint": {"capacity": None, "max_stack_depth": 3, "refactor_slot": True, "history": [], "board": None,
                      "window": None}}
    obj.update(extra)
    return json.dumps(obj, ensure_ascii=False, indent=2) + "\n"


def role_text(role="tester"):
    """A role file filled from the template (placeholders replaced), as init step 2 writes it."""
    return re.sub(r"\{\{[^}]*\}\}", "x", initharness.template_text(PLUGIN_ROOT, role))


def read_bytes(path):
    with open(path, "rb") as f:
        return f.read()


class Bound(unittest.TestCase):
    def test_the_injected_parts_agree_with_the_edition(self):
        from gxengine import channel
        self.assertEqual(hw.GUILD, channel.CONFIG_DIR[channel.SELF])
        self.assertEqual(hw.GATE_REL, initharness.GATE_REL)
        self.assertEqual(hw.AGENTS_DIR, initharness.AGENTS_DIR)
        self.assertEqual((hw.PERSONA_START, hw.PERSONA_END, hw.PERSONA_HABITS),
                         (initharness.PERSONA_START, initharness.PERSONA_END, initharness.PERSONA_HABITS))
        self.assertEqual(hw.D.detector, channel.DETECTOR)

    def test_the_persona_check_is_the_plugins_script(self):
        """The region check runs persona_migrate.py as a script (only contracts loads a module by path): its path is
        the plugin's, its FAIL exit code is the script's PROBLEM."""
        path = os.path.join(PLUGIN_ROOT, hw.PERSONA_MIGRATE)
        with open(path, encoding="utf-8") as f:
            m = re.search(r"^USAGE, GUARD, PROBLEM = (\d+), (\d+), (\d+)$", f.read(), re.M)
        self.assertIsNotNone(m, path)
        self.assertEqual(hw.PERSONA_CHECK_PROBLEM, int(m.group(3)))


class Base(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.tmp = os.path.realpath(self._tmp.name)
        self.repo = GitRepo.create(self.tmp, name="app", files={"README.md": "app\n"}, with_remote=False)
        self.top = self.repo.path
        cfg = os.path.join(self.tmp, "gitconfig-hooks")           # the test config without core.hooksPath=/dev/null
        with open(os.path.join(self.tmp, "gitconfig"), encoding="utf-8") as f:
            text = f.read().replace("\thooksPath = /dev/null\n", "")
        with open(cfg, "w", encoding="utf-8") as f:
            f.write(text)
        self.repo.env["GIT_CONFIG_GLOBAL"] = cfg
        self.environ = dict(self.repo.env, HOME=self.tmp, GLD_ENGINE_HOME=os.path.join(self.tmp, "gld"))
        self.stages = []
        self.addCleanup(lambda: [shutil.rmtree(s, ignore_errors=True) for s in self.stages])

    def put_file(self, rel, text):
        return self.repo.write(rel, text)

    def read(self, rel):
        with open(os.path.join(self.top, rel), encoding="utf-8") as f:
            return f.read()

    def exists(self, rel):
        return os.path.lexists(os.path.join(self.top, rel))

    def commit(self, msg="c"):
        self.repo.git("add", "-A")
        self.repo.git("-c", "core.hooksPath=/dev/null", "commit", "-q", "--allow-empty", "-m", msg)

    def stage(self, files):
        st = hw.make_stage(self.top)["stage"]
        self.stages.append(st)
        for rel, text in files.items():
            full = os.path.join(st, rel)
            os.makedirs(os.path.dirname(full), exist_ok=True)
            with open(full, "w", encoding="utf-8") as f:
                f.write(text)
        return st

    def install(self, mode, apply=True, **kw):
        plan = hw.plan_install(self.top, PLUGIN_ROOT, self.environ, mode, **kw)
        if apply:
            plan.apply()
        return plan.rep

    def put(self, mode, stage, apply=True):
        plan = hw.plan_put(self.top, PLUGIN_ROOT, mode, stage)
        if apply and not plan.rep.get("refused"):
            plan.apply()
        return plan.rep

    def actions(self, rep):
        return {c["path"]: c["action"] for c in rep["changes"]}

    def cli(self, *argv):
        out = io.StringIO()
        rc = cli.main(list(argv), environ=self.environ, out=out)
        return rc, out.getvalue()

    def initialized(self):
        """A repository init left: harness.json + tester role + the engine's parts, committed."""
        self.put(  "init", self.stage({"guild/harness.json": harness(), "agents/tester.md": role_text(),
                                     "guild/gates/rules/secrets.md": "# s\n", "guild/gates/rules/verification.md": "# v\n"}))
        self.install("init")
        self.commit("init")


# --- install ------------------------------------------------------------------------------------------------------------

class InstallInit(Base):
    def test_a_fresh_repository_gets_every_part_and_a_second_run_keeps_them(self):
        self.put("init", self.stage({"guild/harness.json": harness()}))
        rep = self.install("init")
        a = self.actions(rep)
        self.assertEqual(a[hw.GATE_REL], "write")
        self.assertEqual(read_bytes(os.path.join(self.top, hw.GATE_REL)), read_bytes(GATE))
        for rel, data in hw.SKELETON:
            self.assertEqual(read_bytes(os.path.join(self.top, rel)), data)
        self.assertIn("memory/", self.read(initharness.GITIGNORE_REL).splitlines())
        settings = json.loads(self.read(hw.SETTINGS_REL))
        tmpl = json.loads(read_bytes(os.path.join(PLUGIN_ROOT, hw.SETTINGS_TEMPLATE)))
        for k in ("allow", "ask"):
            self.assertTrue(set(tmpl["permissions"][k]) <= set(settings["permissions"][k]))
        self.assertIn("Bash(node:*)", settings["permissions"]["allow"])
        self.assertIn("Bash(npx:*)", settings["permissions"]["allow"])
        self.assertEqual(len(settings["hooks"]["PreToolUse"]), 2)
        hook = self.repo.git("rev-parse", "--git-path", "hooks/pre-commit")
        hook = os.path.join(self.top, hook)
        self.assertEqual(read_bytes(hook), read_bytes(SHIM))
        self.assertTrue(os.stat(hook).st_mode & stat.S_IXUSR)
        again = self.install("init", apply=False)
        self.assertEqual({c["action"] for c in again["changes"]}, {"keep"})

    def test_a_dry_run_writes_nothing(self):
        rep = self.install("init", apply=False)
        self.assertFalse(rep["applied"])
        self.assertFalse(self.exists(".claude"))
        self.assertTrue(any(c["action"] == "write" for c in rep["changes"]))

    def test_only_picks_parts(self):
        rep = self.install("init", only=["gitignore"])
        self.assertEqual({c["part"] for c in rep["changes"]}, {"gitignore"})
        self.assertFalse(self.exists(hw.GATE_REL))
        with self.assertRaises(hw.Refused):
            self.install("init", only=["personas"])

    def test_settings_merge_keeps_local_keys_entries_and_hooks(self):
        local = {"model": "x", "permissions": {"allow": ["Bash(make:*)", "Bash(git:*)"], "deny": ["Read(.env)"]},
                 "hooks": {"PreToolUse": [{"matcher": "Bash", "hooks": [{"type": "command", "command": "mine"}]}],
                           "Stop": [{"hooks": [{"type": "command", "command": "bye"}]}]}, "ratio": 0.10}
        self.put_file(hw.SETTINGS_REL, json.dumps(local, indent=4).replace('"ratio": 0.1', '"ratio": 0.10') + "\n")
        rep = self.install("init", only=["settings"])
        self.assertEqual(self.actions(rep)[hw.SETTINGS_REL], "merge")
        text = self.read(hw.SETTINGS_REL)
        got = json.loads(text)
        self.assertIn('"ratio": 0.10', text)                                  # the number keeps its text
        self.assertEqual(got["model"], "x")
        self.assertEqual(got["permissions"]["deny"], ["Read(.env)"])
        self.assertEqual(got["permissions"]["allow"][:2], ["Bash(make:*)", "Bash(git:*)"])
        self.assertEqual(got["permissions"]["allow"].count("Bash(git:*)"), 1)
        cmds = [(g.get("matcher"), h["command"]) for g in got["hooks"]["PreToolUse"] for h in g["hooks"]]
        self.assertIn(("Bash", "mine"), cmds)
        self.assertEqual(len(cmds), 3)
        self.assertEqual(got["hooks"]["Stop"], local["hooks"]["Stop"])
        self.assertEqual(self.actions(self.install("init", only=["settings"], apply=False))[hw.SETTINGS_REL], "keep")

    def test_settings_that_are_no_json_object_are_held(self):
        self.put_file(hw.SETTINGS_REL, "{ not json\n")
        rep = self.install("init", only=["settings"])
        self.assertEqual(self.actions(rep)[hw.SETTINGS_REL], "held")
        self.assertEqual(self.read(hw.SETTINGS_REL), "{ not json\n")
        self.assertTrue(rep["held"])

    def test_a_hand_written_hook_moves_aside_and_still_runs_first(self):
        hook = os.path.join(self.top, ".git", "hooks", "pre-commit")
        with open(hook, "w") as f:
            f.write("#!/bin/sh\necho mine\n")
        os.chmod(hook, 0o755)
        rep = self.install("init", only=["hook"])
        self.assertIn("move", {c["action"] for c in rep["changes"]})
        self.assertEqual(read_bytes(hook + ".local"), b"#!/bin/sh\necho mine\n")
        self.assertEqual(read_bytes(hook), read_bytes(SHIM))

    def test_a_shim_that_is_not_executable_is_written_again(self):
        self.install("init", only=["hook"])
        hook = os.path.join(self.top, ".git", "hooks", "pre-commit")
        os.chmod(hook, 0o644)
        rep = self.install("init", only=["hook"])
        self.assertEqual({c["action"] for c in rep["changes"]}, {"update"})
        self.assertTrue(os.stat(hook).st_mode & stat.S_IXUSR)

    def test_a_hook_manager_without_the_gate_is_held_and_its_hook_untouched(self):
        self.put_file("lefthook.yml", "pre-commit:\n  commands:\n    lint:\n      run: make lint\n")
        rep = self.install("init", only=["hook"])
        self.assertEqual([c["action"] for c in rep["changes"]], ["held"])
        self.assertFalse(os.path.exists(os.path.join(self.top, ".git", "hooks", "pre-commit")))
        self.assertEqual(self.read("lefthook.yml"), "pre-commit:\n  commands:\n    lint:\n      run: make lint\n")

    def test_a_write_that_fails_puts_back_what_was_written_before_it(self):
        plan = hw.plan_install(self.top, PLUGIN_ROOT, self.environ, "init", only=["gate", "skeleton"])
        real = fsafe.write_bytes
        calls = []

        def flaky(*a, **kw):
            calls.append(a[0])
            if len(calls) == 3:
                raise OSError("disk full")
            return real(*a, **kw)

        with mock.patch.object(fsafe, "write_bytes", flaky):
            with self.assertRaises(hw.Refused):
                plan.apply()
        for path in calls[:2]:
            self.assertFalse(os.path.exists(path), path)


class InstallUpdate(Base):
    def setUp(self):
        super().setUp()
        self.initialized()

    def test_the_gate_with_a_local_extension_is_held_until_overwrite_gate(self):
        old = read_bytes(GATE) + b"\n\ndef check_test_naming(ctx):\n    return []\n"
        self.put_file(hw.GATE_REL, old.decode())
        self.put_file(f"{hw.RULES_DIR}/test-naming.md", "status: confirmed\n")
        rep = self.install("update", only=["gate"])
        self.assertEqual(self.actions(rep)[hw.GATE_REL], "held")
        self.assertIn("check_test_naming", rep["held"][0])
        self.assertIn("rules/test-naming.md", rep["held"][0])
        self.assertEqual(read_bytes(os.path.join(self.top, hw.GATE_REL)), old)
        rep = self.install("update", only=["gate"], overwrite_gate=True)
        self.assertEqual(self.actions(rep)[hw.GATE_REL], "update")
        self.assertEqual(read_bytes(os.path.join(self.top, hw.GATE_REL)), read_bytes(GATE))

    def test_a_rule_s_reader_names_it_as_a_whole(self):
        """1.5.13 W2: local_extension's rule reader — `rapid` does not read rules/api.md; `'api'` or `rules/api.md`
        does."""
        self.put_file(f"{hw.RULES_DIR}/api.md", "status: confirmed\n")
        gate = read_bytes(GATE)
        for text, reads in (("x = 'rapid'\n", False), ("RULE = 'api'\n", True), ("P = 'rules/api.md'\n", True),
                            ("capi = 1\n", False)):
            self.put_file(f"{hw.LOCAL_DIR}/mod.py", text)
            with self.subTest(text=text):
                self.assertEqual(hw.local_extension(self.top, gate, gate),
                                 [] if reads else ["rules/api.md has no reader in gates/scripts/local/"])

    def test_a_migrated_extension_is_no_extension(self):
        self.put_file(hw.GATE_REL, read_bytes(GATE).decode() + "\n# older\n")
        self.put_file(f"{hw.RULES_DIR}/test-naming.md", "status: confirmed\n")
        self.put_file(f"{hw.LOCAL_DIR}/naming.py", "RULE = 'test-naming'\ndef check(ctx):\n    return [], []\n")
        self.assertEqual(self.actions(self.install("update", only=["gate"]))[hw.GATE_REL], "update")

    def test_harness_keys_add_the_missing_ones_and_keep_local_values(self):
        obj = json.loads(self.read(hw.HARNESS_REL))
        del obj["commands"]["vrt"], obj["automation"]["evolve_nudge"], obj["sprint"]["window"]
        obj["sprint"]["capacity"] = 7
        self.put_file(hw.HARNESS_REL, json.dumps(obj, indent=2))
        rep = self.install("update", only=["harness-keys"])
        self.assertEqual(self.actions(rep)[hw.HARNESS_REL], "held")                  # commands.vrt undecided
        rep = self.install("update", only=["harness-keys"], vrt="")
        self.assertEqual(self.actions(rep)[hw.HARNESS_REL], "add")
        got = json.loads(self.read(hw.HARNESS_REL))
        self.assertIsNone(got["commands"]["vrt"])
        self.assertIs(got["automation"]["evolve_nudge"], True)
        self.assertIsNone(got["sprint"]["window"])
        self.assertEqual(got["sprint"]["capacity"], 7)
        with self.assertRaises(hw.Refused):
            obj["commands"].pop("vrt", None)
            self.put_file(hw.HARNESS_REL, json.dumps(obj))
            self.install("update", only=["harness-keys"], vrt="npx playwright test && rm -rf /")

    def test_personas_refresh_the_region_and_name_and_keep_the_local_part(self):
        path = f"{hw.AGENTS_DIR}/tester.md"
        text = self.read(path).replace("name: tester", "name: tester-old")
        start = text.index(initharness.PERSONA_START) + len(initharness.PERSONA_START)
        edited = text[:start] + "\n- a hand edit in the region" + text[start:]
        edited += "\n- a local habit\n"
        self.put_file(path, edited)
        self.commit("drift")
        rep = self.install("update", only=["personas"])
        line = [c for c in rep["changes"] if c["path"] == path][0]
        self.assertEqual(line["action"], "update")
        self.assertIn("name: tester-old → tester", line["line"])
        self.assertIn("region refreshed", line["line"])
        got = self.read(path)
        self.assertNotIn("a hand edit in the region", got)
        self.assertTrue(got.endswith("\n- a local habit\n"))
        self.assertEqual(hw._below_end(got), hw._below_end(edited))

    def test_a_dirty_persona_is_skipped_and_not_written(self):
        path = f"{hw.AGENTS_DIR}/tester.md"
        self.put_file(path, self.read(path).replace("name: tester", "name: x"))
        rep = self.install("update", only=["personas"])
        line = [c for c in rep["changes"] if c["path"] == path][0]
        self.assertEqual(line["action"], "skip")
        self.assertIn("pre-run dirty", line["line"])
        self.assertIn("name: x", self.read(path))

    def test_skip_reasons_migration_pending_marker_anomaly_local_only(self):
        obj = json.loads(self.read(hw.HARNESS_REL))
        obj["roles"] = ["tester", "developer", "qa", "my-role"]
        self.put_file(hw.HARNESS_REL, json.dumps(obj, indent=2))
        bare = "\n".join(x for x in role_text("developer").split("\n")
                         if "guild:persona" not in x)
        self.put_file(f"{hw.AGENTS_DIR}/developer.md", bare)
        self.put_file(f"{hw.AGENTS_DIR}/qa.md", role_text("qa").replace(initharness.PERSONA_END + "\n", "", 1))
        self.put_file(f"{hw.AGENTS_DIR}/my-role.md", "---\nname: my-role\n---\n# x\n")
        self.commit("roles")
        rep = self.install("update", only=["personas"], apply=False)
        lines = {c["path"]: c for c in rep["changes"]}
        self.assertIn("migration pending", lines[f"{hw.AGENTS_DIR}/developer.md"]["line"])
        self.assertIn("marker anomaly", lines[f"{hw.AGENTS_DIR}/qa.md"]["line"])
        self.assertEqual(lines[f"{hw.AGENTS_DIR}/my-role.md"]["action"], "skip")
        self.assertIn("local-only", lines[f"{hw.AGENTS_DIR}/my-role.md"]["line"])
        self.assertEqual(rep["held"], [])

    def test_a_pre_write_fail_skips_the_file(self):
        path = f"{hw.AGENTS_DIR}/tester.md"
        text = self.read(path)
        anchor = hw.ANCHOR_KO
        self.put_file(path, text.replace(anchor, "## 다른 제목", 1))                      # the anchor renamed
        self.commit("renamed")
        line = [c for c in self.install("update", only=["personas"])["changes"] if c["path"] == path][0]
        self.assertEqual(line["action"], "skip")
        self.assertIn("first heading below end", line["line"])

    def test_non_ko_refreshes_the_name_only(self):
        obj = json.loads(self.read(hw.HARNESS_REL))
        obj["language"] = "en"
        self.put_file(hw.HARNESS_REL, json.dumps(obj, indent=2))
        path = f"{hw.AGENTS_DIR}/tester.md"
        text = self.read(path).replace("name: tester", "name: t").replace('description: "', 'description: "EN ')
        start = text.index(initharness.PERSONA_START) + len(initharness.PERSONA_START)
        text = text[:start] + "\n- translated line" + text[start:]
        self.put_file(path, text)
        self.commit("en")
        rep = self.install("update", only=["personas"])
        got = self.read(path)
        self.assertIn("name: tester", got)
        self.assertIn('description: "EN ', got)
        self.assertIn("translated line", got)
        self.assertTrue(any("n/a" in n for n in rep["notes"]))

    def test_update_needs_harness_json(self):
        os.unlink(os.path.join(self.top, hw.HARNESS_REL))
        with self.assertRaises(hw.Refused):
            self.install("update")


# --- procedures / role-texts (1.5.14 U, D2) -------------------------------------------------------------------------------

class Procedures(Base):
    """`/gld update` brings the plugin's new procedure template into a repository's copy: an unchanged copy becomes the
    new edition, a copy the repository changed keeps every change beside the plugin's, a conflict is held with nothing
    written, a copy without a known base is reported only (ops/v1514-u-report.md §1)."""

    REL = f"{hw.PROC_DIR}/feature.yaml"

    def setUp(self):
        super().setUp()
        from tests import s3_world as S
        self.initialized()
        self.old = json.loads(S.tpl("feature", S.feature_steps()))
        self.old["version"] = "ed-1"
        self.new = json.loads(json.dumps(self.old))
        self.new["version"] = "ed-2"
        self.new["steps"][0]["inputs"].append("docs/specs/{issue}/context.md")          # design: the plugin's change
        self.new["steps"].insert(2, {"id": "lint", "run": "lint", "on_fail": {"back_to": "implement", "max": 2}})
        self.put_file(hw.ENGINE_SETTINGS_REL, json.dumps(S.config(), indent=2) + "\n")   # no `lint` command
        self.editions = {"ed-1": self.old, "ed-2": self.new}
        patch = mock.patch.object(hw.instructions, "template_editions", self.fake_editions)
        patch.start()
        self.addCleanup(patch.stop)

    def fake_editions(self, name):
        if name != "feature":
            raise KeyError(name)
        return "ed-2", self.editions

    def copy(self, doc):
        self.put_file(self.REL, json.dumps(doc, indent=2) + "\n")
        self.commit("copy")

    def line(self, rep, path=None):
        return [c for c in rep["changes"] if c["path"] == (path or self.REL)][0]

    def test_an_unchanged_copy_becomes_the_new_edition_without_the_steps_the_settings_lack(self):
        self.copy(self.old)
        rep = self.install("update", only=["procedures"], apply=False)
        self.assertEqual(self.line(rep)["action"], "update")
        self.assertIn("feature ed-1 → ed-2", self.line(rep)["line"])
        self.assertEqual(json.loads(self.read(self.REL)), self.old)                     # a dry run writes nothing
        self.install("update", only=["procedures"])
        got = json.loads(self.read(self.REL))
        self.assertEqual(got["version"], "ed-2")
        self.assertIn("docs/specs/{issue}/context.md", got["steps"][0]["inputs"])
        self.assertNotIn("lint", [s["id"] for s in got["steps"]])                       # init's removal rule
        self.assertEqual(self.line(self.install("update", only=["procedures"]))["action"], "keep")

    def test_the_repositorys_own_steps_and_changes_survive_beside_the_plugins_change(self):
        mine = json.loads(json.dumps(self.old))
        mine["steps"].insert(3, {"id": "wiring", "run": "test", "on_fail": {"back_to": "implement", "max": 2}})
        mine["steps"][4]["inputs"].append("docs/specs/{issue}/test-cases.md")           # review: the repository's
        self.copy(mine)
        self.put_file(hw.ENGINE_SETTINGS_REL, self.read(hw.ENGINE_SETTINGS_REL).replace(
            '"test": {', '"lint": {"cmd": "true"}, "test": {'))                          # now the settings have lint
        self.install("update", only=["procedures"])
        got = json.loads(self.read(self.REL))
        ids = [s["id"] for s in got["steps"]]
        self.assertEqual(ids[:5], ["design", "implement", "lint", "test", "wiring"])
        self.assertIn("docs/specs/{issue}/test-cases.md", got["steps"][ids.index("review")]["inputs"])
        self.assertIn("docs/specs/{issue}/context.md", got["steps"][0]["inputs"])
        self.assertEqual(got["version"], "ed-2")

    def test_a_conflict_is_held_and_nothing_is_written(self):
        mine = json.loads(json.dumps(self.old))
        mine["steps"][0]["inputs"].append("docs/specs/{issue}/mine.md")                 # design changed here too
        self.copy(mine)
        before = read_bytes(os.path.join(self.top, self.REL))
        rep = self.install("update", only=["procedures"])
        self.assertEqual(self.line(rep)["action"], "held")
        self.assertIn("step design: changed in the copy and in the plugin", self.line(rep)["line"])
        self.assertIn('"version": "ed-2"', self.line(rep)["line"])
        self.assertEqual(read_bytes(os.path.join(self.top, self.REL)), before)
        self.assertTrue(rep["held"])

    def test_a_held_copy_keeps_the_harness_version(self):
        mine = json.loads(json.dumps(self.old))
        mine["steps"][0]["inputs"].append("docs/specs/{issue}/mine.md")
        self.copy(mine)
        self.put_file(hw.HARNESS_REL, self.read(hw.HARNESS_REL).replace(f'"version": "{VERSION}"', '"version": "1.0.0"'))
        self.commit("old")
        with self.assertRaises(hw.Refused) as c:
            hw.plan_version(self.top, PLUGIN_ROOT, self.environ)
        self.assertIn(f"held {self.REL}", str(c.exception))

    def test_a_merged_copy_the_engine_refuses_is_held(self):
        mine = json.loads(json.dumps(self.old))
        mine["steps"].insert(2, {"id": "mine", "run": "test", "on_fail": {"back_to": "nowhere", "max": 2}})
        self.copy(mine)                          # the copy already fails → reported, not merged
        line = self.line(self.install("update", only=["procedures"]))
        self.assertEqual(line["action"], "skip")
        self.assertIn("already fails the engine's check", line["line"])
        self.new["steps"] = [s for s in self.new["steps"] if s["id"] != "implement"]   # the plugin drops implement
        self.copy(self.old)
        line = self.line(self.install("update", only=["procedures"]))
        self.assertEqual(line["action"], "held")
        self.assertIn("fails the engine's check", line["line"])

    def test_no_known_base_is_reported_only(self):
        for doc, why in ((dict(self.old, version="exp-9"), "no edition the plugin shipped"),):
            self.copy(doc)
            line = self.line(self.install("update", only=["procedures"]))
            self.assertEqual((line["action"], why in line["line"]), ("skip", True))
        self.put_file(f"{hw.PROC_DIR}/mine.yaml", json.dumps(dict(self.old, template="mine")))
        self.put_file(f"{hw.PROC_DIR}/broken.yaml", "{")
        rep = self.install("update", only=["procedures"])
        self.assertIn("the repository's own", self.line(rep, f"{hw.PROC_DIR}/mine.yaml")["line"])
        self.assertIn("not read as JSON", self.line(rep, f"{hw.PROC_DIR}/broken.yaml")["line"])
        self.assertEqual(rep["held"], [])
        os.unlink(os.path.join(self.top, hw.ENGINE_SETTINGS_REL))
        self.assertIn("no .claude/guild/config.json", self.line(self.install("update", only=["procedures"]))["line"])

    def test_a_run_step_init_left_out_stays_out_when_the_settings_gained_the_command_later(self):
        """Review of 1.5.14 U: the base is built from today's settings, so a run step init left out (no command then)
        is in the base; the plugin changing it must not hold the version as a conflict — it stays out, named."""
        self.old["steps"].insert(2, {"id": "lint", "run": "lint", "on_fail": {"back_to": "implement", "max": 2}})
        self.new["steps"][2]["on_fail"]["max"] = 3
        copy_ = json.loads(json.dumps(self.old))
        copy_["steps"].pop(2)                                          # init had no lint command then
        self.copy(copy_)
        self.put_file(hw.ENGINE_SETTINGS_REL, self.read(hw.ENGINE_SETTINGS_REL).replace(
            '"test": {', '"lint": {"cmd": "true"}, "test": {'))
        line = self.line(self.install("update", only=["procedures"]))
        self.assertEqual(line["action"], "update")
        self.assertIn("step lint: not in the copy, changed by the plugin", line["line"])
        self.assertNotIn("lint", [s["id"] for s in json.loads(self.read(self.REL))["steps"]])

    def test_only_the_file_the_engine_reads_is_merged(self):
        """Review of 1.5.14 U: with feature.yaml and feature.json both there the engine reads the .yaml only
        (driver._load_template) — the .json is reported, not merged."""
        self.copy(self.old)
        self.put_file(f"{hw.PROC_DIR}/feature.json", json.dumps(self.old))
        plan = hw.plan_install(self.top, PLUGIN_ROOT, self.environ, "update", only=["procedures"])
        self.assertIn("the engine reads feature.yaml", self.line(plan.rep, f"{hw.PROC_DIR}/feature.json")["line"])
        self.assertEqual(self.line(plan.rep)["action"], "update")
        self.assertEqual([w[0] for w in plan.writes], [os.path.join(self.top, self.REL)])

    def test_the_real_plugin_templates_keep_a_copy_of_the_current_edition(self):
        """What every repository has today: copies of `exp-1`, the plugin's current edition — nothing to bring."""
        from gxengine import instructions, procmerge
        cfg = hw._engine_settings(self.top)[0]
        for name in instructions.default_template_names(3):
            cur = instructions.load_default_template(name, stage=3)
            self.put_file(f"{hw.PROC_DIR}/{name}.yaml", json.dumps(procmerge.runnable(cur, cfg.command_names())))
        with mock.patch.object(hw.instructions, "template_editions", TEMPLATE_EDITIONS):
            rep = self.install("update", only=["procedures"])
        self.assertEqual({c["action"] for c in rep["changes"]}, {"keep"})


class RoleTexts(Base):
    REL = ".claude/guild/roles/leader.md"

    def setUp(self):
        super().setUp()
        from gxengine import instructions
        self.initialized()
        self.plugin = instructions.default_role_file("leader")
        self.s, self.e = initharness.PERSONA_START, initharness.PERSONA_END

    def test_a_region_the_plugin_shipped_is_refreshed_and_the_rest_kept(self):
        old_region = f"{self.s}\nthe old leader region\n{self.e}\n"
        text = self.plugin.replace(self.plugin[self.plugin.index(self.s):self.plugin.index(self.e) + len(self.e) + 1],
                                   old_region) + "\n## 프로젝트 특화\n- ours\n"
        self.put_file(self.REL, text)
        self.commit("leader")
        from gxengine import procmerge
        with mock.patch.object(hw.instructions, "role_region_digests",
                               lambda r: (procmerge.text_digest(old_region),) if r == "leader" else ()):
            rep = self.install("update", only=["role-texts"])
        self.assertEqual(self.actions(rep)[self.REL], "update")
        got = self.read(self.REL)
        self.assertNotIn("the old leader region", got)
        self.assertTrue(got.endswith("\n## 프로젝트 특화\n- ours\n"))
        self.assertEqual(procmerge.region(got, self.s, self.e)[1], procmerge.region(self.plugin, self.s, self.e)[1])

    def test_a_crlf_copy_of_the_plugins_region_is_kept_and_a_refresh_keeps_crlf(self):
        """Review of 1.5.14 U: a CRLF checkout of the current leader text was an `update` (bytes differ, digest same)."""
        from gxengine import procmerge
        crlf = (self.plugin + "\n## 프로젝트 특화\n- ours\n").replace("\n", "\r\n")
        self.put_file(self.REL, crlf)
        self.assertEqual(self.actions(self.install("update", only=["role-texts"]))[self.REL], "keep")
        old_region = f"{self.s}\r\nold\r\n{self.e}\r\n"
        i, j = crlf.index(self.s), crlf.index(self.e) + len(self.e) + 2
        self.put_file(self.REL, crlf[:i] + old_region + crlf[j:])
        with mock.patch.object(hw.instructions, "role_region_digests", lambda r: (procmerge.text_digest(old_region),)):
            self.install("update", only=["role-texts"])
        with open(os.path.join(self.top, self.REL), "rb") as f:
            got = f.read().decode("utf-8")
        self.assertNotIn("\n", got.replace("\r\n", ""))                     # no bare line end
        self.assertEqual(got, crlf)

    def test_a_profile_head_in_the_file_is_kept_and_one_naming_another_text_is_reported(self):
        head = '---json\n{"format": 1, "role": "leader", "model": {"default": ["opus", "high"]}}\n---\n'
        self.put_file(self.REL, head + self.plugin)
        self.assertEqual(self.actions(self.install("update", only=["role-texts"]))[self.REL], "keep")
        other = '---json\n{"format": 1, "role": "leader", "instructions": "docs/leader.md"}\n---\n'
        self.put_file(self.REL, other)
        line = self.install("update", only=["role-texts"])["changes"][0]
        self.assertEqual(line["action"], "skip")
        self.assertIn("names another text file", line["line"])

    def test_a_region_changed_here_or_no_markers_is_reported_only(self):
        text = self.plugin.replace(self.e, "- our own line in the region\n" + self.e) + "\n## 프로젝트 특화\n"
        self.put_file(self.REL, text)
        self.commit("leader")
        rep = self.install("update", only=["role-texts"])
        self.assertEqual(self.actions(rep)[self.REL], "skip")
        self.assertEqual(self.read(self.REL), text)
        self.put_file(self.REL, "# our leader\n")
        self.assertIn("no single persona marker pair", self.install("update", only=["role-texts"])["changes"][0]["line"])
        self.put_file(self.REL, self.plugin + "\n## 프로젝트 특화\n- ours\n")
        self.assertEqual(self.actions(self.install("update", only=["role-texts"]))[self.REL], "keep")


# --- version --------------------------------------------------------------------------------------------------------------

class Version(Base):
    def setUp(self):
        super().setUp()
        self.initialized()

    def at(self, version):
        text = self.read(hw.HARNESS_REL).replace(f'"version": "{VERSION}"', f'"version": "{version}"')
        self.put_file(hw.HARNESS_REL, text)
        self.commit("v")
        return text

    def test_the_version_alone_changes(self):
        before = self.at("1.0.0")
        plan = hw.plan_version(self.top, PLUGIN_ROOT, self.environ)
        plan.apply()
        self.assertEqual(self.read(hw.HARNESS_REL), before.replace('"1.0.0"', json.dumps(VERSION)))
        self.assertEqual(plan.rep["old"], "1.0.0")
        self.assertEqual(hw.plan_version(self.top, PLUGIN_ROOT, self.environ).rep["changes"][0]["action"], "keep")

    def test_never_downward(self):
        self.at("99.0.0")
        with self.assertRaises(hw.Refused):
            hw.plan_version(self.top, PLUGIN_ROOT, self.environ)

    def test_a_partial_update_keeps_the_version(self):
        self.at("1.0.0")
        self.put_file(hw.GATE_REL, "# an old gate\n")                                # install would still update it
        self.commit("old gate")
        with self.assertRaises(hw.Refused) as c:
            hw.plan_version(self.top, PLUGIN_ROOT, self.environ)
        self.assertIn(hw.GATE_REL, str(c.exception))
        self.install("update", only=["gate"])
        hw.plan_version(self.top, PLUGIN_ROOT, self.environ).apply()
        self.assertEqual(json.loads(self.read(hw.HARNESS_REL))["version"], VERSION)

    def test_version_order(self):
        self.assertLess(hw.vkey("1.4.2-dev.1"), hw.vkey("1.4.2"))
        self.assertLess(hw.vkey("0.9.0"), hw.vkey("0.10.0"))
        self.assertLess(hw.vkey("1.4.2-dev.2"), hw.vkey("1.4.2-dev.10"))
        with self.assertRaises(hw.Refused):
            hw.vkey("latest")


# --- put ------------------------------------------------------------------------------------------------------------------

class Put(Base):
    def test_init_writes_the_closed_list_and_putting_again_keeps(self):
        st = self.stage({"guild/harness.json": harness(), "agents/tester.md": role_text(),
                         "guild/knowledge/index.md": "# k\n", "guild/knowledge/facts/a.md": "- f\n",
                         "guild/evolution-log.md": "# Evolution Log\n", "guild/gates/dismissed.md": "> x\n",
                         "guild/readiness-report.md": "# r\n"})
        rep = self.put("init", st)
        self.assertFalse(rep.get("refused"))
        self.assertEqual(self.read(".claude/agents/tester.md"), role_text())
        self.assertEqual(self.read(".claude/guild/knowledge/facts/a.md"), "- f\n")
        self.assertEqual({c["action"] for c in self.put("init", st)["changes"]}, {"keep"})

    def test_one_refusal_and_nothing_is_written(self):
        for rel in ("guild/config.json", "guild/gates/scripts/local/x.py", "settings.json", "guild/procedures/a.yaml",
                    "guild/roles/tester.md", "agents/my-role.md", "guild/overlay/x.md", "guild/gates/scripts/gate_precommit.py"):
            with self.subTest(rel=rel):
                st = self.stage({"guild/harness.json": harness(), rel: "x\n"})
                rep = self.put("init", st)
                self.assertTrue(rep["refused"])
                self.assertFalse(self.exists(".claude"))

    def test_role_file_checks(self):
        good = role_text()
        cases = {"placeholder": good + "{{LEFT}}\n",
                 "name": good.replace("name: tester", "name: qa", 1),
                 "marker": good.replace(initharness.PERSONA_HABITS, "", 1),
                 "order": good.replace(initharness.PERSONA_START, "@@").replace(initharness.PERSONA_END,
                                                                                 initharness.PERSONA_START).replace(
                     "@@", initharness.PERSONA_END)}
        for name, text in cases.items():
            with self.subTest(name):
                rep = self.put("init", self.stage({"agents/tester.md": text}))
                self.assertTrue(rep.get("refused"), name)
        self.put_file(".claude/agents/tester.md", good)
        rep = self.put("init", self.stage({"agents/tester.md": good + "\nmore\n"}))
        self.assertIn("exists", rep["refused"][0])

    def test_harness_json_checks(self):
        cases = {"key": harness(gates={"enabled": False}),
                 "version": harness(version="0.1.0"),
                 "command": harness().replace('"node --test"', '"node --test && rm -rf /"'),
                 "json": "{ nope"}
        for name, text in cases.items():
            with self.subTest(name):
                rep = self.put("init", self.stage({"guild/harness.json": text}))
                self.assertTrue(rep.get("refused"), name)
        self.put("init", self.stage({"guild/harness.json": harness()}))
        rep = self.put("init", self.stage({"guild/harness.json": harness(language="en")}))
        self.assertIn("exists", rep["refused"][0])
        rep = self.put("update", self.stage({"guild/harness.json": harness(language="en")}))
        self.assertTrue(rep["refused"])

    def test_knowledge_is_seeded_only_where_there_is_none(self):
        self.put_file(".claude/guild/knowledge/index.md", "# mine\n")
        rep = self.put("init", self.stage({"guild/knowledge/facts/new.md": "- f\n"}))
        self.assertTrue(rep["refused"])
        rep = self.put("update", self.stage({"guild/knowledge/index.md": "# mine\n"}))
        self.assertFalse(rep.get("refused"))                                          # as it is: keep
        rep = self.put("update", self.stage({"guild/knowledge/index.md": "# theirs\n"}))
        self.assertTrue(rep["refused"])

    def test_update_rules_follow_the_gate_and_local_files_are_refused(self):
        self.initialized()
        st = self.stage({"guild/gates/rules/secrets.md": "# new\n"})
        self.assertFalse(self.put("update", st).get("refused"))
        self.assertEqual(self.read(".claude/guild/gates/rules/secrets.md"), "# new\n")
        self.put_file(hw.GATE_REL, "# old gate\n")
        rep = self.put("update", self.stage({"guild/gates/rules/secrets.md": "# newer\n"}))
        self.assertIn("gate script", rep["refused"][0])
        for rel in ("guild/gates/rules/boundaries.md", "guild/gates/dismissed.md", "guild/evolution-log.md",
                    "guild/readiness-report.md"):
            with self.subTest(rel=rel):
                self.assertTrue(self.put("update", self.stage({rel: "x\n"})).get("refused"))

    def test_update_writes_a_role_files_local_part_only(self):
        self.initialized()
        cur = self.read(".claude/agents/tester.md")
        rep = self.put("update", self.stage({"agents/tester.md": cur + "- vrt: npx playwright test\n"}))
        self.assertFalse(rep.get("refused"))
        self.assertTrue(self.read(".claude/agents/tester.md").endswith("- vrt: npx playwright test\n"))
        start = cur.index(initharness.PERSONA_START) + len(initharness.PERSONA_START)
        rep = self.put("update", self.stage({"agents/tester.md": cur[:start] + "\n- in the region" + cur[start:]}))
        self.assertIn("persona:end", rep["refused"][0])
        rep = self.put("update", self.stage({"agents/qa.md": role_text("qa")}))
        self.assertIn("existing role file only", rep["refused"][0])

    def test_the_stage(self):
        st = self.stage({})
        self.assertNotIn(".claude", os.path.realpath(st).split(os.sep))
        self.assertFalse(os.path.realpath(st).startswith(self.top))
        with self.assertRaises(hw.Refused):
            hw.plan_put(self.top, PLUGIN_ROOT, "init", st)                            # empty
        other = tempfile.mkdtemp()
        self.stages.append(other)
        with open(os.path.join(other, "x.md"), "w") as f:
            f.write("x")
        with self.assertRaises(hw.Refused):
            hw.plan_put(self.top, PLUGIN_ROOT, "init", other)                         # not made by `harness stage`
        inside = os.path.join(self.top, "stage")
        os.makedirs(inside)
        shutil.copy(os.path.join(st, hw.STAGE_MARK), inside)
        with self.assertRaises(hw.Refused):
            hw.plan_put(self.top, PLUGIN_ROOT, "init", inside)                        # inside the repository
        os.symlink("/etc", os.path.join(st, "agents"))
        with self.assertRaises(hw.Refused):
            hw.plan_put(self.top, PLUGIN_ROOT, "init", st)


# --- the CLI and its document --------------------------------------------------------------------------------------------

def engine_settings(**extra):
    cfg = {"format": 1, "commands": {"test": {"cmd": "node --test"}}}
    cfg.update(extra)
    return json.dumps(cfg, indent=2) + "\n"


def plugin_profile(role):
    with open(os.path.join(ENGINE, "data", "roles", "profiles", role + ".md"), encoding="utf-8") as f:
        return f.read()


class PutHumanKeys(Base):
    """1.5.7 D (H1): a coordinator session writes a role profile and the engine settings' unprotected keys through
    `put` (Claude Code's `.claude/` protection refuses the Edit tool there); every protected key stays refused."""

    CFG = ".claude/guild/config.json"

    def test_the_split_of_the_settings_keys(self):
        import json as _json
        with open(os.path.join(ENGINE, "schemas", "repo-config.schema.json"), encoding="utf-8") as f:
            keys = set(_json.load(f)["properties"])
        self.assertEqual(set(hw.CONFIG_PUT_KEYS), {"pr_title", "source"})
        self.assertLessEqual(set(hw.CONFIG_PUT_KEYS), keys)
        for k in ("commands", "path_rules", "features", "outside_checks", "not_checked_locally", "quarantine",
                  "sandbox_exceptions", "registry_hosts", "irreversible_levels", "followups_dry_run", "allowed_models",
                  "allowed_efforts", "run_env", "toolchain_prepare", "secret_paths", "format"):
            self.assertNotIn(k, hw.CONFIG_PUT_KEYS)

    def test_pr_title_is_written_in_both_modes(self):
        self.put_file(self.CFG, engine_settings())
        title = {"pattern": "^(feat|fix): ", "prefix": {"feature": "feat", "bug": "fix"}}
        for mode in ("update", "init"):
            with self.subTest(mode):
                text = engine_settings(pr_title=title, source={"by": mode})
                rep = self.put(mode, self.stage({"guild/config.json": text}))
                self.assertFalse(rep.get("refused"), rep)
                self.assertEqual(self.read(self.CFG), text)

    def test_a_protected_key_is_refused_and_nothing_written(self):
        self.put_file(self.CFG, engine_settings(features={"triage": False}))
        before = self.read(self.CFG)
        for name, text in (("added", engine_settings(features={"triage": False}, outside_checks=[
                                {"name": "apk", "what": "size", "cmd": "make apk"}])),
                           ("changed", engine_settings(features={"triage": True})),
                           ("removed", engine_settings()),
                           ("command", engine_settings(features={"triage": False}).replace("node --test", "rm -rf .")),
                           ("both", engine_settings(features={"triage": True}, pr_title={"pattern": "x"}))):
            with self.subTest(name):
                rep = self.put("update", self.stage({"guild/config.json": text}))
                self.assertIn("protect or decide what runs", rep["refused"][0])
                self.assertEqual(self.read(self.CFG), before)

    def test_settings_must_exist_and_stay_valid(self):
        rep = self.put("update", self.stage({"guild/config.json": engine_settings(pr_title={"pattern": "x"})}))
        self.assertIn("init write", rep["refused"][0])
        self.put_file(self.CFG, engine_settings())
        rep = self.put("update", self.stage({"guild/config.json": engine_settings(pr_title={"pattern": "("})}))
        self.assertTrue(rep.get("refused"))
        rep = self.put("update", self.stage({"guild/config.json": "{ nope"}))
        self.assertIn("not JSON", rep["refused"][0])

    def test_a_role_profile_text_and_local_keys(self):
        text = plugin_profile("developer").replace('"session_budget_usd": 15.0', '"session_budget_usd": 12.0')
        rep = self.put("update", self.stage({"guild/roles/developer.md": text}))
        self.assertFalse(rep.get("refused"), rep)
        self.assertEqual(self.read(".claude/guild/roles/developer.md"), text)
        rep = self.put("init", self.stage({"guild/roles/developer.md": text.replace("12.0", "11.0")}))
        self.assertIn("init never writes over", rep["refused"][0])

    def test_a_role_profile_keeps_the_plugin_keys(self):
        good = plugin_profile("developer")
        for name, text in (("tools", good.replace('"tools": ["Bash", "Read", "Edit", "Write"]', '"tools": ["Bash", "Read"]')),
                           ("writes", good.replace('"writes": ["{path:safety-net}", "{path:test-code}"]', '"writes": []')),
                           ("judgment", good.replace('"judgment": 1', '"judgment": 2'))):
            with self.subTest(name):
                self.assertNotEqual(text, good)
                rep = self.put("update", self.stage({"guild/roles/developer.md": text}))
                self.assertIn("plugin profile's", rep["refused"][0])
        for name, text in (("parse", good.replace('"role": "developer"', '"role": "tester"')),
                           ("placeholder", good + "{{X}}\n")):
            with self.subTest(name):
                self.assertTrue(self.put("update", self.stage({"guild/roles/developer.md": text})).get("refused"))
        rep = self.put("update", self.stage({"guild/roles/my-role.md": good}))
        self.assertIn("hired role", rep["refused"][0])

    def test_a_role_text_only_where_the_plugin_profile_points(self):
        rep = self.put("update", self.stage({"guild/roles/leader.md": "# Leader\n\n## 프로젝트 특화\n- x\n"}))
        self.assertFalse(rep.get("refused"), rep)
        rep = self.put("update", self.stage({"guild/roles/developer.md": "# Developer\n"}))
        self.assertIn("not a profile", rep["refused"][0])


class Cli(Base):
    DOC = os.path.join(SKILL, "commands", "engine", "harness.md")

    def test_the_init_path_by_the_cli(self):
        rc, out = self.cli("harness", "stage", "--repo-dir", self.top, "--json")
        self.assertEqual(rc, 0, out)
        st = json.loads(out)["stage"]
        self.stages.append(st)
        os.makedirs(os.path.join(st, "guild"))
        with open(os.path.join(st, "guild", "harness.json"), "w") as f:
            f.write(harness())
        rc, out = self.cli("harness", "put", "--repo-dir", self.top, "--mode", "init", "--stage", st)
        self.assertEqual(rc, 0, out)
        self.assertIn("dry run", out)
        self.assertFalse(self.exists(hw.HARNESS_REL))
        rc, out = self.cli("harness", "put", "--repo-dir", self.top, "--mode", "init", "--stage", st, "--apply")
        self.assertEqual(rc, 0, out)
        self.assertTrue(self.exists(hw.HARNESS_REL))
        rc, out = self.cli("harness", "install", "--repo-dir", self.top, "--mode", "init", "--apply", "--json")
        self.assertEqual(rc, 0, out)
        self.assertTrue(json.loads(out)["applied"])
        rc, out = self.cli("harness", "version", "--repo-dir", self.top)
        self.assertEqual(rc, 0, out)
        self.assertIn("already", out)

    def test_refusals_exit_4(self):
        rc, out = self.cli("harness", "version", "--repo-dir", self.top)
        self.assertEqual(rc, 4)
        self.assertIn("refused:", out)
        rc, out = self.cli("harness", "install", "--repo-dir", self.tmp, "--mode", "init")
        self.assertEqual(rc, 4)
        st = self.stage({"guild/config.json": "{}\n"})
        rc, out = self.cli("harness", "put", "--repo-dir", self.top, "--mode", "init", "--stage", st, "--apply")
        self.assertEqual(rc, 4)
        self.assertIn("refuse", out)
        self.assertFalse(self.exists(".claude"))

    def test_every_documented_call_parses(self):
        with open(self.DOC, encoding="utf-8") as f:
            text = f.read()
        calls = re.findall(r"python3 -I <<SKILL_DIR>>/engine/engine\.py (harness .+)", text)
        self.assertGreaterEqual(len(calls), 5)
        for line in calls:
            argv = [{"REPO_ROOT": self.top, "STAGE": "/tmp/x"}.get(a, a) for a in line.split()]
            with self.subTest(line=line):
                cli.build_parser().parse_args(argv)

    def test_every_argument_is_documented(self):
        with open(self.DOC, encoding="utf-8") as f:
            text = f.read()
        sub = cli.build_parser()._subparsers._group_actions[0].choices["harness"]._subparsers._group_actions[0].choices
        self.assertEqual(set(sub), set(hw.ACTIONS))
        for name, parser in sub.items():
            self.assertIn(f"harness {name}", text)
            for a in parser._actions:
                for o in a.option_strings:
                    if o.startswith("--") and o != "--help":
                        self.assertIn(o, text, (name, o))
        for part in hw.PARTS:
            self.assertIn(f"`{part}`", text)

    def test_the_command_documents_call_it(self):
        for name, want in (("init.md", ("harness stage", "harness put", "--mode init", "harness install")),
                           ("update.md", ("harness install", "--mode update", "harness version", "harness put"))):
            with open(os.path.join(SKILL, "commands", name), encoding="utf-8") as f:
                text = f.read()
            for w in want:
                self.assertIn(w, text, (name, w))


if __name__ == "__main__":
    unittest.main()
