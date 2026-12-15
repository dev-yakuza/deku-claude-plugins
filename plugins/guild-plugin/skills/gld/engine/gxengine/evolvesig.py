"""`engine.py evolve signals` — the evolve signals of one repository, read only (1.2.0 E1, design/guild/24-redesign/
v120/plan-e-3.md §1.2).

Today `/gld evolve` gathers its signals with three LLM scans (commands/atoms/scan_corrections.md · scan_failures.md)
and one script (scan_engine.py). This command reads every signal the engine can read without judgment, in one call,
each with an `id` and the links to its evidence — and three kinds evolve never saw:

    | source        | where                                             | signal kind                              |
    | ground-truth  | <repo>/.claude/guild/memory/ground-truth.jsonl    | the entry's kind (correction · verify-gap |
    |               |                                                   |   · stagnation · accepted-risk)          |
    | consolidated  | <repo>/.claude/guild/memory/consolidated.jsonl    | the same — processed by an earlier evolve |
    | gate-firings  | the gate's own de-duplicating reader              | gate-firing (one per firing row)          |
    |               |   (gate_precommit.py --firing-log; never the raw   |                                          |
    |               |   gate-firings.jsonl)                              |                                          |
    | digest        | records/<o>/<r>/digest.jsonl, through             | correction · escalation · loopback ·     |
    |               |   commands/atoms/scan_engine.py signals_of         |   friction (scan_engine's own table)     |
    | records       | records/<o>/<r>/<N>/log.jsonl                     | pr-review-rerun · comment-rerun (NEW: a  |
    |               |                                                   |   leader rerun after a person's PR review |
    |               |                                                   |   or Issue comment) · stop (every        |
    |               |                                                   |   needs_human / needs_leader stop with   |
    |               |                                                   |   its measure.classify class)            |
    | github        | the engine PRs (gh, read only, bounded)           | review-fix (NEW: measure.pr_quality      |
    |               |                                                   |   review_fix) · review-item (NEW: each   |
    |               |                                                   |   github.pr_review_items body)           |

1.3.0 V13 — with features.evolve-aftermath on in the repository's settings (its default line; off by default) one
more source, listed only then: `aftermath` — aftermath.scan of the repository (engine.py metrics aftermath): a
`post-merge-fix` signal per follow-up fix linked to an engine PR (id aftermath:fix:<pr>:<fix sha>) and a
`post-merge-revert` per revert (aftermath:revert:<pr>:<sha>), with the PR, the fix PR and the Issue as links. Off,
the report is as before.

Processed signals: an id in <engine home>/evolve/<o>/<r>/consumed.jsonl (one JSON object per line, {"id", …} —
written by the evolve that applied it, 1.2.0 E5) is `consumed`; a ground-truth entry that an earlier evolve moved to
consolidated.jsonl is `consolidated`. Both are counted and listed apart, never in `signals`. The repository's memory
files are only read — nothing is moved.

Ids are stable across runs: a memory entry's id is a hash of its own fields (ts, kind, issue, stage, role, summary —
the fields evolve's consolidation moves verbatim), so the same entry has the same id in ground-truth.jsonl and in
consolidated.jsonl; a records / GitHub signal is named by what it is (issue, line time, PR, GitHub item id).

GitHub: at most GH_CALLS_MAX gh calls and GH_TIME_S seconds in all (measure.GhBudget — ghfacts' way: no call starts
after that). A part GitHub did not answer gives no signal and is written down as 없음 with the reason, never an
exception. `--no-github` reads nothing from GitHub.

Read only: it writes nothing but the --md / --json files it is given (never inside the repository or the records).
The gate's reader takes the repository's firing-log lock file as evolve's own call does, and writes its rows to a
temporary folder that is removed.

`engine.py evolve check-proposal F` (1.2.0 E3) checks what evolve proposes from these signals: a proposal (or a list)
in the form schemas/evolve-proposal.schema.json, on the ladder data/evolve/ladder.json. Past the schema (read per kind,
so a reason is readable), it refuses: a run-step whose script is not in the proposal or whose procedure lines run
another command; a test / run-step whose written check does not carry the message's `instead`; a test proposal without
a test file; a prose / shrink / delete target that is not a prose rule file; a delete whose basis names nothing
(conflict: no other rule id; single-evidence: no issue); and — evolve INV2 — anything that deletes, takes lines out
of or weakens a test, gate or check (CHECK_PATHS; WEAKENING: --no-verify, `|| true`, a skip, a focus, a silenced or
lowered lint); and — 1.2.0 EV1 — anything that targets, takes out or rewords a line a human wrote (the charter; with
`--rules`, a rule `authored: human`). With `--signals` / `--rules` (E1 / E2 outputs) every evidence id must be in them
and a target's rule must be at its file:line. A table per proposal; exit 0, 1 (EXIT_REJECTED) or refused. Reads only.

1.4.0 G1 GP4: the kind `issue` (new work for a goal — a `guild:proposal` issue, never written into the repository).
With `--goals` (an `engine.py goals show --json` output) it is checked: a goal: id and another evidence that is not
web: (goal-evidence); its goals in the file and goal / metric items (unknown-goal); every non-goal of the document in
`nongoals_checked`, nothing else there (nongoal); no goal document → refused, no --goals → refused (goals-file); past 3
issue proposals in the file — 1 on a draft document — refused (issue-cap). A harness proposal whose evidence is goal:
ids (and web:) only is refused (goal-evidence): a goal alone never changes the harness.

1.4.0 merge 2 H1-10 (design v140/h1-method-health-design.md §3.3, decision H-12 of 12-09) — with features.evolve-method
on (it requires repo-contracts) three more sources, listed only then: `method-stats` (methodstats.report over every
repository of the records — a flagged template x step of this repository that is not the engine's: id
method:<template>:<step>:<flag>, kind method-<flag>, with how it may be applied: p1-override / p1-unsupported / report
only; a repeated new-template candidate: method:new-template:<name>:template-candidate), `health` (health.trend over
the engine home's snapshots: a total grown worse — health:.:<metric>:<sha12>) and `health-rejected` (a guild:health
issue of the evolve issues ledger closed as not planned — health-rejected:<issue>). The proposal kind `method`: a
stricter P1 contract override (`override`, one entry, nothing removed) or — a drop or a loosening, which P1 does not
carry — `unsupported` {reason p1-unsupported, change, target}: never written into the repository (a proposal issue for
a person). Both carry `prediction`; check-proposal refuses one without --repo-dir (repo-unknown), with
features.evolve-method off at the base (method-off), without a method / health signal id (method-evidence), a drop
without a drop-candidate signal (method-evidence), more than one entry or a removal (one-change), and an override's
own problems (_override_problems).
"""

import hashlib
import importlib.util
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time

from . import aftermath as aftermathmod, codes, defaults, digest as digestmod, features as featuresmod, github, globs, \
    measure, paths as pathsmod, repoconfig, schema
from . import knowledge as knowledgemod                    # 1.3.0 K1-9: knowledge-repeat
from . import overrides as overridesmod                     # 1.4.0 P12: the `override` proposal kind

FORMAT = 1
NONE = measure.NONE
SKILL_DIR = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
SCAN_ENGINE = os.path.join(SKILL_DIR, "commands", "atoms", "scan_engine.py")
GATE = os.path.join(SKILL_DIR, "gates", "gate_precommit.py")
MEMORY_DIR = os.path.join(".claude", "guild", "memory")
GROUND_TRUTH, CONSOLIDATED = "ground-truth.jsonl", "consolidated.jsonl"
EVOLVE_DIR, CONSUMED_FILE = "evolve", "consumed.jsonl"
GATE_TIMEOUT_S = 120
GH_CALLS_MAX = 400                 # gh calls per run (about 5 per engine PR)
GH_TIME_S = 600                    # seconds per run: no call starts after that
SUMMARY_MAX = 300
BODY_MAX = 1000
MAX_FILE_BYTES = 64 * 1024 * 1024

SOURCES = ("ground-truth", "consolidated", "gate-firings", "digest", "records", "github")
AFTERMATH = "aftermath"
"""1.3.0 V13: the source behind features.evolve-aftermath (off by default) — listed only when the switch is on."""
SWITCH = "evolve-aftermath"
KNOWLEDGE_SOURCE = "knowledge"
"""1.3.0 K1-9: a source only when the repository's settings turn features.knowledge on (off: the report of before)."""
KNOWLEDGE_REPEAT, REPEAT_MIN = "knowledge-repeat", 3
KNOWLEDGE_UNUSED, USAGE_SWITCH = "knowledge-unused", "knowledge-usage"
"""1.4.1 know ②: a ⑥ fact given long and never named (features.knowledge-usage) — a densify candidate."""
CONTRACTS_SOURCE = "contracts"
METHOD_SWITCH = "evolve-method"                             # 1.4.0 merge 2 H1-10
METHOD_SOURCE, HEALTH_SOURCE, HEALTH_REJECTED_SOURCE = "method-stats", "health", "health-rejected"
METHOD_KIND = "method"
SIGNAL_SOURCE_PREFIXES = {
    "ground-truth": ("gt:",), "consolidated": ("gt:",), "gate-firings": ("gate:",), "digest": ("digest:",),
    "records": ("rerun:", "stop:"), "github": ("review-fix:", "review-item:"),
    AFTERMATH: ("aftermath:",), KNOWLEDGE_SOURCE: ("knowledge:",), CONTRACTS_SOURCE: ("contracts:",),
    METHOD_SOURCE: ("method:",), HEALTH_SOURCE: ("health:",), HEALTH_REJECTED_SOURCE: ("health-rejected:",),
}
"""1.4.0 merge 3: the head of every signal id this module makes, by the source that makes it — the ONE list. Its
readers: SIGNAL_PREFIXES (evolvepr marks those ids consumed — an applied proposal's evidence, a `resolved:` line —, so
`evolve signals`' `open` and the flow's evolve_due go down), METHOD_EVIDENCE_PREFIXES, and the evidence pattern of
schemas/evolve-proposal.schema.json (data — test_contracts.SignalPrefixes keeps it equal). A new source adds its head
here; test_contracts.SignalPrefixes fails on a `_signal(` id whose head is not here, or a reader that misses one
(1.3.0 aftermath: / knowledge: and 1.4.0 P14 contracts: were never marked consumed before)."""
SIGNAL_PREFIXES = tuple(dict.fromkeys(p for heads in SIGNAL_SOURCE_PREFIXES.values() for p in heads))
METHOD_EVIDENCE_PREFIXES = SIGNAL_SOURCE_PREFIXES[METHOD_SOURCE] + SIGNAL_SOURCE_PREFIXES[HEALTH_SOURCE] \
    + SIGNAL_SOURCE_PREFIXES[HEALTH_REJECTED_SOURCE]
"""1.4.0 P14: a source only when the repository's settings on its default line turn features.repo-contracts on — its
contract overrides that are stale / redundant / unknown-target / invalid there, and the ones that reached nothing in
the last overrides.REACH_WINDOW Issues (off: no source, the report of before)."""
READ, MISSING, FAILED, SKIPPED = "read", "missing", "failed", "skipped"
CONSUMED, CONSOLIDATED_MARK = "consumed", "consolidated"
RERUN_CODES = {codes.StopReason.PR_REVIEW.value: "pr-review-rerun", codes.StopReason.NEW_COMMENT.value: "comment-rerun"}
ITEM_ANCHOR = {codes.PrReviewKind.REVIEW.value: "pullrequestreview-",
               codes.PrReviewKind.REVIEW_COMMENT.value: "discussion_r",
               codes.PrReviewKind.COMMENT.value: "issuecomment-"}


class SignalsError(Exception):
    """The command cannot run (no repository folder, a bad date, an output inside the repository or the records)."""


# --- small readers -----------------------------------------------------------------------------------------------

