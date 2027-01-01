#!/usr/bin/env python3
"""
gate_precommit.py — Guild deterministic commit gate (M3 강제층, minimal set).

Runs in **two modes**, from one source of truth:

  1. `--git-hook`  — **authoritative enforcement.** Invoked by `.git/hooks/pre-commit`
     (installed by `/gld init`). Git runs it after the working tree and index are final,
     so it sees exactly what is about to be committed. Non-zero exit aborts the commit.
  2. (no args)     — **early warning.** Invoked as a `PreToolUse(Bash)` hook from
     `.claude/settings.json`. Reads the hook payload from stdin and, if the command is a
     `git commit`, checks what it can *before* the command runs, so the agent gets an
     immediate, specific reason instead of burning a turn on a commit the git hook will
     reject anyway.
     2b. (no args, every call, before the commit check) — **Bash text guard** (0.98.6). Refuses two
     narrow, measured shapes: a backtick the shell will run as a command inside the call's
     text (`shell-text`), and an Issue-body bundle from `gh issue list --json …body…` saved
     to a file (`bodies-save`). Every other call goes on (to the commit check, or allowed) after one string scan.

⚠ **Why two layers.** A `PreToolUse` hook fires *before* the command executes, so a
compound command that creates or mutates content and commits it in one call
(`echo <secret> > f && git add f && git commit -m x`, or
`sed -i '' 's/assert//g' t_test.py && git commit -am x`) is, at hook-fire time, a commit of
content that **does not exist yet**. No `git diff`/`git status` can see it. This is a
property of the hook model, not a bug that regex work can close — an earlier version of
this file tried to close it by merging untracked files and unstaged changes into every
scan, which did **not** catch the compound case (the file is created inside the same
command) and did cause two guaranteed day-one false positives: a single untracked `.env`
anywhere in the repo blocked *every* commit, and any dirty test file in the working tree
blocked commits that did not touch it. The git-hook layer catches the compound case for
real; mode 2 is therefore scoped to exactly what the command being run will actually
commit, which removes both false positives.

Two gates (the only M3 set — structure/boundary gates are v2):
  A. secret       — a sensitive file (keystore/.p12/.jks/.pem/serviceAccount/.env/key
                    material) or an inline private-key (PEM or PGP armor)/API-token is being
                    committed. BLOCKER.
  B. verification — the commit weakens tests/gates (deletes a test file, net-removes
                    assertions, or adds skip/focus directives) — INV2 "검증은 어떤 자동
                    프로세스도 약화 못 함". Heuristic (rename/semantic evasion possible).
                    Also WARNS (never blocks) when a configured visual baseline
                    (`visual.baselines`) or comparison config file (`visual.config_files`) is
                    changed: the expectation changed, so the PR must disclose it.
                    `--base <sha>` (1.0.2 — the gld engine passes the Issue's recorded base): a
                    test file, or an assertion line, that the base does not have was made by this
                    Issue and may be deleted; the base's own tests stay protected. No `--base`, or
                    one that does not hold → every test is protected (the rule before 1.0.2).
                    1.1.3 (jli #274): an assertion line removed from one test file does not count
                    when another test file gained the same line over the judged range (a MOVE, B2m);
                    `GLD_ALLOWED_TEST_CHANGES` (set by the gld engine for one Issue) lets assertion
                    removals in exactly the listed paths through, as an info line.
                    1.2.0 A3: `GLD_DISCLOSE_TEST_CHANGES=1` (set by the gld engine on its own sessions
                    when the repository switched allow-test-change on) records a base test file's
                    deletion, a net assertion drop and a skip directive as info lines instead of
                    blocking — the role declares them, the engine's leader judges. A focus directive
                    is still blocked; a commit made outside the engine never has the variable.
                    1.5.7 D (H13): a deleted file under the engine settings' golden paths
                    (`path_rules` verification / category `golden`) is a deleted test file for B1
                    even outside a test folder; no such rule → only the test-path names, as before.

Safety / status model:
- **Off-switch**: `.claude/guild/config.json` `gates.enabled: false` → allow all.
- **draft→confirm→enforce** (INV6): the secret/verification gates are universal +
  non-hallucinated, so init installs them confirmed = block. Stack-specific boundary rules
  start `status: draft` in their rule file's **frontmatter** and only WARN until confirmed.
- **Accepted-risk registry**: a path/pattern in `.claude/guild/gates/dismissed.md` is
  downgraded to a warning (a human already accepted it).
- Never prints secret VALUES — only file path / line number.

Fail-open vs fail-closed: an internal *crash* allows the commit (a broken gate must not
wedge the repo). A *timeout* does *not* — an unverified commit is not a verified-clean one,
so mode 1 refuses and says so. Mode 2 warns and defers to the git hook.

Exit codes:
  mode 1 (`--git-hook`): 0 = allow · 1 = block (message on stderr)
  mode 2 (PreToolUse):   0 = allow · 2 = deny (deny JSON on stdout + message on stderr)
  mode 2b (PreToolUse, every call): same codes as mode 2
  scan / detect / firing-log modes: 0 = clean (or the answer printed) · 1 = found ·
    anything else = NOT judged (2 = could not run, 64 = usage) — see "mode 4/5" below.

Honest scope: this gate constrains commits made through git in this working copy. It does
not survive `--no-verify`, and it does not inspect history already written. It raises the
cost of a mistake; it is not a boundary against a determined bypass.
"""
import fnmatch, functools, json, os, re, subprocess, sys

# --- rule-firing log — episodic tier, gitignored, best-effort append ---
# Feeds the evolve rule scorecard + rule HR demote/retire. Each firing is one line.
FIRINGS_REL = os.path.join(".claude", "guild", "memory", "gate-firings.jsonl")
_FIRINGS = []  # collected during the run, flushed once in main()


class GateUnavailable(Exception):
    """A git call timed out, so the gate could not see the commit's real content.
    Distinct from a crash: unverified is not the same as verified-clean."""


def finding(rule, path, message):
    """One gate finding. Structured rather than a bare string so a repo-local extension can
    *narrow* a central rule (see `refine`) — a plain message gives it nothing to match on."""
    return {"rule": rule, "file": path or "?", "message": message}


def as_message(f):
    """Render a finding for a human. Accepts a plain string for backward compatibility with a
    local `check()` that returns strings."""
    return f["message"] if isinstance(f, dict) else str(f)


def record_firing(rule, action, path):
    """Queue one rule-firing for the log. rule = 'secret' | 'verification' |
    'boundary:<glob> imports <forb>'; action = 'block' | 'warn'."""
    _FIRINGS.append({"rule": rule, "action": action, "file": path or "?"})


def now_iso():
    try:
        import datetime
        return datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    except Exception:
        return ""


# The log feeds evolve's rule scorecard, so it must keep enough history for a multi-cycle trend
# — and no more. It is gitignored, so nothing prunes it and nothing recovers it either: left
# alone it grows for the life of the repo, on every commit, from three wirings. Cap it by line
# count and keep the NEWEST, since the scorecard reads recent cycles.
FIRINGS_MAX = 5000
FIRINGS_KEEP = 4000

# ⚠ One commit, one record. The PreToolUse pass and the git hook run the SAME checks on the same
# commit, and a non-blocking PreToolUse pass lets the commit proceed to the hook — so logging
# both counted every warn twice, and a draft boundary rule (warn-only by construction) looked
# twice as noisy to evolve's demote/retire scorecard. But the PreToolUse record cannot simply be
# dropped: on a fresh clone there is no hook yet (`.git/hooks/` is untracked), and then it is the
# ONLY record. So a non-blocking PreToolUse pass parks its rows in a pending file; the git hook,
# when it runs, discards them (its own rows replace them); rows nobody replaced within
# PENDING_PROMOTE_S are promoted to the log by the next gate run of any mode. A BLOCKING
# PreToolUse pass writes straight to the log — that commit never reaches the hook.
# Rows carry "v": 2; rows without it come from an older script, which logged both layers
# (`--firing-log` de-duplicates those by pairing).
PENDING_REL = os.path.join(".claude", "guild", "memory", "gate-firings.pending.jsonl")
LOCK_REL = os.path.join(".claude", "guild", "memory", "gate-firings.lock")
PENDING_PROMOTE_S = 600
FIRINGS_ROW_VERSION = 2


def _iso_epoch(ts):
    """'2026-10-17T12:00:00Z' → epoch seconds, or None when unparseable."""
    try:
        import calendar, time
        return calendar.timegm(time.strptime(ts, "%Y-%m-%dT%H:%M:%SZ"))
    except Exception:
        return None


class _FiringsLock:
    """Serialise every read-modify-write of the firing files. Two gate processes can touch the same
    files at once (measured with the 0.98.7 sprint worktrees, whose generated supervisor symlinked
    their memory dir to the human's while the human kept committing) — an unlocked rewrite
    loses the other process's append, and two promoters double-count the same rows.
    `fcntl.flock` has no timeout argument, so poll LOCK_NB for up to 2 s. `fcntl` is imported
    lazily: a module-level import would take the whole gate down where it does not exist.
    Never raises — `acquired` is False when the lock could not be had, and the caller then
    skips the write (best-effort; the verdict never depends on logging)."""

    def __init__(self, root):
        self.path = os.path.join(root, LOCK_REL)
        self.fh = None
        self.acquired = False

    def __enter__(self):
        try:
            import fcntl, time
            os.makedirs(os.path.dirname(self.path), exist_ok=True)
            self.fh = open(self.path, "a")
            deadline = time.time() + 2.0
            while True:
                try:
                    fcntl.flock(self.fh, fcntl.LOCK_EX | fcntl.LOCK_NB)
                    self.acquired = True
                    break
                except (BlockingIOError, PermissionError):
                    if time.time() >= deadline:
                        break
                    time.sleep(0.05)
        except ImportError:
            self.acquired = True  # no flock on this platform: proceed unlocked, as before
        except Exception:
            self.acquired = False
        return self

    def __exit__(self, *exc):
        try:
            if self.fh:
                self.fh.close()  # closing releases the flock
        except Exception:
            pass
        return False


def _read_rows(p, strict=False):
    """Parse a JSONL firing file → list of dicts. Missing file → []. Bad lines are skipped.
    strict=True: a file that exists but cannot be read raises instead of reading as empty — a
    reader must not turn "could not read the log" into "no firings"."""
    rows = []
    try:
        with open(p, "rb") as fh:
            raw = fh.read()
    except FileNotFoundError:
        return rows
    except Exception:
        if strict:
            raise
        return rows
    for ln in raw.decode("utf-8", "surrogateescape").splitlines():
        try:
            r = json.loads(ln)
            if isinstance(r, dict):
                rows.append(r)
        except Exception:
            continue
    return rows


def _write_atomic(p, lines):
    """Replace p with lines via a temp file + os.replace, so a reader (or a crash) never sees a
    half-written file."""
    tmp = p + ".tmp"
    with open(tmp, "w", encoding="utf-8", errors="backslashreplace") as fh:
        fh.writelines(lines)
    os.replace(tmp, p)


def _row_line(r):
    return json.dumps(r, ensure_ascii=False) + "\n"


# `--no-records` (gld engine role sessions): the hook still judges and blocks, but writes no
# ledger (findings.json / firings) into the worktree — those are control files there, and a
# hook-written file would stop the Issue as a control-file change (P5 real run).
NO_RECORDS = "--no-records" in sys.argv[1:]


def flush_firings(root, mode, pending=False):
    """Record this run's firings. Best-effort throughout — a logging failure never affects the
    gate verdict.
      pending=False → append to the log (git hook; or a PreToolUse pass that BLOCKED).
      pending=True  → park in the pending file (a PreToolUse pass that let the commit go on).
    Every call, even with nothing queued, first promotes pending rows older than
    PENDING_PROMOTE_S, and the git hook then discards the rest (they are this commit's, and its
    own rows replace them)."""
    if NO_RECORDS:
        return
    p = os.path.join(root, FIRINGS_REL)
    pp = os.path.join(root, PENDING_REL)
    try:
        if not _FIRINGS and not os.path.exists(pp):
            return
        # Not a git repository → write nothing (0.98.2 S2). A root that is a mis-parsed string
        # (`"$d"`, quotes included) used to grow a stray `.claude/` tree wherever the hook ran.
        if not is_git_repo(root):
            return
        with _FiringsLock(root) as lk:
            if not lk.acquired:
                return
            os.makedirs(os.path.dirname(p), exist_ok=True)
            import time
            now = time.time()
            promote, keep = [], []
            for r in _read_rows(pp):
                t = _iso_epoch(r.get("ts", ""))
                (promote if t is not None and now - t > PENDING_PROMOTE_S else keep).append(r)
            if mode == "git-hook":
                keep = []
            ts = now_iso()
            new = [{"v": FIRINGS_ROW_VERSION, "ts": ts, "mode": mode, **f} for f in _FIRINGS]
            to_log = promote + ([] if pending else new)
            to_pending = keep + (new if pending else [])
            if to_log:
                with open(p, "a", encoding="utf-8", errors="backslashreplace") as fh:
                    fh.writelines(_row_line(r) for r in to_log)
            if os.path.exists(pp) or to_pending:
                if to_pending:
                    _write_atomic(pp, [_row_line(r) for r in to_pending])
                else:
                    os.remove(pp)
            # Trim inside the lock, atomically: an in-place "w" rewrite racing another process's
            # append drops that append.
            try:
                with open(p, encoding="utf-8", errors="surrogateescape") as fh:
                    lines = fh.readlines()
                if len(lines) > FIRINGS_MAX:
                    _write_atomic(p, lines[-FIRINGS_KEEP:])
            except Exception:
                pass
    except Exception:
        return


# --- sensitive file patterns (BLOCK) — the "진짜 위험" set ---
SECRET_PATH_RE = re.compile(
    r"(^|/)("
    r".*\.keystore|.*\.jks|.*\.p12|.*\.pfx|.*\.pem|.*\.key|.*\.p8|.*\.mobileprovision|"
    r".*service[_-]?account.*\.json|credentials\.json|"
    r"id_rsa|id_dsa|id_ecdsa|id_ed25519|"
    r"\.netrc|\.pgpass|\.npmrc|kubeconfig|.*\.tfvars|"
    r"secrets?\.(ya?ml|json|toml)|"
    r".*\.env|.*\.env\..*"
    r")$", re.IGNORECASE)
# Files that merely *look* sensitive but are conventionally committed. Blocking these is a
# guaranteed day-one false positive, which trains the user to switch the gate off entirely.
#   - google-services.json / GoogleService-Info.plist / firebase_options.dart: public app
#     identifiers, not credentials (Flutter/Firebase convention).
#   - .env.example / .env.sample / .env.template / .env.dist: the documented shape of the
#     env file, committed by near every project that uses one.
SECRET_PATH_ALLOW_RE = re.compile(
    r"(^|/)("
    r"google-services\.json|GoogleService-Info\.plist|firebase_options\.dart|"
    r"\.env\.(example|sample|template|dist)|"
    r".*\.example\.env|.*\.sample\.env"
    r")$", re.IGNORECASE)
# high-signal inline secrets (value never printed)
# The first: a PEM private key header (`BEGIN RSA PRIVATE KEY`, `… OPENSSH …`) and an armored PGP one (`BEGIN PGP
# PRIVATE KEY BLOCK`, the older `… PGP SECRET KEY BLOCK`). 0.102 (d1af8d8c, 9e97ba79) had it; the 1.0.0 promotion came
# from a 0.98.7 base without it (1.5.3 C2) — a PGP key went through until 1.5.3. ⚠ Never write a whole header (the
# dashes included) in this file: the gate scans itself when a repository commits its copy (/gld update).
INLINE_SECRET_RES = [
    re.compile(r"-----BEGIN [A-Z0-9 ]*(?:PRIVATE|SECRET) KEY(?: BLOCK)?-----"),
    re.compile(r"AKIA[0-9A-Z]{16}"),          # AWS long-term access key
    re.compile(r"ASIA[0-9A-Z]{16}"),          # AWS STS temporary credential
    re.compile(r"AIza[0-9A-Za-z_\-]{35}"),    # Google API key
    re.compile(r"xox[baprse]-[0-9A-Za-z-]{10,}"),  # Slack tokens (incl. xoxe- refresh)
    re.compile(r"xapp-[0-9]-[0-9A-Za-z-]{10,}"),   # Slack app-level token
    re.compile(r"gh[pousr]_[0-9A-Za-z]{36,}"),     # GitHub classic PAT / OAuth
    re.compile(r"github_pat_[0-9A-Za-z_]{22,}"),   # GitHub fine-grained PAT
    re.compile(r"sk-ant-[0-9A-Za-z\-_]{20,}"),     # Anthropic API key
    re.compile(r"sk-[A-Za-z0-9]{32,}"),            # OpenAI-style API key
    re.compile(r"sk_live_[0-9A-Za-z]{16,}"),       # Stripe live secret
    re.compile(r"eyJ[A-Za-z0-9_\-]{10,}\.eyJ[A-Za-z0-9_\-]{10,}\."),  # JWT (header.payload.)
]
TEST_PATH_RE = re.compile(
    # test_*.py is specifically pytest's own discovery convention — restricted to .py so
    # this doesn't false-positive on other languages' prod files that happen to start with
    # "test_" (e.g. a Dart/JS helper named test_environment_detector.*).
    r"(^|/)(test|tests|__tests__|spec|e2e|cypress|integration_test)/|"
    r"_test\.|\.test\.|\.spec\.|\.cy\.|"
    r"[A-Za-z0-9]Tests?\.(cs|swift|java|kt)$|"   # .NET/Swift/JVM style: FooTests.cs
    r"(^|/)test_[^/]+\.py$",
    re.IGNORECASE)
ASSERT_RE = re.compile(
    r"\b(expect|verify|should)\b\s*\(|"  # JS/Dart-style matcher calls: expect(...), verify(...)
    # Dart's async `expectLater(` — one token, so no formatter can split it from its paren. NOT
    # `expect.element(` / `.soft(` / `.poll(`: Prettier breaks a long chain into `await expect` /
    # `.element(...)`, so a line-based count of it moved with every reflow and turned three
    # reflowed assertions into a B2 block the original gate never produced. NOT `expect.any(` and
    # friends (asymmetric matchers inside an argument) for the same reason. Visual matchers are
    # counted per occurrence by B4 instead.
    r"\bexpectLater\s*\(|"
    r"\bassert\w*\s*\(|"  # assert(...) and unittest-style assertEqual(/assertTrue(/assertIn(...
    r"\bassert\b",  # bare Python `assert expr[, msg]` statement (no parens)
    re.IGNORECASE)
# Lines that are purely a comment. Counting assertions inside comments made a commit that
# deletes commented-out test code look like it was removing live assertions.
COMMENT_LINE_RE = re.compile(r"^\s*(//|#|\*|/\*|--|<!--)")
SKIP_ONLY_PATTERN = (
    r"\b(xit|xdescribe|xtest|xcontext|pytest\.mark\.skip|todo!\()"
    r"|\.skip\(\s*(?:\)|['\"])"  # .skip()/.skip('reason') — a test-skip directive, not
    # Dart's Iterable.skip(n) (a positional count arg, never empty or string-first)
    r"|(?<![\w.])@(Skip|Ignore|Disabled)\b"  # IGNORECASE 의도적 — @skip 등 소문자/혼용도 차단
    r"|\bskip\s*[:=]\s*(true|True)\b"  # Dart `skip: true`, Vitest/node:test `{ skip: true }`
    r"|^\s*#\[ignore\]")  # Rust
