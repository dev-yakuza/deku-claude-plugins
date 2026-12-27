"""Recognizers on an argv of Words (m0d1a-plan §6.3-§6.6): s2v call forms, git global options,
per-command cwd options, interpreters and their inline code / script / stdin."""

import os
import re
import unicodedata

from .. import s2vcall
from . import cmdopts, where
from .model import GitInfo, S2vForm

SHELLS = {"sh", "bash", "zsh", "dash", "ksh", "mksh", "yash", "fish", "csh", "tcsh"}  # csh, tcsh: G1 §1.8
CSH = ("csh", "tcsh")  # their -c strings are csh syntax: never parsed
PY_RE = re.compile(r"^(python|pypy)[0-9.]*$")
NODE_RE = re.compile(r"^(node|nodejs)[0-9]*$")
INLINE_FLAGS = {"perl": ("-e", "-E"), "ruby": ("-e",), "php": ("-r",), "lua": ("-e",), "osascript": ("-e",),
                "rscript": ("-e",)}
BIN_DIRS = ("/bin/", "/usr/bin/", "/sbin/", "/usr/sbin/", "/usr/local/bin/", "/opt/homebrew/bin/")
STDIN_TARGETS = ("-", "/dev/stdin", "/dev/fd/0")
S2V_MAIN = os.path.join("packages", "cli", "dist", "main.js")
S2V_SRC = os.path.join("packages", "cli", "src", "main.ts")


def key(text):
    return unicodedata.normalize("NFC", text).casefold() if text is not None else None


def base(text):
    return text.rsplit("/", 1)[-1] if text else text


def vals(words):
    return [w.value for w in words]


# ---- interpreters ----

def interp_family(prog):
    k = key(prog) or ""
    if k in SHELLS:
        return "shell"
    if PY_RE.match(k):
        return "python"
    if NODE_RE.match(k) or k in ("bun", "deno", "tsx", "ts-node"):
        return "node"
    if k in INLINE_FLAGS:
        return "inline"
    return None


def parse_interp(family, prog, args):
    """(mode, value_word_or_text, rest) with mode in inline|script|stdin|module|other."""
    a = list(args)
    k = key(prog)
    i = 0
    if family == "shell":
        inline = stdin = False
        while i < len(a):
            v = a[i].value
            if v is None:
                return "other", None, a[i:]
            if v == "--" or v == "-":
                i += 1
                break
            if v in ("-o", "+o"):
                i += 2
                continue
            if re.match(r"^[-+][A-Za-z]+$", v):
                if "c" in v[1:] and v[0] == "-":
                    inline = True
                if "s" in v[1:] and v[0] == "-":
                    stdin = True
                i += 1
                continue
            break
        rest = a[i:]
        if inline:
            return ("inline", rest[0], rest[1:]) if rest else ("inline", None, [])
        if stdin or not rest:
            return "stdin", None, rest
        return "script", rest[0], rest[1:]
    if family == "python":
        while i < len(a):
            v = a[i].value
            if v is None:
                return "other", None, a[i:]
            if v == "-c":
                return ("inline", a[i + 1], a[i + 2:]) if i + 1 < len(a) else ("inline", None, [])
            if v.startswith("-c") and len(v) > 2:
                from .model import Word
                return "inline", Word.lit(v[2:]), a[i + 1:]
            if v == "-m" or (v.startswith("-m") and len(v) > 2):
                return "module", a[i + 1] if v == "-m" and i + 1 < len(a) else None, a[i + 2:]
            if v in ("-W", "-X", "-Q"):
                i += 2
                continue
            if v in STDIN_TARGETS:
                return "stdin", None, a[i + 1:]
            if v.startswith("-") and v != "-":
                i += 1
                continue
            break
        rest = a[i:]
        if not rest:
            return "stdin", None, []
        if rest[0].value in STDIN_TARGETS:
            return "stdin", None, rest[1:]
        return "script", rest[0], rest[1:]
    if family == "node":
        if k == "deno":
            if a and a[0].value == "eval":
                return ("inline", a[1], a[2:]) if len(a) > 1 else ("inline", None, [])
            if a and a[0].value == "run":
                a = a[1:]
                while a and a[0].value and a[0].value.startswith("-"):
                    a = a[1:]
                return ("script", a[0], a[1:]) if a else ("other", None, [])
            return "other", None, a
        if k == "bun" and a and a[0].value == "run":
            a = a[1:]
        while i < len(a):
            v = a[i].value
            if v is None:
                return "other", None, a[i:]
            if v in ("-e", "--eval", "-p", "--print"):
                return ("inline", a[i + 1], a[i + 2:]) if i + 1 < len(a) else ("inline", None, [])
            for flag in ("--eval=", "--print="):
                if v.startswith(flag):
                    from .model import Word
                    return "inline", Word.lit(v[len(flag):]), a[i + 1:]
            if v in ("-r", "--require", "--import", "--loader", "-C", "--conditions", "--input-type"):
                i += 2
                continue
            if v == "-":
                return "stdin", None, a[i + 1:]
            if v.startswith("-"):
                i += 1
                continue
            break
        rest = a[i:]
        if not rest:
            return "stdin", None, []
        if rest[0].value in STDIN_TARGETS:
            return "stdin", None, rest[1:]
        return "script", rest[0], rest[1:]
    if family == "inline":
        flags = INLINE_FLAGS[k]
        codes = []
        while i < len(a):
            v = a[i].value
            if v in flags and i + 1 < len(a):
                codes.append(a[i + 1])
                i += 2
                continue
            if v and any(v.startswith(f) and len(v) > len(f) for f in flags):
                from .model import Word
                codes.append(Word.lit(v[2:]))
                i += 1
                continue
            if v and v.startswith("-") and v != "-":
                i += 1
                continue
            break
        if codes:
            if any(c.value is None for c in codes):
                return "inline", None, a[i:]
            from .model import Word
            return "inline", Word.lit("\n".join(c.value for c in codes)), a[i:]
        rest = a[i:]
        if k == "osascript" or not rest:
            return ("stdin", None, rest) if not rest else ("script", rest[0], rest[1:])
        return "script", rest[0], rest[1:]
    return "other", None, a


