"""`engine.py llm …` — the local model's work: settings, a batch of calls, the cache, the evaluation set — 1.3.0 L3
(v130/l1-local-llm-design.md §2.2–§2.4, §3, §4).

What runs where:
  - nothing here is imported by the driver or the sprint supervisor: an engine run never waits for, calls or reads
    this module's work (test_contracts keeps that) — 1.5.11 R2: its one local path is localseat (the test-cases
    seat on the review model of llm.json, features.local-test-cases), which imports nothing of this module;
  - the inputs are the feed's (feed.story_source / failure_sources, read with feed.llm_reader — what a dashboard may
    show), the answers go to <home>/llm/cache/<task>/<owner>/<repo>/<key>.json (0600), one line per call to
    <home>/llm/calls.jsonl (numbers and codes, no text); the engine records are never written.

The heavy-run rules (§2.3): one worker per engine home (<home>/llm/worker.lock, a person's `llm run` too); in mode
`idle` nothing runs while an engine or a sprint runs; another model loaded → this turn is skipped; the machine's
heavy-run lock is tried once, never waited for (LOCK_NB) and held for at most batch_max_s / batch_max_calls; the
last call unloads the model (keep_alive 0) before the lock is let go. A failure is never retried at once: its key
waits 24 hours, then once more.

1.5.6 L2 A3 (v153/l2-local-llm-stage2-design.md §3.1, §3.6): `llm setup --review` — the review model (default
defaults.LOCAL_REVIEW_MODEL, a Modelfile with PARAMETER num_ctx) on the loopback server: its digest, its num_ctx from
/api/show (32768–98304, else refused) and one smoke session (run_smoke: a judge-shaped `claude -p` of the
review-tests seat with provider local in a disposable canary layout, under the heavy-run lock, the model unloaded at
the end) → <home>/llm.json `review` {enabled, model, base_url, num_ctx, model_digest, steps, the §3.3 numbers,
smoke {at, ok, cli_version, model_digest, end, code, …}}. The step-1 settings (`enabled`, tasks) are left as they
are. `llm status` shows a `review:` line (the block, the server's num_ctx now, smoke-stale).

1.5.8 R1 (v158-l-report.md §3): `llm setup --review --thinking off|on` — review.thinking (default on: the sessions
of before; without the option the set value stays). The smoke runs with it and records `thinking` and the
`thinking_tokens` its stream counted (localprovider.thinking_tokens); with thinking off a smoke above
LOCAL_REVIEW_THINKING_OFF_MAX of them fails (`thinking-not-off`: the means does not reach this model). A smoke of
another thinking value than the set one is stale. `llm status` shows the value and the smoke's count.
1.5.8 T (ops/v158-t-report.md): the env value never reached the model (the CLI sends no thinking field to a model it
does not know) and the R1 smoke passed on 0 tokens of a prompt that asks for no thought. Now a thinking-off smoke runs
behind localllm.ThinkingRelay (session_local — as replay's sessions do), its instruction asks for a small reckoning
first (the model thinks on it when thinking is on), and it records the thinking blocks / characters of its stream
(localprovider.thinking_seen), `thinking_means` relay and the relay's counts — one thinking character, more than
LOCAL_REVIEW_THINKING_OFF_MAX tokens, or a relay that disabled no request fails it (`thinking-not-off`); a
thinking-off smoke without `thinking_means` (the R1 ones) is stale.
`--size-ratio R` (0.5–0.8) sets review.size_ratio — the share of num_ctx a local session's estimated input may take
(default 0.6; the size check of replay provider:local reads it); it changes no session, so no smoke is stale for it.
"""

import argparse
import fcntl
import functools
import json
import math
import os
import shutil
import subprocess
import tempfile
import time

from . import (canary, codes, defaults, feed as feedmod, fsafe, lifecycle, llmtasks as T, localllm as L,
               localprovider as P, paths as pathsmod, render, schema, session, store, streamjson)

EXIT_OK, EXIT_USAGE, EXIT_REFUSED = 0, 2, 4
SWITCH = "local-llm"
"""The repository switch (features.local-llm): its records' texts go to the local model, its pages show the answers."""
WORKER_LOCK = "worker.lock"
STORY_COLUMNS = ("in-review", "done", "closed", "stopped", "needs-human", "needs-leader", "crashed")
"""issue-story's Issues: finished or stopped ones — a running Issue's story would be written again at every step."""
SERVER_GONE = ("off", "unreachable", "no-model")
"""Codes after which a batch stops (the server is not there for the next call either)."""
ANSWERED = (None, "schema", "bad-json", "too-long")
"""Codes of a call the server finished (keep_alive applied) — a `check:` code too."""


class Busy(Exception):
    """A lock another process holds (worker.lock, heavy-run.lock) — the turn is skipped, never waited for."""


class Refused(Exception):
    """exit 4: the local model is off, an address or model the setup refuses, an unsafe path."""


# --- the machine settings ------------------------------------------------------------------------------------------------

def machine(home, environ):
    """(settings, why-not): the settings when this machine runs the local model (llmtasks.machine_settings and a
    loopback address), else (None, the reason)."""
    cfg, why = T.machine_settings(home, environ)
    if cfg is None:
        return None, why
    try:
        L.check_base_url(cfg["base_url"])
    except ValueError as e:
        return None, str(e)
    return cfg, None


def write_config(home, cfg):
    fsafe.make_dirs(home)
    fsafe.write_bytes(T.config_path(home), (json.dumps(cfg, indent=1, sort_keys=True) + "\n").encode(), root=home,
                      mode=0o600)


def client_of(cfg, environ):
    return L.Client(cfg["base_url"], cfg["model"], environ, call_timeout=cfg["call_timeout_s"])


def repo_switch_on(row):
    """features.local-llm of a feed snapshot repository row (its newest Issue's base commit settings)."""
    return (((row or {}).get("features") or {}).get(SWITCH) or {}).get("on") is True


# --- the work: which keys, which are due ----------------------------------------------------------------------------------

def _date(epoch):
    return time.strftime("%Y-%m-%d", time.gmtime(epoch))


def find_jobs(home, environ, tasks, now, since_days=T.SINCE_DAYS, repos=None, issue=None, repo_on=None,
              include_ruled=False, since=None):
    """(jobs, snapshot document): the inputs of `tasks` from the records — issue-story of the finished or stopped
    Issues changed in the last `since_days` days, run-failure-kind of their red run attempts the rules leave
    `unknown` (every red run attempt with `include_ruled`, the evaluation set). Only repositories `repo_on` keeps.
    Newest first."""
    snap = feedmod.Snapshot(home, environ, True, repos, since or _date(now - since_days * 86400))
    doc, details = snap.build(now)
    allowed = {row["repo"] for row in doc["data"]["repos"] if (repo_on or repo_switch_on)(row)}
    r = feedmod.llm_reader(home, environ)
    jobs = []
    for det in details.values():
        s = det["summary"]
        if (s["archived"] is not None or s["running"] or s["repo"] not in allowed or s["column"] not in STORY_COLUMNS
                or (issue is not None and s["issue"] != issue)):
            continue
        view = feedmod.IssueView(r, s["repo"], s["issue"])
        base = {"repo": s["repo"], "issue": s["issue"], "updated_at": s["updated_at"] or ""}
        if "issue-story" in tasks:
            jobs.append(dict(base, task="issue-story", step=None, attempt=None,
                             input=T.issue_input(feedmod.story_source(view))))
        if "run-failure-kind" in tasks:
            for src in feedmod.failure_sources(view):
                if src["rule"] == "unknown" or include_ruled:
                    jobs.append(dict(base, task="run-failure-kind", step=src["step"], attempt=src["attempt"],
                                     input=src["input"], rule=src["rule"]))
    if "sprint-story" in tasks:                         # S2: a sprint the supervisor no longer runs
        llm = feedmod.LlmContext.of(home, environ)
        for row in doc["data"]["sprints"] if llm is not None else ():
            if row["running"] or row["repo"] not in allowed or issue is not None:
                continue
            try:
                sd = feedmod.sprint_doc(home, row["repo"], row["tracker"], environ, now, switch=False)["data"]
            except feedmod.Refused:
                continue
            jobs.append({"repo": row["repo"], "issue": row["tracker"], "updated_at": "", "task": "sprint-story",
                         "step": None, "attempt": None,
                         "input": feedmod.sprint_story_input(home, environ, row["repo"], sd, llm)})
    for req in read_requests(home):                     # C2 / C3: what metrics / evolve signals asked for
        if req["task"] in tasks and req["repo"] in allowed and (issue is None or req.get("issue") == issue):
            jobs.append({"repo": req["repo"], "issue": req.get("issue"), "updated_at": req.get("at") or "",
                         "task": req["task"], "step": None, "attempt": None, "input": req["input"]})
    jobs.sort(key=lambda j: (j["updated_at"], j["repo"], j["issue"] or 0, j["task"], j["step"] or "",
                             j["attempt"] or 0), reverse=True)
    return jobs, doc


