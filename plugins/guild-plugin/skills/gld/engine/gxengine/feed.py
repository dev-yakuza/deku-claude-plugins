"""The read-only feed of the engine records (`engine.py feed …`, feed v1) — 1.3.0 D1 (v130/d1-dashboard-design.md).

The engine writes its records for itself; the feed reads them for the dashboard and for outside tools (omc) in one
promised shape (data/feed/v1-fields.json, schemas/feed-v1-*). It never writes, never calls the network or a model,
and never creates the engine home.

Reading while an engine runs (§6):
  - JSON records are written atomically (fsafe) — read whole; a file that is not JSON is a `problems[]` entry and
    the rest of the output stands.
  - log.jsonl and stream.jsonl are appended — only their tails are read (`_read_tail`), and a last line without
    its newline is dropped (log.jsonl: one problem; the engine is writing it). store.read_log would refuse it.
  - stream.jsonl can be MBs and settings.json, srt.json and in/ texts are never opened: the stream's last 64 KB
    give the last whole line; brief.json gives names, not the instruction.

What leaves the records (§1.6): no absolute path — the engine home is `$GLD`, its records `$RECORDS`, the user's
home `~` (every string of an output passes `scrub`); no remote URL, session id or comment id; texts (titles, notes,
the stream's last line) go through incidents.redact_text and a length cap, and are null under --no-text.
"""

import argparse
import base64
import fcntl
import hashlib
import json
import os
import re
import stat
import time
import zlib

from . import (aftercare as aftercaremod, codes, defaults, digest as digestmod, driver, features as featuresmod, fsafe,
               gitops, incidents, lifecycle, llmtasks, paths as pathsmod, store, tune)

STREAM_TAIL = 64 * 1024
"""The bytes of stream.jsonl read for its last line (§1.3 Attempt.last_line)."""
LOG_TAIL = 256 * 1024
"""The bytes of log.jsonl read for its last events."""
HEAD_BYTES = 4096
"""The bytes of an in/issue.md read for its first line."""
JSON_MAX = 64 * 1024 * 1024
"""A JSON record larger than this is a problem, not read (store.MAX_RECORD_BYTES)."""
ROLLED_BACK = re.compile(r"\A([1-9][0-9]*)\.rolled-back-([0-9A-Za-z]{1,40})\Z")
_TS = re.compile(r"\A[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}")
ELLIPSIS = "…"


# --- reading (every byte the feed reads goes through _read_at — tests count them) ---------------------------------

def _read_at(fd, offset, size):
    """`size` bytes of an open file from `offset` (the one place the feed reads file contents)."""
    return os.pread(fd, size, offset)


def _open(path, root):
    """(fd, size) of a regular file below `root`, never through a link. FileNotFoundError when absent;
    fsafe.UnsafePath for a link, a FIFO or a folder."""
    target = fsafe.check_parents(path, root)
    try:
        fd = os.open(target, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0)
                     | getattr(os, "O_CLOEXEC", 0))
    except FileNotFoundError:
        raise
    except OSError as e:
        raise fsafe.UnsafePath(target, f"cannot open without following links ({e.__class__.__name__})") from None
    st = os.fstat(fd)
    if not stat.S_ISREG(st.st_mode):
        os.close(fd)
        raise fsafe.UnsafePath(target, "not a regular file")
    return fd, st.st_size


def read_whole(path, root, max_bytes=JSON_MAX):
    fd, size = _open(path, root)
    try:
        if size > max_bytes:
            raise fsafe.UnsafePath(path, f"larger than {max_bytes} bytes")
        return _read_at(fd, 0, size)
    finally:
        os.close(fd)


def read_head(path, root, n=HEAD_BYTES):
    fd, size = _open(path, root)
    try:
        return _read_at(fd, 0, min(n, size))
    finally:
        os.close(fd)


def read_tail(path, root, n):
    """(bytes, whole): the last `n` bytes and whether they are the whole file."""
    fd, size = _open(path, root)
    try:
        start = max(0, size - n)
        return _read_at(fd, start, size - start), start == 0
    finally:
        os.close(fd)


def complete_lines(data, whole):
    """(lines, partial_tail): the whole lines of a tail read — the first one dropped when the read began mid-file,
    the last one when it has no newline yet (returned as partial_tail, b"" when none)."""
    parts = data.split(b"\n")
    tail = parts.pop()                               # b"" when the data ends with a newline
    if not whole and parts:
        parts.pop(0)
    return [p for p in parts if p.strip()], tail


# --- the reader: problems, paths and texts ---------------------------------------------------------------------------

class Reader:
    """One feed output's reads: `problems` collects what could not be read; `text` False = every text field null.

    `home` = the engine home (absolute); `environ` = the variables whose secret-looking values a text never shows
    (incidents.redact_text) and whose HOME becomes `~`."""

    def __init__(self, home, environ=None, text=True):
        self.home = os.path.normpath(home)
        self.records = os.path.join(self.home, "records")
        self.environ = dict(environ or {})
        self.text = text
        self.problems = []
        self._masks = _masks(self.home, self.records, self.environ.get("HOME"))

    # problems
    def where(self, path):
        """A path below the engine home as it shows in a problem (`$GLD/…`), anything else masked."""
        return self.mask(path)

    def problem(self, path, code, detail=None):
        p = {"where": self.where(path), "code": code, "detail": None if detail is None else self.mask(str(detail))[:300]}
        if p not in self.problems:                      # a file read twice in one output is one problem
            self.problems.append(p)

    # reads
    def json(self, path, missing_ok=True):
        """The JSON object of a record, or None (absent — a problem unless `missing_ok`; unreadable or not a JSON
        object — always a problem)."""
        try:
            data = read_whole(path, self.home)
        except FileNotFoundError:
            if not missing_ok:
                self.problem(path, "missing")
            return None
        except (fsafe.UnsafePath, OSError) as e:
            self.problem(path, "unreadable", type(e).__name__)
            return None
        try:
            obj = json.loads(data.decode("utf-8"))
        except (UnicodeDecodeError, ValueError) as e:
            self.problem(path, "not-json", type(e).__name__)
            return None
        if not isinstance(obj, dict):
            self.problem(path, "not-json", "not a JSON object")
            return None
        return obj

    def log_tail(self, path, n):
        """The last `n` lines of a log.jsonl as dicts (the oldest first). A last line without its newline is left
        out with one `incomplete-line` problem; a line that is not JSON is left out with a `bad-line` problem."""
        try:
            data, whole = read_tail(path, self.home, LOG_TAIL)
        except FileNotFoundError:
            return []
        except (fsafe.UnsafePath, OSError) as e:
            self.problem(path, "unreadable", type(e).__name__)
            return []
        lines, partial = complete_lines(data, whole)
        if partial.strip():
            self.problem(path, "incomplete-line", "the last line has no newline yet (being written)")
        out = []
        for raw in lines[-n:] if n else lines:
            try:
                obj = json.loads(raw.decode("utf-8"))
            except (UnicodeDecodeError, ValueError):
                self.problem(path, "bad-line")
                continue
            if isinstance(obj, dict):
                out.append(obj)
        return out

    def first_line(self, path):
        """The first line of a text file (its head only), or None."""
        try:
            data = read_head(path, self.home)
        except FileNotFoundError:
            return None
        except (fsafe.UnsafePath, OSError) as e:
            self.problem(path, "unreadable", type(e).__name__)
            return None
        return data.split(b"\n", 1)[0].decode("utf-8", "replace").strip() or None

    def line_count(self, path):
        """The number of non-empty lines of a text file, or None when it does not exist (its text is not kept)."""
        try:
            data = read_whole(path, self.home)
        except FileNotFoundError:
            return None
        except (fsafe.UnsafePath, OSError) as e:
            self.problem(path, "unreadable", type(e).__name__)
            return None
        return sum(1 for l in data.split(b"\n") if l.strip())

    def last_stream_line(self, path):
        """Attempt.last_line of a stream.jsonl: {ts, type, tool, text, truncated} from the last whole line in its
        last STREAM_TAIL bytes, or None (no stream). A last line longer than the read: text null, truncated."""
        try:
            data, whole = read_tail(path, self.home, STREAM_TAIL)
        except FileNotFoundError:
            return None
        except (fsafe.UnsafePath, OSError) as e:
            self.problem(path, "unreadable", type(e).__name__)
            return None
        lines, _ = complete_lines(data, whole)
        if not lines:
            return {"ts": None, "type": None, "tool": None, "text": None, "truncated": bool(data)}
        try:
            obj = json.loads(lines[-1].decode("utf-8"))
        except (UnicodeDecodeError, ValueError):
            return {"ts": None, "type": None, "tool": None, "text": None, "truncated": False}
        return self.summarize_stream_line(obj)

    def summarize_stream_line(self, obj):
        if not isinstance(obj, dict):
            return {"ts": None, "type": None, "tool": None, "text": None, "truncated": False}
        kind = obj.get("type") if isinstance(obj.get("type"), str) else None
        tool = text = None
        content = (obj.get("message") or {}).get("content") if isinstance(obj.get("message"), dict) else None
        for item in content if isinstance(content, list) else ():
            if not isinstance(item, dict):
                continue
            if item.get("type") == "tool_use" and isinstance(item.get("name"), str):
                tool = item["name"]
                inp = item.get("input") if isinstance(item.get("input"), dict) else {}
                text = next((inp[k] for k in ("description", "command", "file_path", "pattern", "path")
                             if isinstance(inp.get(k), str)), None)
            elif item.get("type") == "text" and isinstance(item.get("text"), str):
                text = item["text"]
        if kind == "result" and isinstance(obj.get("result"), str):
            text = obj["result"]
        elif kind == "system" and isinstance(obj.get("subtype"), str):
            text = obj["subtype"]
        if kind == "user":
            text = None                                  # a tool's output: not shown
        ts = obj.get("timestamp") if isinstance(obj.get("timestamp"), str) else None
        return {"ts": norm_ts(ts), "type": kind, "tool": tool, "text": self.clip(text, 200, always=True),
                "truncated": False}

    # paths and texts
    def mask(self, s):
        """`s` with the engine home, its records and the user's home written $GLD, $RECORDS and ~."""
        if not isinstance(s, str):
            return s
        for rx, word in self._masks:
            s = rx.sub(word, s)
        return s

    def clip(self, s, n, always=False):
        """A text field: None under --no-text (unless `always` — a part of a field already null under it), else
        redacted (secrets, environment values), masked and cut to `n` characters."""
        if s is None or not isinstance(s, str) or (not self.text and not always):
            return None
        s = self.mask(incidents.redact_text(s, self.environ)[0])
        return s if len(s) <= n else s[: n - 1] + ELLIPSIS

    def scrub(self, obj):
        """Every string of an output masked and redacted again — what a field missed, this catches."""
        if isinstance(obj, str):
            return self.mask(incidents.redact_text(obj, self.environ)[0])
        if isinstance(obj, list):
            return [self.scrub(x) for x in obj]
        if isinstance(obj, dict):
            return {k: self.scrub(v) for k, v in obj.items()}
        return obj


