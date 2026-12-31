"""The engine's GitHub layer through `gh` (design §4.3 summary, §6.2 issue input, §7.4, §7.6) — U10.

Only the engine writes to GitHub (comments, labels, PR). Every write goes through
outbound.prepare_text first (secret scan + full-width @/# + same-repo URL → ＃N, §7.6,
§7.12 S10). Labels use the `guild:` prefix; comment markers `<!-- guild:… -->` (§9.1).

Summary (§4.3): one summary comment per Issue, PATCHed in place; the stage label shows
the current step. New comments only in three cases: the assumption disclosure after the
plan slot (§7.4), needs_human, completion. Every engine comment id is recorded in
state.json `github.engine_comment_ids` and excluded from issue.md.

Tests use tests/fakes/bin/gh (argument log + fixture replies); no real GitHub call.

Shape of the calls (all REST through `gh api`, except the one `gh issue view` read):
  read   issue view <N> --repo <R> --json number,title,body,labels,state,stateReason,createdAt
         api repos/<R>/issues/<N>/comments --paginate
         api repos/<R>/issues/<M>                    (each `#M` in the body, issue.md)
         api repos/<R>/issues/<N>/labels             (before a label change)
         api repos/<R>/labels/<name>                 (does the stage label exist)
         api repos/<R>/pulls?head=<owner>:<branch>&state=all   (PR once)
  write  api -X POST|PATCH|DELETE <path> [--input -]   JSON body on stdin
Every path is under `repos/<R>/` — a call for another repository is refused before gh runs.
The whole outgoing body is neutralised and then scanned exactly as sent; the only engine
markup added after neutralising is the `<!-- guild:… -->` marker line and the one closing
line of the PR (`Closes #N`). Engine-composed bodies therefore use bold / setext
headings, never `#` headings.

Stage 3 (scope V8, E19–E21, A4; V13 E31): follow-up Issues (candidates, marker search, create,
duplicate comment, labels, the dry-run record), the PR body PATCH, the visibility fact, and the PR
review items of `resume --pr-review`. Section "stage 3" below lists their call shapes.

1.4.3 (jli #335: one `HTTP 504 Gateway Timeout` of `gh issue view` stopped the Issue for a human who only answered
rerun): a GitHub hiccup (transient(): 5xx, gateway / unavailable text, a connection reset, a time-out, GraphQL's
"Something went wrong"; 1.5.1 D7: a lost http2 stream / connection, jli #408) is tried again after RETRY_WAITS_S — never a 4xx, an auth error, a rate limit, a missing
Issue. Gh.call does it for a read and for a write that is the same when sent twice (call_kind); a write that would
make a second comment / Issue / PR is tried again only by its function here, after a look-up finds it did not land
(_post_comment, create_pr, create_followup, create_marked_issue, create_child). Each retry goes to `Gh.on_retry`
(the driver logs a warning); the failure that is left says how many tries it had (GhError.attempts).
"""

import base64
import hashlib
import json
import os
import re
import shutil
import subprocess
import time
import urllib.parse

from . import codes
from . import defaults
from . import epicgraph
from . import fsafe
from . import issuerefs
from . import outbound

COLLABORATOR_ASSOCIATIONS = ("OWNER", "MEMBER", "COLLABORATOR")
SUMMARY_MARKER = defaults.MARKER_PREFIX + "summary -->"
MAX_REFERENCED = 50          # `#N` lookups for one issue.md; the rest are listed as not looked up
TIMEOUT_S = 120
LABEL_COLOR = "5319e7"

