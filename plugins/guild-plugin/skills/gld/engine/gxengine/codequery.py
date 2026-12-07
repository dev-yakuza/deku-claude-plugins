"""gldq — the read-only code query tool of a judge or writer session (1.2.0 R4a, plan-4-5 §3.1).

A judge or writer session has Read and Write only: the pinned CLI has no Grep / Glob tool (defaults.TOOLS), so the
engine searches for it (in:code-search.md, 1.1.12). Direction 3-B ("Grep·Glob·읽기 전용 git") is filled by the code
mode: a session may run exactly `gldq <subcommand> …` through Bash (gates/gate_query.py refuses every other command)
and gets a short answer back. Nothing calls it yet — R4b (profile tools `code-query`, the settings hook) turns it on.
1.2.0 D5 extension: `word_hits(root, rev, names, environ)` — the engine's own lookup for complexity.reach (where the
functions and classes a branch adds are used), the same frame (git env, secrets, `.git`), one `git grep -w -F` at a
revision, no cap. Not a subcommand: a session never runs it.

    gldq grep PATTERN [-i] [-w] [-F|-E] [-l|-c] [-A N] [-B N] [-C N] [PATH...]
                                                    lines that match, `path:line: text` (working tree); -l the files,
                                                    -c `path: count`, -A/-B/-C N lines of context (N ≤ 20); -n, -r
                                                    and -R are taken and change nothing (always numbered, recursive)
    gldq files [GLOB|PATH...]                       tracked and untracked (not ignored) files
    gldq log [-n N] [-r REV] [--stat] [PATH...]     commits, `hash date author subject` (N ≤ 40, default 20);
                                                    --stat adds the files; --oneline changes nothing
    gldq show REV [--stat] [PATH...]                a commit: header, stat, patch (--stat: no patch)
    gldq show REV:PATH [-L A,B]                     a file at a revision, numbered lines A..B
    gldq blame PATH [-L A,B] [-r REV]               who changed lines A..B
    gldq defs NAME [PATH...]                        lines that look like a definition of NAME
    every subcommand: [--skip K] — leave out the first K lines of the answer (paging)
1.2.0 DC3 (replay 5, cm-v: 49 of 134 Bash calls failed, 27 of them `gldq grep -n` and other options gldq did not
take): the options a session reaches for out of habit are taken (OPTIONS) — every one reads, none writes or opens a
file; one gldq does not take is refused with the list of those it does. An -L window wider than the answer is no
error: the answer is capped like any other, its last line names the --skip that shows the rest.

Rules (the same in and out of the sandbox):
  * read only. gldq opens no file for writing and runs only git commands that write nothing (grep, ls-files, log,
    show, cat-file, blame), with GIT_OPTIONAL_LOCKS=0 so git does not refresh the index. Under srt with the worktree
    write-denied every subcommand still answers (tests/test_gate_query.py SrtCanary).
  * at most MAX_LINES lines (the last one says how many more there were and the --skip that shows them); a line
    longer than LINE_WIDTH is cut.
  * a path outside the working tree (after symlinks), under `.git`, under the engine home (records), or matching a
    secret glob (defaults.REPO_SECRET_DEFAULTS ∪ the repository's `secret_paths` ∪ GLDQ_SECRET_PATHS) is refused; a
    secret file is also left out of every search, listing and patch.
  * git's own extension points are switched off: no system / global config, no pager, no fsmonitor, no hooks, no
    external diff, no textconv (blame runs a textconv driver unless told not to).

Root: GLDQ_ROOT (the engine sets it, R4b) or the git top level of the current folder. Exit 0 answer (also "no hit"),
1 git failed, 2 refused or bad arguments (one line on stderr, `gldq: …`).
"""

import fnmatch
import json
import os
import re
import shutil
import subprocess

from . import defaults, paths as pathsmod

SUBCOMMANDS = ("grep", "files", "log", "show", "blame", "defs")
MAX_LINES = 40
"""Lines of one answer, the truncation line included (plan-4-5 R4a: 결과 ≤ 40줄)."""
LINE_WIDTH = 240
LOG_DEFAULT = 20
PATTERN_MAX = 200
TIMEOUT_S = 30
ENV_ROOT = "GLDQ_ROOT"
ENV_SECRETS = "GLDQ_SECRET_PATHS"
REPO_CONFIG_REL = os.path.join(".claude", "guild", "config.json")