def _masks(home, records, user_home):
    """(regex, word) pairs, the longest path first, each in its given and its resolved form."""
    pairs = []
    for path, word in ((records, "$RECORDS"), (home, "$GLD"), (user_home, "~")):
        if not isinstance(path, str) or not os.path.isabs(path) or os.path.normpath(path) == "/":
            continue
        for form in {os.path.normpath(path), os.path.realpath(path)}:
            pairs.append((form, word))
    pairs.sort(key=lambda p: -len(p[0]))
    return [(re.compile(re.escape(p) + r"(?=/|\Z|[^A-Za-z0-9_.\-])"), w) for p, w in pairs]


def norm_ts(ts):
    """`YYYY-MM-DDTHH:MM:SSZ` of a timestamp string (fractions dropped), or None."""
    if not isinstance(ts, str) or not _TS.match(ts):
        return None
    return ts[:19] + "Z"


# --- the records folders ---------------------------------------------------------------------------------------------

def repos(home, only=None):
    """The `owner/name` folders under <home>/records (sorted), or the `only` ones that have one."""
    root = os.path.join(home, "records")
    out = []
    try:
        owners = sorted(os.listdir(root))
    except (FileNotFoundError, NotADirectoryError):
        return []
    for owner in owners:
        try:
            names = sorted(os.listdir(os.path.join(root, owner)))
        except (NotADirectoryError, FileNotFoundError):
            continue
        for name in names:
            repo = f"{owner}/{name}"
            try:
                pathsmod.split_repo(repo)
            except ValueError:
                continue
            if os.path.isdir(os.path.join(root, owner, name)) and not os.path.islink(os.path.join(root, owner, name)):
                out.append(repo)
    return [r for r in out if not only or r in only]


def issue_folders(home, repo):
    """[(folder, issue, archived)] of a repository's records, the Issue numbers ascending: `N` (archived None) and a
    rolled-back run's `N.rolled-back-<ts>` (archived = <ts>). Links and anything else are left out."""
    owner, name = pathsmod.split_repo(repo)
    root = os.path.join(home, "records", owner, name)
    out = []
    try:
        names = os.listdir(root)
    except (FileNotFoundError, NotADirectoryError):
        return []
    for n in names:
        full = os.path.join(root, n)
        if os.path.islink(full) or not os.path.isdir(full):
            continue
        if n.isdigit() and n == str(int(n)) and int(n) > 0:
            out.append((full, int(n), None))
            continue
        m = ROLLED_BACK.match(n)
        if m:
            out.append((full, int(m.group(1)), m.group(2)))
    out.sort(key=lambda x: (x[1], x[2] or ""))
    return out


def folder_paths(home, repo, issue, folder):
    """pathsmod.EnginePaths of an Issue whose records are in `folder` (a rolled-back run's too)."""
    p = pathsmod.EnginePaths(home, repo, issue)
    if os.path.normpath(folder) != p.issue_dir:
        p.issue_dir = folder
        for attr, name in (("state", "state.json"), ("log", "log.jsonl"), ("engine_log", "engine.log"),
                           ("engine_rc", "engine.rc"), ("lock", "lock"), ("runs", "runs")):
            setattr(p, attr, os.path.join(folder, name))
        p.security_findings = os.path.join(folder, os.path.basename(p.security_findings))
        p.followups_dry_run = os.path.join(folder, os.path.basename(p.followups_dry_run))
    return p


# --- the envelope ----------------------------------------------------------------------------------------------------

SCHEMA = "gld-feed"
VERSION = 1
MINOR = 4
"""feed v1 (data/feed/v1-fields.json): `version` goes up for a breaking change only, `minor` for a field added
(1.3.0 D-10: the promise starts with the 1.3.0 release — until then a field may change without a minor). 1.3.0 L4:
minor 1 — IssueSummary.llm_story, IssueDetail.head / llm, Attempt.failure_kind, EngineState.local_llm. 1.4.0 merge 3
(coordinator decision of 12-09, FL-12): minor 2 — IssueDetail.overrides (P9) and Snapshot.flows (F1-8). 1.5.0:
minor 3, once for the whole version (later lanes add fields, not a number) — Disclosure.comments, Evidence.outcome,
RunFacts.source, DigestIssues.human_runs, IssueSummary / IssueDetail.human_runs; item 1 FlowSummary.adjustments
(FlowAdjustment); item 2 FlowSummary.maintenance (FlowMaintenance). 1.5.6 G7: minor 4 — FlowSummary.aftercare
(FlowAftercare, FlowAftercareEvent; features.flow-aftercare)."""
EXIT_OK, EXIT_USAGE, EXIT_REFUSED = 0, 2, 4
"""The exit codes feed v1 promises (§1.1): 0 done (a file that could not be read is a `problems[]` entry), 2 bad
arguments, 4 refused (no such repository / Issue / sprint in the records, an unsafe path)."""
DONE_STATUSES = (codes.StepStatus.DONE.value, codes.StepStatus.SKIPPED.value)
TITLE_MAX, NOTE_MAX, DETAIL_MAX, EVENTS_MAX = 160, 600, 200, 30
HEAD_MAX, STORY_MAX = 200, 360


class Refused(Exception):
    """feed exit 4: what the records do not have, or a path the feed will not read."""


def envelope(r, kind, data, now, plugin_root, cursor=None):
    """The feed v1 output: the envelope (§1.2) around `data`, every string scrubbed (Reader.scrub)."""
    v = driver._plugin_version(plugin_root) if plugin_root else "unknown"
    doc = {"schema": SCHEMA, "version": VERSION, "minor": MINOR, "kind": kind, "generated_at": store.now_ts(now),
           "engine": {"plugin_version": None if v == "unknown" else v, "engine_stage": defaults.ENGINE_STAGE},
           "cursor": cursor, "text": r.text, "problems": r.problems, "data": data}
    return r.scrub(doc)


# --- one Issue ---------------------------------------------------------------------------------------------------------

def _int(x):
    return x if isinstance(x, int) and not isinstance(x, bool) else None


def _num(x):
    return x if isinstance(x, (int, float)) and not isinstance(x, bool) else None


def _str(x):
    return x if isinstance(x, str) else None


def run_source(run):
    """1.5.0: who ran a run attempt's commands — facts run.source (1.3.0 E2: `human` = a person, with the engine's
    evidence helper), `engine` when the facts do not say."""
    return _str(run.get("source")) or "engine"


_SAME_AS_EXIT = (codes.CheckFailedReason.RUN_NONZERO.value, codes.CheckFailedReason.RUN_TIMEOUT.value)
"""The check-failed reasons that say no more than the exit code does: `red` and `timed-out` in Evidence.outcome."""
_EVIDENCE_REASONS = frozenset(r.value for r in codes.CheckFailedReason) - frozenset(_SAME_AS_EXIT)


def evidence_outcome(facts):
    """1.5.0 Evidence.outcome of one run attempt's facts.json ({} = none): the engine's own reason first — the detail
    of a check-failed outcome (evidence-env-failed, repro-not-red, …), or another failure code (infra, …) — and only
    without one `timed-out` / `green` / `red` from the run. None: no facts, or a run without an exit code."""
    out = facts.get("outcome") if isinstance(facts.get("outcome"), dict) else {}
    run = facts.get("run") if isinstance(facts.get("run"), dict) else {}
    code, detail = _str(out.get("code")), _str(out.get("detail"))
    if code == codes.FailureCode.CHECK_FAILED.value:
        if detail in _EVIDENCE_REASONS:
            return detail
    elif code:
        return code
    if run.get("timed_out") is True:
        return "timed-out"
    rc = _int(run.get("exit_code"))
    return None if rc is None else "green" if rc == 0 else "red"


def comment_facts(row):
    """1.5.0 CommentFacts of a disclosure report's `comments` row (1.3.0 C1), counts only — where the lines are stays in
    the pull request and the work log. None without the row (a report of before C1); status failed (the measurement
    failed) has no parts."""
    if not isinstance(row, dict) or not _str(row.get("status")):
        return None

    def part(p):
        if not isinstance(p, dict):
            return None
        def n(group, key):
            return _int((p.get(group) or {}).get(key)) or 0
        return {"tracking_strong": n("tracking", "strong"), "tracking_weak": n("tracking", "weak"),
                "commented_out": _int(p.get("commented_out")) or 0, "suppressions": n("suppressions", "count"),
                "suppressions_without_reason": n("suppressions", "without_reason"), "todo": n("todo", "count"),
                "todo_unlinked": n("todo", "unlinked")}
    return {"status": row["status"], "prod": part(row.get("prod")), "test": part(row.get("test"))}


def _pick(obj, keys, conv=_str):
    obj = obj if isinstance(obj, dict) else {}
    return {k: conv(obj.get(k)) for k in keys}


def stop_fields(stop):
    """Stop (data/feed/v1-fields.json): state.stop without its note — minor 5 (1.5.7 P5): `prerequisites`, the numbers a
    prerequisite-wait stop waits for (null for every other stop)."""
    out = _pick(stop, ("status", "reason", "step", "detail"))
    nums = stop.get("prerequisites") if isinstance(stop, dict) else None
    out["prerequisites"] = ([n for n in nums if isinstance(n, int) and not isinstance(n, bool)]
                            if isinstance(nums, list) else None)
    return out


