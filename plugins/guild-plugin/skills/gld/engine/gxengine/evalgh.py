"""1.2.0 M10b: the fake GitHub of an evaluation run — a stand-in for `gh` that answers from one case's Issue
snapshot and keeps what the engine writes, and never reaches GitHub.

The runner (evalrun) puts a `gh` wrapper first on the engine's PATH (`<case>/bin/gh` →
`python3 -I -B evalgh.py <state dir> <gh args…>`); github.Gh resolves `gh` on that PATH, so every engine call —
reads and writes — comes here. Standard library only, nothing of the package imported (run with -I from any cwd).

State (<state dir>/github.json, written by `new_state`, locked per call): the repository, its default branch, the
local bare origin of the evaluation clone (contents / branch refs are read from it), the case Issue (title, body,
labels, the collaborator comments of its issue.md snapshot), the referenced Issues as the snapshot lists them, and
everything the engine wrote: comments, labels, Issues, pull requests. Every call is one line of
<state dir>/calls.jsonl {argv, stdin, rc, kind}: kind read / write / unsupported (a read nothing here answers:
404) / unsupported-write (a write of a shape nothing here knows: kept, answered `{}`).

Answered (github.py's call shapes):
  repo view R --json F            defaultBranchRef, isPrivate (true: the cases are private repositories), …
  issue view N --repo R --json F  the case Issue / an Issue the engine made; else "could not resolve"
  issue close N --repo R …        state CLOSED
  pr list --repo R --state open …  the open pull requests the engine made
  search issues …                 [] (no other Issue exists)
  api [-X M] repos/R/<path> [--paginate] [--input -]
    GET   issues/N, issues/N/comments, issues/comments/ID, issues/N/labels, issues?labels=…&state=…,
          labels[?…], labels/NAME, pulls?head=O:B&state=…, pulls/N, pulls/N/reviews|comments,
          contents/PATH (the origin's default branch), git/ref/heads/B, git/matching-refs/heads/P
    POST  issues/N/comments, issues/N/labels, labels, issues, pulls
    PATCH issues/comments/ID, issues/N, pulls/N
    DELETE issues/N/labels/NAME, git/refs/heads/B (recorded, nothing deleted)
Any other path (graphql, another repository) is not answered (rc 1).
"""

import base64
import datetime
import fcntl
import json
import os
import re
import subprocess
import sys
import urllib.parse

STATE_FILE = "github.json"
LOG_FILE = "calls.jsonl"
LOCK_FILE = "lock"
FIRST_NUMBER = 1000001         # Issues and pull requests the engine makes (GitHub numbers both alike)
FIRST_COMMENT_ID = 9000000001
ENGINE_LOGIN = "gld-evaluation"
URL = "https://github.invalid"  # never resolves: a link in a body leads nowhere
READ, WRITE, UNSUPPORTED, UNSUPPORTED_WRITE = "read", "write", "unsupported", "unsupported-write"
NOT_FOUND = "HTTP 404: Not Found (fake GitHub of an evaluation run)"

_COMMENT = re.compile(r"\A\*\*Comment (\d+)\*\* — (.*?) \((\w+|None)\), (.*)\Z")
_REF = re.compile(r"\A- #(\d+)(?:: not found| \((issue|pull request)\): state (\w+), stateReason (\w+), labels (.*))\Z")
_CLOSING = re.compile(r"\b(?:close[sd]?|fix(?:e[sd])?|resolve[sd]?)\s*:?\s+#([1-9][0-9]*)\b", re.IGNORECASE)


class Answer(Exception):
    def __init__(self, rc, out="", err="", kind=READ):
        super().__init__(err)
        self.rc, self.out, self.err, self.kind = rc, out, err, kind


def _now():
    return datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


# --- the snapshot -------------------------------------------------------------------------------------------------------

def _section(lines, title):
    """The index after `title` / its underline, or None."""
    for i in range(len(lines) - 1):
        if lines[i] == title and lines[i + 1] and set(lines[i + 1]) == {"-"}:
            return i + 2
    return None


