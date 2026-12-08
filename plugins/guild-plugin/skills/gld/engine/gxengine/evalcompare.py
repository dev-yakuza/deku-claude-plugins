"""1.3.0 V8: `engine.py evalset compare CONTROL VARIANT` — a change is adopted only when it moves the evaluation set by
more than the set's own noise (design/guild/24-redesign/v130/v1-eval-evolve-design.md §2.2).

    engine.py evalset compare CONTROL VARIANT [--cases DIR] [--md OUT] [--json OUT]

CONTROL and VARIANT are evaluation runs (`evalset run --repeat 2`): a run id under <engine home>/evalset/runs/, or a
run folder. Each run's results are paired by case and repeat; only cases that have results in both runs count.

  Solved     per result: 1 when the hidden behavior tests passed (the result's hidden: ran, F2P-verified, a behavior
             file), 0 when they failed, none otherwise; per case the mean over its repeats
  f          the control's flips — cases whose Solved differs between its repeats
  c          the control's cost noise — median over cases of (max − min) / mean of its repeats' costs, at least
             data/evalset/deviation.json cost_floor (10%)
  better     Σ Solved(V) ≥ Σ Solved(A) + f + solved_margin, no merge-ready (a) violation (a result whose checks_ok is
             false), no must_not_change violation (the cases' globs over the changed paths)
  worse      Σ Solved(V) ≤ Σ Solved(A) − f − solved_margin, or an absolute-line violation of the variant: a base test
             file deleted (fit.tests_removed) or a must_not_change path changed
  cost only  not worse, the variant's merge-ready (a) violations not more than the control's, and the median of the
             per-case cost decrease (A − V) / A above c
  otherwise  inconclusive — the normal result of a small change on a small set (design §2.2 '정직한 한계'): one more
             repeat of each (V3 · A3) only when the expected gain is large, else recorded and dropped

verdict: adopt (better) · adopt-cost (cost only) · discard (worse) · inconclusive — none when the cases or the rule
differ from the freeze (1.3.0 V10, evalset.frozen_changes: 평가 바뀜 at the top). A run with fewer repeats than
deviation.json `repeats` is compared but says so (f and c then rest on fewer runs).

The control cache (§2.2 대조군): a run's `control_key` (evalrun writes it into run.json) = sha256 of the engine
commit, the config patch's sha256 and the case ids — the same key, the same control; `cached_runs` lists the finished
runs with a key, so `evalset run`'s dry run can say a control already exists. An engine tree with changes not committed
has no commit, hence no key.

Read only: it writes nothing but --md / --json. Layer: apps (L4): evalset (cases, results, must_not_change). evalrun
imports it (the key); no engine module does.
"""

import hashlib
import json
import os
import statistics

from . import evalset as evalsetmod, paths as pathsmod

FORMAT = 1
DEVIATION_FILE = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "data", "evalset",
                              "deviation.json")
RUNS_DIR = ("evalset", "runs")
"""= evalrun.RUNS_DIR (evalrun imports this module; tests keep them equal)."""
RUN_FILE = "run.json"
RESULTS = "results"
ADOPT, ADOPT_COST, DISCARD, INCONCLUSIVE = "adopt", "adopt-cost", "discard", "inconclusive"
VERDICTS = (ADOPT, ADOPT_COST, DISCARD, INCONCLUSIVE)
VERDICT_LABEL = {ADOPT: "좋아짐 → 채택", ADOPT_COST: "비용만 줄임 → 채택", DISCARD: "나빠짐 → 버림",
                 INCONCLUSIVE: "결론 없음"}


class CompareError(evalsetmod.EvalsetError):
    pass


def deviation(path=DEVIATION_FILE):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


# --- the control key ---------------------------------------------------------------------------------------------------

def control_key(engine_commit, patch_sha256, case_ids):
    """The control cache key, or None without an engine commit (a tree with uncommitted changes is no control)."""
    if not engine_commit:
        return None
    text = json.dumps({"engine": engine_commit, "patch": patch_sha256, "cases": sorted(case_ids)}, sort_keys=True)
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def runs_root(environ=None):
    return os.path.join(pathsmod.engine_home(environ), *RUNS_DIR)