# --- requests (C2 / C3): a command that shows a hint never waits for the model --------------------------------------

REQUESTS_FILE = "requests.jsonl"
REQUEST_TASKS = ("stop-class-hint", "review-item-kind")


def requests_path(home):
    return os.path.join(T.llm_dir(home), REQUESTS_FILE)


def read_requests(home):
    """The request lines {at, task, repo, issue, input, id} (the last MB; broken lines left out)."""
    try:
        data = fsafe.read_bytes(requests_path(home), root=home)[-T.CALLS_TAIL:]
    except (FileNotFoundError, fsafe.UnsafePath, OSError):
        return []
    out = []
    for raw in data.split(b"\n"):
        try:
            obj = json.loads(raw)
        except ValueError:
            continue
        if isinstance(obj, dict) and obj.get("task") in REQUEST_TASKS and isinstance(obj.get("input"), str) \
                and isinstance(obj.get("repo"), str):
            out.append(obj)
    return out


def request(home, task, repo, issue, input_text, now):
    """Ask for one answer the next turn makes (once: the same task, repository and input are one request)."""
    rid = T.sha(json.dumps([task, repo, input_text], ensure_ascii=False))
    if any(r.get("id") == rid for r in read_requests(home)):
        return False
    path = requests_path(home)
    fsafe.make_dirs(os.path.dirname(path), root=home)
    if not os.path.exists(path):
        fsafe.write_bytes(path, b"", root=home, mode=0o600)
    fsafe.append_line(path, json.dumps({"at": store.now_ts(now), "id": rid, "task": task, "repo": repo,
                                        "issue": issue, "input": input_text}, ensure_ascii=False), root=home)
    return True


def prune_requests(home, cfg, now):
    """Drop the requests that are answered (an entry that will not be tried again) or older than CACHE_KEEP_DAYS."""
    reqs = read_requests(home)
    keep = []
    for r in reqs:
        at = T._epoch(r.get("at"))
        if at is not None and now - at > T.CACHE_KEEP_DAYS * 86400:
            continue
        key = T.cache_key(r["task"], r["input"], cfg.get("model_digest"), T.options(r["task"], cfg["num_ctx"]))
        if not due(home, {"task": r["task"], "repo": r["repo"], "key": key}, now):
            continue
        keep.append(r)
    if len(keep) != len(reqs):
        fsafe.write_bytes(requests_path(home), "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in keep)
                          .encode(), root=home, mode=0o600)
    return len(reqs) - len(keep)


def hints(home, environ, task, items, repo_on, now):
    """C2 / C3: the answers shown beside a report — [None (the repository's switch off) | {status: ok, output} |
    {status: fallback, code} | {status: requested}] for items [{repo, issue, input}]; None when the machine's local
    model is off (the report as before). An item with no answer yet is asked for (requests.jsonl), never waited for."""
    cfg, _ = machine(home, environ)
    if cfg is None or not T.task_on(cfg, task) or not cfg.get("model_digest"):
        return None
    out = []
    for it in items:
        if not repo_on(it["repo"]):
            out.append(None)
            continue
        key = T.cache_key(task, it["input"], cfg["model_digest"], T.options(task, cfg["num_ctx"]))
        e = T.read_cache(home, task, it["repo"], key)
        if e is None:
            request(home, task, it["repo"], it.get("issue"), it["input"], now)
            out.append({"status": "requested"})
        elif e.get("status") == "ok":
            out.append({"status": "ok", "output": e.get("output")})
        else:
            out.append({"status": "fallback", "code": e.get("code")})
    return out


def repo_switches(home, environ, now):
    """{repo: features.local-llm on} of the records' repositories (the feed's rows: the newest Issue's base commit)."""
    try:
        doc, _ = feedmod.Snapshot(home, environ, False).build(now)
    except feedmod.Refused:
        return {}
    return {row["repo"]: repo_switch_on(row) for row in doc["data"]["repos"]}


def keyed(jobs, cfg, digest):
    return [dict(j, key=T.cache_key(j["task"], j["input"], digest, T.options(j["task"], cfg["num_ctx"])))
            for j in jobs]


def due(home, job, now):
    """True when a job's key has no answer yet: no entry, or a failed one 24 hours old tried once."""
    e = T.read_cache(home, job["task"], job["repo"], job["key"])
    if e is None:
        return True
    if e.get("status") == "ok" or (e.get("tries") or 0) >= 2:
        return False
    at = T._epoch(e.get("at"))
    return at is None or now - at >= T.FAILURE_RETRY_S


def write_entry(home, entry):
    path = T.cache_path(home, entry["task"], entry["repo"], entry["key"])
    fsafe.make_dirs(os.path.dirname(path), root=home)
    fsafe.write_bytes(path, (json.dumps(entry, ensure_ascii=False, indent=1) + "\n").encode(), root=home, mode=0o600)


def log_call(home, line):
    path = os.path.join(T.llm_dir(home), T.CALLS_FILE)
    fsafe.make_dirs(os.path.dirname(path), root=home)
    if not os.path.exists(path):
        fsafe.write_bytes(path, b"", root=home, mode=0o600)
    fsafe.append_line(path, json.dumps(line, sort_keys=True), root=home)


# --- locks ---------------------------------------------------------------------------------------------------------------

