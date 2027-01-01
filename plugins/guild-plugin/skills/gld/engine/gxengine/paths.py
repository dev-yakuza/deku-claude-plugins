"""Where engine files live (design §4.3, §7.2-3, §7.3, §7.12 S7, §미결 M6) — U2.

Layout (P2-0 contract — see interfaces.md "해석한 곳" for the M6 choice):

    <engine_home>/                          GLD_ENGINE_HOME, default ~/.gld
      records/<owner>/<repo>/<issue>/       engine records — denied to every role (read+write)
        state.json   log.jsonl   engine.log   engine.rc   lock
        followups-dry-run.jsonl security-findings.md     stage 3 (A4, E21) — local only
        runs/<step>/<attempt>/
          brief.json result.json facts.json
          stream.jsonl stderr.log            role session (stream-json as recorded)
          settings.json srt.json             the rendered boundary of this attempt
          run.log                            run step output
          in/                                engine-made inputs — the ONE engine folder a
                                             role may read (§7.12 S7)
        leader/<k>/                          stage 2: one needs_leader session (same files
                                             as an attempt folder, D13)
        mutations/<head sha>/                stage 4 (VB9): record.json + the run logs
      cache/<owner>/<repo>/                 the repo's Guild cache ({cache}, §7.6, S8) — role-writable
      tmp/r-<repo hash>/<issue>/s-<step hash>-<attempt>/   per-run temp dir — role-writable (1.5.3 N5: no
                                             step name in it — run_tmp; 1.5.4 A: no owner / repo name either —
                                             repo_tmp_dir; 1.5.3 and older used tmp/<owner>/<repo>/, which the
                                             cleanup still removes — legacy_tmp_root)
      tmp/r-<repo hash>/base-check/<pid>/    the base check's worktree and run temp folders (basecheck)
      tmp/r-<repo hash>/<issue>-integration-<k>/   an epic's integration check tree (epicinteg)
      tmp/r-<repo hash>/triage-<k>/          a triage meeting's room (TriagePaths)
      records/<owner>/<repo>/               stage 4 (Issue folders are numbers, so no clash):
        sprints/<tracker>/                   sprint.json log.jsonl supervisor.log supervisor.rc lock
        sprint.lock                          one supervisor per repository (H4) — a sprint's or the flow's
        flow/                                1.4.0 F1: flow.json log.jsonl supervisor.log supervisor.rc lock
          inbox/<N>.json segments/<k>.json   answers for the flow's stopped items, checkpoint segments
        base-green/<sha>-<config sha256, 16>.json   base check records (H12)
      init/<owner>/<repo>/                  stage 4 (§2.9): init draft, decisions, check results
      incidents/<slug>/                     readiness R1: incident.json + evidence/ (incidents.py)
      heavy-run.lock                        stage 4 (H22): one repository command at a time (flock)
      heavy-job.lock                        1.5.6 G1 N6: one heavy job of the machine at a time — tests/run_all,
                                             tests/engine_test.sh (1.5.13 P X11), an end-to-end test module, evalset
                                             run (flock, held for the whole job)
      run-all/green-<commit>.json            1.5.6 G1 N5: a whole green tests/run_all of a clean plugin tree at that
                                             commit (promote.py ship reads it — the same rule, standard library)
      srt/                                  plugin-managed `npm install --prefix` of srt (§7.6)
      canary/                               canary results by key (I9)

    <main checkout parent>/.gld-<repo>-<issue>/      the Issue worktree (§7.3)
    /tmp/gx-<id>/                                     srt's own short TMPDIR (F0)

Rules: no engine record under the worktree, under any role write-allowed path, or under
/tmp/claude-<uid> (§7.3, F4). `<step>` is the step id, `<attempt>` is 1-based.

Every name that becomes a path component (owner, repo, step, attempt file) is checked
here, so no value can climb out of its folder (`..`, `/`, leading `.`-only names).
"""

import fcntl
import hashlib
import json
import os
import re
import time

from . import defaults

