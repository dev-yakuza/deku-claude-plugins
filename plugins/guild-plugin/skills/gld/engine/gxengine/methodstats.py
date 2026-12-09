"""1.4.0 H1-6: the method statistics of a repository's engine records — template x step (design/guild/24-redesign/
v140/h1-method-health-design.md §3.2). Read only: the records folder (measure.scan, its digest.jsonl) and nothing else.

One row per Issue (issue_rows):
  template, cost      the digest's last line of the Issue (`kind: issue`), its cost total — a line without a template
                      (a stop before the plan) is a row the statistics leave out (no template window)
  steps               the digest line's steps: attempts, returns, on_fail_count — of the steps that ran (attempts >= 1)
  step cost           Σ facts.session.cost_usd of the step's attempts (stagesim._step_runs) — records only
  review effect       measure._review_effect of every step that ran (only a step with findings — a review — has one:
                      findings → the next developer attempt changed the file): findings, in_next, matched
  rule drops          stagesim.simulate_issue — the steps the current step selection rules (policy.stages) would drop:
                      their cost (saved) and missed findings
  escapes             a rerun answer (leader or person) after the done gate, a PR review or a new comment (codes
                      StopReason done-gate · pr-review · new-comment) — its target step: what the earlier steps let
                      through; with the path prefix of the Issue's change (the first two folders of its most changed
                      folder)
  candidate           the digest line's new_template_candidate

stats(rows, rule, today) — pure: the template's window (its Issues of methods.window_days before `today`, or its last
window_issues when fewer), then per template x step: Issues, retry share (attempts > 1), returns, on_fail, cost and
cost share (of the template's cost in the window), review effect (matched / in_next), rule drops (Issues, saved,
missed), escapes and their prefixes; flags (rule `methods`):
  sample-short        Issues < min_issues — reported only, never a candidate
  drop-candidate      a step with findings (a review) whose findings the next developer never acted on (matched 0, in_next > 0) with
                      cost share >= drop_saved_share or matched / in_next < drop_effect_below. 12-09 coordinator
                      decision H-12: P1 takes only stricter overrides — a drop is `p1-unsupported` (an Issue for a
                      person, never an override PR)
  add-candidate       escapes to the step in add_escapes Issues or more, add_same_prefix of them under one prefix
                      (P1 can carry it: a stricter override)
  retry-high          retry share >= retry_share (S7: ac-format 35/44 word_app, 12/20 jli)
and the repeated new-template candidates (template_candidate names or more). engine_level(per-repository stats): a
(template, step, flag) flagged in engine_level_repos repositories or more is the engine's, not a repository's (§3.4:
watch / the experiment ledger; no repository proposal). Methods: the Issues whose plan gate carried methods
(features.methods) are counted — the per-method results wait for min_method_issues each.
`engine.py metrics methods [--records DIR] [--repo O/N …] [--since D] [--until D] [--md OUT] [--json OUT]` (1.4.0 H1-7)
reports it: every repository of the records is read (the engine-level judgment needs them all; --repo narrows what is
shown), the flagged steps with how each may be applied, the sample-short ones, the repeated template candidates.
Layer: apps (L4): measure (the records), stagesim (the rule drops), health (the rule).

1.4.0 merge 2 H1-11 (design §3.3 ⑤, §6 M4) — the method ledger <engine home>/evolve/<o>/<r>/method-ledger.jsonl
(append only): a `proposed` line per `method` proposal an evolve PR carries (evolve pr writes it: run, pr, the proposal
id, its override entry ids and targets, its evidence, its prediction) and — `metrics methods --followup --github` —
a `merged` / `closed` line when the PR's state is read (gh pr view, read only: merged_at, the merge commit). The
follow-up (followup, pure) of a merged method change: the template and step of its `method:` evidence, the last
`followup_issues` (rule methods, 10) Issues of that template before the merge against the first ones after it —
escapes to the step, its retry share and cost share; `waiting n/N` until N Issues ran after the merge, then `met`
(escapes not up, and down by the prediction's escapes_fewer when it names one) or `not-met`, and `revert-candidate`
when the escapes grew (a person decides; a removal is an evolve `override` with a delete_reason).
"""