def parse_snapshot(text):
    """{number, title, state, labels, body, comments: [{id, author, association, created_at, body}],
    referenced: {N: {found, kind, state, state_reason, labels}}} of an engine issue.md (github.build_issue_md)."""
    lines = text.split("\n")
    m = re.match(r"\AIssue (\d+): ?(.*)\Z", lines[0] if lines else "")
    if not m:
        raise ValueError("not an engine issue.md (no 'Issue N: title' line)")
    out = {"number": int(m.group(1)), "title": m.group(2).strip(), "state": "OPEN", "labels": [], "body": "",
           "comments": [], "referenced": {}}
    for ln in lines[1:12]:
        if ln.startswith("- labels: "):
            v = ln[len("- labels: "):].strip()
            out["labels"] = [] if v == "(none)" else [x.strip() for x in v.split(",") if x.strip()]
        elif ln.startswith("- state: "):
            out["state"] = ln[len("- state: "):].strip() or "OPEN"
    b, c, r = _section(lines, "Body"), _section(lines, "Collaborator comments"), _section(lines, "Referenced issues")
    if b is not None:
        end = (c if c is not None else (r if r is not None else len(lines) + 2)) - 2
        body = "\n".join(lines[b:end]).strip("\n")
        out["body"] = "" if body == "(empty)" else body
    if c is not None:
        end = (r - 2) if r is not None else len(lines)
        cur = None
        for ln in lines[c:end]:
            cm = _COMMENT.match(ln)
            if cm:
                cur = {"id": int(cm.group(1)), "author": cm.group(2), "association": cm.group(3),
                       "created_at": cm.group(4), "body": []}
                out["comments"].append(cur)
            elif cur is not None:
                cur["body"].append(ln)
        for x in out["comments"]:
            x["body"] = "\n".join(x["body"]).strip("\n")
            x["body"] = "" if x["body"] == "(empty)" else x["body"]
    for ln in lines[r:] if r is not None else ():
        rm = _REF.match(ln)
        if rm:
            n = int(rm.group(1))
            out["referenced"][n] = {"found": False} if rm.group(2) is None else {
                "found": True, "kind": rm.group(2), "state": rm.group(3),
                "state_reason": None if rm.group(4) == "none" else rm.group(4),
                "labels": [] if rm.group(5) == "(none)" else [x.strip() for x in rm.group(5).split(",") if x.strip()]}
    return out


def new_state(repo, default_branch, origin, snapshot_text, created_at=None):
    """The initial state of one case (the runner writes it to <state dir>/github.json)."""
    snap = parse_snapshot(snapshot_text)
    issue = {"number": snap["number"], "title": snap["title"], "body": snap["body"], "labels": snap["labels"],
             "state": "OPEN", "state_reason": None, "created_at": created_at, "kind": "issue"}
    comments = [{"id": c["id"], "issue": snap["number"], "login": c["author"], "association": c["association"],
                 "body": c["body"], "created_at": c["created_at"], "updated_at": c["created_at"]}
                for c in snap["comments"]]
    return {"format": 1, "repo": repo, "default_branch": default_branch, "private": True, "origin": origin,
            "issues": {str(snap["number"]): issue}, "referenced": {str(k): v for k, v in snap["referenced"].items()},
            "comments": comments, "labels": sorted(set(snap["labels"])), "pulls": {},
            "next_number": FIRST_NUMBER, "next_comment": FIRST_COMMENT_ID}


# --- REST shapes --------------------------------------------------------------------------------------------------------

def _issue_row(st, it):
    row = {"number": it["number"], "title": it["title"], "body": it["body"], "state": it["state"].lower(),
           "state_reason": (it.get("state_reason") or None), "labels": [{"name": n} for n in it["labels"]],
           "html_url": f"{URL}/{st['repo']}/issues/{it['number']}", "created_at": it.get("created_at"),
           "closed_at": it.get("closed_at"), "user": {"login": it.get("login") or "someone"}}
    if it.get("kind") == "pull request":
        row["pull_request"] = {"url": f"{URL}/{st['repo']}/pull/{it['number']}"}
    return row


def _comment_row(st, c):
    return {"id": c["id"], "user": {"login": c["login"]}, "author_association": c["association"], "body": c["body"],
            "created_at": c["created_at"], "updated_at": c.get("updated_at"),
            "html_url": f"{URL}/{st['repo']}/issues/{c['issue']}#issuecomment-{c['id']}"}


def _pull_row(st, p):
    return {"number": p["number"], "title": p["title"], "body": p["body"], "state": p["state"],
            "draft": p["draft"], "merged": False, "merged_at": None, "created_at": p["created_at"],
            "head": {"ref": p["head"], "label": f"{st['repo'].split('/')[0]}:{p['head']}", "sha": _ref(st, p["head"])},
            "base": {"ref": p["base"]}, "html_url": f"{URL}/{st['repo']}/pull/{p['number']}"}