# ---- git ----

GIT_WITH_VALUE = ("-C", "-c", "--git-dir", "--work-tree", "--namespace", "--exec-path", "--config-env",
                  "--super-prefix", "--attr-source", "--list-cmds")


def git_info(words, run_cwd_join):
    """GitInfo from argv words after `git`."""
    g = GitInfo()
    a = list(words)
    i = 0
    while i < len(a):
        v = a[i].value
        if v is None or not v.startswith("-"):
            break
        name, eq, val = v.partition("=")
        nw = None
        if v in GIT_WITH_VALUE:
            nw = a[i + 1] if i + 1 < len(a) else None
            nv = nw.value if nw is not None else None
            i += 2
        elif eq and name in GIT_WITH_VALUE:
            nv = val
            i += 1
            v = name
        else:
            i += 1
            continue
        if v == "-C":
            g.c_dirs.append(None if nw is not None and nw.glob else nv)  # a wildcard folder: unknown (M12)
        elif v == "-c":
            # a key or value the guard cannot read is kept as None (G1 §1.9: refused for a key, judged for a value)
            g.configs.append(cmdopts.config_pair(nw) if nw is not None else (None, None))
        elif v == "--config-env":
            k = (nv or "").partition("=")[0] if nv is not None else None
            g.configs.append((k or None, None))  # the value comes from a variable
        elif v == "--git-dir":
            g.git_dir = nv
        elif v == "--work-tree":
            g.work_tree = nv
    if i < len(a):
        g.sub = a[i].value
        g.sub_dynamic = g.sub is None
        g.args = a[i + 1:]
    return g


# ---- per-command cwd options ----

CWD_OPTS = {"yarn": ("--cwd",), "npm": ("--prefix", "-C"), "pnpm": ("-C", "--dir"), "make": ("-C", "--directory"),
            "gmake": ("-C", "--directory"), "tar": ("-C", "--directory"), "gtar": ("-C", "--directory")}


def cwd_option(prog, words):
    """The directory a command switches to for its own work (literal text, '' when dynamic), or None."""
    opts = CWD_OPTS.get(key(prog))
    if not opts:
        return None
    out = None
    for i, w in enumerate(words):
        v = w.value
        if v is None:
            continue
        for o in opts:
            if v == o and i + 1 < len(words):
                nv = words[i + 1].value
                out = nv if nv is not None and not words[i + 1].glob else ""  # a wildcard folder: unknown (M12)
            elif v.startswith(o + "=") and o.startswith("--"):
                out = v[len(o) + 1:] if not w.glob else ""
            elif o == "-C" and v.startswith("-C") and len(v) > 2 and key(prog) in ("make", "gmake", "tar", "gtar", "pnpm"):
                out = v[2:] if not w.glob else ""
    return out


# ---- s2v ----

# 0.2.9: the JavaScript runners, and the options the guard knows take no value. Any other option is read only in the
# `--opt=value` form: written otherwise (`--diagnostic-dir /tmp`, `-r x`), the script's place cannot be told, and a
# call where a later word could be s2v's main.js is refused rather than guessed (review M1).
JS_RUNNERS = ("node", "bun", "deno")
JS_NO_VALUE = frozenset([
    # node
    "--no-warnings", "--no-deprecation", "--trace-warnings", "--trace-deprecation", "--throw-deprecation",
    "--pending-deprecation", "--trace-uncaught", "--enable-source-maps", "--expose-gc", "--inspect", "--inspect-brk",
    "--inspect-wait", "--preserve-symlinks", "--preserve-symlinks-main", "--experimental-vm-modules",
    "--experimental-strip-types", "--no-experimental-strip-types", "--abort-on-uncaught-exception",
    "--frozen-intrinsics", "--no-addons", "--watch", "--trace-exit", "--trace-sigint",
    # bun
    "--bun", "--smol", "--hot", "--no-install", "--silent",
    # deno (an --allow-* flag alone allows everything of its kind)
    "-A", "--allow-all", "-q", "--quiet", "--no-check", "--unstable", "--no-prompt", "--allow-read", "--allow-write",
    "--allow-env", "--allow-run", "--allow-net", "--allow-ffi", "--allow-sys", "--allow-hrtime", "--no-lock",
    "--no-remote", "--no-npm", "--cached-only", "--reload", "-r"])
