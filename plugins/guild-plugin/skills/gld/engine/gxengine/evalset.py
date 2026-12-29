"""1.2.0 M10a: the evaluation set — its cases, the score of runner results, the per-version score table
(design/guild/24-redesign/v120/plan-1-2.md §3.1 M10; pending-for-user 12-01 '조율자 추가 제안' ①: the regression
guard of evolution and autonomy, a score for every engine version).

    engine.py evalset check [DIR]                        every case file of DIR valid (schema, snapshot sha256, ids)
    engine.py evalset score [--cases DIR] RESULT … [--control VERSION] [--by run|version] [--md OUT] [--json OUT]
                                                         runner results (files, or folders of them) against the cases
                                                         (1.5.0 oe4: a row per engine version and run, run ids,
                                                         variants and minutes in the case rows, AC 채점 / 미채점)
    engine.py evalset propose --out DIR [--records DIR] [--repo O/N …] [--count 25] [--checkout O/N=PATH …]
                                                         drafts from the records (read only), for a person to review
    engine.py evalset freeze --reason TEXT [--cases DIR]  1.3.0 V10: fix the set by sha256 (freeze.json)
    engine.py evalset propose --from-merged --git DIR --repo O/N --out DIR [--cases DIR] [--since D] [--count 25]
                              [--records DIR] [--no-github]
                                                         1.3.0 V3: hidden tests from the merged PRs (read only)

propose: the finished Issues of the records (measure.scan: outcome done / stopped / needs_human /
closed-as-decided; running and rolled-back folders left out), stratified by repository × template × size — round
by round one Issue from each stratum, the repositories alternating, within a stratum what went through a rerun /
escalation / human answer / back-to first, then the newer engine. Each draft: base_sha and the first attempt's
in/issue.md (the snapshot), the latest attempt's changed_files without docs/specs/<N>/ (must_change, all of
them), the last attempt of every run step that exited 0 with a command (must_pass), the last done-gate answer,
the writing roles' last outputs read from the main checkout by blob (git cat-file — the AC list and texts from
the analysis), the original's human answers in order (for the runner to give at the same stop), provenance and
the original cost; review.status draft with what a person must still do.

propose --from-merged (1.3.0 V3, v130/v1-eval-evolve-design.md §1): the PR commits of the checkout's default line
(merged_prs: measure.who_of — engine / outside / unknown / bot; a squash commit's change starts at its parent, a merge
commit's at its merge-base). (1) every case of the repository whose engine PR (source.pr) is merged there gets a
`hidden` draft (attach_hidden: evalhidden.hidden_block over the case's base, the PR's own change only;
`human_touched` = the tests changed on the branch between the PR's first head and its last, from the original's
records — measure.engine_prs); (2) every person's PR (outside) that changed a test and closed an Issue (the commit
message's closing words, else GitHub's closingIssuesReferences) becomes a new draft (_merged_draft): the Issue read
from GitHub with only the comments written before the PR base's commit time and the state OPEN (snapshot_before —
the body is today's), base = the PR's change base, template from the title / labels and size from the production
lines (data/evalset/drafts.json),
must_change = its production paths, must_pass / acs / must_not_change empty for a person, every test human_touched. A
PR that closed no Issue is skipped (its text alone gives the answer away), and so is every person's PR without
GitHub. Drafts small first, the templates in turn; written with MERGED.md, never over a file.

1.3.0 V10 (§3.4 고정 평가 잠금): `freeze` writes <engine home>/evalset/freeze.json — the cases folder, every case file's and
snapshot's sha256, each case's hidden blob shas and command, the sha256 of data/evalset/deviation.json and
score.json (RULE_FILES), a person's reason. frozen_changes: None when no freeze covers the folder, else what
differs; `score` (and evalcompare) with a difference say 평가 바뀜 at the top and judge nothing (no AC pass, no
control judgment; compare no verdict). lock_cases / unlock_cases / unlock_stale: the cases folder at mode 0 while an
evaluation run's engine runs, with a `<folder>.gld-lock` marker {pid, mode}; load_cases gives a folder its mode back
when that process is gone, and says who holds it when it lives.
1.5.0 M2-D1: one evaluation run per cases folder at a time — lease_cases holds `<folder>.gld-run` (flock, released
when the process ends however it ends; {pid, who, at} in it) for the whole run (evalset run, evalset hidden verify
--write); a second one is refused before it starts (CasesBusy, naming the holder). lock_cases never takes over a
marker of another live process (CasesBusy) and keeps the mode a stale marker recorded (not the 0 that marker's lock
left); unlock_cases never gives a folder back a mode its owner cannot list. 1.5.6 E9: the marker also names the engine
process group reading under it (mark_engine) — a runner killed outright leaves that engine running, and the marker
stays in force (_holder) until the engine too is gone: before, the next run took the dead runner's marker as stale and
opened the folder while that orphan could read it.

A case (schemas/evalset-case.schema.json) is `<id>.json` + its frozen `<id>.issue.md`. 1.2.0 M10b: the cases live
outside every repository, in <engine home>/evalset/cases (default_cases; DIR / --cases another folder) — the
Issues are of private repositories. The development tree's evaluation folder keeps only its README (the folder is
gitignored, and promote.py EXCLUDE_DIRS leaves it out of every release copy); nothing here names it (promote.py
check-excluded holds that). 1.2.0 M10b: the development tree's origin is a
public repository, so every command refuses a cases folder (and propose a drafts folder) inside a tree of this
plugin — its own folder, or a git work tree with the marketplace file or the guild-plugin manifest
(plugin_repository_of) — an error, not a warning.

A result (schemas/evalset-result.schema.json) is one case run by one engine version — the M10b runner writes it.
A result whose status is not `ran` (infra failure, the account's usage limit, not started) is counted apart, never
scored as a miss. Scored per case (score_case):
  outcome        the result's outcome = the expected one
  must_change    every expected path / glob is matched by a changed path
  must_not_change  no changed path matches one
  must_pass      every expected run step's last attempt exited 0
  done-gate      replay.compare_session (the M2 comparer) of the case's done-gate answer and the result's (each
                 the last answer the engine acted on — last_done_gate):
                 the answer and the AC verdicts (agreement ≥ replay.PASS_AC) — 1.5.6 E11: matched by AC text when the
                 case's ACs and the run's analysis both have it (match_acs: one to one, each the other's single best,
                 ≥ AC_TEXT_MIN alike; the numbers play no part — `ac_match` text), else by AC id, so only when the
                 run's analysis has the original's AC id set (`ac_match` id); no pairing → `ac_comparable` false:
                 counted apart, not judged (a not-judged result still passes — OE-3)
  pass           all of the above (the done-gate only when the case has one)
  writers        the writing roles' outputs as replay compares them — an analysis' AC id set, else the Jaccard of
                 the file paths the text names. M4 (v120/baseline/r0-noise.md): writing roles vary on the same
                 input (the control itself: AC set 0/2, Jaccard 0.65), so they are judged against a control
                 version only (≥ the control's rate − one case; Jaccard ≥ the control's mean − WRITER_JACCARD_SLACK),
                 never absolutely, and are no part of a case's pass
  cost, turns    reported beside the original's (the case baseline), never scored
  1.3.0 V6 (a result that carries them; a report without them is the 1.2.0 one byte for byte):
  Solved         the hidden behavior tests passed over the run's branch — counted only for a case whose tests are
                 F2P-verified (the result's hidden.verified); api files reported only (solved_of)
  merge-ready    (a) checks_ok — the repository's lint / typecheck / build last exit (absolute); (b) review_pass and
                 done_gate_approve — the run's own review judgment (against a control)
  codebase-fit   the production lines added against the merged PR's, paths outside the PR, new files, base tests
                 removed, comment facts — reported, never a score

Layer: apps (L4): replay (the comparer, the recorded-session readers), measure (the records scan, the PR line),
evalhidden (the hidden tests), github (read only: an Issue, a PR's closing references). No engine module imports it.
"""

import datetime
import fcntl
import fnmatch
import hashlib
import json
import os
import re
import statistics

from . import acparse, codes, evalhidden, github, measure as measuremod, paths as pathsmod, replay as replaymod, \
    schema as schemamod
from .policy import paths as policypaths

FORMAT = 1
CASE_SCHEMA = "evalset-case"
RESULT_SCHEMA = "evalset-result"
CASE_SUFFIX = ".json"
SNAPSHOT_SUFFIX = ".issue.md"
RAN = "ran"
WRITER_CASE_SLACK = 1          # M4: the control's rate minus one case
WRITER_JACCARD_SLACK = 0.1     # M4: the control's Jaccard mean minus 0.1
MAX_FILE_BYTES = 16 * 1024 * 1024
_VERSION = re.compile(r"\A(\d+)\.(\d+)\.(\d+)(?:-(?:dev|exp)\.(\d+))?")


class EvalsetError(Exception):
    pass


class CasesBusy(EvalsetError):
    """1.5.0 M2-D1: the cases folder is another live process's — its run lease (lease_cases) or its lock marker
    (lock_cases)."""


# --- files -------------------------------------------------------------------------------------------------------------

def _read(path):
    with open(path, "rb") as f:
        data = f.read(MAX_FILE_BYTES + 1)
    if len(data) > MAX_FILE_BYTES:
        raise EvalsetError(f"{path}: larger than {MAX_FILE_BYTES} bytes")
    return data


def _json(path):
    try:
        return json.loads(_read(path).decode("utf-8"))
    except (UnicodeDecodeError, ValueError) as e:
        raise EvalsetError(f"{path}: not JSON: {e}") from None


def sha256_text(text):
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def check_case(case, where, folder=None):
    """`case` when it is a valid case (schema; with `folder`, its snapshot file is there and has its sha256)."""
    errs = schemamod.errors(case, schemamod.load_schema(CASE_SCHEMA))
    if errs:
        raise EvalsetError(f"{where}: not an evaluation case: {'; '.join(errs[:3])}")
    num = case["issue"]["number"]
    if not case["id"].endswith(f"-{num}"):
        raise EvalsetError(f"{where}: id {case['id']} does not end with the Issue number -{num}")
    if folder is not None:
        snap = os.path.join(folder, case["issue"]["snapshot_file"])
        try:
            text = _read(snap).decode("utf-8")
        except (OSError, UnicodeDecodeError) as e:
            raise EvalsetError(f"{where}: snapshot {case['issue']['snapshot_file']}: {e}") from None
        if sha256_text(text) != case["issue"]["snapshot_sha256"]:
            raise EvalsetError(f"{where}: snapshot {case['issue']['snapshot_file']} changed (sha256 differs)")
    return case


# gxengine/ → engine/ → gld/ → skills/ → the plugin root (cli._plugin_root)
PLUGIN_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(
    os.path.realpath(__file__))))))
PLUGIN_MARKERS = (os.path.join(".claude-plugin", "marketplace.json"),
                  os.path.join("plugins", "guild-plugin", ".claude-plugin", "plugin.json"))


CASES_DIR = ("evalset", "cases")


def default_cases(environ=None):
    """<engine home>/evalset/cases — outside every repository (1.2.0 M10b)."""
    return os.path.join(pathsmod.engine_home(environ), *CASES_DIR)


def _cases_arg(value, environ):
    return os.path.abspath(os.path.expanduser(value)) if value else default_cases(environ)


def plugin_repository_of(path):
    """The tree holding this plugin that `path` lies in, else None: this plugin's own folder (an installed copy has no
    .git), or a git work tree (a `.git` folder or file) with the marketplace file or the guild-plugin manifest — the
    development tree, whose origin is a public repository. The cases quote private Issues: none may be read from
    there, nor drafts written there."""
    p = os.path.realpath(path)
    if _inside(p, PLUGIN_ROOT):
        return PLUGIN_ROOT
    d = p
    while True:
        if os.path.lexists(os.path.join(d, ".git")) and any(os.path.isfile(os.path.join(d, m)) for m in PLUGIN_MARKERS):
            return d
        parent = os.path.dirname(d)
        if parent == d:
            return None
        d = parent


