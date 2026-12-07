"""1.2.0 R1: role profiles — one role in one file (design target-design §5.1, plan-4-5 §3.1 R1).

1.2.0 R2: the engine reads a role from here. Before, a role was spread over defaults.MODEL_EFFORT /
STAGE3_MODEL_EFFORT (model, effort), SESSION_MAX_BUDGET_USD / STAGE3_SESSION_MAX_BUDGET_USD (budget), defaults.TOOLS
by codes.WORK_ROLES / role_class (tools, class) and instructions.PLUGIN_ROLES (where the text is); those tables are
gone — the plugin profiles in data/roles/profiles/<role>.md hold the same values for every role (tests/
test_role_profiles.py pins them, stage by stage). defaults.TOOLS stays: the role class's boundary (render's template
and check, the canary), which a profile's `tools` never leave. 1.2.0 R3: the driver reads a role session's model,
budget and text place from `profile()` below (driver._profile — the repository's first, init profiles writes them);
class and tools, and every table here, stay the plugin's.

A profile file: the line `---json`, a JSON object (schemas/role-profile.schema.json), the line `---`, then the
instruction text — empty when `instructions` points to the file that has it. The plugin profiles all point: the
text stays where it is today (data/roles/<role>.md, .claude/agents/<role>.md), one body only.

  profile(role, base_sha, read, stage)   the role's Profile: the repository's `.claude/guild/roles/<role>.md` at
                                         base_sha when it is a profile (starts with `---json`), else the plugin's,
                                         else None (no session — fail closed). A repository file there that does
                                         not start with `---json` is a role file of before (a plugin role's own
                                         text): not a profile, the plugin profile answers. A role below its
                                         `from_stage` → None. `read(rev, path)` is the caller's blob reader (text
                                         or None; driver._blob_text) — this module reads no git itself.
  plugin_profiles()                      every plugin profile, {role: Profile}
  parse(text, where)                     a profile file's Profile, or ProfileError
  split(text, where)                     (head dict, text after it) — unchecked (init profiles keeps a head's keys)
  Profile.choice(phase, stage)           (model, effort) of a step: phase = "review" for a step with checks, else
                                         the step id — the ladder's "<role>/<phase>", then "<role>"; None = none
  plugin(role, stage)                    the plugin profile of a role in a stage, or None (R2: what the engine reads)
  role_class(role)                       its profile's class; a role without one judges (I4)
  text_roles()                           the roles whose text the plugin has (instructions.PLUGIN_ROLES)
  model_effort_table(stage)              the plugin profiles as the (model, effort) table ("<role>", "<role>/<phase>")
  session_budget_table(stage)            the plugin profiles' budgets + defaults.other_session_budget_table(stage)
  session_tools(profile, code_mode)      1.2.0 R4b: a session's --tools — the profile's tools without the word
                                         `code-query` (defaults.CODE_QUERY_TOOL), or with it replaced by
                                         defaults.CODE_MODE_TOOLS when code mode is in effect
  code_query(profile)                    1.2.0 R4b: the profile names `code-query` (a judge or writer role that may
                                         query the code when the repository switches code mode on)

A profile that does not parse, fails the schema, names another role, gives a judge role Edit or Bash (I4) or a work
role `code-query` (it has Bash; 1.2.0 R4b), names a
model or effort off the ladders, has no budget, or has both or neither of `instructions` and a text is a
ProfileError — never a quiet fallback to the plugin.
"""

import json
import os
import re

from . import codes
from . import defaults
from . import schema

SCHEMA_NAME = "role-profile"
FORMAT = 1
REPO_DIR = ".claude/guild/roles"          # = instructions.ROLE_FILES_DIR (the repository profile's place)
ENGINE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PLUGIN_DIR = os.path.join(ENGINE_DIR, "data", "roles", "profiles")
HEAD, END = "---json\n", "\n---\n"
REPO, PLUGIN = "repo", "plugin"
WORK_ONLY_TOOLS = ("Bash", "Edit")        # I4: a judge role has neither
CODE_QUERY = defaults.CODE_QUERY_TOOL     # 1.2.0 R4b: a judge role's word for code mode
_NAME = re.compile(r"^[a-z][a-z0-9]*(-[a-z0-9]+)*$")

_PLUGIN = {}


class ProfileError(ValueError):
    """A profile file the engine cannot use (the role gets no session)."""