_REPO_RE = re.compile(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$")
_NAME_RE = re.compile(r"^[a-z][a-z0-9-]*$")
_REFUSED_RE = re.compile(r"HTTP 4[0-9][0-9]\b")

RETRY_WAITS_S = (2, 4, 8)
"""1.4.3: the waits before the 2nd, 3rd and 4th try of a call GitHub answered with a hiccup (transient()). Why these:
the 504 of jli #335 was gone by the human's rerun 11 minutes later and GitHub's own guidance for a 5xx is to retry
with exponential back-off; 2+4+8 = 14 s of waiting is small next to one step (tens of seconds to minutes) and to a
human's answer, and four tries cover a blip of up to ~15 s without hiding an outage — that one still stops, as
before. A time-out costs TIMEOUT_S per try, so the worst case of one call is 4 × TIMEOUT_S + 14 s."""
RETRY_RECORDS_MAX = 50          # Gh.retried keeps the newest ones

_TRANSIENT_RE = re.compile(
    r"HTTP 5[0-9][0-9]\b|Gateway Time-?out|Bad Gateway|Service Unavailable|Internal Server Error"
    r"|connection reset|unexpected EOF|i/o timeout|TLS handshake timeout|context deadline exceeded"
    r"|Client\.Timeout exceeded|Something went wrong while executing your query"
    r"|couldn't respond to your request in time"
    # 1.5.1 D7 (jli #408): a stream or connection Go's net/http / http2 lost, said with no HTTP status. #408 was
    # `Patch "…": http2: Transport: cannot retry err [stream error: stream ID 1; REFUSED_STREAM; received from peer]
    # after Request.Body was written`; word_app flow had gh's DNS text `error connecting to api.github.com`.
    r"|stream error: stream ID|REFUSED_STREAM|GOAWAY|http2: client connection lost|use of closed network connection"
    r"|broken pipe|connect: (?:connection refused|operation timed out|connection timed out|network is unreachable"
    r"|no route to host)|timeout awaiting response headers|server closed idle connection"
    r"|error connecting to \S+\s+check your internet connection|:[ \t]*EOF[ \t]*$", re.IGNORECASE | re.MULTILINE)
_NEVER_RETRY_RE = re.compile(
    r"HTTP 4[0-9][0-9]\b|rate limit|abuse detection|gh auth login|Bad credentials|Could not resolve to|x509:",
    re.IGNORECASE)


class GhError(Exception):
    """A gh call failed (rc != 0). → infra (§5.1 `op` failure). `.args_`, `.returncode`, `.stderr`.
    1.4.3: `.attempts` (how many times gh ran for it) and `.waited_s` (the seconds waited between)."""

    def __init__(self, message, args_=(), returncode=None, stderr=""):
        super().__init__(message)
        self.args_ = tuple(args_)
        self.returncode = returncode
        self.stderr = stderr
        self.attempts = 1
        self.waited_s = 0

    @property
    def not_found(self):
        return "HTTP 404" in (self.stderr or "") or "Not Found" in (self.stderr or "")

    @property
    def outside_transient(self):
        """1.5.7 E P8: codes.TransientKind.GITHUB when this failure is a GitHub hiccup (transient — after the retries
        Gh.call gave it, or a write tried once), else None: the engine's catch-all stops it infra-stop, not
        engine-error (word_app #1918: a 503 longer than RETRY_WAITS_S at the start)."""
        return "github" if transient(self) else None


def transient(e):
    """1.4.3: True when GhError `e` is a GitHub hiccup worth one more try — a 5xx, a gateway / unavailable answer, a
    reset or timed-out connection, GraphQL's "Something went wrong"; gh killed after TIMEOUT_S. 1.5.1 D7: also a
    stream or connection Go's net/http / http2 lost (REFUSED_STREAM, GOAWAY, a lost / closed connection, a broken
    pipe, a refused or unreachable dial, a bare EOF, gh's DNS "error connecting to"). Never a 4xx (refused, not found,
    unprocessable), an auth error, a rate limit (primary or secondary: waiting seconds does not lift it) or a
    certificate error (x509), nor a gh that could not start."""
    if not isinstance(e, GhError):
        return False
    text = e.stderr or ""
    if e.returncode is None and text == "timeout":
        return True
    if _NEVER_RETRY_RE.search(text):
        return False
    return bool(_TRANSIENT_RE.search(text))


READ, REPEATABLE, DELETE, CREATE_LABEL, ONCE = "read", "repeatable", "delete", "create-label", "once"
_READ_COMMANDS = {("issue", "view"), ("issue", "list"), ("pr", "view"), ("pr", "list"), ("repo", "view"),
                  ("search", "issues"), ("search", "prs"), ("project", "view"), ("project", "field-list")}
_REPEATABLE_COMMANDS = {("issue", "close"), ("project", "item-add"), ("project", "item-edit")}
"""1.5.7 B: `project item-add` answers the card a project has (measured 03-sprint-board.md §1.1e: the same item id,
exit 0 — no second card), `project item-edit` writes the same value again."""
_FIELD_FLAGS = ("-f", "-F", "--field", "--raw-field", "--input")
_ISSUE_LABELS_RE = re.compile(r"^repos/[^/]+/[^/]+/issues/[0-9]+/labels$")
_LABELS_RE = re.compile(r"^repos/[^/]+/[^/]+/labels$")


def call_kind(args):
    """1.4.3: what one more try of `gh <args>` does on GitHub —
      READ          nothing (gh api GET / graphql query, issue|pr|repo view, issue|pr list, search)
      REPEATABLE    the same again (PATCH / PUT: the same fields; POST issues/<N>/labels: a label it has is kept;
                    `gh issue close`: a closed Issue stays closed; 1.5.7 B `gh project item-add` / `item-edit`)
      DELETE        nothing more — a 404 on a later try means an earlier one landed
      CREATE_LABEL  POST labels — a 422 already_exists on a later try means an earlier one landed
      ONCE          a second comment / Issue / PR (or anything not known): Gh.call never tries it again."""
    a = [str(x) for x in args]
    if a[:1] != ["api"]:
        if tuple(a[:2]) in _READ_COMMANDS:
            return READ
        return REPEATABLE if tuple(a[:2]) in _REPEATABLE_COMMANDS else ONCE
    method, path, query, i = None, None, None, 1
    while i < len(a):
        x = a[i]
        if x in ("-X", "--method") and i + 1 < len(a):
            method, i = a[i + 1].upper(), i + 2
            continue
        if x.startswith("--method="):
            method = x.split("=", 1)[1].upper()
        elif x in _FIELD_FLAGS and i + 1 < len(a):
            if a[i + 1].startswith("query="):
                query = a[i + 1][len("query="):]
            i += 2
            continue
        elif path is None and not x.startswith("-"):
            path = x
        i += 1
    if path == "graphql":
        return ONCE if query is None or re.match(r"\s*mutation\b", query) else READ
    if method is None:
        method = "POST" if any(x in _FIELD_FLAGS for x in a) else "GET"
    if method == "GET":
        return READ
    if method in ("PATCH", "PUT"):
        return REPEATABLE
    if method == "DELETE":
        return DELETE
    if method == "POST" and path and _ISSUE_LABELS_RE.match(path):
        return REPEATABLE
    if method == "POST" and path and _LABELS_RE.match(path):
        return CREATE_LABEL
    return ONCE


def _landed_before(kind, e):
    """A later try of a DELETE / CREATE_LABEL that GitHub answers "it is already so": an earlier try landed."""
    return (kind == DELETE and e.not_found) or (kind == CREATE_LABEL and "already_exists" in (e.stderr or ""))


def _short(e):
    text = " ".join(str(e.stderr or e).split())
    return text[:200]


def _what(args):
    """`gh <args>` for a log line: the command and the path, never a body or a query."""
    a = [str(x) for x in args]
    keep = []
    for x in a[:6]:
        if x.startswith("query=") or x in _FIELD_FLAGS or x == "--paginate":
            break
        keep.append(x)
    return " ".join(keep)[:160]


def retry_waits(gh):
    """The waits `gh` retries with — a github.Gh's own; () for anything else (a test double, a bounded reader)."""
    w = getattr(gh, "retry_waits", ())
    return tuple(w) if isinstance(w, (tuple, list)) else ()


def note_retry(gh, args, attempt, e, wait_s):
    """Record one retry on `gh` (gh.retried, newest last, capped) and tell gh.on_retry when set."""
    rec = {"call": _what(args), "attempt": attempt, "error": _short(e), "wait_s": wait_s}
    log = getattr(gh, "retried", None)
    if isinstance(log, list):
        log.append(rec)
        del log[:-RETRY_RECORDS_MAX]
    cb = getattr(gh, "on_retry", None)
    if callable(cb):
        cb(rec)
    return rec


def tried(e, attempts, waited_s):
    """`e` with how many tries it had: `.attempts`, `.waited_s` and its message ends with them. Returns `e`."""
    if attempts > 1 and getattr(e, "attempts", 1) <= 1:
        e.attempts, e.waited_s = attempts, waited_s
        e.args = (f"{e.args[0] if e.args else e} [tried {attempts} times over {waited_s}s]",)
    return e


def failure_data(e):
    """The log `data` of a stop for GhError `e`: {gh: {attempts, waited_s, last_error}} (1.4.3), None for others."""
    if not isinstance(e, GhError):
        return None
    return {"gh": {"attempts": getattr(e, "attempts", 1), "waited_s": getattr(e, "waited_s", 0),
                   "last_error": _short(e)}}


def _number(n):
    if isinstance(n, bool) or not isinstance(n, int) or n <= 0:
        raise ValueError(f"issue/PR number must be a positive int, got {n!r}")
    return n


def _gh_env(env):
    e = dict(os.environ if env is None else env)
    for k in ("GH_REPO", "GH_PAGER", "PAGER", "GH_DEBUG"):
        e.pop(k, None)
    e.update({"GH_PROMPT_DISABLED": "1", "GH_NO_UPDATE_NOTIFIER": "1", "NO_COLOR": "1",
              "GH_SPINNER_DISABLED": "1", "GH_PAGER": "cat"})
    return e


def _loads_concat(text):
    """Parse gh output: one JSON value, or several (`--paginate` prints one array per page)."""
    dec = json.JSONDecoder()
    vals, i, n = [], 0, len(text)
    while True:
        while i < n and text[i].isspace():
            i += 1
        if i >= n:
            break
        val, i = dec.raw_decode(text, i)
        vals.append(val)
    if not vals:
        return None
    if len(vals) == 1:
        return vals[0]
    if all(isinstance(v, list) for v in vals):
        return [x for v in vals for x in v]
    raise GhError("gh printed several JSON values that are not pages of one list")


class Gh:
    """Runs `gh` with a scrubbed-but-authenticated env (the engine's own, outside any sandbox).

    `bin` defaults to the first `gh` on PATH (tests put the fake first). `plugin_root` is
    the plugin install path whose secret scanner every write goes through — a Gh without
    one can read but every write fails (outbound.ScanError, fail-closed).
    """

    def __init__(self, repo, bin="gh", env=None, plugin_root=None):
        if not isinstance(repo, str) or not _REPO_RE.match(repo):
            raise ValueError(f"repo must be owner/name, got {repo!r}")
        self.repo = repo
        self.owner = repo.split("/", 1)[0]
        self.env = _gh_env(env)
        resolved = bin if os.path.isabs(bin) else shutil.which(bin, path=self.env.get("PATH", ""))
        if not resolved:
            raise GhError(f"{bin!r} not found on PATH")
        self.bin = resolved
        self.plugin_root = plugin_root
        self.retry_waits = tuple(RETRY_WAITS_S)     # 1.4.3
        self.sleep = time.sleep
        self.retried = []
        self.on_retry = None

    def call(self, *args, input=None, timeout=None):
        """Run `gh <args>`; return stdout (str). Raises GhError. `timeout` (seconds, default TIMEOUT_S) — 1.1.11:
        the GitHub facts (ghfacts) use a shorter one.

        1.4.3: a READ / REPEATABLE / DELETE / CREATE_LABEL call (call_kind) that GitHub answers with a hiccup
        (transient) runs again after each of `retry_waits`; a later try GitHub answers "already so" (_landed_before)
        is the earlier try's success. ONCE calls run once (their function looks before it tries again). A caller that
        gives `timeout` bounds its own time (ghfacts / measure: a call and time cap, a failed look-up is written down,
        never a stop) and gets one try. The error left has `.attempts` / `.waited_s` (tried)."""
        kind = call_kind(args)
        waits = () if timeout is not None or kind == ONCE else tuple(self.retry_waits)
        waited = 0
        for n in range(len(waits) + 1):
            try:
                return self._run(args, input, timeout)
            except GhError as e:
                if n and _landed_before(kind, e):
                    return ""
                if n >= len(waits) or not transient(e):
                    raise tried(e, n + 1, waited)
                note_retry(self, args, n + 1, e, waits[n])
                self.sleep(waits[n])
                waited += waits[n]

    def _run(self, args, input, timeout):
        argv = [self.bin, *args]
        try:
            p = subprocess.run(argv, env=self.env, cwd="/", text=True,
                               input=input, stdin=None if input is not None else subprocess.DEVNULL,
                               stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=timeout or TIMEOUT_S)
        except subprocess.TimeoutExpired:
            raise GhError(f"gh {' '.join(args[:3])}: timed out", args, None, "timeout") from None
        except OSError as e:
            raise GhError(f"gh could not start: {e}", args, None, str(e)) from None
        if p.returncode != 0:
            raise GhError(f"gh {' '.join(args[:4])}: rc={p.returncode}: {p.stderr.strip()[:300]}",
                          args, p.returncode, p.stderr)
        return p.stdout

    def path(self, *parts):
        return "repos/" + self.repo + "/" + "/".join(str(p) for p in parts)

    def api(self, method, path, fields=None, paginate=False):
        """`gh api -X <method> <path>` with JSON fields; returns the parsed JSON.

        GET carries no `-X`. `fields` (a dict) goes as the JSON body on stdin (`--input -`).
        The path must be under `repos/<this repo>/`.
        """
        method = method.upper()
        if method not in ("GET", "POST", "PATCH", "PUT", "DELETE"):
            raise ValueError(f"unsupported method {method!r}")
        if (not isinstance(path, str) or not path.startswith("repos/" + self.repo + "/")
                or any(c.isspace() for c in path) or ".." in path):
            raise GhError(f"refused gh api path outside {self.repo}: {path!r}")
        args = ["api"]
        if method != "GET":
            args += ["-X", method]
        args.append(path)
        if paginate:
            args.append("--paginate")
        body = None
        if fields is not None:
            args += ["--input", "-"]
            body = json.dumps(fields, ensure_ascii=False)
        out = self.call(*args, input=body)
        try:
            return _loads_concat(out)
        except ValueError as e:
            raise GhError(f"gh api {path}: unparsable output ({e})") from None


def _label_names(labels):
    out = []
    for lab in labels or ():
        name = lab.get("name") if isinstance(lab, dict) else lab
        if isinstance(name, str):
            out.append(name)
    return out


def read_issue(gh, number):
    """{number, title, body, labels, state, comments: [{id, author, authorAssociation, body, createdAt}]}.

    Also `stateReason` and `createdAt` (the Issue's, ISO-8601 UTC; None when GitHub did not say). Labels are names.
    """
    _number(number)
    raw = gh.call("issue", "view", str(number), "--repo", gh.repo, "--json",
                  "number,title,body,labels,state,stateReason,createdAt")
    try:
        it = json.loads(raw)
    except ValueError as e:
        raise GhError(f"issue view {number}: unparsable output ({e})") from None
    if it.get("number") != number:
        raise GhError(f"issue view {number}: answered for {it.get('number')!r}")
    rows = gh.api("GET", gh.path("issues", number, "comments"), paginate=True) or []
    if not isinstance(rows, list):
        raise GhError("comments: not a list")
    comments = []
    for c in rows:
        cid = c.get("id")
        if isinstance(cid, bool) or not isinstance(cid, int):
            raise GhError(f"comment without an integer id: {cid!r}")
        comments.append({
            "id": cid,
            "author": (c.get("user") or {}).get("login"),
            "authorAssociation": c.get("author_association"),
            "body": c.get("body") or "",
            "createdAt": c.get("created_at"),
        })
    comments.sort(key=lambda c: c["id"])
    return {
        "number": number,
        "title": it.get("title") or "",
        "body": it.get("body") or "",
        "labels": _label_names(it.get("labels")),
        "state": it.get("state"),
        "stateReason": it.get("stateReason"),
        "createdAt": it.get("createdAt"),        # readiness E4: when the Issue was written (history.py)
        "comments": comments,
    }


EPIC_LABEL = defaults.LABEL_PREFIX + defaults.EPIC_LABEL_NAME          # readiness T1 P3
CHILD_LABEL = defaults.LABEL_PREFIX + defaults.CHILD_LABEL_NAME
DONE_LABEL = defaults.LABEL_PREFIX + defaults.DONE_LABEL_NAME          # readiness T1 R4-12


def has_label(issue, name):
    """True when the Issue carries label `name` (GitHub label names compare case-insensitively)."""
    want = name.strip().lower()
    return any(n.strip().lower() == want for n in _label_names(issue.get("labels")))


def default_branch_file(gh, path):
    """The text of `path` on the repository's default branch (GitHub's contents API, a read), None when it is not
    there. GhError when GitHub does not answer, the answer is not a file, or it is not UTF-8."""
    try:
        got = gh.api("GET", gh.path("contents", path))
    except GhError as e:
        if e.not_found:
            return None
        raise
    if not isinstance(got, dict) or got.get("type") != "file" or got.get("encoding") != "base64":
        raise GhError(f"{path} on the default branch is not a file GitHub gives in base64")
    try:
        return base64.b64decode(got.get("content") or "").decode("utf-8")
    except (ValueError, UnicodeDecodeError) as e:
        raise GhError(f"{path} on the default branch is unreadable: {e}") from None


def parent_issue(body):
    """The number in the `Parent Issue: #P` line `plan` / `design` write into a child's body, or None (the one key of
    epicgraph.parent_of — the epic supervisor finds the children with it)."""
    return epicgraph.parent_of(body)


def issue_state(gh, number):
    """"OPEN" / "CLOSED" of Issue `number`, None when it does not exist or is a pull request."""
    info = _ref_info(gh, _number(number))
    return info["state"] if info["found"] and info["kind"] == "issue" else None


def _is_collaborator(comment):
    return comment.get("authorAssociation") in COLLABORATOR_ASSOCIATIONS


def collaborator_comments(issue, engine_comment_ids):
    """Comments that may reach a role: collaborator-written and not an engine comment (by id)."""
    engine = set(engine_comment_ids or ())
    return [c for c in issue.get("comments", ()) if c["id"] not in engine and _is_collaborator(c)]


def referenced_numbers(body, own=None, stage=1):
    """Every `#N` in the body, ascending, without `own` (issuerefs; stage >= 4: ranges too, H20)."""
    return issuerefs.referenced_numbers(body, own=own, stage=stage)


def _ref_info(gh, n):
    """1.1.13: a referenced Issue GitHub answers 410 for (deleted) is not found, like a 404 — one deleted `#N` in a
    body made issue.md fail, and with it every start and resume of the Issue. Other errors still raise (fail-closed)."""
    try:
        row = gh.api("GET", gh.path("issues", n))
    except GhError as e:
        if e.not_found or "HTTP 410" in (e.stderr or ""):
            return {"number": n, "found": False}
        raise
    if not isinstance(row, dict) or row.get("number") != n:
        raise GhError(f"issues/{n}: unexpected answer")
    return {
        "number": n, "found": True,
        "kind": "pull request" if row.get("pull_request") else "issue",
        "state": (row.get("state") or "").upper() or None,
        "stateReason": (row.get("state_reason") or "").upper() or None,
        "labels": _label_names(row.get("labels")),
    }


def prerequisite_state(gh, n):
    """1.5.7 P5: codes.PrerequisiteState value of `#n` of this repository — one `issues/<n>` read (it answers for a
    pull request too, with `pull_request.merged_at`). open; done = an Issue closed as completed (or with no reason, an
    older close) or a merged pull request; dropped = closed otherwise (not planned, a duplicate, a pull request closed
    without merge); missing = 404 / 410. Any other error raises GhError (the caller keeps waiting)."""
    P = codes.PrerequisiteState
    try:
        row = gh.api("GET", gh.path("issues", _number(n)))
    except GhError as e:
        if e.not_found or "HTTP 410" in (e.stderr or ""):
            return P.MISSING.value
        raise
    if not isinstance(row, dict) or row.get("number") != n or str(row.get("state") or "").lower() not in ("open",
                                                                                                         "closed"):
        raise GhError(f"issues/{n}: no state in the answer")
    if str(row["state"]).lower() == "open":
        return P.OPEN.value
    pr = row.get("pull_request")
    if isinstance(pr, dict):
        return P.DONE.value if pr.get("merged_at") else P.DROPPED.value
    reason = str(row.get("state_reason") or "").lower()
    return P.DONE.value if reason in ("", "completed") else P.DROPPED.value


def build_issue_md(gh, issue, engine_comment_ids, stage=1, stacked_on=None, stacked_pr=None):
    """issue.md text (§6.2): body + collaborator comments (engine comments excluded by id,
    non-collaborators excluded) + every `#N` referenced in the body with state, stateReason, labels.
    1.1.6 (F1): `stacked_on` = D when this Issue's branch is stacked on gld/<D> (a sprint / epic member): one line says
    #D's change is in the base, so a dependency on #D is met although #D is still open. 1.5.11 S: `stacked_pr` =
    {number, branch, closes} of a person's `--base` pull request — the same line for its work and the Issues it
    closes."""
    n = issue["number"]
    out = [f"Issue {n}: {issue.get('title') or ''}".rstrip(), "=" * 8, ""]
    out.append(f"- state: {issue.get('state') or 'unknown'}")
    out.append(f"- labels: {', '.join(issue.get('labels') or ()) or '(none)'}")
    if stacked_on is not None:
        out.append(f"- stacked on: #{int(stacked_on)} — this Issue's branch starts from gld/{int(stacked_on)}, so the "
                   f"change of #{int(stacked_on)} is in its base: a dependency on #{int(stacked_on)} is met")
    if stacked_pr:
        p, cl = int(stacked_pr["number"]), [int(c) for c in stacked_pr.get("closes") or ()]
        out.append(f"- stacked on: pull request #{p} — this Issue's branch starts from its head "
                   f"({str(stacked_pr.get('branch') or '?')}), so the change of pull request #{p}"
                   + (f" (it closes {', '.join(f'#{c}' for c in cl)})" if cl else "")
                   + " is in its base: a dependency on "
                   + (", ".join(f"#{c}" for c in cl) + f" or pull request #{p}" if cl else f"pull request #{p}")
                   + " is met")
    out += ["", "Body", "----", "", (issue.get("body") or "").rstrip() or "(empty)", ""]
    comments = collaborator_comments(issue, engine_comment_ids)
    out += ["Collaborator comments", "---------------------", ""]
    if not comments:
        out += ["(none)", ""]
    for c in comments:
        out.append(f"**Comment {c['id']}** — {c.get('author') or '?'} ({c.get('authorAssociation')}), "
                   f"{c.get('createdAt') or '?'}")
        out += ["", c["body"].rstrip() or "(empty)", ""]
    refs = referenced_numbers(issue.get("body"), own=n, stage=stage)
    out += ["Referenced issues", "-----------------", ""]
    if not refs:
        out.append("(none)")
    for r in refs[:MAX_REFERENCED]:
        info = _ref_info(gh, r)
        if not info["found"]:
            out.append(f"- #{r}: not found")
            continue
        out.append(f"- #{r} ({info['kind']}): state {info['state'] or 'unknown'}, "
                   f"stateReason {info['stateReason'] or 'none'}, "
                   f"labels {', '.join(info['labels']) or '(none)'}")
    if len(refs) > MAX_REFERENCED:
        rest = refs[MAX_REFERENCED:]
        out.append(f"- not looked up ({len(rest)} more): " + ", ".join(f"#{r}" for r in rest))
    return "\n".join(out).rstrip() + "\n"


def has_decision_marker(issue, engine_comment_ids):
    """D18: a `<!-- guild:plan-decision -->` block exists in the Issue body or a comment that
    may reach a role (collaborator-written, not the engine's — the issue.md filter). The
    engine looks only at whether the marker is there; the leader reads the block."""
    marker = defaults.PLAN_DECISION_MARKER
    if marker in (issue.get("body") or ""):
        return True
    return any(marker in (c.get("body") or "") for c in collaborator_comments(issue, engine_comment_ids))


def referenced_issue_states(gh, issue, stage=1):
    """[{number, state, state_reason}] of every `#N` the body references (the issue.md facts,
    plan-gate input §2.1). Not found → state / state_reason null. At most MAX_REFERENCED."""
    out = []
    for r in referenced_numbers(issue.get("body"), own=issue["number"], stage=stage)[:MAX_REFERENCED]:
        info = _ref_info(gh, r)
        out.append({"number": r, "state": info.get("state") if info["found"] else None,
                    "state_reason": info.get("stateReason") if info["found"] else None})
    return out


def new_collaborator_comments(issue, engine_comment_ids, last_seen_id):
    """Collaborator comments newer than the watermark, not written by the engine (§7.4, E8).

    "Newer" = comment id greater than `last_seen_id` (GitHub ids increase); None = all.
    """
    return [c for c in collaborator_comments(issue, engine_comment_ids)
            if last_seen_id is None or c["id"] > last_seen_id]


def comment_watermark(issue, last_seen_id=None):
    """The new `last_seen_comment_id` after reading `issue`: the largest comment id seen."""
    ids = [c["id"] for c in issue.get("comments", ())]
    if last_seen_id is not None:
        ids.append(last_seen_id)
    return max(ids) if ids else None


def _marker(name):
    if not _NAME_RE.match(name or ""):
        raise ValueError(f"marker name must match {_NAME_RE.pattern}, got {name!r}")
    return f"{defaults.MARKER_PREFIX}{name} -->"


def _outgoing(gh, text, head="", tail=""):
    """The text exactly as it will be sent: engine head + neutralised text + engine tail, scanned once. 1.5.2 A: the
    running user's home path becomes `~` (outbound.mask_home) — a run's output, a role's note, a log line."""
    final = outbound.mask_home(head + outbound.neutralise(text, gh.repo) + tail)
    return outbound.check_text(final, gh.plugin_root)


def _comment_id(row, expect=None):
    cid = row.get("id") if isinstance(row, dict) else None
    if isinstance(cid, bool) or not isinstance(cid, int) or (expect is not None and cid != expect):
        raise GhError(f"comment write answered with id {cid!r}")
    return cid


def marked_comment_id(rows, marker=None, same=None):
    """The id of the first comment of `rows` (GitHub comment rows, oldest first) whose first line is `marker` (or
    `same(first_line)` holds) and that a collaborator wrote, else None — what every "the engine wrote it already"
    look-up asks. 1.2.0 H2: only a collaborator's comment counts (the engine's account is one) — an outsider who posts
    the marker line first neither stops an engine comment nor gets the engine to edit theirs as its own."""
    for c in rows or ():
        if not isinstance(c, dict) or not _assoc_ok(c):
            continue
        first = (c.get("body") or "").split("\n", 1)[0].strip()
        if (marker is not None and first == marker) or (same is not None and same(first)):
            return _comment_id(c)
    return None


def _landed(rows, text, known=()):
    """The id of the newest comment of `rows` that is `text` exactly — its first line the marker (marked_comment_id:
    a collaborator's only) and the whole body the same — and that is not one of `known` (the ids the caller already
    recorded as its own), else None. 1.2.0 H2-R2: a POST that landed before the engine kept its id."""
    if not isinstance(rows, list):
        return None
    known = set(known or ())
    same = [c for c in rows if isinstance(c, dict) and c.get("id") not in known
            and (c.get("body") or "").rstrip() == text.rstrip()]
    return marked_comment_id(same[::-1], text.split("\n", 1)[0].strip())


def _post_comment(gh, number, text, known=None):
    """POST comment `text` on Issue / PR `number` → its id. 1.2.0 H2 (B4): when gh does not give the answer — a time-out,
    a 5xx, an answer without an id — the POST may have landed all the same; before the error goes up, the comments are
    read and a collaborator's comment with exactly `text` (the newest) is taken as this one, so the caller's retry never
    writes it twice. A 4xx (GitHub refused it) and a comment not found raise the POST's own GhError.
    1.2.0 H2-R2: `known` (the comment ids the caller recorded as its own; None = no look-up, as before) — the comments
    are read BEFORE the POST and a collaborator's comment that is `text` exactly and not a known one is taken as this
    one (_landed): an engine that died after its POST landed and before it kept the id does not write it again on the
    next run. A failed read posts as before. The B4 read after a lost answer skips the known ids too.
    1.4.3: a hiccup (transient) whose B4 read finds no such comment is POSTed again after retry_waits(gh) — the read
    before every new try is what keeps it from being written twice."""
    path = gh.path("issues", number, "comments")
    if known is not None:
        try:
            found = _landed(gh.api("GET", path, paginate=True) or [], text, known)
        except GhError:
            found = None
        if found is not None:
            return found
    skip = set(known or ())

    def look():
        rows = gh.api("GET", path, paginate=True) or []
        hits = [c for c in rows if isinstance(c, dict) and _assoc_ok(c) and c.get("id") not in skip
                and (c.get("body") or "").rstrip() == text.rstrip()] if isinstance(rows, list) else []
        return _comment_id(hits[-1]) if hits else None

    waits, waited = retry_waits(gh), 0
    for n in range(len(waits) + 1):
        try:
            return _comment_id(gh.api("POST", path, {"body": text}))
        except GhError as e:
            if _REFUSED_RE.search(e.stderr or ""):
                raise tried(e, n + 1, waited)
            again = n < len(waits) and transient(e)
            if again:
                note_retry(gh, ("api", "-X", "POST", path), n + 1, e, waits[n])
                gh.sleep(waits[n])
                waited += waits[n]
            try:
                found = look()
            except GhError:
                raise tried(e, n + 1, waited) from None
            if found is not None:
                return found
            if not again:
                raise tried(e, n + 1, waited)


def _create_once(gh, path, post, look):
    """1.4.3: `post()` — a write that makes something new (an Issue, a PR) — once; when GitHub answers with a hiccup
    (transient), wait retry_waits(gh)[n], then `look()` (the thing made by this write, or None) and only when it is
    not there `post()` again. A failed look-up leaves the write's own error (fail-closed: never a second one)."""
    waits, waited = retry_waits(gh), 0
    for n in range(len(waits) + 1):
        try:
            return post()
        except GhError as e:
            if n >= len(waits) or not transient(e):
                raise tried(e, n + 1, waited)
            note_retry(gh, ("api", "-X", "POST", path), n + 1, e, waits[n])
            gh.sleep(waits[n])
            waited += waits[n]
            try:
                found = look()
            except GhError:
                raise tried(e, n + 1, waited) from None
            if found is not None:
                return found


def upsert_summary(gh, number, comment_id, body, known=None):
    """PATCH the summary comment (or create it when comment_id is None). Returns the id. `known`: _post_comment's
    (1.2.0 H2-R2)."""
    _number(number)
    text = _outgoing(gh, body, head=SUMMARY_MARKER + "\n")
    if comment_id is None:
        return _post_comment(gh, number, text, known)
    _number(comment_id)
    return _comment_id(gh.api("PATCH", gh.path("issues", "comments", comment_id), {"body": text}), comment_id)


WORK_LOG_MARKER_NAME = "work-log"


def upsert_work_log(gh, pr_number, comment_id, body):
    """1.1.6 (human decision 12-01): the work log — ONE engine comment on the PR, first line its marker, edited in place
    every round. `comment_id` known → PATCH it. Unknown (the first write, or a crash after a POST that landed before
    the id was saved) → the PR's comments are read first and a comment whose first line is the marker is PATCHed, so
    a retry never adds a second one; only when there is none is it POSTed. Returns the id; GhError on any failure (the
    caller warns — the PR itself is never at stake)."""
    _number(pr_number)
    marker = _marker(WORK_LOG_MARKER_NAME)
    text = _outgoing(gh, body, head=marker + "\n")
    if comment_id is None:
        rows = gh.api("GET", gh.path("issues", pr_number, "comments"), paginate=True) or []
        if not isinstance(rows, list):
            raise GhError("comments: not a list")
        comment_id = marked_comment_id(rows, marker)
        if comment_id is None:
            return _post_comment(gh, pr_number, text)
    _number(comment_id)
    return _comment_id(gh.api("PATCH", gh.path("issues", "comments", comment_id), {"body": text}), comment_id)


def post_comment(gh, number, body, marker="comment", known=None):
    """A new comment (assumptions / needs_human / completion only). Returns the id. `known`: _post_comment's — the
    caller's recorded comment ids, so the same text already landed but not recorded is not written twice (1.2.0
    H2-R2)."""
    _number(number)
    text = _outgoing(gh, body, head=_marker(marker) + "\n")
    return _post_comment(gh, number, text, known)


def stage_label(step_id):
    if not _NAME_RE.match(step_id or ""):
        raise ValueError(f"step id must match {_NAME_RE.pattern}, got {step_id!r}")
    return defaults.LABEL_PREFIX + step_id


def _q(name):
    return urllib.parse.quote(name, safe="")


def set_stage_label(gh, number, step_id, stage_ids=()):
    """Replace the `guild:<stage>` label (create it if missing).

    Only `guild:<id>` for `id` in `stage_ids` (the procedure's step ids) are taken off — any
    other `guild:` label (`guild:escaped-ac`, `guild:followup`, …) is a human's and stays.
    Returns the label name.
    """
    _number(number)
    name = stage_label(step_id)
    old = {stage_label(s) for s in stage_ids} - {name}
    outbound.check_text(name, gh.plugin_root, "label")
    try:
        gh.api("GET", gh.path("labels", _q(name)))
    except GhError as e:
        if not e.not_found:
            raise
        gh.api("POST", gh.path("labels"), {"name": name, "color": LABEL_COLOR,
                                           "description": "Guild (gld) current step"})
    current = _label_names(gh.api("GET", gh.path("issues", number, "labels")) or [])
    for lab in current:
        if lab in old:
            gh.api("DELETE", gh.path("issues", number, "labels", _q(lab)))
    if name not in current:
        gh.api("POST", gh.path("issues", number, "labels"), {"labels": [name]})
    return name


def close_issue(gh, number, reason):
    """Stage 2 close-as-decided (D18): `gh issue close <N> --reason completed|"not planned"`.

    `reason` is a codes.CloseReason value, mapped by name (codes.GH_CLOSE_REASON). The
    rationale comment is posted before this (post_comment, marker closed-as-decided)."""
    _number(number)
    if reason not in codes.GH_CLOSE_REASON:
        raise ValueError(f"close reason must be one of {sorted(codes.GH_CLOSE_REASON)}, got {reason!r}")
    gh.call("issue", "close", str(number), "--repo", gh.repo, "--reason", codes.GH_CLOSE_REASON[reason])


def open_prs(gh, branch):
    """Stage 4 (H10): the numbers of the open pull requests whose head is `branch`, ascending."""
    rows = gh.api("GET", gh.path("pulls?head=" + _q(gh.owner + ":" + branch) + "&state=all")) or []
    if not isinstance(rows, list) or not all(isinstance(r, dict) for r in rows):
        raise GhError("pulls list: not a list")
    return sorted(_number(r.get("number")) for r in rows
                  if r.get("state") == "open" and (r.get("head") or {}).get("ref") in (None, branch))


OPEN_PR_LIST_MAX = 500
"""Readiness T1 P2: open pull requests read at a new Issue's start. As many → the list may be cut → refused."""
PR_LIST_FIELDS = "number,headRefName,body,closingIssuesReferences"
_CLOSING_RE = re.compile(
    r"\b(?:close[sd]?|fix(?:e[sd])?|resolve[sd]?)\s*:?\s+"
    r"(?:(?P<repo>[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+)#|#|https?://github\.com/(?P<url>[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+)/issues/)"
    r"(?P<n>[1-9][0-9]*)\b", re.IGNORECASE)


def body_closes(body, repo, number):
    """True when a pull request body closes Issue `number` of `repo` with one of GitHub's closing keywords
    (close/closes/closed, fix/fixes/fixed, resolve/resolves/resolved; `#N`, `owner/repo#N` or the Issue URL)."""
    for m in _CLOSING_RE.finditer(body or ""):
        other = m.group("repo") or m.group("url")
        if int(m.group("n")) == number and (other is None or other.lower() == repo.lower()):
            return True
    return False


def _reference_closes(ref, repo, number):
    """One closingIssuesReferences entry of `gh pr list` names Issue `number` of `repo`."""
    if not isinstance(ref, dict) or ref.get("number") != number:
        return False
    r = ref.get("repository")
    if isinstance(r, dict) and isinstance(r.get("name"), str) and isinstance((r.get("owner") or {}).get("login"), str):
        return f"{r['owner']['login']}/{r['name']}".lower() == repo.lower()
    return str(ref.get("url") or "").lower().endswith(f"/{repo.lower()}/issues/{number}")


def _closed_by_body(body, repo):
    """The Issue numbers of `repo` a pull request body closes with a closing keyword."""
    out = set()
    for m in _CLOSING_RE.finditer(body or ""):
        other = m.group("repo") or m.group("url")
        if other is None or other.lower() == repo.lower():
            out.add(int(m.group("n")))
    return out


def open_closing_map(gh):
    """Readiness T1 P2 / P7: {Issue number: [{number, head, via}]} — the open pull requests, on ANY branch, and the
    Issues of this repository each closes (GitHub's closingIssuesReferences, else a closing keyword in the body).
    One read:  gh pr list --repo <R> --state open --limit OPEN_PR_LIST_MAX --json PR_LIST_FIELDS
    GhError when GitHub does not answer, answers something else, or the list may be cut."""
    raw = gh.call("pr", "list", "--repo", gh.repo, "--state", "open", "--limit", str(OPEN_PR_LIST_MAX),
                  "--json", PR_LIST_FIELDS)
    try:
        rows = json.loads(raw)
    except ValueError as e:
        raise GhError(f"pr list: unparsable output ({e})") from None
    if not isinstance(rows, list) or not all(isinstance(r, dict) for r in rows):
        raise GhError("pr list: not a list")
    if len(rows) >= OPEN_PR_LIST_MAX:
        raise GhError(f"pr list: {len(rows)} open pull requests — the list may be cut, so it says nothing")
    out = {}
    for r in rows:
        number, head = _number(r.get("number")), str(r.get("headRefName") or "?")
        refs = {x["number"] for x in r.get("closingIssuesReferences") or ()
                if isinstance(x, dict) and isinstance(x.get("number"), int)
                and _reference_closes(x, gh.repo, x["number"])}
        for n in refs | _closed_by_body(r.get("body"), gh.repo):
            out.setdefault(n, []).append({"number": number, "head": head, "via": "reference" if n in refs else "body"})
    return {n: sorted(v, key=lambda p: p["number"]) for n, v in out.items()}


def open_closing_prs(gh, number):
    """Readiness T1 P2: the open pull requests, on ANY branch, that close Issue `number` ([{number, head, via}]
    ascending; open_closing_map). GhError as there."""
    return open_closing_map(gh).get(_number(number), [])


def create_pr(gh, branch, base, title, body, closes=None, not_before=None, draft=False):
    """Create the PR once (not draft, §7.6; stage 4: `draft` for a stacked member, U1). Returns {number, url}.

    "Once": an open PR whose head is `branch` is returned as is (a resume after a crash
    between creation and recording); a closed / merged one is a GhError (a human closed it).
    `not_before` (this run's state created_at, ISO-8601 UTC): a closed, unmerged PR created
    before it belongs to an earlier run of the same branch name (a validation reset closes it)
    and is skipped. A merged one is always a GhError.
    Title and body are neutralised; `closes` (the Issue number) adds the one closing line
    written by the engine, after neutralising (S10).
    """
    for what, v in (("branch", branch), ("base", base)):
        if not isinstance(v, str) or not v or v.startswith("-") or any(c.isspace() for c in v):
            raise ValueError(f"{what} must be a branch name, got {v!r}")
    tail = ""
    if closes is not None:
        tail = f"\n\nCloses #{_number(closes)}\n"
    found = _branch_pr(gh, branch, not_before)
    if found is not None:
        return found
    safe_title = _outgoing(gh, title)
    safe_body = _outgoing(gh, body, tail=tail)

    def post():
        row = gh.api("POST", gh.path("pulls"), {"title": safe_title, "head": branch, "base": base,
                                                "body": safe_body, "draft": bool(draft)})
        if not isinstance(row, dict):
            raise GhError("PR create: unexpected answer")
        return {"number": _number(row.get("number")), "url": row.get("html_url")}

    # 1.4.3: a hiccup → the branch's open PR, when the POST made it, is this one (never a second PR)
    return _create_once(gh, gh.path("pulls"), post, lambda: _branch_pr(gh, branch, not_before))


def _branch_pr(gh, branch, not_before):
    """create_pr's "once": {number, url} of the open PR whose head is `branch`, None when there is none; GhError for a
    closed / merged one that is not an earlier run's (not_before)."""
    query = "pulls?head=" + _q(gh.owner + ":" + branch) + "&state=all"
    existing = gh.api("GET", gh.path(query)) or []
    if not isinstance(existing, list):
        raise GhError("pulls list: not a list")
    for pr in existing:
        if (pr.get("head") or {}).get("ref") not in (None, branch):
            continue
        if pr.get("state") == "open":
            return {"number": _number(pr.get("number")), "url": pr.get("html_url")}
        created = pr.get("created_at")
        if (not_before and pr.get("state") == "closed" and not pr.get("merged_at")
                and isinstance(created, str) and created < not_before):
            continue
        raise GhError(f"PR #{pr.get('number')} for {branch} exists and is {pr.get('state')}")
    return None


def repo_is_private(gh):
    """True / False from `gh repo view --json isPrivate` (D27: the PR body writes a `security`
    discovery only for a repository known to be private). GhError when GitHub does not say."""
    raw = gh.call("repo", "view", gh.repo, "--json", "isPrivate")
    try:
        v = json.loads(raw).get("isPrivate")
    except (ValueError, AttributeError):
        v = None
    if not isinstance(v, bool):
        raise GhError("repo view: no isPrivate in the answer", ("repo", "view"), 0, "")
    return v


def visibility_fact(gh):
    """Stage 3 (E21): `state.github.is_private` — read once at Issue start. True / False, or None
    when GitHub does not say (unknown = treated as public by every reader, fail-closed)."""
    try:
        return repo_is_private(gh)
    except GhError:
        return None


# --- stage 3: follow-up Issues (E19–E21, user decision A4) ---------------------------------------
#
# Call shapes (all under repos/<R>/, the fake-gh rules in tests/fixtures/gh/issue-42-stage3.json):
#   read   labels?per_page=100 --paginate                                    (once per op)
#          issues?labels=guild%3Afollowup&state=open&sort=updated&direction=desc&per_page=<n>
#          issues?labels=guild%3Afollowup&state=all&per_page=100 --paginate     (marker search, stage-3
#                                                                             interpretation 9)
#          issues/<M>/comments --paginate                                    (duplicate: marker search)
#   write  POST labels · POST issues · POST issues/<M>/comments · POST issues/<N>/labels · PATCH pulls/<P>
# The marker is the FIRST line of every engine-written follow-up body / comment; only a first line
# equal to the marker counts, so a role's text quoting a marker further down cannot fake one.

FOLLOWUP_LABEL = defaults.LABEL_PREFIX + defaults.FOLLOWUP_LABEL_NAME
SECURITY_LABEL = defaults.LABEL_PREFIX + defaults.SECURITY_LABEL_NAME
IRREVERSIBLE_LABEL = defaults.LABEL_PREFIX + defaults.IRREVERSIBLE_LABEL_NAME
NEEDS_HUMAN_LABEL = defaults.LABEL_PREFIX + defaults.NEEDS_HUMAN_LABEL_NAME          # stage 4 (H9)
PROPOSAL_LABEL = defaults.LABEL_PREFIX + defaults.PROPOSAL_LABEL_NAME                # 1.4.0 G1 (evolve issues)
WATCH_LABEL = defaults.LABEL_PREFIX + defaults.WATCH_LABEL_NAME                      # 1.4.0 G1 W6 (watch file-issue)
HEALTH_LABEL = defaults.LABEL_PREFIX + defaults.HEALTH_LABEL_NAME                    # 1.4.0 merge 1 (evolve issues, H1)
TRIAGE_LABEL = defaults.LABEL_PREFIX + defaults.TRIAGE_LABEL_NAME                    # 1.2.0 TR1
NEXT_SPRINT_LABEL = defaults.LABEL_PREFIX + defaults.NEXT_SPRINT_LABEL_NAME
BACKLOG_LABEL = defaults.LABEL_PREFIX + defaults.BACKLOG_LABEL_NAME
FOLLOWUP_TITLE_MAX = 200
FOLLOWUP_DISPOSITIONS = (codes.DiscoveryDisposition.FOLLOWUP.value, codes.DiscoveryDisposition.DUPLICATE.value)
LABEL_DESCRIPTIONS = {
    FOLLOWUP_LABEL: "Guild (gld) follow-up of an out-of-scope discovery",
    SECURITY_LABEL: "Guild (gld) security follow-up",
    IRREVERSIBLE_LABEL: "Guild (gld) hard-to-revert change — review before merging",
    NEEDS_HUMAN_LABEL: "Guild (gld) waits for a human answer",
    TRIAGE_LABEL: "Guild (gld) follow-up waiting for the triage meeting",
    NEXT_SPRINT_LABEL: "Guild (gld) triage: take it in the next sprint",
    BACKLOG_LABEL: "Guild (gld) triage: backlog",
    PROPOSAL_LABEL: "Guild (gld) proposed work — take this label off to adopt it",
    WATCH_LABEL: "Guild (gld) watch: a repeated problem of this repository's environment",
    HEALTH_LABEL: "Guild (gld) code health: a behaviour-preserving refactor or safety net of one file",
}
_KEY_RE = re.compile(f"^{defaults.FOLLOWUP_KEY_PATTERN}$")   # 1.2.0 TS1: the sources are defaults'
_LABEL_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9:._ -]{0,49}$")