ENV_ENGINE_HOME = "GLD_ENGINE_HOME"
DEFAULT_ENGINE_HOME = "~/.gld"
LEADER_DIR = "leader"
"""Stage 2 (D13): records/<owner>/<repo>/<issue>/leader/<k>/ — one folder per needs_leader
session (brief result facts stream stderr settings in/), k 1-based and never reused."""

RUN_TMP_PREFIX = "c-"
"""1.5.3 N5: the folder name of an engine-made run temp folder (a command's TMPDIR) is `c-<n>`, never the command's
or label's name. omc's base check ran `test` with TMPDIR `<work>/run/test/`, so a fixture its test suite made in
$TMPDIR sat under `*/test/*` — inside its own guard's scope — and three tests went red that are green on a person's
machine. A command name (test, lint, docs, …) is a name a repository gives its folders; a number is not, and no
`*test*`-style pattern takes `c-3` either. The records and logs keep the command's name (`<name>.log`)."""

REPO_TMP_PREFIX = "r-"
REPO_TMP_KEY_LEN = 12
"""1.5.4 A: the repository's folder under <home>/tmp/ is `r-<first 12 hex of sha256("owner/name", lower case)>`, never
`<owner>/<repo>`. The base check's worktree, every run's TMPDIR and an epic's integration tree sit below it, so an
owner named like a repository folder (`test`, `docs`, `lib`, `spec`) put every path a repository command saw inside a
`*/test/*`-style scope of that repository's own guard (the 1.5.3 N5 kind, one folder up). Hex has no such word. The
records (`records/<owner>/<repo>/`) are where a person reads, so they keep the names. Lower case: GitHub owner and
repository names are case-insensitive, so `Acme/App` and `acme/app` are one repository and one folder."""

_REPO_PART = re.compile(r"\A[A-Za-z0-9_.-]{1,100}\Z")
_STEP = re.compile(r"\A[a-z][a-z0-9]*(-[a-z0-9]+)*\Z")
_FILE = re.compile(r"\A[A-Za-z0-9_][A-Za-z0-9_.-]{0,99}\Z")
_RUN_ID = re.compile(r"\A[A-Za-z0-9_-]{1,24}\Z")
_SHA = re.compile(r"\A[0-9a-f]{40}([0-9a-f]{24})?\Z")
_SHA256 = re.compile(r"\A[0-9a-f]{64}\Z")
BASE_GREEN_CONFIG_LEN = 16
"""Characters of the config sha256 in a base-green file name."""
MUTATIONS_DIR = "mutations"
MUTATION_RECORD = "record.json"

# The sandbox temp roots an engine record must never sit under (F4). macOS resolves
# /tmp to /private/tmp, so both spellings are refused.
_FORBIDDEN_PREFIXES = (
    defaults.SANDBOX_TMP_FORBIDDEN_PREFIX,
    "/private" + defaults.SANDBOX_TMP_FORBIDDEN_PREFIX,
)


def _repo_part(value, what):
    if not isinstance(value, str) or not _REPO_PART.match(value) or set(value) <= {"."}:
        raise ValueError(f"unsafe {what}: {value!r}")
    return value


def _issue(issue):
    if isinstance(issue, bool) or not isinstance(issue, int) or issue < 1:
        raise ValueError(f"bad issue number: {issue!r}")
    return issue


def _step(step):
    if not isinstance(step, str) or len(step) > 64 or not _STEP.match(step):
        raise ValueError(f"bad step id: {step!r}")
    return step


def _attempt(attempt):
    if isinstance(attempt, bool) or not isinstance(attempt, int) or attempt < 1:
        raise ValueError(f"bad attempt number: {attempt!r}")
    return attempt


def _sha(value):
    if not isinstance(value, str) or not _SHA.match(value):
        raise ValueError(f"bad commit sha: {value!r}")
    return value


def split_repo(repo):
    """"owner/name" → (owner, name); ValueError on anything else."""
    if not isinstance(repo, str) or repo.count("/") != 1:
        raise ValueError(f"repo must be owner/name: {repo!r}")
    owner, name = repo.split("/")
    return _repo_part(owner, "repo owner"), _repo_part(name, "repo name")


