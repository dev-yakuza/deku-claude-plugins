"""`engine.py evolve rules` — the prose rules of one repository, bullet by bullet, with clues only (1.2.0 E2,
design/guild/24-redesign/v120/plan-e-3.md §1.2).

evolve turns prose rules into checks, shrinks the ones a check already enforces and proposes deleting the ones that
rest on one case (plan §1.1). Its judgment (E4) needs the rules laid out first. This command lays them out without
judging anything:

    | what               | how                                                                                   |
    | rules              | every bullet (`-` `*` `+` `1.`) of RULE_FILES, with its continuation lines, as one    |
    |                    |   rule at file:line — its section (the nearest heading or bold-only line) and block    |
    |                    |   (the role file's `guild:persona` part or its `guild:persona:habits` part)            |
    | issues             | the distinct `#N` / `PR #N` it cites — not `evolve #N` (an evolve round), not `AC #N`, |
    |                    |   not inside `code`; `single_evidence` = exactly one (and, per issue, every rule that |
    |                    |   cites only it — one case copied into several files)                                  |
    | duplicates         | rules of different files whose normalised text is alike (character 3-gram Jaccard     |
    |                    |   >= DUP_JACCARD, or the shorter one inside the longer >= DUP_CONTAINMENT), grouped     |
    | enforced_by        | a clue a check may already enforce it: the rule names an ENFORCERS entry (a config    |
    |                    |   `commands` name or its script, a gates/rules file, a test/**/*guard* file, an        |
    |                    |   analysis_options lint, a lefthook command, a CI workflow), or says every word of it   |

A clue is a word match, nothing more: it neither says the check covers the rule nor that the rule can go. That
judgment is evolve's (E4), with the rule's text at file:line.

1.2.0 EV1 (word_app evolve #33, PR #2178): evolve judges only the rules Guild wrote. A rule is `authored: human` —
out of every list above (not single evidence, no clue, no duplicate group), counted only (`human_excluded`) — when
it is in the charter (CHARTER, the human's own document), or a line of it came from a commit Guild did not make:

    | Guild's commit (git blame --porcelain -w of the checkout; one `git log --no-walk` for the commits) |
    | an evolve run — its subject names `evolve #N` (any type word, `＃` of a squash title too)            |
    | a harness commit — its subject's scope is `(guild)` (update, migration, an evolve before 1.2.0)     |
    | Guild's init — it adds the engine settings (repoconfig.CONFIG_PATH); the human words init's commit  |
    | a Guild Issue run — it carries the Issue's work documents (defaults.SPECS_DIR, `docs/specs/<N>/`)  |

Any other commit, a line not committed yet, or a file git cannot blame (no git, not tracked) is the human's: what
cannot be shown to be Guild's is never proposed for deletion.

No copy tracking (`-C -C`), measured 2026-12-05 on word_app HEAD 0862c576a: it changed no rule's verdict (71 human
both ways) and took 49.7 s instead of 1.4 s. #2116's 61 lines were moved by rewording (`.claude/agents/leader.md`'s
habits put into the engine leader's answers), so no copy matches; what it did match were 6 generic lines (`split:
none` …) of another file — a Guild commit by chance, the unsafe direction. A moved line stays the human's.

Read only: it writes nothing but the --md / --json files it is given (never inside the repository).
"""

import glob
import hashlib
import json
import os
import re
import subprocess
import time

from . import defaults, repoconfig

