"""The triage meeting (1.2.0 TR2–TR4, readiness/v110/triage.md).

The engine already creates a follow-up Issue for an out-of-scope discovery (Q11). With `features.triage` on, each one
also carries `guild:triage` (TR1) and waits here: a meeting decides WHEN each is done — `this-sprint` · `next-sprint`
· `backlog` · `close` · `duplicate`. "In this PR" stays the done-gate leader's (§2.1).

  TR2  the meeting input (this part): the queue (open `guild:followup` + `guild:triage` Issues whose first body line
       is the engine's follow-up marker — QT4: no human Issue), mechanical duplicate clues (the open follow-ups, a
       search per candidate, pairs of candidates with the same file and kind or shared title words — clues, never a
       judgement), the sprint facts a caller gives (R1 / R2) and the next-sprint facts, and the decisions the engine
       allows (narrowing: `this-sprint` only between members of a running sprint with capacity left).
  TR3  the meeting: one opinion session per seat (product-owner, tech-lead, qa; security when a candidate is a
       security follow-up), then one leader decision, checked by the engine.
  TR4  applying the decisions to GitHub, the meeting record, the repository lock and `engine.py triage`.
  TR6  (1.5.7 M) the automatic meetings `auto` — R1 / R2 from the sprint supervisor, R3 from cli after a `dev` /
       `resume` outside a supervisor; 1.5.7 E `flow-item` from the flow supervisor after an item — behind
       `features.triage-auto` (off: sessions cost money).

Nothing here asks a human: an unclear case is the leader's `backlog`; a meeting that cannot be held leaves the queue
as it is for the next trigger.
"""

import json
import os
import re
import time

from . import defaults
from . import github

FORMAT = 1
DECISIONS = ("this-sprint", "next-sprint", "backlog", "close", "duplicate")
THIS_SPRINT, NEXT_SPRINT, BACKLOG, CLOSE, DUPLICATE = DECISIONS
PRIORITIES = ("P1", "P2", "P3")
SIZES = ("S", "M", "L")
TRIGGERS = ("member", "sprint-end", "run-end", "manual", "flow-item")
"""R1 between two sprint members · R2 the end of a sprint run · R3 the end of a `/gld dev|resume` outside a sprint ·
R4 `engine.py triage` (triage.md §2.3) · 1.5.7 E `flow-item`: the flow supervisor's boundary after an item (or the
flow's end after its last one) — R1's rule in a flow, which has no sprint to add a member to."""
MEMBER, SPRINT_END, RUN_END, MANUAL, FLOW_ITEM = TRIGGERS

# Why the engine took a decision out of the allowed list (the leader instruction shows these).
NARROW_NOT_BETWEEN_MEMBERS = "not between two members of a running sprint (R1)"
NARROW_CAPACITY_UNKNOWN = "the sprint capacity is unknown (harness.json sprint.capacity)"
NARROW_NO_CAPACITY = "no capacity left in the running sprint"
NARROW_NO_ADDED_TABLE = "this build cannot add a member to a running sprint yet"

_MARKER_RE = re.compile(r"^<!-- guild:followup origin=([1-9][0-9]*) key=(" + defaults.FOLLOWUP_KEY_PATTERN
                        + r") -->$")              # 1.2.0 TS1: every source the engine makes (split too)
_PR_RE = re.compile(r"^- PR: #([1-9][0-9]*)\s*$")
_ROLE_RE = re.compile(r"^- 발견한 역할: (.+?)\s*$")
_KIND_RE = re.compile(r"^- 종류: `([^`]+)`\s*$")
_WHERE_RE = re.compile(r"^- 위치: `([^`]*)`\s*$")
_LEADER_NOTE_HEAD = "**리더의 메모 (done-gate)**"
_WORD_RE = re.compile(r"[0-9A-Za-z_]+|[ㄱ-ㆎ가-힣]+")
_STOP_WORDS = frozenset("""
a an and are as at be by for from in into is it its of on or that the this to with without when not no
fix add use make update remove after before over under via per new old one two all any can should must
""".split())


class TriageError(Exception):
    """The meeting cannot be held as asked (a bad argument, an unreadable fact) — nothing was written."""


# --- the queue ----------------------------------------------------------------------------------------------------------

def marker_of(body):
    """(origin Issue, follow-up key) of the engine marker on the FIRST body line, or None (a human's Issue, QT4)."""
    first = (body or "").split("\n", 1)[0].strip()
    m = _MARKER_RE.match(first)
    return (int(m.group(1)), m.group(2)) if m else None


def _clip(text, limit=defaults.TRIAGE_BODY_MAX):
    text = str(text or "")
    return text if len(text) <= limit else text[:limit] + defaults.LEADER_INPUT_TRUNCATION_MARK


def _body_facts(body):
    """What prbody.followup_body / deferred_body / driver._split_items wrote: PR, role, kind, where, the leader's
    note. (The kind of an engine-source follow-up comes from its key — candidate.)"""
    lines = (body or "").split("\n")[1:]
    out = {"pr": None, "role": None, "kind": None, "where": None, "leader_note": None}
    for i, line in enumerate(lines):
        for key, rx, conv in (("pr", _PR_RE, int), ("role", _ROLE_RE, str), ("kind", _KIND_RE, str),
                              ("where", _WHERE_RE, str)):
            m = rx.match(line)
            if m and out[key] is None:
                out[key] = conv(m.group(1))
        if line.strip() == _LEADER_NOTE_HEAD and out["leader_note"] is None:
            out["leader_note"] = _clip("\n".join(lines[i + 1:]).strip(), 1000) or None
    return out


def candidate(row):
    """One queue row (github.triage_pending) as a meeting candidate, or None when it is not the engine's
    (no marker on the first line — QT4) or not waiting any more."""
    if not isinstance(row, dict) or row.get("state", "open") != "open":
        return None
    labels = list(row.get("labels") or ())
    if github.FOLLOWUP_LABEL not in labels or github.TRIAGE_LABEL not in labels:
        return None
    mk = marker_of(row.get("body"))
    if mk is None:
        return None
    facts = _body_facts(row.get("body"))
    kind = defaults.FOLLOWUP_ENGINE_SOURCES.get(defaults.followup_source(mk[1])) or facts["kind"]   # 1.2.0 TS1
    body = (row.get("body") or "").split("\n", 1)
    return {"number": row["number"], "title": str(row.get("title") or ""), "labels": labels,
            "created_at": row.get("created_at"), "origin": {"issue": mk[0], "key": mk[1], "pr": facts["pr"],
                                                            "pr_state": None},
            "discovery": {"role": facts["role"], "kind": kind, "where": facts["where"]},
            "leader_note": facts["leader_note"], "body": _clip(body[1].strip() if len(body) > 1 else "")}


def queue(rows, limit=defaults.TRIAGE_CANDIDATES_MAX):
    """(candidates, skipped): the engine's waiting follow-ups, lowest number (oldest) first, at most `limit`;
    skipped = {"not_engine": [numbers], "over_limit": [numbers]}."""
    cands, human = [], []
    for r in rows or ():
        c = candidate(r)
        if c is None:
            if isinstance(r, dict) and isinstance(r.get("number"), int):
                human.append(r["number"])
            continue
        cands.append(c)
    cands.sort(key=lambda c: c["number"])
    return cands[:limit], {"not_engine": sorted(human), "over_limit": [c["number"] for c in cands[limit:]]}


