"""A small GitHub in memory for the triage meeting tests (1.2.0 TR2–TR4): a github.Gh whose `api` / `call` answer from
dicts, so the real github.* functions run. No subprocess, no real gh. `writes` lists every non-GET call in order;
`fail` = {("METHOD", path prefix): count} makes the first `count` matching calls fail (a GhError)."""

import base64
import json
import urllib.parse

from gxengine import defaults, github

REPO = "acme/app"
PLUGIN_ROOT = None


def marker(origin, key):
    return defaults.FOLLOWUP_MARKER.format(issue=origin, key=key)


def followup_body(origin, key, *, pr=None, role="tester", kind="bug", where="src/a.py", note="it breaks", leader=None):
    lines = [marker(origin, key), "**Guild (gld) 후속 이슈**", "", f"- 원래 이슈: #{origin}",
             f"- PR: #{pr}" if pr else "- PR: (없음)", f"- 발견한 역할: {role}", f"- 종류: `{kind}`",
             f"- 위치: `{where}`", "", "**역할의 설명**", "", note, ""]
    if leader:
        lines += ["**리더의 메모 (done-gate)**", "", leader, ""]
    return "\n".join(lines)


class FakeGh(github.Gh):
    def __init__(self, repo=REPO, plugin_root=None):
        self.repo = repo
        self.owner = repo.split("/", 1)[0]
        self.env = {}
        self.bin = "in-memory-gh"
        self.plugin_root = plugin_root
        self.issues = {}
        self.prs = {}
        self.labels = set()
        self.search = {}               # tuple(words) -> [numbers]
        self.files = {}                # default-branch path -> text
        self.reads = []
        self.writes = []
        self.fail = {}
        self._cid = 5000

    # world setup ------------------------------------------------------------------------------------------------------
    def issue(self, number, title, body="", labels=(), state="open", created_at=None, association="MEMBER"):
        self.issues[number] = {"number": number, "title": title, "body": body, "labels": list(labels),
                               "state": state, "state_reason": None, "comments": [], "association": association,
                               "created_at": created_at or f"2026-11-{10 + number % 18:02d}T00:00:00Z"}
        return self.issues[number]

    def followup(self, number, origin, key, title, *, triage=True, **kw):
        labels = [github.FOLLOWUP_LABEL] + ([github.TRIAGE_LABEL] if triage else [])
        return self.issue(number, title, followup_body(origin, key, **kw), labels)

    def pr(self, number, state="open", body="", merged=False):
        self.prs[number] = {"number": number, "state": state, "merged_at": "2026-11-20T00:00:00Z" if merged else None,
                            "body": body, "html_url": f"https://github.com/{self.repo}/pull/{number}"}

    # gh ----------------------------------------------------------------------------------------------------------------
    def _maybe_fail(self, method, path):
        for (m, prefix), n in list(self.fail.items()):
            if m == method and path.startswith(prefix) and n > 0:
                self.fail[(m, prefix)] = n - 1
                raise github.GhError(f"fake {method} {path} failed", (), 1, "HTTP 502")

    def call(self, *args, input=None):
        if args[:2] == ("search", "issues"):
            words = tuple(args[args.index("--") + 1:])
            self.reads.append(("search", words))
            self._maybe_fail("SEARCH", " ".join(words))
            hits = self.search.get(words, [])
            return json.dumps([{"number": n, "title": self.issues[n]["title"], "state": self.issues[n]["state"].upper(),
                                "authorAssociation": self.issues[n].get("association", "MEMBER")}
                               for n in hits if n in self.issues])
        raise github.GhError(f"fake gh: no rule for {args}", args, 1, "no rule")

    def api(self, method, path, fields=None, paginate=False):
        method = method.upper()
        assert path.startswith(f"repos/{self.repo}/"), path
        rel = path[len(f"repos/{self.repo}/"):]
        (self.reads if method == "GET" else self.writes).append((method, rel, fields))
        self._maybe_fail(method, rel)
        base, _, query = rel.partition("?")
        q = dict(urllib.parse.parse_qsl(query))
        parts = base.split("/")
        if method == "GET" and base == "issues":
            want = [w for w in q.get("labels", "").split(",") if w]
            st = q.get("state", "open")
            rows = [self._row(i) for i in sorted(self.issues.values(), key=lambda i: i["number"])
                    if all(w in i["labels"] for w in want) and (st == "all" or i["state"] == st)]
            return rows
        if method == "GET" and base == "labels":
            return [{"name": n} for n in sorted(self.labels)]
        if method == "GET" and parts[0] == "labels":
            name = urllib.parse.unquote(parts[1])
            if name not in self.labels:
                raise github.GhError("not found", (), 1, "HTTP 404")
            return {"name": name}
        if method == "POST" and base == "labels":
            self.labels.add(fields["name"])
            return {"name": fields["name"]}
        if method == "GET" and parts[0] == "contents":
            text = self.files.get("/".join(parts[1:]))
            if text is None:
                raise github.GhError("not found", (), 1, "HTTP 404")
            return {"type": "file", "encoding": "base64", "content": base64.b64encode(text.encode()).decode()}
        if parts[0] == "pulls" and len(parts) == 2:
            pr = self.prs.get(int(parts[1]))
            if pr is None:
                raise github.GhError("not found", (), 1, "HTTP 404")
            if method == "PATCH":
                pr["body"] = fields["body"]
            return dict(pr)
        if parts[0] == "issues" and len(parts) >= 2:
            it = self.issues.get(int(parts[1]))
            if it is None:
                raise github.GhError("not found", (), 1, "HTTP 404")
            if len(parts) == 2 and method == "GET":
                return self._row(it)
            if len(parts) == 2 and method == "PATCH":
                for k in ("state", "state_reason"):
                    if k in fields:
                        it[k] = fields[k]
                return self._row(it)
            if parts[2] == "comments" and method == "GET":
                return [dict(c) for c in it["comments"]]
            if parts[2] == "comments" and method == "POST":
                self._cid += 1
                it["comments"].append({"id": self._cid, "body": fields["body"],
                                       "author_association": "OWNER"})      # the engine's account, as GitHub says
                return {"id": self._cid}
            if parts[2] == "labels" and method == "POST":
                for n in fields["labels"]:
                    if n not in it["labels"]:
                        it["labels"].append(n)
                return [{"name": n} for n in it["labels"]]
            if parts[2] == "labels" and method == "DELETE":
                name = urllib.parse.unquote(parts[3])
                if name not in it["labels"]:
                    raise github.GhError("not found", (), 1, "HTTP 404")
                it["labels"].remove(name)
                return [{"name": n} for n in it["labels"]]
        raise github.GhError(f"fake gh: no rule for {method} {rel}", (), 1, "no rule")

    def _row(self, it):
        return {"number": it["number"], "title": it["title"], "body": it["body"], "state": it["state"],
                "state_reason": it["state_reason"], "labels": [{"name": n} for n in it["labels"]],
                "created_at": it["created_at"], "updated_at": it["created_at"]}

    def write_paths(self):
        return [(m, p) for m, p, _ in self.writes]