class IssueView:
    """One Issue folder read once: state.json (store.load_state — the engine writes it atomically), the lock, the
    stop's question. `state` None = no readable state (a problem says why, unless the folder was just made)."""

    def __init__(self, r, repo, issue, folder=None, archived=None, stage=None, digest=(), llm=None):
        self.r, self.repo, self.issue, self.archived = r, repo, issue, archived
        self.llm = llm                                   # LlmContext when this machine uses the local model
        self.llm_active = False                          # … and the Issue's settings turn features.local-llm on
        self.stage = defaults.ENGINE_STAGE if stage is None else stage
        self.paths = folder_paths(r.home, repo, issue, folder or pathsmod.EnginePaths(r.home, repo, issue).issue_dir)
        self.digest = list(digest)                       # the Issue's digest lines (digest_lines)
        self.state = None
        try:
            self.state = store.load_state(self.paths)
            if self.state is None:
                r.problem(self.paths.state, "no-state", "the Issue folder has no state.json yet")
        except (store.CorruptFile, store.FormatMismatch, fsafe.UnsafePath, ValueError, OSError) as e:
            r.problem(self.paths.state, "state-unreadable", f"{type(e).__name__}: {e}")
        self.holder = None
        if archived is None:
            try:
                self.holder = lifecycle.lock_holder(self.paths)
            except (fsafe.UnsafePath, OSError) as e:
                r.problem(self.paths.lock, "unreadable", type(e).__name__)
        self.running = bool(self.holder) and self.holder.get("issue") == issue
        self.question = None
        st = self.state
        if st is not None and not self.running:
            try:
                soft = (lifecycle.soft_budget_answered(self.paths, st)
                        if ((st.get("stop") or {}).get("reason") == codes.StopReason.SOFT_BUDGET.value) else False)
            except (store.CorruptFile, store.FormatMismatch, fsafe.UnsafePath, ValueError, OSError):
                soft = False
            self.question = lifecycle.pending_question(st, self.stage, soft_answered=soft,
                                                       procedure=driver.recorded_procedure(st, self.stage))

    # parts of the summary
    def step(self):
        return next((s["id"] for s in (self.state or {}).get("steps") or () if s["status"] not in DONE_STATUSES), None)

    def all_done(self):
        steps = (self.state or {}).get("steps") or ()
        return bool(steps) and all(s["status"] in DONE_STATUSES for s in steps)

    def pr(self):
        g = (self.state or {}).get("github") or {}
        return {"number": g["pr_number"], "url": _str(g.get("pr_url"))} if _int(g.get("pr_number")) else None

    def waiting(self):
        return lifecycle.unapproved_irreversible(self.state) if self.state else []

    def reverted(self):
        """A digest rollback line of this Issue at or after this run's start (a merged PR reverted)."""
        start = (self.state or {}).get("created_at") or ""
        return any(l.get("action") == digestmod.REVERTED and (l.get("at") or "") >= start for l in self.digest)

    def human_runs(self):
        """1.5.0: human_runs of this run's last digest line (1.3.0 E2) — None without such a line, with a line that
        has none, and for an archived folder (its Issue's lines do not say which run they are of)."""
        if self.archived is not None or self.state is None:
            return None
        start = self.state.get("created_at") or ""
        last = next((l for l in reversed(self.digest) if l.get("kind") == digestmod.KIND_ISSUE
                     and (l.get("at") or "") >= start), {})
        return _int(last.get("human_runs"))

    def column(self):
        """The board column (§2.4, a closed list): the first rule that holds."""
        st = self.state or {}
        stop, q = st.get("stop") or {}, self.question or {}
        if self.running:
            return "running"
        if stop.get("status") == codes.StepStatus.NEEDS_LEADER.value or q.get("leader_turn"):
            return "needs-leader"
        if codes.waits_for_person(stop) or self.waiting():     # 1.5.7 P5: a prerequisite-wait is `stopped`
            return "needs-human"
        if q.get("crashed"):
            return "crashed"
        if st.get("closed"):
            return "closed"
        if self.archived is not None or self.reverted():
            return "rolled-back"
        if self.all_done():
            return "in-review" if self.pr() else "done"
        if stop or any(s["status"] == codes.StepStatus.FAILED.value for s in st.get("steps") or ()):
            return "stopped"
        return "idle"

    def title(self):
        """The first line of the newest in/issue.md of the steps' latest attempts, without `Issue N: `."""
        best = None
        for s in (self.state or {}).get("steps") or ():
            n = s.get("latest_attempt")
            if not n:
                continue
            p = os.path.join(self.paths.runs, s["id"], str(n), "in", "issue.md")
            try:
                m = os.lstat(p).st_mtime_ns
            except OSError:
                continue
            if best is None or m > best[0]:
                best = (m, p)
        line = self.r.first_line(best[1]) if best else None
        if line:
            line = re.sub(r"\AIssue [0-9]+:\s*", "", line)
        return self.r.clip(line, TITLE_MAX)

    def cost(self):
        t = (self.state or {}).get("totals") or {}
        return {"total": _num(t.get("cost_usd")) or 0.0, "role": _num(t.get("cost_role_usd")),
                "leader": _num(t.get("cost_leader_usd")), "warnings": _int(t.get("warnings")) or 0,
                "partial": self.running}

    def summary(self):
        """IssueSummary (data/feed/v1-fields.json)."""
        st = self.state or {}
        stop = st.get("stop")
        q = self.question
        proc = st.get("procedure") or {}
        return {
            "repo": self.repo, "issue": self.issue, "archived": self.archived, "title": self.title(),
            "column": self.column(), "running": self.running, "step": self.step(),
            "stop": stop_fields(stop) if stop else None,
            "question": ({"allowed_answers": [a for a in q.get("allowed_answers") or () if isinstance(a, str)],
                          "leader_turn": bool(q.get("leader_turn")), "crashed": bool(q.get("crashed"))} if q else None),
            "pr": self.pr(), "cost": self.cost(), "attempts": _int((st.get("totals") or {}).get("attempts")) or 0,
            "mode": _str(st.get("mode")), "sprint": _int(st.get("sprint")), "epic": _int(st.get("epic")),
            "template": ({"name": _str(proc.get("template")), "version": _str(proc.get("template_version")),
                          "revision": _int(st.get("revision"))} if st else None),
            "created_at": norm_ts(st.get("created_at")), "updated_at": norm_ts(st.get("updated_at")),
            "plugin_version": _str(st.get("plugin_version")), "llm_story": None, "human_runs": self.human_runs(),
        }

    # the detail
    def attempt_numbers(self, step):
        try:
            return sorted(int(x) for x in os.listdir(os.path.join(self.paths.runs, step)) if x.isdigit())
        except (FileNotFoundError, NotADirectoryError):
            return []

    def brief(self, step, n):
        return self.r.json(os.path.join(self.paths.runs, step, str(n), "brief.json")) or {}

    def attempt(self, step, n, latest):
        """Attempt (the agent in the process) of runs/<step>/<n>/ — brief.json (names only), facts.json,
        result.json (codes and its note), the stream's last line. settings.json, srt.json and in/ are not read."""
        d = os.path.join(self.paths.runs, step, str(n))
        r = self.r
        brief, facts, result = self.brief(step, n), r.json(os.path.join(d, "facts.json")), \
            r.json(os.path.join(d, "result.json"))
        fs = (facts or {}).get("session") if isinstance((facts or {}).get("session"), dict) else {}
        bs = brief.get("session") if isinstance(brief.get("session"), dict) else {}
        out_ = (facts or {}).get("outcome") if isinstance((facts or {}).get("outcome"), dict) else None
        if facts is not None:
            state = "done" if (out_ or {}).get("status", "done") in DONE_STATUSES else "failed"
        elif self.running and latest and any(s["id"] == step and s["status"] == codes.StepStatus.RUNNING.value
                                             for s in (self.state or {}).get("steps") or ()):
            state = "running"
        else:
            state = "no-facts"
        res = None
        if result is not None:
            bb = result.get("blocked_by") if isinstance(result.get("blocked_by"), dict) else None
            res = {"status": _str(result.get("status")), "verdict": _str(result.get("verdict")),
                   "blocked_by": _pick(bb, ("kind", "category")) if bb else None,
                   "outputs": [o for o in result.get("outputs") or () if isinstance(o, str)],
                   "checks": [{"id": c["id"], "result": _str(c.get("result"))}
                              for c in result.get("checks") or () if isinstance(c, dict) and isinstance(c.get("id"), str)]}
        run = (facts or {}).get("run") if isinstance((facts or {}).get("run"), dict) else None
        changed = (facts or {}).get("changed_files")
        return {
            "step": step, "attempt": n, "kind": _str((facts or {}).get("kind")) or _str(brief.get("kind")),
            "role": _str(brief.get("role")), "role_class": _str(brief.get("role_class")),
            "model": _str(fs.get("model")) or _str(bs.get("model")), "effort": _str(fs.get("effort")) or _str(bs.get("effort")),
            "state": state, "started_at": norm_ts((facts or {}).get("started_at")) or norm_ts(brief.get("created_at")),
            "ended_at": norm_ts((facts or {}).get("ended_at")), "duration_s": _num((facts or {}).get("duration_s")),
            "cost_usd": _num(fs.get("cost_usd")), "num_turns": _int(fs.get("num_turns")), "end": _str(fs.get("end")),
            "inputs": [r.mask(x) for x in brief.get("inputs") or () if isinstance(x, str)],
            "in_files": [x for x in brief.get("in_files") or () if isinstance(x, str)],
            "outcome": ({"status": _str(out_.get("status")), "code": _str(out_.get("code")),
                         "detail": r.clip(out_.get("detail"), DETAIL_MAX)} if out_ else None),
            "result": res, "note": r.clip((result or {}).get("note"), NOTE_MAX),
            "last_line": r.last_stream_line(os.path.join(d, "stream.jsonl")) if r.text else None,
            "run": _pick(run, ("name",)) | {"exit_code": _int(run.get("exit_code")),
                                            "timed_out": run.get("timed_out") if isinstance(run.get("timed_out"), bool)
                                            else None, "source": run_source(run)} if run else None,
            "changed_files": len(changed) if isinstance(changed, list) else None,
            "failure_kind": self.failure_kind(step, n, facts) if facts is not None else None,
        }

    def failure_kind(self, step, n, facts=None):
        """Attempt.failure_kind {kind, source} of a red run attempt C1 classifies: the rules' kind (source rule), or
        — the rules saying `unknown`, the local model on for this Issue — a checked answer of the cache (source llm).
        None for any other attempt."""
        src = failure_source(llm_reader(self.r.home, self.r.environ), self.paths.runs, step, n, facts)
        if src is None:
            return None
        if src["rule"] == "unknown" and self.llm_active:
            e = self.llm.entry("run-failure-kind", self.repo, src["input"])
            if e and e.get("status") == "ok" and isinstance((e.get("output") or {}).get("kind"), str):
                return {"kind": e["output"]["kind"], "source": "llm"}
        return {"kind": src["rule"], "source": "rule"}

    def steps(self, all_attempts=False):
        out = []
        for s in (self.state or {}).get("steps") or ():
            n = s.get("latest_attempt")
            nums = self.attempt_numbers(s["id"])
            brief = self.brief(s["id"], n) if n else {}
            out.append({"id": s["id"], "status": s["status"], "kind": _str(brief.get("kind")),
                        "role": _str(brief.get("role")), "latest_attempt": _int(n), "attempts": len(nums),
                        "on_fail_count": _int(s.get("on_fail_count")) or 0, "reason": _str(s.get("reason")),
                        "latest": self.attempt(s["id"], n, True) if n else None,
                        "all": [self.attempt(s["id"], k, k == n) for k in nums] if all_attempts else None})
        return out

    def events(self):
        out = []
        for l in self.r.log_tail(self.paths.log, EVENTS_MAX):
            data = l.get("data") if isinstance(l.get("data"), dict) else {}
            code = _str(l.get("code")) or _str(data.get("code"))
            out.append({"ts": norm_ts(l.get("ts")), "event": _str(l.get("event")) or "?", "who": _str(l.get("who")),
                        "step": _str(l.get("step")), "attempt": _int(l.get("attempt")), "from": _str(l.get("from")),
                        "to": _str(l.get("to")), "code": code})
        return out

    def irreversible(self):
        irr = (self.state or {}).get("irreversible")
        if not irr:
            return None
        keys = ("category", "level", "code", "path", "step")
        return {"detected": [_pick(d, keys) for d in irr.get("detected") or ()],
                "waiting": [_pick(d, keys) for d in self.waiting()]}

    def codes_of(self, key, keys, conv=None):
        conv = conv or {}
        return [{k: conv.get(k, _str)(x.get(k)) for k in keys} for x in (self.state or {}).get(key) or ()
                if isinstance(x, dict)]

    def followups(self):
        return self.codes_of("followups", ("key", "kind", "disposition", "number", "dry_run"),
                             {"number": _int, "dry_run": lambda v: v if isinstance(v, bool) else None})

    def included_fixes(self):
        return self.codes_of("included_fixes", ("id", "from_step", "role", "kind", "handled_by", "verdict"))

    def security_findings(self):
        n = self.r.line_count(self.paths.security_findings)
        return None if n is None else {"count": n}

    def features(self):
        """(features {name: {on, reason}} or None, unknown names, from {issue, base_sha} or None): the switches of
        the settings at this run's base commit (cli._base_features — a display only)."""
        if not self.state:
            return None, [], None
        from . import cli as climod                       # cli registers the feed: imported when first used
        st = climod._base_features(self.state)
        if st is None:
            return None, [], None
        return switch_map(st), list(st.get("unknown") or ()), {"issue": self.issue, "base_sha": self.state["base_sha"]}

    def detail(self, all_attempts=False):
        """IssueDetail: IssueSummary and the steps, attempts, leader calls and events (feed issue)."""
        st = self.state or {}
        proc = st.get("procedure")
        feats, unknown, _ = self.features()
        self.llm_active = self.llm is not None and llm_switch(feats)
        lc_keys = ("kind", "situation", "answer", "reason", "step", "failed")
        d = dict(self.summary(), **{
            "procedure": (dict(_pick(proc, ("path", "commit", "template", "template_version")),
                               revision=_int(st.get("revision"))) if isinstance(proc, dict) else None),
            "steps": self.steps(all_attempts),
            "leader_calls": [dict(_pick(c, lc_keys), k=_int(c.get("k")), cost_usd=_num(c.get("cost_usd")))
                             for c in st.get("leader_calls") or () if isinstance(c, dict)],
            "events": self.events(), "irreversible": self.irreversible(), "followups": self.followups(),
            "included_fixes": self.included_fixes(),
            "requests": self.codes_of("requests", ("from_step", "op", "step", "trigger", "outcome", "reason")),
            "security_findings": self.security_findings(), "features": feats, "features_unknown": unknown,
        })
        d["head"] = self.r.clip(llmtasks.issue_head(d), HEAD_MAX)
        d["llm"] = self.llm_fields() if self.llm_active else None
        d["llm_story"] = ((d["llm"] or {}).get("story") or {}).get("text")
        d["overrides"] = _overrides(st.get("overrides"))                 # 1.4.0 P9
        return d

    def story_key(self):
        """The issue-story cache key of this Issue now (None when the machine does not use the local model)."""
        if self.llm is None or self.state is None:
            return None
        view = IssueView(llm_reader(self.r.home, self.r.environ), self.repo, self.issue, self.paths.issue_dir,
                         self.archived, self.stage, self.digest)
        return self.llm.key("issue-story", llmtasks.issue_input(story_source(view)))

    def llm_fields(self):
        """IssueDetail.llm {story}: the checked issue-story answer of this Issue's input now (text null under
        --no-text, or for a fallback — never shown), None when there is none."""
        key = self.story_key()
        return {"story": self.llm.story(self.repo, key, self.r) if key else None}