# --- duplicate clues (mechanical — never a judgement) -------------------------------------------------------------------

def title_words(title, limit=defaults.TRIAGE_TITLE_WORDS_MAX):
    """The first `limit` distinct words of a title worth comparing (lower-case; no stop words, no 1-letter words,
    no pure numbers) — the clue words of §2.4."""
    out = []
    for w in _WORD_RE.findall(str(title or "")):
        lw = w.lower()
        if lw in out or lw in _STOP_WORDS or lw.isdigit():
            continue
        if len(lw) < (2 if not lw.isascii() else 3):
            continue
        out.append(lw)
        if len(out) >= limit:
            break
    return out


def where_file(where):
    """The file part of a discovery's `where` (`src/a.ts:12` → `src/a.ts`, `src/a.ts#L3` → `src/a.ts`), or None."""
    w = str(where or "").strip().strip("`")
    if not w:
        return None
    w = re.split(r"[\s#]", w, maxsplit=1)[0]
    w = re.sub(r":[0-9][0-9,:-]*$", "", w)
    return w or None


def pairs(cands, open_followups=()):
    """Pairs to look at: two candidates with the same file and the same kind, or two titles that share at least
    TRIAGE_SHARED_WORDS_MIN words; a candidate and another open follow-up only by shared title words.
    [{"a", "b", "why": [...]}], a < b for two candidates."""
    out = []
    words = {c["number"]: set(title_words(c["title"])) for c in cands}
    for i, a in enumerate(cands):
        for b in cands[i + 1:]:
            why = []
            fa, fb = where_file(a["discovery"]["where"]), where_file(b["discovery"]["where"])
            if fa and fa == fb and a["discovery"]["kind"] and a["discovery"]["kind"] == b["discovery"]["kind"]:
                why.append(f"same file and kind ({fa}, {a['discovery']['kind']})")
            shared = sorted(words[a["number"]] & words[b["number"]])
            if len(shared) >= defaults.TRIAGE_SHARED_WORDS_MIN:
                why.append("shared title words: " + ", ".join(shared))
            if why:
                lo, hi = sorted((a["number"], b["number"]))
                out.append({"a": lo, "b": hi, "why": why})
    numbers = set(words)
    for c in cands:
        for o in open_followups or ():
            if o["number"] in numbers:
                continue
            shared = sorted(words[c["number"]] & set(title_words(o.get("title"))))
            if len(shared) >= defaults.TRIAGE_SHARED_WORDS_MIN:
                out.append({"a": c["number"], "b": o["number"], "why": ["shared title words: " + ", ".join(shared)]})
    return out


# --- capacity and the allowed decisions ---------------------------------------------------------------------------------

def harness_capacity(text):
    """`sprint.capacity` of a harness.json text — a non-negative int, or None when it cannot be read (fail-closed:
    the first place the engine reads harness.json, one number, §2.4)."""
    try:
        raw = json.loads(text) if isinstance(text, str) else None
    except ValueError:
        return None
    sprint = raw.get("sprint") if isinstance(raw, dict) else None
    cap = sprint.get("capacity") if isinstance(sprint, dict) else None
    return cap if isinstance(cap, int) and not isinstance(cap, bool) and cap >= 0 else None


def sprint_facts(tracker, members, *, capacity, added=0, window_left_min=None):
    """The running sprint's facts for an R1 / R2 meeting: `members` = [{issue, outcome}] of sprint.json (outcome None =
    not started), capacity = harness_capacity(…). capacity_left = capacity − (plan members + added members), None when
    the capacity is unknown."""
    rows = [{"issue": int(m["issue"]), "outcome": m.get("outcome")} for m in members or ()]
    left = None if capacity is None else max(0, capacity - len(rows) - int(added))
    return {"tracker": int(tracker), "members": rows, "not_started": sum(1 for m in rows if m["outcome"] is None),
            "window_left_min": window_left_min, "capacity": capacity, "added": int(added), "capacity_left": left}


def allowed(trigger, sprint=None, *, can_add=False):
    """{"decisions": [...], "narrowed": [[decision, why]], "this_sprint_max": n} — §2.5 rule 1. `this-sprint` stays
    only for R1 with the sprint's capacity known and above zero, and only when this build can add a member to a running
    sprint (`can_add`, the added table — TR5); the leader may then put at most capacity_left there. 1.5.7 M: a build
    that cannot add one says so first — the supervisor's R1 reads no capacity (harness.json) while that is so."""
    if trigger not in TRIGGERS:
        raise TriageError(f"unknown trigger {trigger!r}")
    why = None
    if trigger != MEMBER or not sprint:
        why = NARROW_NOT_BETWEEN_MEMBERS
    elif not can_add:
        why = NARROW_NO_ADDED_TABLE
    elif sprint.get("capacity_left") is None:
        why = NARROW_CAPACITY_UNKNOWN
    elif sprint["capacity_left"] <= 0:
        why = NARROW_NO_CAPACITY
    if why:
        return {"decisions": [d for d in DECISIONS if d != THIS_SPRINT], "narrowed": [[THIS_SPRINT, why]],
                "this_sprint_max": 0}
    return {"decisions": list(DECISIONS), "narrowed": [], "this_sprint_max": int(sprint["capacity_left"])}


# --- the input (gh reads) ----------------------------------------------------------------------------------------------

def _pr_states(gh, cands):
    seen = {}
    for c in cands:
        pr = c["origin"]["pr"]
        if pr is None:
            continue
        if pr not in seen:
            try:
                seen[pr] = github.pr_state(gh, pr)
            except github.GhError:
                seen[pr] = None                      # a clue only: unknown is fine
        c["origin"]["pr_state"] = seen[pr]


def next_sprint_facts(gh):
    """Open trackers (`guild:sprint`) that never ran (no run marker in the body) and the open next-sprint / backlog
    counts (§2.4)."""
    trackers = [t["number"] for t in github.open_labelled(gh, github.SPRINT_LABEL)
                if defaults.SPRINT_RUN_MARKER not in (t.get("body") or "")]
    return {"trackers": trackers, "next_sprint_open": len(github.open_labelled(gh, github.NEXT_SPRINT_LABEL)),
            "backlog_open": len(github.open_labelled(gh, github.BACKLOG_LABEL))}


def collect(gh, *, trigger, meeting=None, sprint=None, can_add=False):
    """The meeting input (§2.4) — reads only. GhError from the queue read propagates (no meeting); the clue reads
    (search, PR state) degrade to "unknown" on their own failure. `sprint` = sprint_facts(…) for R1 / R2."""
    rows = github.triage_pending(gh)
    cands, skipped = queue(rows)
    open_fu = github.followup_candidates(gh, defaults.TRIAGE_FOLLOWUPS_OPEN_MAX)
    search = {}
    for c in cands:
        try:
            hits = github.search_issues(gh, title_words(c["title"], defaults.TRIAGE_SEARCH_WORDS))
        except github.GhError:
            hits = None
        search[str(c["number"])] = None if hits is None else [h for h in hits if h["number"] != c["number"]]
    _pr_states(gh, cands)
    return {"format": FORMAT, "repo": gh.repo, "meeting": meeting, "trigger": trigger, "candidates": cands,
            "skipped": skipped,
            "clues": {"open_followups": [{"number": o["number"], "title": o["title"], "labels": o["labels"]}
                                         for o in open_fu],
                      "search": search, "pairs": pairs(cands, open_fu)},
            "sprint": sprint, "next_sprint": next_sprint_facts(gh) if cands else None,
            "allowed": allowed(trigger, sprint, can_add=can_add)}


