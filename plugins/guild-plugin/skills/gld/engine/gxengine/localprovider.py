"""The local model as the server of a `claude -p` review session — 1.5.6 L2 A1 (v153/l2-local-llm-stage2-design.md §3.1).

Step 2 of the local model keeps the session path of every role: the same `claude -p` argv, `--settings`, sandbox,
tools and result schema. Only the server changes — ANTHROPIC_BASE_URL is a loopback Ollama (its Anthropic-compatible
path) — and the CLI gets a config folder of its own with no login. This module holds the values and the judgements
that needs; it sends nothing and starts nothing (the HTTP calls are localllm.Client's: show, unload):

  check_base_url   a loopback `http://host:port` (127.0.0.1 · ::1 · localhost) or ValueError — localllm's check too
  env_off          GLD_LLM=off (every local path off at once, as in step 1)
  session_env      what render.render_env adds after its scrub, for a provider-local session only (SESSION_ENV;
                   1.5.8 R1: and ENV_THINKING "0" when llm.json review.thinking is off — 1.5.8 T: the
                   CLI sends nothing for it to this model; the base URL is then the relay's)
  config_dir       <engine home>/llm/claude-config: the CLI's config folder of a local session (made 0700, no login)
  num_ctx_of       the context window of an /api/show answer (the Modelfile's PARAMETER num_ctx) — check_num_ctx
                   its range: the Anthropic-compatible path takes no per-request num_ctx, so the model's own is it
  estimate_tokens  a session's input size before it starts (bytes / 3.2 + the CLI's share) — size_eligible (§3.2)
  check_size_ratio 1.5.8 R1: llm.json review.size_ratio (0.5–0.8, default 0.6) — size_eligible's ratio
  estimate_input   1.5.8 R1: the one estimate of a local session — instruction + system prompt + in/ files + the
                   worktree documents among its inputs (worktree_inputs: they are read too, never counted before)
  StreamWatch      per-turn prompt / output tokens of a stream-json, line by line → context-overflow · runaway
                   (1.5.8 R3: runaway_tokens — the limit of the seat's one turn)
  thinking_tokens  1.5.8 R1: the thinking tokens a stream counted (its system/thinking_tokens events)
  thinking_seen    1.5.8 T: those tokens and the thinking blocks / characters of its assistant messages —
                   thinking_leaked: a thinking-off stream that shows thinking (the smoke fails, compare warns)
  thinking_off_body 1.5.8 T: a /v1/messages body with `thinking` disabled — what localllm.ThinkingRelay sends on
                   (relays_body: which requests); the CLI itself sends no such field for a model it does not know
  review_of        the `review` block of <engine home>/llm.json over its defaults, checked (check_review)

Layer: L1 (infra), standard library only. The run path (render, session) reaches the local model through this module
alone, and only as values: nothing here opens a connection (test_contracts).
"""

import json
import math
import os
import re
import urllib.parse

from . import defaults

PROVIDER = defaults.LOCAL_REVIEW_PROVIDER
ANTHROPIC = defaults.SESSION_PROVIDER
PROVIDERS = (ANTHROPIC, PROVIDER)
LOOPBACK = ("127.0.0.1", "::1", "localhost")
ENV_SWITCH = defaults.LOCAL_LLM_ENV

ENV_BASE_URL = "ANTHROPIC_BASE_URL"
ENV_AUTH_TOKEN = "ANTHROPIC_AUTH_TOKEN"
ENV_API_KEY = "ANTHROPIC_API_KEY"
ENV_NONESSENTIAL = "CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC"
SESSION_ENV = (ENV_BASE_URL, ENV_AUTH_TOKEN, ENV_API_KEY, ENV_NONESSENTIAL)
"""The names session_env sets — every one is on render's scrub list too (a parent's value never reaches a session)."""
ENV_THINKING = defaults.LOCAL_REVIEW_THINKING_OFF_ENV[0]
"""1.5.8 R1: the CLI's thinking budget — session_env sets it ("0") for thinking off. On render's scrub list too
(`*TOKEN*`): a parent's value reaches no session, so a local session's thinking is llm.json's alone."""
THINKING_ON, THINKING_OFF = defaults.LOCAL_REVIEW_THINKINGS
CODE_THINKING = "thinking-not-off"
"""1.5.8 R1: a smoke with thinking off whose stream still counted more than LOCAL_REVIEW_THINKING_OFF_MAX thinking
tokens — 1.5.8 T: or showed one thinking character (thinking_leaked) — the means does not reach this model; the review
model stays ineligible (smoke-stale)."""
THINKING_MEANS = defaults.LOCAL_REVIEW_THINKING_MEANS
"""1.5.8 T: how thinking off reaches the model today (the relay) — a thinking-off smoke records it; one without it (the
1.5.8 R1 smokes: the env alone, which passed counting 0 of a trivial prompt) is stale."""