import datetime
import json
import os
import posixpath

from . import codes, fsafe, github as githubmod, health as healthmod, measure, paths as pathsmod, stagesim, store

FORMAT = 1
ESCAPE_CODES = (codes.StopReason.DONE_GATE.value, codes.StopReason.PR_REVIEW.value,
                codes.StopReason.NEW_COMMENT.value)
SAMPLE_SHORT, DROP, ADD, RETRY = "sample-short", "drop-candidate", "add-candidate", "retry-high"
FLAGS = (DROP, ADD, RETRY)
P1_UNSUPPORTED = "p1-unsupported"
P1_OVERRIDE = "p1-override"
"""How a candidate may be applied (12-09 H-12): a stricter change is a P1 override PR (after P1 merges, H1-10/11), a
drop or a loosening a proposal Issue only."""
APPLY = {DROP: P1_UNSUPPORTED, ADD: P1_OVERRIDE, RETRY: None}


def _prefix(change):
    """The first two folders of the most changed folder of a change (the Issue's own docs/specs left out)."""
    dirs = {}
    for c in change or ():
        p = c.get("path") if isinstance(c, dict) else None
        if not isinstance(p, str) or p.startswith("docs/specs/"):
            continue
        d = "/".join(posixpath.dirname(p).split("/")[:2])
        dirs[d] = dirs.get(d, 0) + 1
    return min(dirs, key=lambda d: (-dirs[d], d)) if dirs else None


def _escapes(log):
    out = []
    for l in log:
        data = l.get("data") or {}
        if l.get("event") == codes.LogEvent.ANSWER.value and data.get("answer") == "rerun" \
                and l.get("code") in ESCAPE_CODES and isinstance(data.get("target"), str):
            out.append({"step": data["target"], "code": l.get("code"), "ts": l.get("ts")})
    return out


def issue_rows(records, repo, since=None, until=None):
    """The per-Issue rows of `repo` (module text) — read only."""
    scanned = measure.scan(records, repos=[repo], since=since, until=until)[repo]
    owner, name = repo.split("/", 1)
    facts = {f["issue"]: f for f in scanned["issues"]}
    last = {}
    for l in scanned["digest"][0]:                                     # (lines, broken) of measure._lines
        if isinstance(l, dict) and l.get("kind") == "issue" and isinstance(l.get("issue"), int) \
                and isinstance(l.get("at"), str) and (l["issue"] not in last or l["at"] >= last[l["issue"]]["at"]):
            last[l["issue"]] = l
    rows = []
    for n, l in sorted(last.items()):
        f = facts.get(n)
        if since and l["at"][:10] < since or until and l["at"][:10] > until:
            continue
        template = l.get("template") or (f or {}).get("template")
        steps = {s["id"]: {"attempts": int(s.get("attempts") or 0), "returns": int(s.get("returns") or 0),
                           "on_fail": int(s.get("on_fail_count") or 0)}
                 for s in l.get("steps") or () if isinstance(s, dict) and isinstance(s.get("id"), str)}
        row = {"repo": repo, "issue": n, "at": l["at"], "template": template,
               "cost": ((l.get("cost") or {}).get("total")), "steps": {k: v for k, v in steps.items() if v["attempts"]},
               "step_cost": {}, "effect": {}, "rule_drops": {}, "escapes": [], "prefix": None,
               "candidate": l.get("new_template_candidate"), "methods": False, "records": f is not None}
        if f is not None:
            d = os.path.join(records, owner, name, f["folder"])
            attempts = measure._attempts(d)
            for step in row["steps"]:
                row["step_cost"][step] = stagesim._step_runs(attempts, step)[1]
            row["effect"] = {k: {x: v[x] for x in ("findings", "in_next", "matched")} for k, v in       # a step with
                             measure._review_effect(attempts, steps=tuple(row["steps"])).items()}  # findings only
            sim = stagesim.simulate_issue(d, f)
            row["rule_drops"] = {x["step"]: {"cost": x["cost"], "missed": x["missed"], "rules": x["rules"]}
                                 for x in sim["dropped"]}
            log, _ = measure._lines(os.path.join(d, "log.jsonl"))
            row["escapes"] = _escapes(log)
            row["prefix"] = _prefix(stagesim._change(attempts))
            row["methods"] = any(isinstance(((measure._json(os.path.join(a["dir"], "in", "leader-input.json")) or {})
                                             .get("plan_gate") or {}).get("methods"), list)
                                 for a in attempts if a["where"] == "runs")      # only a plan gate has plan_gate
        rows.append(row)
    return rows