def numbers_in_clues(inp):
    """Every Issue number a `duplicate_of` may name (§2.5 rule 2): the clue table's and the meeting's candidates."""
    out = {c["number"] for c in inp.get("candidates") or ()}
    clues = inp.get("clues") or {}
    out |= {o["number"] for o in clues.get("open_followups") or ()}
    for hits in (clues.get("search") or {}).values():
        out |= {h["number"] for h in hits or ()}
    for p in clues.get("pairs") or ():
        out |= {p["a"], p["b"]}
    return out


# === TR3: the meeting (opinions, then one leader decision) ==============================================================

SEATS = defaults.TRIAGE_SEATS
SECURITY_SEAT = defaults.TRIAGE_SECURITY_SEAT
LEADER_SEAT = "leader"
SESSION_STEP = "triage"            # the step id a meeting session renders with (its `issue` is the meeting number)
COMPLETED = "completed"
BUDGET_END = "budget"

# Why a meeting was not held (meeting.json `failure.code`). The queue stays; the next trigger tries again (§2.3).
FAIL_MEETING_BUDGET = "meeting-budget"     # the meeting spent its cap (settings triage_meeting_max_usd, default $3)
FAIL_NO_OPINION = "no-opinion"             # no seat gave a usable opinion
FAIL_LEADER_FORMAT = "leader-format"       # the leader's answer was refused TRIAGE_LEADER_FORMAT_TRIES times
FAIL_LEADER_BUDGET = "leader-budget"       # the leader session reached its --max-budget-usd
FAIL_LEADER_SESSION = "leader-session"     # the leader session did not complete (quota, wall clock, no output, error)
FAIL_BOUNDARY = "boundary"                 # a session wrote into its room (judges write nothing)
FAIL_CANARY = "canary"                     # no passing judge canary record (no session ran)
FAIL_SESSION_START = "session-start"       # a session could not be started (render / runner refused — nothing paid)
FAIL_CODES = (FAIL_MEETING_BUDGET, FAIL_NO_OPINION, FAIL_LEADER_FORMAT, FAIL_LEADER_BUDGET, FAIL_LEADER_SESSION,
              FAIL_BOUNDARY, FAIL_CANARY, FAIL_SESSION_START)

# Why the engine refused an answer (the leader sees these on the re-call; a seat's refused opinion is `missing`).
BAD_SCHEMA = "schema"
BAD_IDS = "ids"                     # a candidate missing or twice
BAD_DECISION = "decision-not-allowed"
BAD_DUPLICATE = "duplicate-target"
BAD_THIS_SPRINT = "this-sprint-over-capacity"
BAD_BASE = "base-dep"
BAD_REASON = "reason-empty"


def _data(rel):
    from . import instructions
    with open(os.path.join(instructions.DATA_DIR, rel), encoding="utf-8") as f:
        return f.read()


def seats_for(inp):
    """The opinion seats of a meeting (QT2): product-owner, tech-lead, qa — and security when a candidate is a
    security follow-up."""
    sec = any((c.get("discovery") or {}).get("kind") == "security" for c in inp.get("candidates") or ())
    return list(SEATS) + ([SECURITY_SEAT] if sec else [])


def _sections(text):
    out, cur, buf = {}, None, []
    for line in text.split("\n"):
        if line.startswith("## "):
            if cur is not None:
                out[cur] = "\n".join(buf).strip()
            cur, buf = line[3:].strip(), []
        elif cur is not None:
            buf.append(line)
    if cur is not None:
        out[cur] = "\n".join(buf).strip()
    return out


def _task_file(seat):
    return "tasks/leader-stage4/triage.md" if seat == LEADER_SEAT else f"tasks/triage/{seat}.md"


def system_prompt(seat):
    """The seat's role paragraph (its task file's `## Role`) as the --append-system-prompt text."""
    from . import instructions
    role = _sections(_data(_task_file(seat))).get("Role")
    if not role:
        raise TriageError(f"{_task_file(seat)} has no ## Role section")
    return instructions.system_prompt(None, None, role)


def instruction(seat, inp, *, in_dir, session, errors=()):
    """The `-p` text: the meeting's common rules, the seat's task, this session, and — on a leader re-call — why the
    previous answer was refused."""
    common = _sections(_data("tasks/triage/common.md")).get("Meeting")
    task = _sections(_data(_task_file(seat))).get("Task")
    if not common or not task:
        raise TriageError(f"triage task text missing for {seat!r}")
    a = inp["allowed"]
    out = [f"# Triage meeting {inp.get('meeting')} — {inp['repo']}", common, f"## Your seat: {seat}", task,
           "## This session",
           f"Session {session} · seat `{seat}` · trigger `{inp['trigger']}` · {len(inp['candidates'])} candidate(s).",
           f"Engine folder `{in_dir}`:\n\n- `{defaults.TRIAGE_INPUT_FILE}`",
           "Allowed decisions in this meeting: " + ", ".join(f"`{d}`" for d in a["decisions"]) + "."]
    if a["narrowed"]:
        out.append("Removed by the engine (not yours to choose): "
                   + "; ".join(f"`{d}` — {why}" for d, why in a["narrowed"]) + ".")
    if a.get("this_sprint_max"):
        out.append(f"At most {a['this_sprint_max']} candidate(s) may go to `this-sprint`.")
    if errors:
        out.append("## Your previous answer was refused\n\nFix exactly these problems and change nothing else:\n\n"
                   + "\n".join(f"- {code}: {detail}" for code, detail in list(errors)[:20]))
    return "\n\n".join(out) + "\n"


def _bases(inp):
    """Origins a `this-sprint` may build on: sprint members (not finished) that some candidate came from."""
    sp = inp.get("sprint") or {}
    members = {m["issue"] for m in sp.get("members") or () if m.get("outcome") not in ("done", "merged")}
    return sorted({c["origin"]["issue"] for c in inp.get("candidates") or () if c["origin"]["issue"] in members})


def _targets(inp):
    return sorted(numbers_in_clues(inp))


def opinion_schema(inp):
    from . import schema
    return schema.fill_enums(schema.load_schema("triage-opinion"), {
        "{candidates}": [c["number"] for c in inp["candidates"]], "{timings}": list(inp["allowed"]["decisions"]),
        "{targets}": _targets(inp)})


def decision_schema(inp):
    from . import schema
    return schema.fill_enums(schema.load_schema("leader-answer-triage"), {
        "{candidates}": [c["number"] for c in inp["candidates"]], "{decisions}": list(inp["allowed"]["decisions"]),
        "{targets}": _targets(inp), "{bases}": _bases(inp)})