def followup_key(source, payload):
    """`<D id | O id | deferred | split>:<8 hex>` — the idempotency key of one follow-up (E20; 1.2.0 L8: O = an open
    review finding; 1.2.0 L2: split = the steps a limit-reached `split` held back). The hash is over the canonical JSON of `payload` (the engine-numbered discovery or finding, or the
    deferred rows), so a D id that a later done-gate gives to another discovery makes another key."""
    digest = hashlib.sha256(json.dumps(payload, sort_keys=True, ensure_ascii=False).encode("utf-8")).hexdigest()
    key = f"{source}:{digest[:8]}"
    if not _KEY_RE.match(key):
        raise ValueError(f"follow-up source must be D<n>, O<n> or one of {sorted(defaults.FOLLOWUP_ENGINE_SOURCES)}, "
                         f"got {source!r}")
    return key


def followup_marker(issue, key):
    """`<!-- guild:followup origin=<N> key=<key> -->` (defaults.FOLLOWUP_MARKER)."""
    _number(issue)
    if not isinstance(key, str) or not _KEY_RE.match(key):
        raise ValueError(f"bad follow-up key {key!r}")
    return defaults.FOLLOWUP_MARKER.format(issue=issue, key=key)


def _first_line_is(body, marker):
    return (body or "").split("\n", 1)[0].strip() == marker


