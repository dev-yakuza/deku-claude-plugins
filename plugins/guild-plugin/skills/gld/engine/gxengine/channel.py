"""The Guild edition's values and the commit gate of a repository (single name since the 11-28 distribution decision —
design/guild/24-redesign/readiness/transition/single-name.md).

Until the first promotion two plugins with different names (the stable `/gld`, a development one) shared repositories,
and readiness T1 (R4-14) wrote the active one in CHANNEL_FILE and refused the other one's commands. Now there is one
name: the development tree is `/gld` too (the coordinator runs it with --plugin-dir and its own GLD_ENGINE_HOME), so
nothing is refused any more. What is left:
  - `legacy_notice`: CHANNEL_FILE is only read — a missing file, `gld` or anything else says nothing; the retired
    development channel's name says one line (the repository need not delete the file);
  - `VALUES`: what this edition does to the files the human's Guild organisation lives in (readiness T2 — role files,
    the shared knowledge): both on;
  - the commit gate (init step 6 and `init migrate`): which pre-commit hook or hook manager runs the gate, and the
    shim that points at this edition's gate script.
"""

import os
import subprocess
import sys

from . import fsafe, globs

CHANNEL_FILE = ".claude/guild-channel"
"""The two-channel era's file (committed in the repositories switched at the first promotion, value `gld`)."""
SELF = "gld"
OLD_CHANNEL = "gldx"                                    # old-channel: the retired development channel's name
CONFIG_DIR = {SELF: ".claude/guild"}
OLD_CONFIG_DIR = ".claude/guild-exp"                    # old-channel: its settings folder (a hook may still name it)
GATE_SCRIPT = "gates/scripts/gate_precommit.py"         # under CONFIG_DIR
SHIM = os.path.join("skills", "gld", "gates", "pre-commit.sh")            # this plugin's shim
DETECTOR = os.path.join("skills", "gld", "gates", "gate_precommit.py")    # init step 2's detector
MANAGED_FILES = ("lefthook.yml", ".lefthook.yml", "lefthook.yaml", ".lefthook.yaml", ".husky/pre-commit",
                 ".pre-commit-config.yaml")             # where init step 2b registers the gate
MANUAL_MANAGERS = ("overcommit", "simple-git-hooks")    # init step 2b: the human registers the command there
TIMEOUT_S = 30

# Readiness T2 (R4-3, R4-13 K2): this edition writes role files (`.claude/agents/*.md`, init §2) and the shared
# knowledge (defaults.KNOWLEDGE_DIR). One row since the single name; `value` stays the one place that is asked.
VALUES = {SELF: {"writes_role_files": True, "writes_knowledge": True}}

LEGACY_NOTICE = (f"{CHANNEL_FILE} says {OLD_CHANNEL} — the two-channel setup has ended: /{SELF} reads "
                 f"{CONFIG_DIR[SELF]}/ (run /{SELF} init migrate when {OLD_CONFIG_DIR}/ is still there — it carries "
                 f"its settings over; the file can be deleted)")


def value(name, channel=None):
    """The value `name` of this edition. KeyError for an unknown name (fail-closed)."""
    return VALUES[channel or SELF][name]


def values(channel=None):
    return dict(VALUES[channel or SELF])


class ChannelError(Exception):
    """The commit gate cannot be judged (nothing was written)."""


def _git(top, *args, env=None):
    p = subprocess.run(["git", *args], cwd=top, capture_output=True, text=True, timeout=TIMEOUT_S,
                       env=dict(os.environ if env is None else env, GIT_TERMINAL_PROMPT="0"), stdin=subprocess.DEVNULL)
    return p.returncode, p.stdout.strip()


def top_of(checkout, env=None):
    """The top of the git checkout at `checkout`, or None when it is not one (or not a folder)."""
    if not checkout or not os.path.isdir(checkout):
        return None
    try:
        rc, out = _git(checkout, "rev-parse", "--show-toplevel", env=env)
    except (OSError, subprocess.TimeoutExpired):
        return None
    return os.path.realpath(out) if rc == 0 and out else None


def read_file(top):
    """The stripped text of CHANNEL_FILE at `top` (at most 256 bytes), or None when there is none / it is unreadable."""
    try:
        raw = fsafe.read_bytes(os.path.join(top, CHANNEL_FILE), root=top, max_bytes=256)
    except (FileNotFoundError, fsafe.UnsafePath, OSError, ValueError):
        return None
    return raw.decode("utf-8", "replace").strip()


def legacy_notice(checkout, env=None):
    """One line when the checkout's CHANNEL_FILE names the retired development channel, else None (no file, `gld`,
    any other text, not a git checkout). Never a refusal."""
    top = top_of(checkout, env)
    if top is None:
        return None
    return LEGACY_NOTICE if read_file(top) == OLD_CHANNEL else None