def _rows_problems(rows, inp, key):
    ids = [r.get("id") for r in rows]
    want = [c["number"] for c in inp["candidates"]]
    out = []
    if sorted(ids, key=str) != sorted(want, key=str):
        missing = [n for n in want if n not in ids]
        twice = sorted({n for n in ids if ids.count(n) > 1}, key=str)
        out.append((BAD_IDS, f"every candidate exactly once — missing {missing}, twice {twice}"))
    allowed_set = set(inp["allowed"]["decisions"])
    targets = set(_targets(inp))
    cands = {c["number"] for c in inp["candidates"]}
    for r in rows:
        d, dup, n = r.get(key), r.get("duplicate_of"), r.get("id")
        if d not in allowed_set:
            out.append((BAD_DECISION, f"#{n}: {d!r} is not allowed in this meeting"))
        if d == DUPLICATE:
            if not isinstance(dup, int) or isinstance(dup, bool) or dup == n or dup not in targets:
                out.append((BAD_DUPLICATE, f"#{n}: duplicate_of must be another Issue of the input, got {dup!r}"))
            elif dup in cands and isinstance(n, int) and dup > n:
                out.append((BAD_DUPLICATE, f"#{n}: #{dup} is a newer candidate — the older one stays: answer "
                                           f"duplicate on #{dup} with duplicate_of {n}"))
        elif dup is not None:
            out.append((BAD_DUPLICATE, f"#{n}: duplicate_of only with duplicate"))
        if not str(r.get("reason") or "").strip():
            out.append((BAD_REASON, f"#{n}: a reason is needed"))
    return out


def check_opinion(ans, inp):
    """[(code, detail)] — [] when a seat's answer is usable."""
    from . import schema
    errs = schema.errors(ans, opinion_schema(inp))
    if errs:
        return [(BAD_SCHEMA, e) for e in errs[:20]]
    return _rows_problems(ans["opinions"], inp, "timing")


def check_decision(ans, inp):
    """[(code, detail)] — [] when the leader's answer can be applied (§2.5 rules, like leader._disposition_rules)."""
    from . import schema
    errs = schema.errors(ans, decision_schema(inp))
    if errs:
        return [(BAD_SCHEMA, e) for e in errs[:20]]
    rows = ans["decisions"]
    out = _rows_problems(rows, inp, "decision")
    by = {r["id"]: r for r in rows}
    for r in rows:
        dup = r.get("duplicate_of")
        if r["decision"] == DUPLICATE and dup in by and by[dup]["decision"] in (CLOSE, DUPLICATE):
            out.append((BAD_DUPLICATE, f"#{r['id']}: #{dup} stays only if it is not closed itself"))
        if r.get("base_dep") is not None and r["decision"] != THIS_SPRINT:
            out.append((BAD_BASE, f"#{r['id']}: base_dep only with this-sprint"))
    n_sprint = sum(1 for r in rows if r["decision"] == THIS_SPRINT)
    if n_sprint > inp["allowed"]["this_sprint_max"]:
        out.append((BAD_THIS_SPRINT, f"{n_sprint} this-sprint, at most {inp['allowed']['this_sprint_max']}"))
    return out


def leader_input(inp, seats):
    """The leader's triage-input.json: the meeting input plus every seat's opinion (or why it is missing)."""
    out = dict(inp)
    out["opinions"] = [{"seat": s["seat"], "opinions": s.get("opinions"), "note": s.get("note"),
                        "missing": s.get("missing")} for s in seats]
    return out


def _cost(res):
    c = res.get("cost_usd")
    return float(c) if isinstance(c, (int, float)) and not isinstance(c, bool) else 0.0


def hold(inp, run_seat, *, max_usd=defaults.TRIAGE_MEETING_MAX_USD, say=None):
    """Hold the meeting over `inp` (collect(…)). `run_seat(seat, n, instruction_fn, system_prompt, schema, input_text)`
    runs session n and returns {end, structured, cost_usd, boundary_ok}; `instruction_fn(in_dir)` makes its -p text.
    Returns the meeting part of meeting.json: {held, failure, seats, leader, decisions, note, cost_usd}. A seat whose
    answer is unusable is `missing`; the meeting fails (nothing applied, the queue stays) on FAIL_CODES."""
    say = say or (lambda line: None)
    state = {"spent": 0.0, "n": 0}
    out = {"held": False, "failure": None, "seats": [], "leader": [], "decisions": None, "note": None, "cost_usd": 0.0}

    def fail(code, detail):
        out["failure"] = {"code": code, "detail": str(detail)[:500]}
        out["cost_usd"] = round(state["spent"], 6)
        say(f"triage meeting not held: {code} — {detail}")
        return out

    def session(seat, schema_obj, text, errors=()):
        from . import fsafe, render, session as sessionmod
        state["n"] += 1
        k = state["n"]
        try:
            res = run_seat(seat, k, lambda in_dir: instruction(seat, inp, in_dir=in_dir, session=k, errors=errors),
                           system_prompt(seat), schema_obj, text)
        except (TriageError, sessionmod.SessionError, render.RenderError, fsafe.UnsafePath, OSError) as e:
            state["start_error"] = f"the {seat} session could not start: {e}"
            return k, {"end": None, "structured": None, "cost_usd": None, "boundary_ok": True}
        state["spent"] += _cost(res)
        return k, res

    text = json.dumps(inp, ensure_ascii=False, indent=1) + "\n"
    for seat in seats_for(inp):
        if state["spent"] >= max_usd:
            return fail(FAIL_MEETING_BUDGET, f"${state['spent']:.2f} spent before the {seat} seat (cap ${max_usd:.2f})")
        k, res = session(seat, opinion_schema(inp), text)
        row = {"seat": seat, "session": k, "end": res.get("end"), "cost_usd": res.get("cost_usd"), "opinions": None,
               "note": None, "missing": None}
        out["seats"].append(row)
        if state.get("start_error"):
            return fail(FAIL_SESSION_START, state["start_error"])
        if res.get("boundary_ok") is False:
            return fail(FAIL_BOUNDARY, f"the {seat} session wrote into its room")
        if res.get("end") != COMPLETED:
            row["missing"] = f"session {res.get('end')}"
        else:
            errs = check_opinion(res.get("structured"), inp)
            if errs:
                row["missing"] = ("refused: " + "; ".join(f"{c} {d}" for c, d in errs[:3]))[:500]
            else:
                row["opinions"], row["note"] = res["structured"]["opinions"], res["structured"]["note"]
        say(f"triage seat {seat}: " + ("opinion" if row["missing"] is None else row["missing"]))
    if all(s["missing"] for s in out["seats"]):
        return fail(FAIL_NO_OPINION, "; ".join(f"{s['seat']}: {s['missing']}" for s in out["seats"]))
    ltext = json.dumps(leader_input(inp, out["seats"]), ensure_ascii=False, indent=1) + "\n"
    errors = []
    for _ in range(defaults.TRIAGE_LEADER_FORMAT_TRIES):
        if state["spent"] >= max_usd:
            return fail(FAIL_MEETING_BUDGET, f"${state['spent']:.2f} spent before the leader (cap ${max_usd:.2f})")
        k, res = session(LEADER_SEAT, decision_schema(inp), ltext, list(errors))
        row = {"session": k, "end": res.get("end"), "cost_usd": res.get("cost_usd"), "errors": []}
        out["leader"].append(row)
        if state.get("start_error"):
            return fail(FAIL_SESSION_START, state["start_error"])
        if res.get("boundary_ok") is False:
            return fail(FAIL_BOUNDARY, "the leader session wrote into its room")
        if res.get("end") == BUDGET_END:
            return fail(FAIL_LEADER_BUDGET, "the leader session reached its budget")
        if res.get("end") != COMPLETED:
            return fail(FAIL_LEADER_SESSION, f"the leader session ended {res.get('end')}")
        errors = check_decision(res.get("structured"), inp)
        if not errors:
            out.update(held=True, decisions=res["structured"]["decisions"], note=res["structured"]["note"],
                       cost_usd=round(state["spent"], 6))
            say(f"triage meeting held: {len(out['decisions'])} decision(s), ${state['spent']:.2f}")
            return out
        row["errors"] = [[c, d] for c, d in errors[:20]]
    return fail(FAIL_LEADER_FORMAT, "; ".join(f"{c} {d}" for c, d in errors[:3]))