def _need_label(name):
    if not isinstance(name, str) or not _LABEL_RE.match(name):
        raise ValueError(f"not a label name the engine writes: {name!r}")
    return name


def label_names(gh):
    """The repository's label names (read once at the start of create-followups)."""
    rows = gh.api("GET", gh.path("labels?per_page=100"), paginate=True) or []
    if not isinstance(rows, list):
        raise GhError("labels: not a list")
    return set(_label_names(rows))


def _issue_rows(rows, what):
    if not isinstance(rows, list):
        raise GhError(f"{what}: not a list")
    out = []
    for r in rows:
        if not isinstance(r, dict) or "pull_request" in r:
            continue                      # the issues endpoint lists pull requests too
        n = r.get("number")
        if isinstance(n, bool) or not isinstance(n, int) or n <= 0:
            raise GhError(f"{what}: an issue without a number")
        out.append(r)
    return out


def followup_candidates(gh, limit=defaults.FOLLOWUP_CANDIDATES_MAX):
    """E19 `{candidate_issues}`: open Issues labelled FOLLOWUP_LABEL, newest update first, at most `limit` —
    [{number, title, labels}]. No free-text search (TX1). (Until the single name it read the other channel's label too.)"""
    if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= 100:
        raise ValueError(f"limit must be 1..100, got {limit!r}")
    seen = {}
    rows = gh.api("GET", gh.path(f"issues?labels={_q(FOLLOWUP_LABEL)}&state=open&sort=updated&direction=desc"
                                 f"&per_page={limit}")) or []
    for r in _issue_rows(rows, "follow-up candidates"):
        if (r.get("state") or "open").lower() != "open":
            continue
        seen.setdefault(r["number"], r)
    rows = sorted(seen.values(), key=lambda r: (str(r.get("updated_at") or ""), r["number"]), reverse=True)
    return [{"number": r["number"], "title": str(r.get("title") or ""), "labels": _label_names(r.get("labels"))}
            for r in rows[:limit]]


