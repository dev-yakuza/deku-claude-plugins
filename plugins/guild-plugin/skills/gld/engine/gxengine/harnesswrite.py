"""harness: the engine writes the protected parts of `/gld init` and `/gld update` (1.4.2 hwrite —
design/guild/24-redesign/v142/harness-write-design.md, commands/engine/harness.md).

Claude Code protects `.claude/` and the git hooks folder: every Write / Edit / mkdir / cp there waits for a person, and
a run nobody answers (`claude -p`, a flow, an unattended `/gld update`) is refused it — no allow rule or hook
pre-approves it (ops/v141-sbxfix-report.md). A program the Bash tool runs is outside that check. So the LLM commands
never write those paths themselves: they call these commands, which write a closed list of paths after checking what
they write. What is written is decided by the command documents and their confirm steps (a person, or the operator
note's "apply"): every writing action is a dry run unless `--apply`, and the dry run shows exactly what `--apply` does.

  version  harness.json `version` → this plugin's version — only when `install --mode update` has nothing left to do
           and nothing held (a partial update keeps the old version, update.md step 2 Config); never downward.
  install  the deterministic central artifacts, their content from this plugin's files only (PARTS): the gate script
           (held when the repository's copy carries a local extension), the skeleton files, the folder's .gitignore,
           the settings.json merge, the pre-commit hook (D.plan_hook), harness.json's missing keys and the
           persona region + central frontmatter keys (checked with `persona_migrate.py --mode check` before and on
           the written text — a file that fails is skipped, never written and rolled back); 1.5.14 U (D2): the
           procedure copies merged from the plugin edition their `version` names (procmerge — a conflict held, nothing
           written) and a plugin role text copy's persona region when it is one the plugin shipped.
  stage    a fresh folder outside the repository (no `.claude` in its path) for `put`.
  put      what the model composed (role files, harness.json, the gate's rule texts, the ledger head, the knowledge
           seed, the readiness report): the stage's `<rel>` → `.claude/<rel>`. Every file must pass the closed list
           (PUT_RULES) and its structure check, else nothing is written.

Everything is planned and checked before the first write; a write that fails puts back what was written before it.
"""

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile

from . import codes, defaults, fsafe, globs, instructions, jsontext, procedure, procmerge, repoconfig
from . import roles as rolesmod

D = None
"""What this module takes from the edition (initharness.harness_deps(): the commit gate's hook plan, the checkout's
top, init's role templates, the plugin version, the edition's name). Bound by `bind` — cli.run passes it, so this module
imports no layer-4 module (1.2.0 S1: no new same-layer edge)."""


def bind(deps):
    global D
    D = deps
    return deps

ACTIONS = ("version", "install", "stage", "put")
MODES = ("init", "update")
PARTS = ("gate", "skeleton", "gitignore", "settings", "hook", "harness-keys", "personas", "procedures", "role-texts")
MODE_PARTS = {"init": ("gate", "skeleton", "gitignore", "settings", "hook"),
              "update": ("gate", "gitignore", "settings", "hook", "harness-keys", "personas", "procedures",
                         "role-texts")}
WRITES = ("write", "update", "merge", "add", "move")
"""Change actions that write; `keep` (as it is), `skip` (n/a — does not hold the version) and `held` (a person decides
first — holds the version) write nothing."""

EXIT_OK = 0
EXIT_REFUSED = 4

GUILD = os.path.dirname(defaults.HARNESS_SETTINGS)              # .claude/guild (= channel.CONFIG_DIR[SELF], tested)
GATE_REL = f"{GUILD}/gates/scripts/gate_precommit.py"            # = initharness.GATE_REL (tested)
RULES_DIR = f"{GUILD}/gates/rules"
LOCAL_DIR = f"{GUILD}/gates/scripts/local"
CENTRAL_RULES = ("secrets.md", "verification.md", "boundaries.md")
SETTINGS_REL = ".claude/settings.json"
HARNESS_REL = defaults.HARNESS_SETTINGS
AGENTS_DIR = ".claude/agents"                                    # = initharness.AGENTS_DIR (tested)
PERSONA_START = defaults.MARKER_PREFIX + "persona:start -->"
PERSONA_END = defaults.MARKER_PREFIX + "persona:end -->"
PERSONA_HABITS = defaults.MARKER_PREFIX + "persona:habits -->"
SKILL = os.path.join("skills", "gld")
SETTINGS_TEMPLATE = os.path.join(SKILL, "templates", "settings.json.tmpl")
PERSONA_MIGRATE = os.path.join(SKILL, "commands", "atoms", "persona_migrate.py")
PERSONA_CHECK_PROBLEM = 3
"""persona_migrate.py's exit code when `--mode check` found a FAIL (its PROBLEM; tested)."""
SKELETON = ((f"{GUILD}/gates/findings.json", b'{ "open": [] }\n'), (f"{GUILD}/overlay/.gitkeep", b""),
            (f"{GUILD}/memory/.gitkeep", b""))
HARNESS_KEYS = ("version", "language", "roles", "commands", "automation", "sprint")
"""harness.json's keys (init.md P2 step 1, H13) — every other key belongs to no file the LLM commands write."""
BIN_COMMANDS = ("test", "lint", "typecheck", "build")
NOT_SIMPLE = re.compile(r"\$\(|`|&&|\|\||[|;&<>\n]")
"""init.md P2 step 1: a `commands.*` value never carries these (stack_sync.py enforces the same list)."""
ANCHOR_KO = "## 프로젝트 특화"
STAGE_MARK = ".gld-harness-stage"
STAGE_PREFIX = "gld-harness-"
MAX_FILE = 1024 * 1024
MAX_STAGE_FILES = 400


class Refused(Exception):
    """Nothing was written."""


# --- small helpers ----------------------------------------------------------------------------------------------------

def _read(top, rel, limit=MAX_FILE * 4):
    """The bytes of `rel` below `top` (links refused), None when there is none."""
    path = rel if os.path.isabs(rel) else os.path.join(top, rel)
    try:
        return fsafe.read_bytes(path, root=top if path.startswith(top + os.sep) else os.path.dirname(path),
                                max_bytes=limit)
    except FileNotFoundError:
        return None


def _plugin_bytes(plugin_root, rel):
    with open(os.path.join(plugin_root, rel), "rb") as f:
        return f.read()


def vkey(v):
    """A version's sort key: major.minor.patch numerically, a pre-release (`-dev.1`) below its release."""
    m = re.match(r"^(\d+)\.(\d+)\.(\d+)(?:-([0-9A-Za-z.-]+))?$", str(v or ""))
    if not m:
        raise Refused(f"{v!r} is not a version (major.minor.patch)")
    pre = m.group(4)
    tail = (1,) if pre is None else (0,) + tuple((0, int(p)) if p.isdigit() else (1, p) for p in pre.split("."))
    return (int(m.group(1)), int(m.group(2)), int(m.group(3))) + tail


def _json_obj(raw, what):
    try:
        obj = jsontext.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, ValueError) as e:
        return None, f"{what} is not JSON ({e.__class__.__name__}) — a person repairs it"
    if not isinstance(obj, dict):
        return None, f"{what} is not a JSON object — a person repairs it"
    return obj, None


def _dump(obj):
    return (jsontext.dumps(obj, ensure_ascii=False, indent=2) + "\n").encode("utf-8")


def _lines(text):
    return [x.rstrip("\r").strip() for x in text.split("\n")]


