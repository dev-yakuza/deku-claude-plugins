"""1.2.0 M10a: the evaluation set — its cases, the score of runner results, the per-version score table
(design/guild/24-redesign/v120/plan-1-2.md §3.1 M10; pending-for-user 12-01 '조율자 추가 제안' ①: the regression
guard of evolution and autonomy, a score for every engine version).

    engine.py evalset check [DIR]                        every case file of DIR valid (schema, snapshot sha256, ids)
    engine.py evalset score [--cases DIR] RESULT … [--control VERSION] [--md OUT] [--json OUT]
                                                         runner results (files, or folders of them) against the cases
    engine.py evalset propose --out DIR [--records DIR] [--repo O/N …] [--count 25] [--checkout O/N=PATH …]
                                                         drafts from the records (read only), for a person to review

propose: the finished Issues of the records (measure.scan: outcome done / stopped / needs_human /
closed-as-decided; running and rolled-back folders left out), stratified by repository × template × size — round
by round one Issue from each stratum, the repositories alternating, within a stratum what went through a rerun /
escalation / human answer / back-to first, then the newer engine. Each draft: base_sha and the first attempt's
in/issue.md (the snapshot), the latest attempt's changed_files without docs/specs/<N>/ (must_change, all of
them), the last attempt of every run step that exited 0 with a command (must_pass), the last done-gate answer,
the writing roles' last outputs read from the main checkout by blob (git cat-file — the AC list and texts from
the analysis), the original's human answers in order (for the runner to give at the same stop), provenance and
the original cost; review.status draft with what a person must still do.

A case (schemas/evalset-case.schema.json) is `<id>.json` + its frozen `<id>.issue.md`. 1.2.0 M10b: the cases live
outside every repository, in <engine home>/evalset/cases (default_cases; DIR / --cases another folder) — the
Issues are of private repositories. The development tree's evaluation folder keeps only its README (the folder is
gitignored, and promote.py EXCLUDE_DIRS leaves it out of every release copy); nothing here names it (promote.py
check-excluded holds that). 1.2.0 M10b: the development tree's origin is a
public repository, so every command refuses a cases folder (and propose a drafts folder) inside a tree of this
plugin — its own folder, or a git work tree with the marketplace file or the guild-plugin manifest
(plugin_repository_of) — an error, not a warning.

A result (schemas/evalset-result.schema.json) is one case run by one engine version — the M10b runner writes it.
A result whose status is not `ran` (infra failure, the account's usage limit, not started) is counted apart, never
scored as a miss. Scored per case (score_case):
  outcome        the result's outcome = the expected one
  must_change    every expected path / glob is matched by a changed path
  must_not_change  no changed path matches one
  must_pass      every expected run step's last attempt exited 0
  done-gate      replay.compare_session (the M2 comparer) of the case's done-gate answer and the result's (each
                 the last answer the engine acted on — last_done_gate):
                 the answer and the AC verdicts (agreement ≥ replay.PASS_AC) — matched by AC id, so only when the
                 run's analysis has the original's AC id set (else `ac_comparable` false: counted apart, not judged)
  pass           all of the above (the done-gate only when the case has one)
  writers        the writing roles' outputs as replay compares them — an analysis' AC id set, else the Jaccard of
                 the file paths the text names. M4 (v120/baseline/r0-noise.md): writing roles vary on the same
                 input (the control itself: AC set 0/2, Jaccard 0.65), so they are judged against a control
                 version only (≥ the control's rate − one case; Jaccard ≥ the control's mean − WRITER_JACCARD_SLACK),
                 never absolutely, and are no part of a case's pass
  cost, turns    reported beside the original's (the case baseline), never scored

Layer: apps (L4): replay (the comparer, the recorded-session readers), measure (the records scan). No engine
module imports it.
"""

import fnmatch
import hashlib
import json
import os
import re
import statistics

from . import acparse, codes, measure as measuremod, paths as pathsmod, replay as replaymod, schema as schemamod

FORMAT = 1
CASE_SCHEMA = "evalset-case"
RESULT_SCHEMA = "evalset-result"
CASE_SUFFIX = ".json"
SNAPSHOT_SUFFIX = ".issue.md"
RAN = "ran"
WRITER_CASE_SLACK = 1          # M4: the control's rate minus one case
WRITER_JACCARD_SLACK = 0.1     # M4: the control's Jaccard mean minus 0.1
MAX_FILE_BYTES = 16 * 1024 * 1024
_VERSION = re.compile(r"\A(\d+)\.(\d+)\.(\d+)(?:-(?:dev|exp)\.(\d+))?")


class EvalsetError(Exception):
    pass


# --- files -------------------------------------------------------------------------------------------------------------

def _read(path):
    with open(path, "rb") as f:
        data = f.read(MAX_FILE_BYTES + 1)
    if len(data) > MAX_FILE_BYTES:
        raise EvalsetError(f"{path}: larger than {MAX_FILE_BYTES} bytes")
    return data


def _json(path):
    try:
        return json.loads(_read(path).decode("utf-8"))
    except (UnicodeDecodeError, ValueError) as e:
        raise EvalsetError(f"{path}: not JSON: {e}") from None