def find_followup(gh, marker):
    """The Issue created with `marker` (any state, `guild:followup` label), or None. Lowest number wins."""
    rows = gh.api("GET", gh.path(f"issues?labels={_q(FOLLOWUP_LABEL)}&state=all&per_page=100"), paginate=True) or []
    hits = [r["number"] for r in _issue_rows(rows, "follow-up search") if _first_line_is(r.get("body"), marker)]
    return min(hits) if hits else None


def ensure_label(gh, name, known):
    """Create the label unless `known` (the set from label_names) has it; adds it to `known`."""
    _need_label(name)
    if name in known:
        return
    outbound.check_text(name, gh.plugin_root, "label")
    try:
        gh.api("POST", gh.path("labels"), {"name": name, "color": LABEL_COLOR,
                                           "description": LABEL_DESCRIPTIONS.get(name, "Guild (gld)")})
    except GhError as e:
        if "422" not in (e.stderr or "") and "already_exists" not in (e.stderr or ""):
            raise
    known.add(name)


def _title(gh, title):
    t = " ".join(str(title or "").split())
    if not t:
        raise ValueError("a follow-up Issue needs a title")
    return _outgoing(gh, t[:FOLLOWUP_TITLE_MAX])


def create_followup(gh, title, body, labels, marker):
    """Create the follow-up Issue once (E20). Returns {number, url, created}.

    The marker search runs first: an Issue that already carries `marker` is returned as is (a resume
    after a crash, scenario TF5). Title and body are neutralised and scanned exactly as sent; the
    marker is the engine's first body line, added after neutralising. `labels` must already exist
    (ensure_label) — a missing one would be created by GitHub without the engine's description.
    """
    found = find_followup(gh, marker)
    if found is not None:
        return {"number": found, "url": None, "created": False}
    safe_title = _title(gh, title)
    text = _outgoing(gh, body, head=marker + "\n")
    names = [_need_label(n) for n in labels]
    return _create_issue(gh, {"title": safe_title, "body": text, "labels": names}, lambda: find_followup(gh, marker))


def _create_issue(gh, fields, find):
    """POST issues `fields` → {number, url, created: True}; 1.4.3: after a hiccup, `find()` (the marker search — the
    Issue's number or None) runs before another try (_create_once)."""
    def post():
        row = gh.api("POST", gh.path("issues"), fields)
        if not isinstance(row, dict):
            raise GhError("issue create: unexpected answer")
        return {"number": _number(row.get("number")), "url": row.get("html_url"), "created": True}

    def look():
        n = find()
        return None if n is None else {"number": n, "url": None, "created": True}

    return _create_once(gh, gh.path("issues"), post, look)