def _day(s):
    return datetime.date.fromisoformat(s[:10])


def window(rows, rule, today):
    """{template: [rows]} of the window (module text)."""
    m = rule["methods"]
    by = {}
    for r in sorted(rows, key=lambda r: (r["at"], r["issue"])):
        if r["template"]:
            by.setdefault(r["template"], []).append(r)
    out = {}
    for t, rs in by.items():
        recent = [r for r in rs if (_day(today) - _day(r["at"])).days <= m["window_days"]]
        out[t] = recent if len(recent) >= m["window_issues"] else rs[-int(m["window_issues"]):]
    return out


def stats(rows, rule, today):
    """The template x step statistics and flags of one repository's rows (module text) — pure."""
    m = rule["methods"]
    out = {"format": FORMAT, "today": today, "templates": {}, "steps": [], "template_candidates": [],
           "methods": {"issues": sum(1 for r in rows if r["methods"]), "min": m["min_method_issues"]}}
    for t, rs in sorted(window(rows, rule, today).items()):
        tcost = sum(r["cost"] or 0.0 for r in rs)
        out["templates"][t] = {"issues": len(rs), "cost": round(tcost, 4), "from": rs[0]["at"][:10],
                               "to": rs[-1]["at"][:10]}
        names = sorted({s for r in rs for s in r["steps"]})
        for step in names:
            ran = [r for r in rs if step in r["steps"]]
            cost = sum(r["step_cost"].get(step, 0.0) for r in ran)
            eff = [r["effect"][step] for r in ran if step in r["effect"]]
            in_next, matched = sum(e["in_next"] for e in eff), sum(e["matched"] for e in eff)
            drops = [r["rule_drops"][step] for r in rs if step in r["rule_drops"]]
            esc = [r for r in rs if any(e["step"] == step for e in r["escapes"])]
            prefixes = {}
            for r in esc:
                if r["prefix"] is not None:
                    prefixes[r["prefix"]] = prefixes.get(r["prefix"], 0) + 1
            row = {"template": t, "step": step, "issues": len(ran),
                   "retry_share": round(sum(1 for r in ran if r["steps"][step]["attempts"] > 1) / len(ran), 4),
                   "returns": sum(r["steps"][step]["returns"] for r in ran),
                   "on_fail": sum(r["steps"][step]["on_fail"] for r in ran),
                   "cost": round(cost, 4), "cost_share": round(cost / tcost, 4) if tcost else None,
                   "findings": sum(e["findings"] for e in eff), "in_next": in_next, "matched": matched,
                   "effect": round(matched / in_next, 4) if in_next else None,
                   "rule_drops": {"issues": len(drops), "saved": round(sum(d["cost"] for d in drops), 4),
                                  "missed": sum(d["missed"] for d in drops)},
                   "escapes": len(esc), "escape_prefixes": dict(sorted(prefixes.items())), "flags": []}
            if len(ran) < m["min_issues"]:
                row["flags"].append(SAMPLE_SHORT)
            else:
                if in_next and matched == 0 and (
                        (row["cost_share"] or 0) >= m["drop_saved_share"] or matched / in_next < m["drop_effect_below"]):
                    row["flags"].append(DROP)
                if row["retry_share"] >= m["retry_share"]:
                    row["flags"].append(RETRY)
            if len(esc) >= m["add_escapes"] and max(prefixes.values() or [0]) >= m["add_same_prefix"]:
                row["flags"].append(ADD)               # escapes count Issues of the window, not the step's runs
            out["steps"].append(row)
    names = {}
    for r in rows:
        c = r["candidate"]
        if isinstance(c, str) and c.strip():
            names.setdefault(c.strip(), []).append(r["issue"])
    out["template_candidates"] = [{"name": n, "issues": sorted(i)} for n, i in sorted(names.items())
                                  if len(i) >= m["template_candidate"]]
    return out


