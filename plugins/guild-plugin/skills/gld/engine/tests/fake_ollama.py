"""1.3.0 L1: a fake Ollama server for the local model tests — http.server on 127.0.0.1:0 in a thread, no model.

    with FakeOllama() as srv:
        srv.answers.append({"message": {"content": '{"kind": "lint-error", …}'}, "done_reason": "stop", …})
        localllm.Client(srv.url, "m:1").chat(…)
        srv.requests   # [(method, path, body)] — what was sent

`answers` are the /api/chat replies in order (then `responder(body)` when set) (a dict is sent as JSON; ("status", n) answers HTTP n; ("raw", bytes)
sends the bytes; ("sleep", s, dict) waits s seconds first). /api/tags, /api/ps and /api/version answer `models`,
`loaded` and `version`. 1.5.6 L2 A1: POST /api/show answers `shows[name]` (default {"parameters": ""}) for a model
the server has, 404 otherwise.
"""

import http.server
import json
import threading
import time


def chat_answer(output, done_reason="stop", load_ns=12_900_000_000, prompt_n=447, eval_n=28):
    """A /api/chat reply whose content is the JSON text of `output` (a string is sent as it is)."""
    return {"model": "fake", "created_at": "2026-12-08T12:00:00Z",
            "message": {"role": "assistant", "content": output if isinstance(output, str) else json.dumps(output)},
            "done": True, "done_reason": done_reason, "total_duration": load_ns + 1_800_000_000,
            "load_duration": load_ns, "prompt_eval_count": prompt_n, "prompt_eval_duration": 1_100_000_000,
            "eval_count": eval_n, "eval_duration": 700_000_000}


class FakeOllama:
    def __init__(self, models=("qwen4:35b-a3b-q4_K_M",), version="0.40.21"):
        self.models = [{"name": m, "model": m, "digest": "d" * 63 + str(i), "size": 37_000_000_000}
                       for i, m in enumerate(models)]
        self.loaded = []
        self.version = version
        self.answers = []
        self.responder = None                   # body → answer, when `answers` is empty
        self.requests = []
        self.shows = {}                         # model name → /api/show answer (1.5.6 L2 A1)
        self._server = None

    def __enter__(self):
        fake = self

        class Handler(http.server.BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def _send(self, code, obj=None, raw=None):
                data = raw if raw is not None else json.dumps(obj).encode()
                self.send_response(code)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                try:
                    self.wfile.write(data)
                except (BrokenPipeError, ConnectionResetError):
                    pass

            def do_GET(self):
                fake.requests.append(("GET", self.path, None))
                if self.path == "/api/tags":
                    return self._send(200, {"models": fake.models})
                if self.path == "/api/ps":
                    return self._send(200, {"models": [{"name": m, "model": m} for m in fake.loaded]})
                if self.path == "/api/version":
                    return self._send(200, {"version": fake.version})
                return self._send(404, {"error": "not found"})

            def do_POST(self):
                n = int(self.headers.get("Content-Length") or 0)
                body = json.loads(self.rfile.read(n).decode()) if n else None
                fake.requests.append(("POST", self.path, body))
                if self.path == "/api/show":
                    name = (body or {}).get("model")
                    if name not in [m["name"] for m in fake.models]:
                        return self._send(404, {"error": f"model '{name}' not found"})
                    return self._send(200, fake.shows.get(name, {"parameters": ""}))
                if self.path != "/api/chat":
                    return self._send(404, {"error": "not found"})
                if not body.get("messages"):                       # an unload
                    return self._send(200, {"model": body.get("model"), "done": True, "done_reason": "unload"})
                if body.get("model") not in [m["name"] for m in fake.models]:
                    return self._send(404, {"error": f"model '{body.get('model')}' not found"})
                ans = (fake.answers.pop(0) if fake.answers else fake.responder(body) if fake.responder
                       else chat_answer({}))
                if isinstance(ans, tuple) and ans[0] == "sleep":
                    time.sleep(ans[1])
                    ans = ans[2]
                if isinstance(ans, tuple) and ans[0] == "status":
                    return self._send(ans[1], {"error": "boom"})
                if isinstance(ans, tuple) and ans[0] == "raw":
                    return self._send(200, raw=ans[1])
                return self._send(200, ans)

        self._server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self._server.daemon_threads = True
        self._thread = threading.Thread(target=self._server.serve_forever, kwargs={"poll_interval": 0.02},
                                        daemon=True)
        self._thread.start()
        return self

    @property
    def url(self):
        return f"http://127.0.0.1:{self._server.server_address[1]}"

    def chats(self):
        return [b for m, p, b in self.requests if m == "POST" and p == "/api/chat" and b and b.get("messages")]

    def __exit__(self, *exc):
        self._server.shutdown()
        self._server.server_close()
        self._thread.join(5)
