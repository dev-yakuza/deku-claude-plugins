"""1.3.0 V11: `engine.py metrics aftermath --git DIR` — what became of the merged PRs after they were merged
(design/guild/24-redesign/v130/v1-eval-evolve-design.md §5). Read only: git, the engine records, the digest; GitHub
only with --github.

    engine.py metrics aftermath --git DIR [--repo O/N] [--records DIR] [--since D] [--until D] [--window-days 60]
                                [--github] [--md OUT] [--json OUT]

  the PRs       the first-parent PR commits of the default line (measure.who_of — engine / outside / unknown / bot);
                an engine PR is one the records name (`pr-created` numbers of --repo's Issues: the squash subject's
                `(#N)` or the merge commit's `Merge pull request #N`), else who_of's engine. A PR the records name that
                is not on the line: listed with the reason (not merged on the default line). A PR's commits = its squash
                commit, or the merge commit and what its second parent brought
  reverted      a first-parent commit whose message says `This reverts commit <sha>` of one of the PR's commits, or
                whose subject is `Revert "<the PR's subject>"` — and the digest's `reverted` lines (rollback
                --mark-reverted, the PR number) of --repo
  follow-up fix (only commits dated from --since to --until + W are read: none other can fix a PR of the window)
                a first-parent commit within W days (--window-days, default 60) after the PR whose subject starts
                with fix / hotfix / bugfix (the two repositories' PR title rule; --github: also a PR labelled bug —
                data/measure/aftermath.json) —
                each line it removes or changes, whitespace left out (`diff -w`), blamed before it (`blame -w`); a
                line one of the PR's commits made links the fix to the PR (SZZ, simplified). Blank lines are not
                followed
  churn         of the lines the PR added (whitespace changes left out), the share no longer the PR's at the last
                first-parent commit W days after it (blame -w) — rewritten or removed by later changes. Generated
                files (complexity.kind_of) are no one's lines; a PR adding lines to more than CHURN_FILES_MAX files has
                no churn (`skipped`); whole-file blames are cached per (commit, path)
  baseline      the same numbers for the PRs outside the engine (who_of's outside) — the comparison, never an
                absolute

The numbers are reported only (the fitness rows post-merge-revert / post-merge-fix read a --json of this, target
null): too few signals to judge by in 1.3.0 (§5 현실). Nothing is written but --md / --json (never inside the
repository or the records). Layer: apps (L4): measure (the PR line, who_of, the records scan, the gh budget), digest
(the reverted lines). cli dispatches it; evolvesig reads it (1.3.0 V13); no engine module imports it.
"""

import datetime
import json
import os
import re
import statistics

from . import complexity as complexitymod, digest as digestmod, github, gitops as gitopsmod, measure, \
    paths as pathsmod

FORMAT = 1
RULE_FILE = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "data", "measure",
                         "aftermath.json")


def _rule():
    """data/measure/aftermath.json — the fix subject, the --github label word, the default window (data, not code)."""
    with open(RULE_FILE, encoding="utf-8") as f:
        r = json.load(f)
    return {"fix_subject": re.compile(r["fix_subject"], re.I), "label_word": r["label_word"].lower(),
            "window_days": int(r["window_days"])}


WINDOW_DAYS = _rule()["window_days"]
REVERTS = re.compile(r"This reverts commit ([0-9a-f]{7,40})")
REVERT_SUBJECT = re.compile(r'\ARevert "(.*)"\s*\Z')
HUNK = re.compile(r"^@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@")
SPECS = re.compile(r"\Adocs/specs/\d+/")
WHO = (measure.ENGINE, measure.OUTSIDE)
CHURN_FILES_MAX = 200
"""A PR that adds lines to more files than this (a codemod, an asset import) gets no churn — blaming every file of
it at its window's end is minutes of git for a number nobody reads (the real-record trial of 12-08: word_app's line
holds commits of tens of thousands of files)."""
GH_CALLS_MAX = 200
GH_TIME_S = 300


class AftermathError(measure.MeasureError):
    pass