def engine_level(per_repo, rule):
    """{(template, step, flag)} flagged in rule methods.engine_level_repos repositories or more (§3.4) — and each
    repository's flagged rows get `engine_level` (the flags that are the engine's). Pure; changes the rows in place."""
    need = rule["methods"]["engine_level_repos"]
    seen = {}
    for repo, st in per_repo.items():
        for r in st["steps"]:
            for f in r["flags"]:
                if f in FLAGS:
                    seen.setdefault((r["template"], r["step"], f), set()).add(repo)
    level = {k for k, v in seen.items() if len(v) >= need}
    for st in per_repo.values():
        for r in st["steps"]:
            r["engine_level"] = sorted(f for f in r["flags"] if (r["template"], r["step"], f) in level)
            r["apply"] = {f: ("engine" if f in r["engine_level"] else APPLY[f]) for f in r["flags"] if f in FLAGS}
    return level


def load_rule():
    return healthmod.load_rule()


# --- 1.4.0 H1-7: engine.py metrics methods ------------------------------------------------------------------------------

FLAG_LABEL = {DROP: "빼기 후보", ADD: "더하기 후보", RETRY: "재시도 많음", SAMPLE_SHORT: "표본 부족"}
APPLY_LABEL = {"engine": "엔진 수준 (watch / 실험 장부 — 저장소 제안 안 만듦)",
               P1_UNSUPPORTED: "p1-unsupported (제안 이슈만 — 사람 판단)", P1_OVERRIDE: "P1 덮어쓰기 PR (P1 합친 뒤)",
               None: "보고만"}


def report(records, repos=None, since=None, until=None, today=None, rule=None):
    """{format, kind methods, today, records, repos: {repo: stats}, engine_level: [[template, step, flag]]} — every
    repository of the records unless `repos` (the engine-level judgment needs them all: --repo narrows the output, the
    judgment still reads every repository)."""
    rule = rule or load_rule()
    today = today or datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%d")
    per = {r: stats(issue_rows(records, r, since, until), rule, today) for r in measure.repos_of(records)}
    level = engine_level(per, rule)
    shown = {r: per[r] for r in (repos or sorted(per)) if r in per}
    missing = [r for r in repos or () if r not in per]
    if missing:
        raise measure.MeasureError(f"no records of {', '.join(missing)} under {records}")
    return {"format": FORMAT, "kind": "methods", "today": today, "records": records, "since": since, "until": until,
            "repos": shown, "engine_level": sorted([list(k) for k in level])}


# --- 1.4.0 merge 2 H1-11: the method ledger and the follow-up ------------------------------------------------------

EVOLVE_DIR = "evolve"                       # evolvesig.EVOLVE_DIR (the engine home's evolve folder — test_methodstats)
LEDGER = "method-ledger.jsonl"
LEDGER_MAX_BYTES = 16 * 1024 * 1024
PROPOSED, MERGED, CLOSED = "proposed", "merged", "closed"
WAITING, MET, NOT_MET = "waiting", "met", "not-met"
REVERT = "revert-candidate"


def ledger_path(home, repo):
    owner, name = pathsmod.split_repo(repo)
    return os.path.join(home, EVOLVE_DIR, owner, name, LEDGER)


def append_ledger(home, repo, line):
    path = ledger_path(home, repo)
    os.makedirs(home, mode=0o700, exist_ok=True)
    fsafe.make_dirs(os.path.dirname(path), root=home)
    fsafe.append_line(path, json.dumps(dict(line, format=FORMAT), ensure_ascii=False, sort_keys=True), root=home)


