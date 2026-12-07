"""`engine.py stages simulate` — the step selection rules (policy.stages, 1.2.0 L4) applied to the past Issues of the
engine records (plan-4-5 §3.2 L4). Read only: it opens the records for reading and writes nothing but the --md / --json
files it is given (never under the records folder). No engine judgment reads it.

For each Issue folder metrics reads (measure.scan: no running or rolled-back folder):
  analysis   the last plan attempt's in/leader-input.json plan_gate.analysis (none on an early engine — its rules are
             then unknown and keep the step)
  change     facts.changed_files of the attempt that ended last (the branch against its base; the Issue's own
             docs/specs/<N>/ is left out by select)
  templates  the plugin template of the template the Issue ran (state.procedure.template), and every earlier one of
             its procedure-written lines (a template the Issue left: only the template rules are asked)
and select(template, analysis, change) — the steps it would drop. For a dropped step that ran: its attempts, its cost
(Σ facts.session.cost_usd), its block verdicts and **missed** = its findings whose file the next developer attempt
changed (measure._review_effect, M1's 'findings → change'); a step without findings (an author step) has none to miss.
A template a template rule excludes: the cost of the steps that ran only in it.

Savings are the direct cost of the dropped sessions; what they caused after them (a back-to, a developer attempt)
and what a missed finding would have cost later are not counted.
"""

import json
import os
import re

from . import codes, defaults, measure
from .policy import stages

FORMAT = 1
TEMPLATES_DIR = os.path.join(measure.ENGINE_DIR, "data", "templates")
GROUPS = ("all", "new")
_NAME = re.compile(r"\A[a-z0-9][a-z0-9-]*\Z")
GROUP_TEXT = {"all": "전체", "new": f"엔진 {'.'.join(map(str, measure.NEW_ENGINE))}+"}


def _template(name):
    """The plugin template `name` (data/templates/<name>.json), None when there is none (the start procedure, a name
    that is not a plain template name)."""
    if not isinstance(name, str) or not _NAME.match(name):
        return None
    path = os.path.join(TEMPLATES_DIR, f"{name}.json")
    if not os.path.isfile(path):
        return None
    with open(path, encoding="utf-8") as fh:
        return json.load(fh)


def _analysis(attempts):
    return next((a for a in measure._plan_analyses(attempts) if a is not None), None)


def _change(attempts):
    last = None
    for a in attempts:
        f = a["facts"] or {}
        rows = f.get("changed_files")
        if isinstance(rows, list) and isinstance(f.get("ended_at"), str) and (last is None or f["ended_at"] > last[0]):
            last = (f["ended_at"], [r for r in rows if isinstance(r, dict)])
    return None if last is None else last[1]


def _templates_run(issue_dir):
    log, _ = measure._lines(os.path.join(issue_dir, "log.jsonl"))
    out = []
    for l in log:
        if l.get("event") == codes.LogEvent.PROCEDURE_WRITTEN.value:
            origin = (l.get("data") or {}).get("origin") or {}
            name = origin.get("template") if isinstance(origin, dict) else None
            if isinstance(name, str) and name not in out:      # the start procedure has no template file
                out.append(name)
    return out


def _step_runs(attempts, step):
    runs = [a for a in attempts if a["where"] == "runs" and a["step"] == step]
    cost = sum(measure._num(((a["facts"] or {}).get("session") or {}).get("cost_usd")) or 0.0 for a in runs)
    return len(runs), round(cost, 6)