def _jsonl(path):
    """(rows, bad) — rows = [(line number, object)] of a .jsonl file; None when the file does not exist."""
    if not os.path.lexists(path):
        return None
    if os.path.islink(path) or not os.path.isfile(path):
        raise OSError(f"{path}: not a regular file")
    with open(path, "rb") as f:
        data = f.read(MAX_FILE_BYTES + 1)
    if len(data) > MAX_FILE_BYTES:
        raise OSError(f"{path}: larger than {MAX_FILE_BYTES} bytes")
    rows, bad = [], 0
    for n, raw in enumerate(data.decode("utf-8", errors="replace").split("\n"), 1):
        if not raw.strip():
            continue
        try:
            o = json.loads(raw)
        except ValueError:
            bad += 1
            continue
        if isinstance(o, dict):
            rows.append((n, o))
        else:
            bad += 1
    return rows, bad


def _short(text, limit=SUMMARY_MAX):
    text = " ".join(str(text or "").split())
    return text if len(text) <= limit else text[:limit - 1] + "…"


def _day(ts):
    return ts[:10] if isinstance(ts, str) else None


def _in_since(ts, since):
    return since is None or (_day(ts) or "") >= since


def _hash(*parts):
    return hashlib.sha256(json.dumps(parts, ensure_ascii=False, sort_keys=True).encode("utf-8")).hexdigest()[:16]


class _Ids:
    """Unique ids: a repeat of the same id (two firings in the same second) gets `#2`, `#3`, …"""

    def __init__(self):
        self.seen = {}

    def __call__(self, base):
        n = self.seen.get(base, 0) + 1
        self.seen[base] = n
        return base if n == 1 else f"{base}#{n}"


def issue_url(repo, n):
    return f"https://github.com/{repo}/issues/{n}" if type(n) is int and n > 0 else None


def pr_url(repo, n, anchor=None):
    return f"https://github.com/{repo}/pull/{n}" + (f"#{anchor}" if anchor else "")


def _links(*xs):
    return [x for x in xs if x]


def _signal(sid, kind, source, *, ts=None, issue=None, step=None, summary="", links=(), **extra):
    s = {"id": sid, "kind": kind, "source": source, "ts": ts, "issue": issue if type(issue) is int else None,
         "step": step, "summary": _short(summary), "links": list(links)}
    s.update(extra)
    return s


# --- consumed ----------------------------------------------------------------------------------------------------

def consumed_path(home, repo):
    owner, name = pathsmod.split_repo(repo)
    return os.path.join(home, EVOLVE_DIR, owner, name, CONSUMED_FILE)


def read_consumed(home, repo):
    """({id}, {path, status, ids, broken}) — the ids an evolve marked processed (a line without a string id is
    broken, counted, never guessed)."""
    path = consumed_path(home, repo)
    info = {"path": path, "status": READ, "ids": 0, "broken": 0, "why": None}
    try:
        got = _jsonl(path)
    except OSError as e:
        info.update(status=FAILED, why=str(e)[:200])
        return set(), info
    if got is None:
        info["status"] = MISSING
        return set(), info
    rows, bad = got
    ids = {o["id"] for _, o in rows if isinstance(o.get("id"), str) and o["id"]}
    info.update(ids=len(ids), broken=bad + sum(1 for _, o in rows if not (isinstance(o.get("id"), str) and o["id"])))
    return ids, info


# --- the repository's memory -------------------------------------------------------------------------------------

def memory_id(entry):
    """gt:<hash> of the fields evolve's consolidation moves verbatim — the same in ground-truth and consolidated."""
    return "gt:" + _hash(*(entry.get(k) for k in ("ts", "kind", "issue", "stage", "role", "summary")))


def _memory_signal(ids, repo, entry, source, path, line):
    return _signal(ids(memory_id(entry)), str(entry.get("kind") or "?"), source, ts=entry.get("ts"),
                   issue=entry.get("issue"), step=entry.get("stage"), summary=entry.get("summary"),
                   links=_links(f"{path}:{line}", issue_url(repo, entry.get("issue"))),
                   role=entry.get("role"), area=entry.get("area"), evidence=_short(entry.get("evidence")),
                   surprise=bool(entry.get("surprise")))


def memory_signals(repo_dir, repo, since=None):
    """(signals, sources) of ground-truth.jsonl (open unless consolidated) and consolidated.jsonl (processed)."""
    ids, out, sources = _Ids(), [], {}
    moved = set()
    for name, source in ((CONSOLIDATED, "consolidated"), (GROUND_TRUTH, "ground-truth")):
        path = os.path.join(repo_dir, MEMORY_DIR, name)
        try:
            got = _jsonl(path)
        except OSError as e:
            sources[source] = {"status": FAILED, "why": str(e)[:200]}
            continue
        if got is None:
            sources[source] = {"status": MISSING, "why": f"no {os.path.join(MEMORY_DIR, name)}"}
            continue
        rows, bad = got
        sources[source] = {"status": READ, "why": None, "lines": len(rows), "broken": bad}
        local = _Ids() if source == "ground-truth" else ids
        for line, entry in rows:
            if not _in_since(entry.get("ts"), since):
                continue
            s = _memory_signal(local, repo, entry, source, path, line)
            if source == "consolidated":
                moved.add(s["id"])
                s["processed"] = CONSOLIDATED_MARK
                s["consolidated_by"] = entry.get("consolidated_by")
            elif s["id"] in moved:
                s["processed"] = CONSOLIDATED_MARK
            out.append(s)
    return out, sources


# --- the gate's firing log ---------------------------------------------------------------------------------------

def gate_signals(repo_dir, repo, since=None, run=subprocess.run):
    """(signals, source) — the firing rows through the gate's own reader (pairs off the doubly logged rows)."""
    tmp = tempfile.mkdtemp(prefix="gld-evolve-firings-")
    try:
        out = os.path.join(tmp, "rows.jsonl")
        try:
            p = run([sys.executable, "-I", GATE, "--firing-log", "--out", out], cwd=repo_dir, capture_output=True,
                    text=True, timeout=GATE_TIMEOUT_S)
        except (OSError, subprocess.SubprocessError) as e:
            return [], {"status": FAILED, "why": f"gate reader: {str(e)[:200]}"}
        head = (p.stdout or "").strip().split("\n")[-1] if p.stdout else ""
        if p.returncode != 0 or not head.startswith("ROWS "):
            return [], {"status": FAILED, "why": f"gate reader exit {p.returncode}: "
                                                 f"{((p.stderr or '') + (p.stdout or '')).strip()[:200]}"}
        if head.endswith(" NOLOG"):
            return [], {"status": MISSING, "why": "no firing log on this clone (NOLOG) — not 'never fires'"}
        got = _jsonl(out) or ([], 0)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    rows, bad = got
    ids, sigs = _Ids(), []
    log = os.path.join(repo_dir, MEMORY_DIR, "gate-firings.jsonl")
    for _, r in rows:
        if not _in_since(r.get("ts"), since):
            continue
        rule, action, f = r.get("rule"), r.get("action"), r.get("file")
        sigs.append(_signal(ids("gate:" + _hash(r.get("ts"), rule, action, f, r.get("mode"))), "gate-firing",
                            "gate-firings", ts=r.get("ts"), summary=f"{rule} {action} {f}", links=[log],
                            rule=rule, action=action, file=f, mode=r.get("mode")))
    return sigs, {"status": READ, "why": None, "lines": len(rows), "broken": bad}


# --- the engine ledger (digest) ----------------------------------------------------------------------------------

_SE = []


def scan_engine():
    """commands/atoms/scan_engine.py as a module — its digest table is the one evolve reads today."""
    if not _SE:
        spec = importlib.util.spec_from_file_location("gld_scan_engine", SCAN_ENGINE)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        _SE.append(mod)
    return _SE[0]


def digest_signals(home, repo, since=None):
    try:
        lines, broken = digestmod.read(home, repo)
        lines = digestmod.select(lines, since=since)
        sigs, _, excluded = scan_engine().signals_of(lines)
    except (OSError, ValueError, digestmod.DigestError, ImportError) as e:
        return [], {"status": FAILED, "why": f"{type(e).__name__}: {str(e)[:200]}"}
    if not lines and not broken:
        return [], {"status": MISSING, "why": "no digest lines"}
    path = pathsmod.digest_file(home, repo)
    out = []
    for s in sigs:
        out.append(_signal(f"digest:{s['kind']}:{s.get('issue')}:{s.get('stage') or '-'}", s["kind"], "digest",
                           ts=s.get("ts"), issue=s.get("issue"), step=s.get("stage"), summary=s.get("summary"),
                           links=_links(path, issue_url(repo, s.get("issue"))), role=s.get("role"),
                           evidence=s.get("evidence"), surprise=bool(s.get("surprise")), count=s.get("count")))
    return out, {"status": READ, "why": None, "lines": len(lines), "broken": broken,
                 "excluded_incident_lines": (excluded or {}).get("incident_lines", 0)}


# --- the knowledge store (1.3.0 K1-9) ----------------------------------------------------------------------------

def knowledge_on(repo_dir, environ):
    """features.knowledge of the repository's settings on its default line, as features.evolve-aftermath
    (switch_on) — never the working folder's file (1.3.0 merge 4: the engine reads the default branch's file)."""
    return switch_on(repo_dir, environ, KNOWLEDGE_SOURCE)


def knowledge_signals(home, repo, since=None, unused=False):
    """`knowledge-repeat`: a live item the engine collected (trust engine or role — never ⑥) seen in REPEAT_MIN Issues or
    more — a candidate for ⑥, a lint or a test (evolve's ladder; the store never writes ⑥). Id
    `knowledge:<item id>:<last Issue>` (a new Issue makes a new signal). 1.4.1 know ② `unused` (features.knowledge-usage
    at the base): `knowledge-unused` — a ⑥ fact (curated) given knowledge.UNUSED_MIN_GIVEN times or more since a
    session last named it in `knowledge_used` (knowledge.unused) — a densify candidate, never a removal by itself. Id
    `knowledge:<item id>:unused:<last Issue it was given in>`."""
    try:
        st = knowledgemod.load(home, repo)
    except (OSError, ValueError, knowledgemod.KnowledgeError) as e:
        return [], {"status": FAILED, "why": f"{type(e).__name__}: {str(e)[:200]}"}
    if not st.items:
        return [], {"status": MISSING, "why": "no knowledge store (engine.py knowledge ingest)"}
    out = []
    for i in sorted(st.items):
        it = st.items[i]
        issues = it["seen"]["issues"]
        if it["state"] != "live" or it["trust"] == "curated" or len(issues) < REPEAT_MIN:
            continue
        if not _in_since(it["seen"]["last"], since):
            continue
        out.append(_signal(f"knowledge:{i}:{issues[-1]}", KNOWLEDGE_REPEAT, KNOWLEDGE_SOURCE, ts=it["seen"]["last"],
                           issue=issues[-1], summary=it["title"], links=[issue_url(repo, n) for n in issues],
                           item=i, item_kind=it["kind"], trust=it["trust"], count=len(issues), issues=list(issues),
                           anchors=[a["path"] for a in it["anchors"]]))
    if unused:
        for i in sorted(st.items):
            it = st.items[i]
            if it["trust"] != "curated" or not knowledgemod.unused(it):
                continue
            u = it["uses"]
            last = u.get("last_given")
            out.append(_signal(f"knowledge:{i}:unused:{last or 0}", KNOWLEDGE_UNUSED, KNOWLEDGE_SOURCE, ts=None,
                               issue=last, summary=it["title"], links=[issue_url(repo, last)] if last else [],
                               item=i, item_kind=it["kind"], trust=it["trust"], count=u.get("since_used"),
                               given=u.get("given"), used=u.get("used"), last_used=u.get("last_used"),
                               ref=it["source"]["ref"], anchors=[a["path"] for a in it["anchors"]]))
    return out, {"status": READ, "why": None, "items": len(st.items)}


# --- the engine records ------------------------------------------------------------------------------------------

def _issue_dir(records, repo, folder):
    owner, name = pathsmod.split_repo(repo)
    return os.path.join(records, owner, name, folder)