class Profile:
    """One role's profile (read only). `source` = "repo" or "plugin", `path` the file it came from (repository-
    relative, or engine-relative for the plugin), `body` the text after the head ("" when `instructions` points)."""

    __slots__ = ("role", "role_class", "tools", "model", "session_budget_usd", "writes", "judgment", "from_stage",
                 "instructions", "instructions_default", "body", "source", "path")

    def __init__(self, head, body, source, path):
        self.role = head["role"]
        self.role_class = head["class"]
        self.tools = tuple(head["tools"])
        self.model = {"default": tuple(head["model"]["default"]) if "default" in head["model"] else None,
                      "phases": {k: tuple(v) for k, v in (head["model"].get("phases") or {}).items()},
                      "phases_from_stage": dict(head["model"].get("phases_from_stage") or {})}
        self.session_budget_usd = float(head["session_budget_usd"])
        self.writes = tuple(head["writes"])
        self.judgment = head["judgment"]
        self.from_stage = head.get("from_stage", 1)
        self.instructions = head.get("instructions")
        self.instructions_default = head.get("instructions_default")
        self.body = body
        self.source = source
        self.path = path

    def choice(self, phase, stage):
        """(model, effort) of a step of this role in `stage`: the phase's row (from its stage), else the default,
        else None — model_effort_table's "<role>/<phase>", then "<role>"."""
        codes.check_stage(stage)
        m = self.model
        if phase is not None and phase in m["phases"] and stage >= m["phases_from_stage"].get(phase, 1):
            return m["phases"][phase]
        return m["default"]

    def exists_in(self, stage):
        codes.check_stage(stage)
        return stage >= self.from_stage


def _split(text, where):
    if not text.startswith(HEAD):
        raise ProfileError(f"{where}: a profile starts with the line {HEAD.strip()!r}")
    end = text.find(END, len(HEAD) - 1)
    if end < 0 and text.endswith(END[:-1]):
        end = len(text) - len(END) + 1
        text += "\n"
    if end < 0:
        raise ProfileError(f"{where}: the JSON head has no closing line '---'")
    try:
        head = json.loads(text[len(HEAD):end + 1])
    except ValueError as e:
        raise ProfileError(f"{where}: the JSON head does not parse: {e}") from None
    return head, text[end + len(END):]


def split(text, where):
    """(the JSON head as a dict, the text after it) of a profile file — ProfileError without a head that parses.
    Unchecked: `parse` checks the head."""
    return _split(text, where)


def parse(text, where, source=PLUGIN, role=None):
    """The Profile of a profile file's text — ProfileError for anything the module docstring lists."""
    head, body = _split(text, where)
    try:
        schema.validate(head, SCHEMA_NAME)
    except schema.ValidationError as e:
        raise ProfileError(f"{where}: {e}") from None
    problems = []
    if role is not None and head["role"] != role:
        problems.append(f"names role {head['role']!r}, not {role!r}")
    if head["class"] != codes.RoleClass.WORK.value:
        bad = [t for t in head["tools"] if t in WORK_ONLY_TOOLS]
        if bad:
            problems.append(f"a {head['class']} role has no {', '.join(bad)} (I4)")
    elif CODE_QUERY in head["tools"]:
        problems.append(f"a work role has Bash — `{CODE_QUERY}` is a judge role's (R4b)")
    choices = ([head["model"]["default"]] if "default" in head["model"] else []) + \
        list((head["model"].get("phases") or {}).values())
    for model, effort in choices:
        if model not in defaults.MODEL_LADDER or effort not in defaults.EFFORT_LADDER:
            problems.append(f"model {model!r} / effort {effort!r} is off the ladders")
    late = set(head["model"].get("phases_from_stage") or ()) - set(head["model"].get("phases") or ())
    if late:
        problems.append(f"phases_from_stage names no phase: {sorted(late)}")
    if not head["session_budget_usd"] > 0:
        problems.append("session_budget_usd must be > 0 (no default budget)")
    pointed = "instructions" in head
    if pointed == bool(body.strip()):
        problems.append("either `instructions` points to the text or the text follows the head — one of them")
    if pointed and head["instructions"] == where:
        problems.append("`instructions` points to the profile itself")
    if "instructions_default" in head and (source != PLUGIN or not pointed):
        problems.append("`instructions_default` is a plugin profile's, beside `instructions`")
    if problems:
        raise ProfileError(f"{where}: " + "; ".join(problems))
    return Profile(head, body, source, where)


def _plugin_path(role):
    return os.path.join(PLUGIN_DIR, f"{role}.md")