def simulate_issue(issue_dir, facts):
    """The simulation row of one Issue (facts = measure.issue_facts)."""
    attempts = measure._attempts(issue_dir)
    analysis = _analysis(attempts)
    change = _change(attempts)
    own = defaults.SPECS_DIR.replace("{issue}", str(facts["issue"])) + "/"
    row = {"repo": facts["repo"], "issue": facts["issue"], "version": facts["version"], "outcome": facts["outcome"],
           "template": facts["template"], "size": (analysis or {}).get("size"), "changes": (analysis or {}).get("changes"),
           "analysis": analysis is not None, "change": None if change is None else len(
               [c for c in change if not str(c.get("path")).startswith(own)]),
           "cost": facts["cost"]["total"], "skipped": None, "dropped": [], "unknown": [], "excluded": []}
    t = _template(facts["template"])
    if t is None:
        row["skipped"] = f"no plugin template {facts['template']!r}"
        return row
    steps, reasons = stages.select(t, analysis, change, issue=facts["issue"])
    if steps is None:
        row["skipped"] = f"the template it ran is excluded ({reasons[-1]['rule']})"
        return row
    gone = {}
    for r in reasons:
        if "step" in r and r["action"] == stages.DROP:
            gone.setdefault(r["step"], []).append(r["rule"])
    effect = measure._review_effect(attempts, steps=tuple(gone))
    for step, rules in gone.items():
        n, cost = _step_runs(attempts, step)
        e = effect.get(step) or {}
        row["dropped"].append({"step": step, "rules": rules, "attempts": n, "cost": cost,
                               "blocks": (facts["verdicts"].get(step) or {}).get("block", 0),
                               "findings": e.get("findings", 0), "missed": e.get("matched", 0),
                               "missed_by_severity": {k: v[1] for k, v in (e.get("by_severity") or {}).items() if v[1]}})
    row["unknown"] = sorted({r["rule"] for r in reasons if r["value"] is None})
    for name in _templates_run(issue_dir):
        if name == facts["template"]:
            continue
        other = _template(name)
        if other is None:
            continue
        got, why = stages.select(other, analysis, change, issue=facts["issue"])
        if got is None:
            only = [s["id"] for s in other["steps"] if s["id"] not in {x["id"] for x in t["steps"]}]
            cost = sum(_step_runs(attempts, s)[1] for s in only)
            row["excluded"].append({"template": name, "rule": why[-1]["rule"], "steps": only, "cost": round(cost, 6)})
    return row


def _new(row):
    v = measure.version_key(row["version"] or "")
    return v is not None and v >= measure.NEW_ENGINE


def _sum(rows):
    """The totals of a group of rows: by step, by rule, the cost."""
    by_step, by_rule = {}, {}
    total = saved = 0.0
    for row in rows:
        total += row["cost"] or 0.0
        for d in row["dropped"]:
            for key, table in [(d["step"], by_step)] + [(rule, by_rule) for rule in d["rules"]]:
                x = table.setdefault(key, {"issues": 0, "ran": 0, "attempts": 0, "cost": 0.0, "blocks": 0,
                                           "findings": 0, "missed": 0, "missed_issues": []})
                x["issues"] += 1
                x["ran"] += 1 if d["attempts"] else 0
                x["attempts"] += d["attempts"]
                x["cost"] = round(x["cost"] + d["cost"], 6)
                x["blocks"] += d["blocks"]
                x["findings"] += d["findings"]
                x["missed"] += d["missed"]
                if d["missed"]:
                    x["missed_issues"].append({"repo": row["repo"], "issue": row["issue"], "step": d["step"],
                                               "missed": d["missed"], "findings": d["findings"],
                                               "by_severity": d["missed_by_severity"]})
            saved += d["cost"]
        for e in row["excluded"]:
            x = by_rule.setdefault(e["rule"], {"issues": 0, "ran": 0, "attempts": 0, "cost": 0.0, "blocks": 0,
                                               "findings": 0, "missed": 0, "missed_issues": []})
            x["issues"] += 1
            x["cost"] = round(x["cost"] + e["cost"], 6)
            saved += e["cost"]
    unknown = {}
    for row in rows:
        for rule in row["unknown"]:
            unknown[rule] = unknown.get(rule, 0) + 1
    return {"issues": len(rows), "with_drops": sum(1 for r in rows if r["dropped"] or r["excluded"]),
            "cost": round(total, 4), "saved": round(saved, 4),
            "saved_ratio": round(saved / total, 4) if total else None,
            "by_step": dict(sorted(by_step.items())), "by_rule": dict(sorted(by_rule.items())),
            "unknown_by_rule": dict(sorted(unknown.items())),
            "excluded": [dict(e, repo=r["repo"], issue=r["issue"]) for r in rows for e in r["excluded"]]}


