"""1.2.0 R1: the plugin role profiles hold the role tables of before — equivalence, and the loader's order and
fail-closed. 1.2.0 R2: the engine reads its role values from the profiles and the old tables are gone; they are
frozen here (OLD_*, the values of defaults.py / codes.py / instructions.py at W0 8f2db52f) and the engine's tables
are compared with them.

  class         what is compared
  Roster        the profiles = the roles of the stage-4 budget table (less its four non-role keys) = the step
                contracts' roles + the leader; from_stage 3 = the roles only the stage-3 tables had
  Models        per stage 1-4: roles.model_effort_table(stage) = the profiles = OLD_MODEL_EFFORT(stage), and
                Profile.choice = the ladder's lookup ("<role>/<phase>", then "<role>") for every role × phase
  Budgets       per stage 1-4: roles.session_budget_table(stage) = OLD_BUDGET(stage) (non-role keys included)
  Classes       class = roles.role_class, the work roles = OLD_WORK_ROLES, tools = defaults.TOOLS[class] (the
                class's boundary) = every step contract's tools of the role
  Texts         instructions = instructions.role_file_path, instructions_default ⇔ instructions.PLUGIN_ROLES =
                OLD_PLUGIN_ROLES and its file = instructions.default_role_file; REPO_DIR = instructions.ROLE_FILES_DIR
  Contracts     writes = the union of the role's step contracts' `path` writes (each step's ⊆ the role's); an
                `artifact` write is policy.ownership's: the role's class is the file-owning class and the step is
                one of the artifact's makers; judgment = the contracts' (role steps 1), the leader's = policy.judgment's
                leader level
  Loader        repository profile → plugin profile → None; a role file of before is not a profile; a broken
                repository profile is a ProfileError (no fallback); stage gate
  Parse         each ProfileError rule

No LLM, no network, no git (the blob reader is a dict).
"""

import glob
import json
import os
import unittest

from gxengine import artifacts, codes, defaults, instructions, roles, schema
from gxengine.policy import allowance, judgment, ownership

ENGINE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
STAGES = (1, 2, 3, 4)
NON_ROLE = {defaults.FORMAT_REPAIR_BUDGET_KEY, defaults.CANARY_BUDGET_KEY, defaults.CANARY_BUDGET_PROBE_KEY,
            defaults.TRIAGE_OPINION_BUDGET_KEY}
SHA = "a" * 40
P = roles.plugin_profiles()

# The tables of before R2 (W0 8f2db52f): defaults.MODEL_EFFORT / STAGE3_MODEL_EFFORT, SESSION_MAX_BUDGET_USD /
# STAGE3_SESSION_MAX_BUDGET_USD, codes.WORK_ROLES, instructions.PLUGIN_ROLES.
OLD_MODEL_EFFORT_1 = {
    "leader": ("opus", "high"), "requirements-engineer": ("opus", "medium"), "tech-lead/design": ("sonnet", "high"),
    "tester/test-cases": ("sonnet", "high"), "developer": ("sonnet", "high"), "auditor": ("opus", "high"),
    "tech-lead/review": ("sonnet", "medium"), "qa": ("sonnet", "medium"), "designer": ("sonnet", "medium"),
    "tester/review": ("sonnet", "medium"),
}
OLD_MODEL_EFFORT_3 = dict(OLD_MODEL_EFFORT_1, **{
    "product-owner": ("opus", "medium"), "designer/ux-design": ("sonnet", "high"),
    "designer/review": ("sonnet", "medium"), "security/threat-model": ("opus", "high"),
    "security/review": ("opus", "high"), "dba/data-design": ("sonnet", "high"), "dba/review": ("sonnet", "high"),
    "i18n/i18n-plan": ("sonnet", "medium"), "i18n/review": ("sonnet", "medium"),
    "performance/review": ("sonnet", "high"), "infra/review": ("sonnet", "medium"),
    "developer/reproduce": ("sonnet", "high"), "developer/safety-net": ("sonnet", "high"),
    "developer/fix-discovery": ("sonnet", "high"), "tech-lead/diagnose": ("sonnet", "high"),
})
OLD_BUDGET_1 = {
    "developer": 15.0, "requirements-engineer": 8.0, "tech-lead": 8.0, "tester": 8.0, "auditor": 8.0, "qa": 8.0,
    "designer": 8.0, "leader": 6.0, "format-repair": 1.0, "canary": 1.5, "canary-budget-probe": 0.0005,
}
OLD_BUDGET_3 = dict(OLD_BUDGET_1, **{
    "product-owner": 8.0, "security": 8.0, "dba": 8.0, "i18n": 8.0, "performance": 8.0, "infra": 8.0,
    "triage-opinion": 1.0,
})
OLD_WORK_ROLES = {"developer"}
OLD_PLUGIN_ROLES = {"requirements-engineer", "auditor", "leader"}


