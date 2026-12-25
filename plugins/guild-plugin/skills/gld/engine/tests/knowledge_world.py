"""1.3.0 K1: a synthetic engine home for the knowledge tests — made up, never copied from real records.

`build(home)` writes records/acme/widgets/ with:

    #11 done        plan-gate and done-gate leader answers, an analyze discovery the done gate sent to follow-up #30,
                    a review-design major finding fixed by its second attempt (review-design 1 failed, on_fail sent
                    it back to implement: implement 2, review-design 2 passed), a kept work note, PR 41, issue.md
                    naming #7, implement changed src/cache.py, src/locale.py (+ its docs/specs file)
    #12 stopped     needs_leader on-fail-exceeded at review-design 1 (done-gate never ran), a human answer, a discovery
                    with a secret and a home path in its note, a minor finding (left out),
                    implement changed src/cache.py, src/locale.py, src/ui.py
    #13             a folder without state.json (nothing to collect)

The states are what the engine writes for those runs/ folders (1.5.7 W1): each step's status and latest_attempt agree
with its runs/<step>/<n> folders (statemachine.mark_running / store.new_attempt), a step after the stopped one has not
run, and totals count the attempts and leader calls (tests/test_feed.py FixtureTotals · FixtureSteps check both).

`ANALYSIS`, `SDD_ANALYSIS` and `FACTS` are the docs/specs and ⑥ texts of the specs and fact collectors.
"""

import json
import os

from gxengine import paths as pathsmod, store

REPO = "acme/widgets"
SECRET = "ghp_K1knowtest0123456789abcdefghijklmnopqrstu"
HEAD11, HEAD12, BASE = "1" * 40, "2" * 40, "c" * 40
BLOB = "d" * 40
STEPS = ("analyze", "plan", "implement", "review-design", "done-gate")


def _write(path, obj):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        f.write(obj if isinstance(obj, str) else json.dumps(obj, ensure_ascii=False, indent=1) + "\n")


def check_call(situation, answer, reason):
    """A leader_calls entry of a check step's one leader session (driver._record_call: never counted; no cost — the
    attempts' facts.json carry none, budget.issue_cost_split counts from them)."""
    return {"kind": "check", "k": 1, "sessions": [1], "situation": situation, "step": None, "answer": answer,
            "reason": reason, "cost_usd": 0.0, "counted": False, "failed": None}


def _state(home, n, head, updated, steps=None, **free):
    """Save the state of Issue `n`. `steps` = {step id: (status, latest_attempt, extra fields)} — a step left out is
    pending without an attempt, as store.new_state makes it; a step with an attempt started at `head`."""
    p = pathsmod.EnginePaths(home, REPO, n)
    st = store.new_state(n, 2, STEPS, head, repo=REPO, mode="unattended", plugin_version="1.3.0-dev.1",
                         base_sha=BASE, branch=f"gld/{n}", remote_url="git@example:acme/widgets.git",
                         git={"git_dir": "/x/.git", "common_dir": "/x/.git", "work_tree": "/x/wt", "main_checkout": "/x"},
                         procedure={"path": f"docs/specs/{n}/procedure.yaml", "commit": head, "template": "feature",
                                    "template_version": "exp-1", "new_template_candidate": None},
                         github={"summary_comment_id": 1, "engine_comment_ids": [1], "last_seen_comment_id": 1,
                                 "pr_number": None, "pr_url": None, "is_private": True},
                         totals={"attempts": 0, "cost_usd": 0.0, "cost_role_usd": 0.0, "cost_leader_usd": 0.0,
                                 "leader_calls": 0, "warnings": 0},
                         stop=None, leader_calls=[], created_at="2026-12-01T09:00:00Z", updated_at=updated)
    for s in st["steps"]:
        if s["id"] in (steps or {}):
            status, latest, extra = steps[s["id"]]
            s.update(status=status, latest_attempt=latest, **extra)
            if latest is not None:
                s["start_head"] = head
    for k, v in free.items():
        if isinstance(v, dict) and isinstance(st.get(k), dict):
            st[k].update(v)
        else:
            st[k] = v
    store.save_state(p, st)
    return p