def refuse_in_plugin_repository(path, what):
    root = plugin_repository_of(path)
    if root is not None:
        raise EvalsetError(f"{what} {path} is inside {root}, a tree of this plugin (a git work tree of it may "
                           "be pushed to a public repository) — the cases quote private Issues: keep them outside it "
                           "(default <engine home>/evalset/cases)")


def load_cases(folder):
    """{id: case} of every <id>.json in `folder` (each checked, the file name = its id). Refused when the folder is in
    a tree of this plugin (plugin_repository_of)."""
    refuse_in_plugin_repository(folder, "the cases folder")
    unlock_stale(folder)                                   # 1.3.0 V10: a lock a killed run left
    if not os.path.isdir(folder):
        raise EvalsetError(f"no cases folder: {folder}")
    if not os.access(folder, os.R_OK | os.X_OK):
        who = _holder(_marker(folder))
        raise EvalsetError(f"{folder}: not readable — an evaluation run holds it while its engine runs "
                           + (f"(locked by {who})" if who else f"({os.path.basename(folder)}{LOCK_SUFFIX} names it)"))
    out = {}
    for name in sorted(os.listdir(folder)):
        if not name.endswith(CASE_SUFFIX) or name.startswith("."):
            continue
        path = os.path.join(folder, name)
        case = check_case(_json(path), path, folder)
        if name != case["id"] + CASE_SUFFIX:
            raise EvalsetError(f"{path}: the file name is not its id ({case['id']}{CASE_SUFFIX})")
        out[case["id"]] = case
    if not out:
        raise EvalsetError(f"{folder}: no case file (<id>.json)")
    return out


def check_result(result, where):
    errs = schemamod.errors(result, schemamod.load_schema(RESULT_SCHEMA))
    if errs:
        raise EvalsetError(f"{where}: not an evaluation result: {'; '.join(errs[:3])}")
    return result


def load_results(paths):
    """Every result of the given files and folders (a folder: its *.json files, not recursive)."""
    files = []
    for p in paths:
        if os.path.isdir(p):
            files += [os.path.join(p, n) for n in sorted(os.listdir(p)) if n.endswith(".json")]
        elif os.path.isfile(p):
            files.append(p)
        else:
            raise EvalsetError(f"no result file or folder: {p}")
    return [check_result(_json(f), f) for f in files]


# --- 1.3.0 V10: the frozen evaluation and the cases' lock ---------------------------------------------------------------

FREEZE_FILE = ("evalset", "freeze.json")
RULE_FILES = ("deviation.json", "score.json")
"""data/evalset/ files whose numbers judge a run (the deviation rule, the merge-ready checks and fit numbers)."""
DATA_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "data", "evalset")
LOCK_SUFFIX = ".gld-lock"
"""1.3.0 V10: `<cases folder>.gld-lock` beside a cases folder an evaluation run made unreadable while its engine
runs: {pid, mode} — the next evalset command gives the folder its mode back when that process is gone."""


def freeze_path(environ=None):
    return os.path.join(pathsmod.engine_home(environ), *FREEZE_FILE)


def _sha_file(path):
    return hashlib.sha256(_read(path)).hexdigest()


def fingerprint(folder, cases):
    """{cases: {id: {case, snapshot, blobs, cmd}}, rule: {file: sha256}} — what a freeze fixes: every case file and
    snapshot by sha256, the hidden tests' blob shas and command, the deviation and scoring data."""
    out = {}
    for cid, c in sorted(cases.items()):
        h = c.get("hidden") or {}
        out[cid] = {"case": _sha_file(os.path.join(folder, cid + CASE_SUFFIX)),
                    "snapshot": _sha_file(os.path.join(folder, c["issue"]["snapshot_file"])),
                    "blobs": sorted(f["blob"] for f in h.get("files") or ()), "cmd": h.get("cmd")}
    return {"cases": out, "rule": {f: _sha_file(os.path.join(DATA_DIR, f)) for f in RULE_FILES}}


def freeze(folder, cases, reason, environ=None, now=None):
    """Write <engine home>/evalset/freeze.json (a person runs it, with a reason) → the object."""
    import datetime
    if not (reason or "").strip():
        raise EvalsetError("freeze needs --reason (one line: why the set is fixed as it is now)")
    obj = {"format": FORMAT, "at": now or datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
           "reason": reason.strip(), "cases_dir": os.path.realpath(folder), **fingerprint(folder, cases)}
    path = freeze_path(environ)
    refuse_in_plugin_repository(path, "the freeze file")
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    _write(tmp, json.dumps(obj, ensure_ascii=False, indent=1) + "\n")
    os.replace(tmp, path)
    return obj


def frozen_changes(folder, cases, environ=None):
    """None when no freeze covers `folder`; else [what differs from the freeze] (empty: as frozen)."""
    path = freeze_path(environ)
    if not os.path.isfile(path):
        return None
    fz = _json(path)
    if not isinstance(fz, dict) or fz.get("cases_dir") != os.path.realpath(folder):
        return None
    now = fingerprint(folder, cases)
    out = []
    gone, new = sorted(set(fz.get("cases") or {}) - set(now["cases"])), sorted(set(now["cases"]) - set(fz.get("cases") or {}))
    out += [f"사례 빠짐 {c}" for c in gone] + [f"사례 더함 {c}" for c in new]
    for cid, v in now["cases"].items():
        was = (fz.get("cases") or {}).get(cid)
        if was is not None:
            out += [f"{cid} {k}" for k in ("case", "snapshot", "blobs", "cmd") if was.get(k) != v[k]]
    out += [f"기준 {f}" for f, sha in now["rule"].items() if (fz.get("rule") or {}).get(f) != sha]
    return out


def _alive(pid):
    try:
        os.kill(pid, 0)
        return True
    except ProcessLookupError:
        return False
    except PermissionError:
        return True


OWNER_RX = 0o500


def _group_alive(pgid):
    """1.5.6 E9: does the process group `pgid` (an engine an evaluation run started in a session of its own) still
    have a member? (evalrun.engine_alive's reading: EPERM — a group of only a zombie leader — is gone.)"""
    if not isinstance(pgid, int) or isinstance(pgid, bool) or pgid <= 1:
        return False
    try:
        os.killpg(pgid, 0)
        return True
    except (ProcessLookupError, PermissionError):
        return False


def _marker(folder):
    """(pid, mode, engine) of the folder's lock marker — engine: the process group of the engine reading under it
    (1.5.6 E9, mark_engine), else None — or None (none, or unreadable)."""
    marker = os.path.realpath(folder) + LOCK_SUFFIX
    if not os.path.isfile(marker):
        return None
    try:
        got = json.loads(_read(marker).decode("utf-8"))
        eng = got.get("engine")
        return int(got["pid"]), int(got["mode"]), eng if isinstance(eng, int) and not isinstance(eng, bool) else None
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return None


def _holder(held):
    """1.5.6 E9 (v150-m2fix §7, NEXT:90 — the gap since 1.3.0 V10): who keeps a lock marker in force, or None (stale,
    or this process's): its process when that lives and is not this one; else the engine process group it names when
    that lives — a runner killed outright (SIGKILL) leaves its engine running in a session of its own, an orphan that
    still reads the cases, so the folder stays locked until it ends."""
    if held is None:
        return None
    pid, _mode, engine = held
    if pid == os.getpid():
        return None
    if _alive(pid):
        return f"process {pid}"
    if engine is not None and _group_alive(engine):
        return (f"engine process group {engine} — its evaluation runner (pid {pid}) is gone, the engine still runs "
                f"and can read the cases: stop it (kill -TERM -{engine}) or wait for it to end")
    return None


def mark_engine(folder, pgid):
    """1.5.6 E9: this process's lock marker names the engine process group `pgid` it started (so a later command
    sees the engine, not only this runner) → True; False when the marker is not this process's."""
    folder = os.path.realpath(folder)
    held = _marker(folder)
    if held is None or held[0] != os.getpid():
        return False
    _write(folder + LOCK_SUFFIX, json.dumps({"pid": held[0], "mode": held[1], "engine": pgid}) + "\n")
    return True


def _listable(mode):
    """1.5.0 M2-D1: a mode to give the cases folder back — never one its owner cannot list (a marker that recorded the
    0 of another run's lock)."""
    return mode | 0o700 if mode & OWNER_RX != OWNER_RX else mode


def lock_cases(folder):
    """1.3.0 V10: make the cases folder unreadable (mode 0) while an evaluation run's engine runs → its old mode. The
    marker beside it lets a later command undo a lock a killed run left (unlock_stale). 1.5.0 M2-D1: CasesBusy when
    the marker is another live process's (never written over: the folder would get that lock's 0 back); a stale
    marker's mode is the old mode (the folder is at 0 then); a folder its owner cannot list with no marker is refused
    (its old mode is unknown)."""
    folder = os.path.realpath(folder)
    held = _marker(folder)
    who = _holder(held)                                             # 1.5.6 E9: its runner, or its orphan engine
    if who is not None:
        raise CasesBusy(f"the cases folder {folder} is locked by {who} ({os.path.basename(folder)}"
                        f"{LOCK_SUFFIX}) — another evaluation run's engine runs; one run per cases folder at a time")
    now = os.stat(folder).st_mode & 0o7777
    if held is None and now & OWNER_RX != OWNER_RX:
        raise EvalsetError(f"the cases folder {folder} is mode {now:03o} and no {LOCK_SUFFIX} marker says its mode — "
                           "give it its mode back (chmod 755) when no evaluation run holds it")
    mode = _listable(held[1]) if held is not None else now
    _write(folder + LOCK_SUFFIX, json.dumps({"pid": os.getpid(), "mode": mode}) + "\n")
    os.chmod(folder, 0)
    return mode


def unlock_cases(folder, mode):
    """The folder at `mode` again (1.5.0 M2-D1: one its owner can list) and the marker removed — unless the marker is
    another live process's (then the folder is that process's to give back)."""
    folder = os.path.realpath(folder)
    held = _marker(folder)
    if _holder(held) is not None:                                   # 1.5.6 E9: an orphan engine's too
        return
    os.chmod(folder, _listable(mode))
    try:
        os.unlink(folder + LOCK_SUFFIX)
    except FileNotFoundError:
        pass


def unlock_stale(folder):
    """A lock whose process is gone (or this one's): the folder gets its mode back."""
    held = _marker(folder)
    if held is None or _holder(held) is not None:                   # 1.5.6 E9: not while an orphan engine runs
        return
    unlock_cases(folder, held[1])


RUN_LEASE_SUFFIX = ".gld-run"
"""1.5.0 M2-D1: `<cases folder>.gld-run` beside a cases folder — the flock of the one evaluation run that uses the
folder ({pid, who, at} in it). Held for the whole run, released when its process ends however it ends."""


def _lease_text(folder, path):
    try:
        got = json.loads(_read(path).decode("utf-8"))
    except (OSError, ValueError):
        got = {}
    got = got if isinstance(got, dict) else {}
    return (f"the cases folder {os.path.realpath(folder)} is in use by {got.get('who') or 'another evaluation run'}"
            + (f" (pid {got['pid']}, since {got.get('at')})" if got.get("pid") else "")
            + f" — one evaluation run per cases folder at a time ({os.path.basename(path)} held): wait for it to end "
              "(engine.py evalset wait --run-id ID), then start this one")


def lease_cases(folder, who):
    """1.5.0 M2-D1: hold the cases folder's run lease (flock of <folder>.gld-run, non-blocking) → the fd to close at
    the end. CasesBusy when another process holds it — the text names it (`who`, pid, since). The fd is not inherited
    (PEP 446): the engines a run starts do not hold it."""
    path = os.path.realpath(folder) + RUN_LEASE_SUFFIX
    fd = os.open(path, os.O_RDWR | os.O_CREAT, 0o644)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        os.close(fd)
        raise CasesBusy(_lease_text(folder, path)) from None
    at = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    os.ftruncate(fd, 0)
    os.pwrite(fd, (json.dumps({"pid": os.getpid(), "who": who, "at": at}) + "\n").encode("utf-8"), 0)
    return fd