def records_signals(scanned, records, repo, since=None):
    """Leader reruns after a person's PR review / Issue comment, and every classified stop."""
    out = []
    ids = _Ids()
    for i in sorted(scanned["issues"], key=lambda x: x["issue"]):
        log_path = os.path.join(_issue_dir(records, repo, i["folder"]), "log.jsonl")
        prs = {p["number"]: pr_url(repo, p["number"]) for p in i["prs"]}
        pr_links = list(prs.values())
        log, _ = measure._lines(log_path)
        for l in log:
            kind = RERUN_CODES.get(l.get("code"))
            if l.get("event") != codes.LogEvent.ANSWER.value or l.get("who") != codes.Actor.LEADER.value or \
                    kind is None or (l.get("data") or {}).get("answer") != "rerun" or not _in_since(l.get("ts"), since):
                continue
            out.append(_signal(ids(f"rerun:{i['issue']}:{l.get('ts')}:{l.get('code')}"), kind, "records",
                               ts=l.get("ts"), issue=i["issue"], step=l.get("step"),
                               summary=l.get("note") or f"leader rerun at {l.get('code')}",
                               links=_links(log_path, *pr_links, issue_url(repo, i["issue"])),
                               reason=l.get("reason")))
        for s in i["stops"]:
            if not _in_since(s.get("ts"), since):
                continue
            out.append(_signal(ids(f"stop:{i['issue']}:{s.get('ts')}:{s.get('code')}"), "stop", "records",
                               ts=s.get("ts"), issue=i["issue"], step=s.get("step"),
                               summary=f"{s.get('to')} {s.get('code')} — {s.get('class')} ({s.get('basis')})",
                               links=_links(log_path, issue_url(repo, i["issue"])), to=s.get("to"),
                               code=s.get("code"), cause=s.get("cause"), stop_class=s.get("class"),
                               basis=s.get("basis"), key=s.get("key")))
    return out


# --- GitHub (read only, bounded) ---------------------------------------------------------------------------------

def github_signals(scanned, repo, make_gh, budget, since=None):
    """(signals, source) — each engine PR read the M5 way (measure.read_github): a review-fix signal when
    measure.pr_quality says people's review changed the code, and one review-item signal per person's item."""
    try:
        bgh = measure.BoundedGh(make_gh(repo), budget)
    except (github.GhError, ValueError, OSError) as e:
        return [], {"status": FAILED, "why": f"gh 를 쓸 수 없음 ({str(e)[:200]})", "prs": 0, "unanswered": []}
    out, unanswered, prs = [], [], 0
    for i in sorted(scanned["issues"], key=lambda x: x["issue"]):
        for rec in i["prs"]:
            if not _in_since(rec.get("created_at"), since):
                continue
            prs += 1
            n = rec["number"]
            got = measure.read_github(bgh, rec)
            row = measure.pr_quality(i["issue"], i["version"], rec, got)
            for part, err in sorted(row["errors"].items()):
                unanswered.append({"pr": n, "part": part, "why": err})
            if row["review_fix"]:
                added = ", ".join(f"{k} {v}" for k, v in (row["added"] or {}).items() if v)
                out.append(_signal(f"review-fix:{n}", "review-fix", "github", ts=row["first_human_item"] or
                                   rec.get("created_at"), issue=i["issue"], step=None,
                                   summary=f"PR #{n}: code changed after the PR at a person's request ({added})",
                                   links=_links(pr_url(repo, n), issue_url(repo, i["issue"])), pr=n,
                                   state=row["state"], added=row["added"], human_items=row["human_items"]))
            items = got.get("items")
            if not isinstance(items, list):
                continue
            for it in items:
                kind, num = it["id"].split(":", 1)
                out.append(_signal(f"review-item:{n}:{it['id']}", "review-item", "github", ts=it.get("created_at"),
                                   issue=i["issue"], summary=it.get("body"),
                                   links=_links(pr_url(repo, n, ITEM_ANCHOR.get(kind, "") + num)), pr=n,
                                   item_kind=kind, author=it.get("author"), state=it.get("state"),
                                   path=it.get("path"), body=_short(it.get("body"), BODY_MAX)))
    no_items = {u["pr"] for u in unanswered if u["part"] == "items"}
    status = FAILED if prs and len(no_items) == prs else READ          # not one PR's review items answered
    return out, {"status": status, "why": None if status == READ else "GitHub 이 답하지 않음", "prs": prs,
                 "unanswered": unanswered}


# --- 1.3.0 V13: after the merge (features.evolve-aftermath) ------------------------------------------------------

def switch_on(repo_dir, environ, name=SWITCH):
    """features.<name> (default evolve-aftermath; knowledge_on: knowledge) of the repository's settings committed on
    its default line (measure._resolve: origin/HEAD, origin/main, …) — False when they cannot be read. The working
    folder's file never counts: a switch changes from the next run after its merge (README)."""
    rp = measure._Repo(repo_dir, environ)
    try:
        ref, sha = measure._resolve(rp, None)
        text = measure._git_text(rp, "show", f"{sha}:{repoconfig.CONFIG_PATH}")
        raw = json.loads(text)
    except (measure.MeasureError, ValueError, OSError, Exception):          # noqa: BLE001 — no settings: off
        return False
    return isinstance(raw, dict) and featuresmod.enabled(raw, name)


def aftermath_signals(repo, repo_dir, records, environ, since=None, make_gh=None, use_github=False):
    """(signals, source) — the engine's merged PRs that a follow-up fix was linked to or that were reverted
    (aftermath.scan over the repository's default line; --since by merge day)."""
    try:
        rep = aftermathmod.scan(repo_dir, repo=repo, records=records, since=since, environ=environ,
                                engine_home=pathsmod.engine_home(environ),
                                gh=(make_gh or (lambda r: github.Gh(r, env=environ)))(repo) if use_github else None)
    except (measure.MeasureError, OSError, ValueError) as e:
        return [], {"status": FAILED, "why": f"{type(e).__name__}: {str(e)[:200]}"}
    out = []
    for p in rep["prs"]:
        if p["who"] != measure.ENGINE:
            continue
        for f in p["fixes"]:
            out.append(_signal(f"aftermath:fix:{p['pr']}:{f['by'][:12]}", "post-merge-fix", AFTERMATH, ts=f["date"],
                               issue=p["issue"], summary=f"engine PR #{p['pr']} — a fix (PR #{f['pr']}, {f['date']}) "
                               f"changed lines it made, within {rep['window_days']} days of its merge ({p['date']})",
                               links=_links(pr_url(repo, p["pr"]), pr_url(repo, f["pr"]), issue_url(repo, p["issue"])),
                               pr=p["pr"], fix_pr=f["pr"], fix_sha=f["by"]))
        for r in p["reverted"]:
            out.append(_signal(f"aftermath:revert:{p['pr']}:{(r['by'] or 'digest')[:12]}", "post-merge-revert",
                               AFTERMATH, ts=r["date"], issue=p["issue"],
                               summary=f"engine PR #{p['pr']} was reverted ({r['how']})",
                               links=_links(pr_url(repo, p["pr"]), issue_url(repo, p["issue"])), pr=p["pr"],
                               revert_sha=r["by"]))
    return out, {"status": READ, "why": None, "engine_prs": rep["groups"][measure.ENGINE]["prs"],
                 "window_days": rep["window_days"]}


def contracts_signals(repo, repo_dir, records, environ):
    """(signals, source) — 1.4.0 P14 (design §4 step 1): the repository's contract overrides on its default line as
    `contracts check` judges them (override-stale / -redundant / -unknown-target / -invalid: a cleanup to propose)
    and the ones overrides.reach finds no reach of in the last REACH_WINDOW Issues (override-unreached: a deletion to
    propose). Ids name the verdict, the entry and the file's sha256 (a changed file is a new signal)."""
    try:
        rev, _sha, read, _ls = overridesmod.git_reader(repo_dir, None, environ)
    except overridesmod.OverrideError as e:
        return [], {"status": FAILED, "why": str(e)[:200]}
    manifest = overridesmod.parse(read)
    if manifest is None:
        return [], {"status": MISSING, "why": f"no {overridesmod.MANIFEST_PATH} on {rev}"}
    rep, sha = overridesmod.evaluate(manifest), manifest["sha256"][:12]
    out = []
    for r in rep["rows"]:
        if r["verdict"] in overridesmod.APPLIED and r["verdict"] != overridesmod.STALE:
            continue
        out.append(_signal(f"contracts:{r['verdict']}:{r['id']}:{sha}", f"override-{r['verdict']}", CONTRACTS_SOURCE,
                           summary=f"contract override {r['id']} ({r['target']} {r['op']}) is {r['verdict']} on {rev}"
                           + (f": {'; '.join(r['problems'])}" if r["problems"] else ""),
                           entry=r["id"], target=r["target"], by=r.get("by")))
    reached = overridesmod.reach(records, repo, entries=manifest["entries"]) if os.path.isdir(records) else None
    for eid, rr in sorted(((reached or {}).get("entries") or {}).items()):
        if rr["unreached"]:
            out.append(_signal(f"contracts:unreached:{eid}:{sha}", "override-unreached", CONTRACTS_SOURCE,
                               issue=rr["last_issue"],
                               summary=f"contract override {eid} ({rr['target']}) reached nothing in the last "
                                       f"{len(reached['window'])} Issues with the switch on",
                               entry=eid, target=rr["target"]))
    return out, {"status": READ, "why": None, "rev": rev, "entries": len(manifest["entries"]),
                 "issues": len((reached or {}).get("issues") or ())}


def method_signals(repo, records, environ, report=None):
    """(signals, source) — 1.4.0 merge 2 H1-10 (§3.3 ①): methodstats.report over every repository of the records (the
    engine-level judgment needs them all); this repository's flagged template x step rows that are not engine level,
    and its repeated new-template candidates. `report` (tests): methodstats.report's stand-in."""
    from . import methodstats                                   # late: methodstats reads health / stagesim
    try:
        rep = (report or methodstats.report)(records, repos=[repo])
    except (measure.MeasureError, OSError, ValueError, KeyError) as e:
        return [], {"status": MISSING if "no records" in str(e) else FAILED, "why": str(e)[:200]}
    st = (rep.get("repos") or {}).get(repo) or {"steps": [], "template_candidates": []}
    out = []
    for r in st["steps"]:
        for f in r.get("flags") or ():
            if f not in methodstats.FLAGS or f in (r.get("engine_level") or ()):
                continue
            apply = (r.get("apply") or {}).get(f, methodstats.APPLY.get(f))
            out.append(_signal(f"method:{r['template']}:{r['step']}:{f}", f"method-{f}", METHOD_SOURCE,
                               summary=f"{r['template']} / {r['step']}: {f} — Issues {r['issues']}, retry "
                                       f"{r['retry_share']}, cost share {r['cost_share']}, findings→change "
                                       f"{r['effect']}, rule drops {r['rule_drops']}, escapes {r['escapes']}",
                               template=r["template"], step=r["step"], flag=f, apply=apply,
                               stats={k: r.get(k) for k in ("issues", "retry_share", "cost_share", "effect",
                                                            "rule_drops", "escapes", "escape_prefixes")}))
    for c in st.get("template_candidates") or ():
        slug = re.sub(r"[^A-Za-z0-9_.-]+", "-", str(c["name"])).strip("-")[:60] or "unnamed"
        out.append(_signal(f"method:new-template:{slug}:template-candidate", "method-template-candidate",
                           METHOD_SOURCE, summary=f"new template candidate {c['name']!r} — Issues "
                           f"{', '.join('#%d' % i for i in c['issues'])}", name=c["name"],
                           apply=methodstats.P1_UNSUPPORTED, issues=list(c["issues"])))
    return out, {"status": READ, "why": None, "today": rep.get("today"),
                 "engine_level": len(rep.get("engine_level") or ())}