_REV = re.compile(r"^[A-Za-z0-9_][A-Za-z0-9_./~^-]{0,99}$")
_NAME = re.compile(r"^[A-Za-z_$][A-Za-z0-9_$]{0,99}$")
_RANGE = re.compile(r"^([1-9][0-9]{0,6}),([1-9][0-9]{0,6})$")
CONTEXT_MAX = 20
"""grep -A / -B / -C: at most this many lines of context (1.2.0 DC3)."""

OPTIONS = {
    "grep": ("-i", "-w", "-F", "-E", "-l", "-c", "-A N", "-B N", "-C N", "-n", "-r", "-R"),
    "files": (),
    "log": ("-n N", "-r REV", "--stat", "--oneline"),
    "show": ("-L A,B", "--stat"),
    "blame": ("-L A,B", "-r REV"),
    "defs": (),
}
"""1.2.0 DC3: the options each subcommand takes (besides --skip K), with the value's name after a space when it takes
one — the one table parse, the refusal message and the code-mode role text (instructions.code_query_section) read. All of them read only: grep's are git grep's own
(-n / -r / -R change nothing), log's and show's --stat add a file list."""
_FLAGS = {"grep": ("-i", "-w", "-F", "-E", "-l", "-c"), "log": ("--stat",), "show": ("--stat",)}
"""Options without a value that change the answer (kept in opts["flags"])."""
_NO_EFFECT = {"grep": ("-n", "-r", "-R"), "log": ("--oneline",)}
"""Options taken and dropped: grep always numbers its lines and searches a folder whole; log is one line a commit."""
_NUM = re.compile(r"^(0|[1-9][0-9]{0,6})$")
_GLOB_CHARS = set("*?[")

DEF_KEYWORDS = ("class", "interface", "enum", "struct", "trait", "mixin", "extension", "typedef", "type", "def",
                "fn", "func", "function", "fun", "sub", "module", "object", "protocol", "record", "union", "const",
                "let", "var", "final", "val")


class QueryError(Exception):
    """A refused query or bad arguments (exit 2)."""


class GitFailed(Exception):
    """git itself failed (exit 1)."""


# --- the frame ------------------------------------------------------------------------

def _git_bin():
    g = shutil.which("git")
    if not g:
        raise GitFailed("git is not on PATH")
    return g


def git_env(environ):
    """The environment of every git call: no GIT_* redirection from outside, no system / global config, no lock."""
    env = {k: v for k, v in environ.items() if not k.startswith("GIT_")}
    env.update(GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull, GIT_OPTIONAL_LOCKS="0",
               GIT_TERMINAL_PROMPT="0", GIT_PAGER="cat", PAGER="cat", LC_ALL="C")
    return env


GIT_FLAGS = ("--no-pager", "-c", "core.fsmonitor=false", "-c", "core.untrackedCache=false",
             "-c", "core.hooksPath=" + os.devnull, "-c", "diff.external=", "-c", "core.pager=cat",
             "-c", "color.ui=false")


def root_of(environ, cwd):
    """The working tree gldq answers about (realpath). Refused: not a git work tree, or under the engine home."""
    raw = environ.get(ENV_ROOT)
    if raw:
        if not os.path.isabs(raw):
            raise QueryError(f"{ENV_ROOT} must be an absolute path")
        root = os.path.realpath(raw)
    else:
        p = subprocess.run([_git_bin(), *GIT_FLAGS, "rev-parse", "--show-toplevel"], cwd=cwd, env=git_env(environ),
                           capture_output=True, text=True, timeout=TIMEOUT_S)
        if p.returncode != 0 or not p.stdout.strip():
            raise QueryError("not inside a git working tree (and no GLDQ_ROOT)")
        root = os.path.realpath(p.stdout.strip())
    if not os.path.isdir(root):
        raise QueryError(f"no such folder: {root}")
    if _under(root, engine_home(environ)) or _under(engine_home(environ), root):
        raise QueryError("the engine home (records) is not a working tree to query")
    return root