def run_tmp_name(n):
    """1.5.3 N5: `c-<n>` (n ≥ 1) — an engine-made run temp folder's name (RUN_TMP_PREFIX)."""
    return f"{RUN_TMP_PREFIX}{_attempt(n)}"


def step_tmp_key(step):
    """1.5.3 N5: the 8 hex characters standing for a step id in its run temp folder's name (EnginePaths.run_tmp)."""
    return hashlib.sha256(_step(step).encode("ascii")).hexdigest()[:8]


def repo_tmp_key(repo):
    """1.5.4 A: the 12 hex characters standing for "owner/name" in its tmp folder's name (REPO_TMP_PREFIX)."""
    owner, name = split_repo(repo)
    return hashlib.sha256(f"{owner}/{name}".lower().encode("ascii")).hexdigest()[:REPO_TMP_KEY_LEN]


def is_forbidden_home(path):
    """True when `path` (absolute) is under the sandbox temp folder /tmp/claude-* (F4)."""
    cands = {os.path.normpath(path)}
    try:
        cands.add(os.path.realpath(path))
    except OSError:
        pass
    for c in cands:
        for pre in _FORBIDDEN_PREFIXES:
            if c.startswith(pre):
                return True
    return False


class EnginePaths:
    """All paths of one Issue run. Pure path arithmetic — no I/O.

    Attributes (absolute strings): engine_home, issue_dir, state, log, engine_log,
    engine_rc, lock, runs, followups_dry_run, security_findings, cache, srt_home, canary_dir. Also: repo ("owner/name"),
    owner, name, issue (int), records, repo_tmp (tmp/r-<repo hash>/, 1.5.4 A), tmp_root (repo_tmp/<issue>/),
    legacy_tmp_root (tmp/<owner>/<repo>/<issue>/ — where 1.5.3 and older put it; only the cleanup reads it) and
    tmp_roots (both, the current one first).
    """

    def __init__(self, engine_home, repo, issue):
        """`repo` is "owner/name", `issue` an int. Raises ValueError on an unsafe repo name."""
        if not isinstance(engine_home, str) or not os.path.isabs(engine_home):
            raise ValueError(f"engine home must be an absolute path: {engine_home!r}")
        home = os.path.normpath(engine_home)
        if is_forbidden_home(home):
            raise ValueError(f"engine home under the sandbox temp folder (F4): {home}")
        self.owner, self.name = split_repo(repo)
        self.repo = f"{self.owner}/{self.name}"
        self.issue = _issue(issue)
        self.engine_home = home
        self.records = os.path.join(home, "records")
        self.issue_dir = os.path.join(self.records, self.owner, self.name, str(self.issue))
        self.state = os.path.join(self.issue_dir, "state.json")
        self.log = os.path.join(self.issue_dir, "log.jsonl")
        self.engine_log = os.path.join(self.issue_dir, "engine.log")
        self.engine_rc = os.path.join(self.issue_dir, "engine.rc")
        self.lock = os.path.join(self.issue_dir, "lock")
        self.runs = os.path.join(self.issue_dir, "runs")
        # stage 3 (E20, E21): engine-local records, never committed
        self.followups_dry_run = os.path.join(self.issue_dir, defaults.FOLLOWUPS_DRY_RUN_FILE)
        self.security_findings = os.path.join(self.issue_dir, defaults.SECURITY_FINDINGS_FILE)
        self.cache = os.path.join(home, "cache", self.owner, self.name)
        self.repo_tmp = os.path.join(home, "tmp", REPO_TMP_PREFIX + repo_tmp_key(self.repo))
        self.tmp_root = os.path.join(self.repo_tmp, str(self.issue))
        self.legacy_repo_tmp = os.path.join(home, "tmp", self.owner, self.name)
        self.legacy_tmp_root = os.path.join(self.legacy_repo_tmp, str(self.issue))
        self.tmp_roots = (self.tmp_root, self.legacy_tmp_root)
        self.srt_home = os.path.join(home, "srt")
        self.canary_dir = os.path.join(home, "canary")

    def step_dir(self, step):
        """runs/<step>/"""
        return os.path.join(self.runs, _step(step))

    def attempt_dir(self, step, attempt):
        """runs/<step>/<attempt>/"""
        return os.path.join(self.step_dir(step), str(_attempt(attempt)))

    def in_dir(self, step, attempt):
        """runs/<step>/<attempt>/in/"""
        return os.path.join(self.attempt_dir(step, attempt), "in")

    def run_tmp(self, step, attempt):
        """tmp/r-<repo hash>/<issue>/s-<step hash>-<attempt>/ — the per-run temp dir roles may write. 1.5.3 N5: the
        step id is not in it (it was `<step>-<attempt>`: `test-1`, `lint-1`, `build-1` — a repository's own names);
        the first 8 hex characters of its sha256 keep one folder per (step, attempt), and hex has no `test`, `lib`,
        `src`, `docs` or `spec` in it. The records keep the step id (runs/<step>/<attempt>/)."""
        return os.path.join(self.tmp_root, f"s-{step_tmp_key(step)}-{_attempt(attempt)}")

    def attempt_file(self, step, attempt, name):
        """A named file of the attempt folder (brief.json, result.json, facts.json, stream.jsonl, …)."""
        if not isinstance(name, str) or not _FILE.match(name) or name == "in":
            raise ValueError(f"bad attempt file name: {name!r}")
        return os.path.join(self.attempt_dir(step, attempt), name)

    # stage 2 (D13): needs_leader calls are not steps — <issue>/leader/<k>/ with the same files
    @property
    def leader_root(self):
        """<issue>/leader/"""
        return os.path.join(self.issue_dir, LEADER_DIR)

    def leader_dir(self, k):
        """<issue>/leader/<k>/ (k ≥ 1)."""
        return os.path.join(self.leader_root, str(_attempt(k)))

    def leader_in_dir(self, k):
        """<issue>/leader/<k>/in/"""
        return os.path.join(self.leader_dir(k), "in")

    def leader_file(self, k, name):
        """A named file of leader/<k>/ (brief.json, result.json, facts.json, stream.jsonl, …)."""
        if not isinstance(name, str) or not _FILE.match(name) or name == "in":
            raise ValueError(f"bad leader call file name: {name!r}")
        return os.path.join(self.leader_dir(k), name)

    # stage 4 (VB9): what the engine saw when it ran the declared mutations at one HEAD
    def mutations_dir(self, head):
        """<issue>/mutations/<head sha>/"""
        return os.path.join(self.issue_dir, MUTATIONS_DIR, _sha(head))

    def mutation_record(self, head):
        """<issue>/mutations/<head sha>/record.json (schemas/mutation-record)"""
        return os.path.join(self.mutations_dir(head), MUTATION_RECORD)


