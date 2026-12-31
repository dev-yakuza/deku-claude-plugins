"""The local model in an engine run — 1.5.11 R2 (ops/v1511-r-report.md; the user's decision of 12-30; the shape of
v153/l2-local-llm-stage2-design.md §3.2–§3.6, narrowed to the writer seat).

A seat of defaults.LOCAL_RUN_STEPS (local-seats.json `engine_run`: test-cases) runs on this machine's review model
first when features.local-test-cases is on and llm.json `review` is fit for it; whatever goes wrong, its trace is
undone and the Claude session of before runs in the same attempt — no question, no extra attempt, no change of the
step's judgment. The driver (_local_seat) reaches the local model through this module alone (test_contracts).

  plan       before the session: None — the switch off or not such a seat: the run of before, nothing recorded — or a
             Plan, ready (`skip` None) or skipped (`skip` = (code, why), SKIP_CODES: Claude at once). Cheap checks
             first (llm.json, steps, num_ctx in LOCAL_RUN_NUM_CTX_RANGE, the smoke, sticky, the Issue's local time),
             then the size (localprovider.estimate_input ≤ review.size_ratio × num_ctx), then the server (its model,
             the smoke's digest) — an absent server never waits
  hold       the heavy-run lock taken at once (LOCAL_RUN_LOCK_WAIT_S 0: held → Skip lock-busy, Claude runs), no other
             model loaded on the server (busy-model), the CLI's config folder, the thinking relay; the model unloaded
             at the end, before the lock goes
  verdict    after the local session: None — its answer is the attempt's — or the fallback code (FALLBACK_CODES):
             overflow, runaway, its own time limit, no output, a session error, no result, not done, no document,
             the seat's check script (ac-coverage) not passing in the worktree
  snapshot / revert   the worktree before the local session / back to it (the seat's document and any new file)
  set_aside  the local session's files into runs/<step>/<n>/local/ (the Claude session writes its own)
  record / count      facts.local_try of the attempt / state.steps[].local counters (status, digest, metrics)

Layer: L4 (beside the driver, which imports it; it imports no driver). Standard library only.
"""

import contextlib
import os
import stat

from . import (codes, defaults, features, fsafe, gitops, llmtasks, localllm, localprovider, paths as pathsmod,
               runner as runnermod)

SWITCH = "local-test-cases"
PROVIDER = localprovider.PROVIDER
ANSWERED, FALLBACK, SKIPPED = "answered", "fallback", "skipped"
RESULTS = (ANSWERED, FALLBACK, SKIPPED)

# before the start — Claude at once, nothing to undo
CODE_OFF = "off"                              # GLD_LLM=off
CODE_CONFIG = "llm-config"                    # no llm.json review block, a bad one, enabled false
CODE_STEP = localprovider.CODE_STEP           # the seat is not in review.steps
CODE_NUM_CTX = "num-ctx"                      # num_ctx unknown or outside LOCAL_RUN_NUM_CTX_RANGE
CODE_SMOKE = localprovider.CODE_SMOKE         # no passed smoke for this CLI version / model digest / thinking
CODE_STICKY = "sticky"                        # this step of the Issue fell back once already
CODE_ISSUE_CAP = "issue-time-cap"             # the Issue's local seconds reached review.issue_local_max_s
CODE_SIZE = localprovider.CODE_SIZE           # estimated input > review.size_ratio × num_ctx
CODE_SERVER = "server-down"                   # the loopback server did not answer
CODE_NO_MODEL = "no-model"                    # the server has no review model
CODE_BUSY_MODEL = "busy-model"                # another model is loaded on the server
CODE_LOCK = "lock-busy"                       # the heavy-run lock is held (never waited for)
CODE_START = "start-error"                    # a file / git error before the session spawned (worktree, config dir)
SKIP_CODES = (CODE_OFF, CODE_CONFIG, CODE_STEP, CODE_NUM_CTX, CODE_SMOKE, CODE_STICKY, CODE_ISSUE_CAP, CODE_SIZE,
              CODE_SERVER, CODE_NO_MODEL, CODE_BUSY_MODEL, CODE_LOCK, CODE_START)