# Focus directives disable EVERY OTHER test in the file — a strictly larger weakening
# than a single skip, and the one most likely to be committed by accident.
FOCUS_PATTERN = r"\b(it|describe|test|context)\.only\s*\(|\b(fit|fdescribe|ftest)\s*\("
# 1.2.0 A3: SKIP_RE (B3: skip OR focus — the same pattern, character for character, as before) is the two parts
# joined. SKIP_ONLY_RE / FOCUS_RE tell them apart: with the engine's test-change disclosure on
# (GLD_DISCLOSE_TEST_CHANGES) a skip is recorded and a focus directive is still refused (absolute line 3).
SKIP_RE = re.compile(SKIP_ONLY_PATTERN + "|" + FOCUS_PATTERN, re.IGNORECASE)
SKIP_ONLY_RE = re.compile(SKIP_ONLY_PATTERN, re.IGNORECASE)
FOCUS_RE = re.compile(FOCUS_PATTERN, re.IGNORECASE)


# --- git plumbing (memoized: the checks below each need the same 2-3 queries) -----------
_SH_CACHE = {}


def sh(args, root=None):
    """Run a git command, return stdout. Memoized per process.
    Empty string on ordinary failure (fail-open); GateUnavailable on timeout, which is a
    different thing — see the module docstring."""
    full = tuple(args if root is None else (["git", "-C", root] + args[1:]))
    if full in _SH_CACHE:
        cached = _SH_CACHE[full]
        if isinstance(cached, GateUnavailable):
            raise cached
        return cached
    try:
        # Decode ourselves with surrogateescape rather than passing text=True. ⚠ `text=True`
        # decodes strictly, so ONE byte that is not valid UTF-8 anywhere in the output raises
        # UnicodeDecodeError — which the except below turns into "", i.e. an EMPTY diff, i.e.
        # the verification and inline-secret checks see nothing and the commit sails through.
        # Verified: a Latin-1 encoded source file with no NUL byte (git treats it as *text*, so
        # its content goes into the diff) silently disabled gate B entirely — assertion removal
        # exited 0. Any repo carrying one EUC-KR/Shift-JIS/Latin-1 file was permanently exposed.
        # surrogateescape round-trips undecodable bytes instead of raising; the patterns simply
        # do not match those bytes, which is the correct outcome.
        out = subprocess.run(full, capture_output=True, timeout=20).stdout.decode(
            "utf-8", errors="surrogateescape")
    except subprocess.TimeoutExpired:
        exc = GateUnavailable(" ".join(full))
        _SH_CACHE[full] = exc
        raise exc
    except Exception:
        out = ""
    _SH_CACHE[full] = out
    return out


def repo_root(cwd=None):
    d = sh(["git"] + (["-C", cwd] if cwd else []) + ["rev-parse", "--show-toplevel"]).strip()
    return d or (cwd or os.getcwd())


def is_git_repo(root):
    """True when `git -C <root> rev-parse --show-toplevel` succeeds. ⚠ Success, NOT a string
    comparison with the toplevel: a logical path and git's real path differ (macOS `/var` →
    `/private/var`), and a caller passing `$PWD` is legitimate. Never raises."""
    try:
        return bool(root) and bool(sh(["git", "rev-parse", "--show-toplevel"], root=root).strip())
    except Exception:
        return False


def gates_enabled(root):
    """Off-switch: config.gates.enabled == false → gate disabled. Default enabled."""
    try:
        with open(os.path.join(root, ".claude", "guild", "config.json"), encoding="utf-8") as fh:
            cfg = json.load(fh)
        g = cfg.get("gates") or {}
        return g.get("enabled", True) is not False
    except Exception:
        return True  # no config / unreadable → gate stays on (safe default)


# A top-level Markdown bullet: the marker at column 0, then a space or a tab (CommonMark — `-`,
# `*` and `+` are all list markers). `**주의** …` and `---` are NOT bullets: the marker must be
# followed by whitespace.
DISMISS_BULLET_RE = re.compile(r"^[-*+][ \t]")
DISMISS_SUB_BULLET_RE = re.compile(r"^[ \t]+[-*+][ \t]")
DISMISS_LEAD_TOKEN_RE = re.compile(r"`([^`]+)`")
DISMISS_REL = ".claude/guild/gates/dismissed.md"
# Informational notes about entries the parser refused to read (S1). Module-level so
# `dismissed()` keeps returning a plain list — `--scan-paths` and `dismiss_matches` callers depend
# on that shape. Rebuilt on every `dismissed()` call and cleared by `run_checks`, like _VISUAL_DROP.
_DISMISS_WARN = []


def dismissed_warnings():
    """The informational findings of the last `dismissed()` call (never blocks, never written
    to findings.json)."""
    return list(_DISMISS_WARN)


def dismissed(root):
    """Accepted-risk registry: entries in dismissed.md are downgraded to warn (matched as a
    whole path-segment via dismiss_matches, not an arbitrary substring — a short entry like
    "config" must not silently exempt every file whose name contains "config").

    ⚠ This file is **Markdown**, and the natural way to write a path in Markdown is in
    backticks — the file's own format line and every human-written entry observed in a real
    repo do exactly that. The original parser only stripped `-*` and split on the em dash, so
    `` - `env` — reason `` yielded the literal `` `env` `` *including the backticks*, which
    matches no path. The registry therefore silently did nothing.

    ⚠ The path is read from the FRONT of the entry only — never from the reason (0.98.2 S1).
    The previous parser took the first backtick token ANYWHERE on the line, so a bare-path entry
    whose reason quoted another path exempted the QUOTED path. Measured (#349 QA): a reason
    citing `` `integration_test/app_test.dart` `` exempted that canonical entry point and the
    entry-point-rename check (B5) went silently dark. The rule now:
      1. top-level bullets only (`- `/`* `/`+ ` at column 0). An indented sub-bullet is ignored
         with an informational note — it is usually prose under an entry, not an entry.
      2. after the marker and any leading `**`/`__`, an entry that STARTS with a backtick token
         is that token — whatever follows (a `(…)` tail, an em dash, `-`, `:`).
      3. an entry that starts with plain text is the text before the first em dash (before any
         `#`, trimmed) — unless that front part holds a backtick, in which case the entry is
         ambiguous (`- a.dart (`x`) — r`, `- 설명 `path` — r`) and is ignored with a note."""
    entries = []
    del _DISMISS_WARN[:]
    try:
        with open(os.path.join(root, ".claude", "guild", "gates", "dismissed.md"),
                  encoding="utf-8") as fh:
            lines = fh.readlines()
    except Exception:
        return entries
    for i, ln in enumerate(lines, 1):
        ln = ln.rstrip("\r\n")
        if DISMISS_SUB_BULLET_RE.match(ln):
            _DISMISS_WARN.append(finding(
                "info:dismissed-sub-bullet", DISMISS_REL,
                f"{DISMISS_REL}:{i} 들여쓴 하위 불릿은 면제 항목으로 읽지 않습니다 — 면제하려면 "
                "0 열의 `- <경로> — <사유>` 줄로 쓰세요(경로는 백틱으로 감싸도 됨)"))
            continue
        if not DISMISS_BULLET_RE.match(ln):
            continue
        body = ln[2:].strip()
        lead = body
        for mark in ("**", "__"):
            if lead.startswith(mark):
                lead = lead[len(mark):].lstrip()
                break
        m = DISMISS_LEAD_TOKEN_RE.match(lead)
        if m:
            tok = m.group(1).strip()
            if tok:
                entries.append(tok)
            continue
        raw = body.split("—")[0].split("#")[0].strip()
        if raw.startswith("**") and raw.endswith("**") and len(raw) > 4:
            raw = raw[2:-2].strip()
        if "`" in raw:
            _DISMISS_WARN.append(finding(
                "info:dismissed-ambiguous", DISMISS_REL,
                f"{DISMISS_REL}:{i} 경로 앞부분에 백틱이 섞여 있어 면제 항목으로 읽지 않습니다 — "
                "경로를 줄 맨 앞에 백틱으로 감싸 쓰세요 — 형식: - `<경로>` — <사유>"))
            continue
        if raw:
            entries.append(raw)
    return entries


def dismiss_matches(path, entries):
    """True if `path` is covered by an accepted-risk entry — full path or a complete path
    segment (bounded by `/` or string start/end), never an arbitrary substring."""
    for d in entries:
        if not d:
            continue
        if d == path or re.search(r"(^|/)" + re.escape(d) + r"(/|$)", path):
            return True
    return False


# --- command parsing (mode 2 only) ------------------------------------------------------
GIT_COMMIT_RE = re.compile(
    # `\bgit\b` alone (no command-boundary anchor) deliberately still matches after `sudo `,
    # an absolute path (`/usr/bin/git`), `time `, a subshell `(`, or an env-var prefix
    # (`GIT_AUTHOR_NAME=x git ...`) — an earlier version anchored strictly before `git`,
    # which required `git` to be the very first token and let all of those prefixes bypass
    # the gate. The only thing that must directly follow `git` is optional flags then
    # `commit` — that excludes the original false positive (`git log ... | grep -i commit`,
    # where `commit` never directly follows `git`).
    # `\s+` (not a single space) between a flag and its argument: `git  -C  .  commit` was
    # silently missed when the separator was double-spaced.
    r"\bgit\s+"
    r"(?:-{1,2}[A-Za-z][A-Za-z0-9-]*(?:[=\s]+\S+)?\s+)*"  # global flags (-C dir, -c k=v, --no-pager)
    r"commit\b")
# `git commit-tree` is plumbing, not a commit of the index — `commit\b` alone matched it.
GIT_COMMIT_TREE_RE = re.compile(r"\bgit\s+(?:-{1,2}[A-Za-z][A-Za-z0-9-]*(?:[=\s]+\S+)?\s+)*commit-tree\b")
GIT_C_FLAG_RE = re.compile(r"\bgit\s+(?:-{1,2}[A-Za-z][A-Za-z0-9-]*(?:[=\s]+\S+)?\s+)*?-C\s+(\S+)")
C_SKIP_NOTE = ("guild gate: -C 경로를 해석하지 못해 조기 경고를 건너뜁니다 — "
               "커밋 시 git 훅이 검사합니다\n")


def early_c_root(cmd, m):
    """The repository a `git -C <arg> commit` names, for the EARLY-WARNING layer only — or None
    when it cannot be resolved, and the caller then skips the early warning entirely.

    ⚠ Not `m.group(1)`. That `\\S+` capture kept the shell's quotes: `git -C "$d" commit` gave
    the literal `"$d"`, `repo_root` fell back to that string, and write_findings created a
    `"$d"/.claude/...` directory in the hook's cwd (measured, word_app). So: ONE shell token from
    the match position, quotes removed; `#` is not a comment there (shlex's default reads
    `-C /tmp/a#b` as `/tmp/a`); the rest of the command (`-m it's`) is never read.
    `~` expands only when the token was written unquoted — the shell does not expand `"~/x"`.
    A token still holding `$` or a backtick is a shell expansion this hook cannot evaluate, and
    a token that is not inside a git work tree is unknown. Either way: no fallback to the cwd —
    that would judge a DIFFERENT repository's index and write its findings/pending firings.
    The git hook (authoritative) runs in the real repository regardless."""
    import shlex
    rest = cmd[m.start(1):]
    try:
        lex = shlex.shlex(rest, posix=True)
        lex.whitespace_split = True
        lex.commenters = ""
        tok = lex.get_token()
    except ValueError:
        return None
    if not tok:
        return None
    if tok.startswith("~") and m.group(1) == tok:
        tok = os.path.expanduser(tok)
    if "$" in tok or "`" in tok:
        return None
    try:
        top = sh(["git", "-C", tok, "rev-parse", "--show-toplevel"]).strip()
    except GateUnavailable:
        return None
    return top or None


def is_git_commit(cmd):
    """True if `cmd` runs `git commit` — the subcommand directly following `git` (+ optional
    flags), not merely the word "commit" appearing anywhere in the string."""
    if not cmd:
        return False
    if GIT_COMMIT_TREE_RE.search(cmd):
        return False
    return bool(GIT_COMMIT_RE.search(cmd))


# A commit that skips the hook still lands, so the PreToolUse pass is its only firing record —
# parking it as pending would let the next hook run discard it. `-n` is commit's short form of
# --no-verify; a `-c core.hooksPath=…` override can point the hook away just the same.
HOOK_BYPASS_RE = re.compile(r"(?:^|\s)(?:--no-verify|-n)(?=\s|$)|core\.hooksPath\s*=")


def bypasses_hook(cmd):
    return bool(cmd) and bool(HOOK_BYPASS_RE.search(cmd))


def commit_scope(cmd):
    """What will this specific commit command actually put in the commit?

    Returns (include_unstaged, include_untracked).
    - `-a`/`-am`/`--all` stages tracked modifications *while the command runs* — after this
      hook already inspected the index — so those must be scanned too (TOCTOU).
    - a compound `git add ... && git commit ...` stages files that may still be untracked
      right now, so untracked content is in scope for that shape only.
    Anything else commits the index as it stands, and scanning beyond it is what produced
    the "one stray .env blocks every commit" / "any dirty test file blocks every commit"
    false positives.
    """
    tail = cmd.split("commit", 1)[1] if "commit" in cmd else ""
    include_unstaged = bool(re.search(r"(?:^|\s)-[A-Za-z]*a[A-Za-z]*\b|(?:^|\s)--all\b", tail))
    include_untracked = bool(re.search(r"\bgit\s+(?:-\S+\s+)*add\b", cmd))
    return include_unstaged, include_untracked


# --- content collection -----------------------------------------------------------------
def changed_names(root, diff_filter=None, include_unstaged=False):
    """Names of files in scope. Staged always; unstaged tracked changes only when the caller
    says this commit will stage them. `diff_filter` uses git's own syntax; a lowercase
    letter excludes that status (e.g. "d" = all except deleted)."""
    names = set()
    scopes = [["--cached"]] + ([[]] if include_unstaged else [])
    for extra in scopes:
        args = ["git", "diff"] + extra + ["--name-only"]
        if diff_filter:
            args += [f"--diff-filter={diff_filter}"]
        names.update(unquote_git_path(n.strip()) for n in sh(args, root=root).splitlines()
                     if n.strip())
    return names


def untracked_names(root, enabled):
    """Files git doesn't track yet. Only collected when the command being run will `git add`
    them (see commit_scope) — an unconditional repo-wide `--untracked-files=all` sweep both
    read the entire tree on every commit and blocked commits over files that were never
    going to be included."""
    if not enabled:
        return set()
    out = sh(["git", "status", "--porcelain", "--untracked-files=all"], root=root)
    return {unquote_git_path(ln[3:].strip()) for ln in out.splitlines()
            if ln.startswith("??") and ln[3:].strip()}


def changed_diff(root, include_unstaged=False):
    """Diff content in scope, unified=0. Same scoping rationale as changed_names.

    ⚠ `--src-prefix`/`--dst-prefix` are pinned, not left to the repo's config. A repo that sets
    `diff.noprefix = true` (or `diff.mnemonicPrefix`) gets headers like
    `diff --git test/x.py test/x.py` with no `a/`…`b/` at all — `DIFF_GIT_RE` then matches
    nothing, every line falls back to the `"?"` path, and **every path-based check silently
    stops working**: verified, a four-assertion removal exited 0. The gate must not depend on a
    repo-level display preference for its parsing to hold."""
    scopes = [["--cached"]] + ([[]] if include_unstaged else [])
    return "\n".join(
        sh(["git", "diff"] + extra + ["--unified=0", "--src-prefix=a/", "--dst-prefix=b/"],
           root=root)
        for extra in scopes)


C_QUOTE_ESCAPES = {"a": "\a", "b": "\b", "f": "\f", "n": "\n", "r": "\r",
                   "t": "\t", "v": "\v", "\\": "\\", '"': '"'}


def unquote_git_path(p):
    """Decode git's C-style quoting of a path.

    ⚠ With `core.quotepath` on (git's DEFAULT), any path containing a non-ASCII byte is
    emitted **quoted and octal-escaped**: `test/한글_test.py` becomes
    `"test/\\355\\225\\234\\352\\270\\200_test.py"`. So a diff header for such a file reads
    `+++ "b/test/\\355..."` — which does not even start with `+++ b/`, so the parser never
    updated the current file, and every added/removed line in it was attributed to whatever
    file came before. Verified: removing five assertions from a Korean-named test file exited
    0. `TEST_PATH_RE`/`SECRET_PATH_RE` would also never match the escaped form. Non-ASCII
    filenames are ordinary in this plugin's own user base, so this was a live bypass."""
    if len(p) >= 2 and p.startswith('"') and p.endswith('"'):
        p = p[1:-1]
    else:
        return p
    out, i = [], 0
    while i < len(p):
        c = p[i]
        if c != "\\":
            out.append(c.encode("utf-8", "surrogateescape"))
            i += 1
            continue
        nxt = p[i + 1] if i + 1 < len(p) else ""
        if nxt in C_QUOTE_ESCAPES:
            out.append(C_QUOTE_ESCAPES[nxt].encode("utf-8", "surrogateescape"))
            i += 2
        elif nxt.isdigit() and i + 3 < len(p):
            try:
                out.append(bytes([int(p[i + 1:i + 4], 8)]))
                i += 4
            except ValueError:
                out.append(c.encode()); i += 1
        else:
            out.append(c.encode()); i += 1
    return b"".join(out).decode("utf-8", errors="surrogateescape")


DIFF_GIT_RE = re.compile(r'^diff --git (?:"?a/.*?"?) ("?b/.*"?)$')


def iter_diff_lines(diff):
    """Yield `(path, sign, body)` for each added/removed line, with `path` unquoted.

    File boundaries come from the `diff --git a/X b/Y` header, **not** from `+++ b/`.
    ⚠ `+++ b/` is spoofable: with `--unified=0` every content line is prefixed with `+` or
    `-`, so a source line that itself begins with `++ b/evil` arrives as `+++ b/evil`. It is
    never parsed for a path — `diff --git` is the only path authority — so the spoof cannot
    redirect attribution.

    ⚠ But it must still be SCANNED. Skipping every `+++`/`---` line outright (the previous
    shape) meant a source line written as `++ <secret>` or `-- <assertion>` reached no check
    at all: the inline-secret scan, the assertion tally and the boundary rules all never saw
    it. Verified: a one-line file whose only content began with `++ ` yielded nothing.

    So use the markers that a content line CANNOT forge as the frame. `diff --git` and `@@`
    appear at column 0 with no `+`/`-` prefix (a source `@@ x` shows up as `+@@ x`), so they
    are trustworthy; `---`/`+++` are not. `diff --git` opens a header region, `@@` closes it,
    and everything inside the region is header (index/mode/similarity/rename/---/+++) and is
    consumed. Outside it, a `+`/`-` line is content — including one shaped like a header."""
    path, in_header = "?", False
    for ln in diff.splitlines():
        m = DIFF_GIT_RE.match(ln)
        if m:
            b = m.group(1)
            path = unquote_git_path(b)
            if path.startswith("b/"):
                path = path[2:]
            in_header = True
            continue
        if in_header:
            if ln.startswith("@@"):
                in_header = False
            continue          # index/mode/similarity/rename/binary/---/+++ — no content here
        if ln.startswith("@@"):
            continue          # next hunk of the same file
        if ln[:1] in ("+", "-"):
            yield path, ln[0], ln[1:]