def _plugin(role):
    """The plugin profile of `role` (read once), or None."""
    if role not in _PLUGIN:
        path = _plugin_path(role)
        try:
            with open(path, encoding="utf-8") as fh:
                text = fh.read()
        except FileNotFoundError:
            _PLUGIN[role] = None
        else:
            _PLUGIN[role] = parse(text, os.path.relpath(path, ENGINE_DIR),
                                  PLUGIN, role)
    return _PLUGIN[role]


def plugin_profiles():
    """{role: Profile} of every plugin profile file, by name."""
    names = sorted(n[:-3] for n in os.listdir(PLUGIN_DIR) if n.endswith(".md"))
    return {r: _plugin(r) for r in names}


def plugin(role, stage=1):
    """The plugin profile of `role` in engine stage `stage`, or None (no such profile, or a role below its
    `from_stage`). 1.2.0 R2: what the engine reads where it read defaults' role tables."""
    codes.check_stage(stage)
    p = _plugin(role) if isinstance(role, str) and _NAME.match(role) and len(role) <= 64 else None
    return p if p is not None and p.exists_in(stage) else None


def role_class(role):
    """The RoleClass value of a role name (I4): its plugin profile's `class`; a role without one judges (was
    codes.WORK_ROLES / codes.role_class)."""
    p = plugin(role)
    return p.role_class if p is not None else codes.RoleClass.JUDGE.value


def text_roles():
    """The roles whose text the plugin has (`instructions_default`), by name (was instructions.PLUGIN_ROLES)."""
    return tuple(r for r, p in plugin_profiles().items() if p.instructions_default)


_TABLES = {}


def model_effort_table(stage):
    """The layer-1 (model, effort) table of an engine stage as the plugin profiles give it — keys "<role>" (the
    default) and "<role>/<phase>" (a phase row from its stage on); was defaults.MODEL_EFFORT / STAGE3_MODEL_EFFORT.
    Profile.choice is the lookup; this view is for the callers that list the table."""
    codes.check_stage(stage)
    key = ("model", stage)
    if key not in _TABLES:
        out = {}
        for role, p in plugin_profiles().items():
            if not p.exists_in(stage):
                continue
            if p.model["default"] is not None:
                out[role] = p.model["default"]
            for phase, choice in p.model["phases"].items():
                if stage >= p.model["phases_from_stage"].get(phase, 1):
                    out[f"{role}/{phase}"] = choice
        _TABLES[key] = out
    return _TABLES[key]


def session_budget_table(stage):
    """The `--max-budget-usd` table (role kind → USD) of an engine stage: every plugin profile of the stage by its
    `session_budget_usd`, and the sessions of no role (defaults.other_session_budget_table); was
    defaults.SESSION_MAX_BUDGET_USD / STAGE3_SESSION_MAX_BUDGET_USD. A key missing here gets no session."""
    codes.check_stage(stage)
    key = ("budget", stage)
    if key not in _TABLES:
        out = {r: p.session_budget_usd for r, p in plugin_profiles().items() if p.exists_in(stage)}
        out.update(defaults.other_session_budget_table(stage))
        _TABLES[key] = out
    return _TABLES[key]


def session_tools(p, code_mode=False):
    """1.2.0 R4b: the `--tools` of a session of profile `p`, in the profile's order: `code-query` left out, or — with
    `code_mode` (the repository's features.code-mode in effect) — replaced by defaults.CODE_MODE_TOOLS of its class.
    A profile without the word gets its tools as they are either way."""
    out = []
    for t in p.tools:
        for x in ((defaults.CODE_MODE_TOOLS[p.role_class] if code_mode else ()) if t == CODE_QUERY else (t,)):
            if x not in out:
                out.append(x)
    return tuple(out)


def code_query(p):
    """1.2.0 R4b: True when profile `p` names `code-query` (a role code mode reaches)."""
    return p is not None and CODE_QUERY in p.tools


def repo_path(role):
    return f"{REPO_DIR}/{role}.md"


def profile(role, base_sha, read, stage):
    """The role's Profile at `base_sha` in engine stage `stage`, or None (see the module docstring)."""
    if not isinstance(role, str) or not _NAME.match(role) or len(role) > 64:
        raise ValueError(f"invalid role name {role!r}")
    if not isinstance(base_sha, str) or not base_sha:
        raise ValueError(f"bad base SHA {base_sha!r}")
    codes.check_stage(stage)
    path = repo_path(role)
    text = read(base_sha, path)
    if text is not None and text.startswith(HEAD):
        got = parse(text, path, REPO, role)
    else:
        got = _plugin(role)
    return got if got is not None and got.exists_in(stage) else None
