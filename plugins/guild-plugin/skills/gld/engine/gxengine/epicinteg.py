"""The epic's integration check (1.1.0 E5, readiness/v110/epic.md §4.7) — two judge sessions, no code run.

When every child of an epic is in the default branch (merged, or closed as decided / not planned), a tech-lead
session reads the parent's acceptance criteria and the children (their bodies, pull requests, outcomes) beside a
read-only detached tree of the default branch's tip and answers one row per AC {ac, children, status met|gap|decided,
evidence}, the seams between children and the gaps (each a supplement-child candidate: key, title, body, depends);
then a leader session decides `pass` or `gap` (reason, recommendation). Like a triage meeting the sessions are judges
in a folder of their own: their in/ holds the one input file, they write nothing (a changed tree fails the check).

run_check(request, run_seat) → {verdict pass|gap|None, rows, seams, gaps, recommendation, note, cost_usd, failed}
— the epic supervisor's `integrate` unit (epic.EpicUnits). `failed` (a FAIL_* code) means no verdict: the epic stops
`integration-gap` and a human answers (rerun / close-as-decided / escalate)."""

import json
import os
import re
import time

from . import codes, defaults, fsafe, gitops, roles, schema

FORMAT = 1
INPUT_FILE = "integration-input.json"
TECH_LEAD, LEADER = "tech-lead", "leader"
SESSION_STEP = "integration"
COMPLETED = "completed"
STATUSES = ("met", "gap", "decided")
VERDICTS = ("pass", "gap")
KEY_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,39}$")
FORMAT_TRIES = 2

FAIL_SESSION_START = "session-start"
FAIL_SESSION = "session"             # a session did not complete (quota, wall clock, budget, error)
FAIL_FORMAT = "format"               # an answer the engine refused FORMAT_TRIES times
FAIL_BOUNDARY = "boundary"           # a session wrote into its tree
FAIL_BUDGET = "budget"               # the check reached defaults.EPIC_INTEGRATION_MAX_USD before a session
FAIL_CODES = (FAIL_SESSION_START, FAIL_SESSION, FAIL_FORMAT, FAIL_BOUNDARY, FAIL_BUDGET)


class IntegrationError(Exception):
    """The check cannot start (no canary record, the tree cannot be made) — a FAIL_SESSION_START."""


def _data(rel):
    from . import instructions
    with open(os.path.join(instructions.DATA_DIR, rel), encoding="utf-8") as f:
        return f.read()


def _sections(text):
    out, cur, buf = {}, None, []
    for line in text.split("\n"):
        if line.startswith("## "):
            if cur is not None:
                out[cur] = "\n".join(buf).strip()
            cur, buf = line[3:].strip(), []
        elif cur is not None:
            buf.append(line)
    if cur is not None:
        out[cur] = "\n".join(buf).strip()
    return out


def task_file(seat):
    return f"tasks/epic/{seat}.md"


def system_prompt(seat):
    from . import instructions
    role = _sections(_data(task_file(seat))).get("Role")
    if not role:
        raise IntegrationError(f"{task_file(seat)} has no ## Role section")
    return instructions.system_prompt(None, None, role)


def instruction(seat, inp, *, in_dir, session, errors=(), tree=None):
    task = _sections(_data(task_file(seat))).get("Task")
    if not task:
        raise IntegrationError(f"{task_file(seat)} has no ## Task section")
    out = [f"# Integration check of epic #{inp['parent']['number']} — {inp['repo']}", task, "## This session",
           f"Session {session} · seat `{seat}` · attempt {inp['attempt']} · {len(inp['children'])} child(ren).",
           f"Engine folder `{in_dir}`:\n\n- `{INPUT_FILE}`"]
    if tree:
        out.append(f"The default branch `{inp['default_branch']}` at `{inp['sha'] or '?'}` is checked out read only in "
                   f"your working folder `{tree}` — read the code there; write nothing anywhere.")
    if errors:
        out.append("## Your previous answer was refused\n\n" + "\n".join(f"- {c}: {d}" for c, d in errors[:20]))
    return "\n\n".join(out) + "\n"