def sha256_text(text):
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def check_case(case, where, folder=None):
    """`case` when it is a valid case (schema; with `folder`, its snapshot file is there and has its sha256)."""
    errs = schemamod.errors(case, schemamod.load_schema(CASE_SCHEMA))
    if errs:
        raise EvalsetError(f"{where}: not an evaluation case: {'; '.join(errs[:3])}")
    num = case["issue"]["number"]
    if not case["id"].endswith(f"-{num}"):
        raise EvalsetError(f"{where}: id {case['id']} does not end with the Issue number -{num}")
    if folder is not None:
        snap = os.path.join(folder, case["issue"]["snapshot_file"])
        try:
            text = _read(snap).decode("utf-8")
        except (OSError, UnicodeDecodeError) as e:
            raise EvalsetError(f"{where}: snapshot {case['issue']['snapshot_file']}: {e}") from None
        if sha256_text(text) != case["issue"]["snapshot_sha256"]:
            raise EvalsetError(f"{where}: snapshot {case['issue']['snapshot_file']} changed (sha256 differs)")
    return case


# gxengine/ → engine/ → gld/ → skills/ → the plugin root (cli._plugin_root)
PLUGIN_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(
    os.path.realpath(__file__))))))
PLUGIN_MARKERS = (os.path.join(".claude-plugin", "marketplace.json"),
                  os.path.join("plugins", "guild-plugin", ".claude-plugin", "plugin.json"))


CASES_DIR = ("evalset", "cases")


def default_cases(environ=None):
    """<engine home>/evalset/cases — outside every repository (1.2.0 M10b)."""
    return os.path.join(pathsmod.engine_home(environ), *CASES_DIR)


def _cases_arg(value, environ):
    return os.path.abspath(os.path.expanduser(value)) if value else default_cases(environ)


def plugin_repository_of(path):
    """The tree holding this plugin that `path` lies in, else None: this plugin's own folder (an installed copy has no
    .git), or a git work tree (a `.git` folder or file) with the marketplace file or the guild-plugin manifest — the
    development tree, whose origin is a public repository. The cases quote private Issues: none may be read from
    there, nor drafts written there."""
    p = os.path.realpath(path)
    if _inside(p, PLUGIN_ROOT):
        return PLUGIN_ROOT
    d = p
    while True:
        if os.path.lexists(os.path.join(d, ".git")) and any(os.path.isfile(os.path.join(d, m)) for m in PLUGIN_MARKERS):
            return d
        parent = os.path.dirname(d)
        if parent == d:
            return None
        d = parent


def refuse_in_plugin_repository(path, what):
    root = plugin_repository_of(path)
    if root is not None:
        raise EvalsetError(f"{what} {path} is inside {root}, a tree of this plugin (a git work tree of it may "
                           "be pushed to a public repository) — the cases quote private Issues: keep them outside it "
                           "(default <engine home>/evalset/cases)")


def load_cases(folder):
    """{id: case} of every <id>.json in `folder` (each checked, the file name = its id). Refused when the folder is in
    a tree of this plugin (plugin_repository_of)."""
    refuse_in_plugin_repository(folder, "the cases folder")
    if not os.path.isdir(folder):
        raise EvalsetError(f"no cases folder: {folder}")
    out = {}
    for name in sorted(os.listdir(folder)):
        if not name.endswith(CASE_SUFFIX) or name.startswith("."):
            continue
        path = os.path.join(folder, name)
        case = check_case(_json(path), path, folder)
        if name != case["id"] + CASE_SUFFIX:
            raise EvalsetError(f"{path}: the file name is not its id ({case['id']}{CASE_SUFFIX})")
        out[case["id"]] = case
    if not out:
        raise EvalsetError(f"{folder}: no case file (<id>.json)")
    return out


def check_result(result, where):
    errs = schemamod.errors(result, schemamod.load_schema(RESULT_SCHEMA))
    if errs:
        raise EvalsetError(f"{where}: not an evaluation result: {'; '.join(errs[:3])}")
    return result


def load_results(paths):
    """Every result of the given files and folders (a folder: its *.json files, not recursive)."""
    files = []
    for p in paths:
        if os.path.isdir(p):
            files += [os.path.join(p, n) for n in sorted(os.listdir(p)) if n.endswith(".json")]
        elif os.path.isfile(p):
            files.append(p)
        else:
            raise EvalsetError(f"no result file or folder: {p}")
    return [check_result(_json(f), f) for f in files]


# --- one case ----------------------------------------------------------------------------------------------------------

def path_matches(path, pattern):
    return path == pattern or fnmatch.fnmatchcase(path, pattern)


def _writer(w, got):
    """One writing output compared the way replay.compare_session compares writer outputs."""
    e = {"present": got is not None}
    if w["ac_ids"] is not None:
        e["ac_ids"] = [sorted(w["ac_ids"]), replaymod._ac_ids(got) if got is not None else None]
        e["ac_same"] = got is not None and e["ac_ids"][0] == e["ac_ids"][1]
    else:
        e["jaccard"] = round(replaymod.jaccard(w["paths"], replaymod.path_refs(got)), 4) if got is not None else 0.0
    return e