CODE_OVERFLOW = "context-overflow"
CODE_RUNAWAY = "runaway"
CODE_SIZE = "ineligible-size"
CODE_STEP = "ineligible-step"
CODE_SMOKE = "smoke-stale"
STREAM_CODES = (CODE_OVERFLOW, CODE_RUNAWAY)
"""What StreamWatch finds in a running session (§3.2 시작 후): the engine stops it and its answer is not used."""

_NUM_CTX = re.compile(r"(?m)^\s*num_ctx\s+([0-9]+)\s*$")


def env_off(environ):
    """True when the environment turns the local model off (GLD_LLM=off) — step 1 and step 2 alike."""
    return str((environ or {}).get(ENV_SWITCH, "")).strip().lower() == "off"


def check_base_url(url):
    """The base URL `scheme://host:port` of a loopback Ollama address; ValueError for anything else (another host,
    user info, a path, a query)."""
    if not isinstance(url, str) or not url:
        raise ValueError("the local model address is empty")
    u = urllib.parse.urlsplit(url)
    if u.scheme != "http":
        raise ValueError(f"the local model address must be http://: {url!r}")
    if u.username or u.password or u.query or u.fragment or u.path not in ("", "/"):
        raise ValueError(f"the local model address is scheme://host:port only: {url!r}")
    host = u.hostname
    if host not in LOOPBACK:
        raise ValueError(f"the local model address must be a loopback one ({', '.join(LOOPBACK)}), not {host!r}")
    try:
        port = u.port or 11434
    except ValueError:
        raise ValueError(f"bad port in the local model address: {url!r}") from None
    return f"http://{'[' + host + ']' if ':' in host else host}:{port}"


def provider_of(value):
    """`anthropic` for None / "anthropic", `local` for "local"; ValueError for anything else."""
    if value is None:
        return ANTHROPIC
    if value not in PROVIDERS:
        raise ValueError(f"provider must be one of {', '.join(PROVIDERS)}, got {value!r}")
    return value


def check_thinking(value):
    """1.5.8 R1: "on" / "off" (llm.json review.thinking, RenderInput.local.thinking); ValueError otherwise."""
    if value not in defaults.LOCAL_REVIEW_THINKINGS:
        raise ValueError(f"thinking must be one of {', '.join(defaults.LOCAL_REVIEW_THINKINGS)}, got {value!r}")
    return value


def session_env(base_url, thinking=THINKING_ON):
    """{name: value} a provider-local session gets after the scrub (§3.1): the loopback server, a token Ollama
    ignores, an empty API key (no login is tried) and the CLI's non-essential traffic off. 1.5.8 R1: thinking "off"
    adds ENV_THINKING "0"; "on" adds nothing — the session of before. 1.5.8 T: ENV_THINKING alone does not turn
    thinking off — CLI 2.1.352 sends no `thinking` field to a model it does not know, and Ollama then thinks; render
    passes the relay's address as `base_url` for a thinking-off session (localllm.ThinkingRelay disables it)."""
    env = {ENV_BASE_URL: check_base_url(base_url), ENV_AUTH_TOKEN: defaults.LOCAL_REVIEW_AUTH_TOKEN,
           ENV_API_KEY: "", ENV_NONESSENTIAL: "1"}
    if check_thinking(thinking) == THINKING_OFF:
        env[ENV_THINKING] = defaults.LOCAL_REVIEW_THINKING_OFF_ENV[1]
    return env