# --- the local model's inputs (1.3.0 L3, v130/l1-local-llm-design.md §1) -----------------------------------------------

def llm_reader(home, environ=None):
    """The reader of the local model's inputs: redacted and masked exactly as every feed text (the secret-looking
    environment values too — 1.3.0 L7: an input without them left such a value in requests.jsonl and the cache).
    The worker and a dashboard watcher of another environment make the same input — and the same cache key — unless a
    text holds one of those values; then the answer is asked for again, never shown for another text."""
    return Reader(home, environ, True)


def llm_switch(feats):
    """features.local-llm of a switch map (switch_map) — no map (the settings unread) is off."""
    return bool(((feats or {}).get("local-llm") or {}).get("on"))


class LlmContext:
    """The local model's answers the feed may show (llmtasks.machine_settings: llm.json enabled, not GLD_LLM=off);
    a key is the worker's — the same input, model digest and options."""

    def __init__(self, home, cfg):
        self.home, self.cfg = home, cfg

    @classmethod
    def of(cls, home, environ):
        cfg, _ = llmtasks.machine_settings(home, environ)
        return cls(home, cfg) if cfg is not None and cfg.get("model_digest") else None

    def key(self, task, input_text):
        if not llmtasks.task_on(self.cfg, task):
            return None
        return llmtasks.cache_key(task, input_text, self.cfg["model_digest"], llmtasks.options(task, self.cfg["num_ctx"]))

    def entry(self, task, repo, input_text):
        key = self.key(task, input_text)
        return llmtasks.read_cache(self.home, task, repo, key) if key else None

    def story(self, repo, key, r, task="issue-story"):
        """{text, status, code, model, at} of an issue-story (sprint-story) entry, None when there is none."""
        e = llmtasks.read_cache(self.home, task, repo, key)
        if not e:
            return None
        ok = e.get("status") == "ok"
        return {"text": r.clip((e.get("output") or {}).get("story"), STORY_MAX) if ok else None,
                "status": _str(e.get("status")), "code": _str(e.get("code")), "model": _str(e.get("model")),
                "at": norm_ts(e.get("at"))}

    def stat(self, task, repo, key):
        return _stat(llmtasks.cache_path(self.home, task, repo, key)) if key else None


def repo_llm_switch(home, environ, repo, now=None):
    """features.local-llm of a repository as the snapshot's row says (its newest Issue's base commit settings)."""
    try:
        doc, _ = Snapshot(home, environ, False, [repo]).build(now)
    except Refused:
        return False
    return any(llm_switch(row["features"]) for row in doc["data"]["repos"] if row["repo"] == repo)


def sprint_story_input(home, environ, repo, data, llm):
    """The sprint-story input of a feed Sprint `data`: its members and each member's checked issue-story (the cache,
    with the same keys as the worker's)."""
    r = llm_reader(home, environ)
    stories = {}
    for m in data.get("members") or ():
        n = m.get("issue")
        if not isinstance(n, int) or not os.path.isdir(pathsmod.EnginePaths(home, repo, n).issue_dir):
            continue
        key = IssueView(r, repo, n, llm=llm).story_key()
        st = llm.story(repo, key, r) if key else None
        if st and st["text"]:
            stories[n] = st["text"]
    return llmtasks.sprint_input(data, stories)


def local_llm_state(home, environ, now):
    """EngineState.local_llm: whether this machine uses the local model, its model, today's calls, their fallback
    share and the last failure code (calls.jsonl — the server itself is never asked here)."""
    cfg, _ = llmtasks.machine_settings(home, environ)
    day = _date(now)
    today = [c for c in llmtasks.read_calls(home, now - 86400) if (c.get("at") or "")[:10] == day]
    return {"enabled": cfg is not None, "model": _str((cfg or {}).get("model")), "calls_today": len(today),
            "fallback_rate": round(sum(1 for c in today if c.get("status") != "ok") / len(today), 3) if today else None,
            "last_code": next((_str(c.get("code")) for c in reversed(today) if c.get("code")), None)}


def story_source(view):
    """The issue-story source of an IssueView (read with llm_reader): llmtasks.issue_input's fields."""
    st = view.state or {}
    proc = st.get("procedure") or {}
    steps = []
    for s in st.get("steps") or ():
        n = s.get("latest_attempt")
        res = view.r.json(os.path.join(view.paths.runs, s["id"], str(n), "result.json")) if n else None
        steps.append({"id": s["id"], "status": s["status"], "attempts": len(view.attempt_numbers(s["id"])),
                      "on_fail_count": _int(s.get("on_fail_count")) or 0, "verdict": _str((res or {}).get("verdict")),
                      "note": view.r.clip((res or {}).get("note"), NOTE_MAX)})
    return {"issue": view.issue, "title": view.title(),
            "template": " ".join(x for x in (_str(proc.get("template")), _str(proc.get("template_version"))) if x),
            "steps": steps,
            "leader_calls": [_pick(c, ("situation", "answer", "reason")) for c in st.get("leader_calls") or ()
                             if isinstance(c, dict)],
            "followups": view.followups()}


_LOG_NAME = re.compile(r"\A[A-Za-z0-9][A-Za-z0-9._-]{0,80}\Z")


def failure_source(r, runs_dir, step, n, facts=None):
    """The run-failure-kind source of one attempt: {step, attempt, rule, input} for a red run attempt C1 classifies
    (facts outcome detail run-nonzero / required-check-fail, a run log), else None. `r` = an llm_reader."""
    d = os.path.join(runs_dir, step, str(n))
    facts = (r.json(os.path.join(d, "facts.json")) if facts is None else facts) or {}
    run = facts.get("run") if isinstance(facts.get("run"), dict) else None
    if not run or not llmtasks.failure_target(facts.get("outcome")):
        return None
    log = run.get("log_file")
    if not isinstance(log, str) or not _LOG_NAME.match(log):
        return None
    try:
        data, _ = read_tail(os.path.join(d, log), r.home, llmtasks.LOG_TAIL_BYTES)
    except FileNotFoundError:
        return None
    except (fsafe.UnsafePath, OSError) as e:
        r.problem(os.path.join(d, log), "unreadable", type(e).__name__)
        return None
    text = r.scrub(llmtasks.clean_log(data))
    name = _str(run.get("name"))
    return {"step": step, "attempt": n, "rule": llmtasks.failure_rule(step, name, run, text),
            "input": llmtasks.failure_input(step, name, text)}


def failure_sources(view):
    """failure_source of every attempt of every step of an IssueView (read with llm_reader)."""
    out = []
    for s in (view.state or {}).get("steps") or ():
        for n in view.attempt_numbers(s["id"]):
            got = failure_source(view.r, view.paths.runs, s["id"], n)
            if got:
                out.append(got)
    return out