def build_input(req):
    """The one input file of both sessions (no free text of the engine's own — GitHub's texts as they are)."""
    issue = req.get("issue") or {}
    bodies = req.get("bodies") or {}
    return {"format": FORMAT, "repo": req["repo"], "attempt": req["attempt"], "default_branch": req["default_branch"],
            "sha": req.get("sha"),
            "parent": {"number": req["parent"], "title": issue.get("title") or "", "body": issue.get("body") or ""},
            "children": [{"issue": r["issue"], "outcome": r["outcome"], "merged": bool(r.get("merged")),
                          "pr": r.get("pr"), "siblings": r.get("siblings") or [], "body": bodies.get(r["issue"], "")}
                         for r in req["children"]]}


def review_schema(inp):
    return schema.fill_enums(schema.load_schema("integration-review"),
                             {"{children}": [c["issue"] for c in inp["children"]]})


def verdict_schema():
    return schema.load_schema("leader-answer-integration")


def check_review(got, inp):
    """[(code, detail)] the engine refuses in a tech-lead answer (a schema checks the shape)."""
    if not isinstance(got, dict):
        return [("shape", "not an object")]
    errs = []
    kids = {c["issue"] for c in inp["children"]}
    rows = got.get("rows")
    if not isinstance(rows, list) or not rows:
        errs.append(("rows", "one row per acceptance criterion of the parent — none given"))
        rows = []
    for i, r in enumerate(rows):
        if not isinstance(r, dict) or r.get("status") not in STATUSES:
            errs.append(("row", f"row {i + 1}: status must be one of {', '.join(STATUSES)}"))
            continue
        bad = [n for n in r.get("children") or () if n not in kids]
        if bad:
            errs.append(("row", f"row {i + 1}: {bad} are no children of this epic"))
    keys = []
    for g in got.get("gaps") or ():
        if not isinstance(g, dict) or not KEY_RE.match(str(g.get("key") or "")) or not str(g.get("title") or "").strip():
            errs.append(("gap", "a gap needs a key (a-z0-9-, at most 40) and a title"))
            continue
        keys.append(g["key"])
        bad = [n for n in g.get("depends") or () if n not in kids]
        if bad:
            errs.append(("gap", f"gap {g['key']}: depends on {bad}, no children of this epic"))
    if len(keys) != len(set(keys)):
        errs.append(("gap", "two gaps with one key"))
    if any(isinstance(r, dict) and r.get("status") == "gap" for r in rows) and not (got.get("gaps") or ()):
        errs.append(("gap", "a row says gap — name the gap in `gaps`"))
    return errs


def check_verdict(got):
    if not isinstance(got, dict) or got.get("verdict") not in VERDICTS:
        return [("verdict", f"verdict must be one of {', '.join(VERDICTS)}")]
    if not str(got.get("reason") or "").strip():
        return [("reason", "say why in one or two sentences")]
    return []


def _cost(res):
    c = (res or {}).get("cost_usd")
    return float(c) if isinstance(c, (int, float)) and not isinstance(c, bool) else 0.0


def run_check(req, run_seat, *, max_usd=None, say=None):
    """The check over `req` (epic._Run.integrate's request). `run_seat(seat, n, instruction_fn, system_prompt_text,
    schema, input_text)` → {end, structured, cost_usd, boundary_ok} (IntegrationSeats or a double)."""
    max_usd = defaults.EPIC_INTEGRATION_MAX_USD if max_usd is None else max_usd
    say = say or (lambda line: None)
    inp = build_input(req)
    text = json.dumps(inp, ensure_ascii=False, indent=1) + "\n"
    st = {"spent": 0.0, "n": 0}
    out = {"verdict": None, "rows": [], "seams": [], "gaps": [], "recommendation": None, "note": None,
           "cost_usd": 0.0, "failed": None}

    def fail(code, note):
        out.update(failed=code, note=str(note)[:500], cost_usd=round(st["spent"], 6))
        say(f"integration check: no verdict — {code}: {note}")
        return out

    def ask(seat, schema_obj, body, checker):
        errors = []
        for _ in range(FORMAT_TRIES):
            if st["spent"] >= max_usd:
                return None, (FAIL_BUDGET, f"${st['spent']:.2f} spent before the {seat} session (cap ${max_usd:.2f})")
            st["n"] += 1
            k = st["n"]
            try:
                res = run_seat(seat, k, lambda in_dir, tree=None: instruction(seat, inp, in_dir=in_dir, session=k,
                                                                              errors=errors, tree=tree),
                               system_prompt(seat), schema_obj, body)
            except Exception as e:  # noqa: BLE001 — nothing was paid; a human decides
                return None, (FAIL_SESSION_START, f"the {seat} session could not start: {type(e).__name__}: {e}")
            st["spent"] += _cost(res)
            if res.get("boundary_ok") is False:
                return None, (FAIL_BOUNDARY, f"the {seat} session wrote into its tree")
            if res.get("end") != COMPLETED:
                return None, (FAIL_SESSION, f"the {seat} session ended {res.get('end')}")
            errors = checker(res.get("structured"))
            if not errors:
                return res["structured"], None
        return None, (FAIL_FORMAT, "; ".join(f"{c} {d}" for c, d in errors[:3]))

    review, why = ask(TECH_LEAD, review_schema(inp), text, lambda g: check_review(g, inp))
    if review is None:
        return fail(*why)
    out.update(rows=review["rows"], seams=list(review.get("seams") or ()), gaps=list(review.get("gaps") or ()))
    ltext = json.dumps(dict(inp, review=review), ensure_ascii=False, indent=1) + "\n"
    verdict, why = ask(LEADER, verdict_schema(), ltext, check_verdict)
    if verdict is None:
        return fail(*why)
    out.update(verdict=verdict["verdict"], recommendation=verdict.get("recommendation") or None,
               note=str(verdict.get("reason") or "")[:1000], cost_usd=round(st["spent"], 6))
    if out["verdict"] == "pass":
        out["gaps"] = []
    say(f"integration check: {out['verdict']} (${st['spent']:.2f})")
    return out