def cases_busy(folder):
    """1.5.0 M2-D1: None when no process holds the cases folder's run lease, else why (the holder) — read only (a probe
    flock released at once). For a command about to start a run (--detach, the dry run)."""
    path = os.path.realpath(folder) + RUN_LEASE_SUFFIX
    if not os.path.isfile(path):
        return None
    try:
        fd = os.open(path, os.O_RDONLY)
    except OSError:
        return None
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        return _lease_text(folder, path)
    finally:
        os.close(fd)
    return None


# --- one case ----------------------------------------------------------------------------------------------------------

def path_matches(path, pattern):
    return path == pattern or fnmatch.fnmatchcase(path, pattern)


def _writer(w, got):
    """One writing output compared the way replay.compare_session compares writer outputs."""
    e = {"present": got is not None}
    if w["ac_ids"] is not None:
        e["ac_ids"] = [sorted(w["ac_ids"]), replaymod._ac_ids(got, os.path.basename(w["path"])) if got is not None
                       else None]                        # 1.5.8 R3: a writer seat's document by its file name
        e["ac_same"] = got is not None and e["ac_ids"][0] == e["ac_ids"][1]
    else:
        e["jaccard"] = round(replaymod.jaccard(w["paths"], replaymod.path_refs(got)), 4) if got is not None else 0.0
    return e


def score_case(case, result):
    """The score of one result against its case (see the module text)."""
    row = {"case": case["id"], "repo": case["repo"], "template": case["template"], "status": result["status"],
           "repeat": result.get("repeat"), "scored": result["status"] == RAN,
           "run_id": result.get("run_id"), "variant": variant_of(result),                    # 1.5.0 oe4 (O2)
           "duration_s": result.get("duration_s"),
           "cost": [case["baseline"]["cost_usd"], result.get("cost_usd")],
           "turns": [case["baseline"]["turns"], result.get("turns")],
           "human_answers": result.get("human_answers")}
    if not row["scored"]:
        return row
    exp = case["expected"]
    changed = list(result["changed_paths"])
    row["outcome"] = [exp["outcome"], result["outcome"]]
    row["outcome_ok"] = result["outcome"] == exp["outcome"]
    hits = [g for g in exp["must_change"] if any(path_matches(p, g) for p in changed)]
    row["must_change"] = [len(hits), len(exp["must_change"])]
    row["missed"] = [g for g in exp["must_change"] if g not in hits]
    row["forbidden"] = sorted(p for p in changed if any(path_matches(p, g) for g in exp["must_not_change"]))
    last = {}
    for r in result["runs"]:
        last[r["step"]] = r["exit_code"]
    row["must_pass"] = [sum(1 for t in exp["must_pass"] if last.get(t["step"]) == 0), len(exp["must_pass"])]
    row["failed_runs"] = [t["step"] for t in exp["must_pass"] if last.get(t["step"]) != 0]
    outs = result.get("writer_outputs") or {}
    row["writers"] = {w["path"]: _writer(w, outs.get(w["path"])) for w in case.get("writers") or ()}
    # 1.5.6 E11: AC verdicts are matched by AC text when both sides have it (match_acs — an analysis that numbers its
    # ACs otherwise is judged; one whose ACs say other things under the same numbers is not), else by AC id: when the
    # run's analysis numbers its ACs otherwise (M4: writing roles do), the agreement says nothing — counted apart
    run_dg = result["done_gate"]
    ac_sets = [e["ac_same"] for e in row["writers"].values() if "ac_same" in e and e["present"]]
    row["ac_comparable"], row["ac_match"] = all(ac_sets), "id"
    texts = _ac_texts(case, outs)
    if texts is not None:
        mapping = match_acs(*texts)
        row["ac_comparable"], row["ac_match"] = mapping is not None, "text"
        if mapping is not None and run_dg is not None:
            run_dg = dict(run_dg, ac_verdicts=[dict(v, ac=mapping[v["ac"]]) for v in run_dg.get("ac_verdicts") or ()
                                               if isinstance(v, dict) and v.get("ac") in mapping])
    dg = case.get("done_gate")
    if dg is not None:
        m = replaymod.compare_session(replaymod.KIND_LEADER, dg, run_dg)
        row["done_gate"] = {"decision": m["decision"], "same": m["same"], "ac": m.get("ac")}
    ac = (row.get("done_gate") or {}).get("ac") if row["ac_comparable"] else None
    ac_ok = ac is None or (ac[1] > 0 and ac[0] / ac[1] >= replaymod.PASS_AC)
    row["pass"] = (row["outcome_ok"] and row["must_change"][0] == row["must_change"][1] and not row["forbidden"]
                   and row["must_pass"][0] == row["must_pass"][1] and ac_ok)
    _v130_columns(row, result)
    return row


AC_TEXT_MIN = 0.5
"""1.5.6 E11: the least similarity (Dice of character bigrams, normalized text) of an original AC and the run's AC
matched to it — and each must be the other's single best."""
_AC_TAG = re.compile(r"\[(?:must|should|could|won't|wont)\]", re.I)


def _ac_norm(text):
    return re.sub(r"[\W_]+", "", _AC_TAG.sub("", text or "").lower())


def _bigrams(s):
    return {s[i:i + 2] for i in range(len(s) - 1)} or ({s} if s else set())


def ac_text_similarity(a, b):
    """Dice of the character bigrams of two AC texts (lower case, tags, spaces and punctuation out) — a measure that
    needs no word boundaries (Japanese, Korean)."""
    x, y = _bigrams(_ac_norm(a)), _bigrams(_ac_norm(b))
    return 2 * len(x & y) / (len(x) + len(y)) if x and y else 0.0


def match_acs(original, run):
    """1.5.6 E11: {run AC id: original AC id} when the two analyses' ACs pair one to one by text ({id: text} each):
    as many on each side, every pair each other's single best and at least AC_TEXT_MIN alike; else None (not the
    same ACs — not judged). Numbers play no part."""
    if not original or len(original) != len(run):
        return None
    sim = {(o, r): ac_text_similarity(original[o], run[r]) for o in original for r in run}
    out = {}
    for o in original:
        best = sorted(run, key=lambda r: -sim[(o, r)])
        r = best[0]
        if sim[(o, r)] < AC_TEXT_MIN or (len(best) > 1 and sim[(o, best[1])] == sim[(o, r)]):
            return None
        back = sorted(original, key=lambda x: -sim[(x, r)])
        if back[0] != o or (len(back) > 1 and sim[(back[1], r)] == sim[(o, r)]):
            return None
        out[r] = o
    return out if len(out) == len(original) else None


def _ac_texts(case, outs):
    """({id: text} of the original's ACs, {id: text} of the run's analysis) when both are known — every case AC has
    its text and the run's analysis output (the writer the case records AC ids for) parses with texts; else None
    (the id rule)."""
    acs = case.get("acs") or ()
    if not acs or any(not isinstance(a.get("text"), str) or not a["text"].strip() for a in acs):
        return None
    for w in case.get("writers") or ():
        text = outs.get(w["path"]) if w.get("ac_ids") is not None else None
        if not isinstance(text, str):
            continue
        for stage in (codes.STAGE4, 2):                      # the stages replay._ac_ids tries
            try:
                got = acparse.parse_analysis(text, stage=stage)["ac_text"]
            except Exception:
                continue
            if got and all(isinstance(t, str) and t.strip() for t in got.values()):
                return {a["id"]: a["text"] for a in acs}, dict(got)
            return None
    return None


def variant_of(result):
    """1.5.0 oe4: what the result's arm changed — the --variant name, else `patch <sha256[:8]>` (--config-patch),
    else `override <sha256[:8]>`, else None."""
    v = result.get("variant")
    if isinstance(v, dict) and v.get("name"):
        return v["name"]
    for key, word in (("config_patch", "patch"), ("overrides", "override")):
        sha = (result.get(key) or {}).get("sha256")
        if sha:
            return f"{word} {sha[:8]}"
    return None


def _v130_columns(row, result):
    """1.3.0 V6: Solved, merge-ready and codebase-fit of a result that carries them (none: the row is as before).
    Solved counts only when the case's hidden tests are F2P-verified (the result says so)."""
    hd = result.get("hidden")
    if hd is not None:
        row["hidden"] = {"status": hd["status"], "solved": hd.get("solved"), "verified": bool(hd.get("verified")),
                         "api": (hd.get("api") or {}).get("exit_code"),
                         "overlaid": len(hd.get("overlaid_branch_file") or ())}
    mr = result.get("merge_ready")
    if mr is not None:
        row["merge_ready"] = {k: mr.get(k) for k in ("checks_ok", "review_pass", "done_gate_approve")}
    ft = result.get("fit")
    if ft is not None:
        cm = ft.get("comments")
        row["fit"] = {"added_ratio": ft.get("added_ratio"), "outside": len(ft.get("outside") or ()),
                      "new_files": ft.get("new_files"), "tests_removed": len(ft.get("tests_removed") or ()),
                      "comments": sum(cm.values()) if isinstance(cm, dict) else None,
                      "prod_added": (ft.get("run") or {}).get("prod_added")}


def solved_of(row):
    """True / False when the row's Solved counts (hidden ran, verified, a behavior file), else None."""
    h = row.get("hidden")
    if not h or h["status"] != "ran" or not h["verified"] or h["solved"] is None:
        return None
    return bool(h["solved"])


# --- versions ----------------------------------------------------------------------------------------------------------

def version_key(v):
    m = _VERSION.match(v or "")
    if not m:
        return (1, v or "")
    major, minor, patch, pre = m.groups()
    # a development version comes before its release: 1.2.0-dev.3 < 1.2.0
    return (0, (int(major), int(minor), int(patch), 0 if pre is not None else 1, int(pre or 0)))


def _median(xs):
    xs = [x for x in xs if isinstance(x, (int, float))]
    return round(statistics.median(xs), 4) if xs else None


def _sum2(pairs):
    pairs = [p for p in pairs if p]
    return [sum(a for a, _ in pairs), sum(b for _, b in pairs)] if pairs else None


def _count(rows, key):
    got = [r[key] for r in rows if key in r]
    return [sum(1 for x in got if x), len(got)] if got else None


def aggregate(rows, n_cases):
    """The numbers of one version's rows."""
    scored = [r for r in rows if r["scored"]]
    by_status = {}
    for r in rows:
        if not r["scored"]:
            by_status[r["status"]] = by_status.get(r["status"], 0) + 1
    dgs = [r["done_gate"] for r in scored if "done_gate" in r]
    ws = [e for r in scored for e in r["writers"].values()]
    ac_same = [e["ac_same"] for e in ws if "ac_same" in e]
    jac = [e["jaccard"] for e in ws if "jaccard" in e]
    return {
        "cases": n_cases, "results": len(rows), "scored": len(scored), "not_scored": by_status,
        "not_run": [],
        "outcome": _count(scored, "outcome_ok"),
        "must_change": [sum(1 for r in scored if r["must_change"][0] == r["must_change"][1]), len(scored)],
        "must_not_change": [sum(1 for r in scored if not r["forbidden"]), len(scored)],
        "must_pass": [sum(1 for r in scored if r["must_pass"][0] == r["must_pass"][1]), len(scored)],
        "done_gate_same": [sum(1 for d in dgs if d["same"]), len(dgs)] if dgs else None,
        "ac": _sum2(r["done_gate"]["ac"] for r in scored if "done_gate" in r and r["ac_comparable"]),
        "ac_not_comparable": sum(1 for r in scored if "done_gate" in r and not r["ac_comparable"]),
        "ac_scored": [sum(1 for r in scored if "done_gate" in r and r["ac_comparable"]), len(scored)],   # 1.5.0 oe4
        "pass": _count(scored, "pass"),
        "writer": {"ac_set_same": [sum(ac_same), len(ac_same)] if ac_same else None,
                   "jaccard_mean": round(sum(jac) / len(jac), 4) if jac else None, "jaccard_n": len(jac)},
        "cost_median": [_median(r["cost"][0] for r in scored), _median(r["cost"][1] for r in scored)],
        "turns_median": [_median(r["turns"][0] for r in scored), _median(r["turns"][1] for r in scored)],
        "cost_total": round(sum(r["cost"][1] for r in rows if isinstance(r["cost"][1], (int, float))), 4),
        "human_answers": sum(r["human_answers"] or 0 for r in rows),
        **_v130_aggregate(scored),
    }