def engine_home(environ):
    raw = environ.get(pathsmod.ENV_ENGINE_HOME) or pathsmod.DEFAULT_ENGINE_HOME
    return os.path.realpath(os.path.expanduser(raw))


def _under(p, d):
    return p == d or p.startswith(d.rstrip("/") + "/")


def secret_globs(root, environ):
    """defaults.REPO_SECRET_DEFAULTS ∪ the repository's `secret_paths` ∪ GLDQ_SECRET_PATHS (a JSON list).

    Unlike the session boundary (repoconfig: the listed globs replace the defaults) both are kept: a read tool
    refusing one file too many costs a Read, one too few shows a key."""
    out = list(defaults.REPO_SECRET_DEFAULTS)
    try:
        with open(os.path.join(root, REPO_CONFIG_REL), encoding="utf-8") as f:
            listed = json.load(f).get("secret_paths")
        if isinstance(listed, list):
            out += [g for g in listed if isinstance(g, str) and g]
    except (OSError, ValueError, AttributeError):
        pass
    raw = environ.get(ENV_SECRETS)
    if raw:
        try:
            extra = json.loads(raw)
        except ValueError:
            raise QueryError(f"{ENV_SECRETS} is not a JSON list") from None
        if not isinstance(extra, list) or not all(isinstance(g, str) and g for g in extra):
            raise QueryError(f"{ENV_SECRETS} is not a JSON list of globs")
        out += extra
    return list(dict.fromkeys(out))


def is_secret(rel, globs):
    """True when a repository-relative path, or a folder above it, matches a secret glob. A glob without `/` names a
    file or folder at any depth (as the boundary's `<root>/**/<glob>`); `**/` in front is the same."""
    parts = rel.split("/")
    prefixes = ["/".join(parts[:i]) for i in range(1, len(parts) + 1)]
    for g in globs:
        g = g[3:] if g.startswith("**/") else g
        g = g.rstrip("/")
        if g.endswith("/**"):
            g = g[:-3]
        if "/" not in g:
            if any(fnmatch.fnmatchcase(p, g) for p in parts):
                return True
        elif any(fnmatch.fnmatchcase(p, g) or fnmatch.fnmatchcase(p, "*/" + g) for p in prefixes):
            return True
    return False


def _exclude_specs(globs):
    out = []
    for g in globs:
        g = g[3:] if g.startswith("**/") else g
        out += [f":(top,exclude,glob){g}", f":(top,exclude,glob)**/{g}",
                f":(top,exclude,glob){g}/**", f":(top,exclude,glob)**/{g}/**"]
    return out


