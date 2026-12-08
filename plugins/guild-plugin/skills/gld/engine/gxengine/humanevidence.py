"""1.3.0 E2: human evidence — a reproduction a person runs outside the sandbox with the engine's helper.

A browser reproduction cannot run inside srt on macOS (E1 M1), and the engine never runs a role's code outside the
sandbox itself (E1 §6, F11). With features.human-evidence, a reproduction whose files are all inside an
`outside_checks[].collects` stops for a REQUEST (state.human_evidence): a person runs `engine.py evidence run` in a
terminal (never through the Claude conversation — the helper refuses without a TTY), which runs the engine's tree and
command outside the sandbox and leaves an ENVELOPE (schemas/human-evidence) with the run logs. `resume --evidence`
checks the envelope (verify, V1-V8 of the design) and the engine judges the logs with its own table
(runner.judge_targeted, V9) — the person runs, never judges.

What this module owns:
  * the request (new_request) and its id / nonce;
  * the key (key — <engine home>/records/.keys/human-evidence.key, 0600, made at first use; inside the records, which
    every role session's boundary read-denies, so no role can read it — the design's `keys/` outside them could be);
  * the envelope's MAC (canonical, mac_of), its tree (overlay_tree — the recorded base with the files, built from git
    objects; the helper checks it against the engine's own overlay worktree), the run plan the helper follows and
    verify replays (next_run), and verify itself;
  * the verdict of the verified runs (judge) — the engine's evidence table, in _evidence_run's order.

What it does not stop: a person who reads the key and forges an envelope on purpose (people are inside the trust
boundary — they merge too); the pull request names the evidence `source: human` so a reviewer knows.
"""

import calendar
import hashlib
import hmac
import json
import os
import re
import secrets
import time

from . import codes, fsafe, gitops, incidents, runner, schema, store

FORMAT = 1
SWITCH = "human-evidence"
"""features.human-evidence (off by default; needs evidence-facts)."""
KIND = "gld-human-evidence"
SCHEMA = "human-evidence"
DIR = "human-evidence"
"""<records>/<o>/<r>/<N>/human-evidence/<request>/ — the helper's envelope and logs."""
ENVELOPE = "envelope.json"
KEYS_DIR = ".keys"
KEY_FILE = "human-evidence.key"
KEY_BYTES = 32
NONCE_BYTES = 16
LOG_MAX_BYTES = 8 * 1024 * 1024
ENVELOPE_MAX_BYTES = 256 * 1024
EXPECT_RED, EXPECT_GREEN = runner.EXPECT_RED, runner.EXPECT_GREEN
RUN_1, RUN_2, BASE_1, BASE_2 = "run-1", "run-2", "base-1", "base-2"
TEST, SETUP = runner.TEST_COMMAND, runner.SETUP_COMMAND
_REQUEST_ID = re.compile(r"\Ahe-[1-9][0-9]*-[a-z][a-z0-9]*(-[a-z0-9]+)*-[1-9][0-9]*\Z")
_TS = re.compile(r"\A[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z\Z")


class Refused(Exception):
    """The envelope is not the engine helper's run of the waiting request (V1-V8) — the state stays as it is."""


# --- the request ----------------------------------------------------------------------------------------------------

def request_id(issue, step_id, attempt):
    """he-<issue>-<step>-<attempt of the stop>."""
    rid = f"he-{int(issue)}-{step_id}-{int(attempt)}"
    if not _REQUEST_ID.match(rid):
        raise ValueError(f"bad request id {rid!r}")
    return rid


def new_request(*, issue, step_id, attempt, expect, base_sha, head_sha, files, setup, spec, check, timeout_s,
                base_command=None, base_files=(), now=None, nonce=None):
    """state.human_evidence — what a person runs and what the envelope must match.

    files        red: the overlay files [{path, blob, base_blob, mode}] (runner's ev.overlay.files + the head mode);
                 green: the run files at head [{path, blob}]
    spec         runner.e2e_targeted's spec of the outside check (its `command` is what the helper runs)
    check        the outside check's name (outside_checks[].name)
    base_command red: the targeted command of the files that exist on the recorded base (None = every file is new,
                 no base run — B4)"""
    if expect not in (EXPECT_RED, EXPECT_GREEN):
        raise ValueError(f"bad expect {expect!r}")
    return {"request": request_id(issue, step_id, attempt), "nonce": nonce or secrets.token_hex(NONCE_BYTES),
            "step": step_id, "attempt": int(attempt), "expect": expect, "base_sha": base_sha, "head_sha": head_sha,
            "files": [dict(f) for f in files], "setup": setup, "command": spec["command"],
            "spec": dict(spec), "check": check, "timeout_s": int(timeout_s),
            "base_command": base_command if expect == EXPECT_RED else None,
            "base_files": sorted(base_files) if expect == EXPECT_RED else [],
            "requested_at": store.now_ts(now)}