# after the start — its trace undone, the Claude session in the same attempt
CODE_OVERFLOW = localprovider.CODE_OVERFLOW   # a turn's prompt ≥ 0.95 × num_ctx (or the server cut it at num_ctx)
CODE_RUNAWAY = localprovider.CODE_RUNAWAY     # a turn's output above the seat's limit
CODE_TIMEOUT = "timeout"                      # its own wall clock (min(review.wall_clock_s, LOCAL_RUN_WALL_CLOCK_S))
CODE_NO_OUTPUT = "no-output"                  # review.no_output_s without a stream event
CODE_SESSION = "session-error"                # the session ended in an error (or its budget)
CODE_NO_RESULT = "no-result"                  # no structured result
CODE_NOT_DONE = "not-done"                    # a result whose status is not done (a local block is not trusted)
CODE_NO_FILE = "no-output-file"               # the seat's document is not there
CODE_CHECK = "check-failed"                   # the seat's check script did not pass in the worktree
CODE_REFUSED = "local-refused"                # render / session refused the local session
CODE_LOCAL_ERROR = "local-error"              # a file / git error after the session started (its trace undone)
FALLBACK_CODES = (CODE_OVERFLOW, CODE_RUNAWAY, CODE_TIMEOUT, CODE_NO_OUTPUT, CODE_SESSION, CODE_NO_RESULT,
                  CODE_NOT_DONE, CODE_NO_FILE, CODE_CHECK, CODE_REFUSED, CODE_LOCAL_ERROR)

SET_ASIDE_FILES = ("stream.jsonl", "stderr.log", "settings.json")
"""session.STREAM_FILE / STDERR_FILE / SETTINGS_FILE — what run_session writes in the attempt folder (it refuses a
folder that has them: the Claude session after a fallback needs them gone)."""
WHY_MAX = 300


class Skip(Exception):
    """The local try does not start (code of SKIP_CODES, a short why)."""

    def __init__(self, code, why):
        super().__init__(f"{code}: {why}")
        self.code = code
        self.why = str(why)[:WHY_MAX]


class Plan:
    """One seat's local try: `step`, `issue`, `review` (llm.json's, checked), `digest` (the server's model digest),
    `estimate` ({bytes, tokens, limit, num_ctx, ratio, docs}), `skip` (code, why) or None (ready)."""

    def __init__(self, step, issue, review=None, digest=None, estimate=None, skip=None):
        self.step, self.issue, self.review, self.digest, self.estimate, self.skip = \
            step, issue, review, digest, estimate, skip

    @property
    def model(self):
        return (self.review or {}).get("model")

    def limits(self):
        """The local session's own limits: its wall clock at most LOCAL_RUN_WALL_CLOCK_S (llm.json may lower it)."""
        r = self.review
        return {"wall_clock_s": int(min(r["wall_clock_s"], defaults.LOCAL_RUN_WALL_CLOCK_S)),
                "no_output_s": int(r["no_output_s"])}

    def local_input(self):
        """render.RenderInput `local` (before the relay): base_url, model, num_ctx, thinking, model_digest."""
        r = self.review
        return {"base_url": r["base_url"], "model": r["model"], "num_ctx": r["num_ctx"], "thinking": r["thinking"],
                **({"model_digest": self.digest} if isinstance(self.digest, str) and self.digest else {})}

    def document(self):
        """The seat's one document, relative to the worktree (defaults.LOCAL_WRITER_OUTPUTS)."""
        return defaults.LOCAL_WRITER_OUTPUTS[self.step].replace("{issue}", str(self.issue))


def _skipped(step, issue, code, why, review=None, estimate=None):
    return Plan(step, issue, review=review, estimate=estimate, skip=(code, str(why)[:WHY_MAX]))


def doc_bytes(worktree, inputs):
    """The bytes of the worktree documents among a session's inputs (localprovider.worktree_inputs) as they are now —
    a missing or non-regular file counts 0 (the session does not read it either)."""
    total = 0
    for rel in localprovider.worktree_inputs(inputs):
        try:
            st = os.lstat(os.path.join(worktree, rel))
        except OSError:
            continue
        if stat.S_ISREG(st.st_mode):
            total += st.st_size
    return total


def issue_seconds(steps):
    """The local seconds every step of the Issue spent so far (state.steps[].local.seconds)."""
    return sum(float((s.get("local") or {}).get("seconds") or 0) for s in steps or () if isinstance(s, dict))