def old_model_effort(stage):
    return OLD_MODEL_EFFORT_1 if stage < 3 else OLD_MODEL_EFFORT_3


def old_budget(stage):
    return OLD_BUDGET_1 if stage < 3 else OLD_BUDGET_3


def contracts():
    out = []
    for f in sorted(glob.glob(os.path.join(ENGINE, "data", "steps", "*.json"))):
        with open(f, encoding="utf-8") as fh:
            out.append(json.load(fh))
    return out


ROLE_STEPS = [c for c in contracts() if c["kind"] == codes.StepKind.ROLE.value]


def model_table(stage):
    """The (model, effort) table of `stage` built from the plugin profiles."""
    out = {}
    for role, p in P.items():
        if not p.exists_in(stage):
            continue
        if p.model["default"] is not None:
            out[role] = p.model["default"]
        for phase, choice in p.model["phases"].items():
            if stage >= p.model["phases_from_stage"].get(phase, 1):
                out[f"{role}/{phase}"] = choice
    return out


def reader(files):
    calls = []

    def read(rev, path):
        calls.append((rev, path))
        return files.get(path)
    read.calls = calls
    return read


def text(head, body=""):
    return roles.HEAD + json.dumps(head, indent=2) + roles.END + body


def head(**over):
    h = {"format": 1, "role": "tester", "class": "judge", "tools": ["Read", "Write"],
         "model": {"default": ["sonnet", "medium"]}, "session_budget_usd": 8.0, "writes": [], "judgment": 1,
         "instructions": ".claude/agents/tester.md"}
    h.update(over)
    return {k: v for k, v in h.items() if v is not None}


class Roster(unittest.TestCase):
    def test_every_role(self):
        table = roles.session_budget_table(4)
        self.assertEqual(NON_ROLE - set(table), set())
        self.assertEqual(set(P), set(table) - NON_ROLE)
        self.assertEqual(set(P), {c["role"] for c in ROLE_STEPS} | {"leader"})
        self.assertEqual(len(P), 14)

    def test_from_stage(self):
        for role, p in P.items():
            with self.subTest(role=role):
                self.assertEqual(p.from_stage, 1 if role in OLD_BUDGET_1 else 3)
                self.assertEqual(p.source, roles.PLUGIN)
                self.assertEqual(p.path, f"data/roles/profiles/{role}.md")
                self.assertEqual(p.body, "")

    def test_files_are_schema_valid(self):
        for f in glob.glob(os.path.join(roles.PLUGIN_DIR, "*.md")):
            with open(f, encoding="utf-8") as fh:
                h, body = roles._split(fh.read(), f)
            with self.subTest(file=os.path.basename(f)):
                schema.validate(h, roles.SCHEMA_NAME)
                self.assertEqual(h["role"] + ".md", os.path.basename(f))


