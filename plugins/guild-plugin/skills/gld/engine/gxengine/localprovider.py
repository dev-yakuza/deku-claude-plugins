"""The local model as the server of a `claude -p` review session — 1.5.6 L2 A1 (v153/l2-local-llm-stage2-design.md §3.1).

Step 2 of the local model keeps the session path of every role: the same `claude -p` argv, `--settings`, sandbox,
tools and result schema. Only the server changes — ANTHROPIC_BASE_URL is a loopback Ollama (its Anthropic-compatible
path) — and the CLI gets a config folder of its own with no login. This module holds the values and the judgements
that needs; it sends nothing and starts nothing (the HTTP calls are localllm.Client's: show, unload):

  check_base_url   a loopback `http://host:port` (127.0.0.1 · ::1 · localhost) or ValueError — localllm's check too
  env_off          GLD_LLM=off (every local path off at once, as in step 1)
  session_env      what render.render_env adds after its scrub, for a provider-local session only (SESSION_ENV)
  config_dir       <engine home>/llm/claude-config: the CLI's config folder of a local session (made 0700, no login)
  num_ctx_of       the context window of an /api/show answer (the Modelfile's PARAMETER num_ctx) — check_num_ctx
                   its range: the Anthropic-compatible path takes no per-request num_ctx, so the model's own is it
  estimate_tokens  a session's input size before it starts (bytes / 3.2 + the CLI's share) — size_eligible (§3.2)
  StreamWatch      per-turn prompt / output tokens of a stream-json, line by line → context-overflow · runaway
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


def session_env(base_url):
    """{name: value} a provider-local session gets after the scrub (§3.1): the loopback server, a token Ollama
    ignores, an empty API key (no login is tried) and the CLI's non-essential traffic off."""
    return {ENV_BASE_URL: check_base_url(base_url), ENV_AUTH_TOKEN: defaults.LOCAL_REVIEW_AUTH_TOKEN,
            ENV_API_KEY: "", ENV_NONESSENTIAL: "1"}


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


def _count(v):
    return v if isinstance(v, int) and not isinstance(v, bool) and v >= 0 else 0


class StreamWatch:
    """The turns of a session's stream-json read one line at a time: each assistant message (by `message.id`; the
    CLI repeats a message's usage on every content block of it) gives prompt tokens = input + cache read + cache
    creation, and output tokens. `feed` answers the first stream code (CODE_OVERFLOW before CODE_RUNAWAY in one turn)
    once it is reached, else None; `summary()` is what the records keep."""

    def __init__(self, num_ctx):
        check_num_ctx(num_ctx)
        self.num_ctx = num_ctx
        self.limit = overflow_at(num_ctx)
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
            elif out > defaults.LOCAL_REVIEW_RUNAWAY_TOKENS:
                self.code = CODE_RUNAWAY
        return self.code

    def summary(self):
        ps = [p for p, _ in self.turns.values()]
        os_ = [o for _, o in self.turns.values()]
        return {"num_ctx": self.num_ctx, "turns": len(self.turns), "prompt_tokens_max": max(ps) if ps else None,
                "output_tokens_max": max(os_) if os_ else None, "code": self.code}


def watch_events(events, num_ctx):
    """StreamWatch over parsed events (a stream read again) → its summary."""
    w = StreamWatch(num_ctx)
    for ev in events:
        w.event(ev)
    return w.summary()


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
              "output_tokens_max", "structured")


def default_review():
    """The `review` block when llm.json has none (= off): stage A writes it with `llm setup --review`."""
    return dict({"enabled": False, "model": defaults.LOCAL_REVIEW_MODEL, "base_url": None, "num_ctx": None,
                 "model_digest": None, "steps": list(defaults.LOCAL_REVIEW_STEPS), "smoke": None, "set_at": None},
                **REVIEW_NUMBERS)


def check_review(r):
    """`r` when the engine runs a local review with it; ValueError otherwise: steps only of LOCAL_REVIEW_STEPS (a
    setting narrows them, never widens), num_ctx unset or in range, a loopback address or none (llm.json's own),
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
    steps = r.get("steps")
    if not isinstance(steps, list) or not steps or len(set(steps)) != len(steps) \
            or not set(steps) <= set(defaults.LOCAL_REVIEW_STEPS):
        raise ValueError(f"review.steps must be some of {', '.join(defaults.LOCAL_REVIEW_STEPS)}")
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
    return None