def health_signals(repo, environ):
    """(signals, source) — 1.4.0 merge 2 H1-10: health.trend over the engine home's snapshots of the repository — one
    signal per total grown worse, named with the newest snapshot's commit (a newer snapshot is a new signal)."""
    from . import health as healthmod, healthscan                # late: healthscan reads the proposal device
    try:
        got = healthmod.trend(healthscan.index_rows(pathsmod.engine_home(environ), repo), healthmod.load_rule())
    except (healthmod.HealthError, OSError, ValueError) as e:
        return [], {"status": FAILED, "why": str(e)[:200]}
    latest = got.get("latest")
    if latest is None:
        return [], {"status": MISSING, "why": "no health snapshot (engine.py health scan)"}
    sha = str(latest.get("sha") or "")[:12]
    out = [_signal(f"health:.:{w['metric']}:{sha}", "health-worse", HEALTH_SOURCE, ts=latest.get("date"),
                   summary=f"{w['label']}: {w['base']} → {w['now']} (base: {got['base']['n']} snapshots "
                           f"{got['base']['from']}..{got['base']['to']})", metric=w["metric"], base=w["base"],
                   now=w["now"], sha=sha) for w in got.get("worse") or ()]
    return out, {"status": READ, "why": None, "snapshot": sha}


def health_rejected_signals(repo, environ):
    """(signals, source) — 1.4.0 merge 2 H1-10 (h1 §5.4 「거절 신호」): a guild:health issue of the evolve issues ledger
    closed as not planned (a person said no) — health-rejected:<issue>, with its path."""
    from . import evolveissues                                  # late: evolveissues reads this module
    try:
        ledger = evolveissues.read_ledger(pathsmod.engine_home(environ), repo)
    except (OSError, ValueError) as e:
        return [], {"status": FAILED, "why": str(e)[:200]}
    out = [_signal(f"health-rejected:{n}", "health-rejected", HEALTH_REJECTED_SOURCE, ts=e.get("state_at"), issue=n,
                   summary=f"health issue #{n} ({e.get('path')}) closed as not planned", links=_links(issue_url(repo, n)),
                   path=e.get("path"))
           for n, e in sorted(ledger.items()) if e.get("kind") == "health" and e.get("state") == evolveissues.DECLINED]
    return out, {"status": READ if ledger else MISSING, "why": None if ledger else "no proposal ledger"}


def source_names(rep):
    """SOURCES, and the switched ones the report holds (1.3.0 V13: aftermath, K1-9: knowledge, 1.4.0 P14: contracts —
    each when its switch is on)."""
    return SOURCES + tuple(k for k in rep["sources"] if k not in SOURCES)


# --- the whole report --------------------------------------------------------------------------------------------

def collect(repo, repo_dir, environ, *, since=None, use_github=True, make_gh=None, records=None, budget=None,
            run=subprocess.run, now=None, method_report=None):
    """The signals report of one repository (see the module text). `method_report` (tests): methodstats.report's
    stand-in for the method-stats source."""
    if since is not None and not measure.DATE.match(since):
        raise SignalsError(f"bad --since date {since!r} (YYYY-MM-DD)")
    if not os.path.isdir(repo_dir):
        raise SignalsError(f"no repository folder: {repo_dir}")
    home = pathsmod.engine_home(environ)
    records = records or os.path.join(home, "records")
    consumed, consumed_info = read_consumed(home, repo)
    sigs, sources = memory_signals(repo_dir, repo, since)
    got, sources["gate-firings"] = gate_signals(repo_dir, repo, since, run=run)
    sigs += got
    got, sources["digest"] = digest_signals(home, repo, since)
    sigs += got
    scanned = None
    try:
        scanned = measure.scan(records, repos=[repo])[repo]
    except (measure.MeasureError, OSError, ValueError) as e:
        sources["records"] = {"status": FAILED if os.path.isdir(records) else MISSING, "why": str(e)[:200]}
    if scanned is not None:
        sigs += records_signals(scanned, records, repo, since)
        sources["records"] = {"status": READ if scanned["issues"] else MISSING,
                              "why": None if scanned["issues"] else "no Issue records",
                              "issues": len(scanned["issues"]), "running": len(scanned["running"])}
    gh_use = None
    if not use_github:
        sources["github"] = {"status": SKIPPED, "why": "--no-github"}
    elif scanned is None:
        sources["github"] = {"status": SKIPPED, "why": "no records (the engine PRs come from them)"}
    else:
        budget = budget or measure.GhBudget(calls=GH_CALLS_MAX, seconds=GH_TIME_S)
        got, sources["github"] = github_signals(
            scanned, repo, make_gh or (lambda r: github.Gh(r, env=environ)), budget, since)
        sigs += got
        gh_use = {"calls": budget.used, "calls_max": budget.calls_max, "time_s": budget.seconds,
                  "skipped": list(budget.skipped)}
    if switch_on(repo_dir, environ):                                       # 1.3.0 V13: features.evolve-aftermath
        got, sources[AFTERMATH] = aftermath_signals(repo, repo_dir, records, environ, since=since, make_gh=make_gh,
                                                    use_github=use_github)
        sigs += got
    if knowledge_on(repo_dir, environ):                         # 1.3.0 K1-9 — off: no source, the report of before
        got, sources[KNOWLEDGE_SOURCE] = knowledge_signals(home, repo, since,       # 1.4.1: + knowledge-unused
                                                           unused=switch_on(repo_dir, environ, USAGE_SWITCH))
        sigs += got
    if switch_on(repo_dir, environ, overridesmod.SWITCH):       # 1.4.0 P14 — off: no source, the report of before
        got, sources[CONTRACTS_SOURCE] = contracts_signals(repo, repo_dir, records, environ)
        sigs += got
    if switch_on(repo_dir, environ, METHOD_SWITCH):             # 1.4.0 merge 2 H1-10 — off: the report of before
        got, sources[METHOD_SOURCE] = method_signals(repo, records, environ, report=method_report)
        sigs += got
        got, sources[HEALTH_SOURCE] = health_signals(repo, environ)
        sigs += got
        got, sources[HEALTH_REJECTED_SOURCE] = health_rejected_signals(repo, environ)
        sigs += got
    for s in sigs:
        if s["id"] in consumed:
            s["processed"] = CONSUMED
        s.setdefault("processed", None)
    for name in SOURCES + tuple(k for k in sources if k not in SOURCES):   # the switched ones (V13, K1-9)
        sources.setdefault(name, {"status": SKIPPED, "why": None})
        sources[name]["signals"] = sum(1 for s in sigs if s["source"] == name)
    counts = {}
    for s in sigs:
        c = counts.setdefault(s["kind"], {"open": 0, "processed": 0})
        c["processed" if s["processed"] else "open"] += 1
    by_source = {}
    for s in sigs:
        c = by_source.setdefault(s["source"], {}).setdefault(s["kind"], {"open": 0, "processed": 0})
        c["processed" if s["processed"] else "open"] += 1
    gate_rules = {}
    for s in sigs:
        if s["kind"] == "gate-firing" and not s["processed"]:
            r = gate_rules.setdefault(str(s["rule"]), {})
            r[str(s["action"])] = r.get(str(s["action"]), 0) + 1
    open_ = [s for s in sigs if not s["processed"]]
    return {"format": FORMAT, "repo": repo, "repo_dir": repo_dir, "since": since,
            "generated_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(now if now is not None else time.time())),
            "consumed": consumed_info, "sources": sources, "counts": counts, "counts_by_source": by_source,
            "open": len(open_), "processed_total": len(sigs) - len(open_), "gate_rules": gate_rules,
            "github": gh_use, "signals": open_,
            "processed": [{"id": s["id"], "kind": s["kind"], "source": s["source"], "issue": s["issue"],
                           "processed": s["processed"]} for s in sigs if s["processed"]]}


# --- output ------------------------------------------------------------------------------------------------------

def _source_cell(src):
    st = src.get("status")
    if st == READ:
        return "읽음"
    why = f" ({src['why']})" if src.get("why") else ""
    return {MISSING: f"{NONE}{why}", FAILED: f"{NONE} — 실패{why}", SKIPPED: f"건너뜀{why}"}.get(st, str(st))


def to_markdown(rep):
    """The counts (by kind, by source; open / processed) — ids and links only, no bodies."""
    out = [f"# evolve 신호 — {rep['repo']}", "",
           f"- 생성: {rep['generated_at']} · 기간: {rep['since'] or '전체'} · 미처리 {rep['open']} · 처리 "
           f"{rep['processed_total']}",
           f"- 처리 표시: consumed.jsonl {rep['consumed']['ids']}개 ({rep['consumed']['status']}"
           + (f", 깨진 줄 {rep['consumed']['broken']}" if rep['consumed']['broken'] else "") + ") · "
           "consolidated.jsonl (이전 evolve 가 옮긴 것)", ""]
    out += ["## 출처", "", "| 출처 | 상태 | 신호 |", "|---|---|---|"]
    for name in source_names(rep):
        src = rep["sources"][name]
        out.append(f"| {name} | {_source_cell(src)} | {src.get('signals', 0)} |")
    gh = rep.get("github")
    if gh:
        out += ["", f"GitHub 호출 {gh['calls']}/{gh['calls_max']} (상한 {gh['time_s']}초)"
                + (f" · 상한으로 못 읽음 {len(gh['skipped'])}" if gh["skipped"] else "")]
        un = rep["sources"]["github"].get("unanswered") or []
        if un:
            out.append(f"GitHub 이 답하지 않은 칸 {len(un)}개 (PR {len({u['pr'] for u in un})}개) — 없음")
    out += ["", "## 종류별", "", "| 종류 | 미처리 | 처리 | 합 |", "|---|---:|---:|---:|"]
    tot = [0, 0]
    for kind in sorted(rep["counts"]):
        c = rep["counts"][kind]
        tot[0] += c["open"]
        tot[1] += c["processed"]
        out.append(f"| {kind} | {c['open']} | {c['processed']} | {c['open'] + c['processed']} |")
    out.append(f"| **합** | **{tot[0]}** | **{tot[1]}** | **{tot[0] + tot[1]}** |")
    out += ["", "## 출처 × 종류", "", "| 출처 | 종류 | 미처리 | 처리 |", "|---|---|---:|---:|"]
    for src in source_names(rep):
        for kind, c in sorted((rep["counts_by_source"].get(src) or {}).items()):
            out.append(f"| {src} | {kind} | {c['open']} | {c['processed']} |")
    if rep["gate_rules"]:
        out += ["", "## gate 발화 (미처리, 규칙 × 동작)", "", "| 규칙 | 동작 | 수 |", "|---|---|---:|"]
        for rule in sorted(rep["gate_rules"]):
            for action, n in sorted(rep["gate_rules"][rule].items()):
                out.append(f"| `{rule}` | {action} | {n} |")
    return "\n".join(out) + "\n"


def to_text(rep):
    lines = [f"evolve signals {rep['repo']}" + (f" since {rep['since']}" if rep["since"] else "")
             + f": open {rep['open']} · processed {rep['processed_total']}"]
    for kind in sorted(rep["counts"]):
        c = rep["counts"][kind]
        lines.append(f"  {kind}: open {c['open']} · processed {c['processed']}")
    lines.append("  sources: " + " · ".join(
        f"{n} {rep['sources'][n]['status']}" + (f" ({rep['sources'][n]['why']})" if rep["sources"][n].get("why")
                                                else "") for n in source_names(rep)))
    return "\n".join(lines) + "\n"


def _inside(path, root):
    p, r = os.path.realpath(path), os.path.realpath(root)
    return p == r or p.startswith(r.rstrip(os.sep) + os.sep)


def _write(path, text):
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        f.write(text)