def comment_followup(gh, number, body, marker):
    """E20 `duplicate`: one marker comment on the candidate Issue; an existing one is kept. Returns the id."""
    return comment_once(gh, number, body, marker)


def comment_once(gh, number, body, marker, *, tail="", same=None):
    """One engine comment whose first line is `marker`; an existing one is kept (its id returned). `same(first_line)`
    widens what counts as existing (1.2.0 TR4: the same follow-up decided by an earlier meeting). `tail` = engine
    lines added after neutralising (e.g. `Duplicate of #M`). Only a collaborator's comment counts as existing (H2)."""
    _number(number)
    rows = gh.api("GET", gh.path("issues", number, "comments"), paginate=True) or []
    if not isinstance(rows, list):
        raise GhError("comments: not a list")
    found = marked_comment_id(rows, marker, same)
    if found is not None:
        return found
    text = _outgoing(gh, body, head=marker + "\n", tail=tail)
    return _post_comment(gh, number, text)


def close_followup(gh, number, reason="not_planned"):
    """1.2.0 TR4: close follow-up Issue `number` (GitHub's `not_planned` / `completed`). Closing a closed Issue is fine.
    (Not `close_issue` — that name is close-as-decided's, which takes a codes.CloseReason.)"""
    _number(number)
    if reason not in ("not_planned", "completed"):
        raise ValueError(f"bad close reason {reason!r}")
    row = gh.api("PATCH", gh.path("issues", number), {"state": "closed", "state_reason": reason})
    if not isinstance(row, dict) or row.get("number") != number:
        raise GhError(f"issue close: answered for {row.get('number') if isinstance(row, dict) else row!r}")
    return number


def issue_now(gh, number):
    """1.2.0 TR4: {number, state, labels, body} of Issue `number` read now (a human may have changed it since the
    meeting read the queue). GhError when GitHub does not say."""
    row = gh.api("GET", gh.path("issues", _number(number)))
    if not isinstance(row, dict) or row.get("number") != number:
        raise GhError(f"issue {number}: answered for {row.get('number') if isinstance(row, dict) else row!r}")
    return {"number": number, "state": str(row.get("state") or "").lower(), "labels": _label_names(row.get("labels")),
            "body": row.get("body") or ""}


def pr_body(gh, number):
    """1.2.0 TR4: (state "open" | "merged" | "closed", body) of PR `number`."""
    row = gh.api("GET", gh.path("pulls", _number(number)))
    if not isinstance(row, dict) or row.get("number") != number or row.get("state") not in ("open", "closed"):
        raise GhError(f"PR {number}: no state in the answer")
    state = "open" if row["state"] == "open" else ("merged" if row.get("merged_at") or row.get("merged") else "closed")
    return state, row.get("body") or ""


def add_label(gh, number, name, known=None):
    """Put `name` on Issue / PR `number` (created first when missing — `known`, or a lookup)."""
    _number(number)
    _need_label(name)
    if known is None:
        try:
            gh.api("GET", gh.path("labels", _q(name)))
            known = {name}
        except GhError as e:
            if not e.not_found:
                raise
            known = set()
    ensure_label(gh, name, known)
    gh.api("POST", gh.path("issues", number, "labels"), {"labels": [name]})
    return name


def remove_label(gh, number, name):
    """Stage 4 (H9): take `name` off Issue `number`; a label that is not there is fine."""
    _number(number)
    _need_label(name)
    try:
        gh.api("DELETE", gh.path("issues", number, "labels", _q(name)))
    except GhError as e:
        if not e.not_found:
            raise


def update_pr(gh, number, body, closes=None):
    """PATCH the PR body (E20 "분리한 후속 이슈", E31 same-PR update). Neutralised and scanned like
    create_pr; `closes` adds the engine's one closing line after neutralising. Returns {number, url}."""
    _number(number)
    tail = f"\n\nCloses #{_number(closes)}\n" if closes is not None else ""
    row = gh.api("PATCH", gh.path("pulls", number), {"body": _outgoing(gh, body, tail=tail)})
    if not isinstance(row, dict) or row.get("number") != number:
        raise GhError(f"PR update: answered for {row.get('number') if isinstance(row, dict) else row!r}")
    return {"number": number, "url": row.get("html_url")}


def pr_state(gh, number):
    """RB2: "open" · "merged" · "closed" (closed without merge) of PR `number` — GhError when GitHub does not say."""
    _number(number)
    row = gh.api("GET", gh.path("pulls", number))
    if not isinstance(row, dict) or row.get("number") != number or row.get("state") not in ("open", "closed"):
        raise GhError(f"PR {number}: no state in the answer")
    if row["state"] == "open":
        return "open"
    return "merged" if row.get("merged_at") or row.get("merged") else "closed"


# --- 1.2.0 RB1: what `engine.py rollback` reads and writes ------------------------------------------------------------

_NAME_BRANCH_RE = re.compile(r"^gld/[1-9][0-9]{0,9}$")
"""The only branches rollback reads or deletes: the engine's own `gld/<N>`."""
_SHA_RE = re.compile(r"^[0-9a-f]{40}([0-9a-f]{24})?$")

def branch_head(gh, branch):
    """The sha of `branch` on GitHub, or None when there is no such branch."""
    if not isinstance(branch, str) or not _NAME_BRANCH_RE.match(branch):
        raise ValueError(f"not a branch name the engine writes: {branch!r}")
    try:
        row = gh.api("GET", gh.path("git", "ref", "heads", *branch.split("/")))
    except GhError as e:
        if e.not_found:
            return None
        raise
    sha = ((row or {}).get("object") or {}).get("sha") if isinstance(row, dict) else None
    if (row or {}).get("ref") != "refs/heads/" + branch or not isinstance(sha, str) or not _SHA_RE.match(sha):
        raise GhError(f"branch {branch}: unexpected answer")
    return sha


def delete_branch(gh, branch):
    """Delete `branch` on GitHub (a branch that is not there is fine)."""
    if not isinstance(branch, str) or not _NAME_BRANCH_RE.match(branch):
        raise ValueError(f"not a branch name the engine writes: {branch!r}")
    try:
        gh.api("DELETE", gh.path("git", "refs", "heads", *branch.split("/")))
    except GhError as e:
        if not e.not_found:
            raise


def close_pr(gh, number):
    """Close PR `number` without merging it. Closing a closed PR is fine."""
    _number(number)
    row = gh.api("PATCH", gh.path("pulls", number), {"state": "closed"})
    if not isinstance(row, dict) or row.get("number") != number:
        raise GhError(f"PR close: answered for {row.get('number') if isinstance(row, dict) else row!r}")
    return number


def issue_comments(gh, number):
    """[{id, body}] of every comment of Issue `number`, oldest first."""
    _number(number)
    rows = gh.api("GET", gh.path("issues", number, "comments"), paginate=True) or []
    if not isinstance(rows, list):
        raise GhError("comments: not a list")
    return [{"id": c.get("id"), "body": c.get("body") or ""} for c in rows if isinstance(c, dict)]


def comment_body(gh, comment_id):
    """The body of comment `comment_id` as GitHub has it."""
    row = gh.api("GET", gh.path("issues", "comments", _number(comment_id)))
    if not isinstance(row, dict) or row.get("id") != comment_id:
        raise GhError(f"comment {comment_id}: unexpected answer")
    return row.get("body") or ""


def _check_item(item):
    if not isinstance(item, dict) or not _KEY_RE.match(str(item.get("key"))):
        raise ValueError(f"follow-up item without a valid key: {item!r}")
    if item.get("disposition") not in FOLLOWUP_DISPOSITIONS:
        raise ValueError(f"follow-up item {item['key']}: disposition {item.get('disposition')!r}")
    if not item.get("private_path"):
        if item["disposition"] == codes.DiscoveryDisposition.DUPLICATE.value:
            _number(item.get("target"))
        elif not item.get("title"):
            raise ValueError(f"follow-up item {item['key']}: no title")
    return item


def _read_jsonl(path, root):
    try:
        raw = fsafe.read_bytes(path, root=root)
    except FileNotFoundError:
        return []
    return [json.loads(ln) for ln in raw.decode("utf-8").splitlines() if ln.strip()]


def _record_dry_run(path, root, record):
    """Upsert one would-be write into the engine-local dry-run file (JSON lines, one per key)."""
    rows = [r for r in _read_jsonl(path, root) if r.get("key") != record["key"]]
    rows.append(record)
    fsafe.write_text(path, "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows), root=root)


def apply_followups(gh, items, *, issue, dry_run, done_keys=(), on_row=None, dry_run_path=None,
                    security_md=None, security_path=None, root=None, now=None, pending_label=None):
    """Run the `create-followups` op over prepared items (E20, E21, A4). Returns the new
    `state.followups` rows in item order; each row goes to `on_row(row)` as soon as it is final, so
    the caller records it (state + log) before the next GitHub write.

    items         prbody.followup_items(…): {key, kind, disposition, title, body, labels, type_label,
                  target, private_path}
    dry_run       repo-config `followups_dry_run` (A4): no Issue / comment / label write — every
                  would-be write (title, body, labels, marker, target) is upserted into `dry_run_path`
                  after the same neutralising and secret scan. The label list is still read once.
    done_keys     keys already in state.followups (a resume continues after the last one, TF5).
    security_md   prbody.security_findings_md text, written to `security_path` (engine-local,
                  never committed) before any GitHub call when given.
    pending_label 1.2.0 TR1: TRIAGE_LABEL while features.triage is on — every Issue this op creates also
                  waits for the triage meeting (a duplicate comment on an existing Issue does not).
    Private-path items (a security discovery of a repository not known to be private) never reach
    GitHub. outbound.SecretDetected / ScanError and GhError propagate (→ needs_human / infra
    op-failed); the rows already passed to on_row stay recorded.
    """
    if pending_label is not None:
        _need_label(pending_label)
    items = [_check_item(i) for i in items]
    if len({i["key"] for i in items}) != len(items):
        raise ValueError("follow-up items repeat a key")
    if dry_run and not dry_run_path:
        raise ValueError("a dry run needs the engine-local record path")
    stamp = now or (lambda: time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()))
    if security_md is not None:
        if not security_path:
            raise ValueError("security findings need the engine-local record path")
        fsafe.write_text(security_path, security_md, root=root)
    todo = [i for i in items if i["key"] not in set(done_keys)]
    known = label_names(gh) if any(not i.get("private_path") for i in todo) else set()
    out = []
    for it in todo:
        marker = followup_marker(issue, it["key"])
        row = {"key": it["key"], "kind": it["kind"], "disposition": it["disposition"], "number": None,
               "comment_id": None, "dry_run": bool(dry_run), "private_path": bool(it.get("private_path")), "at": None}
        if not it.get("private_path"):
            duplicate = it["disposition"] == codes.DiscoveryDisposition.DUPLICATE.value
            labels = [] if duplicate else list(it.get("labels") or [FOLLOWUP_LABEL])
            if not duplicate and it.get("type_label") and it["type_label"] in known:
                labels.append(it["type_label"])
            if not duplicate and pending_label is not None and pending_label not in labels:
                labels.append(pending_label)
            if dry_run:
                record = {"key": it["key"], "kind": it["kind"], "disposition": it["disposition"],
                          "action": "comment" if duplicate else "create-issue",
                          "target": it.get("target") if duplicate else None,
                          "title": None if duplicate else _title(gh, it["title"]),
                          "body": _outgoing(gh, it["body"], head=marker + "\n"),
                          "labels": labels, "labels_to_create": sorted(set(labels) - known), "marker": marker}
                _record_dry_run(dry_run_path, root, record)
            elif duplicate:
                row["number"] = it["target"]
                row["comment_id"] = comment_followup(gh, it["target"], it["body"], marker)
            else:
                for name in labels:
                    ensure_label(gh, name, known)
                row["number"] = create_followup(gh, it["title"], it["body"], labels, marker)["number"]
        row["at"] = stamp()
        out.append(row)
        if on_row is not None:
            on_row(row)
    return out