def score_case(case, result):
    """The score of one result against its case (see the module text)."""
    row = {"case": case["id"], "repo": case["repo"], "template": case["template"], "status": result["status"],
           "repeat": result.get("repeat"), "scored": result["status"] == RAN,
           "cost": [case["baseline"]["cost_usd"], result.get("cost_usd")],
           "turns": [case["baseline"]["turns"], result.get("turns")],
           "human_answers": result.get("human_answers")}
    if not row["scored"]:
        return row
    exp = case["expected"]
    changed = list(result["changed_paths"])
    row["outcome"] = [exp["outcome"], result["outcome"]]
    row["outcome_ok"] = result["outcome"] == exp["outcome"]
    hits = [g for g in exp["must_change"] if any(path_matches(p, g) for p in changed)]
    row["must_change"] = [len(hits), len(exp["must_change"])]
    row["missed"] = [g for g in exp["must_change"] if g not in hits]
    row["forbidden"] = sorted(p for p in changed if any(path_matches(p, g) for g in exp["must_not_change"]))
    last = {}
    for r in result["runs"]:
        last[r["step"]] = r["exit_code"]
    row["must_pass"] = [sum(1 for t in exp["must_pass"] if last.get(t["step"]) == 0), len(exp["must_pass"])]
    row["failed_runs"] = [t["step"] for t in exp["must_pass"] if last.get(t["step"]) != 0]
    outs = result.get("writer_outputs") or {}
    row["writers"] = {w["path"]: _writer(w, outs.get(w["path"])) for w in case.get("writers") or ()}
    # AC verdicts are matched by AC id: when the run's analysis numbers its ACs otherwise (M4: writing roles do),
    # the agreement says nothing — counted apart, not judged
    ac_sets = [e["ac_same"] for e in row["writers"].values() if "ac_same" in e and e["present"]]
    row["ac_comparable"] = all(ac_sets)
    dg = case.get("done_gate")
    if dg is not None:
        m = replaymod.compare_session(replaymod.KIND_LEADER, dg, result["done_gate"])
        row["done_gate"] = {"decision": m["decision"], "same": m["same"], "ac": m.get("ac")}
    ac = (row.get("done_gate") or {}).get("ac") if row["ac_comparable"] else None
    ac_ok = ac is None or (ac[1] > 0 and ac[0] / ac[1] >= replaymod.PASS_AC)
    row["pass"] = (row["outcome_ok"] and row["must_change"][0] == row["must_change"][1] and not row["forbidden"]
                   and row["must_pass"][0] == row["must_pass"][1] and ac_ok)
    return row


# --- versions ----------------------------------------------------------------------------------------------------------

def version_key(v):
    m = _VERSION.match(v or "")
    if not m:
        return (1, v or "")
    major, minor, patch, pre = m.groups()
    # a development version comes before its release: 1.2.0-dev.3 < 1.2.0
    return (0, (int(major), int(minor), int(patch), 0 if pre is not None else 1, int(pre or 0)))


def _median(xs):
    xs = [x for x in xs if isinstance(x, (int, float))]
    return round(statistics.median(xs), 4) if xs else None


def _sum2(pairs):
    pairs = [p for p in pairs if p]
    return [sum(a for a, _ in pairs), sum(b for _, b in pairs)] if pairs else None


def _count(rows, key):
    got = [r[key] for r in rows if key in r]
    return [sum(1 for x in got if x), len(got)] if got else None


def aggregate(rows, n_cases):
    """The numbers of one version's rows."""
    scored = [r for r in rows if r["scored"]]
    by_status = {}
    for r in rows:
        if not r["scored"]:
            by_status[r["status"]] = by_status.get(r["status"], 0) + 1
    dgs = [r["done_gate"] for r in scored if "done_gate" in r]
    ws = [e for r in scored for e in r["writers"].values()]
    ac_same = [e["ac_same"] for e in ws if "ac_same" in e]
    jac = [e["jaccard"] for e in ws if "jaccard" in e]
    return {
        "cases": n_cases, "results": len(rows), "scored": len(scored), "not_scored": by_status,
        "not_run": [],
        "outcome": _count(scored, "outcome_ok"),
        "must_change": [sum(1 for r in scored if r["must_change"][0] == r["must_change"][1]), len(scored)],
        "must_not_change": [sum(1 for r in scored if not r["forbidden"]), len(scored)],
        "must_pass": [sum(1 for r in scored if r["must_pass"][0] == r["must_pass"][1]), len(scored)],
        "done_gate_same": [sum(1 for d in dgs if d["same"]), len(dgs)] if dgs else None,
        "ac": _sum2(r["done_gate"]["ac"] for r in scored if "done_gate" in r and r["ac_comparable"]),
        "ac_not_comparable": sum(1 for r in scored if "done_gate" in r and not r["ac_comparable"]),
        "pass": _count(scored, "pass"),
        "writer": {"ac_set_same": [sum(ac_same), len(ac_same)] if ac_same else None,
                   "jaccard_mean": round(sum(jac) / len(jac), 4) if jac else None, "jaccard_n": len(jac)},
        "cost_median": [_median(r["cost"][0] for r in scored), _median(r["cost"][1] for r in scored)],
        "turns_median": [_median(r["turns"][0] for r in scored), _median(r["turns"][1] for r in scored)],
        "cost_total": round(sum(r["cost"][1] for r in rows if isinstance(r["cost"][1], (int, float))), 4),
        "human_answers": sum(r["human_answers"] or 0 for r in rows),
    }


def judge_writers(agg, control):
    """M4: a version's writing-role numbers against the control's — {ac_set, jaccard}: True / False / None (nothing
    to judge: no control, or no such comparison on one side)."""
    out = {"ac_set": None, "jaccard": None}
    if control is None:
        return out
    a, c = agg["writer"]["ac_set_same"], control["writer"]["ac_set_same"]
    if a and c and a[1] and c[1]:
        out["ac_set"] = a[0] / a[1] >= c[0] / c[1] - WRITER_CASE_SLACK / c[1]
    j, cj = agg["writer"]["jaccard_mean"], control["writer"]["jaccard_mean"]
    if j is not None and cj is not None:
        out["jaccard"] = j >= cj - WRITER_JACCARD_SLACK
    return out