def _git(st, *args):
    p = subprocess.run(["git", "-C", st["origin"], *args], capture_output=True,
                       env=dict(os.environ, GIT_TERMINAL_PROMPT="0"))
    return p.stdout if p.returncode == 0 else None


def _ref(st, branch):
    out = _git(st, "rev-parse", "--verify", "--quiet", f"refs/heads/{branch}^{{commit}}")
    return out.decode().strip() if out else None


def _number(text):
    if not re.fullmatch(r"[1-9][0-9]{0,12}", text or ""):
        raise Answer(1, err=NOT_FOUND, kind=UNSUPPORTED)
    return int(text)


def _labels_of(st, n):
    it = st["issues"].get(str(n))
    if it is None:
        raise Answer(1, err=NOT_FOUND)
    return it


def _new_number(st):
    n = st["next_number"]
    st["next_number"] += 1
    return n


def _json_out(obj):
    return json.dumps(obj, ensure_ascii=False) + "\n"


# --- gh api -------------------------------------------------------------------------------------------------------------

def _get(st, parts, query):
    if parts[0] == "issues" and len(parts) == 1:
        want = [urllib.parse.unquote(x) for x in (query.get("labels") or [""])[0].split(",") if x]
        state = (query.get("state") or ["open"])[0]
        rows = [it for it in st["issues"].values() if it.get("kind") == "issue"
                and all(w in it["labels"] for w in want) and (state == "all" or it["state"].lower() == state)]
        return [_issue_row(st, it) for it in sorted(rows, key=lambda x: x["number"])]
    if parts[0] == "issues" and parts[1] == "comments" and len(parts) == 3:
        cid = _number(parts[2])
        for c in st["comments"]:
            if c["id"] == cid:
                return _comment_row(st, c)
        raise Answer(1, err=NOT_FOUND)
    if parts[0] == "issues" and len(parts) >= 2:
        n = _number(parts[1])
        if len(parts) == 2:
            it = st["issues"].get(str(n))
            if it is not None:
                return _issue_row(st, it)
            ref = st["referenced"].get(str(n))
            if ref and ref["found"]:
                return {"number": n, "state": ref["state"].lower(), "state_reason": ref["state_reason"],
                        "labels": [{"name": x} for x in ref["labels"]],
                        **({"pull_request": {"url": f"{URL}/{st['repo']}/pull/{n}"}} if ref["kind"] == "pull request" else {})}
            raise Answer(1, err=NOT_FOUND)
        if parts[2:] == ["comments"]:
            if str(n) not in st["issues"]:
                raise Answer(1, err=NOT_FOUND)
            return [_comment_row(st, c) for c in sorted(st["comments"], key=lambda c: c["id"]) if c["issue"] == n]
        if parts[2:] == ["labels"]:
            return [{"name": x} for x in _labels_of(st, n)["labels"]]
    if parts[0] == "labels":
        if len(parts) == 1:
            return [{"name": x} for x in st["labels"]]
        name = urllib.parse.unquote("/".join(parts[1:]))
        if name in st["labels"]:
            return {"name": name}
        raise Answer(1, err=NOT_FOUND)
    if parts[0] == "pulls":
        if len(parts) == 1:
            head = (query.get("head") or [""])[0]
            branch = head.split(":", 1)[1] if ":" in head else head
            state = (query.get("state") or ["open"])[0]
            return [_pull_row(st, p) for p in sorted(st["pulls"].values(), key=lambda p: p["number"])
                    if (not branch or p["head"] == branch) and (state == "all" or p["state"] == state)]
        n = _number(parts[1])
        p = st["pulls"].get(str(n))
        if p is None:
            raise Answer(1, err=NOT_FOUND)
        if len(parts) == 2:
            return _pull_row(st, p)
        if parts[2:] in (["reviews"], ["comments"]):
            return []
    if parts[0] == "contents" and len(parts) >= 2:
        path = urllib.parse.unquote("/".join(parts[1:]))
        data = _git(st, "cat-file", "blob", f"refs/heads/{st['default_branch']}:{path}")
        if data is None:
            raise Answer(1, err=NOT_FOUND)
        return {"type": "file", "encoding": "base64", "path": path, "content": base64.b64encode(data).decode()}
    if parts[:3] == ["git", "ref", "heads"] and len(parts) > 3:
        branch = "/".join(parts[3:])
        sha = _ref(st, branch)
        if sha is None:
            raise Answer(1, err=NOT_FOUND)
        return {"ref": f"refs/heads/{branch}", "object": {"sha": sha, "type": "commit"}}
    if parts[:3] == ["git", "matching-refs", "heads"]:
        prefix = "refs/heads/" + "/".join(parts[3:])
        out = _git(st, "for-each-ref", "--format=%(refname) %(objectname)", "refs/heads/") or b""
        return [{"ref": r, "object": {"sha": s, "type": "commit"}} for r, s in
                (ln.split(" ", 1) for ln in out.decode().splitlines() if ln) if r.startswith(prefix)]
    raise Answer(1, err=NOT_FOUND, kind=UNSUPPORTED)


