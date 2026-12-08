"""1.2.0 M9 (inventory N7): `engine.py sprint facts` — one sprint's facts and time metrics, read only.

What daily / retro compute in prose today (commands/sprint/daily.md steps 3–5, retro.md Phase 1 and the missing
"cycle time · 리뷰 대기 · blocked 시간" row) as one engine object. Nothing is written: no GitHub write (a write call is
refused before it is made), no records file. M9b (the daily marker comment, the daily / retro text) is separate.

Sources:
  this machine   sprints/<T>/sprint.json and log.jsonl (store.load_sprint / read_sprint_log), each member's
                 state.json (sprint._member_view) — none of them is required: a sprint run elsewhere has none
  GitHub         the tracker (sprinttracker.read: body, run marker) → the member table (sprintdag.parse_table /
                 order / effective_deps); per member its Issue (sprinttracker.issue_facts), the pull requests of
                 gld/<N> with their times (sprinttracker.member_pr_times) and, when it carries guild:needs-human, its
                 comments (the cause line of the latest `<!-- guild:needs-human -->` comment, daily.md step 3); one
                 list of guild:child Issues when a member is an epic (github.child_issues → epicgraph.children_of)

Bounded like ghfacts / metrics --github (measure.GhBudget): at most CALLS_MAX gh calls and TIME_S seconds in all,
each call's timeout ending with the time left. A part GitHub did not answer (or the budget did not reach) is None
in the object, "없음" in the text, and named in `github.errors` / `github.skipped` — never an exception, never a stop.

The dependency block reuses the supervisor's own rule (sprintdag.member_state on DepFacts made of what was read),
transitively like daily's 의존성 차단: a member whose dependency is blocked is blocked `upstream`.

Layer: apps (L4). Imports measure (its gh budget) and memberrun (local_facts, the supervisor's view of a state.json).
"""

import json
import os
import re
import time

from . import codes, defaults, epicgraph, github, measure, memberrun, sprintdag, sprinttracker
from . import paths as pathsmod, store

FORMAT = 1
CALLS_MAX = 150
TIME_S = 300
NONE = "없음"
NEEDS_HUMAN_MARKER = defaults.MARKER_PREFIX + "needs-human -->"
_CAUSE_LINE = re.compile(r"\A(defect|ambiguity|env):")
NO_CAUSE_LINE = "(원인 줄 없음)"
_ENGINE_LINE = re.compile(r"\A- (reason|step|leader recommendation): `([^`]+)`")
_LEADER_REASON = re.compile(r"\(reason `([^`]+)`\)")
WRITE_FLAGS = ("-X", "--method", "-f", "-F", "--field", "--raw-field", "--input")

DEFINITIONS = {
    "cycle_s": "멤버 시작 → 그 멤버 PR 머지(초). 시작 = 이 기계 스프린트 log 의 첫 member-start, 없으면 그 Issue 의 "
               "state.json created_at(start_source). 머지 = gld/<N> PR 중 가장 이른 merged_at. 둘 중 하나가 없으면 없음",
    "review_wait_s": "PR 생성 → 머지(초). 머지된 PR 이 없으면 열린 PR 의 생성 → 지금(review_open), 닫힌 PR 만 있으면 생성 → 닫힘. "
                     "draft 였다가 ready 가 된 시각은 읽지 않음(GitHub timeline 미사용) — draft PR 은 생성부터 셈",
    "blocked_s": "스프린트 log 의 member-blocked → 같은 멤버의 다음 member-start 구간 합(초). 마지막 구간이 열려 있으면 "
                 "막은 의존(cause)의 PR merged_at 에서, 그것도 없으면 지금에서 닫음(blocked_ongoing). 이 기계 log 가 "
                 "없으면 없음",
    "human_wait_cause": "guild:needs-human 이 붙은 멤버의, 가장 최근 `<!-- guild:needs-human -->` 댓글의 원인 줄 "
                        "(defect:/ambiguity:/env:), 없으면 엔진 댓글의 `- reason:`·`- step:`·리더 권고 reason, 없으면 첫 `## ` 제목, "
                        "없으면 '(원인 줄 없음)' — daily.md step 3 + 엔진 정지 댓글 모양",
    "dependency": "멤버 표의 base 의존 #d 에 sprintdag.member_state(감독자 규칙)를 지금 읽은 사실로 적용. 의존이 blocked 면 "
                  "upstream(전이). outcome 은 이 기계 sprint.json 의 마지막 run 의 것",
    "merge_order": "planned = 멤버 표의 base 의존 순서(sprintdag.order, 감독자가 시작하는 순서). actual = 머지된 PR 의 "
                   "merged_at 순서",
}


