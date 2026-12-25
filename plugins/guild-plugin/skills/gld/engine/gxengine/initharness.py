"""init: the parts of the harness the engine decides (readiness T2 — design/guild/24-redesign/readiness/promote/t2-init.md).

  roles    (R4-3, parity P6) which role files init §2 writes and how the existing ones differ from this plugin's
           templates. Only an edition whose value `writes_role_files` is on (channel.VALUES — this one is) writes
           role files, and then only the MISSING ones: an existing `.claude/agents/<role>.md` is never written over —
           its differences are reported. The LLM command fills the templates (P1 scans, P1.5 interview) and writes the
           files `write` names; the engine writes no role file itself. Read only.
  profiles (1.2.0 R3, target-design §5.1) the repository's role profiles `.claude/guild/roles/<role>.md`: for each
           role with a role file in `.claude/agents/` and a plugin profile that points to that file, the plugin
           profile — its text stays in `.claude/agents/<role>.md` (the profile only points to it, decision 12-01 E).
           A missing profile is written; an existing one keeps what the repository owns (LOCAL_PROFILE_KEYS, its
           text) and takes the rest from the plugin profile. leader, auditor and requirements-engineer get none: their
           text file is at that path. Only where `writes_role_files` is on, and only with `--apply` (else a dry run).
  migrate  (parity P4, R4-13 H1) a repository the 0.98.x Guild set up in THIS channel's settings folder — a `config.json`
           in the 0.98.x form (no `format`) and no `harness.json` — this edition's folder is the 0.98.x one (the first
           promotion). Dry run by default (what would change, what is kept); `--apply` first
           copies every file it changes into a backup folder of the engine home (manifest.json), then
             - writes `harness.json` from the 0.98.x settings: version, language, roles (the role files that exist),
               commands, automation, sprint — `sprint.history` copied as it is (H1: the next retro replaces-or-appends
               by sprint, the engine never reads it, so a 0.98.x tracker such as word_app #1923 runs on unchanged);
               `version` stays the 0.98.x one (1.5.3 C1, carried_version) so the next `/gld update` brings what the
               migration does not write (the CLAUDE.md block, the personas, settings.json, the labels) and bumps it;
             - takes `gates` out of the 0.98.x config.json (F13: removed on purpose — the engine settings have no
               `gates` key; `gates.enabled: false` stays only a person's emergency switch, 1.5.7 D H3); everything else stays in that file for P2.9, whose draft
               tool reads the 0.98.x commands, visual and engine keys from it; P2.9 `init write` replaces it;
             - puts this plugin's commit gate script in place and points the pre-commit hook at it (channel.plan_hook —
               the switch's hook code, T1);
             - adds the missing lines of the folder's `.gitignore`.
           Role files, CLAUDE.md, docs/standards, the knowledge, the evolve ledger, memory, overlay, the gate's rules and
           every other file are kept as they are. The record `migrated.json` (engine home, init folder) lets P2.9 treat
           the 0.98.x config.json as "no engine settings yet" and `init write` replace it.
           C12 (1.1.0): when the retired development channel's folder holds its validated engine settings, they are
           carried over instead (config.json, procedures/; see plan_inherit) and P2.9 is not needed.
"""

import datetime
import difflib
import hashlib
import json
import os
import re
import shutil

from . import channel, defaults, fsafe, github, initconfig, jsontext, paths as pathsmod, roles as rolesmod, store

AGENTS_DIR = ".claude/agents"
TEMPLATES = os.path.join("skills", "gld", "templates", "agents")
ROSTER = ("leader", "tech-lead", "developer", "tester", "product-owner", "qa", "designer", "infra", "dba", "security",
          "performance", "i18n", "analytics", "tech-writer", "release-manager", "support-triage")
"""The full roster init §2 installs (0.98.7 init §2, `harness.json` `roles` order)."""
CENTRAL_KEYS = ("name",)
"""Frontmatter keys this plugin owns and compares (`update` refreshes them, the rest of the frontmatter is local). 1.2.0
R3: the templates carry no `model:` — the engine's model is the role profile's; a repository's `model:` line is local
(an old command's persona spawn reads it, _model_tiering.md Section 0)."""
PERSONA_START = defaults.MARKER_PREFIX + "persona:start -->"
PERSONA_END = defaults.MARKER_PREFIX + "persona:end -->"
PERSONA_HABITS = defaults.MARKER_PREFIX + "persona:habits -->"
MAX_ROLE_BYTES = 256 * 1024

EXIT_OK = 0
EXIT_REFUSED = 4


class Refused(Exception):
    """The action is refused; nothing was written."""


def _read(path, root):
    try:
        return fsafe.read_bytes(path, root=root, max_bytes=MAX_ROLE_BYTES).decode("utf-8", "replace")
    except FileNotFoundError:
        return None


def _frontmatter(text):
    """{key: value} of the leading `---` block (one-line values), {} without one."""
    lines = text.replace("\r\n", "\n").split("\n")
    if not lines or lines[0].strip() != "---":
        return {}
    out = {}
    for line in lines[1:]:
        if line.strip() == "---":
            return out
        m = re.match(r"^([A-Za-z_][\w-]*):\s*(.*)$", line)
        if m:
            out[m.group(1)] = m.group(2).strip().strip('"')
    return {}


def _region(text):
    """The text between the persona markers (stripped lines), or None without exactly one pair in order."""
    lines = [x.rstrip() for x in text.replace("\r\n", "\n").split("\n")]
    if lines.count(PERSONA_START) != 1 or lines.count(PERSONA_END) != 1:
        return None
    a, b = lines.index(PERSONA_START), lines.index(PERSONA_END)
    return lines[a + 1:b] if a < b else None


def differences(text, template):
    """What a role file that exists differs in from this plugin's template — [one line each], [] = nothing the engine
    can compare differs. Compared: the central frontmatter keys, the three persona markers (exactly once each), the
    region between the start / end markers (a translated region always differs: `update` refreshes it), and a
    placeholder left in the file."""
    out = []
    mine, theirs = _frontmatter(text), _frontmatter(template)
    if not mine:
        out.append("no frontmatter (`---` block) at the top")
    for k in CENTRAL_KEYS:
        if mine and mine.get(k) != theirs.get(k):
            out.append(f"frontmatter {k}: {mine.get(k)!r} (template {theirs.get(k)!r})")
    lines = [x.rstrip() for x in text.replace("\r\n", "\n").split("\n")]
    for marker in (PERSONA_START, PERSONA_END, PERSONA_HABITS):
        n = lines.count(marker)
        if n != 1:
            out.append(f"{marker} appears {n} time(s), not once — `update` cannot refresh the persona region")
    a, b = _region(text), _region(template)
    if a is not None and b is not None and a != b:
        changed = sum(1 for d in difflib.ndiff(b, a) if d[:1] in "+-")
        out.append(f"the persona region differs from this plugin's template ({changed} line(s) added or removed) — "
                   f"a translated region always differs; `/{channel.SELF} update` refreshes it")
    if "{{" in text:
        out.append("a `{{…}}` placeholder is left in the file")
    return out