class Plan:
    """The changes of one call, decided before anything is written."""

    def __init__(self, command, mode, top):
        self.rep = {"command": command, "mode": mode, "top": top, "applied": False, "changes": [], "held": [],
                    "notes": []}
        self.writes = []                                         # (abs path, bytes, mode | None, root)
        self.moves = []                                          # (src, dst)

    def add(self, part, path, action, line, data=None, mode=None, root=None):
        self.rep["changes"].append({"part": part, "path": path, "action": action, "line": line})
        if action == "held":
            self.rep["held"].append(f"{path}: {line}")
        if data is not None:
            full = path if os.path.isabs(path) else os.path.join(self.rep["top"], path)
            self.writes.append((full, data, mode, root or self.rep["top"]))

    def pending(self):
        return [c for c in self.rep["changes"] if c["action"] in WRITES or c["action"] == "held"]

    def apply(self):
        """Write every planned file; on a failure put back what was written before it and refuse."""
        done = []                                                # (abs path, old bytes | None, old mode | None)
        try:
            for src, dst in self.moves:
                os.rename(src, dst)
                done.append(("move", src, dst))
            for full, data, mode, root in self.writes:
                try:
                    with open(full, "rb") as f:
                        old = f.read()
                    old_mode = os.stat(full).st_mode & 0o777
                except FileNotFoundError:
                    old, old_mode = None, None
                fsafe.make_dirs(os.path.dirname(full), root=root, mode=0o755)
                fsafe.write_bytes(full, data, root=root, mode=mode if mode is not None else (old_mode or 0o644))
                done.append(("file", full, old, old_mode))
        except (OSError, fsafe.UnsafePath) as e:
            for d in reversed(done):
                try:
                    if d[0] == "move":
                        os.rename(d[2], d[1])
                    elif d[2] is None:
                        os.unlink(d[1])
                    else:
                        with open(d[1], "wb") as f:
                            f.write(d[2])
                        os.chmod(d[1], d[3])
                except OSError:
                    pass
            raise Refused(f"{e} — every file written before it was put back") from e
        self.rep["applied"] = True


# --- install: the parts ------------------------------------------------------------------------------------------------

def local_extension(top, have, want):
    """What makes the repository's gate script a local extension (update.md step 2 Gate script) — [] = none: `check_*`
    functions the plugin's script lacks while no `scripts/local/*.py` exists, and rule files the central script does
    not read with no local module naming them."""
    out = []
    mine = set(re.findall(r"(?m)^def (check_\w+)", have.decode("utf-8", "replace")))
    theirs = set(re.findall(r"(?m)^def (check_\w+)", want.decode("utf-8", "replace")))
    local_dir = os.path.join(top, LOCAL_DIR)
    modules = []
    if os.path.isdir(local_dir) and not os.path.islink(local_dir):
        for name in sorted(os.listdir(local_dir)):
            if name.endswith(".py"):
                modules.append((_read(top, f"{LOCAL_DIR}/{name}") or b"").decode("utf-8", "replace"))
    extra = sorted(mine - theirs)
    if extra and not modules:
        out.append("inline check(s) the plugin's script lacks: " + ", ".join(extra))
    rules_dir = os.path.join(top, RULES_DIR)
    if os.path.isdir(rules_dir) and not os.path.islink(rules_dir):
        for name in sorted(os.listdir(rules_dir)):
            stem = name[:-3]
            if name.endswith(".md") and name not in CENTRAL_RULES and not any(   # 1.5.13 W2: `api` is not `rapid`
                    globs.names_path(m, stem, dirs=True) or globs.names_path(m, name, dirs=True) for m in modules):
                out.append(f"rules/{name} has no reader in gates/scripts/local/")
    return out


def _gate(plan, top, plugin_root, mode, overwrite):
    want = _plugin_bytes(plugin_root, D.detector)
    have = _read(top, GATE_REL)
    if have == want:
        plan.add("gate", GATE_REL, "keep", "this plugin's commit gate")
        return
    if have is None:
        plan.add("gate", GATE_REL, "write", "this plugin's commit gate", want, 0o644)
        return
    ext = local_extension(top, have, want)
    if ext and not overwrite:
        plan.add("gate", GATE_REL, "held", "local extension — " + "; ".join(ext) + " — move it to "
                 f"{LOCAL_DIR}/<name>.py (update.md step 2), then run again with --overwrite-gate; the rule texts "
                 "secrets.md / verification.md stay as they are too")
        return
    plan.add("gate", GATE_REL, "update", "this plugin's commit gate" + (" (--overwrite-gate: the local extension was "
             "moved, a person said)" if ext else ""), want)


def _skeleton(plan, top):
    for rel, data in SKELETON:
        if os.path.lexists(os.path.join(top, rel)):
            plan.add("skeleton", rel, "keep", "exists — runtime / local state, never written over")
        else:
            plan.add("skeleton", rel, "write", "empty" if not data else data.decode().strip(), data, 0o644)


def _gitignore(plan, top):
    rel = D.gitignore_rel
    ign = (_read(top, rel) or b"").decode("utf-8", "replace")
    have = {x.strip() for x in ign.splitlines()}
    add = [x for x in D.gitignore_lines if x not in have]
    if not add:
        plan.add("gitignore", rel, "keep", "every line init writes is there")
        return
    text = ign + ("" if not ign or ign.endswith("\n") else "\n") + "\n".join(add) + "\n"
    plan.add("gitignore", rel, "add" if ign else "write", ", ".join(add), text.encode("utf-8"), None if ign else 0o644)


def read_harness(top):
    """(raw bytes or None, the object or None, the problem or None) of the repository's harness.json — the one place
    this module reads it (test_scenario_stage4.Settings). H13 keeps the LLM commands' settings out of every run: no run
    imports this module (only cli's `harness` subcommands, which /gld init and /gld update call), and what it reads
    decides only what init / update write — never a step, a hash or a base check."""
    raw = _read(top, HARNESS_REL)
    if raw is None:
        return None, None, f"{HARNESS_REL} is missing"
    obj, problem = _json_obj(raw, HARNESS_REL)
    return raw, obj, problem


def repo_bins(top):
    """init.md P2 step 5: the distinct first words of harness.json's test / lint / typecheck / build steps."""
    _, obj, _ = read_harness(top)
    cmds = obj.get("commands") if isinstance(obj, dict) and isinstance(obj.get("commands"), dict) else {}
    out = []
    for k in BIN_COMMANDS:
        v = cmds.get(k)
        for step in ([v] if isinstance(v, str) else v if isinstance(v, list) else []):
            if isinstance(step, str) and step.split():
                out.append(step.split()[0])
    return list(dict.fromkeys(out))


def merge_settings(cur, tmpl, bins=()):
    """(merged settings, [what was added], problem): permissions allow / ask / deny and hooks unioned (an entry already
    there — a hook by its matcher and command — is not added again); every other key and entry of `cur` kept."""
    out, added = jsontext.loads(jsontext.dumps(cur)), []
    perms = out.setdefault("permissions", {})
    if not isinstance(perms, dict):
        return None, [], "permissions is not an object"
    want = {k: list(v) for k, v in (tmpl.get("permissions") or {}).items()}
    want["allow"] = list(want.get("allow") or []) + [f"Bash({b}:*)" for b in bins]
    for key, entries in want.items():
        have = perms.setdefault(key, [])
        if not isinstance(have, list):
            return None, [], f"permissions.{key} is not a list"
        new = [e for e in dict.fromkeys(entries) if e not in have]
        have += new
        added += [f"{key} {e}" for e in new]
    hooks = out.setdefault("hooks", {})
    if not isinstance(hooks, dict):
        return None, [], "hooks is not an object"
    for event, groups in (tmpl.get("hooks") or {}).items():
        have = hooks.setdefault(event, [])
        if not isinstance(have, list):
            return None, [], f"hooks.{event} is not a list"
        seen = {(g.get("matcher"), h.get("command")) for g in have if isinstance(g, dict)
                for h in (g.get("hooks") or []) if isinstance(h, dict)}
        for g in groups:
            for h in g.get("hooks") or []:
                if (g.get("matcher"), h.get("command")) not in seen:
                    have.append({"matcher": g.get("matcher"), "hooks": [dict(h)]})
                    seen.add((g.get("matcher"), h.get("command")))
                    added.append(f"{event}[{g.get('matcher')}] hook")
    return out, added, None