def plan(config, step, issue, environ, engine_home, cli_version, instruction, system_prompt, in_dir, worktree,
         inputs, steps):
    """None when an engine run has no local try for `step` (features.local-test-cases off, or not a seat of
    LOCAL_RUN_STEPS) — else a Plan, ready or skipped (module docstring). `steps` = state.steps (sticky, the Issue's
    local time). Reads llm.json, the worktree's input documents and the server's model list; starts nothing."""
    if step not in defaults.LOCAL_RUN_STEPS or not features.enabled(config, SWITCH):
        return None
    if localprovider.env_off(environ):
        return _skipped(step, issue, CODE_OFF, f"{localprovider.ENV_SWITCH}=off")
    review, why = llmtasks.review_settings(engine_home, environ)
    if review is None:
        return _skipped(step, issue, CODE_CONFIG, why)
    if step not in review["steps"]:
        return _skipped(step, issue, CODE_STEP, f"{step} is not in llm.json review.steps", review)
    lo, hi = defaults.LOCAL_RUN_NUM_CTX_RANGE
    n = review.get("num_ctx")
    if not isinstance(n, int) or isinstance(n, bool) or not lo <= n <= hi:
        return _skipped(step, issue, CODE_NUM_CTX, f"review.num_ctx {n} is not within {lo}..{hi} (an engine run's "
                        "local window: the measured 64k)", review)
    stale = localprovider.smoke_stale(review, cli_version, None)
    if stale is not None:
        return _skipped(step, issue, CODE_SMOKE, stale, review)
    mine = next((s for s in steps or () if isinstance(s, dict) and s.get("id") == step), {})
    if int((mine.get("local") or {}).get("fallbacks") or 0) > 0:
        return _skipped(step, issue, CODE_STICKY, f"{step} fell back to Claude once in this Issue", review)
    spent = issue_seconds(steps)
    if spent >= review["issue_local_max_s"]:
        return _skipped(step, issue, CODE_ISSUE_CAP, f"{int(spent)} local seconds in this Issue ≥ "
                        f"review.issue_local_max_s {review['issue_local_max_s']}", review)
    got = localprovider.estimate_input(instruction, system_prompt, in_dir, doc_bytes(worktree, inputs))
    ratio = review["size_ratio"]
    est = {"bytes": got["bytes"], "tokens": got["tokens"], "limit": int(ratio * n), "num_ctx": n, "ratio": ratio,
           "docs": got["docs"]}
    if not localprovider.size_eligible(got["tokens"], n, ratio):
        return _skipped(step, issue, CODE_SIZE, f"about {got['tokens']} tokens > {est['limit']} ({ratio:g} × num_ctx)",
                        review, est)
    client = localllm.Client(review["base_url"], review["model"], environ=environ)
    try:
        digest = client.model_digest()
    except localllm.LlmError as e:
        return _skipped(step, issue, CODE_NO_MODEL if e.code == "no-model" else CODE_SERVER, str(e), review, est)
    stale = localprovider.smoke_stale(review, cli_version, digest)
    if stale is not None:
        return _skipped(step, issue, CODE_SMOKE, stale, review, est)
    return Plan(step, issue, review=review, digest=digest, estimate=est)


class Held:
    """What hold() gives the session: `local` (RenderInput local, with the relay when thinking is off), `relay`
    (localllm.ThinkingRelay or None), `config_dir` (paths.local_config_dir), `waited_s`, `unload` (None until the
    end, then "ok" or the failure's code)."""

    def __init__(self, local, relay, config_dir, waited_s):
        self.local, self.relay, self.config_dir, self.waited_s = local, relay, config_dir, waited_s
        self.unload = None


@contextlib.contextmanager
def hold(p, engine_home, environ):
    """The machine's heavy-run lock for the local session (taken at once, else Skip lock-busy — an engine's run step,
    a replay or another local session has the machine), then the server's loaded models (another one → Skip
    busy-model; no answer → Skip server-down), the CLI's config folder, the relay (thinking off). At the end the model
    is unloaded (keep_alive 0) before the lock goes, whatever happened."""
    queue = runnermod.HeavyQueue(pathsmod.heavy_run_lock(engine_home))
    with contextlib.ExitStack() as stack:
        try:
            stack.enter_context(queue.hold(wait_s=defaults.LOCAL_RUN_LOCK_WAIT_S))
        except runnermod.RunnerError as e:          # HeavyBusy included: held, or the lock file is unusable
            raise Skip(CODE_LOCK, str(e)) from None
        client = localllm.Client(p.review["base_url"], p.model, environ=environ)
        try:
            others = [m for m in client.loaded() if not localllm.same_model(m, p.model)]
        except localllm.LlmError as e:
            raise Skip(CODE_SERVER, str(e)) from None
        if others:
            raise Skip(CODE_BUSY_MODEL, f"the server has {', '.join(sorted(others))[:200]} loaded")
        config_dir = localllm.ensure_config_dir(engine_home)
        held = None
        try:
            with localllm.session_local(p.local_input(), p.review["no_output_s"]) as (loc, relay):
                held = Held(loc, relay, config_dir, round(queue.waited, 1))
                yield held
        finally:
            try:
                client.unload()
                code = "ok"
            except localllm.LlmError as e:
                code = e.code
            if held is not None:
                held.unload = code