JS_NO_VALUE_NOT_DENO = frozenset(["-r"])  # deno's -r is --reload; node's -r takes a module


def js_main_index(b, rest):
    """(index in `rest` of the script node/bun/deno runs, clear): skipping the options the guard knows take no value
    and any `--opt=value`; deno's `run` comes first. clear is False when an option or a word the guard cannot read
    came first (then the index is None). (None, True) when there is no script (inline code, a deno subcommand other
    than run)."""
    i = 0
    seen_run = b != "deno"
    while i < len(rest):
        x = rest[i]
        if x is None:
            return None, False
        if x in ("-e", "--eval", "-p", "--print") or x.startswith(("--eval=", "--print=")):
            return None, True  # inline code, not a script (s2v started from it is not recognized: the records stand)
        if x == "--":
            i += 1
            continue
        if x.startswith("-") and x != "-":
            known = x in JS_NO_VALUE and not (b != "deno" and x in JS_NO_VALUE_NOT_DENO)
            if not (known or (x.startswith("--") and "=" in x)):
                return None, False
            i += 1
            continue
        if not seen_run:
            if x != "run":
                return None, True
            seen_run = True
            i += 1
            continue
        return i, True
    return None, True


# s2v's own names for its main.js: the workspace path (with or without `.js`, as Node resolves it), the workspace
# package's path under node_modules, and its bin link. Matched without an s2v path too.
S2V_MAIN_NAMES = (S2V_MAIN, S2V_MAIN[:-len(".js")], "node_modules/@script2video/cli/dist/main.js",
                  "node_modules/@script2video/cli/dist/main", "node_modules/.bin/s2v")
MAIN_LIKE = ("main", "main.js", "main.mjs", "main.cjs", "s2v")  # a relative name that may be s2v's when cwd is unknown


def _named_main(m):
    return any(m == n or m.endswith("/" + n) for n in S2V_MAIN_NAMES)


def _inside(r, root):
    return r == root or r.startswith(root.rstrip(os.sep) + os.sep)


def _in_checkout(p, s2v_path):
    """`p`, as written or through its links (the existing part of it), lies in the s2v checkout."""
    roots = (os.path.normpath(s2v_path), os.path.realpath(s2v_path))
    return any(_inside(x, r) for x in (p, os.path.realpath(p)) for r in roots)


def repo_root(d):
    """The work tree holding folder `d` (the nearest folder above with a `.git`), or None."""
    if not d:
        return None
    d = os.path.normpath(d)
    while True:
        if os.path.lexists(os.path.join(d, ".git")):
            return d
        up = os.path.dirname(d)
        if up == d:
            return None
        d = up


def s2v_dist(s2v_path):
    return os.path.join(s2v_path, os.path.dirname(S2V_MAIN))


def guarded(p, s2v_path, repo=None):
    """`p` lies in the s2v checkout and is not exempt: a path inside `repo` (the git repository the call runs in) when
    that repository itself lies inside the checkout (a video repository kept there) is exempt, unless it resolves
    into s2v's dist folder (its main.js) (review round 3)."""
    if not _in_checkout(p, s2v_path):
        return False
    if repo and _in_checkout(repo, s2v_path) and not _inside(os.path.realpath(s2v_path), os.path.realpath(repo)):
        r = os.path.realpath(p)
        mine = _inside(r, os.path.realpath(repo)) or _inside(os.path.normpath(p), os.path.normpath(repo))
        if mine and not in_dist(p, s2v_path):
            return False
    return True


def in_dist(p, s2v_path):
    """`p`, as written or through its links, lies in s2v's dist folder (main.js's)."""
    d = s2v_dist(s2v_path)
    return any(_inside(x, r) for x in (os.path.normpath(p), os.path.realpath(p))
               for r in (os.path.normpath(d), os.path.realpath(d)))