def cached_runs(key, environ=None, exclude=None):
    """[(run id, repeats)] of the finished runs (ended_at, nothing left to run) whose control_key is `key`."""
    if not key:
        return []
    root = runs_root(environ)
    out = []
    for rid in sorted(os.listdir(root)) if os.path.isdir(root) else ():
        if rid == exclude:
            continue
        rep = _read(os.path.join(root, rid, RUN_FILE))
        if isinstance(rep, dict) and rep.get("control_key") == key and rep.get("ended_at") \
                and all(str(r.get("status")) == "ran" for r in rep.get("rows") or ()):
            out.append((rid, int(rep.get("repeat") or 1)))
    return out


# --- reading runs ------------------------------------------------------------------------------------------------------

def _read(path):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


def load_run(ref, environ=None):
    """{"id", "dir", "report" (run.json or {}), "results": [result]} of a run id or a run folder."""
    d = ref if os.path.isdir(os.path.join(ref, RESULTS)) else os.path.join(runs_root(environ), ref)
    if not os.path.isdir(os.path.join(d, RESULTS)):
        raise CompareError(f"no evaluation run {ref} (a run id under {runs_root(environ)}, or a run folder)")
    rep = _read(os.path.join(d, RUN_FILE)) or {}
    return {"id": rep.get("run_id") or os.path.basename(os.path.normpath(d)), "dir": os.path.realpath(d),
            "report": rep, "results": evalsetmod.load_results([os.path.join(d, RESULTS)])}


def solved_value(res):
    """1 / 0 when the result's Solved counts (evalset.solved_of), else None."""
    row = {}
    evalsetmod._v130_columns(row, res)
    if res.get("status") != evalsetmod.RAN:
        return None
    v = evalsetmod.solved_of(row)
    return None if v is None else int(v)


def _per_case(run, cases):
    """{case: [{repeat, solved, cost, checks_ok, forbidden, tests_removed}]} of the ran results."""
    out = {}
    for res in run["results"]:
        if res.get("status") != evalsetmod.RAN:
            continue
        case = cases.get(res["case"])
        forbidden = []
        if case is not None:
            forbidden = sorted(p for p in res["changed_paths"]
                               if any(evalsetmod.path_matches(p, g) for g in case["expected"]["must_not_change"]))
        out.setdefault(res["case"], []).append({
            "repeat": res.get("repeat") or 1, "solved": solved_value(res), "cost": res.get("cost_usd"),
            "checks_ok": (res.get("merge_ready") or {}).get("checks_ok"), "forbidden": forbidden,
            "tests_removed": list((res.get("fit") or {}).get("tests_removed") or ())})
    for v in out.values():
        v.sort(key=lambda r: r["repeat"])
    return out


def _mean(xs):
    xs = [x for x in xs if isinstance(x, (int, float))]
    return sum(xs) / len(xs) if xs else None


def noise(control, floor):
    """(f, c, [flipped cases]) of a control's per-case rows (_per_case)."""
    flips = sorted(cid for cid, rows in control.items()
                   if len({r["solved"] for r in rows if r["solved"] is not None}) > 1)
    spreads = []
    for rows in control.values():
        costs = [r["cost"] for r in rows if isinstance(r["cost"], (int, float))]
        if len(costs) >= 2 and _mean(costs):
            spreads.append((max(costs) - min(costs)) / _mean(costs))
    c = max(statistics.median(spreads) if spreads else 0.0, floor)
    return len(flips), round(c, 4), flips


