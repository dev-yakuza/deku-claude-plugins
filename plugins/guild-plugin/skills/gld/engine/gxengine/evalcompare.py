"""1.3.0 V8: `engine.py evalset compare CONTROL VARIANT` — a change is adopted only when it moves the evaluation set by
more than the set's own noise (design/guild/24-redesign/v130/v1-eval-evolve-design.md §2.2).

    engine.py evalset compare CONTROL VARIANT [--cases DIR] [--exclude RUN:CASE[:N]]… [--md OUT] [--json OUT]

CONTROL and VARIANT are evaluation runs (`evalset run --repeat 2`): a run id under <engine home>/evalset/runs/, or a
run folder. Each run's results are paired by case and repeat; only cases that have results in both runs count.
1.5.0 oe3: an arm may be several runs, comma-separated (`A-r1,A-r2,A-2117`: a long case run apart) — pooled, each
case's repeats numbered again in the order given; runs of one arm that differ in engine, patch, overrides or variant
are refused (load_arm). 1.5.6 E10: `--exclude RUN:CASE[:N]` (repeatable) leaves a void result out before the pooling
— a repeat an infrastructure failure ended (a disk-full engine error recorded as needs_human, a runner that died
collecting) would otherwise sit in the control's range and mean; an exclude that names no result is refused, and the
report lists what was left out (`excluded`, a line above the table).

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

1.5.0 oe2 (O1, v150/6-eval-tools-design.md §1): beside the verdict a second table, 적합·결말 — per case control → variant:
the ending (done runs / runs and the stop steps of the others), minutes, production lines added, new files, changed
paths, paths outside the PR (fit.outside, else fit.outside_pr, else worked out from the case), the done-gate's reruns
(else read from the kept case folder) and cost; the control's range between its repeats beside, ↑ / ↓ when the
variant's mean is outside it. Shown only — the verdict, f and c never read it (OE-1). The header names each run's
variant and config patch file.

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
    """{"id", "dir", "report" (run.json or {}), "results": [result], "dirs": [the result's case folder or None]} of a
    run id or a run folder. 1.5.0 oe2: `dirs` (parallel to results) — the case folder run.json's row names for the
    result's (case, repeat), kept so an older result's done-gate reruns can be read from its records."""
    d = ref if os.path.isdir(os.path.join(ref, RESULTS)) else os.path.join(runs_root(environ), ref)
    if not os.path.isdir(os.path.join(d, RESULTS)):
        raise CompareError(f"no evaluation run {ref} (a run id under {runs_root(environ)}, or a run folder)")
    rep = _read(os.path.join(d, RUN_FILE)) or {}
    results = evalsetmod.load_results([os.path.join(d, RESULTS)])
    where = {(r.get("case"), r.get("repeat") or 1): r.get("dir") for r in rep.get("rows") or ()
             if isinstance(r, dict) and isinstance(r.get("dir"), str)}
    dirs = [where.get((res["case"], res.get("repeat") or 1)) for res in results]
    return {"id": rep.get("run_id") or os.path.basename(os.path.normpath(d)), "dir": os.path.realpath(d),
            "report": rep, "results": results,
            "dirs": [os.path.join(os.path.realpath(d), x) if x and ".." not in x.split("/") else None for x in dirs]}


ARM_SAME = (("engine_commit", lambda rep: rep.get("engine_commit")),
            ("engine_version", lambda rep: rep.get("engine_version")),
            ("config_patch", lambda rep: (rep.get("config_patch") or {}).get("sha256")),
            ("overrides", lambda rep: (rep.get("overrides") or {}).get("sha256")),
            ("variant", lambda rep: rep.get("variant")))
"""1.5.0 oe3: what every run of one arm must share — one arm is one condition."""


def parse_exclude(spec):
    """1.5.6 E10: `RUN:CASE[:N]` → (run id, case id, repeat or None) — the results of CASE in RUN (its repeat N, as
    that run numbered it, else every repeat). CompareError when it is not of that form."""
    parts = str(spec).split(":")
    if len(parts) not in (2, 3) or not all(p.strip() for p in parts) \
            or (len(parts) == 3 and not (parts[2].isdigit() and int(parts[2]) >= 1)):
        raise CompareError(f"--exclude {spec!r}: not RUN:CASE or RUN:CASE:N (N = the run's own repeat, 1, 2, …)")
    return parts[0].strip(), parts[1].strip(), int(parts[2]) if len(parts) == 3 else None


def _drop_excluded(run, excludes, used):
    """`run` without the results an exclude names (run id = run["id"]); `used` gets the index of every exclude that
    named a result. The case folders (`dirs`) stay parallel."""
    if not excludes:
        return run
    keep_r, keep_d, gone = [], [], []
    for res, folder in zip(run["results"], run["dirs"]):
        hit = [i for i, (rid, cid, rep) in enumerate(excludes)
               if rid == run["id"] and cid == res["case"] and rep in (None, res.get("repeat") or 1)]
        if hit:
            used.update(hit)
            gone.append({"run": run["id"], "case": res["case"], "repeat": res.get("repeat") or 1})
        else:
            keep_r.append(res)
            keep_d.append(folder)
    return dict(run, results=keep_r, dirs=keep_d, excluded=gone)


def load_arm(spec, environ=None, exclude=(), used=None):
    """1.5.0 oe3 (v150/6-eval-tools-design.md §3): an arm = one run, or several (`A-r1,A-r2,A-2117` — a case or a
    repeat run apart, e.g. a long case in a run of its own). The runs' results are pooled and each case's repeats
    numbered again in the order given (run by run, repeat by repeat: a case that is repeat 1 in two runs becomes 1 and
    2). Runs that differ in engine commit or version, config patch, overrides or variant are refused (CompareError,
    the difference named). 1.5.6 E10: `exclude` = parse_exclude tuples — those results are left out of every run
    before the pooling (a void repeat: a disk-full engine error, a runner that died collecting); `used` (a set) gets
    the index of each exclude that named one; the arm's `excluded` lists them."""
    refs = [r.strip() for r in spec.split(",")]
    if not all(refs):
        raise CompareError(f"arm {spec!r}: an empty run id")
    used = set() if used is None else used
    runs = [_drop_excluded(load_run(r, environ), list(exclude), used) for r in refs]
    if len(runs) == 1:
        return dict(runs[0], excluded=runs[0].get("excluded") or [])
    if len({r["dir"] for r in runs}) != len(runs):
        raise CompareError(f"arm {spec!r}: a run is named twice")
    for name, get in ARM_SAME:
        got = {get(r["report"]) for r in runs}
        if len(got) > 1:
            raise CompareError(f"arm {spec!r}: the runs differ in {name} ("
                               + ", ".join(f"{r['id']} {str(get(r['report']))[:12]}" for r in runs)
                               + ") — one arm must be one condition")
    results, dirs, seen = [], [], {}
    for run in runs:
        pairs = sorted(zip(run["results"], run["dirs"]), key=lambda p: (p[0].get("repeat") or 1, p[0]["case"]))
        for res, folder in pairs:
            seen[res["case"]] = seen.get(res["case"], 0) + 1
            results.append(dict(res, repeat=seen[res["case"]]))
            dirs.append(folder)
    first = runs[0]["report"]
    keys = {r["report"].get("control_key") for r in runs}
    report = dict(first, run_id=",".join(r["id"] for r in runs),
                  control_key=keys.pop() if len(keys) == 1 else None, runs=[r["id"] for r in runs])
    return {"id": report["run_id"], "dir": runs[0]["dir"], "report": report, "results": results, "dirs": dirs,
            "runs": [r["id"] for r in runs], "excluded": [x for r in runs for x in r.get("excluded") or ()]}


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
            "verdict": verdict, "rows": rows,
            "excluded": (control_run.get("excluded") or []) + (variant_run.get("excluded") or []),   # 1.5.6 E10
            "fit_columns": list(FIT_COLUMNS), "fit_rows": fit_rows(control_run, variant_run, cases)}    # 1.5.0 oe2


# --- 1.5.0 oe2: the fit and ending table (shown only — the verdict above never reads it, OE-1) -------------------------

FIT_COLUMNS = ("duration_min", "prod_added", "new_files", "changed", "outside", "dg_reruns", "cost")
"""The 적합·결말 table's numeric columns (beside 결말): minutes, production lines added (fit.run.prod_added, tests
out), new files (fit.new_files — docs/specs/ out), changed paths, paths outside the PR (fit.outside with hidden tests,
else fit.outside_pr), the done-gate's reruns (a sum per arm), cost."""
FIT_LABEL = {"duration_min": "시간(분)", "prod_added": "prod+", "new_files": "새 파일", "changed": "바뀐 경로",
             "outside": "범위 밖", "dg_reruns": "dg 되돌림", "cost": "비용"}
SUMMED = ("dg_reruns",)


def _dg_from_folder(case, folder):
    """An older result's done-gate reruns, read from its kept case folder's records (None: no folder, no records)."""
    if not folder or case is None:
        return None
    repo, n = case["repo"], case["issue"]["number"]
    issue_dir = pathsmod.EnginePaths(os.path.join(folder, "gld"), repo, n).issue_dir
    if not os.path.isdir(issue_dir):
        return None
    return evalsetmod.done_gate_reruns(evalsetmod._sessions(issue_dir))


def _outside_of(res, case):
    ft = res.get("fit") or {}
    for k in ("outside", "outside_pr"):
        if isinstance(ft.get(k), list):
            return len(ft[k])
    return len(evalsetmod.outside_pr(case, res.get("changed_paths") or ())) if case is not None else None


def _fit_per_case(run, cases):
    """{case: [{repeat, outcome, stop_step, <FIT_COLUMNS>}]} of the ran results (old results: dg from the folder,
    outside_pr from the case)."""
    out = {}
    dirs = run.get("dirs") or [None] * len(run["results"])
    for res, folder in zip(run["results"], dirs):
        if res.get("status") != evalsetmod.RAN:
            continue
        case = cases.get(res["case"])
        dur = res.get("duration_s")
        dg = res.get("done_gate_reruns")
        out.setdefault(res["case"], []).append({
            "repeat": res.get("repeat") or 1, "outcome": res.get("outcome"), "stop_step": res.get("stop_step"),
            "duration_min": round(dur / 60, 1) if isinstance(dur, (int, float)) else None,
            "prod_added": ((res.get("fit") or {}).get("run") or {}).get("prod_added"),
            "new_files": (res.get("fit") or {}).get("new_files"),
            "changed": len(res.get("changed_paths") or ()), "outside": _outside_of(res, case),
            "dg_reruns": dg if isinstance(dg, int) else _dg_from_folder(case, folder),
            "cost": res.get("cost_usd"),
            "partial": isinstance(res.get("cost_usd_partial"), (int, float)),           # 1.5.0 oe5
            "resumed": int(res.get("resumed") or 0)})                                   # 1.5.0 oe6
    for v in out.values():
        v.sort(key=lambda r: r["repeat"])
    return out


def _nums(rows, col):
    return [r[col] for r in rows if isinstance(r[col], (int, float)) and not isinstance(r[col], bool)]


def _ending(rows):
    """{done, runs, stops: [the not-done runs' stop step, else outcome]}."""
    return {"done": sum(1 for r in rows if r["outcome"] == "done"), "runs": len(rows),
            "stops": [r["stop_step"] or r["outcome"] or "?" for r in rows if r["outcome"] != "done"]}


def _arm(rows):
    arm = {"ending": _ending(rows), "partial": sum(1 for r in rows if r["partial"]),
           "resumed": sum(1 for r in rows if r["resumed"])}
    for col in FIT_COLUMNS:
        xs = _nums(rows, col)
        arm[col] = {"value": (round(sum(xs), 4) if col in SUMMED else round(_mean(xs), 4)) if xs else None,
                    "mean": round(_mean(xs), 4) if xs else None,
                    "range": [min(xs), max(xs)] if len(xs) >= 2 else None}
    return arm


def fit_rows(control_run, variant_run, cases):
    """1.5.0 oe2 (O1): per case the control's and the variant's ending and fit numbers, and per column a mark — ↑ / ↓
    when the variant's mean is outside the control's range between its repeats (min~max; v141 lean §3 by hand).
    Shown only: nothing here goes into the verdict (OE-1)."""
    a, v = _fit_per_case(control_run, cases), _fit_per_case(variant_run, cases)
    rows = []
    for cid in sorted(set(a) & set(v)):
        ca, cv = _arm(a[cid]), _arm(v[cid])
        marks = {}
        for col in FIT_COLUMNS:
            rng, mv = ca[col]["range"], cv[col]["mean"]
            marks[col] = "" if rng is None or mv is None else ("↑" if mv > rng[1] else "↓" if mv < rng[0] else "")
        rows.append({"case": cid, "control": ca, "variant": cv, "marks": marks})
    return rows


def _repeats(run):
    reps = [r.get("repeat") or 1 for r in run["results"]]
    return max(reps) if reps else 0


def _who(run):
    rep = run["report"]
    return {"run": run["id"], "engine_version": rep.get("engine_version"), "engine_commit": rep.get("engine_commit"),
            "config_patch": (rep.get("config_patch") or {}).get("sha256"), "control_key": rep.get("control_key"),
            "config_patch_file": (rep.get("config_patch") or {}).get("file"),           # 1.5.0 oe2
            "variant": rep.get("variant")}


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
              f"{(a['config_patch'] or '없음')[:12]}{_patch_file(a)} · 반복 {rep['repeats'][0]} · 캐시 키 "
              f"{(a['control_key'] or '없음')[:12]}{_variant(a)}",
              f"- 변형: 엔진 {v['engine_version']} · 커밋 {(v['engine_commit'] or '없음')[:12]} · 패치 "
              f"{(v['config_patch'] or '없음')[:12]}{_patch_file(v)} · 반복 {rep['repeats'][1]}{_variant(v)}",
              f"- 짝지은 사례 {rep['cases']} (Solved 셈 {rep['solved_cases']}) · 흔들림 f = {rep['f']}"
              + (f" ({', '.join(rep['flips'])})" if rep["flips"] else "") + f" · 비용 흔들림 c = {rep['c']:.0%}",
              f"- Σ Solved 평균: 대조군 {rep['solved_sum'][0]:g} → 변형 {rep['solved_sum'][1]:g} "
              f"(좋아짐 ≥ {rep['solved_sum'][0] + rep['f'] + rep['rule']['solved_margin']:g}, 나빠짐 ≤ "
              f"{rep['solved_sum'][0] - rep['f'] - rep['rule']['solved_margin']:g})",
              f"- merge-ready ⓐ 빨강 사례: {rep['merge_ready_red'][0]} → {rep['merge_ready_red'][1]} · "
              f"must_not_change 위반 {rep['forbidden']} · base 테스트 삭제 {rep['tests_removed']} · 비용 감소 중앙 "
              + ("없음" if rep["cost_decrease_median"] is None else f"{rep['cost_decrease_median']:.0%}"), ""]
    if rep.get("excluded"):                                                # 1.5.6 E10
        lines += ["뺀 결과(--exclude, 판정·적합 표 모두에서 빠짐): " + ", ".join(
            f"{x['run']} {x['case']} r{x['repeat']}" for x in rep["excluded"]), ""]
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
    lines += fit_markdown(rep.get("fit_rows") or [])
    return "\n".join(lines)