def score(cases, results, control=None):
    """The per-version report of `results` against `cases`."""
    by_version, unknown = {}, []
    for res in results:
        case = cases.get(res["case"])
        if case is None:
            unknown.append({"case": res["case"], "engine_version": res["engine_version"], "run_id": res["run_id"]})
            continue
        by_version.setdefault(res["engine_version"], []).append(score_case(case, res))
    if control is not None and control not in by_version:
        raise EvalsetError(f"--control {control}: no result of that engine version")
    versions = {}
    for v in sorted(by_version, key=version_key):
        rows = sorted(by_version[v], key=lambda r: (r["case"], r.get("repeat") or 0))
        agg = aggregate(rows, len(cases))
        agg["not_run"] = sorted(set(cases) - {r["case"] for r in rows})
        versions[v] = {"aggregate": agg, "rows": rows}
    ctrl = versions[control]["aggregate"] if control is not None else None
    for v, rep in versions.items():
        rep["aggregate"]["writer_vs_control"] = None if v == control else judge_writers(rep["aggregate"], ctrl)
        a = rep["aggregate"]["ac"]
        rep["aggregate"]["ac_pass"] = None if not a or not a[1] else a[0] / a[1] >= replaymod.PASS_AC
    return {"format": FORMAT, "cases": len(cases), "control": control, "versions": versions, "unknown": unknown}


# --- markdown ----------------------------------------------------------------------------------------------------------

NONE = "없음"


def _frac(p):
    if not p or not p[1]:
        return NONE
    return f"{p[0]}/{p[1]} ({100 * p[0] / p[1]:.0f}%)"


def _usd(x):
    return NONE if x is None else f"${x:.2f}"


def _num(x):
    return NONE if x is None else (f"{x:g}" if isinstance(x, (int, float)) else str(x))


def _yn(x, none="—"):
    return none if x is None else ("통과" if x else "미달")


def _writer_cell(agg, control):
    w = agg["writer_vs_control"]
    if w is None:
        return "대조군" if control is not None else "대조군 없음"
    if control is None:
        return "대조군 없음"
    return f"AC {_yn(w['ac_set'])} · Jaccard {_yn(w['jaccard'])}"


def _ac_cell(a):
    cell = _frac(a["ac"]) + ("" if a["ac_pass"] is None else " " + _yn(a["ac_pass"]))
    n = a["ac_not_comparable"]
    return cell + (f" (AC 번호 다름 {n}건)" if n else "")


def to_markdown(rep):
    ctrl = rep["control"]
    lines = [f"# 평가 세트 점수 — 사례 {rep['cases']}건" + (f" (대조군 {ctrl})" if ctrl else ""), "",
             "| 엔진 버전 | 결과 (채점/전체) | 안 돈 것 | 결말 일치 | 바뀌어야 할 경로 | 바뀌면 안 될 경로 | 테스트 통과 "
             "| done-gate 결정 | AC 판정 일치 | 사례 통과 | 작성: AC 집합 | 작성: Jaccard 평균 | 작성: 대조군 대비 "
             "| 비용 중앙 (원본→실행) | 턴 중앙 | 비용 합 | 사람 답 |",
             "|" + "---|" * 17]
    for v, r in rep["versions"].items():
        a = r["aggregate"]
        notrun = sum(a["not_scored"].values()) + len(a["not_run"])
        lines.append(
            f"| {v} | {a['scored']}/{a['results']} | {notrun} | {_frac(a['outcome'])} | {_frac(a['must_change'])} "
            f"| {_frac(a['must_not_change'])} | {_frac(a['must_pass'])} | {_frac(a['done_gate_same'])} "
            f"| {_ac_cell(a)} "
            f"| {_frac(a['pass'])} | {_frac(a['writer']['ac_set_same'])} | {_num(a['writer']['jaccard_mean'])} "
            f"| {_writer_cell(a, ctrl)} | {_usd(a['cost_median'][0])} → {_usd(a['cost_median'][1])} "
            f"| {_num(a['turns_median'][0])} → {_num(a['turns_median'][1])} | {_usd(a['cost_total'])} "
            f"| {a['human_answers']} |")
    lines += ["", "기준: 결말·경로·테스트·AC 는 절대 기준(AC 판정 일치 ≥ 95%, M2 비교기). 작성 역할은 M4 흔들림 기준에 따라 "
              f"대조군 대비만 판정(AC 집합 = 대조군 비율 − 1건, Jaccard ≥ 대조군 평균 − {WRITER_JACCARD_SLACK}). "
              "AC 판정은 AC 번호로 맞추므로 실행의 analysis AC 집합이 원본과 다르면(AC 번호 다름) 판정하지 않는다. "
              "비용·턴은 보고만. 안 돈 것(인프라 실패·사용량 한도·시작 안 함·결과 없음)은 채점하지 않는다.", ""]
    for v, r in rep["versions"].items():
        lines += [f"## {v}", "", "| 사례 | 상태 | 결말 (기대 → 실행) | 바뀌어야 할 경로 | 바뀌면 안 될 경로 | 테스트 "
                  "| done-gate (기대 → 실행) | AC | 통과 | 비용 (원본 → 실행) | 턴 |", "|" + "---|" * 11]
        for row in r["rows"]:
            name = row["case"] + (f" #{row['repeat']}" if row.get("repeat") else "")
            if not row["scored"]:
                lines.append(f"| {name} | {row['status']} | — | — | — | — | — | — | — "
                             f"| {_usd(row['cost'][0])} → {_usd(row['cost'][1])} | — |")
                continue
            dg = row.get("done_gate")
            lines.append(
                f"| {name} | {row['status']} | {row['outcome'][0]} → {row['outcome'][1] or NONE} "
                f"| {row['must_change'][0]}/{row['must_change'][1]}"
                + (f" (빠짐: {', '.join(row['missed'][:3])})" if row["missed"] else "")
                + f" | {', '.join(row['forbidden'][:3]) or '0'} | {row['must_pass'][0]}/{row['must_pass'][1]}"
                + (f" (실패: {', '.join(row['failed_runs'])})" if row["failed_runs"] else "")
                + f" | {(dg['decision'][0] + ' → ' + str(dg['decision'][1])) if dg else '—'} "
                f"| {(_frac(dg['ac']) if row['ac_comparable'] else 'AC 번호 다름') if dg else '—'} "
                f"| {'예' if row['pass'] else '아니오'} "
                f"| {_usd(row['cost'][0])} → {_usd(row['cost'][1])} | {_num(row['turns'][0])} → {_num(row['turns'][1])} |")
        if r["aggregate"]["not_run"]:
            lines.append(f"\n결과 없음: {', '.join(r['aggregate']['not_run'])}")
        lines.append("")
    if rep["unknown"]:
        lines += ["## 사례에 없는 결과", ""] + [f"- {u['case']} ({u['engine_version']}, {u['run_id']})"
                                              for u in rep["unknown"]] + [""]
    return "\n".join(lines)