class SprintPaths:
    """Stage 4: all paths of one sprint (tracking Issue) of one repository. Pure path arithmetic.

    Attributes: repo, owner, name, tracker, engine_home, records, dir, state (sprint.json), log,
    supervisor_log, supervisor_rc, lock (sprints/<tracker>/lock), repo_lock (the repository's
    sprint.lock, H4). `engine_home` makes it usable with the store helpers."""

    def __init__(self, engine_home, repo, tracker):
        base = EnginePaths(engine_home, repo, tracker)      # the same checks
        self.repo, self.owner, self.name, self.tracker = base.repo, base.owner, base.name, base.issue
        self.engine_home, self.records = base.engine_home, base.records
        root = os.path.join(base.records, base.owner, base.name)
        self.dir = os.path.join(root, "sprints", str(self.tracker))
        self.state = os.path.join(self.dir, "sprint.json")
        self.log = os.path.join(self.dir, "log.jsonl")
        self.supervisor_log = os.path.join(self.dir, "supervisor.log")
        self.supervisor_rc = os.path.join(self.dir, "supervisor.rc")
        self.lock = os.path.join(self.dir, "lock")
        self.repo_lock = os.path.join(root, "sprint.lock")
        self.stop_asked = os.path.join(self.dir, "stop-asked")     # 1.1.0 E6: `sprint stop` for a running epic engine