def _settings(plan, top, plugin_root, mode):
    tmpl = json.loads(_plugin_bytes(plugin_root, SETTINGS_TEMPLATE).decode("utf-8"))
    bins = repo_bins(top) if mode == "init" else []
    raw = _read(top, SETTINGS_REL)
    if raw is None:
        merged, _, _ = merge_settings({}, tmpl, bins)
        plan.add("settings", SETTINGS_REL, "write", "the template (permissions, the two gate hooks)"
                 + (" + " + ", ".join(f"Bash({b}:*)" for b in bins) if bins else ""), _dump(merged), 0o644)
        return
    cur, problem = _json_obj(raw, SETTINGS_REL)
    merged, added = None, []
    if cur is not None:
        merged, added, problem = merge_settings(cur, tmpl, bins)
    if problem:
        plan.add("settings", SETTINGS_REL, "held", f"{problem} — nothing merged (the gate hooks are not wired)")
        return
    if not added:
        plan.add("settings", SETTINGS_REL, "keep", "every template entry is there")
        return
    plan.add("settings", SETTINGS_REL, "merge", "added " + "; ".join(added[:6]) + (" …" if len(added) > 6 else "")
             + " — every existing key and entry kept", _dump(merged))


def _rel_or_abs(top, path):
    return os.path.relpath(path, top) if path.startswith(top + os.sep) else path


def _hook(plan, top, plugin_root, environ):
    """The hook part's lines in `plan`; → channel.plan_hook's plan (setup_checks reads its kind and hook path)."""
    hook = D.plan_hook(top, plugin_root, D.self_name, environ)
    shown = _rel_or_abs(top, hook["hook"])
    for path, text, mode, root in hook["write"]:
        data = text.encode("utf-8")
        old = None
        try:
            with open(path, "rb") as f:
                old = f.read()
        except OSError:
            pass
        rel = _rel_or_abs(top, path)
        if old == data and (mode is None or os.access(path, os.X_OK)):
            plan.add("hook", rel, "keep", f"{hook['kind']}: the gate is wired")
        else:
            plan.add("hook", rel, "write" if old is None else "update",
                     ("the gate shim, executable" if mode else "the registered gate command → this edition's script"),
                     data, mode, root)
    if hook["move"]:
        plan.moves.append(hook["move"])
        plan.add("hook", _rel_or_abs(top, hook["move"][0]), "move", f"→ {_rel_or_abs(top, hook['move'][1])} "
                 "(the hand-written hook still runs first)")
    if hook["manual"]:
        plan.add("hook", shown, "held", " ".join(n for n in hook["notes"] if n) or "the hook needs a person")
    elif not hook["write"]:
        plan.add("hook", shown, "keep", "; ".join(hook["notes"]) or hook["kind"])
    try:
        p = subprocess.run(["git", "config", "--get", "core.hooksPath"], cwd=top, capture_output=True, text=True,
                           timeout=D.timeout, env=dict(environ, GIT_TERMINAL_PROMPT="0"),
                           stdin=subprocess.DEVNULL)
        if p.stdout.strip():
            plan.rep["notes"].append(f"core.hooksPath is {p.stdout.strip()} — the hook above is the one git runs "
                                     f"({hook['kind']})")
    except (OSError, subprocess.TimeoutExpired):
        pass
    return hook


def _harness_keys(plan, top, vrt):
    raw, obj, problem = read_harness(top)
    if raw is None:
        plan.add("harness-keys", HARNESS_REL, "held", "missing — `/gld init` writes it")
        return
    if problem:
        plan.add("harness-keys", HARNESS_REL, "held", problem)
        return
    new = jsontext.loads(jsontext.dumps(obj))
    added = []
    auto = new.setdefault("automation", {})
    sprint = new.setdefault("sprint", {})
    cmds = new.get("commands")
    if not isinstance(auto, dict) or not isinstance(sprint, dict) or not isinstance(cmds, dict):
        plan.add("harness-keys", HARNESS_REL, "held", "automation / sprint / commands is not an object")
        return
    if "evolve_nudge" not in auto:
        auto["evolve_nudge"] = True
        added.append("automation.evolve_nudge")
    for k in D.sprint_keys:
        if k not in sprint:
            sprint[k] = D.sprint_defaults[k]
            added.append(f"sprint.{k}")
    if "vrt" not in cmds:
        if vrt and NOT_SIMPLE.search(vrt):
            raise Refused(f"--vrt {vrt!r} is not one simple command (init.md P2 step 1)")
        if vrt is None:
            plan.add("harness-keys", HARNESS_REL, "held", "commands.vrt is absent — detect it (scan_repo.md Section 2 "
                     "step 3b), confirm, and run again with --vrt CMD, or --no-vrt (declined / nothing found)")
            return
        cmds["vrt"] = vrt or None
        added.append(f"commands.vrt = {json.dumps(cmds['vrt'], ensure_ascii=False)}")
    if not added:
        plan.add("harness-keys", HARNESS_REL, "keep", "every key init writes is there (local values kept)")
        return
    plan.add("harness-keys", HARNESS_REL, "add", ", ".join(added) + " — existing values kept", _dump(new))


# --- personas (update step 2: Role persona frontmatter + Role personas) -----------------------------------------------

def _check_text(plugin_root, text, anchor, phase):
    """The FAIL lines of `persona_migrate.py --mode check` on `text` (written to a private temporary file). Run as a
    script, the way update step 2 rule 3b and step 4 run it: only contracts loads a module by path (target-design §1),
    and a script run as __main__ leaves no __pycache__ beside the plugin's file (persona_migrate C26)."""
    fd, tmp = tempfile.mkstemp(suffix=".md")
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="") as f:
            f.write(text)
        try:
            p = subprocess.run([sys.executable, "-I", "-B", os.path.join(plugin_root, PERSONA_MIGRATE), "--mode",
                                "check", "--file", tmp, "--anchor", anchor, "--phase", phase],
                               capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=60)
        except (OSError, subprocess.SubprocessError):
            return ["FAIL: the persona check could not run"]
        if p.returncode not in (0, PERSONA_CHECK_PROBLEM):
            return ["FAIL: the persona check could not read the file"]
        lines = [x[len(tmp) + 2:] for x in p.stdout.splitlines() if x.startswith(tmp + ": ")]
        fails = [x for x in lines if x.startswith("FAIL")]
        if p.returncode and not fails:
            return ["FAIL: the persona check failed without a FAIL line"]
        return fails
    finally:
        os.unlink(tmp)


def _fence(lines):
    """Index of the closing frontmatter `---`, None when the file has no closed frontmatter."""
    if not lines or lines[0].rstrip("\r") != "---":
        return None
    for i in range(1, len(lines)):
        if lines[i].rstrip("\r") == "---":
            return i
    return None


def refresh_frontmatter(text, template, keys):
    """(new text, [changed key lines], problem): each of `keys` set to the template's line — a missing key is added
    before the closing fence; every other line kept byte for byte."""
    lines, tl = text.split("\n"), template.split("\n")
    close, tclose = _fence(lines), _fence(tl)
    if close is None:
        return text, [], "broken fence (pre-existing) — no closed `---` frontmatter; a person repairs it"
    want = {}
    for k in keys:
        hit = [x for x in tl[1:tclose] if re.match(rf"^{k}:", x)]
        if hit:
            want[k] = hit[0]
    changed = []
    for k, line in want.items():
        at = [i for i in range(1, close) if re.match(rf"^{k}:", lines[i])]
        eol = "\r" if lines[0].endswith("\r") else ""
        if at:
            if lines[at[0]].rstrip("\r") != line:
                changed.append(f"{k}: {lines[at[0]].rstrip(chr(13))[len(k) + 1:].strip()[:50]} → "
                               f"{line[len(k) + 1:].strip()[:50]}")
                lines[at[0]] = line + eol
        else:
            lines.insert(close, line + eol)
            close += 1
            changed.append(f"{k}: added")
    new = "\n".join(lines)
    nclose = _fence(new.split("\n"))
    if nclose is None or nclose < close:
        return text, [], "the frontmatter would break — nothing written"
    return new, changed, None