# --- propose: drafts from the records ---------------------------------------------------------------------------------

DEFAULT_COUNT = 25
OUTCOMES = tuple(schemamod.load_schema(CASE_SCHEMA)["$defs"]["outcome"]["enum"])
NO_STRATUM = "-"
SHA = re.compile(r"\A[0-9a-f]{40}\Z")
TITLE = re.compile(r"\AIssue (\d+): ?(.*)\Z")
LABELS = re.compile(r"\A- labels: (.*)\Z")
SUMMARY_FILE = "PROPOSAL.md"
MAX_MUST_CHANGE = 200          # a larger change set (a codemod, generated files) is left for a person to name


def tags_of(f):
    """What the original went through, from measure.issue_facts."""
    t = []
    if sum(f["leader_reruns"].values()) or f["done_gate_answers"].get("rerun"):
        t.append("rerun")
    if any(s["to"] == measuremod.NEEDS_HUMAN for s in f["stops"]):
        t.append("escalate")
    if f["human_answers"]:
        t.append("human-answer")
    if f["back_to"]:
        t.append("back-to")
    return t


def _human_answers(issue_dir):
    """The original's human answers in order (log.jsonl answer lines who=human)."""
    log, _ = measuremod._lines(os.path.join(issue_dir, "log.jsonl"))
    out = []
    for l in log:
        if l.get("event") != codes.LogEvent.ANSWER.value or l.get("who") != codes.Actor.HUMAN.value:
            continue
        d = l.get("data") if isinstance(l.get("data"), dict) else {}
        if not isinstance(d.get("answer"), str):
            continue
        out.append({k: (v if isinstance(v, str) else None) for k, v in
                    (("step", l.get("step")), ("code", l.get("code")), ("answer", d["answer"]),
                     ("target", d.get("target")), ("reason", l.get("reason")), ("note", l.get("note")))})
    return out


def _stratum(f):
    return (f["repo"], f["template"] or NO_STRATUM, f["size"] or NO_STRATUM)


def _priority(f):
    """Within a stratum: what went through a rerun / escalation / human answer / back-to first (any of them — most
    runs went through several, so their number would favour the oldest engines), then the newer engine, then the
    newer Issue."""
    v = measuremod.version_key(f["version"]) or (0, 0, 0)
    return (0 if tags_of(f) else 1, tuple(-x for x in v), -f["issue"])


def select(facts, count=DEFAULT_COUNT, take=None):
    """`count` Issues stratified by repository × template × size: round by round one from each stratum (the
    repositories alternate, the larger strata first), the best of a stratum by _priority. `take(f)` false (no draft
    can be made of it): the stratum's next one in the same round."""
    strata = {}
    for f in facts:
        strata.setdefault(_stratum(f), []).append(f)
    for k in strata:
        strata[k].sort(key=_priority)
    by_repo = {}
    for k in sorted(strata, key=lambda k: (-len(strata[k]), k)):
        by_repo.setdefault(k[0], []).append(k)
    order, lists = [], [by_repo[r] for r in sorted(by_repo)]
    for i in range(max((len(x) for x in lists), default=0)):
        order += [x[i] for x in lists if i < len(x)]
    picked, pos = [], {k: 0 for k in order}
    while len(picked) < count and any(pos[k] < len(strata[k]) for k in order):
        for k in order:
            while len(picked) < count and pos[k] < len(strata[k]):
                f = strata[k][pos[k]]
                pos[k] += 1
                if take is None or take(f):
                    picked.append(f)
                    break
    return picked


def parse_snapshot(text):
    """(number, title, labels) of an engine issue.md (github.build_issue_md), or None."""
    lines = text.split("\n")
    m = TITLE.match(lines[0]) if lines else None
    if not m or not m.group(2).strip():
        return None
    labels = []
    for ln in lines[1:12]:
        lm = LABELS.match(ln)
        if lm:
            labels = [] if lm.group(1).strip() == "(none)" else [x.strip() for x in lm.group(1).split(",") if x.strip()]
            break
    return int(m.group(1)), m.group(2).strip(), labels