class FlowPaths:
    """1.4.0 F1 (v140/f1-flow-mode-design.md §5): the flow of one repository. Pure path arithmetic.

    Attributes: repo, owner, name, tracker (the flow tracking Issue, guild:flow), engine_home, records, dir (flow/),
    state (flow.json), log, supervisor_log, supervisor_rc, lock (flow/lock), repo_lock (the repository's sprint.lock —
    the same lock as a sprint's: one supervisor per repository, H4), stop_asked, inbox (answers, §4.2), segments
    (checkpoints, §3), tune (tune.jsonl, 1.5.0: the caps a checkpoint changed). The same attribute names as SprintPaths, so lifecycle's supervisor lock and the store helpers
    take it. `flow` is not a number, so it never clashes with an Issue folder. `tracker` None: the folder only (status,
    stop, answer, the feed read flow.json, which names it)."""

    def __init__(self, engine_home, repo, tracker=None):
        base = EnginePaths(engine_home, repo, 1 if tracker is None else tracker)      # the same checks
        self.repo, self.owner, self.name = base.repo, base.owner, base.name
        self.tracker = None if tracker is None else base.issue
        self.engine_home, self.records = base.engine_home, base.records
        root = os.path.join(base.records, base.owner, base.name)
        self.dir = os.path.join(root, "flow")
        self.state = os.path.join(self.dir, "flow.json")
        self.log = os.path.join(self.dir, "log.jsonl")
        self.supervisor_log = os.path.join(self.dir, "supervisor.log")
        self.supervisor_rc = os.path.join(self.dir, "supervisor.rc")
        self.lock = os.path.join(self.dir, "lock")
        self.repo_lock = os.path.join(root, "sprint.lock")
        self.stop_asked = os.path.join(self.dir, "stop-asked")
        self.inbox = os.path.join(self.dir, "inbox")
        self.segments = os.path.join(self.dir, "segments")
        self.tune = os.path.join(self.dir, "tune.jsonl")

    def answer_file(self, issue):
        """flow/inbox/<N>.json — a human's answer to the flow's stopped item N (§4.2)."""
        return os.path.join(self.inbox, f"{_issue(issue)}.json")

    def segment_file(self, k):
        """flow/segments/<k>.json — checkpoint segment k (§3 C1)."""
        return os.path.join(self.segments, f"{_issue(k)}.json")

    def evolve_log(self, k):
        """flow/segments/<k>.evolve.log — F1-11: the output of segment k's headless evolve (never read into a
        conversation)."""
        return os.path.join(self.segments, f"{_issue(k)}.evolve.log")

    def evolve_rc(self, k):
        """flow/segments/<k>.evolve.rc — F1-11: its exit code."""
        return os.path.join(self.segments, f"{_issue(k)}.evolve.rc")


TRIAGE_DIR = "triage"
TRIAGE_MEETING_FILE = "meeting.json"
TRIAGE_SESSIONS_DIR = "sessions"