def read_untracked_lines(root, names):
    """Read each in-scope untracked file's content, for scans that need to see it directly
    (it appears in no `git diff`). Best-effort per file: unreadable/binary/huge files are
    skipped, never raise. Caps at 2MB per file and 200 files total — beyond that it is a
    generated tree, not something a secret scan needs to read line-by-line."""
    result = {}
    for n in sorted(names)[:200]:
        path = os.path.join(root, n)
        try:
            if os.path.getsize(path) > 2_000_000:
                continue
            with open(path, encoding="utf-8", errors="ignore") as fh:
                result[n] = fh.read().splitlines()
        except OSError:
            continue
    return result


# --- .npmrc: a secret only when it carries credentials (1.1.14, jli #240) ---------------
# A project `.npmrc` is ordinarily committed config (`engine-strict=true`, `save-exact`, a scope's
# `@org:registry=`). Blocking it by name alone sent jli #240 (Node version enforcement through a
# root `.npmrc`) to a human. Human decision 2026-12-04: a `.npmrc` whose COMMITTED content holds no
# credential is not a secret file; anything else — including content the gate cannot read or parse —
# stays blocked (fail-closed). Every other SECRET_PATH_RE name (.netrc, .pgpass, …) is unchanged.
#
# What counts as a credential — npm's own auth settings (docs.npmjs.com, `npmrc` "Auth related
# configuration" and `config`):
#   - `_auth`, `_authToken`, `username`, `_password`: "must all be scoped to a specific registry"
#     (npm ≥ 9), i.e. written `//host/path/:_authToken=…`; older npm also read them unscoped.
#   - `email`: the legacy partner of `username`/`_password` (`npm adduser`); `certfile`/`keyfile`
#     and the inline PEM `cert`/`key`: client-certificate auth; `otp`: a one-time password;
#     `tokenHelper`: the legacy token-producing command.
#   - ANY `//host/:` line: npm reads registry-scoped ("nerf-darted") keys only for auth and client
#     certificates, so the line is auth by shape, whatever key follows.
#   A credential key blocks whatever its value — `${NPM_TOKEN}` too: npm expands `${VAR}` from the
#   environment, so the line is still an auth line (the leader's #240 case lists it as blocked). A
#   `${VAR}` in a NON-credential value (`registry=${REGISTRY}`) is not a credential in the file; one
#   in a key name hides the key → ambiguous → blocked.
# Plus value shapes: a URL with user info (`https://user:pass@host`, a `proxy=`/`registry=` with a
# login), an npm access token (`npm_` + 36), and every INLINE_SECRET_RES pattern.
NPMRC_NAME_RE = re.compile(r"(^|/)\.npmrc$", re.IGNORECASE)
NPMRC_CREDENTIAL_KEYS = frozenset({
    "_auth", "_authtoken", "_password", "username", "email",
    "certfile", "keyfile", "cert", "key", "otp", "tokenhelper",
})
NPMRC_URL_USERINFO_RE = re.compile(r"[A-Za-z][A-Za-z0-9+.\-]*://[^/\s@]+@")
NPMRC_TOKEN_RE = re.compile(r"\bnpm_[A-Za-z0-9]{36}\b")
NPMRC_MAX_BYTES = 1_000_000


def npmrc_credentials(data):
    """What in this `.npmrc` content is (or may be) a credential — a list of short descriptions with a
    line number, never a value. Empty list = no credential. Anything undecidable is an entry, so
    the caller's "empty → allow" is fail-closed."""
    if data is None:
        return ["읽을 수 없는 내용"]
    if b"\0" in data:
        return ["이진 내용(NUL)"]
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError:
        return ["UTF-8 로 읽을 수 없는 내용"]
    if text.startswith("﻿"):
        text = text[1:]
    found = []
    for i, raw in enumerate(text.splitlines(), 1):
        if any(rx.search(raw) for rx in INLINE_SECRET_RES) or NPMRC_TOKEN_RE.search(raw):
            found.append(f"토큰·키 형태의 값({i}행)")
            continue
        line = raw.strip()
        if not line or line[0] in ";#":
            continue
        if NPMRC_URL_USERINFO_RE.search(line):
            found.append(f"사용자 정보가 든 URL({i}행)")
            continue
        if line.startswith("["):
            found.append(f"해석하지 않는 ini 구역 줄({i}행)")
            continue
        key = line.split("=", 1)[0].strip().strip("\"'").strip()
        if key.endswith("[]"):
            key = key[:-2]
        if "$" in key:
            found.append(f"환경 변수로 숨겨진 키 이름({i}행)")
        elif key.startswith("//"):
            found.append(f"레지스트리 범위 지정(`//…/:`) 인증 줄({i}행)")
        elif key.lower().rsplit(":", 1)[-1] in NPMRC_CREDENTIAL_KEYS:
            # the name only from the fixed list — an unknown "key" may be a pasted token
            found.append(f"`{key.rsplit(':', 1)[-1]}` 키({i}행)")
    return found


def _git_blob_bytes(root, spec):
    """Raw bytes of `git cat-file blob <spec>`, or None (missing, too big, git failed)."""
    try:
        p = subprocess.run(["git", "-C", root, "cat-file", "blob", spec], capture_output=True, timeout=20)
    except Exception:
        return None
    if p.returncode != 0 or len(p.stdout) > NPMRC_MAX_BYTES:
        return None
    return p.stdout


def _file_bytes(path):
    try:
        if os.path.getsize(path) > NPMRC_MAX_BYTES:
            return None
        with open(path, "rb") as fh:
            return fh.read()
    except OSError:
        return None


def npmrc_commit_findings(root, name, read_worktree):
    """Credential descriptions for the content of `name` this commit will carry (empty = none).
    The index copy is read when there is one; the working-tree copy too when the command stages it
    while running (`commit -a`, `git add … && git commit`, see commit_scope). No index copy and no
    working-tree read, or a working-tree copy that cannot be read → an entry (fail-closed)."""
    found = []
    blob = _git_blob_bytes(root, ":" + name)
    if blob is not None:
        found += npmrc_credentials(blob)
    elif not read_worktree:
        return ["커밋될 내용을 읽지 못함"]
    if read_worktree:
        data = _file_bytes(os.path.join(root, name))
        if data is None:
            return found + ["작업 트리 내용을 읽지 못함"]
        found += [f for f in npmrc_credentials(data) if f not in found]
    return found


def npmrc_block_message(name, found):
    shown = ", ".join(found[:3]) + (f" 외 {len(found) - 3}건" if len(found) > 3 else "")
    return (f"민감 파일 커밋 시도: {name} — 자격 증명 없는 .npmrc 는 허용 — 이 파일에는 {shown} 이(가) 있다 "
            "(값 미표시)")


# --- gates ------------------------------------------------------------------------------
def check_secrets(root, dismiss, scope):
    include_unstaged, include_untracked = scope
    findings = []
    untracked = untracked_names(root, include_untracked)
    # exclude deletions ("d" = all statuses except D) — removing a secret file is a
    # remediation, not a violation; flagging it blocks exactly the cleanup INV5 wants.
    for n in changed_names(root, diff_filter="d", include_unstaged=include_unstaged) | untracked:
        if SECRET_PATH_ALLOW_RE.search(n) or dismiss_matches(n, dismiss):
            continue
        if SECRET_PATH_RE.search(n):
            msg = f"민감 파일 커밋 시도: {n}"
            if NPMRC_NAME_RE.search(n):
                found = npmrc_commit_findings(root, n, include_unstaged or n in untracked)
                if not found:
                    continue
                msg = npmrc_block_message(n, found)
            findings.append(finding("secret", n, msg))
            record_firing("secret", "block", n)
    # inline: added lines (iter_diff_lines — spoof-proof headers, unquoted paths)
    for cur_file, sign, body in iter_diff_lines(changed_diff(root, include_unstaged)):
        if sign != "+":
            continue
        for rx in INLINE_SECRET_RES:
            if rx.search(body):
                findings.append(finding("secret", cur_file, f"인라인 시크릿 추정: {cur_file} (값 미표시)"))
                record_firing("secret", "block", cur_file)
                break
    # inline, untracked: never appears in any git diff — read directly.
    for n, lines in read_untracked_lines(root, untracked).items():
        if dismiss_matches(n, dismiss):
            continue
        for ln in lines:
            if any(rx.search(ln) for rx in INLINE_SECRET_RES):
                findings.append(finding("secret", n, f"인라인 시크릿 추정: {n} (값 미표시)"))
                record_firing("secret", "block", n)
                break
    return findings


@functools.lru_cache(maxsize=4096)
def _is_test_path_cached(path, extra_globs):
    return bool(TEST_PATH_RE.search(path)) or (bool(extra_globs) and baseline_matches(path, extra_globs))


def is_test_path(path, extra_globs=()):
    """TEST_PATH_RE, plus the repo's own visual-test globs (`visual.tests`). Visual tests often
    use names no convention covers — `index.vitest.tsx`, `*_golden.dart` outside `test/` — and
    then deleting one, or skipping it, passed B1–B3 unseen. Memoized: it runs per diff line."""
    return _is_test_path_cached(path, tuple(extra_globs))


# --- the Issue base (1.0.2, word_app #2016) ---------------------------------------------
# INV2 protects the verification a change STARTS from. The gate used to judge only HEAD→index, so
# a test an engine Issue had added on its own branch (a reproduction test, rewritten by a later
# attempt) counted as "a test" too: the next attempt could not delete it, the role was told only a
# human's dismissed.md entry could let it through, and the Issue stopped for a human (#2016,
# `hanzi_first_frame_under_load_test.dart`, never on main). The gld engine now passes the Issue's
# recorded base (`--base <sha>`, rendered into the role session's hook). With a base that holds:
#   B1 — a deleted test file the base..HEAD diff lists as ADDED is this Issue's own → allowed.
#        A file renamed from a base file (R, rename detection on) is the base file → protected.
#   B2 — a removed assertion line counts unless HEAD's copy of that file holds more of that exact
#        line than the base's copy (the file's base origin, through a rename) — an assertion this
#        Issue added. Matched as a multiset per file, so deleting an OLD case still counts.
#   B3 (skip/focus added) is NOT relaxed: a focus directive can silence base tests in other files
#        (mocha's `.only` is global), and a new test that must go can now simply be deleted.
# Anything that does not hold — no `--base`, not a full hex sha, not a commit here, not an ancestor
# of HEAD, a git error or timeout, rename detection skipped — means NO base: every test is
# protected, exactly as before (fail-closed). verify-gate (base..HEAD) stays the backstop.
BASE_SHA_RE = re.compile(r"^(?:[0-9a-f]{40}|[0-9a-f]{64})$")
_BASE_ARG = [None]          # `--base` as given; set by main()
_BASE_INFO = []             # info notes of this run (exemptions, an unusable --base); reset by run_checks
_NEW_ALL = "all"


def _git_run(root, args):
    """(returncode, stdout, stderr) of one git call, not memoized. A timeout or a failure to run is
    returncode None — the caller treats it as "base unknown", never as an answer."""
    try:
        p = subprocess.run(["git", "-C", root] + args, capture_output=True, timeout=20)
    except Exception:
        return None, "", ""
    return (p.returncode, p.stdout.decode("utf-8", errors="surrogateescape"),
            p.stderr.decode("utf-8", errors="surrogateescape"))


class IssueBase:
    """The Issue's base and how each HEAD path relates to it (`origins`, from `git diff -M base HEAD`):
    path → None (added by the Issue) | base path it came from (modified: itself; renamed: the old
    name). A HEAD path not in `origins` is unchanged since the base."""

    def __init__(self, sha, origins):
        self.sha, self.origins, self._surplus = sha, origins, {}

    def is_new(self, path):
        return path in self.origins and self.origins[path] is None

    def origin(self, path):
        return self.origins.get(path, path)


def _parse_name_status_z(out):
    """`git diff --name-status -z -M` output → {HEAD path: origin} (see IssueBase)."""
    origins, toks, i = {}, out.split("\0"), 0
    while i < len(toks):
        st = toks[i]
        if not st:
            i += 1
            continue
        if st[:1] in ("R", "C"):
            if i + 2 >= len(toks):
                break
            old, new = toks[i + 1], toks[i + 2]
            origins[new] = old if st[:1] == "R" else None
            i += 3
            continue
        if i + 1 >= len(toks):
            break
        path = toks[i + 1]
        if st[:1] == "A":
            origins[path] = None
        elif st[:1] in ("M", "T"):
            origins[path] = path
        i += 2
    return origins


def issue_base(root):
    """The IssueBase of this run, or None (= protect every test). Notes why a given --base was not used."""
    raw = _BASE_ARG[0]
    if raw is None:
        return None

    def unusable(why):
        _BASE_INFO.append(finding(
            "info:base-unknown", "?",
            f"--base {raw[:12]!s} 를 쓸 수 없어({why}) 모든 테스트를 보호합니다(INV2, 1.0.2 이전과 같은 규칙)"))
        return None

    if not BASE_SHA_RE.match(raw):
        return unusable("전체 16진 커밋 sha 가 아님")
    rc, out, _ = _git_run(root, ["rev-parse", "--verify", "--quiet", raw + "^{commit}"])
    if rc != 0 or out.strip() != raw:
        return unusable("이 저장소의 커밋이 아님")
    rc, _, _ = _git_run(root, ["merge-base", "--is-ancestor", raw, "HEAD"])
    if rc != 0:
        return unusable("HEAD 의 조상이 아님")
    rc, out, err = _git_run(root, ["-c", "diff.renameLimit=0", "diff", "--name-status", "-z", "-M",
                                   "--no-ext-diff", raw, "HEAD"])
    if rc != 0:
        return unusable("base..HEAD 를 읽지 못함")
    if "rename detection" in err:   # "…exhaustive rename detection was skipped…" → renames unknown
        return unusable("이름 바꾸기 판별이 생략됨")
    return IssueBase(raw, _parse_name_status_z(out))


def _assert_keys(lines):
    from collections import Counter
    return Counter(ln.strip() for ln in lines if not COMMENT_LINE_RE.match(ln) and ASSERT_RE.search(ln))


def _blob_lines(root, rev, path):
    rc, out, _ = _git_run(root, ["cat-file", "blob", f"{rev}:{path}"])
    return out.splitlines() if rc == 0 else None


def _new_assertions(root, base, path):
    """_NEW_ALL for a file the Issue added; else the multiset of assertion lines HEAD's copy has beyond
    its base origin's copy (empty when either side cannot be read — nothing counts as new)."""
    if path not in base._surplus:
        if base.is_new(path):
            base._surplus[path] = _NEW_ALL
        else:
            from collections import Counter
            head, old = _blob_lines(root, "HEAD", path), _blob_lines(root, base.sha, base.origin(path))
            base._surplus[path] = (Counter() if head is None or old is None
                                   else _assert_keys(head) - _assert_keys(old))
    return base._surplus[path]


def removal_is_new(root, base, path, body):
    """True when this removed assertion line is one the Issue added (consumes it from the multiset)."""
    if base is None:
        return False
    s = _new_assertions(root, base, path)
    if s == _NEW_ALL:
        return True
    key = body.strip()
    if s.get(key, 0) > 0:
        s[key] -= 1
        return True
    return False


# --- moves between test files (1.1.3, jli #274) ------------------------------------------
# B2 judges one file at a time, so a MOVE of assertions into ANOTHER test file was a net drop in the
# file it left: jli #274 ("move the 3 `withBase` tests from i18n/__tests__/utils.test.ts into a new
# utils/url.safety-net.test.ts") added the new file with the same 3 expectations in one commit and
# was refused "assertion 순감소 ~3줄, INV2" when the next commit deleted the originals; the leader
# then recommended a PERMANENT dismissed.md entry. The commit-wide net only ever cancelled a move made
# inside ONE commit. Now (human decision 2026-12-01):
#   B2m — a removed assertion line does not count when the same line (stripped, as B2 compares) was
#         ADDED to another test file over the same range the gate judges — Issue base..index with a
#         usable `--base`, HEAD..index without one — matched as a multiset: two removals need two
#         added copies, and each added copy covers one removal only. The added side is measured as
#         (that file's copy in the commit) − (its copy at the range start, through a rename), so a
#         renamed file brings no "added" lines and a copy deleted again in this commit covers nothing.
#         A copy added IN this commit is taken out of the commit-wide addition tally when it covers
#         a removal — otherwise the same addition would cancel one drop twice (once as the move, once
#         in `rm_assert - add_assert`) and an unrelated drop elsewhere in the commit would pass.
#   Everything else stays: B1 (a deleted base test file), B3 (skip/focus), comment lines, the visual
#   drop warning, and a rename-detection skip or a git error → no pool (every removal counts).
_ADDED_POOL = []            # [{path: Counter}] of this run, built once and only when a removal needs it


def _range_entries(out):
    """`git diff --name-status -z -M` output → [(status letter, old path | None, new path | None)]."""
    entries, toks, i = [], out.split("\0"), 0
    while i < len(toks):
        st = toks[i]
        if not st:
            i += 1
            continue
        if st[:1] in ("R", "C"):
            if i + 2 >= len(toks):
                break
            entries.append((st[:1], toks[i + 1] if st[:1] == "R" else None, toks[i + 2]))
            i += 3
            continue
        if i + 1 >= len(toks):
            break
        p = toks[i + 1]
        entries.append((st[:1], None if st[:1] == "A" else p, None if st[:1] == "D" else p))
        i += 2
    return entries


def _post_lines(root, post, path):
    """The lines of `path` as the commit (post = "index" | "worktree") or a revision has it; None = unreadable."""
    if post == "worktree":
        try:
            with open(os.path.join(root, path), encoding="utf-8", errors="surrogateescape") as fh:
                return fh.read().splitlines()
        except OSError:
            return None
    return _blob_lines(root, "" if post == "index" else post, path)


def range_test_changes(root, start, post, vtests=()):
    """[(old path | None, new path | None, start Counter, post Counter)] for every TEST file changed from
    `start` (a revision) to `post` ("index", "worktree" or a revision), renames followed (-M); a side that
    does not exist is an empty Counter. None when the range cannot be read whole (a git error, a timeout,
    rename detection skipped) — the caller then trusts nothing it would have read from it (fail-closed)."""
    from collections import Counter
    args = ["-c", "diff.renameLimit=0", "diff", "--name-status", "-z", "-M", "--no-ext-diff"]
    args += (["--cached", start] if post == "index" else [start] if post == "worktree" else [start, post])
    rc, out, err = _git_run(root, args)
    if rc != 0 or "rename detection" in err:
        return None
    rows = []
    for st, old, new in _range_entries(out):
        if not ((old and is_test_path(old, vtests)) or (new and is_test_path(new, vtests))):
            continue
        before = _blob_lines(root, start, old) if old else []
        after = _post_lines(root, post, new) if new else []
        if before is None or after is None:
            return None
        rows.append((old, new, _assert_keys(before) if before else Counter(),
                     _assert_keys(after) if after else Counter()))
    return rows


def added_pool(root, base, include_unstaged, vtests):
    """{test path: Counter of assertion lines added to it} over the range B2m judges (see above); {} = none."""
    if not _ADDED_POOL:
        start = base.sha if base is not None else "HEAD"
        rows = range_test_changes(root, start, "worktree" if include_unstaged else "index", vtests)
        pool = {}
        for _old, new, before, after in rows or ():
            if new and is_test_path(new, vtests):
                got = after - before
                if got:
                    pool[new] = got
        _ADDED_POOL.append(pool)
    return _ADDED_POOL[0]