def _git(rp, *args):
    return measure._git_text(rp, *args)


def _day(date):
    return datetime.date.fromisoformat(date)


def _bodies(rp, head):
    """{sha: full message} of the first-parent line."""
    out = {}
    for rec in _git(rp, "log", "--first-parent", "--no-color", "--format=%H%x1f%B%x1e", head).split("\x1e"):
        rec = rec.strip("\n")
        if rec:
            sha, _, body = rec.partition("\x1f")
            out[sha] = body
    return out


def _pr_commits(rp, row):
    """The commits a PR brought: its squash commit, or the merge commit and the second parent's side."""
    if len(row["parents"]) < 2:
        return {row["sha"]}
    side = _git(rp, "rev-list", f"{row['parents'][0]}..{row['parents'][1]}").split()
    return {row["sha"], *side}


def _skip(path):
    """Generated or vendored files are no one's lines (complexity.kind_of)."""
    return complexitymod.kind_of(path) == "generated"


def _hunks(rp, a, b, side):
    """{path: [(start, count)]} of `git diff -w -U0 a b` — side "old" (the lines removed / changed) or "new" (added).
    The Issue's docs/specs/<N>/ and generated files are left out; a binary file has no hunk."""
    text = _git(rp, *measure.DIFF, "-w", "-U0", "--no-renames", a, b)
    out, path = {}, None
    for line in text.split("\n"):
        if line.startswith("--- "):
            old = line[4:]
            path = None if old == "/dev/null" else old[2:]
            if side == "new":
                path = None
        elif line.startswith("+++ "):
            new = line[4:]
            if side == "new":
                path = None if new == "/dev/null" else new[2:]
        elif line.startswith("@@") and path and not SPECS.match(path) and not _skip(path):
            m = HUNK.match(line)
            if not m:
                continue
            start, count = (int(m.group(1)), int(m.group(2) or 1)) if side == "old" else \
                (int(m.group(3)), int(m.group(4) or 1))
            if count:
                out.setdefault(path, []).append((start, count))
    return out


def _blame(rp, rev, path, ranges=None, cache=None):
    """[(commit, line text)] of `git blame -w --porcelain` at `rev` (only `ranges` when given); [] when it fails.
    `cache` ({(rev, path): lines}) keeps whole-file blames: the PRs of the last window share their end commit."""
    if cache is not None and not ranges and (rev, path) in cache:
        return cache[(rev, path)]
    out = _blame_run(rp, rev, path, ranges)
    if cache is not None and not ranges:
        cache[(rev, path)] = out
    return out


def _blame_run(rp, rev, path, ranges=None):
    args = ["blame", "-w", "--porcelain"]
    for start, count in ranges or ():
        args += ["-L", f"{start},+{count}"]
    try:
        text = _git(rp, *args, rev, "--", path)
    except gitopsmod.GitError:
        return []
    out, cur = [], None
    for line in text.split("\n"):
        if line.startswith("\t"):
            out.append((cur, line[1:]))
        elif re.match(r"\A[0-9a-f]{40} ", line):
            cur = line[:40]
    return out


def engine_pr_numbers(records, repo):
    """{pr: issue} of the PRs the records' Issues of `repo` created (measure.engine_prs), or None (no records)."""
    if not repo or not records or not os.path.isdir(records):
        return None
    try:
        scanned = measure.scan(records, repos=[repo])[repo]
    except (measure.MeasureError, OSError, ValueError):
        return None
    return {p["number"]: i["issue"] for i in scanned["issues"] for p in i["prs"]}


def reverted_in_digest(home, repo):
    """{pr} the digest's `reverted` lines name (rollback --mark-reverted)."""
    if not repo:
        return set()
    try:
        lines, _ = digestmod.read(home, repo)
    except (OSError, ValueError, digestmod.DigestError):
        return set()
    return {l.get("pr") for l in lines if l.get("kind") == digestmod.KIND_ROLLBACK
            and l.get("action") == digestmod.REVERTED and isinstance(l.get("pr"), int)}