class _ReadOnlyGh(measure.BoundedGh):
    """measure.BoundedGh that refuses a write before it is made (sprint facts never writes)."""

    def call(self, *args, input=None, timeout=None):
        read = args[:1] == ("api",) or (args[:1] in (("issue",), ("pr",), ("repo",)) and args[1:2] in
                                         (("view",), ("list",)))
        if not read or input is not None or any(a in WRITE_FLAGS for a in args):
            raise github.GhError(f"sprint facts: refused a call that is not a read ({' '.join(args[:3])})")
        return super().call(*args, input=input, timeout=timeout)


class _Reader:
    def __init__(self, gh, budget):
        self.bgh = _ReadOnlyGh(gh, budget)
        self.budget = budget
        self.errors = []

    def part(self, what, fn):
        """fn() or None (the failure named in self.errors / the budget's skipped list)."""
        self.bgh.what = what
        try:
            return fn()
        except measure.QualitySkip:
            return None
        except (github.GhError, sprintdag.SprintTableError, epicgraph.EpicGraphError, ValueError, TypeError,
                KeyError, AttributeError, OSError) as e:
            self.errors.append(f"{what}: {str(e)[:200]}")
            return None


def _epoch(ts):
    """Epoch seconds of `2026-11-29T08:48:51Z` (GitHub's and the engine's form), None otherwise."""
    return measure._epoch(ts)


def _span(a, b):
    ea, eb = _epoch(a), _epoch(b)
    return None if ea is None or eb is None or eb < ea else round(eb - ea, 3)


def cause_line(comments):
    """The cause of the latest `<!-- guild:needs-human -->` comment (daily.md step 3), None when there is none."""
    got = None
    for c in comments or ():
        body = c.get("body") or ""
        if NEEDS_HUMAN_MARKER not in body:
            continue
        lines = body.split("\n")
        got = next((ln for ln in lines if _CAUSE_LINE.match(ln)), None) or _run_request_cause(lines) or \
            _engine_cause(lines) or \
            next((ln for ln in lines if ln.startswith("## ")), None) or NO_CAUSE_LINE
    return got


RUN_REQUEST_HEAD = "**Guild (gld) needs a run — human-evidence**"
"""1.3.0 E2: the first line of the engine's run-request comment (lifecycle.human_evidence_comment)."""
RUN_REQUEST_TEXT = "사람 실행 요청"
_RUN_STEP = re.compile(r"\A- step: `([^`]+)` — expect (red|green)")
_RUN_ID = re.compile(r"\A- request: `([^`]+)`")


def run_request(comments):
    """1.3.0 E2 (features.human-evidence): {"request", "step", "expect", "since"} when the latest needs-human comment is
    the engine's run request (a person runs the evidence helper — no question), else None. `since` = the comment's
    created_at (the daily shows the wait)."""
    got = None
    for c in comments or ():
        body = c.get("body") or ""
        if NEEDS_HUMAN_MARKER not in body:
            continue
        lines = body.split("\n")
        if not any(ln.strip() == RUN_REQUEST_HEAD for ln in lines):
            got = None
            continue
        step = next((m for m in map(_RUN_STEP.match, lines) if m), None)
        rid = next((m for m in map(_RUN_ID.match, lines) if m), None)
        got = {"request": rid.group(1) if rid else None, "step": step.group(1) if step else None,
               "expect": step.group(2) if step else None, "since": c.get("created_at")}
    return got