def s2v_main_match(m, cwd, s2v_path, js_ext=True, depth=0, repo=None):
    """Whether the script `m` (run by node/bun/deno, or run directly when js_ext is False) is s2v's main.js:
    "yes", "no", or "unknown" (it may be: refused in a Studio repository). Resolved as Node does — the path as given,
    then with `.js` appended, then a folder's package.json `main` or index.js — against the run folder, through
    symlinks, and compared with realpath(<s2v>/packages/cli/dist/main.js). Anything else inside the s2v checkout, a
    path that does not exist yet inside it, and a main-like relative name in an unknown run folder are "unknown".
    With no s2v path, only s2v's own path names count (review round 2, MINOR 2)."""
    if not m:
        return "no"
    if _named_main(m):
        return "yes"
    if not s2v_path:
        return "no"
    try:
        root = os.path.realpath(s2v_path)
        target = os.path.realpath(os.path.join(s2v_path, S2V_MAIN))
        if depth == 0:
            repo = repo_root(cwd)
        if os.path.isabs(m):
            p = os.path.normpath(m)
        elif cwd:
            p = os.path.normpath(os.path.join(cwd, m))
        else:
            return "unknown" if base(m) in MAIN_LIKE else "no"
        tries = [p, p + ".js"] if js_ext and not p.endswith((".js", ".mjs", ".cjs")) else [p]
        for q in tries:
            if os.path.isfile(q):
                r = os.path.realpath(q)
                if r == target:
                    return "yes"
                return "unknown" if guarded(q, s2v_path, repo) else "no"
        if js_ext and os.path.isdir(p):
            r = os.path.realpath(p)
            if guarded(p, s2v_path, repo) or _inside(root, r) or depth > 2:
                return "unknown"
            found = []
            try:
                import json
                with open(os.path.join(p, "package.json"), encoding="utf-8") as f:
                    main = json.load(f).get("main")
                if isinstance(main, str) and main:
                    found.append(s2v_main_match(os.path.join(p, main), None, s2v_path, True, depth + 1, repo))
            except (OSError, ValueError, AttributeError):
                pass
            found.append(s2v_main_match(os.path.join(p, "index.js"), None, s2v_path, True, depth + 1,
                                        repo))
            return "yes" if "yes" in found else "unknown" if "unknown" in found else "no"
        return "unknown" if guarded(p, s2v_path, repo) else "no"  # a dangling link, or not there yet
    except (OSError, ValueError):
        return "unknown"


def _js_s2v_main(b, rest, cwd, s2v_path):
    """Index of s2v's main.js among `rest` for a node/bun/deno call; -1 when the script's place cannot be told and a
    later word could be s2v's main.js; -2 when the script may be s2v's main.js but cannot be told (both refused);
    None otherwise."""
    j, clear = js_main_index(b, rest)
    if not clear:
        return -1 if any(m is not None and s2v_main_match(m, cwd, s2v_path) != "no" for m in rest) else None
    if j is None:
        return None
    hit = s2v_main_match(rest[j], cwd, s2v_path)
    return j if hit == "yes" else -2 if hit == "unknown" else None


def checked_runner(word):
    """The name a program word runs when it is an interpreter whose file the guard checks (0.2.10 review): node and
    the JavaScript runners, python, the shells and git — else None."""
    k = key(base(word)) if word else None
    if not k:
        return None
    if interp_family(k) in ("node", "python", "shell") or k == "git":
        return k
    return None


def _executable(p):
    return os.path.isfile(p) and os.access(p, os.X_OK)


def path_runner_ok(word, cwd, path=None, env=None, alt=True):
    """0.2.10 review: an interpreter named by a path (`./node`, `/tmp/x/python3`, `./bin/sh`) is that interpreter only
    when it is the one the hook's own PATH finds (realpath; `path`: that PATH value, this process's when None) or sits
    in a trusted bin folder — or (round 4, `alt`) a virtual environment's python (_venv_ok) or a node of the hook
    node's own version manager (_vm_node_ok); any other file of that name — a script the agent wrote — is a program
    run by its path (G-OPAQUE). A bare name is the runner (runner_problem judges a PATH the command sets)."""
    if not word or "/" not in word:
        return True
    import shutil
    w = word if os.path.isabs(word) else (os.path.join(cwd, word) if cwd else None)
    if w is None:
        return False
    w = os.path.normpath(w)
    if trusted_bin_dir(w):
        return True
    path = path if path is not None else os.environ.get("PATH", "")
    found = shutil.which(base(word), path=path)
    if found and os.path.realpath(w) == os.path.realpath(found):
        return True
    return bool(alt) and _alt_ok(base(word), w, path, env, lambda x: default_risky(x, cwd, env))


def _trusted_dir(d):
    return trusted_bin_dir(os.path.join(d, "x"))


def _under(p, root):
    return bool(root) and (p == root or p.startswith(root.rstrip("/") + "/"))


def _hook_dirs(hook_path):
    return {os.path.normpath(h) for h in (hook_path or "").split(os.pathsep) if h and os.path.isabs(h)}


_PYTHONS = {}


def _hook_pythons(hook_path):
    """The realpaths of every python3* / python on the hook's PATH (cached per PATH value)."""
    if hook_path not in _PYTHONS:
        out = set()
        for d in _hook_dirs(hook_path):
            try:
                names = os.listdir(d)
            except OSError:
                continue
            for n in names:
                if (n == "python" or n.startswith("python3")) and _executable(os.path.join(d, n)):
                    out.add(os.path.realpath(os.path.join(d, n)))
        _PYTHONS[hook_path] = out
    return _PYTHONS[hook_path]