def take(path, home, info=None):
    """An exclusive, non-blocking flock of `path` (created 0600): the fd, or Busy. `info` is written into it."""
    fsafe.make_dirs(os.path.dirname(path), root=home)
    fsafe.check_parents(path, home)
    fd = os.open(path, os.O_RDWR | os.O_CREAT | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_CLOEXEC", 0), 0o600)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        os.close(fd)
        raise Busy(path) from None
    if info is not None:
        os.ftruncate(fd, 0)
        os.pwrite(fd, (json.dumps(info) + "\n").encode(), 0)
    return fd


def let_go(fd):
    try:
        fcntl.flock(fd, fcntl.LOCK_UN)
    finally:
        os.close(fd)


def worker_lock(home):
    return os.path.join(T.llm_dir(home), WORKER_LOCK)


def holder(path):
    return T.lock_holder(path)


# --- one batch -------------------------------------------------------------------------------------------------------------

def call_one(home, client, cfg, job, digest, keep_alive, wallclock=time.time):
    """One call of one job: the checked answer (or the fallback) into the cache, its numbers into calls.jsonl.
    Returns the entry."""
    task = job["task"]
    output, problems, tm, wall = None, [], {}, None
    try:
        reply = client.chat(T.prompt_text(task), job["input"], T.task_schema(task), cfg["num_ctx"],
                            T.TASKS[task]["num_predict"], keep_alive)
        output, tm, wall = reply.output, reply.timings, reply.wall_ms
        problems = T.check(task, output, job["input"])
        code = "check:" + problems[0] if problems else None
    except L.LlmError as e:
        code = e.code
    prev = T.read_cache(home, task, job["repo"], job["key"])
    status = "fallback" if code else "ok"
    entry = {"format": 1, "task": task, "key": job["key"], "repo": job["repo"], "issue": job["issue"],
             "step": job.get("step"), "attempt": job.get("attempt"), "model": cfg["model"], "model_digest": digest,
             "prompt_sha": T.prompt_sha(task), "schema_sha": T.schema_sha(task), "at": store.now_ts(wallclock()),
             "status": status, "code": code, "problems": problems, "output": output, "timings": tm, "wall_ms": wall,
             "tries": ((prev or {}).get("tries") or 0) + 1 if status == "fallback" else 0}
    write_entry(home, entry)
    log_call(home, {"at": entry["at"], "task": task, "repo": job["repo"], "issue": job["issue"], "key": job["key"],
                    "model_digest": digest, **{k: tm.get(k) for k in ("load_ms", "prompt_ms", "eval_ms", "total_ms",
                                                                    "prompt_tokens", "eval_tokens")},
                    "wall_ms": wall, "status": status, "code": code})
    return entry


def run_batch(home, environ, cfg, jobs, client, now, active=False, limit=None, clock=time.monotonic,
              wallclock=time.time):
    """One batch under the heavy-run rules. Returns a report {skipped (a reason or None), planned, calls, ok,
    fallback, codes {code: n}, stopped (batch-time / a server code / None), unloaded}."""
    rep = {"skipped": None, "planned": 0, "calls": 0, "ok": 0, "fallback": 0, "codes": {}, "stopped": None,
           "unloaded": None}
    if active and cfg["mode"] == "idle":
        rep["skipped"] = "engine-running"
        return rep
    try:
        wfd = take(worker_lock(home), home, {"pid": os.getpid(), "at": store.now_ts(wallclock())})
    except Busy:
        rep["skipped"] = "worker-busy"
        return rep
    try:
        try:
            version = client.version()
            if not L.version_ok(version):
                rep["skipped"] = f"off (Ollama {version} older than {defaults.LOCAL_LLM_MIN_OLLAMA})"
                return rep
            digest = client.model_digest()
        except L.LlmError as e:
            rep["skipped"] = e.code
            return rep
        if digest != cfg.get("model_digest") or version != cfg.get("ollama_version"):
            cfg = dict(cfg, model_digest=digest, ollama_version=version)
            write_config(home, cfg)                      # the feed's keys follow the model that answers
        todo = [j for j in keyed(jobs, cfg, digest) if due(home, j, now)]
        plan = todo[: min(cfg["batch_max_calls"], limit or cfg["batch_max_calls"])]
        rep["planned"] = len(plan)
        if not plan:
            rep["skipped"] = "nothing-due"
            return rep
        try:
            others = [m for m in client.loaded() if not L.same_model(m, cfg["model"])]
        except L.LlmError as e:
            rep["skipped"] = e.code
            return rep
        if others:
            rep["skipped"] = "other-model-loaded"
            return rep
        try:
            hfd = take(pathsmod.heavy_run_lock(home), home)
        except Busy:
            rep["skipped"] = "heavy-run"
            return rep
        made, unloaded = 0, False
        try:
            start = clock()
            for i, job in enumerate(plan):
                if made and clock() - start >= cfg["batch_max_s"]:
                    rep["stopped"] = "batch-time"
                    break
                last = i == len(plan) - 1
                e = call_one(home, client, cfg, job, digest, 0 if last else defaults.LOCAL_LLM_KEEP_ALIVE, wallclock)
                made += 1
                rep["calls"] += 1
                rep[e["status"]] += 1
                if e["code"]:
                    rep["codes"][e["code"]] = rep["codes"].get(e["code"], 0) + 1
                if last and (e["code"] in ANSWERED or e["code"].startswith("check:")):
                    unloaded = True
                if e["code"] in SERVER_GONE:
                    rep["stopped"] = e["code"]
                    break
        finally:
            if made and not unloaded and rep["stopped"] not in SERVER_GONE:
                try:
                    client.unload()
                    unloaded = True
                except L.LlmError:
                    pass
            rep["unloaded"] = unloaded if made else None
            let_go(hfd)
    finally:
        let_go(wfd)
    return rep


# --- the cache, the call log -------------------------------------------------------------------------------------------------

def cache_entries(home):
    """Every cache entry (task, path, object) — unreadable files left out."""
    root = os.path.join(T.llm_dir(home), T.CACHE_DIR)
    out = []
    for dirpath, dirs, files in os.walk(root):
        dirs[:] = sorted(d for d in dirs if not os.path.islink(os.path.join(dirpath, d)))
        for f in sorted(files):
            if not f.endswith(".json"):
                continue
            p = os.path.join(dirpath, f)
            try:
                obj = json.loads(fsafe.read_bytes(p, root=home, max_bytes=1 << 20))
            except (OSError, fsafe.UnsafePath, ValueError, UnicodeDecodeError):
                continue
            if isinstance(obj, dict) and obj.get("task") in T.TASKS:
                out.append((obj["task"], p, obj))
    return out


def stale(entry, cfg):
    """An entry of an older prompt, schema or model — its key is no more asked for."""
    t = entry.get("task")
    return (not T.TASKS.get(t, {}).get("built") or entry.get("prompt_sha") != T.prompt_sha(t)
            or entry.get("schema_sha") != T.schema_sha(t)
            or (cfg is not None and cfg.get("model_digest") and entry.get("model_digest") != cfg["model_digest"]))


def prune(home, cfg, now):
    """Remove the stale entries older than CACHE_KEEP_DAYS days. Returns how many."""
    n = 0
    for _, path, e in cache_entries(home):
        at = T._epoch(e.get("at"))
        if stale(e, cfg) and at is not None and now - at > T.CACHE_KEEP_DAYS * 86400:
            os.unlink(path)
            n += 1
    return n


def calls_since(home, since_epoch):
    return T.read_calls(home, since_epoch)


# --- status, setup -----------------------------------------------------------------------------------------------------

def status_report(home, environ, now, client_factory=client_of, repos_doc=None, cli_version=None):
    """What `llm status` shows (a dict). 1.5.6 L2 A3: `review` (review_status; `cli_version` a callable or None)."""
    raw, problem = T.read_config(home)
    cfg, why = machine(home, environ)
    shown = cfg or raw or T.default_config()
    rep = {"config": T.config_path(home), "config_exists": os.path.exists(T.config_path(home)),
           "problem": problem, "on": cfg is not None, "why_off": why, "base_url": shown["base_url"],
           "model": shown["model"], "mode": shown["mode"], "num_ctx": shown["num_ctx"],
           "batch": {"max_s": shown["batch_max_s"], "max_calls": shown["batch_max_calls"]},
           "tasks": {t: T.task_on(shown, t) for t in T.TASKS if T.TASKS[t]["built"]},
           "server": None, "repos": [], "cache": {}, "calls": None, "worker": holder(T.worker_pid_path(home)),
           "batch_running": holder(worker_lock(home)),
           "review": review_status(home, environ, raw, client_factory, cli_version)}
    if not L.env_off(environ):
        srv = {"version": None, "code": None, "digest": None, "loaded": None, "version_ok": None}
        try:
            client = client_factory(shown, environ)
            srv["version"] = client.version()
            srv["version_ok"] = L.version_ok(srv["version"])
            srv["digest"] = client.model_digest()
            srv["loaded"] = any(L.same_model(m, shown["model"]) for m in client.loaded())
        except (L.LlmError, ValueError) as e:
            srv["code"] = getattr(e, "code", "refused")
        rep["server"] = srv
    doc = repos_doc
    if doc is None:
        try:
            doc, _ = feedmod.Snapshot(home, environ, False).build(now)
        except feedmod.Refused:
            doc = None
    for row in (doc or {}).get("data", {}).get("repos") or ():
        rep["repos"].append({"repo": row["repo"], "on": repo_switch_on(row),
                             "known": row["features"] is not None})
    for task, _, e in cache_entries(home):
        c = rep["cache"].setdefault(task, {"ok": 0, "fallback": 0, "stale": 0})
        if stale(e, cfg or raw):
            c["stale"] += 1
        else:
            c[e.get("status") if e.get("status") in ("ok", "fallback") else "fallback"] += 1
    week = calls_since(home, now - 7 * 86400)
    today = [c for c in week if (c.get("at") or "")[:10] == _date(now)]
    rep["calls"] = {"week": len(week), "today": len(today),
                    "fallback_rate": round(sum(1 for c in week if c.get("status") != "ok") / len(week), 3) if week else None,
                    "last_code": next((c.get("code") for c in reversed(week) if c.get("code")), None)}
    return rep


def format_status(rep):
    lines = [f"machine: {'on' if rep['on'] else 'off'}" + ("" if rep["on"] else f" ({rep['why_off']})")
             + f" — {rep['config']}"]
    srv = rep["server"]
    if srv is None:
        lines.append(f"ollama: not asked ({L.ENV_SWITCH}=off)")
    elif srv["code"]:
        lines.append(f"ollama: {rep['base_url']} — {srv['code']}")
    else:
        lines.append(f"ollama: {rep['base_url']} — version {srv['version']}"
                     + ("" if srv["version_ok"] else f" (older than {defaults.LOCAL_LLM_MIN_OLLAMA}: off)"))
    model = f"model: {rep['model']}"
    if srv and not srv["code"]:
        model += f" — digest {(srv['digest'] or '')[:12]} · {'loaded' if srv['loaded'] else 'not loaded'}"
    elif srv and srv["code"] == "no-model":
        model += f" — not on the server (ollama pull {rep['model']})"
    lines.append(model)
    lines.append(f"mode: {rep['mode']} · num_ctx {rep['num_ctx']} · batch {rep['batch']['max_s']:g}s / "
                 f"{rep['batch']['max_calls']} calls · tasks: " + (", ".join(t for t, on in rep["tasks"].items() if on)
                                                                  or "none"))
    lines.append(format_review(rep.get("review")))                     # 1.5.6 L2 A3
    lines.append("repositories: " + (", ".join(f"{r['repo']} {SWITCH} {'on' if r['on'] else 'off'}"
                                              + ("" if r["known"] else " (settings unread)") for r in rep["repos"])
                                    or "none in the records"))
    lines.append("cache: " + ("; ".join(f"{t} ok {c['ok']} · fallback {c['fallback']} · stale {c['stale']}"
                                        for t, c in sorted(rep["cache"].items())) or "empty"))
    c = rep["calls"]
    lines.append(f"calls: today {c['today']} · 7 days {c['week']}"
                 + (f" · fallback {round(100 * c['fallback_rate'])}%" if c["fallback_rate"] is not None else "")
                 + (f" · last code {c['last_code']}" if c["last_code"] else ""))
    w = rep["worker"]
    lines.append((f"worker: running (pid {w.get('pid')})" if w else "worker: not running")
                 + (f" · a batch runs (pid {rep['batch_running'].get('pid')})" if rep.get("batch_running") else ""))
    return "\n".join(lines) + "\n"


def setup(home, environ, model, base_url, now, client_factory=client_of):
    """`llm setup`: the model is on the loopback server → <home>/llm.json with enabled true. Refused otherwise."""
    if L.env_off(environ):
        raise Refused(f"{L.ENV_SWITCH}=off in this environment")
    raw, problem = T.read_config(home)
    if problem and os.path.exists(T.config_path(home)):
        raw = None
    cfg = dict(raw or T.default_config())
    cfg["model"] = model or cfg["model"]
    try:
        cfg["base_url"] = L.check_base_url(base_url or cfg["base_url"])
    except ValueError as e:
        raise Refused(str(e)) from None
    client = client_factory(cfg, environ)
    try:
        version = client.version()
        if not L.version_ok(version):
            raise Refused(f"Ollama {version} is older than {defaults.LOCAL_LLM_MIN_OLLAMA}")
        digest = client.model_digest()
    except L.LlmError as e:
        raise Refused(f"{e.code}: {e.detail}") from None
    cfg.update(enabled=True, model_digest=digest, ollama_version=version, set_at=store.now_ts(now))
    T.check_config(cfg)
    write_config(home, cfg)
    return cfg


# --- 1.5.6 L2 A3: the review model (llm setup --review, the smoke, llm status) ------------------------------------

SMOKE_ISSUE = 1
SMOKE_ROLE = "tester"
SMOKE_STEP = "review-tests"
SMOKE_TOKEN_FILE = "smoke.md"
SMOKE_OUTPUT = f"docs/specs/{SMOKE_ISSUE}/gx-llm-smoke-output.md"   # a scratch write, never an Issue artifact
SMOKE_CHECK = "smoke-read"
SMOKE_SYSTEM = ("You are the review seat of an automated engine check. Use only the Read and Write tools. Answer with "
                "the structured output the session asks for.")


review_settings = T.review_settings           # 1.5.6 L2 A4: llmtasks' and localllm's — replay (L4) uses them too
ensure_config_dir = L.ensure_config_dir


SMOKE_RECKON = ("Before anything else, work out in your head which of 391, 397 and 403 are prime numbers (keep the "
                "answer to yourself; it changes nothing below). ")
"""1.5.8 T: a small reckoning the smoke asks for first — a thinking model thinks on it when thinking is on, so a
thinking-off smoke that shows no thinking says the means works (a read-and-write alone gave 0 either way)."""


def smoke_instruction(in_dir, token_rel):
    return (f"Smoke check of the review seat. {SMOKE_RECKON}Read the file {os.path.join(in_dir, SMOKE_TOKEN_FILE)} with the Read "
            f"tool; it holds one word. Write that word, alone, into {token_rel} with the Write tool. Then answer: "
            f"status done, outputs [\"{token_rel}\"], requests [], blocked_by null, discoveries [], note \"smoke\", "
            f"verdict pass, reviewed [\"{token_rel}\"], checks [{{\"id\": \"{SMOKE_CHECK}\", \"result\": \"pass\", "
            f"\"note\": \"read and written\"}}], findings [].")


def run_smoke(home, environ, review, client, plugin_root, claude_bin="claude", version=None, run_session=None,
              word=None):
    """One judge-shaped local session (provider local, the review-tests seat, result-review, Read / Write) in a
    disposable canary layout: ok when it completed, its structured answer is schema-valid with verdict pass, it wrote
    the word it read (both tools work through the Anthropic-compatible path) and no stream code stopped it. Holds the
    heavy-run lock (never waited for: Refused when held) and unloads the model at the end. → the smoke record."""
    run_session = run_session or session.run_session
    try:
        hfd = take(pathsmod.heavy_run_lock(home), home)
    except Busy:
        raise Refused("the heavy-run lock is held (an engine, a repository command or a batch runs) — try later") \
            from None
    rec = {"at": None, "ok": False, "cli_version": version, "model_digest": review.get("model_digest"), "end": None,
           "code": None, "duration_s": None, "turns": None, "prompt_tokens_max": None, "output_tokens_max": None,
           "structured": False, "thinking": review.get("thinking") or P.THINKING_ON, "thinking_tokens": None,
           "thinking_blocks": None, "thinking_chars": None}
    if rec["thinking"] == P.THINKING_OFF:               # 1.5.8 T
        rec["thinking_means"] = P.THINKING_MEANS
    root = None
    try:
        cfgdir = ensure_config_dir(home)
        real_home = os.path.realpath(environ.get("HOME") or os.path.expanduser("~"))
        real_cfg = canary.claude_config_dir(environ)
        base_env = dict(environ, HOME=real_home, CLAUDE_CONFIG_DIR=real_cfg)
        rec["cli_version"] = version = version or session.cli_version(claude_bin, base_env)
        root = os.path.realpath(tempfile.mkdtemp(prefix="gx-smoke-", dir="/tmp"))
        paths, config = canary.canary_layout(root + "/l", issue=SMOKE_ISSUE, claude_config_dir=real_cfg,
                                             plugin_root=plugin_root, home=real_home, git=True)
        paths["local_config_dir"] = cfgdir
        word = word or "gld-smoke-" + os.urandom(4).hex()       # the tests' fake claude writes a known one
        fsafe.write_text(os.path.join(paths["in_dir"], SMOKE_TOKEN_FILE), word + "\n", root=paths["engine_records"])
        local = {"base_url": review["base_url"], "model": review["model"], "num_ctx": review["num_ctx"],
                 "model_digest": review.get("model_digest"), "thinking": rec["thinking"]}
        with L.session_local(local, review["no_output_s"]) as (loc, relay):     # 1.5.8 T: off → behind the relay
            inp = render.RenderInput(
                kind="role", role=SMOKE_ROLE, role_class=codes.RoleClass.JUDGE.value, step=SMOKE_STEP, attempt=1,
                issue=SMOKE_ISSUE, outputs=[SMOKE_OUTPUT], paths=paths, config=config, model=review["model"],
                effort=defaults.LOCAL_REVIEW_EFFORT, tools=list(defaults.TOOLS[codes.RoleClass.JUDGE.value]),
                max_budget_usd=session.session_budget(SMOKE_ROLE, defaults.CANARY_BUDGET_KEY),
                json_schema="result-review", instruction=smoke_instruction(paths["in_dir"], SMOKE_OUTPUT),
                system_prompt=SMOKE_SYSTEM, resume=None, bash_timeout_ms=60000, provider=P.PROVIDER, local=loc)
            sres = run_session(inp, os.path.dirname(paths["in_dir"]), base_env, claude_bin=claude_bin,
                               limits={"wall_clock_s": review["wall_clock_s"], "no_output_s": review["no_output_s"]},
                               version=version, budget_key=defaults.CANARY_BUDGET_KEY)
        if relay is not None:
            rec["relay"] = dict(relay.stats)
        lo = sres.local or {}
        try:
            with open(os.path.join(paths["worktree"], SMOKE_OUTPUT), encoding="utf-8") as f:
                wrote = f.read().strip() == word
        except OSError:
            wrote = False
        st = sres.structured
        valid = isinstance(st, dict) and not schema.errors(st, schema.load_schema("result-review")) \
            and st.get("verdict") == "pass"
        try:                                    # 1.5.8 R1: what the model thought — 1.5.8 T: and its thinking blocks
            seen = P.thinking_seen(streamjson.read_file(sres.stream_file))
        except (OSError, TypeError):
            seen = None
        rec["thinking_tokens"], rec["thinking_blocks"], rec["thinking_chars"] = (
            (seen["tokens"], seen["blocks"], seen["chars"]) if seen else (None, None, None))
        thought = rec["thinking"] == P.THINKING_OFF and (
            P.thinking_leaked(seen) is not False or not (rec.get("relay") or {}).get("disabled"))
        code = (lo.get("code") or (sres.end if sres.end != codes.SessionEnd.COMPLETED.value else None)
                or (None if valid else "schema") or (None if wrote else "no-write")
                or (P.CODE_THINKING if thought else None))
        rec.update(end=sres.end, code=code, duration_s=round(sres.duration_s or 0.0, 1), turns=lo.get("turns"),
                   prompt_tokens_max=lo.get("prompt_tokens_max"), output_tokens_max=lo.get("output_tokens_max"),
                   structured=st is not None)
        rec["ok"] = code is None
    except (canary.CanaryError, session.SessionError, render.RenderError, fsafe.UnsafePath, OSError) as e:
        rec["code"] = f"error: {type(e).__name__}"
        rec["error"] = str(e)[:300]
    finally:
        try:
            client.unload()
        except L.LlmError:
            pass
        let_go(hfd)
        if root is not None:
            subprocess.run(["chmod", "-R", "u+w", root], capture_output=True)
            shutil.rmtree(root, ignore_errors=True)
    rec["at"] = store.now_ts()
    return rec


def setup_review(home, environ, model, base_url, now, client_factory=client_of, smoke=None, steps=None, thinking=None,
                 size_ratio=None):
    """`llm setup --review`: the review model on the loopback server, its digest and num_ctx (/api/show, in range)
    and — `smoke` given (run_smoke bound to the plugin) — one smoke session → llm.json `review` (enabled). The step-1
    settings stay as they are (no file: the defaults, step 1 off). Refused (nothing written) when the server, the
    model or its num_ctx is not right; written and then Refused when the smoke failed (the block says why).
    1.5.8 R3 `steps` (--steps): the seats review.steps names from now on — some of defaults.LOCAL_STEPS (the writer
    seat test-cases is one only by name); None keeps the block's (a new block: the review seats).
    1.5.8 R1: `thinking` "on" / "off" sets review.thinking before the smoke, `size_ratio` review.size_ratio (None:
    the set value stays)."""
    if L.env_off(environ):
        raise Refused(f"{L.ENV_SWITCH}=off in this environment")
    raw, problem = T.read_config(home)
    if problem and os.path.exists(T.config_path(home)):
        raise Refused(f"{problem} — fix {T.config_path(home)} (or remove it) first")
    cfg = dict(raw or T.default_config())
    old, _ = P.review_of(cfg)
    review = dict(old or P.default_review())
    review["model"] = model or review["model"]
    if steps is not None:
        review["steps"] = list(steps)
        try:
            P.check_review(review)
        except ValueError as e:
            raise Refused(str(e)) from None
    try:
        review["base_url"] = L.check_base_url(base_url or review.get("base_url") or cfg["base_url"])
        review["thinking"] = P.check_thinking(thinking or review.get("thinking") or P.THINKING_ON)
        review["size_ratio"] = P.check_size_ratio(size_ratio if size_ratio is not None else
                                                  review.get("size_ratio", defaults.LOCAL_REVIEW_SIZE_RATIO))
    except ValueError as e:
        raise Refused(str(e)) from None
    client = client_factory({"base_url": review["base_url"], "model": review["model"],
                             "call_timeout_s": cfg["call_timeout_s"]}, environ)
    try:
        version = client.version()
        if not L.version_ok(version):
            raise Refused(f"Ollama {version} is older than {defaults.LOCAL_LLM_MIN_OLLAMA}")
        digest = client.model_digest()
        n = P.num_ctx_of(client.show())
    except L.LlmError as e:
        raise Refused(f"{e.code}: {e.detail}") from None
    try:
        P.check_num_ctx(n)
    except ValueError as e:
        raise Refused(str(e)) from None
    review.update(enabled=True, num_ctx=n, model_digest=digest, set_at=store.now_ts(now))
    if smoke is not None:
        review["smoke"] = {k: v for k, v in smoke(home, environ, review, client).items() if k in P.SMOKE_KEYS}
    P.check_review(review)
    cfg["review"] = review
    T.check_config(cfg)
    write_config(home, cfg)
    if smoke is not None and not review["smoke"]["ok"]:
        raise Refused(f"the smoke session failed ({review['smoke'].get('code') or review['smoke'].get('end')}) — "
                      f"{T.config_path(home)} review.smoke; the review model stays ineligible (smoke-stale)")
    return review


def review_status(home, environ, raw, client_factory=client_of, cli_version=None):
    """`llm status` review part: None (no block), else the block's values, why it is off, the server's num_ctx and
    digest now, and smoke-stale (`cli_version`: a callable → today's CLI version or None, not asked when None)."""
    r, why = P.review_of(raw or {})
    if r is None and why is None:
        return None
    rep = {"why_off": why, "server": None, "stale": None}
    if r is None:
        return rep
    rep.update({k: r[k] for k in ("enabled", "model", "base_url", "num_ctx", "steps", "smoke", "thinking",
                                  "size_ratio")})
    if not r["enabled"]:
        rep["why_off"] = f"{T.CONFIG_FILE} review.enabled is false"
    if L.env_off(environ):
        rep["why_off"] = f"{L.ENV_SWITCH}=off"
        return rep
    srv = {"num_ctx": None, "digest": None, "code": None}
    try:
        client = client_factory({"base_url": r["base_url"], "model": r["model"],
                                 "call_timeout_s": defaults.LOCAL_LLM_CALL_TIMEOUT_S}, environ)
        srv["digest"] = client.model_digest()
        srv["num_ctx"] = P.num_ctx_of(client.show())
    except (L.LlmError, ValueError) as e:
        srv["code"] = getattr(e, "code", "refused")
    rep["server"] = srv
    rep["stale"] = P.smoke_stale(r, cli_version() if cli_version else None, srv["digest"])
    if srv["num_ctx"] is not None and srv["num_ctx"] != r["num_ctx"] and rep["stale"] is None:
        rep["stale"] = f"{P.CODE_SMOKE}: the server's num_ctx {srv['num_ctx']} is not the set {r['num_ctx']}"
    return rep


def format_review(rv):
    if rv is None:
        return "review: not set (engine.py llm setup --review)"
    if rv.get("model") is None:
        return f"review: off ({rv['why_off']})"
    sm = rv.get("smoke") or {}
    line = (f"review: {'off (' + rv['why_off'] + ')' if rv['why_off'] else 'on'} — model {rv['model']} · num_ctx "
            f"{rv['num_ctx']}")
    srv = rv.get("server")
    if srv and srv["code"]:
        line += f" (server: {srv['code']})"
    elif srv and srv["num_ctx"] is not None:
        line += f" (server {srv['num_ctx']})"
    if rv.get("thinking") == P.THINKING_OFF:            # 1.5.8 R1 (on: the line of before)
        line += " · thinking off"
    if rv.get("size_ratio") not in (None, defaults.LOCAL_REVIEW_SIZE_RATIO):
        line += f" · size ratio {rv['size_ratio']:g}"
    line += f" · {len(rv['steps'])} seats · smoke " + (("ok" if sm.get("ok") else f"failed ({sm.get('code') or sm.get('end')})")
                                                       + f" {sm.get('at')} (CLI {sm.get('cli_version')})" if sm else "none")
    if sm and sm.get("thinking_tokens") is not None:
        line += f" · smoke thinking {sm.get('thinking') or P.THINKING_ON}: {sm['thinking_tokens']} tokens"
        if sm.get("thinking_chars") is not None:        # 1.5.8 T: the blocks of its stream, and by what means
            line += f", {sm.get('thinking_blocks')} blocks / {sm['thinking_chars']} chars"
        if sm.get("thinking_means"):
            line += f" ({sm['thinking_means']})"
    if rv.get("stale"):
        line += f" — {rv['stale']}"
    return line


def _steps_arg(value):
    """1.5.8 R3: --steps `a,b` → [a, b] (None when not given); setup_review checks them (check_review)."""
    if value is None:
        return None
    return [v.strip() for v in value.split(",") if v.strip()]


def _cli_version_or_none(environ):
    try:
        return session.cli_version("claude", environ)
    except session.SessionError:
        return None


# --- the evaluation set (§3) ---------------------------------------------------------------------------------------------

EVAL_TASKS = ("issue-story", "run-failure-kind")
KIND_FIELD = {"run-failure-kind": "kind"}


def _case_id(job):
    owner, name = pathsmod.split_repo(job["repo"])
    return "__".join(str(x) for x in (owner, name, job["issue"], job.get("step"), job.get("attempt")) if x is not None)


def out_dir_ok(home, path):
    path = os.path.realpath(os.path.abspath(os.path.expanduser(path)))
    records = os.path.realpath(os.path.join(home, "records"))
    if path == records or path.startswith(records + os.sep):
        raise Refused(f"not inside the engine records: {path}")
    return path


def build_set(home, environ, task, out, now, repos=None, limit=None, since=None):
    """`llm eval-set build`: the inputs of `task` frozen from the records into <out>/cases/<id>.json — the answer
    (`expected`) empty for a person to fill (C1: the rule's kind where the rules know it). An existing case is kept
    (its answer too). Returns (written, kept)."""
    out = out_dir_ok(home, out)
    jobs, docs = find_jobs(home, environ, [task], now, repos=repos, repo_on=lambda row: True, include_ruled=True,
                           since=since or "2000-01-01")
    heads = {}
    if task == "issue-story":
        for j in jobs:
            heads[(j["repo"], j["issue"])] = T.issue_head(
                feedmod.issue_doc(home, j["repo"], j["issue"], {"HOME": (environ or {}).get("HOME")}, True)["data"])
    cases = os.path.join(out, "cases")
    fsafe.make_dirs(cases)
    written = kept = 0
    for j in jobs[: limit or None]:
        path = os.path.join(cases, _case_id(j) + ".json")
        if os.path.exists(path):
            kept += 1
            continue
        rule = j.get("rule")
        case = {"format": 1, "id": _case_id(j), "task": task, "repo": j["repo"], "issue": j["issue"],
                "step": j.get("step"), "attempt": j.get("attempt"), "input": j["input"],
                "head": heads.get((j["repo"], j["issue"])), "rule": rule,
                "expected": ({"kind": rule} if rule and rule != "unknown" else None), "note": ""}
        fsafe.write_bytes(path, (json.dumps(case, ensure_ascii=False, indent=1) + "\n").encode(), mode=0o600)
        written += 1
    return written, kept


def _p95(xs):
    xs = sorted(x for x in xs if isinstance(x, (int, float)))
    return xs[max(0, math.ceil(0.95 * len(xs)) - 1)] if xs else None


def evaluate(home, environ, task, set_dir, runs, cfg, client, now, wallclock=time.time):
    """`llm eval`: every case of the set `runs` times, no cache; the scores (§3) and every answer under
    <set>/runs/<ts>/. Holds the worker and heavy-run locks for the whole run (Refused when either is held)."""
    set_dir = out_dir_ok(home, set_dir)
    cdir = os.path.join(set_dir, "cases")
    try:
        names = sorted(f for f in os.listdir(cdir) if f.endswith(".json"))
    except FileNotFoundError:
        raise Refused(f"no cases in {cdir} (engine.py llm eval-set build)") from None
    cases = []
    for f in names:
        with open(os.path.join(cdir, f), encoding="utf-8") as fh:
            c = json.load(fh)
        if c.get("task") == task:
            cases.append(c)
    if not cases:
        raise Refused(f"no {task} case in {cdir}")
    try:
        digest = client.model_digest()
    except L.LlmError as e:
        raise Refused(f"{e.code}: {e.detail}") from None
    try:
        wfd = take(worker_lock(home), home, {"pid": os.getpid(), "at": store.now_ts(wallclock()), "eval": task})
    except Busy:
        raise Refused("another local model worker runs (worker.lock)") from None
    rows = []
    try:
        try:
            hfd = take(pathsmod.heavy_run_lock(home), home)
        except Busy:
            raise Refused("the heavy-run lock is held (an engine or a repository command runs)") from None
        try:
            for run in range(1, runs + 1):
                for c in cases:
                    row = {"case": c["id"], "run": run, "output": None, "problems": [], "code": None, "wall_ms": None}
                    try:
                        reply = client.chat(T.prompt_text(task), c["input"], T.task_schema(task), cfg["num_ctx"],
                                            T.TASKS[task]["num_predict"], defaults.LOCAL_LLM_KEEP_ALIVE)
                        row.update(output=reply.output, wall_ms=reply.wall_ms, timings=reply.timings)
                        row["problems"] = T.check(task, reply.output, c["input"])
                        row["code"] = "check:" + row["problems"][0] if row["problems"] else None
                    except L.LlmError as e:
                        row["code"] = e.code
                    rows.append(row)
        finally:
            try:
                client.unload()
            except L.LlmError:
                pass
            let_go(hfd)
    finally:
        let_go(wfd)
    summary = score(task, cases, rows, runs)
    summary.update(model=cfg["model"], model_digest=digest, prompt_sha=T.prompt_sha(task), at=store.now_ts(now))
    rdir = os.path.join(set_dir, "runs", time.strftime("%Y%m%dT%H%M%SZ", time.gmtime(now)))
    fsafe.make_dirs(rdir)
    fsafe.write_bytes(os.path.join(rdir, "results.jsonl"),
                      "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows).encode(), mode=0o600)
    fsafe.write_bytes(os.path.join(rdir, "summary.json"),
                      (json.dumps(summary, ensure_ascii=False, indent=1) + "\n").encode(), mode=0o600)
    if task == "issue-story":
        md = [f"# issue-story — {summary['at']} · {cfg['model']}", ""]
        for c in cases:
            md += [f"## {c['id']}", "", f"- head: {c.get('head') or ''}"]
            md += [f"- run {r['run']}: " + ((r["output"] or {}).get("story") or "") + (f" — **{r['code']}**" if r["code"]
                                                                                    else "")
                   for r in rows if r["case"] == c["id"]]
            md.append("")
        fsafe.write_bytes(os.path.join(rdir, "stories.md"), "\n".join(md).encode(), mode=0o600)
    return summary, rdir


def score(task, cases, rows, runs):
    """The §3 numbers of one evaluation: check pass rate, p95, and for a kind task accuracy (every case with an
    answer; the model's share = the cases the rules leave unknown), the rules' accuracy, evidence lines kept as
    they are, and how often a case's kind changed between runs."""
    calls = len(rows)
    passed = [r for r in rows if r["code"] is None]
    out = {"task": task, "cases": len(cases), "runs": runs, "calls": calls,
           "check_pass": round(len(passed) / calls, 3) if calls else None,
           "codes": {}, "wall_p95_ms": _p95([r["wall_ms"] for r in rows])}
    for r in rows:
        if r["code"]:
            out["codes"][r["code"]] = out["codes"].get(r["code"], 0) + 1
    field = KIND_FIELD.get(task)
    if not field:
        return out
    by = {c["id"]: c for c in cases}
    answered = [r for r in rows if (by[r["case"]].get("expected") or {}).get(field)]
    model_share = [r for r in answered if by[r["case"]].get("rule") in (None, "unknown")]

    def acc(rs):
        return round(sum(1 for r in rs if r["code"] is None and r["output"][field] == by[r["case"]]["expected"][field])
                     / len(rs), 3) if rs else None
    ruled = [c for c in cases if c.get("rule") not in (None, "unknown") and (c.get("expected") or {}).get(field)]
    with_out = [r for r in rows if r["output"]]
    flips = 0
    for c in cases:
        kinds = {r["output"][field] for r in rows if r["case"] == c["id"] and r["output"]}
        flips += len(kinds) > 1
    out.update(accuracy=acc(answered), accuracy_model_share=acc(model_share), answered_cases=len(
        {r["case"] for r in answered}), model_share_cases=len({r["case"] for r in model_share}),
        rule_accuracy=round(sum(1 for c in ruled if c["rule"] == c["expected"][field]) / len(ruled), 3) if ruled
        else None,
        evidence_exact=round(sum(1 for r in with_out if "evidence-not-in-input" not in r["problems"]
                                 and "no-evidence" not in r["problems"]) / len(with_out), 3) if with_out else None,
        flip_rate=round(flips / len(cases), 3) if cases else None)
    return out


# --- the command -------------------------------------------------------------------------------------------------------------

def add_parsers(sub, repo_type, issue_type, parser_class):
    """engine.py llm … (cli registers; the parsing stays here with the command)."""
    lm = sub.add_parser("llm", help="1.3.0 L1: the local model (Ollama on this machine) — summaries and closed-value "
                                    "classifications shown beside the records, never a judgement (exit 0, 2 bad "
                                    "arguments, 4 refused / off)").add_subparsers(dest="action", required=True,
                                                                                  parser_class=parser_class)

    def hidden(x):
        x.add_argument("--home", help=argparse.SUPPRESS)
        x.add_argument("--now", type=feedmod._now, help=argparse.SUPPRESS)
        return x
    x = hidden(lm.add_parser("status", allow_abbrev=False, help="the machine settings, the server, the model, the "
                                                                "repositories' switch, the cache, the calls"))
    x.add_argument("--json", action="store_true", help="one JSON object")
    x = hidden(lm.add_parser("setup", allow_abbrev=False, help="check the model on the loopback server and write "
                                                               "<engine home>/llm.json (enabled)"))
    x.add_argument("--model", help=f"default {defaults.LOCAL_LLM_MODEL} (with --review: {defaults.LOCAL_REVIEW_MODEL})")
    x.add_argument("--base-url", help=f"default {defaults.LOCAL_LLM_BASE_URL} (a loopback address only)")
    x.add_argument("--review", action="store_true",
                   help="1.5.6 L2: the review model instead (a Modelfile with PARAMETER num_ctx "
                        f"{defaults.LOCAL_REVIEW_NUM_CTX_MIN}–{defaults.LOCAL_REVIEW_NUM_CTX_MAX}): its num_ctx and one "
                        "smoke session (provider local, under the heavy-run lock) → llm.json `review`")
    x.add_argument("--no-smoke", action="store_true", help="with --review: no smoke session (the last one stays)")
    x.add_argument("--steps", metavar="STEP[,STEP…]",
                   help="1.5.8 R3: with --review — the seats llm.json review.steps names, some of "
                        f"{', '.join(defaults.LOCAL_STEPS)} (default: the block's; a new one: the review seats)")
    x.add_argument("--thinking", choices=defaults.LOCAL_REVIEW_THINKINGS,
                   help="1.5.8 R1, with --review: review.thinking of the local sessions (default: the set value; a new "
                        f"block {defaults.LOCAL_REVIEW_THINKING}) — the smoke runs with it and counts its thinking tokens")
    x.add_argument("--size-ratio", type=float, metavar="R",
                   help="1.5.8 R1, with --review: review.size_ratio — a local session starts when its estimated input "
                        f"is ≤ R × num_ctx ({defaults.LOCAL_REVIEW_SIZE_RATIO_RANGE[0]}–"
                        f"{defaults.LOCAL_REVIEW_SIZE_RATIO_RANGE[1]}; default: the set value, a new block "
                        f"{defaults.LOCAL_REVIEW_SIZE_RATIO})")
    x = hidden(lm.add_parser("run", allow_abbrev=False, help="one batch now, under the heavy-run rules"))
    x.add_argument("--task", action="append", choices=[t for t, s in T.TASKS.items() if s["built"]],
                   help="one each (default: the tasks on in the settings)")
    x.add_argument("--repo", type=repo_type, help="owner/name")
    x.add_argument("--issue", type=issue_type, help="with --repo")
    x.add_argument("--limit", type=int, help="calls at most (never above batch_max_calls)")
    x.add_argument("--dry-run", action="store_true", help="list the due work, call nothing")
    x = hidden(lm.add_parser("worker", allow_abbrev=False, help="keep the work done: one turn every --interval seconds "
                                                                "(one worker per engine home, <home>/llm/worker.pid); "
                                                                "ends after --idle-exit minutes without a call"))
    x.add_argument("--interval", type=float, default=WORKER_INTERVAL_S, help=f"seconds (default {WORKER_INTERVAL_S})")
    x.add_argument("--idle-exit", type=float, default=WORKER_IDLE_EXIT_MIN,
                   help=f"minutes (default {WORKER_IDLE_EXIT_MIN}; 0 = never)")
    x.add_argument("--detach", action="store_true", help="run in the background (<home>/llm/worker.log, worker.rc); "
                                                         "nothing when a worker already runs")
    x = hidden(lm.add_parser("eval", allow_abbrev=False, help="the evaluation set's every case --runs times (no "
                                                              "cache); scores and answers in <set>/runs/<ts>/"))
    x.add_argument("--task", required=True, choices=EVAL_TASKS)
    x.add_argument("--set", required=True, metavar="DIR")
    x.add_argument("--runs", type=int, default=3)
    x = hidden(lm.add_parser("eval-set", allow_abbrev=False, help="freeze the inputs of the records into an "
                                                                  "evaluation set (answers left empty)"))
    x.add_argument("what", choices=("build",))
    x.add_argument("--task", required=True, choices=EVAL_TASKS)
    x.add_argument("--out", required=True, metavar="DIR")
    x.add_argument("--repo", action="append", type=repo_type, help="owner/name (one each; default every repository)")
    x.add_argument("--limit", type=int)
    x.add_argument("--since", metavar="YYYY-MM-DD", help="Issues changed on or after this day (default: all)")
    return lm


def run_cli(args, environ, out, plugin_root=None, client_factory=client_of, clock=time.monotonic, smoke=None,
            cli_version=None):
    """engine.py llm … (`smoke` / `cli_version`: test seams of `setup --review` / `status`)."""
    try:
        home = feedmod.home_of(args, environ)
        now = args.now if args.now is not None else time.time()
        if args.action == "status":
            rep = status_report(home, environ, now, client_factory,
                                cli_version=cli_version or functools.partial(_cli_version_or_none, environ))
            out.write(json.dumps(rep, indent=1, sort_keys=True) + "\n" if args.json else format_status(rep))
            return EXIT_OK
        if args.action == "setup" and args.review:                      # 1.5.6 L2 A3
            if args.no_smoke:
                smoke = None
            elif smoke is None:
                if plugin_root is None:
                    raise Refused("the smoke session needs the plugin root (run it through engine.py)")
                smoke = functools.partial(run_smoke, plugin_root=plugin_root)
            try:
                r = setup_review(home, environ, args.model, args.base_url, now, client_factory, smoke,
                                 steps=_steps_arg(args.steps), thinking=args.thinking, size_ratio=args.size_ratio)
            except Refused as e:
                out.write(f"refused: {e}\n")
                return EXIT_REFUSED
            sm = r.get("smoke") or {}
            out.write(f"local review model on: {r['model']} (digest {(r['model_digest'] or '')[:12]}, num_ctx "
                      f"{r['num_ctx']}) at {r['base_url']} — {T.config_path(home)}\n"
                      + f"thinking {r['thinking']} · size ratio {r['size_ratio']:g}\n"
                      + (f"smoke: ok in {sm.get('duration_s')}s, {sm.get('turns')} turns, prompt ≤ "
                         f"{sm.get('prompt_tokens_max')} tokens, thinking {sm.get('thinking_tokens')} tokens · "
                         f"{sm.get('thinking_blocks')} blocks · {sm.get('thinking_chars')} chars"
                         + (f" (relay: {sm['relay'].get('disabled')}/{sm['relay'].get('requests')} requests "
                            "disabled)" if isinstance(sm.get("relay"), dict) else "")
                         + f" (CLI {sm.get('cli_version')})\n" if sm.get("ok")
                         else "smoke: not run (--no-smoke) — the review model is ineligible until one passes\n"
                         if not sm else "")
                      + f"seats: {', '.join(r['steps'])}\n"
                      + "used by `engine.py replay run --variant provider:local`; an engine run gives it "
                        f"{', '.join(defaults.LOCAL_RUN_STEPS)} first when features.local-test-cases is on and "
                        "review.steps has it (1.5.11 R2)\n")
            return EXIT_OK
        if args.action == "setup":
            if args.steps is not None:
                raise Refused("--steps goes with --review (the seats of the local review model)")
            if args.thinking is not None or args.size_ratio is not None:      # 1.5.8 R1: the review sessions' only
                out.write("refused: --thinking / --size-ratio go with --review (the local review sessions')\n")
                return EXIT_REFUSED
            cfg = setup(home, environ, args.model, args.base_url, now, client_factory)
            out.write(f"local model on: {cfg['model']} (digest {cfg['model_digest'][:12]}) at {cfg['base_url']}, "
                      f"Ollama {cfg['ollama_version']} — {T.config_path(home)}\n"
                      f"a repository sends its records' texts only with features.{SWITCH} on\n")
            return EXIT_OK
        if args.action == "eval-set":
            written, kept = build_set(home, environ, args.task, args.out, now, args.repo, args.limit, args.since)
            out.write(f"{args.task}: {written} cases written, {kept} kept — {os.path.join(out_dir_ok(home, args.out), 'cases')}\n")
            return EXIT_OK
        cfg, why = machine(home, environ)
        if cfg is None:
            raise Refused(f"off: {why}")
        if args.action == "worker":
            if args.interval <= 0 or args.idle_exit < 0:
                raise Refused("--interval must be above 0 and --idle-exit 0 or more")
            if args.detach:
                pid, started = ensure_worker(home, environ, plugin_root, args.interval, args.idle_exit)
                out.write(f"local model worker {'started' if started else 'already running'} (pid {pid})\n")
                return EXIT_OK
            return worker(home, environ, out, args.interval, args.idle_exit * 60, client_factory, clock=clock)
        if args.action == "eval":
            if args.runs < 1:
                raise Refused("--runs must be 1 or more")
            summary, rdir = evaluate(home, environ, args.task, args.set, args.runs, cfg, client_factory(cfg, environ),
                                     now)
            out.write(json.dumps(summary, ensure_ascii=False, indent=1) + "\n" + f"answers: {rdir}\n")
            return EXIT_OK
        if args.action == "run":
            if args.issue is not None and not args.repo:
                raise Refused("--issue needs --repo")
            tasks = args.task or [t for t in T.TASKS if T.task_on(cfg, t)]
            return run_once(home, environ, cfg, tasks, now, out, client_factory, repos=[args.repo] if args.repo
                            else None, issue=args.issue, limit=args.limit, dry_run=args.dry_run, clock=clock)
    except (Refused, feedmod.Refused, fsafe.UnsafePath, ValueError, OSError) as e:
        out.write(f"refused: {e}\n")
        return EXIT_REFUSED
    return EXIT_USAGE


def turn(home, environ, cfg, tasks, now, client_factory=client_of, repos=None, issue=None, limit=None,
         clock=time.monotonic, repo_on=None):
    """One turn of work: find it, one batch, prune. Returns the batch report and the pruned count."""
    jobs, doc = find_jobs(home, environ, tasks, now, cfg["since_days"], repos, issue, repo_on)
    active = bool(doc["data"]["active"]) or any(s["running"] for s in doc["data"]["sprints"])
    rep = run_batch(home, environ, cfg, jobs, client_factory(cfg, environ), now, active, limit, clock)
    rep["pruned"] = prune(home, cfg, now)
    prune_requests(home, T.read_config(home)[0] or cfg, now)
    return rep


def report_line(rep):
    if rep["skipped"]:
        line = f"skipped: {rep['skipped']}"
    else:
        line = (f"calls {rep['calls']} of {rep['planned']}: ok {rep['ok']} · fallback {rep['fallback']}"
                + (f" ({', '.join(f'{k} {v}' for k, v in sorted(rep['codes'].items()))})" if rep["codes"] else "")
                + (f" · stopped: {rep['stopped']}" if rep["stopped"] else "")
                + f" · model {'unloaded' if rep['unloaded'] else 'left loaded'}")
    return line + "\n" + (f"pruned {rep['pruned']} stale cache entries\n" if rep.get("pruned") else "")


def run_once(home, environ, cfg, tasks, now, out, client_factory=client_of, repos=None, issue=None, limit=None,
             dry_run=False, clock=time.monotonic, repo_on=None):
    """`llm run`: one turn (or the list of the due work with dry_run)."""
    if dry_run:
        jobs, _ = find_jobs(home, environ, tasks, now, cfg["since_days"], repos, issue, repo_on)
        todo = [j for j in keyed(jobs, cfg, cfg.get("model_digest")) if due(home, j, now)]
        for j in todo:
            out.write(f"{j['task']} {j['repo']}#{j['issue']}" + (f" {j['step']}/{j['attempt']}" if j["step"] else "")
                      + f" {j['key'][:12]}\n")
        out.write(f"due: {len(todo)} (keys of model digest {str(cfg.get('model_digest'))[:12]}; nothing called)\n")
        return EXIT_OK
    out.write(report_line(turn(home, environ, cfg, tasks, now, client_factory, repos, issue, limit, clock, repo_on)))
    return EXIT_OK


# --- the worker (1.3.0 L6) ------------------------------------------------------------------------------------------------

WORKER_INTERVAL_S, WORKER_IDLE_EXIT_MIN = T.WORKER_INTERVAL_S, T.WORKER_IDLE_EXIT_MIN
EXIT_LOCKED = 3
"""llm worker: another worker of this engine home lives (worker.pid is held)."""


def worker(home, environ, out, interval=WORKER_INTERVAL_S, idle_exit_s=WORKER_IDLE_EXIT_MIN * 60,
           client_factory=client_of, sleep=time.sleep, wallclock=time.time, clock=time.monotonic, max_ticks=None,
           repo_on=None):
    """`llm worker`: one per engine home (worker.pid held for its life). Every `interval` seconds one turn (the same
    rules as `llm run`); ends when the machine's local model is off, or when no call was made for `idle_exit_s`
    (0: never), or after `max_ticks` (tests)."""
    try:
        fd = take(T.worker_pid_path(home), home, {"pid": os.getpid(), "at": store.now_ts(wallclock())})
    except Busy:
        w = T.lock_holder(T.worker_pid_path(home)) or {}
        out.write(f"locked: a local model worker (pid {w.get('pid')}) runs for this engine home\n")
        return EXIT_LOCKED
    try:
        idle_since, ticks = None, 0
        while True:
            now = wallclock()
            cfg, why = machine(home, environ)
            if cfg is None:
                out.write(f"{store.now_ts(now)} off: {why} — stopped\n")
                return EXIT_OK
            rep = turn(home, environ, cfg, [t for t in T.TASKS if T.task_on(cfg, t)], now, client_factory,
                       clock=clock, repo_on=repo_on)
            out.write(f"{store.now_ts(now)} " + report_line(rep))
            out.flush()
            if rep["calls"]:
                idle_since = None
            elif idle_since is None:
                idle_since = now
            if idle_exit_s and idle_since is not None and now - idle_since >= idle_exit_s:
                out.write(f"{store.now_ts(now)} no call for {int((now - idle_since) // 60)} minutes — stopped\n")
                return EXIT_OK
            ticks += 1
            if max_ticks is not None and ticks >= max_ticks:
                return EXIT_OK
            sleep(interval)
    finally:
        let_go(fd)


def ensure_worker(home, environ, plugin_root, interval=WORKER_INTERVAL_S, idle_exit=WORKER_IDLE_EXIT_MIN, spawn=None):
    """A live worker of this engine home, or a detached new one (lifecycle.spawn_detached; worker.log / worker.rc in
    <home>/llm). Returns (pid, started)."""
    w = T.lock_holder(T.worker_pid_path(home))
    if w:
        return w.get("pid"), False
    args, log, rc, cwd = T.worker_start(home, interval, idle_exit)
    fsafe.make_dirs(cwd, root=home)
    env = dict(environ, **{pathsmod.ENV_ENGINE_HOME: home})
    pid = (spawn or lifecycle.spawn_detached)(lifecycle.engine_argv(plugin_root, args), log, rc, env=env, cwd=cwd)
    return pid, True