def template_text(plugin_root, role):
    with open(os.path.join(plugin_root, TEMPLATES, role + ".md"), encoding="utf-8") as f:
        return f.read()


def roles(top, plugin_root):
    """{writes_role_files, channel, dir, roster, write, missing, existing: [{role, path, differences}], others, roles}.
    `write` = the roles init §2 writes now (missing ones, only when this channel writes role files); `roles` = the
    names `harness.json` lists once `write` is written (roster order, then the others)."""
    writes = channel.value("writes_role_files")
    folder = os.path.join(top, AGENTS_DIR)
    if os.path.islink(folder) or (os.path.lexists(folder) and not os.path.isdir(folder)):
        raise Refused(f"{AGENTS_DIR} is not a plain folder")
    present = set()
    if os.path.isdir(folder):
        for f in os.listdir(folder):
            p = os.path.join(folder, f)
            if f.endswith(".md") and os.path.isfile(p) and not os.path.islink(p):
                present.add(f[:-3])
    missing = [r for r in ROSTER if r not in present]
    existing = []
    for r in ROSTER:
        if r not in present:
            continue
        path = f"{AGENTS_DIR}/{r}.md"
        diff = differences(_read(os.path.join(top, path), top) or "", template_text(plugin_root, r)) if writes else []
        existing.append({"role": r, "path": path, "differences": diff})
    others = sorted(present - set(ROSTER))
    write = list(missing) if writes else []
    listed = [r for r in ROSTER if r in present or r in write] + others
    return {"channel": channel.SELF, "writes_role_files": writes, "dir": AGENTS_DIR, "roster": list(ROSTER),
            "write": write, "missing": missing, "existing": existing, "others": others, "roles": listed}


def format_roles(rep):
    have = len(rep["roster"]) - len(rep["missing"])
    lines = [f"role files ({rep['dir']}/): {have} of {len(rep['roster'])} exist"
             + (" — init writes the missing ones" if rep["writes_role_files"] else
                f" — this edition ({rep['channel']}) writes no role file")]
    if rep["write"]:
        lines.append("write (missing): " + ", ".join(rep["write"]))
    elif rep["missing"]:
        lines.append("missing: " + ", ".join(rep["missing"]))
    if rep["writes_role_files"] and rep["existing"]:
        lines.append("kept as they are (init never writes over a role file):")
        for e in rep["existing"]:
            lines += [f"  {e['role']}: {d}" for d in e["differences"]] or [f"  {e['role']}: as the template"]
    if rep["others"]:
        lines.append("other role files (not in the roster, kept): " + ", ".join(rep["others"]))
    lines.append("harness.json roles: " + (", ".join(rep["roles"]) or "(none)"))
    return "\n".join(lines) + "\n"


# --- profiles: the repository's role profiles (1.2.0 R3) --------------------------------------------------------------

PROFILES_DIR = rolesmod.REPO_DIR
LOCAL_PROFILE_KEYS = ("model", "session_budget_usd", "instructions")
"""A repository profile's keys the repository owns — kept as they are (evolve tunes them, as the role file's `model:`
was the repository's); every other key of the head is the plugin profile's and `init profiles --apply` refreshes it."""


def profile_roles():
    """{role: plugin Profile} of the roles a repository profile is written for — those whose plugin profile points to
    a `.claude/agents/` file (leader, auditor, requirements-engineer point to the profile's own path: none)."""
    return {r: p for r, p in rolesmod.plugin_profiles().items()
            if (p.instructions or "").startswith(AGENTS_DIR + "/")}


def _plugin_profile_text(role):
    with open(os.path.join(rolesmod.PLUGIN_DIR, f"{role}.md"), encoding="utf-8") as f:
        return f.read()


def profile_text(role, existing=None):
    """(the text `.claude/guild/roles/<role>.md` should have, [the local keys that differ from the plugin profile]).
    `existing` = the repository profile's text (a profile — ProfileError when it does not parse) or None: the plugin
    profile as it is. An existing one keeps LOCAL_PROFILE_KEYS and its text; the rest is the plugin's."""
    plugin = _plugin_profile_text(role)
    if existing is None:
        return plugin, []
    rolesmod.parse(existing, rolesmod.repo_path(role), rolesmod.REPO, role)      # ProfileError: a human repairs it
    mine, body = rolesmod.split(existing, rolesmod.repo_path(role))
    head, _ = rolesmod.split(plugin, role)
    want = {k: v for k, v in head.items() if k not in LOCAL_PROFILE_KEYS}
    for k in LOCAL_PROFILE_KEYS:
        if k in mine:
            want[k] = mine[k]
    want = {k: want[k] for k in list(head) + list(want) if k in want}
    local = [k for k in LOCAL_PROFILE_KEYS if mine.get(k) != head.get(k)]
    if want == head and not body:
        return plugin, local
    text = rolesmod.HEAD + json.dumps(want, ensure_ascii=False, indent=2) + rolesmod.END + body
    rolesmod.parse(text, rolesmod.repo_path(role), rolesmod.REPO, role)
    return text, local


def profiles(top):
    """{writes_role_files, dir, write: [{role, path, action, line}], kept: [{role, path, line}], none: [{role, why}]}
    — what `init profiles --apply` writes (`write`: a missing profile, or an existing one whose plugin keys differ)."""
    writes = channel.value("writes_role_files")
    folder = os.path.join(top, PROFILES_DIR)
    if os.path.islink(folder) or (os.path.lexists(folder) and not os.path.isdir(folder)):
        raise Refused(f"{PROFILES_DIR} is not a plain folder")
    rep = {"channel": channel.SELF, "writes_role_files": writes, "dir": PROFILES_DIR, "write": [], "kept": [],
           "none": []}
    for role, plugin in profile_roles().items():
        path = rolesmod.repo_path(role)
        if not os.path.isfile(os.path.join(top, plugin.instructions)):
            rep["none"].append({"role": role, "why": f"no {plugin.instructions} — the plugin profile answers"})
            continue
        full = os.path.join(top, path)
        if os.path.islink(full):
            raise Refused(f"{path} is a link — no profile is written")
        have = _read(full, top)
        if have is not None and not have.startswith(rolesmod.HEAD):
            rep["kept"].append({"role": role, "path": path, "line": "not a profile (no `---json` head) — kept; the "
                                "plugin profile answers until a human moves it"})
            continue
        try:
            text, local = profile_text(role, have)
        except rolesmod.ProfileError as e:
            rep["kept"].append({"role": role, "path": path, "line": f"does not parse ({e}) — kept; the role gets no "
                                "session until a human repairs it"})
            continue
        mine = (" — local: " + ", ".join(local)) if local else ""
        if have is None:
            rep["write"].append({"role": role, "path": path, "action": "write", "text": text,
                                 "line": f"the plugin profile (text: {plugin.instructions})"})
        elif have != text:
            rep["write"].append({"role": role, "path": path, "action": "refresh", "text": text,
                                 "line": "the plugin's keys refreshed" + mine})
        else:
            rep["kept"].append({"role": role, "path": path, "line": "as the plugin profile" + mine})
    if not writes:
        rep["kept"] += [{"role": w["role"], "path": w["path"], "line": f"would {w['action']} — this edition writes no "
                         "role file"} for w in rep["write"]]
        rep["write"] = []
    return rep


