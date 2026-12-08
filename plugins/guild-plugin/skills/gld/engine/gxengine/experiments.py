"""1.3.0 V9: the engine's experiment ledger — every change tried on the engine, the discarded and inconclusive ones too
(design/guild/24-redesign/v130/v1-eval-evolve-design.md §3.2, §3.5; coordinator decision V-10: outside every
repository, in the engine home).

    engine.py experiment new --hypothesis TEXT --kind instruction|switch|model|threshold --patch FILE
                             [--evidence ID …] [--base COMMIT] [--json]
    engine.py experiment record ID [--replay RUN] [--control RUN] [--variant RUN] [--compare FILE]
                                   [--verdict adopt|adopt-cost|discard|inconclusive] [--reason TEXT]
                                   [--approver NAME] [--account DIR] [--cost USD] [--commit SHA] [--followup TEXT]
    engine.py experiment list [--json]
    engine.py experiment show ID [--json]

<engine home>/evolve/engine/experiments.jsonl — one JSON object per line, append only (fsafe.append_line), never
rewritten — and experiments/<id>/change.patch, the change itself (a `git diff` of the engine development tree on its
`exp/<id>` branch; the branch is never pushed). The ledger points at evaluation runs of private cases, so it lives
outside every repository.

  new     id exp-<YYYYMMDD>-<n>; the patch copied, its sha256 and the paths it touches (`diff --git a/… b/…`, `---` /
          `+++` lines; /dev/null left out); the evidence ids (incidents, digest lines, aftermath, NEXT '관찰' …) and the
          engine base commit. First it shows the earlier experiments whose verdict was discard or inconclusive and
          that touched one of the same paths (`prior` — the same try is not made twice without knowing it).
  record  what an experiment got: replay / evaluation run ids (control, variant), an `evalset compare --json` file
          (its f, c, Solved sums, merge-ready failures, absolute-line counts, cost decrease and computed verdict are
          copied), the verdict and its reason (a verdict other than the compare's computed one needs --reason: an
          exception to the deviation rule is a person's), the approver, the account (its DIRECTORY name — `--account`,
          default the name of GLD_ACCOUNT_DIR / CLAUDE_CONFIG_DIR), the cost, the commit the change landed as, a
          follow-up after release (§3.2 step 7).
  list / show   the experiments with every line merged (later fields win).
  1.3.0 V10: `eval_touched` = the patch's paths that are the evaluation itself (EVAL_PATHS: evalset / evalrun /
          evalgh / evalhidden / evalcompare, schemas/evalset-*, data/evalset/*) — such an experiment is recorded but a
          verdict adopt / adopt-cost is refused: a person decides (design §3.4).

No email is ever written: a value that looks like an address is refused (the account is a folder name, the approver
a name). Layer: apps (L4): evalcompare (the verdict names). cli registers and dispatches it; no engine module imports
it.
"""

import datetime
import fnmatch
import hashlib
import json
import os
import re

from . import evalcompare, fsafe, paths as pathsmod

FORMAT = 1
DIR = ("evolve", "engine")
LEDGER = "experiments.jsonl"
PATCHES = "experiments"
PATCH_FILE = "change.patch"
KINDS = ("instruction", "switch", "model", "threshold")
"""What an experiment changes (design §3.1): a role / task text, a switch's default, a model or effort, a limit or
threshold. The evaluation set, the scorer and the deviation rule are no kind: they are a person's (§3.4)."""
NEW, RECORD = "new", "record"
ID = re.compile(r"\Aexp-\d{8}-\d+\Z")
EMAIL = re.compile(r"[^\s@<>()\"']+@[^\s@<>()\"']+\.[A-Za-z]{2,}")
SHA = re.compile(r"\A[0-9a-f]{40}\Z")
PATCH_MAX = 8 * 1024 * 1024
DIFF_GIT = re.compile(r"^diff --git a/(.+?) b/(.+)$")
DIFF_SIDE = re.compile(r"^(?:---|\+\+\+) (?:a|b)/(.+?)\t?$")
EVAL_PATHS = ("gxengine/evalset.py", "gxengine/evalrun.py", "gxengine/evalgh.py", "gxengine/evalhidden.py",
              "gxengine/evalcompare.py", "schemas/evalset-*", "data/evalset/*")
"""1.3.0 V10 (design §3.4): the evaluation itself — cases' reader and scorer, runner, fake GitHub, hidden tests,
comparison, their schemas and the deviation / scoring data. An experiment whose patch touches one (a path ending with
it, under the engine folder) is `eval_touched`: never adopted through the ledger — a person decides."""
COMPARE_KEYS = ("f", "c", "solved_sum", "merge_ready_red", "forbidden", "tests_removed", "cost_decrease_median",
                "verdict", "repeats_short")