def _attempt(p, step, n, *, kind="role", role="developer", result=None, changed=(), issue_md=None, extra_in=None):
    d = p.attempt_dir(step, n)
    _write(os.path.join(d, "brief.json"), {"format": 1, "issue": p.issue, "step": step, "attempt": n, "kind": kind,
                                           "role": role if kind == "role" else None})
    _write(os.path.join(d, "facts.json"), {"format": 1, "issue": p.issue, "step": step, "attempt": n,
                                           "changed_files": [{"path": c, "change": "modified", "from": None,
                                                              "where": "committed"} for c in changed]})
    if result is not None:
        _write(os.path.join(d, "result.json"), result)
    if issue_md:
        _write(os.path.join(d, "in", "issue.md"), issue_md)
    for name, obj in (extra_in or {}).items():
        _write(os.path.join(d, "in", name), obj)


DECISIONS_11 = """Leader decisions
================

The leader answered, or a human in the leader's seat (resume). Newest last. The engine never branches on the note.

**2026-12-01T10:00:00Z — leader answer `plan`** for stop `plan-gate` at step `plan` (reason `fits-template`)

feature template. The cache key must carry the locale: change src/cache.py only, keep the public API of src/locale.py.
- Out of scope: the UI strings.

**2026-12-01T11:00:00Z — leader answer `approve`** for stop `done-gate` at step `done-gate` (reason `acceptance-met`)

All 3 ACs checked against the diff; src/cache.py keys by (locale, id) now.
"""

DECISIONS_12 = """Leader decisions
================

**2026-12-02T10:00:00Z — human answer `rerun`** for stop `on-fail-exceeded` at step `review-design`, rerun from `implement` (reason `real-defect`)

Keep the locale fallback in src/locale.py; do not touch src/ui.py.

**2026-12-02T10:05:00Z — human answer `continue`** for stop `blocked` at step `implement` (reason `fixed`)

(no note)
"""


FAILED_REVIEW = {"on_fail_count": 1, "reason": "check-failed", "detail": "verdict-block"}