# --- the commit gate --------------------------------------------------------------------------------------------------

def gate_path(channel=SELF):
    return f"{CONFIG_DIR[channel]}/{GATE_SCRIPT}"


OLD_GATE = f"{OLD_CONFIG_DIR}/{GATE_SCRIPT}"
"""The retired development channel's gate script — a hook manager's command that still runs it is pointed here."""


def shim_text(plugin_root, channel=SELF):
    """This plugin's pre-commit shim (it names this edition's gate script)."""
    with open(os.path.join(plugin_root, SHIM), encoding="utf-8") as f:
        text = f.read()
    if gate_path(channel) not in text:
        raise ChannelError(f"the plugin's shim does not name {gate_path(channel)}")
    return text


def _hook_path(top, env=None):
    rc, out = _git(top, "rev-parse", "--path-format=absolute", "--git-path", "hooks/pre-commit", env=env)
    if rc != 0 or not out:
        raise ChannelError("git cannot say where the pre-commit hook lives")
    return out


def detect_manager(plugin_root, hook, top=None):
    """init step 2's detector, run as init runs it: one word (absent · guild · none · a manager name). With no hook
    file, `top`'s committed manager config names the manager (FC M3 — a clone where `lefthook install` never ran)."""
    try:
        p = subprocess.run([sys.executable, "-I", "-B", os.path.join(plugin_root, DETECTOR), "--detect-hook-manager", hook,
                            *(["--checkout", top] if top else [])],
                           capture_output=True, text=True, timeout=TIMEOUT_S, stdin=subprocess.DEVNULL)
    except (OSError, subprocess.TimeoutExpired) as e:
        raise ChannelError(f"the hook detector did not run: {e}") from None
    word = p.stdout.strip()
    if p.returncode != 0 or not word or " " in word:
        raise ChannelError(f"the hook detector gave no answer (exit {p.returncode}): {p.stderr.strip()[:200]}")
    return word


def plan_hook(top, plugin_root, target=SELF, env=None):
    """What putting the commit gate in place does, decided before anything is written:
    {kind, hook, write: [(path, text, mode, root)], move: (src, dst) | None, notes: [..], manual: bool}."""
    hook = _hook_path(top, env)
    word = detect_manager(plugin_root, hook, top)
    plan = {"kind": word, "hook": hook, "write": [], "move": None, "notes": [], "manual": False}
    if word not in ("absent", "guild", "none") and not os.path.lexists(hook):
        plan["notes"].append(f"{word} is configured in this checkout but not installed here (no {hook}) — nothing "
                             f"runs at commit until `{word} install`; no Guild hook is written over it")
    if word in ("absent", "guild", "none"):
        if word == "none":
            local = hook + ".local"
            if os.path.lexists(local):
                plan["manual"] = True
                plan["notes"].append(f"{hook} is a hand-written hook and {local} exists already — nothing moved: put "
                                     f"the gate there by hand (init step 6)")
                return plan
            plan["move"] = (hook, local)
            plan["notes"].append(f"the hand-written hook moves to {local} and still runs first")
        plan["write"].append((hook, shim_text(plugin_root, target), 0o755, os.path.dirname(os.path.dirname(hook))))
        plan["notes"].append(f"pre-commit hook: the gate shim ({gate_path(target)})")
        return plan
    if word in MANUAL_MANAGERS:
        plan["manual"] = True
        plan["notes"].append(f"{word} manages the hook: point its Guild command at "
                             f"`python3 {gate_path(target)} --git-hook` by hand (init step 2b)")
        return plan
    found = False
    for rel in MANAGED_FILES:
        path = os.path.join(top, rel)
        if not os.path.isfile(path) or os.path.islink(path):
            continue
        with open(path, encoding="utf-8") as f:
            text = f.read()
        new, old = globs.names_path(text, gate_path(target), dirs=True), globs.names_path(text, OLD_GATE, dirs=True)
        if new and not old:                      # 1.5.13 W2: the path as a whole, not `….py.disabled`
            found = True
            plan["notes"].append(f"{rel}: already runs the gate")
        elif old:
            found = True
            plan["write"].append((path, globs.replace_path(text, OLD_GATE, gate_path(target), dirs=True), None, top))
            plan["notes"].append(f"{rel}: the registered gate command now runs {gate_path(target)} (commit it)")
    if not found:
        plan["manual"] = True
        plan["notes"].append(f"{word} manages the hook and no Guild gate command is registered in its config — "
                             f"run /{SELF} init (step 2b) or /{SELF} update to register it")
    return plan