def apply_profiles(top, rep):
    for w in rep["write"]:
        full = os.path.join(top, w["path"])
        fsafe.make_dirs(os.path.dirname(full), root=top, mode=0o755)
        fsafe.write_bytes(full, w["text"].encode("utf-8"), root=top, mode=0o644)
    rep["done"] = True
    return rep


def format_profiles(rep):
    lines = [f"role profiles ({rep['dir']}/): {len(rep['write'])} to write, {len(rep['kept'])} kept"]
    lines += [f"  {w['action']:<7} {w['path']} — {w['line']}" for w in rep["write"]]
    lines += [f"  keep    {k['path']} — {k['line']}" for k in rep["kept"]]
    lines += [f"  none    {n['role']} — {n['why']}" for n in rep["none"]]
    if rep["write"]:
        lines.append("written: commit them — the engine reads a profile at the base commit" if rep.get("done") else
                     "nothing was changed (dry run) — `init profiles --apply` writes them")
    return "\n".join(lines) + "\n"


# --- migrate: a 0.98.x install in this channel's settings folder (parity P4, R4-13 H1) --------------------------------

SELF_DIR = channel.CONFIG_DIR[channel.SELF]
GATE_REL = f"{SELF_DIR}/{channel.GATE_SCRIPT}"
PLUGIN_GATE = channel.DETECTOR                    # the plugin's gate_precommit.py — init §1 copies it verbatim
GITIGNORE_REL = f"{SELF_DIR}/.gitignore"
GITIGNORE_LINES = ("memory/", ".gld-sprint-*.window", ".gld-sprint-*.board",
                   "gates/scripts/local/__pycache__/")
LABELS = ("analyze", "design", "qa", "done", "child", "children", "harness", "needs-human", "sprint", "ready")
"""init §7's labels (without the prefix) — the same set as its `gh label create` block (test_t2_migrate holds them
equal): 1.5.6 G5 added `ready` there, 1.5.7 D took the 0.98.7 `execute` / `test` out."""
SPRINT_KEYS = ("capacity", "max_stack_depth", "refactor_slot", "history", "board", "window")
SPRINT_DEFAULTS = {"capacity": None, "max_stack_depth": 3, "refactor_slot": True, "history": [], "board": None,
                   "window": None}
REMOVED = {"gates": "removed on purpose — the engine settings have no `gates` key (parity F13); `gates.enabled: false` is only a person's emergency switch (1.5.7 D)"}
NOT_CARRIED = {"visual": "P2.9's draft tool makes the engine's verification rules from it",
               "engine": "P2.9's draft tool reads its irreversible globs and copy list",
               "local_developer": "no counterpart in this Guild"}
CARRIED = ("version", "language", "roles", "commands", "automation", "sprint")
FLOOR_VERSION = "0.0.0"
"""1.5.3 C1: harness.json's `version` after a migration whose source has no version below this plugin's (carried_version)."""
_TRIPLE = re.compile(r"^(\d+)\.(\d+)\.(\d+)(?:-[0-9A-Za-z.-]+)?$")
KEPT_IN_DIR = ("knowledge", "evolution-log.md", "evolution-log.archive.md", "memory", "overlay", "readiness-report.md",
               "gates/rules", "gates/dismissed.md", "gates/findings.json", "gates/scripts/local")
"""What the 0.98.x folder holds that the migration names as kept (anything else in it is kept too, unnamed)."""
MAX_SETTINGS_BYTES = 4 * 1024 * 1024
BACKUP_PREFIX = "migrate-"


def _sha(data):
    return hashlib.sha256(data).hexdigest()


def _read_bytes(top, rel):
    try:
        return fsafe.read_bytes(os.path.join(top, rel), root=top, max_bytes=MAX_SETTINGS_BYTES)
    except FileNotFoundError:
        return None


def plugin_version(plugin_root):
    with open(os.path.join(plugin_root, ".claude-plugin", "plugin.json"), encoding="utf-8") as f:
        return json.load(f)["version"]


def carried_version(source, plugin_root):
    """1.5.3 C1: harness.json's `version` after `init migrate` — the source's own (the 0.98.x config.json's, or the
    development channel's harness.json's) when its major.minor.patch is below this plugin's, else FLOOR_VERSION. Never
    this plugin's: `version` stands for the whole harness (update.md step 2 Config — a partial update keeps it), and the
    migration writes harness.json, the gate, the hook and .gitignore but not the CLAUDE.md block, the role personas'
    central region, the settings.json hooks or the labels. Stamped with this plugin's version, the next `/gld update`
    said "최신입니다" and skipped them (omc-design §4 C1); below it, that update brings them and `harness version` then
    bumps it (refused while anything is left)."""
    want = _TRIPLE.match(str(plugin_version(plugin_root)))
    have = _TRIPLE.match(source) if isinstance(source, str) else None
    if have and want and tuple(map(int, have.groups())) < tuple(map(int, want.groups())):
        return source
    return FLOOR_VERSION


def harness_from(cfg, role_names, version):
    """harness.json (init §1's M1 subset, H13) from the 0.98.x settings → (harness, dropped sprint keys). Values are
    carried as they are; `sprint.history` keeps every entry byte for byte (H1)."""
    sprint_in = cfg.get("sprint") if isinstance(cfg.get("sprint"), dict) else {}
    history = sprint_in.get("history", [])
    if not isinstance(history, list):
        raise Refused("the 0.98.x sprint.history is not a list — nothing is migrated; a human looks at config.json")
    sprint = {k: sprint_in.get(k, SPRINT_DEFAULTS[k]) for k in SPRINT_KEYS}
    automation = cfg.get("automation") if isinstance(cfg.get("automation"), dict) else {"evolve_nudge": True}
    harness = {"version": version, "language": cfg.get("language") or "en", "roles": list(role_names),
               "commands": cfg.get("commands") if isinstance(cfg.get("commands"), dict) else {},
               "automation": automation, "sprint": sprint}
    return harness, sorted(set(sprint_in) - set(SPRINT_KEYS))


def _list_dir(top, rel):
    p = os.path.join(top, rel)
    try:
        return sorted(os.listdir(p)) if os.path.isdir(p) and not os.path.islink(p) else None
    except OSError:
        return None