def _patch_file(who):
    return f" ({os.path.basename(who['config_patch_file'])})" if who.get("config_patch_file") else ""


def _variant(who):
    return f" · variant {who['variant']}" if who.get("variant") else ""


def _ending_cell(e, resumed=0):
    stops = sorted(set(e["stops"]))
    return f"{e['done']}/{e['runs']}" + (f" ({', '.join(stops)})" if stops else "") + (f" ↻{resumed}" if resumed else "")


def _fmt(col, x):
    return f"${x:.2f}" if col == "cost" else f"{round(x, 1):g}"


def _fit_cell(ca, cv, mark, col):
    a, v = ca["value"], cv["value"]
    rng = ca["range"] if col not in SUMMED else None
    left = "—" if a is None else _fmt(col, a) + (f" ({_fmt(col, rng[0])}~{_fmt(col, rng[1])})"
                                                 if rng and rng[0] != rng[1] else "")
    return f"{left} → {'—' if v is None else _fmt(col, v)}" + (f" {mark}" if mark else "")


def fit_markdown(rows):
    """1.5.0 oe2: the 적합·결말 table — each column control (its range between repeats) → variant, ↑/↓ outside it."""
    if not rows:
        return []
    lines = ["## 적합·결말 (표시만 — 판정에 들어가지 않음)", "",
             "| 사례 | 결말 done | " + " | ".join(FIT_LABEL[c] for c in FIT_COLUMNS) + " |",
             "|" + "---|" * (len(FIT_COLUMNS) + 2)]
    for r in rows:
        cells = [_fit_cell(r["control"][c], r["variant"][c], r["marks"][c], c) for c in FIT_COLUMNS]
        cells[-1] += "".join(f" {side}*" for side, arm in (("A", r["control"]), ("V", r["variant"])) if arm["partial"])
        lines.append(f"| {r['case']} | {_ending_cell(r['control']['ending'], r['control']['resumed'])} → "
                     f"{_ending_cell(r['variant']['ending'], r['variant']['resumed'])} | "
                     + " | ".join(cells) + " |")
    lines += ["", "칸마다 대조군 → 변형(평균; dg 되돌림은 합), 괄호 = 대조군 반복 사이 범위. 변형 평균이 그 범위 밖이면 ↑/↓ — "
              "편차 참고일 뿐 판정(Solved·비용·f·c)은 바꾸지 않는다. 범위 밖 = 숨긴 테스트가 있으면 머지 PR 대비, 없으면 "
              "사례 must_change 대비(테스트·docs/specs 제외). 비용 옆 A*·V* = 끊겼던 회의 세션 비용(cost_usd_partial)이 들어감. "
              "결말 옆 ↻k = 끊긴 뒤 이어서 끝난 회 k 개(시간은 실행 구간 합 — OE-5: 비교에 그대로 넣음).", ""]
    return lines