def config_dir(engine_home):
    """<engine home>/llm/claude-config — the CLI's config folder of every local session (its own transcripts, no
    login). Never the person's (~/.claude*): render keeps that one on the deny list and gives the CLI this one."""
    if not isinstance(engine_home, str) or not os.path.isabs(engine_home):
        raise ValueError(f"engine home must be an absolute path, got {engine_home!r}")
    return os.path.join(engine_home, *defaults.LOCAL_REVIEW_CONFIG_DIR)


def num_ctx_of(show):
    """The num_ctx of an /api/show answer: its `parameters` text (`num_ctx 65536`, a Modelfile PARAMETER) — None
    when the model sets none (the server's own default then, which the engine does not guess)."""
    params = (show or {}).get("parameters") if isinstance(show, dict) else None
    if not isinstance(params, str):
        return None
    m = _NUM_CTX.findall(params)
    return int(m[-1]) if m else None


def check_num_ctx(n):
    """`n` when a review model may run with it (LOCAL_REVIEW_NUM_CTX_MIN..MAX), else ValueError naming the fix."""
    lo, hi = defaults.LOCAL_REVIEW_NUM_CTX_MIN, defaults.LOCAL_REVIEW_NUM_CTX_MAX
    if isinstance(n, bool) or not isinstance(n, int):
        raise ValueError(f"the review model sets no num_ctx (a Modelfile with `PARAMETER num_ctx {lo * 2}`, then "
                         f"`ollama create {defaults.LOCAL_REVIEW_MODEL} -f Modelfile`)")
    if not lo <= n <= hi:
        raise ValueError(f"the review model's num_ctx {n} is outside {lo}..{hi}")
    return n


def unload_body(model):
    """The request that unloads `model` now (/api/chat, no message, keep_alive 0) — localllm.Client.unload sends it."""
    return {"model": model, "messages": [], "keep_alive": 0}


# --- the size of a session before it starts (§3.2 ineligible-size) ------------------------------------------------

def estimate_tokens(input_bytes):
    """The context a session needs at least: its input bytes (in/ files, instruction, system prompt) / 3.2 + the
    CLI's own share. A reading guess, never a measurement — the stream's usage is (StreamWatch)."""
    if isinstance(input_bytes, bool) or not isinstance(input_bytes, int) or input_bytes < 0:
        raise ValueError(f"bad input size {input_bytes!r}")
    return int(math.ceil(input_bytes / defaults.LOCAL_REVIEW_BYTES_PER_TOKEN)) + defaults.LOCAL_REVIEW_CLI_TOKENS


_GLOB = set("*?[")


def worktree_inputs(inputs):
    """1.5.8 R1: the worktree files among a session's inputs (brief.inputs): relative file paths — not an `in:` file,
    a resolved in/ path (absolute), a path group `{…}`, a folder or a glob. The role reads them as it reads in/ (the
    1.5.7 slim-grow sessions were estimated without them and overflowed at 57–68k)."""
    out = []
    for i in inputs or ():
        if not isinstance(i, str) or not i or i.startswith(("in:", "{", "/")) or i.endswith("/") \
                or _GLOB & set(i) or ".." in i.split("/") or i in out:
            continue
        out.append(i)
    return out


def estimate_input(instruction, system_prompt, in_dir, doc_bytes=0):
    """1.5.8 R1: {bytes, tokens, docs} of a local session before it starts — the bytes of its instruction, its system
    prompt, every file under `in_dir` and `doc_bytes` (its worktree inputs' sizes at the session's start: the caller
    reads them, this module opens no repository) through estimate_tokens. Every size check of a local session uses
    this one (replay.Runner.local_fit — the run and the dry run; 1.5.11 R2: localseat.plan)."""
    if isinstance(doc_bytes, bool) or not isinstance(doc_bytes, int) or doc_bytes < 0:
        raise ValueError(f"bad document size {doc_bytes!r}")
    size = len((instruction or "").encode("utf-8")) + len((system_prompt or "").encode("utf-8")) + doc_bytes
    for dirpath, _dirs, files in os.walk(in_dir):
        for f in files:
            try:
                size += os.lstat(os.path.join(dirpath, f)).st_size
            except OSError:
                pass
    return {"bytes": size, "tokens": estimate_tokens(size), "docs": doc_bytes}


