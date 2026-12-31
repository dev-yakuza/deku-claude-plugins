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
config folder of a local review session (ensure_config_dir — llmwork's smoke, replay's provider:local and, 1.5.11 R2,
an engine run's local seat (localseat.hold) make it alike).

1.5.8 T: ThinkingRelay / session_local — the loopback relay of a thinking-off local session: the CLI talks to it, it
sets `thinking` disabled on every /v1/messages body and passes everything else (and the answer stream) unchanged.
"""

import contextlib
import http.client
import http.server
import json
import os
import socket
import threading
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


# --- 1.5.8 T: the thinking relay of a thinking-off local session -----------------------------------------------------

RELAY_DROP_HEADERS = ("host", "content-length", "connection", "keep-alive", "transfer-encoding", "accept-encoding",
                      "proxy-connection", "proxy-authorization", "te", "upgrade")
"""Request headers the relay does not pass on (http.client sets its own Host and Content-Length; no compression, so
the stream it passes back is the server's own bytes)."""
RELAY_KEEP_ANSWER_HEADERS = ("content-type", "content-length", "content-encoding", "cache-control", "request-id",
                             "x-request-id")
"""Answer headers passed back; the answer ends when the connection closes (HTTP/1.0), so a chunked stream needs no
re-framing."""


class ThinkingRelay:
    """1.5.8 T (ops/v158-t-report.md §2): a loopback HTTP relay between the claude CLI of one thinking-off local session
    and the Ollama at `upstream` — every POST /v1/messages body gets `thinking` {"type": "disabled"}
    (localprovider.thinking_off_body: CLI 2.1.352 sends no such field for a model it does not know, and Ollama thinks
    without it); every other request and every answer (the SSE stream, byte for byte) passes unchanged. On 127.0.0.1,
    a free port, for the `with` block only (a thread; nothing outlives it). `stats` {requests, disabled, errors} — the
    session's record keeps it: requests with disabled < requests of /v1/messages would show a body it could not read.
    Replay's provider:local, llmwork's smoke and, 1.5.11 R2, an engine run's local seat (localseat.hold) start it
    around their session (session_local)."""

    def __init__(self, upstream, timeout=defaults.LOCAL_REVIEW_NO_OUTPUT_S):
        self.upstream = check_base_url(upstream)
        u = urllib.parse.urlsplit(self.upstream)
        self.host, self.port = u.hostname, u.port or 11434
        self.timeout = timeout
        self.stats = {"requests": 0, "disabled": 0, "errors": 0}
        self._lock = threading.Lock()
        self._server = self._thread = None

    def _count(self, key):
        with self._lock:
            self.stats[key] += 1

    def __enter__(self):
        relay = self

        class Handler(http.server.BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def _fail(self, code, message):
                relay._count("errors")
                data = json.dumps({"type": "error", "error": {"type": "api_error",
                                                              "message": f"gld thinking relay: {message}"}}).encode()
                try:
                    self.send_response(code)
                    self.send_header("Content-Type", "application/json")
                    self.send_header("Content-Length", str(len(data)))
                    self.end_headers()
                    self.wfile.write(data)
                except OSError:
                    pass

            def _relay(self):
                relay._count("requests")
                n = int(self.headers.get("Content-Length") or 0)
                body = self.rfile.read(n) if n > 0 else None
                if body and localprovider.relays_body(self.command, self.path):
                    try:
                        new = localprovider.thinking_off_body(json.loads(body.decode("utf-8")))
                    except (UnicodeDecodeError, ValueError):
                        new = None
                    if new is not None:
                        body = json.dumps(new).encode("utf-8")
                        relay._count("disabled")
                headers = {k: v for k, v in self.headers.items() if k.lower() not in RELAY_DROP_HEADERS}
                conn = http.client.HTTPConnection(relay.host, relay.port, timeout=relay.timeout)
                try:
                    try:
                        conn.request(self.command, self.path, body=body, headers=headers)
                        resp = conn.getresponse()
                    except (OSError, http.client.HTTPException) as e:
                        return self._fail(502, f"{relay.upstream} unreachable ({type(e).__name__})")
                    self.send_response(resp.status)
                    for k, v in resp.getheaders():
                        if k.lower() in RELAY_KEEP_ANSWER_HEADERS:
                            self.send_header(k, v)
                    self.send_header("Connection", "close")
                    self.end_headers()
                    while True:
                        try:
                            chunk = resp.read1(65536)
                        except (OSError, http.client.HTTPException):
                            relay._count("errors")
                            break
                        if not chunk:
                            break
                        self.wfile.write(chunk)
                        self.wfile.flush()
                except OSError:                 # the CLI went away (killed session): nothing to answer
                    relay._count("errors")
                finally:
                    conn.close()
                    self.close_connection = True

            do_GET = do_POST = do_HEAD = do_PUT = do_DELETE = _relay

        self._server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self._server.daemon_threads = True
        self._thread = threading.Thread(target=self._server.serve_forever, kwargs={"poll_interval": 0.1}, daemon=True)
        self._thread.start()
        return self

    @property
    def url(self):
        return f"http://127.0.0.1:{self._server.server_address[1]}"

    def __exit__(self, *exc):
        self._server.shutdown()
        self._server.server_close()
        self._thread.join(5)
        return False


@contextlib.contextmanager
def session_local(local, timeout=defaults.LOCAL_REVIEW_NO_OUTPUT_S):
    """1.5.8 T: (the RenderInput `local` of one local session, its relay or None) for a `with` block around the session
    — thinking on: `local` as it is; thinking off: with `relay` = a ThinkingRelay's address in front of its base_url
    (render gives the CLI that address; it refuses thinking off without one)."""
    if (local or {}).get("thinking", localprovider.THINKING_ON) != localprovider.THINKING_OFF:
        yield dict(local or {}), None
        return
    with ThinkingRelay(local["base_url"], timeout) as relay:
        yield dict(local, relay=relay.url), relay