class Models(unittest.TestCase):
    def test_table_per_stage(self):
        for stage in STAGES:
            with self.subTest(stage=stage):
                self.assertEqual(model_table(stage), old_model_effort(stage))
                self.assertEqual(roles.model_effort_table(stage), old_model_effort(stage))

    def test_choice_is_the_ladder_lookup(self):
        phases = {None, "review"} | {c["id"] for c in contracts()} | \
            {k.split("/", 1)[1] for k in OLD_MODEL_EFFORT_3 if "/" in k}
        n = 0
        for stage in STAGES:
            table = old_model_effort(stage)
            for role, p in P.items():
                if not p.exists_in(stage):
                    continue
                for phase in phases:
                    keys = ([f"{role}/{phase}"] if phase else []) + [role]
                    want = next((table[k] for k in keys if k in table), None)
                    with self.subTest(stage=stage, role=role, phase=phase):
                        self.assertEqual(p.choice(phase, stage), want)
                    n += 1
        self.assertGreater(n, 1500)

    def test_stage3_roles_absent_below(self):
        for stage in (1, 2):
            table = roles.model_effort_table(stage)
            for role, p in P.items():
                if not p.exists_in(stage):
                    self.assertFalse([k for k in table if k == role or k.startswith(role + "/")], role)


class Budgets(unittest.TestCase):
    def test_table_per_stage(self):
        for stage in STAGES:
            with self.subTest(stage=stage):
                got = {r: p.session_budget_usd for r, p in P.items() if p.exists_in(stage)}
                self.assertEqual(got, {k: v for k, v in old_budget(stage).items() if k not in NON_ROLE})
                self.assertEqual(roles.session_budget_table(stage), old_budget(stage))
                self.assertEqual({k: v for k, v in old_budget(stage).items() if k in NON_ROLE},
                                 defaults.other_session_budget_table(stage))

    def test_bad_stage(self):
        for fn in (roles.model_effort_table, roles.session_budget_table, defaults.other_session_budget_table):
            for bad in (0, True, "3", None):
                with self.subTest(fn=fn.__name__, bad=bad), self.assertRaises(ValueError):
                    fn(bad)


class Classes(unittest.TestCase):
    def test_class_and_tools(self):
        for role, p in P.items():
            with self.subTest(role=role):
                self.assertEqual(p.role_class, roles.role_class(role))
                self.assertEqual(roles.session_tools(p), tuple(defaults.TOOLS[p.role_class]))   # R4b: code mode off
                self.assertIs(roles.plugin(role, 4), p)
        self.assertEqual({r for r, p in P.items() if p.role_class == codes.RoleClass.WORK.value}, OLD_WORK_ROLES)

    def test_a_role_without_a_profile_judges(self):
        for role in ("writer", "", None, "Developer", "tech-lead/review"):
            with self.subTest(role=role):
                self.assertEqual(roles.role_class(role), codes.RoleClass.JUDGE.value)
                self.assertIsNone(roles.plugin(role))
        self.assertIsNone(roles.plugin("security", 2))
        self.assertIs(roles.plugin("security", 3), P["security"])

    def test_contract_tools(self):
        for c in ROLE_STEPS:
            with self.subTest(step=c["id"]):
                self.assertEqual(tuple(c["tools"]), roles.session_tools(P[c["role"]]))


class Texts(unittest.TestCase):
    def test_paths(self):
        self.assertEqual(roles.REPO_DIR, instructions.ROLE_FILES_DIR)
        for role, p in P.items():
            with self.subTest(role=role):
                self.assertEqual(p.instructions, instructions.role_file_path(role))
                self.assertEqual(roles.repo_path(role), f"{instructions.ROLE_FILES_DIR}/{role}.md")
        self.assertEqual({r for r, p in P.items() if p.instructions_default}, set(instructions.PLUGIN_ROLES))
        self.assertEqual(set(instructions.PLUGIN_ROLES), OLD_PLUGIN_ROLES)
        for role in ("writer", "developer", "auditor"):
            want = (".claude/guild/roles/" if role in OLD_PLUGIN_ROLES else ".claude/agents/") + role + ".md"
            self.assertEqual(instructions.role_file_path(role), want)

    def test_plugin_texts(self):
        # the file the profile names is the default body's source: since 1.2.0 A4 it may hold {{allowance:<rule>}}
        # where a sentence stood, and default_role_file gives it filled (no switch in effect)
        for role in instructions.PLUGIN_ROLES:
            with self.subTest(role=role):
                with open(os.path.join(ENGINE, "data", P[role].instructions_default), encoding="utf-8") as fh:
                    self.assertEqual(allowance.expand(fh.read(), {"switches": ()}),
                                     instructions.default_role_file(role))


