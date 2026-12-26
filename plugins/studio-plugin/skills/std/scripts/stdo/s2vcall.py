"""Which commands are script2video calls, and which lock each one needs (m0c-plan §6).

Shared with the guard (M0d-1). A call is accepted only in these forms (`p` = this work tree's s2v path,
`stdo/machine.s2v_path` — `.claude/studio/local/machine.json`, m1-plan §3.1; callers pass it in):
`s2v …`, `node <p>/packages/cli/dist/main.js …`, `yarn --cwd <p> s2v …`, `yarn s2v …` and
`npx s2v …` (cwd = p), `tsx <p>/packages/cli/src/main.ts …`.
A bare `s2v` is accepted by name only: the guard (M0d) must check that it resolves (realpath) to
that path's executable.
"""

import os

TWO_WORD = {"voice", "character", "audio", "takes", "services", "tts-server", "clip"}


def _same(a, b):
    return os.path.realpath(a) == os.path.realpath(b)


def s2v_args(argv, s2v_path, cwd):
    """The arguments after the s2v program, or None when argv is not an s2v call."""
    if not argv:
        return None
    prog = argv[0]
    base = os.path.basename(prog)
    p = s2v_path
    if prog == "s2v":
        return list(argv[1:])
    if base == "node" and len(argv) >= 2 and p and _same(argv[1], os.path.join(p, "packages", "cli", "dist", "main.js")):
        return list(argv[2:])
    if base == "tsx" and len(argv) >= 2 and p and _same(argv[1], os.path.join(p, "packages", "cli", "src", "main.ts")):
        return list(argv[2:])
    if base == "yarn":
        rest = list(argv[1:])
        where = cwd
        if len(rest) >= 2 and rest[0] == "--cwd":
            where = rest[1]
            if not os.path.isabs(where):
                where = os.path.join(cwd, where)
            rest = rest[2:]
        if rest and rest[0] == "s2v" and p and _same(where, p):
            return rest[1:]
        return None
    if base == "npx" and len(argv) >= 2 and argv[1] == "s2v" and p and _same(cwd, p):
        return list(argv[2:])
    return None


# s2v's own option table (script2video packages/cli/src/args.ts OPTIONS): a string option takes the next word as its
# value unless written `--name=value`; s2v's parser has no short options. Mirrored so that a flag before the
# subcommand (`s2v clip --key K pick …`) never takes the subcommand's place (0.2.9 review B1).
STRING_OPTIONS = frozenset([
    "retry", "workers", "output", "fps", "voice", "lang", "style", "script", "candidates", "out", "name",
    "max-memory-gb", "except", "seed", "hash-version", "takes", "key", "only", "min-emotion", "id", "idle", "rhythm",
    "out-dir", "watermark", "scenes", "text", "assets-dir", "width", "height", "selector", "allow-host", "timeout"])
BOOLEAN_OPTIONS = frozenset([
    "no-asr", "recheck", "draft", "no-cache", "frozen-audio", "video", "write", "no-play", "play", "dry-run",
    "reset-derived", "all", "apply", "refresh", "json", "list", "no-open", "no-check", "accept-ltx-license", "cancel",
    "no-commands", "layers-only", "frames"])
# commands whose first positional is a subcommand (args.ts WITH_SUB)
WITH_SUB = {"voice": ("create", "pick", "check", "train", "refs"),
            "character": ("setup", "create", "pick", "build", "review", "approve", "redo", "missing", "import"),
            "clip": ("setup", "build", "review", "pick", "unpick", "redo", "status"),
            "audio": ("prune",), "tts-server": ("start",), "services": ("status",)}


class Parsed(object):
    """An s2v command line as s2v's parser reads it: the command (the first word, always), the positionals after
    it (the subcommand first; `--` ends the options, not the positionals), the option names given (`--name`), the
    options s2v does not know (raw words) and whether an unknown option came before the first positional."""

    def __init__(self, command, positionals, flags, unknown, unknown_first):
        self.command, self.positionals, self.flags = command, positionals, flags
        self.unknown, self.unknown_first = unknown, unknown_first

    def sub(self):
        return self.positionals[0] if self.positionals else None