# --- 1.2.0 TR2: the triage meeting's reads (readiness/v110/triage.md §2.4) ---------------------------------
#   read   issues?labels=guild%3Afollowup%2Cguild%3Atriage&state=open&sort=created&direction=asc&per_page=100 --paginate
#          issues?labels=<label>&state=open&per_page=100 --paginate                  (trackers, next-sprint, backlog)
#          search issues --repo <R> --limit <n> --json number,title,state -- <words>  (duplicate clues)

SPRINT_LABEL = defaults.LABEL_PREFIX + "sprint"          # the tracking Issue's label (commands/sprint/plan.md)
_SEARCH_WORD_RE = re.compile(r"^[0-9A-Za-z_ㄱ-ㆎ가-힣]{2,40}$")


def _issue_list(rows, what):
    return [{"number": r["number"], "title": str(r.get("title") or ""), "body": r.get("body") or "",
             "labels": _label_names(r.get("labels")), "state": str(r.get("state") or "open").lower(),
             "created_at": r.get("created_at")} for r in _issue_rows(rows, what)]


def triage_pending(gh):
    """The triage meeting's queue: open Issues labelled FOLLOWUP_LABEL and TRIAGE_LABEL, oldest first —
    [{number, title, body, labels, state, created_at}]. Whether one is the engine's (its marker) is triage.py's."""
    labels = _q(FOLLOWUP_LABEL + "," + TRIAGE_LABEL)
    rows = gh.api("GET", gh.path(f"issues?labels={labels}&state=open&sort=created&direction=asc&per_page=100"),
                  paginate=True) or []
    out = [r for r in _issue_list(rows, "triage queue") if r["state"] == "open"
           and FOLLOWUP_LABEL in r["labels"] and TRIAGE_LABEL in r["labels"]]
    return sorted(out, key=lambda r: r["number"])


# --- 1.4.0 G1: proposal issues (engine.py evolve issues — the goal proposals; H1's health proposals use them too) ----
#   read   issues?labels=<label>&state=open&per_page=100 --paginate        (a resume finds the issue it created)
#          issues/<n>                                                       (state, state_reason, labels of a proposal)
#   write  POST issues                                                      (title, body with the marker, labels)
#          PATCH issues/<n>                                                 (1.5.0: a maintenance Issue's body again)

def find_marked(gh, label, prefix, state="open"):
    """1.4.0 G1: the lowest Issue labelled `label` (`state` open / all) whose first body line starts with `prefix`, or
    None — a run that created it and stopped before writing its ledger finds it again."""
    if state not in ("open", "all"):
        raise ValueError(f"bad state {state!r}")
    rows = gh.api("GET", gh.path(f"issues?labels={_q(_need_label(label))}&state={state}&per_page=100"),
                  paginate=True) or []
    hits = [r["number"] for r in _issue_rows(rows, f"{label} search")
            if (r.get("body") or "").split("\n", 1)[0].strip().startswith(prefix)]
    return min(hits) if hits else None


def create_marked_issue(gh, title, body, labels, marker, tail=""):
    """1.4.0 G1: create an Issue whose first body line is `marker` once — an open Issue labelled `labels[0]` whose
    first line is the marker is returned as is. Title and body are neutralised and scanned as sent; `marker` and
    `tail` are engine lines added after neutralising (a real `#N`). `labels` must exist (ensure_label).
    {number, url, created}."""
    names = [_need_label(n) for n in labels]
    if not names:
        raise ValueError("a proposal issue needs its label")
    found = find_marked(gh, names[0], marker)
    if found is not None:
        return {"number": found, "url": None, "created": False}
    safe_title = _title(gh, title)
    text = _outgoing(gh, body, head=marker + "\n", tail=tail)
    return _create_issue(gh, {"title": safe_title, "body": text, "labels": names},
                         lambda: find_marked(gh, names[0], marker))


def update_marked_issue(gh, number, body, marker, tail="", current=None):
    """1.5.0 item 2: write the body of marked Issue `number` again — the text as create_marked_issue sends it (`marker`
    as the first line, `body` neutralised, `tail` after it; scanned as sent). `current`: the body GitHub has now —
    when it is the same text (line ends and the space around it aside), nothing is written. True when written, False
    when unchanged. PATCH issues/<n> is the same when sent twice (call_kind REPEATABLE: Gh.call tries a hiccup
    again). (maintscan's maintenance file — the rolling dependency bundle, the person's list.)"""
    _number(number)
    text = _outgoing(gh, body, head=marker + "\n", tail=tail)
    if current is not None and text.strip() == current.replace("\r\n", "\n").strip():
        return False
    row = gh.api("PATCH", gh.path("issues", number), {"body": text})
    if not isinstance(row, dict) or row.get("number") != number:
        raise GhError(f"issue update: answered for {row.get('number') if isinstance(row, dict) else row!r}")
    return True


def issue_status(gh, number):
    """1.4.0 G1: {number, state open|closed, state_reason (completed · not_planned · reopened · None), labels,
    closed_at} of Issue `number`. GhError when GitHub does not say."""
    row = gh.api("GET", gh.path("issues", _number(number)))
    if not isinstance(row, dict) or row.get("number") != number:
        raise GhError(f"issue {number}: answered for {row.get('number') if isinstance(row, dict) else row!r}")
    reason = row.get("state_reason")
    return {"number": number, "state": str(row.get("state") or "").lower(), "labels": _label_names(row.get("labels")),
            "state_reason": reason if isinstance(reason, str) else None, "closed_at": row.get("closed_at")}


def open_labelled(gh, label):
    """Open Issues carrying `label` — [{number, title, body, labels, state, created_at}], lowest number first."""
    rows = gh.api("GET", gh.path(f"issues?labels={_q(_need_label(label))}&state=open&per_page=100"), paginate=True) or []
    return sorted((r for r in _issue_list(rows, f"{label} Issues") if r["state"] == "open"), key=lambda r: r["number"])


SEARCH_FIELDS = "number,title,state,authorAssociation"
WITHHELD_TITLE = "(title not shown: not a collaborator's Issue)"


def shown_title(row):
    """1.2.0 H2: the title of a search hit as a role may read it — a collaborator's (`authorAssociation`) as written,
    anyone else's withheld (WITHHELD_TITLE): anyone can open an Issue, and a search hit reaches the roles and the
    leader. The number and the state stay — they are facts, not text."""
    return str(row.get("title") or "") if row.get("authorAssociation") in COLLABORATOR_ASSOCIATIONS else WITHHELD_TITLE


def search_issues(gh, words, limit=defaults.TRIAGE_SEARCH_HITS_MAX):
    """`gh search issues` in this repository (any state) for all of `words` — [{number, title, state}], at most `limit`;
    the title of an Issue no collaborator wrote is withheld (shown_title).
    Words that are not plain letters / digits are dropped (they never reach gh as flags); none left → []."""
    if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= 30:
        raise ValueError(f"limit must be 1..30, got {limit!r}")
    words = [w for w in words if isinstance(w, str) and _SEARCH_WORD_RE.match(w)]
    if not words:
        return []
    raw = gh.call("search", "issues", "--repo", gh.repo, "--limit", str(limit), "--json", SEARCH_FIELDS,
                  "--", *words)
    try:
        rows = json.loads(raw or "[]")
    except ValueError as e:
        raise GhError(f"search issues: unparsable output ({e})") from None
    if not isinstance(rows, list):
        raise GhError("search issues: not a list")
    out = []
    for r in rows:
        n = r.get("number") if isinstance(r, dict) else None
        if isinstance(n, bool) or not isinstance(n, int) or n <= 0:
            raise GhError("search issues: a hit without a number")
        out.append({"number": n, "title": shown_title(r), "state": str(r.get("state") or "").lower()})
    return out[:limit]


# --- stage 3 (V13, E31): PR reviews for `resume --pr-review` -------------------------------------

PR_REVIEW_KINDS = tuple(codes.PrReviewKind.values())


def _assoc_ok(row):
    return row.get("author_association") in COLLABORATOR_ASSOCIATIONS


def pr_review_items(gh, pr, last_seen_ids, engine_comment_ids=()):
    """New collaborator items of PR `pr` since the watermarks (E31) — the §6.2 filter: collaborators
    only, engine comments out (by id, and any body whose first line is an engine marker).

    Three GitHub id spaces (stage-3 interpretation 10): reviews (`pulls/<n>/reviews`, a PENDING draft
    and an empty COMMENTED container of inline comments are skipped), review comments
    (`pulls/<n>/comments`) and conversation comments (`issues/<n>/comments`). Returns
    [{id: "<kind>:<n>", kind, author_association, created_at, state, path, body}], oldest first.
    """
    _number(pr)
    seen = dict(last_seen_ids or {})
    engine = set(engine_comment_ids or ())
    K = codes.PrReviewKind
    sources = ((K.REVIEW.value, gh.path("pulls", pr, "reviews")),
               (K.REVIEW_COMMENT.value, gh.path("pulls", pr, "comments")),
               (K.COMMENT.value, gh.path("issues", pr, "comments")))
    out = []
    for kind, path in sources:
        rows = gh.api("GET", path, paginate=True) or []
        if not isinstance(rows, list):
            raise GhError(f"{kind}: not a list")
        floor = seen.get(kind)
        for r in rows:
            rid = r.get("id") if isinstance(r, dict) else None
            if isinstance(rid, bool) or not isinstance(rid, int) or rid <= 0:
                raise GhError(f"{kind} without an integer id: {rid!r}")
            if floor is not None and rid <= floor:
                continue
            body = r.get("body") or ""
            if not _assoc_ok(r) or (kind == K.COMMENT.value and rid in engine):
                continue
            if body.split("\n", 1)[0].lstrip().startswith(defaults.MARKER_PREFIX):
                continue
            state = r.get("state") if kind == K.REVIEW.value else None
            if kind == K.REVIEW.value and (state == "PENDING" or (state == "COMMENTED" and not body.strip())):
                continue
            out.append({"id": f"{kind}:{rid}", "kind": kind, "author_association": r.get("author_association"),
                        "created_at": r.get("submitted_at") if kind == K.REVIEW.value else r.get("created_at"),
                        "state": state, "path": r.get("path") if kind == K.REVIEW_COMMENT.value else None,
                        "author": (r.get("user") or {}).get("login"), "body": body})
    out.sort(key=lambda i: (str(i.get("created_at") or ""), i["kind"], int(i["id"].split(":")[1])))
    return out