class TriagePaths:
    """1.2.0 TR3–TR4 (readiness/v110/triage.md §2.9): the triage meetings of one repository. Pure path arithmetic.

        records/<owner>/<repo>/triage.lock                  one meeting at a time per repository (flock)
        records/<owner>/<repo>/triage/<k>/                  meeting.json log.jsonl
          sessions/<n>/                                     one meeting session (brief result facts stream stderr
                                                            settings, in/) — n counts the meeting's sessions
        tmp/r-<repo hash>/triage-<k>/room/                  the sessions' working folder (no repository in it)
        tmp/r-<repo hash>/triage-<k>/main/                  an empty stand-in for the main checkout (the render's
                                                            layout rules: own worktree = main/.git/worktrees/room)
        tmp/r-<repo hash>/triage-<k>/tmp/s<n>/              a session's temp folder
    (1.5.4 A: the repository's tmp folder is EnginePaths.repo_tmp — no owner / repo name in it.)
    Issue folders are numbers, so `triage` / `triage-<k>` never clash with them."""

    def __init__(self, engine_home, repo):
        base = EnginePaths(engine_home, repo, 1)             # the same checks
        self.repo, self.owner, self.name = base.repo, base.owner, base.name
        self.engine_home, self.records, self.cache = base.engine_home, base.records, base.cache
        self.repo_dir = os.path.join(base.records, base.owner, base.name)
        self.root = os.path.join(self.repo_dir, TRIAGE_DIR)
        self.lock = os.path.join(self.repo_dir, "triage.lock")
        self.tmp_root = base.repo_tmp

    def meeting_dir(self, k):
        return os.path.join(self.root, str(_attempt(k)))

    def meeting_json(self, k):
        return os.path.join(self.meeting_dir(k), TRIAGE_MEETING_FILE)

    def log(self, k):
        return os.path.join(self.meeting_dir(k), "log.jsonl")

    def session_dir(self, k, n):
        return os.path.join(self.meeting_dir(k), TRIAGE_SESSIONS_DIR, str(_attempt(n)))

    def in_dir(self, k, n):
        return os.path.join(self.session_dir(k, n), "in")

    def session_file(self, k, n, name):
        if not isinstance(name, str) or not _FILE.match(name) or name == "in":
            raise ValueError(f"bad session file name: {name!r}")
        return os.path.join(self.session_dir(k, n), name)

    def room(self, k):
        return os.path.join(self.tmp_root, f"triage-{_attempt(k)}", "room")

    def main(self, k):
        return os.path.join(self.tmp_root, f"triage-{_attempt(k)}", "main")

    def run_tmp(self, k, n):
        return os.path.join(self.tmp_root, f"triage-{_attempt(k)}", "tmp", f"s{_attempt(n)}")


DIGEST_FILE = "digest.jsonl"
DIGEST_LOCK = "digest.lock"


def repo_records(engine_home, repo):
    """records/<owner>/<repo>/ — the folder of one repository's Issue, sprint and triage records."""
    p = EnginePaths(engine_home, repo, 1)
    return os.path.join(p.records, p.owner, p.name)


def digest_file(engine_home, repo):
    """1.2.0 EV2 (readiness/v110/evolve-monitoring.md §4.1): records/<owner>/<repo>/digest.jsonl — one line per
    Issue run end / stop, triage meeting, rollback. `records prune` / `records stale` never remove it."""
    return os.path.join(repo_records(engine_home, repo), DIGEST_FILE)


def digest_lock(engine_home, repo):
    """records/<owner>/<repo>/digest.lock (flock — the same-line check and the append are one step)."""
    return os.path.join(repo_records(engine_home, repo), DIGEST_LOCK)


INCIDENTS_DIR = "incidents"
INCIDENT_FILE = "incident.json"
EVIDENCE_DIR = "evidence"
_INCIDENT_SLUG = re.compile(r"\A[a-z0-9][a-z0-9.-]{0,90}-[0-9a-f]{8}\Z")


def is_incident_slug(name):
    """True for a folder name incidents.slug can make (<head>-<8 hex>)."""
    return isinstance(name, str) and bool(_INCIDENT_SLUG.match(name)) and ".." not in name


class IncidentPaths:
    """Readiness R1: <home>/incidents/<slug>/ {incident.json, evidence/}. Pure path arithmetic; `engine_home` makes
    it usable with the store helpers."""

    def __init__(self, engine_home):
        base = EnginePaths(engine_home, "gld/incidents", 1)          # the same home checks
        self.engine_home = base.engine_home
        self.records = base.records
        self.root = os.path.join(base.engine_home, INCIDENTS_DIR)

    def incident_dir(self, slug):
        if not is_incident_slug(slug):
            raise ValueError(f"bad incident slug: {slug!r}")
        return os.path.join(self.root, slug)

    def incident_json(self, slug):
        return os.path.join(self.incident_dir(slug), INCIDENT_FILE)

    def evidence_dir(self, slug):
        return os.path.join(self.incident_dir(slug), EVIDENCE_DIR)