# --- the real sessions -----------------------------------------------------------------------------------------

def _snapshot(root):
    out = {}
    for d, dirs, files in os.walk(root):
        dirs[:] = [x for x in dirs if x != ".git"]
        for f in files:
            p = os.path.join(d, f)
            try:
                s = os.lstat(p)
            except FileNotFoundError:
                continue
            out[os.path.relpath(p, root)] = (s.st_size, int(s.st_mtime_ns))
    return out


class IntegrationSeats:
    """`run_seat` with real judge sessions (session.run_session): cwd = a detached worktree of the default branch's
    tip (gitops.detached_worktree — removed by close()), the session's in/ is the one engine folder it may read, it
    writes nothing (judge, no outputs) — a changed tree fails the check. A passing judge canary record must exist
    (no paid canary is started for the check). Sessions: <parent records>/integration/<attempt>/<n>/."""

    def __init__(self, paths, attempt, *, checkout, default_branch, environ, plugin_root, config_raw, run_session=None,
                 cli_version=None, git=gitops):
        from . import session
        self.p, self.k, self.git = paths, attempt, git
        self.environ, self.plugin_root, self.config = dict(environ), plugin_root, dict(config_raw or {})
        self._run = run_session or session.run_session
        self.version = (cli_version or session.cli_version)("claude", self.environ)
        self.root = os.path.join(paths.issue_dir, "integration", str(int(attempt)))
        self.tmp = os.path.join(paths.engine_home, "tmp", paths.owner, paths.name, f"{paths.issue}-integration-{attempt}")
        self.ctx = git.main_context(checkout, base_env=self.environ)
        self.sha = git.fetch_branches(self.ctx, [default_branch])[default_branch]
        from . import canaryrun
        self.canary_key = canaryrun.role_key(self.version, codes.RoleClass.JUDGE.value, None, environ=self.environ)
        if not canaryrun.record_ok(paths.engine_home, self.canary_key):
            raise IntegrationError(f"no passing judge canary record {self.canary_key} (any `/gld dev` makes it)")
        self.tree = None

    def open_tree(self):
        if self.tree is None:
            path = os.path.join(self.tmp, "tree")
            fsafe.make_dirs(self.tmp, root=self.p.engine_home)
            self.tree = self.git.detached_worktree(self.ctx, path, self.sha)
        return self.tree.work_tree

    def close(self):
        if self.tree is not None:
            try:
                self.git.remove_worktree(self.ctx, self.tree.work_tree)
            finally:
                self.tree = None

    def __call__(self, seat, n, instruction_fn, system_prompt_text, schema_obj, input_text):
        from . import render, session
        home = self.p.engine_home
        tree = self.open_tree()
        folder = os.path.join(self.root, str(n))
        in_dir = os.path.join(folder, "in")
        run_tmp = os.path.join(self.tmp, f"s{n}")
        for d in (in_dir, run_tmp, self.p.cache):
            fsafe.make_dirs(d, root=home)
        specs = os.path.join(tree, "docs", "specs", str(self.p.issue))
        os.makedirs(specs, exist_ok=True)
        fsafe.write_text(os.path.join(in_dir, INPUT_FILE), input_text, root=home)
        user = os.path.realpath(self.environ.get("HOME") or os.path.expanduser("~"))
        ccd = os.path.realpath(self.environ.get("CLAUDE_CONFIG_DIR") or os.path.join(user, ".claude"))
        leader = seat == LEADER
        model, effort = roles.plugin(LEADER).model["default"] if leader else defaults.EPIC_INTEGRATION_MODEL_EFFORT
        max_usd = session.session_budget(seat, None, stage=codes.STAGE4)
        text = instruction_fn(os.path.realpath(in_dir), tree=tree)
        main = os.path.realpath(self.ctx.main_checkout)
        paths = {"home": user, "claude_config_dir": ccd, "worktree": os.path.realpath(tree), "main_checkout": main,
                 "git_common_dir": os.path.realpath(self.ctx.common_dir), "own_worktree": os.path.realpath(self.tree.git_dir),
                 "engine_records": os.path.realpath(self.p.records), "run_tmp": os.path.realpath(run_tmp),
                 "cache": os.path.realpath(self.p.cache), "plugin_root": self.plugin_root, "issue": self.p.issue,
                 "in_dir": os.path.realpath(in_dir), "other_worktrees": [], "other_repo_roots": []}
        rin = render.RenderInput(
            kind="role", role=seat, role_class=roles.role_class(seat), step=SESSION_STEP, attempt=n, issue=self.p.issue,
            outputs=[], paths=paths, config=self.config, model=model, effort=effort,
            tools=list(defaults.TOOLS[codes.RoleClass.JUDGE.value]), max_budget_usd=max_usd, json_schema=schema_obj,
            instruction=text, system_prompt=system_prompt_text, resume=None,
            bash_timeout_ms=defaults.RUN_TIMEOUT_MIN * 60 * 1000)
        brief = {"format": FORMAT, "parent": self.p.issue, "attempt": self.k, "session": n, "seat": seat, "model": model,
                 "effort": effort, "max_budget_usd": max_usd, "cli_version": self.version, "canary_key": self.canary_key,
                 "tree_sha": self.sha, "in_files": [INPUT_FILE], "instruction": text,
                 "created_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}
        fsafe.write_json(os.path.join(folder, "brief.json"), brief, root=home)
        before = _snapshot(tree)
        sres = self._run(rin, folder, self.environ, limits={"wall_clock_s": defaults.TRIAGE_SESSION_WALL_CLOCK_S},
                         version=self.version, stage=codes.STAGE4)
        ok = _snapshot(tree) == before
        if sres.structured is not None:
            fsafe.write_json(os.path.join(folder, "result.json"), sres.structured, root=home)
        cost = (sres.cost or {}).get("cost_usd")
        facts = {"format": FORMAT, "end": sres.end, "exit_code": sres.exit_code, "cost_usd": cost, "model": sres.model,
                 "duration_s": sres.duration_s, "session_id": sres.session_id, "denials": len(sres.denials or ()),
                 "quota_reset_at": sres.quota_reset_at, "boundary_ok": ok, "warnings": list(sres.warnings or ())[:20]}
        fsafe.write_json(os.path.join(folder, "facts.json"), facts, root=home)
        return {"end": sres.end, "structured": sres.structured, "cost_usd": cost, "boundary_ok": ok}


def make_check(*, checkout, environ, plugin_root, config_raw, run_session=None, cli_version=None, git=gitops):
    """The epic supervisor's `integrate` unit with real sessions."""
    def check(req):
        try:
            seats = IntegrationSeats(req["paths"], req["attempt"], checkout=checkout, default_branch=req["default_branch"],
                                     environ=environ, plugin_root=plugin_root, config_raw=config_raw,
                                     run_session=run_session, cli_version=cli_version, git=git)
        except Exception as e:  # noqa: BLE001 — no session ran: no verdict, a human decides
            return {"verdict": None, "rows": [], "seams": [], "gaps": [], "recommendation": None, "cost_usd": 0.0,
                    "failed": FAIL_SESSION_START, "note": f"{type(e).__name__}: {e}"[:500]}
        try:
            return run_check(dict(req, sha=seats.sha), seats, say=lambda line: req["out"].write(line + "\n"))
        finally:
            seats.close()
    return check