def build(home):
    p = _state(home, 11, HEAD11, "2026-12-01T12:00:00Z",
               steps={"analyze": ("done", 1, {}), "plan": ("done", 1, {}), "implement": ("done", 2, {}),
                      "review-design": ("done", 2, FAILED_REVIEW), "done-gate": ("done", 1, {})},
               totals={"attempts": 7},
               leader_calls=[check_call("plan-gate", "plan", "fits-template"),
                             check_call("done-gate", "approve", "acceptance-met")],
               github={"pr_number": 41}, followups=[{"key": "D1:0a1b2c3d", "kind": "debt", "disposition": "followup",
                                                      "number": 30, "comment_id": None, "dry_run": False,
                                                      "private_path": False, "at": "2026-12-01T11:00:05Z"}])
    _write(os.path.join(p.issue_dir, "leader-decision.md"), DECISIONS_11)
    disc = {"kind": "debt", "where": "src/cache.py:40-52",
            "note": "The eviction loop copies the whole map each time; it is out of this Issue's scope.",
            "blocks_current_ac": False}
    _attempt(p, "analyze", 1, role="requirements-engineer",
             result={"status": "done", "discoveries": [disc], "note": "ok"},
             changed=["docs/specs/11/analysis.md"],
             issue_md="Issue 11: cache key ignores the locale\n\nSee #7 and #11 itself; related to #9.\n")
    _attempt(p, "plan", 1, kind="check")
    _attempt(p, "implement", 1, result={"status": "done", "discoveries": [], "note": "done"},
             changed=["src/cache.py", "src/locale.py", "docs/specs/11/skeleton.md"])
    _write(os.path.join(p.attempt_dir("implement", 1), "notes.json"), {
        "format": 1, "issue": 11, "step": "implement", "attempt": 1, "head": HEAD11,
        "created_at": "2026-12-01T10:30:00Z",
        "kept": [{"fact": "cache keys are built in one helper", "cue": "when the key changes",
                  "evidence": "src/cache.py:12-18", "path": "src/cache.py", "start": 12, "end": 18, "blob": BLOB}],
        "dropped": []})
    _attempt(p, "review-design", 1, role="tech-lead", result={
        "status": "done", "verdict": "fail", "discoveries": [],
        "findings": [{"severity": "major", "file": "src/cache.py", "line": 44,
                      "text": "The key drops the region part of the locale (en-GB and en-US collide)."},
                     {"severity": "minor", "file": "src/cache.py", "line": 3, "text": "a name could be clearer"}]})
    _attempt(p, "implement", 2, result={"status": "done", "discoveries": [], "note": "the key keeps the region"},
             changed=["src/cache.py"])
    _attempt(p, "review-design", 2, role="tech-lead", result={"status": "done", "verdict": "pass", "discoveries": [],
                                                               "findings": []})
    _attempt(p, "done-gate", 1, kind="check", result={
        "answer": "approve", "discoveries": [{"id": "D1", "disposition": "followup",
                                              "title": "Stop copying the cache map on eviction", "duplicate_of": None}]},
        extra_in={"leader-input.json": {"situation": "done-gate", "done_gate": {"discoveries": [
            dict(disc, id="D1", role="requirements-engineer")]}}})

    p = _state(home, 12, HEAD12, "2026-12-02T12:00:00Z",
               steps={"analyze": ("done", 1, {}), "plan": ("done", 1, {}), "implement": ("done", 1, {}),
                      "review-design": ("needs_leader", 1, FAILED_REVIEW)},
               totals={"attempts": 4},
               leader_calls=[check_call("plan-gate", "plan", "fits-template")],
               stop={"status": "needs_leader", "reason": "on-fail-exceeded", "step": "review-design", "attempt": 1,
                     "at": "2026-12-02T11:00:00Z"})
    _write(os.path.join(p.issue_dir, "leader-decision.md"), DECISIONS_12)
    _attempt(p, "analyze", 1, role="requirements-engineer", result={"status": "done", "discoveries": [], "note": "ok"},
             changed=["docs/specs/12/analysis.md"])
    _attempt(p, "plan", 1, kind="check")
    _attempt(p, "implement", 1, result={"status": "done", "note": "x", "discoveries": [
        {"kind": "security", "where": "src/ui.py", "blocks_current_ac": False,
         "note": f"The debug panel prints the token {SECRET} from /Users/someone/.config/widgets/env."}]},
        changed=["src/cache.py", "src/locale.py", "src/ui.py"])
    _attempt(p, "review-design", 1, role="tech-lead", result={
        "status": "done", "verdict": "fail", "discoveries": [],
        "findings": [{"severity": "minor", "file": "src/ui.py", "line": 1, "text": "minor only"}]})

    os.makedirs(pathsmod.EnginePaths(home, REPO, 13).issue_dir)


ANALYSIS = """# Analysis — #11
type: feature
size: small
risk: low
split: none
prerequisite: none

## Acceptance criteria
- AC #1: The cache key carries the locale (en-GB and en-US differ).
- AC #2: A missing locale falls back to the default, as #7 decided.

## Requirement map
| issue requirement | AC |
|---|---|
| locale in the key | AC #1, #2 |
"""

SDD_ANALYSIS = """# 분석 — #5

## 인수 기준 (자유 형식)
- AC 1: 로케일이 캐시 키에 들어간다.
* **AC #2**: 기본값으로 돌아간다.
"""

FACTS = {
    ".claude/guild/knowledge/index.md": (
        "# Knowledge Index\n\n## Facts by area\n"
        "- `src/cache.py` · `src/locale/**` → [cache.md](facts/cache.md) — cache keys and their locale part\n"
        "- not a fact line\n"),
    ".claude/guild/knowledge/facts/cache.md": (
        "# Cache facts\n> intro, not a section\n\n## Keys\n- Keys are built in `src/cache.py` by `make_key`.\n"
        "```\n## not a heading (code)\n```\n\n## Empty\n\n## Eviction\nCopies the map (`src/cache.py`, see "
        "`docs/specs/11/analysis.md`).\n"),
}