# --- the real sessions ---------------------------------------------------------------------------------------------------

def _snapshot(root):
    out = {}
    for d, dirs, files in os.walk(root):
        for f in files + [x for x in dirs if os.path.islink(os.path.join(d, x))]:
            p = os.path.join(d, f)
            try:
                st = os.lstat(p)
            except FileNotFoundError:
                continue
            out[os.path.relpath(p, root)] = (st.st_size, int(st.st_mtime_ns))
    return out


def _engine_root(tpaths):
    from . import fsafe
    home = tpaths.engine_home
    os.makedirs(home, mode=0o700, exist_ok=True)
    if os.path.islink(home) or not os.path.isdir(home):
        raise fsafe.UnsafePath(home, "the engine home is not a plain directory")
    return home


class SessionSeats:
    """`run_seat` of hold() with real judge sessions (session.run_session). cwd = an empty room per meeting (no
    repository in it), the session's in/ is the one engine folder it may read, it writes nothing (judge, no outputs) —
    a changed room fails the meeting. `issue` of the render = the meeting number (`docs/specs/<k>/` is made in the
    room — the runner's precondition). A passing judge canary record must exist (check_canary — no paid canary is
    started for a meeting)."""

    def __init__(self, tpaths, meeting, *, environ, plugin_root, config_raw, version=None, run_session=None,
                 cli_version=None):
        from . import session
        self.t, self.k = tpaths, meeting
        self.environ, self.plugin_root, self.config = dict(environ), plugin_root, dict(config_raw)
        self._run = run_session or session.run_session
        self.version = version or (cli_version or session.cli_version)("claude", self.environ)
        self.canary_key = None

    def check_canary(self):
        from . import canaryrun, codes
        self.canary_key = canaryrun.role_key(self.version, codes.RoleClass.JUDGE.value, None, environ=self.environ)
        if not canaryrun.record_ok(self.t.engine_home, self.canary_key):
            raise TriageError(f"no passing judge canary record {self.canary_key} (run `engine.py canary` or any "
                              "`/gld dev` first — a meeting starts no paid canary)")

    def __call__(self, seat, n, instruction_fn, system_prompt_text, schema_obj, input_text):
        from . import codes, fsafe, render, roles, session
        root = _engine_root(self.t)
        folder, in_dir = self.t.session_dir(self.k, n), self.t.in_dir(self.k, n)
        room, run_tmp = self.t.room(self.k), self.t.run_tmp(self.k, n)
        main = self.t.main(self.k)
        for d in (in_dir, os.path.join(room, "docs", "specs", str(self.k)), main, run_tmp, self.t.cache):
            fsafe.make_dirs(d, root=root)
        fsafe.write_text(os.path.join(in_dir, defaults.TRIAGE_INPUT_FILE), input_text, root=root)
        home = os.path.realpath(self.environ.get("HOME") or os.path.expanduser("~"))
        ccd = os.path.realpath(self.environ.get("CLAUDE_CONFIG_DIR") or os.path.join(home, ".claude"))
        room_r = os.path.realpath(room)
        leader = seat == LEADER_SEAT
        model, effort = roles.plugin(LEADER_SEAT).model["default"] if leader else defaults.TRIAGE_SEAT_MODEL_EFFORT
        budget_key = None if leader else defaults.TRIAGE_OPINION_BUDGET_KEY
        max_usd = session.session_budget(seat, budget_key, stage=codes.STAGE4)
        text = instruction_fn(os.path.realpath(in_dir))
        main_r = os.path.realpath(main)
        paths = {"home": home, "claude_config_dir": ccd, "worktree": room_r, "main_checkout": main_r,
                 "git_common_dir": main_r + "/.git", "own_worktree": main_r + "/.git/worktrees/room",
                 "engine_records": os.path.realpath(self.t.records), "run_tmp": os.path.realpath(run_tmp),
                 "cache": os.path.realpath(self.t.cache), "plugin_root": self.plugin_root, "issue": self.k,
                 "in_dir": os.path.realpath(in_dir), "other_worktrees": [], "other_repo_roots": []}
        rin = render.RenderInput(
            kind="role", role=seat, role_class=roles.role_class(seat), step=SESSION_STEP, attempt=n, issue=self.k,
            outputs=[], paths=paths, config=self.config, model=model, effort=effort,
            tools=list(defaults.TOOLS[codes.RoleClass.JUDGE.value]), max_budget_usd=max_usd, json_schema=schema_obj,
            instruction=text, system_prompt=system_prompt_text, resume=None,
            bash_timeout_ms=defaults.RUN_TIMEOUT_MIN * 60 * 1000)
        brief = {"format": FORMAT, "meeting": self.k, "session": n, "seat": seat, "model": model, "effort": effort,
                 "max_budget_usd": max_usd, "cli_version": self.version, "canary_key": self.canary_key,
                 "in_files": [defaults.TRIAGE_INPUT_FILE], "instruction": text, "created_at": now_ts()}
        fsafe.write_json(os.path.join(folder, "brief.json"), brief, root=root)
        before = _snapshot(room)
        sres = self._run(rin, folder, self.environ, limits={"wall_clock_s": defaults.TRIAGE_SESSION_WALL_CLOCK_S},
                         version=self.version, budget_key=budget_key, stage=codes.STAGE4)
        ok = _snapshot(room) == before
        if sres.structured is not None:
            fsafe.write_json(os.path.join(folder, "result.json"), sres.structured, root=root)
        cost = (sres.cost or {}).get("cost_usd")
        facts = {"format": FORMAT, "end": sres.end, "exit_code": sres.exit_code, "cost_usd": cost, "model": sres.model,
                 "duration_s": sres.duration_s, "session_id": sres.session_id, "denials": len(sres.denials or ()),
                 "quota_reset_at": sres.quota_reset_at, "boundary_ok": ok, "warnings": list(sres.warnings or ())[:20]}
        fsafe.write_json(os.path.join(folder, "facts.json"), facts, root=root)
        return {"end": sres.end, "structured": sres.structured, "cost_usd": cost, "boundary_ok": ok,
                "quota_reset_at": sres.quota_reset_at}


def now_ts():
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


# === TR4: applying the decisions, the record, the lock, one run ===========================================================

WORDS = {THIS_SPRINT: "이번 스프린트", NEXT_SPRINT: "다음 스프린트", BACKLOG: "백로그", CLOSE: "닫음", DUPLICATE: "중복"}
DECISION_MARKER = "<!-- guild:triage meeting={meeting} key={key} -->"
DUPLICATE_MARKER = "<!-- guild:triage meeting={meeting} duplicate={number} -->"
_DECISION_MARKER_RE = re.compile(r"^<!-- guild:triage meeting=[1-9][0-9]* key=(\S+) -->$")
TEXT_MAX = 1000


def decision_marker(meeting, key):
    return DECISION_MARKER.format(meeting=int(meeting), key=key)


def _decided_before(key):
    """An earlier meeting's decision comment on the same follow-up counts as this one's (a run cut off after the
    comment and before the label change must not comment twice)."""
    def same(first):
        m = _DECISION_MARKER_RE.match(first)
        return bool(m) and m.group(1) == key
    return same


def _short(text, limit=TEXT_MAX):
    t = " ".join(str(text or "").split())
    return t if len(t) <= limit else t[:limit] + "…"