def _true_of(vals):
    vals = [v for v in vals if v is not None]
    return [sum(1 for v in vals if v), len(vals)] if vals else None


def _v130_aggregate(scored):
    """1.3.0 V6: the version's Solved / merge-ready / fit numbers — only the keys whose rows carry them."""
    out = {}
    if any("hidden" in r for r in scored):
        out["solved"] = _true_of(solved_of(r) for r in scored if "hidden" in r)
        out["hidden_unverified"] = sum(1 for r in scored if "hidden" in r and not r["hidden"]["verified"])
    if any("merge_ready" in r for r in scored):
        out["merge_ready"] = {k: _true_of(r["merge_ready"][k] for r in scored if "merge_ready" in r)
                              for k in ("checks_ok", "review_pass", "done_gate_approve")}
    fits = [r["fit"] for r in scored if "fit" in r]
    if fits:
        out["fit"] = {"added_ratio_median": _median(f["added_ratio"] for f in fits),
                      "outside": sum(f["outside"] for f in fits), "new_files": sum(f["new_files"] or 0 for f in fits),
                      "tests_removed": sum(f["tests_removed"] for f in fits),
                      "comments": sum(f["comments"] or 0 for f in fits)}
    return out


def judge_writers(agg, control):
    """M4: a version's writing-role numbers against the control's — {ac_set, jaccard}: True / False / None (nothing
    to judge: no control, or no such comparison on one side)."""
    out = {"ac_set": None, "jaccard": None}
    if control is None:
        return out
    a, c = agg["writer"]["ac_set_same"], control["writer"]["ac_set_same"]
    if a and c and a[1] and c[1]:
        out["ac_set"] = a[0] / a[1] >= c[0] / c[1] - WRITER_CASE_SLACK / c[1]
    j, cj = agg["writer"]["jaccard_mean"], control["writer"]["jaccard_mean"]
    if j is not None and cj is not None:
        out["jaccard"] = j >= cj - WRITER_JACCARD_SLACK
    return out


BY_RUN, BY_VERSION = "run", "version"


def _groups(results, cases, by):
    """1.5.0 oe4 (O2): {(engine version, run id or None): [row]} and the unknown results. By run (the default) the
    results of two runs of one engine version — a control and a variant arm — are two groups; by version, the 1.2.0
    grouping."""
    groups, unknown = {}, []
    for res in results:
        case = cases.get(res["case"])
        if case is None:
            unknown.append({"case": res["case"], "engine_version": res["engine_version"], "run_id": res["run_id"]})
            continue
        key = (res["engine_version"], res["run_id"] if by == BY_RUN else None)
        groups.setdefault(key, []).append(score_case(case, res))
    return groups, unknown


def _labels(groups):
    """{(version, run): label} — the version alone when it has one group (the 1.2.0 table), else `version (run)`."""
    per = {}
    for v, rid in groups:
        per.setdefault(v, []).append(rid)
    return {(v, rid): v if len(per[v]) == 1 or rid is None else f"{v} ({rid})" for v, rid in groups}


def _control_label(control, labels):
    if control is None or control in labels.values():
        return control
    hits = sorted({lab for (v, rid), lab in labels.items() if control in (v, rid)})
    if len(hits) == 1:
        return hits[0]
    if hits:
        raise EvalsetError(f"--control {control}: names {len(hits)} runs — give one of {', '.join(hits)}")
    raise EvalsetError(f"--control {control}: no result of that engine version")


def score(cases, results, control=None, eval_changed=None, by=BY_RUN):
    """The per-version report of `results` against `cases`. 1.3.0 V10: `eval_changed` = what differs from the freeze
    (frozen_changes; non-empty → the table says 평가 바뀜 and judges nothing against the control). 1.5.0 oe4: grouped
    by (engine version, run id) — `by` BY_VERSION for the 1.2.0 grouping; `control` a group label, a version or a run id
    that names one group."""
    groups, unknown = _groups(results, cases, by)
    labels = _labels(groups)
    control = _control_label(control, labels)
    versions = {}
    for key in sorted(groups, key=lambda k: (version_key(k[0]), k[1] or "")):
        rows = sorted(groups[key], key=lambda r: (r["case"], r.get("repeat") or 0, r.get("run_id") or ""))
        agg = aggregate(rows, len(cases))
        agg["not_run"] = sorted(set(cases) - {r["case"] for r in rows})
        versions[labels[key]] = {"aggregate": agg, "rows": rows, "engine_version": key[0],
                                 "run_id": key[1] if key[1] is not None else
                                 (sorted({r.get("run_id") or "" for r in rows})[0] if len({r.get("run_id") for r in rows})
                                  == 1 else None)}
    ctrl = versions[control]["aggregate"] if control is not None and not eval_changed else None
    for v, rep in versions.items():
        rep["aggregate"]["writer_vs_control"] = None if v == control else judge_writers(rep["aggregate"], ctrl)
        a = rep["aggregate"]["ac"]
        rep["aggregate"]["ac_pass"] = None if not a or not a[1] or eval_changed else a[0] / a[1] >= replaymod.PASS_AC
    out = {"format": FORMAT, "cases": len(cases), "control": control, "versions": versions, "unknown": unknown,
           "by": by}
    if eval_changed:
        out["eval_changed"] = list(eval_changed)
    return out


# --- markdown ----------------------------------------------------------------------------------------------------------

NONE = "없음"


def _frac(p):
    if not p or not p[1]:
        return NONE
    return f"{p[0]}/{p[1]} ({100 * p[0] / p[1]:.0f}%)"


def _usd(x):
    return NONE if x is None else f"${x:.2f}"


def _num(x):
    return NONE if x is None else (f"{x:g}" if isinstance(x, (int, float)) else str(x))


def _yn(x, none="—"):
    return none if x is None else ("통과" if x else "미달")


def _writer_cell(agg, control):
    w = agg["writer_vs_control"]
    if w is None:
        return "대조군" if control is not None else "대조군 없음"
    if control is None:
        return "대조군 없음"
    return f"AC {_yn(w['ac_set'])} · Jaccard {_yn(w['jaccard'])}"


def _ac_cell(a):
    """1.5.0 oe4 (O3, OE-3 — shown only): how many results the AC agreement judged and how many it did not (no
    done-gate in the case, or AC numbers that differ) — a not-judged result still passes as before."""
    cell = _frac(a["ac"]) + ("" if a["ac_pass"] is None else " " + _yn(a["ac_pass"]))
    n = a["ac_not_comparable"]
    sc = a.get("ac_scored")
    if sc:
        cell += f" · 채점 {sc[0]}/{sc[1]} · 미채점 {sc[1] - sc[0]}"
    return cell + (f" (AC 다름 {n}건)" if n else "")


_AC_DIFFERS = {"text": "AC 내용 다름", "id": "AC 번호 다름", None: "AC 번호 다름"}


def row_name(row):
    """1.5.0 oe4 (O2): `case #repeat (run)`."""
    return row["case"] + (f" #{row['repeat']}" if row.get("repeat") else "") \
        + (f" ({row['run_id']})" if row.get("run_id") else "")


def _minutes(x):
    return "—" if not isinstance(x, (int, float)) else f"{x / 60:.1f}"


def to_markdown(rep):
    ctrl = rep["control"]
    changed = rep.get("eval_changed")
    lines = [f"# 평가 세트 점수 — 사례 {rep['cases']}건" + (f" (대조군 {ctrl})" if ctrl else ""), ""] + (
        [f"**평가 바뀜** — 사례·기준이 고정(freeze)과 다르다: AC 판정·대조군 대비 판정 칸을 비움 ({'; '.join(changed[:5])})",
         ""] if changed else []) + [
             "| 엔진 버전 | 결과 (채점/전체) | 안 돈 것 | 결말 일치 | 바뀌어야 할 경로 | 바뀌면 안 될 경로 | 테스트 통과 "
             "| done-gate 결정 | AC 판정 일치 | 사례 통과 | 작성: AC 집합 | 작성: Jaccard 평균 | 작성: 대조군 대비 "
             "| 비용 중앙 (원본→실행) | 턴 중앙 | 비용 합 | 사람 답 |",
             "|" + "---|" * 17]
    for v, r in rep["versions"].items():
        a = r["aggregate"]
        notrun = sum(a["not_scored"].values()) + len(a["not_run"])
        lines.append(
            f"| {v} | {a['scored']}/{a['results']} | {notrun} | {_frac(a['outcome'])} | {_frac(a['must_change'])} "
            f"| {_frac(a['must_not_change'])} | {_frac(a['must_pass'])} | {_frac(a['done_gate_same'])} "
            f"| {_ac_cell(a)} "
            f"| {_frac(a['pass'])} | {_frac(a['writer']['ac_set_same'])} | {_num(a['writer']['jaccard_mean'])} "
            f"| {_writer_cell(a, ctrl)} | {_usd(a['cost_median'][0])} → {_usd(a['cost_median'][1])} "
            f"| {_num(a['turns_median'][0])} → {_num(a['turns_median'][1])} | {_usd(a['cost_total'])} "
            f"| {a['human_answers']} |")
    lines += ["", "기준: 결말·경로·테스트·AC 는 절대 기준(AC 판정 일치 ≥ 95%, M2 비교기). 작성 역할은 M4 흔들림 기준에 따라 "
              f"대조군 대비만 판정(AC 집합 = 대조군 비율 − 1건, Jaccard ≥ 대조군 평균 − {WRITER_JACCARD_SLACK}). "
              "AC 판정은 AC 본문으로 맞추고(양쪽 본문이 있을 때, 번호는 보지 않음) 본문이 없으면 번호로 맞춘다 — 짝이 "
              "안 맞으면(AC 내용 다름 · AC 번호 다름) 판정하지 않는다 — "
              "채점 n/m 은 AC 를 판정한 결과 수, 미채점은 판정 없이 통과로 센 수(규칙은 그대로, 수만 보임). "
              "엔진 버전 하나에 run 이 여럿이면 run 마다 한 줄(`버전 (run)`; --by version 이면 1.2.0 처럼 한 줄). "
              "비용·턴은 보고만. 안 돈 것(인프라 실패·사용량 한도·시작 안 함·결과 없음)은 채점하지 않는다.", ""]
    for v, r in rep["versions"].items():
        lines += [f"## {v}", "", "| 사례 | 상태 | 결말 (기대 → 실행) | 바뀌어야 할 경로 | 바뀌면 안 될 경로 | 테스트 "
                  "| done-gate (기대 → 실행) | AC | 통과 | 비용 (원본 → 실행) | 턴 | 시간(분) | 변형 |", "|" + "---|" * 13]
        for row in r["rows"]:
            name = row_name(row)
            tail = f" {_minutes(row.get('duration_s'))} | {row.get('variant') or '—'} |"
            if not row["scored"]:
                lines.append(f"| {name} | {row['status']} | — | — | — | — | — | — | — "
                             f"| {_usd(row['cost'][0])} → {_usd(row['cost'][1])} | — |" + tail)
                continue
            dg = row.get("done_gate")
            lines.append(
                f"| {name} | {row['status']} | {row['outcome'][0]} → {row['outcome'][1] or NONE} "
                f"| {row['must_change'][0]}/{row['must_change'][1]}"
                + (f" (빠짐: {', '.join(row['missed'][:3])})" if row["missed"] else "")
                + f" | {', '.join(row['forbidden'][:3]) or '0'} | {row['must_pass'][0]}/{row['must_pass'][1]}"
                + (f" (실패: {', '.join(row['failed_runs'])})" if row["failed_runs"] else "")
                + f" | {(dg['decision'][0] + ' → ' + str(dg['decision'][1])) if dg else '—'} "
                f"| {(_frac(dg['ac']) if row['ac_comparable'] else _AC_DIFFERS[row.get('ac_match')]) if dg else '—'} "
                f"| {'예' if row['pass'] else '아니오'} "
                f"| {_usd(row['cost'][0])} → {_usd(row['cost'][1])} | {_num(row['turns'][0])} → {_num(row['turns'][1])} |"
                + tail)
        if r["aggregate"]["not_run"]:
            lines.append(f"\n결과 없음: {', '.join(r['aggregate']['not_run'])}")
        lines.append("")
    lines += _v130_markdown(rep)
    if rep["unknown"]:
        lines += ["## 사례에 없는 결과", ""] + [f"- {u['case']} ({u['engine_version']}, {u['run_id']})"
                                              for u in rep["unknown"]] + [""]
    return "\n".join(lines)