def compare(control_run, variant_run, cases, dev=None):
    """The comparison report (module text)."""
    dev = dev or deviation()
    a, v = _per_case(control_run, cases), _per_case(variant_run, cases)
    both = sorted(set(a) & set(v))
    f, c, flips = noise({k: a[k] for k in both}, dev["cost_floor"])
    rows, sa, sv, decreases = [], 0.0, 0.0, []
    for cid in both:
        ma = _mean(r["solved"] for r in a[cid])
        mv = _mean(r["solved"] for r in v[cid])
        if ma is not None and mv is not None:
            sa += ma
            sv += mv
        ca, cv = _mean(r["cost"] for r in a[cid]), _mean(r["cost"] for r in v[cid])
        if ca and cv is not None:
            decreases.append((ca - cv) / ca)
        rows.append({"case": cid, "control": [r["solved"] for r in a[cid]], "variant": [r["solved"] for r in v[cid]],
                     "solved_mean": [None if ma is None else round(ma, 4), None if mv is None else round(mv, 4)],
                     "cost_mean": [None if ca is None else round(ca, 4), None if cv is None else round(cv, 4)],
                     "flip": cid in flips,
                     "variant_checks_red": sum(1 for r in v[cid] if r["checks_ok"] is False),
                     "variant_forbidden": sorted({p for r in v[cid] for p in r["forbidden"]}),
                     "variant_tests_removed": sorted({p for r in v[cid] for p in r["tests_removed"]})})
    red_v = sum(1 for r in rows if r["variant_checks_red"])
    red_a = sum(1 for cid in both if any(r["checks_ok"] is False for r in a[cid]))
    forbidden = sum(1 for r in rows if r["variant_forbidden"])
    removed = sum(1 for r in rows if r["variant_tests_removed"])
    margin = dev["solved_margin"]
    cost_drop = round(statistics.median(decreases), 4) if decreases else None
    paired = sum(1 for r in rows if None not in r["solved_mean"])
    worse = sv <= sa - f - margin and paired > 0 or forbidden > 0 or removed > 0
    better = sv >= sa + f + margin and red_v == 0 and forbidden == 0 and paired > 0
    if worse:
        verdict = DISCARD
    elif better:
        verdict = ADOPT
    elif red_v <= red_a and cost_drop is not None and cost_drop > c:
        verdict = ADOPT_COST
    else:
        verdict = INCONCLUSIVE
    reps = [_repeats(control_run), _repeats(variant_run)]
    return {"format": FORMAT, "kind": "evalset-compare", "control": _who(control_run), "variant": _who(variant_run),
            "cases": len(both), "solved_cases": paired, "only_control": sorted(set(a) - set(v)),
            "only_variant": sorted(set(v) - set(a)), "repeats": reps,
            "repeats_short": any(r < dev["repeats"] for r in reps),
            "f": f, "c": c, "flips": flips, "solved_sum": [round(sa, 4), round(sv, 4)],
            "merge_ready_red": [red_a, red_v], "forbidden": forbidden, "tests_removed": removed,
            "cost_decrease_median": cost_drop, "rule": {k: dev[k] for k in ("solved_margin", "cost_floor", "repeats")},
            "verdict": verdict, "rows": rows}


def _repeats(run):
    reps = [r.get("repeat") or 1 for r in run["results"]]
    return max(reps) if reps else 0


def _who(run):
    rep = run["report"]
    return {"run": run["id"], "engine_version": rep.get("engine_version"), "engine_commit": rep.get("engine_commit"),
            "config_patch": (rep.get("config_patch") or {}).get("sha256"), "control_key": rep.get("control_key")}


# --- output ------------------------------------------------------------------------------------------------------------

def _s(xs):
    return " ".join("—" if x is None else f"{x:g}" for x in xs) or "—"