def _sessions(issue_dir):
    """[(started_at, rel, folder, facts, brief, result)] of every recorded attempt (runs/<step>/<n>, leader/<k>)."""
    out = []
    for rel, folder in replaymod._session_folders(issue_dir):
        fx = replaymod._read_json(os.path.join(folder, "facts.json"))
        fx = fx if isinstance(fx, dict) else {}
        out.append((fx.get("started_at") or "", rel, folder, fx, replaymod._read_json(os.path.join(folder, "brief.json")),
                    replaymod._read_json(os.path.join(folder, "result.json"))))
    return sorted(out, key=lambda s: (s[0], s[1]))


def _snapshot(sessions):
    for _, _, folder, *_ in sessions:
        path = os.path.join(folder, "in", "issue.md")
        if os.path.isfile(path) and not os.path.islink(path):
            try:
                return _read(path).decode("utf-8")
            except (OSError, UnicodeDecodeError):
                continue
    return None


def _last_by_step(sessions, pick):
    out = {}
    for s in sessions:
        step = (s[4] or {}).get("step") if isinstance(s[4], dict) else None
        if step and s[1].startswith("runs/") and pick(s):
            out[step] = s
    return out


def _accepted(fx):
    """False when the attempt's facts.json `outcome` says the engine did not act on the answer (a failure code —
    output-format, infra, session-limit — or a status other than done: a boundary stop); no outcome (an older
    engine): True."""
    o = fx.get("outcome") if isinstance(fx, dict) else None
    if not isinstance(o, dict):
        return True
    return not o.get("code") and o.get("status") in (None, codes.StepStatus.DONE.value)


def last_done_gate(sessions):
    """The last done-gate answer the engine acted on of `sessions` (_sessions): a leader result with ac_verdicts in
    a runs/ folder whose facts outcome is not a rejection (_accepted) → {answer, step, ac_verdicts: [{ac, status}]},
    else None."""
    dg = None
    for s in sessions:
        r = s[5]
        if s[1].startswith("runs/") and isinstance(r, dict) and isinstance(r.get("answer"), str) \
                and isinstance(r.get("ac_verdicts"), list) and _accepted(s[3]):
            dg = {"answer": r["answer"], "step": r.get("step"),
                  "ac_verdicts": [{"ac": v["ac"], "status": v.get("status")} for v in r["ac_verdicts"]
                                  if isinstance(v, dict) and isinstance(v.get("ac"), int) and isinstance(v.get("status"), str)]}
    return dg


def _draft(records, f, overrides, environ):
    """(case, snapshot text, None) or (None, None, why)."""
    owner, name = pathsmod.split_repo(f["repo"])
    idir = os.path.join(records, owner, name, f["folder"])
    state = replaymod._read_json(os.path.join(idir, "state.json")) or {}
    base = state.get("base_sha")
    if not (isinstance(base, str) and SHA.match(base)):
        return None, None, "no base_sha"
    sessions = _sessions(idir)
    snap = _snapshot(sessions)
    parsed = parse_snapshot(snap) if snap else None
    if parsed is None or parsed[0] != f["issue"]:
        return None, None, "no readable in/issue.md"
    _, title, labels = parsed
    checkout = overrides.get(f["repo"]) or ((state.get("git") or {}).get("main_checkout"))
    checkout = checkout if isinstance(checkout, str) and os.path.isdir(checkout) else None
    last_head = state.get("last_head") if isinstance(state.get("last_head"), str) and SHA.match(state["last_head"]) \
        else None
    reachable = None if checkout is None else (replaymod._reachable(checkout, base, environ)
                                               and (last_head is None or replaymod._reachable(checkout, last_head, environ)))
    # the branch's change set: the latest attempt's changed_files (merge_base..end_head), the Issue's docs left out
    spec = f"docs/specs/{f['issue']}/"
    changed = []
    for s in reversed(sessions):
        if isinstance(s[3].get("changed_files"), list):
            changed = sorted({c["path"] for c in s[3]["changed_files"] if isinstance(c, dict)
                              and isinstance(c.get("path"), str) and not c["path"].startswith(spec)})
            break
    too_many = len(changed) > MAX_MUST_CHANGE
    changed_n, changed = len(changed), ([] if too_many else changed)
    runs = _last_by_step(sessions, lambda s: isinstance(s[3].get("run"), dict))
    must_pass = [{"step": st, "cmd": ((s[4].get("run") or {}).get("cmd") if isinstance(s[4].get("run"), dict) else None)}
                 for st, s in sorted(runs.items())
                 if s[3]["run"].get("exit_code") == 0 and isinstance(s[4].get("run"), dict) and s[4]["run"].get("cmd")]
    dg = last_done_gate(sessions)
    # the writing roles' last outputs, reduced as replay compares them
    writers, ac_text = [], {}
    wsess = _last_by_step(sessions, lambda s: (replaymod.candidate(f["repo"], f["issue"], s[1], s[2], state) or {})
                          .get("kind") == replaymod.KIND_WRITER)
    for st, s in sorted(wsess.items()):
        for o in s[3].get("outputs") or ():
            if not (isinstance(o, dict) and isinstance(o.get("path"), str) and o.get("blob") and checkout):
                continue
            text = replaymod._blob_text(checkout, o["blob"], environ)
            if text is None:
                continue
            ids = replaymod._ac_ids(text)
            writers.append({"step": st, "path": o["path"], "ac_ids": ids,
                            "paths": [] if ids is not None else sorted(replaymod.path_refs(text))})
            for stage in ((codes.STAGE4, 2) if ids is not None and not ac_text else ()):
                try:                   # the stages replay._ac_ids tries
                    ac_text = acparse.parse_analysis(text, stage=stage)["ac_text"]
                    break
                except Exception:      # not of this stage's form: the next, else ids only
                    continue
    verdict = {v["ac"]: v["status"] for v in (dg or {}).get("ac_verdicts") or ()}
    ids = sorted(set(ac_text) | set(verdict))
    acs = [{"id": i, "text": ac_text.get(i), "verdict": verdict.get(i)} for i in ids]
    stop = state.get("stop") if isinstance(state.get("stop"), dict) else {}
    turns = sum(n for _, n in f["turns"]) if f["turns"] else None
    cid = f"{re.sub(r'[^a-z0-9_.-]', '-', name.lower())}-{f['issue']}"
    notes = [f"must_change left empty: the original changed {changed_n} paths (over {MAX_MUST_CHANGE}) — name the "
             "essential ones by hand" if too_many else
             f"must_change = the original's whole change set ({changed_n} paths, docs/specs/{f['issue']}/ left out) "
             "— keep the essential ones", "must_not_change empty — fill it",
             "the snapshot and the human answers' notes quote a private Issue — check they hold no secret before "
             "copying into cases/"]
    if not acs:
        notes.append("no AC found (no readable analysis, no done-gate verdicts)")
    if reachable is False:
        notes.append("base_sha or last_head not in the main checkout — the runner cannot check it out")
    case = {
        "format": FORMAT, "id": cid, "repo": f["repo"], "base_sha": base,
        "issue": {"number": f["issue"], "title": title, "labels": labels, "snapshot_file": cid + SNAPSHOT_SUFFIX,
                  "snapshot_sha256": sha256_text(snap)},
        "template": f["template"], "size": f["size"],
        "expected": {"outcome": f["outcome"], "stop_step": stop.get("step") if f["outcome"] != "done" else None,
                     "must_change": changed, "must_not_change": [], "must_pass": must_pass},
        "acs": acs,
        **({"done_gate": dg} if dg else {}),
        "writers": writers,
        "human_answers": _human_answers(idir),
        "tags": tags_of(f),
        "source": {"records": f"{f['repo']}/{f['folder']}", "plugin_version": f["version"],
                   "created_at": f["created_at"], "updated_at": f["updated_at"], "mode": f["mode"],
                   "last_head": last_head, "pr": (state.get("github") or {}).get("pr_number"), "reachable": reachable},
        # measure's cost split {total, role, leader, split} -> cost_usd, cost_role_usd, cost_leader_usd
        "baseline": {"cost_usd": f["cost"]["total"],
                     **{f"cost_{k}_usd": v for k, v in f["cost"].items() if k not in ("total", "split")}, "turns": turns,
                     "attempts": (state.get("totals") or {}).get("attempts"), "duration_s": f["attempt_duration_s"]},
        "review": {"status": "draft", "note": "; ".join(notes)},
    }
    try:
        return check_case(case, cid), snap, None
    except EvalsetError as e:
        return None, None, f"draft invalid: {e}"