def check_size_ratio(value):
    """1.5.8 R1: llm.json review.size_ratio — a number within LOCAL_REVIEW_SIZE_RATIO_RANGE (0.5–0.8); ValueError
    otherwise. The measurement's knob (v158-l-report §3 M2: 0.75), never the window itself."""
    lo, hi = defaults.LOCAL_REVIEW_SIZE_RATIO_RANGE
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not lo <= value <= hi:
        raise ValueError(f"review.size_ratio must be a number in {lo}..{hi}: {value!r}")
    return float(value)


def size_eligible(estimate, num_ctx, ratio=defaults.LOCAL_REVIEW_SIZE_RATIO):
    """True when an estimated input fits the local window with room for the session's own turns."""
    return estimate <= ratio * num_ctx


WINDOW_FULL_ERRORS = ("max_output_tokens",)
"""The CLI's result `api_error` when the server ended a turn at its length limit. Ollama ends one there once the
turn's prompt + output reaches num_ctx (stop "length", the CLI reads max_tokens) — far below the CLI's own output
maximum — so for a local session it is the window that is full: context-overflow (1.5.6 fit20: two review-tests /
i18n sessions at 55k of 64k prompt ended so and were counted a plain error)."""


def window_full(result):
    """True when a local session's result event says the server cut a turn at the window's end."""
    return isinstance(result, dict) and result.get("is_error") is True and result.get("api_error") in WINDOW_FULL_ERRORS


def overflow_at(num_ctx):
    """The prompt tokens of one turn that make it context-overflow (Ollama cuts the front silently above num_ctx)."""
    return int(math.ceil(defaults.LOCAL_REVIEW_OVERFLOW_RATIO * num_ctx))


def runaway_tokens(step):
    """1.5.8 R3: the output tokens of one turn above which a local session of `step` is runaway — a review seat's
    answer is a small structured result (LOCAL_REVIEW_RUNAWAY_TOKENS); the writer seat's Write turn carries its whole
    document (LOCAL_WRITER_RUNAWAY_TOKENS)."""
    return defaults.LOCAL_WRITER_RUNAWAY_TOKENS if step in defaults.LOCAL_WRITER_STEPS \
        else defaults.LOCAL_REVIEW_RUNAWAY_TOKENS


def _count(v):
    return v if isinstance(v, int) and not isinstance(v, bool) and v >= 0 else 0


class StreamWatch:
    """The turns of a session's stream-json read one line at a time: each assistant message (by `message.id`; the
    CLI repeats a message's usage on every content block of it) gives prompt tokens = input + cache read + cache
    creation, and output tokens. `feed` answers the first stream code (CODE_OVERFLOW before CODE_RUNAWAY in one turn)
    once it is reached, else None; `summary()` is what the records keep. 1.5.8 R3: `runaway` — the seat's output
    limit of one turn (runaway_tokens)."""

    def __init__(self, num_ctx, runaway=defaults.LOCAL_REVIEW_RUNAWAY_TOKENS):
        check_num_ctx(num_ctx)
        self.num_ctx = num_ctx
        self.limit = overflow_at(num_ctx)
        self.runaway = runaway
        self.turns = {}
        self.code = None

    def feed(self, line):
        if isinstance(line, (bytes, bytearray)):
            line = bytes(line).decode("utf-8", "replace")
        if '"usage"' not in line:
            return self.code
        try:
            ev = json.loads(line)
        except ValueError:
            return self.code
        return self.event(ev)

    def event(self, ev):
        if not isinstance(ev, dict) or ev.get("type") != "assistant" or not isinstance(ev.get("message"), dict):
            return self.code
        msg = ev["message"]
        u = msg.get("usage") if isinstance(msg.get("usage"), dict) else {}
        prompt = _count(u.get("input_tokens")) + _count(u.get("cache_read_input_tokens")) \
            + _count(u.get("cache_creation_input_tokens"))
        out = _count(u.get("output_tokens"))
        key = msg.get("id") if isinstance(msg.get("id"), str) else f"#{len(self.turns)}"
        p0, o0 = self.turns.get(key, (0, 0))
        self.turns[key] = (max(p0, prompt), max(o0, out))
        if self.code is None:
            if prompt >= self.limit:
                self.code = CODE_OVERFLOW
            elif out > self.runaway:
                self.code = CODE_RUNAWAY
        return self.code

    def summary(self):
        ps = [p for p, _ in self.turns.values()]
        os_ = [o for _, o in self.turns.values()]
        return {"num_ctx": self.num_ctx, "turns": len(self.turns), "prompt_tokens_max": max(ps) if ps else None,
                "output_tokens_max": max(os_) if os_ else None, "code": self.code}