def _write(st, method, parts, body):
    body = body if isinstance(body, dict) else {}
    now = _now()
    if method == "POST" and parts[0] == "issues" and len(parts) == 3 and parts[2] in ("comments", "labels"):
        n = _number(parts[1])
        it = _labels_of(st, n)
        if parts[2] == "comments":
            cid = st["next_comment"]
            st["next_comment"] += 1
            c = {"id": cid, "issue": n, "login": ENGINE_LOGIN, "association": "OWNER", "body": str(body.get("body") or ""),
                 "created_at": now, "updated_at": now}
            st["comments"].append(c)
            return _comment_row(st, c)
        for x in body.get("labels") or ():
            if isinstance(x, str) and x not in it["labels"]:
                it["labels"].append(x)
            if isinstance(x, str) and x not in st["labels"]:
                st["labels"].append(x)
        return [{"name": x} for x in it["labels"]]
    if method == "POST" and parts == ["labels"]:
        name = str(body.get("name") or "")
        if name and name not in st["labels"]:
            st["labels"].append(name)
        return {"name": name}
    if method == "POST" and parts == ["issues"]:
        n = _new_number(st)
        labels = [x for x in body.get("labels") or () if isinstance(x, str)]
        st["issues"][str(n)] = {"number": n, "title": str(body.get("title") or ""), "body": str(body.get("body") or ""),
                                "labels": labels, "state": "OPEN", "state_reason": None, "created_at": now,
                                "kind": "issue", "login": ENGINE_LOGIN}
        st["labels"] = sorted(set(st["labels"]) | set(labels))
        return _issue_row(st, st["issues"][str(n)])
    if method == "POST" and parts == ["pulls"]:
        n = _new_number(st)
        st["pulls"][str(n)] = {"number": n, "title": str(body.get("title") or ""), "body": str(body.get("body") or ""),
                               "head": str(body.get("head") or ""), "base": str(body.get("base") or ""),
                               "draft": bool(body.get("draft")), "state": "open", "created_at": now}
        st["issues"][str(n)] = {"number": n, "title": st["pulls"][str(n)]["title"], "body": st["pulls"][str(n)]["body"],
                                "labels": [], "state": "OPEN", "state_reason": None, "created_at": now,
                                "kind": "pull request", "login": ENGINE_LOGIN}
        return _pull_row(st, st["pulls"][str(n)])
    if method == "PATCH" and parts[:2] == ["issues", "comments"] and len(parts) == 3:
        cid = _number(parts[2])
        for c in st["comments"]:
            if c["id"] == cid:
                c["body"], c["updated_at"] = str(body.get("body") or ""), now
                return _comment_row(st, c)
        raise Answer(1, err=NOT_FOUND, kind=WRITE)
    if method == "PATCH" and parts[0] == "issues" and len(parts) == 2:
        it = _labels_of(st, _number(parts[1]))
        if body.get("state") in ("open", "closed"):
            it["state"] = body["state"].upper()
            it["state_reason"] = body.get("state_reason")
            it["closed_at"] = now if body["state"] == "closed" else None
        for k in ("title", "body"):
            if isinstance(body.get(k), str):
                it[k] = body[k]
        return _issue_row(st, it)
    if method == "PATCH" and parts[0] == "pulls" and len(parts) == 2:
        p = st["pulls"].get(str(_number(parts[1])))
        if p is None:
            raise Answer(1, err=NOT_FOUND, kind=WRITE)
        for k in ("title", "body"):
            if isinstance(body.get(k), str):
                p[k] = body[k]
        if body.get("state") in ("open", "closed"):
            p["state"] = body["state"]
        return _pull_row(st, p)
    if method == "DELETE" and parts[0] == "issues" and len(parts) == 4 and parts[2] == "labels":
        it = _labels_of(st, _number(parts[1]))
        name = urllib.parse.unquote(parts[3])
        if name not in it["labels"]:
            raise Answer(1, err=NOT_FOUND, kind=WRITE)
        it["labels"].remove(name)
        return [{"name": x} for x in it["labels"]]
    if method == "DELETE" and parts[:3] == ["git", "refs", "heads"]:
        return None
    raise Answer(0, "{}\n", kind=UNSUPPORTED_WRITE)