def _opinion_line(seats, number):
    parts = []
    for s in seats or ():
        if s.get("missing"):
            parts.append(f"{s['seat']} 의견 없음")
            continue
        row = next((o for o in s.get("opinions") or () if o.get("id") == number), None)
        if row:
            dup = f" #{row['duplicate_of']}" if row.get("duplicate_of") else ""
            parts.append(f"{s['seat']} {row['timing']}{dup} {row['priority']}/{row['size']}")
    return " · ".join(parts) or "(없음)"


def decision_comment(meeting, d, seats, unattended=False):
    """The decision comment body (§2.6) — engine text, no `#` headings (github neutralises it; the marker and the
    `Duplicate of #M` line are added after). 1.5.7 M: `unattended` (an automatic meeting) closes nothing — the comment
    says a person closes it (WITHHELD)."""
    word = WORDS[d["decision"]] + (f" #{d['duplicate_of']}" if d["decision"] == DUPLICATE else "")
    lines = [f"**Guild (gld) 트리아지 회의 {meeting} — 결정: {word} ({d['priority']})**", "",
             f"- 이유: {_short(d.get('reason'))}", f"- 참석자 의견: {_opinion_line(seats, d['id'])}"]
    if d.get("dissent"):
        lines.append(f"- 이견: {_short(d['dissent'])}")
    if d["decision"] in (CLOSE, DUPLICATE) and unattended:
        lines.append(UNATTENDED_CLOSE_LINE)
    elif d["decision"] in (CLOSE, DUPLICATE):
        lines.append("- 회의가 이 이슈를 닫았습니다(not planned). 다시 열면 회의는 이 이슈를 다시 다루지 않습니다.")
    else:
        lines.append("- 라벨을 바꾸면 사람의 결정이 이깁니다 — 회의는 이 이슈를 다시 다루지 않습니다.")
    return "\n".join(lines) + "\n"


def duplicate_note(meeting, number, origin):
    return (f"**Guild (gld) 트리아지 회의 {meeting}** — #{number}(#{origin}의 후속)을 이 이슈의 중복으로 닫았습니다.\n")


def _row(d, status, actions=(), comment_id=None, error=None, withheld=()):
    row = {"number": d["id"], "decision": d["decision"], "priority": d["priority"], "status": status,
           "actions": list(actions), "comment_id": comment_id, "error": error}
    if withheld:
        row["withheld"] = list(withheld)
    return row


# 1.5.7 M: what an automatic meeting (R1–R3, nobody at the keyboard) does not write. The unattended GitHub writes the
# user allowed (12-22, v156 G7; 12-24 the board's Status) are comments, guild labels and closing an Issue whose pull
# request merged — closing a follow-up as not planned / a duplicate, the duplicate marking (`Duplicate of #M` and the
# note on #M, which says it was closed) and editing the origin PR's body are not among them: the meeting record keeps
# them (`withheld`), the decision comment says a person closes it. `engine.py triage` (a person's command) writes them.
WITHHELD = ("close not_planned", "comment #")
UNATTENDED_CLOSE_LINE = ("- 자동 회의는 이슈를 닫지 않습니다 — 닫을지는 사람이 정합니다(`gh issue close <번호> --reason "
                         "\"not planned\"`). 회의는 이 이슈를 다시 다루지 않습니다.")


def _withheld(action):
    return any(action == w or action.startswith(w) for w in WITHHELD)


def _plan(d):
    """The GitHub actions of one decision, in order (§2.6). The waiting label goes last: a cut-off run leaves the
    follow-up in the queue."""
    acts = ["comment"]
    if d["decision"] == NEXT_SPRINT:
        acts.append("label " + github.NEXT_SPRINT_LABEL)
    elif d["decision"] == BACKLOG:
        acts.append("label " + github.BACKLOG_LABEL)
    elif d["decision"] == THIS_SPRINT:
        acts.append("sprint-add")
    elif d["decision"] == DUPLICATE:
        acts += ["close not_planned", f"comment #{d['duplicate_of']}"]
    elif d["decision"] == CLOSE:
        acts.append("close not_planned")
    acts.append("unlabel " + github.TRIAGE_LABEL)
    return acts


def apply(gh, inp, held, *, meeting, dry_run, on_this_sprint=None, on_row=None, unattended=False):
    """Apply the leader's decisions (§2.6) → applied rows in decision order. Each follow-up is read again first: one a
    human closed or took off the queue is left alone (`human-changed`, a human wins). A GitHub failure or a secret in
    the text fails that row only (`failed` — it stays in the queue for the next meeting). Dry run: nothing written,
    the rows say what would be. `on_this_sprint(candidate, decision)` adds a member to the running sprint (TR5); a
    `this-sprint` without it fails its row (the allowed list never offers it then). 1.5.7 M `unattended` (R1–R3):
    the WITHHELD actions are not written — each row lists them as `withheld`."""
    from . import outbound
    cands = {c["number"]: c for c in inp["candidates"]}
    out = []
    labels_known = None
    for d in held["decisions"]:
        c = cands[d["id"]]
        acts = _plan(d)
        withheld = [a for a in acts if _withheld(a)] if unattended else []
        acts = [a for a in acts if a not in withheld]
        if dry_run:
            row = _row(d, "dry-run", acts, withheld=withheld)
        else:
            try:
                now = github.issue_now(gh, d["id"])
                if now["state"] != "open" or github.TRIAGE_LABEL not in now["labels"]:
                    row = _row(d, "human-changed", [], error=f"{now['state']}, labels {', '.join(now['labels'])}",
                               withheld=withheld)
                else:
                    if labels_known is None:
                        labels_known = github.label_names(gh)
                    row = _apply_one(gh, c, d, meeting, held.get("seats"), acts, labels_known, on_this_sprint,
                                     withheld)
            except (github.GhError, outbound.SecretDetected, outbound.ScanError, TriageError) as e:
                row = _row(d, "failed", acts, error=_short(str(e), 300), withheld=withheld)
        out.append(row)
        if on_row is not None:
            on_row(row)
    return out


def _apply_one(gh, c, d, meeting, seats, acts, known, on_this_sprint, withheld=()):
    done = []
    unattended = bool(withheld)
    tail = f"\nDuplicate of #{d['duplicate_of']}\n" if d["decision"] == DUPLICATE and not unattended else ""
    cid = github.comment_once(gh, d["id"], decision_comment(meeting, d, seats, unattended),
                              decision_marker(meeting, c["origin"]["key"]), tail=tail,
                              same=_decided_before(c["origin"]["key"]))
    done.append("comment")
    for a in acts[1:]:
        if a.startswith("label "):
            github.add_label(gh, d["id"], a[len("label "):], known)
        elif a == "sprint-add":
            if on_this_sprint is None:
                raise TriageError("this-sprint needs the running sprint's added table (not in this build)")
            on_this_sprint(c, d)
        elif a == "close not_planned":
            github.close_followup(gh, d["id"], "not_planned")
        elif a.startswith("comment #"):
            github.comment_once(gh, d["duplicate_of"], duplicate_note(meeting, d["id"], c["origin"]["issue"]),
                                DUPLICATE_MARKER.format(meeting=meeting, number=d["id"]))
        elif a.startswith("unlabel "):
            github.remove_label(gh, d["id"], a[len("unlabel "):])
        done.append(a)
    return _row(d, "applied", done, comment_id=cid, withheld=withheld)