def _kept(top, cfg_dir):
    """[(where, what)] the migration names as kept."""
    out = []
    agents = _list_dir(top, AGENTS_DIR)
    if agents is not None:
        out.append((f"{AGENTS_DIR}/", f"{sum(1 for a in agents if a.endswith('.md'))} role file(s) — never written over"))
    if os.path.isfile(os.path.join(top, "CLAUDE.md")):
        block = defaults.MARKER_PREFIX + "start -->"
        has = block in (_read_bytes(top, "CLAUDE.md") or b"").decode("utf-8", "replace")
        out.append(("CLAUDE.md", "kept as it is" + (" (its Guild block is not replaced)" if has else "")))
    std = _list_dir(top, "docs/standards")
    if std is not None:
        out.append(("docs/standards/", f"{sum(1 for s in std if s.endswith('.md'))} file(s)"))
    facts = _list_dir(top, defaults.KNOWLEDGE_DIR + "/facts")
    if _list_dir(top, defaults.KNOWLEDGE_DIR) is not None:
        idx = "index.md + " if os.path.isfile(os.path.join(top, defaults.KNOWLEDGE_DIR, "index.md")) else ""
        out.append((f"{defaults.KNOWLEDGE_DIR}/", f"{idx}{len(facts or [])} fact file(s)"))
    if os.path.isfile(os.path.join(top, ".claude", "settings.json")):
        out.append((".claude/settings.json", "init step 5 adds only what is missing"))
    named = [k for k in KEPT_IN_DIR if os.path.lexists(os.path.join(top, cfg_dir, k))
             and f"{cfg_dir}/{k}" != defaults.KNOWLEDGE_DIR]
    if named:
        out.append((f"{cfg_dir}/", ", ".join(k + ("/" if os.path.isdir(os.path.join(top, cfg_dir, k)) else "")
                                              for k in named)))
    known = {"config.json", "harness.json", ".gitignore", "gates", "procedures", "roles"} | {k.split("/")[0] for k in KEPT_IN_DIR}
    rest = [e for e in (_list_dir(top, cfg_dir) or []) if e not in known]
    if rest:
        out.append((f"{cfg_dir}/", "not read by the engine, kept: " + _some(rest)))
    inner = _unnamed_inside(top, cfg_dir)
    if inner:
        out.append((f"{cfg_dir}/", "kept (untouched): " + _some(inner)))
    return out


def _some(names, n=8):
    return ", ".join(names[:n]) + (" …" if len(names) > n else "")


INNER_NAMED = tuple(k for k in KEPT_IN_DIR if "/" in k) + (channel.GATE_SCRIPT,)
"""Inside the folders KEPT_IN_DIR names only in part (`gates`), what the migration names already (C7)."""


def _unnamed_inside(top, cfg_dir, limit=200):
    """C7 (switch O5): the files inside a folder the migration knows by name (`gates/`) that neither KEPT_IN_DIR nor
    the gate script covers — e.g. `gates/scripts/test_gate_precommit.py`. They are untouched; the report names them.
    `__pycache__` folders are skipped; at most `limit` files are looked at."""
    out = []
    for folder in sorted({k.split("/")[0] for k in INNER_NAMED}):
        base = os.path.join(top, cfg_dir, folder)
        if not os.path.isdir(base) or os.path.islink(base):
            continue
        for dirpath, dirs, files in os.walk(base):
            here = os.path.relpath(dirpath, os.path.join(top, cfg_dir)).replace(os.sep, "/")
            dirs[:] = sorted(d for d in dirs if d != "__pycache__" and not os.path.islink(os.path.join(dirpath, d))
                             and f"{here}/{d}" not in INNER_NAMED)
            for f in sorted(files):
                rel = os.path.relpath(os.path.join(dirpath, f), os.path.join(top, cfg_dir)).replace(os.sep, "/")
                if not any(rel == k or rel.startswith(k + "/") for k in INNER_NAMED):
                    out.append(rel)
                if len(out) >= limit:
                    return out
    return out


NO_LABELS = "not asked: --no-labels"


def _labels(gh, asked=True):
    """(names of this channel's labels that exist, problem) — read once; None names when GitHub did not answer, or
    was not asked (1.5.3 N1: `init migrate --no-labels`)."""
    if not asked:
        return None, NO_LABELS
    if gh is None:
        return None, "no GitHub repository"
    try:
        got = gh.api("GET", gh.path("labels") + "?per_page=100", paginate=True) or []
    except (github.GhError, ValueError) as e:
        return None, str(e)
    names = {(x.get("name") or "") for x in got if isinstance(x, dict)}
    return sorted(n for n in names if n.startswith(defaults.LABEL_PREFIX)), None


def record_path(home, repo):
    return os.path.join(pathsmod.init_dir(home, repo), initconfig.MIGRATED)


def read_record(home, repo):
    ep = pathsmod.EnginePaths(home, repo, 1)
    try:
        raw = fsafe.read_bytes(record_path(home, repo), root=store._root(ep), max_bytes=1024 * 1024)
    except FileNotFoundError:
        return None
    return store.loads_strict(raw.decode("utf-8"), initconfig.MIGRATED)


def state_of(top, home, repo):
    """(state, config, text): none · initialized · legacy · migrated · conflict · unreadable — and the 0.98.x settings
    (dict) with their bytes when there are any."""
    raw = _read_bytes(top, defaults.ENGINE_SETTINGS)
    has_harness = os.path.lexists(os.path.join(top, defaults.HARNESS_SETTINGS))
    if raw is None:
        return ("initialized" if has_harness else "none"), None, None
    legacy = initconfig.legacy_settings(raw.decode("utf-8", "replace"))
    if legacy is None:
        return "unreadable", None, raw
    if not legacy:
        return "initialized", None, raw
    cfg = json.loads(raw.decode("utf-8"))
    if not has_harness:
        return "legacy", cfg, raw
    return ("migrated" if read_record(home, repo) is not None else "conflict"), cfg, raw


def _without_keys(raw, keys):
    """The 0.98.x config.json bytes without the top-level `keys`, written back as indent-2 JSON — every number
    keeps the text it had (FC M1: `0.10` stays `0.10`, not `0.1`; jsontext, shared with the settings draft — C11)."""
    obj = jsontext.loads(raw.decode("utf-8"))
    out = jsontext.dumps({k: v for k, v in obj.items() if k not in keys}, ensure_ascii=False, indent=2) + "\n"
    return out.encode("utf-8")


# --- C12: the retired development channel's validated engine settings (switch O2 — omc) ----------------------------
#
# Until the first promotion the development channel kept engine settings its own `init write` made (format 1: config.json,
# procedures/, roles/leader.md, maybe harness.json) in its own folder; word_app (#2046) and poc-service (#253) moved
# them by hand (readiness/switch/word_app.md §1 ③, poc-service.md §1). `init migrate` does the same when the folder is
# there: the engine settings and procedures move into this edition's folder with the old names renamed, the
# `followups_dry_run` line goes (Q11: follow-up Issues are filed), a role file that is the plugin's default once renamed
# is not carried, and everything else in the old folder is deleted (the backup keeps it, git history too).