def base_green_record(engine_home, repo, sha, config_sha256):
    """records/<owner>/<repo>/base-green/<base sha>-<first 16 of the config sha256>.json (H12)."""
    p = EnginePaths(engine_home, repo, 1)
    if not isinstance(config_sha256, str) or not _SHA256.match(config_sha256):
        raise ValueError(f"bad config sha256: {config_sha256!r}")
    return os.path.join(p.records, p.owner, p.name, "base-green",
                        f"{_sha(sha)}-{config_sha256[:BASE_GREEN_CONFIG_LEN]}.json")


def maintenance_dir(engine_home, repo):
    """records/<owner>/<repo>/maintenance/ — 1.5.0 item 2: `maintenance scan`'s last-scan.json and the Issues
    `maintenance file` made (issues.json, the flow's share reads it)."""
    p = EnginePaths(engine_home, repo, 1)
    return os.path.join(p.records, p.owner, p.name, "maintenance")


def init_dir(engine_home, repo):
    """<home>/init/<owner>/<repo>/ — the init draft, decisions and check results (§2.9)."""
    p = EnginePaths(engine_home, repo, 1)
    return os.path.join(p.engine_home, "init", p.owner, p.name)


def heavy_run_lock(engine_home):
    """<home>/heavy-run.lock (H22, flock; the file stays)."""
    return os.path.join(EnginePaths(engine_home, "gld/lock", 1).engine_home, "heavy-run.lock")


# --- 1.5.6 G1 N6: the machine's heavy job ------------------------------------------------------------------------------

HEAVY_JOB_ENV = "GLD_HEAVY_JOB"
"""Set in the environment of everything a heavy job starts: the path of the heavy-job lock that job holds. A heavy job
started under it (run_all's shards running an end-to-end module, a nested run_all) does not take the lock again — its
parent has it, and taking it would wait for itself."""

HEAVY_JOB_KINDS = "tests/run_all, tests/engine_test.sh, an end-to-end test module, evalset run"


class HeavyJobBusy(RuntimeError):
    """take_heavy_job(wait=False): another process holds the heavy-job lock — the text names it."""


def heavy_job_lock(engine_home):
    """<home>/heavy-job.lock (1.5.6 G1 N6, flock; the file stays): one heavy job of the machine at a time —
    HEAVY_JOB_KINDS. Of the engine home a person's engines use (GLD_ENGINE_HOME or ~/.gld as the job was started),
    never a home a test run isolates. Not heavy-run.lock: that one is held per repository command and its waiters wait
    without limit (a job holding it for an hour would stop every engine of the machine for that hour), and an evalset
    run's engines take it per command through a hard link to it (holding it for the run would wait for itself)."""
    return os.path.join(EnginePaths(engine_home, "gld/lock", 1).engine_home, "heavy-job.lock")


def run_all_green(engine_home, commit):
    """<home>/run-all/green-<commit>.json (1.5.6 G1 N5): run_all's record of a whole green run of a clean plugin tree
    at `commit` (40 or 64 hex) — tools/promote/promote.py ship reads it by the same rule (GREEN_DIR there)."""
    if not isinstance(commit, str) or not re.fullmatch(r"[0-9a-f]{40}|[0-9a-f]{64}", commit):
        raise ValueError(f"bad commit: {commit!r}")
    return os.path.join(EnginePaths(engine_home, "gld/lock", 1).engine_home, "run-all", f"green-{commit}.json")


def heavy_job_holder(path):
    """The record the holder wrote into the lock file — {pid, who, cwd, at}; {} when there is none to read."""
    try:
        with open(path, encoding="utf-8") as f:
            got = json.loads(f.read() or "{}")
    except (OSError, ValueError):
        return {}
    return got if isinstance(got, dict) else {}


