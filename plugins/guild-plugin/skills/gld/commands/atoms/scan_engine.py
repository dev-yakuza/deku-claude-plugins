#!/usr/bin/env python3
"""
scan_engine.py — the engine's runs as evolve signals (1.2.0 EV5, readiness/v110/evolve-monitoring.md §4.4).

The engine's role sessions never write `.claude/guild/memory/ground-truth.jsonl` (they cannot write `.claude/**`), so
before this a repository developed only through `/gld dev` showed evolve zero corrections. The engine keeps a small
ledger per repository instead (records/<o>/<r>/digest.jsonl, read through `engine.py records digest --json`); this
turns its lines into signals of the same shape as a ground-truth entry, without an LLM:

    | digest                                                   | signal kind  |
    | human_answers[] rerun · replan · close-as-decided        | correction   |  a human changed the engine's course
    |   (1.5.8 D: an allow-test-change entry of a line before  |              |  (a leader's allowance was one; a
    |   1.5.8 is none)                                         |              |  person's rides on their answer)
    | a rollback line (rolled-back · reverted)                 | correction   |  a human undid the run (surprise)
    | leader[] answer escalate                                 | escalation   |  the leader handed it to a human
    | steps[].returns >= 2                                     | loopback     |  the same step sent back again and again
    | stop.reason base-red · rule-unfillable                   | friction     |  the repository's setup stopped the run
    | roles[].model_raises > 0                                 | (tiering)    |  shown apart, never counted
    | the line names an incident                               | excluded     |  an engine defect is the plugin's, not
    |                                                          |              |  the harness's (QE1) — counted apart

Signals are merged by (issue, stage, kind) — one signal per key with `count` — so evolve can merge them with the
ground-truth log by the same key without counting one event twice. Triage meeting lines are not signals.

Invoked as ONE bash call (atomic-bash exception, `_bash_rules.md`):
    python3 <SKILL_DIR>/commands/atoms/scan_engine.py --repo <owner>/<repo> [--since YYYY-MM-DD]
(`--digest-json PATH` reads a saved `records digest --json` output instead of calling the engine — tests.)

Read-only: the engine command it runs writes nothing and uses no network. Prints a `>>> RESULT <<<` line then a JSON
object on every path. Exit codes: 0 read (also: an empty ledger) · 1 unexpected exception · 2 the engine could not be
called or answered something that is not its digest JSON.
"""
import argparse, json, os, re, subprocess, sys

ENGINE = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))),
                      "engine", "engine.py")