def _run_request_cause(lines):
    """`사람 실행 요청 · step X · expect red · request he-…` of the engine's run-request comment, None otherwise."""
    if not any(ln.strip() == RUN_REQUEST_HEAD for ln in lines):
        return None
    got = run_request([{"body": NEEDS_HUMAN_MARKER + "\n" + "\n".join(lines)}]) or {}
    return " · ".join([RUN_REQUEST_TEXT] + [f"{k} {got[k]}" for k in ("step", "expect", "request") if got.get(k)])


def _engine_cause(lines):
    """The engine's own needs-human comment (driver: `- reason: `X``, `- step: `Y``, the leader recommendation's
    `(reason `Z`)`) as `reason X · step Y · leader Z`, None when it is not one."""
    reason = step = advice = None
    for ln in lines:
        m = _ENGINE_LINE.match(ln)
        if not m:
            continue
        if m.group(1) == "reason" and reason is None:
            reason = m.group(2)
        elif m.group(1) == "step" and step is None:
            step = m.group(2)
        elif advice is None:
            r = _LEADER_REASON.search(ln)
            advice = r.group(1) if r else None
    if reason is None:
        return None
    return " · ".join(f"{label} {v}" for label, v in (("reason", reason), ("step", step), ("leader", advice)) if v)


def _comments(bgh, n):
    rows = bgh.api("GET", bgh.path("issues", n, "comments"), paginate=True) or []
    if not isinstance(rows, list):
        raise github.GhError("comments: not a list")
    return [{"id": r.get("id"), "body": r.get("body") or "", "created_at": r.get("created_at")}
            for r in rows if isinstance(r, dict)]


def _log_times(log):
    """{issue: {"starts": [ts], "blocked": [(ts, cause)]}} and the whole log in order (blocked intervals need both)."""
    out = {}
    for ln in log:
        n = ln.get("issue")
        if not isinstance(n, int):
            continue
        row = out.setdefault(n, {"starts": [], "events": []})
        if ln.get("event") == codes.SprintEvent.MEMBER_START.value:
            row["starts"].append(ln.get("ts"))
        if ln.get("event") in (codes.SprintEvent.MEMBER_START.value, codes.SprintEvent.MEMBER_BLOCKED.value):
            row["events"].append((ln.get("event"), ln.get("ts"), ln.get("cause")))
    return out


def blocked_time(events, cause_merged, now):
    """(seconds or None, ongoing): member-blocked → next member-start intervals; the last open one ends at the
    cause's merge, else now (ongoing)."""
    total, opened, cause, seen = 0.0, None, None, False
    for event, ts, c in events:
        if event == codes.SprintEvent.MEMBER_BLOCKED.value:
            seen = True
            if opened is None:
                opened, cause = ts, c
        elif opened is not None:
            total += _span(opened, ts) or 0.0
            opened = None
    if not seen:
        return None, False
    if opened is None:
        return round(total, 3), False
    end = cause_merged.get(cause)
    if end is not None and (_epoch(end) or 0) >= (_epoch(opened) or 0):
        return round(total + (_span(opened, end) or 0.0), 3), False
    return round(total + (_span(opened, now) or 0.0), 3), True


def _review(prs, now):
    merged = sorted((p for p in prs if p.get("merged_at")), key=lambda p: p["merged_at"])
    if merged:
        p = merged[0]
        return p, _span(p.get("created_at"), p["merged_at"]), False
    opened = [p for p in prs if p["state"] == "OPEN"]
    if opened:
        p = min(opened, key=lambda p: p["number"])
        return p, _span(p.get("created_at"), now), True
    if prs:
        p = max(prs, key=lambda p: p["number"])
        return p, _span(p.get("created_at"), p.get("closed_at")), False
    return None, None, False


def _members(tracker, local):
    """([sprintdag.Member], source, [warning]) — the tracker's table, else this machine's sprint.json."""
    if tracker is not None:
        try:
            return sprintdag.parse_table(tracker.body), "tracker", []
        except sprintdag.SprintTableError as e:
            warn = [f"member table: {e}"]
        else:
            warn = []
    else:
        warn = []
    if local is not None:
        return [sprintdag.Member(m["issue"], m.get("base_dep"), m.get("kind")) for m in local["members"]], \
            "sprint.json", warn
    return [], None, warn