FORMAT = 1
SUMMARY_MAX = 300
MAX_FILE_BYTES = 4 * 1024 * 1024
RULE_FILES = ("CLAUDE.md", "AGENTS.md", "docs/standards/**/*.md", ".claude/agents/*.md", ".claude/guild/roles/*.md")
GATE_RULES = ".claude/guild/gates/rules/*.md"
GUARD_TESTS = "test/**/*guard*"
LINT_FILE = "analysis_options.yaml"
LEFTHOOK_FILES = ("lefthook.yml", "lefthook.yaml")
WORKFLOWS = (".github/workflows/*.yml", ".github/workflows/*.yaml")
ENFORCERS = ("command", "script", "gate-rule", "guard-test", "lint", "lefthook", "ci")
DUP_JACCARD = 0.5
DUP_CONTAINMENT = 0.85
DUP_MIN_GRAMS = 40                 # a shorter text than this is only a duplicate by DUP_JACCARD
# Words too common in rules to tie one to a check by themselves.
STOP_WORDS = frozenset("""a an and the of to in on for is are be by or with as at it its this that from not no
test tests guard check checks verify run runs script scripts sh bash py dart js ts md yml yaml json txt lib src
setup lint build format analyze main ci e2e pr prs""".split())
SCRIPT_RE = re.compile(r"(?<![\w$./*-])((?:[\w.-]+/)*[A-Za-z0-9][\w.-]*\.(?:sh|bash|py|dart|js|mjs|ts))\b")
BULLET_RE = re.compile(r"^(\s*)(?:[-*+]|\d+[.)])\s+(\S.*)$")
HEADING_RE = re.compile(r"^\s{0,3}#{1,6}\s+(.*?)\s*#*\s*$")
BOLD_LINE_RE = re.compile(r"^\s*\*\*([^*]+)\*\*\s*(?:\(.*\))?\s*$")
FENCE_RE = re.compile(r"^\s*(```|~~~)")
MARKER_RE = re.compile(r"<!--\s*guild:([\w:-]+)\s*-->")
CODE_RE = re.compile(r"`+[^`]*`+")
NOT_ISSUE_RE = re.compile(r"(?i)\b(?:evolve|AC)\s*#\d+(?:\s*[~\-–]\s*#?\d+)?")
# 1.2.0 E5c (word_app evolve #33): what may follow the number is anything but an ASCII letter, digit or `_` — a
# Korean particle or a punctuation mark ends it (`#1094로`, `#1068에서`, `#936·`), as issuerefs._END at stage >= 4.
# `(?![\w])` read `로` as a word letter, missed `#1094로` and counted leader.md line 69 single-evidence.
ISSUE_RE = re.compile(r"(?<![\w&#/])#(\d{1,6})(?![0-9A-Za-z_])")
WORD_RE = re.compile(r"[a-z][a-z0-9]*")
# 1.2.0 EV1: who wrote a rule (module docstring).
CHARTER = "charter.md"
GUILD_SUBJECT_RE = re.compile(r"(?i)\bevolve\s*[#＃]\d+|\A[a-z][a-z0-9-]*\(guild\)!?:")
SPECS_RE = re.compile(r"\A" + re.escape(defaults.SPECS_DIR.split("{issue}")[0]) + r"\d+/")
UNCOMMITTED = "0" * 40
GIT_TIMEOUT_S = 120
BLAME_HEAD_RE = re.compile(r"^([0-9a-f]{40}) \d+ (\d+)")


class RulesError(Exception):
    pass


def _read(path):
    if os.path.getsize(path) > MAX_FILE_BYTES:
        return None
    with open(path, encoding="utf-8", errors="replace") as f:
        return f.read()


def _glob(repo_dir, pattern):
    """Repository-relative files of a glob (`**` recursive), sorted, never a symbolic link out of the repository."""
    out = []
    for p in glob.glob(os.path.join(repo_dir, pattern), recursive=True):
        if os.path.isfile(p) and _inside(p, repo_dir):
            out.append(os.path.relpath(p, repo_dir).replace(os.sep, "/"))
    return sorted(set(out))


def _short(text, limit=SUMMARY_MAX):
    text = " ".join(text.split())
    return text if len(text) <= limit else text[:limit - 1] + "…"


# ---------------------------------------------------------------- rules

def issues_of(text):
    """The distinct issue / PR numbers a rule cites: `#N`, `PR #N`, `PR#N` — not an evolve round (`evolve #N`,
    `evolve #17~#19`), not an acceptance criterion (`AC #N`), not an example inside `code`."""
    text = CODE_RE.sub(" ", text)
    text = NOT_ISSUE_RE.sub(" ", text)
    text = re.sub(r"(?i)\bPR#", "PR #", text)
    return sorted({int(n) for n in ISSUE_RE.findall(text)})


def normalise(text):
    """The text duplicates are compared on: no markdown marks, no punctuation, lower case, single spaces."""
    text = re.sub(r"[*_`>#\[\]()]", " ", text.lower())
    text = re.sub(r"[^\w\s]", " ", text)
    return " ".join(text.split())