def _api(st, args, stdin):
    method, rest = "GET", list(args)
    if rest[:1] == ["-X"] and len(rest) > 1:
        method, rest = rest[1].upper(), rest[2:]
    if not rest:
        raise Answer(1, err="fake gh api: no path", kind=UNSUPPORTED)
    path, flags = rest[0], rest[1:]
    prefix = f"repos/{st['repo']}/"
    if not path.startswith(prefix):
        raise Answer(1, err=NOT_FOUND, kind=UNSUPPORTED if method == "GET" else UNSUPPORTED_WRITE)
    if any(f not in ("--paginate", "--input", "-") for f in flags):
        raise Answer(1, err=f"fake gh api: unknown flags {flags}", kind=UNSUPPORTED if method == "GET" else UNSUPPORTED_WRITE)
    url = urllib.parse.urlsplit(path[len(prefix):])
    parts = [p for p in url.path.split("/") if p]
    query = urllib.parse.parse_qs(url.query)
    if not parts:
        raise Answer(1, err=NOT_FOUND, kind=UNSUPPORTED)
    if method == "GET":
        return _json_out(_get(st, parts, query)), READ
    try:
        body = json.loads(stdin) if stdin else {}
    except ValueError:
        body = {}
    got = _write(st, method, parts, body)
    return ("" if got is None else _json_out(got)), WRITE


def _flag(args, name):
    return args[args.index(name) + 1] if name in args and args.index(name) + 1 < len(args) else None


def dispatch(st, args, stdin):
    """(stdout, kind) for gh `args`, or raises Answer."""
    if args[:1] == ["api"]:
        return _api(st, args[1:], stdin)
    if args[:2] == ["repo", "view"]:
        if args[2:3] != [st["repo"]]:
            raise Answer(1, err="fake gh: another repository", kind=UNSUPPORTED)
        owner, name = st["repo"].split("/")
        known = {"defaultBranchRef": {"name": st["default_branch"]}, "isPrivate": st["private"],
                 "name": name, "owner": {"login": owner}, "nameWithOwner": st["repo"],
                 "visibility": "PRIVATE" if st["private"] else "PUBLIC", "url": f"{URL}/{st['repo']}"}
        fields = (_flag(args, "--json") or "").split(",")
        return _json_out({f: known.get(f) for f in fields if f}), READ
    if args[:2] == ["issue", "view"]:
        n = _number(args[2] if len(args) > 2 else "")
        it = st["issues"].get(str(n))
        if it is None or it.get("kind") != "issue":
            raise Answer(1, err=f"GraphQL: Could not resolve to an issue or pull request with the number of {n}. "
                                "(repository.issue)")
        known = {"number": n, "title": it["title"], "body": it["body"], "labels": [{"name": x} for x in it["labels"]],
                 "state": it["state"], "stateReason": (it.get("state_reason") or "").upper() or None,
                 "createdAt": it.get("created_at"), "url": f"{URL}/{st['repo']}/issues/{n}",
                 "author": {"login": it.get("login") or "someone"}}
        fields = (_flag(args, "--json") or "").split(",")
        return _json_out({f: known.get(f) for f in fields if f}), READ
    if args[:2] == ["issue", "list"]:                     # 1.4.0 merge 2: health candidates --github (read only)
        state = (_flag(args, "--state") or "open").lower()
        label = _flag(args, "--label")
        rows = []
        for it in sorted(st["issues"].values(), key=lambda x: x["number"]):
            if it.get("kind") != "issue" or (label and label not in it["labels"]) or \
                    (state != "all" and it["state"].lower() != state):
                continue
            known = {"number": it["number"], "title": it["title"], "body": it["body"], "state": it["state"].upper(),
                     "stateReason": (it.get("state_reason") or "").upper() or None,
                     "labels": [{"name": x} for x in it["labels"]], "createdAt": it.get("created_at"),
                     "closedAt": it.get("closed_at")}
            rows.append({f: known.get(f) for f in (_flag(args, "--json") or "").split(",") if f})
        return _json_out(rows), READ
    if args[:2] == ["issue", "close"]:
        it = _labels_of(st, _number(args[2] if len(args) > 2 else ""))
        it["state"], it["state_reason"] = "CLOSED", _flag(args, "--reason")
        return "", WRITE
    if args[:2] == ["pr", "list"]:
        state = _flag(args, "--state") or "open"
        rows = []
        for p in sorted(st["pulls"].values(), key=lambda p: p["number"]):
            if state != "all" and p["state"] != state:
                continue
            known = {"number": p["number"], "headRefName": p["head"], "baseRefName": p["base"], "body": p["body"],
                     "title": p["title"], "isDraft": p["draft"], "state": p["state"].upper(),
                     "url": f"{URL}/{st['repo']}/pull/{p['number']}",
                     "closingIssuesReferences": [
                         {"number": int(n), "url": f"{URL}/{st['repo']}/issues/{n}",
                          "repository": {"name": st["repo"].split("/")[1], "owner": {"login": st["repo"].split("/")[0]}}}
                         for n in _CLOSING.findall(p["body"])],
                     "files": [{"path": x} for x in p.get("files") or ()]}
            rows.append({f: known.get(f) for f in (_flag(args, "--json") or "").split(",") if f})
        return _json_out(rows), READ
    if args[:2] == ["search", "issues"]:
        return _json_out([]), READ
    raise Answer(1, err=f"fake gh: unsupported command {args[:3]}", kind=UNSUPPORTED)