def collect(gh, sp, *, now=None, budget=None, clock=time.monotonic):
    """The sprint facts object (see the module doc). `gh` = github.Gh (read calls only); `sp` = paths.SprintPaths.
    Never raises for GitHub; a sprint with neither a member table nor a local record gives members [] and
    `source` None ("스프린트 없음")."""
    now = now or store.now_ts()
    budget = budget or measure.GhBudget(CALLS_MAX, TIME_S, clock)
    r = _Reader(gh, budget)
    local = None
    try:
        local = store.load_sprint(sp) if os.path.lexists(sp.state) else None     # a look creates no engine home
        log = store.read_sprint_log(sp) if local is not None else []
    except (store.CorruptFile, store.FormatMismatch, ValueError, OSError) as e:
        r.errors.append(f"local sprint record: {type(e).__name__}: {str(e)[:200]}")
        local, log = None, []
    t = r.part(f"tracker #{sp.tracker}", lambda: sprinttracker.read(r.bgh, sp.tracker))
    members, source, warnings = _members(t, local)
    order, deps = [], {}
    if members:
        try:
            order, w = sprintdag.order(members)
            deps, _ = sprintdag.effective_deps(members)
            warnings += w
        except sprintdag.SprintTableError as e:
            warnings.append(f"order: {e}")
            order = [m.issue for m in members]
    by = {m.issue: m for m in members}
    rows = {m["issue"]: m for m in (local or {}).get("members") or ()}
    times = _log_times(log)
    out_members = []
    issue_rows = {}
    for n in order:
        facts = r.part(f"Issue #{n}", lambda n=n: sprinttracker.issue_facts(r.bgh, n))
        prs = r.part(f"PRs of gld/{n}", lambda n=n: sprinttracker.member_pr_times(r.bgh, n))
        issue_rows[n] = (facts, prs)
    epics = [n for n in order if issue_rows[n][0] and github.has_label(issue_rows[n][0], github.EPIC_LABEL)]
    child_items = r.part("guild:child Issues", lambda: github.child_issues(r.bgh)) if epics else None
    merged_at = {n: min((p["merged_at"] for p in (issue_rows[n][1] or ()) if p.get("merged_at")), default=None)
                 for n in order}
    verdicts = {}
    for n in order:
        verdicts[n] = _dependency(n, deps.get(n), issue_rows, rows, sp, verdicts)
    for pos, n in enumerate(order, 1):
        m, row, (facts, prs) = by[n], rows.get(n) or {}, issue_rows[n]
        needs_human = bool(facts) and github.has_label(facts, github.NEEDS_HUMAN_LABEL)
        cause, run_req = None, None
        if needs_human:
            got = r.part(f"Issue #{n} comments", lambda n=n: _comments(r.bgh, n))
            cause = None if got is None else (cause_line(got) or NO_CAUSE_LINE)
            run_req = run_request(got) if got is not None else None        # 1.3.0 E2: a person's run, not a question
        state = _state(sp, n)
        tl = times.get(n) or {"starts": [], "events": []}
        start, start_source = (tl["starts"][0], "sprint-log") if tl["starts"] else \
            ((state or {}).get("created_at"), "state" if (state or {}).get("created_at") else None)
        pr, wait, wait_open = _review(prs or [], now) if prs is not None else (None, None, False)
        blocked, ongoing = blocked_time(tl["events"], merged_at, now) if log else (None, False)
        children = None
        if n in epics and child_items is not None:
            children = [{"number": c.issue, "state": _child(child_items, c.issue, "state"),
                         "state_reason": _child(child_items, c.issue, "state_reason"),
                         "needs_human": github.NEEDS_HUMAN_LABEL.lower() in
                         [x.lower() for x in _child(child_items, c.issue, "labels") or ()]}
                        for c in epicgraph.children_of(n, child_items)]
        out_members.append({
            "issue": n, "position": pos, "kind": m.kind, "base_dep": m.base_dep,
            "outcome": row.get("outcome"), "block": row.get("block"), "cause": row.get("cause"),
            "stop_reason": row.get("stop_reason"), "cost_usd": row.get("cost_usd"),
            "issue_state": (facts or {}).get("state"), "state_reason": (facts or {}).get("state_reason"),
            "labels": None if facts is None else list(facts.get("labels") or ()),
            "needs_human": needs_human if facts is not None else None, "human_wait_cause": cause,
            "prs": None if prs is None else [{k: p.get(k) for k in ("number", "state", "draft", "base", "created_at",
                                                                     "merged_at", "closed_at")} for p in prs],
            "children": children, "dependency": verdicts[n],
            "times": {"start": start, "start_source": start_source, "merged_at": merged_at.get(n),
                      "cycle_s": _span(start, merged_at.get(n)) if merged_at.get(n) else None,
                      "review_pr": None if pr is None else pr["number"], "review_wait_s": wait,
                      "review_open": wait_open, "blocked_s": blocked, "blocked_ongoing": ongoing}})
        if run_req is not None:
            out_members[-1]["human_run"] = dict(run_req, waiting_s=_span(run_req.get("since"), now))
    return _object(sp, now, t, local, log, source, order, warnings, out_members, r)