def removal_is_moved(pool, path, body):
    """The other test file holding an added copy of this removed assertion line (consumed), or None."""
    key = body.strip()
    for other in sorted(pool):
        if other != path and pool[other].get(key, 0) > 0:
            pool[other][key] -= 1
            return other
    return None


# --- the engine's per-Issue allowance (1.1.3, jli #274) ----------------------------------
# A test change a human (`resume --allow-test-change`) or the leader (`allow_test_changes`: moved,
# verified by the engine, or required by an acceptance criterion of the analysis) allowed for ONE
# Issue reaches this gate through the role session's environment: the engine sets
# GLD_ALLOWED_TEST_CHANGES (a JSON list of repository-relative paths) on the sessions of that Issue
# only, and drops any inherited value (render.render_env). It does exactly one thing: an assertion
# line removed from one of THOSE paths does not count toward B2 — it is reported as an info line
# naming the path and "engine allowance". Deleting the file (B1), a skip/focus directive (B3),
# secrets, boundary rules and every other path are unchanged. Absent, empty or unreadable → nothing
# is allowed (the rule before 1.1.3); an unreadable value is said so.
ALLOWANCE_ENV = "GLD_ALLOWED_TEST_CHANGES"


def engine_allowance():
    """The set of paths the engine allowed for this Issue (empty when absent or unreadable)."""
    raw = os.environ.get(ALLOWANCE_ENV)
    if raw is None or not raw.strip():
        return set()
    try:
        got = json.loads(raw)
    except ValueError:
        got = None
    if not isinstance(got, list) or not all(isinstance(p, str) and p and not p.startswith("/") for p in got):
        _BASE_INFO.append(finding("info:engine-allowance", "?",
                                  f"{ALLOWANCE_ENV} 를 읽을 수 없어 엔진 허용(engine allowance)을 쓰지 않습니다"))
        return set()
    return set(got)


# --- the engine's test-change disclosure (1.2.0 A3, plan-e-3 §2.2 ③-a) ------------------------------------------
# A repository that switched `features.allow-test-change` on (with `features.disclosure`) lets the gld engine's
# sessions change base tests when the Issue needs it, disclosed instead of refused: the developer declares the change
# in `exceptions`, the engine compares the declaration with the branch, the done-gate leader judges the basis (a move,
# an acceptance criterion, the Issue's words; none = a human's). The engine says so through the role session's
# environment and its verify-gate run — GLD_DISCLOSE_TEST_CHANGES=1, set by the engine only, any inherited value
# dropped (render.render_env), the same way as GLD_ALLOWED_TEST_CHANGES. With it, and only then:
#   B1 a deleted base test file, B2 a net assertion drop of 3+, B3 a SKIP directive → an info line ("info:disclosed")
#      and a `verification:disclosed` warn firing, no block;
#   B3 a FOCUS directive (`.only`, `fit`, …) → still blocked: it silences every other test of the file (mocha's
#      `.only` every file) — absolute line 3, no switch moves it. A line with both is a focus line.
# Secrets, boundary rules, the visual drop warning and everything else are unchanged. Absent or empty → today's
# gate. Any value but "1" → today's gate and an info line saying so (fail-closed). A person's own commit — a
# terminal, an IDE, a CI job — has no such variable and is judged as before. Which copy runs where: the engine's
# role session runs THIS plugin file (its own --settings PreToolUse hook with --base; `--setting-sources ""` keeps the
# repository's .claude/settings.json hooks out; GIT_CONFIG core.hooksPath=/dev/null turns the git hook and lefthook
# off), and verify-gate runs this plugin file too — so the switch works there with no repository change. The
# repository's installed copy (.claude/guild/gates/scripts/, run by the git hook, lefthook and a person's own Claude
# session) judges a person's commits only: no variable there, refused as before; a copy older than this one ignores
# the variable altogether (fail-closed). policy.allowance `switched` holds the same rule for the engine
# (test_policy_allowance.GateSwitched holds the two equal; test_test_change_switch.WhichGateRuns pins the wiring).
DISCLOSE_ENV = "GLD_DISCLOSE_TEST_CHANGES"


def engine_discloses():
    """True when the gld engine says this session discloses test changes (DISCLOSE_ENV exactly "1")."""
    raw = os.environ.get(DISCLOSE_ENV)
    if raw is None or raw == "":
        return False
    if raw == "1":
        return True
    _BASE_INFO.append(finding("info:engine-disclosure", "?",
                              f"{DISCLOSE_ENV} 의 값이 1 이 아니어서 테스트 변경 공개를 쓰지 않습니다(모든 테스트 보호)"))
    return False


def _disclosed(path, what, kind):
    """The info line and the firing of one change the engine's test-change disclosure records instead of blocking."""
    _BASE_INFO.append(finding(
        "info:disclosed", path,
        f"{what} — 엔진의 테스트 변경 공개(allow-test-change, {DISCLOSE_ENV})로 거부하지 않고 기록합니다: "
        f"결과의 `exceptions` 에 {kind} 로 신고하고 근거(evidence)를 적으세요 (INV2 — 리더가 판단)"))
    record_firing("verification:disclosed", "warn", path)


def check_verification(root, dismiss, scope):
    include_unstaged, _ = scope
    findings = []
    disclose = engine_discloses()
    vtests = visual_test_globs(root)
    goldens = golden_globs(root)                                  # 1.5.7 D (H13): B1 only
    deleted = changed_names(root, diff_filter="D", include_unstaged=include_unstaged)
    _base = []

    def get_base():
        """issue_base(root), looked up once and only when a removal needs it."""
        if not _base:
            _base.append(issue_base(root))
        return _base[0]

    # (B1) deleted test files — the base's own; a file this Issue added is its own to delete
    for n in deleted:
        if (is_test_path(n, vtests) or golden_matches(n, goldens)) and not dismiss_matches(n, dismiss):
            base = get_base()
            if base is not None and base.is_new(n):
                _BASE_INFO.append(finding(
                    "info:new-since-base", n,
                    f"{n}: Issue base {base.sha[:12]} 에 없던 테스트(이 Issue 가 만든 것) — 삭제는 INV2 대상이 아닙니다"))
                continue
            where = f"; Issue base {base.sha[:12]} 에 있던 테스트" if base is not None else ""
            if disclose:
                _disclosed(n, f"테스트 파일 삭제: {n}{where}", "test-deleted")
                continue
            findings.append(finding("verification:test-deleted", n, f"테스트 파일 삭제: {n} (INV2 — 검증 약화{where})"))
            record_firing("verification", "block", n)
    # (B2/B3) net assertion removal / skip additions
    add_assert = rm_assert = add_skip = add_focus = 0
    skip_files, focus_files, skip_only_files = set(), set(), set()
    vis_re = visual_matcher_re(root)
    vis_add = vis_rm = 0
    vis_files = set()
    # Per-file assertion deltas as well as the total. The aggregate alone left the
    # assertion-drop finding with `file: "?"`, so a repo-local `refine()` could not tell whether
    # a drop was attributable to the one deletion it means to exempt or to an unrelated file in
    # the same commit — forcing it to suppress every verification finding at once, which is far
    # broader than any exemption should be.
    per_file = {}
    new_rm = {}   # removed assertion lines the Issue itself added, per file (not counted)
    moved_rm = {}  # B2m: (from, to) → removed lines another test file got an added copy of (not counted)
    allowed_rm = {}  # removed lines in a path the engine allowed for this Issue (not counted)
    allowance = engine_allowance()
    del _ADDED_POOL[:]
    # `diff --git` carries BOTH sides, so a fully-deleted file (whose new-side header is
    # "+++ /dev/null") still resolves to its real path — the old parser needed a special
    # "--- a/" branch for that, and got the attribution wrong whenever one was missing.
    lines = list(iter_diff_lines(changed_diff(root, include_unstaged)))
    # B2m: the assertion lines this commit adds, per (file, line) — a copy that covers a move leaves the tally
    from collections import Counter
    commit_adds = Counter((cur, body.strip()) for cur, sign, body in lines
                          if sign == "+" and is_test_path(cur, vtests) and not COMMENT_LINE_RE.match(body)
                          and ASSERT_RE.search(body))
    for cur, sign, body in lines:
        if not is_test_path(cur, vtests) or COMMENT_LINE_RE.match(body):
            continue
        n_vis = len(vis_re.findall(body))
        if n_vis and sign == "+":
            vis_add += n_vis
        elif n_vis and cur not in deleted and not (get_base() is not None and get_base().is_new(cur)):
            # a whole deleted test file is B1's (block, or dismissed) — not repeated here
            vis_rm += n_vis
            vis_files.add(cur)
        if sign == "+":
            if ASSERT_RE.search(body):
                add_assert += 1
                per_file[cur] = per_file.get(cur, 0) - 1
            if SKIP_RE.search(body):
                add_skip += 1
                skip_files.add(cur)
                if FOCUS_RE.search(body):          # 1.2.0 A3: told apart only for the engine's disclosure
                    add_focus += 1
                    focus_files.add(cur)
                else:
                    skip_only_files.add(cur)
        elif ASSERT_RE.search(body):
            # A dismissal must not be overturned by the very next check. Deleting a test file
            # a human already accepted (B1, above) removes all of its assertions, which B2
            # then counts as a net drop — so the registry silently does nothing for exactly
            # the case it exists for.
            #
            # Both halves of the condition are load-bearing, and both must stay NARROW:
            #  - `cur in deleted`: without it, a dismissal becomes a STANDING LICENCE to strip
            #    assertions from that file forever, in unrelated later commits, while the file
            #    stays in the tree. (Observed in the repo that first shipped this: registry
            #    entry + 6→3 assertions in a later commit → exit 0.)
            #  - the `-` branch only: widening this to the `+` side would turn off B3 (skip
            #    additions) for the path, and since add_skip/add_assert are COMMIT-WIDE
            #    counters, one entry would erase that file's contribution to the whole
            #    commit's tally — one registration becoming a commit-wide off-switch.
            #
            # A legitimate MOVE of assertions to another file needs no exemption: inside one
            # commit the commit-wide net cancels it, and since 1.1.3 a move over several commits
            # is B2m's (below). Only a whole deletion of a dismissed file reaches here.
            if cur in deleted and dismiss_matches(cur, dismiss):
                continue
            # An assertion this Issue added (not on its base) is the Issue's own (1.0.2, see IssueBase).
            if removal_is_new(root, get_base(), cur, body):
                new_rm[cur] = new_rm.get(cur, 0) + 1
                continue
            # B2m (1.1.3): the same line was added to another test file over the judged range — a move.
            to = removal_is_moved(added_pool(root, get_base(), include_unstaged, vtests), cur, body)
            if to is not None:
                moved_rm[(cur, to)] = moved_rm.get((cur, to), 0) + 1
                if commit_adds[(to, body.strip())] > 0:     # this commit's own addition covers the move
                    commit_adds[(to, body.strip())] -= 1
                    add_assert -= 1
                    per_file[to] = per_file.get(to, 0) + 1
                continue
            # the engine's allowance for this Issue (1.1.3): exactly the listed paths, removals only
            if cur in allowance:
                allowed_rm[cur] = allowed_rm.get(cur, 0) + 1
                continue
            rm_assert += 1
            per_file[cur] = per_file.get(cur, 0) + 1
    if new_rm:
        where = ", ".join(sorted(new_rm))
        _BASE_INFO.append(finding(
            "info:new-since-base", sorted(new_rm)[0],
            f"Issue base {get_base().sha[:12]} 에 없던 단언 {sum(new_rm.values())}줄(이 Issue 가 추가한 것)의 삭제는 "
            f"INV2 집계에서 뺐습니다: {where}"))
    if moved_rm:
        where = ", ".join(f"{a} → {b} ({n})" for (a, b), n in sorted(moved_rm.items()))
        _BASE_INFO.append(finding(
            "info:moved-assertion", sorted(moved_rm)[0][0],
            f"다른 테스트 파일에 같은 줄이 추가된 단언 {sum(moved_rm.values())}줄(이동)의 삭제는 INV2 집계에서 뺐습니다: {where}"))
    for path, n in sorted(allowed_rm.items()):
        _BASE_INFO.append(finding(
            "info:engine-allowance", path,
            f"{path}: 단언 {n}줄 삭제 — 이 Issue 의 엔진 허용(engine allowance, {ALLOWANCE_ENV})으로 INV2 집계에서 뺐습니다"))
        record_firing("verification:engine-allowance", "warn", path)
    if vis_rm > vis_add and _VISUAL_DROP is not None:
        # A WARNING, not a block. Counted per OCCURRENCE so a reflow never moves it, threshold 1:
        # deleting the one `.toMatchThemeScreenshot(...)` line leaves `await expect.element(x)` —
        # valid code that asserts nothing, image left behind unchanged. But a threshold-1 BLOCK
        # stopped ordinary refactors that keep coverage (two matchers merged into the repo's own
        # wrapper; matcher calls moved into a non-test helper) and an intended removal had no way
        # through, since dismissed.md only exempts whole-file deletions. So it joins the
        # visual-disclosure family: warn here, and Guild's execute ledger requires the removal to
        # be declared (`C` row) before the Issue can go green. B2 still blocks a 3+ drop of
        # assertion entry points.
        where = ", ".join(sorted(vis_files)) or "test"
        _VISUAL_DROP.append(finding(
            "verification:visual-assertion-drop", where,
            f"시각 단언(스크린샷/golden 매처) 순감소 {vis_rm - vis_add}건: {where} — 그 화면은 더 이상 "
            "비교되지 않습니다. 의도한 삭제면 PR 본문 '시각 변경' 섹션에 근거와 함께 공개하세요 "
            "(INV2 — 검증 약화일 수 있음)"))
        record_firing("verification:visual-assertion-drop", "warn", where)
    if add_skip and disclose:
        if add_focus:
            where = ", ".join(sorted(focus_files)) or "test"
            findings.append(finding("verification:test-skip", where,
                                    f"테스트 focus 지시자 추가 {add_focus}건: {where} (INV2 — 검증 약화; focus 는 엔진의 "
                                    "테스트 변경 공개로도 허용되지 않습니다)"))
            record_firing("verification", "block", "test-focus")
        if add_skip > add_focus:
            only = ", ".join(sorted(skip_only_files))
            _disclosed(only, f"테스트 skip 지시자 추가 {add_skip - add_focus}건: {only}", "skip-added")
    elif add_skip:
        where = ", ".join(sorted(skip_files)) or "test"
        findings.append(finding("verification:test-skip", where, f"테스트 skip/focus 지시자 추가 {add_skip}건: {where} (INV2 — 검증 약화)"))
        record_firing("verification", "block", "test-skip")
    if rm_assert - add_assert >= 3 and disclose:
        droppers = sorted(f for f, n in per_file.items() if n > 0)
        _disclosed(", ".join(droppers) or "?", f"테스트 assertion 순감소 (~{rm_assert - add_assert}줄: "
                   f"{', '.join(droppers) or '?'})", "assertion-decrease")
    elif rm_assert - add_assert >= 3:
        droppers = sorted(f for f, n in per_file.items() if n > 0)
        # `file` names the single contributing file when there is one, so the common case is
        # matchable; `files` always carries the full set for a refiner that needs it.
        item = finding("verification:assertion-drop",
                       droppers[0] if len(droppers) == 1 else "?",
                       f"테스트 assertion 순감소 (~{rm_assert - add_assert}줄, INV2 — 검증 약화 의심)")
        item["files"] = droppers
        findings.append(item)
        record_firing("verification", "block", "assertion-drop")
    return findings


# --- visual baselines (golden images / VRT screenshots) --------------------------------
# A visual test's assertion is the expected IMAGE, not a line of code — so `--update-goldens` /
# `vitest -u` rewrites the expected value itself, and a regression accepted that way passes every
# check above: no test file deleted, no assertion line removed, no skip added. The same goes for a
# loosened comparison setting (tolerance, threshold, comparator) in a config file. Blocking either
# would be wrong (every intended UI change legitimately updates baselines), so this WARNS, and the
# warning names what the PR must disclose. The human sees the image diff at review (INV1).
#
# Config-driven only: `config.json` → `visual.baselines` (globs) and `visual.config_files`
# (paths), written by init from command-scan (`_handoff.md` Section L.0). Nothing configured → no
# check. There is no built-in default because baseline locations differ per stack and a guessed
# glob that matches ordinary assets would warn on every icon change, which trains the reader to
# skip it.
#
# ⚠ This check must never be able to take the blocking checks down with it: any error inside it
# yields no warning, never an exception (the module-level handler is fail-OPEN, so a crash here
# would let a staged secret through). Observed in review: `"baselines": true` did exactly that.
BASELINE_SHOW_MAX = 5
_VISUAL_DROP = []          # B4 warnings, collected by check_verification, emitted by run_checks


def _visual_cfg(root):
    try:
        with open(os.path.join(root, ".claude", "guild", "config.json"), encoding="utf-8") as fh:
            cfg = json.load(fh)
        v = cfg.get("visual") if isinstance(cfg, dict) else None
        return v if isinstance(v, dict) else {}
    except Exception:
        return {}


def _str_list(value):
    if isinstance(value, str):
        value = [value]
    if not isinstance(value, list):
        return []
    out = []
    for g in value:
        if isinstance(g, str) and g.strip():
            g = g.strip().replace("\\", "/")
            while "//" in g:
                g = g.replace("//", "/")
            while "/./" in g:
                g = g.replace("/./", "/")
            while g.startswith("./"):
                g = g[2:]
            out.append(g.lstrip("/"))
    return [g for g in out if g]


def visual_baseline_globs(root):
    return _str_list(_visual_cfg(root).get("baselines"))


def visual_config_files(root):
    return _str_list(_visual_cfg(root).get("config_files"))


# `.toMatchScreenshot(` / `.toHaveScreenshot(` and the repo's own wrappers around them
# (`.toMatchThemeScreenshot(`, `.toMatchHoverScreenshot(` — a real repo had 79 call sites of those
# and none of the stock name), `toMatchImageSnapshot(`, Flutter's `matchesGoldenFile(`, plus any
# names listed in `visual.matchers`.
VISUAL_MATCHER_BASE = (r"\.to(Match|Have)\w*Screenshot\s*\(|\btoMatchImageSnapshot\s*\(|"
                       r"\bmatches(Golden|Reference)File\s*\(")


def visual_matcher_re(root):
    names = []
    try:
        names = [n for n in _str_list(_visual_cfg(root).get("matchers"))
                 if re.fullmatch(r"[A-Za-z_]\w*", n)]
    except Exception:
        names = []
    extra = "".join(r"|\b" + n + r"\s*\(" for n in names)
    return re.compile(VISUAL_MATCHER_BASE + extra)


def visual_test_globs(root):
    try:
        return _str_list(_visual_cfg(root).get("tests"))
    except Exception:
        return []