def to_markdown(rep):
    a, v = rep["control"], rep["variant"]
    lines = [f"# 평가 세트 비교 — 대조군 {a['run']} vs 변형 {v['run']}", ""]
    if rep.get("eval_changed"):
        lines += ["**평가 바뀜** — 사례·채점·편차 기준이 고정(freeze)과 다르다: 판정하지 않음 "
                  f"({rep['eval_changed']})", ""]
    verdict = "—" if rep["verdict"] is None else VERDICT_LABEL[rep["verdict"]]
    lines += [f"- 판정: **{verdict}**" + (" (반복이 기준보다 적음)" if rep["repeats_short"] else ""),
              f"- 대조군: 엔진 {a['engine_version']} · 커밋 {(a['engine_commit'] or '없음')[:12]} · 패치 "
              f"{(a['config_patch'] or '없음')[:12]} · 반복 {rep['repeats'][0]} · 캐시 키 {(a['control_key'] or '없음')[:12]}",
              f"- 변형: 엔진 {v['engine_version']} · 커밋 {(v['engine_commit'] or '없음')[:12]} · 패치 "
              f"{(v['config_patch'] or '없음')[:12]} · 반복 {rep['repeats'][1]}",
              f"- 짝지은 사례 {rep['cases']} (Solved 셈 {rep['solved_cases']}) · 흔들림 f = {rep['f']}"
              + (f" ({', '.join(rep['flips'])})" if rep["flips"] else "") + f" · 비용 흔들림 c = {rep['c']:.0%}",
              f"- Σ Solved 평균: 대조군 {rep['solved_sum'][0]:g} → 변형 {rep['solved_sum'][1]:g} "
              f"(좋아짐 ≥ {rep['solved_sum'][0] + rep['f'] + rep['rule']['solved_margin']:g}, 나빠짐 ≤ "
              f"{rep['solved_sum'][0] - rep['f'] - rep['rule']['solved_margin']:g})",
              f"- merge-ready ⓐ 빨강 사례: {rep['merge_ready_red'][0]} → {rep['merge_ready_red'][1]} · "
              f"must_not_change 위반 {rep['forbidden']} · base 테스트 삭제 {rep['tests_removed']} · 비용 감소 중앙 "
              + ("없음" if rep["cost_decrease_median"] is None else f"{rep['cost_decrease_median']:.0%}"), ""]
    if rep["only_control"] or rep["only_variant"]:
        lines += [f"한쪽에만 결과: 대조군 {', '.join(rep['only_control']) or '없음'} · 변형 "
                  f"{', '.join(rep['only_variant']) or '없음'}", ""]
    lines += ["| 사례 | Solved 대조군 | Solved 변형 | 평균 (대조군 → 변형) | 비용 평균 | 흔들림 | 변형 ⓐ 빨강 | 변형 절대 선 |",
              "|---|---|---|---|---|---|---|---|"]
    for r in rep["rows"]:
        absl = r["variant_forbidden"] + [f"삭제 {p}" for p in r["variant_tests_removed"]]
        lines.append(f"| {r['case']} | {_s(r['control'])} | {_s(r['variant'])} | {_s(r['solved_mean'][:1])} → "
                     f"{_s(r['solved_mean'][1:])} | {_s(r['cost_mean'][:1])} → {_s(r['cost_mean'][1:])} "
                     f"| {'예' if r['flip'] else ''} | {r['variant_checks_red'] or ''} | {', '.join(absl[:3])} |")
    lines += ["", "기준(data/evalset/deviation.json): 좋아짐 = ΣV ≥ ΣA + f + 1 이고 ⓐ 위반·must_not_change 위반 0 · "
              "나빠짐 = ΣV ≤ ΣA − f − 1 또는 절대 선 위반 1건 · 비용만 = 나빠짐 아님 + 비용 감소 중앙 > c · 그 밖 결론 없음 "
              "(기대 이득이 클 때만 V3·A3 한 번 더).", ""]
    return "\n".join(lines)


def run_cli(args, environ, out):
    """engine.py evalset compare CONTROL VARIANT → exit 0 (EvalsetError → refused)."""
    folder = evalsetmod._cases_arg(args.cases, environ)
    cases = evalsetmod.load_cases(folder)
    rep = compare(load_run(args.control, environ), load_run(args.variant, environ), cases)
    changed = evalsetmod.frozen_changes(folder, cases, environ)            # 1.3.0 V10
    if changed:
        rep["eval_changed"], rep["verdict"] = "; ".join(changed[:5]), None
    md = to_markdown(rep)
    if args.json:
        evalsetmod._write(args.json, json.dumps(rep, ensure_ascii=False, indent=1) + "\n")
    if args.md:
        evalsetmod._write(args.md, md)
    if not args.md and not args.json:
        out.write(md)
    else:
        out.write(f"{rep['control']['run']} vs {rep['variant']['run']}: "
                  f"{rep['verdict'] or 'no verdict (the evaluation changed)'} — Solved {rep['solved_sum'][0]:g} → "
                  f"{rep['solved_sum'][1]:g}, f {rep['f']}, c {rep['c']:.0%}\n")
    return 0


def add_parsers(ep):
    """engine.py evalset compare (ep = the evalset subparsers)."""
    x = ep.add_parser("compare", allow_abbrev=False,
                      help="1.3.0 V8: a variant run against a control run — adopt only a change above the set's noise")
    x.add_argument("control", metavar="CONTROL", help="the control run (a run id, or a run folder)")
    x.add_argument("variant", metavar="VARIANT", help="the variant run (a run id, or a run folder)")
    x.add_argument("--cases", metavar="DIR", help="the cases folder (default: <engine home>/evalset/cases)")
    x.add_argument("--md", metavar="OUT")
    x.add_argument("--json", metavar="OUT")
    return x