def _state(sp, n):
    """The member's state.json on this machine, None when there is none or it is unreadable (sprint._member_view's
    read) — looked at without creating the engine home."""
    paths = pathsmod.EnginePaths(sp.engine_home, sp.repo, n)
    if not os.path.lexists(paths.state):
        return None
    try:
        return store.load_state(paths)
    except memberrun.UNREADABLE:
        return None


def _child(items, n, key):
    for it in items:
        if it.get("number") == n:
            return it.get(key)
    return None


def _dependency(n, dep, issue_rows, rows, sp, verdicts):
    """{"on", "base", "block"} of member n's dependency (sprintdag.member_state), None without one; base None when
    the dependency's facts were not read."""
    if dep is None:
        return None
    if (verdicts.get(dep) or {}).get("base") == codes.DepBase.BLOCKED.value:
        return {"on": dep, "base": codes.DepBase.BLOCKED.value, "block": codes.MemberBlock.UPSTREAM.value}
    facts, prs = issue_rows.get(dep, (None, None))
    if facts is None or prs is None:
        return {"on": dep, "base": None, "block": None}
    v = sprintdag.member_state(sprintdag.DepFacts(
        issue=dep, issue_state=facts["state"], state_reason=facts["state_reason"],
        prs=[{k: p[k] for k in ("number", "state", "head_sha", "base")} for p in prs],
        local=memberrun.local_facts(_state(sp, dep)), outcome=(rows.get(dep) or {}).get("outcome")))
    return {"on": dep, "base": v.base, "block": v.block}