class Query:
    def __init__(self, root, environ, cwd=None):
        self.root = root
        here = os.path.realpath(cwd) if cwd else root
        self.base = here if _under(here, root) else root
        self.environ = environ
        self.secrets = secret_globs(root, environ)
        self.home = engine_home(environ)

    # -- paths --

    def rel(self, arg, what="path"):
        """A repository-relative path from an argument, or QueryError. A relative argument is relative to the current
        folder when that is inside the working tree (a session's folder is its root), else to the root."""
        if not isinstance(arg, str) or not arg or "\0" in arg or "\n" in arg:
            raise QueryError(f"bad {what}: {arg!r}")
        if arg.startswith("-"):
            raise QueryError(f"a {what} may not start with '-': {arg!r}")
        if arg.startswith(":"):
            raise QueryError(f"pathspec magic is not accepted: {arg!r}")
        full = os.path.realpath(arg if os.path.isabs(arg) else os.path.join(self.base, arg))
        if _under(full, self.home):
            raise QueryError(f"refused: {arg} is under the engine home (records) — read the session's in/ files "
                             "with the Read tool; gldq answers about the working tree")
        if not _under(full, self.root):
            raise QueryError(f"refused: {arg} is outside the working tree")
        rel = os.path.relpath(full, self.root)
        rel = "" if rel == "." else rel
        if rel and ".git" in rel.split("/"):
            raise QueryError(f"refused: {arg} is inside .git")
        if rel and is_secret(rel, self.secrets):
            raise QueryError(f"refused: {arg} matches a secret path")
        return rel

    def pathspecs(self, rels):
        specs = [f":(top,literal){r}" for r in rels if r] or [":/"]
        return specs + _exclude_specs(self.secrets)

    def visible(self, rel):
        return rel and ".git" not in rel.split("/") and not is_secret(rel, self.secrets)

    # -- git --

    def git(self, *args, ok=(0,), raw=False):
        """stdout lines of a git call (text, replace undecodable bytes); raw → the text itself."""
        try:
            p = subprocess.run([_git_bin(), *GIT_FLAGS, *args], cwd=self.root, env=git_env(self.environ),
                               capture_output=True, timeout=TIMEOUT_S, stdin=subprocess.DEVNULL)
        except subprocess.TimeoutExpired:
            raise GitFailed(f"git {args[0]} took longer than {TIMEOUT_S}s — narrow the query") from None
        if p.returncode not in ok:
            err = p.stderr.decode("utf-8", "replace").strip().splitlines()
            raise GitFailed(f"git {args[0]} failed: {(err[-1] if err else 'exit ' + str(p.returncode))[:300]}")
        text = p.stdout.decode("utf-8", "replace")
        return text if raw else text.splitlines()

    def rev(self, value):
        if not isinstance(value, str) or not _REV.match(value) or "//" in value or value.endswith((".", "/")):
            raise QueryError(f"bad revision: {value!r} (a commit, branch, tag, HEAD~N or A..B)")
        return value

    # -- subcommands (each returns the answer's lines, before the cap) --

    def grep(self, pattern, paths, flags, context=()):
        """`context` = git grep's [-A N, -B N, -C N] (1.2.0 DC3). -l: the files that match; -c: `path: count`."""
        if not pattern or len(pattern) > PATTERN_MAX or "\0" in pattern or "\n" in pattern:
            raise QueryError(f"a pattern of 1..{PATTERN_MAX} characters on one line")
        rels = [self.rel(p) for p in paths]
        out = self.git("grep", "--untracked", "--no-textconv", "-n", "-I", "--null", "--no-color", *flags, *context,
                       "-e", pattern, "--", *self.pathspecs(rels), ok=(0, 1), raw="-l" in flags)
        if "-l" in flags:
            return [f for f in out.split("\0") if self.visible(f)] or ["(no hit)"]
        if "-c" in flags:
            return [f"{p[0]}: {p[1]}" for p in (x.split("\0", 1) for x in out) if len(p) == 2 and self.visible(p[0])] \
                or ["(no hit)"]
        return [h for h in ((x if x == "--" and context else self._hit(x)) for x in out) if h] or ["(no hit)"]

    def _hit(self, line):
        parts = line.split("\0", 2)
        if len(parts) != 3 or not self.visible(parts[0]):
            return None
        return f"{parts[0]}:{parts[1]}: {parts[2]}"

    def files(self, args):
        globs, prefixes = [], []
        for a in args:
            if _GLOB_CHARS & set(a):
                if a.startswith(("-", ":", "/")) or "\0" in a or "\n" in a or ".." in a.split("/"):
                    raise QueryError(f"bad glob: {a!r} (relative to the working tree)")
                globs.append(a)
            else:
                prefixes.append(self.rel(a))
        out = []
        for f in self.git("ls-files", "-z", "-c", "-o", "--exclude-standard", raw=True).split("\0"):
            if not self.visible(f):
                continue
            if prefixes and not any(not p or f == p or f.startswith(p + "/") for p in prefixes):
                continue
            if globs and not any(_glob_match(f, g) for g in globs):
                continue
            out.append(f)
        return sorted(set(out)) or ["(no file)"]

    def log(self, count, rev, paths, stat=False):
        rels = [self.rel(p) for p in paths]
        args = ["log", "--no-color", "--no-decorate", "--date=short", "--format=%h %ad %an %s", f"-n{count}"] \
            + (["--stat"] if stat else [])
        if rev:
            args += ["--end-of-options", self.rev(rev)]
        out = self.git(*args, "--", *self.pathspecs(rels))
        return out or ["(no commit)"]

    def show(self, target, paths, window, stat=False):
        if ":" in target:
            rev, path = target.split(":", 1)
            if paths:
                raise QueryError("show REV:PATH takes no other path")
            if stat:
                raise QueryError("--stat belongs to show REV (a commit), not to show REV:PATH (a file)")
            return self._blob(self.rev(rev), self.rel(path), window)
        if window:
            raise QueryError("-L belongs to show REV:PATH (a commit's answer pages with --skip)")
        rels = [self.rel(p) for p in paths]
        return self.git("show", "--no-color", "--no-ext-diff", "--no-textconv", "--stat", *([] if stat else ["-p"]),
                        "--format=commit %H%nAuthor: %an%nDate:   %ad%n%n    %s%n", "--date=short",
                        "--end-of-options", self.rev(target), "--", *self.pathspecs(rels))

    def _blob(self, rev, rel, window):
        if not rel:
            raise QueryError("show REV:PATH needs a file")
        obj = f"{rev}:{rel}"
        kind = self.git("cat-file", "-t", obj)
        if kind != ["blob"]:
            raise QueryError(f"{obj} is not a file ({' '.join(kind) or 'nothing'})")
        try:
            p = subprocess.run([_git_bin(), *GIT_FLAGS, "cat-file", "blob", obj], cwd=self.root,
                               env=git_env(self.environ), capture_output=True, timeout=TIMEOUT_S,
                               stdin=subprocess.DEVNULL)
        except subprocess.TimeoutExpired:
            raise GitFailed(f"git cat-file took longer than {TIMEOUT_S}s") from None
        if p.returncode != 0:
            raise GitFailed(f"git cat-file failed for {obj}")
        if b"\0" in p.stdout[:8000]:
            return [f"(binary file, {len(p.stdout)} bytes)"]
        lines = p.stdout.decode("utf-8", "replace").splitlines()
        a, b = window or (1, MAX_LINES - 1)
        width = len(str(min(b, len(lines)) or 1))
        return [f"{n:>{width}}: {lines[n - 1]}" for n in range(a, min(b, len(lines)) + 1)] or \
            [f"(the file has {len(lines)} lines)"]

    def blame(self, path, window, rev):
        rel = self.rel(path)
        if not rel:
            raise QueryError("blame needs a file")
        args = ["blame", "--no-progress", "--no-textconv", "--date=short"] + ([f"-L{window[0]},{window[1]}"] if window else [])
        if rev:
            args += [self.rev(rev)]
        return self.git(*args, "--", rel)

    def defs(self, name, paths):
        if not _NAME.match(name or ""):
            raise QueryError(f"bad name: {name!r} (an identifier)")
        n = re.sub(r"([$.])", r"\\\1", name)
        e = "(^|[^A-Za-z0-9_$])"
        end = "([^A-Za-z0-9_$]|$)"
        kw = "|".join(DEF_KEYWORDS)
        pats = [f"{e}({kw})[[:space:]]+([A-Za-z0-9_$.<>,*&?]+[[:space:]]+)*{n}{end}",
                f"^[[:space:]]*([A-Za-z0-9_$.<>,?]+[[:space:]]+)+{n}[[:space:]]*(<[^>]*>)?\\(",
                f"{e}{n}[[:space:]]*[:=][[:space:]]*(async[[:space:]]+)?(function|\\([^)]*\\)[[:space:]]*=>)"]
        rels = [self.rel(p) for p in paths]
        flags = ["-E"]
        for p in pats:
            flags += ["-e", p]
        out = self.git("grep", "--untracked", "--no-textconv", "-n", "-I", "--null", "--no-color", *flags, "--",
                       *self.pathspecs(rels), ok=(0, 1))
        defn = re.compile(r"(^|[^A-Za-z0-9_$])(" + kw + r")\s")
        use = re.compile(r"(^|[^A-Za-z0-9_$])" + re.escape(name) + r"\s*(<[^>]*>)?\(")
        hits = [h for h in (self._hit(x) for x in out) if h]
        return [h for h in hits if defn.search(h.split(": ", 1)[1]) or not _a_call(h.split(": ", 1)[1], use)] \
            or ["(no definition found)"]