OLD_DIR = channel.OLD_CONFIG_DIR
OLD_CONFIG = f"{OLD_DIR}/config.json"
OLD_HARNESS = f"{OLD_DIR}/harness.json"
DROPPED_KEYS = ("followups_dry_run",)
"""Top-level engine settings the inheritance takes out (Q11, B3-O1: the development channel's dry-run switch)."""
MAX_OLD_FILES = 500
# old-channel: the names an inherited settings file may still carry, and what they become in this edition
OLD_RENAMES = ((r"\.claude/guild-exp(?![\w-])", ".claude/guild"),           # old-channel: its settings folder
               (r"(?<![\w])GX_(?=[A-Z])", "GLD_"),                          # old-channel: its environment names
               (r"(?<![\w.-])(?<!skills/)gx/", "gld/"),                     # old-channel: its branches
               (r"(?<![\w])gldx(?![\w])", "gld"),                           # old-channel: its command
               (r"(?<![\w-])gx(?=:|%3A)", "guild"))                         # old-channel: its labels and markers
_OLD_RX = re.compile("|".join(f"(?P<r{i}>{rx})" for i, (rx, _) in enumerate(OLD_RENAMES)))
OLD_RESIDUE = re.compile(r"gldx|guild-exp|(?<![\w])GX_[A-Z]|(?<![\w-])gx(?=:)")   # old-channel: what is left over


def rename_old(text):
    """(text with the retired development channel's names in this edition's spelling, how many were renamed)."""
    n = [0]

    def put(m):
        n[0] += 1
        return OLD_RENAMES[int(m.lastgroup[1:])][1]
    return _OLD_RX.sub(put, text), n[0]


def drop_top_key(text, key):
    """(text without the top-level `key`, how): the key's own line deleted when it sits on one line (the previous
    member loses its comma when it was the last) and the rest parses to the same object without it — every other byte
    stays; otherwise indent-2 JSON with every number's text kept (`_without_keys`). (text, None) when there is no such
    key."""
    obj = json.loads(text)
    if not isinstance(obj, dict) or key not in obj:
        return text, None
    want = {k: v for k, v in obj.items() if k != key}
    lines = text.splitlines(keepends=True)
    hits = [i for i, ln in enumerate(lines) if re.match(r'^\s*"%s"\s*:\s*[^{\[]*?,?\s*$' % re.escape(key), ln)]
    if len(hits) == 1:
        i = hits[0]
        out = lines[:i] + lines[i + 1:]
        if not lines[i].rstrip().endswith(","):
            j = i - 1
            while j >= 0 and not out[j].strip():
                j -= 1
            if j >= 0 and out[j].rstrip().endswith(","):
                s = out[j].rstrip()
                out[j] = s[:-1] + out[j][len(s):]
        new = "".join(out)
        try:
            if json.loads(new) == want:
                return new, "line"
        except ValueError:
            pass
    return _without_keys(text.encode("utf-8"), (key,)).decode("utf-8"), "rewritten"


def _old_files(top):
    """Every file under the old folder (relative to the checkout), or None without the folder. Refused for a link or
    more than MAX_OLD_FILES files — a human looks."""
    base = os.path.join(top, OLD_DIR)
    if os.path.islink(base):
        raise Refused(f"{OLD_DIR} is a link — nothing is migrated")
    if not os.path.isdir(base):
        return None
    out = []
    for dirpath, dirs, files in os.walk(base):
        for d in dirs + files:
            if os.path.islink(os.path.join(dirpath, d)):
                raise Refused(f"{os.path.relpath(os.path.join(dirpath, d), top)} is a link — nothing is migrated")
        dirs.sort()
        out += [os.path.relpath(os.path.join(dirpath, f), top).replace(os.sep, "/") for f in sorted(files)]
        if len(out) > MAX_OLD_FILES:
            raise Refused(f"{OLD_DIR} holds more than {MAX_OLD_FILES} files — nothing is migrated; a human looks")
    return out


def plan_inherit(top, plugin_root, change, rep, have_harness):
    """C12: the writes that carry the old folder's engine settings into this edition's (via `change`) → the files to
    delete [rel]. Refused (nothing written) when they do not pass the engine's own checks or something of this
    edition's is in the way. `rep["inherit"]` says what was carried."""
    from . import catalog as catalogmod, instructions, procedure, repoconfig       # the engine's own checks
    files = _old_files(top)
    raw = _read_bytes(top, OLD_CONFIG)
    text = raw.decode("utf-8")
    try:
        obj = json.loads(text)
    except ValueError as e:
        raise Refused(f"{OLD_CONFIG} is not valid JSON ({e}) — nothing is migrated") from None
    if not isinstance(obj, dict) or obj.get("format") != 1:
        raise Refused(f"{OLD_CONFIG} is not engine settings (format 1) — nothing is migrated; a human looks at it")
    inh = {"from": OLD_DIR, "renamed": 0, "dropped": [], "procedures": [], "roles": [], "deleted": [], "residue": []}
    text, n = rename_old(text)
    inh["renamed"] += n
    how = None
    for k in DROPPED_KEYS:
        text, h = drop_top_key(text, k)
        if h:
            inh["dropped"].append(k)
            how = how or h
    try:
        repoconfig.RepoConfig.from_text(text, catalog=catalogmod.load())
    except (repoconfig.ConfigError, catalogmod.CatalogError) as e:
        raise Refused(f"{OLD_CONFIG} does not pass the engine's settings check once moved: {e} — nothing is migrated")
    parts = [f"the engine settings of {OLD_CONFIG} (format 1, the development channel's `init write`)"]
    if n:
        parts.append(f"{n} old name(s) renamed (GX_ → GLD_ …)")
    if inh["dropped"]:
        parts.append(", ".join(f"`{k}`" for k in inh["dropped"]) + " taken out" + (" (the file is rewritten as "
                                                                                    "indent-2 JSON)" if how == "rewritten" else ""))
    change(defaults.ENGINE_SETTINGS, text.encode("utf-8"), None if os.path.lexists(os.path.join(top, defaults.ENGINE_SETTINGS))
           else 0o644, top, "replace", " — ".join(parts))
    inh["residue"] += [f"{defaults.ENGINE_SETTINGS}: {m}" for m in OLD_RESIDUE.findall(text)]
    proc_dir = repoconfig.TEMPLATES_DIR
    for rel in files:
        sub = rel[len(OLD_DIR) + 1:]
        if rel in (OLD_CONFIG, OLD_HARNESS):
            continue
        if sub.startswith("procedures/") and sub.count("/") == 1 and sub.endswith((".yaml", ".json")):
            body, k = rename_old(_read_bytes(top, rel).decode("utf-8"))
            try:
                procedure.parse_template(body, stage=defaults.ENGINE_STAGE)
            except procedure.ProcedureError as e:
                raise Refused(f"{rel} does not pass the engine's template check: {e} — nothing is migrated") from None
            dest = f"{proc_dir}/{os.path.basename(sub)}"
            mine = _read_bytes(top, dest)
            if mine is not None and mine != body.encode("utf-8"):
                raise Refused(f"{dest} exists and differs from {rel} — nothing is migrated; a human picks one")
            inh["procedures"].append(dest)
            inh["renamed"] += k
            inh["residue"] += [f"{dest}: {m}" for m in OLD_RESIDUE.findall(body)]
            if mine is None:
                change(dest, body.encode("utf-8"), 0o644, top, "write", f"moved from {rel} (content the same"
                       + (f", {k} old name(s) renamed)" if k else ")"))
        elif sub.startswith("roles/") and sub.count("/") == 1 and sub.endswith(".md"):
            role = os.path.basename(sub)[:-3]
            body, k = rename_old(_read_bytes(top, rel).decode("utf-8"))
            try:
                default = instructions.default_role_file(role)
            except (KeyError, ValueError, OSError):
                default = None
            if body == default:
                inh["roles"].append({"path": rel, "carried": False})
                rep["notes"].append(f"{rel}: the plugin's default once its old names are renamed — not carried (the "
                                    "engine reads the plugin's default)")
                continue
            dest = f"{SELF_DIR}/roles/{os.path.basename(sub)}"
            mine = _read_bytes(top, dest)
            if mine is not None and mine != body.encode("utf-8"):
                raise Refused(f"{dest} exists and differs from {rel} — nothing is migrated; a human picks one")
            inh["roles"].append({"path": rel, "carried": True, "to": dest})
            if mine is None:
                change(dest, body.encode("utf-8"), 0o644, top, "write", f"moved from {rel} — it differs from the "
                       f"plugin's default ({k} old name(s) renamed); a human compares it with the default")
    harness_text = _read_bytes(top, OLD_HARNESS)
    if not have_harness and harness_text is not None:
        h, k = rename_old(harness_text.decode("utf-8"))
        try:
            hj = json.loads(h)
        except ValueError:
            hj = None
        if isinstance(hj, dict):
            hj["version"] = carried_version(hj.get("version"), plugin_root)
            change(defaults.HARNESS_SETTINGS, (json.dumps(hj, ensure_ascii=False, indent=2) + "\n").encode("utf-8"),
                   0o644, top, "write", f"from {OLD_HARNESS} (version {hj['version']} — the next /gld update brings "
                   "the rest and bumps it" + (f", {k} old name(s) renamed)" if k else ")"))
            inh["harness"] = OLD_HARNESS
    inh["deleted"] = list(files)
    for rel in files:
        rep["changes"].append({"path": rel, "action": "delete", "line": "the retired development channel's folder "
                               "(its settings moved above; the backup keeps every file)"})
    if inh["residue"]:
        rep["notes"].append("old names left in the moved files (a human looks): " + ", ".join(inh["residue"][:8])
                            + (" …" if len(inh["residue"]) > 8 else ""))
    rep["inherit"] = inh
    return files