def grams(norm, n=3):
    s = norm.replace(" ", "")
    return {s[i:i + n] for i in range(len(s) - n + 1)} if len(s) >= n else ({s} if s else set())


def parse_rules(rel, text):
    """Every bullet of one markdown file: [{file, line, end_line, depth, section, block, text}]. A bullet's
    continuation lines (not blank, not a bullet, heading, table row, fence or HTML comment) join its text."""
    rules, section, block, fence, cur = [], None, None, False, None
    for i, line in enumerate(text.split("\n"), 1):
        if FENCE_RE.match(line):
            fence, cur = not fence, None
            continue
        if fence:
            continue
        mk = MARKER_RE.search(line)
        if mk:
            name = mk.group(1)
            block = {"persona:start": "persona", "persona:habits": "habits"}.get(name, None if name.endswith(":end")
                                                                                 else block)
            cur = None
            continue
        h = HEADING_RE.match(line)
        if h:
            section, cur = h.group(1).strip(), None
            if block == "habits" and len(line) - len(line.lstrip("#")) <= 2:
                block = None
            continue
        b = BOLD_LINE_RE.match(line)
        if b and not BULLET_RE.match(line):
            section, cur = b.group(1).strip(), None
            continue
        m = BULLET_RE.match(line)
        if m:
            cur = {"file": rel, "line": i, "end_line": i, "depth": len(m.group(1).expandtabs(2)) // 2,
                   "section": section, "block": block, "text": m.group(2).strip()}
            rules.append(cur)
            continue
        s = line.strip()
        if not s or s.startswith("|") or s.startswith("<!--"):
            cur = None
            continue
        if cur is not None:
            cur["text"] += " " + s
            cur["end_line"] = i
    return rules


# ---------------------------------------------------------------- enforcers

def _words(name):
    """The words of an enforcer's name that can tie a rule to it: split on - _ / . and camel case, lower case,
    no STOP_WORDS, three letters or more."""
    base = re.sub(r"\.(sh|bash|py|dart|js|mjs|ts|md|ya?ml)$", "", name.rsplit("/", 1)[-1])
    base = re.sub(r"_test$", "", base)
    parts = re.split(r"[-_./\s]+", re.sub(r"([a-z0-9])([A-Z])", r"\1 \2", base))
    return sorted({p.lower() for p in parts if len(p) >= 3 and p.lower() not in STOP_WORDS})


def _enforcer(kind, name, where, **extra):
    return dict({"kind": kind, "name": name, "where": where, "words": _words(name)}, **extra)


def _yaml_list(text, top, key):
    """The names under `top:` → `key:` of a plain YAML file (a `- name` list or a `name: value` map) — enough for
    analysis_options.yaml's `linter: rules:` and `analyzer: errors:`, no YAML library."""
    names, state, top_ind, key_ind, child_ind = [], 0, 0, 0, None
    for line in text.split("\n"):
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        ind = len(line) - len(line.lstrip())
        s = line.strip()
        if state and ind <= top_ind and not (state == 1 and s.startswith(top + ":")):
            state = 0
        if state == 2 and ind <= key_ind:
            state = 1
        if state == 0 and s == f"{top}:":
            state, top_ind = 1, ind
        elif state == 1 and s == f"{key}:":
            state, key_ind, child_ind = 2, ind, None
        elif state == 2 and (child_ind is None or ind == child_ind):
            child_ind = ind
            m = re.match(r"^-\s*([\w-]+)\s*$", s) or re.match(r"^([\w-]+)\s*:", s)
            if m:
                names.append(m.group(1))
    return names