def switch_map(st):
    """{name: {on, reason}} of a features.state: on = enabled; reason = repository / default, or why a switch that
    is on has no effect."""
    out = {}
    for name, s in st["known"].items():
        reason = s["source"]
        if s["on"] and not s["built"]:
            reason = "not in this version"
        elif s["on"] and not s["enabled"]:
            reason = "needs " + " and ".join(featuresmod._off_needs(st, name))
        out[name] = {"on": bool(s["enabled"]), "reason": reason}
    return out


def digest_lines(home, repo):
    """{issue: [its issue and rollback lines, in file order]} of a repository's digest (only when its records folder
    exists)."""
    if not os.path.isdir(pathsmod.repo_records(home, repo)):
        return {}
    lines, _ = digestmod.read(home, repo)
    out = {}
    for l in lines:
        if l.get("kind") in (digestmod.KIND_ISSUE, digestmod.KIND_ROLLBACK):
            out.setdefault(l.get("issue"), []).append(l)
    return out


def _overrides(rec):
    """1.4.0 P9: IssueOverrides of state.overrides, or None (the Issue started with features.repo-contracts off)."""
    if not isinstance(rec, dict):
        return None
    blob = rec.get("manifest_blob")
    return {"manifest_blob": blob if isinstance(blob, str) else None,
            "applied": [str(i) for i in rec.get("applied") or ()],
            "stale": [str(i) for i in rec.get("stale") or ()],
            "skipped": [{"id": str(x.get("id")), "reason": str(x.get("reason"))} for x in rec.get("skipped") or ()
                        if isinstance(x, dict)]}


def issue_doc(home, repo, issue, environ=None, text=True, attempts="latest", now=None, plugin_root=None, stage=None):
    """`feed issue`: the envelope of IssueDetail. Refused when the records have no folder for the Issue."""
    r = Reader(home, environ, text)
    p = pathsmod.EnginePaths(home, repo, issue)
    if not os.path.isdir(p.issue_dir) or os.path.islink(p.issue_dir):
        raise Refused(f"no engine records of {repo}#{issue}")
    view = IssueView(r, repo, issue, stage=stage, digest=digest_lines(home, repo).get(issue, ()),
                     llm=LlmContext.of(home, environ))
    return envelope(r, "issue", view.detail(all_attempts=attempts == "all"), now, plugin_root)


# --- review and sprint -------------------------------------------------------------------------------------------------

def _latest_json(view, name, steps):
    """(step, attempt, object) of the newest `name` among the latest attempts of `steps` (by file mtime), or None."""
    best = None
    for s in steps:
        n = s.get("latest_attempt")
        if not n:
            continue
        p = os.path.join(view.paths.runs, s["id"], str(n), name)
        st = _stat(p)
        if st and (best is None or st[0] > best[0]):
            best = (st[0], s["id"], n, p)
    if best is None:
        return None
    obj = view.r.json(best[3])
    return None if obj is None else (best[1], best[2], obj)


def review_data(view):
    """Review (§1.4): what the engine checked, first — the evidence runs, mutations, review verdicts, the done gate,
    disclosure, the change — from the records only (the walkthrough's own scan is not recorded, so not here)."""
    r, st = view.r, view.state or {}
    steps = st.get("steps") or ()
    evidence, reviews, changed = [], [], []
    for s in steps:
        n = s.get("latest_attempt")
        if not n:
            continue
        d = os.path.join(view.paths.runs, s["id"], str(n))
        brief = view.brief(s["id"], n)
        if brief.get("kind") == codes.StepKind.RUN.value:
            facts = r.json(os.path.join(d, "facts.json")) or {}
            run = facts.get("run") if isinstance(facts.get("run"), dict) else {}
            spec = brief.get("run") if isinstance(brief.get("run"), dict) else {}
            evidence.append({"step": s["id"], "attempt": n, "command": _str(run.get("name")) or _str(spec.get("name")),
                             "cmd": r.clip(spec.get("cmd"), DETAIL_MAX), "exit_code": _int(run.get("exit_code")),
                             "timed_out": run.get("timed_out") if isinstance(run.get("timed_out"), bool) else None,
                             "outcome": evidence_outcome(facts)})
        if brief.get("result_kind") == codes.ResultKind.REVIEW.value:     # the engine's review steps (review-*, qa …)
            res = r.json(os.path.join(d, "result.json"))
            if res is not None:
                reviews.append({"step": s["id"], "attempt": n, "role": _str(brief.get("role")),
                                "verdict": _str(res.get("verdict")), "status": _str(res.get("status")),
                                "checks": [{"id": c["id"], "result": _str(c.get("result"))} for c in res.get("checks") or ()
                                           if isinstance(c, dict) and isinstance(c.get("id"), str)],
                                "note": r.clip(res.get("note"), NOTE_MAX)})
    dev = [s for s in steps if s.get("latest_attempt")
           and view.brief(s["id"], s["latest_attempt"]).get("role_class") == codes.RoleClass.WORK.value
           and view.brief(s["id"], s["latest_attempt"]).get("kind") == codes.StepKind.ROLE.value]
    got = _latest_json(view, "facts.json", dev)
    for c in (got[2].get("changed_files") if got else None) or ():
        if isinstance(c, dict) and isinstance(c.get("path"), str):
            changed.append({"path": c["path"], "change": _str(c.get("change"))})
    disc = _latest_json(view, "disclosure.json", steps)
    gate = next((s for s in steps if s["id"] == codes.CheckKind.DONE_GATE.value and s.get("latest_attempt")), None)
    gres = r.json(os.path.join(view.paths.runs, gate["id"], str(gate["latest_attempt"]), "result.json")) if gate else None
    allowed = st.get("allowed_test_changes")
    return {"repo": view.repo, "issue": view.issue, "title": view.title(), "pr": view.pr(),
            "outcome": digestmod.outcome_of(st) if st else None, "cost": view.cost(), "evidence": evidence,
            "mutations": mutations(view), "reviews": reviews,
            "done_gate": ({"answer": _str(gres.get("answer")), "reason": _str(gres.get("reason")),
                           "note": r.clip(gres.get("note"), NOTE_MAX)} if gres else None),
            "irreversible": view.irreversible(), "included_fixes": view.included_fixes(),
            "followups": view.followups(), "tests_changed_allowed": len(allowed) if isinstance(allowed, list) else 0,
            "disclosure": ({"declared": len(disc[2]["declared"]) if isinstance(disc[2].get("declared"), list)
                            else (_int(disc[2].get("declared")) or 0), "undeclared": _int(disc[2].get("undeclared")) or 0,
                            "comments": comment_facts(disc[2].get("comments"))}
                           if disc else None),
            "security_findings": view.security_findings(), "changed_files": changed}


def mutations(view):
    """{head, killed, survived, other, record} of the mutation proof at the Issue's last head (else the newest one)."""
    root = os.path.join(view.paths.issue_dir, pathsmod.MUTATIONS_DIR)
    try:
        heads = [h for h in os.listdir(root) if re.fullmatch(r"[0-9a-f]{40}([0-9a-f]{24})?", h)]
    except (FileNotFoundError, NotADirectoryError):
        return None
    last = (view.state or {}).get("last_head")
    rec = {h: os.path.join(root, h, pathsmod.MUTATION_RECORD) for h in heads}
    there = {h: _stat(p) for h, p in rec.items() if _stat(p)}
    if not there:
        return None
    head = last if last in there else max(there, key=lambda h: there[h][0])
    obj = view.r.json(rec[head])
    if obj is None:
        return None
    rows = [x for x in obj.get("rows") or () if isinstance(x, dict)]
    killed = sum(1 for x in rows if x.get("status") == "killed")
    survived = sum(1 for x in rows if x.get("status") == "survived")
    return {"head": head, "killed": killed, "survived": survived, "other": len(rows) - killed - survived,
            "record": f"{pathsmod.MUTATIONS_DIR}/{head}/{pathsmod.MUTATION_RECORD}"}


REVIEW_SWITCH = "review-feed"


def review_switch_off(repo_dir, environ=None):
    """1.5.6 E6: `feed review --repo-dir DIR` — None when features.review-feed is on in the settings committed on DIR's
    default line (gitops.default_line_settings, the line the engine reads — the working folder's file never counts),
    else the one `off: …` line saying where it was read."""
    try:
        ref, sha, raw = gitops.default_line_settings(os.path.abspath(repo_dir), None, environ)
    except (gitops.GitError, OSError):
        return f"off: features.{REVIEW_SWITCH} — no default line in {repo_dir} (nothing read)"
    if raw is not None and featuresmod.enabled(raw, REVIEW_SWITCH):
        return None
    why = "no engine settings" if raw is None else "switched off"
    return f"off: features.{REVIEW_SWITCH} — {why} on {ref} ({sha[:12]}) (nothing read)"


def review_doc(home, repo, issue, environ=None, text=True, now=None, plugin_root=None, stage=None):
    """`feed review`: the envelope of Review. Refused when the records have no folder or no state for the Issue."""
    r = Reader(home, environ, text)
    p = pathsmod.EnginePaths(home, repo, issue)
    if not os.path.isdir(p.issue_dir) or os.path.islink(p.issue_dir):
        raise Refused(f"no engine records of {repo}#{issue}")
    view = IssueView(r, repo, issue, stage=stage, digest=digest_lines(home, repo).get(issue, ()))
    return envelope(r, "review", review_data(view), now, plugin_root)


def _epoch_ts(x):
    x = _num(x)
    return store.now_ts(x) if x is not None else None