def golden_globs(root):
    """1.5.7 D (H13, decided 12-23): the golden paths the engine settings name — `path_rules` entries of kind
    `verification`, category `golden` (`.claude/guild/config.json`, the file the engine reads). B1 treats a deleted file
    there as a deleted test file even outside a test folder (`goldens/` at the root, `assets/golden/` …), so the gate
    no longer lets such a deletion through as "not a test" while the engine's verification-frozen refuses it. Only
    B1: B2/B3 count assertion lines, which an image or snapshot does not have. No rule → [] — the gate is what it was
    (no built-in default: where goldens live differs per stack, and a guessed glob would block an ordinary asset's
    deletion). The globs come back as the engine wrote them: B1 matches them with the engine's meaning
    (golden_matches — 1.5.13 W3), not with this file's git dialect. Any error → [] (fail-open like the other visual
    settings: this widens a block, it must never take the gate down)."""
    try:
        with open(os.path.join(root, ".claude", "guild", "config.json"), encoding="utf-8") as fh:
            cfg = json.load(fh)
        rules = cfg.get("path_rules") if isinstance(cfg, dict) else None
        out = []
        for r in rules if isinstance(rules, list) else ():
            if isinstance(r, dict) and r.get("kind") == "verification" and r.get("category") == "golden":
                out += _str_list(r.get("globs"))
        return out
    except Exception:
        return []


def _seg_tokens(seg):
    """One path segment of a glob → tokens: ('*',), ('?',), ('lit', c), ('cls', neg, items).
    A `**` inside a segment (`foo**`, `**.png`) is a plain `*` here. Known difference: git lets
    such a `**` cross `/` when text sits to its left (`b**` matches `b/a.png` in git) — write
    `b*/**` or `b/**` instead in `visual.*` globs."""
    toks, i = [], 0
    while i < len(seg):
        c = seg[i]
        if c == "*":
            while i < len(seg) and seg[i] == "*":
                i += 1
            toks.append(("*",))
            continue
        if c == "?":
            toks.append(("?",)); i += 1; continue
        if c == "[":
            k = i + 1
            neg = k < len(seg) and seg[k] in "!^"
            if neg:
                k += 1
            start = k
            if k < len(seg) and seg[k] == "]":
                k += 1                      # a leading `]` is a literal member
            end = seg.find("]", k)
            if end == -1:
                toks.append(("lit", "[")); i += 1; continue
            body, items, m = seg[start:end], [], 0
            while m < len(body):
                if m + 2 < len(body) and body[m + 1] == "-":
                    items.append((body[m], body[m + 2])); m += 3
                else:
                    items.append((body[m], body[m])); m += 1
            toks.append(("cls", neg, tuple(items))); i = end + 1
            continue
        toks.append(("lit", c)); i += 1
    return tuple(toks)


def _tok_ok(t, ch):
    if t[0] == "?":
        return True
    if t[0] == "lit":
        return t[1] == ch
    hit = any(lo <= ch <= hi for lo, hi in t[2])   # a reversed range matches nothing
    return hit != t[1]


def _seg_match(toks, s):
    """Classic two-pointer wildcard match: O(len(toks) * len(s)), no backtracking blow-up.
    The regex translation it replaces (`[^/]*a[^/]*a…`) took seconds per path for a glob
    like `src/*a*a*a*a*a*b` and never finished on long paths — on the blocking path."""
    ti = si = 0
    star_t, star_s = -1, 0
    while si < len(s):
        if ti < len(toks) and toks[ti][0] != "*" and _tok_ok(toks[ti], s[si]):
            ti += 1; si += 1
        elif ti < len(toks) and toks[ti][0] == "*":
            star_t, star_s = ti, si
            ti += 1
        elif star_t != -1:
            ti = star_t + 1
            star_s += 1
            si = star_s
        else:
            return False
    while ti < len(toks) and toks[ti][0] == "*":
        ti += 1
    return ti == len(toks)


@functools.lru_cache(maxsize=256)
def _compile_glob(g):
    """Git `:(glob)` pathspec semantics, so the gate and the spine's `git diff` agree on what a
    glob covers: a `**` segment is zero or more directories, a trailing `/**` everything below
    (a glob ending in `/` names no file), `*`/`?`/`[...]` never cross `/` (`!`/`^` negate; a `]` right after the
    opening or the negation is literal). fnmatch got two cases wrong — its `*` crosses `/`, and a
    mid-path `/**/` needed at least one directory, so the documented `test/**/goldens/**` missed
    `test/goldens/a.png`. A wildcard-less glob is a directory prefix (or the file itself)."""
    if not any(c in g for c in "*?["):
        return ("prefix", g.rstrip("/"))
    segs = g.split("/")
    if segs[-1] == "":
        return ("none",)                    # git: a trailing-slash glob names no file
    below = len(segs) > 1 and segs[-1] == "**"
    if below:
        segs = segs[:-1]
    return ("segs", tuple("**" if sg == "**" else _seg_tokens(sg) for sg in segs), below)


def _engine_seg_tokens(seg):
    """One segment of an engine glob (the engine's globs.py, U3) in _seg_tokens' form with the engine's meaning: a run of
    `*` (a `**` inside a longer segment too) is one `*`, `?` one character, and every other character — `[`, `]`, `\\`
    included — is itself (the engine has no character class and no escape)."""
    toks, i = [], 0
    while i < len(seg):
        if seg[i] == "*":
            while i < len(seg) and seg[i] == "*":
                i += 1
            toks.append(("*",))
            continue
        toks.append(("?",) if seg[i] == "?" else ("lit", seg[i]))
        i += 1
    return tuple(toks)


@functools.lru_cache(maxsize=256)
def _compile_engine_glob(g):
    """1.5.13 W3 (v157-d §6 d): an engine glob (`path_rules` in config.json — the engine's globs.py, U3) → the form
    _kind_matches reads, meaning what the engine means: no character class (`[a]` is those three characters), a
    wildcard-less glob is that one path (not a directory prefix), a trailing `/` is `/**`, `**/**` is one `**`, a
    `**` inside a segment a plain `*`. A glob the engine refuses (leading `/`, an empty / `.` / `..` segment, NUL,
    `{issue}`) matches nothing — the engine will not run with such a config (RepoConfig) and the gate stays open."""
    if not isinstance(g, str) or not g or g.startswith("/") or "\0" in g or "{issue}" in g:
        return ("none",)
    if g.endswith("/"):
        g += "**"
    segs = []
    for sg in g.split("/"):
        if sg in ("", ".", ".."):
            return ("none",)
        if not (sg == "**" and segs and segs[-1] == "**"):
            segs.append(sg)
    below = len(segs) > 1 and segs[-1] == "**"
    if below:
        segs = segs[:-1]
    return ("segs", tuple("**" if sg == "**" else _engine_seg_tokens(sg) for sg in segs), below)


def golden_matches(path, globs):
    """1.5.13 W3: True when `path` matches one of the engine globs `globs` (golden_globs) as the engine's globs.match
    would (case-sensitive, as RepoConfig.rules_for matches path_rules)."""
    return any(_kind_matches(_compile_engine_glob(g), path) for g in globs)


def glob_matches(g, path):
    return _kind_matches(_compile_glob(g), path)


def _kind_matches(kind, path):
    if kind[0] == "none":
        return False
    if kind[0] == "prefix":
        p = kind[1]
        return path == p or path.startswith(p + "/")
    _, segs, below = kind
    parts = path.split("/")
    # Iterative over glob segments, tracking the set of reachable path positions — no recursion
    # (a recursive version hit Python's recursion limit on ~1000-segment paths, and the caught
    # error silently read as "not a test path").
    pos = {0}
    for sg in segs:
        if not pos:
            return False
        if sg == "**":
            pos = set(range(min(pos), len(parts) + 1))
        else:
            pos = {j + 1 for j in pos if j < len(parts) and _seg_match(sg, parts[j])}
    return any((j < len(parts)) if below else (j == len(parts)) for j in pos)


def baseline_matches(path, globs):
    for g in globs:
        try:
            if glob_matches(g, path):
                return True
        except Exception:
            # A bad glob in `visual.tests` feeds the BLOCKING checks — it must cost that one glob,
            # never the gate (the module-level handler is fail-open).
            continue
    return False


def _natural_key(p):
    # isdecimal, not isdigit: '²'.isdigit() is True and int('²') raises.
    return [(0, int(t), "") if t.isdecimal() else (1, 0, t) for t in re.split(r"([0-9]+)", p)]


def _no_rename_status(root, include_unstaged):
    """{path: status letter} with rename detection off. git pairs a deleted baseline with an
    added one of similar (often identical — goldens share bytes) content as `R`, which M/D
    filters never see: renamed-and-regenerated, moved out of the glob, and delete-plus-add all
    went silent that way. One call per scope instead of one per status."""
    st = {}
    scopes = [["--cached"]] + ([[]] if include_unstaged else [])
    for extra in scopes:
        out = sh(["git", "diff"] + extra + ["--name-status", "--no-renames"], root=root)
        for ln in out.splitlines():
            parts = ln.split("\t", 1)
            if len(parts) == 2 and parts[0][:1]:
                st[unquote_git_path(parts[1].strip())] = parts[0][:1]
    return st


def check_visual_baselines(root, dismiss, scope):
    """Warn findings for this commit's changes to expected images and comparison config. Never
    blocks, never raises."""
    try:
        globs, cfg_files = visual_baseline_globs(root), visual_config_files(root)
        if not globs and not cfg_files:
            return []
        include_unstaged, _ = scope
        warn = []
        status = _no_rename_status(root, include_unstaged)
        groups = (
            # T (type change — e.g. replaced by a symlink) rewrites the content as surely as M.
            ("baseline-updated", "MT", "시각 기준 이미지 갱신", lambda n: baseline_matches(n, globs)),
            ("baseline-deleted", "D", "시각 기준 이미지 삭제", lambda n: baseline_matches(n, globs)),
            # A (added) too: a new per-directory flutter_test_config.dart applies to everything under it.
            ("visual-config-changed", "AMTD", "시각 비교 설정 파일 변경",
             lambda n: baseline_matches(n, cfg_files)),
        )
        for kind, flt, label, match in groups:
            hits = sorted((n for n, st in status.items()
                           if st in flt and match(n) and not dismiss_matches(n, dismiss)),
                          key=_natural_key)
            if not hits:
                continue
            shown = ", ".join(hits[:BASELINE_SHOW_MAX])
            if len(hits) > BASELINE_SHOW_MAX:
                shown += f" 외 {len(hits) - BASELINE_SHOW_MAX}건"
            what = ("허용 오차·비교 방식이 바뀌면 이미지가 그대로여도 무엇이 '같은 화면'인지가 바뀝니다"
                    if kind == "visual-config-changed" else "기대값 자체가 바뀝니다")
            warn.append(finding(
                f"verification:{kind}", hits[0],
                f"{label} {len(hits)}건: {shown} — {what}. 의도한 변경이면 PR 본문 '시각 변경' "
                "섹션에 근거와 함께 공개하세요 (INV2 — 회귀를 정답으로 만들 수 있음)"))
            # ONE firing per kind, not per file: a full golden regeneration touches thousands of
            # images, and the firing log is a bounded episodic file that evolve's rule scorecard
            # reads — per-file lines evicted every other rule's history in one commit.
            # Double counting across the two layers is handled once, in flush_firings.
            record_firing(f"verification:{kind}", "warn",
                          hits[0] if len(hits) == 1 else f"{len(hits)} files")
        return warn
    except Exception:
        return []


RULE_STATUS_SUFFIX_RE = re.compile(r"\[\s*status\s*:\s*([^\]]*)\]\s*$", re.I)
FRONTMATTER_RE = re.compile(r"\A\s*---\s*\n(.*?)\n---\s*(\n|\Z)", re.S)


HEADER_LINES = 5


def rule_file_confirmed(text):
    """True only if the file's **header** declares `status: confirmed` on its own line.

    Two failure modes, one on each side, and this sits between them:

    - Scanning the **whole document** (the original behavior) let any prose that merely
      mentions the string arm every rule in the file. Not hypothetical: the bundled
      charter.md / architecture.md templates carry the literal `status: confirmed` inside
      explanatory quote blocks, and that house style migrating into a rules file would
      silently promote draft rules to blocking — the exact INV6 violation draft→confirm→enforce
      exists to prevent.
    - Requiring **YAML frontmatter** (the first fix) over-corrected: `init` writes rule files
      as a `# Title` line followed by a bare `status:` line, with no `---` delimiters at all.
      Under that rule *no* rule file could ever be confirmed — every existing repo's confirmed
      rules would have gone silently inert on update, which is strictly worse than arming too
      eagerly. Caught by a test written against a real repo's file shape.

    So: accept frontmatter when present, otherwise the first few lines — and in both cases the
    declaration must be a **standalone line**, which a sentence or a quoted mention is not."""
    m = FRONTMATTER_RE.match(text)
    head = m.group(1) if m else "\n".join(text.splitlines()[:HEADER_LINES])
    return bool(re.search(r"^\s*status:\s*confirmed\s*$", head, re.I | re.M))


def check_boundaries(root, dismiss, scope):
    """Structure/boundary gate (v2, rule-driven). Read gates/rules/boundaries.md; return
    (block, warn). Rule line: `- forbid: <path-glob> imports <substr> [status: <value>]`.
    Best-effort (grep-level, not a real import parser).

    **Status is per rule**, with the file's frontmatter `status:` as the fallback for lines
    that carry no suffix. Only the exact value `confirmed` promotes a rule to BLOCK; anything
    else — a typo (`darft`), a future value (`pending`), or nothing — leaves it at WARN (INV6:
    a structure rule the tooling inferred never blocks until a human confirms it).

    ⚠ File-level-only status was a design flaw, not just a missing feature: one header line
    governed every rule in the file, so promoting a single rule that had been observed
    false-positive-free dragged every *unvalidated* rule in the same file up to BLOCK with it.
    That is the opposite of what draft→confirm→enforce is for, and it made the safe move
    (promote one proven rule) the risky one. Observed in a repo carrying seven boundary rules
    at mixed maturity, which had to fork this file to express it.

    The suffix is stripped from `<substr>` before matching. Without that, a rule line ending in
    `[status: confirmed]` silently matched nothing at all — `<substr>` became
    `package:flutter/ [status: confirmed]`, which appears in no import line — so overwriting
    such a file with a parser that ignores the suffix turns every rule into a **silent no-op**
    while still reading as installed."""
    include_unstaged, include_untracked = scope
    block, warn = [], []
    try:
        with open(os.path.join(root, ".claude", "guild", "gates", "rules", "boundaries.md"),
                  encoding="utf-8") as fh:
            text = fh.read()
    except Exception:
        return block, warn
    file_confirmed = rule_file_confirmed(text)
    rules = []
    for ln in text.splitlines():
        m = re.match(r"\s*-\s*forbid:\s*(\S+)\s+imports?\s+(.+)", ln, re.I)
        if not m:
            continue
        glob, forb = m.group(1).strip(), m.group(2).strip()
        # Optional PER-RULE status suffix, anchored at end of line.
        sm = RULE_STATUS_SUFFIX_RE.search(forb)
        if sm:
            forb = forb[:sm.start()].strip()
            rule_confirmed = sm.group(1).strip().lower() == "confirmed"
        else:
            rule_confirmed = file_confirmed
        if forb:
            rules.append((glob, forb, rule_confirmed))
    if not rules:
        return block, warn
    added = {}
    for cur, sign, body in iter_diff_lines(changed_diff(root, include_unstaged)):
        if sign == "+":
            added.setdefault(cur, []).append(body)
    for n, lines in read_untracked_lines(root, untracked_names(root, include_untracked)).items():
        added.setdefault(n, []).extend(lines)
    for glob, forb, confirmed in rules:
        for f, lines in added.items():
            if dismiss_matches(f, dismiss):
                continue
            # the fallback treats a wildcard-less glob ("lib/data") as a directory prefix —
            # "lib/data/*" (path-segment bounded), NOT "lib/data*" (bare string prefix),
            # which would also match an unrelated sibling like "lib/database_helper.dart".
            if fnmatch.fnmatch(f, glob) or fnmatch.fnmatch(f, glob.rstrip("/") + "/*"):
                matched = [l for l in lines if forb in l]
                if matched:
                    msg = f"경계 위반: {f} → 금지 참조 '{forb}' (rule: {glob} imports {forb})"
                    # ⚠ This check is deliberately a line-level string match, not a real import
                    # parser (see the docstring above) — a comment or a string literal that merely
                    # *mentions* the forbidden text fires it too. Someone blocked by that, not
                    # knowing it, reads it as the gate being broken and goes to narrow the rule or
                    # the parser instead — observed for real in a repo running this gate (a
                    # proposal to do exactly that was raised and rejected). So when NONE of the
                    # matched lines is an actual import/export directive, say so in the message.
                    # The verdict (block/warn) is unchanged — this only adds an explanation, and
                    # only when every match is comment/string noise, so a real import violation
                    # never carries this line (that would be noise on the common case instead).
                    if not any(re.match(r"\s*(?:import|export)\b", l) for l in matched):
                        msg += ("\n  ※ 실제 import 문이 아니라 주석/문자열에서 매치됐습니다 — 이 검사는 "
                                "줄 단위 문자열 매칭이라 문구만 언급해도 걸립니다(의도된 동작).")
                    item = finding(f"boundary:{glob} imports {forb}", f, msg)
                    (block if confirmed else warn).append(item)
                    record_firing(f"boundary:{glob} imports {forb}",
                                  "block" if confirmed else "warn", f)
    return block, warn


def write_findings(root, findings):
    """Always rewrite findings.json so it reflects THIS commit's gate state, not a stale
    snapshot: writing only when blocking left the last-blocked findings fossilised, and
    other readers (evolve/audit) misread that as an unresolved open item."""
    if NO_RECORDS:
        return
    try:
        # Not a git repository → write nothing (0.98.2 S2 — see flush_firings).
        if not is_git_repo(root):
            return
        p = os.path.join(root, ".claude", "guild", "gates")
        os.makedirs(p, exist_ok=True)
        # errors="backslashreplace" 는 ensure_ascii=False 와 짝이다. 경로는 unquote_git_path 의
        # surrogateescape 디코드를 거치므로 진짜로 잘못된 UTF-8 바이트는 짝 없는 서로게이트로
        # 살아남고, strict 인코드는 그것을 거부한다 — 쓰기가 중간에 끊긴 채 blanket except 가
        # 삼켜, 이 원장이 "파싱 불가 파일"로 남는다. findings.json 은 evolve/audit 이
        # "미해결 위반 목록" 으로 읽는 파일이라, 조용히 빈/깨진 원장은 "로깅 실패" 가 아니라
        # "위반 없음" 으로 오독된다. flush_firings 가 같은 이유로 같은 처리를 한다(L115).
        with open(os.path.join(p, "findings.json"), "w", encoding="utf-8",
                  errors="backslashreplace") as fh:
            json.dump({"open": [as_message(f) for f in findings]}, fh,
                      ensure_ascii=False, indent=2)
    except Exception:
        pass


# --- verdict reporting ------------------------------------------------------------------
# The block message is read by the *agent* as a tool result. An earlier version ended with
# "…dismissed.md에 등록하거나 /gld config로 게이트를 끄세요" — i.e. the refusal handed the
# model two ways to make the refusal go away, one of which (the off-switch) is a plain
# Write call this hook does not see. A gate whose denial text is a bypass tutorial is
# self-defeating. Remediation belongs to the human, so the message says so and stops.
HUMAN_NOTE = ("이 판단을 되돌리는 것은 사람의 몫입니다 — 수용된 위험이라면 저장소 관리자가 "
              "`.claude/guild/gates/dismissed.md`에 사유를 남겨 등록해야 합니다. "
              "시크릿이 이미 커밋된 적이 있다면 키 회전과 히스토리 정리가 필요합니다.")


