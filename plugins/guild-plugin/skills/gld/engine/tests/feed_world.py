"""1.3.0 D1: a synthetic engine home for the feed and dashboard tests — made up, never copied from real records.

`build(home)` writes records/acme/app/ with one Issue per board column the feed must tell apart:

    #1 running        its lock held by this test process, implement attempt 2 running (brief + stream, no facts)
    #2 needs-human    stopped blocked at implement, an irreversible change waiting, security-findings.md
    #3 needs-leader   stopped on-fail-exceeded at review-design attempt 2 (review-design 1 failed too)
    #4 in-review      every step done, PR 41, reviews, a test run, mutations, disclosure, follow-ups
    #5 closed         close-as-decided at the plan gate
    #6 rolled-back    the folder 6.rolled-back-20261201T000000Z (and its digest line)

plus the digest, sprint #9 and the texts the feed must not show (SECRET, absolute paths, the remote URL, session ids).
`NOW` is the fixed --now of the goldens. Every step with an attempt has its runs/<step>/<n> folders up to its
latest_attempt (1.5.7 W2: tests/test_feed.py FixtureSteps).
"""

import json
import os

from gxengine import lifecycle, paths as pathsmod, store

REPO = "acme/app"
NOW = "2026-12-08T12:00:00Z"
NOW_EPOCH = 1796731200.0
SECRET = "sk-feedtest-0123456789abcdefghijklmnopqrstu"
ENV_SECRET = "envsecret-ABCDEFGH-12345"
SHA = "a" * 40
HEAD = "b" * 40
BASE = "c" * 40
STEPS = ("analyze", "plan", "implement", "test", "review-design", "done-gate", "pr")


def env(home):
    """The environment of a feed call on this world: HOME is the engine home's parent (so `~` shows)."""
    return {"HOME": os.path.dirname(home), "GLD_ENGINE_HOME": home, "MY_SERVICE_TOKEN": ENV_SECRET,
            "OTHER_API_KEY": SECRET, "PATH": "/usr/bin:/bin"}


def _write(path, obj):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        f.write(obj if isinstance(obj, str) else json.dumps(obj, indent=1) + "\n")


def _state(home, n, statuses, **free):
    p = pathsmod.EnginePaths(home, REPO, n)
    st = store.new_state(n, 2, STEPS, HEAD, repo=REPO, mode="unattended", plugin_version="1.3.0-dev.1",
                         base_sha=BASE, branch=f"gld/{n}", remote_url="git@secret-alias:acme/app.git",
                         git={"git_dir": f"{home}/../checkout/.git/worktrees/x", "common_dir": f"{home}/../nowhere/.git",
                              "work_tree": f"{home}/../.gld-app-{n}", "main_checkout": f"{home}/../checkout"},
                         procedure={"path": f"docs/specs/{n}/procedure.yaml", "commit": SHA, "template": "feature",
                                    "template_version": "exp-1", "new_template_candidate": None},
                         github={"summary_comment_id": 9001, "engine_comment_ids": [9002], "last_seen_comment_id": 9003,
                                 "pr_number": None, "pr_url": None, "is_private": True},
                         totals={"attempts": 0, "cost_usd": 0.0, "cost_role_usd": 0.0, "cost_leader_usd": 0.0,
                                 "leader_calls": 0, "warnings": 0},
                         stop=None, leader_calls=[], created_at="2026-12-08T09:00:00Z",
                         updated_at=f"2026-12-08T{9 + n:02d}:30:00Z")
    for s, (status, latest) in zip(st["steps"], statuses):
        s["status"], s["latest_attempt"] = status, latest
    for k, v in free.items():
        if isinstance(v, dict) and isinstance(st.get(k), dict):
            st[k].update(v)
        else:
            st[k] = v
    store.save_state(p, st)
    return p