def sprint_doc(home, repo, tracker, environ=None, now=None, plugin_root=None, switch=None):
    """`feed sprint`: sprint.status_report in the v1 shape. Refused when the records have no such sprint. 1.3.0 L9:
    `head` (deterministic, always) and `llm` {story} — the local model's checked sprint-story with the machine's local
    model and the repository's features.local-llm on (`switch`: the caller's repository row, else read here)."""
    from . import sprint as sprintmod                    # the supervisor's module: loaded for this command only
    r = Reader(home, environ, True)
    sp = pathsmod.SprintPaths(home, repo, tracker)
    if not os.path.isdir(sp.dir) or os.path.islink(sp.dir):
        raise Refused(f"no sprint {repo}#{tracker} in the engine records")
    try:
        rep = sprintmod.status_report(sp)
    except (store.CorruptFile, store.FormatMismatch, fsafe.UnsafePath, ValueError, OSError) as e:
        r.problem(sp.state, "sprint-unreadable", f"{type(e).__name__}: {e}")
        holder = lifecycle.sprint_lock_holder(sp)
        rep = {"running": bool(holder) and holder.get("issue") == tracker, "pid": (holder or {}).get("pid"),
               "rc": None, "sprint": None, "members": []}
    sj = rep.get("sprint")
    members = []
    for m in rep.get("members") or ():
        if m.get("engine_problem"):
            r.problem(pathsmod.EnginePaths(home, repo, m["issue"]).state, "state-unreadable", m["engine_problem"])
        e = m.get("engine")
        members.append({
            **{k: _int(m.get(k)) for k in ("issue", "base_dep", "cause", "pr")},
            **{k: _str(m.get(k)) for k in ("kind", "outcome", "block", "stop_reason", "stop_detail")},
            "draft": m.get("draft") if isinstance(m.get("draft"), bool) else None, "cost_usd": _num(m.get("cost_usd")),
            "started": norm_ts(m.get("started")), "ended": norm_ts(m.get("ended")),
            "engine": ({"finished": bool(e.get("finished")), "closed": bool(e.get("closed")), "step": _str(e.get("step")),
                        "running": bool(e.get("running")),
                        "stop": stop_fields(e["stop"]) if e.get("stop") else None,
                        "cost_split": ({"role": e["cost_split"]["role"], "leader": e["cost_split"]["leader"]}
                                       if isinstance(e.get("cost_split"), dict) else None)} if e else None)})
    bc = (sj or {}).get("base_check")
    data = {"repo": repo, "tracker": tracker, "running": bool(rep.get("running")), "pid": _int(rep.get("pid")),
            "rc": _int(rep.get("rc")),
            "sprint": ({"run": _int(sj.get("run")), "state": _str(sj.get("state")), "halt": _str(sj.get("halt")),
                        "plugin_version": _str(sj.get("plugin_version")), "started": norm_ts(sj.get("started")),
                        "ended": norm_ts(sj.get("ended")), "window": _str(sj.get("window")),
                        "allow_red_base": sj.get("allow_red_base") if isinstance(sj.get("allow_red_base"), bool) else None,
                        "base_check": ({"sha": _str(bc.get("sha")), "ok": bc.get("ok") if isinstance(bc.get("ok"), bool)
                                        else None} if isinstance(bc, dict) else None),
                        "quota_reset_at": _epoch_ts(sj.get("quota_reset_at")),
                        "order": [x for x in sj.get("order") or () if _int(x)]} if sj else None),
            "members": members}
    data["head"] = r.clip(llmtasks.sprint_head(data), HEAD_MAX)
    data["llm"] = None
    llm = LlmContext.of(home, environ)
    if llm is not None and (switch if switch is not None else repo_llm_switch(home, environ, repo, now)):
        key = llm.key("sprint-story", sprint_story_input(home, environ, repo, data, llm))
        data["llm"] = {"story": llm.story(repo, key, r, "sprint-story") if key else None}
    return envelope(r, "sprint", data, now, plugin_root)


# --- the snapshot ------------------------------------------------------------------------------------------------------

SINCE_DAYS = 90
"""feed snapshot: the Issues whose records changed in the last SINCE_DAYS days (and every running one) — D-8."""
USAGE_DAYS = 30
INBOX_ORDER = ("needs-human", "needs-leader", "irreversible-waiting", "pr-open")
CURSOR_PREFIX = "c1."


def _stat(path):
    try:
        st = os.lstat(path)
    except OSError:
        return None
    return [st.st_mtime_ns, st.st_size]


def folder_fingerprint(folder):
    """What feed watch / --changed-since compare of an Issue folder: (mtime_ns, size) of state.json, log.jsonl and
    the lock — stat only, nothing read."""
    return [_stat(os.path.join(folder, n)) for n in ("state.json", "log.jsonl", "lock")]


def _hash(obj):
    return hashlib.sha256(json.dumps(obj, sort_keys=True).encode()).hexdigest()[:16]


def encode_cursor(obj):
    return CURSOR_PREFIX + base64.urlsafe_b64encode(zlib.compress(json.dumps(obj, sort_keys=True).encode())).decode()


def decode_cursor(text):
    """The cursor object, or None when it is not one this feed made."""
    if not isinstance(text, str) or not text.startswith(CURSOR_PREFIX):
        return None
    try:
        obj = json.loads(zlib.decompressobj().decompress(base64.urlsafe_b64decode(text[len(CURSOR_PREFIX):].encode()),
                                                         1 << 22))
    except (ValueError, zlib.error, TypeError):
        return None
    return obj if isinstance(obj, dict) and isinstance(obj.get("i"), dict) and isinstance(obj.get("s"), dict) else None


def _date(epoch):
    return time.strftime("%Y-%m-%d", time.gmtime(epoch))


def _key(repo, issue, archived):
    return f"{repo}#{issue}" + (f"@{archived}" if archived else "")