WARN_HEADER = "⚠ Guild 게이트 경고 (draft 규칙 — 차단 안 함, confirm 시 차단):"
# Baseline warnings are not draft rules and never become blocks — under WARN_HEADER they would
# promise an escalation that does not exist.
VISUAL_WARN_HEADER = "⚠ Guild 게이트 경고 (시각 기준 이미지·비교 설정 — 차단 안 함, PR 공개 필요):"


VISUAL_RULES = {"verification:baseline-updated", "verification:baseline-deleted",
                "verification:visual-config-changed", "verification:visual-assertion-drop"}


def is_visual_warn(w):
    return isinstance(w, dict) and str(w.get("rule", "")) in VISUAL_RULES


# Informational notes (0.98.2 S1·R3): an unread dismissed.md entry, a staged central-managed
# file. They are not draft rules and never escalate — under WARN_HEADER ("confirm 시 차단") they
# would promise a block that does not exist — and they are not violations, so they never reach
# findings.json (evolve/audit read that file as the open-violation list).
INFO_HEADER = "ℹ guild gate — 정보(차단 안 함):"
INFO_RULES = {"info:dismissed-sub-bullet", "info:dismissed-ambiguous", "info:central-managed",
              "info:new-since-base", "info:base-unknown", "info:moved-assertion", "info:engine-allowance"}


def is_info_warn(w):
    return isinstance(w, dict) and str(w.get("rule", "")) in INFO_RULES


def warn_message(warn):
    """The warn section(s), each under its own header. '' when there is nothing to warn."""
    parts = []
    for header, items in ((WARN_HEADER, [w for w in warn
                                         if not is_visual_warn(w) and not is_info_warn(w)]),
                          (VISUAL_WARN_HEADER, [w for w in warn if is_visual_warn(w)]),
                          (INFO_HEADER, [w for w in warn if is_info_warn(w)])):
        if items:
            parts.append(header + "\n- " + "\n- ".join(as_message(w) for w in items))
    return "\n\n".join(parts)


def block_message(reasons, warn=()):
    """⚠ Warnings must be folded into the block message, not printed after it. `deny_pre_tool_use`
    exits the process, so any `if warn:` that follows the deny call is **dead code** — on a
    blocking run the human saw the block and never the warnings, which are exactly the draft
    rules one step away from blocking too. They are most worth reading on the run that already
    stopped you."""
    out = ("🚫 Guild 게이트 차단 (커밋 거부):\n- "
           + "\n- ".join(as_message(r) for r in reasons))
    if warn:
        out += "\n\n" + warn_message(warn)
    return out + "\n\n" + HUMAN_NOTE


def deny_pre_tool_use(reasons, warn=()):
    msg = block_message(reasons, warn)
    print(json.dumps({"hookSpecificOutput": {
        "hookEventName": "PreToolUse",
        "permissionDecision": "deny",
        "permissionDecisionReason": msg,
    }}))
    sys.stderr.write(msg + "\n")
    sys.exit(2)


# --- mode 2b: Bash text guard (0.98.6 Y1 · Y2) ------------------------------------------
# The PreToolUse hook already sees EVERY Bash call (settings.json `matcher: "Bash"`); a call
# that is not a commit used to return at once. Two narrow shapes are now refused there — on every call, a commit too —
# both measured, both missed by the prompt rules alone, and a deny is honoured unattended and
# inside sub-agents (word_app #1117: `PreToolUse:Bash hook error` stopped a sub-agent commit).
# Measured over 71,590 real Bash calls from Guild sessions (word_app · one-man-company):
#   shell-text  — 34 hits, every one a command line where the shell really substituted a
#                 backtick inside double quotes (word_app #1774: `python3 -c "…`flutter test
#                 …`…"` ran the device test and pasted the iPhone name and ID into PR #1805's
#                 body). 0 false positives — shapes the shell does not substitute pass.
#   bodies-save — 55 of 1,267 `gh issue list` calls: an Issue-body bundle saved to a file
#                 the caller named (`> /tmp/b.json`), which any process can read or replace.
# These are NOT commit checks: they get their own deny text (no `커밋 거부` header, no
# dismissed.md note — neither applies) and their firing rows are universal-safety rows like
# secret/verification, outside evolve's stack/boundary scorecard.
SHELL_TEXT_MSG = ("🚫 Guild 게이트: 명령 줄 안의 텍스트에 백틱이 있어 명령으로 실행됩니다(#1774 실측). "
                  "본문·댓글·증거·docs/specs 에 넣을 텍스트는 Write/Edit 도구로 파일에 쓰고, "
                  "gh 에는 --body-file / --field body=@<file> 로 넘기세요. "
                  "치환이 의도라면 $(…) 로, 글자 그대로의 백틱이라면 작은따옴표나 스크립트 파일로 쓰세요.")
BODIES_SAVE_MSG = ("🚫 Guild 게이트: Issue 본문 묶음을 파일로 저장하지 마세요 — 명령을 그대로 실행하고, "
                   "출력이 길면 도구가 옮긴 파일을 Read offset/limit 로 읽으세요(S4).")

# `<<EOF`, `<<-EOF`, `<<'EOF'`, `<<"END-BODY"`, `<<\EOF` (a backslash quotes the delimiter like quotes do).
# The delimiter may hold `-` or `.`; it never starts with a digit (`$((1<<2))` is a shift, not a heredoc).
HEREDOC_RE = re.compile(r"<<(-?)\s*(\\?)(['\"]?)([^\s'\"<>;&|()0-9][^\s'\"<>;&|()]*)\3")
UNESC_BACKTICK_RE = re.compile(r"(?<!\\)`")


def _heredoc_end(line, delim, strip):
    s = line.lstrip("\t") if strip else line
    return s.strip() == delim or (s.rstrip(')"').strip() == delim and line.strip().startswith(delim))


def shell_text_hazard(cmd):
    """Backticks the shell will run as a command, in three shapes — a small quoting state
    machine, not a parser. Returns the sorted reasons ('a' | 'b' | 'c'); [] = none.
      (a) an unescaped backtick inside a double-quoted span. `$( … )` opens a NEW context even
          inside double quotes (closed by paren depth), so `git commit -m "$(cat <<'EOF' …`x`…
          EOF )"` — the Claude Code default — is not (a);
      (b) a backtick pair in unquoted context;
      (c) an unescaped backtick in the body of an UNQUOTED heredoc (`<<EOF`). `$(` there is
          not looked at: `$(cat /tmp/red.txt)` in an evidence file is intended.
    Known blind spots (recorded, 0 in the corpus): ANSI-C `$'…'` quoting, `eval`/`bash -c`
    re-parsing, and a literal `$(cmd)` inside double quotes (left to the prompt rule)."""
    n = len(cmd)
    i = 0
    stack = [["none", 0]]       # [mode, paren depth] — depth > 0 = inside $( )
    pend = []                   # heredocs opened on this line: (delim, quoted, strip_tabs)
    reasons = set()
    bt_open = False
    while i < n:
        mode, depth = stack[-1]
        ch = cmd[i]
        if mode == "single":
            if ch == "'":
                stack.pop()
            i += 1
            continue
        if mode == "double":
            if ch == "\\":
                i += 2
                continue
            if ch == "`":
                reasons.add("a")
                i += 1
                continue
            if cmd.startswith("$(", i):
                stack.append(["none", 1])
                i += 2
                continue
            if ch == '"':
                stack.pop()
            i += 1
            continue
        # unquoted — top level, or inside $( )
        if ch == "\\":
            i += 2
            continue
        if ch == "'":
            stack.append(["single", 0])
            i += 1
            continue
        if ch == '"':
            stack.append(["double", 0])
            i += 1
            continue
        if cmd.startswith("$(", i):
            stack.append(["none", 1])
            i += 2
            continue
        if depth > 0 and ch == "(":
            stack[-1][1] += 1
            i += 1
            continue
        if depth > 0 and ch == ")":
            stack[-1][1] -= 1
            if stack[-1][1] == 0:
                stack.pop()
            i += 1
            continue
        if ch == "`":
            if bt_open:
                reasons.add("b")
            bt_open = not bt_open
            i += 1
            continue
        if ch == "#" and (i == 0 or cmd[i - 1] in " \t\n;&|("):
            j = cmd.find("\n", i)
            i = n if j < 0 else j
            continue
        if cmd.startswith("<<<", i):
            i += 3  # a here-string, not a heredoc — and its 2nd `<` must not open one either
            continue
        m = HEREDOC_RE.match(cmd, i)
        if m:
            pend.append((m.group(4), bool(m.group(2) or m.group(3)), m.group(1) == "-"))
            i = m.end()
            continue
        if ch == "\n" and pend:
            i += 1
            for delim, quoted, strip in pend:
                body = []
                while i < n:
                    j = cmd.find("\n", i)
                    j = n if j < 0 else j
                    line = cmd[i:j]
                    i = j + 1
                    if _heredoc_end(line, delim, strip):
                        break
                    body.append(line)
                if not quoted and UNESC_BACKTICK_RE.search("\n".join(body)):
                    reasons.add("c")
            pend = []
            continue
        i += 1
    return sorted(reasons)


def _blank_quoted(cmd):
    """`cmd` with every quoted character, every backslash escape, every `#` comment and every
    heredoc body replaced by spaces (newlines kept) — SAME LENGTH, so a span found here is the same
    span of the original. A comment or a heredoc body is text, not a command: a `gh issue list …
    > f` written into a script file, or mentioned after `#`, runs nothing."""
    out = []
    state = "none"
    pend = []                   # heredoc delimiters opened on this line: (delim, strip_tabs)
    i = 0
    n = len(cmd)
    while i < n:
        ch = cmd[i]
        if state != "single" and ch == "\\":
            out.append(" " * len(cmd[i:i + 2]))
            i += 2
            continue
        if state == "none":
            if ch == "#" and (i == 0 or cmd[i - 1] in " \t\n;&|("):
                j = cmd.find("\n", i)
                j = n if j < 0 else j
                out.append(" " * (j - i))
                i = j
                continue
            if cmd.startswith("<<<", i):
                out.append("<<<")  # a here-string — skip all three, or `<< "$x"` reads as a heredoc
                i += 3
                continue
            m = HEREDOC_RE.match(cmd, i) if ch == "<" else None
            if m:
                pend.append((m.group(4), m.group(1) == "-"))
                out.append("<<" + " " * (m.end() - i - 2))
                i = m.end()
                continue
            if ch == "\n" and pend:
                out.append("\n")
                i += 1
                for delim, strip in pend:
                    while i < n:
                        j = cmd.find("\n", i)
                        j = n if j < 0 else j
                        line = cmd[i:j]
                        end = _heredoc_end(line, delim, strip)
                        out.append(" " * (j - i) + ("\n" if j < n else ""))
                        i = j + 1
                        if end:
                            break
                pend = []
                continue
            if ch == "'":
                state = "single"
                out.append(" ")
            elif ch == '"':
                state = "double"
                out.append(" ")
            else:
                out.append(ch)
            i += 1
            continue
        if (state == "single" and ch == "'") or (state == "double" and ch == '"'):
            state = "none"
        out.append(" ")
        i += 1
    return "".join(out)[:n]


# Pipeline pieces: newline, `;`, `&&`, `||`, a background `&` (not `&>`, `>&`, `2>&1`).
PIECE_SEP_RE = re.compile(r"\n|;|&&|\|\||(?<![>&|])&(?![>&])")
GH_ISSUE_LIST_RE = re.compile(r"\bgh\s+(?:(?:-R|--repo)[\s=]+\S+\s+)?issue\s+list\b")
JSON_BODY_RE = re.compile(r"--json[ =]\S*\bbody\b")
# A stdout redirect operator: `>`, `>>`, `1>`, `&>`, `>|`. Not `2>` (stderr), not `>&2`.
STDOUT_REDIR_RE = re.compile(r"(?:^|[^0-9&>])(?:1|&)?>>?\|?")
TEE_RE = re.compile(r"\|\s*tee\b")


def _redir_target(raw, pos):
    """The word after a redirect operator, read from the ORIGINAL text (so `> "/tmp/b.json"`
    is a target), quotes removed. '' when there is none."""
    rest = raw[pos:].lstrip(" \t")
    if not rest or rest[0] in "&;|<>\n":
        return ""
    if rest[0] in "'\"":
        end = rest.find(rest[0], 1)
        return rest[1:end if end > 0 else len(rest)]
    return re.match(r"[^\s;&|<>]*", rest).group(0)


def bodies_save(cmd):
    """True when ONE pipeline piece runs `gh issue list` with `body` among its `--json` fields
    AND sends its stdout to a file (`>`, `>>`, `1>`, `&>`, `>|` — not /dev/null, not `>&2`, not
    `2>`) or through `| tee` — or when such a piece sits inside a `{ …; }` / `( …; )` group whose
    closing piece does. Piece boundaries come from the quote-blanked text (a `;` or `>` inside a
    jq string, a `#` comment or a heredoc body is not one); the fields and the redirect target
    are read from the same span of the original. Single-Issue `gh issue view`/`gh pr view`
    redirects are not this — qa.md's body rewrite saves one body by design.
    Known blind spots (recorded): capture into a variable written out later
    (`x=$(gh issue list …); echo "$x" > f`), `gh api …/issues`, a script file that saves."""
    u = _blank_quoted(cmd)
    groups = []                 # open `{`/`(` groups: does one hold a bodies read?
    start = 0
    for m in list(PIECE_SEP_RE.finditer(u)) + [None]:
        end = m.start() if m else len(u)
        seg_u, seg_raw = u[start:end], cmd[start:end]
        start = m.end() if m else len(u)
        lead = seg_u.lstrip()
        while lead[:1] in ("{", "("):
            groups.append(False)
            lead = lead[1:].lstrip()
        is_read = bool(GH_ISSUE_LIST_RE.search(seg_u)) and bool(JSON_BODY_RE.search(seg_raw))
        if is_read:
            groups = [True] * len(groups)
        closing = False
        if lead[:1] in ("}", ")") and groups:
            closing = groups.pop()
        if not (is_read or closing):
            continue
        if TEE_RE.search(seg_u):
            return True
        for r in STDOUT_REDIR_RE.finditer(seg_u):
            tgt = _redir_target(seg_raw, r.end())
            if tgt and tgt not in ("/dev/null", "/dev/stdout", "/dev/stderr"):
                return True
    return False


def deny_pre_tool_use_text(msg):
    """Deny a Bash call for its text (every Bash call, a commit too): the same deny JSON + stderr + exit 2 as a commit block, but
    with `msg` alone — `block_message`'s `커밋 거부` header and HUMAN_NOTE (dismissed.md, key
    rotation) are about commits and would mislead here."""
    print(json.dumps({"hookSpecificOutput": {
        "hookEventName": "PreToolUse",
        "permissionDecision": "deny",
        "permissionDecisionReason": msg,
    }}))
    sys.stderr.write(msg + "\n")
    sys.exit(2)


def main_text_guard(cmd):
    """Mode 2b — every Bash call, before the commit check (a body text that merely mentions
    `git commit` inside a backtick is still substituted — and in `gh … --body "…`git commit`…"`
    the commit really runs). Returns 0 (allow / go on) or exits 2. Costs one string scan when neither shape is
    present; only then is the off-switch read. Its root is `CLAUDE_PROJECT_DIR` (what the hook
    command itself uses) before the cwd's repository — a call that `cd /tmp`s first still
    belongs to the project whose settings fired the hook."""
    if not cmd:
        return 0
    rule = msg = None
    if shell_text_hazard(cmd):
        rule, msg = "shell-text", SHELL_TEXT_MSG
    elif bodies_save(cmd):
        rule, msg = "bodies-save", BODIES_SAVE_MSG
    if rule is None:
        return 0
    root = os.environ.get("CLAUDE_PROJECT_DIR") or repo_root()
    if not gates_enabled(root):
        return 0  # off-switch
    record_firing(rule, "block", None)
    flush_firings(root, "pre-tool-use")
    deny_pre_tool_use_text(msg)  # exits 2


# --- repo-local gate extensions ---------------------------------------------------------
# This file is central-owned: `/gld update` overwrites it. That is fine for the universal
# checks, and fatal for anything a repo added to it — observed: a repo had hand-extended this
# script with a `test-naming` check reading its own `rules/test-naming.md` at
# `status: confirmed`. The rule was actively blocking commits; an update replaced the script
# and the rule went inert, still on disk, enforcing nothing, with no warning. That is an INV4
# violation, and the root cause is that there was nowhere else to put it.
#
# So: repo-local checks live in `.claude/guild/gates/scripts/local/*.py`, which update
# preserves. Each module defines `check(ctx)` returning `(block, warn)` — two lists of
# one-line human-readable findings. `ctx` exposes what a check needs without importing this
# file (which update may replace under it).
#
# A broken local check must never wedge the repo: an import or runtime failure degrades to a
# warning, exactly like the fail-open rule for this script's own crashes.
class LocalGateContext:
    """The API a repo-local check may rely on. Kept deliberately small and stable."""

    def __init__(self, root, dismiss, scope):
        self.root = root
        self.scope = scope          # (include_unstaged, include_untracked)
        self._dismiss = dismiss

    def changed_names(self, diff_filter=None):
        """Paths in scope for this commit."""
        return changed_names(self.root, diff_filter=diff_filter,
                             include_unstaged=self.scope[0])

    def changed_diff(self):
        """Unified=0 diff text in scope for this commit."""
        return changed_diff(self.root, self.scope[0])

    def is_dismissed(self, path):
        """True if the human registered this path in gates/dismissed.md."""
        return dismiss_matches(path, self._dismiss)

    def rule_file(self, name):
        """Read gates/rules/<name>; returns (text, confirmed). Missing file → ('', False).
        `confirmed` follows the same frontmatter-only rule the boundary gate uses (INV6)."""
        try:
            with open(os.path.join(self.root, ".claude", "guild", "gates", "rules", name),
                      encoding="utf-8") as fh:
                text = fh.read()
        except Exception:
            return "", False
        return text, rule_file_confirmed(text)

    def record(self, rule, action, path):
        """Log a firing so it reaches evolve's rule scorecard like any built-in rule."""
        record_firing(rule, action, path)


def run_local_checks(root, dismiss, scope):
    d = os.path.join(root, ".claude", "guild", "gates", "scripts", "local")
    block, warn, refiners = [], [], []
    if not os.path.isdir(d):
        return block, warn, refiners
    try:
        import importlib.util
        names = sorted(n for n in os.listdir(d) if n.endswith(".py") and not n.startswith("_"))
    except Exception:
        return block, warn, refiners
    # Do not leave a `__pycache__` beside the extension. This directory is inside the repo and
    # Guild-owned, so bytecode dropped here becomes an untracked artifact the human then has to
    # notice and ignore — in a repo whose .gitignore does not already cover it, it lands in the
    # next commit. The gate runs once per commit; caching buys nothing worth that.
    prev_dont_write = sys.dont_write_bytecode
    sys.dont_write_bytecode = True
    ctx = LocalGateContext(root, dismiss, scope)
    for name in names:
        try:
            spec = importlib.util.spec_from_file_location(
                "guild_local_" + name[:-3], os.path.join(d, name))
            mod = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(mod)
            fn = getattr(mod, "check", None)
            if fn is not None:
                b, w = fn(ctx)
                block.extend(b or [])
                warn.extend(w or [])
            rf = getattr(mod, "refine", None)
            if rf is not None:
                refiners.append((name, rf))
        # ⚠ SystemExit is not an Exception (it derives from BaseException), so `sys.exit()`
        # inside a local module — deliberate or a stray `exit(0)` in copy-pasted code — walked
        # straight through this handler and ended the whole gate process with that status,
        # before any finding was reported. Verified: a local check calling sys.exit(0) let a
        # staged key file through. A broken extension must degrade to a warning, never decide
        # the verdict. KeyboardInterrupt is deliberately NOT caught (Ctrl-C must still work).
        except (Exception, SystemExit) as e:
            warn.append(f"로컬 게이트 확장 '{name}' 실행 실패 — 이 검사는 건너뜁니다 ({e})")
    sys.dont_write_bytecode = prev_dont_write
    return block, warn, refiners