def _object(sp, now, t, local, log, source, order, warnings, members, r):
    merged = sorted(((m["times"]["merged_at"], m["issue"], m["times"]["review_pr"]) for m in members
                     if m["times"]["merged_at"]), key=lambda x: (x[0], x[1]))
    outcomes = {}
    for m in members:
        outcomes[m["outcome"] or "not-run-here"] = outcomes.get(m["outcome"] or "not-run-here", 0) + 1
    marker = None if t is None or t.run is None else {k: (t.run["data"] or {}).get(k)
                                                      for k in ("state", "run", "started", "heartbeat", "host")}
    blocked = [m["times"]["blocked_s"] for m in members if m["times"]["blocked_s"] is not None]
    runs = sum(1 for m in members if m.get("human_run"))
    out = {
        "format": FORMAT, "repo": sp.repo, "tracker": sp.tracker, "collected_at": now, "source": source,
        "tracker_issue": None if t is None else {
            "state": t.state, "plan_hash": {"stored": _safe(sprintdag.stored_plan_hash, t.body),
                                            "now": _safe(sprintdag.plan_hash, t.body)},
            "stack_reason": _safe(sprintdag.stack_reason_token, t.body), "run_marker": marker},
        "local": None if local is None else {
            "run": local.get("run"), "state": local.get("state"), "halt": local.get("halt"),
            "started": local.get("started"), "ended": local.get("ended"), "log_lines": len(log),
            "runs": sorted({ln.get("run") for ln in log if isinstance(ln.get("run"), int)})},
        "warnings": warnings, "members": members,
        "merge_order": {"planned": list(order),
                        "actual": [{"issue": n, "pr": pr, "merged_at": at} for at, n, pr in merged]},
        "summary": {
            "members": len(members), "outcomes": outcomes,
            "open_issues": sum(1 for m in members if m["issue_state"] == "OPEN"),
            "merged": len(merged), "needs_human": sum(1 for m in members if m["needs_human"]),
            "dependency_blocked": sum(1 for m in members if (m["dependency"] or {}).get("base") ==
                                      codes.DepBase.BLOCKED.value),
            "cycle_s": measure.quartiles([m["times"]["cycle_s"] for m in members]),
            "review_wait_s": measure.quartiles([m["times"]["review_wait_s"] for m in members]),
            "blocked_s": None if not log else round(sum(blocked), 3)},
        "github": {"calls": r.budget.used, "calls_max": r.budget.calls_max, "seconds_max": r.budget.seconds,
                   "skipped": list(r.budget.skipped), "errors": list(r.errors)},
        "definitions": DEFINITIONS,
    }
    if runs:                                     # 1.3.0 E2: 사람 실행 요청 apart from 사람 대기 (absent: none, as before)
        out["summary"]["human_runs_waiting"] = runs
    return out


def _safe(fn, body):
    try:
        return fn(body)
    except sprintdag.SprintTableError:
        return None


# --- text --------------------------------------------------------------------------------------------------------

def _v(x):
    return NONE if x is None else x


def _dur(s):
    if s is None:
        return NONE
    h = s / 3600
    return f"{h:.1f}h" if h >= 1 else f"{s / 60:.0f}m"


def _q(q):
    if not q or not q.get("n"):
        return NONE
    return f"n={q['n']} · 중앙 {_dur(q['median'])} (q1 {_dur(q['q1'])} · q3 {_dur(q['q3'])})"


SOURCE_TEXT = {"tracker": "트래커 멤버 표", "sprint.json": "이 기계 sprint.json"}