def parse(args):
    """s2v takes its command as the first word (`--version` aside). Options written before it make s2v refuse the
    call; the guard still reads the first positional as the command (closed side: `s2v --json capture …` is judged
    as capture), with those options counted."""
    args = list(args)
    if not args or args[0] == "--version":
        return Parsed(None, [], set(), [], False)
    lead_flags, lead_unknown = set(), []
    if args[0].startswith("-"):
        pos, lead_flags, lead_unknown, after, _f, ended = _scan(args, stop_at_first=True)
        if not pos:
            return Parsed(None, [], lead_flags, lead_unknown, bool(lead_unknown))
        command, rest = pos[0], (["--"] if ended else []) + after
    else:
        command, rest = args[0], args[1:]
    pos, flags, unknown, _after, first, _e = _scan(rest)
    return Parsed(command, pos, flags | lead_flags, lead_unknown + unknown, first or bool(lead_unknown))


def _scan(rest, stop_at_first=False):
    """(positionals, option names, unknown options, the words after the first positional, whether an unknown option
    came before the first positional, whether `--` came before it)."""
    pos, flags, unknown = [], set(), []
    after = None
    first = False
    i = 0
    ended = False
    while i < len(rest):
        a = rest[i]
        if ended or a == "-" or not a.startswith("-"):
            if after is None:
                after = rest[i + 1:]
            pos.append(a)
            if stop_at_first:
                break
        elif a == "--":
            ended = True
        elif a.startswith("--"):
            name = a[2:].split("=", 1)[0]
            flags.add("--" + name)
            if name in STRING_OPTIONS:
                if "=" not in a:
                    i += 1  # its value, whatever it looks like
            elif name not in BOOLEAN_OPTIONS:
                unknown.append(a)
                first = first or not pos
        else:  # a short option: s2v knows none
            unknown.append(a)
            first = first or not pos
        i += 1
    return pos, flags, unknown, after or [], first, ended


def split(args):
    """(command words, flag names): flags as `--name` (a `--name=value` counts as `--name`); the words are the
    command and, for a two-word command, its first positional (s2v's own reading: option values are skipped and
    positionals after a bare `--` still count)."""
    p = parse(args)
    if p.command is None:
        return (), p.flags
    if p.command in TWO_WORD and p.positionals:
        return (p.command, p.positionals[0]), p.flags
    return (p.command,), p.flags


def lock_kind(args):
    """'tts' | 'gen' | 'actor' for the wrapper the call needs, or None (no lock, or unknown)."""
    cmd, flags = split(args)
    frozen = "--frozen-audio" in flags
    if cmd in (("tts",), ("say",), ("import-recording",), ("audio", "prune")):
        return "tts"
    if cmd and cmd[0] == "voice" and cmd[1:] in (("create",), ("check",), ("refs",), ("train",)):
        return "tts"
    if cmd in (("render",), ("snapshot",)):
        return None if frozen else "tts"
    if cmd and cmd[0] == "clip" and len(cmd) == 2:
        # 0.2.9: a model download and a build use the machine's generation lock; pick, unpick and redo take s2v's
        # own clips.lock; status, review and a dry run take none
        if cmd[1] == "setup" or (cmd[1] == "build" and "--dry-run" not in flags):
            return "gen"
        return None
    if cmd and cmd[0] == "character" and len(cmd) == 2:
        sub = cmd[1]
        dry, layers = "--dry-run" in flags, "--layers-only" in flags
        if sub in ("setup", "create"):
            return "gen"
        if sub == "build":
            if dry and layers:
                return None
            if dry:
                return None
            return "actor" if layers else "gen"
        if sub in ("approve", "redo", "pick"):
            return "actor"
        if sub == "review":
            return None if "--no-check" in flags else "actor"
        if sub == "missing":
            return "actor" if "--apply" in flags else None
    return None