def plan_migration(top, repo, plugin_root, home, environ, gh=None, now=None, labels=True):
    """What `init migrate` does — decided before anything is written (the dry run shows exactly this)."""
    state, cfg, raw = state_of(top, home, repo)
    rep = {"state": state, "repo": repo, "top": top, "dir": SELF_DIR, "settings": defaults.ENGINE_SETTINGS,
           "harness": defaults.HARNESS_SETTINGS, "done": False, "changes": [], "kept": [], "not_carried": [],
           "removed": [], "labels": None, "notes": [], "backup": None, "record": None, "inherit": None}
    if state == "unreadable":
        raise Refused(f"{defaults.ENGINE_SETTINGS} is not a JSON object — nothing is migrated; a human looks at it")
    if state == "conflict":
        raise Refused(f"{defaults.ENGINE_SETTINGS} is in the 0.98.x form and {defaults.HARNESS_SETTINGS} exists, but "
                      "this machine has no record of a migration — nothing is migrated: move one of them away (both "
                      "are in git) and run init migrate again")
    if state == "migrated":
        rec = read_record(home, repo)
        rep["backup"], rep["record"] = rec.get("backup"), rec
        rep["notes"].append(f"moved on {rec.get('at')} (backup {rec.get('backup')}) — next: P2.9 makes the "
                            f"engine settings; `init write` replaces the 0.98.x {defaults.ENGINE_SETTINGS}")
        return rep, None
    inherit = os.path.isfile(os.path.join(top, OLD_CONFIG)) and not os.path.islink(os.path.join(top, OLD_DIR))
    if state == "initialized" and os.path.lexists(os.path.join(top, OLD_DIR)):
        rep["notes"].append(f"{OLD_DIR}/ is left over — no edition reads it any more (its settings are not compared "
                            f"with {defaults.ENGINE_SETTINGS}); delete it once nothing in it is needed")
    if state not in ("legacy", "none") or (state == "none" and not inherit):
        return rep, None
    if state == "legacy":
        rep["version_0987"] = cfg.get("version")
    rep["inherit_from"] = OLD_DIR if inherit else None
    stamp = (now or datetime.datetime.now(datetime.timezone.utc)).strftime("%Y%m%dT%H%M%SZ")
    rep["backup"] = os.path.join(pathsmod.init_dir(home, repo), BACKUP_PREFIX + stamp)
    writes = []                                                    # (rel or abs path, bytes, mode, root, action)
    deletes = []

    def change(path, data, mode, root, action, line):
        writes.append((path, data, mode, root, action))
        rep["changes"].append({"path": path, "action": action, "line": line})

    if state == "legacy":
        rl = roles(top, plugin_root)
        have = rl["roles"] if not rl["write"] else [r for r in rl["roles"] if r not in rl["write"]]
        harness, dropped_sprint = harness_from(cfg, have, carried_version(cfg.get("version"), plugin_root))
        hist = harness["sprint"]["history"]
        newest = max((h.get("sprint") for h in hist if isinstance(h, dict) and isinstance(h.get("sprint"), int)),
                     default=None)
        cmds = " · ".join(k for k, v in harness["commands"].items() if v) or "none"
        change(defaults.HARNESS_SETTINGS, (json.dumps(harness, ensure_ascii=False, indent=2) + "\n").encode("utf-8"),
               0o644, top, "write", f"version {harness['version']} (the next /gld update brings the rest and bumps it), "
               f"language {harness['language']}, {len(harness['roles'])} role(s), commands {cmds}, "
               f"sprint capacity {harness['sprint']['capacity']}, history {len(hist)} "
               f"entr{'y' if len(hist) == 1 else 'ies'} copied as they are"
               + (f" (the newest #{newest})" if newest is not None else ""))
        legacy_roles = [r for r in cfg.get("roles") or () if isinstance(r, str) and r not in have]
        if legacy_roles:
            rep["notes"].append("0.98.x roles without a role file (not listed in harness.json): " + ", ".join(legacy_roles))
        if not have:
            rep["notes"].append("no role file exists — `init roles` says whether this channel writes them")
        stays = ("the inherited engine settings replace the 0.98.x config.json (the backup keeps it)" if inherit else
                 "it stays in the 0.98.x config.json until P2.9 replaces that file")
        for k in REMOVED:
            if k in cfg:
                off = isinstance(cfg[k], dict) and cfg[k].get("enabled") is False
                rep["removed"].append({"key": k, "value": cfg[k], "why": REMOVED[k]})
                why = ("gates.enabled was false: the commit gate was OFF and is ON from now — turning it off again is "
                       "a person's emergency switch, not a setting" if off else f"{REMOVED[k]}")
                if not inherit:
                    change(defaults.ENGINE_SETTINGS, _without_keys(raw, REMOVED), None, top, "change",
                           f"`{k}` taken out ({why})")
                elif off:
                    rep["notes"].append(why)
        for k, why in NOT_CARRIED.items():
            if k in cfg:
                rep["not_carried"].append({"key": k, "why": stays if inherit and k in ("visual", "engine") else why})
        for k in sorted(set(cfg) - set(CARRIED) - set(NOT_CARRIED) - set(REMOVED)):
            rep["not_carried"].append({"key": k, "why": "no counterpart in harness.json — " + stays})
        for k in dropped_sprint:
            rep["not_carried"].append({"key": f"sprint.{k}", "why": "no counterpart in harness.json"})
    if inherit:
        deletes = plan_inherit(top, plugin_root, change, rep, have_harness=(state == "legacy"))
        if state == "none" and not rep["inherit"].get("harness"):
            rep["notes"].append(f"no {defaults.HARNESS_SETTINGS} is written (no 0.98.x settings, none in {OLD_DIR}/) — "
                                "`/gld init` writes it (the engine reads only its `sprint.board`)")
    with open(os.path.join(plugin_root, PLUGIN_GATE), "rb") as f:
        gate = f.read()
    old_gate = _read_bytes(top, GATE_REL)
    if old_gate != gate:
        change(GATE_REL, gate, None if old_gate is not None else 0o644, top, "update" if old_gate is not None else "write",
               "this plugin's commit gate" + (" (the old copy is backed up)" if old_gate is not None else ""))
    hook = channel.plan_hook(top, plugin_root, channel.SELF, environ)
    for path, text, mode, root in hook["write"]:
        change(path, text.encode("utf-8"), mode, root, "hook", "pre-commit hook / hook manager: the gate "
               f"({channel.gate_path(channel.SELF)})")
    if hook["move"]:
        rep["changes"].append({"path": hook["move"][0], "action": "move", "line": f"→ {hook['move'][1]} (still runs first)"})
    rep["hook"] = {"kind": hook["kind"], "manual": hook["manual"], "move": hook["move"]}
    rep["notes"] += [n for n in hook["notes"] if hook["manual"] or "already runs" in n or "not installed here" in n]
    ign = (_read_bytes(top, GITIGNORE_REL) or b"").decode("utf-8", "replace")
    have_lines = {x.strip() for x in ign.splitlines()}
    add = [x for x in GITIGNORE_LINES if x not in have_lines]
    if add:
        text = ign + ("" if not ign or ign.endswith("\n") else "\n") + "\n".join(add) + "\n"
        change(GITIGNORE_REL, text.encode("utf-8"), None if ign else 0o644, top, "add", ", ".join(add))
    rep["kept"] = [{"path": p, "line": t} for p, t in _kept(top, SELF_DIR)]
    names, problem = _labels(gh, labels)
    want = [defaults.LABEL_PREFIX + n for n in LABELS]
    rep["labels"] = {"exist": names, "missing": None if names is None else [n for n in want if n not in names],
                     "problem": problem}
    files, docs = initconfig.settings_readers(top, environ)          # 1.5.3 C4: read only
    rep["settings_readers"] = {"files": files, "documents": docs}
    readers = initconfig.settings_readers_note(files, docs)
    if readers:
        rep["notes"].append(readers)
    if inherit:
        rep["notes"].append(f"{defaults.ENGINE_SETTINGS} holds the inherited engine settings — P2.9 is not needed "
                            "(`init doctor` says they exist; `init propose --compare` shows how a fresh draft differs)")
    else:
        rep["notes"].append(f"{defaults.ENGINE_SETTINGS} stays the 0.98.x file until P2.9 `init write` replaces it "
                            "with the engine settings — the engine refuses to run an Issue until then")
    rep["settings_sha256"] = _sha(raw or b"")
    return rep, {"writes": writes, "hook": hook, "raw": raw, "deletes": deletes}