def run_cli(args, environ, out):
    """engine.py evalset compare CONTROL VARIANT → exit 0 (EvalsetError → refused)."""
    folder = evalsetmod._cases_arg(args.cases, environ)
    cases = evalsetmod.load_cases(folder)
    excludes, used = [parse_exclude(x) for x in args.exclude or ()], set()       # 1.5.6 E10
    control = load_arm(args.control, environ, excludes, used)                   # 1.5.0 oe3
    variant = load_arm(args.variant, environ, excludes, used)
    idle = [args.exclude[i] for i in range(len(excludes)) if i not in used]
    if idle:
        raise CompareError("--exclude names no result of the two arms: " + ", ".join(idle)
                           + " (RUN = a run id of an arm, CASE = a case id, N = that run's own repeat)")
    rep = compare(control, variant, cases)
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
    x.add_argument("control", metavar="CONTROL",
                   help="the control run (a run id, or a run folder); 1.5.0: several, comma-separated — one arm run "
                        "apart (the same engine, patch, overrides and variant)")
    x.add_argument("variant", metavar="VARIANT", help="the variant run(s), as CONTROL")
    x.add_argument("--cases", metavar="DIR", help="the cases folder (default: <engine home>/evalset/cases)")
    x.add_argument("--exclude", action="append", metavar="RUN:CASE[:N]",
                   help="1.5.6: leave out the results of CASE in RUN (its repeat N, else every repeat) — a void "
                        "repeat (an infrastructure failure recorded as an ending); repeatable, each must name one")
    x.add_argument("--md", metavar="OUT")
    x.add_argument("--json", metavar="OUT")
    return x
