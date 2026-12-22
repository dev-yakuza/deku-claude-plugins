"""The local model client: Ollama over HTTP on a loopback address — 1.3.0 L1 (v130/l1-local-llm-design.md §2.1).

Standard library only (http.client). What it asks:
  - GET  /api/version   the server's version (older than defaults.LOCAL_LLM_MIN_OLLAMA is `off`)
  - GET  /api/tags      whether the model is there, and its digest (the name may not say what it is)
  - GET  /api/ps        the models loaded now (another one loaded = the caller skips its turn)
  - POST /api/show      1.5.6 L2 A1: a model's details — its Modelfile `parameters` (num_ctx; localprovider reads it)
  - POST /api/chat      one answer: `format` = the task's JSON schema, `think` false, `stream` false, options
                        {temperature 0, a fixed seed, num_ctx, num_predict}, `keep_alive`

Every failure is one closed code (LlmError.code): off · unreachable · no-model · timeout · http-<n> · bad-json ·
schema · too-long. There is no retry: one failure is the caller's fallback path. An address that is not a loopback
one (127.0.0.1, ::1, localhost) is refused before anything is sent; `GLD_LLM=off` in the environment makes every
call `off` without a connection.

It knows no prompt and no check of a task (llmtasks) and writes nothing (llmwork) but, 1.5.6 L2 A4, the CLI's own
config folder of a local review session (ensure_config_dir — llmwork's smoke and replay's provider:local make it alike).
"""

import http.client
import json
import os
import socket
import time
import urllib.parse

from . import defaults, fsafe, localprovider, schema

ENV_SWITCH = defaults.LOCAL_LLM_ENV
"""`GLD_LLM=off`: every command and the worker take the fallback path at once (§4)."""
LOOPBACK = localprovider.LOOPBACK
CODES = ("off", "unreachable", "no-model", "timeout", "bad-json", "schema", "too-long")
"""The closed failure codes, and `http-<status>` for an HTTP status other than 200."""
RESPONSE_MAX = 4 * 1024 * 1024
"""Bytes of one response read at most (a /api/tags list of many models is the largest)."""


class LlmError(Exception):
    """One failed call: `code` (CODES or http-<n>) and a short detail (no prompt text)."""

    def __init__(self, code, detail=""):
        super().__init__(f"{code}: {detail}" if detail else code)
        self.code = code
        self.detail = detail


env_off = localprovider.env_off
"""GLD_LLM=off (localprovider.env_off — one switch for step 1 and step 2)."""
check_base_url = localprovider.check_base_url
"""1.5.6 L2 A1: the loopback check is localprovider's (the run path reaches it without this client)."""


def ensure_config_dir(home):
    """<home>/llm/claude-config made 0700 (no link on the way) — the CLI's config folder of every local session."""
    cd = localprovider.config_dir(home)
    fsafe.make_dirs(cd, root=home, mode=0o700)
    os.chmod(cd, 0o700)
    return cd


def version_ok(version, minimum=defaults.LOCAL_LLM_MIN_OLLAMA):
    """True when an Ollama version string is `minimum` or later (unreadable: False)."""
    def parts(v):
        nums = []
        for p in str(v).split("-")[0].split("."):
            if not p.isdigit():
                return None
            nums.append(int(p))
        return tuple(nums + [0] * (3 - len(nums)))[:3] if nums else None
    a, b = parts(version), parts(minimum)
    return a is not None and b is not None and a >= b


def request_body(model, system, user, fmt, num_ctx, num_predict, keep_alive, seed=defaults.LOCAL_LLM_SEED):
    """The /api/chat request of one task call (pure — tests keep it as a golden)."""
    return {"model": model,
            "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
            "format": fmt, "think": False, "stream": False,
            "options": {"temperature": 0, "seed": seed, "num_ctx": num_ctx, "num_predict": num_predict},
            "keep_alive": keep_alive}