# the system's own pythons (/usr/bin/python3 runs the Command Line Tools' or Xcode's), python.org's installer
SYSTEM_PYTHON_ROOTS = ("/Library/Developer/CommandLineTools/", "/Applications/Xcode.app/Contents/Developer/",
                       "/Applications/Xcode-beta.app/Contents/Developer/", "/Library/Frameworks/Python.framework/",
                       "/System/Library/Frameworks/Python.framework/")
HOMEBREW_PYTHON_RE = re.compile(r"/(?:opt/homebrew|usr/local)/(?:opt/python(?:@[0-9.]+)?/bin|Cellar/python(?:@[0-9.]+)?)"
                                r"(?:/|$)")


def _python_home_ok(home, name, hook_path, env):
    """round 4 MAJOR G: a virtual environment's `home` (or the folder its python resolves to) is one of the session's
    pythons: a trusted bin folder or one on the hook's PATH, the system's python (the Command Line Tools', Xcode's,
    python.org's), a folder whose python is one the hook's PATH finds (realpath), pyenv's versions while its shims are on the hook's PATH, uv's pythons, or Homebrew's python."""
    if not home or not os.path.isabs(home):
        return False
    home = os.path.normpath(home)
    hook_dirs = _hook_dirs(hook_path)
    if home in hook_dirs or _trusted_dir(home):
        return True
    if any((home + "/").startswith(r) for r in SYSTEM_PYTHON_ROOTS):
        return True
    pys = _hook_pythons(hook_path)
    for n in dict.fromkeys((name, "python3", "python")):
        p = os.path.join(home, n)
        if _executable(p) and os.path.realpath(p) in pys:
            return True
    env = env if env is not None else os.environ
    user = env.get("HOME") or os.path.expanduser("~")
    pyroot = os.path.normpath(env.get("PYENV_ROOT") or os.path.join(user, ".pyenv"))
    if _under(home, os.path.join(pyroot, "versions")) and os.path.join(pyroot, "shims") in hook_dirs:
        return True
    if _under(home, os.path.join(user, ".local", "share", "uv", "python")):
        return True
    return bool(HOMEBREW_PYTHON_RE.match(home)) or bool(HOMEBREW_PYTHON_RE.match(os.path.realpath(home)))


SHELL_BINARIES = {"sh", "bash", "zsh", "dash", "ksh", "mksh", "fish", "csh", "tcsh", "busybox"}
BINARY_MAGIC = (b"\xcf\xfa\xed\xfe", b"\xce\xfa\xed\xfe", b"\xfe\xed\xfa\xcf", b"\xfe\xed\xfa\xce",
                b"\xca\xfe\xba\xbe", b"\xbe\xba\xfe\xca", b"\x7fELF")


def _head(p, n=4):
    try:
        with open(p, "rb") as f:
            return f.read(n)
    except OSError:
        return b""


def _is_binary(p):
    """round 5: a Mach-O or ELF program — not a `#!` script the agent may have written."""
    return _head(p).startswith(BINARY_MAGIC)


PYTHON_NAME_RE = re.compile(r"^python(?:3(?:\.\d+)?)?$")
NODE_NAME_RE = re.compile(r"^node(?:js)?$")
# round 6 MINOR C: programs a python or a node must not be a copy of
OTHER_PROGRAMS = ("/bin/sh", "/bin/bash", "/bin/zsh", "/bin/dash", "/bin/ksh", "/bin/csh", "/bin/tcsh",
                  "/usr/bin/perl", "/usr/bin/env", "/usr/bin/ruby", "/usr/bin/osascript", "/usr/bin/awk")
MARKER_LIMIT = 64 * 1024 * 1024
NODE_MIN_SIZE = 8 * 1024 * 1024


def _same_bytes(a, b):
    import filecmp
    try:
        return os.path.getsize(a) == os.path.getsize(b) and filecmp.cmp(a, b, shallow=False)
    except OSError:
        return False


def _copy_of_other(p):
    return any(os.path.isfile(o) and _same_bytes(p, o) for o in OTHER_PROGRAMS)


def _has_marker(p, markers, limit=MARKER_LIMIT):
    """round 6 MINOR C: one of `markers` in the first `limit` bytes (read in chunks)."""
    try:
        with open(p, "rb") as f:
            tail, n = b"", 0
            while n < limit:
                chunk = f.read(1024 * 1024)
                if not chunk:
                    return False
                if any(m in tail + chunk for m in markers):
                    return True
                tail, n = chunk[-32:], n + len(chunk)
    except OSError:
        return False
    return False


def _python_program(real):
    """round 6 MINOR C: `real` (a realpath) is a python program: named python / python3 / python3.N, Mach-O or ELF,
    not a copy of a shell or another interpreter, and holding the interpreter's symbols (`Py_`) or `libpython`."""
    return bool(PYTHON_NAME_RE.match(os.path.basename(real))) and _is_binary(real) and \
        not _copy_of_other(real) and _has_marker(real, (b"Py_", b"libpython"))