def replace_region(text, template):
    """The text with the region between the persona markers replaced by the template's (the marker lines and
    everything outside them kept byte for byte)."""
    lines, tl = text.split("\n"), template.split("\n")
    s = [i for i, x in enumerate(lines) if x.strip() == PERSONA_START]
    e = [i for i, x in enumerate(lines) if x.strip() == PERSONA_END]
    ts = [i for i, x in enumerate(tl) if x.strip() == PERSONA_START]
    te = [i for i, x in enumerate(tl) if x.strip() == PERSONA_END]
    if len(s) != 1 or len(e) != 1 or len(ts) != 1 or len(te) != 1 or not s[0] < e[0] or not ts[0] < te[0]:
        return None
    eol = "\r" if lines[s[0]].endswith("\r") else ""
    body = [x.rstrip("\r") + eol for x in tl[ts[0] + 1:te[0]]]
    return "\n".join(lines[:s[0] + 1] + body + lines[e[0]:])


def _below_end(text):
    """The lines from the persona end marker down (what update promises not to touch)."""
    lines = text.split("\n")
    return lines[[x.strip() for x in lines].index(PERSONA_END):]


def _dirty_agents(top, environ):
    p = subprocess.run(["git", "status", "--porcelain", "--", AGENTS_DIR + "/"], cwd=top, capture_output=True,
                       text=True, timeout=D.timeout, env=dict(environ, GIT_TERMINAL_PROMPT="0"),
                       stdin=subprocess.DEVNULL)
    if p.returncode != 0:
        raise Refused(f"git status failed: {p.stderr.strip()[:200]}")
    out = set()
    for line in p.stdout.splitlines():
        path = line[3:].split(" -> ")[-1].strip().strip('"')
        out.add(path)
    return out


def _personas(plan, top, plugin_root, environ):
    _, obj, problem = read_harness(top)
    if problem:
        plan.add("personas", AGENTS_DIR, "held", problem)
        return
    lang = obj.get("language") or "en"
    ko = lang == "ko"
    roles = [r for r in obj.get("roles") or [] if isinstance(r, str) and re.match(r"^[a-z][a-z0-9-]*$", r)]
    dirty = _dirty_agents(top, environ)
    if not ko:
        plan.rep["notes"].append(f"region refresh: n/a, config.language is {lang} (name refreshed, description and "
                                 "the region are this repository's translation)")
    for role in roles:
        rel = f"{AGENTS_DIR}/{role}.md"
        tpath = os.path.join(plugin_root, D.templates, role + ".md")
        if not os.path.isfile(tpath):
            plan.add("personas", rel, "skip", "local-only (no central template)")
            continue
        raw = _read(top, rel)
        if raw is None:
            plan.add("personas", rel, "skip", "no role file (harness.json names it)")
            continue
        if rel in dirty:
            plan.add("personas", rel, "skip", "pre-run dirty — commit or stash it, then run again")
            continue
        text = raw.decode("utf-8")
        template = D.template_text(plugin_root, role)
        new, changed, problem = refresh_frontmatter(text, template, ("name", "description") if ko else ("name",))
        if problem:
            plan.add("personas", rel, "skip", problem)
            continue
        ls = _lines(new)
        n_start, n_end = ls.count(PERSONA_START), ls.count(PERSONA_END)
        skipped, refreshed = None, False                          # the region's skip reason (a counter, n/a)
        if ko and n_start == 0 and n_end == 0:
            skipped = ("hired (local body, no central region)" if PERSONA_HABITS in ls
                       else f"migration pending — `/{D.self_name} update --migrate-personas`")
        elif ko and (n_start != 1 or n_end != 1):
            skipped = f"marker anomaly (start x{n_start}, end x{n_end}) — a person repairs the pair"
        elif ko:
            fails = _check_text(plugin_root, new, ANCHOR_KO, "pre-write")
            replaced = None if fails else replace_region(new, template)
            after = [] if fails else (_check_text(plugin_root, replaced, ANCHOR_KO, "post-write") if replaced is not None
                                      else ["FAIL: the template has no marker pair"])
            if fails:
                skipped = "; ".join(f[6:] for f in fails)[:300] + " — a person repairs it (update.md rule 3b)"
            elif after or _below_end(replaced) != _below_end(new):
                skipped = ("the replacement would break the file (" + ("; ".join(a[6:] for a in after)
                           or "below the end marker changed") + ") — the region is not written")
            else:
                refreshed, new = replaced != new, replaced
        data = new.encode("utf-8")
        if data == raw:
            plan.add("personas", rel, "skip" if skipped else "keep",
                     skipped or "central keys and region as the template")
            continue
        line = changed + (["region refreshed"] if refreshed else []) + ([f"region skipped: {skipped}"] if skipped else [])
        plan.add("personas", rel, "update", "; ".join(line), data)


# --- procedures / role-texts (update step 2: Procedure copies — 1.5.14 U, D2) ----------------------------------------

PROC_DIR = repoconfig.TEMPLATES_DIR
PROC_STAGE = 3
"""The view and the check `init write` uses for the copies (convert_config.stage3_templates, check_stage3_template)."""
ENGINE_SETTINGS_REL = defaults.ENGINE_SETTINGS


def _engine_settings(top):
    """(RepoConfig, None) of the working tree's engine settings, or (None, why)."""
    try:
        raw = _read(top, ENGINE_SETTINGS_REL)
    except fsafe.UnsafePath as e:
        return None, f"{ENGINE_SETTINGS_REL} is not read ({e})"
    if raw is None:
        return None, f"no {ENGINE_SETTINGS_REL} — `init write` (init.md P2.9) writes the copies with it"
    try:
        return repoconfig.RepoConfig.from_text(raw.decode("utf-8")), None
    except (UnicodeDecodeError, repoconfig.ConfigError) as e:
        return None, f"{ENGINE_SETTINGS_REL} does not load ({str(e)[:200]})"


def _template_problems(tpl, cfg):
    names = sorted(cfg.command_names())
    globs_ = {k: list(cfg.path_globs(k) or ()) for k in codes.TEMPLATE_PATH_KINDS}
    return list(procedure.template_problems(instructions.load_start_procedure(stage=PROC_STAGE), tpl, 1, names, globs_,
                                            stage=PROC_STAGE))