class Contracts(unittest.TestCase):
    def test_writes(self):
        # a profile's writes are the contracts' `path` items; a 1.2.0 C1 `{"artifact": "code.change"}` item names
        # no path (the developer steps' change set) and is not one of them
        def paths(c):
            return {w["path"] for w in c.get("writes") or () if "path" in w}
        for role, p in P.items():
            mine = [c for c in ROLE_STEPS if c["role"] == role]
            with self.subTest(role=role):
                self.assertEqual(set(p.writes), set().union(*(paths(c) for c in mine)))
                self.assertEqual(list(p.writes), sorted(p.writes))
                for c in mine:
                    self.assertLessEqual(paths(c), set(p.writes), c["id"])

    def test_artifact_writes_are_ownership(self):
        # R2 (W0 report §R2): an `artifact` write is not a profile `writes` item — policy.ownership owns it: the step's
        # role is of the class that owns the files it changes (file_owned), and the registry names the step a maker
        owning = ownership.table()["file_owned"]["role_class"]
        reg = artifacts.default()
        seen = 0
        for c in ROLE_STEPS:
            for w in c.get("writes") or ():
                if "artifact" not in w:
                    continue
                seen += 1
                with self.subTest(step=c["id"], artifact=w["artifact"]):
                    self.assertEqual(P[c["role"]].role_class, owning)
                    self.assertIn(w["artifact"], reg.made_by_step(c["id"]))
                    self.assertNotIn(w["artifact"], P[c["role"]].writes)
        self.assertGreaterEqual(seen, 4)

    def test_judgment(self):
        for c in ROLE_STEPS:
            with self.subTest(step=c["id"]):
                self.assertEqual(c["judgment"], P[c["role"]].judgment)
        self.assertEqual(P["leader"].judgment, judgment.table()["levels"]["leader"])


class Loader(unittest.TestCase):
    def test_plugin_when_the_repository_has_none(self):
        read = reader({})
        got = roles.profile("tester", SHA, read, 4)
        self.assertIs(got, P["tester"])
        self.assertEqual(read.calls, [(SHA, ".claude/guild/roles/tester.md")])

    def test_a_role_file_of_before_is_no_profile(self):
        old = "---\nname: auditor\nmodel: opus\n---\nmy own auditor text\n"
        got = roles.profile("auditor", SHA, reader({".claude/guild/roles/auditor.md": old}), 4)
        self.assertIs(got, P["auditor"])
        self.assertEqual(got.instructions, ".claude/guild/roles/auditor.md")    # its text is still read from there

    def test_repository_profile_first(self):
        h = head(model={"default": ["opus", "high"]}, session_budget_usd=3.5, instructions=None)
        got = roles.profile("tester", SHA, reader({".claude/guild/roles/tester.md": text(h, "Test it.\n")}), 4)
        self.assertEqual((got.source, got.path, got.body), (roles.REPO, ".claude/guild/roles/tester.md", "Test it.\n"))
        self.assertEqual((got.choice("review", 4), got.session_budget_usd), (("opus", "high"), 3.5))

    def test_repository_only_role(self):
        h = head(role="writer")
        got = roles.profile("writer", SHA, reader({".claude/guild/roles/writer.md": text(h)}), 4)
        self.assertEqual((got.role, got.source), ("writer", roles.REPO))

    def test_none_without_a_profile(self):
        self.assertIsNone(roles.profile("writer", SHA, reader({}), 4))

    def test_broken_repository_profile_is_no_fallback(self):
        for bad in (roles.HEAD + "{not json\n---\n", text(head(tools=["Read", "Bash"])), text(head(role="qa"))):
            with self.subTest(bad=bad[:40]), self.assertRaises(roles.ProfileError):
                roles.profile("tester", SHA, reader({".claude/guild/roles/tester.md": bad}), 4)

    def test_stage_gate(self):
        for stage in STAGES:
            got = roles.profile("security", SHA, reader({}), stage)
            self.assertEqual(got is not None, stage >= 3, stage)
        late = head(from_stage=3)
        self.assertIsNone(roles.profile("tester", SHA, reader({".claude/guild/roles/tester.md": text(late)}), 2))

    def test_bad_arguments(self):
        for args in (("Tester", SHA, 4), ("../x", SHA, 4), ("tester", "", 4), ("tester", SHA, 0)):
            with self.subTest(args=args), self.assertRaises(ValueError):
                roles.profile(args[0], args[1], reader({}), args[2])