def report(scanned, *, records, since=None, until=None):
    """{format, records, window, rules, repos: {repo: {rows, skipped, groups: {all, new}}}, groups}."""
    rep = {"format": FORMAT, "records": records, "window": {"since": since, "until": until},
           "rules": [r["id"] for r in stages.table()["rules"]] + [r["id"] for r in stages.table()["template_rules"]],
           "repos": {}}
    every = []
    for repo, r in scanned.items():
        owner, name = repo.split("/", 1)
        rows = [simulate_issue(os.path.join(records, owner, name, str(f["issue"])), f)
                for f in sorted(r["issues"], key=lambda f: f["issue"])]
        live = [x for x in rows if not x["skipped"]]
        every += live
        rep["repos"][repo] = {"rows": rows, "skipped": [{"issue": x["issue"], "why": x["skipped"]} for x in rows
                                                        if x["skipped"]],
                              "groups": {"all": _sum(live), "new": _sum([x for x in live if _new(x)])}}
    rep["groups"] = {"all": _sum(every), "new": _sum([x for x in every if _new(x)])}
    return rep


def _money(x):
    return "없음" if x is None else f"${x:.2f}"


def _pct(x):
    return "없음" if x is None else f"{x * 100:.1f}%"


def to_markdown(rep):
    lines = ["# stages simulate — 단계 선택 규칙(policy.stages)을 과거 이슈에 적용", "",
             f"- 기록: `{rep['records']}` · 기간: {rep['window']['since'] or '처음'} ~ {rep['window']['until'] or '끝'}",
             f"- 규칙: {', '.join(rep['rules'])} (data/policy/stage-select.json)",
             "- 절약 = 빠졌을 단계 세션의 직접 비용(facts.session.cost_usd 합). 그 단계가 일으킨 back-to·developer "
             "재시도, 놓친 지적의 나중 비용은 세지 않음.",
             "- 놓침 = 빠졌을 단계의 지적(findings[].file) 중 다음 developer 시도가 그 파일을 바꾼 수(M1 review-effect 계산).",
             "- 모름 = 분석 필드나 변경을 몰라 단계를 남긴 이슈 수(규칙별).",
             "- 단계 표·절약은 단계를 한 번만 센다. 규칙 표는 규칙마다 따로 센다(한 단계를 두 규칙이 빼면 두 규칙 모두에).", ""]
    for key in GROUPS:
        g = rep["groups"][key]
        lines += [f"## {GROUP_TEXT[key]}", "",
                  f"이슈 {g['issues']} · 빠짐 있는 이슈 {g['with_drops']} · 비용 {_money(g['cost'])} · 절약 "
                  f"{_money(g['saved'])} ({_pct(g['saved_ratio'])})", "",
                  "| 단계 | 빠짐 이슈 | 실제로 돈 이슈 | 시도 | 절약 | block | 지적 | 놓침 |", "|---|---|---|---|---|---|---|---|"]
        for step, x in g["by_step"].items():
            lines.append(f"| {step} | {x['issues']} | {x['ran']} | {x['attempts']} | {_money(x['cost'])} | {x['blocks']} "
                         f"| {x['findings']} | {x['missed']} |")
        lines += ["", "| 규칙 | 빠짐(단계×이슈, 템플릿 규칙은 이슈) | 절약 | 지적 | 놓침 | 모름(이슈) |", "|---|---|---|---|---|---|"]
        for rule in rep["rules"] + [k for k in g["by_rule"] if k not in rep["rules"]]:
            x = g["by_rule"].get(rule)
            u = g["unknown_by_rule"].get(rule, 0)
            if x is None:
                lines.append(f"| {rule} | 0 | $0.00 | 0 | 0 | {u} |")
            else:
                lines.append(f"| {rule} | {x['issues']} | {_money(x['cost'])} | {x['findings']} | {x['missed']} | {u} |")
        missed = [m for x in g["by_rule"].values() for m in x["missed_issues"]]
        if missed:
            lines += ["", "놓침이 있는 규칙:", "", "| 규칙 | 저장소 | 이슈 | 단계 | 놓침/지적 | 심각도별 놓침 |", "|---|---|---|---|---|---|"]
            for rule, x in g["by_rule"].items():
                for m in x["missed_issues"]:
                    sev = ", ".join(f"{k} {v}" for k, v in sorted(m["by_severity"].items())) or "없음"
                    lines.append(f"| {rule} | {m['repo']} | #{m['issue']} | {m['step']} | {m['missed']}/{m['findings']} "
                                 f"| {sev} |")
        if g["excluded"]:
            lines += ["", "템플릿 제외:", "", "| 저장소 | 이슈 | 템플릿 | 규칙 | 그 템플릿에만 있던 단계 | 비용 |", "|---|---|---|---|---|---|"]
            for e in g["excluded"]:
                lines.append(f"| {e['repo']} | #{e['issue']} | {e['template']} | {e['rule']} | {', '.join(e['steps'])} "
                             f"| {_money(e['cost'])} |")
        lines.append("")
    lines += ["## 이슈별", "", "| 저장소 | 이슈 | 버전 | 템플릿 | size | changes | 변경 파일 | 빠졌을 단계(규칙) | 절약 | 놓침 | 모름 |",
              "|---|---|---|---|---|---|---|---|---|---|---|"]
    for repo, r in rep["repos"].items():
        for row in r["rows"]:
            if row["skipped"]:
                lines.append(f"| {repo} | #{row['issue']} | {row['version']} | {row['template']} | — | — | — | "
                             f"건너뜀: {row['skipped']} | — | — | — |")
                continue
            gone = ", ".join(f"{d['step']}({' · '.join(d['rules'])})" for d in row["dropped"])
            gone += "".join(f"; 템플릿 {e['template']} 제외({e['rule']})" for e in row["excluded"])
            saved = sum(d["cost"] for d in row["dropped"]) + sum(e["cost"] for e in row["excluded"])
            lines.append(f"| {repo} | #{row['issue']} | {row['version']} | {row['template']} | {row['size'] or '없음'} | "
                         f"{row['changes'] or '없음'} | {'없음' if row['change'] is None else row['change']} | "
                         f"{gone or '없음'} | {_money(saved)} | {sum(d['missed'] for d in row['dropped'])} | "
                         f"{', '.join(row['unknown']) or '없음'} |")
    return "\n".join(lines) + "\n"