# --- the origin PR's line ------------------------------------------------------------------------------------------------

_PR_LINE_RE = r"(→ 후속 이슈 [#＃]{n})(?![0-9])(?! · 회의:)"


def pr_note(d):
    word = WORDS[d["decision"]] + (f" #{d['duplicate_of']}" if d["decision"] == DUPLICATE else "")
    return f" · 회의: {word}"


def noted_body(body, notes):
    """The PR body with ` · 회의: …` after each `→ 후속 이슈 #n` line of `notes` {n: note} (prbody's 「분리한 후속 이슈」);
    a line that already has one is left. (text, changed numbers)."""
    changed = []
    for n, note in notes.items():
        new, k = re.subn(_PR_LINE_RE.format(n=int(n)), lambda m: m.group(1) + note, body, count=1)
        if k:
            body = new
            changed.append(n)
    return body, changed


def note_prs(gh, inp, applied, held, *, dry_run, unattended=False):
    """§2.6: the origin PR's 「분리한 후속 이슈」 line gets a word on the decision — only while the PR is open and its body
    is still the engine's (re-sending it would neutralise a human's `#N`). Rows {number, status, notes}. 1.5.7 M
    `unattended` (R1–R3): a PR body edit is no unattended write — every row is `withheld` (no read, no write)."""
    from . import outbound
    cands = {c["number"]: c for c in inp["candidates"]}
    by_pr = {}
    decided = {d["id"]: d for d in held["decisions"]}
    for r in applied:
        pr = cands[r["number"]]["origin"]["pr"]
        if pr and r["status"] in ("applied", "dry-run"):
            by_pr.setdefault(pr, {})[r["number"]] = pr_note(decided[r["number"]])
    out = []
    for pr, notes in sorted(by_pr.items()):
        shown = [f"#{n}{t}" for n, t in sorted(notes.items())]
        if dry_run or unattended:
            out.append({"number": pr, "status": "withheld" if unattended else "dry-run", "notes": shown})
            continue
        try:
            state, body = github.pr_body(gh, pr)
            if state != "open":
                out.append({"number": pr, "status": "not-open", "notes": shown})
                continue
            origin = cands[next(iter(notes))]["origin"]["issue"]
            tail = f"\n\nCloses #{origin}\n"
            core, closes = (body[:-len(tail)], origin) if body.endswith(tail) else (body, None)
            if outbound.neutralise(core, gh.repo) != core:
                out.append({"number": pr, "status": "edited-by-a-human", "notes": shown})
                continue
            new, changed = noted_body(core, notes)
            if not changed:
                out.append({"number": pr, "status": "unchanged", "notes": shown})
                continue
            github.update_pr(gh, pr, new, closes)
            out.append({"number": pr, "status": "updated", "notes": [f"#{n}{notes[n]}" for n in changed]})
        except (github.GhError, outbound.SecretDetected, outbound.ScanError) as e:
            out.append({"number": pr, "status": "failed", "notes": shown + [_short(str(e), 300)]})
    return out


# --- the record and the lock ---------------------------------------------------------------------------------------------

def _log(tpaths, k, event, **data):
    from . import fsafe
    line = json.dumps({"at": now_ts(), "event": event, **data}, ensure_ascii=False, sort_keys=True)
    fsafe.append_line(tpaths.log(k), line, root=_engine_root(tpaths))


def next_meeting(tpaths):
    """The next meeting number (1 + the highest folder; under the lock)."""
    try:
        names = os.listdir(tpaths.root)
    except FileNotFoundError:
        return 1
    nums = [int(n) for n in names if n.isdigit() and not n.startswith("0")]
    return max(nums, default=0) + 1


def record(inp, held, applied, prs, *, meeting, dry_run, started_at):
    """meeting.json (schemas/triage-meeting)."""
    h = held or {}
    return {"format": FORMAT, "repo": inp["repo"], "meeting": meeting, "trigger": inp["trigger"], "dry_run": bool(dry_run),
            "started_at": started_at, "ended_at": now_ts(), "candidates": [c["number"] for c in inp["candidates"]],
            "skipped": inp["skipped"], "held": bool(h.get("held")), "failure": h.get("failure"),
            "seats": h.get("seats") or [], "leader": h.get("leader") or [], "decisions": h.get("decisions"),
            "note": h.get("note"), "applied": applied, "prs": prs, "cost_usd": float(h.get("cost_usd") or 0.0)}


class LockBusy(Exception):
    """Another meeting of this repository still holds triage.lock after the wait."""