def _node_program(real):
    """round 6 MINOR C: `real` is a node program: named node / nodejs, Mach-O or ELF, of a node's size (not a small
    shell) and not a copy of a shell or another interpreter."""
    try:
        big = os.path.getsize(real) >= NODE_MIN_SIZE
    except OSError:
        return False
    return bool(NODE_NAME_RE.match(os.path.basename(real))) and _is_binary(real) and big and \
        not _copy_of_other(real)


def default_risky(p, cwd=None, env=None):
    """round 5: a folder the agent's own work may fill — the run folder or a temporary folder (outside the home
    folder); walk.missing_risky adds the repositories."""
    def under(x, root):
        return bool(root) and (x == root or x.startswith(root.rstrip("/") + "/"))
    env = env if env is not None else os.environ
    real = os.path.realpath(p)
    if cwd and (under(p, cwd) or under(real, os.path.realpath(cwd))):
        return True
    home = env.get("HOME")
    if home and (under(p, home) or under(real, os.path.realpath(home))):
        return False
    temps = {"/tmp", "/private/tmp", "/var/tmp", "/private/var/tmp", "/var/folders", "/private/var/folders", "/dev/shm"}
    if env.get("TMPDIR"):
        temps.add(os.path.normpath(env["TMPDIR"]))
    return any(under(p, t) or under(real, t) for t in temps)


def _venv_ok(name, d, hook_path, env=None, risky=None):
    """0.2.10 round 3 MINOR F, round 4 MAJOR G, round 5 MINOR-2: `d/name` is a virtual environment's python built from
    one of the session's pythons. `d` is a `bin` folder next to a pyvenv.cfg (a gate, not the proof); the file must be
    a program (not a `#!` script, not a shell) and either resolve (realpath) to a python the hook's PATH finds, or to
    a python outside the repositories, the run folder and the temporary folders (`risky`) in a folder _python_home_ok
    accepts — or, a copy (`--copies`), be the same bytes as `home/name` of an accepted pyvenv.cfg `home`."""
    if interp_family(name) != "python" or os.path.basename(d) != "bin":
        return False
    cfg = os.path.join(os.path.dirname(d), "pyvenv.cfg")
    cand = os.path.join(d, name)
    if not os.path.isfile(cfg) or not _executable(cand):
        return False
    real = os.path.realpath(cand)
    if real in _hook_pythons(hook_path):
        return True
    if os.path.basename(real) in SHELL_BINARIES or not _python_program(real):
        return False
    risky = risky or (lambda x: default_risky(x, None, env))
    if real != os.path.normpath(os.path.abspath(cand)):  # a link (the usual venv)
        return not risky(real) and _python_home_ok(os.path.dirname(real), name, hook_path, env)
    homes = []
    try:
        with open(cfg, encoding="utf-8", errors="replace") as f:
            for line in f.read(65536).splitlines():
                k, sep, v = line.partition("=")
                if sep and k.strip() == "home" and v.strip():
                    homes.append(v.strip())
    except OSError:
        return False
    import filecmp
    for h in homes:
        if not os.path.isabs(h) or risky(h) or not _python_home_ok(h, name, hook_path, env):
            continue
        for n in dict.fromkeys((name, "python3", "python")):
            src = os.path.join(h, n)
            try:
                if os.path.isfile(src) and _python_program(os.path.realpath(src)) and \
                        filecmp.cmp(cand, src, shallow=False):
                    return True
            except OSError:
                continue
    return False


# round 4 MINOR 2: the node version managers: every version under one root
NODE_VM_MARKERS = ("/.nvm/versions/node/", "/.volta/tools/image/node/", "/.asdf/installs/nodejs/",
                   "/fnm/node-versions/", "/.fnm/node-versions/")


def _vm_node_ok(name, cand, hook_path):
    """round 4 MINOR 2: `cand` is a node of another version under the same version manager root (nvm, volta, asdf,
    fnm) as the node the hook's PATH finds — a program (round 5 MINOR-3: Mach-O or ELF, not a `#!` script)."""
    if name not in ("node", "nodejs"):
        return False
    import shutil
    mine = shutil.which(name, path=hook_path or "")
    if not mine or not _executable(cand):
        return False
    rm, rc = os.path.realpath(mine), os.path.realpath(cand)
    if not _node_program(rc):
        return False
    for m in NODE_VM_MARKERS:
        i = rm.find(m)
        if i >= 0 and rc.startswith(rm[:i + len(m)]) and os.path.isdir(os.path.dirname(cand)):
            return True
    return False


def _python_install_ok(name, cand, hook_path, env=None, risky=None):
    """round 5: a python installation's own program by its path (pyenv's versions with its shims on the hook's PATH,
    uv's, Homebrew's, the system's): a program outside the repositories, run and temporary folders whose folder
    _python_home_ok accepts."""
    if interp_family(name) != "python" or not _executable(cand):
        return False
    real = os.path.realpath(cand)
    if os.path.basename(real) in SHELL_BINARIES or not _python_program(real):
        return False
    risky = risky or (lambda x: default_risky(x, None, env))
    return not risky(real) and not risky(cand) and _python_home_ok(os.path.dirname(cand), name, hook_path, env) and \
        _python_home_ok(os.path.dirname(real), name, hook_path, env)