def _procedures(plan, top):
    """Each procedure copy: merged from the plugin edition its `version` names into the plugin's current one
    (procmerge.merge) — `update` when the merge changes it, `keep` when there is nothing to bring, `held` on a conflict
    or a merged copy the engine's check refuses (nothing written: a person merges by hand and sets `version`), `skip`
    (reported only, never holds) when there is no base to merge from."""
    part = "procedures"
    folder = os.path.join(top, PROC_DIR)
    if os.path.islink(folder) or not os.path.isdir(folder):
        plan.add(part, PROC_DIR, "skip", "no procedure copies (init.md P2.9 writes them)")
        return
    files = sorted(f for f in os.listdir(folder) if os.path.splitext(f)[1] in (".yaml", ".json"))
    if not files:
        plan.add(part, PROC_DIR, "skip", "no procedure copies (init.md P2.9 writes them)")
        return
    cfg, why = _engine_settings(top)
    if cfg is None:
        for f in files:
            plan.add(part, f"{PROC_DIR}/{f}", "skip", f"{why} — not merged, reported only")
        return
    names = cfg.command_names()
    for f in files:
        rel = f"{PROC_DIR}/{f}"
        stem, ext = os.path.splitext(f)
        if ext == ".json" and f"{stem}.yaml" in files:
            plan.add(part, rel, "skip", f"the engine reads {stem}.yaml, not this file — not merged, reported only")
            continue
        try:
            raw = _read(top, rel)
            if raw is None:
                raise FileNotFoundError(rel)
            mine = jsontext.loads(raw.decode("utf-8"))
        except (OSError, fsafe.UnsafePath, UnicodeDecodeError, ValueError) as e:
            plan.add(part, rel, "skip", f"not read as JSON ({e.__class__.__name__}) — reported only")
            continue
        try:
            current, editions = instructions.template_editions(stem)
        except KeyError:
            plan.add(part, rel, "skip", "no plugin template of this name (the repository's own) — kept")
            continue
        have = mine.get(procmerge.VERSION) if isinstance(mine, dict) else None
        if not isinstance(have, str) or have not in editions:
            plan.add(part, rel, "skip", f"`version` {have!r} is no edition the plugin shipped ("
                     + ", ".join(sorted(editions)) + ") — no base to merge from, reported only (`contracts check` "
                     "lists how it differs)")
            continue
        base = procmerge.runnable(editions[have], names)
        theirs = procmerge.runnable(editions[current], names)
        if have == current:
            plan.add(part, rel, "keep", f"template {stem} {have} — the plugin's current edition (the repository's own "
                     "changes kept as they are)")
            continue
        own = _template_problems(mine, cfg)
        if own:
            plan.add(part, rel, "skip", "the copy already fails the engine's check (" + "; ".join(own)[:300]
                     + ") — not merged, reported only")
            continue
        m = procmerge.merge(base, mine, theirs)
        if m["conflicts"]:
            plan.add(part, rel, "held", f"template {stem} {have} → {current}: {len(m['conflicts'])} conflict(s) — "
                     + "; ".join(m["conflicts"])[:600] + " — nothing written: a person merges them by hand and sets "
                     f"\"version\": \"{current}\"")
            continue
        bad = _template_problems(m["result"], cfg)
        if bad:
            plan.add(part, rel, "held", f"template {stem} {have} → {current}: the merged copy fails the engine's check ("
                     + "; ".join(bad)[:400] + ") — nothing written: a person merges it by hand")
            continue
        data = (jsontext.dumps(m["result"], indent=2, ensure_ascii=False) + "\n").encode("utf-8")
        plan.add(part, rel, "update", f"template {stem} {have} → {current}: " + "; ".join(m["changes"])[:600]
                 + " — the copy's own changes kept", data)


def _role_texts(plan, top):
    """Each plugin role text copy (`.claude/guild/roles/<role>.md` of leader / auditor / requirements-engineer, the
    text `init write` copies): its persona region refreshed to the plugin's — only when the region is one the plugin
    shipped (instructions.role_region_digests); everything outside the markers (a profile head too) kept, the copy's
    line ends kept. A changed region, no markers, or a profile naming another text file is `skip` (reported only)."""
    part = "role-texts"
    for role in instructions.PLUGIN_ROLES:
        rel = rolesmod.plugin(role, defaults.ENGINE_STAGE).instructions
        try:
            raw = _read(top, rel)
        except fsafe.UnsafePath as e:
            plan.add(part, rel, "skip", f"not read ({e})")
            continue
        if raw is None:
            continue                                              # the engine reads the plugin's own text
        try:
            text = raw.decode("utf-8")
        except UnicodeDecodeError:
            plan.add(part, rel, "skip", "not UTF-8 text — reported only")
            continue
        if text.startswith(rolesmod.HEAD):
            try:
                other = rolesmod.split(text, rel)[0].get("instructions")
            except rolesmod.ProfileError as e:
                plan.add(part, rel, "skip", f"a profile head that does not parse ({str(e)[:160]}) — reported only")
                continue
            if other not in (None, rel):
                plan.add(part, rel, "skip", f"the profile names another text file ({str(other)[:120]}) — that text is "
                         "the repository's, reported only")
                continue
        plugin_text = instructions.default_role_file(role)
        mine, theirs = (procmerge.region(t, PERSONA_START, PERSONA_END) for t in (text, plugin_text))
        if mine is None or theirs is None:
            plan.add(part, rel, "skip", "no single persona marker pair — the repository's own text, reported only")
            continue
        if mine[1].replace("\r\n", "\n") == theirs[1].replace("\r\n", "\n"):
            plan.add(part, rel, "keep", "the persona region is the plugin's (the text outside it is the repository's)")
            continue
        if procmerge.text_digest(mine[1]) not in instructions.role_region_digests(role):
            plan.add(part, rel, "skip", "the persona region was changed here (it is no edition the plugin shipped) — "
                     "kept, reported only: a person brings the plugin's region in by hand")
            continue
        new = procmerge.with_region(text, plugin_text, PERSONA_START, PERSONA_END)
        plan.add(part, rel, "update", "persona region refreshed to the plugin's (the text outside it kept)",
                 new.encode("utf-8"))


# --- the actions -------------------------------------------------------------------------------------------------------

def plan_install(top, plugin_root, environ, mode, only=None, overwrite_gate=False, vrt=None):
    if mode not in MODES:
        raise Refused(f"--mode is init or update, not {mode!r}")
    if not os.path.isfile(os.path.join(top, HARNESS_REL)) and mode == "update":
        raise Refused(f"{HARNESS_REL} is missing — run /{D.self_name} init first")
    parts = [p for p in MODE_PARTS[mode] if not only or p in only]
    for p in only or ():
        if p not in MODE_PARTS[mode]:
            raise Refused(f"part {p!r} is not one of --mode {mode}'s: {', '.join(MODE_PARTS[mode])}")
    plan = Plan("install", mode, top)
    for part in parts:
        if part == "gate":
            _gate(plan, top, plugin_root, mode, overwrite_gate)
        elif part == "skeleton":
            _skeleton(plan, top)
        elif part == "gitignore":
            _gitignore(plan, top)
        elif part == "settings":
            _settings(plan, top, plugin_root, mode)
        elif part == "hook":
            _hook(plan, top, plugin_root, environ)
        elif part == "harness-keys":
            _harness_keys(plan, top, vrt)
        elif part == "personas":
            _personas(plan, top, plugin_root, environ)
        elif part == "procedures":
            _procedures(plan, top)
        elif part == "role-texts":
            _role_texts(plan, top)
    return plan


def plan_version(top, plugin_root, environ):
    plan = Plan("version", "update", top)
    raw, obj, problem = read_harness(top)
    if raw is None:
        raise Refused(f"{HARNESS_REL} is missing — run /{D.self_name} init first")
    if problem:
        raise Refused(problem)
    cur, want = obj.get("version"), D.plugin_version(plugin_root)
    plan.rep.update(old=cur, new=want)
    if cur == want:
        plan.add("version", HARNESS_REL, "keep", f"version {want} — the plugin's already")
        return plan
    if vkey(cur) > vkey(want):
        raise Refused(f"harness.json is at {cur}, the plugin at {want} — never downward")
    left = plan_install(top, plugin_root, environ, "update", vrt=None).pending()
    if left:
        raise Refused("a partial update keeps the version — `harness install --mode update` still has: "
                      + "; ".join(f"{c['action']} {c['path']}" for c in left[:8]))
    text = raw.decode("utf-8")
    rx = re.compile(r'("version"\s*:\s*)"' + re.escape(str(cur)) + '"')
    if len(rx.findall(text)) == 1:
        new = rx.sub(lambda m: m.group(1) + json.dumps(want), text).encode("utf-8")
        check, _ = _json_obj(new, HARNESS_REL)
        if check is None or dict(check, version=cur) != obj:
            new = _dump(dict(obj, version=want))
    else:
        new = _dump(dict(obj, version=want))
    plan.add("version", HARNESS_REL, "update", f"version {cur} → {want}", new)
    return plan