class Snapshot:
    """`feed snapshot` (and each feed / dashboard watch tick): the Issues read again only when their folder's
    fingerprint changed (a running one every time — its last line moves). One Snapshot lives as long as its watcher;
    `build` is one output."""

    def __init__(self, home, environ=None, text=True, repos_only=None, since=None, plugin_root=None, stage=None):
        self.home, self.environ, self.text = os.path.normpath(home), dict(environ or {}), text
        self.repos_only, self.since, self.plugin_root, self.stage = repos_only, since, plugin_root, stage
        self._issues = {}                                   # key → (fingerprint, summary, view facts)
        self._features = {}                                 # (git dir, sha) → features

    def build(self, now=None, changed_since=None):
        """(document, details): the feed v1 snapshot (kind snapshot-delta when `changed_since` is given) and, per
        Issue key, what the dashboard needs beyond the summary {view, fingerprint, changed}."""
        now = time.time() if now is None else now
        r = Reader(self.home, self.environ, self.text)
        names = repos(self.home, set(self.repos_only) if self.repos_only else None)
        if self.repos_only:
            missing = sorted(set(self.repos_only) - set(names))
            if missing:
                raise Refused(f"no engine records of {', '.join(missing)}")
        since = self.since or _date(now - SINCE_DAYS * 86400)
        cut = digestmod._ts_epoch(f"{since}T00:00:00Z")
        if cut is None:
            raise Refused(f"bad --since date {since!r} (YYYY-MM-DD)")
        old = decode_cursor(changed_since) if changed_since is not None else None
        home_hash = _hash(os.path.realpath(self.home))
        full = changed_since is None or old is None or old.get("h") != home_hash
        cursor = {"h": home_hash, "i": {}, "s": {}, "f": {}}
        issues, active, inbox, repo_rows, sprints, details, running_cost = [], [], [], [], [], {}, 0.0
        flows = []
        quota = []
        llm = LlmContext.of(self.home, self.environ)
        for repo in names:
            lines = digest_lines(self.home, repo)
            rows, latest, seen = [], None, []
            for folder, n, archived in issue_folders(self.home, repo):
                key = _key(repo, n, archived)
                fp = folder_fingerprint(folder)
                runs = None if archived is not None else next(
                    (l.get("human_runs") for l in reversed(lines.get(n, ())) if l.get("kind") == digestmod.KIND_ISSUE), None)
                if runs is not None:                         # 1.5.0: the digest line may come after the state's write
                    fp = fp + [runs]
                lock_there = fp[2] is not None and archived is None
                st_m = fp[0][0] / 1e9 if fp[0] else None
                if not lock_there and st_m is not None and st_m < cut:
                    continue                                 # untouched since `since` and not running
                cached = self._issues.get(key)
                if cached and cached[0] == fp and not cached[2]["running"]:
                    summ, facts, reread = cached[1], cached[2], False
                else:
                    view = IssueView(r, repo, n, folder, archived, self.stage, lines.get(n, ()), llm)
                    summ = view.summary()
                    facts = {"running": view.running, "waiting": bool(view.waiting()), "view": view,
                             "private": ((view.state or {}).get("github") or {}).get("is_private")}
                    if view.running:
                        facts["active"] = self._active(r, view)
                        facts["quota"] = self._wait(r, view, now)
                    self._issues[key] = (fp, summ, facts)
                    reread = True
                if llm is not None and archived is None and not facts["running"] and "story_input" not in facts:
                    sv = IssueView(llm_reader(self.home, self.environ), repo, n, folder, archived, self.stage,
                                   lines.get(n, ()))
                    facts["story_input"] = llmtasks.issue_input(story_source(sv)) if sv.state else None
                seen.append((key, n, archived, fp, summ, facts, reread))
                rows.append(summ)
                if archived is None and (latest is None or (summ["updated_at"] or "") > (latest[0]["updated_at"] or "")):
                    latest = (summ, facts)
                if facts["running"]:
                    active.append(facts["active"])
                    running_cost += summ["cost"]["total"]
                    if facts.get("quota"):
                        quota.append(facts["quota"])
                why = None if archived is not None else self._inbox(summ, facts)
                if why:
                    inbox.append({"repo": repo, "issue": n, "why": why, "pr": summ["pr"]})
            row = self._repo_row(r, repo, rows, latest)
            repo_rows.append(row)
            on = llm is not None and llm_switch(row["features"])
            for key, n, archived, fp, summ, facts, reread in seen:
                skey = llm.key("issue-story", facts["story_input"]) if on and facts.get("story_input") else None
                if skey:                                     # 1.3.0 L4: a story the worker wrote is a change too
                    story = llm.story(repo, skey, r)
                    summ = dict(summ, llm_story=(story or {}).get("text"))
                    cursor["i"][key] = _hash([fp, llm.stat("issue-story", repo, skey)])
                else:
                    cursor["i"][key] = _hash(fp)
                changed = facts["running"] or (old["i"].get(key) != cursor["i"][key] if old else reread)
                details[key] = {"summary": summ, "facts": facts, "changed": changed}
                if full or changed:
                    issues.append(summ)
            for key, row, q in self._sprints(r, repo, cursor, now):
                if full or row["running"] or old["s"].get(key) != cursor["s"][key]:
                    sprints.append(row)
                if q:
                    quota.append(q)
            for key, row, q in self._flows(r, repo, cursor, now):            # 1.4.0 F1-8
                if full or row["running"] or (old.get("f") or {}).get(key) != cursor["f"][key]:
                    flows.append(row)
                if q:
                    quota.append(q)
        removed = [] if full else [
            {"repo": k.split("#")[0], "issue": int(k.split("#")[1].split("@")[0]),
             "archived": k.split("@")[1] if "@" in k else None} for k in sorted(set(old["i"]) - set(cursor["i"]))]
        issues.sort(key=lambda s: (s["updated_at"] or "", s["repo"], s["issue"], s["archived"] or ""), reverse=True)
        engine = self._engine(r, names, since, now, running_cost, quota)
        data = {"since": since, "repos": repo_rows, "issues": issues, "active": active, "review_inbox": inbox,
                "sprints": sprints, "flows": flows, "engine": engine,
                "delta": None if changed_since is None else {"full": full, "removed": removed}}
        kind = "snapshot" if changed_since is None else "snapshot-delta"
        return envelope(r, kind, data, now, self.plugin_root, encode_cursor(cursor)), details

    @staticmethod
    def _inbox(summ, facts):
        """The review inbox's reason (§1.4, the first that holds) or None."""
        stop = summ["stop"] or {}
        if codes.waits_for_person(stop):                # 1.5.7 P5: a prerequisite-wait is no one's to review
            return "needs-human"
        if stop.get("status") == codes.StepStatus.NEEDS_LEADER.value:
            return "needs-leader"
        if facts["waiting"]:
            return "irreversible-waiting"
        if summ["column"] == "in-review":
            return "pr-open"
        return None

    def _active(self, r, view):
        step = lifecycle.running_step(view.state or {}) or view.step()
        n = next((s.get("latest_attempt") for s in (view.state or {}).get("steps") or () if s["id"] == step), None)
        brief = view.brief(step, n) if step and n else {}
        last = view.events()[-1:]
        return {"repo": view.repo, "issue": view.issue, "pid": _int((view.holder or {}).get("pid")), "step": step,
                "attempt": _int(n), "role": _str(brief.get("role")), "since": norm_ts(brief.get("created_at")),
                "last_event": last[0] if last else None}

    @staticmethod
    def _wait(r, view, now):
        """A running Issue's quota wait that is not over: {until, source} of its last `wait` event."""
        for l in reversed(r.log_tail(view.paths.log, EVENTS_MAX)):
            if l.get("event") == codes.LogEvent.WAIT.value:
                at = _num((l.get("data") or {}).get("reset_at"))
                if at is not None and at > now:
                    return {"until": store.now_ts(at), "source": f"issue {view.repo}#{view.issue}"}
                return None
        return None

    def _repo_row(self, r, repo, rows, latest):
        feats = unknown = frm = None
        if latest is not None:
            view = latest[1]["view"]
            key = ((view.state or {}).get("git") or {}).get("common_dir"), (view.state or {}).get("base_sha")
            if key not in self._features:
                self._features[key] = view.features()
            feats, unknown, frm = self._features[key]
        return {"repo": repo, "private": latest[1]["private"] if latest and isinstance(latest[1]["private"], bool)
                else None, "issues": len(rows), "active": sum(1 for x in rows if x["running"]),
                "features": feats, "features_unknown": unknown or [], "features_from": frm}

    def _sprints(self, r, repo, cursor, now):
        owner, name = pathsmod.split_repo(repo)
        root = os.path.join(self.home, "records", owner, name, "sprints")
        try:
            names = sorted((int(x) for x in os.listdir(root) if x.isdigit() and x == str(int(x)) and int(x) > 0))
        except (FileNotFoundError, NotADirectoryError):
            return []
        out = []
        for t in names:
            sp = pathsmod.SprintPaths(self.home, repo, t)
            fp = [_stat(sp.state), _stat(sp.lock), _stat(sp.supervisor_rc)]
            key = f"{repo}#{t}"
            cursor["s"][key] = _hash(fp)
            sj = r.json(sp.state)
            if sj is None:
                continue
            try:
                holder = lifecycle.sprint_lock_holder(sp)
            except (fsafe.UnsafePath, OSError):
                holder = None
            running = bool(holder) and holder.get("issue") == t
            counts = dict.fromkeys(("done", "stopped", "blocked", "running", "waiting"), 0)
            cost = 0.0
            for m in sj.get("members") or ():
                o = m.get("outcome")
                if o in ("done", "closed"):
                    counts["done"] += 1
                elif o == "blocked":
                    counts["blocked"] += 1
                elif o is not None:
                    counts["stopped"] += 1
                else:
                    mp = pathsmod.EnginePaths(self.home, repo, m["issue"]) if _int(m.get("issue")) else None
                    try:
                        h = lifecycle.lock_holder(mp) if mp else None
                    except (fsafe.UnsafePath, OSError):
                        h = None
                    counts["running" if h and h.get("issue") == m["issue"] else "waiting"] += 1
                cost += _num(m.get("cost_usd")) or 0.0
            reset = _num(sj.get("quota_reset_at"))
            row = {"repo": repo, "tracker": t, "run": _int(sj.get("run")), "state": _str(sj.get("state")),
                   "halt": _str(sj.get("halt")), "running": running, "members": counts, "cost_usd": round(cost, 6),
                   "quota_reset_at": store.now_ts(reset) if reset is not None else None}
            out.append((key, row, {"until": store.now_ts(reset), "source": f"sprint {repo}#{t}"}
                        if running and reset is not None and reset > now else None))
        return out

    def _flows(self, r, repo, cursor, now):
        """1.4.0 F1-8 (§6): [(key, FlowSummary, quota wait or None)] of the repository's flow.json (none: [])."""
        fp = pathsmod.FlowPaths(self.home, repo)
        key = repo
        ledger = aftercaremod.ledger_path(fp)                    # 1.5.6 G7: the after-the-PR ledger
        files = ([fp.state, fp.lock, fp.supervisor_rc] + ([fp.tune] if os.path.lexists(fp.tune) else [])
                 + ([ledger] if os.path.lexists(ledger) else []))
        cursor["f"][key] = _hash([_stat(p) for p in files])     # 1.5.0: a person's `flow tune` writes the ledger only
        fj = r.json(fp.state)
        if not isinstance(fj, dict):
            return []
        try:
            holder = lifecycle.sprint_lock_holder(fp)
        except (fsafe.UnsafePath, OSError):
            holder = None
        running = bool(holder) and holder.get("path") == fp.lock
        run = _int(fj.get("run"))
        items = [i for i in fj.get("items") or () if isinstance(i, dict) and i.get("run") == run]
        counts = {k: sum(1 for i in items if i.get("outcome") == k)
                  for k in ("done", "closed", "stopped", "failed", "blocked", "refused")}
        q = fj.get("queue") if isinstance(fj.get("queue"), dict) else {}
        skipped = [s for s in q.get("skipped") or () if isinstance(s, dict)]
        counts["skipped"] = len(skipped)
        cur, current = _int(fj.get("current")), None
        if cur and running:
            try:
                st = store.load_state(pathsmod.EnginePaths(self.home, repo, cur))
            except (store.CorruptFile, store.FormatMismatch, fsafe.UnsafePath, OSError, ValueError):
                st = None
            current = {"issue": cur, "step": _str(lifecycle.running_step(st or {})) if st else None}
        lim = fj.get("limits") if isinstance(fj.get("limits"), dict) else {}
        waits = fj.get("waits") if isinstance(fj.get("waits"), dict) else {}
        state = _str(fj.get("state"))
        reset = _num(fj.get("quota_reset_at"))
        row = {"repo": repo, "tracker": _int(fj.get("tracker")), "run": run, "state": state,
               "halt": _str(fj.get("halt")), "finish": _str(fj.get("finish")), "running": running,
               "waiting_for": codes.FLOW_WAITING_FOR.get(state) if running else None, "current": current,
               "counts": counts, "open_prs": _int(fj.get("open_prs")), "max_open_prs": _int(lim.get("max_open_prs")),
               "human_waits": _int(fj.get("human_waits")), "max_human_waits": _int(lim.get("max_human_waits")),
               "spent_usd": _num(fj.get("spent_usd")) or 0.0, "max_usd": _num(lim.get("max_usd")),
               "segment": _int(fj.get("segment")), "until_checkpoint": _int(fj.get("until_checkpoint")),
               "evolve_due": bool(fj.get("evolve_due")),
               "quota_reset_at": store.now_ts(reset) if reset is not None else None,
               "waits": {k: _num(waits.get(k)) or 0.0 for k in ("window", "quota", "base", "merge", "human", "idle")},
               "queue": [{"issue": _int(x.get("issue")), "rank": _str(x.get("rank")), "action": _str(x.get("action"))}
                         for x in q.get("items") or () if isinstance(x, dict)][:defaults.FLOW_QUEUE_SHOWN],
               "skipped": [{"issue": _int(x.get("issue")), "reason": _str(x.get("reason")),
                            "until": store.now_ts(x["until"]) if _num(x.get("until")) is not None else None}
                           for x in skipped],
               "queue_at": norm_ts(q.get("at")), "adjustments": self._adjustments(r, fp),
               "maintenance": _flow_maintenance(fj.get("maintenance")),
               "aftercare": _flow_aftercare(r.json(ledger))}
        if row["tracker"] is None:
            return []
        return [(key, row, {"until": store.now_ts(reset), "source": f"flow {repo}#{row['tracker']}"}
                 if running and reset is not None and reset > now else None)]

    def _adjustments(self, r, fp):
        """1.5.0 item 1: tune.adjustments of the flow's tune ledger ([] without one; a problem when it does not read)."""
        try:
            return [dict(a, at=norm_ts(a["at"])) for a in tune.adjustments(tune.read(fp))]
        except tune.TuneError:
            r.problem(fp.tune, "unreadable", "TuneError")
            return []

    def _engine(self, r, repos_, since, now, running_cost, quota):
        digest, days = {}, {}
        first = _date(now - (USAGE_DAYS - 1) * 86400)
        for repo in repos_:
            lines, broken = digestmod.read(self.home, repo)
            s = digestmod.summary(digestmod.select(lines, since=since))
            digest[repo] = dict(s, broken=broken)
            prev = {}
            for l in sorted((l for l in lines if l.get("kind") == digestmod.KIND_ISSUE), key=lambda l: l.get("at") or ""):
                c = l.get("cost") or {}
                had = prev.get(l["issue"], {})
                prev[l["issue"]] = c
                day = (l.get("at") or "")[:10]
                if day < first or day > _date(now):
                    continue
                row = days.setdefault(day, {"total": 0.0, "role": 0.0, "leader": 0.0})
                for k in row:
                    d = (_num(c.get(k)) or 0.0) - (_num(had.get(k)) or 0.0)
                    row[k] += d if d >= 0 else (_num(c.get(k)) or 0.0)      # a new run after a rollback
        incs = []
        try:
            for s in incidents.summaries(self.home):
                if "problem" in s:
                    r.problem(s["path"], "incident-unreadable", s["problem"])
                    continue
                last = s.get("last") or {}
                incs.append({"slug": s["slug"], "signature": s["signature"], "kind": s["kind"], "count": s["count"],
                             "first_seen": norm_ts(s.get("first_seen")), "last_seen": norm_ts(s.get("last_seen")),
                             "last": {"repo": _str(last.get("repo")), "issue": _int(last.get("issue")),
                                      "tracker": _int(last.get("tracker")), "step": _str(last.get("step")),
                                      "at": norm_ts(last.get("at"))},
                             "fix_status": s["fix_status"], "fixes": list(s.get("fixes") or ()),
                             "recurred": bool(s.get("recurred"))})
        except (ValueError, OSError, fsafe.UnsafePath) as e:
            r.problem(os.path.join(self.home, pathsmod.INCIDENTS_DIR), "unreadable", type(e).__name__)
        q = max(quota, key=lambda x: x["until"]) if quota else None
        return {"digest": digest, "incidents": incs,
                "usage": {"days": {d: {k: round(v, 6) for k, v in row.items()} for d, row in sorted(days.items())},
                          "running_partial": round(running_cost, 6), "quota": q},
                "heavy_run": heavy_run(self.home), "local_llm": local_llm_state(self.home, self.environ, now),
                "switches_known": [{"name": n, "default": bool(spec["default"]), "built": bool(spec["built"])}
                                   for n, spec in featuresmod.KNOWN.items()]}