def verdict(sres, worktree, issue, step, plugin_root, environ):
    """(code, why, check) after the local session — code None: its answer is the attempt's. `check` = the seat's
    script result (runner.check_in_tree) when it ran (only for an answer that got that far)."""
    lo = getattr(sres, "local", None) or {}
    if lo.get("code") in localprovider.STREAM_CODES:
        return lo["code"], f"turn: prompt {lo.get('prompt_tokens_max')} / output {lo.get('output_tokens_max')} tokens", \
            None
    end = getattr(sres, "end", None)
    if end == codes.SessionEnd.WALL_CLOCK.value:
        return CODE_TIMEOUT, f"its own wall clock ran out ({end})", None
    if end == codes.SessionEnd.NO_OUTPUT.value:
        return CODE_NO_OUTPUT, "no stream event within review.no_output_s", None
    if end != codes.SessionEnd.COMPLETED.value:
        return CODE_SESSION, f"the session ended {end}", None
    st = getattr(sres, "structured", None)
    if not isinstance(st, dict):
        return CODE_NO_RESULT, "no structured result", None
    if st.get("status") != "done":
        return CODE_NOT_DONE, f"result status {str(st.get('status'))[:40]}", None
    doc = defaults.LOCAL_WRITER_OUTPUTS[step].replace("{issue}", str(issue))
    full = os.path.join(worktree, doc)
    try:
        st_ = os.lstat(full)
        there = stat.S_ISREG(st_.st_mode) and st_.st_size > 0
    except OSError:
        there = False
    if not there:
        return CODE_NO_FILE, f"{doc} was not written", None
    check = defaults.LOCAL_WRITER_CHECKS.get(step)
    if check is None:
        return None, None, None
    got = runnermod.check_in_tree(worktree, issue, check, plugin_root, environ)
    if got["result"] != "pass":
        return CODE_CHECK, f"{check} {got['result']}: " + " / ".join(got["lines"][:2]), got
    return None, None, got


# --- undoing a local session's trace -----------------------------------------------------------------------------

def snapshot(ctx, doc):
    """The worktree before the local session: its dirty paths (gitops.tree_state) and the seat's document's bytes
    (None: absent)."""
    return {"dirty": set(gitops.tree_state(ctx)["dirty_files"]), "doc": _read(ctx.work_tree, doc)}


def _read(wt, rel):
    full = os.path.join(wt, rel)
    try:
        fsafe.check_parents(full, root=wt)
        if os.path.islink(full) or not os.path.isfile(full):
            return None
        with open(full, "rb") as f:
            return f.read()
    except (OSError, fsafe.UnsafePath):
        return None


def revert(ctx, snap, doc):
    """The worktree back to `snap` (snapshot): every path that was clean before and is dirty now goes back to HEAD (a
    new file goes), the seat's document back to its bytes before. A path dirty before stays as it is now, and git's
    ignored files and empty folders are not seen — render lets the local session write the seat's document only, so
    neither is expected. → (paths put back, True when the tree's dirty set is the one before). Raises gitops.GitError / fsafe.UnsafePath / OSError (the caller stops nothing: it records it)."""
    wt = ctx.work_tree
    gone = []
    for p in sorted(set(gitops.tree_state(ctx)["dirty_files"]) - snap["dirty"] - {doc}):
        full = os.path.join(wt, p)
        fsafe.check_parents(full, root=wt)
        if gitops.git(ctx, "--literal-pathspecs", "ls-tree", "-z", "--name-only", "HEAD", "--", p).strip("\0"):
            gitops.git(ctx, "--literal-pathspecs", "checkout", "-q", "HEAD", "--", p)
        else:
            gitops.git(ctx, "--literal-pathspecs", "rm", "-q", "--cached", "--ignore-unmatch", "--", p)
            if os.path.islink(full) or os.path.isfile(full):
                os.unlink(full)
        gone.append(p)
    full = os.path.join(wt, doc)
    fsafe.check_parents(full, root=wt)
    if _read(wt, doc) != snap["doc"] or (snap["doc"] is None and os.path.lexists(full)):
        if snap["doc"] is None:
            if os.path.islink(full) or os.path.isfile(full):
                os.unlink(full)
        else:
            fsafe.write_bytes(full, snap["doc"], root=wt)
        gone.append(doc)
    return gone, set(gitops.tree_state(ctx)["dirty_files"]) == snap["dirty"]