def add_parsers(sub, repo_type, parser_class):
    """engine.py stages simulate (cli registers; the parsing stays here with the command)."""
    st = sub.add_parser("stages", help="1.2.0 L4: the step selection rules (policy.stages)").add_subparsers(
        dest="action", required=True, parser_class=parser_class)
    x = st.add_parser("simulate", allow_abbrev=False,
                      help="the step selection rules applied to the past Issues of the records: the steps they would "
                           "drop, the cost saved and the findings of those steps that led to a change (read only)")
    x.add_argument("--records", metavar="DIR", help="the records folder (default: <engine home>/records)")
    x.add_argument("--repo", action="append", type=repo_type, help="owner/name (one each; default: every repository)")
    x.add_argument("--since", metavar="YYYY-MM-DD", help="Issues started on or after this day (state.created_at)")
    x.add_argument("--until", metavar="YYYY-MM-DD", help="Issues started on or before this day")
    x.add_argument("--md", metavar="OUT", help="write the markdown report here")
    x.add_argument("--json", metavar="OUT", help="write the JSON report here (`-` = standard output)")
    return st


def run_cli(args, environ, out):
    """engine.py stages simulate: exit 0, or measure.MeasureError (cli: refused, exit 4)."""
    records = os.path.abspath(os.path.expanduser(args.records)) if args.records else measure.default_records(environ)
    scanned = measure.scan(records, repos=args.repo, since=args.since, until=args.until)
    rep = report(scanned, records=records, since=args.since, until=args.until)
    if args.json == "-":
        out.write(json.dumps(rep, ensure_ascii=False, indent=1) + "\n")
    elif args.json:
        measure._write(args.json, json.dumps(rep, ensure_ascii=False, indent=1) + "\n", records)
    if args.md:
        measure._write(args.md, to_markdown(rep), records)
    if args.json != "-":
        g = rep["groups"]["all"]
        out.write(f"{g['issues']} Issue(s), {g['with_drops']} with a dropped step, saved {_money(g['saved'])} of "
                  f"{_money(g['cost'])} ({_pct(g['saved_ratio'])}), missed "
                  f"{sum(x['missed'] for x in g['by_step'].values())}\n")
    return 0