def _backup(rep, plan, home):
    """Copy every file the migration changes (and the 0.98.x settings as they were) into the backup folder."""
    folder = rep["backup"]
    root = store._root(pathsmod.EnginePaths(home, rep["repo"], 1))
    fsafe.make_dirs(os.path.join(folder, "files"), root=root)
    entries = []
    paths = ([defaults.ENGINE_SETTINGS] + [w[0] for w in plan["writes"]] + ([plan["hook"]["move"][0]] if plan["hook"]["move"]
             else []) + list(plan.get("deletes") or ()))
    for i, path in enumerate(dict.fromkeys(paths)):
        full = path if os.path.isabs(path) else os.path.join(rep["top"], path)
        try:
            with open(full, "rb") as f:
                data = f.read()
            mode = os.stat(full).st_mode & 0o777
        except FileNotFoundError:
            entries.append({"path": path, "existed": False, "backup": None, "sha256": None, "mode": None})
            continue
        name = f"{i:02d}-" + re.sub(r"[^\w.-]", "_", path.strip("/"))[-120:]
        fsafe.write_bytes(os.path.join(folder, "files", name), data, root=root, mode=0o600)
        entries.append({"path": path, "existed": True, "backup": f"files/{name}", "sha256": _sha(data), "mode": mode})
    manifest = {"format": 1, "repo": rep["repo"], "top": rep["top"], "at": store.now_ts(), "files": entries,
                "undo": "copy each file back from files/ (mode as listed), delete the ones with existed: false; the "
                        "committed state is also in git"}
    fsafe.write_json(os.path.join(folder, "manifest.json"), manifest, root=root)
    return entries


def _restore(rep, entries):
    for e in entries:
        full = e["path"] if os.path.isabs(e["path"]) else os.path.join(rep["top"], e["path"])
        if e["existed"]:
            with open(os.path.join(rep["backup"], e["backup"]), "rb") as f:
                data = f.read()
            os.makedirs(os.path.dirname(full), exist_ok=True)              # a deleted folder (C12) comes back too
            with open(full, "wb") as f:
                f.write(data)
            os.chmod(full, e["mode"])
        elif os.path.lexists(full):
            os.unlink(full)


def _delete(top, rels):
    """C12: delete the old folder's files (the backup holds them), then its folders that are left empty."""
    for rel in rels:
        full = os.path.join(top, rel)
        if os.path.lexists(full):
            os.unlink(full)
    base = os.path.join(top, OLD_DIR)
    if rels and os.path.isdir(base) and not os.path.islink(base):
        for dirpath, _dirs, _files in sorted(os.walk(base, topdown=False), key=lambda t: -len(t[0])):
            if not os.listdir(dirpath):
                os.rmdir(dirpath)