def heavy_job_text(path):
    """Who holds the heavy-job lock at `path`, in one line (for a refusal or a wait)."""
    h = heavy_job_holder(path)
    return (f"the heavy-job lock {path} is held by {h.get('who') or 'another process'}"
            + (f" (pid {h['pid']}" + (f", since {h['at']}" if h.get("at") else "")
               + (f", in {h['cwd']}" if h.get("cwd") else "") + ")" if h.get("pid") else "")
            + f" — one heavy job at a time on this machine ({HEAVY_JOB_KINDS})")


def take_heavy_job(path, who, wait=False, say=None, poll_s=5.0):
    """Hold the heavy-job lock at `path` (flock, the descriptor not inherited — PEP 446) → the fd; closing it (or the
    process ending) releases it. Writes {pid, who, cwd, at} into the file for heavy_job_text. Another holder:
    `wait` False → HeavyJobBusy(heavy_job_text) at once; True → `say(text)` once, then wait without limit (polled every
    `poll_s`). The engine home is made when missing (0700)."""
    os.makedirs(os.path.dirname(path), mode=0o700, exist_ok=True)
    fd = os.open(path, os.O_RDWR | os.O_CREAT | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_CLOEXEC", 0), 0o600)
    try:
        told = False
        while True:
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except BlockingIOError:
                if not wait:
                    raise HeavyJobBusy(heavy_job_text(path)) from None
                if not told and say:
                    say(heavy_job_text(path))
                told = True
                time.sleep(poll_s)
        at = time.strftime("%Y-%m-%dT%H:%M:%S%z")
        os.ftruncate(fd, 0)
        os.pwrite(fd, (json.dumps({"pid": os.getpid(), "who": who, "cwd": os.getcwd(), "at": at}) + "\n")
                  .encode("utf-8"), 0)
    except BaseException:
        os.close(fd)
        raise
    return fd


def engine_home(environ=None):
    """Resolve the engine home from GLD_ENGINE_HOME or the default; refuse /tmp/claude-* (F4).

    `~` expands with `HOME` of `environ` (default os.environ). The result is absolute and
    resolved through links once (os.path.realpath), so later fsafe checks below it see
    plain directories; ValueError when it is relative or under /tmp/claude-*.
    """
    env = os.environ if environ is None else environ
    raw = env.get(ENV_ENGINE_HOME) or DEFAULT_ENGINE_HOME
    if raw == "~" or raw.startswith("~/"):
        home = env.get("HOME")
        if not home or not os.path.isabs(home):
            raise ValueError("HOME is not set to an absolute path; cannot place the engine home")
        raw = home + raw[1:]
    if not os.path.isabs(raw):
        raise ValueError(f"{ENV_ENGINE_HOME} must be an absolute path: {raw!r}")
    norm = os.path.normpath(raw)
    if is_forbidden_home(norm):
        raise ValueError(f"engine home under the sandbox temp folder (F4): {norm}")
    return os.path.realpath(norm)


def issue_worktree(main_checkout, repo_name, issue):
    """<parent of main checkout>/.gld-<repo>-<issue> (§7.3)."""
    if not isinstance(main_checkout, str) or not os.path.isabs(main_checkout):
        raise ValueError(f"main checkout must be an absolute path: {main_checkout!r}")
    parent = os.path.dirname(os.path.normpath(main_checkout))
    return os.path.join(parent, f".gld-{_repo_part(repo_name, 'repo name')}-{_issue(issue)}")


def specs_dir(issue):
    """docs/specs/<issue> (worktree-relative)."""
    return defaults.SPECS_DIR.replace("{issue}", str(_issue(issue)))


def procedure_path(issue):
    """docs/specs/<issue>/procedure.yaml (worktree-relative)."""
    return specs_dir(issue) + "/procedure.yaml"


def srt_tmpdir(run_id):
    """/tmp/gx-<run_id> — short, so srt's unix socket path fits (F0)."""
    if not isinstance(run_id, str) or not _RUN_ID.match(run_id):
        raise ValueError(f"bad srt run id (1-24 of [A-Za-z0-9_-]): {run_id!r}")
    return defaults.SRT_TMP_PREFIX + run_id