def _notice(cid, status, detail="", fix=""):
    return {"id": cid, "status": status, "detail": detail, "fix": fix}


MANAGER_INSTALL = {"lefthook": "lefthook install", "pre-commit": "pre-commit install",
                   "husky": "npm install (husky's prepare script installs the hook)"}
"""1.5.14 N11: the command that puts a hook manager's own hook in a clone (`setup_checks`; others: `<name> install`)."""

_HOOK_SAID = {"write": "missing", "update": "outdated (not this plugin's shim, or not executable)",
              "move": "a hand-written hook, not the gate (`/gld update` moves it to pre-commit.local, where it still "
                      "runs first)"}


def setup_checks(top, plugin_root, environ):
    """1.5.14 N11: what this checkout's Guild setup lacks, said — never installed (`engine.py preflight --checkout`,
    read at `/gld status` and before a dev / flow / resume). In preflight's check shape; a notice is `warn`, never a
    fail (nothing here stops a run: the engine commits with its own hooksPath, the gate is the person's commits'):
      hook             the commit gate as `harness install --mode update --only hook` would leave it (the same plan,
                       not applied): held → a hook manager without the gate's command (a person registers it, init
                       step 2b); a manager that registers the gate but has no hook in this clone (its install never
                       ran — a fresh clone) → that manager's install command (MANAGER_INSTALL; `/gld update` leaves a
                       manager's hook to it); anything to write → missing (a fresh clone has no `.git/hooks/`, which
                       is untracked), outdated, or a hand-written hook in its place → `/gld update`, the path that
                       reinstalls it (update.md step 1 · harness install --only hook).
      harness-version  harness.json `version` against this plugin's (vkey): below → `/gld update` adopts the rest;
                       above → this machine's plugin is older than the one that last updated the repository, so a newer
                       one exists — update the plugin (Claude Code `/plugin` → marketplace update). No network call:
                       only what the checkout and the installed plugin say.
    No harness.json → one `harness` notice (`/gld init`), nothing else asked. Anything unreadable is a notice too —
    never a traceback (a harness.json that is a link or not a file, git that times out)."""
    try:
        raw, obj, problem = read_harness(top)
    except (fsafe.UnsafePath, OSError, ValueError) as e:
        return [_notice("harness", "warn", f"{HARNESS_REL} cannot be read: {e}"[:300],
                        f"put a regular {HARNESS_REL} back (git checkout), then /{D.self_name} update --check")]
    if raw is None:
        return [_notice("harness", "warn", f"{HARNESS_REL} is missing — Guild is not set up in this checkout",
                        f"/{D.self_name} init")]
    update = f"/{D.self_name} update"
    out = []
    try:
        plan = Plan("install", "update", top)
        hook = _hook(plan, top, plugin_root, environ)
        changes = plan.rep["changes"]
        held = [c for c in changes if c["action"] == "held"]
        writes = [c for c in changes if c["action"] in WRITES]
        redirected = any(n.startswith("core.hooksPath is") for n in plan.rep["notes"])
        kind = hook["kind"]
        if held:
            out.append(_notice("hook", "warn", f"the commit gate is not wired: {held[0]['line']}",
                               f"{update} (the hook manager's registration needs a person — init step 2b)"))
        elif kind not in ("absent", "guild", "none") and not os.path.lexists(hook["hook"]):
            out.append(_notice("hook", "warn", f"{kind} registers the commit gate but is not installed in this clone "
                                               f"(no {_rel_or_abs(top, hook['hook'])}) — nothing runs at commit",
                               f"{MANAGER_INSTALL.get(kind, kind + ' install')} — the hook manager's own install "
                               f"(`{update}` leaves its hook to it)"))
        elif writes:
            said = "; ".join(f"{c['path']}: {_HOOK_SAID.get(c['action'], 'names an old gate path')}"
                             if c["path"] == _rel_or_abs(top, hook["hook"]) or c["action"] == "move"
                             else f"{c['path']}: the registered gate command names an old gate path"
                             for c in writes)
            why = (" — core.hooksPath sends git to that folder" if redirected else
                   " — `.git/hooks/` is not tracked, so a fresh clone has none" if any(
                       c["action"] == "write" for c in writes) else "")
            out.append(_notice("hook", "warn", f"the commit gate's git hook is not in place here ({said}){why}; only "
                                               f"the early-warning layer runs",
                               f"{update} — it reinstalls the hook (engine.py harness install --mode update --only hook "
                               f"--apply); nothing is installed by itself"))
        else:
            out.append(_notice("hook", "ok"))
    except (Refused, D.ChannelError, fsafe.UnsafePath, OSError, ValueError, subprocess.TimeoutExpired) as e:
        out.append(_notice("hook", "warn", f"cannot tell whether the commit gate is wired: {e}"[:300],
                           f"{update} --check"))
    if problem:
        out.append(_notice("harness-version", "warn", problem[:300], update))
        return out
    try:
        cur, want = obj.get("version"), D.plugin_version(plugin_root)
        have, plug = vkey(cur), vkey(want)
    except (Refused, OSError, ValueError, KeyError) as e:
        out.append(_notice("harness-version", "warn", f"the versions cannot be compared: {e}"[:300], f"{update} --check"))
        return out
    if have < plug:
        out.append(_notice("harness-version", "warn", f"this checkout's harness is {cur}, the installed plugin {want}",
                           f"{update} (`{update} --check` shows what it brings)"))
    elif have > plug:
        out.append(_notice("harness-version", "warn", f"this checkout's harness is {cur}, newer than the installed "
                                                      f"plugin {want} — a newer plugin updated this repository",
                           "update the plugin: Claude Code `/plugin` → marketplace update, then start the session "
                           "again"))
    else:
        out.append(_notice("harness-version", "ok", f"{cur}"))
    return out


def make_stage(top):
    base = "/tmp" if os.path.isdir("/tmp") else tempfile.gettempdir()
    stage = tempfile.mkdtemp(prefix=STAGE_PREFIX, dir=base)
    real = os.path.realpath(stage)
    if ".claude" in real.split(os.sep) or real.startswith(top + os.sep):
        shutil.rmtree(stage)
        raise Refused(f"{stage} would be under .claude or the repository")
    with open(os.path.join(stage, STAGE_MARK), "w", encoding="utf-8") as f:
        f.write(top + "\n")
    return {"command": "stage", "stage": stage, "repo": top,
            "layout": {"agents/<role>.md": f"{AGENTS_DIR}/<role>.md", "guild/<path>": f"{GUILD}/<path>"}}


def _stage_files(stage, top):
    real = os.path.realpath(stage)
    if not os.path.isdir(real):
        raise Refused(f"{stage} is not a folder")
    if real == top or real.startswith(top + os.sep) or ".claude" in real.split(os.sep):
        raise Refused(f"{stage}: a stage lies outside the repository and has no .claude in its path")
    try:
        with open(os.path.join(real, STAGE_MARK), encoding="utf-8") as f:
            owner = f.read().strip()
    except OSError:
        raise Refused(f"{stage} was not made by `harness stage` (no {STAGE_MARK})") from None
    if owner != top:
        raise Refused(f"{stage} was made for {owner}, not {top}")
    out = []
    for d, dirs, files in os.walk(real):
        for x in dirs:
            if os.path.islink(os.path.join(d, x)):
                raise Refused(f"{os.path.join(d, x)}: a link in the stage")
        for x in sorted(files):
            full = os.path.join(d, x)
            rel = os.path.relpath(full, real).replace(os.sep, "/")
            if rel == STAGE_MARK:
                continue
            if os.path.islink(full) or not os.path.isfile(full):
                raise Refused(f"{rel}: not a plain file")
            if os.path.getsize(full) > MAX_FILE:
                raise Refused(f"{rel}: larger than {MAX_FILE} bytes")
            with open(full, "rb") as f:
                out.append((rel, f.read()))
            if len(out) > MAX_STAGE_FILES:
                raise Refused(f"more than {MAX_STAGE_FILES} files in the stage")
    return sorted(out)