def to_markdown(obj):
    source = SOURCE_TEXT.get(obj["source"], "스프린트 없음")
    lines = [f"# 스프린트 사실 — {obj['repo']}#{obj['tracker']}", "", f"수집 {obj['collected_at']} · 원천 {source}", ""]
    if obj["source"] is None:
        lines += ["스프린트 없음 — 트래커에 멤버 표가 없고 이 기계에 스프린트 기록도 없습니다.", ""]
    t, loc, s = obj["tracker_issue"], obj["local"], obj["summary"]
    lines += ["| 항목 | 값 |", "|---|---|",
              f"| 트래커 | {NONE if t is None else t['state']} · plan-hash {NONE if t is None else _v(t['plan_hash']['stored'])}"
              f" → {NONE if t is None else _v(t['plan_hash']['now'])} · 상한 근거 {NONE if t is None else _v(t['stack_reason'])} |",
              f"| run 마커 | {NONE if not t or not t['run_marker'] else ', '.join(f'{k} {v}' for k, v in t['run_marker'].items())} |",
              f"| 이 기계 기록 | {NONE if loc is None else 'run %s %s · %s → %s' % (loc['run'], loc['state'], loc['started'], _v(loc['ended']))} |",
              f"| 멤버 | {s['members']} · 결과 {', '.join(f'{k} {v}' for k, v in sorted(s['outcomes'].items())) or NONE} |",
              f"| 머지 | {s['merged']} · 열린 Issue {s['open_issues']} · 사람 대기 {s['needs_human']} · 의존 차단 "
              f"{s['dependency_blocked']} |",
              *([f"| 사람 실행 요청 | {s['human_runs_waiting']} · " + ", ".join(
                  f"#{m['issue']} {m['human_run'].get('expect') or '?'} 대기 {_dur(m['human_run'].get('waiting_s'))}"
                  for m in obj["members"] if m.get("human_run")) + " |"] if s.get("human_runs_waiting") else []),
              f"| cycle time | {_q(s['cycle_s'])} |",
              f"| 리뷰 대기 | {_q(s['review_wait_s'])} |",
              f"| blocked 시간 합 | {_dur(s['blocked_s'])} |",
              f"| 머지 순서 (계획) | {' → '.join(f'#{n}' for n in obj['merge_order']['planned']) or NONE} |",
              f"| 머지 순서 (실제) | {' → '.join('#%s' % a['issue'] for a in obj['merge_order']['actual']) or NONE} |",
              f"| gh 호출 | {obj['github']['calls']}/{obj['github']['calls_max']} · 읽지 않음 "
              f"{len(obj['github']['skipped'])} · 실패 {len(obj['github']['errors'])} |", ""]
    if obj["members"]:
        lines += ["| # | 멤버 | 의존 | 결과 | Issue | PR | 사람 대기 원인 | 의존 판정 | cycle | 리뷰 대기 | blocked |",
                  "|---|---|---|---|---|---|---|---|---|---|---|"]
        for m in obj["members"]:
            tm, d = m["times"], m["dependency"]
            prs = NONE if m["prs"] is None else (", ".join(
                f"#{p['number']} {p['state']}" + (" draft" if p["draft"] else "") for p in m["prs"]) or "—")
            dep = "—" if d is None else f"#{d['on']} {_v(d['base'])}" + (f" ({d['block']})" if d["block"] else "")
            lines.append(
                f"| {m['position']} | #{m['issue']}" + (f" [{m['kind']}]" if m["kind"] else "") + " | "
                + (f"#{m['base_dep']}" if m["base_dep"] else "—") + f" | {_v(m['outcome'])}"
                + (f" ({m['block']})" if m["block"] else "") + (f" — {m['stop_reason']}" if m["stop_reason"] else "")
                + f" | {_v(m['issue_state'])} | {prs} | {_cell(m['human_wait_cause']) if m['needs_human'] else '—'}"
                f" | {dep} | {_dur(tm['cycle_s'])} | {_dur(tm['review_wait_s'])}" + (" (열림)" if tm["review_open"] else "")
                + f" | {_dur(tm['blocked_s'])}" + (" (진행 중)" if tm["blocked_ongoing"] else "") + " |")
        kids = [m for m in obj["members"] if m["children"]]
        if kids:
            lines += ["", "| 에픽 | 자식 |", "|---|---|"]
            for m in kids:
                lines.append(f"| #{m['issue']} | " + ", ".join(
                    f"#{c['number']} {c['state']}" + (" 사람 대기" if c["needs_human"] else "") for c in m["children"])
                    + " |")
    if obj["warnings"] or obj["github"]["errors"] or obj["github"]["skipped"]:
        lines += ["", "## 읽지 못한 것", ""]
        lines += [f"- 경고: {w}" for w in obj["warnings"]]
        lines += [f"- 실패: {e}" for e in obj["github"]["errors"]]
        lines += [f"- 상한으로 읽지 않음: {w}" for w in obj["github"]["skipped"]]
    lines += ["", "## 정의", ""] + [f"- `{k}`: {v}" for k, v in DEFINITIONS.items()]
    return "\n".join(lines) + "\n"


def _cell(text, limit=80):
    if text is None:
        return NONE
    t = " ".join(str(text).split()).replace("|", "\\|")
    return t if len(t) <= limit else t[:limit - 1] + "…"


def run(gh, sp, out, as_json=False, now=None):
    """`engine.py sprint facts`: the object as JSON (--json) or the markdown table. Exit 0 (read only; a sprint
    with nothing to read says 스프린트 없음 and still exits 0)."""
    obj = collect(gh, sp, now=now)
    out.write(json.dumps(obj, ensure_ascii=False, indent=1) + "\n" if as_json else to_markdown(obj))
    return 0