def _labelled_fix(gh, budget, pr, word):
    """--github: the PR carries a label with `word` (data/measure/aftermath.json) in its name (gh, read only, within
    the budget)."""
    if gh is None or pr is None:
        return False
    try:
        raw = budget.call(gh, f"pr {pr} labels", "pr", "view", str(pr), "--repo", gh.repo, "--json", "labels")
        names = [(l or {}).get("name", "") for l in (json.loads(raw) or {}).get("labels") or ()]
    except (github.GhError, measure.QualitySkip, ValueError, OSError):
        return False
    return any(word in n.lower() for n in names)


def scan(git_dir, repo=None, records=None, since=None, until=None, window_days=WINDOW_DAYS, environ=None,
         engine_home=None, gh=None):
    """The aftermath report of one repository (module text)."""
    for d in (since, until):
        if d is not None and not measure.DATE.match(d):
            raise AftermathError(f"bad date {d!r} (YYYY-MM-DD)")
    path = os.path.abspath(os.path.expanduser(git_dir))
    if not os.path.isdir(path):
        raise AftermathError(f"no repository folder: {path}")
    rp = measure._Repo(path, environ)
    window = datetime.timedelta(days=window_days)
    rec = engine_pr_numbers(records, repo)
    try:
        ref, head = measure._resolve(rp, None)
        commits = list(reversed(measure._first_parent(rp, head)))          # oldest first
        specs = measure._specs_touch(rp, head)
        ids, tips = measure.engine_branches(rp, head)
        bodies = _bodies(rp, head)
        rows, by_pr = [], {}
        for c in commits:
            if not c[1]:
                continue
            who, pr, why = measure.who_of(c, specs, ids, tips, rp)
            if pr is None:
                continue
            if rec is not None:
                who = measure.ENGINE if pr in rec else (measure.OUTSIDE if who == measure.ENGINE else who)
            row = {"sha": c[0], "parents": c[1], "date": c[2], "subject": c[3][:200], "pr": pr, "who": who,
                   "issue": (rec or {}).get(pr), "reverted": [], "fixes": [], "churn": None}
            rows.append(row)
            by_pr.setdefault(pr, row)
        for row in rows:
            row["commits"] = _pr_commits(rp, row)
        owner = {}
        for row in rows:
            for s in row["commits"]:
                owner.setdefault(s, row)
        in_window = [r for r in rows if (since is None or r["date"] >= since) and (until is None or r["date"] <= until)]
        # reverted
        digest_rev = reverted_in_digest(engine_home, repo) if engine_home else set()
        for c in commits:
            body = bodies.get(c[0], "")
            for short in REVERTS.findall(body):
                hit = next((r for s, r in owner.items() if s.startswith(short)), None)
                if hit is not None and c[0] not in hit["commits"]:
                    hit["reverted"].append({"by": c[0], "date": c[2], "how": "This reverts commit"})
            m = REVERT_SUBJECT.match(c[3])
            if m:
                for r in rows:
                    if r["subject"] == m.group(1) and r["sha"] != c[0] and not any(x["by"] == c[0] for x in r["reverted"]):
                        r["reverted"].append({"by": c[0], "date": c[2], "how": "Revert subject"})
        for pr in digest_rev:
            if pr in by_pr:
                by_pr[pr]["reverted"].append({"by": None, "date": None, "how": "digest reverted"})
        # follow-up fixes (SZZ, simplified)
        budget = measure.GhBudget(calls=GH_CALLS_MAX, seconds=GH_TIME_S)
        rule = _rule()
        last = (_day(until) + window) if until else None
        for f in rows:
            if since and f["date"] < since or last and _day(f["date"]) > last:
                continue                         # it cannot fix a PR of the window (it is before it, or W after)
            if not (rule["fix_subject"].match(f["subject"]) or _labelled_fix(gh, budget, f["pr"], rule["label_word"])):
                continue
            linked = set()
            for p, ranges in _hunks(rp, f["parents"][0], f["sha"], "old").items():
                for sha, text in _blame(rp, f["parents"][0], p, ranges):
                    r = owner.get(sha)
                    if r is None or r is f or not text.strip():
                        continue
                    if _day(r["date"]) <= _day(f["date"]) <= _day(r["date"]) + window:
                        linked.add(id(r))
                        if not any(x["by"] == f["sha"] for x in r["fixes"]):
                            r["fixes"].append({"by": f["sha"], "pr": f["pr"], "date": f["date"]})
        # churn
        dates = [(c[2], c[0]) for c in commits]
        cache = {}
        for r in in_window:
            if r["who"] not in WHO:
                continue
            end_day = _day(r["date"]) + window
            end = [sha for d, sha in dates if _day(d) <= end_day][-1]
            files = _hunks(rp, r["parents"][0], r["sha"], "new")
            if len(files) > CHURN_FILES_MAX:
                r["churn"] = {"added": None, "rewritten": None, "ratio": None, "until": end,
                              "skipped": f"{len(files)} files (over {CHURN_FILES_MAX})"}
                continue
            added = survived = 0
            for p, ranges in files.items():
                n = sum(cnt for _, cnt in ranges)
                if not n:
                    continue
                added += n
                survived += sum(1 for sha, text in _blame(rp, end, p, cache=cache) if sha in r["commits"])
            r["churn"] = {"added": added, "rewritten": max(added - survived, 0),
                          "ratio": round(max(added - survived, 0) / added, 4) if added else None, "until": end}
    except gitopsmod.GitError as e:
        raise AftermathError(f"{path}: {e}") from None
    missing = []
    for pr, issue in sorted((rec or {}).items()):
        if pr not in by_pr:
            missing.append({"pr": pr, "issue": issue, "why": "없음 (기본 줄에 머지 커밋이 없음 — 닫혔거나 아직 열림)"})
    return {"format": FORMAT, "kind": "aftermath", "repo": repo, "git": path, "ref": ref, "head": head,
            "since": since, "until": until, "window_days": window_days, "records": rec is not None,
            "groups": {w: _group([r for r in in_window if r["who"] == w]) for w in WHO},
            "prs": [_public(r) for r in in_window], "not_found": missing,
            "github": {"calls": budget.used} if gh is not None else None}