class ExperimentError(ValueError):
    pass


def home_dir(environ=None):
    return os.path.join(pathsmod.engine_home(environ), *DIR)


def _now():
    return datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _no_email(obj, where="the ledger line"):
    """ExperimentError when a string of `obj` looks like an email address (the ledger names folders and people, never
    an address)."""
    if isinstance(obj, str):
        if EMAIL.search(obj):
            raise ExperimentError(f"{where}: no email address is written into the experiment ledger "
                                  "(the account is its directory name, the approver a name)")
    elif isinstance(obj, dict):
        for k, v in obj.items():
            _no_email(v, f"{where}.{k}")
    elif isinstance(obj, (list, tuple)):
        for v in obj:
            _no_email(v, where)


def read(environ=None):
    """(lines, broken line count) of the ledger."""
    path = os.path.join(home_dir(environ), LEDGER)
    out, broken = [], 0
    try:
        with open(path, encoding="utf-8") as f:
            for raw in f:
                try:
                    obj = json.loads(raw)
                except ValueError:
                    broken += 1
                    continue
                if isinstance(obj, dict) and isinstance(obj.get("id"), str):
                    out.append(obj)
                else:
                    broken += 1
    except FileNotFoundError:
        pass
    return out, broken


def merged(lines):
    """{id: the experiment with every line's fields merged in order (a later line wins; `records` lists them)}."""
    out = {}
    for l in lines:
        e = out.setdefault(l["id"], {"id": l["id"], "records": []})
        if l.get("event") == RECORD:
            e["records"].append({k: v for k, v in l.items() if k not in ("id", "event", "format")})
        e.update({k: v for k, v in l.items()
                  if k not in ("event", "format") and not (k == "at" and l.get("event") == RECORD)})
    return out


def patch_paths(text):
    """The repository paths a unified diff touches (both sides of a rename), sorted."""
    paths = set()
    for line in text.splitlines():
        m = DIFF_GIT.match(line)
        if m:
            paths.update(m.groups())
            continue
        m = DIFF_SIDE.match(line)
        if m:
            paths.add(m.group(1))
    return sorted(p for p in paths if p != "dev/null")


def eval_touched(paths):
    """The patch paths that are the evaluation itself (EVAL_PATHS), sorted."""
    return sorted(p for p in paths if any(fnmatch.fnmatchcase(p, pat) or fnmatch.fnmatchcase(p, "*/" + pat)
                                          for pat in EVAL_PATHS))


def prior(experiments, paths):
    """Earlier discard / inconclusive experiments that touched one of `paths` → [{id, verdict, reason, paths}]."""
    want = set(paths)
    out = []
    for e in experiments.values():
        if e.get("verdict") in (evalcompare.DISCARD, evalcompare.INCONCLUSIVE) and want & set(e.get("paths") or ()):
            out.append({"id": e["id"], "verdict": e["verdict"], "reason": e.get("reason"),
                        "paths": sorted(want & set(e["paths"]))})
    return sorted(out, key=lambda x: x["id"])


def _next_id(experiments, now):
    day = now[:10].replace("-", "")
    n = 1 + max((int(i.rsplit("-", 1)[1]) for i in experiments if i.startswith(f"exp-{day}-")), default=0)
    return f"exp-{day}-{n}"


def new(environ, hypothesis, kind, patch_text, evidence=(), base=None, now=None):
    """Write a new experiment (its line and change.patch) → (its line, prior attempts)."""
    if kind not in KINDS:
        raise ExperimentError(f"--kind {kind!r}: one of {', '.join(KINDS)}")
    if not hypothesis.strip():
        raise ExperimentError("--hypothesis: say what the change should do and why")
    if base is not None and not SHA.match(base):
        raise ExperimentError(f"--base {base!r}: a full commit sha")
    paths = patch_paths(patch_text)
    if not paths:
        raise ExperimentError("--patch: not a diff (no path found)")
    now = now or _now()
    lines, _ = read(environ)
    exps = merged(lines)
    seen = prior(exps, paths)
    eid = _next_id(exps, now)
    line = {"format": FORMAT, "event": NEW, "id": eid, "at": now, "hypothesis": hypothesis.strip(),
            "evidence": list(evidence), "kind": kind, "base": base, "paths": paths,
            "patch_sha256": hashlib.sha256(patch_text.encode("utf-8")).hexdigest(),
            "prior": [p["id"] for p in seen], "eval_touched": eval_touched(paths)}
    _no_email(line)
    root = home_dir(environ)
    d = os.path.join(root, PATCHES, eid)
    os.makedirs(pathsmod.engine_home(environ), mode=0o700, exist_ok=True)
    fsafe.make_dirs(d, root=pathsmod.engine_home(environ))
    fsafe.write_text(os.path.join(d, PATCH_FILE), patch_text, root=root)
    fsafe.append_line(os.path.join(root, LEDGER), json.dumps(line, ensure_ascii=False, sort_keys=True), root=root)
    return line, seen