def _attempt(p, step, n, *, role="developer", kind="role", facts=True, result=None, outcome="done", run=None,
             changed=(), cost=0.25, issue_md=True, stream=None, session_extra=None):
    d = p.attempt_dir(step, n)
    _write(os.path.join(d, "brief.json"), {
        "format": 1, "issue": p.issue, "step": step, "attempt": n, "kind": kind, "role": role if kind == "role" else None,
        "role_class": ("work" if role == "developer" else "judge") if kind == "role" else None, "created_at": f"2026-12-08T09:{n:02d}:00Z",
        "result_kind": ("review" if step.startswith("review-") else "work") if kind == "role" else None,
        "inputs": [f"docs/specs/{p.issue}/analysis.md", os.path.join(d, "in", "issue.md")],
        "in_dir": os.path.join(d, "in"), "in_files": ["issue.md"],
        "instruction": f"THE INSTRUCTION TEXT {SECRET}", "system_prompt": {"sha256": "0" * 64},
        "session": {"model": "sonnet", "effort": "high"}, "run": run})
    _write(os.path.join(d, "settings.json"), {"never": "read"})
    if issue_md:
        _write(os.path.join(d, "in", "issue.md"), f"Issue {p.issue}: {TITLES[p.issue]}\n========\n\nbody {SECRET}\n")
    if stream is not None:
        _write(os.path.join(d, "stream.jsonl"), stream)
    if facts:
        session = {"provider": "anthropic", "session_id": "11111111-2222-3333-4444-555555555555", "end": "completed",
                   "stream_file": os.path.join(d, "stream.jsonl"), "model": "claude-sonnet-5-5", "effort": "high",
                   "cost_usd": cost, "num_turns": 7, **(session_extra or {})} if kind in ("role", "check") else None
        _write(os.path.join(d, "facts.json"), {
            "format": 1, "issue": p.issue, "step": step, "attempt": n, "kind": kind,
            "started_at": f"2026-12-08T09:{n:02d}:00Z", "ended_at": f"2026-12-08T09:{n:02d}:40Z", "duration_s": 40.0,
            "changed_files": [{"path": c, "change": "modified", "from": None, "where": "committed"} for c in changed],
            "session": session, "run": run and {"name": run["name"], "exit_code": 0, "timed_out": False,
                                                "log_file": "run.log"},
            "outcome": {"status": outcome, "code": None if outcome == "done" else "check-failed",
                        "detail": None if outcome == "done" else f"failed at {p.issue_dir}/runs/x", "stop": None}})
    if result is not None:
        _write(os.path.join(d, "result.json"), result)


def _log(p, *lines):
    for ts, event, fields in lines:
        store.append_log(p, event, ts=ts, **fields)


TITLES = {1: "Add the search box", 2: "Payment retries charge twice", 3: "Slow list page", 4: "Dark mode toggle",
          5: "Duplicate of #4", 6: "An undone attempt"}