def word_hits(root, rev, names, environ):
    """1.2.0 D5 extension (complexity.reach): {name: [(path, line, text)]} — the lines of the tree at `rev` where each
    name stands as a word (`git grep -w -F`, one call for every name; binary files, secret paths and a path under
    `.git` left out, as every gldq answer). Names that are no identifier are refused (QueryError); git failing raises
    GitFailed. No cap: the caller counts."""
    names = list(dict.fromkeys(names))
    if not names:
        return {}
    for n in names:
        if not _NAME.match(n or ""):
            raise QueryError(f"bad name: {n!r} (an identifier)")
    q = Query(os.path.realpath(root), environ)
    rev = q.rev(rev)
    flags = [x for n in names for x in ("-e", n)]
    out = q.git("grep", "--no-textconv", "-n", "-I", "--null", "--no-color", "-w", "-F", *flags, "--end-of-options",
                rev, "--", *q.pathspecs([]), ok=(0, 1))
    words = {n: re.compile(r"(?<![A-Za-z0-9_$])" + re.escape(n) + r"(?![A-Za-z0-9_$])") for n in names}
    got = {n: [] for n in names}
    for x in out:
        parts = x.split("\0", 2)
        if len(parts) != 3 or not parts[0].startswith(rev + ":") or not parts[1].isdigit():
            continue
        path = parts[0][len(rev) + 1:]
        if not q.visible(path):
            continue
        for n, w in words.items():
            if w.search(parts[2]):
                got[n].append((path, int(parts[1]), parts[2]))
    return got