def read_ledger(home, repo):
    """{proposal key (run:id): entry} — each `proposed` line with the last `merged` / `closed` line of its PR."""
    try:
        data = fsafe.read_bytes(ledger_path(home, repo), root=home, max_bytes=LEDGER_MAX_BYTES)
    except FileNotFoundError:
        return {}
    out, by_pr = {}, {}
    for raw in data.decode("utf-8", errors="replace").split("\n"):
        try:
            l = json.loads(raw) if raw.strip() else None
        except ValueError:
            continue
        if not isinstance(l, dict) or not isinstance(l.get("pr"), int):
            continue
        if l.get("event") == PROPOSED and isinstance(l.get("id"), str):
            key = f"{l.get('run')}:{l['id']}"
            out[key] = dict(l, state="open", merged_at=None, merge_sha=None)
            by_pr.setdefault(l["pr"], []).append(key)
        elif l.get("event") in (MERGED, CLOSED):
            for key in by_pr.get(l["pr"], ()):
                out[key].update(state=l["event"], merged_at=l.get("merged_at"), merge_sha=l.get("merge_sha"))
    return out


def record_proposed(home, repo, run, pr, props):
    """evolve pr (1.4.0 merge 2 H1-11): one `proposed` line per applied `method` proposal of the opened PR."""
    n = 0
    for p in props:
        if p.get("kind") != "method" or p.get("unsupported"):
            continue
        entries = (p.get("override") or {}).get("entries") or ()
        append_ledger(home, repo, {"event": PROPOSED, "run": int(run), "pr": int(pr), "id": p.get("id"),
                                   "entries": [e.get("id") for e in entries], "targets": [e.get("target") for e in entries],
                                   "evidence": list(p.get("evidence") or ()), "prediction": p.get("prediction"),
                                   "at": store.now_ts()})
        n += 1
    return n


def read_pr_states(gh, home, repo, ledger):
    """--github: the state of each open ledger PR (gh pr view, read only) — a `merged` / `closed` line when it
    changed. A PR GitHub does not answer stays open (never a guess)."""
    for pr in sorted({e["pr"] for e in ledger.values() if e["state"] == "open"}):
        try:
            got = json.loads(gh.call("pr", "view", str(pr), "--repo", repo, "--json", "state,mergedAt,mergeCommit")
                             or "{}")
        except (githubmod.GhError, ValueError, OSError):
            continue
        state = str(got.get("state") or "").upper()
        if state not in ("MERGED", "CLOSED"):
            continue
        line = {"event": MERGED if state == "MERGED" else CLOSED, "pr": pr, "at": store.now_ts(),
                "merged_at": got.get("mergedAt"), "merge_sha": (got.get("mergeCommit") or {}).get("oid")}
        append_ledger(home, repo, line)
        for e in ledger.values():
            if e["pr"] == pr:
                e.update(state=line["event"], merged_at=line["merged_at"], merge_sha=line["merge_sha"])
    return ledger


def _target_of(entry):
    """(template, step) of the first method:<template>:<step>:<flag> evidence id, or (None, None)."""
    for e in entry.get("evidence") or ():
        parts = str(e).split(":")
        if len(parts) == 4 and parts[0] == "method" and parts[1] != "new-template":
            return parts[1], parts[2]
    return None, None


def _side(rows, step):
    ran = [r for r in rows if step in r["steps"]]
    cost = sum(r["cost"] or 0.0 for r in rows)
    return {"issues": len(rows), "escapes": sum(1 for r in rows if any(e["step"] == step for e in r["escapes"])),
            "retry_share": round(sum(1 for r in ran if r["steps"][step]["attempts"] > 1) / len(ran), 4) if ran else None,
            "cost_share": round(sum(r["step_cost"].get(step, 0.0) for r in ran) / cost, 4) if cost else None}