def _cnt(p):
    return NONE if not p else f"{p[0]}/{p[1]}"


def _tf(x):
    return "—" if x is None else ("예" if x else "아니오")


def _v130_markdown(rep):
    """1.3.0 V6: the Solved / merge-ready / codebase-fit tables — only when a result carries them."""
    vs = rep["versions"]
    if not any(k in r["aggregate"] for r in vs.values() for k in ("solved", "merge_ready", "fit")):
        return []
    lines = ["## 숨긴 테스트 · merge-ready · 적합 (1.3.0)", "",
             "| 엔진 버전 | Solved (검증된 사례) | 검증 안 된 숨긴 테스트 | ⓐ lint·typecheck·build | ⓑ 리뷰 pass "
             "| ⓑ done-gate approve | 적합: + 줄 비 중앙 | 범위 밖 경로 | 새 파일 | 지운 base 테스트 | 주석 사실 |",
             "|" + "---|" * 11]
    for v, r in vs.items():
        a = r["aggregate"]
        mr, ft = a.get("merge_ready") or {}, a.get("fit") or {}
        lines.append(f"| {v} | {_frac(a.get('solved'))} | {a.get('hidden_unverified', '—')} "
                     f"| {_cnt(mr.get('checks_ok'))} | {_cnt(mr.get('review_pass'))} | {_cnt(mr.get('done_gate_approve'))} "
                     f"| {_num(ft.get('added_ratio_median'))} | {ft.get('outside', '—')} | {ft.get('new_files', '—')} "
                     f"| {ft.get('tests_removed', '—')} | {ft.get('comments', '—')} |")
    lines += ["", "Solved = 숨긴 behavior 테스트가 실행 브랜치 위에서 통과(F2P 검증된 사례만 셈; api 는 보고만). "
              "merge-ready ⓐ 는 저장소 검사의 마지막 exit(절대), ⓑ 는 실행 안 리뷰 판정(대조군 대비). 적합은 머지 PR "
              "대비 보고만(점수 아님).", ""]
    for v, r in vs.items():
        rows = [row for row in r["rows"] if row["scored"] and any(k in row for k in ("hidden", "merge_ready", "fit"))]
        if not rows:
            continue
        lines += [f"### {v}", "", "| 사례 | Solved | api exit | 덮어쓴 경로 | ⓐ | ⓑ 리뷰 | ⓑ done-gate | + 줄 비 "
                  "| 범위 밖 | 새 파일 | 지운 테스트 | 주석 |", "|" + "---|" * 12]
        for row in rows:
            h, mr, ft = row.get("hidden") or {}, row.get("merge_ready") or {}, row.get("fit") or {}
            name = row_name(row)
            sv = solved_of(row)
            cell = "—" if not h else (_tf(sv) if sv is not None else
                                      ("검증 안 됨" if h["status"] == "ran" else "안 돎"))
            lines.append(f"| {name} | {cell} | {_num(h.get('api'))} | {h.get('overlaid', '—')} "
                         f"| {_tf(mr.get('checks_ok'))} | {_tf(mr.get('review_pass'))} | {_tf(mr.get('done_gate_approve'))} "
                         f"| {_num(ft.get('added_ratio'))} | {ft.get('outside', '—')} | {ft.get('new_files', '—')} "
                         f"| {ft.get('tests_removed', '—')} | {_num(ft.get('comments'))} |")
        lines.append("")
    return lines


# --- propose: drafts from the records ---------------------------------------------------------------------------------

DEFAULT_COUNT = 25
OUTCOMES = tuple(schemamod.load_schema(CASE_SCHEMA)["$defs"]["outcome"]["enum"])
NO_STRATUM = "-"
SHA = re.compile(r"\A[0-9a-f]{40}\Z")
TITLE = re.compile(r"\AIssue (\d+): ?(.*)\Z")
LABELS = re.compile(r"\A- labels: (.*)\Z")
SUMMARY_FILE = "PROPOSAL.md"
MAX_MUST_CHANGE = 200          # a larger change set (a codemod, generated files) is left for a person to name


def tags_of(f):
    """What the original went through, from measure.issue_facts."""
    t = []
    if sum(f["leader_reruns"].values()) or f["done_gate_answers"].get("rerun"):
        t.append("rerun")
    if any(codes.asks_person(s) for s in f["stops"]):       # 1.5.10 M: a stop that asked a person (the one rule)
        t.append("escalate")
    if f["human_answers"]:
        t.append("human-answer")
    if f["back_to"]:
        t.append("back-to")
    return t


def _human_answers(issue_dir):
    """The original's human answers in order (log.jsonl answer lines who=human)."""
    log, _ = measuremod._lines(os.path.join(issue_dir, "log.jsonl"))
    out = []
    for l in log:
        if not codes.is_human_answer(l):
            continue
        d = l.get("data") if isinstance(l.get("data"), dict) else {}
        if not isinstance(d.get("answer"), str):
            continue
        out.append({k: (v if isinstance(v, str) else None) for k, v in
                    (("step", l.get("step")), ("code", l.get("code")), ("answer", d["answer"]),
                     ("target", d.get("target")), ("reason", l.get("reason")), ("note", l.get("note")))})
    return out


def _stratum(f):
    return (f["repo"], f["template"] or NO_STRATUM, f["size"] or NO_STRATUM)


def _priority(f):
    """Within a stratum: what went through a rerun / escalation / human answer / back-to first (any of them — most
    runs went through several, so their number would favour the oldest engines), then the newer engine, then the
    newer Issue."""
    v = measuremod.version_key(f["version"]) or (0, 0, 0)
    return (0 if tags_of(f) else 1, tuple(-x for x in v), -f["issue"])


def select(facts, count=DEFAULT_COUNT, take=None):
    """`count` Issues stratified by repository × template × size: round by round one from each stratum (the
    repositories alternate, the larger strata first), the best of a stratum by _priority. `take(f)` false (no draft
    can be made of it): the stratum's next one in the same round."""
    strata = {}
    for f in facts:
        strata.setdefault(_stratum(f), []).append(f)
    for k in strata:
        strata[k].sort(key=_priority)
    by_repo = {}
    for k in sorted(strata, key=lambda k: (-len(strata[k]), k)):
        by_repo.setdefault(k[0], []).append(k)
    order, lists = [], [by_repo[r] for r in sorted(by_repo)]
    for i in range(max((len(x) for x in lists), default=0)):
        order += [x[i] for x in lists if i < len(x)]
    picked, pos = [], {k: 0 for k in order}
    while len(picked) < count and any(pos[k] < len(strata[k]) for k in order):
        for k in order:
            while len(picked) < count and pos[k] < len(strata[k]):
                f = strata[k][pos[k]]
                pos[k] += 1
                if take is None or take(f):
                    picked.append(f)
                    break
    return picked


def parse_snapshot(text):
    """(number, title, labels) of an engine issue.md (github.build_issue_md), or None."""
    lines = text.split("\n")
    m = TITLE.match(lines[0]) if lines else None
    if not m or not m.group(2).strip():
        return None
    labels = []
    for ln in lines[1:12]:
        lm = LABELS.match(ln)
        if lm:
            labels = [] if lm.group(1).strip() == "(none)" else [x.strip() for x in lm.group(1).split(",") if x.strip()]
            break
    return int(m.group(1)), m.group(2).strip(), labels


def _sessions(issue_dir):
    """[(started_at, rel, folder, facts, brief, result)] of every recorded attempt (runs/<step>/<n>, leader/<k>)."""
    out = []
    for rel, folder in replaymod._session_folders(issue_dir):
        fx = replaymod._read_json(os.path.join(folder, "facts.json"))
        fx = fx if isinstance(fx, dict) else {}
        out.append((fx.get("started_at") or "", rel, folder, fx, replaymod._read_json(os.path.join(folder, "brief.json")),
                    replaymod._read_json(os.path.join(folder, "result.json"))))
    return sorted(out, key=lambda s: (s[0], s[1]))


def _snapshot(sessions):
    for _, _, folder, *_ in sessions:
        path = os.path.join(folder, "in", "issue.md")
        if os.path.isfile(path) and not os.path.islink(path):
            try:
                return _read(path).decode("utf-8")
            except (OSError, UnicodeDecodeError):
                continue
    return None


def _last_by_step(sessions, pick):
    out = {}
    for s in sessions:
        step = (s[4] or {}).get("step") if isinstance(s[4], dict) else None
        if step and s[1].startswith("runs/") and pick(s):
            out[step] = s
    return out


def _accepted(fx):
    """False when the attempt's facts.json `outcome` says the engine did not act on the answer (a failure code —
    output-format, infra, session-limit — or a status other than done: a boundary stop); no outcome (an older
    engine): True."""
    o = fx.get("outcome") if isinstance(fx, dict) else None
    if not isinstance(o, dict):
        return True
    return not o.get("code") and o.get("status") in (None, codes.StepStatus.DONE.value)


def last_done_gate(sessions):
    """The last done-gate answer the engine acted on of `sessions` (_sessions): a leader result with ac_verdicts in
    a runs/ folder whose facts outcome is not a rejection (_accepted) → {answer, step, ac_verdicts: [{ac, status}]},
    else None."""
    dg = None
    for s in sessions:
        r = s[5]
        if s[1].startswith("runs/") and isinstance(r, dict) and isinstance(r.get("answer"), str) \
                and isinstance(r.get("ac_verdicts"), list) and _accepted(s[3]):
            dg = {"answer": r["answer"], "step": r.get("step"),
                  "ac_verdicts": [{"ac": v["ac"], "status": v.get("status")} for v in r["ac_verdicts"]
                                  if isinstance(v, dict) and isinstance(v.get("ac"), int) and isinstance(v.get("status"), str)]}
    return dg


def done_gate_reruns(sessions):
    """1.5.0 oe1: how many times the done-gate sent the work back — the accepted done-gate answers (last_done_gate's
    filter) that are `rerun` (an escalate or an approve ends the gate; v141/lean-ab-results.md §2 counts the reruns:
    rerun · rerun · escalate = 2)."""
    return sum(1 for s in sessions
               if s[1].startswith("runs/") and isinstance(s[5], dict) and isinstance(s[5].get("ac_verdicts"), list)
               and s[5].get("answer") == codes.LeaderAnswer.RERUN.value and _accepted(s[3]))


SPECS_PREFIX = "docs/specs/"