def watch_events(events, num_ctx, runaway=defaults.LOCAL_REVIEW_RUNAWAY_TOKENS):
    """StreamWatch over parsed events (a stream read again) → its summary."""
    w = StreamWatch(num_ctx, runaway)
    for ev in events:
        w.event(ev)
    return w.summary()


def thinking_tokens(events):
    """1.5.8 R1: the thinking tokens a stream counted — the sum of its `system` / `thinking_tokens` events'
    `estimated_tokens_delta` (the CLI's running estimate while a model thinks; 0 when none came)."""
    total = 0
    for ev in events:
        if isinstance(ev, dict) and ev.get("type") == "system" and ev.get("subtype") == "thinking_tokens":
            total += _count(ev.get("estimated_tokens_delta"))
    return total


THINKING_BLOCKS = ("thinking", "redacted_thinking")


def thinking_seen(events):
    """1.5.8 T: what a stream shows of a model's thinking — {"tokens": thinking_tokens (the CLI's estimate),
    "blocks": the thinking / redacted_thinking content blocks of its assistant messages, "chars": their thinking
    text}. The blocks are the model's own words; the estimate events alone missed none in the 1.5.8 runs, but a
    smoke that thought nothing counted 0 either way — thinking_leaked reads both."""
    blocks = chars = 0
    for ev in events:
        if not isinstance(ev, dict) or ev.get("type") != "assistant" or not isinstance(ev.get("message"), dict):
            continue
        for b in ev["message"].get("content") or ():
            if isinstance(b, dict) and b.get("type") in THINKING_BLOCKS:
                blocks += 1
                chars += len(b["thinking"]) if isinstance(b.get("thinking"), str) else 0
    return {"tokens": thinking_tokens(events), "blocks": blocks, "chars": chars}


def thinking_leaked(seen):
    """1.5.8 T: True when a stream of a thinking-off session shows thinking — one thinking character, or more than
    LOCAL_REVIEW_THINKING_OFF_MAX estimated tokens; None when nothing was read (`seen` None)."""
    if not isinstance(seen, dict):
        return None
    return _count(seen.get("chars")) > 0 or _count(seen.get("tokens")) > defaults.LOCAL_REVIEW_THINKING_OFF_MAX


MESSAGES_PATH = "/v1/messages"


def thinking_off_body(body):
    """1.5.8 T: the Messages API request body of a thinking-off session as the relay sends it on — a copy with
    `thinking` {"type": "disabled"} (an absent field — what CLI 2.1.352 sends for a model it does not know — or any
    other value: off is off); None when `body` is not a JSON object (passed on unchanged)."""
    if not isinstance(body, dict):
        return None
    return dict(body, thinking=dict(defaults.LOCAL_REVIEW_THINKING_DISABLED))


def relays_body(method, path):
    """1.5.8 T: True for a request whose body the relay rewrites — POST /v1/messages (any query); count_tokens and
    every other path pass unchanged."""
    return method == "POST" and urllib.parse.urlsplit(path or "").path == MESSAGES_PATH


def prompt_tokens_max(events):
    """The largest prompt of one assistant turn of a stream (any provider; None when no turn has usage) — the
    context a recorded session really used (replay compare's size band)."""
    best = None
    for ev in events:
        if not isinstance(ev, dict) or ev.get("type") != "assistant" or not isinstance(ev.get("message"), dict):
            continue
        u = ev["message"].get("usage")
        if not isinstance(u, dict):
            continue
        p = _count(u.get("input_tokens")) + _count(u.get("cache_read_input_tokens")) \
            + _count(u.get("cache_creation_input_tokens"))
        best = p if best is None else max(best, p)
    return best