def _public(r):
    return {k: r[k] for k in ("sha", "date", "pr", "who", "issue", "subject", "reverted", "fixes", "churn")}


def _group(rows):
    ratios = [r["churn"]["ratio"] for r in rows if r["churn"] and r["churn"]["ratio"] is not None]
    return {"prs": len(rows), "reverted": sum(1 for r in rows if r["reverted"]),
            "fixed": sum(1 for r in rows if r["fixes"]), "fix_links": sum(len(r["fixes"]) for r in rows),
            "churn_median": round(statistics.median(ratios), 4) if ratios else None, "churn_n": len(ratios)}


# --- output ------------------------------------------------------------------------------------------------------------

LABEL = {measure.ENGINE: "엔진 PR", measure.OUTSIDE: "엔진 밖 PR"}


def _ratio(a, b):
    return measure.NONE if not b else f"{a}/{b} ({100 * a / b:.0f}%)"


def to_markdown(rep):
    lines = [f"# 머지 뒤 결과 — {rep['repo'] or rep['git']} (1.3.0 V11)", "",
             f"`{rep['ref']}` = `{rep['head'][:12]}` · 기간 {rep['since'] or '처음'} ~ {rep['until'] or '끝'} · 창 "
             f"{rep['window_days']}일 · 엔진 PR 출처: {'기록(pr-created)' if rep['records'] else 'git (WHO_RULE)'} · "
             "보고만 (판단 근거는 1.4.0부터)", "",
             "| 묶음 | PR | 되돌림 | 후속 fix 연결 (PR / 연결 수) | 변동 중앙 (n) |", "|---|---|---|---|---|"]
    for w in WHO:
        g = rep["groups"][w]
        lines.append(f"| {LABEL[w]} | {g['prs']} | {_ratio(g['reverted'], g['prs'])} | {_ratio(g['fixed'], g['prs'])} "
                     f"/ {g['fix_links']} | {measure.NONE if g['churn_median'] is None else g['churn_median']} "
                     f"({g['churn_n']}) |")
    hit = [p for p in rep["prs"] if p["reverted"] or p["fixes"]]
    if hit:
        lines += ["", "## 되돌림·후속 fix 가 있는 PR", "", "| PR | 묶음 | 머지 | 제목 | 되돌림 | 후속 fix |", "|---|---|---|---|---|---|"]
        for p in hit:
            lines.append(f"| #{p['pr']} | {LABEL.get(p['who'], p['who'])} | {p['date']} | {p['subject'][:60]} | "
                         + (", ".join((x["by"] or "digest")[:12] for x in p["reverted"]) or "—") + " | "
                         + (", ".join(f"#{x['pr']} ({x['date']})" for x in p["fixes"]) or "—") + " |")
    if rep["not_found"]:
        lines += ["", "## 기록의 엔진 PR 중 줄에 없는 것", ""] + [f"- #{m['pr']} (이슈 #{m['issue']}): {m['why']}"
                                                         for m in rep["not_found"]]
    lines += ["", "정의: 되돌림 = `This reverts commit <PR 커밋>` 또는 제목 `Revert \"<PR 제목>\"`, digest reverted 줄. 후속 fix = "
              "창 안의 fix/hotfix/bugfix 제목 커밋이 지우거나 바꾼 줄(공백 변경 제외)을 그 커밋 직전에서 blame -w 해 PR 의 "
              "커밋이 만든 줄이면 연결(SZZ 단순판). 변동 = PR 이 더한 줄 중 창 끝에서 더는 그 PR 의 것이 아닌 비율.", ""]
    return "\n".join(lines)