class Parse(unittest.TestCase):
    def bad(self, t, source=roles.REPO, where=".claude/guild/roles/tester.md"):
        with self.assertRaises(roles.ProfileError):
            roles.parse(t, where, source, "tester")

    def test_good(self):
        p = roles.parse(text(head()), ".claude/guild/roles/tester.md", roles.REPO, "tester")
        self.assertEqual((p.choice(None, 1), p.tools, p.from_stage), (("sonnet", "medium"), ("Read", "Write"), 1))
        no_newline = text(head())[:-1]
        self.assertEqual(roles.parse(no_newline, "x", roles.REPO, "tester").body, "")

    def test_head(self):
        self.bad("---\n{}\n---\n")
        self.bad(roles.HEAD + json.dumps(head()))
        self.bad(roles.HEAD + "[1]\n---\n")

    def test_rules(self):
        cases = {
            "judge with Edit": head(tools=["Read", "Edit"]),
            "off the ladders": head(model={"default": ["gpt", "high"]}),
            "effort off": head(model={"default": ["sonnet", "huge"]}),
            "budget 0": head(session_budget_usd=0),
            "late phase without phase": head(model={"default": ["sonnet", "high"], "phases_from_stage": {"x": 3}}),
            "self pointer": head(instructions=".claude/guild/roles/tester.md"),
            "plugin default in a repo": head(instructions_default="roles/tester.md"),
            "other role": head(role="qa"),
            "unknown key": head(colour="blue"),
            "neither text nor pointer": head(instructions=None),
        }
        for name, h in cases.items():
            with self.subTest(case=name):
                self.bad(text(h))
        with self.subTest(case="both text and pointer"):
            self.bad(text(head(), "text too\n"))

    def test_code_query_is_a_judge_roles(self):
        """1.2.0 R4b: `code-query` names code mode — a judge role's; a work role has Bash already."""
        with self.assertRaisesRegex(roles.ProfileError, "code-query"):
            roles.parse(text(head(role="developer", **{"class": "work"},
                                  tools=["Bash", "Read", "Edit", "Write", "code-query"])), "x", roles.REPO, "developer")
        p = roles.parse(text(head(tools=["Read", "Write", "code-query"])), "x", roles.REPO, "tester")
        self.assertTrue(roles.code_query(p))
        self.assertEqual(roles.session_tools(p), ("Read", "Write"))
        self.assertEqual(roles.session_tools(p, code_mode=True), ("Read", "Write", "Bash"))

    def test_work_role_may_have_bash(self):
        p = roles.parse(text(head(role="developer", **{"class": "work"}, tools=["Bash", "Read", "Edit", "Write"])),
                        "x", roles.REPO, "developer")
        self.assertEqual(p.role_class, "work")


if __name__ == "__main__":
    unittest.main()