def add_parsers(sub, repo_type, parser_class):
    """engine.py evolve signals (cli registers; the parsing stays here with the command)."""
    ev = sub.add_parser("evolve", help="1.2.0 E: evolve's engine tools (read only)").add_subparsers(
        dest="action", required=True, parser_class=parser_class)
    x = ev.add_parser("signals", allow_abbrev=False,
                      help="1.2.0 E1: every evolve signal of a repository with its id and evidence links — memory, "
                           "gate firings, the engine ledger and records, the engine PRs on GitHub (read only)")
    x.add_argument("--repo", required=True, type=repo_type, help="owner/name")
    x.add_argument("--repo-dir", required=True, metavar="DIR", help="the repository's main checkout (read only)")
    x.add_argument("--since", metavar="YYYY-MM-DD", help="signals on or after this day (default: all)")
    x.add_argument("--no-github", action="store_true", help="read nothing from GitHub")
    x.add_argument("--records", metavar="DIR", help="the records folder (default: <engine home>/records)")
    x.add_argument("--json", metavar="OUT", help="write the JSON report here (`-` = standard output)")
    x.add_argument("--md", metavar="OUT", help="write the markdown counts here")
    c = ev.add_parser("check-proposal", allow_abbrev=False,
                      help="1.2.0 E3: check evolve proposals (schemas/evolve-proposal) — the form, a run-step's script "
                           "in the proposal, prose's reasons, a delete's basis, nothing weakens a test, gate or check; "
                           "a table, exit 0 / 1 rejected (read only)")
    c.add_argument("file", metavar="F", help="a proposal JSON object, or a list of them")
    c.add_argument("--signals", metavar="FILE", help="an `evolve signals --json` output: every non-rule evidence id "
                                                     "must be in it")
    c.add_argument("--rules", metavar="FILE", help="an `evolve rules --json` output: every rule id must be in it, at "
                                                   "the target's file:line")
    c.add_argument("--repo-dir", metavar="DIR", help="1.4.0 P12: the repository's checkout (read only) — an `override` "
                                                     "proposal is checked on its contract overrides and settings at "
                                                     "--rev")
    c.add_argument("--rev", metavar="REV", help="the commit --repo-dir is read at (default: origin/HEAD, origin/main, "
                                                "origin/master, main, master, HEAD — the first that resolves)")
    c.add_argument("--goals", metavar="FILE", help="1.4.0 G1: an `engine.py goals show --json` output — an issue "
                                                   "proposal's goal ids in it, every non-goal compared (needed by an "
                                                   "issue proposal)")
    c.add_argument("--all-sections", action="store_true",
                   help="1.5.0 sw2: check the Applies line of every ⑥ facts section the proposal's files leave, not "
                        "only of new sections, whatever features.knowledge-triggers says (an Applies PR over the "
                        "sections a person wrote; with --repo-dir the files are read at --rev)")
    return ev


def run_cli(args, environ, out, make_gh=None):
    """engine.py evolve signals: exit 0, or SignalsError (cli: refused, exit 4)."""
    repo_dir = os.path.abspath(os.path.expanduser(args.repo_dir))
    records = os.path.abspath(os.path.expanduser(args.records)) if args.records else None
    home = pathsmod.engine_home(environ)
    forbidden = (repo_dir, records or os.path.join(home, "records"))
    for p in (args.json, args.md):
        if p and p != "-":
            for root in forbidden:
                if _inside(p, root):
                    raise SignalsError(f"{p} is inside {root} (this command only reads there)")
    rep = collect(args.repo, repo_dir, environ, since=args.since, use_github=not args.no_github, make_gh=make_gh,
                  records=records)
    review_kinds(rep, environ)
    text = json.dumps(rep, ensure_ascii=False, indent=1) + "\n"
    if args.json == "-":
        out.write(text)
    elif args.json:
        _write(args.json, text)
    if args.md:
        _write(args.md, to_markdown(rep))
    if args.json != "-":
        out.write(to_text(rep))
    return 0


def review_kinds(rep, environ, now=None):
    """1.3.0 L8 (C3): with the machine's local model and the repository's features.local-llm on, each open
    review-item signal gets `llm_kind` — {status ok, kind, quote} (the local model's checked kind of the person's
    item, a clue as evolverules' `clue`: evolve's Claude still decides), {status fallback, code} or {status requested}
    (asked for; the worker answers it later — this command never waits). Off: no field (the output as before)."""
    from . import incidents, llmtasks, llmwork           # the local model's work: loaded only for this
    try:
        home = pathsmod.engine_home(environ)
    except ValueError:
        return
    if llmwork.machine(home, environ)[0] is None:
        return
    now = time.time() if now is None else now
    items = [s for s in rep["signals"] if s["kind"] == "review-item"]
    if not items:
        return
    on = llmwork.repo_switches(home, environ, now).get(rep["repo"], False)
    inputs = [{"repo": rep["repo"], "issue": s.get("issue"), "input": llmtasks.review_item_input(
        s.get("path"), llmtasks.mask_paths(incidents.redact_text(s.get("body") or "", environ)[0],
                                           ((home, "$GLD"), ((environ or {}).get("HOME"), "~"))))} for s in items]
    got = llmwork.hints(home, environ, "review-item-kind", inputs, lambda repo: on, now)
    for s, h in zip(items, got or ()):
        if h is None:
            continue
        if h["status"] == "ok":
            s["llm_kind"] = {"status": "ok", "kind": h["output"].get("kind"), "quote": h["output"].get("quote")}
        else:
            s["llm_kind"] = h


# --- proposals (1.2.0 E3) ----------------------------------------------------------------------------------------

PROPOSAL_SCHEMA = "evolve-proposal"
CHECK_RUNGS = ("lint", "test", "run-step")            # the rungs above prose (data/evolve/ladder.json `order`)
PROSE_TARGET_KINDS = ("prose", "shrink", "delete")    # their targets are prose rule files
EXIT_REJECTED = 1
PROBLEM_CODES = ("format", "script", "procedure", "message", "test-file", "not-prose-file", "delete-basis", "weakens",
                 "unknown-evidence", "unknown-rule", "target-not-rule", "duplicate-id", "inexact", "scope",
                 "human-authored", "override", "contracts-off", "repo-unknown",           # 1.4.0 P12: these three
                 "goal-evidence", "unknown-goal", "nongoal", "goals-file", "issue-cap",    # 1.4.0 G1 GP4
                 "method-off", "method-evidence", "one-change",                           # 1.4.0 merge 2 H1-10
                 "fact-applies")                                                           # 1.4.1 know ①
PROPOSAL_MAX_BYTES = 4 * 1024 * 1024
# A test, a gate or a check of a repository (globs.py dialect, case folded): evolve never deletes one, never takes
# lines out of one, never weakens one (evolve INV2).
TEST_PATHS = ("**/test/**", "**/tests/**", "**/integration_test/**", "**/__tests__/**", "**/*_test.*",
              "**/test_*.py", "**/*.test.*", "**/*.spec.*")
LINT_CONFIG_PATHS = ("**/analysis_options.yaml", "**/.eslintrc*", "**/eslint.config.*", "**/ruff.toml", "**/.flake8")
CHECK_PATHS = TEST_PATHS + LINT_CONFIG_PATHS + (
    ".claude/guild/gates/**", ".claude/guild/config.json", ".claude/guild/procedures/**", "lefthook.yml",
    "lefthook.yaml", ".pre-commit-config.yaml", ".husky/**", ".githooks/**", ".github/workflows/**")
# What makes a check weaker, in a file's added text or a command (1.4.0 P1: the table is defaults' — the contract
# overrides' text check reads it too).
WEAKENING = defaults.WEAKENING_PATTERNS
LINT_WEAKENING = (                                    # in a linter's settings file only
    (r"(?m)^\s*[A-Za-z_][\w-]*\s*:\s*(?:false|ignore|info|off|0)\s*$", "a lint rule turned off or lowered"),
    (r"(?m)^\s*exclude\s*:", "files taken out of the linter (exclude)"),
)
PROCEDURE_FILES = ".claude/guild/procedures/*"
# 1.2.0 E5c: what `engine.py evolve apply` may write in the run's worktree (an unattended `claude -p` session cannot
# Edit `.claude/`, word_app evolve #33). Of the control files (defaults.CONTROL_FILE_GLOBS) only the ones evolve grows:
# role files, knowledge, the engine's roles, gate rules, its tools, settings and procedures (a run-step), the ledger,
# the contribute candidates, CLAUDE.md / AGENTS.md. Never the repository's machinery or a secret.
APPLY_CONTROL = (".claude/agents/**", ".claude/guild/knowledge/**", ".claude/guild/roles/**",
                 ".claude/guild/gates/rules/**", ".claude/guild/tools/**", ".claude/guild/config.json",
                 PROCEDURE_FILES, ".claude/guild/evolution-log.md", ".claude/guild/evolution-log.archive.md",
                 ".claude/guild/overlay/contribute-candidates.md", "CLAUDE.md", "**/CLAUDE.md", "AGENTS.md",
                 "**/AGENTS.md", ".claude/guild/contracts/**")          # 1.4.0 P13: an `override` proposal's files
APPLY_DENIED = (".git", ".git/**", "**/.git/**", ".github/**", ".husky/**", ".githooks/**", "lefthook.yml",
                "lefthook.yaml", ".pre-commit-config.yaml", "**/CLAUDE.local.md") + defaults.REPO_SECRET_DEFAULTS
RULE_ID_RE = re.compile(r"rule:[0-9a-f]+(?:#[0-9]+)?")
# 1.2.0 E5c: `#1094로` names #1094 — a Korean particle after the number does not hide it (evolverules.ISSUE_RE).
ISSUE_REF_RE = re.compile(r"#[0-9]+(?![0-9A-Za-z_])|/(?:issues|pull)/[0-9]+")
# 1.2.0 EV1: the human's own document — every rule of it is the human's (evolverules.CHARTER, the same name).
CHARTER = "charter.md"
BULLET_MARK_RE = re.compile(r"^\s*(?:[-*+]|\d+[.)])\s+")
HUMAN_LINE_MIN = 8                  # a removed line this long or longer is compared with a human rule's start
# 1.2.0 E4: evidence of evolve's own scans (git history, closed PRs, CI, readiness report / docs/specs) — not in an
# `evolve signals` output, so --signals does not look them up.
SCAN_EVIDENCE_PREFIXES = ("git:", "pr:", "ci:", "doc:")
# 1.4.0 G1 GP4: a goal of `engine.py goals show` (looked up with --goals), an existing issue, a web page of the goal
# phase — none of them in an `evolve signals` output.
GOAL_PREFIX, ISSUE_PREFIX, WEB_PREFIX = "goal:", "issue:", "web:"
GOAL_EVIDENCE_PREFIXES = (GOAL_PREFIX, ISSUE_PREFIX, WEB_PREFIX)
ISSUE_KIND = "issue"
NOT_APPLIED_KINDS = ("engine", ISSUE_KIND)     # nothing of them is written into the repository (evolve apply skips them)


def writes_overrides(p):
    """1.4.0 merge 2 H1-10: whether proposal `p` changes the repository's contract overrides — an `override`, or a
    `method` that is not p1-unsupported (its change is a P1 override entry)."""
    return p.get("kind") == "override" or (p.get("kind") == METHOD_KIND and not p.get("unsupported"))


def is_applied(p):
    """Whether evolve apply writes proposal `p` into the repository: not a NOT_APPLIED_KINDS kind and not a
    p1-unsupported `method` (1.4.0 merge 2 H1-10: a proposal for a person, nothing written)."""
    return p.get("kind") not in NOT_APPLIED_KINDS and not (p.get("kind") == METHOD_KIND and p.get("unsupported"))
ISSUES_PER_RUN, ISSUES_PER_RUN_DRAFT = 3, 1    # design §2.4 Phase 3b: at most 3 issue proposals, 1 on a draft document
GOAL_KINDS = ("goal", "metric")                # the items an issue proposal may serve


class ProposalError(SignalsError):
    """The proposal file cannot be checked (missing, not JSON, not a proposal or a list of them; a bad --signals /
    --rules file)."""