# A repo may need to NARROW a central rule, not just add its own. Real cases, both from a repo
# whose gate had been forked precisely because this was impossible: "deleting a non-entry-point
# integration test is not a weakening — our architecture has one entry point, so removing the
# others *restores* it", and "this dismissal was too broad and let later unrelated commits strip
# verification permanently, so narrow when it applies". Neither is expressible as an added
# finding, and neither is a static path (so `dismissed.md` cannot carry it) — without this hook
# they stay in a maintained fork forever, which is exactly the failure this whole mechanism
# exists to end.
#
# Guard rails, because suppression is the dangerous direction:
#   - **A `secret` finding can never be suppressed.** INV5 is not a repo-local policy question,
#     and `dismissed.md` (human-written, reviewable) is the sanctioned path for an accepted
#     secret risk. A refiner that returns fewer secret findings is ignored for those.
#   - **Every suppression is logged** as a firing with `action: "suppressed-by-<module>"`, so it
#     reaches evolve's rule scorecard and `/gld audit` rather than vanishing. A silent narrowing
#     would be indistinguishable from the gate being broken.
#   - A refiner that raises leaves the findings untouched (fail-closed for suppression).
def apply_refiners(refiners, findings, ctx):
    for name, rf in refiners:
        # ⚠ Decide what is a secret BEFORE handing the findings over. `list(findings)` is a
        # SHALLOW copy, so the refiner holds the same dict objects this loop will judge — and
        # reading `f["rule"]` afterwards lets `f["rule"] = "harmless"` turn the INV5 guard off.
        # Verified: a refiner that rewrote every rule and returned [] suppressed the secret
        # finding too. The snapshot cannot break an honest refiner: a refiner's job is to CHOOSE
        # which elements survive, and `rule` is an input to that choice, never its output.
        rules = [(f.get("rule", "") if isinstance(f, dict) else "") for f in findings]
        try:
            kept = rf(ctx, list(findings))
        except Exception:
            continue                      # a broken refiner suppresses nothing
        if kept is None:
            continue
        kept_ids = {id(f) for f in kept}
        survivors, dropped = [], []
        for i, f in enumerate(findings):
            if id(f) in kept_ids or rules[i].startswith("secret"):
                survivors.append(f)
            else:
                dropped.append(f)
        for f in dropped:
            # a local `check()` may return plain strings (see as_message) — those have no
            # .get, and an AttributeError here escapes to the module-level fail-open, i.e. a
            # suppression attempt would ALLOW the commit outright.
            record_firing(f.get("rule", "?") if isinstance(f, dict) else "?",
                          f"suppressed-by-{name}",
                          f.get("file", "?") if isinstance(f, dict) else "?")
        findings = survivors
    return findings


# Central-managed gate files (0.98.2 R3). `/gld update` overwrites them, so an edit committed
# from a run is lost at the next update (measured #586: a run edited rules/verification.md, which
# update would overwrite — the same file had already lost a #342 paragraph that way). Edit/Write
# already asks via --guard-config; this covers a Bash write or an already-modified file reaching a
# commit. Informational only: the human commits `/gld update`'s own result, which legitimately
# stages these files. Two wordings, because the two kinds are refreshed differently
# (update.md — the rule files follow the script, and are skipped with it).
CENTRAL_SCRIPT_REL = ".claude/guild/gates/scripts/gate_precommit.py"
CENTRAL_RULE_RELS = (".claude/guild/gates/rules/secrets.md",
                     ".claude/guild/gates/rules/verification.md")


def check_central_files(root, scope):
    out = []
    for name in changed_names(root, include_unstaged=scope[0]):
        if name == CENTRAL_SCRIPT_REL:
            out.append(finding(
                "info:central-managed", name,
                f"{name} 는 /gld update 가 갱신하는 중앙 관리 파일입니다 — 기존 코드 수정은 다음 "
                "update 가 덮어쓰자고 제안하고, 새 check 추가일 때만 scripts/local/ 이관을 "
                "묻습니다(로컬 확장은 .claude/guild/gates/scripts/local/ 로; /gld init·update "
                "결과를 커밋하는 중이면 무시)"))
        elif name in CENTRAL_RULE_RELS:
            out.append(finding(
                "info:central-managed", name,
                f"{name} 는 다음 /gld update 가 게이트 스크립트를 갱신할 때 함께 덮어씁니다 — "
                "로컬 규칙은 별도 규칙 파일 + scripts/local/ 모듈로(/gld init·update 결과를 "
                "커밋하는 중이면 무시)"))
    return out


def run_checks(root, scope):
    del _VISUAL_DROP[:]  # B4 warnings are per run; never carry one into the next
    del _DISMISS_WARN[:]  # likewise the dismissed.md notes (dismissed() also rebuilds them)
    del _BASE_INFO[:]     # and the Issue-base notes (1.0.2)
    dismiss = dismissed(root)
    i_warn = dismissed_warnings() + check_central_files(root, scope)
    block = check_secrets(root, dismiss, scope) + check_verification(root, dismiss, scope)
    i_warn += list(_BASE_INFO)
    b_block, b_warn = check_boundaries(root, dismiss, scope)
    v_warn = check_visual_baselines(root, dismiss, scope) + list(_VISUAL_DROP)
    l_block, l_warn, refiners = run_local_checks(root, dismiss, scope)
    all_block = block + b_block + l_block
    if refiners:
        all_block = apply_refiners(refiners, all_block, LocalGateContext(root, dismiss, scope))
    return all_block, b_warn + v_warn + l_warn + i_warn


def main_git_hook():
    """Mode 1 — authoritative. Git has already fixed the index; scan exactly it."""
    root = repo_root()
    if not gates_enabled(root):
        return 0
    scope = (False, False)  # the index IS the commit at this point
    try:
        block, warn = run_checks(root, scope)
    except GateUnavailable:
        # Unverified is not verified-clean. Refusing here is recoverable (the human can
        # retry or investigate); allowing silently is not.
        sys.stderr.write("🚫 Guild 게이트: 검증을 완료하지 못했습니다 (git 조회 타임아웃). "
                         "커밋을 거부합니다 — 저장소 상태를 확인해 주세요.\n")
        return 1
    flush_firings(root, "git-hook")
    write_findings(root, block)
    if block:
        sys.stderr.write(block_message(block, warn) + "\n")
        return 1
    if warn:
        sys.stderr.write(warn_message(warn) + "\n")
    return 0


def _within(path, top):
    p = os.path.realpath(path)
    return p == top or p.startswith(top.rstrip(os.sep) + os.sep)


def outside_project(cmd, m):
    """True when this PreToolUse hook must leave the commit alone because its repository lies
    OUTSIDE the session's project folder (`CLAUDE_PROJECT_DIR`, gld P3-B).

    The hook runs OUTSIDE the sandbox. For `git -C <dir> commit` it would treat `<dir>` as the
    repository: import `<dir>/.claude/guild/gates/scripts/local/*.py`, run git with that
    repository's own config, and write its findings / firing log there (session 2: a role that
    can create a repository in a writable folder escapes the sandbox through this hook). So,
    when CLAUDE_PROJECT_DIR is set, a commit whose target is not inside it is passed through
    with NO import, NO git call and NO write. The target is resolved WITHOUT git: the `-C`
    token (quotes removed, `~` only when unquoted) or the hook's cwd, through realpath — a
    symlink inside the project that points outside counts as outside; a token holding `$` or
    a backtick, or one that does not parse, cannot be resolved and is treated as outside (the
    in-sandbox git hook still judges a commit of the project's own repository).
    Unset CLAUDE_PROJECT_DIR (a plain 0.98.7 setup, the tests) → False: unchanged behaviour.

    A repository with a gate suite of its own (1.5.3 C5, omc 12-19): a suite that runs this gate against throwaway
    repositories under $TMPDIR, started from a Claude Code session, inherits that session's CLAUDE_PROJECT_DIR — every
    throwaway repository is then outside the project, the early-warning pass lets each commit through, and every case
    that expects a block fails (omc: 188 of 294; 294/294 without the variable). That is this function doing its job,
    not a gate fault: the suite gives its child processes an environment without CLAUDE_PROJECT_DIR (or with it set
    to the throwaway repository) — omc drops it in the suite's clean environment. The engine changes nothing here."""
    proj = os.environ.get("CLAUDE_PROJECT_DIR")
    if not proj:
        return False
    top = os.path.realpath(proj)
    if m is None:
        return not _within(os.getcwd(), top)
    import shlex
    try:
        lex = shlex.shlex(cmd[m.start(1):], posix=True)
        lex.whitespace_split = True
        lex.commenters = ""
        tok = lex.get_token()
    except ValueError:
        return True
    if not tok or "$" in tok or "`" in tok:
        return True
    if tok.startswith("~") and m.group(1) == tok:
        tok = os.path.expanduser(tok)
    return not _within(os.path.join(os.getcwd(), tok), top)


def main_pre_tool_use():
    """Mode 2 — early warning. Catches the common single-command case before the turn is
    spent. The git hook is the backstop for everything this cannot see."""
    raw = sys.stdin.read() if not sys.stdin.isatty() else ""
    cmd = ""
    try:
        payload = json.loads(raw) if raw.strip() else {}
        cmd = (payload.get("tool_input") or {}).get("command", "") or ""
    except Exception:
        cmd = raw  # degrade: treat the raw text as the command
    main_text_guard(cmd)  # mode 2b — every call, a commit too; exits 2 on a hazard shape
    if not is_git_commit(cmd):
        return 0  # not a commit → allow silently
    # honour `git -C <dir> commit` — resolving the root from the hook's own cwd inspected
    # the wrong repository entirely.
    # ⚠ A `-C` argument that cannot be resolved skips the early warning (0.98.2 S2 — see
    # early_c_root); `repo_root`'s cwd fallback stays for the no-`-C` case and the git hook.
    m = GIT_C_FLAG_RE.search(cmd)
    if outside_project(cmd, m):
        return 0  # a repository outside the session's project: no import, no git, no write
    if m:
        root = early_c_root(cmd, m)
        if root is None:
            sys.stderr.write(C_SKIP_NOTE)
            return 0
    else:
        root = repo_root()
    if not gates_enabled(root):
        return 0  # off-switch
    scope = commit_scope(cmd)
    try:
        block, warn = run_checks(root, scope)
    except GateUnavailable:
        # Do not block here: the git hook will run the same checks with the tree final.
        sys.stderr.write("⚠ Guild 게이트: 사전 점검을 완료하지 못했습니다 (타임아웃). "
                         "커밋 시점의 git 훅이 다시 검사합니다.\n")
        return 0
    # Blocked → this commit never reaches the git hook, so this is its only record. Not blocked
    # → park the rows; the hook replaces them (see flush_firings).
    flush_firings(root, "pre-tool-use", pending=not block and not bypasses_hook(cmd))
    write_findings(root, block)
    if block:
        deny_pre_tool_use(block, warn)  # exits 2
    if warn:
        sys.stderr.write(warn_message(warn) + "\n")
    return 0


# --- mode 3: guard the gate's own controls ----------------------------------------------
# The commit gate only ever sees Bash. Its off-switch (`config.json` → gates.enabled), its
# accepted-risk registry (`dismissed.md`), its rule files and the gate script itself are all
# plain files — an agent that wants the gate to stop objecting can simply Write to them, and
# no Bash hook fires. That makes the enforcement layer only as strong as the agent's
# willingness to leave it alone.
#
# This does NOT block: a human turning the gate off by hand is a legitimate action (this edition's
# `/gld config` refuses `--gates`, review-q0 D7, so editing the file is the only way), and a
# gate that cannot be turned off is its own hazard. It asks — so disabling the gate becomes
# a decision a human makes on the record, never a side effect the agent takes on its own.
GATE_CONTROL_RE = re.compile(
    r"\.claude/guild/gates/(dismissed\.md|rules/|scripts/)|"
    r"\.git/hooks/pre-commit")
CONFIG_PATH_RE = re.compile(r"\.claude/guild/config\.json$")
# `visual` decides what the gate REPORTS (an emptied `baselines` list silently ends the
# disclosure warning), so editing it asks like `gates.enabled` does.
GATES_KEY_RE = re.compile(r"\"gates\"|gates\.enabled|\"enabled\"|\"visual\"|\"baselines\"|"
                          r"\"config_files\"|\"tests\"|\"runnable\"|\"create\"|\"vrt\"")

# The gate's own WIRING: the files that decide whether it runs at all. Distinct from
# GATE_CONTROL_RE (what it checks) because the remediation and the message differ.
#
# ⚠ `.git/hooks/pre-commit` is only the authoritative layer's home in an UNMANAGED repo. In a
# repo running lefthook/husky/pre-commit/overcommit/simple-git-hooks — the case `init` step 2b
# exists for — the gate is registered as one of the manager's commands, in its COMMITTED config.
# Deleting that one line removes the enforcement layer entirely and leaves no other trace, and
# nothing asked. `.claude/settings.json` is the same class of file: it carries the PreToolUse
# wirings, including this guard's own.
#
# Deliberately NOT included: `package.json`. husky/simple-git-hooks can be configured there,
# but it is edited on nearly every dependency change — asking on it would train click-through,
# which costs more than the case it covers. Recorded as a known gap rather than papered over.
#
# ⚠ `lefthook-local.yml` / `.lefthook/` are lefthook's own LOCAL-OVERRIDE mechanism, and they
# are as dangerous as `lefthook.yml` itself, not less — arguably more. Verified: lefthook
# 2.1.11, a `lefthook-local.yml` containing `guild-gate: {skip: true}` makes the command
# disappear from the run with `guild-gate (skip) by condition`, exit 0, no trace in
# `lefthook.yml`. The file is also the shape lefthook's own docs recommend for `.gitignore`
# (it exists so a developer can carry a personal override), so it is invisible to code review
# by design — a `git diff` over the committed tree never shows it, and `lefthook.yml` staying
# untouched gives no signal that enforcement changed. Anchored the same way as `lefthook.yml`
# (`(^|/)`, segment-start only) so `mylefthook-local.yml` still does not match.
GATE_WIRING_RE = re.compile(
    r"(^|/)\.claude/settings(\.local)?\.json$|"
    r"(^|/)\.?lefthook\.(ya?ml|toml|json)$|"
    r"(^|/)\.?lefthook-local\.(ya?ml|toml|json)$|"
    r"(^|/)\.lefthook/|"
    r"(^|/)\.husky/|"
    r"(^|/)\.pre-commit-config\.ya?ml$|"
    r"(^|/)\.overcommit\.yml$|"
    r"(^|/)\.simple-git-hooks\.(json|js|cjs)$")


# What in config.json decides what the gate enforces or reports. Grepping the NEW text for these
# keys missed the most natural ways to turn them off — an Edit whose old_string holds the whole
# `visual` block and whose new_string is empty, narrowing a glob to match nothing, or a Write of
# a config that simply omits `visual`. A missing `gates` was harmless (it defaults to on); a
# missing `visual` turns the visual checks off. So simulate the edit and compare.
ENFORCEMENT_KEYS = (("gates",), ("visual",), ("commands", "vrt"))


def _pick(cfg, keys):
    cur = cfg
    for k in keys:
        if not isinstance(cur, dict):
            return None
        cur = cur.get(k)
    return cur


def _apply_edit(text, old, new, replace_all=False):
    if old is None or old == "" or old not in text:
        return None
    return text.replace(old, new or "") if replace_all else text.replace(old, new or "", 1)


def config_enforcement_change(path, ti, body, cwd=None):
    """'' when the edit leaves every enforcement key unchanged; otherwise a label for the prompt.
    Falls back to the key-name grep (now over old_string too) when the edit cannot be simulated
    — including when the simulation itself fails on an odd payload shape."""
    try:
        return _config_enforcement_change(path, ti, body, cwd)
    except Exception:
        return "게이트 설정 (gates / visual)" if GATES_KEY_RE.search(body) else ""


def _config_enforcement_change(path, ti, body, cwd):
    if not os.path.isabs(path) and cwd:
        path = os.path.join(cwd, path)
    try:
        with open(path, encoding="utf-8") as fh:
            before_text = fh.read()
        before = json.loads(before_text)
    except Exception:
        before_text, before = None, None
    after_text = None
    if before_text is not None:
        if "content" in ti:
            after_text = str(ti.get("content") or "")
        elif isinstance(ti.get("edits"), list):
            after_text = before_text
            for e in ti["edits"]:
                if not isinstance(e, dict) or after_text is None:
                    after_text = None
                    break
                after_text = _apply_edit(after_text, e.get("old_string"), e.get("new_string"),
                                         bool(e.get("replace_all")))
        elif "old_string" in ti:
            after_text = _apply_edit(before_text, ti.get("old_string"), ti.get("new_string"),
                                     bool(ti.get("replace_all")))
    if before is not None and after_text is not None:
        try:
            after = json.loads(after_text)
        except Exception:
            after = None  # an edit that breaks the JSON breaks every key — ask
        changed = [k for k in ENFORCEMENT_KEYS
                   if after is None or _pick(before, k) != _pick(after, k)]
        if not changed:
            return ""
        names = {("gates",): "게이트 off-switch (gates)", ("visual",): "시각 검사 설정 (visual)",
                 ("commands", "vrt"): "시각 회귀 실행 커맨드 (commands.vrt)"}
        return " · ".join(names[k] for k in changed)
    if GATES_KEY_RE.search(body):
        return "게이트 설정 (gates / visual)"
    return ""


def main_guard_config():
    raw = sys.stdin.read() if not sys.stdin.isatty() else ""
    try:
        payload = json.loads(raw) if raw.strip() else {}
    except Exception:
        return 0
    if not isinstance(payload, dict):
        return 0
    ti = payload.get("tool_input") or {}
    if not isinstance(ti, dict):
        return 0
    path = str(ti.get("file_path") or ti.get("path") or "").replace("\\", "/")
    if not path:
        return 0
    body = " ".join(str(ti.get(k, "")) for k in ("content", "new_string", "old_string", "edits"))
    if GATE_CONTROL_RE.search(path):
        what = "게이트 규칙/스크립트"
    elif GATE_WIRING_RE.search(path):
        what = "게이트 배선 (훅 등록·훅 설정)"
    elif CONFIG_PATH_RE.search(path):
        what = config_enforcement_change(path, ti, body, payload.get("cwd"))
        if not what:
            return 0
    else:
        return 0
    msg = (f"⚠ Guild 강제층 변경 확인 필요 — {what} 을(를) 수정하려 합니다 ({path}).\n"
           "이 변경은 커밋 게이트가 무엇을 차단하는지를 바꿉니다. "
           "의도한 것이라면 승인해 주세요.")
    print(json.dumps({"hookSpecificOutput": {
        "hookEventName": "PreToolUse",
        "permissionDecision": "ask",
        "permissionDecisionReason": msg,
    }}))
    return 0