def _alt_ok(name, cand, hook_path, env=None, risky=None):
    return _venv_ok(name, os.path.dirname(cand), hook_path, env, risky) or _vm_node_ok(name, cand, hook_path) or \
        _python_install_ok(name, cand, hook_path, env, risky)


def runner_problem(word, cwd, hook_path, paths, path_modified, unread_why=None, dirs=None, sourced=False, env=None,
                   risky=None):
    """Why a checked interpreter (checked_runner) is not the one the hook's PATH runs, or None: by a path,
    path_runner_ok against the hook's PATH only; by its name under a PATH the command itself set (`PATH=… node`, `export PATH=…;
    python3`), the file that PATH finds must be the hook PATH's (realpath), in a trusted bin folder, a virtual
    environment's python built from one of the session's pythons or a node of the hook node's version manager
    (_alt_ok), every folder before it absolute. Every folder up to it that is neither trusted nor on the hook's PATH
    (and the folder of an interpreter _alt_ok accepts, by a path too) is added to `dirs`, for the rule that the call
    must not write into them (judge.check_path_dirs); one that does not exist yet is refused when `risky(folder)` (round
    4 MINOR 1: inside a repository, the run folder or a temporary folder; any folder when `risky` is None), unless
    `sourced`. A PATH whose value the guard cannot read is refused when `unread_why` says the unreadable part is the
    command's own (round 3 MAJOR D: a variable it assigned, an output); otherwise it is left to the rules that judged
    it before (a sourced file, a shell function, the session's environment). `sourced`: the PATH was set by a sourced
    file the guard read (`export PATH="$HOME/.local/bin:$PATH"` in an env file)."""
    name = checked_runner(word)
    if name is None:
        return None
    if "/" in word:
        if path_runner_ok(word, cwd, hook_path, env, alt=False):
            return None
        w = os.path.normpath(word if os.path.isabs(word) else os.path.join(cwd, word)) if (
            os.path.isabs(word) or cwd) else None
        if w is not None and _alt_ok(base(word), w, hook_path, env, risky or (lambda x: default_risky(x, cwd, env))):
            if dirs is not None:
                dirs.append(os.path.dirname(w))
            return None
        return "%s is not the %s on PATH" % (word, name)
    if not path_modified:
        return None
    if paths is None:
        if unread_why:
            return "%s runs under a PATH %s — not the %s on PATH" % (name, unread_why, name)
        return None  # a PATH the guard cannot read (a sourced file, a shell function): the environment rules judge it
    import shutil
    mine = shutil.which(name, path=hook_path or "")
    hook_dirs = _hook_dirs(hook_path)
    for pv in paths:
        if pv is None:
            continue
        for d in pv.split(os.pathsep):
            if not d or not os.path.isabs(d):
                return "%s runs under a PATH this command sets with a relative or empty folder (%r)" % (name, d)
            nd = os.path.normpath(d)
            known = nd in hook_dirs or _trusted_dir(nd)
            if not known:
                if not os.path.isdir(nd) and not sourced and (risky is None or risky(nd)):
                    return ("%s runs under a PATH this command sets with %s, a folder that does not exist yet (the "
                            "command may create it) — not the %s on PATH" % (name, nd, name))
                if dirs is not None and nd not in dirs:
                    dirs.append(nd)
                if dirs is not None and not os.path.isdir(nd):
                    # round 5 MAJOR-1: a folder that does not exist yet — its nearest existing ancestor too (not the
                    # home folder or a top folder: there only writes that hold the folder count)
                    a = os.path.dirname(nd)
                    while a and a != "/" and not os.path.isdir(a):
                        a = os.path.dirname(a)
                    home = (env if env is not None else os.environ).get("HOME")
                    if a.count("/") >= 2 and not (home and os.path.normpath(home) == a) and a not in dirs:
                        dirs.append(a)
            cand = os.path.join(nd, name)
            if not _executable(cand):
                continue
            if trusted_bin_dir(cand) or (mine and os.path.realpath(cand) == os.path.realpath(mine)):
                break
            if not known and _alt_ok(name, cand, hook_path, env, risky or (lambda x: default_risky(x, cwd, env))):
                break
            return "%s runs from %s, a folder this command puts on PATH — not the %s on PATH" % (name, d, name)
    return None