def format_errors(p):
    """The schema's errors of one proposal, readable: the shape, then the branch of its own kind (`as-<kind>`) — the
    whole schema's oneOf only says "matches none"."""
    sch = schema.load_schema(PROPOSAL_SCHEMA)
    shape = {k: v for k, v in sch.items() if k != "oneOf"}
    errs = schema.errors(p, shape)
    kind = p.get("kind") if isinstance(p, dict) else None
    if isinstance(kind, str) and kind in sch["properties"]["kind"]["enum"]:
        errs += schema.errors(p, {"$defs": sch["$defs"], "$ref": f"#/$defs/as-{kind}"})
    return list(dict.fromkeys(errs))


def _at(target):
    path, _, lines = target["at"].rpartition(":")
    lo, _, hi = lines.partition("-")
    return path, int(lo), int(hi or lo)


def _check_file(path):
    return globs.match_any(CHECK_PATHS, path, fold=True)


def _weakening(text, path=None):
    rows = WEAKENING + (LINT_WEAKENING if path and globs.match_any(LINT_CONFIG_PATHS, path, fold=True) else ())
    return [what for rx, what in rows if re.search(rx, text or "")]


CHECK_FILES_FIELD, EDITS_FIELD = "check.files", "edits"


def apply_scope(path):
    """1.2.0 E5c: why `engine.py evolve apply` may not write `path`, or None."""
    hit = globs.match_any(APPLY_DENIED, path, fold=True)
    if hit:
        return f"저장소의 장치·비밀 경로({hit})"
    control = [g for g in defaults.CONTROL_FILE_GLOBS if "{issue}" not in g]
    if globs.match_any(control, path, fold=True) and not globs.match_any(APPLY_CONTROL, path, fold=True):
        return "evolve 가 바꾸지 않는 제어 파일"
    return None


def file_entries(p):
    """[(where, file entry)] of a proposal: its check's files, its edits (1.2.0 E5c)."""
    chk = p.get("check") if isinstance(p.get("check"), dict) else {}
    return ([(CHECK_FILES_FIELD, f) for f in chk.get("files") or () if isinstance(f, dict)]
            + [(EDITS_FIELD, f) for f in p.get("edits") or () if isinstance(f, dict)])


def edit_text(f):
    """(added text, removed lines) of one file entry — its `content` / `removes` words and, 1.2.0 E5c, its exact
    `replace` / `append`: an `old` line its `new` does not keep is a line taken out."""
    added = [f.get("content") or ""] + [r["new"] for r in f.get("replace") or ()] + [f.get("append") or ""]
    removed = list(f.get("removes") or ())
    for r in f.get("replace") or ():
        keep = {l.strip() for l in r["new"].splitlines()}
        removed += [l for l in r["old"].splitlines() if l.strip() and l.strip() not in keep]
    return "\n".join(a for a in added if a), removed


def _apply_problems(p):
    """1.2.0 E5c: what `engine.py evolve apply` could not write exactly, or may not write."""
    out, kind = [], p["kind"]
    for where, f in file_entries(p):
        why = apply_scope(f["path"])
        if why:
            out.append(("scope", f"{where} {f['path']}: {why} — evolve apply 가 쓰지 않는다"))
        if f["action"] == "edit" and not (f.get("replace") or f.get("append")):
            out.append(("inexact", f"{where} {f['path']}: edit 에 replace(old/new)·append 가 없음 — 정확한 치환을 담는다"))
        if f["action"] != "edit" and (f.get("replace") or f.get("append")):
            out.append(("inexact", f"{where} {f['path']}: replace·append 는 edit 에만"))
    if kind in PROSE_TARGET_KINDS:
        files = {_at(t)[0] for t in p.get("targets", [])}
        edited = {f["path"] for f in p.get("edits") or ()}
        out += [("inexact", f"targets 의 {path} 에 edits 가 없음 — 그 파일의 정확한 치환을 담는다")
                for path in sorted(files - edited)]
        out += [("inexact", f"edits 의 {path} 는 targets 의 파일이 아님") for path in sorted(edited - files)]
    if kind == "run-step" or (p.get("check") or {}).get("rung") == "run-step":
        chk = p["check"]
        edited = {f["path"] for f in chk["files"] if f["action"] != "delete"}
        for path in [defaults.ENGINE_SETTINGS] + [l["file"] for l in chk.get("procedures") or ()]:
            if path not in edited:
                out.append(("inexact", f"실행 단계의 {path} 변경이 check.files 에 없음 — commands·절차 줄도 정확한 "
                                       "치환으로 담는다"))
    return list(dict.fromkeys(out))


def _check_problems(kind, chk):
    out = []
    rung = kind if kind in CHECK_RUNGS else chk["rung"]
    files = [f for f in chk["files"] if f["action"] != "delete"]
    for f in chk["files"]:
        hit = _check_file(f["path"])
        if hit and f["action"] == "delete":
            out.append(("weakens", f"{f['path']}: 검사 파일({hit})을 지움"))
        added, removed = edit_text(f)
        if hit and removed:
            out.append(("weakens", f"{f['path']}: 검사 파일({hit})에서 줄을 뺌 ({len(removed)}줄)"))
        out += [("weakens", f"{f['path']}: {what}") for what in _weakening(added, f["path"])]
    out += [("weakens", f"check.command: {what}") for what in _weakening(chk["command"])]
    instead = chk["message"]["instead"].strip()
    if rung == "run-step":
        scripts = [f for f in files if (f.get("content") or "").strip() and f["path"] in chk["command"]]
        if not scripts:
            out.append(("script", "check.command 이 실행하는 스크립트가 제안 안에 없음 — check.files 에 그 경로와 "
                                  "본문(content)을 넣는다"))
        elif not any(instead in f["content"] for f in scripts):
            out.append(("message", "스크립트 본문에 message.instead 문장이 없음 — 실패할 때 대신 쓸 것을 출력해야 함"))
        bad = [l["id"] for l in chk["procedures"] if l["run"] != chk["name"]]
        if bad:
            out.append(("procedure", f"절차 줄 {', '.join(bad)} 의 run 이 check.name `{chk['name']}` 이 아님"))
        out += [("procedure", f"절차 줄 {l['id']}: {l['file']} 은 절차 템플릿({PROCEDURE_FILES})이 아님")
                for l in chk["procedures"] if not globs.match(PROCEDURE_FILES, l["file"], fold=True)]
    elif rung == "test":
        tests = [f for f in files if globs.match_any(TEST_PATHS, f["path"], fold=True)]
        if not tests:
            out.append(("test-file", "check.files 에 테스트 파일이 없음"))
        written = [f for f in tests if (f.get("content") or "").strip()]
        if written and not any(instead in f["content"] for f in written):
            out.append(("message", "테스트 본문에 message.instead 문장이 없음 — 실패 메시지가 대신 쓸 것을 말해야 함"))
    return out


def _charter(path):
    return os.path.basename(path).lower() == CHARTER


def _human_problems(p, rules):
    """1.2.0 EV1 (word_app evolve #33): what of a proposal touches a rule a human wrote — a target at the charter or at
    an `authored: human` rule of `--rules`, an edit taking out (or rewording) a line of the charter or the first line
    of a human rule, a file holding one deleted. Never a human's line, whatever the kind."""
    out = []
    human = [r for r in (rules or {}).values() if r.get("authored") == "human"]
    for t in p.get("targets", []):
        path, lo, hi = _at(t)
        hit = next((r for r in human if r.get("file") == path
                    and lo <= (r.get("end_line") or r.get("line", 0)) and hi >= r.get("line", 0)), None)
        if _charter(path) or hit:
            out.append(("human-authored", f"{t['at']}: 사람이 쓴 규칙" + (f"({hit['id']})" if hit else "(charter)")
                        + " — evolve 는 고치지 않는다"))
    for where, f in file_entries(p):
        path, mine = f["path"], [r for r in human if r.get("file") == f["path"]]
        if f["action"] == "delete" and (_charter(path) or mine):
            out.append(("human-authored", f"{where} {path}: 사람이 쓴 규칙이 있는 파일을 지움"))
            continue
        for line in edit_text(f)[1]:
            text = " ".join(BULLET_MARK_RE.sub("", line).split())
            if len(text) < HUMAN_LINE_MIN:
                continue
            hit = next((r for r in mine if _starts_alike(text, r.get("summary") or "")), None)
            if _charter(path) or hit:
                out.append(("human-authored", f"{where} {path}: 사람이 쓴 줄을 빼거나 바꿈"
                                              + (f"({hit['id']})" if hit else "(charter)") + f" — {text[:80]!r}"))
                break
    return list(dict.fromkeys(out))


def _starts_alike(text, summary):
    """A removed line (no bullet mark, single spaces) is the start of a rule whose summary this is, or the other way
    round (the summary is cut at evolverules.SUMMARY_MAX with `…`)."""
    s = summary[:-1] if summary.endswith("…") else summary
    k = min(len(text), len(s))
    return k >= HUMAN_LINE_MIN and text[:k] == s[:k]


OVERRIDE_REMOVABLE = (overridesmod.REDUNDANT, overridesmod.UNKNOWN_TARGET)
"""1.4.0 P12 (P-9): the verdicts of an existing override entry a proposal may take out without a delete_reason —
the plugin is as strict already, or has no such target; any other is evolve INV2's weakening."""


def override_manifest(p, base_read):
    """1.4.0 P12: (read_blob of the repository's contracts with `override` proposal `p` applied — the base's
    overrides.json without its `remove` ids, with its `entries` added, `texts` beside the base's —, the base's
    parsed manifest or None)."""
    base = overridesmod.parse(base_read)
    ov = p["override"]
    gone = set(ov.get("remove") or ())
    entries = [e for e in (base or {}).get("entries") or () if e.get("id") not in gone] + list(ov.get("entries") or ())
    text = json.dumps({"format": overridesmod.FORMAT, "entries": entries}, ensure_ascii=False, indent=1) + "\n"
    texts = {f"{overridesmod.CONTRACTS_DIR}/{k}": v for k, v in (ov.get("texts") or {}).items()}

    def read(rel):
        if rel == overridesmod.MANIFEST_PATH:
            return text
        return texts[rel] if rel in texts else base_read(rel)
    return read, base


def _override_problems(p, repo):
    """1.4.0 P12: what the engine's start would refuse in the repository's contract overrides with `p` applied
    (overrides.evaluate, §3.2), and what evolve may not do to them: an added entry that is not `current` or not
    `by: evolve #n`, a text no added entry names, a removal of an entry that is not there, a human's, or one still in
    force without a delete_reason (INV2). `repo`: None (not read — the proposal cannot be checked) or {"switch",
    "read"} of the base (overrides.git_reader)."""
    if repo is None:
        return [("repo-unknown", "override 제안은 --repo-dir 로 저장소 base 의 계약서 덮어쓰기를 읽어야 검사된다")]
    out = []
    if not repo["switch"]:
        out.append(("contracts-off", f"저장소 base 설정의 features.{overridesmod.SWITCH} 가 꺼져 있음 — 엔진이 읽지 "
                                     "않는 덮어쓰기는 제안하지 않는다"))
    ov = p["override"]
    read, base = override_manifest(p, repo["read"])
    have = {e.get("id"): e for e in (base or {}).get("entries") or ()}
    for rid in ov.get("remove") or ():
        if rid not in have:
            out.append(("override", f"remove {rid}: 저장소의 overrides.json 에 없는 항목"))
    rep = overridesmod.evaluate(overridesmod.parse(read))
    verdict = {r["id"]: r for r in rep["rows"]}
    base_rep = overridesmod.evaluate(base) if base is not None else None
    base_verdict = {r["id"]: r["verdict"] for r in (base_rep or {}).get("rows") or ()}
    for rid in ov.get("remove") or ():
        e = have.get(rid)
        if e is None:
            continue
        if e.get("by") == "human":
            out.append(("human-authored", f"remove {rid}: 사람이 쓴 덮어쓰기 — evolve 는 빼지 않는다"))
        elif base_verdict.get(rid) not in OVERRIDE_REMOVABLE and not p.get("delete_reason"):
            out.append(("weakens", f"remove {rid}: 아직 적용되는 덮어쓰기({base_verdict.get(rid)})를 근거(delete_reason) "
                                   "없이 뺌 — redundant·unknown-target 만 그냥 뺀다"))
    out += [("override", x) for x in rep["problems"]]
    named = set()
    for e in ov.get("entries") or ():
        eid = e.get("id") if isinstance(e, dict) else None
        if isinstance(e, dict) and "text" in e:
            named.add(e["text"])
        row = verdict.get(eid)
        if row is None:
            continue
        out += [("override", x) for x in row["problems"]]
        if row["verdict"] not in (overridesmod.CURRENT, overridesmod.INVALID):
            out.append(("override", f"{eid}: 새 항목이 {row['verdict']} — 오늘 플러그인의 대상에 대해 쓴다 "
                                    f"(against.sha256 = overrides.plugin_sha)"))
        if not str(e.get("by") or "").startswith("evolve #"):
            out.append(("override", f"{eid}: by 는 `evolve #<n>` (evolve 가 쓰는 항목)"))
    out += [("override", f"texts {t}: 더하는 항목이 이름 대지 않는 글") for t in sorted(set(ov.get("texts") or ()) - named)]
    if (ov.get("pretest") or {}).get("verdict") == PRETEST_WORSE:            # design §8: "나빠짐" is not proposed
        out.append(("override", f"사전 시험 {ov['pretest'].get('run')}: 나빠짐 — PR 에 올리지 않는다"))
    return list(dict.fromkeys(out))