# --- the machine settings: <engine home>/llm.json `review` ---------------------------------------------------------

REVIEW_NUMBERS = {"wall_clock_s": defaults.LOCAL_REVIEW_WALL_CLOCK_S, "no_output_s": defaults.LOCAL_REVIEW_NO_OUTPUT_S,
                  "lock_wait_s": defaults.LOCAL_REVIEW_LOCK_WAIT_S,
                  "issue_local_max_s": defaults.LOCAL_REVIEW_ISSUE_MAX_S}
SMOKE_KEYS = ("at", "ok", "cli_version", "model_digest", "end", "code", "duration_s", "turns", "prompt_tokens_max",
              "output_tokens_max", "structured", "thinking", "thinking_tokens", "thinking_blocks", "thinking_chars",
              "thinking_means", "relay")
"""1.5.8 R1: `thinking` — review.thinking the smoke ran with (absent in an older record = on); `thinking_tokens` —
what its stream counted (thinking_tokens). 1.5.8 T: `thinking_blocks` / `thinking_chars` — the thinking blocks of its
stream (thinking_seen); `thinking_means` — THINKING_MEANS when it ran with thinking off; `relay` — the relay's
counts {requests, disabled, errors} (thinking off only)."""


def default_review():
    """The `review` block when llm.json has none (= off): `llm setup --review` writes it (replay's provider:local
    and, 1.5.11 R2, an engine run's local seat read it)."""
    return dict({"enabled": False, "model": defaults.LOCAL_REVIEW_MODEL, "base_url": None, "num_ctx": None,
                 "model_digest": None, "steps": list(defaults.LOCAL_REVIEW_STEPS), "smoke": None, "set_at": None,
                 "thinking": defaults.LOCAL_REVIEW_THINKING, "size_ratio": defaults.LOCAL_REVIEW_SIZE_RATIO},
                **REVIEW_NUMBERS)


def check_review(r):
    """`r` when the engine runs a local review with it; ValueError otherwise: steps only of LOCAL_STEPS (the review
    seats — the default — and 1.5.8 R3 the writer seat; a setting picks among them, never another step), num_ctx unset
    or in range, a loopback address or none (llm.json's own),
    positive numbers, a smoke record or none."""
    if not isinstance(r, dict):
        raise ValueError("review must be an object")
    unknown = set(r) - set(default_review())
    if unknown:
        raise ValueError(f"review: unknown keys {sorted(unknown)}")
    if not isinstance(r.get("enabled"), bool):
        raise ValueError("review.enabled must be true or false")
    if not isinstance(r.get("model"), str) or not r["model"].strip():
        raise ValueError("review.model must be a model name")
    if r.get("base_url") is not None:
        check_base_url(r["base_url"])
    if r.get("num_ctx") is not None:
        check_num_ctx(r["num_ctx"])
    check_thinking(r.get("thinking"))
    check_size_ratio(r.get("size_ratio"))
    steps = r.get("steps")
    if not isinstance(steps, list) or not steps or len(set(steps)) != len(steps) \
            or not set(steps) <= set(defaults.LOCAL_STEPS):
        raise ValueError(f"review.steps must be some of {', '.join(defaults.LOCAL_STEPS)}")
    for k in REVIEW_NUMBERS:
        v = r.get(k)
        if isinstance(v, bool) or not isinstance(v, (int, float)) or v <= 0:
            raise ValueError(f"review.{k} must be above 0: {v!r}")
    for k in ("model_digest", "set_at"):
        if r.get(k) is not None and not isinstance(r[k], str):
            raise ValueError(f"review.{k} must be a string or null")
    sm = r.get("smoke")
    if sm is not None and (not isinstance(sm, dict) or set(sm) - set(SMOKE_KEYS) or not isinstance(sm.get("ok"), bool)):
        raise ValueError("review.smoke must be the record `llm setup --review` writes")
    return r