def apply_migration(rep, plan, home):
    if os.path.lexists(os.path.join(rep["top"], defaults.HARNESS_SETTINGS)):
        raise Refused(f"{defaults.HARNESS_SETTINGS} appeared meanwhile — nothing is migrated")
    entries = _backup(rep, plan, home)
    try:
        if plan["hook"]["move"]:
            os.rename(*plan["hook"]["move"])
        for path, data, mode, root, _ in plan["writes"]:
            full = path if os.path.isabs(path) else os.path.join(rep["top"], path)
            if mode is None:
                mode = os.stat(full).st_mode & 0o777
            fsafe.make_dirs(os.path.dirname(full), root=root, mode=0o755)
            fsafe.write_bytes(full, data, root=root, mode=mode)
        _delete(rep["top"], plan.get("deletes") or ())
    except (OSError, fsafe.UnsafePath) as e:
        if plan["hook"]["move"] and os.path.lexists(plan["hook"]["move"][1]) and not os.path.lexists(plan["hook"]["move"][0]):
            os.rename(plan["hook"]["move"][1], plan["hook"]["move"][0])
        _restore(rep, entries)
        raise Refused(f"{e} — what was written is put back from {rep['backup']}") from e
    after = _read_bytes(rep["top"], defaults.ENGINE_SETTINGS)
    rec = {"format": 1, "repo": rep["repo"], "top": rep["top"], "at": store.now_ts(), "backup": rep["backup"],
           "settings_sha256_before": rep["settings_sha256"], "settings_sha256": _sha(after or b""),
           "inherited": rep.get("inherit_from")}
    ep = pathsmod.EnginePaths(home, rep["repo"], 1)
    fsafe.write_json(record_path(home, rep["repo"]), rec, root=store._root(ep))
    rep["done"], rep["record"] = True, rec
    return rep


def migrate(top, repo, plugin_root, home, environ, gh=None, apply=False, now=None, labels=True):
    """`engine.py init migrate`: the report (a dry run unless `apply`). Refused (nothing written) when it cannot.
    `labels` False (1.5.3 N1, `--no-labels`): GitHub is not asked for the labels — the labels line says so."""
    pathsmod.split_repo(repo)
    rep, plan = plan_migration(top, repo, plugin_root, home, environ, gh=gh, now=now, labels=labels)
    if apply and plan is not None:
        apply_migration(rep, plan, home)
    return rep


def format_migrate(rep):
    s = rep["state"]
    old = rep.get("inherit_from")
    if s in ("none", "initialized") and not old:
        return "\n".join([f"no 0.98.x settings in {rep['dir']}/ — nothing to migrate"
                          + (" (this channel's harness is there)" if s == "initialized" else "")]
                         + [f"  note    {n}" for n in rep["notes"]]) + "\n"
    if s == "migrated":
        return "\n".join(["migrated already"] + [f"  {n}" for n in rep["notes"]]) + "\n"
    head = "migrated" if rep["done"] else "the migration would"
    found = (f"0.98.x Guild settings found in {rep['dir']}/ (config.json version {rep.get('version_0987')}, no "
             f"harness.json)" if s == "legacy" else f"no Guild settings in {rep['dir']}/")
    lines = [found + (f", the development channel's engine settings in {old}/" if old else "") + f" — {head}:"]
    lines += [f"  {c['action']:<7} {c['path']} — {c['line']}" for c in rep["changes"]]
    lines += [f"  keep    {k['path']} — {k['line']}" for k in rep["kept"]]
    lab = rep["labels"]
    if lab["exist"] is None:
        lines.append(f"  labels  not read ({lab['problem']}) — init step 7 makes them either way")
    else:
        lines.append(f"  labels  {len(lab['exist'])} {defaults.LABEL_PREFIX} label(s) exist — kept; init step 7 "
                     + (f"creates {', '.join(lab['missing'])} and " if lab["missing"] else "")
                     + "refreshes their color and description (--force)")
    if rep["not_carried"]:
        lines.append("  not carried into harness.json: " + "; ".join(f"{n['key']} ({n['why']})" for n in rep["not_carried"]))
    lines += [f"  note    {n}" for n in rep["notes"]]
    lines.append(f"  backup  {rep['backup']}/ — every file above is copied there first (manifest.json); undo: copy them "
                 f"back and delete {rep['harness']}")
    nxt = (f"next: commit the changed and deleted files (`git add -A {rep['dir']} {old}`), then `init doctor`"
           if old else "next: commit the changed files, then P2.9 (init doctor → propose → answer → check → write)")
    nxt += f" — then /{channel.SELF} update (harness.json keeps the version it came with until then)"
    lines.append(nxt if rep["done"] else "nothing was changed (dry run) — `init migrate --apply` makes the migration")
    return "\n".join(lines) + "\n"


# --- 1.4.2 hwrite: what harnesswrite (a lower layer — engine.py harness) takes from this edition ------------------------

def harness_deps():
    """The edition's parts `engine.py harness` uses (gxengine/harnesswrite.py imports no layer-4 module): the commit
    gate's hook plan and detector, the checkout's top, init's role templates and constants, the plugin version."""
    import types
    return types.SimpleNamespace(
        top_of=channel.top_of, plan_hook=channel.plan_hook, ChannelError=channel.ChannelError,
        self_name=channel.SELF, config_dir=SELF_DIR, detector=channel.DETECTOR, timeout=channel.TIMEOUT_S,
        templates=TEMPLATES, template_text=template_text, frontmatter=_frontmatter, plugin_version=plugin_version,
        gitignore_rel=GITIGNORE_REL, gitignore_lines=GITIGNORE_LINES, sprint_keys=SPRINT_KEYS,
        sprint_defaults=SPRINT_DEFAULTS)


# --- CLI -------------------------------------------------------------------------------------------------------------

ACTIONS = ("roles", "profiles", "migrate")


def run(action, args, environ, out, *, plugin_root, gh=None):
    """`engine.py init roles|profiles|migrate` (cli.py parses: repo, checkout, json; profiles, migrate: apply). Exit 0,
    4 refused.
    `gh` = a github.Gh of the repository (labels are read once by migrate) or None."""
    if action not in ACTIONS:
        raise ValueError(f"unknown init action {action!r}")
    top = channel.top_of(os.path.realpath(args.checkout or os.getcwd()), environ)
    try:
        if top is None:
            raise Refused(f"{args.checkout or os.getcwd()} is not a git checkout")
        if action == "roles":
            rep, text = roles(top, plugin_root), format_roles
        elif action == "profiles":
            rep, text = profiles(top), format_profiles
            if args.apply:
                apply_profiles(top, rep)
        else:
            home = pathsmod.engine_home(environ)
            rep, text = migrate(top, args.repo, plugin_root, home, environ, gh=gh, apply=args.apply,
                                labels=not getattr(args, "no_labels", False)), format_migrate
    except (Refused, channel.ChannelError, store.CorruptFile, store.FormatMismatch, fsafe.UnsafePath, OSError,
            ValueError) as e:
        out.write(f"refused: {e}\n")
        return EXIT_REFUSED
    if args.json and action == "profiles":
        rep = dict(rep, write=[{k: v for k, v in w.items() if k != "text"} for w in rep["write"]])
    out.write(json.dumps(rep, ensure_ascii=False, indent=2) + "\n" if args.json else text(rep))
    return EXIT_OK