CALL_WORDS = ("return", "await", "yield", "throw", "new", "else", "print", "assert", "not", "and", "or", "in", "is",
              "if", "while", "case", "its", "the", "a", "an", "to", "of")
"""A word before `NAME(` that makes the line a use, not a definition (prose included)."""


def _a_call(text, use):
    """True when `NAME(` on a line without a definition keyword reads as a use: what comes before it ends in an
    operator / bracket / comma, or is a CALL_WORDS word."""
    m = use.search(text)
    if not m:
        return False
    before = text[:m.start() + len(m.group(1))].rstrip()
    if not before or before[-1] in ",(=:+-*/&|!?[{;<>%":
        return True
    return before.rsplit(None, 1)[-1].lower() in CALL_WORDS


def _glob_match(path, g):
    if "/" not in g:
        return fnmatch.fnmatchcase(path.rsplit("/", 1)[-1], g)
    g = g[3:] if g.startswith("**/") else g
    return fnmatch.fnmatchcase(path, g) or fnmatch.fnmatchcase(path, "*/" + g)


# --- the answer -----------------------------------------------------------------------

def cap(lines, skip=0):
    """At most MAX_LINES lines: `skip` lines left out first, long lines cut, and when more remain the last line says
    how many and which --skip shows them."""
    rest = lines[skip:]
    if skip and not rest:
        return [f"(nothing after --skip {skip}: the answer has {len(lines)} lines)"]
    cut = [ln if len(ln) <= LINE_WIDTH else ln[:LINE_WIDTH - 1] + "…" for ln in rest]
    if len(cut) <= MAX_LINES:
        return cut
    shown = MAX_LINES - 1
    return cut[:shown] + [f"… truncated: {len(cut) - shown} more lines not shown ({MAX_LINES}-line limit) — narrow "
                          f"the query or add --skip {skip + shown}"]


# --- arguments ------------------------------------------------------------------------

def _take(argv, i, what):
    if i + 1 >= len(argv):
        raise QueryError(f"{what} needs a value")
    return argv[i + 1]


def _window(v):
    """(A, B). 1.2.0 DC3: a window wider than one answer is taken — the answer is capped (cap) and its last line
    names the --skip of the rest (it was refused: `at most 39 lines at a time`, and the session asked again)."""
    m = _RANGE.match(v)
    if not m or int(m.group(1)) > int(m.group(2)):
        raise QueryError(f"bad -L {v!r} (A,B with 1 ≤ A ≤ B)")
    return int(m.group(1)), int(m.group(2))


def _context(a, v):
    if not _NUM.match(v) or int(v) > CONTEXT_MAX:
        raise QueryError(f"bad {a} {v!r} (0..{CONTEXT_MAX} lines of context)")
    return int(v)


def takes(sub):
    """`sub`'s options as one phrase, for a refusal (1.2.0 DC3)."""
    return f"gldq {sub} takes " + ", ".join(list(OPTIONS[sub]) + ["--skip K"])