def enforcers(repo_dir):
    """Every check the repository already runs, by name: (enforcers, sources) — sources says what was read."""
    out, sources = [], {}
    cfg_path = os.path.join(repo_dir, repoconfig.CONFIG_PATH)
    try:
        with open(cfg_path, encoding="utf-8") as f:
            commands = json.load(f).get("commands") or {}
        sources["config"] = "read"
    except FileNotFoundError:
        commands, sources["config"] = {}, "missing"
    except (OSError, ValueError, AttributeError) as e:
        commands, sources["config"] = {}, f"failed: {e}"
    seen_scripts = set()
    for name in sorted(commands):
        cmd = commands[name].get("cmd", "") if isinstance(commands[name], dict) else ""
        out.append(_enforcer("command", name, repoconfig.CONFIG_PATH, builtin=not cmd))
        for script in SCRIPT_RE.findall(cmd or ""):
            if script not in seen_scripts:
                seen_scripts.add(script)
                out.append(_enforcer("script", script, f"{repoconfig.CONFIG_PATH} commands.{name}"))
    for rel in _glob(repo_dir, GATE_RULES):
        text = _read(os.path.join(repo_dir, rel)) or ""
        st = re.search(r"^status:\s*(\S+)", text, re.M)
        out.append(_enforcer("gate-rule", os.path.basename(rel)[:-3], rel, status=st.group(1) if st else None))
    for rel in _glob(repo_dir, GUARD_TESTS):
        out.append(_enforcer("guard-test", rel, rel))
    lint = os.path.join(repo_dir, LINT_FILE)
    if os.path.isfile(lint):
        text = _read(lint) or ""
        for name in dict.fromkeys(_yaml_list(text, "linter", "rules") + _yaml_list(text, "analyzer", "errors")):
            out.append(_enforcer("lint", name, LINT_FILE))
    for lf in LEFTHOOK_FILES:
        if os.path.isfile(os.path.join(repo_dir, lf)):
            text = _read(os.path.join(repo_dir, lf)) or ""
            for hook in re.findall(r"^([\w-]+):\s*$", text, re.M):
                for name in _yaml_list(text, hook, "commands"):
                    out.append(_enforcer("lefthook", name, f"{lf} {hook}"))
            for script in SCRIPT_RE.findall(text):
                if script not in seen_scripts:
                    seen_scripts.add(script)
                    out.append(_enforcer("script", script, lf))
    for pattern in WORKFLOWS:
        for rel in _glob(repo_dir, pattern):
            out.append(_enforcer("ci", os.path.basename(rel).rsplit(".", 1)[0], rel))
    return out, sources


def _name_forms(e):
    """The literal forms an enforcer goes by in prose: its name, a path's file name, `-` / `_` swapped; a file's
    repository path. A one-word name (`flutter`, `secrets`, `markdown`) is an everyday word, so it only counts
    as code: `` `name` ``."""
    name = e["name"].lower()
    forms = {name, name.rsplit("/", 1)[-1]}
    forms |= {f.replace("-", "_") for f in forms} | {f.replace("_", "-") for f in forms}
    words = {f for f in forms if len(f) >= 5 and f not in STOP_WORDS and not f.isdigit()}
    plain = {f for f in words if re.search(r"[-_/.]", f)} | {f"`{f}`" for f in words if not re.search(r"[-_/.]", f)}
    if e["kind"] in ("gate-rule", "guard-test", "ci"):
        plain.add(e["where"].lower())
    return plain


def clues(rule_text, ens):
    """The enforcers a rule names: literally (`by: name`), or every one of two or more of its words (`by: words` —
    a rule word may carry a suffix: `tag` matches `tags`)."""
    low = rule_text.lower()
    toks = set(WORD_RE.findall(re.sub(r"[_\-/.]", " ", low)))
    out = []
    for e in ens:
        hit = next((f for f in sorted(_name_forms(e)) if re.search(r"(?<![\w-])" + re.escape(f) + r"(?![\w-])", low)),
                   None)
        if hit:
            out.append({"kind": e["kind"], "name": e["name"], "by": "name", "words": [hit]})
        elif len(e["words"]) >= 2 and all(any(t.startswith(w) for t in toks) for w in e["words"]):
            out.append({"kind": e["kind"], "name": e["name"], "by": "words", "words": e["words"]})
    return out


# ---------------------------------------------------------------- duplicates