def set_aside(attempt_dir, brief=None, result=None):
    """The local session's files (SET_ASIDE_FILES) moved into <attempt>/local/, with its brief and its result when
    given → the names moved (the folder is relative: LOCAL_RUN_DIR)."""
    d = os.path.join(attempt_dir, defaults.LOCAL_RUN_DIR)
    fsafe.make_dirs(d, root=attempt_dir)
    moved = []
    for name in SET_ASIDE_FILES:
        src, dst = os.path.join(attempt_dir, name), os.path.join(d, name)
        if os.path.lexists(src) and not os.path.islink(src) and not os.path.lexists(dst):
            os.rename(src, dst)
            moved.append(name)
    for name, obj in (("brief.json", brief), ("result.json", result)):
        if obj is not None:
            fsafe.write_json(os.path.join(d, name), obj, root=attempt_dir)
            moved.append(name)
    return moved


# --- what the records keep ---------------------------------------------------------------------------------------

def record(p, result, code=None, why=None, sres=None, held=None, check=None, reverted=None, set_aside_=None):
    """facts.local_try of the attempt (schemas/facts `local_try`): numbers, codes and one short why — no model text."""
    lo = getattr(sres, "local", None) if sres is not None else None
    rec = {"seat": p.step, "result": result, "code": code, "why": (str(why)[:WHY_MAX] if why else None),
           "model": p.model, "model_digest": p.digest, "estimate": p.estimate,
           "limits": p.limits() if p.review and result != SKIPPED else None,
           "duration_s": (round(float(sres.duration_s), 1)
                          if sres is not None and isinstance(getattr(sres, "duration_s", None), (int, float))
                          else None),
           "session": ({"end": getattr(sres, "end", None),
                        **{k: (lo or {}).get(k) for k in ("turns", "prompt_tokens_max", "output_tokens_max", "code")}}
                       if sres is not None else None),
           "check": ({"check": check["check"], "result": check["result"], "lines": list(check["lines"])[:5]}
                     if check else None),
           "lock_waited_s": held.waited_s if held is not None else None,
           "unload": held.unload if held is not None else None,
           "reverted": reverted, "set_aside": set_aside_}
    return rec


def count(step_state, rec, claude_usd=None):
    """state.steps[].local after one try: tried / answered / fallbacks / skipped, the codes of each kind, the local
    seconds, the Claude cost of the fallbacks (`claude_usd` — the session that took over)."""
    lo = step_state.setdefault("local", {})
    for k in ("tried", "answered", "fallbacks", "skipped"):
        lo.setdefault(k, 0)
    lo.setdefault("fallback_codes", {})
    lo.setdefault("skip_codes", {})
    lo.setdefault("seconds", 0.0)
    lo.setdefault("fallback_usd", 0.0)
    if rec["result"] == SKIPPED:
        lo["skipped"] += 1
        lo["skip_codes"][rec["code"]] = lo["skip_codes"].get(rec["code"], 0) + 1
        return lo
    lo["tried"] += 1
    lo["seconds"] = round(lo["seconds"] + float(rec.get("duration_s") or 0), 1)
    if rec["result"] == ANSWERED:
        lo["answered"] += 1
    else:
        lo["fallbacks"] += 1
        lo["fallback_codes"][rec["code"]] = lo["fallback_codes"].get(rec["code"], 0) + 1
    return lo


def add_fallback_cost(step_state, usd):
    """The Claude session that took over a fallen-back try: its cost into state.steps[].local.fallback_usd."""
    lo = step_state.get("local")
    if isinstance(lo, dict) and isinstance(usd, (int, float)) and not isinstance(usd, bool) and usd > 0:
        lo["fallback_usd"] = round(float(lo.get("fallback_usd") or 0) + float(usd), 6)


def brief_session(p, claude_session):
    """brief.session of the local try: the Claude session's with the review model, effort low, the local limits and
    provider local (schemas/brief: `provider`)."""
    lim = p.limits()
    return dict(claude_session, model=p.model, effort=defaults.LOCAL_REVIEW_EFFORT, wall_clock_s=lim["wall_clock_s"],
                no_output_s=lim["no_output_s"], resume=None, provider=localprovider.PROVIDER)


def log_data(rec):
    """data of the local-seat / local-fallback log line: codes and numbers only."""
    out = {k: rec[k] for k in ("seat", "result", "code", "duration_s") if rec.get(k) is not None}
    if rec.get("estimate"):
        out.update(tokens=rec["estimate"]["tokens"], limit=rec["estimate"]["limit"])
    return out