def build(home):
    """The world above under `home` (absolute, created). Returns `home`."""
    os.makedirs(home, exist_ok=True)
    stream = "".join(json.dumps(x) + "\n" for x in (
        {"type": "system", "subtype": "init", "session_id": "11111111-2222-3333-4444-555555555555"},
        {"type": "assistant", "timestamp": "2026-12-08T10:02:10.500Z", "message": {"content": [
            {"type": "tool_use", "name": "Bash", "input": {"command": f"cat {home}/x", "description": "read the tests"}}]}},
        {"type": "user", "message": {"content": [{"type": "tool_result", "content": f"out {SECRET}"}]}},
        {"type": "assistant", "timestamp": "2026-12-08T10:02:30.000Z", "message": {"content": [
            {"type": "text", "text": f"Writing the search box now, key {SECRET}"}]}}))
    # #1 running
    p = _state(home, 1, [("done", 1), ("done", 1), ("running", 2), ("pending", None), ("pending", None),
                         ("pending", None), ("pending", None)],
               totals={"attempts": 4, "cost_usd": 0.75, "cost_role_usd": 0.5, "cost_leader_usd": 0.25})
    _attempt(p, "analyze", 1, role="requirements-engineer",
             result={"status": "done", "outputs": ["docs/specs/1/analysis.md"], "note": "analysis written"})
    _attempt(p, "plan", 1, kind="check", role=None, result={"answer": "plan", "reason": "fits-template"})
    _attempt(p, "implement", 1, outcome="failed", result={"status": "done", "outputs": [], "note": "first try"})
    _attempt(p, "implement", 2, facts=False, stream=stream)
    _log(p, ("2026-12-08T10:00:00Z", "engine-start", {}),
         ("2026-12-08T10:01:00Z", "back-to", {"step": "implement", "attempt": 1, "code": "check-failed"}),
         ("2026-12-08T10:02:00Z", "attempt-start", {"step": "implement", "attempt": 2}))
    with open(p.lock, "w") as f:
        json.dump({"format": 1, "pid": os.getpid(), "started": lifecycle.process_start(os.getpid()), "issue": 1,
                   "at": "2026-12-08T10:00:00Z"}, f)
    # #2 needs-human (an irreversible change waiting)
    p = _state(home, 2, [("done", 1), ("done", 1), ("needs_human", 1), ("pending", None), ("pending", None),
                         ("pending", None), ("pending", None)],
               stop={"status": "needs_human", "reason": "blocked", "step": "implement", "attempt": 1,
                     "note": f"STOP NOTE {SECRET}", "at": "2026-12-08T11:30:00Z"},
               totals={"attempts": 3, "cost_usd": 1.5, "cost_role_usd": 1.0, "cost_leader_usd": 0.5,
                       "leader_calls": 1, "warnings": 1},
               leader_calls=[{"kind": "leader", "k": 1, "sessions": [1], "situation": "blocked", "step": "implement",
                              "answer": "escalate", "reason": "needs-human-decision", "cost_usd": 0.5,
                              "counted": True, "failed": None}],
               irreversible={"detected": [{"category": "external-side-effect", "level": "human-decision",
                                           "default_level": "human-decision", "lowered": False, "source": "role-code",
                                           "code": "external-api-effect", "path": None, "step": "implement",
                                           "attempt": 1}], "approved": []})
    _attempt(p, "analyze", 1, role="requirements-engineer", result={"status": "done", "outputs": []})
    _attempt(p, "plan", 1, kind="check", role=None, result={"answer": "plan", "reason": "fits-template"})
    _attempt(p, "implement", 1, outcome="needs_human",
             result={"status": "blocked", "outputs": [], "blocked_by": {"kind": "ambiguous", "note": f"N {SECRET}"},
                     "note": f"Need a human: the payment API at {home}/records/x uses {ENV_SECRET} "
                             "<script>alert(1)</script>"})
    _write(p.security_findings, f"- SECRET-FINDING-TEXT: token {SECRET} in config\n- second finding\n")
    _log(p, ("2026-12-08T11:30:00Z", "stop", {"step": "implement", "attempt": 1, "code": "blocked",
                                               "note": f"LOG NOTE {SECRET}"}))
    # #3 needs-leader
    p = _state(home, 3, [("done", 1), ("done", 1), ("done", 1), ("done", 1), ("needs_leader", 2), ("pending", None),
                         ("pending", None)],
               stop={"status": "needs_leader", "reason": "on-fail-exceeded", "step": "review-design", "attempt": 2,
                     "at": "2026-12-08T12:00:00Z"},
               totals={"attempts": 6, "cost_usd": 2.0, "cost_role_usd": 2.0, "cost_leader_usd": 0.0})
    _attempt(p, "analyze", 1, role="requirements-engineer", result={"status": "done", "outputs": []})
    _attempt(p, "plan", 1, kind="check", role=None, result={"answer": "plan", "reason": "fits-template"})
    _attempt(p, "implement", 1, result={"status": "done", "outputs": [], "note": "paged the list"})
    _attempt(p, "test", 1, kind="run", run={"name": "test", "cmd": "npm test", "plugin": None, "timeout_s": 600},
             issue_md=False)
    _attempt(p, "review-design", 1, role="tech-lead", outcome="failed",
             result={"status": "done", "outputs": [], "verdict": "fail",
                     "checks": [{"id": "simplicity-consistency", "result": "fail", "note": "x"}], "note": "first look"})
    _attempt(p, "review-design", 2, role="tech-lead", outcome="failed",
             result={"status": "done", "outputs": [], "verdict": "fail",
                     "checks": [{"id": "simplicity-consistency", "result": "fail", "note": "x"}], "note": "too clever"})
    # #4 in-review
    run = {"name": "test", "cmd": f"npm test -- --token={SECRET}", "plugin": None, "timeout_s": 600}
    p = _state(home, 4, [("done", 1)] * 7, github={"pr_number": 41, "pr_url": "https://github.com/acme/app/pull/41"},
               totals={"attempts": 7, "cost_usd": 3.25, "cost_role_usd": 2.5, "cost_leader_usd": 0.75,
                       "leader_calls": 0, "warnings": 0},
               leader_calls=[{"kind": "check", "k": 1, "sessions": [1], "situation": "plan-gate", "step": None,
                              "answer": "plan", "reason": "fits-template", "cost_usd": 0.25, "counted": False,
                              "failed": None},
                             {"kind": "check", "k": 1, "sessions": [1], "situation": "done-gate", "step": None,
                              "answer": "approve", "reason": "acceptance-met", "cost_usd": 0.5, "counted": False,
                              "failed": None}],
               followups=[{"key": "D1:0123abcd", "kind": "doc", "disposition": "followup", "number": 50,
                           "comment_id": 9100, "dry_run": False, "private_path": False, "at": "2026-12-08T12:59:00Z"}],
               included_fixes=[{"id": "F1", "from_step": "review-design", "from_attempt": 1, "role": "tech-lead",
                                "kind": "bug", "where": "src/a.ts:3", "note": f"FIX NOTE {SECRET}",
                                "handled_by": "implement", "verdict": "keep"}],
               requests=[{"from_step": "analyze", "from_attempt": 1, "op": "add", "step": "review-design",
                          "trigger": "ui-change", "note": f"REQ NOTE {SECRET}", "outcome": "noop",
                          "reason": "already-present"}],
               allowed_test_changes=[])
    _attempt(p, "analyze", 1, role="requirements-engineer", result={"status": "done", "outputs": []})
    _attempt(p, "plan", 1, kind="check", role=None, result={"answer": "plan", "reason": "fits-template"})
    _attempt(p, "implement", 1, changed=("src/a.ts", "src/b.ts"), cost=1.0,
             result={"status": "done", "outputs": [], "note": "implemented the toggle"})
    _write(os.path.join(p.attempt_dir("implement", 1), "disclosure.json"),
           {"format": 1, "issue": 4, "step": "implement", "attempt": 1, "status": "ok", "declared": [{"kind": "x"}],
            "undeclared": 1, "items": []})
    _attempt(p, "test", 1, kind="run", run=run, issue_md=False)
    _attempt(p, "review-design", 1, role="tech-lead",
             result={"status": "done", "outputs": [], "verdict": "pass",
                     "checks": [{"id": "simplicity-consistency", "result": "pass", "note": "fine"}],
                     "note": "the change is small"})
    _attempt(p, "done-gate", 1, kind="check", role=None,
             result={"answer": "approve", "reason": "acceptance-met", "note": "every AC has a test"})
    _attempt(p, "pr", 1, kind="op", role=None)
    _write(p.mutation_record(HEAD), {"format": 1, "issue": 4, "head": HEAD, "blob": SHA, "problem": None,
                                     "control": None, "at": "2026-12-08T12:50:00Z",
                                     "rows": [{"id": "M1", "status": "killed"}, {"id": "M2", "status": "killed"},
                                              {"id": "M3", "status": "survived"}]})
    _log(p, ("2026-12-08T12:58:00Z", "pr-created", {"step": "pr", "attempt": 1}),
         ("2026-12-08T13:00:00Z", "engine-exit", {"data": {"rc": 0}}))
    # #5 closed
    p = _state(home, 5, [("done", 1), ("done", 1)] + [("skipped", None)] * 5,
               closed={"reason": "not-planned", "comment_id": 9200, "at": "2026-12-08T13:59:00Z"},
               totals={"attempts": 2, "cost_usd": 0.5, "cost_role_usd": 0.25, "cost_leader_usd": 0.25})
    _attempt(p, "analyze", 1, role="requirements-engineer", result={"status": "done", "outputs": []})
    _attempt(p, "plan", 1, kind="check", role=None, result={"answer": "close-as-decided", "reason": "already-decided"})
    # #6 rolled back (an archived folder)
    p6 = _state(home, 6, [("done", 1), ("done", 1), ("done", 1)] + [("pending", None)] * 4,
                totals={"attempts": 3, "cost_usd": 0.9})
    _attempt(p6, "analyze", 1, role="requirements-engineer", result={"status": "done", "outputs": []})
    _attempt(p6, "plan", 1, kind="check", role=None, result={"answer": "plan", "reason": "fits-template"})
    _attempt(p6, "implement", 1, changed=("src/undo.ts",), result={"status": "done", "outputs": [], "note": "undone"})
    os.rename(p6.issue_dir, p6.issue_dir + ".rolled-back-20261201T000000Z")
    # the digest
    dig = pathsmod.digest_file(home, REPO)
    lines = [{"format": 1, "kind": "issue", "key": "done@" + HEAD, "repo": REPO, "issue": 4, "at": "2026-12-08T13:00:00Z",
              "plugin_version": "1.3.0-dev.1", "mode": "unattended", "sprint": 9, "epic": None, "outcome": "done",
              "stop": None, "template": "feature", "template_version": "exp-1", "new_template_candidate": None,
              "steps": [], "roles": [], "leader": [], "human_answers": [], "included_fixes": 1,
              "followups": {"created": 1, "commented": 0}, "tests_changed_allowed": 0, "irreversible": 0, "pr": 41,
              "cost": {"total": 3.25, "role": 2.5, "leader": 0.75}, "duration_s": 14400, "incident": None},
             {"format": 1, "kind": "issue", "key": "needs_human@2026-12-07T11:30:00Z", "repo": REPO, "issue": 2,
              "at": "2026-12-07T11:30:00Z", "plugin_version": "1.3.0-dev.1", "mode": "unattended", "sprint": None,
              "epic": None, "outcome": "needs_human",
              "stop": {"status": "needs_human", "reason": "blocked", "step": "implement", "detail": None,
                       "escalate_reason": None, "leader_failed": None},
              "template": "feature", "template_version": "exp-1", "new_template_candidate": None, "steps": [],
              "roles": [], "leader": [], "human_answers": [], "included_fixes": 0,
              "followups": {"created": 0, "commented": 0}, "tests_changed_allowed": 0, "irreversible": 1, "pr": None,
              "cost": {"total": 1.0, "role": 0.75, "leader": 0.25}, "duration_s": 3600, "incident": None},
             {"format": 1, "kind": "rollback", "key": "rolled-back@6.rolled-back-20261201T000000Z", "repo": REPO,
              "issue": 6, "at": "2026-12-01T00:00:00Z", "action": "rolled-back",
              "archived": "6.rolled-back-20261201T000000Z", "pr": None, "revert_pr": None}]
    _write(dig, "".join(json.dumps(l, sort_keys=True) + "\n" for l in lines))
    # sprint #9
    sp = pathsmod.SprintPaths(home, REPO, 9)
    member = {"base_dep": None, "kind": "goal", "block": None, "cause": None, "stop_reason": None,
              "stop_detail": None, "base": {"branch": "main", "sha": BASE, "stacked_on": None}, "draft": False,
              "rc": None, "started": None, "ended": None}
    store.save_sprint(sp, {
        "format": 1, "repo": REPO, "tracker": 9, "run": 1, "plan_hash": "ff9274cf9f6d", "state": "running",
        "halt": None, "plugin_version": "1.3.0-dev.1", "engine_sha256": "d" * 64, "host": "secret-host", "pid": 4242,
        "started": "2026-12-08T08:00:00Z", "ended": None, "window": None, "allow_red_base": False,
        "stack_reason": "squash-sync", "base_check": {"sha": BASE, "config_sha256": "e" * 64, "ok": True,
                                                      "record": BASE + "-eeeeeeeeeeeeeeee.json"},
        "quota_reset_at": None, "order": [4, 2, 3],
        "members": [dict(member, issue=4, outcome="done", pr=41, cost_usd=3.25),
                    dict(member, issue=2, outcome="stopped", stop_reason="blocked", pr=None, cost_usd=1.5),
                    dict(member, issue=3, outcome=None, pr=None, cost_usd=None)]})
    return home