REPO_RE = re.compile(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$")
DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")

CORRECTION_ANSWERS = ("rerun", "replan", "close-as-decided")       # 1.5.8 D: no allow-test-change
FRICTION_STOPS = ("base-red", "rule-unfillable")
LOOPBACK_MIN = 2
COUNTED_KINDS = ("correction", "escalation", "loopback", "friction")


def emit(status, payload):
    print(">>> RESULT <<<")
    out = {"scan": "engine", "status": status}
    out.update(payload)
    print(json.dumps(out, ensure_ascii=False))


def _signal(merged, order, *, ts, kind, issue, stage, role, summary, evidence, surprise=False):
    key = (issue, stage, kind)
    s = merged.get(key)
    if s is None:
        s = merged[key] = {"ts": ts, "kind": kind, "issue": issue, "stage": stage, "role": role, "summary": summary,
                           "evidence": evidence, "surprise": surprise, "escalated": False, "source": "engine",
                           "count": 0}
        order.append(key)
    s["count"] += 1
    s["surprise"] = s["surprise"] or surprise
    if ts and (s["ts"] is None or ts > s["ts"]):
        s["ts"], s["summary"], s["evidence"] = ts, summary, evidence
    return s


def signals_of(lines):
    """(signals, tiering, excluded) from the digest lines (oldest first).

    A run writes a line at every stop and at its end, and each line carries the run's whole history so far (its human
    answers, its leader calls, its step return counts) — so an event is counted once however many lines repeat it: a
    human answer by (issue, at, answer, step), a leader call by (issue, its place in the run's list), a loop-back by
    (issue, step) at its latest count, a stop by its line. A rollback line starts the Issue over (the next run's lists
    start again from the first place)."""
    merged, order, tiering = {}, [], {}
    seen, loops = set(), {}
    excluded = {"incident_lines": 0, "incidents": []}
    for l in lines:
        if not isinstance(l, dict):
            continue
        kind, issue, at = l.get("kind"), l.get("issue"), l.get("at")
        if kind == "rollback":
            action = l.get("action")
            ev = (f"reverted by PR #{l.get('revert_pr')}" if action == "reverted"
                  else f"records archived as {l.get('archived')}")
            _signal(merged, order, ts=at, kind="correction", issue=issue, stage=None, role=None,
                    summary=f"a human undid the engine's run of #{issue} ({action})", evidence=ev, surprise=True)
            seen = {k for k in seen if k[1] != issue}
            loops = {k: v for k, v in loops.items() if k[0] != issue}
            continue
        if kind != "issue":
            continue
        if l.get("incident"):
            excluded["incident_lines"] += 1
            if l["incident"] not in excluded["incidents"]:
                excluded["incidents"].append(l["incident"])
            continue
        for a in l.get("human_answers") or ():
            ident = ("answer", issue, a.get("at"), a.get("answer"), a.get("step"))
            if a.get("answer") in CORRECTION_ANSWERS and ident not in seen:
                seen.add(ident)
                _signal(merged, order, ts=a.get("at") or at, kind="correction", issue=issue, stage=a.get("step"),
                        role=None, summary=f"human answered {a['answer']} at {a.get('stop_reason') or 'a stop'}",
                        evidence=f"engine log answer of #{issue}")
        for i, c in enumerate(l.get("leader") or ()):
            ident = ("leader", issue, i)
            if c.get("answer") == "escalate" and ident not in seen:
                seen.add(ident)
                why = c.get("reason") or (l.get("stop") or {}).get("escalate_reason") or "no reason code"
                _signal(merged, order, ts=at, kind="escalation", issue=issue, stage=c.get("step"), role="leader",
                        summary=f"leader escalated {c.get('situation')}: {why}"[:200],
                        evidence=f"engine leader call of #{issue}")
        for st in l.get("steps") or ():
            n = st.get("returns") or 0
            if isinstance(n, int) and not isinstance(n, bool) and n >= LOOPBACK_MIN:
                loops[(issue, st.get("id"))] = (n, at)
        stop = l.get("stop") or {}
        if stop.get("reason") in FRICTION_STOPS:
            _signal(merged, order, ts=at, kind="friction", issue=issue, stage=stop.get("step"), role=None,
                    summary=f"stopped by {stop['reason']}" + (f" ({stop['detail']})" if stop.get("detail") else ""),
                    evidence=f"engine stop of #{issue}")
        for r in l.get("roles") or ():
            raises = r.get("model_raises") or 0
            if isinstance(raises, int) and raises > 0:
                tiering[(issue, r.get("role"))] = {"issue": issue, "role": r.get("role"), "model_raises": raises,
                                                   "at": at}
    for (issue, step), (n, at) in loops.items():
        _signal(merged, order, ts=at, kind="loopback", issue=issue, stage=step, role=None,
                summary=f"step {step} sent back {n} times", evidence=f"engine state of #{issue}")
    return [merged[k] for k in order], list(tiering.values()), excluded


def counts_of(signals):
    out = {k: 0 for k in COUNTED_KINDS}
    for s in signals:
        out[s["kind"]] = out.get(s["kind"], 0) + 1
    return out


def read_digest(args):
    if args.digest_json:
        with open(args.digest_json, encoding="utf-8") as f:
            return json.load(f)
    cmd = [sys.executable, "-I", "-B", ENGINE, "records", "digest", "--repo", args.repo, "--json"]
    if args.since:
        cmd += ["--since", args.since]
    p = subprocess.run(cmd, capture_output=True, text=True, timeout=120)
    if p.returncode != 0:
        raise RuntimeError(f"engine.py records digest exit {p.returncode}: {(p.stderr or p.stdout).strip()[:300]}")
    return json.loads(p.stdout)


def _degraded(reason):
    return {"degraded": True, "reason": reason[:400], "signals": [], "counts": counts_of([]), "tiering": [],
            "excluded": None}


def main(argv=None):
    ap = argparse.ArgumentParser(description="the engine's runs as evolve signals (read-only)")
    ap.add_argument("--repo", required=True, help="owner/repo")
    ap.add_argument("--since", help="YYYY-MM-DD (default: the whole ledger)")
    ap.add_argument("--digest-json", help="a saved `engine.py records digest --json` output (instead of the engine)")
    args = ap.parse_args(argv)
    if not REPO_RE.match(args.repo) or (args.since and not DATE_RE.match(args.since)):
        emit("degraded", _degraded("bad --repo (owner/repo) or --since (YYYY-MM-DD)"))
        return 2
    try:
        d = read_digest(args)
        lines = d["lines"]
        if not isinstance(lines, list):
            raise ValueError("lines is not a list")
    except (OSError, ValueError, KeyError, TypeError, RuntimeError, subprocess.SubprocessError) as e:
        emit("degraded", _degraded(f"{type(e).__name__}: {e}"))
        return 2
    signals, tiering, excluded = signals_of(lines)
    emit("present" if lines else "empty",
         {"repo": args.repo, "since": d.get("since"), "lines": len(lines), "broken": d.get("broken", 0),
          "degraded": bool(d.get("broken")), "signals": signals, "counts": counts_of(signals), "tiering": tiering,
          "excluded": excluded, "summary": d.get("summary"), "incidents": len(d.get("incidents") or ())})
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception as e:                       # never crash the caller; degrade
        sys.stderr.write(f"scan_engine failed: {e}\n")
        try:
            emit("degraded", _degraded(f"scan aborted: {e}"))
        except Exception:
            pass
        sys.exit(1)