def account_name(environ, given=None):
    """The account's directory name (never an address): --account, else the name of GLD_ACCOUNT_DIR, else of
    CLAUDE_CONFIG_DIR, else None."""
    if given:
        if "/" in given or given in (".", ".."):
            raise ExperimentError("--account: the account directory's NAME (not a path)")
        return given
    for k in ("GLD_ACCOUNT_DIR", "CLAUDE_CONFIG_DIR"):
        if environ.get(k):
            return os.path.basename(os.path.normpath(environ[k]))
    return None


def record(environ, eid, fields, compare=None, now=None):
    """Append a record line to experiment `eid` → the line."""
    exps = merged(read(environ)[0])
    if eid not in exps:
        raise ExperimentError(f"no experiment {eid} in {os.path.join(home_dir(environ), LEDGER)}")
    line = {"format": FORMAT, "event": RECORD, "id": eid, "at": now or _now()}
    if compare is not None:
        got = {k: compare.get(k) for k in COMPARE_KEYS}
        line["compare"] = dict(got, control=(compare.get("control") or {}).get("run"),
                               variant=(compare.get("variant") or {}).get("run"))
    line.update({k: v for k, v in fields.items() if v is not None})
    v = line.get("verdict")
    if v in (evalcompare.ADOPT, evalcompare.ADOPT_COST) and exps[eid].get("eval_touched"):
        raise ExperimentError(f"{eid} touches the evaluation itself ({', '.join(exps[eid]['eval_touched'][:3])}) — "
                              "it is never adopted through the ledger: a person decides (design §3.4)")
    if v is not None and v not in evalcompare.VERDICTS:
        raise ExperimentError(f"--verdict {v!r}: one of {', '.join(evalcompare.VERDICTS)}")
    computed = (line.get("compare") or {}).get("verdict")
    if v is not None and compare is not None and v != computed and not line.get("reason"):
        raise ExperimentError(f"--verdict {v} differs from the compare's {computed}: give --reason (an exception to the "
                              "deviation rule is a person's decision)")
    if v is not None and compare is None and not line.get("reason"):
        raise ExperimentError("--verdict without --compare: give --reason")
    if v is not None and compare is not None and v != computed:
        line["verdict_differs"] = computed
    _no_email(line)
    root = home_dir(environ)
    fsafe.make_dirs(root, root=pathsmod.engine_home(environ))
    fsafe.append_line(os.path.join(root, LEDGER), json.dumps(line, ensure_ascii=False, sort_keys=True), root=root)
    return line


# --- output ------------------------------------------------------------------------------------------------------------

def _cell(x):
    return "—" if x in (None, "", []) else str(x).replace("|", "\\|").replace("\n", " ")


def list_markdown(exps):
    lines = ["| 실험 | 만든 때 | 종류 | 경로 | 가설 | 판정 | 이유 | 승인 | 계정 |", "|---|---|---|---|---|---|---|---|---|"]
    for e in sorted(exps.values(), key=lambda e: e["id"]):
        lines.append(f"| {e['id']} | {_cell(e.get('at'))[:10]} | {_cell(e.get('kind'))} | {len(e.get('paths') or ())} "
                     f"| {_cell(e.get('hypothesis'))[:60]} | {_cell(e.get('verdict'))} | {_cell(e.get('reason'))[:60]} "
                     f"| {_cell(e.get('approver'))} | {_cell(e.get('account'))} |")
    return "\n".join(lines) + "\n"


def prior_text(seen):
    if not seen:
        return ""
    return ("earlier tries on the same paths (discard / inconclusive):\n"
            + "".join(f"  {p['id']} {p['verdict']}: {p['reason'] or '(no reason)'} — {', '.join(p['paths'][:3])}\n"
                      for p in seen))


def _read_text(path, what):
    try:
        with open(path, "rb") as f:
            data = f.read(PATCH_MAX + 1)
    except OSError as e:
        raise ExperimentError(f"{what} {path}: {e}") from None
    if len(data) > PATCH_MAX:
        raise ExperimentError(f"{what} {path}: larger than {PATCH_MAX} bytes")
    try:
        return data.decode("utf-8")
    except UnicodeDecodeError as e:
        raise ExperimentError(f"{what} {path}: not UTF-8 ({e})") from None