def run_cli(args, environ, out, make_gh=None):
    """engine.py metrics aftermath → exit 0 (MeasureError → refused)."""
    if not args.git or len(args.git) != 1:
        raise AftermathError("metrics aftermath reads one repository: give one --git DIR (and its --repo O/N)")
    if args.repo and len(args.repo) != 1:
        raise AftermathError("metrics aftermath: one --repo O/N (the repository of --git)")
    if args.replay or args.ref or args.aftermath or getattr(args, "health", None):
        raise AftermathError("--replay / --ref / --aftermath / --health belong to `metrics fitness` / `metrics "
                             "complexity`")
    if getattr(args, "followup", False):                                 # 1.4.0 merge 2 H1-11
        raise AftermathError("--followup belongs to `metrics methods`")
    if args.github and not args.repo:
        raise AftermathError("--github needs --repo O/N")
    repo = args.repo[0] if args.repo else None
    records = os.path.abspath(os.path.expanduser(args.records)) if args.records else measure.default_records(environ)
    gh = None
    if args.github:
        gh = (make_gh or (lambda r: github.Gh(r, env=environ)))(repo)
    rep = scan(args.git[0], repo=repo, records=records, since=args.since, until=args.until,
               window_days=args.window_days or WINDOW_DAYS, environ=environ,
               engine_home=pathsmod.engine_home(environ), gh=gh)
    md = to_markdown(rep)
    for p, text in ((args.json, json.dumps(rep, ensure_ascii=False, indent=1) + "\n"), (args.md, md)):
        if p:
            if measure._inside(p, rep["git"]):
                raise AftermathError(f"refused: {p} is inside the measured repository (metrics is read only)")
            measure._write(p, text, records)
    if not args.md and not args.json:
        out.write(md)
    else:
        e, o = rep["groups"][measure.ENGINE], rep["groups"][measure.OUTSIDE]
        out.write(f"{rep['repo'] or rep['git']}: engine PRs {e['prs']} (reverted {e['reverted']}, fixed after "
                  f"{e['fixed']}), outside PRs {o['prs']} (reverted {o['reverted']}, fixed after {o['fixed']})\n")
    return 0