def _agent_problems(text, template, mode, current):
    """Why a staged role file may not be written, or None."""
    if "{{" in text:
        return "a `{{…}}` placeholder is left"
    ls = _lines(text)
    for m in (PERSONA_START, PERSONA_END, PERSONA_HABITS):
        if ls.count(m) != 1:
            return f"{m} appears {ls.count(m)} time(s), not once"
    if mode == "update":
        cut = text.split("\n")
        at = [x.strip() for x in cut].index(PERSONA_END)
        cur = current.split("\n")
        cat = [x.strip() for x in cur].index(PERSONA_END) if PERSONA_END in \
            [x.strip() for x in cur] else None
        if cat is None or cut[:at + 1] != cur[:cat + 1]:
            return "update writes a role file's local part only — everything down to the persona:end line must stay"
        return None
    fm, tfm = D.frontmatter(text), D.frontmatter(template)
    if not fm:
        return "no frontmatter (`---` block) at the top"
    if fm.get("name") != tfm.get("name"):
        return f"frontmatter name {fm.get('name')!r} is not the template's {tfm.get('name')!r}"
    raw = text.split("\n")
    close = _fence(raw)
    s, e, h = (ls.index(m) for m in (PERSONA_START, PERSONA_END, PERSONA_HABITS))
    h1 = [i for i, x in enumerate(raw) if x.startswith("# ")]
    if not (s < e < h):
        return "the persona markers are out of order (start, end, habits)"
    if close is None or len(h1) != 1 or not close < h1[0] < s:
        return "the persona start marker must sit below the frontmatter and the one H1"
    return None


def _harness_problems(text, plugin_root):
    try:
        obj = json.loads(text)
    except ValueError as e:
        return f"not JSON ({e})"
    if not isinstance(obj, dict):
        return "not a JSON object"
    extra = sorted(set(obj) - set(HARNESS_KEYS))
    if extra:
        return f"keys {extra} are not harness.json's (H13 — the engine's settings are config.json, init P2.9)"
    for k in ("version", "language", "roles", "commands"):
        if k not in obj:
            return f"{k} is missing"
    if obj["version"] != D.plugin_version(plugin_root):
        return f"version {obj['version']!r} is not this plugin's {D.plugin_version(plugin_root)}"
    if not isinstance(obj["commands"], dict):
        return "commands is not an object"
    for k, v in obj["commands"].items():
        for step in ([v] if isinstance(v, str) else v if isinstance(v, list) else []):
            if not isinstance(step, str) or NOT_SIMPLE.search(step):
                return f"commands.{k} {step!r} is not one simple command (init.md P2 step 1)"
    return None


CONFIG_REL = "guild/config.json"                                  # the stage's name of defaults.ENGINE_SETTINGS
CONFIG_PUT_KEYS = ("pr_title", "source")
"""1.5.7 D (H1): the engine settings' keys `put` may change — the ones no protection reads. `pr_title` only shapes the
PR title (init.md P2.9: "a title rule protects nothing"; the PR step never fails over its title) and `source` is
provenance. Every other key stays as committed: what runs (`commands`, `toolchain_prepare`, `worktree_prepare`,
`run_env`, `cache_env`, `run_timeout_min`), what is checked or protected (`path_rules`, `irreversible_levels`,
`secret_paths`, `quarantine`, `not_checked_locally`, `outside_checks` — `init propose --compare` keeps each a `stricter`
row), what the sandbox lets out (`registry_hosts`, `sandbox_exceptions`), what the engine writes outside
(`followups_dry_run`) and what is allowed (`features`, `allowed_models`, `allowed_efforts`, the triage meeting's cap
`triage_meeting_max_usd`, `format`) — `init write` or
a person's own edit and merge (tests/test_harnesswrite.py PutHumanKeys holds the split)."""
PROFILE_PUT_KEYS = ("model", "session_budget_usd", "instructions")
"""1.5.7 D (H1): a role profile's head keys `put` may change = initharness.LOCAL_PROFILE_KEYS (the repository's — evolve
tunes them, `init profiles` keeps them); class, tools, writes and judgment stay the plugin profile's."""


def _profile_problems(role, text, mode, exists):
    """Why a staged `.claude/guild/roles/<role>.md` may not be written, or None (1.5.7 D, H1)."""
    plugin = rolesmod.plugin_profiles().get(role)
    if plugin is None:
        return "no plugin profile for this role — a hired role is evolve's"
    if mode == "init" and exists:
        return "the profile exists — init never writes over one (`init profiles`)"
    if "{{" in text:
        return "a `{{…}}` placeholder is left"
    where = rolesmod.repo_path(role)
    if not text.startswith(rolesmod.HEAD):
        if plugin.instructions != where:
            return (f"not a profile (no `---json` head) — only {where} itself is a role text, when the plugin profile "
                    "points there")
        return None if text.strip() else "an empty role text"
    try:
        rolesmod.parse(text, where, rolesmod.REPO, role)
    except rolesmod.ProfileError as e:
        return f"does not parse ({e})"
    head, _ = rolesmod.split(text, where)
    with open(rolesmod._plugin_path(role), encoding="utf-8") as f:
        want, _ = rolesmod.split(f.read(), role)
    keys = (set(head) | set(want)) - set(PROFILE_PUT_KEYS) - {"instructions_default"}   # parse refuses it in a repo's
    changed = sorted(k for k in keys if head.get(k) != want.get(k))
    if changed:
        return f"keys {changed} are the plugin profile's — put changes only {', '.join(PROFILE_PUT_KEYS)} and the text"
    return None


def _config_problems(text, current):
    """Why a staged engine settings file may not be written, or None (1.5.7 D, H1): an existing, valid file whose keys
    off CONFIG_PUT_KEYS stay exactly as committed."""
    if current is None:
        return "no engine settings yet — P2.9 `init write` makes them"
    try:
        new, old = json.loads(text), json.loads(current.decode("utf-8"))
    except ValueError as e:
        return f"not JSON ({e})"
    if not isinstance(new, dict) or not isinstance(old, dict):
        return "not a JSON object"
    changed = sorted(k for k in set(new) | set(old) if k not in CONFIG_PUT_KEYS and new.get(k, KeyError) != old.get(k, KeyError))
    if changed:
        return (f"keys {changed} protect or decide what runs — put changes only {', '.join(CONFIG_PUT_KEYS)} "
                "(`init write`, or a person's own edit)")
    try:
        repoconfig.RepoConfig(new)
    except repoconfig.ConfigError as e:
        return str(e)
    return None