def run_cli(args, environ, out):
    """engine.py experiment new | record | list | show → exit 0 (ExperimentError → refused)."""
    if args.action == "new":
        text = _read_text(os.path.abspath(os.path.expanduser(args.patch)), "--patch")
        line, seen = new(environ, args.hypothesis, args.kind, text, evidence=args.evidence or (), base=args.base)
        if args.json:
            out.write(json.dumps({"experiment": line, "prior": seen}, ensure_ascii=False, indent=1) + "\n")
        else:
            out.write(prior_text(seen) + f"{line['id']}: {line['kind']}, {len(line['paths'])} path(s) — "
                      f"{os.path.join(home_dir(environ), PATCHES, line['id'], PATCH_FILE)}\n"
                      + (f"eval_touched: {', '.join(line['eval_touched'][:5])} — the evaluation itself: this "
                         "experiment cannot be adopted here (a person decides)\n" if line["eval_touched"] else ""))
        return 0
    if args.action == "record":
        compare = None
        if args.compare:
            try:
                compare = json.loads(_read_text(os.path.abspath(os.path.expanduser(args.compare)), "--compare"))
            except ValueError as e:
                raise ExperimentError(f"--compare {args.compare}: not JSON ({e})") from None
            if not isinstance(compare, dict) or compare.get("kind") != "evalset-compare":
                raise ExperimentError(f"--compare {args.compare}: not an `evalset compare --json` file")
        fields = {"replay": args.replay, "control": args.control, "variant": args.variant, "verdict": args.verdict,
                  "reason": args.reason, "approver": args.approver, "account": account_name(environ, args.account),
                  "cost_usd": args.cost, "commit": args.commit, "followup": args.followup}
        if args.commit is not None and not SHA.match(args.commit):
            raise ExperimentError(f"--commit {args.commit!r}: a full commit sha")
        line = record(environ, args.id, fields, compare)
        out.write(json.dumps(line, ensure_ascii=False, indent=1) + "\n" if args.json else
                  f"{args.id}: recorded" + (f" — verdict {line['verdict']}" if line.get("verdict") else "") + "\n")
        return 0
    lines, broken = read(environ)
    exps = merged(lines)
    if args.action == "show":
        if args.id not in exps:
            raise ExperimentError(f"no experiment {args.id}")
        out.write(json.dumps(exps[args.id], ensure_ascii=False, indent=1) + "\n")
        return 0
    if args.json:
        out.write(json.dumps({"experiments": list(exps.values()), "broken": broken}, ensure_ascii=False, indent=1)
                  + "\n")
    else:
        out.write(list_markdown(exps) + (f"(broken lines: {broken})\n" if broken else ""))
    return 0


def add_parsers(sub, parser_class):
    """engine.py experiment new | record | list | show."""
    ex = sub.add_parser("experiment", help="1.3.0 V9: the engine's experiment ledger (<engine home>/evolve/engine/)"
                        ).add_subparsers(dest="action", required=True, parser_class=parser_class)
    x = ex.add_parser("new", allow_abbrev=False, help="a new experiment: its hypothesis, kind and change (a diff)")
    x.add_argument("--hypothesis", required=True, metavar="TEXT")
    x.add_argument("--kind", required=True, choices=KINDS)
    x.add_argument("--patch", required=True, metavar="FILE", help="the change: `git diff` of the exp/<id> branch")
    x.add_argument("--evidence", action="append", metavar="ID", help="what led to it (one each)")
    x.add_argument("--base", metavar="COMMIT", help="the engine base commit of the change")
    x.add_argument("--json", action="store_true")
    x = ex.add_parser("record", allow_abbrev=False, help="what an experiment got: runs, the compare, the verdict")
    x.add_argument("id", metavar="ID")
    x.add_argument("--replay", metavar="RUN", help="the replay run id (the first screening)")
    x.add_argument("--control", metavar="RUN", help="the control evaluation run id")
    x.add_argument("--variant", metavar="RUN", help="the variant evaluation run id")
    x.add_argument("--compare", metavar="FILE", help="an `evalset compare --json` file")
    x.add_argument("--verdict", choices=evalcompare.VERDICTS)
    x.add_argument("--reason", metavar="TEXT")
    x.add_argument("--approver", metavar="NAME")
    x.add_argument("--account", metavar="DIR", help="the account directory's name (default: GLD_ACCOUNT_DIR's)")
    x.add_argument("--cost", type=float, metavar="USD")
    x.add_argument("--commit", metavar="SHA", help="the commit the adopted change landed as")
    x.add_argument("--followup", metavar="TEXT", help="after release: the prediction against what happened")
    x.add_argument("--json", action="store_true")
    x = ex.add_parser("list", allow_abbrev=False, help="every experiment, merged")
    x.add_argument("--json", action="store_true")
    x = ex.add_parser("show", allow_abbrev=False, help="one experiment, every line merged")
    x.add_argument("id", metavar="ID")
    x.add_argument("--json", action="store_true")
    return ex