def s2v_like(words, cwd=None, s2v_path=None, path=None):
    """Name/path looks like an s2v call (any runner form). `cwd` and `s2v_path` resolve a relative `main.js`."""
    if not words or words[0].value is None:
        return None
    v0 = words[0].value
    b = key(base(v0))
    if b == "s2v":
        return "path-bin" if "/" in v0 else "name"
    rest = [w.value for w in words[1:]]
    if b in JS_RUNNERS and path_runner_ok(v0, cwd, path):
        j = _js_s2v_main(b, rest, cwd, s2v_path)
        if j == -1:
            return "node-unread"
        if j == -2:
            return "main-unknown"
        if j is not None:
            return "node"
    elif "/" in v0:  # a program run by its path: a link to main.js, its bin link (review round 2)
        hit = s2v_main_match(v0, cwd, s2v_path, js_ext=False)
        if hit == "yes":
            return "direct-main"
        if hit == "unknown":
            return "main-unknown"
    if b == "tsx" and rest and rest[0] and rest[0].endswith(S2V_SRC):
        return "tsx"
    if b in ("yarn", "npx", "pnpm", "bunx", "npm", "pnpx"):
        toks = []
        i = 0
        while i < len(rest):
            x = rest[i]
            if x is None:
                break
            if x in ("--cwd", "-C", "--dir", "--prefix", "-p", "--package"):
                i += 2
                continue
            if x.startswith("-"):
                i += 1
                continue
            toks.append(x)
            i += 1
        if toks and toks[0] in ("run", "exec", "dlx", "x"):
            toks = toks[1:]
        elif toks and toks[0] == "workspace" and len(toks) > 1:
            toks = toks[2:]
        if not toks or key(toks[0]) != "s2v":
            return None
        if b == "yarn" and (rest[:1] == ["s2v"] or (len(rest) > 2 and rest[0] == "--cwd" and rest[2] == "s2v")):
            return "yarn"
        if b == "npx" and rest[:1] == ["s2v"]:
            return "npx"
        return "runner-other"
    return None


def classify_s2v(words, cwd, s2v_path, path_values, fs, hook_path=None):
    """S2vForm or None. cwd: the single run cwd (None when unknown)."""
    form = s2v_like(words, cwd, s2v_path, hook_path)  # a runner by its path: the hook's PATH only (0.2.10 review)
    if form is None:
        return None
    if form in ("node-unread", "main-unknown"):  # cannot tell whether s2v's main.js runs: refused
        return S2vForm(form, [], accepted=False, verified=False)
    if form == "node":
        # the runner and its options drop out: `node <main.js> …` as s2vcall knows it (bun and deno alike)
        j = _js_s2v_main(key(base(words[0].value)), [w.value for w in words[1:]], cwd, s2v_path)
        words = [words[0]] + list(words[1 + j:])
    argv = [w.value for w in words]
    if any(v is None for v in argv):
        return S2vForm(form, words[1:], accepted=False, verified=False)
    abs_argv = list(argv)
    if form == "node":
        abs_argv[0] = "node"
        if s2v_path:  # resolved to s2v's main.js (with or without .js, through links): its canonical path
            abs_argv[1] = os.path.join(s2v_path, S2V_MAIN)
    if form in ("node", "tsx") and cwd is not None and not os.path.isabs(abs_argv[1]):
        abs_argv[1] = os.path.normpath(os.path.join(cwd, abs_argv[1]))
    accepted = False
    args = None
    if cwd is not None or form == "name":
        try:
            args = s2vcall.s2v_args(abs_argv, s2v_path, cwd or "/")
        except (OSError, ValueError):
            args = None
        accepted = args is not None
    verified = False
    if s2v_path:
        main = os.path.realpath(os.path.join(s2v_path, S2V_MAIN))
        if form == "name":
            found = [where.which("s2v", pv, fs) for pv in path_values] if path_values else [None]
            verified = bool(found) and all(f is not None and os.path.realpath(f) == main for f in found)
        elif form in ("path-bin", "direct-main"):
            p = argv[0] if os.path.isabs(argv[0]) else (os.path.join(cwd, argv[0]) if cwd else None)
            verified = p is not None and os.path.realpath(p) == main
        elif form in ("node", "tsx", "yarn", "npx"):
            verified = accepted
    if args is None:
        # arguments after the s2v word for the display/judgement
        idx = 1
        if form in ("node", "tsx"):
            idx = 2
        elif form in ("yarn", "npx", "runner-other"):
            idx = next((i + 1 for i, v in enumerate(argv) if i > 0 and key(v) == "s2v"), len(argv))
        rest = words[idx:]
    else:
        rest = words[len(words) - len(args):]
    return S2vForm(form, rest, accepted=accepted, verified=verified)


def is_bin_dir(path):
    return path is not None and path.startswith(BIN_DIRS)


SYSTEM_BIN_DIRS = ("/bin", "/usr/bin", "/sbin", "/usr/sbin")  # the sealed system volume on macOS
_TRUSTED = {}


def trusted_bin_dir(path):
    """G1 §4: a program path whose folder the agent cannot have written: a system bin folder, or /usr/local/bin and
    /opt/homebrew/bin when they are owned by root and not group- or other-writable (cached per process)."""
    if not path or "/" not in path:
        return False
    d = os.path.dirname(path)
    if d in SYSTEM_BIN_DIRS:
        return True
    if d not in ("/usr/local/bin", "/opt/homebrew/bin"):
        return False
    if d not in _TRUSTED:
        try:
            st = os.stat(d)
            _TRUSTED[d] = st.st_uid == 0 and not (st.st_mode & 0o022)
        except OSError:
            _TRUSTED[d] = False
    return _TRUSTED[d]