def request_dir(paths, rid):
    if not _REQUEST_ID.match(str(rid)):
        raise Refused(f"bad request id {rid!r}")
    return os.path.join(paths.issue_dir, DIR, rid)


def envelope_path(paths, rid):
    return os.path.join(request_dir(paths, rid), ENVELOPE)


def helper_line(engine_py, repo, issue):
    """The one line `/gld status` prints: what a person runs in a terminal (never in the Claude conversation)."""
    return f"python3 -I {engine_py} evidence run --repo {repo} --issue {issue}"


# --- the key and the MAC ----------------------------------------------------------------------------------------------

def key_path(engine_home):
    return os.path.join(engine_home, "records", KEYS_DIR, KEY_FILE)


def key(engine_home, create=False):
    """The MAC key (bytes). `create`: made (0600) when it is not there yet — the helper does; verify never makes one
    (no key = no envelope of this engine home). Read without following a link (fsafe)."""
    path = key_path(engine_home)
    root = os.path.join(engine_home, "records")
    try:
        data = fsafe.read_bytes(path, root=root, max_bytes=1024)
    except FileNotFoundError:
        if not create:
            raise Refused("there is no human-evidence key in this engine home — no helper ran here") from None
        fsafe.make_dirs(os.path.dirname(path), root=root)
        fsafe.write_bytes(path, secrets.token_hex(KEY_BYTES).encode("ascii") + b"\n", root=root, mode=0o600)
        data = fsafe.read_bytes(path, root=root, max_bytes=1024)
    k = data.strip()
    if len(k) < 2 * KEY_BYTES:
        raise Refused("the human-evidence key is not one this engine made")
    return k


def seal(k, envelope):
    """The envelope with its `mac` (the helper's last step)."""
    out = {k2: v for k2, v in envelope.items() if k2 != "mac"}
    out["mac"] = mac_of(k, out)
    return out