PRETEST_WORSE = "worse"


def override_files(p, read):
    """1.4.0 P13: {repository path: text, or None = the file goes} that `override` proposal `p` writes on the
    repository's files as `read` (rel → text or None) gives them now: overrides.json with the removed ids out and the
    added entries in (override_manifest), each added text, the text of a removed entry no entry left names."""
    new_read, base = override_manifest(p, read)
    out = {overridesmod.MANIFEST_PATH: new_read(overridesmod.MANIFEST_PATH)}
    for rel, text in (p["override"].get("texts") or {}).items():
        out[f"{overridesmod.CONTRACTS_DIR}/{rel}"] = text
    gone = set(p["override"].get("remove") or ())
    left = {e.get("text") for e in json.loads(out[overridesmod.MANIFEST_PATH])["entries"] if e.get("text")}
    for e in (base or {}).get("entries") or ():
        if e.get("id") in gone and e.get("text") and e["text"] not in left:
            out[f"{overridesmod.CONTRACTS_DIR}/{e['text']}"] = None
    return out


def override_paths(p, read=None):
    """The repository paths an `override` proposal may change: overrides.json, its texts, and (with `read`) the texts
    of the entries it removes."""
    ov = p.get("override") if isinstance(p.get("override"), dict) else {}
    out = {overridesmod.MANIFEST_PATH}
    out.update(f"{overridesmod.CONTRACTS_DIR}/{k}" for k in ov.get("texts") or () if isinstance(k, str))
    if read is not None and ov.get("remove"):
        base = overridesmod.parse(read) or {}
        out.update(f"{overridesmod.CONTRACTS_DIR}/{e['text']}" for e in base.get("entries") or ()
                   if e.get("id") in ov["remove"] and e.get("text"))
    return out


def override_diff_problems(props, base_read, new_read):
    """1.4.0 P13 (evolve commit — the real diff, not the proposal's word; P-9): [(code, text)] of the repository's
    overrides.json from the base to the worktree — an entry of the base gone that is not redundant / unknown-target
    and no override proposal with a delete_reason removes, a human's gone, an entry of the base changed in place (a
    removal and an addition are two ids), and a file the engine's start would refuse (`override`)."""
    base, new = overridesmod.parse(base_read), overridesmod.parse(new_read)
    if base is None and new is None:
        return []
    out = []
    old = {e.get("id"): e for e in (base or {}).get("entries") or ()}
    now = {e.get("id"): e for e in (new or {}).get("entries") or ()}
    verdicts = {r["id"]: r["verdict"] for r in (overridesmod.evaluate(base) or {}).get("rows") or ()} if base else {}
    based = {i for p in props if p.get("kind") == "override" and p.get("delete_reason")
             for i in (p.get("override") or {}).get("remove") or ()}
    for eid, e in old.items():
        if eid not in now:
            if e.get("by") == "human":
                out.append(("weakens", f"{overridesmod.MANIFEST_PATH} {eid}: 사람이 쓴 덮어쓰기를 뺌"))
            elif verdicts.get(eid) not in OVERRIDE_REMOVABLE and eid not in based:
                out.append(("weakens", f"{overridesmod.MANIFEST_PATH} {eid}: 아직 적용되는 덮어쓰기({verdicts.get(eid)})를 "
                                       "근거 없이 뺌"))
        elif overridesmod._canon(e) != overridesmod._canon(now[eid]):
            out.append(("weakens", f"{overridesmod.MANIFEST_PATH} {eid}: 있는 덮어쓰기를 그 자리에서 바꿈 — 빼고 새 id 로"))
    if new is not None:
        rep = overridesmod.evaluate(new)
        if rep["invalid"]:
            out += [("override", f"{overridesmod.MANIFEST_PATH}: {x}") for x in overridesmod.problems_of(rep)[:10]]
    return out


def _method_problems(p, repo):
    """1.4.0 merge 2 H1-10 (§3.3 ③, decision H-12): what check-proposal refuses of a `method` proposal — an override
    one without a base read (repo-unknown; a p1-unsupported one writes nothing and is checked without it — `evolve
    issues --kind method` reads its switch on the default branch), features.evolve-method off at the base (method-off), no method / health signal id among its
    evidence (method-evidence), a p1-unsupported drop without a drop-candidate signal (method-evidence), an override of
    more than one entry or one that removes (one-change: one proposal, one change — a method change only adds or
    tightens), and the override's own problems (_override_problems). Engine-level statistics never reach here: the
    method-stats source gives no signal for them (§3.4)."""
    un = p.get("unsupported")
    if repo is None and not un:            # an unsupported one writes nothing: its switch is the issue row's too
        return [("repo-unknown", "method 제안은 --repo-dir 로 저장소 base 의 설정·계약서 덮어쓰기를 읽어야 검사된다")]
    out = []
    if repo is not None and not repo.get("method"):
        out.append(("method-off", f"저장소 base 설정의 features.{METHOD_SWITCH} 가 꺼져 있음 (repo-contracts 도 필요)"))
    ev = p["evidence"]
    if not any(e.startswith(METHOD_EVIDENCE_PREFIXES) for e in ev):
        out.append(("method-evidence", "method 제안의 근거에 method: · health: · health-rejected: 신호 id 가 없음"))
    if un:
        if un.get("change") == "drop-step" and not any(e.startswith("method:") and e.endswith(":drop-candidate")
                                                       for e in ev):
            out.append(("method-evidence", "단계 빼기는 method:<template>:<step>:drop-candidate 신호(stagesim 결과)가 "
                                           "근거로 있어야 한다"))
        return out
    ov = p["override"]
    if ov.get("remove"):
        out.append(("one-change", "method 제안은 덮어쓰기를 빼지 않는다 — 더하거나 조이기만 (빼기는 p1-unsupported)"))
    if len(ov.get("entries") or ()) != 1:
        out.append(("one-change", f"method 제안 하나에 덮어쓰기 항목 하나 (지금 {len(ov.get('entries') or ())}개)"))
    return out + _override_problems(p, repo)


KNOWLEDGE_TRIGGERS_SWITCH = "knowledge-triggers"     # 1.4.1 know ①: policy.knowledge.TRIGGERS_SWITCH
FACTS_PREFIX = defaults.KNOWLEDGE_DIR + "/facts/"


def _new_sections(added, old_text):
    """[(heading, body)] of the `## ` sections `added` brings that `old_text` (the lines it replaces) did not hold."""
    out, cur, buf = [], None, []
    had = {l.strip() for l in old_text.splitlines() if l.startswith("## ")}
    for line in added.split("\n") + ["## "]:
        if line.startswith("## "):
            if cur is not None and cur not in had:
                out.append((cur[3:].strip(), "\n".join(buf)))
            cur, buf = line.strip(), []
        elif cur is not None:
            buf.append(line)
    return out


def _after_edit(f, repo):
    """1.5.0 sw2: the text a facts file entry leaves — its content (create), else the file at --repo-dir's --rev with its
    exact replaces and append applied; the entry's own text when the file cannot be read or a replace does not hold."""
    if f.get("action") != "edit":
        return f.get("content") or edit_text(f)[0]
    base = repo["read"](f.get("path")) if repo and repo.get("read") else None
    if not isinstance(base, str):
        return edit_text(f)[0]
    for r in f.get("replace") or ():
        if base.count(r.get("old") or "\0") != 1:
            return edit_text(f)[0]
        base = base.replace(r["old"], r["new"], 1)
    return base + (f.get("append") or "")


def _fact_problems(p, repo, all_sections=False):
    """1.4.1 know ① (v141/know-design.md §1): with features.knowledge-triggers on at the repository's base (check
    --repo-dir), every new `## ` section a proposal adds to a ⑥ `facts/*.md` carries one well-formed Applies line
    (knowledge.parse_applies: when / before / after and a path, command or error trigger) — `fact-applies`. Off, or
    without --repo-dir: nothing checked (the table of before). 1.5.0 sw2 `all_sections` (check-proposal
    --all-sections — an Applies PR that adds lines to the sections a person wrote): whatever the switch, every section
    of the file as the entry leaves it (_after_edit) whose body has an Applies line is checked too (an old section
    without one is fine: Applies is optional there)."""
    if not all_sections and (not repo or not repo.get("triggers")):
        return []
    out = []
    for where, f in file_entries(p):
        path = f.get("path") or ""
        if not (path.startswith(FACTS_PREFIX) and path.endswith(".md")) or f.get("action") == "delete":
            continue
        old = "\n".join(r.get("old") or "" for r in f.get("replace") or ())
        new = _new_sections(edit_text(f)[0], old) if (repo or {}).get("triggers") else []
        for heading, body in new:
            out += [("fact-applies", f"{where} {path} ## {heading}: {x}") for x in knowledgemod.parse_applies(body)[1]]
        if all_sections:
            seen = {h for h, _ in new}
            for heading, body in _new_sections(_after_edit(f, repo), ""):
                if heading in seen or "**Applies**" not in body:
                    continue
                out += [("fact-applies", f"{where} {path} ## {heading}: {x}")
                        for x in knowledgemod.parse_applies(body)[1]]
    return out


def _goal_problems(p, goals):
    """1.4.0 G1 GP4: what of an `issue` proposal, or of a harness proposal resting on a goal, the goal rules refuse.
    `goals` = an `engine.py goals show --json` report, or None (not given). 1.4.0 merge 1: a `refactor` issue (H1's
    health) needs no goal, no --goals and no non-goal comparison — only a goal / non-goal id it does name is looked up —
    and its `path` is a repository path (no `..` part)."""
    out, kind, ev = [], p["kind"], p["evidence"]
    goal_ev = [e for e in ev if e.startswith(GOAL_PREFIX)]
    other = [e for e in ev if not e.startswith((GOAL_PREFIX, WEB_PREFIX))]
    if kind != ISSUE_KIND:
        if kind != "engine" and goal_ev and not other:
            out.append(("goal-evidence", "목표 id 만으로는 하네스를 바꾸지 않음 — 신호·규칙 근거가 하나 이상 필요"))
        return out
    health = p.get("work_kind") == defaults.HEALTH_WORK_KIND
    named = list(p.get("goals") or ())
    if health and ".." in str(p.get("path") or "").split("/"):
        out.append(("format", f"path {p.get('path')}: 저장소 안의 경로가 아님 (..)"))
    if not goal_ev and not health:
        out.append(("goal-evidence", "issue 제안의 evidence 에 goal: id 가 없음"))
    if not other:
        out.append(("goal-evidence", "issue 제안에 목표 말고 다른 근거(신호·doc:·issue:)가 없음 — web: 만으로는 안 됨"))
    if health and not named and not goal_ev and not p.get("nongoals_checked"):
        return out                                    # nothing of the goal document named: nothing to look up
    if goals is None:
        out.append(("goals-file", "issue 제안은 --goals (engine.py goals show --json) 로 검사한다"))
        return out
    if goals.get("empty"):
        out.append(("goals-file", "목표 문서 없음 — 목표 기반 issue 제안을 내지 않는다"))
        return out
    kinds = {it["id"]: it["kind"] for it in goals.get("items") or () if isinstance(it, dict)}
    for g in list(dict.fromkeys(named + goal_ev)):
        if g not in kinds:
            out.append(("unknown-goal", f"{g}: goals 파일에 없는 id"))
        elif g in named and kinds[g] not in GOAL_KINDS:
            out.append(("unknown-goal", f"{g}: 목표가 아님 ({kinds[g]})"))
    checked = list(p.get("nongoals_checked") or ())
    nongoals = [i for i, k in kinds.items() if k == "nongoal"]
    missing = [n for n in nongoals if n not in checked]
    if missing and not health:
        out.append(("nongoal", f"논스코프 {len(missing)}개를 대조하지 않음: {', '.join(missing)}"))
    out += [("nongoal", f"{n}: 논스코프 id 가 아님") for n in checked if kinds.get(n) != "nongoal"]
    return out