def pr_review_watermarks(items, last_seen_ids=None):
    """state.pr_review.last_seen_ids after reading `items`: the largest id per kind (None = none yet)."""
    marks = {k: (last_seen_ids or {}).get(k) for k in PR_REVIEW_KINDS}
    for i in items:
        n = int(i["id"].split(":", 1)[1])
        if marks[i["kind"]] is None or n > marks[i["kind"]]:
            marks[i["kind"]] = n
    return marks


def build_pr_review_md(items):
    """in/pr-review.md (E31): one block per item — the leader answers `reviews[].effect` per id."""
    out = ["# PR reviews since the last read", ""]
    if not items:
        return "\n".join(out + ["(none)", ""])
    for i in items:
        bits = [i.get("author") or "?", f"({i.get('author_association')})"]
        if i.get("state"):
            bits.append(i["state"])
        if i.get("path"):
            bits.append(f"on `{i['path']}`")
        bits.append(str(i.get("created_at") or "?"))
        out += [f"## {i['id']}", "", " ".join(bits), "", (i.get("body") or "").rstrip() or "(empty)", ""]
    return "\n".join(out)


def cost_split_text(totals):
    """EV1: " (roles $a · leader $b)" for a state totals object with the split (budget.refresh), else "" — an
    older record has only the total. The total already holds both parts (the FC reports added the leader twice)."""
    role, leader = (totals or {}).get("cost_role_usd"), (totals or {}).get("cost_leader_usd")
    if not all(isinstance(v, (int, float)) and not isinstance(v, bool) for v in (role, leader)):
        return ""
    return f" (roles ${role:.2f} · leader ${leader:.2f})"


def summary_text(state):
    """The summary comment body (§4.3, M6 rest) from state.json — engine text only, no `#` headings.

    Shape: a bold title line, the current step, a stop line when stopped, the PR when
    made, one table row per step (id · status · latest attempt), and the running totals.
    """
    steps = state.get("steps") or []
    cur = next((s for s in steps if s.get("status") not in ("done", "pending", "skipped")), None)
    lines = [f"**Guild (gld) — Issue {state.get('issue')}**", ""]
    closed = state.get("closed")
    if closed:
        lines.append(f"- closed as decided (`{closed.get('reason')}`) — no pull request")
    elif cur:
        lines.append(f"- current step: `{cur['id']}` ({cur['status']})")
    elif steps and all(s.get("status") == "done" for s in steps):
        lines.append("- all steps done")
    stop = state.get("stop")
    if stop:
        where = f" at `{stop['step']}`" if stop.get("step") else ""
        lines.append(f"- stopped: {stop['status']} — `{stop['reason']}`{where} ({stop.get('at')})")
    gh_state = state.get("github") or {}
    if gh_state.get("pr_number"):
        lines.append(f"- pull request: {gh_state['pr_number']}")
    calls = state.get("leader_calls") or []
    if calls:
        # stage 2 (scope §2.0-5): one line per leader decision — situation · answer · reason · step
        lines += ["", "leader decisions:"]
        for c in calls:
            what = f"`{c['answer']}`" if c.get("answer") else f"no answer ({c.get('failed') or 'stopped'})"
            lines.append(f"- `{c['situation']}` → {what}"
                         + (f" `{c['step']}`" if c.get("step") else "")
                         + (f" (reason `{c['reason']}`)" if c.get("reason") else ""))
    lines += ["", "| step | status | attempt |", "|---|---|---|"]
    for s in steps:
        att = s.get("latest_attempt")
        lines.append(f"| `{s['id']}` | {s.get('status')} | {att if att is not None else '—'} |")
    totals = state.get("totals") or {}
    if totals:
        cost = totals.get("cost_usd")
        split = cost_split_text(totals) if isinstance(cost, (int, float)) else ""      # EV1
        lines += ["", f"attempts {totals.get('attempts', 0)} · cost "
                      f"{'$%.2f' % cost if isinstance(cost, (int, float)) else 'n/a'}{split} · "
                      f"updated {state.get('updated_at')}"]
    return "\n".join(lines) + "\n"


# --- 1.1.0 E4: the epic supervisor's GitHub ------------------------------------------------------------------

def child_issues(gh):
    """Every Issue labelled guild:child, any state, every page (epic.md §4.4 — no 0.98.7 `--limit 200`):
    [{number, body, labels, state "OPEN"|"CLOSED", state_reason "COMPLETED"|"NOT_PLANNED"|None}] (pull requests left
    out). epicgraph.children_of keeps those of one parent."""
    rows = gh.api("GET", gh.path(f"issues?labels={_q(CHILD_LABEL)}&state=all&per_page=100"), paginate=True) or []
    out = []
    for r in _issue_rows(rows, "child list"):
        reason = r.get("state_reason")
        out.append({"number": r["number"], "body": r.get("body") or "", "labels": _label_names(r.get("labels")),
                    "state": str(r.get("state") or "").upper(),
                    "state_reason": reason.upper() if isinstance(reason, str) else None})
    return out


def upsert_marked(gh, number, comment_id, body, marker, known=None):
    """PATCH the engine comment `comment_id` (or create it when None), its first line `marker` (a whole
    `<!-- guild:… -->` text). Returns the id. The epic's summary and integration comments. `known`: _post_comment's
    (1.2.0 H2-R2)."""
    _number(number)
    if not (isinstance(marker, str) and marker.startswith(defaults.MARKER_PREFIX) and marker.endswith(" -->")
            and "\n" not in marker):
        raise ValueError(f"not an engine marker: {marker!r}")
    text = _outgoing(gh, body, head=marker + "\n")
    if comment_id is None:
        return _post_comment(gh, number, text, known)
    _number(comment_id)
    return _comment_id(gh.api("PATCH", gh.path("issues", "comments", comment_id), {"body": text}), comment_id)


def close_completed(gh, number):
    """1.1.0 E5 (Q1): close the epic's parent as completed (after its integration check)."""
    _number(number)
    row = gh.api("PATCH", gh.path("issues", number), {"state": "closed", "state_reason": "completed"})
    if not isinstance(row, dict) or row.get("number") != number:
        raise GhError(f"issue close: answered for {row.get('number') if isinstance(row, dict) else row!r}")
    return number


def create_child(gh, title, body, marker):
    """1.1.0 E5 (Q2): a supplement child (guild:child only) once — a child whose first body line is `marker` is
    returned as it is. Returns its number. 1.5.7 D: no stage label — the 0.98.7 `guild:analyze` it carried is the
    0.98.7 spine's start, while the epic supervisor runs its children itself (child_issues finds them by guild:child)
    and its step labels are set_stage_label's; `/gld plan`'s children lost the same label in 1.5.6 E24."""
    def find():
        return next((r["number"] for r in child_issues(gh) if _first_line_is(r.get("body"), marker)), None)

    found = find()
    if found is not None:
        return found
    ensure_label(gh, CHILD_LABEL, label_names(gh))
    text = _outgoing(gh, body, head=marker + "\n")
    return _create_issue(gh, {"title": _title(gh, title), "body": text, "labels": [CHILD_LABEL]}, find)["number"]


# --- 1.5.7 B: the sprint board's cards (features.board-cards; boardcards) ---------------------------------------------
#
#   read   project view <P> --owner <O> --format json                       (the project's node id)
#          project field-list <P> --owner <O> --limit 100 --format json     (field ids, the column field's option ids)
#   write  project item-add <P> --owner <O> --url <issue url> --format json (the card; the one it has when it has one)
#          project item-edit --id <item> --project-id <id> --field-id <f> (--single-select-option-id <o> | --text <t> |
#          --clear)
# The node-id form only (03-sprint-board.md §1.1e: 1 GraphQL point a write against the name form's 104). The project's
# owner is this repository's owner (board.md D10) — any other owner is refused before gh runs.

PROJECT_FIELDS_MAX = 100
"""`field-list --limit` — the same as board_write.py's resolve_ids and `sprint board` (a short read is refused)."""


def _project_owner(gh, owner, number):
    if isinstance(number, bool) or not isinstance(number, int) or number <= 0:
        raise ValueError(f"project number must be a positive int, got {number!r}")
    if not isinstance(owner, str) or owner.lower() != gh.owner.lower():
        raise ValueError(f"project owner {owner!r} is not this repository's owner {gh.owner!r}")
    return [str(number), "--owner", owner]


def _json_obj(text, what):
    try:
        got = json.loads(text or "{}")
    except ValueError:
        raise GhError(f"{what}: unparsable output") from None
    if not isinstance(got, dict):
        raise GhError(f"{what}: not an object")
    return got


def project_ids(gh, owner, number, column_field):
    """(project node id, {field name: field id}, {option name of `column_field`: option id}) of project `number`.
    GhError when GitHub does not answer, the answer has no id, or the field list is short (never a partial map)."""
    where = _project_owner(gh, owner, number)
    pid = _json_obj(gh.call("project", "view", *where, "--format", "json"), "project view").get("id")
    if not isinstance(pid, str) or not pid:
        raise GhError(f"project {number}: no node id")
    data = _json_obj(gh.call("project", "field-list", *where, "--limit", str(PROJECT_FIELDS_MAX), "--format", "json"),
                     "project field-list")
    rows = data.get("fields") if isinstance(data.get("fields"), list) else []
    total = data.get("totalCount")
    if isinstance(total, int) and len(rows) != total:
        raise GhError(f"project {number}: field-list gave {len(rows)} of {total} fields")
    fields, options = {}, {}
    for f in rows:
        if not isinstance(f, dict) or not isinstance(f.get("name"), str) or not isinstance(f.get("id"), str):
            continue
        fields[f["name"]] = f["id"]
        if f["name"] == column_field:
            for o in f.get("options") or ():
                if isinstance(o, dict) and isinstance(o.get("name"), str) and isinstance(o.get("id"), str):
                    options[o["name"]] = o["id"]
    return pid, fields, options


def issue_url(gh, number):
    return f"https://github.com/{gh.repo}/issues/{_number(number)}"


def project_item_add(gh, owner, number, issue):
    """The project item (card) of this repository's Issue `issue` — added when the project has none; the one it has
    otherwise (item-add answers the existing card). Returns its node id. GhError."""
    where = _project_owner(gh, owner, number)
    got = _json_obj(gh.call("project", "item-add", *where, "--url", issue_url(gh, issue), "--format", "json"),
                    "project item-add")
    if not isinstance(got.get("id"), str) or not got["id"]:
        raise GhError(f"project item-add #{issue}: no item id")
    return got["id"]


def project_item_set(gh, project_id, item_id, field_id, *, option_id=None, text=None):
    """Set one field of one card: a single-select option (`option_id`), a text (`text`), or clear it (neither).
    GhError."""
    args = ["project", "item-edit", "--id", item_id, "--project-id", project_id, "--field-id", field_id]
    if option_id is not None:
        args += ["--single-select-option-id", option_id]
    elif text is not None and str(text).strip():
        args += ["--text", str(text)]
    else:
        args.append("--clear")
    gh.call(*args)