def _put_rule(rel, data, mode, top, plugin_root, staged):
    """(target, None) or (target, why it is refused) — the closed list (PUT_RULES in the design)."""
    if ".." in rel.split("/") or rel.startswith("/") or any(p.startswith(".") for p in rel.split("/")):
        return rel, "not a path the stage maps (agents/<role>.md, guild/<path>)"
    target = ".claude/" + rel
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError:
        return target, "not UTF-8 text"
    current = _read(top, target)
    if current == data:
        return target, None                                       # as it is: kept, never a refusal (idempotent)
    exists = current is not None
    m = re.match(r"^agents/([a-z][a-z0-9-]*)\.md$", rel)
    if m:
        tpath = os.path.join(plugin_root, D.templates, m.group(1) + ".md")
        if not os.path.isfile(tpath):
            return target, "no central template for this role — a hired role is evolve's"
        if mode == "init" and exists:
            return target, "the role file exists — init never writes over one (`init roles` existing)"
        if mode == "update" and not exists:
            return target, "update writes an existing role file only"
        why = _agent_problems(text, D.template_text(plugin_root, m.group(1)), mode,
                              current.decode("utf-8", "replace") if exists else None)
        return target, why
    if rel == "guild/harness.json":
        if mode != "init":
            return target, "update changes harness.json through `harness install` (keys) and `harness version`"
        if exists:
            return target, "harness.json exists — init never writes over it"
        return target, _harness_problems(text, plugin_root)
    if rel in ("guild/gates/rules/secrets.md", "guild/gates/rules/verification.md"):
        if mode == "init" and exists:
            return target, "exists — init never writes over it"
        if mode == "update" and _read(top, GATE_REL) != _plugin_bytes(plugin_root, D.detector):
            return target, ("the gate script is not this plugin's — the declaration stays with the script it "
                            "describes (update.md step 2 Universal gate rules)")
        return target, None
    if rel in ("guild/gates/rules/boundaries.md", "guild/gates/dismissed.md", "guild/evolution-log.md"):
        if mode != "init":
            return target, "local — update never writes it"
        return target, "exists — init never writes over it" if exists else None
    if re.match(r"^guild/knowledge/[\w./-]+\.md$", rel):
        if mode != "init":
            return target, "the knowledge is local — update never writes it"
        if exists:
            return target, "exists — the knowledge is never written over"
        idx = _read(top, f"{GUILD}/knowledge/index.md")
        if idx is not None and staged.get("guild/knowledge/index.md") != idx:
            return target, "the knowledge exists already (index.md) — init seeds it only when there is none"
        return target, None
    m = re.match(r"^guild/roles/([a-z][a-z0-9-]*)\.md$", rel)
    if m:
        return target, _profile_problems(m.group(1), text, mode, exists)
    if rel == CONFIG_REL:
        return target, _config_problems(text, current)
    if rel == "guild/readiness-report.md":
        return target, None if mode == "init" else "update does not write the readiness report (/gld audit does)"
    return target, "not on the closed list of what init / update write (commands/engine/harness.md)"


def plan_put(top, plugin_root, mode, stage):
    if mode not in MODES:
        raise Refused(f"--mode is init or update, not {mode!r}")
    files = _stage_files(stage, top)
    if not files:
        raise Refused(f"{stage} holds no file")
    plan = Plan("put", mode, top)
    staged = dict(files)
    refused = []
    for rel, data in files:
        target, why = _put_rule(rel, data, mode, top, plugin_root, staged)
        if why:
            refused.append(f"{rel} → {target}: {why}")
            plan.add("put", target, "refuse", why)
            continue
        current = _read(top, target)
        if current == data:
            plan.add("put", target, "keep", "as staged already")
        else:
            plan.add("put", target, "write" if current is None else "update", f"from the stage ({len(data)} bytes)",
                     data, 0o644 if current is None else None)
    plan.rep["stage"] = stage
    if refused:
        plan.rep["refused"] = refused
    return plan


# --- the report and the CLI --------------------------------------------------------------------------------------------

def format_report(rep):
    if rep["command"] == "stage":
        return (f"stage {rep['stage']}\n  write agents/<role>.md and guild/<path> there (Write tool) — "
                f"`harness put --stage {rep['stage']}` maps them to .claude/<path>\n")
    state = "applied" if rep["applied"] else "dry run"
    lines = [f"harness {rep['command']} ({rep['mode']}) — {state}:"]
    lines += [f"  {c['action']:<6} {c['path']} — {c['line']}" for c in rep["changes"]]
    lines += [f"  note   {n}" for n in rep["notes"]]
    if rep.get("refused"):
        lines.append(f"refused: {len(rep['refused'])} staged file(s) are not written — nothing was written")
    elif rep["applied"]:
        n = sum(1 for c in rep["changes"] if c["action"] in WRITES)
        lines.append(f"{n} change(s) written" + (f"; held {len(rep['held'])} — a person decides them, the version "
                                                  "stays until then" if rep["held"] else ""))
    else:
        n = sum(1 for c in rep["changes"] if c["action"] in WRITES)
        lines.append(f"nothing was changed (dry run) — {n} change(s); `--apply` writes them"
                     + (f"; held {len(rep['held'])}" if rep["held"] else ""))
    return "\n".join(lines) + "\n"


def add_parsers(sub, parser_class):
    """engine.py harness version|install|stage|put (cli registers; the parsing stays here with the command)."""
    h = sub.add_parser("harness", help="1.4.2: the engine writes the protected parts of /gld init and /gld update "
                                       "(.claude/, the git hook) — a dry run unless --apply").add_subparsers(
        dest="action", required=True, parser_class=parser_class)

    def common(x, apply=True):
        x.add_argument("--repo-dir", default=None, metavar="DIR", help="the repository's checkout (default: here)")
        if apply:
            x.add_argument("--apply", action="store_true", help="write it (default: a dry run)")
        x.add_argument("--json", action="store_true", help="the report as JSON")
        return x

    common(h.add_parser("version", allow_abbrev=False, help="harness.json `version` → this plugin's, only when "
                                                           "install --mode update has nothing left"))
    x = common(h.add_parser("install", allow_abbrev=False, help="the central artifacts from this plugin's files"))
    x.add_argument("--mode", required=True, choices=MODES)
    x.add_argument("--only", nargs="+", choices=PARTS, metavar="PART", help=f"only these parts ({', '.join(PARTS)})")
    x.add_argument("--overwrite-gate", action="store_true",
                   help="write the gate script although the repository's copy looks locally extended (a person "
                        "moved the extension to gates/scripts/local/)")
    g = x.add_mutually_exclusive_group()
    g.add_argument("--vrt", metavar="CMD", help="commands.vrt when it is absent (update: the confirmed command)")
    g.add_argument("--no-vrt", action="store_true", help="commands.vrt null when it is absent (declined, none found)")
    common(h.add_parser("stage", allow_abbrev=False, help="a fresh folder outside the repository for put"),
           apply=False)
    x = common(h.add_parser("put", allow_abbrev=False, help="the staged files → .claude/ (the closed list)"))
    x.add_argument("--mode", required=True, choices=MODES)
    x.add_argument("--stage", required=True, metavar="DIR", help="the folder `harness stage` made")
    return h


def run_cli(args, environ, out, plugin_root, deps):
    """Exit 0 (the report; held items are in it), 4 refused (nothing written). `deps` = initharness.harness_deps()."""
    bind(deps)
    where = os.path.realpath(args.repo_dir or os.getcwd())
    top = D.top_of(where, environ)
    try:
        if top is None:
            raise Refused(f"{args.repo_dir or os.getcwd()} is not a git checkout")
        if args.action == "stage":
            rep = make_stage(top)
        else:
            if args.action == "version":
                plan = plan_version(top, plugin_root, environ)
            elif args.action == "install":
                vrt = "" if args.no_vrt else args.vrt
                plan = plan_install(top, plugin_root, environ, args.mode, only=args.only,
                                    overwrite_gate=args.overwrite_gate, vrt=vrt)
            else:
                plan = plan_put(top, plugin_root, args.mode, args.stage)
            rep = plan.rep
            if rep.get("refused"):
                out.write(json.dumps(rep, ensure_ascii=False, indent=2) + "\n" if args.json else format_report(rep))
                return EXIT_REFUSED
            if args.apply:
                plan.apply()
    except (Refused, D.ChannelError, fsafe.UnsafePath, OSError, ValueError) as e:
        out.write(f"refused: {e}\n")
        return EXIT_REFUSED
    out.write(json.dumps(rep, ensure_ascii=False, indent=2) + "\n" if args.json else format_report(rep))
    return EXIT_OK