def canonical(envelope):
    """The bytes the MAC covers: every field but `mac`, as sorted compact JSON."""
    body = {k: v for k, v in envelope.items() if k != "mac"}
    return json.dumps(body, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")


def mac_of(k, envelope):
    return hmac.new(k, canonical(envelope), hashlib.sha256).hexdigest()


# --- trees ------------------------------------------------------------------------------------------------------------

def _ls_tree(ctx, tree):
    """{name: (mode, type, sha)} of one tree object (not recursive)."""
    out = {}
    for e in gitops.git(ctx, "ls-tree", "-z", tree).split("\0"):
        if not e:
            continue
        meta, _, name = e.partition("\t")
        mode, typ, sha = meta.split()
        out[name] = (mode, typ, sha)
    return out


def _mktree(ctx, entries):
    text = "".join(f"{mode} {typ} {sha}\t{name}\0" for name, (mode, typ, sha) in sorted(entries.items()))
    return gitops.git(ctx, "mktree", "-z", input=text).strip()


def _rebuild(ctx, tree, changes):
    """`tree` (a tree id or None) with `changes` {relative path: (mode, blob) or None} → a tree id, None when empty."""
    entries = _ls_tree(ctx, tree) if tree else {}
    here, below = {}, {}
    for path, value in changes.items():
        head, sep, rest = path.partition("/")
        if sep:
            below.setdefault(head, {})[rest] = value
        else:
            here[head] = value
    for name, value in here.items():
        if value is None:
            entries.pop(name, None)
        else:
            entries[name] = (value[0], "blob", value[1])
    for name, sub in below.items():
        old = entries.get(name)
        child = _rebuild(ctx, old[2] if old and old[1] == "tree" else None, sub)
        if child is None:
            entries.pop(name, None)
        else:
            entries[name] = ("040000", "tree", child)
    return _mktree(ctx, entries) if entries else None


def overlay_tree(ctx, base_sha, files):
    """The tree id of the recorded base with the overlay files (runner's ev.overlay.files with `mode`): a file with a
    blob put in with its mode, a file without one removed — what runner._overlay_apply's write-tree gives, made from
    git objects alone (no worktree). The helper checks its worktree against it; verify recomputes it (V5)."""
    changes = {}
    for f in files:
        if f.get("blob"):
            changes[f["path"]] = (f.get("mode") or "100644", f["blob"])
        elif f.get("base_blob"):
            changes[f["path"]] = None
    root = gitops.git(ctx, "rev-parse", f"{base_sha}^{{tree}}").strip()
    return _rebuild(ctx, root, changes) or _mktree(ctx, {})


def head_tree(ctx, sha):
    return gitops.git(ctx, "rev-parse", f"{sha}^{{tree}}").strip()


def expected_tree(ctx, request):
    """V5: red = overlay_tree of the recorded base and the files, green = the head's tree."""
    if request["expect"] == EXPECT_RED:
        return overlay_tree(ctx, request["base_sha"], request["files"])
    return head_tree(ctx, request["head_sha"])


# --- the run plan (the helper follows it, verify replays it) ---------------------------------------------------------

def _again_red(name, r, spec):
    """runner._overlay_runs' AGAIN_RED: a `test` run that was red (not timed out, not collected-nothing, environment
    started) is run once more on the same tree."""
    return name == TEST and not r.green and not r.timed_out and not runner._not_collected(r, spec) \
        and runner._env_failed(r, spec) is None


def next_run(request, done):
    """The next run of the request after `done` [(entry {name, ran, tree_clean}, RunResult)], or None — the engine's
    rules (repro-red: twice on the same clean tree while red, then the recorded base twice while red when files exist
    there; the repro check: once)."""
    names = [e["name"] for e, _ in done]
    if not names:
        return RUN_1
    if request["expect"] == EXPECT_GREEN:
        return None
    spec = request.get("spec")
    by = {e["name"]: (e, r) for e, r in done}
    if names == [RUN_1]:
        e, r = by[RUN_1]
        if _again_red(e["ran"], r, spec) and e["tree_clean"]:
            return RUN_2
    overlay = [(by[n][0]["ran"], by[n][1]) for n in (RUN_1, RUN_2) if n in by]
    if BASE_1 not in by:
        clean = all(by[n][0]["tree_clean"] for n in (RUN_1, RUN_2) if n in by)
        red = runner.judge_targeted(overlay, spec, list(spec.get("files") or ()), EXPECT_RED)["red"]
        return BASE_1 if red and clean and request.get("base_command") else None
    if BASE_2 not in by:
        e, r = by[BASE_1]
        return BASE_2 if not r.green and e["tree_clean"] else None
    return None


def run_command(request, name):
    """The command text of a run: the request's command on the overlay / head tree, its base command on the base."""
    return request["base_command"] if name in (BASE_1, BASE_2) else request["command"]


# --- verify (V1-V8) ---------------------------------------------------------------------------------------------------

def _ts(value):
    return calendar.timegm(time.strptime(value, "%Y-%m-%dT%H:%M:%SZ"))


def _read_log(folder, root, entry):
    path = os.path.join(folder, entry["log"])
    try:
        data = fsafe.read_bytes(path, root=root, max_bytes=LOG_MAX_BYTES)
    except FileNotFoundError:
        raise Refused(f"{entry['log']}: the log is not there") from None
    except fsafe.UnsafePath as e:
        raise Refused(f"{entry['log']}: {e.why}") from None
    if hashlib.sha256(data).hexdigest() != entry["log_sha256"]:
        raise Refused(f"{entry['log']}: its sha256 is not the envelope's — the log was changed")
    return path


def read_envelope(paths, given, request):
    """V1: the envelope at `given` — it must be the waiting request's file in the Issue's records (the helper writes
    it there; a path elsewhere is refused) — read without following a link, at most ENVELOPE_MAX_BYTES, valid JSON of
    schemas/human-evidence. → (envelope, its folder, its sha256)."""
    want = envelope_path(paths, request["request"])
    if not isinstance(given, str) or not given:
        raise Refused("no envelope path")
    if os.path.realpath(os.path.abspath(given)) != os.path.realpath(want):
        raise Refused(f"the envelope is read only from the Issue's records: {want}")
    try:
        raw = fsafe.read_bytes(want, root=paths.issue_dir, max_bytes=ENVELOPE_MAX_BYTES)
    except FileNotFoundError:
        raise Refused(f"no envelope at {want} — run the helper first") from None
    except fsafe.UnsafePath as e:
        raise Refused(f"the envelope: {e.why}") from None
    try:
        env = json.loads(raw.decode("utf-8"))
        schema.validate(env, SCHEMA)
    except (ValueError, UnicodeDecodeError) as e:
        raise Refused(f"the envelope is not valid JSON: {e}") from None
    except schema.ValidationError as e:
        raise Refused(f"the envelope does not fit schemas/{SCHEMA}: {e}") from None
    return env, os.path.dirname(want), hashlib.sha256(raw).hexdigest()


def verify(paths, ctx, request, given, repo, issue, now=None):
    """V1-V8 → {"envelope", "sha256", "runs": [(entry, RunResult)], "folder"}; Refused when any fails (nothing
    changed). V1 read_envelope (+ each log: fsafe, LOG_MAX_BYTES); V2 the MAC; V3 request, nonce, repo, Issue, step;
    V4 the commits — and the Issue branch HEAD has not moved since the request (a moved one: `--answer rerun` makes a new
    request); V5 the tree; V6 the command and setup, byte for byte; V7 each log's sha256 and its times (after the
    request, before now, start before end); V8 the runs are the ones next_run gives, in order."""
    env, folder, digest = read_envelope(paths, given, request)
    if not hmac.compare_digest(env["mac"], mac_of(key(paths.engine_home), env)):
        raise Refused("the envelope was not made by the engine's helper (its MAC does not match)")
    for field, want in (("request", request["request"]), ("nonce", request["nonce"]), ("repo", repo),
                        ("issue", int(issue)), ("step", request["step"]), ("expect", request["expect"])):
        if env[field] != want:
            raise Refused(f"the envelope's {field} is not the waiting request's ({env[field]!r} ≠ {want!r})")
    if env["base_sha"] != request["base_sha"] or env["head_sha"] != request["head_sha"]:
        raise Refused("stale request: the envelope ran other commits than the request's")
    if gitops.head(ctx) != request["head_sha"]:
        raise Refused("stale request: the Issue branch moved after the request — `resume --answer rerun --step "
                      f"{request['step']}` makes a new one")
    if env["tree"] != expected_tree(ctx, request):
        raise Refused("the envelope ran another tree than the request's")
    files = [{"path": f["path"], "blob": f.get("blob")} for f in request["files"]]
    if sorted(env["files"], key=lambda f: f["path"]) != sorted(files, key=lambda f: f["path"]):
        raise Refused("the envelope's files are not the request's")
    if env["command"] != request["command"] or env["setup"] != request["setup"]:
        raise Refused("the envelope ran another command than the request's")
    t_req = _ts(request["requested_at"])
    t_now = time.time() if now is None else now
    done = []
    for entry in env["runs"]:
        start, end = _ts(entry["started_at"]), _ts(entry["finished_at"])
        if start < t_req or end > t_now + 1 or start > end:
            raise Refused(f"{entry['name']}: its times are not after the request and before now")
        path = _read_log(folder, paths.issue_dir, entry)
        want = next_run(request, done)
        if entry["name"] != want or entry["log"] != f"{entry['name']}.log":
            raise Refused(f"the runs are not the engine's rule: {entry['name']} where {want or 'no run'} comes")
        done.append((entry, runner.RunResult(entry["exit_code"], entry["timed_out"], path, max(0.0, end - start))))
    if env["end_clean"] and next_run(request, done) is not None:
        raise Refused(f"the runs end early: {next_run(request, done)} is missing")
    if env["end_clean"] != all(e["tree_clean"] for e, _ in done):
        raise Refused("end_clean is not the runs' tree state")
    return {"envelope": env, "sha256": digest, "runs": done, "folder": folder}


# --- the verdict (V9) -------------------------------------------------------------------------------------------------

def judge(request, runs, end_clean):
    """The engine's verdict of verified runs — runner.judge_targeted's table in _evidence_run's order (expect red) or
    _repro_check's (expect green). → {"detail": CheckFailedReason value or None, "stop": StopReason value or None,
    "env_line": the first environment line or None, "judged": judge_targeted's dict, "base_red": bool}.
    An environment that did not start on the person's machine keeps the human-evidence stop (stop, with env_line)."""
    C, R = codes.CheckFailedReason, codes.StopReason
    by = {e["name"]: (e, r) for e, r in runs}
    spec = request.get("spec")
    files = list(spec.get("files") or ())
    overlay = [(by[n][0]["ran"], by[n][1]) for n in (RUN_1, RUN_2) if n in by]
    j = runner.judge_targeted(overlay, spec, files, request["expect"])
    base = [by[n][1] for n in (BASE_1, BASE_2) if n in by]
    base_red = bool(base) and all(not r.green for r in base)
    out = {"detail": None, "stop": None, "env_line": j["env_failed"][0][1] if j["env_failed"] else None,
           "judged": j, "base_red": base_red}
    if base_red:
        out["stop"] = R.BASE_RED.value
    elif not end_clean:
        out["detail"] = C.RUN_DIRTY_TREE.value
    elif j["detail"] == C.EVIDENCE_ENV_FAILED.value:
        out["stop"] = R.HUMAN_EVIDENCE.value
    else:
        out["detail"] = j["detail"]
    return out


# --- the human attempt's facts (resume --evidence) --------------------------------------------------------------------

LOG_PREFIX = "human-"
"""The attempt folder's copies: human-run-1.log …, human-envelope.json."""


def _facts_of(entry):
    return {"exit_code": entry["exit_code"], "timed_out": entry["timed_out"], "log_file": LOG_PREFIX + entry["log"]}


def human_facts(request, verified, envelope_sha256=None, engine_home=None):
    """facts run.human: the request, the envelope's sha256, the machine, the first start and last end; 1.3.0 E2 commit
    11: each run's name / times / exit (the work log) and, of a red request, the first failing line that names a run
    file (failing_line — the PR shows it)."""
    env = verified["envelope"]
    runs = env["runs"]
    out = {"request": request["request"], "envelope_sha256": envelope_sha256 or verified["sha256"],
           "machine": env["machine"]["os"], "started_at": runs[0]["started_at"], "finished_at": runs[-1]["finished_at"],
           "runs": [{"name": e["name"], "started_at": e["started_at"], "finished_at": e["finished_at"],
                     "exit_code": e["exit_code"], "timed_out": e["timed_out"]} for e in runs]}
    line = failing_line(request, verified, engine_home) if request["expect"] == EXPECT_RED else None
    if line:
        out["failing_line"] = line
    return out


FAILING_LINE_MAX = 200
_FAIL_MARK = re.compile(r"^\s*(?:\d+\)|FAIL\b|FAILED\b|✘|×|Error\b|not ok\b)")


def failing_line(request, verified, engine_home=None):
    """The first line of the first red overlay run that names one of the run files — a failure marker line first
    (`1) [chromium] › e2e/x.spec.ts:2:5 › …`, FAIL, FAILED, ✘), else any naming line — colours stripped, the helper's
    temporary tree as `<tree>`, the home as `~`, secrets redacted (incidents.redact_text), at most 200 characters.
    None when no run names a file."""
    files = list((request.get("spec") or {}).get("files") or ())
    for e, r in verified["runs"]:
        if e["name"] not in (RUN_1, RUN_2) or r.green:
            continue
        text = runner._log_text(r.log_file)
        lines = [ln for ln in text.split("\n") if any(f in ln or os.path.basename(f) in ln for f in files)]
        if not lines:
            continue
        got = next((ln for ln in lines if _FAIL_MARK.match(ln)), lines[0])
        if engine_home:
            got = re.sub(re.escape(os.path.join(engine_home, "tmp")) + r"/he-[^/\s]+/tree-(?:run|base)", "<tree>", got)
        home = os.path.expanduser("~")
        if home and home != "/":
            got = got.replace(home, "~")
        got = incidents.redact_text(got.strip())[0]
        return got[:FAILING_LINE_MAX]
    return None


def red_run_facts(request, verified, verdict, name, evidence, engine_home=None):
    """The facts `run` of a human repro-red attempt — the engine run's shape (head, head_rerun, base_run, base_rerun,
    evidence with its end_tree) from the envelope's runs, `source` human and `human`. `evidence` = the stopped
    attempt's evidence (kind, globs, scope, overlay, targeted, human)."""
    by = {e["name"]: e for e in verified["envelope"]["runs"]}
    j = verdict["judged"]
    done = verdict["detail"] is None and verdict["stop"] is None
    ev = dict(evidence or {})
    ev["end_tree"] = {"clean": bool(verified["envelope"]["end_clean"]), "dirty_files": []}
    run = {"name": name, "exit_code": 0 if done else 1, "timed_out": j["timed_out"], "log_file": "run.log",
           "rerun": None, "base_run": _facts_of(by[BASE_1]) if BASE_1 in by else None,
           "base_rerun": _facts_of(by[BASE_2]) if BASE_2 in by else None,
           "head": _facts_of(by[RUN_1]), "head_rerun": _facts_of(by[RUN_2]) if RUN_2 in by else None,
           "evidence": ev, "paths_check": None, "head_flaky": False, "source": "human",
           "human": human_facts(request, verified, engine_home=engine_home)}
    if j["quiet"]:
        run["unnamed_red"] = True
    return run


def green_run_facts(request, verified, verdict, previous):
    """The facts `run` of a human attempt of the `test` step: the stopped attempt's run (the whole `test` command, green
    in the sandbox at the same HEAD — V4) with run.repro_check the person's run (its flags as the engine's repro check:
    not_collected, env_failed), source human and `human`."""
    entry = verified["envelope"]["runs"][0]
    j = verdict["judged"]
    rc = {"exit_code": entry["exit_code"], "timed_out": entry["timed_out"], "log_file": LOG_PREFIX + entry["log"],
          "command": request["command"], "files": list((request.get("spec") or {}).get("files") or ()),
          "outside_check": request["check"]}
    if j["no_test"]:
        rc["not_collected"] = True
    elif j["env_failed"]:
        rc["env_failed"] = True
    run = {k: v for k, v in (previous or {}).items() if k not in ("repro_check", "source", "human")}
    run.update({"repro_check": rc, "source": "human", "human": human_facts(request, verified)})
    run.setdefault("name", runner.TEST_COMMAND)
    return run


def log_text(request, verified, verdict, label):
    """The attempt's run.log: the engine's verdict line, what ran where, and the last lines of the decisive log."""
    env = verified["envelope"]
    outcome = verdict["stop"] or verdict["detail"] or "ok"
    lines = [f"[gld engine] {label}: {outcome}",
             f"human evidence {request['request']} (outside check `{request['check']}`): a person ran the engine's helper "
             f"outside the sandbox on {env['machine']['os']}; the engine judged the logs itself (expect "
             f"{request['expect']} is not the verdict) — envelope sha256 {verified['sha256'][:16]}…",
             f"command: {request['command']}"]
    lines += [f"  {e['name']}: {'`setup` red — ' if e['ran'] == SETUP else ''}exit {e['exit_code']}"
              f"{' (timed out)' if e['timed_out'] else ''}, {e['started_at']} – {e['finished_at']}, "
              f"tree {'clean' if e['tree_clean'] else 'dirty'} ({LOG_PREFIX}{e['log']})" for e in env["runs"]]
    if verdict["env_line"]:
        lines.append(f"{runner.ENV_FAILED_FACT} on the person's machine — first such line: {verdict['env_line']}")
    if verdict["judged"]["quiet"]:
        lines.append(f"the {' and '.join(verdict['judged']['quiet'])} red run's output names none of the files — not "
                     "the reproduction (K8-2, 1.3.0 F11)")
    decisive = verified["runs"][-1][1] if verified["runs"] else None
    tail = runner._log_tail(decisive.log_file) if decisive is not None else ""
    return (f"--- last lines of {LOG_PREFIX}{verified['runs'][-1][0]['log']} ---\n{tail}\n\n" if tail else "") \
        + "\n".join(lines) + "\n"