def review_of(cfg):
    """(review, problem) of llm.json settings `cfg` (llmtasks.read_config's): the `review` block over its defaults
    with `base_url` filled from the file's own address — (None, None) when there is no block (off)."""
    raw = (cfg or {}).get("review") if isinstance(cfg, dict) else None
    if raw is None:
        return None, None
    if not isinstance(raw, dict):
        return None, "llm.json review is not an object"
    r = default_review()
    r.update(raw)
    if r.get("base_url") is None:
        r["base_url"] = (cfg or {}).get("base_url") or defaults.LOCAL_LLM_BASE_URL
    try:
        check_review(r)
    except ValueError as e:
        return None, f"llm.json {e}"
    return r, None


SEAT_COUNTS = ("tried", "answered", "fallbacks", "skipped")


def seat_summary(steps):
    """1.5.11 R2: an Issue's local seat counts over state.steps[].local (localseat.count) — {tried, answered, fallbacks,
    skipped, fallback_codes, skip_codes, seconds, fallback_usd, steps: the step ids that have any}; None when no step
    has any (the switch off: the status, the digest line and the metrics of before). `/gld status`, the digest's issue
    line and `metrics` read it — one reading."""
    out = {k: 0 for k in SEAT_COUNTS}
    out.update(fallback_codes={}, skip_codes={}, seconds=0.0, fallback_usd=0.0, steps=[])
    for s in steps or ():
        lo = s.get("local") if isinstance(s, dict) else None
        if not isinstance(lo, dict):
            continue
        out["steps"].append(s.get("id"))
        for k in SEAT_COUNTS:
            out[k] += _count(lo.get(k))
        for k in ("fallback_codes", "skip_codes"):
            for code, n in (lo.get(k) or {}).items() if isinstance(lo.get(k), dict) else ():
                out[k][str(code)] = out[k].get(str(code), 0) + _count(n)
        for k in ("seconds", "fallback_usd"):
            v = lo.get(k)
            if isinstance(v, (int, float)) and not isinstance(v, bool) and v >= 0:
                out[k] = round(out[k] + float(v), 6)
    return out if out["steps"] else None


def seat_text(summary):
    """1.5.11 R2: one line of seat_summary — `answered 1 · fell back 1 (check-failed 1; $0.80 on Claude) · skipped 0 ·
    local 312 s`."""
    def codes_of(d):
        return ", ".join(f"{k} {v}" for k, v in sorted(d.items()))
    s = summary
    fb = f"fell back {s['fallbacks']}"
    if s["fallbacks"]:
        fb += f" ({codes_of(s['fallback_codes'])}; ${s['fallback_usd']:.2f} on Claude)"
    sk = f"skipped {s['skipped']}" + (f" ({codes_of(s['skip_codes'])})" if s["skipped"] else "")
    return f"answered {s['answered']} · {fb} · {sk} · local {int(round(s['seconds']))} s"


def smoke_stale(review, cli_version, model_digest):
    """None when the review's last smoke passed with this CLI version and this model digest, else why not
    (`smoke-stale: …`) — the local model may not follow a canary's forbidden action, so the CLI and the model are
    checked by a smoke session instead (§3.1 카나리)."""
    sm = (review or {}).get("smoke")
    if not isinstance(sm, dict):
        return f"{CODE_SMOKE}: no smoke (engine.py llm setup --review)"
    if sm.get("ok") is not True:
        return f"{CODE_SMOKE}: the last smoke failed ({sm.get('code') or sm.get('end')})"
    if cli_version is not None and sm.get("cli_version") != cli_version:
        return f"{CODE_SMOKE}: smoke with CLI {sm.get('cli_version')}, today {cli_version}"
    if model_digest is not None and sm.get("model_digest") != model_digest:
        return f"{CODE_SMOKE}: smoke with another model digest"
    want, had = (review or {}).get("thinking") or THINKING_ON, sm.get("thinking") or THINKING_ON
    if want != had:                                     # 1.5.8 R1: the smoke shows whether the means works
        return f"{CODE_SMOKE}: smoke with thinking {had}, today {want}"
    if want == THINKING_OFF and sm.get("thinking_means") != THINKING_MEANS:     # 1.5.8 T: the env-only smokes
        return (f"{CODE_SMOKE}: smoke with thinking off by {sm.get('thinking_means') or 'the env alone'}, today "
                f"{THINKING_MEANS}")
    return None