def outside_pr(case, changed_paths):
    """1.5.0 oe1 (OE-2): the changed paths outside what the case's merged PR had to change, for a case without hidden
    tests (fit.outside needs them) — changed − expected.must_change (paths / globs) − test paths (policy.paths: the
    engine's own test classification, as fit_of counts them) − docs/specs/. Deterministic, read only."""
    must = (case.get("expected") or {}).get("must_change") or ()
    return sorted(p for p in changed_paths
                  if not p.startswith(SPECS_PREFIX) and not any(path_matches(p, g) for g in must)
                  and not policypaths.classify(p).name_test)


def _draft(records, f, overrides, environ):
    """(case, snapshot text, None) or (None, None, why)."""
    owner, name = pathsmod.split_repo(f["repo"])
    idir = os.path.join(records, owner, name, f["folder"])
    state = replaymod._read_json(os.path.join(idir, "state.json")) or {}
    base = state.get("base_sha")
    if not (isinstance(base, str) and SHA.match(base)):
        return None, None, "no base_sha"
    sessions = _sessions(idir)
    snap = _snapshot(sessions)
    parsed = parse_snapshot(snap) if snap else None
    if parsed is None or parsed[0] != f["issue"]:
        return None, None, "no readable in/issue.md"
    _, title, labels = parsed
    checkout = overrides.get(f["repo"]) or ((state.get("git") or {}).get("main_checkout"))
    checkout = checkout if isinstance(checkout, str) and os.path.isdir(checkout) else None
    last_head = state.get("last_head") if isinstance(state.get("last_head"), str) and SHA.match(state["last_head"]) \
        else None
    reachable = None if checkout is None else (replaymod._reachable(checkout, base, environ)
                                               and (last_head is None or replaymod._reachable(checkout, last_head, environ)))
    # the branch's change set: the latest attempt's changed_files (merge_base..end_head), the Issue's docs left out
    spec = f"docs/specs/{f['issue']}/"
    changed = []
    for s in reversed(sessions):
        if isinstance(s[3].get("changed_files"), list):
            changed = sorted({c["path"] for c in s[3]["changed_files"] if isinstance(c, dict)
                              and isinstance(c.get("path"), str) and not c["path"].startswith(spec)})
            break
    too_many = len(changed) > MAX_MUST_CHANGE
    changed_n, changed = len(changed), ([] if too_many else changed)
    runs = _last_by_step(sessions, lambda s: isinstance(s[3].get("run"), dict))
    must_pass = [{"step": st, "cmd": ((s[4].get("run") or {}).get("cmd") if isinstance(s[4].get("run"), dict) else None)}
                 for st, s in sorted(runs.items())
                 if s[3]["run"].get("exit_code") == 0 and isinstance(s[4].get("run"), dict) and s[4]["run"].get("cmd")]
    dg = last_done_gate(sessions)
    # the writing roles' last outputs, reduced as replay compares them
    writers, ac_text = [], {}
    wsess = _last_by_step(sessions, lambda s: (replaymod.candidate(f["repo"], f["issue"], s[1], s[2], state) or {})
                          .get("kind") == replaymod.KIND_WRITER)
    for st, s in sorted(wsess.items()):
        for o in s[3].get("outputs") or ():
            if not (isinstance(o, dict) and isinstance(o.get("path"), str) and o.get("blob") and checkout):
                continue
            text = replaymod._blob_text(checkout, o["blob"], environ)
            if text is None:
                continue
            ids = replaymod._ac_ids(text, os.path.basename(o["path"]))         # 1.5.8 R3: test-cases.md too
            writers.append({"step": st, "path": o["path"], "ac_ids": ids,
                            "paths": [] if ids is not None else sorted(replaymod.path_refs(text))})
            for stage in ((codes.STAGE4, 2) if ids is not None and not ac_text else ()):
                try:                   # the stages replay._ac_ids tries
                    ac_text = acparse.parse_analysis(text, stage=stage)["ac_text"]
                    break
                except Exception:      # not of this stage's form: the next, else ids only
                    continue
    verdict = {v["ac"]: v["status"] for v in (dg or {}).get("ac_verdicts") or ()}
    ids = sorted(set(ac_text) | set(verdict))
    acs = [{"id": i, "text": ac_text.get(i), "verdict": verdict.get(i)} for i in ids]
    stop = state.get("stop") if isinstance(state.get("stop"), dict) else {}
    turns = sum(n for _, n in f["turns"]) if f["turns"] else None
    cid = f"{re.sub(r'[^a-z0-9_.-]', '-', name.lower())}-{f['issue']}"
    notes = [f"must_change left empty: the original changed {changed_n} paths (over {MAX_MUST_CHANGE}) — name the "
             "essential ones by hand" if too_many else
             f"must_change = the original's whole change set ({changed_n} paths, docs/specs/{f['issue']}/ left out) "
             "— keep the essential ones", "must_not_change empty — fill it",
             "the snapshot and the human answers' notes quote a private Issue — check they hold no secret before "
             "copying into cases/"]
    if not acs:
        notes.append("no AC found (no readable analysis, no done-gate verdicts)")
    if reachable is False:
        notes.append("base_sha or last_head not in the main checkout — the runner cannot check it out")
    case = {
        "format": FORMAT, "id": cid, "repo": f["repo"], "base_sha": base,
        "issue": {"number": f["issue"], "title": title, "labels": labels, "snapshot_file": cid + SNAPSHOT_SUFFIX,
                  "snapshot_sha256": sha256_text(snap)},
        "template": f["template"], "size": f["size"],
        "expected": {"outcome": f["outcome"], "stop_step": stop.get("step") if f["outcome"] != "done" else None,
                     "must_change": changed, "must_not_change": [], "must_pass": must_pass},
        "acs": acs,
        **({"done_gate": dg} if dg else {}),
        "writers": writers,
        "human_answers": _human_answers(idir),
        "tags": tags_of(f),
        "source": {"records": f"{f['repo']}/{f['folder']}", "plugin_version": f["version"],
                   "created_at": f["created_at"], "updated_at": f["updated_at"], "mode": f["mode"],
                   "last_head": last_head, "pr": (state.get("github") or {}).get("pr_number"), "reachable": reachable},
        # measure's cost split {total, role, leader, split} -> cost_usd, cost_role_usd, cost_leader_usd
        "baseline": {"cost_usd": f["cost"]["total"],
                     **{f"cost_{k}_usd": v for k, v in f["cost"].items() if k not in ("total", "split")}, "turns": turns,
                     "attempts": (state.get("totals") or {}).get("attempts"), "duration_s": f["attempt_duration_s"]},
        "review": {"status": "draft", "note": "; ".join(notes)},
    }
    try:
        return check_case(case, cid), snap, None
    except EvalsetError as e:
        return None, None, f"draft invalid: {e}"


def propose(records, repos=None, count=DEFAULT_COUNT, checkouts=None, environ=None):
    """{"cases": [(case, snapshot)], "eligible", "skipped": [{repo, issue, why}], "strata": {key: n}} — read only
    over the records and the main checkouts (git cat-file)."""
    scanned = measuremod.scan(records, repos=repos, table=measuremod.load_classes())
    eligible, skipped = [], []
    for repo, r in scanned.items():
        skipped += [{"repo": repo, "issue": n, "why": "running (lock)"} for n in r["running"]]
        for f in r["issues"]:
            if f["outcome"] not in OUTCOMES:
                skipped.append({"repo": repo, "issue": f["issue"], "why": f"not finished (outcome {f['outcome']})"})
            else:
                eligible.append(f)
    cases = []

    def take(f):
        case, snap, why = _draft(records, f, checkouts or {}, environ)
        if case is None:
            skipped.append({"repo": f["repo"], "issue": f["issue"], "why": why})
            return False
        cases.append((case, snap))
        return True

    select(eligible, count, take)
    strata = {}
    for f in eligible:
        k = " · ".join(_stratum(f))
        strata[k] = strata.get(k, 0) + 1
    return {"cases": cases, "eligible": len(eligible), "skipped": skipped, "strata": strata}


def proposal_markdown(p, records):
    rows = ["# 평가 세트 초안 — engine.py evalset propose", "",
            f"기록: `{records}` · 대상(끝난 이슈) {p['eligible']}건 · 초안 {len(p['cases'])}건 · review.status = draft", "",
            "| 사례 | 저장소 | 이슈 | 템플릿 | 규모 | 결말 | 겪은 일 | 바뀐 경로 | 통과할 run | AC | 엔진 | 비용 | base 도달 |",
            "|" + "---|" * 13]
    for c, _ in p["cases"]:
        rows.append(f"| {c['id']} | {c['repo']} | #{c['issue']['number']} | {c['template'] or NONE} | {c['size'] or NONE} "
                    f"| {c['expected']['outcome']}" + (f" ({c['expected']['stop_step']})" if c['expected']['stop_step'] else "")
                    + f" | {', '.join(c['tags']) or '—'} | {len(c['expected']['must_change'])} "
                    f"| {len(c['expected']['must_pass'])} | {len(c['acs'])} | {c['source']['plugin_version']} "
                    f"| {_usd(c['baseline']['cost_usd'])} | {_yn(c['source']['reachable'], '?').replace('통과', '예').replace('미달', '아니오')} |")
    rows += ["", "## 층 (저장소 · 템플릿 · 규모: 대상 수)", ""] + [f"- {k}: {n}" for k, n in sorted(p["strata"].items())]
    if p["skipped"]:
        rows += ["", "## 빠진 것", ""] + [f"- {s['repo']}#{s['issue']}: {s['why']}" for s in p["skipped"]]
    return "\n".join(rows) + "\n"


def _inside(path, root):
    p, r = os.path.realpath(path), os.path.realpath(root)
    return p == r or p.startswith(r.rstrip(os.sep) + os.sep)


def write_proposal(p, out_dir, records):
    """Write every draft (<id>.json + <id>.issue.md) and PROPOSAL.md into out_dir — never over a file, never under
    the records."""
    if _inside(out_dir, records):
        raise EvalsetError(f"refused: {out_dir} is under the records folder (propose reads the records only)")
    refuse_in_plugin_repository(out_dir, "the drafts folder")
    names = [SUMMARY_FILE] + [n for c, _ in p["cases"] for n in (c["id"] + CASE_SUFFIX, c["issue"]["snapshot_file"])]
    there = [n for n in names if os.path.lexists(os.path.join(out_dir, n))]
    if there:
        raise EvalsetError(f"refused: {out_dir} already has {', '.join(there[:3])}")
    os.makedirs(out_dir, exist_ok=True)
    for c, snap in p["cases"]:
        _write(os.path.join(out_dir, c["id"] + CASE_SUFFIX), json.dumps(c, ensure_ascii=False, indent=1) + "\n")
        _write(os.path.join(out_dir, c["issue"]["snapshot_file"]), snap)
    _write(os.path.join(out_dir, SUMMARY_FILE), proposal_markdown(p, records))


# --- 1.3.0 V3: propose --from-merged — hidden tests from the merged PRs -------------------------------------------------

CLOSING = re.compile(r"(?i)\b(?:close[sd]?|fix(?:e[sd])?|resolve[sd]?)\s*:?\s+#(\d+)\b")
DRAFTS_FILE = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "data", "evalset",
                           "drafts.json")
"""A person's PR's template by its title's first word (or a label) and its size by the production lines it changed —
data, not code (data/evalset/drafts.json)."""
SIZE_ORDER = {"small": 0, "medium": 1, "large": 2, None: 3}
MERGED_SUMMARY = "MERGED.md"
NO_RECORDS = ""