# --- mode 4/5: reusable secret scan (the patterns as a CLI) -----------------------------
# `SECRET_PATH_RE`/`INLINE_SECRET_RES` are the repo's single definition of "what counts as a
# secret", but until now they were reachable only from a hook payload — main() parsed stdin and
# self-filtered to `git commit`. So every other consumer that needed the same judgement
# hand-copied the patterns into its own grep: `audit_readiness.md` re-implemented three of them
# inline for its hygiene check, and `contribute.md` was told to "reuse INLINE_SECRET_RES" from a
# script that offered no way to do so. Two copies of a security-critical pattern set, free to
# drift, with the drift invisible until something leaks. These modes close that by exposing
# the same objects the commit gate uses.
#
#   --scan-paths            the script runs `git ls-files -z` itself → one `SECRET-PATH <path>`
#                           line per sensitive tracked name, allowlist + dismissed.md applied
#   --scan-paths --stdin    same, over newline-separated paths on stdin
#   --scan-text <file>      → one `SECRET-TEXT <line-no>` per line containing an inline secret
#   --scan-text --stdin     same, over stdin
#
# Exit 0 = clean · 1 = found · anything else = NOT JUDGED (never read it as clean):
#   2 = the scan could not run (not a git repo, git failed, unreadable file, internal crash)
#   64 = usage (no input named, or an empty stdin)
# ⚠ Why input is named by argument: the Bash tool runs commands with stdin at /dev/null, and the
# command docs could only say "stdin = that file". Followed literally, the scanner read nothing
# and answered "clean" — contribute's INV5 secret scan always passed and audit never reported a
# committed secret file. An empty stdin is now a usage error, not a clean result.
# Neither mode ever prints the matched value — only a path or a line number (INV5).
EXIT_NOT_JUDGED = 2
EXIT_USAGE = 64
SCAN_MODES = ("--scan-paths", "--scan-text", "--detect-hook-manager", "--firing-log", "--test-removals")


def _usage(msg):
    sys.stderr.write(f"guild gate: {msg}\n")
    return EXIT_USAGE


def _decode(b):
    # surrogateescape, as in sh(): a strict decode turns ONE Latin-1/EUC-KR byte into a crash,
    # and a crash here is "not judged" — a repo that scans fine today would start failing.
    return b.decode("utf-8", "surrogateescape")


def _safe_stdout():
    # A surrogate-escaped path printed to a strict stdout (Python <= 3.14 outside UTF-8 mode)
    # raises UnicodeEncodeError, which would turn a committed-secret BLOCKER into "not judged".
    try:
        sys.stdout.reconfigure(errors="backslashreplace")
    except Exception:
        pass


def _arg_after(args, flag):
    """The token after `flag`, unless it is absent or another option."""
    try:
        v = args[args.index(flag) + 1]
    except (ValueError, IndexError):
        return None
    return None if v.startswith("--") else v


def _stdin_bytes():
    """stdin as bytes, or None when it is a tty or empty."""
    try:
        if sys.stdin.isatty():
            return None
        b = sys.stdin.buffer.read()
    except Exception:
        return None
    return b if b.strip() else None


def _tracked_paths():
    """`git ls-files -z` run directly — NOT through sh(), which returns "" on any failure and
    would make "git broke" read as "no tracked files" = clean. Returns a list, or None when the
    listing could not be produced."""
    try:
        top = subprocess.run(["git", "rev-parse", "--show-toplevel"], capture_output=True,
                             timeout=20)
        if top.returncode != 0:
            return None
        root = _decode(top.stdout).strip()
        out = subprocess.run(["git", "-C", root, "ls-files", "-z"], capture_output=True,
                             timeout=60)
        if out.returncode != 0:
            return None
    except Exception:
        return None
    return [n for n in _decode(out.stdout).split("\0") if n]


def main_scan_paths(args):
    # Honour the accepted-risk registry, exactly as check_secrets does. Without this the two
    # consumers disagree with the gate they were built to share a definition with: `audit` would
    # report a BLOCKER for every path a human already registered in dismissed.md and the commit
    # gate already lets through. On a repo that deliberately commits signing material (an iOS
    # multi-flavour app tracks a .p12/.p8/.mobileprovision set per flavour) that is dozens of
    # findings the human has to re-dismiss by hand, every audit — which trains them to ignore the
    # check. A dismissal is a decision, and it belongs to every reader of these patterns.
    _safe_stdout()
    if "--stdin" in args:
        b = _stdin_bytes()
        if b is None:
            return _usage("--scan-paths --stdin: stdin is empty")
        names = _decode(b).splitlines()
    else:
        names = _tracked_paths()
        if names is None:
            sys.stderr.write("guild gate: --scan-paths: could not list tracked files "
                             "(not a git repository, or git failed) — NOT judged\n")
            return EXIT_NOT_JUDGED
    root = repo_root()
    dismiss = dismissed(root)
    # stdout is parsed line by line (audit_readiness reads `SECRET-PATH` lines) — notes go to stderr.
    for w in dismissed_warnings():
        sys.stderr.write(f"{INFO_HEADER} {as_message(w)}\n")
    hits = 0
    for raw in names:
        name = raw.strip().replace("\\", "/")
        if not name or SECRET_PATH_ALLOW_RE.search(name) or dismiss_matches(name, dismiss):
            continue
        if SECRET_PATH_RE.search(name):
            # the commit gate's .npmrc rule, on the tracked (index) copy — or, for a --stdin name
            # git does not track, the file itself; unreadable → reported (fail-closed)
            if NPMRC_NAME_RE.search(name) and not npmrc_commit_findings(
                    root, name, _git_blob_bytes(root, ":" + name) is None):
                continue
            print(f"SECRET-PATH {name}")
            hits += 1
    return 1 if hits else 0


def main_scan_text(args):
    _safe_stdout()
    if "--stdin" in args:
        b = _stdin_bytes()
        if b is None:
            return _usage("--scan-text --stdin: stdin is empty")
    else:
        path = _arg_after(args, "--scan-text")
        if not path:
            return _usage("--scan-text needs a file path (or --stdin)")
        try:
            with open(path, "rb") as fh:
                b = fh.read()
        except Exception as e:
            sys.stderr.write(f"guild gate: --scan-text: cannot read {path} ({e}) — NOT judged\n")
            return EXIT_NOT_JUDGED
    hits = 0
    for i, line in enumerate(_decode(b).splitlines(), 1):
        if any(rx.search(line) for rx in INLINE_SECRET_RES):
            print(f"SECRET-TEXT {i}")
            hits += 1
    return 1 if hits else 0


# --- mode 6: who owns .git/hooks/pre-commit? -------------------------------------------
# Taking over an existing pre-commit hook is right when a human wrote it, and WRONG when a hook
# manager generates it. lefthook/husky/pre-commit/overcommit all regenerate that file on their
# own `install`, so a Guild shim placed there survives only until the next one — and then the
# enforcement layer is gone with no signal, which is the exact failure mode this gate exists to
# avoid. In a managed repo the gate must be registered as one of the manager's own commands
# instead: the manager keeps owning the hook file, and (because its config is committed) the gate
# then travels with a clone, which the .git/hooks path never does.
#
# `--detect-hook-manager <hook-path> [--checkout DIR]` reads the hook file itself (the path from
# `git rev-parse --git-path hooks/pre-commit`); with no hook file, the checkout's committed manager config
# (MANAGER_CONFIGS). Prints exactly one word:
#   absent · guild · none (present, hand-written) · or the manager's name.
# Exit 0 with one of those words; anything else (no path given → 64, unreadable → 2) is NOT a
# verdict — never install a hook on it.
HOOK_MANAGERS = [
    ("lefthook", re.compile(r"\blefthook\b", re.I)),
    ("husky", re.compile(r"\bhusky\b", re.I)),
    ("pre-commit", re.compile(r"pre-commit\.com|INSTALL_PYTHON|pre_commit\b", re.I)),
    ("overcommit", re.compile(r"\bovercommit\b", re.I)),
    ("simple-git-hooks", re.compile(r"simple-git-hooks", re.I)),
]


# FC M3: a fresh clone of a managed repo has the manager's COMMITTED config but no hook yet (`lefthook install`
# never ran there). "absent" would make init take the plain install path and write a Guild hook that the next
# `lefthook install` silently replaces — so with no hook file, a committed config names the manager. The checkout
# is `--checkout DIR`, else the folder above `<top>/.git/hooks/pre-commit` (a linked worktree's hook path is the
# main checkout's, which has the same committed config).
MANAGER_CONFIGS = [
    ("lefthook", ("lefthook.yml", ".lefthook.yml", "lefthook.yaml", ".lefthook.yaml", "lefthook.toml",
                  ".lefthook.toml", "lefthook.json", ".lefthook.json")),
    ("husky", (".husky/pre-commit",)),
    ("pre-commit", (".pre-commit-config.yaml",)),
    ("overcommit", (".overcommit.yml",)),
]


def _manager_of_config(top):
    if not top or not os.path.isdir(top):
        return None
    for name, files in MANAGER_CONFIGS:
        for rel in files:
            p = os.path.join(top, rel)
            if os.path.isfile(p) and not os.path.islink(p):
                return name
    return None


def _names_path(text, needle, dirs=False):
    """1.5.13 W2: the engine's globs.names_path (prefix off) — this file runs without the engine, so it keeps its own
    copy; test_gate_base NamesPathCopy holds the two to the same answers. True when `text` names `needle` as a whole
    (`legacy_gate_precommit.py` and `gate_precommit.py.bak` do not name `gate_precommit.py`)."""
    def name_char(c):
        return c.isascii() and c.isalnum() or c in "_-~@"
    if not (isinstance(text, str) and isinstance(needle, str) and needle):
        return False
    i = text.find(needle)
    while i != -1:
        j = i + len(needle)
        before = text[i - 1] if i else ""
        left = (not before or not (name_char(before) or before in "./")
                or dirs and before == "/"
                or not dirs and text[max(0, i - 2):i] == "./" and (i == 2 or not (name_char(text[i - 3])
                                                                              or text[i - 3] in "./")))
        after = text[j] if j < len(text) else ""
        right = (not after or not (name_char(after) or after in "./")
                 or after == "." and not (j + 1 < len(text) and name_char(text[j + 1])))
        if left and right:
            return True
        i = text.find(needle, i + 1)
    return False


def main_detect_manager(args):
    path = _arg_after(args, "--detect-hook-manager")
    if not path:
        return _usage("--detect-hook-manager needs the hook path "
                      "(git rev-parse --git-path hooks/pre-commit)")
    if not os.path.exists(path):
        top = _arg_after(args, "--checkout")
        tail = os.path.join(".git", "hooks", "pre-commit")
        if not top and os.path.abspath(path).endswith(os.sep + tail):
            top = os.path.abspath(path)[:-len(tail) - 1]
        print(_manager_of_config(top) or "absent")   # absent: nothing to move aside, the plain install path applies
        return 0
    try:
        with open(path, "rb") as fh:
            text = _decode(fh.read())
    except Exception as e:
        sys.stderr.write(f"guild gate: --detect-hook-manager: cannot read {path} ({e})\n")
        return EXIT_NOT_JUDGED
    if _names_path(text, "gate_precommit.py", dirs=True):     # 1.5.13 W2: not `legacy_gate_precommit.py`
        print("guild")          # already ours — safe to overwrite in place
        return 0
    for name, rx in HOOK_MANAGERS:
        if rx.search(text):
            print(name)
            return 0
    print("none")               # hand-written: the chain-to-.local path applies
    return 0


# --- mode 7: the firing log, de-duplicated, for evolve / audit ---------------------------
# `--firing-log --out <abs-path> [--since <ISO>]` writes the log's rows (one JSON per line) to
# <abs-path> and prints ONE line: `ROWS <n> <abs-path>`, plus ` NOLOG` when there is no data at
# all yet (no log file, and no pending row old enough to count — the normal state of a fresh
# clone, whose memory/ dir is gitignored). Readers must not score a rule from a NOLOG run: "no
# data" is not "never fires".
# Read-only: it never promotes or rewrites anything, so its answer does not depend on when the
# last commit ran. Pending rows older than PENDING_PROMOTE_S are included (on a hook-less clone
# they are real firings nobody has promoted yet); younger ones are left out (the hook may still
# replace them).
# Legacy rows (no "v") come from a script that logged BOTH layers, so each PreToolUse row is
# dropped when a git-hook row with the same rule, file and action follows it within
# PENDING_PROMOTE_S — matched 1:1, each git-hook row pairing at most one. A legacy PreToolUse row
# with no such partner is the only record of that firing (no hook installed) and is kept.
# The rows go to a file, not stdout: the log holds up to FIRINGS_MAX lines, and a reader working
# from a truncated tool-output preview would under-count without noticing.
def _dedupe_legacy(rows):
    # Bucket by (rule, file, action) and walk each bucket in time order with one pointer into its
    # git-hook rows — O(n log n). A nested scan re-parsing timestamps took ~50 s on a full
    # 5000-row log of unpaired rows, close to the Bash tool's default timeout.
    key = lambda r: (r.get("rule"), r.get("file"), r.get("action"))
    pre, hooks = {}, {}
    for i, r in enumerate(rows):
        t = _iso_epoch(r.get("ts", ""))
        if t is None:
            continue
        if r.get("mode") == "git-hook":
            hooks.setdefault(key(r), []).append((t, i))
        elif r.get("mode") == "pre-tool-use" and not r.get("v"):
            pre.setdefault(key(r), []).append((t, i))
    drop = set()
    for k, ps in pre.items():
        hs = sorted(hooks.get(k, []))
        j = 0
        for t, i in sorted(ps):
            while j < len(hs) and hs[j][0] < t:
                j += 1          # a hook row before this PreToolUse row cannot be its pair
            if j < len(hs) and hs[j][0] - t <= PENDING_PROMOTE_S:
                drop.add(i)
                j += 1          # 1:1 — each hook row pairs at most one
    return [r for i, r in enumerate(rows) if i not in drop]


def main_firing_log(args):
    out = _arg_after(args, "--out")
    if not out or not os.path.isabs(out):
        return _usage("--firing-log needs --out <absolute path>")
    since = _arg_after(args, "--since")
    since_t = None
    if since is not None:
        since_t = _iso_epoch(since)
        if since_t is None:
            return _usage(f"--since must be YYYY-MM-DDTHH:MM:SSZ, got {since!r}")
    root = repo_root()
    p = os.path.join(root, FIRINGS_REL)
    pp = os.path.join(root, PENDING_REL)
    import time
    now = time.time()
    try:
        # Under the lock: a promotion between the two reads (log append, then pending removal)
        # would otherwise make the promoted rows invisible to both. Reading takes the lock but
        # never writes, so this mode stays read-only.
        with _FiringsLock(root) as lk:
            if not lk.acquired:
                raise RuntimeError("firing-log lock busy")
            rows = _read_rows(p, strict=True)
            pending_rows = _read_rows(pp, strict=True)
    except Exception as e:
        sys.stderr.write(f"guild gate: --firing-log: cannot read the firing log ({e}) — NOT judged\n")
        return EXIT_NOT_JUDGED
    old_pending = [r for r in pending_rows
                   if (_iso_epoch(r.get("ts", "")) or now) <= now - PENDING_PROMOTE_S]
    nolog = not os.path.exists(p) and not old_pending
    rows = _dedupe_legacy(rows) + old_pending
    rows.sort(key=lambda r: r.get("ts", ""))
    if since_t is not None:
        rows = [r for r in rows if (_iso_epoch(r.get("ts", "")) or 0) >= since_t]
    os.makedirs(os.path.dirname(out), exist_ok=True)
    _write_atomic(out, [_row_line(r) for r in rows])
    print(f"ROWS {len(rows)} {out}" + (" NOLOG" if nolog else ""))
    return 0


def main_test_removals(args):
    """Mode 6 (1.1.3, jli #274) — `--test-removals --base <full sha>`: which test files of the Issue base lost
    assertion lines on the branch (base..HEAD, renames followed), and how many of those lines were NOT moved —
    i.e. have no added copy in another test file (B2m's multiset, the same normalisation as the commit check).
    The gld engine asks this before it records a leader's `moved` allowance (testchange.apply): a move is
    verified with exactly the rule this gate applies. Prints one JSON object
    {"base": sha, "files": [{"path", "from", "deleted", "removed", "unmoved"}]} (path = HEAD's name, from =
    the base's) and exits 0; a range that cannot be read whole → EXIT_NOT_JUDGED, never an empty answer."""
    _safe_stdout()
    base = _arg_after(args, "--base")
    if not base or not BASE_SHA_RE.match(base):
        return _usage("--test-removals needs --base <full lowercase hex sha>")
    root = repo_root()
    rows = range_test_changes(root, base, "HEAD", visual_test_globs(root))
    if rows is None:
        sys.stderr.write("guild gate: --test-removals: base..HEAD could not be read whole — NOT judged\n")
        return EXIT_NOT_JUDGED
    pool = {}
    for _old, new, before, after in rows:
        if new and is_test_path(new, visual_test_globs(root)) and after - before:
            pool[new] = after - before
    files = []
    for old, new, before, after in rows:
        lost = before - after
        if not old or not lost:
            continue
        path = new or old
        unmoved = sum(1 for key, n in sorted(lost.items()) for _ in range(n)
                      if removal_is_moved(pool, path, key) is None)
        files.append({"path": path, "from": old, "deleted": new is None, "removed": sum(lost.values()),
                      "unmoved": unmoved})
    print(json.dumps({"base": base, "files": files}, ensure_ascii=False, sort_keys=True))
    return 0


def main():
    args = sys.argv[1:]
    # `--base <sha>` (1.0.2): the Issue base the gld engine renders into a role session's hook.
    # Present-but-valueless → the empty string, which issue_base() reports and treats as no base.
    if "--base" in args:
        _BASE_ARG[0] = _arg_after(args, "--base") or ""
    if "--detect-hook-manager" in args:
        return main_detect_manager(args)
    if "--git-hook" in args:
        return main_git_hook()
    if "--guard-config" in args:
        return main_guard_config()
    if "--scan-paths" in args:
        return main_scan_paths(args)
    if "--scan-text" in args:
        return main_scan_text(args)
    if "--firing-log" in args:
        return main_firing_log(args)
    if "--test-removals" in args:
        return main_test_removals(args)
    return main_pre_tool_use()


if __name__ == "__main__":
    try:
        sys.exit(main())
    except SystemExit:
        raise
    except Exception as e:
        if any(m in sys.argv[1:] for m in SCAN_MODES):
            # A scan/detect/log mode answers a question; a crash is "not judged", and exit 0
            # would read as "clean" / "no firings".
            sys.stderr.write(f"guild gate: internal error — NOT judged ({e})\n")
            sys.exit(EXIT_NOT_JUDGED)
        # fail-open on a crash: a broken gate must never wedge the repo. (A *timeout* is
        # handled separately above — that one does block in git-hook mode.)
        sys.stderr.write(f"guild gate: internal error, allowing commit ({e})\n")
        sys.exit(0)