def option_names(sub):
    """The option words of `sub` (OPTIONS without the value names)."""
    return {o.split(" ", 1)[0] for o in OPTIONS[sub]}


def parse(argv):
    """(subcommand, options dict, positionals) or QueryError."""
    if not argv or argv[0] in ("-h", "--help", "help"):
        raise QueryError("usage: gldq grep|files|log|show|blame|defs … (read only, ≤ 40 lines; see the module doc)")
    sub, rest = argv[0], list(argv[1:])
    if sub not in SUBCOMMANDS:
        raise QueryError(f"unknown subcommand {sub!r} — one of {', '.join(SUBCOMMANDS)}")
    allowed = option_names(sub) | {"--skip"}
    opts, pos, i, ended = {"skip": 0}, [], 0, False
    while i < len(rest):
        a = rest[i]
        if not ended and a == "--":
            ended = True
        elif not ended and a.startswith("-") and a != "-":
            if a not in allowed:
                raise QueryError(f"gldq {sub}: unknown option {a!r} — {takes(sub)}")
            if a in _NO_EFFECT.get(sub, ()):
                pass
            elif a in _FLAGS.get(sub, ()):
                opts.setdefault("flags", [])
                if a not in opts["flags"]:
                    opts["flags"].append(a)
            elif a in ("-A", "-B", "-C"):
                v = _take(rest, i, a)
                i += 1
                opts.setdefault("context", {})[a] = _context(a, v)
            else:
                v = _take(rest, i, a)
                i += 1
                if a == "--skip":
                    if not _NUM.match(v):
                        raise QueryError(f"bad --skip {v!r}")
                    opts["skip"] = int(v)
                elif a == "-n":
                    if not _NUM.match(v) or not 1 <= int(v) <= MAX_LINES:
                        raise QueryError(f"bad -n {v!r} (1..{MAX_LINES})")
                    opts["count"] = int(v)
                elif a == "-r":
                    opts["rev"] = v
                elif a == "-L":
                    opts["window"] = _window(v)
        else:
            pos.append(a)
        i += 1
    if {"-F", "-E"} <= set(opts.get("flags", [])):
        raise QueryError("-F and -E together")
    if {"-l", "-c"} <= set(opts.get("flags", [])):
        raise QueryError("-l and -c together")
    return sub, opts, pos


def run(argv, environ, cwd):
    """The answer's lines (capped). Raises QueryError / GitFailed."""
    sub, opts, pos = parse(argv)
    q = Query(root_of(environ, cwd), environ, cwd)
    if sub == "grep":
        if not pos:
            raise QueryError("gldq grep PATTERN [PATH...]")
        lines = q.grep(pos[0], pos[1:], opts.get("flags", []),
                       [f"{k}{n}" for k, n in sorted((opts.get("context") or {}).items())])
    elif sub == "files":
        lines = q.files(pos)
    elif sub == "log":
        lines = q.log(opts.get("count", LOG_DEFAULT), opts.get("rev"), pos, "--stat" in opts.get("flags", []))
    elif sub == "show":
        if not pos:
            raise QueryError("gldq show REV [PATH...] | gldq show REV:PATH [-L A,B]")
        lines = q.show(pos[0], pos[1:], opts.get("window"), "--stat" in opts.get("flags", []))
    elif sub == "blame":
        if len(pos) != 1:
            raise QueryError("gldq blame PATH [-L A,B] [-r REV]")
        lines = q.blame(pos[0], opts.get("window"), opts.get("rev"))
    else:
        if not pos:
            raise QueryError("gldq defs NAME [PATH...]")
        lines = q.defs(pos[0], pos[1:])
    return cap(lines, opts["skip"])


def main(argv, environ, cwd, out, err):
    """gldq's exit code: 0 answer, 1 git failed, 2 refused or bad arguments."""
    try:
        lines = run(argv, environ, cwd)
    except QueryError as e:
        err.write(f"gldq: {e}\n")
        return 2
    except (GitFailed, OSError) as e:
        err.write(f"gldq: {e}\n")
        return 1
    out.write("\n".join(lines) + "\n")
    return 0