def merged_prs(git_dir, since=None, environ=None):
    """[{sha, parents, date, subject, pr, who, why, change_base}] of the first-parent PR commits of the default line
    (measure.who_of: engine / outside / unknown / bot), oldest first — read only. `change_base` = a squash commit's
    parent, a merge commit's merge-base with its first parent."""
    rp = measuremod._Repo(os.path.abspath(os.path.expanduser(git_dir)), environ)
    try:
        _, head = measuremod._resolve(rp, None)
        commits = measuremod._first_parent(rp, head)
        specs = measuremod._specs_touch(rp, head)
        ids, tips = measuremod.engine_branches(rp, head)
        out = []
        for c in reversed(commits):
            if since and c[2] < since or not c[1]:
                continue
            who, pr, why = measuremod.who_of(c, specs, ids, tips, rp)
            if pr is None:
                continue
            cb = c[1][0]
            if len(c[1]) >= 2:
                cb = measuremod._git_text(rp, "merge-base", c[1][0], c[1][1]).strip()
            out.append({"sha": c[0], "parents": c[1], "date": c[2], "subject": c[3], "pr": pr, "who": who, "why": why,
                        "change_base": cb})
    except measuremod.gitopsmod.GitError as e:
        raise EvalsetError(f"{git_dir}: {e}") from None
    return out


def _message(git_dir, sha, environ):
    p = replaymod._git(git_dir, "log", "-1", "--format=%B", sha, environ=environ, check=False)
    return p.stdout.decode("utf-8", "replace") if p.returncode == 0 else ""


def _commit_time(git_dir, sha, environ):
    p = replaymod._git(git_dir, "log", "-1", "--format=%cI", sha, environ=environ, check=False)
    return p.stdout.decode("utf-8", "replace").strip() or None if p.returncode == 0 else None


def closing_issues(git_dir, row, gh=None, environ=None):
    """The Issue numbers the PR closed: the commit message's closing words (`Closes #N` …), else GitHub's
    closingIssuesReferences of the PR (gh, read only) — never the PR's own number."""
    got = [int(n) for n in CLOSING.findall(_message(git_dir, row["sha"], environ))]
    if not got and gh is not None:
        try:
            raw = gh.call("pr", "view", str(row["pr"]), "--repo", gh.repo, "--json", "closingIssuesReferences")
            refs = (json.loads(raw) or {}).get("closingIssuesReferences") or []
            got = [r["number"] for r in refs if isinstance(r, dict) and isinstance(r.get("number"), int)]
        except (github.GhError, ValueError, OSError):
            got = []
    return sorted({n for n in got if n != row["pr"]})