def _flow_maintenance(m):
    """1.5.0 item 2 (mt7): FlowSummary.maintenance of flow.json's `maintenance` — null without one (features.maintenance
    off, or a run before it)."""
    if not isinstance(m, dict):
        return None
    return {"share_used": _int(m.get("share_used")), "share_max": _int(m.get("share_max")),
            "security_open": _int(m.get("security_open")), "deps_issue": _int(m.get("deps_issue"))}


def _flow_aftercare(led):
    """1.5.6 G7: FlowSummary.aftercare of flow/aftercare.json (aftercare.summary's numbers and the last notifications) —
    null without one; a field it does not have reads as 0 / null (the feed never refuses a record)."""
    if not isinstance(led, dict):
        return None
    prs = [p for p in (led.get("prs") or {}).values() if isinstance(p, dict)] if isinstance(led.get("prs"), dict) else []
    done = led.get("done") if isinstance(led.get("done"), dict) else {}
    counts = led.get("counts") if isinstance(led.get("counts"), dict) else {}
    A = codes.AftercareAction

    def n(x):
        return _int(x) or 0
    return {"last_tick": norm_ts(led.get("last_tick")), "watched": sum(1 for p in prs if not p.get("settled")),
            "merged": sum(1 for p in prs if p.get("state") == "merged"), "issues_closed": n(done.get(A.CLOSED.value)),
            "github_closed": n(done.get(A.GITHUB_CLOSED.value)), "reopened_left": n(done.get(A.REOPENED_LEFT.value)),
            "labels_removed": n(done.get("labels_removed")),
            "notified": {k: n(v) for k, v in sorted(counts.items()) if isinstance(k, str)},
            "pending": len(led.get("pending") or ()) if isinstance(led.get("pending"), list) else 0,
            "errors": len(led.get("errors") or ()) if isinstance(led.get("errors"), list) else 0,
            "recent": [{"at": norm_ts(e.get("at")), "kind": _str(e.get("kind")) or "?", "issue": _int(e.get("issue")),
                        "pr": _int(e.get("pr"))} for e in (led.get("recent") or ())[-10:] if isinstance(e, dict)]
            if isinstance(led.get("recent"), list) else []}


def flow_extra(home, repo, environ=None, recent=10):
    """1.4.0 F1-9 (§6, the dashboard's flow.html): what FlowSummary leaves out — this run's last `recent` items
    {issue, run, action, outcome, block, stop_reason, pr, cost_usd, ended} and the checkpoint segments written
    {segment, closed_at, counts, cost_usd, evolve_due} — from the local flow.json and flow/segments/ only."""
    r = Reader(home, environ, True)
    fp = pathsmod.FlowPaths(home, repo)
    fj = r.json(fp.state) or {}
    keys = ("issue", "run", "action", "outcome", "block", "stop_reason", "pr", "cost_usd", "ended")
    items = [{k: i.get(k) for k in keys} for i in (fj.get("items") or ()) if isinstance(i, dict)][-recent:]
    segs = []
    try:
        names = sorted(int(n[:-5]) for n in os.listdir(fp.segments) if n.endswith(".json") and n[:-5].isdigit())
    except (FileNotFoundError, NotADirectoryError):
        names = []
    for k in names:
        seg = r.json(fp.segment_file(k)) or {}
        segs.append({"segment": k, "closed_at": norm_ts(seg.get("closed_at")), "counts": seg.get("counts") or {},
                     "cost_usd": _num(seg.get("cost_usd")), "evolve_due": bool(seg.get("evolve_due"))})
    return {"items": items, "checkpoints": segs}


def heavy_run(home):
    """{held, repo, issue}: whether a repository command holds the machine-wide heavy-run flock now — a shared,
    non-blocking try released at once (held = it failed); the lock file names no holder (repo, issue null)."""
    path = pathsmod.heavy_run_lock(home)
    try:
        fd = os.open(path, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_CLOEXEC", 0))
    except FileNotFoundError:
        return {"held": False, "repo": None, "issue": None}
    except OSError:
        return {"held": None, "repo": None, "issue": None}
    try:
        try:
            fcntl.flock(fd, fcntl.LOCK_SH | fcntl.LOCK_NB)
        except BlockingIOError:
            return {"held": True, "repo": None, "issue": None}
        except OSError:
            return {"held": None, "repo": None, "issue": None}
        fcntl.flock(fd, fcntl.LOCK_UN)
        return {"held": False, "repo": None, "issue": None}
    finally:
        os.close(fd)


def snapshot_doc(home, environ=None, text=True, repos_only=None, since=None, changed_since=None, now=None,
                 plugin_root=None, stage=None):
    """`feed snapshot` (one output)."""
    return Snapshot(home, environ, text, repos_only, since, plugin_root, stage).build(now, changed_since)[0]


# --- the command -------------------------------------------------------------------------------------------------------

def _now(v):
    t = digestmod._ts_epoch(v)
    if t is None:
        raise argparse.ArgumentTypeError(f"not a time YYYY-MM-DDTHH:MM:SSZ: {v!r}")
    return float(t)


def add_parsers(sub, repo_type, issue_type, parser_class):
    """engine.py feed … (cli registers; the parsing stays here with the command)."""
    fd = sub.add_parser("feed", help="1.3.0 D1: the engine records as feed v1 JSON (read only — no network, no "
                                     "session; exit 0, 2 bad arguments, 4 refused)").add_subparsers(
        dest="action", required=True, parser_class=parser_class)

    def common(x):
        x.add_argument("--no-text", action="store_true", help="every text field null (titles, notes, the last line)")
        x.add_argument("--now", type=_now, help=argparse.SUPPRESS)          # golden tests: a fixed time
        x.add_argument("--home", help=argparse.SUPPRESS)                    # instead of GLD_ENGINE_HOME
        return x
    x = common(fd.add_parser("snapshot", allow_abbrev=False,
                             help="every repository: the Issues (board column, step, cost, PR), the running ones, "
                                  "the review inbox, the sprints, the engine (digest, incidents, usage, switches)"))
    x.add_argument("--repo", action="append", type=repo_type, help="owner/name (one each; default: every repository)")
    x.add_argument("--since", metavar="YYYY-MM-DD",
                   help=f"Issues whose records changed on or after this day (default: the last {SINCE_DAYS} days; a "
                        "running Issue always)")
    x.add_argument("--changed-since", metavar="CURSOR",
                   help="only the Issues and sprints that changed since the output whose `cursor` this is "
                        "(kind snapshot-delta)")
    x = common(fd.add_parser("watch", allow_abbrev=False,
                             help="the snapshot as one JSON line, then a snapshot-delta line whenever something "
                                  "changes (stat every --interval seconds) — for a pipe"))
    x.add_argument("--interval", type=float, default=5.0, help="seconds (default 5)")
    x.add_argument("--repo", action="append", type=repo_type, help="owner/name (one each; default: every repository)")
    x = common(fd.add_parser("review", allow_abbrev=False,
                             help="what the engine checked of one Issue, first: evidence runs, mutations, review "
                                  "verdicts, the done gate, disclosure, the change (/gld review reads it)"))
    x.add_argument("--repo", required=True, type=repo_type, help="owner/name")
    x.add_argument("--issue", required=True, type=issue_type)
    x.add_argument("--repo-dir", metavar="DIR",
                   help="1.5.6: the checkout whose default line's settings decide features.review-feed — off: one "
                        "`off: …` line, nothing read (what /gld review asks; never the working folder's file)")
    x = fd.add_parser("sprint", allow_abbrev=False, help="one sprint: the supervisor, sprint.json and its members")
    x.add_argument("--now", type=_now, help=argparse.SUPPRESS)
    x.add_argument("--home", help=argparse.SUPPRESS)
    x.add_argument("--repo", required=True, type=repo_type, help="owner/name")
    x.add_argument("--tracker", required=True, type=issue_type, help="the sprint tracking Issue")
    x = common(fd.add_parser("issue", allow_abbrev=False, help="one Issue: steps, attempts, agents, leader, events"))
    x.add_argument("--repo", required=True, type=repo_type, help="owner/name")
    x.add_argument("--issue", required=True, type=issue_type)
    x.add_argument("--attempts", choices=("latest", "all"), default="latest",
                   help="each step's latest attempt (default) or every attempt")
    return fd


def home_of(args, environ):
    """The engine home: --home (absolute) or GLD_ENGINE_HOME / ~/.gld (paths.engine_home)."""
    if getattr(args, "home", None):
        env = dict(environ)
        env[pathsmod.ENV_ENGINE_HOME] = args.home
        return pathsmod.engine_home(env)
    return pathsmod.engine_home(environ)


def run_cli(args, environ, out, plugin_root=None):
    """engine.py feed …: one JSON document on standard output. Exit 0, or 4 refused (`refused: …`)."""
    try:
        home = home_of(args, environ)
        if args.action == "watch":
            if args.interval <= 0:
                raise Refused("--interval must be above 0")
            from . import dashboard as dashboardmod          # the watch loop is shared with dashboard watch
            return dashboardmod.feed_watch(home, environ, not args.no_text, args.repo, args.interval, out, plugin_root)
        if args.action == "snapshot":
            doc = snapshot_doc(home, environ, not args.no_text, args.repo, args.since, args.changed_since, args.now,
                               plugin_root)
        elif args.action == "review":
            off = review_switch_off(args.repo_dir, environ) if args.repo_dir else None
            if off:
                out.write(off + "\n")
                return EXIT_OK
            doc = review_doc(home, args.repo, args.issue, environ, not args.no_text, args.now, plugin_root)
        elif args.action == "sprint":
            doc = sprint_doc(home, args.repo, args.tracker, environ, args.now, plugin_root)
        elif args.action == "issue":
            doc = issue_doc(home, args.repo, args.issue, environ, not args.no_text, args.attempts, args.now,
                            plugin_root)
        else:
            raise Refused(f"unknown feed action {args.action!r}")
    except (Refused, fsafe.UnsafePath, ValueError) as e:
        out.write(f"refused: {e}\n")
        return EXIT_REFUSED
    out.write(json.dumps(doc, ensure_ascii=False, indent=1) + "\n")
    return EXIT_OK