def propose(records, repos=None, count=DEFAULT_COUNT, checkouts=None, environ=None):
    """{"cases": [(case, snapshot)], "eligible", "skipped": [{repo, issue, why}], "strata": {key: n}} — read only
    over the records and the main checkouts (git cat-file)."""
    scanned = measuremod.scan(records, repos=repos, table=measuremod.load_classes())
    eligible, skipped = [], []
    for repo, r in scanned.items():
        skipped += [{"repo": repo, "issue": n, "why": "running (lock)"} for n in r["running"]]
        for f in r["issues"]:
            if f["outcome"] not in OUTCOMES:
                skipped.append({"repo": repo, "issue": f["issue"], "why": f"not finished (outcome {f['outcome']})"})
            else:
                eligible.append(f)
    cases = []

    def take(f):
        case, snap, why = _draft(records, f, checkouts or {}, environ)
        if case is None:
            skipped.append({"repo": f["repo"], "issue": f["issue"], "why": why})
            return False
        cases.append((case, snap))
        return True

    select(eligible, count, take)
    strata = {}
    for f in eligible:
        k = " · ".join(_stratum(f))
        strata[k] = strata.get(k, 0) + 1
    return {"cases": cases, "eligible": len(eligible), "skipped": skipped, "strata": strata}


def proposal_markdown(p, records):
    rows = ["# 평가 세트 초안 — engine.py evalset propose", "",
            f"기록: `{records}` · 대상(끝난 이슈) {p['eligible']}건 · 초안 {len(p['cases'])}건 · review.status = draft", "",
            "| 사례 | 저장소 | 이슈 | 템플릿 | 규모 | 결말 | 겪은 일 | 바뀐 경로 | 통과할 run | AC | 엔진 | 비용 | base 도달 |",
            "|" + "---|" * 13]
    for c, _ in p["cases"]:
        rows.append(f"| {c['id']} | {c['repo']} | #{c['issue']['number']} | {c['template'] or NONE} | {c['size'] or NONE} "
                    f"| {c['expected']['outcome']}" + (f" ({c['expected']['stop_step']})" if c['expected']['stop_step'] else "")
                    + f" | {', '.join(c['tags']) or '—'} | {len(c['expected']['must_change'])} "
                    f"| {len(c['expected']['must_pass'])} | {len(c['acs'])} | {c['source']['plugin_version']} "
                    f"| {_usd(c['baseline']['cost_usd'])} | {_yn(c['source']['reachable'], '?').replace('통과', '예').replace('미달', '아니오')} |")
    rows += ["", "## 층 (저장소 · 템플릿 · 규모: 대상 수)", ""] + [f"- {k}: {n}" for k, n in sorted(p["strata"].items())]
    if p["skipped"]:
        rows += ["", "## 빠진 것", ""] + [f"- {s['repo']}#{s['issue']}: {s['why']}" for s in p["skipped"]]
    return "\n".join(rows) + "\n"