def format_schema(sch):
    """The JSON schema Ollama gets as `format`: the task schema without its $schema / $id / title / description."""
    return {k: v for k, v in sch.items() if k not in ("$schema", "$id", "title", "description")}


def _ms(ns):
    return int(ns // 1_000_000) if isinstance(ns, (int, float)) and not isinstance(ns, bool) else None


def timings(resp):
    """{load_ms, prompt_ms, eval_ms, total_ms, prompt_tokens, eval_tokens} of a /api/chat answer (None when absent)."""
    def count(k):
        v = resp.get(k)
        return v if isinstance(v, int) and not isinstance(v, bool) else None
    return {"load_ms": _ms(resp.get("load_duration")), "prompt_ms": _ms(resp.get("prompt_eval_duration")),
            "eval_ms": _ms(resp.get("eval_duration")), "total_ms": _ms(resp.get("total_duration")),
            "prompt_tokens": count("prompt_eval_count"), "eval_tokens": count("eval_count")}


class Reply:
    """One answer: `output` (the JSON object, checked against the schema), `timings`, `wall_ms`."""

    def __init__(self, output, timings_, wall_ms):
        self.output, self.timings, self.wall_ms = output, timings_, wall_ms


def same_model(a, b):
    """1.5.6: whether two Ollama model names name the same model. The server lists a model made or pulled without
    a tag as `<name>:latest` (/api/tags, /api/ps), so `gld-review` and `gld-review:latest` are one model; a name
    whose last path part has no `:` gets `:latest`. Any other difference (another tag, another name) is another
    model."""
    def full(n):
        n = str(n or "").strip()
        return n if not n or ":" in n.rsplit("/", 1)[-1] else n + ":latest"
    return bool(full(a)) and full(a) == full(b)


class Client:
    """One Ollama server at a loopback `base_url`, one `model`. ValueError at once for another address."""

    def __init__(self, base_url=defaults.LOCAL_LLM_BASE_URL, model=defaults.LOCAL_LLM_MODEL, environ=None,
                 connect_timeout=defaults.LOCAL_LLM_CONNECT_TIMEOUT_S, call_timeout=defaults.LOCAL_LLM_CALL_TIMEOUT_S,
                 clock=time.monotonic):
        self.base_url = check_base_url(base_url)
        u = urllib.parse.urlsplit(self.base_url)
        self.host, self.port = u.hostname, u.port
        self.model = model
        self.environ = dict(environ or {})
        self.connect_timeout, self.call_timeout = connect_timeout, call_timeout
        self.clock = clock

    # --- one request ---------------------------------------------------------------------------------------------
    def _request(self, method, path, body=None, timeout=None):
        if env_off(self.environ):
            raise LlmError("off", f"{ENV_SWITCH}=off")
        conn = http.client.HTTPConnection(self.host, self.port, timeout=self.connect_timeout)
        try:
            try:
                conn.connect()
            except (OSError, http.client.HTTPException) as e:
                raise LlmError("unreachable", type(e).__name__) from None
            conn.sock.settimeout(self.call_timeout if timeout is None else timeout)
            try:
                data = None if body is None else json.dumps(body).encode("utf-8")
                conn.request(method, path, body=data, headers={"Content-Type": "application/json"} if data else {})
                resp = conn.getresponse()
                raw = resp.read(RESPONSE_MAX + 1)
            except (socket.timeout, TimeoutError):
                raise LlmError("timeout", f"{path} took longer than {self.call_timeout if timeout is None else timeout}s") \
                    from None
            except (OSError, http.client.HTTPException) as e:
                raise LlmError("unreachable", type(e).__name__) from None
        finally:
            conn.close()
        if resp.status == 404 and path == "/api/chat":
            raise LlmError("no-model", f"{self.model} is not on the server")
        if resp.status != 200:
            raise LlmError(f"http-{resp.status}", path)
        if len(raw) > RESPONSE_MAX:
            raise LlmError("bad-json", f"{path} answered more than {RESPONSE_MAX} bytes")
        try:
            obj = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, ValueError):
            raise LlmError("bad-json", f"{path} did not answer JSON") from None
        if not isinstance(obj, dict):
            raise LlmError("bad-json", f"{path} did not answer a JSON object")
        return obj

    # --- probes (no generation) -------------------------------------------------------------------------------
    def version(self):
        v = self._request("GET", "/api/version", timeout=self.connect_timeout * 5).get("version")
        if not isinstance(v, str):
            raise LlmError("bad-json", "/api/version has no version")
        return v

    def tags(self):
        """[{name, digest, size}] of the models on the server."""
        models = self._request("GET", "/api/tags", timeout=self.connect_timeout * 5).get("models")
        if not isinstance(models, list):
            raise LlmError("bad-json", "/api/tags has no models list")
        return [{"name": m.get("name") or m.get("model"), "digest": m.get("digest"), "size": m.get("size")}
                for m in models if isinstance(m, dict) and isinstance(m.get("name") or m.get("model"), str)]

    def model_digest(self):
        """The digest of this client's model on the server; LlmError no-model when it is not there."""
        for m in self.tags():
            if same_model(m["name"], self.model):
                return m["digest"] if isinstance(m["digest"], str) else ""
        raise LlmError("no-model", f"{self.model} is not on the server (ollama pull {self.model})")

    def show(self, model=None):
        """1.5.6 L2 A1: the /api/show answer of `model` (default this client's) — its `parameters` text holds the
        Modelfile's num_ctx (localprovider.num_ctx_of); LlmError no-model when the server has no such model."""
        name = model or self.model
        try:
            return self._request("POST", "/api/show", {"model": name}, timeout=self.connect_timeout * 5)
        except LlmError as e:
            if e.code == "http-404":
                raise LlmError("no-model", f"{name} is not on the server") from None
            raise

    def loaded(self):
        """The names of the models loaded now (/api/ps)."""
        models = self._request("GET", "/api/ps", timeout=self.connect_timeout * 5).get("models")
        if not isinstance(models, list):
            raise LlmError("bad-json", "/api/ps has no models list")
        return [m.get("name") or m.get("model") for m in models
                if isinstance(m, dict) and isinstance(m.get("name") or m.get("model"), str)]

    # --- one answer -------------------------------------------------------------------------------------------
    def chat(self, system, user, task_schema, num_ctx, num_predict, keep_alive):
        """The checked JSON object one call answers (Reply). LlmError: too-long when the answer hit num_predict,
        bad-json when its content is no JSON object, schema when it does not satisfy `task_schema`."""
        fmt = format_schema(task_schema)
        start = self.clock()
        resp = self._request("POST", "/api/chat", request_body(self.model, system, user, fmt, num_ctx, num_predict,
                                                               keep_alive))
        wall = int((self.clock() - start) * 1000)
        if resp.get("done_reason") == "length":
            raise LlmError("too-long", f"the answer reached num_predict {num_predict}")
        content = (resp.get("message") or {}).get("content") if isinstance(resp.get("message"), dict) else None
        if not isinstance(content, str):
            raise LlmError("bad-json", "the answer has no message content")
        try:
            out = json.loads(content)
        except ValueError:
            raise LlmError("bad-json", "the answer's content is not JSON") from None
        if not isinstance(out, dict):
            raise LlmError("bad-json", "the answer's content is not a JSON object")
        errs = schema.errors(out, task_schema)
        if errs:
            raise LlmError("schema", "; ".join(errs[:3])[:300])
        return Reply(out, timings(resp), wall)

    def unload(self):
        """Ask the server to unload the model now (keep_alive 0, no messages) — a batch that stopped early."""
        self._request("POST", "/api/chat", localprovider.unload_body(self.model), timeout=self.connect_timeout * 5)