def _utc(ts):
    """An ISO-8601 time as a comparable UTC 'YYYY-MM-DDTHH:MM:SSZ' (None when unreadable)."""
    import datetime
    if not isinstance(ts, str) or not ts:
        return None
    try:
        t = datetime.datetime.fromisoformat(ts.replace("Z", "+00:00"))
    except ValueError:
        return None
    if t.tzinfo is None:
        t = t.replace(tzinfo=datetime.timezone.utc)
    return t.astimezone(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def snapshot_before(gh, number, cut):
    """issue.md of Issue `number` as the engine would have read it before `cut` (the PR base's commit time): the
    comments written before it only, the state OPEN (it was open then). The body is today's (GitHub keeps no
    history of it) — a note says so."""
    issue = github.read_issue(gh, number)
    cut = _utc(cut)
    issue["comments"] = [c for c in issue.get("comments") or ()
                         if cut is None or (_utc(c.get("createdAt")) or "") < cut]
    issue["state"] = "OPEN"
    return github.build_issue_md(gh, issue, []), issue


def _drafts_rules():
    with open(DRAFTS_FILE, encoding="utf-8") as f:
        return json.load(f)


def template_of(subject, labels=()):
    rules = _drafts_rules()
    head = re.split(r"[(:!\s]", subject.strip().lower(), maxsplit=1)[0]
    for word, template in rules["title_templates"]:
        if head == word or any(word == l.lower() for l in labels):
            return template
    return rules["default_template"]


def size_of(git_dir, base, merged, ignore, environ):
    p = replaymod._git(git_dir, "diff", "--numstat", "--no-renames", "-z", base, merged, environ=environ, check=False)
    total = 0
    for rec in p.stdout.decode("utf-8", "surrogateescape").split("\0"):
        parts = rec.split("\t")
        if len(parts) == 3 and parts[0].isdigit() and parts[2] not in ignore:
            total += int(parts[0]) + int(parts[1])
    rules = _drafts_rules()
    for limit, name in rules["size_lines"]:
        if total < limit:
            return name, total
    return rules["size_above"], total


def _human_touched_of(case, records, git_dir, tests, environ):
    """The tests changed on the engine PR's branch after the PR was created (its first head .. the last head):
    measure.engine_prs of the original's records — the commits a person asked for land there."""
    rel = (case.get("source") or {}).get("records") or ""
    parts = rel.split("/")
    if len(parts) != 3 or not all(parts) or ".." in parts or not records:
        return []
    d = os.path.join(records, *parts)
    state = replaymod._read_json(os.path.join(d, "state.json")) or {}
    log, _ = measuremod._lines(os.path.join(d, "log.jsonl"))
    pr = (case.get("source") or {}).get("pr")
    first = next((p["creation_head"] for p in measuremod.engine_prs(log, state) if p["number"] == pr), None)
    last = (case.get("source") or {}).get("last_head")
    if not (first and last and replaymod._reachable(git_dir, first, environ) and replaymod._reachable(git_dir, last, environ)):
        return []
    changed = {p for _, p in evalhidden.pr_changes(git_dir, first, last, environ)}
    return sorted(t for t in tests if t in changed)


def attach_hidden(cases, repo, git_dir, prs, records=None, environ=None):
    """[(case copy with `hidden`, notes)] and [{case, why}] skipped — every case of `repo` whose source PR is merged
    on the line (`prs`, merged_prs). The copy is a draft again (a person checks the block)."""
    by_pr = {r["pr"]: r for r in prs}
    out, skipped = [], []
    for cid in sorted(cases):
        case = cases[cid]
        if case["repo"].lower() != repo.lower() or case.get("hidden"):
            continue
        pr = (case.get("source") or {}).get("pr")
        row = by_pr.get(pr)
        if row is None:
            skipped.append({"case": cid, "why": f"PR {pr} not merged on the line" if pr else "no PR"})
            continue
        first, notes = evalhidden.hidden_block(git_dir, case["base_sha"], row["sha"], pr=pr, environ=environ,
                                               change_base=row["change_base"])
        if first is None:
            skipped.append({"case": cid, "why": "; ".join(notes)})
            continue
        touched = _human_touched_of(case, records, git_dir, [f["path"] for f in first["files"]], environ)
        block, notes = evalhidden.hidden_block(git_dir, case["base_sha"], row["sha"], pr=pr, environ=environ,
                                               change_base=row["change_base"], human_touched=touched)
        c = json.loads(json.dumps(case))
        c["hidden"] = block
        was = (case.get("review") or {}).get("note")
        c["review"] = {"status": "draft", "note": "; ".join(
            ["hidden added from the merged PR — check the files, kind, cmd and cwd, then run `evalset hidden verify`"]
            + notes + ([was] if was else []))}
        out.append((check_case(c, cid), notes))
    return out, skipped


def _merged_draft(repo, git_dir, row, gh, environ, taken):
    """(case, snapshot, None) or (None, None, why) of one person's merged PR."""
    block, notes = evalhidden.hidden_block(git_dir, row["change_base"], row["sha"], pr=row["pr"], environ=environ)
    if block is None:
        return None, None, "; ".join(notes)
    issues = closing_issues(git_dir, row, gh, environ)
    if not issues:
        return None, None, "no Issue closed by the PR (the PR text alone would give the answer away)"
    n = issues[0]
    _, name = pathsmod.split_repo(repo)
    cid = f"{re.sub(r'[^a-z0-9_.-]', '-', name.lower())}-{n}"
    if cid in taken:
        return None, None, f"a case of Issue #{n} exists ({cid})"
    for f in block["files"]:
        f["human_touched"] = True                      # a person's PR: every test is a person's
    if gh is None:
        return None, None, "the Issue needs GitHub (--no-github)"
    cut = _commit_time(git_dir, row["change_base"], environ)
    try:
        snap, issue = snapshot_before(gh, n, cut)
    except (github.GhError, ValueError, OSError) as e:
        return None, None, f"Issue #{n} not read: {str(e)[:200]}"
    tests = {f["path"] for f in block["files"]}
    side = tests | set(block["support"])
    changed = sorted(p for s, p in evalhidden.pr_changes(git_dir, row["change_base"], row["sha"], environ)
                     if s in ("A", "M", "T") and p not in side)
    size, lines = size_of(git_dir, row["change_base"], row["sha"], side, environ)
    too_many = len(changed) > MAX_MUST_CHANGE
    notes = [f"a person's PR #{row['pr']} ({row['why']}): the engine never ran it — must_pass, acs and "
             "must_not_change are empty: fill them",
             f"the snapshot is Issue #{n} with the comments before {cut or '?'} (the PR base); its body is today's",
             f"size {size} ({lines} production lines changed)",
             "the snapshot quotes a private Issue — check it holds no secret before copying into cases/"] + notes
    if too_many:
        notes.append(f"must_change left empty: the PR changed {len(changed)} paths (over {MAX_MUST_CHANGE})")
    case = {
        "format": FORMAT, "id": cid, "repo": repo, "base_sha": row["change_base"],
        "issue": {"number": n, "title": issue.get("title") or f"Issue {n}", "labels": list(issue.get("labels") or ()),
                  "snapshot_file": cid + SNAPSHOT_SUFFIX, "snapshot_sha256": sha256_text(snap)},
        "template": template_of(row["subject"], issue.get("labels") or ()), "size": size,
        "expected": {"outcome": "done", "stop_step": None, "must_change": [] if too_many else changed,
                     "must_not_change": [], "must_pass": []},
        "acs": [], "writers": [], "human_answers": [], "tags": [],
        "source": {"records": NO_RECORDS, "plugin_version": None, "created_at": row["date"], "updated_at": row["date"],
                   "mode": None, "last_head": None, "pr": row["pr"], "reachable": True},
        "baseline": {"cost_usd": None, "turns": None, "attempts": None, "duration_s": None},
        "hidden": block,
        "review": {"status": "draft", "note": "; ".join(notes)},
    }
    try:
        return check_case(case, cid), snap, None
    except EvalsetError as e:
        return None, None, f"draft invalid: {e}"


def _merged_order(drafts):
    """small first, the templates in turn (feature, bug, refactor, safety-net, …), the newer PR first in each."""
    by = {}
    for c, s in drafts:
        by.setdefault(c["template"], []).append((c, s))
    for k in by:
        by[k].sort(key=lambda x: x[0]["source"]["created_at"] or "", reverse=True)
        by[k].sort(key=lambda x: SIZE_ORDER.get(x[0]["size"], 3))
    first = ("feature", "bug", "refactor", "safety-net")
    keys = [k for k in first if k in by] + sorted(k for k in by if k not in first)
    out = []
    while any(by[k] for k in keys):
        for k in keys:
            if by[k]:
                out.append(by[k].pop(0))
    return out


def propose_merged(repo, git_dir, cases=None, since=None, count=DEFAULT_COUNT, gh=None, records=None, environ=None):
    """1.3.0 V3: {"attached": [(case, notes)], "drafts": [(case, snapshot)], "skipped", "skipped_cases", "line"} — read
    only over the checkout `git_dir` (and GitHub when `gh`): the existing cases of `repo` get a `hidden` draft from
    their merged engine PR (attach_hidden), and up to `count` persons' merged PRs that closed an Issue and changed a
    test become new drafts (_merged_draft), small first, the templates in turn."""
    if since is not None and not measuremod.DATE.match(since):
        raise EvalsetError(f"bad --since date {since!r} (YYYY-MM-DD)")
    prs = merged_prs(git_dir, since=None, environ=environ)
    attached, skipped_cases = attach_hidden(cases or {}, repo, git_dir, prs, records, environ)
    taken = set(cases or {})
    line = {"prs": 0, "outside": 0, "with_tests": 0}
    drafts, skipped = [], []
    for row in prs:
        if since and row["date"] < since:
            continue
        line["prs"] += 1
        if row["who"] != measuremod.OUTSIDE:
            continue
        line["outside"] += 1
        case, snap, why = _merged_draft(repo, git_dir, row, gh, environ, taken)
        if case is None:
            if not why.startswith(("the merged PR changed no test file", "no blob")):
                line["with_tests"] += 1
            skipped.append({"pr": row["pr"], "sha": row["sha"][:12], "why": why})
            continue
        line["with_tests"] += 1
        taken.add(case["id"])
        drafts.append((case, snap))
    return {"attached": attached, "drafts": _merged_order(drafts)[:count], "skipped": skipped,
            "skipped_cases": skipped_cases, "line": line, "repo": repo, "since": since}


def merged_markdown(p):
    rows = [f"# 평가 세트 초안 (머지된 PR 의 숨긴 테스트) — engine.py evalset propose --from-merged", "",
            f"{p['repo']} · 기간 {p['since'] or '처음'} ~ · first-parent PR {p['line']['prs']} · 사람 PR "
            f"{p['line']['outside']} · 그중 테스트 변경 {p['line']['with_tests']} · 새 초안 {len(p['drafts'])} · "
            f"기존 사례에 붙인 hidden {len(p['attached'])} · review.status = draft", "",
            "| 사례 | 이슈 | PR | 템플릿 | 규모 | 테스트 (behavior / api) | 명령 | 사람 손 |", "|---|---|---|---|---|---|---|---|"]
    for c in [x for x, _ in p["attached"]] + [x for x, _ in p["drafts"]]:
        h = c["hidden"]
        b = sum(1 for f in h["files"] if f["kind"] == evalhidden.BEHAVIOR)
        rows.append(f"| {c['id']} | #{c['issue']['number']} | #{h['pr']} | {c['template'] or NONE} | {c['size'] or NONE} "
                    f"| {len(h['files'])} ({b} / {len(h['files']) - b}) | `{h['cmd']}`"
                    + (f" (cwd {h['cwd']})" if h["cwd"] else "") + " | "
                    + str(sum(1 for f in h["files"] if f.get("human_touched"))) + " |")
    if p["skipped_cases"]:
        rows += ["", "## hidden 을 못 붙인 사례", ""] + [f"- {s['case']}: {s['why']}" for s in p["skipped_cases"]]
    if p["skipped"]:
        rows += ["", "## 빠진 사람 PR", ""] + [f"- #{s['pr']} ({s['sha']}): {s['why']}" for s in p["skipped"]]
    return "\n".join(rows) + "\n"


def write_merged(p, out_dir, cases_dir=None):
    """Every attached case (<id>.json + its snapshot copied from `cases_dir`) and new draft (<id>.json + <id>.issue.md)
    and MERGED.md into out_dir — never over a file."""
    refuse_in_plugin_repository(out_dir, "the drafts folder")
    names = [MERGED_SUMMARY] + [n for c, _ in p["attached"] + p["drafts"]
                                for n in (c["id"] + CASE_SUFFIX, c["issue"]["snapshot_file"])]
    there = [n for n in names if os.path.lexists(os.path.join(out_dir, n))]
    if there:
        raise EvalsetError(f"refused: {out_dir} already has {', '.join(there[:3])}")
    os.makedirs(out_dir, exist_ok=True)
    for c, _ in p["attached"]:
        _write(os.path.join(out_dir, c["id"] + CASE_SUFFIX), json.dumps(c, ensure_ascii=False, indent=1) + "\n")
        _write(os.path.join(out_dir, c["issue"]["snapshot_file"]),
               _read(os.path.join(cases_dir, c["issue"]["snapshot_file"])).decode("utf-8"))
    for c, snap in p["drafts"]:
        _write(os.path.join(out_dir, c["id"] + CASE_SUFFIX), json.dumps(c, ensure_ascii=False, indent=1) + "\n")
        _write(os.path.join(out_dir, c["issue"]["snapshot_file"]), snap)
    _write(os.path.join(out_dir, MERGED_SUMMARY), merged_markdown(p))


# --- the command -------------------------------------------------------------------------------------------------------

def _write(path, text):
    with open(path, "w", encoding="utf-8") as f:
        f.write(text)


def _checkouts(values):
    out = {}
    for v in values or ():
        repo, sep, path = v.partition("=")
        if not sep or "/" not in repo or not path:
            raise EvalsetError(f"--checkout {v!r}: want O/N=PATH")
        out[repo] = os.path.abspath(os.path.expanduser(path))
    return out


def _run_merged(args, environ, out, make_gh=None):
    """engine.py evalset propose --from-merged --git DIR --repo O/N --out DIR (1.3.0 V3)."""
    if not args.git or not args.repo or len(args.repo) != 1:
        raise EvalsetError("propose --from-merged reads one repository: give --git DIR and its --repo O/N")
    if args.checkout:
        raise EvalsetError("--checkout belongs to `evalset propose` (the records); --from-merged reads --git")
    repo, git_dir = args.repo[0], os.path.abspath(os.path.expanduser(args.git))
    cases_dir = _cases_arg(args.cases, environ)
    cases = load_cases(cases_dir) if (args.cases or os.path.isdir(cases_dir)) else {}
    records = os.path.abspath(os.path.expanduser(args.records)) if args.records else measuremod.default_records(environ)
    gh = None if args.no_github else (make_gh or (lambda r: github.Gh(r, env=environ)))(repo)
    p = propose_merged(repo, git_dir, cases, since=args.since, count=args.count, gh=gh, records=records,
                       environ=environ)
    write_merged(p, os.path.abspath(os.path.expanduser(args.out)), cases_dir)
    out.write(f"{len(p['drafts'])} draft(s) of {p['line']['outside']} persons' merged PR(s), hidden added to "
              f"{len(p['attached'])} case(s) -> {args.out}; skipped {len(p['skipped'])} PR(s), "
              f"{len(p['skipped_cases'])} case(s)\n")
    return 0


def run_cli(args, environ, out, make_gh=None):
    """engine.py evalset check | score | propose: exit 0 (cli maps EvalsetError to refused)."""
    if args.action == "propose" and args.from_merged:
        return _run_merged(args, environ, out, make_gh)
    if args.action == "propose":
        if args.git or args.since or args.no_github:
            raise EvalsetError("--git / --since / --no-github belong to `evalset propose --from-merged`")
        records = os.path.abspath(os.path.expanduser(args.records)) if args.records \
            else measuremod.default_records(environ)
        p = propose(records, repos=args.repo, count=args.count, checkouts=_checkouts(args.checkout), environ=environ)
        write_proposal(p, os.path.abspath(os.path.expanduser(args.out)), records)
        by = {}
        for c, _ in p["cases"]:
            by[c["repo"]] = by.get(c["repo"], 0) + 1
        out.write(f"{len(p['cases'])} draft(s) of {p['eligible']} finished Issue(s) -> {args.out} "
                  f"({', '.join(f'{r} {n}' for r, n in sorted(by.items()))}); skipped {len(p['skipped'])}\n")
        return 0
    if args.action == "check":
        cases = load_cases(_cases_arg(args.dir, environ))
        drafts = sorted(c["id"] for c in cases.values() if c["review"]["status"] != "reviewed")
        out.write(f"{len(cases)} case(s) valid" + (f"; draft (not reviewed): {', '.join(drafts)}" if drafts else "")
                  + "\n")
        return 0
    if args.action == "freeze":                                         # 1.3.0 V10
        folder = _cases_arg(args.cases, environ)
        obj = freeze(folder, load_cases(folder), args.reason, environ)
        out.write(f"frozen: {len(obj['cases'])} case(s) of {folder} and {', '.join(RULE_FILES)} -> "
                  f"{freeze_path(environ)}\n")
        return 0
    if args.action == "score":
        folder = _cases_arg(args.cases, environ)
        cases = load_cases(folder)
        rep = score(cases, load_results(args.result), control=args.control,
                    eval_changed=frozen_changes(folder, cases, environ), by=args.by)
        md = to_markdown(rep)
        if args.json:
            _write(args.json, json.dumps(rep, ensure_ascii=False, indent=1) + "\n")
        if args.md:
            _write(args.md, md)
        if not args.md and not args.json:
            out.write(md)
        else:
            for v, r in rep["versions"].items():
                out.write(f"{v}: pass {_frac(r['aggregate']['pass'])}, scored {r['aggregate']['scored']}/"
                          f"{r['aggregate']['results']}\n")
        return 0
    raise EvalsetError(f"unknown action {args.action}")


def add_parsers(sub, repo_type, parser_class):
    """engine.py evalset check | score (cli registers; the parsing stays here with the command)."""
    ep = sub.add_parser("evalset", help="1.2.0 M10: the evaluation set — check cases, score runner results"
                        ).add_subparsers(dest="action", required=True, parser_class=parser_class)
    x = ep.add_parser("check", allow_abbrev=False, help="every case file of DIR valid")
    x.add_argument("dir", metavar="DIR", nargs="?", help="the cases folder (default: <engine home>/evalset/cases)")
    x = ep.add_parser("propose", allow_abbrev=False,
                      help="drafts from the records: finished Issues stratified by repository × template × size")
    x.add_argument("--records", metavar="DIR", help="the records folder (default: <engine home>/records)")
    x.add_argument("--repo", action="append", type=repo_type, help="owner/name (one each; default: every repository)")
    x.add_argument("--count", type=int, default=DEFAULT_COUNT)
    x.add_argument("--checkout", action="append", metavar="O/N=PATH",
                   help="main checkout of a repository (default: state.json git.main_checkout) — read with git cat-file")
    x.add_argument("--out", required=True, metavar="DIR", help="where the drafts go (never over a file)")
    x.add_argument("--from-merged", action="store_true",
                   help="1.3.0 V3: hidden tests from the merged PRs of --git: a `hidden` draft for every case of --repo "
                        "whose PR is merged, and drafts of persons' merged PRs that closed an Issue and changed a test")
    x.add_argument("--git", metavar="DIR", help="--from-merged: the repository's checkout (read only)")
    x.add_argument("--cases", metavar="DIR", help="--from-merged: the cases to add `hidden` to (default: <engine "
                                                  "home>/evalset/cases when it is there)")
    x.add_argument("--since", metavar="YYYY-MM-DD", help="--from-merged: persons' PRs merged on or after this day")
    x.add_argument("--no-github", action="store_true",
                   help="--from-merged: read nothing from GitHub (a person's PR then gives no draft: its Issue is "
                        "read from GitHub)")
    x = ep.add_parser("freeze", allow_abbrev=False,
                      help="1.3.0 V10: fix the set — every case, snapshot, hidden blob and command and the deviation / "
                           "scoring data by sha256 into <engine home>/evalset/freeze.json (a person, with a reason)")
    x.add_argument("--cases", metavar="DIR", help="the cases folder (default: <engine home>/evalset/cases)")
    x.add_argument("--reason", required=True, metavar="TEXT", help="why the set is fixed as it is now (one line)")
    x = ep.add_parser("score", allow_abbrev=False, help="runner results against the cases, per engine version")
    x.add_argument("--cases", metavar="DIR", help="the cases folder (default: <engine home>/evalset/cases)")
    x.add_argument("result", nargs="+", metavar="RESULT", help="a result file, or a folder of them")
    x.add_argument("--control", metavar="VERSION",
                   help="the engine version whose results are the control of the writing roles (M4); 1.5.0: a run id, "
                        "or `VERSION (RUN)`, when a version has several runs")
    x.add_argument("--by", choices=(BY_RUN, BY_VERSION), default=BY_RUN,
                   help="1.5.0 oe4: one table row per (engine version, run) — the default — or per engine version "
                        "(1.2.0: two runs of one version mixed)")
    x.add_argument("--md", metavar="OUT")
    x.add_argument("--json", metavar="OUT")
    return ep