def followup(entry, rows, n):
    """The follow-up of one ledger entry over a repository's issue rows (pure): before / after the merge, the status."""
    template, step = _target_of(entry)
    out = {"id": entry["id"], "run": entry.get("run"), "pr": entry["pr"], "state": entry["state"],
           "template": template, "step": step, "prediction": entry.get("prediction"), "before": None, "after": None,
           "status": None, "flags": []}
    if entry["state"] != MERGED or not entry.get("merged_at") or template is None:
        out["status"] = entry["state"] if entry["state"] != MERGED else WAITING
        return out
    mine = sorted((r for r in rows if r["template"] == template), key=lambda r: r["at"])
    at = str(entry["merged_at"])
    before = [r for r in mine if r["at"] < at][-n:]
    after = [r for r in mine if r["at"] >= at][:n]
    out["before"], out["after"] = _side(before, step), _side(after, step)
    if len(after) < n:
        out["status"] = f"{WAITING} {len(after)}/{n}"
        return out
    b, a = out["before"]["escapes"], out["after"]["escapes"]
    want = (entry.get("prediction") or {}).get("escapes_fewer")
    out["status"] = MET if a <= b and (not isinstance(want, int) or b - a >= want) else NOT_MET
    if a > b:
        out["flags"].append(REVERT)
    return out


def followup_report(records, home, repos, rule=None, make_gh=None):
    """`metrics methods --followup`: {repo: [followup rows]} — with `make_gh` (--github) the PR states read first."""
    rule = rule or load_rule()
    n = rule["methods"]["followup_issues"]
    out = {}
    for repo in repos:
        ledger = read_ledger(home, repo)
        if make_gh is not None and ledger:
            ledger = read_pr_states(make_gh(repo), home, repo, ledger)
        rows = issue_rows(records, repo) if ledger and repo in measure.repos_of(records) else []
        out[repo] = [followup(e, rows, n) for _, e in sorted(ledger.items())]
    return {"followup_issues": n, "repos": out}


FOLLOWUP_LABEL = {MET: "예상 충족", NOT_MET: "예상 못 미침", "open": "PR 열림", CLOSED: "머지 없이 닫힘"}


def followup_markdown(rep):
    lines = [f"## 방법론 변경 사후 대조 (method-ledger, 머지 뒤 {rep['followup_issues']}이슈 — 1.4.0 H1-11)", ""]
    for repo, rows in rep["repos"].items():
        lines += [f"### {repo}", "", "| 제안 | PR | 대상 | 예상 | 전 탈출 | 뒤 탈출 | 상태 |", "|---|---|---|---|---|---|---|"]
        for r in rows:
            st = str(r["status"])
            lines.append(f"| `{r['id']}` (#{r['run']}) | #{r['pr']} | {r['template'] or '—'}/{r['step'] or '—'} | "
                         f"{((r['prediction'] or {}).get('text') or '—')[:80]} | "
                         f"{(r['before'] or {}).get('escapes', '—')} | {(r['after'] or {}).get('escapes', '—')} | "
                         f"{FOLLOWUP_LABEL.get(st, st)}" + (" · 되돌림 후보" if REVERT in r["flags"] else "") + " |")
        if not rows:
            lines.append("| — | 장부에 방법론 제안 없음 | | | | | |")
        lines.append("")
    return "\n".join(lines)


def _pct(x):
    return measure.NONE if x is None else f"{100 * x:.0f}%"