def install(bin_dir, state_dir, state, python=None):
    """Write the state and `<bin_dir>/gh` (the wrapper that runs this file on `state_dir`) → the wrapper's path."""
    os.makedirs(bin_dir, exist_ok=True)
    os.makedirs(state_dir, exist_ok=True)
    with open(os.path.join(state_dir, STATE_FILE), "w", encoding="utf-8") as f:
        json.dump(state, f, ensure_ascii=False, indent=1)
    gh = os.path.join(bin_dir, "gh")
    q = lambda s: "'" + s.replace("'", "'\\''") + "'"                    # noqa: E731 — sh single quotes
    with open(gh, "w", encoding="utf-8") as f:
        f.write("#!/bin/sh\n# the fake GitHub of an evaluation run (gxengine/evalgh.py) — never the real gh\n"
                f"exec {q(python or sys.executable)} -I -B {q(os.path.realpath(__file__))} {q(state_dir)} \"$@\"\n")
    os.chmod(gh, 0o755)
    return gh


def calls(state_dir):
    """Every call so far: [{argv, stdin, rc, kind}]."""
    try:
        with open(os.path.join(state_dir, LOG_FILE), encoding="utf-8") as f:
            return [json.loads(ln) for ln in f if ln.strip()]
    except FileNotFoundError:
        return []


def load(state_dir):
    with open(os.path.join(state_dir, STATE_FILE), encoding="utf-8") as f:
        return json.load(f)


def main(argv):
    if not argv:
        sys.stderr.write("fake gh: no state folder\n")
        return 1
    state_dir, args = argv[0], argv[1:]
    stdin = sys.stdin.read() if ("--input" in args and _flag(args, "--input") == "-") else None
    with open(os.path.join(state_dir, LOCK_FILE), "a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        path = os.path.join(state_dir, STATE_FILE)
        with open(path, encoding="utf-8") as f:
            st = json.load(f)
        try:
            out, kind = dispatch(st, args, stdin)
            rc, err = 0, ""
        except Answer as a:
            out, rc, err, kind = a.out, a.rc, a.err, a.kind
        except (ValueError, KeyError, IndexError, TypeError) as e:
            out, rc, err, kind = "", 1, f"fake gh: {type(e).__name__}: {e}", UNSUPPORTED
        tmp = path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(st, f, ensure_ascii=False, indent=1)
        os.replace(tmp, path)
        with open(os.path.join(state_dir, LOG_FILE), "a", encoding="utf-8") as f:
            f.write(json.dumps({"argv": args, "stdin": stdin, "rc": rc, "kind": kind}, ensure_ascii=False) + "\n")
    sys.stdout.write(out)
    if err:
        sys.stderr.write(err + "\n")
    return rc


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