class repo_lock:
    """records/<o>/<r>/triage.lock (flock, exclusive): one meeting per repository at a time — two engines that end
    together meet one after the other and the second sees the first one's decisions (§2.3, TT2). Waits up to `wait_s`
    (TRIAGE_LOCK_WAIT_S), then LockBusy. The lock goes with the process; the file stays."""

    def __init__(self, tpaths, wait_s=defaults.TRIAGE_LOCK_WAIT_S, sleep=time.sleep, clock=time.monotonic, poll_s=1.0):
        self.t, self.wait_s, self.sleep, self.clock, self.poll_s = tpaths, wait_s, sleep, clock, poll_s
        self.fd = None

    def __enter__(self):
        import fcntl
        from . import fsafe
        root = _engine_root(self.t)
        fsafe.make_dirs(os.path.dirname(self.t.lock), root=root)
        fsafe.check_parents(self.t.lock, root)
        self.fd = os.open(self.t.lock, os.O_RDWR | os.O_CREAT | getattr(os, "O_NOFOLLOW", 0), 0o600)
        deadline = self.clock() + self.wait_s
        while True:
            try:
                fcntl.flock(self.fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                return self
            except BlockingIOError:
                if self.clock() >= deadline:
                    os.close(self.fd)
                    self.fd = None
                    raise LockBusy(f"another triage meeting of {self.t.repo} holds the lock") from None
                self.sleep(self.poll_s)

    def __exit__(self, *exc):
        import fcntl
        if self.fd is not None:
            fcntl.flock(self.fd, fcntl.LOCK_UN)
            os.close(self.fd)
            self.fd = None
        return False


def run(gh, tpaths, *, trigger, dry_run, seats_factory, sprint=None, can_add=False, on_this_sprint=None,
        lock_wait_s=defaults.TRIAGE_LOCK_WAIT_S, sleep=time.sleep, say=None, max_usd=defaults.TRIAGE_MEETING_MAX_USD,
        unattended=False):
    """One triage meeting from the lock to the record. Never raises for a meeting that cannot be held — the report
    says why (`failure`), the queue stays (§2.3: a meeting's failure never changes the run that triggered it).

    seats_factory(tpaths, k) → run_seat (SessionSeats in production; it may have check_canary()). `max_usd` = the
    meeting's cap (1.5.7 D H14: RepoConfig.triage_meeting_max_usd, default $3). `unattended` (1.5.7 M, auto): the
    WITHHELD writes are recorded, not made (apply, note_prs).
    Returns {meeting: k | None, held, failure: {code, detail} | None, candidates, applied, prs, cost_usd}."""
    from . import fsafe
    say = say or (lambda line: None)
    report = {"meeting": None, "held": False, "failure": None, "candidates": [], "applied": [], "prs": [],
              "cost_usd": 0.0}
    try:
        with repo_lock(tpaths, lock_wait_s, sleep):
            try:
                inp = collect(gh, trigger=trigger, sprint=sprint, can_add=can_add)
            except github.GhError as e:
                report["failure"] = {"code": "gh-read", "detail": _short(str(e), 500)}
                return report
            report["candidates"] = [c["number"] for c in inp["candidates"]]
            if not inp["candidates"]:
                say("triage: nothing waiting")
                return report
            k = next_meeting(tpaths)
            inp["meeting"] = report["meeting"] = k
            root = _engine_root(tpaths)
            fsafe.make_dirs(tpaths.meeting_dir(k), root=root)
            fsafe.write_json(os.path.join(tpaths.meeting_dir(k), "input.json"), inp, root=root)
            started = now_ts()
            _log(tpaths, k, "triage-start", trigger=trigger, candidates=report["candidates"], dry_run=bool(dry_run))
            say(f"triage meeting {k}: {len(inp['candidates'])} follow-up(s) — "
                + ", ".join(f"#{n}" for n in report["candidates"]))
            held = _hold(tpaths, k, inp, seats_factory, say, max_usd)
            applied, prs = [], []
            if held["held"]:
                applied = apply(gh, inp, held, meeting=k, dry_run=dry_run, on_this_sprint=on_this_sprint,
                                on_row=lambda r: _log(tpaths, k, "triage-applied", **r), unattended=unattended)
                prs = note_prs(gh, inp, applied, held, dry_run=dry_run, unattended=unattended)
            rec = record(inp, held, applied, prs, meeting=k, dry_run=dry_run, started_at=started)
            fsafe.write_json(tpaths.meeting_json(k), rec, root=root)
            _log(tpaths, k, "triage-end", held=rec["held"], failure=rec["failure"], cost_usd=rec["cost_usd"])
            _digest(tpaths, rec, say)
            report.update(held=rec["held"], failure=rec["failure"], applied=applied, prs=prs, cost_usd=rec["cost_usd"])
            return report
    except LockBusy as e:
        report["failure"] = {"code": "lock-busy", "detail": str(e)}
        return report


def _digest(tpaths, rec, say):
    """1.2.0 EV2: the meeting's line in records/<o>/<r>/digest.jsonl. A failure is said, never raised."""
    from . import digest
    try:
        digest.append(tpaths.engine_home, tpaths.repo, digest.triage_line(rec))
    except Exception as e:  # noqa: BLE001 — the ledger never changes a meeting
        say(f"triage: digest line not recorded: {type(e).__name__}: {e}"[:500])


def _hold(tpaths, k, inp, seats_factory, say, max_usd=defaults.TRIAGE_MEETING_MAX_USD):
    from . import render, session
    try:
        seats = seats_factory(tpaths, k)
        if hasattr(seats, "check_canary"):
            seats.check_canary()
        return hold(inp, seats, max_usd=max_usd, say=say)
    except TriageError as e:
        code = FAIL_CANARY if "canary" in str(e) else FAIL_SESSION_START
        return {"held": False, "failure": {"code": code, "detail": _short(str(e), 500)}, "seats": [], "leader": [],
                "decisions": None, "note": None, "cost_usd": 0.0}
    except (session.SessionError, render.RenderError) as e:
        return {"held": False, "failure": {"code": FAIL_SESSION_START, "detail": _short(str(e), 500)}, "seats": [],
                "leader": [], "decisions": None, "note": None, "cost_usd": 0.0}


# === 1.5.7 M (TR6, triage.md §2.3): the automatic meetings R1–R3 ===========================================================

AUTO_SWITCH = "triage-auto"
AUTO_TRIGGERS = (MEMBER, SPRINT_END, RUN_END, FLOW_ITEM)
SKIP_OFF = "switched-off"            # features.triage-auto is not in effect in the settings read
SKIP_NOTHING_NEW = "nothing-new"     # no follow-up Issue was made since the caller's last held meeting
FAIL_AUTO_ERROR = "error"            # something raised on the way (a settings or code error) — said, never raised


def waiting_made(state):
    """How many follow-up Issues the runs of one state.json (None = none) put in the queue: create-followups rows
    (state.followups) of disposition `followup` with an Issue number — not a dry run, not a security item kept off a
    public repository, not a comment on an existing Issue. A caller takes the difference before / after a run."""
    rows = (state or {}).get("followups") if isinstance(state, dict) else None
    return sum(1 for r in rows or () if isinstance(r, dict) and r.get("disposition") == "followup"
               and isinstance(r.get("number"), int) and not r.get("dry_run") and not r.get("private_path"))


def auto(gh, tpaths, *, trigger, config, new, environ, plugin_root, sprint=None, seats_factory=None, say=None):
    """One automatic meeting — R1 `member` between two sprint members, R2 `sprint-end` at a sprint run's end, R3
    `run-end` at the end of a `dev` / `resume` outside a supervisor (§2.3), 1.5.7 E `flow-item` at the flow's boundary
    after an item (no sprint facts: `this-sprint` is narrowed away as for R2 / R3). It opens only when `features.triage-auto`
    is in effect in `config` (a RepoConfig, its raw dict or None) and `new` > 0 (follow-ups made since the caller's
    last held meeting); otherwise nothing is read and no session runs (`skipped`). The meeting is run(…) with the
    settings' dry run (followups_dry_run) and cap (triage_meeting_max_usd — a meeting over it is not held, the queue
    waits), unattended: what is no unattended GitHub write (WITHHELD — a close, a duplicate marking, a PR body edit) is
    recorded, not made. Never raises: a meeting that cannot be held never changes the run that triggered it — anything raised is
    the failure `error`. Returns {trigger, skipped, meeting, held, failure, candidates, decisions, cost_usd}."""
    say = say or (lambda line: None)
    out = {"trigger": trigger, "skipped": None, "meeting": None, "held": False, "failure": None, "candidates": [],
           "decisions": 0, "cost_usd": 0.0}
    try:
        from . import features as featuresmod, repoconfig
        if trigger not in AUTO_TRIGGERS:
            raise TriageError(f"{trigger!r} is no automatic trigger")
        raw = getattr(config, "raw", config)
        if not featuresmod.enabled(raw, AUTO_SWITCH):
            out["skipped"] = SKIP_OFF
            return out
        if not isinstance(new, int) or new <= 0:
            out["skipped"] = SKIP_NOTHING_NEW
            return out
        cfg = config if isinstance(config, repoconfig.RepoConfig) else repoconfig.RepoConfig(raw)
        factory = seats_factory or (lambda t, k: SessionSeats(t, k, environ=environ, plugin_root=plugin_root,
                                                              config_raw=cfg.raw))
        say(f"triage ({trigger}): {new} new follow-up(s) — a meeting of the waiting queue")
        rep = run(gh, tpaths, trigger=trigger, dry_run=bool(cfg.followups_dry_run()), seats_factory=factory,
                  sprint=sprint, say=say, max_usd=cfg.triage_meeting_max_usd(), unattended=True)
        out.update(meeting=rep["meeting"], held=bool(rep["held"]), failure=rep["failure"],
                   candidates=list(rep["candidates"]), decisions=len(rep["applied"]), cost_usd=rep["cost_usd"])
    except Exception as e:  # noqa: BLE001 — §2.3: the meeting never changes the run that triggered it
        out["failure"] = {"code": FAIL_AUTO_ERROR, "detail": _short(f"{type(e).__name__}: {e}", 500)}
    if out["failure"]:
        say(f"triage ({trigger}) not held: {out['failure']['code']} — {out['failure']['detail']} "
            "(the follow-ups keep waiting)")
    return out