def to_markdown(rep):
    lines = [f"# 방법론 통계 — 템플릿 × 단계 (1.4.0 H1, {rep['today']})", "",
             f"기록 `{rep['records']}` · 기간 {rep['since'] or '처음'} ~ {rep['until'] or '끝'} · 창: 템플릿별 90일 또는 "
             "최근 30이슈 · 읽기 전용 (판정은 사람·evolve)", ""]
    if rep["engine_level"]:
        lines += ["엔진 수준 (저장소 2곳 이상 같은 표시 — 저장소 제안 대신 watch / 실험 장부): "
                  + ", ".join(f"{t}/{s} {FLAG_LABEL.get(f, f)}" for t, s, f in rep["engine_level"]), ""]
    for repo, st in rep["repos"].items():
        lines += [f"## {repo}", "", "| 템플릿 | 이슈 | 비용 | 기간 |", "|---|---|---|---|"]
        for t, v in st["templates"].items():
            lines.append(f"| {t} | {v['issues']} | ${v['cost']:.2f} | {v['from']} ~ {v['to']} |")
        flagged = [r for r in st["steps"] if any(f in FLAGS for f in r["flags"])]
        lines += ["", "| 템플릿 | 단계 | 이슈 | 재시도 | 되돌아감 | 비용 몫 | 지적→변경 | 규칙 생략 놓침 | 탈출 | 표시 | 적용 |",
                  "|---|---|---|---|---|---|---|---|---|---|---|"]
        for r in flagged:
            eff = measure.NONE if r["effect"] is None else f"{r['matched']}/{r['in_next']}"
            drop = f"{r['rule_drops']['missed']} ({r['rule_drops']['issues']}건)" if r["rule_drops"]["issues"] \
                else measure.NONE
            lines.append(f"| {r['template']} | {r['step']} | {r['issues']} | {_pct(r['retry_share'])} | {r['returns']} | "
                         f"{_pct(r['cost_share'])} | {eff} | {drop} | {r['escapes']} | "
                         + ", ".join(FLAG_LABEL[f] for f in r["flags"] if f in FLAGS) + " | "
                         + "; ".join(APPLY_LABEL[(r.get('apply') or {}).get(f)] for f in r["flags"] if f in FLAGS)
                         + " |")
        if not flagged:
            lines.append("| — | 표시된 단계 없음 | | | | | | | | | |")
        short = sorted({(r["template"], r["step"]) for r in st["steps"] if SAMPLE_SHORT in r["flags"]})
        if short:
            lines += ["", f"표본 부족 (이슈 < {load_rule()['methods']['min_issues']}, 보고만): "
                      + ", ".join(f"{t}/{s}" for t, s in short)]
        if st["template_candidates"]:
            lines += ["", "반복된 새 템플릿 후보: " + ", ".join(f"`{c['name']}` (#{', #'.join(map(str, c['issues']))})"
                                                       for c in st["template_candidates"])]
        lines += ["", f"방법(features.methods) 이 기록된 이슈: {st['methods']['issues']} (방법별 결과는 방법마다 "
                  f"{st['methods']['min']}건부터)", ""]
    lines += ["정의: 재시도 = 시도 2회 이상인 이슈 비율(digest). 지적→변경 = 그 단계 지적 파일을 다음 developer 시도가 바꾼 수 / "
              "다음 시도가 있는 지적 수. 규칙 생략 놓침 = 지금 단계 선택 규칙이 그 단계를 뺐다면 놓쳤을 지적(stages simulate). "
              "탈출 = done-gate·PR 리뷰·새 댓글 뒤 그 단계로 되돌린 이슈. 빼기 = p1-unsupported (12-09 H-12: P1 은 더 엄격한 "
              "쪽만), 더하기 = P1 덮어쓰기.", ""]
    return "\n".join(lines)


def run_cli(args, environ, out):
    """engine.py metrics methods: exit 0, refused (MeasureError) otherwise."""
    for flag, name in ((args.git, "--git"), (args.ref, "--ref"), (args.replay, "--replay"),
                       (args.aftermath, "--aftermath"), (getattr(args, "health", None), "--health"),
                       (args.github and not getattr(args, "followup", False), "--github without --followup"),
                       (args.window_days, "--window-days")):
        if flag:
            raise measure.MeasureError(f"{name} does not belong to `metrics methods`")
    records = os.path.abspath(os.path.expanduser(args.records)) if args.records else measure.default_records(environ)
    rep = report(records, repos=args.repo, since=args.since, until=args.until)
    md = to_markdown(rep)
    if getattr(args, "followup", False):                       # 1.4.0 merge 2 H1-11
        fu = followup_report(records, pathsmod.engine_home(environ), args.repo or sorted(rep["repos"]),
                             make_gh=(lambda r: githubmod.Gh(r, env=environ)) if args.github else None)
        rep["followup"] = fu
        md += "\n" + followup_markdown(fu)
    for p, text in ((args.json, json.dumps(rep, ensure_ascii=False, indent=1) + "\n"), (args.md, md)):
        if p:
            measure._write(p, text, records)
    if not args.md and not args.json:
        out.write(md)
    else:
        n = sum(1 for st in rep["repos"].values() for r in st["steps"] if any(f in FLAGS for f in r["flags"]))
        out.write(f"metrics methods: {len(rep['repos'])} repositories, {n} flagged steps, engine level "
                  f"{len(rep['engine_level'])}\n")
    return 0