def _inside(path, root):
    p, r = os.path.realpath(path), os.path.realpath(root)
    return p == r or p.startswith(r.rstrip(os.sep) + os.sep)


def write_proposal(p, out_dir, records):
    """Write every draft (<id>.json + <id>.issue.md) and PROPOSAL.md into out_dir — never over a file, never under
    the records."""
    if _inside(out_dir, records):
        raise EvalsetError(f"refused: {out_dir} is under the records folder (propose reads the records only)")
    refuse_in_plugin_repository(out_dir, "the drafts folder")
    names = [SUMMARY_FILE] + [n for c, _ in p["cases"] for n in (c["id"] + CASE_SUFFIX, c["issue"]["snapshot_file"])]
    there = [n for n in names if os.path.lexists(os.path.join(out_dir, n))]
    if there:
        raise EvalsetError(f"refused: {out_dir} already has {', '.join(there[:3])}")
    os.makedirs(out_dir, exist_ok=True)
    for c, snap in p["cases"]:
        _write(os.path.join(out_dir, c["id"] + CASE_SUFFIX), json.dumps(c, ensure_ascii=False, indent=1) + "\n")
        _write(os.path.join(out_dir, c["issue"]["snapshot_file"]), snap)
    _write(os.path.join(out_dir, SUMMARY_FILE), proposal_markdown(p, records))


# --- the command -------------------------------------------------------------------------------------------------------

def _write(path, text):
    with open(path, "w", encoding="utf-8") as f:
        f.write(text)


def _checkouts(values):
    out = {}
    for v in values or ():
        repo, sep, path = v.partition("=")
        if not sep or "/" not in repo or not path:
            raise EvalsetError(f"--checkout {v!r}: want O/N=PATH")
        out[repo] = os.path.abspath(os.path.expanduser(path))
    return out


def run_cli(args, environ, out):
    """engine.py evalset check | score | propose: exit 0 (cli maps EvalsetError to refused)."""
    if args.action == "propose":
        records = os.path.abspath(os.path.expanduser(args.records)) if args.records \
            else measuremod.default_records(environ)
        p = propose(records, repos=args.repo, count=args.count, checkouts=_checkouts(args.checkout), environ=environ)
        write_proposal(p, os.path.abspath(os.path.expanduser(args.out)), records)
        by = {}
        for c, _ in p["cases"]:
            by[c["repo"]] = by.get(c["repo"], 0) + 1
        out.write(f"{len(p['cases'])} draft(s) of {p['eligible']} finished Issue(s) -> {args.out} "
                  f"({', '.join(f'{r} {n}' for r, n in sorted(by.items()))}); skipped {len(p['skipped'])}\n")
        return 0
    if args.action == "check":
        cases = load_cases(_cases_arg(args.dir, environ))
        drafts = sorted(c["id"] for c in cases.values() if c["review"]["status"] != "reviewed")
        out.write(f"{len(cases)} case(s) valid" + (f"; draft (not reviewed): {', '.join(drafts)}" if drafts else "")
                  + "\n")
        return 0
    if args.action == "score":
        rep = score(load_cases(_cases_arg(args.cases, environ)), load_results(args.result), control=args.control)
        md = to_markdown(rep)
        if args.json:
            _write(args.json, json.dumps(rep, ensure_ascii=False, indent=1) + "\n")
        if args.md:
            _write(args.md, md)
        if not args.md and not args.json:
            out.write(md)
        else:
            for v, r in rep["versions"].items():
                out.write(f"{v}: pass {_frac(r['aggregate']['pass'])}, scored {r['aggregate']['scored']}/"
                          f"{r['aggregate']['results']}\n")
        return 0
    raise EvalsetError(f"unknown action {args.action}")


def add_parsers(sub, repo_type, parser_class):
    """engine.py evalset check | score (cli registers; the parsing stays here with the command)."""
    ep = sub.add_parser("evalset", help="1.2.0 M10: the evaluation set — check cases, score runner results"
                        ).add_subparsers(dest="action", required=True, parser_class=parser_class)
    x = ep.add_parser("check", allow_abbrev=False, help="every case file of DIR valid")
    x.add_argument("dir", metavar="DIR", nargs="?", help="the cases folder (default: <engine home>/evalset/cases)")
    x = ep.add_parser("propose", allow_abbrev=False,
                      help="drafts from the records: finished Issues stratified by repository × template × size")
    x.add_argument("--records", metavar="DIR", help="the records folder (default: <engine home>/records)")
    x.add_argument("--repo", action="append", type=repo_type, help="owner/name (one each; default: every repository)")
    x.add_argument("--count", type=int, default=DEFAULT_COUNT)
    x.add_argument("--checkout", action="append", metavar="O/N=PATH",
                   help="main checkout of a repository (default: state.json git.main_checkout) — read with git cat-file")
    x.add_argument("--out", required=True, metavar="DIR", help="where the drafts go (never over a file)")
    x = ep.add_parser("score", allow_abbrev=False, help="runner results against the cases, per engine version")
    x.add_argument("--cases", metavar="DIR", help="the cases folder (default: <engine home>/evalset/cases)")
    x.add_argument("result", nargs="+", metavar="RESULT", help="a result file, or a folder of them")
    x.add_argument("--control", metavar="VERSION",
                   help="the engine version whose results are the control of the writing roles (M4)")
    x.add_argument("--md", metavar="OUT")
    x.add_argument("--json", metavar="OUT")
    return ep