def proposal_problems(p, signal_ids=None, rules=None, repo=None, goals=None, all_sections=False):
    """[(code, text)] of one proposal — empty = it passes. `signal_ids` (a set) / `rules` ({id: rule}) are the
    `evolve signals` / `evolve rules` outputs to look its ids up in (None = not looked up). The semantic rules run
    only on a proposal the schema accepts. 1.4.0 P12: `repo` ({"switch", "read"} of the repository's base — check
    --repo-dir) checks an `override` proposal (_override_problems); 1.4.0 G1: `goals` the `goals show --json` report."""
    errs = format_errors(p)
    if errs:
        return [("format", e) for e in errs]
    out, kind, targets = [], p["kind"], p.get("targets", [])
    if kind == "override":
        out += _override_problems(p, repo)
    if kind == METHOD_KIND:                                     # 1.4.0 merge 2 H1-10
        out += _method_problems(p, repo)
    for t in targets:
        path = _at(t)[0]
        hit = _check_file(path)
        if kind in ("shrink", "delete") and hit:
            out.append(("weakens", f"{t['at']}: {kind} 대상이 검사 파일({hit}) — 테스트·게이트·검사는 지우거나 줄이지 "
                                   "않는다"))
        elif kind in PROSE_TARGET_KINDS and (hit or not path.lower().endswith(".md")):
            out.append(("not-prose-file", f"{t['at']}: 산문 규칙 파일(.md)이 아님"))
    if p.get("check"):
        out += _check_problems(kind, p["check"])
    out += _apply_problems(p)
    out += _human_problems(p, rules)
    if kind == "shrink":
        out += [("weakens", f"shrink.green_command: {what}") for what in _weakening(p["shrink"]["green_command"])]
    if kind == "delete":
        dr, own = p["delete_reason"], {t["rule"] for t in targets}
        if dr["basis"] == "conflict" and not any(RULE_ID_RE.fullmatch(r.strip()) and r.strip() not in own
                                                 for r in dr["refs"]):
            out.append(("delete-basis", "conflict: refs 에 충돌하는 다른 규칙의 id(rule:…)가 없음"))
        if dr["basis"] == "single-evidence" and not any(ISSUE_REF_RE.search(r) for r in dr["refs"]):
            out.append(("delete-basis", "single-evidence: refs 에 그 한 건(#N, 이슈·PR 링크)이 없음"))
    out += _goal_problems(p, goals)
    out += _fact_problems(p, repo, all_sections)                # 1.4.1 know ①: off / no --repo-dir — nothing
    if signal_ids is not None:
        out += [("unknown-evidence", f"{e}: evolve signals 출력에 없는 id") for e in p["evidence"]
                if not e.startswith(("rule:",) + SCAN_EVIDENCE_PREFIXES + GOAL_EVIDENCE_PREFIXES)
                and e not in signal_ids]
    if rules is not None:
        out += [("unknown-evidence", f"{e}: evolve rules 출력에 없는 id") for e in p["evidence"]
                if e.startswith("rule:") and e not in rules]
        for t in targets:
            r = rules.get(t.get("rule")) if t.get("rule") else None
            if t.get("rule") and r is None:
                out.append(("unknown-rule", f"{t['at']}: {t['rule']} 은 evolve rules 출력에 없음"))
                continue
            if r is None:
                continue
            path, lo, hi = _at(t)
            end = r.get("end_line") or r["line"]
            if path != r["file"] or lo < r["line"] or hi > end:
                out.append(("target-not-rule", f"{t['at']}: {t['rule']} 은 {r['file']}:{r['line']}-{end}"))
            elif kind == "delete" and p["delete_reason"]["basis"] == "single-evidence" and r.get("issue_count") != 1:
                out.append(("delete-basis", f"{t['rule']}: evolve rules 의 인용 이슈 {r.get('issue_count')}건 — 근거 "
                                            "1건이 아님"))
    return out


def _load_json(path, what):
    try:
        with open(path, "rb") as f:
            data = f.read(PROPOSAL_MAX_BYTES + 1)
    except OSError as e:
        raise ProposalError(f"{what} {path}: {e.strerror or e}") from None
    if len(data) > PROPOSAL_MAX_BYTES:
        raise ProposalError(f"{what} {path}: larger than {PROPOSAL_MAX_BYTES} bytes")
    try:
        return json.loads(data.decode("utf-8"))
    except (UnicodeDecodeError, ValueError) as e:
        raise ProposalError(f"{what} {path}: not JSON ({str(e)[:200]})") from None


def _report_ids(rep, path, key, what):
    if not isinstance(rep, dict) or rep.get("format") != FORMAT or not isinstance(rep.get(key), list):
        raise ProposalError(f"{path}: not an `engine.py evolve {what} --json` output (format {FORMAT}, `{key}`)")
    return rep


def check_proposals(proposals, signal_ids=None, rules=None, repo=None, goals=None, all_sections=False):
    """[{id, kind, problems}] in file order; a repeated id is a problem of the later one. 1.4.0 G1: an `issue`
    proposal past ISSUES_PER_RUN (ISSUES_PER_RUN_DRAFT when the goals report's document is a draft) is refused — a
    goal one: a `refactor` issue (1.4.0 merge 1) is not counted, its guild:health row caps it."""
    rows, seen = [], set()
    cap = ISSUES_PER_RUN_DRAFT if (goals or {}).get("status") == "draft" else ISSUES_PER_RUN
    issues = 0
    for i, p in enumerate(proposals):
        pid = p.get("id") if isinstance(p, dict) and isinstance(p.get("id"), str) else f"#{i + 1}"
        problems = proposal_problems(p, signal_ids, rules, repo=repo, goals=goals, all_sections=all_sections)
        if isinstance(p, dict) and p.get("kind") == ISSUE_KIND and p.get("work_kind") != defaults.HEALTH_WORK_KIND:
            issues += 1                       # 1.4.0 merge 1: a refactor (H1) has its row's own run_max
            if issues > cap:
                problems.append(("issue-cap", f"issue 제안은 실행당 {cap}건까지"
                                              + (" (초안 목표 문서)" if cap == ISSUES_PER_RUN_DRAFT else "")))
        if pid in seen:
            problems.append(("duplicate-id", "같은 id 의 제안이 앞에 있음"))
        seen.add(pid)
        rows.append({"id": pid, "kind": p.get("kind") if isinstance(p, dict) else None, "problems": problems})
    return rows


def _cell(text):
    return " ".join(str(text).split()).replace("|", "\\|")


def proposals_table(path, rows, looked_up):
    bad = sum(1 for r in rows if r["problems"])
    out = [f"evolve check-proposal {path}: 제안 {len(rows)}개 — 통과 {len(rows) - bad} · 거부 {bad}", "",
           "| 제안 | 종류 | 판정 | 이유 |", "|---|---|---|---|"]
    for r in rows:
        why = " · ".join(f"`{c}` {_cell(t)}" for c, t in r["problems"]) or "—"
        out.append(f"| {_cell(r['id'])} | {_cell(r['kind'] or '?')} | {'거부' if r['problems'] else '통과'} | {why} |")
    out += ["", "근거 대조: " + " · ".join(looked_up)]
    return "\n".join(out) + "\n"


def read_goals(path):
    """1.4.0 G1: an `engine.py goals show --json` report, or ProposalError."""
    rep = _load_json(path, "--goals")
    if not isinstance(rep, dict) or rep.get("kind") != "goals" or rep.get("format") != FORMAT \
            or not isinstance(rep.get("items"), list):
        raise ProposalError(f"{path}: not an `engine.py goals show --json` output (format {FORMAT}, kind goals)")
    return rep


def run_check_cli(args, environ, out):
    """engine.py evolve check-proposal F: the table; exit 0 every proposal passes, EXIT_REJECTED (1) one is
    rejected, ProposalError (cli: refused, exit 4) the file cannot be checked. Reads only."""
    path = os.path.abspath(os.path.expanduser(args.file))
    got = _load_json(path, "proposal")
    proposals = got if isinstance(got, list) else [got]
    if not proposals or not all(isinstance(p, dict) for p in proposals):
        raise ProposalError(f"{path}: not a proposal object or a non-empty list of them")
    signal_ids = rules = None
    looked_up = ["신호 — 안 함 (--signals 없음)", "규칙 — 안 함 (--rules 없음)"]
    if args.signals:
        rep = _report_ids(_load_json(args.signals, "--signals"), args.signals, "signals", "signals")
        processed = rep.get("processed") if isinstance(rep.get("processed"), list) else []
        signal_ids = {s.get("id") for s in rep["signals"] + processed if isinstance(s, dict)}
        looked_up[0] = f"신호 — {args.signals} ({len(signal_ids)}개)"
    if args.rules:
        rep = _report_ids(_load_json(args.rules, "--rules"), args.rules, "rules", "rules")
        rules = {r["id"]: r for r in rep["rules"] if isinstance(r, dict) and isinstance(r.get("id"), str)}
        looked_up[1] = f"규칙 — {args.rules} ({len(rules)}개)"
    repo = None
    if getattr(args, "repo_dir", None):                          # 1.4.0 P12: an `override` proposal's repository
        try:
            rev, sha, read, _ls = overridesmod.git_reader(os.path.abspath(os.path.expanduser(args.repo_dir)),
                                                          args.rev, environ)
        except overridesmod.OverrideError as e:
            raise ProposalError(str(e)) from None
        try:
            cfg = json.loads(read(defaults.ENGINE_SETTINGS) or "{}")
        except ValueError:
            cfg = {}
        repo = {"switch": overridesmod.switch_on(cfg), "read": read,
                "method": featuresmod.enabled(cfg if isinstance(cfg, dict) else None, METHOD_SWITCH),
                "triggers": featuresmod.enabled(cfg if isinstance(cfg, dict) else None, KNOWLEDGE_TRIGGERS_SWITCH)}
        looked_up.append(f"계약서 덮어쓰기 — {args.repo_dir} {rev} {sha[:12]} (features.{overridesmod.SWITCH} "
                         f"{'on' if repo['switch'] else 'off'})")
    goals = None
    if getattr(args, "goals", None):
        goals = read_goals(args.goals)
        looked_up.append(f"목표 — {args.goals} ({len(goals.get('items') or [])}개"
                         + (", 초안" if goals.get("status") == "draft" else "") + ")")
    all_sections = bool(getattr(args, "all_sections", False))            # 1.5.0 sw2
    if all_sections:
        looked_up.append("⑥ facts 절 — 기존 절의 Applies 줄도 검사 (--all-sections)")
    rows = check_proposals(proposals, signal_ids, rules, repo=repo, goals=goals, all_sections=all_sections)
    out.write(proposals_table(args.file, rows, looked_up))
    return EXIT_REJECTED if any(r["problems"] for r in rows) else 0