def duplicate_groups(rules):
    """Groups of rules of different files that say much the same thing: [{group, rules, files, similarity}] and the
    pairs behind them. Union of every pair over DUP_JACCARD (or DUP_CONTAINMENT for texts of DUP_MIN_GRAMS+)."""
    gs = [grams(normalise(r["text"])) for r in rules]
    parent = list(range(len(rules)))

    def find(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    pairs = []
    for i in range(len(rules)):
        for j in range(i + 1, len(rules)):
            if rules[i]["file"] == rules[j]["file"] or not gs[i] or not gs[j]:
                continue
            small, large = min(len(gs[i]), len(gs[j])), max(len(gs[i]), len(gs[j]))
            if small < DUP_JACCARD * large and small < DUP_MIN_GRAMS:
                continue                                          # cannot reach either bound
            inter = len(gs[i] & gs[j])
            jac = inter / (len(gs[i]) + len(gs[j]) - inter)
            con = inter / small
            if jac >= DUP_JACCARD or (small >= DUP_MIN_GRAMS and con >= DUP_CONTAINMENT):
                pairs.append((i, j, round(jac, 3), round(con, 3)))
                parent[find(i)] = find(j)
    members = {}
    for i, j, _, _ in pairs:
        members.setdefault(find(i), set()).update((i, j))
    best = {}
    for i, j, jac, con in pairs:
        r = find(i)
        best[r] = max(best.get(r, 0), jac)
    groups = []
    for root, idx in sorted(members.items(), key=lambda kv: min(kv[1])):
        idx = sorted(idx)
        groups.append({"rules": [rules[k]["id"] for k in idx], "files": sorted({rules[k]["file"] for k in idx}),
                       "where": [f"{rules[k]['file']}:{rules[k]['line']}" for k in idx],
                       "jaccard_max": best[root],
                       "pairs": [{"a": rules[i]["id"], "b": rules[j]["id"], "jaccard": jac, "containment": con}
                                 for i, j, jac, con in pairs if find(i) == root]})
    for n, g in enumerate(groups, 1):
        g["group"] = f"dup-{n}"
    return groups


# ---------------------------------------------------------------- authored (1.2.0 EV1)

def _git(repo_dir, *args):
    """git's standard output, or raise RulesError with its words (read only: no optional locks)."""
    env = {k: v for k, v in os.environ.items() if k not in ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE")}
    env.update(GIT_OPTIONAL_LOCKS="0", LC_ALL="C")
    try:
        p = subprocess.run(["git", "-C", repo_dir, *args], capture_output=True, env=env, timeout=GIT_TIMEOUT_S)
    except (OSError, subprocess.TimeoutExpired) as e:
        raise RulesError(f"git {args[0]}: {e}") from None
    if p.returncode != 0:
        raise RulesError(f"git {args[0]}: {p.stderr.decode('utf-8', 'replace').strip()[:200]}")
    return p.stdout.decode("utf-8", "replace")


def blame(repo_dir, rel):
    """{line: commit sha} of one file as it is in the checkout (UNCOMMITTED for a line not committed yet)."""
    out = {}
    for line in _git(repo_dir, "blame", "--porcelain", "-w", "--", rel).split("\n"):
        m = BLAME_HEAD_RE.match(line)
        if m:
            out[int(m.group(2))] = m.group(1)
    return out


def guild_commits(repo_dir, shas):
    """{sha: (Guild's?, subject)} of the commits — the module docstring's table."""
    out = {}
    shas = sorted(set(shas) - {UNCOMMITTED})
    if not shas:
        return out
    text = _git(repo_dir, "log", "--no-walk=unsorted", "--no-renames", "--name-status", "--format=%x01%H%x00%s",
                *shas)
    for chunk in text.split("\x01")[1:]:
        head, _, rest = chunk.partition("\n")
        sha, _, subject = head.partition("\x00")
        changes = [l.split("\t") for l in rest.split("\n") if "\t" in l]
        guild = bool(GUILD_SUBJECT_RE.search(subject)) \
            or any(c[0] == "A" and c[-1] == repoconfig.CONFIG_PATH for c in changes) \
            or any(SPECS_RE.match(c[-1]) for c in changes)
        out[sha] = (guild, subject)
    return out


def authored(repo_dir, rules):
    """Set every rule's `authored` (guild · human) and, for a human one, `authored_why`; return what was read."""
    lines, failed = {}, {}
    for rel in sorted({r["file"] for r in rules}):
        if os.path.basename(rel).lower() == CHARTER:
            continue
        try:
            lines[rel] = blame(repo_dir, rel)
        except RulesError as e:
            failed[rel] = str(e)
    commits = {}
    if lines:
        try:
            commits = guild_commits(repo_dir, {s for m in lines.values() for s in m.values()})
        except RulesError as e:
            failed.update({rel: str(e) for rel in lines})
            lines = {}
    for r in rules:
        why = None
        if os.path.basename(r["file"]).lower() == CHARTER:
            why = "charter"
        elif r["file"] in failed:
            why = failed[r["file"]]
        else:
            for n in range(r["line"], r["end_line"] + 1):
                sha = lines[r["file"]].get(n)
                if sha == UNCOMMITTED:
                    why = "uncommitted"
                elif sha and not commits.get(sha, (False, ""))[0]:
                    why = f"{sha[:12]} {_short(commits.get(sha, (False, '?'))[1], 80)}"
                if why:
                    break
        r["authored"], r["authored_why"] = ("human", why) if why else ("guild", None)
    return "git" if not failed else f"failed {len(failed)} files: {next(iter(failed.values()))}"


# ---------------------------------------------------------------- collect

def collect(repo_dir):
    if not os.path.isdir(repo_dir):
        raise RulesError(f"{repo_dir} is not a folder")
    files, missing = [], []
    for pattern in RULE_FILES:
        found = _glob(repo_dir, pattern)
        files += [f for f in found if f not in files]
        if not found:
            missing.append(pattern)
    rules = []
    for rel in files:
        text = _read(os.path.join(repo_dir, rel))
        if text is not None:
            rules += parse_rules(rel, text)
    ens, sources = enforcers(repo_dir)
    sources["authored"] = authored(repo_dir, rules)
    seen = {}
    for r in rules:
        h = hashlib.sha256((r["file"] + "\n" + normalise(r["text"])).encode("utf-8")).hexdigest()[:12]
        seen[h] = seen.get(h, 0) + 1
        r["id"] = f"rule:{h}" + (f"#{seen[h]}" if seen[h] > 1 else "")
        r["issues"] = issues_of(r["text"])
        r["issue_count"] = len(r["issues"])
        guild = r["authored"] == "guild"                 # 1.2.0 EV1: a human's rule is on no list
        r["single_evidence"] = guild and r["issue_count"] == 1
        r["enforced_by"] = clues(r["text"], ens) if guild else []
        r["chars"] = len(r["text"])
    groups = duplicate_groups([r for r in rules if r["authored"] == "guild"])
    in_group = {rid: g["group"] for g in groups for rid in g["rules"]}
    out_rules = []
    for r in rules:
        text = r.pop("text")
        r["duplicate_group"] = in_group.get(r["id"])
        r["summary"] = _short(text)
        out_rules.append(r)
    single = [r for r in out_rules if r["single_evidence"]]
    counts = {
        "files": len(files), "rules": len(out_rules),
        "with_issues": sum(1 for r in out_rules if r["issue_count"]),
        "single_evidence": len(single),
        "single_evidence_issues": len({r["issues"][0] for r in single}),
        "enforced_clue": sum(1 for r in out_rules if r["enforced_by"]),
        "duplicate_groups": len(groups),
        "rules_in_duplicates": len(in_group),
        "human_excluded": sum(1 for r in out_rules if r["authored"] == "human"),
        "enforcers": {k: sum(1 for e in ens if e["kind"] == k) for k in ENFORCERS},
        "by_file": {f: sum(1 for r in out_rules if r["file"] == f) for f in files},
    }
    by_issue = {}
    for r in single:
        by_issue.setdefault(r["issues"][0], []).append(f"{r['file']}:{r['line']}")
    return {"format": FORMAT, "generated_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "files": files, "missing": missing, "sources": sources, "counts": counts,
            "enforcers": ens, "rules": out_rules, "duplicates": groups,
            "single_evidence": [{"issue": n, "where": w} for n, w in sorted(by_issue.items())]}


# ---------------------------------------------------------------- output

def to_markdown(rep):
    """The counts, the single-evidence rules by issue, the duplicate groups and the clues — file:line, no rule text."""
    c = rep["counts"]
    out = ["# evolve 규칙 목록 (단서만)", "",
           f"- 생성: {rep['generated_at']} · 규칙 파일 {c['files']}개 · 규칙(글머리) {c['rules']}개",
           "- 단서는 낱말이 맞았다는 것뿐이다. 판단(전환·축소·삭제)은 evolve 가 file:line 의 원문을 보고 한다.", "",
           "| 항목 | 수 |", "|---|---:|",
           f"| 규칙(글머리) | {c['rules']} |", f"| 이슈를 인용한 규칙 | {c['with_issues']} |",
           f"| 근거 1건 규칙 | {c['single_evidence']} (서로 다른 이슈 {c['single_evidence_issues']}건) |",
           f"| 이미 강제됨 단서가 있는 규칙 | {c['enforced_clue']} |",
           f"| 파일 사이 중복 묶음 | {c['duplicate_groups']} (규칙 {c['rules_in_duplicates']}개) |",
           f"| 사람 저작 제외 | {c['human_excluded']} |",
           "", "| 검사 종류 | 수 |", "|---|---:|"]
    out += [f"| {k} | {n} |" for k, n in c["enforcers"].items()]
    out += ["", "## 파일별 규칙 수", "", "| 파일 | 규칙 |", "|---|---:|"]
    out += [f"| `{f}` | {n} |" for f, n in c["by_file"].items()]
    if rep["missing"]:
        out += ["", "파일 없음: " + ", ".join(f"`{p}`" for p in rep["missing"])]
    out += ["", "## 근거 1건 (이슈별)", "", "| 이슈 | 그 이슈 하나만 인용한 규칙 |", "|---|---|"]
    out += [f"| #{s['issue']} | " + " · ".join(f"`{w}`" for w in s["where"]) + " |" for s in rep["single_evidence"]]
    out += ["", "## 파일 사이 중복 묶음", "", "| 묶음 | 위치 | Jaccard 최대 |", "|---|---|---:|"]
    out += [f"| {g['group']} | {' · '.join(f'`{w}`' for w in g['where'])} | {g['jaccard_max']} |"
            for g in rep["duplicates"]]
    out += ["", "## 이미 강제됨 단서", "", "| 위치 | 검사 (종류: 이름 — 맞은 방식) |", "|---|---|"]
    out += [f"| `{r['file']}:{r['line']}` | " + " · ".join(f"{e['kind']}: `{e['name']}` — {e['by']}"
                                                       for e in r["enforced_by"]) + " |"
            for r in rep["rules"] if r["enforced_by"]]
    return "\n".join(out) + "\n"


def to_text(rep):
    c = rep["counts"]
    return (f"evolve rules: {c['rules']} rules in {c['files']} files · citing an issue {c['with_issues']} · "
            f"single evidence {c['single_evidence']} ({c['single_evidence_issues']} issues) · enforced clue "
            f"{c['enforced_clue']} · duplicate groups {c['duplicate_groups']} · human-authored excluded "
            f"{c['human_excluded']}\n"
            "  enforcers: " + " · ".join(f"{k} {n}" for k, n in c["enforcers"].items()) + "\n")


def _inside(path, root):
    p, r = os.path.realpath(path), os.path.realpath(root)
    return p == r or p.startswith(r.rstrip(os.sep) + os.sep)


def _write(path, text):
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        f.write(text)


def add_parsers(ev, parser_class=None):
    """engine.py evolve rules, beside evolve signals (cli registers; the parsing stays here with the command)."""
    x = ev.add_parser("rules", allow_abbrev=False,
                      help="1.2.0 E2: every prose rule bullet of a repository at file:line, with the issues it cites, "
                           "duplicates across files and already-enforced clues — clues only, read only")
    x.add_argument("--repo-dir", required=True, metavar="DIR", help="the repository's main checkout (read only)")
    x.add_argument("--json", metavar="OUT", help="write the JSON report here (`-` = standard output)")
    x.add_argument("--md", metavar="OUT", help="write the markdown summary here")
    return ev


def run_cli(args, environ, out):
    """engine.py evolve rules: exit 0, or RulesError (cli: refused, exit 4)."""
    repo_dir = os.path.abspath(os.path.expanduser(args.repo_dir))
    for p in (args.json, args.md):
        if p and p != "-" and _inside(p, repo_dir):
            raise RulesError(f"{p} is inside {repo_dir} (this command only reads there)")
    rep = collect(repo_dir)
    text = json.dumps(rep, ensure_ascii=False, indent=1) + "\n"
    if args.json == "-":
        out.write(text)
    elif args.json:
        _write(args.json, text)
    if args.md:
        _write(args.md, to_markdown(rep))
    if args.json != "-":
        out.write(to_text(rep))
    return 0
