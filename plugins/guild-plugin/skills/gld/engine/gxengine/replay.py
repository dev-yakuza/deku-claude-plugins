"""1.2.0 M2: R0 replay — run a recorded judge / writer / leader session again, unchanged or with a named variant,
and compare the answers (design/guild/24-redesign/v120/plan-1-2.md §4).

    engine.py replay plan    [selection] [--json OUT]                  the sample and its expected cost (read only)
                             selection 1.5.8 R3: [--max-prompt TOKENS]  the original's largest prompt ≤ TOKENS
                                                 [--per-repo N]         ≤ N sessions of each repository per step
    engine.py replay run     (--plan FILE | [selection]) [--variant V] [--max-total-usd 40] [--yes] [--run-id ID]
                             [--json OUT]                          1.5.7: the dry run's rows (no --yes; dry_run_json)
                             [--resume]                            continue run ID: only its sessions not started
                                                                   (and a `quota` one) run; 1.2.0 RR1: also a run
                                                                   that was killed — the session it was running
                                                                   runs again; with no run.json (killed before RR1)
                                                                   the run is rebuilt from sessions/<n>/replay.json
                             [--from-run RUN]                      1.2.0 L5: the analyze replay run a chained
                                                                   variant (stage-select-plan) reads its analysis from
                             [--override [O/N=]FILE …]             1.4.0 P10: with --variant override — the role
                                                                   sessions get FILE's contract overrides (its texts
                                                                   beside it) instead of the ones they had; 1.5.0
                                                                   M1-D2: one per repository of the sample (per_repo)
    engine.py replay compare RUN [--against CONTROL] [--md OUT] [--json OUT]
                                                                   decisions = the engine's effective ones
                                                                   (effective: a judge's required check that
                                                                   fails is a block); raw ones beside them
                                                                   1.2.0 RV1: a rebuilt run needs a rebuilt
                                                                   control; its pass reads run-vs-control

What is replayed (§4.1 v1): every recorded session whose tools are Read / Write — judge roles (a review with checks:
"judge"), writing roles without Bash (analyze, test-cases, diagnose, design …: "writer") and the leader (check
folders `runs/<gate>/<n>/` and `leader/<k>/`: "leader"). Developer (work-role) sessions are left out: they need the
repository's test commands.

Rebuilding one session (§4.1 ①–⑥), never writing into the records:
  ① `git cat-file -e <start_head>` in the main checkout — gone: `skip: unreachable` (no checkout: `skip: no-checkout`)
  ② a detached worktree of start_head beside the main checkout: `.gld-replay-<repo>-<run-id>-<n>` (hooks off, under
     the shared git lock), removed when the session ends. 1.2.0 RR1: one already there (a killed run's) is removed
     when it is a detached worktree of the checkout with no change (replay.json `leftover_worktree_removed`); with a
     change (or not such a worktree) the session is `error: <path> … left alone` (`leftover_worktree`; it never
     started, so --resume runs it again once the folder is gone)
  ③ --append-system-prompt from the recorded system_prompt_sources blobs (+ the plugin default role file when the
     repository had none); checked against the brief's system_prompt.sha256 when the engine recorded it (M3)
  ④ the instruction with the recorded in_dir replaced by the replay's own in/ (a copy of the recorded files) —
     the number of replacements is kept; any other path of the records left in it is a difference
  ⑤ --json-schema: the recorded result-schema.json (M3, its sha256 checked); for an earlier record it is computed
     again — a role: results.result_schema (stage-3 catalog / outside checks read back from the instruction); a
     leader: leader.render_answer_schema from in/leader-input.json — and the original result must fit it; else
     `skip: schema-unknown`. 1.2.0 W0: an original that lacks only fields a later engine made required
     (LATER_REQUIRED) fits once they hold the value they had before — `filled` names them (plan, replay.json,
     compare)
  ⑥ render.RenderInput → session.run_session as the engine calls it (same argv, settings, sandbox, budget table)
  1.2.0 RV1: for the variants of replay_variants.REBUILT (the control `rebuilt` and every variant that edits the
     instruction text) ④ is
     rebuilt_instruction — the instruction this engine writes, with no switch, from the record's inputs — before
     the transform; run.json `instruction` says which (INSTRUCTION_RECORDED / INSTRUCTION_REBUILT)
  1.2.0 R5: for replay_variants.NEEDS_NOTES (work-notes) ⑤ gets the optional `notes` property (with_notes), and the
     notes the session returns are checked in its worktree before it is removed (worktree_notes — worknotes.check on
     the files there: start_head plus what the session wrote) — replay.json `notes`, compare's 「작업 노트」 line
  1.5.7: `--variant provider:local+slim-review-diff` (replay_variants.COMBOS — the only names with "+"): the parts'
     transforms in order (Runner.parts), so the local size check reads the slim in/ (local_estimate `unslimmed`: the
     same input with the whole diff); a session slim-review-diff does not apply to is skipped after the estimate
     (DEFERRED). Row `slim` {applied, diff_bytes | why}, run.json / compare `variants`, slim_fit — "N/M applied, fit
     before → after" in the dry run and compare's Markdown
  1.5.8 R1: `--variant provider:local+local-diet` the same way (replay_variants.CUTS: a part that makes in/ smaller
     and its row mark) — row `diet` {applied, diff_bytes, in_bytes | why}, `unslimmed` = the input before the diet,
     compare / dry run / --json `diet` (slim_fit with mark "diet")
  1.5.10 C3: the diet's mark carries `rules` (replay_variants.CUT_RULES — its rule edition; a 1.5.8 row: 1); slim_fit
     gives `rules`, its line `· 규칙 판 N`; compare --against / --repeat of diet runs of other editions (or of a run
     whose rows read several) → `rules_against` / `rules_repeat` (rules_mixed) and a line that their sessions got
     other inputs

Boundary of the replayed session = the engine's, with these paths: engine_records = <engine home>/replay (every
run of every replay, so one run never reads another's results; its in/ is re-opened as usual), and the real
records folder plus the Issue's own worktree are denied as `other_repo_roots`. Results:
`<engine home>/replay/<run-id>/` (run.json, sessions/<n>/{in/, brief.json, result-schema.json, settings.json,
stream.jsonl, stderr.log, result.json, outputs/, original-result.json, original-outputs/, replay.json}).
Temp: `<engine home>/tmp/replay/<run-id>/`, removed at the end (and at the start: a killed run's).
1.2.0 RR1: run.json is written when the run starts and before and after every session (atomically; `run.lock` held
while it runs), so a killed run leaves what it did — `--resume` goes on from there. SIGTERM / SIGINT / SIGHUP stop
it cleanly (`interruptible`): the session's claude group killed, its worktree removed, the row `interrupted`, exit
128 + the signal with the continue command. A SIGKILL cannot be caught: the claude of the running session (a
process group of its own) lives on until it ends — stop it too before --resume.

Cost (§4.2): the plan prints the expected cost (recorded session costs × COST_FACTOR). `run` is a dry run unless
`--yes` (1.2.0 RV1: it also runs the variant's transform on a copy — the `변형` column and "applies to N of M": free); with it, a session that would take the run's spend past `--max-total-usd` (default 40, expected = its
recorded cost × COST_FACTOR) is not started, nor any after it. Sessions run one at a time. The judge canary record
of today's CLI / template / account must be there (as for any engine session) — else the run is refused.

Every input the replay cannot make equal to the recorded session is written as a difference (replay.json
`differences`, the plan's `diff` column): see DIFFERENCES.

Layer: apps (L4). No engine module imports it.
"""

import argparse
import contextlib
import datetime
import fcntl
import glob as globmod
import hashlib
import json
import os
import re
import shutil
import signal
import statistics
import subprocess
import sys
import tempfile
import threading
import types

from . import (acparse, canary, canaryrun, codequery, codes, comments as commentsmod, complexity as complexitymod,
               defaults, gitops, history,
               instructions,
               leader as leadermod, llmtasks, localllm, localprovider, overrides as overridesmod,
               paths as pathsmod, procedure as procmod, render, replay_variants, repoconfig, results, reviewreuse, roles,
               runner as runnermod, schema, session, streamjson)
from .policy import disclosure, judgment
from . import features
from . import worknotes                                  # 1.2.0 R5: the notes a replayed session leaves
from . import knowingest                                 # 1.3.0 K1-10: the knowledge variant's store as of then
from . import health as healthmod, healthscan               # 1.4.0 H1-12: the health variant's facts as of then

COST_FACTOR = 1.2
DEFAULT_MAX_TOTAL_USD = 40.0
DEFAULT_LIMIT = 30
DEFAULT_PER_STEP = 6
PREFERRED_SINCE = (1, 1, 6)
"""Records of this plugin version and later are picked first (plan §4.3 표본: "1.1.6 이후 기록 우선")."""
REPLAY_DIR = "replay"
TMP_DIR = ("tmp", "replay")

KIND_JUDGE, KIND_WRITER, KIND_LEADER = "judge", "writer", "leader"
KINDS = (KIND_JUDGE, KIND_WRITER, KIND_LEADER)
TAG_BLOCK, TAG_RERUN, TAG_ESCALATE = "block", "rerun", "escalate"

SKIP_UNREACHABLE = "unreachable"
SKIP_NO_CHECKOUT = "no-checkout"
SKIP_SCHEMA_UNKNOWN = "schema-unknown"
SKIP_INCOMPLETE = "incomplete-record"
RESUMABLE_PREFIX = "not-started:"
NOT_STARTED_CAP = RESUMABLE_PREFIX + " max-total-usd"
STATUS_QUOTA = "quota"
"""A session that ended on the account's usage limit (the engine's reading: session.quota_reset_at → results
_session_end infra quota). Not a result: compare does not count it; --resume runs it again."""
NOT_STARTED_QUOTA = RESUMABLE_PREFIX + " quota"
NOT_STARTED_PENDING = RESUMABLE_PREFIX + " pending"
"""1.2.0 RR1: run.json's row of a session the run has not reached yet. A run writes run.json when it starts (every
row pending) and again before and after each session, so a run that dies (kill) leaves its state on disk."""
STATUS_RUNNING = "running"
"""1.2.0 RR1: run.json's row of the session running now. Left by a run that died: --resume runs it again (its folder
set aside as an attempt) unless its replay.json says it ended (written before run.json was) — then that is its row."""
STATUS_INTERRUPTED = "interrupted"
"""1.2.0 RR1: the session a SIGTERM / SIGINT / SIGHUP stopped — session.run_session's `finally` killed its claude
group, the worktree was removed, run.json written; the run stops there (`stopped.reason` interrupted, exit 128 +
the signal). Resumable."""
INTERRUPT_SIGNALS = (signal.SIGTERM, signal.SIGINT, signal.SIGHUP)
RUN_LOCK = "run.lock"
"""1.2.0 RR1: flock of the run's process (released by the kernel when it dies) — a second process of the same run
(a --resume while it still runs) is refused."""

DIFFERENCES = (
    ("environment", "the replay process's environment, scrubbed by render_env as the engine's was; PATH, locale and "
                    "every variable the engine keeps come from the coordinator's shell, not the engine run's"),
    ("account", "the CLI config dir (account) of the replay — recorded canary_key account tag compared"),
    ("cli_version", "today's `claude --version` — compared with the brief's session.cli_version"),
    ("date", "the session runs today: any date or time it reads (no input carries one except the in/ files) is "
             "today's"),
    ("plugin_root", "the gate hook path is this engine's plugin root (judges have no Bash: the hook never runs)"),
    ("settings", "settings.json is rendered again by today's render (template hash may differ from the record's "
                 "canary_key)"),
    ("worktree", "a detached worktree of start_head: no branch, no untracked files the original worktree had "
                 "(dirty_files of facts.start_tree are listed when there were any)"),
    ("main_checkout", "the main checkout is readable as in the engine, but it is today's — it may hold later "
                      "commits (e.g. the merged docs/specs/<N>)"),
    ("git_config", "the user's git config (HOME) is today's"),
    ("allowed_test_changes", "not given (only the commit-gate hook reads it; judges run no Bash)"),
    ("cwd", "the session's working directory is the replay worktree, not .gld-<repo>-<N> (the CLI names its "
            "working directory to the model)"),
    ("git_status", "detached HEAD instead of the branch gld/<N>: the CLI's start-of-session git snapshot names "
                   "another branch (the commits up to start_head are the same)"),
    ("ignored_files", "ignored files of the original worktree (prepared toolchain: .dart_tool, node_modules, "
                      "build output) are not in the replay worktree"),
    ("model_alias", "a model alias (opus, sonnet) resolves to today's model — compared after the session with the "
                    "recorded facts.session.model"),
    ("user_memory", "anything the CLI loads from the config dir despite --setting-sources \"\" and "
                    "CLAUDE_CODE_DISABLE_AUTO_MEMORY=1 is today's (not checked)"),
)


LEADER_PART = leadermod.LEADER_ROLE
"""The leader brief's own field (leader._session writes brief[<this>] = {situation, schema, allowed_answers, …})."""


def _leader_part(brief):
    part = brief.get(LEADER_PART)
    return part if isinstance(part, dict) else None


class ReplayError(Exception):
    """The replay cannot do what was asked (fail-closed, nothing started)."""


# --- small helpers -----------------------------------------------------------------------------------------------

def _read_json(path):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


def _inside(path, root):
    p, r = os.path.realpath(path), os.path.realpath(root)
    return p == r or p.startswith(r.rstrip(os.sep) + os.sep)


def _sha256(text):
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _version(v):
    m = re.match(r"^(\d+)\.(\d+)\.(\d+)", v or "")
    return tuple(int(x) for x in m.groups()) if m else None


def _num(v):
    return v if isinstance(v, (int, float)) and not isinstance(v, bool) else None


def _git(cwd, *args, environ=None, check=True):
    """One git call with the engine's safe config (hooks off); bytes stdout. ReplayError when check and rc != 0."""
    src = os.environ if environ is None else environ
    env = {k: v for k, v in src.items() if not k.startswith("GIT_") or k in gitops.ENV_KEEP}
    env["GIT_TERMINAL_PROMPT"] = "0"
    try:
        p = subprocess.run(["git", *gitops.SAFE_CONFIG, *args], cwd=cwd, env=env, stdin=subprocess.DEVNULL,
                           stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=gitops.TIMEOUT_S)
    except (OSError, subprocess.TimeoutExpired) as e:
        raise ReplayError(f"git {' '.join(args)}: {e}") from None
    if check and p.returncode != 0:
        raise ReplayError(f"git {' '.join(args)}: rc={p.returncode}: {p.stderr.decode('utf-8', 'replace')[:300]}")
    return p


def _blob_text(checkout, sha, environ=None):
    p = _git(checkout, "cat-file", "blob", sha, environ=environ, check=False)
    if p.returncode != 0:
        return None
    return p.stdout.decode("utf-8")


def _reachable(checkout, sha, environ=None):
    if not isinstance(sha, str) or not re.match(r"\A[0-9a-f]{40}([0-9a-f]{24})?\Z", sha):
        return False
    return _git(checkout, "cat-file", "-e", sha + "^{commit}", environ=environ, check=False).returncode == 0


# --- scan and sample (plan) ------------------------------------------------------------------------------------

def _session_folders(issue_dir):
    """(relative folder, absolute folder) of every recorded session folder of one Issue: runs/<step>/<n>, leader/<k>."""
    out = []
    runs = os.path.join(issue_dir, "runs")
    for step in sorted(os.listdir(runs)) if os.path.isdir(runs) else []:
        sd = os.path.join(runs, step)
        for n in sorted((x for x in os.listdir(sd) if x.isdigit()), key=int) if os.path.isdir(sd) else []:
            out.append((f"runs/{step}/{n}", os.path.join(sd, n)))
    ld = os.path.join(issue_dir, pathsmod.LEADER_DIR)
    for k in sorted((x for x in os.listdir(ld) if x.isdigit()), key=int) if os.path.isdir(ld) else []:
        out.append((f"{pathsmod.LEADER_DIR}/{k}", os.path.join(ld, k)))
    return out


def _original(result):
    """{status, verdict, answer, step} of a recorded result (None values when absent)."""
    r = result if isinstance(result, dict) else {}
    return {"status": r.get("status"), "verdict": r.get("verdict"), "answer": r.get("answer"), "step": r.get("step")}


def _tags(kind, orig, decided=None):
    """block · rerun · escalate of an original. `decided`: a judge's effective decision (the engine's block of a
    required check that fails counts, whatever `verdict` says)."""
    tags = []
    if orig["verdict"] == codes.Verdict.BLOCK.value or orig["status"] == codes.ResultStatus.BLOCKED.value \
            or decided in (codes.Verdict.BLOCK.value, codes.ResultStatus.BLOCKED.value):
        tags.append(TAG_BLOCK)
    if orig["answer"] == codes.LeaderAnswer.RERUN.value:
        tags.append(TAG_RERUN)
    if orig["answer"] == codes.LeaderAnswer.ESCALATE.value:
        tags.append(TAG_ESCALATE)
    return tags


def _after_pass(folder, rel):
    """1.2.0 L9: the attempt m = n-1 of a review role session runs/<step>/<n> when m's result has verdict pass and its
    facts outcome is done — the latest attempt reviewreuse.decide looks at (`after_pass`), else None."""
    parts = rel.split("/")
    if len(parts) != 3 or parts[0] != "runs" or not parts[2].isdigit() or int(parts[2]) < 2:
        return None
    m = int(parts[2]) - 1
    prev = os.path.join(os.path.dirname(folder), str(m))
    res, fx = _read_json(os.path.join(prev, "result.json")), _read_json(os.path.join(prev, "facts.json"))
    if (isinstance(res, dict) and res.get("verdict") == codes.Verdict.PASS.value and isinstance(fx, dict)
            and (fx.get("outcome") or {}).get("status") == codes.StepStatus.DONE.value):
        return m
    return None


def candidate(repo, issue, rel, folder, state=None):
    """One recorded session as a plan item, or None when the folder is no replayable session (a run, a developer
    session, a brief that cannot be read). Developer sessions return {"excluded": "developer"}."""
    brief = _read_json(os.path.join(folder, "brief.json"))
    if not isinstance(brief, dict) or not isinstance(brief.get("session"), dict) or not brief.get("instruction"):
        return None
    if brief.get("role_class") == codes.RoleClass.WORK.value:
        return {"excluded": "developer", "created_at": brief.get("created_at")}
    lead = _leader_part(brief)
    if lead is not None:
        kind = KIND_LEADER
    elif brief.get("result_kind") == codes.ResultKind.REVIEW.value:
        kind = KIND_JUDGE
    else:
        kind = KIND_WRITER
    result = _read_json(os.path.join(folder, "result.json"))
    fx = _read_json(os.path.join(folder, "facts.json")) or {}
    fs = fx.get("session") if isinstance(fx.get("session"), dict) else {}
    orig = _original(result)
    decided = recorded_effective(kind, fx) or (effective(kind, result, brief, fx) if isinstance(result, dict) else None)
    situation = lead.get("situation") if lead else None
    step = brief.get("step")
    after = _after_pass(folder, rel) if kind == KIND_JUDGE else None
    group = f"{pathsmod.LEADER_DIR}:{situation}" if rel.startswith(pathsmod.LEADER_DIR + "/") else step
    return {
        "id": f"{repo}#{issue}/{rel}", "repo": repo, "issue": issue, "folder": rel, "dir": folder,
        "kind": kind, "step": step, "group": group, "situation": situation, "role": brief.get("role"),
        "attempt": brief.get("attempt"), "created_at": brief.get("created_at"),
        "plugin_version": (state or {}).get("plugin_version"),
        "model": (brief.get("session") or {}).get("model"), "effort": (brief.get("session") or {}).get("effort"),
        "original": orig, "has_result": isinstance(result, dict), "tags": _tags(kind, orig, decided),
        "cost_usd": _num(fs.get("cost_usd")), "num_turns": _num(fs.get("num_turns")),
        "max_budget_usd": _num((brief.get("session") or {}).get("max_budget_usd")),
        "m3": isinstance(brief.get("result_schema"), dict),
        "main_checkout": (((state or {}).get("git") or {}).get("main_checkout")),
        **({"after_pass": after} if after else {}),
    }


def scan(records, repos=None, issues=None, steps=None, kinds=None, since=None, after_pass=False, max_prompt=None):
    """(candidates, counts) of every replayable session under `records` (read only). 1.2.0 L9 `after_pass`: only the
    review sessions whose step's previous attempt passed (candidate `after_pass`). 1.5.8 R3 `max_prompt`: only the
    sessions whose original's largest prompt of one turn (its stream.jsonl, localprovider.prompt_tokens_max) is known
    and at most that many tokens — the candidate gets `prompt_tokens`; counts `over_prompt` the ones left out."""
    out, counts = [], {"sessions": 0, "excluded_developer": 0, "no_result": 0}
    if max_prompt is not None:
        counts["over_prompt"] = 0
    if not os.path.isdir(records):
        raise ReplayError(f"no records folder: {records}")
    for owner in sorted(os.listdir(records)):
        od = os.path.join(records, owner)
        if not os.path.isdir(od) or owner.startswith("."):
            continue
        for name in sorted(os.listdir(od)):
            repo = f"{owner}/{name}"
            rd = os.path.join(od, name)
            if not os.path.isdir(rd) or (repos and repo not in repos):
                continue
            for issue_name in sorted((x for x in os.listdir(rd) if x.isdigit()), key=int):
                issue = int(issue_name)
                if issues and issue not in issues:
                    continue
                idir = os.path.join(rd, issue_name)
                state = _read_json(os.path.join(idir, "state.json")) or {}
                for rel, folder in _session_folders(idir):
                    c = candidate(repo, issue, rel, folder, state)
                    if c is None:
                        continue
                    if since and (c.get("created_at") or "")[:10] < since:
                        continue
                    if c.get("excluded"):
                        counts["excluded_developer"] += 1
                        continue
                    if steps and c["step"] not in steps and c["group"] not in steps:
                        continue
                    if kinds and c["kind"] not in kinds:
                        continue
                    if after_pass and not c.get("after_pass"):
                        continue
                    if max_prompt is not None:                       # 1.5.8 R3: what the window would hold
                        c["prompt_tokens"] = _source_prompt_max(folder)
                        if c["prompt_tokens"] is None or c["prompt_tokens"] > max_prompt:
                            counts["over_prompt"] += 1
                            continue
                    counts["sessions"] += 1
                    if not c["has_result"]:
                        counts["no_result"] += 1
                    out.append(c)
    return out, counts


def _rank(c):
    v = _version(c.get("plugin_version"))
    return (0 if v is not None and v >= PREFERRED_SINCE else 1, _desc(c.get("created_at") or ""))


def _desc(s):
    return tuple(-ord(ch) for ch in s)


def select(cands, limit=DEFAULT_LIMIT, per_step=DEFAULT_PER_STEP, all_tagged=False, per_repo=None):
    """The stratified sample (§4.3 표본) → (items, tagged sessions in it).

    Per group (the step, or leader:<situation> for leader/<k>) at most `per_step`, picked in `_rank` order (1.1.6+
    first, newest first): one session of every tag the group has (original block / rerun / escalate) first, more
    tagged ones up to half the group's share, then untagged ones, the share filled from either side when the other
    runs out. Groups are then taken in rounds (first pick of every group, then the second …) until `limit`, so
    every group's tagged sessions come before any group's later picks. `all_tagged`: every tagged session too,
    past `limit`. Sessions without a recorded result are never picked. 1.5.8 R3 `per_repo`: a group's pool is at most
    that many sessions of each repository (the first in `_rank` order) — a sample of several repositories."""
    groups, seen_repo = {}, {}
    for c in sorted((c for c in cands if c["has_result"]), key=_rank):
        if per_repo is not None:
            k = (c["group"], c["repo"])
            if seen_repo.get(k, 0) >= per_repo:
                continue
            seen_repo[k] = seen_repo.get(k, 0) + 1
        groups.setdefault(c["group"], []).append(c)
    picks = {}
    for g, cs in sorted(groups.items()):
        tagged = [c for c in cs if c["tags"]]
        plain = [c for c in cs if not c["tags"]]
        first, seen = [], set()
        for c in tagged:
            if not set(c["tags"]) <= seen:
                first.append(c)
                seen |= set(c["tags"])
        tagged = first + [c for c in tagged if c not in first]
        n_t = min(len(tagged), max(len(first), (per_step + 1) // 2), per_step)
        take_p = plain[:per_step - n_t]
        take_t = tagged[:per_step - len(take_p)]
        picks[g] = take_t + take_p
    picked, i = [], 0
    while len(picked) < limit and any(i < len(v) for v in picks.values()):
        for v in picks.values():
            if i < len(v) and len(picked) < limit:
                picked.append(v[i])
        i += 1
    if all_tagged:
        ids = {c["id"] for c in picked}
        picked += [c for cs in groups.values() for c in cs if c["tags"] and c["id"] not in ids]
    return picked, sum(1 for c in picked if c["tags"])


def expected_cost(items):
    known = [c["cost_usd"] for c in items if c.get("cost_usd") is not None]
    return round(sum(known) * COST_FACTOR, 4), len(items) - len(known)


# --- rebuild one session (§4.1 ①–⑥) -----------------------------------------------------------------------------

LATER_REQUIRED = {
    KIND_LEADER: {
        # field: (the plugin version that made it required, what an answer without it meant)
        "allow_test_changes": ("1.1.3", None),        # no test-change allowance asked (null — the schema's "none")
    },
}
"""1.2.0 W0 (ops/v120-d1r-report.md, the coordinator's decision of 12-05): the result fields a later engine made
required, by session kind (the role kinds have none yet). A recorded result of an earlier engine that lacks only these
is replayed: the comparison never reads them, and the value is the one its engine assumed."""


def fill_later_required(kind, result, schema_obj):
    """{field: value} that make `result` fit `schema_obj` — every missing field is a LATER_REQUIRED one of `kind`,
    and nothing else fails — or None. {} when it fits as it is."""
    if not isinstance(result, dict):
        return None
    if not list(schema.errors(result, schema_obj)):
        return {}
    table = LATER_REQUIRED.get(kind) or {}
    fill = {f: v for f, (_, v) in table.items() if f in (schema_obj.get("required") or ()) and f not in result}
    if not fill or list(schema.errors(dict(result, **fill), schema_obj)):
        return None
    return fill


class Rebuilt:
    """What a replayed session gets. `skip` is a reason or None; `differences` lists what is not the recorded input."""

    def __init__(self):
        self.skip = None
        self.skip_detail = None
        self.differences = []
        self.instruction = None
        self.substitutions = 0
        self.system_prompt = None
        self.schema = None
        self.schema_text = None
        self.schema_source = None
        self.config = None
        self.budget = None
        self.budget_stage = None
        self.budget_key = None
        self.brief = None
        self.plan_role_steps = None
        self.filled = {}

    def stop(self, reason, detail):
        self.skip, self.skip_detail = reason, detail
        return self

    def to_json(self):
        return {"skip": self.skip, "skip_detail": self.skip_detail, "differences": list(self.differences),
                "substitutions": self.substitutions, "schema_source": self.schema_source, "filled": dict(self.filled),
                "budget": self.budget, "budget_stage": self.budget_stage, "budget_key": self.budget_key}


def _system_prompt(brief, checkout, rb, environ, switches=None):
    """③ — the plugin default role body (no repository copy) in the edition the record names (1.2.0 W0: a path under
    data/roles/v2/ — role-text-v2 was on), or with `switches` (the variant's edition: no comparison with the record)."""
    parts = {"CLAUDE.md": None, ".claude/CLAUDE.md": None}
    body = None
    for src in brief.get("system_prompt_sources") or []:
        if not isinstance(src, dict) or not src.get("blob"):
            continue
        text = _blob_text(checkout, src["blob"], environ)
        if text is None:
            rb.stop(SKIP_INCOMPLETE, f"system prompt blob {src.get('path')} {src['blob'][:12]} is not in the checkout")
            return None
        if src.get("path") in parts:
            parts[src["path"]] = text
        elif text.startswith(roles.HEAD):              # 1.2.0 R3: a repository profile with the text after its head
            body = roles.split(text, str(src.get("path")))[1]
        else:
            body = text
    record = brief.get("system_prompt") if isinstance(brief.get("system_prompt"), dict) else None
    role = brief.get("role")
    if body is None and role in instructions.PLUGIN_ROLES:
        plug = (record or {}).get("plugin_role_file")
        if switches is not None:
            body = instructions.default_role_file(role, switches)
            rb.differences.append(f"system prompt: the plugin default role file as {', '.join(switches)} reads it "
                                  f"({instructions.plugin_role_file(role, switches)}, the variant)")
            return instructions.system_prompt(parts["CLAUDE.md"], parts[".claude/CLAUDE.md"], body)
        v2 = isinstance(plug, dict) and f"/{instructions.V2_DIR}/" in str(plug.get("path"))
        body = instructions.default_role_file(role, (instructions.ROLE_TEXT_V2,) if v2 else ())
        if record is None:
            rb.differences.append("system prompt: the plugin default role file was not recorded (before M3) — "
                                  "today's file used")
        elif not isinstance(plug, dict) or plug.get("sha256") != _sha256(body):
            rb.differences.append("system prompt: the plugin default role file changed since the record")
    text = instructions.system_prompt(parts["CLAUDE.md"], parts[".claude/CLAUDE.md"], body)
    if record and record.get("sha256") and record["sha256"] != _sha256(text):
        rb.differences.append("system prompt: sha256 differs from the record")
    return text


def _catalog_from_instruction(text):
    """The requestable catalog ids the stage-3 frame listed (instructions.catalog_lines), None without the frame."""
    head = "## Stage-3 result rules"
    if head not in text:
        return None
    ids = []
    for line in text.split(head, 1)[1].splitlines():
        m = re.match(r"^   - `([a-z][a-z0-9-]*)` \(", line)
        if m:
            ids.append(m.group(1))
    return ids


def _outside_from_instruction(text):
    head = "### Checks a person runs outside the engine"
    if head not in text:
        return []
    names = []
    for line in text.split(head, 1)[1].splitlines()[1:]:
        if line.startswith("#"):
            break
        m = re.match(r"^- `([^`]+)` — ", line)
        if m:
            names.append(m.group(1))
    return names


def recompute_role_schema(brief):
    """The --json-schema value of an earlier role brief (no result_schema), or None when it cannot be known."""
    kind = brief.get("result_kind")
    if kind not in codes.ResultKind.values():
        return None
    if not isinstance((brief.get("session") or {}).get("escalation"), dict):     # stages 1–2: the plain schema
        return results.result_schema(kind, 2)
    cat = _catalog_from_instruction(brief.get("instruction") or "")
    if cat is None:
        return None
    exc = kind == codes.ResultKind.WORK.value and instructions.EXCEPTIONS_HEADING in brief["instruction"]   # 1.2.0 D2
    notes = instructions.NOTES_HEADING in brief["instruction"]                                         # 1.2.0 R5
    return results.result_schema(kind, codes.STAGE4, cat, _outside_from_instruction(brief["instruction"]),
                                 **({"exceptions": True} if exc else {}), **({"notes": True} if notes else {}))


def recompute_leader_schema(leader_input, plan_role_steps=None):
    """The answer schema of an earlier leader brief from its in/leader-input.json, or None when the input does not
    say enough (a stage-3 plan-gate needs the request's plan_role_steps, which no record keeps — 1.2.0 D1: give them,
    plan_role_steps_of)."""
    inp = leader_input if isinstance(leader_input, dict) else {}
    sit, stage, al = inp.get("situation"), inp.get("stage") or 2, inp.get("allowed")
    if not isinstance(sit, str) or not isinstance(al, dict):
        return None
    try:
        allowed = leadermod.Allowed(al["answers"], al["rerun_steps"], al["human_answers"], al["human_rerun_steps"],
                                    [(n["reason"], n["removed"]) for n in al.get("narrowed") or []],
                                    al.get("models"), al.get("efforts"))
        req = types.SimpleNamespace(situation=sit, stage=stage, state=None, origin_template=None,
                                    plan_role_steps=plan_role_steps)
        ids = leadermod._answer_ids(req, inp)
        return leadermod.render_answer_schema(sit, allowed, ids, stage=stage)
    except (KeyError, TypeError, ValueError, AttributeError, leadermod.LeaderError, schema.SchemaError):
        return None


TEMPLATE_STEPS_DIFFERENCE = ("schema: plan_role_steps from the templates at the recorded base (the plugin default "
                             "of today for a template the repository has no copy of)")


def plan_role_steps_of(leader_input, brief, checkout, environ=None):
    """1.2.0 D1: the plan_role_steps of a recorded stage-3+ plan-gate call — the role steps of its offered templates
    as driver._plan_gate_facts gave them: each template the repository held at the recorded base
    (.claude/guild/procedures/<name>.yaml|json, procedure.parse_template), else today's plugin default. None for
    another call, or when a template cannot be read (the schema stays unknown)."""
    inp = leader_input if isinstance(leader_input, dict) else {}
    pg, stage, base = inp.get("plan_gate"), inp.get("stage"), (brief or {}).get("base_sha")
    if not isinstance(pg, dict) or not isinstance(stage, int) or stage < 3 or not checkout or not isinstance(base, str):
        return None
    out = []
    try:
        for t in pg.get("templates") or ():
            raw = None
            for ext in (".yaml", ".json"):
                p = _git(checkout, "cat-file", "blob", f"{base}:{repoconfig.TEMPLATES_DIR}/{t['name']}{ext}",
                         environ=environ, check=False)
                if p.returncode == 0:
                    raw = procmod.parse_template(p.stdout.decode("utf-8"), stage=stage)
                    break
            if raw is None:
                raw = instructions.load_default_template(t["name"], stage=stage)
            out += [s["id"] for s in raw["steps"] if "role" in s]
    except (KeyError, TypeError, ValueError, ReplayError, procmod.ProcedureError):
        return None
    return list(dict.fromkeys(out))


def _schema(brief, folder, rb, checkout=None, environ=None):
    """⑤: the --json-schema of the session (object) — recorded file, else computed again (1.2.0 D1: a stage-3+
    plan gate with plan_role_steps_of, kept in rb.plan_role_steps)."""
    rec = brief.get("result_schema") if isinstance(brief.get("result_schema"), dict) else None
    is_leader = _leader_part(brief) is not None
    again = None
    if is_leader:
        li = _read_json(os.path.join(folder, "in", "leader-input.json"))
        rb.plan_role_steps = plan_role_steps_of(li, brief, checkout, environ)
        again = recompute_leader_schema(li, rb.plan_role_steps)
    else:
        again = recompute_role_schema(brief)
    again_text = render.json_schema_text(again) if again is not None else None
    if rec is not None:
        try:
            with open(os.path.join(folder, rec.get("file") or "result-schema.json"), encoding="utf-8") as f:
                text = f.read()
        except OSError:
            text = None
        if text is not None and _sha256(text) == rec.get("sha256"):
            rb.schema_source = "recorded"
            if again_text is not None and again_text != text:
                rb.differences.append("schema: today's recomputation differs from the recorded schema (recorded used)")
            return json.loads(text), text
        rb.differences.append("schema: the recorded result-schema.json is missing or its sha256 differs")
    if again is None:
        rb.stop(SKIP_SCHEMA_UNKNOWN, "the result schema of this record cannot be computed again")
        return None, None
    result = _read_json(os.path.join(folder, "result.json"))
    obj = schema.load_schema(again) if isinstance(again, str) else again
    if isinstance(result, dict):
        fill = fill_later_required(KIND_LEADER if is_leader else None, result, obj)
        if fill is None:
            rb.stop(SKIP_SCHEMA_UNKNOWN, "the original result does not fit the recomputed schema")
            return None, None
        if fill:                                                        # 1.2.0 W0
            rb.filled = fill
            rb.differences.append("schema: the original result lacks " + ", ".join(
                f"{k} (required from {LATER_REQUIRED[KIND_LEADER][k][0]})" for k in fill)
                + " — filled with the value of before: " + json.dumps(fill, sort_keys=True))
    rb.schema_source = "recomputed"
    if rb.plan_role_steps is not None:
        rb.differences.append(TEMPLATE_STEPS_DIFFERENCE)
    return (json.loads(again_text), again_text)


def _budget(brief, rb):
    role = brief.get("role")
    rec = _num((brief.get("session") or {}).get("max_budget_usd"))
    for stage in (codes.STAGE4, 2):
        for key in (None, defaults.FORMAT_REPAIR_BUDGET_KEY):
            try:
                v = session.session_budget(role, key, stage)
            except session.SessionError:
                continue
            if rec is not None and float(v) == float(rec):
                rb.budget, rb.budget_stage, rb.budget_key = v, stage, key
                return
    try:
        now = session.session_budget(role, None, codes.STAGE4)
    except session.SessionError as e:
        rb.stop(SKIP_INCOMPLETE, str(e))
        return
    rb.budget, rb.budget_stage, rb.budget_key = now, codes.STAGE4, None
    rb.differences.append(f"max_budget_usd: recorded {rec}, today's table {now}")


def _config(brief, checkout, rb, environ):
    base = brief.get("base_sha")
    p = _git(checkout, "cat-file", "blob", f"{base}:{repoconfig.CONFIG_PATH}", environ=environ, check=False)
    if p.returncode != 0:
        rb.stop(SKIP_INCOMPLETE, f"{repoconfig.CONFIG_PATH} at the base {str(base)[:12]} cannot be read")
        return None
    try:
        return repoconfig.RepoConfig.from_text(p.stdout.decode("utf-8")).raw
    except (repoconfig.ConfigError, UnicodeDecodeError) as e:
        rb.stop(SKIP_INCOMPLETE, f"repository settings at the base: {e}")
        return None


def rebuild(item, checkout, new_in_dir=None, environ=None, records=None):
    """① ③ ④ ⑤ and the session parameters of one plan item (read only; no worktree). `new_in_dir`: the replay's
    in/ (None: count the replacements only)."""
    rb = Rebuilt()
    folder = item["dir"]
    brief = _read_json(os.path.join(folder, "brief.json"))
    if not isinstance(brief, dict):
        return rb.stop(SKIP_INCOMPLETE, "brief.json cannot be read")
    if not checkout or not os.path.isdir(checkout):
        return rb.stop(SKIP_NO_CHECKOUT, f"main checkout {checkout!r} is not there")
    if not _reachable(checkout, brief.get("start_head"), environ):
        return rb.stop(SKIP_UNREACHABLE, f"start_head {str(brief.get('start_head'))[:12]} is not in {checkout}")
    in_dir = brief.get("in_dir")
    if not isinstance(in_dir, str) or not in_dir:
        return rb.stop(SKIP_INCOMPLETE, "brief.in_dir is missing")
    text = brief["instruction"]
    rb.substitutions = text.count(in_dir)
    rb.instruction = text.replace(in_dir, new_in_dir) if new_in_dir else text
    tail = "/" + item["folder"] + "/in"
    issue_dir = in_dir[:-len(tail)] if in_dir.endswith(tail) else os.path.dirname(in_dir)
    if new_in_dir:
        left = rb.instruction.count(issue_dir + "/")
        if records:
            left = max(left, rb.instruction.count(os.path.realpath(records) + "/"))
        if left:
            rb.differences.append(f"instruction: {left} other path(s) of the records left as recorded")
    rb.system_prompt = _system_prompt(brief, checkout, rb, environ)
    if rb.skip:
        return rb
    rb.schema, rb.schema_text = _schema(brief, folder, rb, checkout, environ)
    if rb.skip:
        return rb
    _budget(brief, rb)
    if rb.skip:
        return rb
    rb.config = _config(brief, checkout, rb, environ)
    if rb.skip:
        return rb
    prep = [e["copy"] for e in repoconfig.RepoConfig(rb.config).worktree_prepare()]
    if prep:                                     # 1.2.0 DC4: never a silent 0 copies
        rb.differences.append(PREPARE_DIFFERENCE + ", ".join(prep[:10]) + (f" (+{len(prep) - 10})" if len(prep) > 10
                                                                          else ""))
    fx = _read_json(os.path.join(folder, "facts.json")) or {}
    dirty = ((fx.get("start_tree") or {}).get("dirty_files") or []) if isinstance(fx, dict) else []
    if dirty:
        rb.differences.append(f"worktree: the original had {len(dirty)} uncommitted file(s) at the start: "
                              + ", ".join(map(str, dirty[:5])))
    rb.brief = brief
    return rb


REBUILT_DIFFERENCE = ("instruction: written again by this engine from the record's inputs (the brief's fields, the "
                      "base's settings, the recorded engine stage; a leader's call part as recorded) — the control "
                      "`rebuilt` and the variant alike; the recorded text is the original's only")
PREPARE_DIFFERENCE = ("worktree_prepare: the base's settings copy generated files into an Issue worktree, the replay "
                      "worktree gets none of them (no repository command runs in a replayed session; a judge that "
                      "reads one finds it missing): ")
"""1.2.0 DC4 (v120-ev2 D1, of a kind): the replay worktree's 0 copies are written as a difference, never silent."""
SKIP_REBUILD = "rebuild"
INSTRUCTION_RECORDED, INSTRUCTION_REBUILT = "recorded", "rebuilt"
"""1.2.0 RV1: run.json `instruction` — the sessions got the recorded instruction (in_dir replaced) or the one this
engine writes again from the record's inputs (replay_variants.REBUILT). A run made before RV1 has no field: recorded."""


def recorded_stage(item, brief):
    """1.2.0 RV1: the engine stage a recorded session ran at — a leader's own leader-input.json `stage` (2 without
    one, as recompute_leader_schema reads it); a role session without session.escalation: 2; else the one stage every
    leader-input.json of the Issue names. None: the Issue's leader inputs name none or several."""
    if _leader_part(brief) is not None:
        li = _read_json(os.path.join(item["dir"], "in", leadermod._INPUT_FILE))
        st = li.get("stage") if isinstance(li, dict) else None
        return st if isinstance(st, int) else 2
    if not isinstance((brief.get("session") or {}).get("escalation"), dict):
        return 2
    stages = set()
    for _rel, folder in _session_folders(_issue_dir(item)):
        li = _read_json(os.path.join(folder, "in", leadermod._INPUT_FILE))
        if isinstance(li, dict) and isinstance(li.get("stage"), int):
            stages.add(li["stage"])
    return stages.pop() if len(stages) == 1 else None


def recorded_contract(brief, checkout, environ=None):
    """1.4.0 P10: [(entry id, text)] of the repository contract overrides' task appends a recorded session got — read
    from the manifest at the commit its brief names (`overrides`: commit, ids, the texts' sha256), in the file's order
    as the driver puts them (driver._contract_task). [] for a session the brief names no appended text of (none, or a
    record of before P5). ReplayError when the commit's file or a text is not there or not the recorded one."""
    ov = brief.get("overrides")
    want = (ov or {}).get("texts") if isinstance(ov, dict) else None
    if not want:
        return []
    given = ov.get(replay_variants.REPLAY_TEXTS)
    if isinstance(given, dict):                         # the `override` variant's file, read by the Runner
        return [(i, t) for i, t in given.items()]
    commit = ov.get("commit")

    def read(rel):
        p = _git(checkout, "cat-file", "blob", f"{commit}:{rel}", environ=environ, check=False)
        try:
            return p.stdout.decode("utf-8") if p.returncode == 0 else None
        except UnicodeDecodeError:
            return None
    manifest = overridesmod.parse(read) if isinstance(commit, str) and commit else None
    if manifest is None:
        raise ReplayError(f"{overridesmod.MANIFEST_PATH} at {str(commit)[:12]} (the session's contract overrides) "
                          "cannot be read")
    out = []
    for e in manifest["entries"]:
        if e["id"] in want:
            text = manifest["texts"].get(e["id"])
            if text is None or _sha256(text) != want[e["id"]]:
                raise ReplayError(f"contract override {e['id']}: its text at {str(commit)[:12]} is not the recorded one")
            out.append((e["id"], text))
    if len(out) != len(want):
        raise ReplayError(f"contract overrides {', '.join(sorted(set(want) - {i for i, _ in out}))} are not in "
                          f"{overridesmod.MANIFEST_PATH} at {str(commit)[:12]}")
    return out


def read_override_file(path):
    """1.4.0 P10: `replay run --override FILE` — a contract overrides file (schemas/contract-override) on this machine,
    its texts beside it as in the repository (FILE's folder = .claude/guild/contracts/), checked as the engine's start
    checks it (overrides.evaluate) against today's plugin: {"path", "sha256", "entries" (the applied ones), "texts",
    "files": {repository path: text} — the manifest and every text it names, as a commit would hold them}.
    ReplayError for a missing or invalid file."""
    path = os.path.realpath(path)
    root = os.path.dirname(path)

    def read(rel):
        if rel == overridesmod.MANIFEST_PATH:
            full = path
        elif rel.startswith(overridesmod.CONTRACTS_DIR + "/") and _safe_rel(rel[len(overridesmod.CONTRACTS_DIR) + 1:]):
            full = os.path.join(root, rel[len(overridesmod.CONTRACTS_DIR) + 1:])
        else:
            return None
        try:
            with open(full, encoding="utf-8") as fh:
                return fh.read()
        except (OSError, UnicodeDecodeError):
            return None
    manifest = overridesmod.parse(read)
    if manifest is None:
        raise ReplayError(f"--override {path}: no such file")
    report = overridesmod.evaluate(manifest)
    if report["invalid"]:
        raise ReplayError(f"--override {path}: " + "; ".join(overridesmod.problems_of(report))[:1000])
    files = {overridesmod.MANIFEST_PATH: read(overridesmod.MANIFEST_PATH)}
    for e in manifest["entries"]:
        if "text" in e:
            files[f"{overridesmod.CONTRACTS_DIR}/{e['text']}"] = manifest["texts"][e["id"]]
    return {"path": path, "sha256": manifest["sha256"], "entries": overridesmod.applied_entries(manifest, report),
            "texts": manifest["texts"], "files": files}


# --- 1.5.0 M1-D2: a repository's file for that repository's cases / sessions only -------------------------------------

_ORIGIN = re.compile(r"\A(?:[a-z][a-z0-9+.-]*://[^/\s]+/|[^/:\s]+:)([\w.-]+)/([\w.-]+?)(?:\.git)?/*\Z")
"""A remote URL's `owner/name`: `https://host/O/N(.git)`, `ssh://git@host/O/N`, `git@host:O/N.git` (an ssh alias too)
— not a local path (`/x/app.git`, `file://…`), not a path of more than two parts."""


def origin_repo(path, environ=None):
    """`owner/name` of the origin remote of the git checkout `path` (a folder, or a file's folder) is in, or None (no
    checkout, no origin, a local origin, a URL without `owner/name` — _ORIGIN). Read only."""
    d = path if os.path.isdir(path) else os.path.dirname(path)
    if not os.path.isdir(d):
        return None
    try:
        p = _git(d, "config", "--get", "remote.origin.url", environ=environ, check=False)
    except ReplayError:
        return None
    m = _ORIGIN.search(p.stdout.decode("utf-8", "replace").strip()) if p.returncode == 0 else None
    return f"{m.group(1)}/{m.group(2)}" if m else None


def _repo_values(values):
    """The values of a repeatable option (argparse append: a list; one string as before 1.5.0 M1-D2)."""
    return [values] if isinstance(values, str) else list(values or ())


def _split_repo_value(v):
    """(O/N or None, PATH) of `[O/N=]PATH` — a PATH alone when what comes before `=` is no `owner/name`."""
    named, sep, path = v.partition("=")
    if sep and path and re.match(r"\A[\w.-]+/[\w.-]+\Z", named) and not named.startswith("."):
        return named, path
    return None, v


def per_repo(flag, values, repos, load, environ=None):
    """1.5.0 M1-D2: {repository: load(path)} of a repeatable `[O/N=]PATH` option whose file is a repository's (the facts
    folder of evalset run --seed-knowledge-from, the contracts file of evalset run / replay run --override) — a run's
    cases (sessions) may be of several repositories `repos`, and one repository's file over another's base measures
    nothing, silently. A PATH's repository is its O/N, else the origin of the checkout it is in (origin_repo), else —
    the run all of one repository — that one. Refused (ReplayError): an O/N the PATH's origin contradicts, a PATH of no
    repository of the run, a repository twice, a PATH whose repository cannot be told while the run is of several, and
    — any given — a repository of the run with none (give one for each, or run the repositories apart)."""
    out, by = {}, {r.lower(): r for r in repos}
    for v in _repo_values(values):
        named, path = _split_repo_value(v)
        full = os.path.realpath(os.path.expanduser(path))
        origin = origin_repo(full, environ)
        if named and origin and origin.lower() != named.lower():
            raise ReplayError(f"{flag} {v}: {path} is in a checkout of {origin}, not of {named}")
        repo = named or origin
        if repo is None:
            if len(repos) != 1:
                raise ReplayError(f"{flag} {v}: which repository's? {path} is in no checkout with an origin and the "
                                  f"run is of {', '.join(sorted(repos))} — give O/N={path}")
            repo = next(iter(repos))
        if repo.lower() not in by:
            raise ReplayError(f"{flag} {v}: of {repo}, and the run is not (it is of {', '.join(sorted(repos))})")
        repo = by[repo.lower()]
        if repo in out:
            raise ReplayError(f"{flag}: two for {repo}")
        out[repo] = load(full)
    missing = sorted(set(repos) - set(out)) if out else []
    if missing:
        raise ReplayError(f"{flag}: none for {', '.join(missing)} — give one O/N=PATH for each repository of the "
                          "run, or run the repositories apart")
    return out


def override_of(ov, brief):
    """1.4.0 P10: what the `override` variant's file does to a recorded session's step — {"checks", "inputs" (after the
    file's step adds, as the driver applies them to a procedure step), "contract": [[id, text]] (its task appends of
    the step), "ids" (every entry that touched the step)}."""
    step = brief.get("step")
    raw = {"steps": [{"id": step, "role": brief.get("role"), "checks": list(brief.get("checks") or ()),
                      "inputs": list(brief.get("inputs") or ())}]}
    got, touched = overridesmod.apply_steps(raw, ov["entries"])
    s = got["steps"][0]
    contract = [[e["id"], ov["texts"][e["id"]]] for e in ov["entries"]
                if e["target"] == f"{overridesmod.TASK}:{step}" and e["id"] in ov["texts"]]
    return {"checks": list(s.get("checks") or ()), "inputs": list(s.get("inputs") or ()), "contract": contract,
            "ids": [i for i, _ in contract] + [i for i in touched.get(step, ()) if i not in dict(contract)]}


def rebuilt_instruction(item, brief, recorded, in_dir, config, checkout=None, environ=None):
    """1.2.0 RV1: the instruction this engine writes, with no switch, for a recorded session's inputs — what the
    control `rebuilt` and every replay_variants.REBUILT variant start from, so control and variant differ by the
    variant alone however the texts changed since the record. A role session: instructions.build_instruction of the
    brief's fields (in_dir = the replay's `in_dir`) at recorded_stage, with the outside checks of `config` (the base's
    settings, read as repoconfig.RepoConfig.outside_checks reads them — an older file need not fit today's schema). A
    leader session: instructions.build_leader_instruction's frame and task for its situation and stage (with the
    disclosure section when its input has `done_gate.disclosure`, the test-change paragraph when `recorded` has it;
    1.4.0: the frame read with the brief's recorded `in_files`, as for a role session — a call that got
    in/knowledge.md keeps the frame's knowledge sentence it had),
    then `recorded`'s call part from "## This call" (in_dir already replaced; leader._instruction writes it from the
    in/ files and the allowed answers, which the replay keeps). 1.4.0 P10: a role session the repository's contract
    overrides appended texts to gets them again (recorded_contract, read from `checkout` — the main checkout). ReplayError
    when it cannot be written."""
    stage = recorded_stage(item, brief)
    if stage is None:
        raise ReplayError("the engine stage of the record is unknown (the Issue's leader inputs name none or several)")
    lead = _leader_part(brief)
    try:
        if lead is None:
            outside = [dict(e) for e in (config or {}).get("outside_checks") or ()] if stage >= 3 else []
            contract = recorded_contract(brief, checkout, environ) if brief.get("overrides") else []
            return instructions.build_instruction({"id": brief.get("step"), "kind": codes.StepKind.ROLE.value},
                                                  dict(brief, in_dir=in_dir), stage=stage,
                                                  **({"outside_checks": outside} if outside else {}),
                                                  **({"contract": contract} if contract else {}))
        call = replay_variants.THIS_CALL
        if (recorded or "").count(call) != 1:
            raise ReplayError("the recorded leader instruction has no single '## This call'")
        li = _read_json(os.path.join(item["dir"], "in", leadermod._INPUT_FILE)) or {}
        disc = isinstance(li.get("done_gate"), dict) and "disclosure" in li["done_gate"]
        tc = disc and instructions.test_change_review_section() in recorded
        head = instructions.build_leader_instruction(lead.get("situation"), {"in_files": brief.get("in_files")},
                                                     stage=stage, disclosure=disc, test_change=tc)
        return head.split(call, 1)[0] + call + recorded.split(call, 1)[1]
    except (ValueError, KeyError, TypeError, AttributeError, OSError) as e:
        raise ReplayError(f"the instruction cannot be written again: {type(e).__name__}: {e}") from None


# --- run -----------------------------------------------------------------------------------------------------------

VARIANT_SCHEMA_DIFFERENCE = ("schema: computed again from the variant's leader-input.json (its allowed answers); "
                             "models / efforts with a restored `plan` are the repository's allow-lists at the base")


def variant_schema(item, in_dir, rb):
    """1.2.0 D1 (replay_variants.NEEDS_SCHEMA): the answer schema of a session whose variant changed `allowed` in
    its leader-input.json — leader.render_answer_schema of the changed input (recompute_leader_schema with
    rb.plan_role_steps), with `allowed.models` / `efforts` set as leader._session_offered offers them when `plan`
    is back (the repository's allow-lists at the base, rb.config). The recorded schema when `allowed` did not
    change; None when it cannot be computed."""
    path = os.path.join(in_dir, leadermod._INPUT_FILE)
    li = _read_json(path)
    orig = _read_json(os.path.join(item["dir"], "in", leadermod._INPUT_FILE))
    if not isinstance(li, dict) or not isinstance(orig, dict):
        return None
    if li.get("allowed") == orig.get("allowed"):
        return rb.schema
    al = li["allowed"]
    pg = li.get("plan_gate") or {}
    if codes.LeaderAnswer.PLAN.value in al.get("answers", ()) and pg.get("current_template") is None \
            and not al.get("models"):
        try:
            cfg = repoconfig.RepoConfig(rb.config)
        except repoconfig.ConfigError:
            return None
        al["models"], al["efforts"] = cfg.allowed_models(), cfg.allowed_efforts()
        _write_json(path, li)
    again = recompute_leader_schema(li, rb.plan_role_steps)
    if again is not None:
        rb.differences.append(VARIANT_SCHEMA_DIFFERENCE)
    return again


def _checkout_of(item, overrides):
    return (overrides or {}).get(item["repo"]) or item.get("main_checkout")


def _run_id(variant):
    return datetime.datetime.now(datetime.timezone.utc).strftime("%Y%m%dT%H%M%SZ") + "-" + replay_variants.slug(variant)


_RUN_ID = re.compile(r"\A[A-Za-z0-9][A-Za-z0-9._-]{0,63}\Z")


def _other_worktrees(checkout, own, environ):
    out = []
    p = _git(checkout, "worktree", "list", "--porcelain", environ=environ, check=False)
    for line in p.stdout.decode("utf-8", "replace").splitlines():
        if line.startswith("worktree "):
            q = os.path.realpath(line[len("worktree "):])
            if q not in own and os.path.isdir(q):
                out.append(q)
    return sorted(out)


def _other_repo_roots(checkout, skip):
    parent = os.path.dirname(checkout)
    out = []
    for n in sorted(os.listdir(parent)):
        p = os.path.realpath(os.path.join(parent, n))
        if p in skip or not os.path.isdir(p) or os.path.islink(os.path.join(parent, n)):
            continue
        if os.path.lexists(os.path.join(p, ".git")):
            out.append(p)
    return out


def _common_dir(checkout, environ):
    return os.path.realpath(_git(checkout, "rev-parse", "--path-format=absolute", "--git-common-dir",
                                 environ=environ).stdout.decode().strip())


def _add_worktree(checkout, common, wt, sha, environ):
    """② `git worktree add --detach <wt> <start_head>` (hooks off, under the shared git lock) → (wt, own git dir)."""
    with gitops.shared_git(common):
        _git(checkout, "worktree", "add", "--detach", "-q", wt, sha, environ=environ)
    wt = os.path.realpath(wt)
    own = os.path.realpath(_git(wt, "rev-parse", "--path-format=absolute", "--git-dir",
                                environ=environ).stdout.decode().strip())
    if os.path.dirname(own) != os.path.join(common, "worktrees"):
        raise ReplayError(f"replay worktree admin dir {own} is not under {common}/worktrees")
    return wt, own


def remove_worktree(checkout, wt, common, environ):
    """Remove a replay worktree (git first, then the folder and a prune if git could not). → True when gone."""
    with gitops.shared_git(common):
        _git(checkout, "worktree", "remove", "--force", "--force", wt, environ=environ, check=False)
        if os.path.lexists(wt):
            shutil.rmtree(wt, ignore_errors=True)
            _git(checkout, "worktree", "prune", environ=environ, check=False)
    return not os.path.lexists(wt)


LEFTOVER_SHOWN = 5


def clear_leftover_worktree(checkout, common, wt, environ):
    """1.2.0 RR1: a replay worktree `wt` already there when its session starts (a run killed mid-session left it) →
    None when it was removed (a registered worktree of `checkout`, detached, with no change: not even an untracked or
    ignored file), else why it stays (the session is then an error naming the path). A registered worktree whose
    folder is gone is pruned (`git worktree add` refuses its path otherwise)."""
    real = os.path.realpath(wt)
    listed = []
    p = _git(checkout, "worktree", "list", "--porcelain", environ=environ, check=False)
    for line in p.stdout.decode("utf-8", "replace").splitlines():
        if line.startswith("worktree "):
            listed.append(os.path.realpath(line[len("worktree "):]))
    if not os.path.lexists(wt):
        if real in listed:
            with gitops.shared_git(common):
                _git(checkout, "worktree", "prune", environ=environ, check=False)
        return None
    if real not in listed or os.path.islink(wt):
        return f"{wt} exists already and is not a worktree of {checkout} — left alone"
    if _git(wt, "symbolic-ref", "-q", "HEAD", environ=environ, check=False).returncode == 0:
        return f"{wt} exists already on a branch (a replay worktree is detached) — left alone"
    st = _git(wt, "status", "--porcelain", "--untracked-files=all", "--ignored", environ=environ, check=False)
    if st.returncode != 0:
        return f"{wt} exists already and `git status` fails there — left alone"
    changed = [line[3:] for line in st.stdout.decode("utf-8", "replace").splitlines() if len(line) > 3]
    if changed:
        shown = ", ".join(changed[:LEFTOVER_SHOWN]) + (" …" if len(changed) > LEFTOVER_SHOWN else "")
        return (f"{wt} exists already with {len(changed)} change(s) ({shown}) — left alone: look at it, remove it "
                "(git worktree remove --force) and --resume")
    return None if remove_worktree(checkout, wt, common, environ) else f"{wt} exists already and could not be removed"


def _listed(checkout, environ):
    """The real paths `git worktree list --porcelain` of `checkout` names (empty when git cannot say)."""
    p = _git(checkout, "worktree", "list", "--porcelain", environ=environ, check=False)
    return [os.path.realpath(line[len("worktree "):]) for line in p.stdout.decode("utf-8", "replace").splitlines()
            if line.startswith("worktree ")]


def leftover_trees(home, repo, checkout, environ=None):
    """1.5.9 E: [{path, run_id, session}] — the registered worktrees beside `checkout`'s main checkout named exactly
    `.gld-replay-<name>-<run-id>-<n>` for a replay run folder <engine home>/replay/<run-id>/: what a replay run killed
    mid-session left (only that session's own --resume clears one, RR1). Read only, no lock: whether the run still
    runs and whether the tree has a change are clear_leftover_trees'."""
    top, common = gitops.checkout_common_dir(checkout, environ)
    main = os.path.dirname(common) if os.path.basename(common) == ".git" else top
    root = os.path.join(home, REPLAY_DIR)
    try:
        runs = sorted(r for r in os.listdir(root) if _RUN_ID.match(r) and os.path.isdir(os.path.join(root, r))
                      and not os.path.islink(os.path.join(root, r)))
    except OSError:
        return []
    prefix = f".gld-replay-{pathsmod.split_repo(repo)[1]}-"
    parent = os.path.realpath(os.path.dirname(os.path.realpath(main)))
    out = []
    for path in sorted(_listed(main, environ)):
        base = os.path.basename(path)
        if os.path.dirname(path) != parent or not base.startswith(prefix):
            continue
        rest = base[len(prefix):]
        for rid in runs:
            m = re.fullmatch(re.escape(rid) + r"-(0|[1-9][0-9]{0,5})", rest)
            if m:
                n = int(m.group(1))
                out.append({"path": path, "run_id": rid, "session": n,
                            "running": _session_running(os.path.join(root, rid), n)})
                break
    return out


def _session_running(run_dir, n):
    """1.5.9 E: True when run.json says session n runs (STATUS_RUNNING) and the pid it names still runs (a pid taken
    again reads as running — kept, never removed early); read only, no lock."""
    got = _read_json(os.path.join(run_dir, "run.json"))
    for row in (got or {}).get("sessions") or () if isinstance(got, dict) else ():
        if isinstance(row, dict) and row.get("n") == n and row.get("status") == STATUS_RUNNING:
            pid = row.get("pid")
            if isinstance(pid, int) and not isinstance(pid, bool) and pid > 0:
                try:
                    os.kill(pid, 0)
                except ProcessLookupError:
                    return False
                except OSError:
                    return True
                return True
    return False


def clear_leftover_trees(home, repo, checkout, environ=None):
    """1.5.9 E: `records worktrees --apply --replay-trees` (a person's word) — each leftover_trees one removed by the
    RR1 rule (clear_leftover_worktree: a detached worktree of the checkout with no change at all, not even an
    untracked or ignored file) while its run's lock (run.lock) is held here, so no replay of that run starts or runs
    meanwhile; a run that holds it is running → kept. → [row + {action removed / kept, why}]."""
    top, common = gitops.checkout_common_dir(checkout, environ)
    main = os.path.dirname(common) if os.path.basename(common) == ".git" else top
    rows = []
    for t in leftover_trees(home, repo, main, environ):
        try:
            fd = lock_run(os.path.join(home, REPLAY_DIR, t["run_id"]), f"replay run {t['run_id']}")
        except (ReplayError, OSError):
            rows.append(dict(t, action="kept", why="running (its run.lock is held)"))
            continue
        try:
            why = clear_leftover_worktree(main, common, t["path"], environ)
        except (gitops.GitError, OSError) as e:       # one tree that fails never hides the ones already removed
            why = f"{type(e).__name__}: {e}"[:300]
        finally:
            os.close(fd)
        rows.append(dict(t, action="removed" if why is None else "kept", why=why))
    return rows


def _safe_rel(rel):
    return isinstance(rel, str) and rel and not rel.startswith("/") and ".." not in rel.split("/")


def _copy_in(src_folder, dst_in):
    os.makedirs(dst_in)
    src = os.path.join(src_folder, "in")
    if os.path.isdir(src):
        for name in sorted(os.listdir(src)):
            p = os.path.join(src, name)
            if os.path.isfile(p) and not os.path.islink(p):
                shutil.copyfile(p, os.path.join(dst_in, name))


def _save_original(item, checkout, sdir, environ):
    folder = item["dir"]
    res = _read_json(os.path.join(folder, "result.json"))
    if res is not None:
        _write_json(os.path.join(sdir, "original-result.json"), res)
    fx = _read_json(os.path.join(folder, "facts.json")) or {}
    saved = []
    for o in fx.get("outputs") or [] if isinstance(fx, dict) else []:
        if isinstance(o, dict) and _safe_rel(o.get("path")) and o.get("blob"):
            text = _blob_text(checkout, o["blob"], environ)
            if text is not None:
                _write_text(os.path.join(sdir, "original-outputs", o["path"]), text)
                saved.append(o["path"])
    fs = fx.get("session") if isinstance(fx.get("session"), dict) else {}
    return {"cost_usd": _num(fs.get("cost_usd")), "num_turns": _num(fs.get("num_turns")), "model": fs.get("model"),
            "outputs": saved}


def _write_json(path, obj):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, indent=1)
        f.write("\n")


def _write_text(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        f.write(text)


def _collect_outputs(wt, globs_, sdir):
    got = []
    for g in globs_:
        for p in sorted(globmod.glob(os.path.join(wt, g), recursive=True)):
            if os.path.isfile(p) and not os.path.islink(p):
                rel = os.path.relpath(p, wt)
                dst = os.path.join(sdir, "outputs", rel)
                os.makedirs(os.path.dirname(dst), exist_ok=True)
                shutil.copyfile(p, dst)
                got.append(rel)
    return got


def _size(path):
    """The byte size of a file (lstat), None when it cannot be read."""
    try:
        return os.lstat(path).st_size
    except OSError:
        return None


def _dir_size(path):
    """1.5.8 R1: the bytes of the files under a folder (in/ — what a local session's size estimate reads)."""
    size = 0
    for dirpath, _dirs, files in os.walk(path):
        for f in files:
            size += _size(os.path.join(dirpath, f)) or 0
    return size


def _writes(wt, environ):
    p = _git(wt, "status", "--porcelain", "--untracked-files=all", environ=environ, check=False)
    return [line[3:] for line in p.stdout.decode("utf-8", "replace").splitlines() if len(line) > 3]


VARIANT_APPLIES = "applies"
"""1.2.0 RV1: a dry run's `variant_status` of a session the variant's transform takes (Runner.dry_run)."""


class Runner:
    """One replay run (sequential sessions). Built by `run_items`; tests call it with fakes on PATH."""

    def __init__(self, environ, variant=replay_variants.NONE, max_total_usd=DEFAULT_MAX_TOTAL_USD,
                 claude_bin="claude", run_id=None, records=None, checkouts=None, plugin_root=None, out=None,
                 from_run=None, override=None):
        self.environ = dict(environ)
        self.variant = variant
        self.transform = replay_variants.get(variant)
        self.parts = [(p, replay_variants.part(p)) for p in replay_variants.parts(variant)]   # 1.5.7: COMBOS
        self.cap = float(max_total_usd)
        self.claude_bin = claude_bin
        self.engine_home = pathsmod.engine_home(self.environ)
        self.records = records or os.path.join(self.engine_home, "records")
        self.run_id = run_id or _run_id(variant)
        if not _RUN_ID.match(self.run_id):
            raise ReplayError(f"bad run id {self.run_id!r}")
        self.replay_root = os.path.join(self.engine_home, REPLAY_DIR)
        self.run_dir = os.path.join(self.replay_root, self.run_id)
        self.tmp = os.path.join(self.engine_home, *TMP_DIR, self.run_id)
        self.checkouts = checkouts or {}
        self.plugin_root = plugin_root
        self.out = out
        if _inside(self.run_dir, self.records) or _inside(self.tmp, self.records):
            raise ReplayError("the replay folder may not be under the records")
        self.from_run = None                                # 1.2.0 L5: the analyze run a chained variant reads
        if from_run:
            if variant not in replay_variants.CHAINABLE:
                raise ReplayError(f"--from-run goes with a chained variant ({', '.join(sorted(replay_variants.CHAINABLE))})")
            self.from_run = os.path.realpath(from_run)
            rep = _read_json(os.path.join(self.from_run, "run.json"))
            want = replay_variants.CHAIN_FROM[variant]
            if not isinstance(rep, dict) or rep.get("variant") != want:
                raise ReplayError(f"--from-run {from_run}: not a replay run of the variant {want}")
        # 1.4.0 P10: the `override` variant's file (read_override_file of a path: every session's); 1.5.0 M1-D2:
        # {repository: it} (per_repo) — a session gets its repository's
        if (not override) != (variant not in replay_variants.NEEDS_OVERRIDE):
            raise ReplayError(f"--override FILE goes with the variant {replay_variants.OVERRIDE} (and it needs one)")
        self.overrides = {None: read_override_file(override)} if isinstance(override, str) else dict(override or {})
        self.local = None                                   # 1.5.6 L2 A4: llm.json `review` of provider:local
        if replay_variants.is_local(variant):
            rv, why = llmtasks.review_settings(self.engine_home, self.environ)
            if rv is None:
                raise ReplayError(f"{variant}: {why}")
            if rv.get("num_ctx") is None:
                raise ReplayError(f"{variant}: llm.json review.num_ctx unknown (engine.py llm setup --review)")
            self.local = rv

    def variants_record(self):
        """1.5.7: run.json `variants` of a combination — its parts in the order they ran (a single variant: none, the
        format of before)."""
        return {"variants": [p for p, _ in self.parts]} if len(self.parts) > 1 else {}

    def say(self, text):
        if self.out is not None:
            self.out.write(text + "\n")

    def override_for(self, item):
        """1.5.0 M1-D2: the override file of a session's repository (per_repo), or the one of every session."""
        return self.overrides.get(item.get("repo"), self.overrides.get(None))

    def override_record(self):
        """1.4.0 P10: run.json `overrides` of an `override` run — the file and its sha256, the entries it applies.
        1.5.0 M1-D2: of several repositories file null, the sha256 of all, the entries any applies and `repos`
        {repository: {file, sha256, applied}}."""
        rec = {r: {"file": o["path"], "sha256": o["sha256"], "applied": [e["id"] for e in o["entries"]]}
               for r, o in self.overrides.items()}
        if len(rec) == 1:
            return next(iter(rec.values()))
        return {"file": None, "applied": sorted({i for x in rec.values() for i in x["applied"]}),
                "sha256": hashlib.sha256(";".join(f"{r}={x['sha256']}" for r, x in sorted(rec.items()))
                                         .encode("utf-8")).hexdigest(), "repos": dict(sorted(rec.items()))}

    def _paths(self, item, wt, common, own, in_dir, run_tmp, checkout, state):
        home = os.path.realpath(self.environ.get("HOME") or os.path.expanduser("~"))
        ccd = os.path.realpath(self.environ.get("CLAUDE_CONFIG_DIR") or os.path.join(home, ".claude"))
        orig_wt = ((state or {}).get("git") or {}).get("work_tree")
        own_set = {wt, os.path.realpath(checkout)}
        others = _other_worktrees(checkout, own_set, self.environ)
        deny = [os.path.realpath(self.records)]
        if orig_wt and os.path.isdir(orig_wt):
            deny.append(os.path.realpath(orig_wt))
            others = [o for o in others if o != os.path.realpath(orig_wt)]
        roots = _other_repo_roots(checkout, {wt, os.path.realpath(checkout), *others, *deny})
        return {
            "home": home, "claude_config_dir": ccd, "worktree": wt, "main_checkout": os.path.realpath(checkout),
            "git_common_dir": common, "own_worktree": own, "engine_records": os.path.realpath(self.replay_root),
            "in_dir": in_dir, "run_tmp": run_tmp, "cache": os.path.join(self.tmp, "cache"),
            "plugin_root": self.plugin_root, "issue": item["issue"], "base_sha": None,
            "other_worktrees": others, "other_repo_roots": deny + [r for r in roots if r not in deny],
        }

    def expected(self, item):
        """The expected cost of one session for the cap: 0 on the local model (no money; `--max-budget-usd` is
        still the record's), else the original's × COST_FACTOR (_expected)."""
        return 0.0 if self.local is not None else _expected(item)

    def local_input(self):
        """1.5.6 L2 A4: render.RenderInput `local` of a provider:local session (1.5.8 R1: with llm.json
        review.thinking)."""
        r = self.local
        return {"base_url": r["base_url"], "model": r["model"], "num_ctx": r["num_ctx"], "thinking": r["thinking"],
                **({"model_digest": r["model_digest"]} if isinstance(r.get("model_digest"), str) else {})}

    def local_fit(self, work, rb, in_dir, row, cut=None, doc_bytes=0):
        """1.5.6 L2 A4 (§3.2 시작 전): None when a provider:local session starts — its step is one of llm.json
        review.steps and its estimated input (in/ files + instruction + system prompt bytes, localprovider.estimate_tokens)
        fits llm.json review.size_ratio (1.5.8 R1; default 0.6) × num_ctx — else the skip's code and why. The estimate goes into the row (`local_estimate`) either
        way; the model of the session becomes review.model. It reads in/ after every transform: 1.5.7 in a combination
        with slim-review-diff (`cut` = the bytes it took out of in/, 0 when it did not apply) the slim input's — and
        the estimate also has `unslimmed` {bytes, tokens}, the same input with the whole diff. 1.5.8 R1: the same for
        local-diet (replay_variants.CUTS) — `unslimmed` is the input before the diet. 1.5.8 R1: one estimate
        (localprovider.estimate_input) with `doc_bytes` — the worktree documents among the session's inputs at its
        start_head (local_docs) — in it (`docs`)."""
        r = self.local
        if work.get("step") not in r["steps"]:
            return f"{localprovider.CODE_STEP}: {work.get('step')} is not in llm.json review.steps"
        got = localprovider.estimate_input(work.get("instruction"), rb.system_prompt, in_dir, doc_bytes)
        size, est = got["bytes"], got["tokens"]
        ratio = r["size_ratio"]
        limit = int(ratio * r["num_ctx"])
        row["local_estimate"] = {"bytes": size, "tokens": est, "limit": limit, "num_ctx": r["num_ctx"],
                                 "docs": got["docs"], "ratio": ratio}
        if cut is not None:
            whole = size + cut
            row["local_estimate"]["unslimmed"] = {"bytes": whole, "tokens": localprovider.estimate_tokens(whole)}
        if not localprovider.size_eligible(est, r["num_ctx"], ratio):
            return f"{localprovider.CODE_SIZE}: about {est} tokens > {limit} ({ratio:g} × num_ctx)"
        work.setdefault("session", {})["model"] = r["model"]
        return None

    def local_docs(self, checkout, brief):
        """1.5.8 R1: the bytes of the worktree documents among a session's inputs (localprovider.worktree_inputs of
        brief.inputs) at its start_head — `git ls-tree -l`, one call; a path absent there counts 0 (the session does
        not find it either). 0 when there is none or no start_head."""
        paths = localprovider.worktree_inputs(brief.get("inputs"))
        head = brief.get("start_head")
        if not paths or not isinstance(head, str) or not head:
            return 0
        p = _git(checkout, "ls-tree", "-l", "-z", head, "--", *paths, environ=self.environ, check=False)
        if p.returncode != 0:
            return 0
        total = 0
        for rec in p.stdout.split(b"\0"):
            meta, _, _path = rec.partition(b"\t")
            f = meta.split()
            if len(f) == 4 and f[1] == b"blob" and f[3].isdigit():
                total += int(f[3])
        return total

    def local_check(self, version):
        """1.5.6 L2 A4: before a provider:local run — the server has review.model with the digest of its last smoke,
        and that smoke passed with this CLI version (localprovider.smoke_stale) → the digest; ReplayError else."""
        client = localllm.Client(self.local["base_url"], self.local["model"], environ=self.environ)
        try:
            digest = client.model_digest()
        except localllm.LlmError as e:
            raise ReplayError(f"{self.variant}: the local server: {e}") from None
        why = localprovider.smoke_stale(self.local, version, digest)
        if why is not None:
            raise ReplayError(f"{self.variant}: {why} — run `engine.py llm setup --review` again")
        return digest

    def unload(self):
        """1.5.6 L2 A4: unload review.model after a session (keep_alive 0) → None, or the failure's code (the run
        goes on: the next session loads it again; the lock is still this run's)."""
        try:
            localllm.Client(self.local["base_url"], self.local["model"], environ=self.environ).unload()
        except localllm.LlmError as e:
            return e.code
        return None

    def code_mode(self):
        """1.2.0 R4b: the variant's sessions render as the code-mode judge template (its own canary key)."""
        return self.variant == replay_variants.CODE_MODE

    def check_canary(self, version):
        acct = canary.account_tag(canary.claude_config_dir(self.environ))
        code_mode = self.code_mode()
        key = canary.canary_key(version, render.template_hash(codes.RoleClass.JUDGE.value, "role", None, code_mode),
                                codes.RoleClass.JUDGE.value, acct)
        return canaryrun.record_ok(self.engine_home, key), key, acct

    def dry_run(self, items):
        """The rebuild check of every item and — 1.2.0 RV1 — the variant's own check: prepare on a copy under the
        engine's temp folder (removed at the end; no session, no worktree), `variant_status` "applies" or the skip /
        error that run would write."""
        rows = []
        root = os.path.join(self.engine_home, *TMP_DIR)
        os.makedirs(root, exist_ok=True)
        tmp = tempfile.mkdtemp(prefix="dry-", dir=root)
        try:
            for n, item in enumerate(items, 1):
                rb = rebuild(item, _checkout_of(item, self.checkouts), environ=self.environ, records=self.records)
                row = {"n": n, "id": item["id"], "expected_usd": self.expected(item), **rb.to_json()}
                if not rb.skip:
                    try:
                        got = self.prepare(n, item, os.path.join(tmp, str(n)))
                        row["variant_status"] = got[0]["status"] if got[1] is None else VARIANT_APPLIES
                        row.update({k: got[0][k] for k in ("slim", "diet", "local_estimate")   # 1.5.7, 1.5.8 R1
                                    if k in got[0]})
                    except (ReplayError, OSError) as e:
                        row["variant_status"] = f"error: {e}"[:500]
                rows.append(row)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)
        return rows

    def remaining(self, items):
        """--resume: (run.json, [(n, item)] still to run) of the existing run `run_id`. ReplayError when there is no
        such run or `items` are not its sessions (same ids in the same order) or the variant differs. Still to run =
        a session that was not started (RESUMABLE_PREFIX) or was running when the run died (STATUS_RUNNING); every
        other row is kept as it is. 1.2.0 RR1: a row the run never wrote the end of takes its session's replay.json
        when there (the session ended, the run died before run.json) — and its cost goes into the spend; a run with
        no run.json (killed before 1.2.0 RR1 wrote it at the start) is rebuilt from its sessions/<n>/replay.json
        (`rebuild_report`). Read only."""
        rep = _read_json(os.path.join(self.run_dir, "run.json"))
        if not isinstance(rep, dict) or not isinstance(rep.get("sessions"), list):
            rep = self.rebuild_report(items)
        if rep.get("variant") != self.variant:
            raise ReplayError(f"replay run {self.run_id} is variant {rep.get('variant')!r}, not {self.variant!r}")
        ids = [r.get("id") for r in sorted(rep["sessions"], key=lambda r: r.get("n") or 0)]
        if ids != [it["id"] for it in items]:
            raise ReplayError(f"replay run {self.run_id}: the plan / selection is not this run's sessions "
                              "(give the same --plan or selection)")
        taken = []
        for i, r in enumerate(rep["sessions"]):
            if _unwritten(r):
                rj = _read_json(os.path.join(self.run_dir, "sessions", str(r.get("n")), "replay.json"))
                if isinstance(rj, dict) and rj.get("status") and rj.get("id") == r.get("id"):
                    rep["sessions"][i] = r = rj
                    rep["spent_usd"] = round(float(rep.get("spent_usd") or 0.0) + (_num(rj.get("cost_usd")) or 0.0), 6)
                    taken.append(r["n"])
        if taken:
            rep.setdefault("recovered", []).append({"at": _now(), "sessions": taken,
                                                    "from": "sessions/<n>/replay.json"})
        for r in rep["sessions"]:                        # a run made before the quota status (12-03 D5)
            _quota_from_stream(r, os.path.join(self.run_dir, "sessions", str(r.get("n"))))
        todo = {r["n"] for r in rep["sessions"] if _resumable(r)}
        return rep, [(n, it) for n, it in enumerate(items, 1) if n in todo]

    def rebuild_report(self, items):
        """1.2.0 RR1: the run.json of a run that died before it wrote one — every session pending; `remaining` then
        takes each sessions/<n>/replay.json (its id must be the item's, its variant the run's). The spend is the
        sum of those rows' costs: a session killed mid-way left no cost, so it is not in it. ReplayError when there
        is no sessions folder or a session folder is not one of `items`."""
        sroot = os.path.join(self.run_dir, "sessions")
        if not os.path.isdir(sroot):
            raise ReplayError(f"replay run {self.run_id}: no run.json to resume")
        known = {str(n) for n in range(1, len(items) + 1)}
        extra = sorted(d for d in os.listdir(sroot) if d.isdigit() and d not in known)
        if extra:
            raise ReplayError(f"replay run {self.run_id}: session folder(s) {', '.join(extra)} are not of this "
                              "plan / selection (give the same --plan or selection)")
        for n, it in enumerate(items, 1):
            for name in ("replay.json", "brief.json"):
                got = _read_json(os.path.join(sroot, str(n), name))
                if not isinstance(got, dict):
                    continue
                if name == "replay.json" and got.get("id") not in (None, it["id"]):
                    raise ReplayError(f"replay run {self.run_id}: session {n} is {got.get('id')}, not {it['id']} "
                                      "(give the same --plan or selection)")
                if got.get("variant") not in (None, self.variant):
                    raise ReplayError(f"replay run {self.run_id} is variant {got.get('variant')!r}, not "
                                      f"{self.variant!r}")
        return {"format": 1, "run_id": self.run_id, "variant": self.variant, **self.variants_record(),
                "max_total_usd": self.cap,
                **({"from_run": self.from_run} if self.from_run else {}),
                **({"overrides": self.override_record()} if self.overrides else {}),
                "instruction": (INSTRUCTION_REBUILT if self.variant in replay_variants.REBUILT
                                else INSTRUCTION_RECORDED),
                "created_at": None, "records": self.records, "plugin_version": _plugin_version(self.plugin_root),
                "differences_always": [d for d, _ in DIFFERENCES],
                "rebuilt": {"at": _now(), "why": "no run.json (the run died before it wrote one)",
                            "from": "sessions/<n>/replay.json"},
                "spent_usd": 0.0,
                "sessions": [{"n": n, "id": it["id"], "status": NOT_STARTED_PENDING} for n, it in enumerate(items, 1)]}

    def _save(self, report, rows, spent):
        report["sessions"] = [rows[n] for n in sorted(rows)]
        report["spent_usd"] = round(spent, 6)
        report["updated_at"] = _now()
        write_json_atomic(os.path.join(self.run_dir, "run.json"), report)

    def run(self, items, resume=False):
        """Every item in order; → the run report (also run.json). `resume`: the existing run `run_id` — only the
        sessions not started yet run (`remaining`), the others keep their rows; the spend goes on from the run's.
        1.2.0 RR1: run.json is written at the start (every row pending) and before and after each session; the run
        holds RUN_LOCK while it runs. 1.5.6 L2 A4 provider:local: first the server's model and its smoke
        (local_check), then the machine's heavy-run lock, held to the end of the run (waited for llm.json
        review.lock_wait_s at most — no engine's run step, and no other local session, runs beside the model); run.json
        `local` records the model, its digest and num_ctx."""
        lock = None
        heavy = contextlib.ExitStack()
        try:
            if resume:
                if os.path.isdir(self.run_dir):
                    lock = lock_run(self.run_dir, f"replay run {self.run_id}")
                report, todo = self.remaining(items)
            elif os.path.lexists(self.run_dir):
                raise ReplayError(f"replay run {self.run_id} exists already")
            else:
                report, todo = None, list(enumerate(items, 1))
            version = session.cli_version(self.claude_bin, self.environ)
            ok, key, acct = self.check_canary(version)
            if not ok:
                # 1.2.0 DC3: the code-mode variant needs the code-mode judge's record — its own command (cm-v)
                raise ReplayError(f"no passed {'code-mode ' if self.code_mode() else ''}judge canary for {key} — run "
                                  f"`{canaryrun.by_hand(self.code_mode())}` first")
            local = self.local_start(version, heavy) if self.local is not None else None
            if report is None:
                os.makedirs(os.path.join(self.run_dir, "sessions"))
                lock = lock_run(self.run_dir, f"replay run {self.run_id}")
                report = {"format": 1, "run_id": self.run_id, "variant": self.variant, **self.variants_record(),
                          "max_total_usd": self.cap,
                          **({"from_run": self.from_run} if self.from_run else {}),
                          **({"overrides": self.override_record()} if self.overrides else {}),
                          "instruction": (INSTRUCTION_REBUILT if self.variant in replay_variants.REBUILT
                                          else INSTRUCTION_RECORDED),
                          "created_at": _now(), "cli_version": version, "canary_key": key, "account": acct,
                          "records": self.records, "plugin_version": _plugin_version(self.plugin_root),
                          "differences_always": [d for d, _ in DIFFERENCES], "sessions": [],
                          **({"local": local} if local else {})}
                rows = {n: {"n": n, "id": it["id"], "status": NOT_STARTED_PENDING} for n, it in todo}
            else:
                rows = {r["n"]: r for r in report["sessions"]}
                report["max_total_usd"] = self.cap
                for k, v in (("cli_version", version), ("canary_key", key), ("account", acct)):
                    report.setdefault(k, v)                 # a rebuilt report: the first resume's
                report.setdefault("resumes", []).append({"at": _now(), "cli_version": version, "canary_key": key,
                                                         "account": acct, "sessions": [n for n, _ in todo],
                                                         **({"local": local} if local else {})})
                for n, _ in todo:
                    _set_aside(os.path.join(self.run_dir, "sessions", str(n)))
            spent = float(report.get("spent_usd") or 0.0)
            report.pop("stopped", None)
            report.pop("ended_at", None)
            self._save(report, rows, spent)
            shutil.rmtree(self.tmp, ignore_errors=True)       # 1.2.0 RR1: a dead run's temp folder (this run's own)
            os.makedirs(os.path.join(self.tmp, "cache"))
            self._spent, self._running = spent, None
            try:
                with interruptible():
                    self._sessions(todo, report, rows, version, acct)
            except Interrupted as e:                          # 1.2.0 RR1: kill <pid> → a clean stop
                report["stopped"] = {"reason": STATUS_INTERRUPTED, "session": self._running, "signal": e.signum}
                self.say(f"interrupted (signal {e.signum})" + (f" at session {self._running}" if self._running else ""))
            finally:
                report["ended_at"] = _now()
                self._save(report, rows, self._spent)
                shutil.rmtree(self.tmp, ignore_errors=True)
            return report
        finally:
            heavy.close()
            if lock is not None:
                os.close(lock)

    def local_start(self, version, stack):
        """1.5.6 L2 A4: local_check, the heavy-run lock entered on `stack` (ReplayError lock-wait when another holder
        keeps it past review.lock_wait_s), the CLI's config folder → run.json `local`."""
        digest = self.local_check(version)
        queue = runnermod.HeavyQueue(pathsmod.heavy_run_lock(self.engine_home))
        try:
            stack.enter_context(queue.hold(wait_s=self.local["lock_wait_s"]))
        except runnermod.HeavyBusy as e:
            raise ReplayError(f"{self.variant}: lock-wait: {e}") from None
        except runnermod.RunnerError as e:
            raise ReplayError(f"{self.variant}: {e}") from None
        self.local_dir = localllm.ensure_config_dir(self.engine_home)
        r = self.local
        return {"model": r["model"], "model_digest": digest, "num_ctx": r["num_ctx"], "base_url": r["base_url"],
                "steps": list(r["steps"]), "smoke_at": (r.get("smoke") or {}).get("at"), "thinking": r["thinking"],
                **({"thinking_means": localprovider.THINKING_MEANS} if r["thinking"] == localprovider.THINKING_OFF
                   else {}),                                # 1.5.8 T: off = the relay (an R1 run: the env alone)
                "size_ratio": r["size_ratio"],
                "wall_clock_s": r["wall_clock_s"], "no_output_s": r["no_output_s"],
                "lock_waited_s": round(queue.waited, 1), "heavy_lock": queue.path}

    def _sessions(self, todo, report, rows, version, acct):
        """The loop of `run` (the spend goes on in self._spent). run.json is written before each session (its row
        `running`) and after."""
        capped = False
        spent = self._spent
        self._running = None
        for n, item in todo:
            if report.get("stopped"):
                rows[n] = {"n": n, "id": item["id"], "status": NOT_STARTED_QUOTA, "spent_before": round(spent, 6)}
                self.say(f"[{n}] {item['id']}: {NOT_STARTED_QUOTA}")
                continue
            if capped or spent + self.expected(item) > self.cap:
                capped = True
                rows[n] = {"n": n, "id": item["id"], "status": NOT_STARTED_CAP, "spent_before": round(spent, 6)}
                self.say(f"[{n}] {item['id']}: {NOT_STARTED_CAP} (spent {spent:.2f} of {self.cap:.2f})")
                self._save(report, rows, spent)
                continue
            rows[n] = {"n": n, "id": item["id"], "status": STATUS_RUNNING, "started_at": _now(),
                       "spent_before": round(spent, 6), "pid": os.getpid()}
            self._save(report, rows, spent)
            self._running = n
            try:
                row = self.one(n, item, version, acct)
            except Interrupted:
                rj = _read_json(os.path.join(self.run_dir, "sessions", str(n), "replay.json"))
                rows[n] = dict(rj if isinstance(rj, dict) and rj.get("id") == item["id"] else rows[n],
                               status=STATUS_INTERRUPTED)
                raise
            except Exception as e:          # 1.5.0 M2-D3: one session's exception (its rebuild) never ends the run
                row = {"n": n, "id": item["id"], "status": f"error: {type(e).__name__}: {e}"[:500],
                       "spent_before": round(spent, 6)}
            self._running = None
            spent += row.get("cost_usd") or 0.0
            self._spent = spent
            rows[n] = row
            self.say(f"[{n}] {item['id']}: {row['status']}"
                     + (f" ${row['cost_usd']:.2f}" if row.get("cost_usd") is not None else "")
                     + (f" (usage limit, resets {_iso(row['quota_reset_at'])})" if row["status"] == STATUS_QUOTA
                        else ""))
            if row["status"] == STATUS_QUOTA:     # the engine waits; a replay stops (no session would get through)
                report["stopped"] = {"reason": STATUS_QUOTA, "session": n, "reset_at": row["quota_reset_at"]}
            self._save(report, rows, spent)

    def prepare(self, n, item, sdir, version=None, acct=None):
        """Everything of one session before its worktree: ① ③ ④ ⑤ (rebuild), its in/ copy, the files a variant
        reads beside in/, the transform and what the variant changes in the system prompt, `checks` and the schema.
        → (row, None) when the session stops here (a skip; replay.json written), else (row, (work, rb, brief,
        in_dir, checkout)). `version` None: a dry run's check (no original saved, no CLI / account compared)."""
        dry = version is None
        in_dir = os.path.join(sdir, "in")
        row = {"n": n, "id": item["id"], "source": item["dir"], "kind": item["kind"], "step": item["step"],
               "situation": item.get("situation"), "variant": self.variant}
        checkout = _checkout_of(item, self.checkouts)
        rb = rebuild(item, checkout, new_in_dir=in_dir, environ=self.environ, records=self.records)
        row.update(rb.to_json())

        def stop(status):
            row.update(status=status[:500], differences=list(rb.differences))
            if not dry:
                _write_json(os.path.join(sdir, "replay.json"), row)
            return row, None
        if rb.skip:
            return stop(f"skip: {rb.skip}")
        brief = rb.brief
        _copy_in(item["dir"], in_dir)
        if not dry:
            row["original"] = _save_original(item, checkout, sdir, self.environ)
            rec_session = brief.get("session") or {}
            if rec_session.get("cli_version") and rec_session["cli_version"] != version:
                rb.differences.append(f"cli_version: recorded {rec_session['cli_version']}, today {version}")
            if rec_session.get("canary_key") and f":{acct}:" not in rec_session["canary_key"]:
                rb.differences.append("account: the recorded canary key names another account")
        rb.differences += [f"{d} (always)" for d, _ in DIFFERENCES
                           if d in ("environment", "date", "settings", "cwd", "git_status")]
        work = json.loads(json.dumps(dict(brief, instruction=rb.instruction)))
        if self.variant in replay_variants.REBUILT:                 # 1.2.0 RV1: control and variant on today's text
            try:
                work["instruction"] = rebuilt_instruction(item, brief, rb.instruction, in_dir, rb.config, checkout,
                                                          self.environ)
            except ReplayError as e:
                return stop(f"skip: {SKIP_REBUILD}: {e}")
            rb.differences.append(REBUILT_DIFFERENCE)
        if self.variant in replay_variants.NEEDS_SUMMARY:           # 1.2.0 D4: the branch's disclosure, today
            summ = disclosure_summary(checkout, brief, _read_json(os.path.join(in_dir, leadermod._INPUT_FILE)),
                                      rb.config, item["issue"], self.environ, repo=item["repo"],
                                      loosening=self.variant in replay_variants.LOOSENING_SUMMARY,     # 1.2.0 B2
                                      comments=self.variant in replay_variants.COMMENTS_SUMMARY)       # 1.3.0 C1
            _write_json(os.path.join(sdir, replay_variants.SUMMARY_FILE), summ)
            rb.differences.append(DISCLOSURE_DIFFERENCE)
        if self.variant in replay_variants.NEEDS_ANALYSIS and instructions.wants_analysis(
                brief.get("step"), brief.get("checks") or (), codes.STAGE4, (self.variant,)):
            _write_json(os.path.join(sdir, replay_variants.ANALYSIS_FILE),     # 1.2.0 R7: {{design-sections}}
                        analysis_of(checkout, brief, item["issue"], self.environ))
        if self.variant in replay_variants.NEEDS_DELTA:             # 1.2.0 L9: the delta review's files
            got = delta_of(item, checkout, brief, self.environ)
            with open(os.path.join(sdir, replay_variants.DELTA_FILE), "w", encoding="utf-8") as f:
                json.dump(got, f, indent=1)                           # ASCII: a diff's undecodable bytes survive
                f.write("\n")
            if got.get("assumed"):
                rb.differences.append(f"delta reason: recorded {got['assumed']}, read as {got['delta']['reason']} "
                                      "(today's reviewreuse.decide)")
        if self.variant in replay_variants.NEEDS_EVIDENCE:          # 1.3.0 E1: where evidence runs, at the base
            _write_json(os.path.join(sdir, replay_variants.EVIDENCE_FILE), evidence_of(checkout, brief, rb.config,
                                                                                      self.environ))
        if self.variant in replay_variants.NEEDS_OVERRIDE:          # 1.4.0 P10: what the file does to this step
            ov = self.override_for(item)                            # 1.5.0 M1-D2: its repository's
            _write_json(os.path.join(sdir, replay_variants.OVERRIDE_FILE), override_of(ov, brief))
            row["overrides"] = {"recorded": ((brief.get("overrides") or {}).get("manifest_blob")
                                             if isinstance(brief.get("overrides"), dict) else None),
                                "file_sha256": ov["sha256"]}
        if self.variant in replay_variants.NEEDS_METHOD_FACTS:      # 1.2.0 R8b: the repository's facts at the base
            _write_json(os.path.join(sdir, replay_variants.METHOD_FACTS_FILE),
                        method_facts_of(checkout, brief, self.environ))
        if self.from_run:                                           # 1.2.0 L5: the replayed analysis of the Issue
            _write_json(os.path.join(sdir, replay_variants.CHAIN_FILE), chained_analysis_of(self.from_run, item))
        if self.variant in replay_variants.NEEDS_KNOWLEDGE:         # 1.3.0 K1-10: the store as of that session
            _write_json(os.path.join(sdir, replay_variants.KNOWLEDGE_FILE),
                        knowledge_of(item, checkout, brief, in_dir, self.environ))
        if self.variant in replay_variants.NEEDS_TRIGGERS:          # 1.5.0 sw1: the failure's Applies matches
            _write_json(os.path.join(sdir, replay_variants.TRIGGERS_FILE),
                        triggers_of(item, brief, in_dir, self.environ))
        if self.variant in replay_variants.NEEDS_HEALTH:            # 1.4.0 H1-12: the code health as of then
            _write_json(os.path.join(sdir, replay_variants.HEALTH_FILE),
                        health_of(item, checkout, brief, in_dir, self.environ))
        if self.variant in replay_variants.NEEDS_FINDINGS:          # 1.2.0 L8: the open findings of that gate
            got = open_findings_of(item, checkout, brief, _read_json(os.path.join(in_dir, leadermod._INPUT_FILE)),
                                   self.environ)
            _write_json(os.path.join(sdir, replay_variants.FINDINGS_FILE), got)
            rb.differences.append(FINDINGS_DIFFERENCE)
        deferred, cut, marked = None, 0, False
        for part, fn in self.parts:                                 # 1.5.7: a combination's parts in order
            diff = os.path.join(in_dir, replay_variants.REVIEW_DIFF)
            mark = replay_variants.CUTS.get(part) if len(self.parts) > 1 else None     # 1.5.8 R1: slim / diet
            size, in_size = (_size(diff), _dir_size(in_dir)) if mark else (None, None)
            rules = ({"rules": replay_variants.CUT_RULES[part]} if part in replay_variants.CUT_RULES
                     else {})                                       # 1.5.10 C3: the diet's edition
            try:
                work, in_dir2 = fn(work, in_dir)
            except replay_variants.VariantError as e:
                if mark and part in replay_variants.DEFERRED and self.local is not None:
                    deferred = str(e)                               # after the size estimate (COMBOS)
                    row[mark] = {"applied": False, "why": deferred[:300], **rules}
                    marked = True
                    continue
                return stop(f"skip: variant: {e}")
            if os.path.realpath(in_dir2) != os.path.realpath(in_dir):
                raise ReplayError(f"variant {self.variant}: in_dir may not move")
            if mark:
                row[mark] = {"applied": True, "diff_bytes": [size, _size(diff)], **rules}
                in_after = _dir_size(in_dir)
                if part != replay_variants.SLIM_REVIEW_DIFF:        # the diet takes code-search.md out too
                    row[mark]["in_bytes"] = [in_size, in_after]
                cut += in_size - in_after
                marked = True
        if self.local is not None:                                  # 1.5.6 L2 A4: §3.2 before the start
            why = self.local_fit(work, rb, in_dir, row, cut if marked else None, self.local_docs(checkout, brief))
            if why is not None:
                return stop(f"skip: variant: {why}")
        if deferred is not None:
            return stop(f"skip: variant: {deferred}")
        if self.variant in replay_variants.REWRITTEN:               # 1.2.0 L9: written again from the changed brief
            try:
                work["instruction"] = rebuilt_instruction(item, work, rb.instruction, in_dir, rb.config, checkout,
                                                          self.environ)
            except ReplayError as e:
                return stop(f"skip: {SKIP_REBUILD}: {e}")
        if self.variant in replay_variants.NEEDS_ROLE_FILE:          # 1.2.0 W0: the role body's edition
            rb.system_prompt = _system_prompt(brief, checkout, rb, self.environ,
                                              replay_variants.SWITCHES.get(self.variant, (self.variant,)))
        if list(work.get("checks") or ()) != list(brief.get("checks") or ()):
            row["checks"] = list(work["checks"])                    # 1.2.0 W0: compare judges by these
        if self.variant in replay_variants.NEEDS_FINDINGS:          # 1.2.0 L8: the answer carries `findings`
            ids = [o["id"] for o in (_read_json(os.path.join(sdir, replay_variants.FINDINGS_FILE)) or {})
                   .get("open_findings") or ()]
            rb.schema = replay_variants.with_findings(rb.schema, ids)
            rb.schema_text = render.json_schema_text(rb.schema)
        if self.variant in replay_variants.NEEDS_DROP:              # 1.2.0 L6: the plan answer may carry `drop`
            try:
                rb.schema = replay_variants.with_drop(rb.schema, replay_variants.droppable_of(
                    _read_json(os.path.join(in_dir, leadermod._INPUT_FILE))))
            except replay_variants.VariantError as e:
                return stop(f"skip: variant: {e}")
            rb.schema_text = render.json_schema_text(rb.schema)
        if self.variant in replay_variants.NEEDS_NOTES:             # 1.2.0 R5: the result may carry `notes`
            try:
                rb.schema = replay_variants.with_notes(rb.schema)
            except replay_variants.VariantError as e:
                return stop(f"skip: variant: {e}")
            rb.schema_text = render.json_schema_text(rb.schema)
        if self.variant in replay_variants.NEEDS_KNOWLEDGE_USED:    # 1.5.0 sw1: the result may carry knowledge_used
            try:
                rb.schema = with_knowledge_used(rb.schema)
            except replay_variants.VariantError as e:
                return stop(f"skip: variant: {e}")
            rb.schema_text = render.json_schema_text(rb.schema)
        if self.variant in replay_variants.NEEDS_SCHEMA:            # 1.2.0 D1: the answers the switch gives back
            again = variant_schema(item, in_dir, rb)
            if again is None:
                return stop(f"skip: {SKIP_SCHEMA_UNKNOWN}: the variant's answer schema cannot be computed")
            rb.schema_text = render.json_schema_text(again)
            rb.schema = json.loads(rb.schema_text)
        return row, (work, rb, brief, in_dir, checkout)

    def one(self, n, item, version, acct):
        sdir = os.path.join(self.run_dir, "sessions", str(n))
        row, got = self.prepare(n, item, sdir, version, acct)
        if got is None:
            return row
        work, rb, brief, in_dir, checkout = got
        sess = work.get("session") or {}
        replay_brief = {"source": item["dir"], "variant": self.variant, "instruction": work["instruction"],
                        "system_prompt_sha256": _sha256(rb.system_prompt), "result_schema_sha256": _sha256(rb.schema_text),
                        "session": {k: sess.get(k) for k in ("model", "effort", "tools", "max_budget_usd",
                                                            "wall_clock_s", "no_output_s", "code_mode", "provider")
                                    if k in sess or k not in ("code_mode", "provider")},
                        "budget": rb.budget, "budget_stage": rb.budget_stage, "budget_key": rb.budget_key}
        _write_json(os.path.join(sdir, "brief.json"), replay_brief)
        _write_text(os.path.join(sdir, "result-schema.json"), rb.schema_text)
        state = _read_json(os.path.join(_issue_dir(item), "state.json"))
        wt = os.path.join(os.path.dirname(os.path.realpath(checkout)),
                          f".gld-replay-{item['repo'].split('/')[1]}-{self.run_id}-{n}")
        run_tmp = os.path.join(self.tmp, str(n))
        os.makedirs(run_tmp)
        common = _common_dir(checkout, self.environ)
        sres = None
        if os.path.lexists(wt):                          # 1.2.0 RR1: a killed run's worktree of this session
            why = clear_leftover_worktree(checkout, common, wt, self.environ)
            if why is not None:
                row.update(status=f"error: {why}"[:500], leftover_worktree=wt, differences=list(rb.differences))
                _write_json(os.path.join(sdir, "replay.json"), row)
                return row
            row["leftover_worktree_removed"] = wt
        else:
            clear_leftover_worktree(checkout, common, wt, self.environ)      # a registered one whose folder is gone
        try:
            wt, own = _add_worktree(checkout, common, wt, brief["start_head"], self.environ)
            os.makedirs(os.path.join(wt, defaults.SPECS_DIR.replace("{issue}", str(item["issue"]))), exist_ok=True)
            paths = self._paths(item, wt, common, own, in_dir, run_tmp, checkout, state)
            paths["base_sha"] = brief.get("base_sha")
            if self.local is not None:
                paths["local_config_dir"] = self.local_dir
            outputs = list(brief.get("outputs") or []) + [o for o in brief.get("optional_outputs") or []
                                                          if o not in (brief.get("outputs") or [])]
            limits = {k: sess.get(k) for k in ("wall_clock_s", "no_output_s") if sess.get(k) is not None}
            if self.local is not None:                  # the local review's own limits (llm.json review)
                limits = {k: self.local[k] for k in ("wall_clock_s", "no_output_s")}
            relayed = (localllm.session_local(self.local_input(), self.local["no_output_s"])
                       if self.local is not None else contextlib.nullcontext((None, None)))
            with relayed as (loc, relay):               # 1.5.8 T: thinking off → the session behind the relay
                inp = render.RenderInput(
                    kind="role", role=brief["role"], role_class=brief["role_class"], step=brief["step"],
                    attempt=brief["attempt"], issue=item["issue"], outputs=outputs, paths=paths, config=rb.config,
                    model=sess.get("model"), effort=sess.get("effort"), tools=list(sess.get("tools") or []),
                    max_budget_usd=rb.budget, json_schema=rb.schema, instruction=work["instruction"],
                    system_prompt=rb.system_prompt, resume=None,
                    bash_timeout_ms=defaults.RUN_TIMEOUT_MIN * 60 * 1000,
                    **({"code_mode": True} if sess.get("code_mode") is True else {}),      # 1.2.0 R4b
                    **({"provider": localprovider.PROVIDER, "local": loc} if self.local is not None
                       else {}))                                                            # 1.5.6 L2 A4
                sres = session.run_session(inp, sdir, self.environ, claude_bin=self.claude_bin, limits=limits,
                                           version=version, budget_key=rb.budget_key, stage=rb.budget_stage)
            if sres.structured is not None:
                _write_json(os.path.join(sdir, "result.json"), sres.structured)
            ev = sres.result_event if isinstance(sres.result_event, dict) else {}
            om = (row.get("original") or {}).get("model")
            if om and sres.model and om != sres.model and self.variant == replay_variants.NONE:
                rb.differences.append(f"model: recorded {om}, today {sres.model}")
            quota = quota_stop(sres)
            code = (sres.local or {}).get("code")             # 1.5.6 L2 A4: context-overflow / runaway
            row.update({"status": STATUS_QUOTA if quota is not None else
                        "done" if sres.structured is not None else f"no-result: {code or sres.end}",
                        "quota_reset_at": quota,
                        "end": sres.end, "cost_usd": _num((sres.cost or {}).get("cost_usd")),
                        "num_turns": _num(ev.get("num_turns")), "model": sres.model, "duration_s": sres.duration_s,
                        "session_id": sres.session_id, "denials": len(sres.denials),
                        "outputs": _collect_outputs(wt, outputs, sdir), "writes": _writes(wt, self.environ)})
            if sres.local is not None:
                row["local"] = dict(sres.local)
                row["local"]["thinking"] = loc.get("thinking", localprovider.THINKING_ON)      # 1.5.8 T
                if relay is not None:
                    row["local"]["relay"] = dict(relay.stats)
                    ss = stream_stats(sdir)                 # set off — what the model did, at once
                    if ss is not None:
                        seen = {"tokens": ss["thinking_tokens"], "blocks": ss["thinking_blocks"],
                                "chars": ss["thinking_chars"]}
                        row["local"]["thinking_seen"] = seen
                        if localprovider.thinking_leaked(seen):
                            self.say(f"⚠ thinking off but session {row.get('n')} thought: {seen['blocks']} blocks · "
                                     f"{seen['chars']} chars (relay {relay.stats})")
            if self.variant in replay_variants.NEEDS_NOTES and sres.structured is not None:      # 1.2.0 R5
                row["notes"] = worktree_notes(wt, sres.structured)
            check = defaults.LOCAL_WRITER_CHECKS.get(brief.get("step"))           # 1.5.8 R3: a writer seat's
            if check is not None:
                row["writer_check"] = worktree_check(wt, item["issue"], check, self.plugin_root, self.environ)
        except (render.RenderError, session.SessionError) as e:
            row["status"] = f"refused: {e}"[:500]
        except (ReplayError, OSError) as e:
            row["status"] = f"error: {e}"[:500]
        except Interrupted as e:                          # 1.2.0 RR1: the claude group is gone (run_session)
            row.update(status=STATUS_INTERRUPTED, signal=e.signum)
            raise
        except Exception as e:      # 1.5.0 M2-D3: reading what a session left (its outputs, notes) — the session's error
            row["status"] = f"error: {type(e).__name__}: {e}"[:500]
            if sres is not None and row.get("cost_usd") is None:              # what it spent stays in the spend
                row["cost_usd"] = _num((sres.cost or {}).get("cost_usd"))
        finally:
            row["worktree_removed"] = remove_worktree(checkout, wt, common, self.environ)
            if self.local is not None:                  # 1.5.6 L2 A4: the model leaves the memory after each session
                row["unload"] = self.unload() or "ok"
            row["differences"] = list(rb.differences)
            _write_json(os.path.join(sdir, "replay.json"), row)
        return row


NOTES_DROPPED_SHOWN = 5
WRITER_CHECK_LINES = 5
WRITER_CHECK_TIMEOUT_S = 60


def worktree_check(wt, issue, check, plugin_root, environ):
    """1.5.8 R3: {"check", "result": pass / fail / cannot-judge, "lines": its first WRITER_CHECK_LINES output lines} of
    a writer seat's plugin check script (defaults.LOCAL_WRITER_CHECKS → runner.PLUGIN_SCRIPTS, `--issue N`, exit 0 / 1
    / 2) run in the replayed session's worktree before it is removed — start_head (the Issue's analysis.md as the
    session saw it) plus what the session wrote: what the engine's next step would have said of the answer. Not under
    srt (the engine's run is): the plugin's own script, reading two spec files; -B writes no bytecode."""
    script = runnermod.PLUGIN_SCRIPTS.get(check)
    if script is None or not plugin_root:
        return {"check": check, "result": "cannot-judge", "lines": [f"no plugin script for {check}"]}
    path = os.path.join(plugin_root, runnermod.SCRIPTS_REL, script)
    try:
        p = subprocess.run([sys.executable, "-I", "-B", path, "--issue", str(issue)], cwd=os.path.realpath(wt),
                           env=dict(environ), capture_output=True, timeout=WRITER_CHECK_TIMEOUT_S)
        code, lines = p.returncode, (p.stdout + p.stderr).decode("utf-8", "replace").splitlines()
    except (OSError, subprocess.SubprocessError) as e:
        code, lines = acparse.EXIT_CANNOT_JUDGE, [f"{type(e).__name__}: {e}"]
    result = {acparse.EXIT_PASS: "pass", acparse.EXIT_FAIL: "fail"}.get(code, "cannot-judge")
    return {"check": check, "result": result, "lines": [str(x)[:300] for x in lines[:WRITER_CHECK_LINES]]}


def worktree_notes(wt, result):
    """1.2.0 R5: {"given", "kept", "dropped": [why, …]} of the `notes` a replayed session returned, checked as
    worknotes.check checks them at HEAD — here on the files of its worktree (start_head and what the session wrote;
    the engine commits a judge's outputs before it checks). A link or a non-file is not read."""
    root = os.path.realpath(wt)

    def read(path):
        full = os.path.join(root, path)
        if not _inside(full, root) or os.path.islink(full) or not os.path.isfile(full):
            return None
        with open(full, "rb") as f:
            data = f.read()
        return hashlib.sha1(data).hexdigest(), data                # an id for the check only: nothing compares it
    notes = worknotes.parse(result)
    got = worknotes.check(notes, read)
    return {"given": len(notes), "kept": len(got["kept"]),
            "dropped": [d["why"] for d in got["dropped"]][:NOTES_DROPPED_SHOWN]}


def _resumable(row):
    st = str(row.get("status") or "")
    return st.startswith(RESUMABLE_PREFIX) or st in (STATUS_QUOTA, STATUS_RUNNING, STATUS_INTERRUPTED) \
        or bool(row.get("leftover_worktree"))


class Interrupted(BaseException):
    """1.2.0 RR1: a signal of INTERRUPT_SIGNALS reached a replay / evalset run (raised from the handler in the main
    thread, so the running session's or engine's `finally` stops its process group — driver.Interrupted's way)."""

    def __init__(self, signum):
        super().__init__(signum)
        self.signum = signum


@contextlib.contextmanager
def interruptible():
    """1.2.0 RR1: handlers that raise Interrupted once (later signals are ignored while the cleanup runs); main thread
    only; a signal ignored at the start (nohup's SIGHUP) stays ignored (driver._interruptible's rule)."""
    if threading.current_thread() is not threading.main_thread():
        yield
        return
    seen = []

    def handler(signum, frame):
        if seen:
            return
        seen.append(signum)
        raise Interrupted(signum)
    old = {}
    try:
        for sig in INTERRUPT_SIGNALS:
            if signal.getsignal(sig) is not signal.SIG_IGN:
                old[sig] = signal.signal(sig, handler)
        yield
    finally:
        for sig, h in old.items():
            signal.signal(sig, h)


def _unwritten(row):
    """1.2.0 RR1: a run.json row the run never wrote the end of (pending or running) — its session's replay.json, when
    there, is newer."""
    return row.get("status") in (NOT_STARTED_PENDING, STATUS_RUNNING)


def lock_run(run_dir, what):
    """1.2.0 RR1: hold `<run_dir>/run.lock` (flock, non-blocking) → the fd to close at the end. ReplayError when another
    process holds it. The fd is not inherited (PEP 446): only this process holds the lock."""
    fd = os.open(os.path.join(run_dir, RUN_LOCK), os.O_RDWR | os.O_CREAT, 0o644)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        os.close(fd)
        raise ReplayError(f"{what} is running in another process ({RUN_LOCK} held) — wait for it or stop it") from None
    return fd


def write_json_atomic(path, obj):
    """1.2.0 RR1: run.json written whole or not at all (a kill mid-write leaves the previous one)."""
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, indent=1)
        f.write("\n")
    os.replace(tmp, path)


def quota_stop(sres):
    """The reset time (epoch seconds) when a replayed session ended on the account's usage limit — the engine's own
    reading (session.quota_reset_at; results._session_end: not completed, not budget / wall clock / no output → infra
    quota); else None."""
    q = getattr(sres, "quota_reset_at", None)
    ended = results._session_end({"end": sres.end}, q)
    return q if ended is not None and ended.detail == codes.InfraReason.QUOTA.value else None


def _iso(epoch):
    try:
        return datetime.datetime.fromtimestamp(float(epoch), datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    except (TypeError, ValueError, OverflowError, OSError):
        return str(epoch)


def _set_aside(sdir):
    """A session folder of an earlier attempt (a session that will run again) → <n>.attempt-<k>, kept as evidence;
    compare reads sessions/<n> only."""
    if not os.path.lexists(sdir):
        return None
    k = 1
    while os.path.lexists(f"{sdir}.attempt-{k}"):
        k += 1
    os.rename(sdir, f"{sdir}.attempt-{k}")
    return f"{sdir}.attempt-{k}"


DISCLOSURE_DIFFERENCE = ("disclosure: computed today over merge-base(base_sha, start_head)..start_head with this "
                         "engine's policy.disclosure and the base's settings — owners, reproduction and cost unknown, "
                         "declared = the recorded done_gate.disclosure.declared (nothing when the session ran with the "
                         "switch off); complexity measured today with this engine's rule")


FINDINGS_DIFFERENCE = ("open findings: computed today with this engine's rule (leader.open_findings) from the Issue's "
                       "review attempts up to the recorded step table; changed_paths over merge-base(base_sha, "
                       "start_head)..start_head")


def analysis_of(checkout, brief, issue, environ=None):
    """1.2.0 R7: the Issue's docs/specs/<N>/analysis.md at the session's start_head, parsed as the engine of stage 3+
    parses it for {{design-sections}} (driver._design_analysis) — None when it is not there or does not parse."""
    rel = defaults.SPECS_DIR.replace("{issue}", str(issue)) + "/analysis.md"
    p = _git(checkout, "show", f"{brief.get('start_head')}:{rel}", environ=environ, check=False)
    if p.returncode != 0:
        return None
    try:
        return acparse.parse_analysis(p.stdout.decode("utf-8", "replace"), stage=3)
    except acparse.AcError:
        return None


def chained_analysis_of(run_dir, item):
    """1.2.0 L5 (replay_variants.CHAINABLE): {"from", "analysis", "error"} for a recorded leader session `item` — the
    analysis.md the latest session of the same Issue in the replay run `run_dir` wrote whose brief declares it as an
    output (the analyze step — by the path, no step name; recorded before the leader's own, finished `done`), parsed as the engine of stage 3+ parses it with stage-select on
    (acparse stage_select). analysis None with the reason when there is none or it does not parse."""
    rep = _read_json(os.path.join(run_dir, "run.json")) or {}
    rel = defaults.SPECS_DIR.replace("{issue}", str(item["issue"])) + "/analysis.md"
    best = None
    for row in rep.get("sessions") or ():
        src = row.get("source")
        if row.get("status") != "done" or not isinstance(src, str):
            continue
        b = _read_json(os.path.join(src, "brief.json")) or {}
        if rel not in (b.get("outputs") or ()):
            continue
        same = os.path.realpath(os.path.dirname(os.path.dirname(os.path.dirname(src)))) == \
            os.path.realpath(_issue_dir(item))                                  # <issue>/runs/<step>/<n>
        if not same or _leader_part(b) is not None:
            continue
        at = b.get("created_at") or ""
        if at <= (item.get("created_at") or "") and (best is None or at > best[0]):
            best = (at, row)
    if best is None:
        return {"from": None, "analysis": None, "error": "no finished analyze session of this Issue before the gate"}
    row = best[1]
    path = os.path.join(run_dir, "sessions", str(row.get("n")), "outputs", rel)
    try:
        with open(path, encoding="utf-8") as f:
            text = f.read()
    except OSError:
        return {"from": row.get("id"), "analysis": None, "error": f"session {row.get('n')} wrote no {rel}"}
    try:
        an = acparse.parse_analysis(text, stage=3, stage_select=True)
    except acparse.AcError as e:
        return {"from": row.get("id"), "analysis": None, "error": f"{rel} does not parse: {e}"[:300]}
    keep = {k: an.get(k) for k in ("type", "size", "changes", "surfaces")}
    keep["surfaces"] = list(keep["surfaces"]) if keep["surfaces"] else None
    return {"from": row.get("id"), "analysis": keep, "error": None}


def method_facts_of(checkout, brief, environ=None):
    """1.2.0 R8b (variant methods): history.method_facts of the record's base_sha in the checkout — its tree and its
    manifests' blobs, as driver._methods_text reads them (history.method_facts_at), and the checkout's tag names
    today (the record does not keep them). A git failure is unknown (None), never a stop."""
    base = brief.get("base_sha") or ""
    p = _git(checkout, "ls-tree", "-r", "--name-only", "-z", "--full-tree", base, environ=environ, check=False)
    paths = [x for x in p.stdout.decode("utf-8", "surrogateescape").split("\0") if x] if p.returncode == 0 else None
    t = _git(checkout, "tag", "--list", environ=environ, check=False)
    tags = [x for x in t.stdout.decode("utf-8", "replace").splitlines() if x] if t.returncode == 0 else None

    def read(path):
        q = _git(checkout, "show", f"{base}:{path}", environ=environ, check=False)
        if q.returncode != 0 or len(q.stdout) > history.METHOD_MANIFEST_BYTES:
            return None
        return q.stdout.decode("utf-8", "replace")
    return history.method_facts(paths, tags, read)


def evidence_of(checkout, brief, config, environ=None):
    """1.3.0 E1 (variant evidence-facts): runner.evidence_facts_at of the record's base_sha in the checkout (its tree,
    its package.json / turbo.json blobs) with the settings the replay uses; e2e-evidence off. A git failure reads as an
    empty tree."""
    base = brief.get("base_sha") or ""
    p = _git(checkout, "ls-tree", "-r", "--name-only", "-z", "--full-tree", base, environ=environ, check=False)
    paths = [x for x in p.stdout.decode("utf-8", "surrogateescape").split("\0") if x] if p.returncode == 0 else []

    def read(path):
        q = _git(checkout, "show", f"{base}:{path}", environ=environ, check=False)
        return q.stdout.decode("utf-8", "replace") if q.returncode == 0 and len(q.stdout) <= 1024 * 1024 else None
    return runnermod.evidence_facts_at(config, paths, read, False)


def knowledge_of(item, checkout, brief, in_dir, environ=None):
    """1.3.0 K1-10: the variant `knowledge`'s search result for one recorded session (knowingest.replay_result) — the
    store of this engine home as of the session's start; its issue.md from the session's in/, the named docs/specs
    documents at its start head in the checkout (read only). None: nothing to give (the variant skips it)."""
    head = brief.get("start_head")
    issue = item["issue"]

    def read_doc(name):
        if name == "issue":
            try:
                with open(os.path.join(in_dir, codes.InFile.ISSUE.value), encoding="utf-8", errors="replace") as f:
                    return f.read()
            except OSError:
                return None
        if not head:
            return None
        try:
            return gitops.read_only(checkout, ["show", f"{head}:docs/specs/{issue}/{name}.md"]).decode(
                "utf-8", errors="replace")
        except gitops.GitError:
            return None
    situation = (_read_json(os.path.join(in_dir, leadermod._INPUT_FILE)) or {}).get("situation")
    return knowingest.replay_result(pathsmod.engine_home(environ or os.environ), item["repo"], issue, brief, read_doc,
                                    situation)


def with_knowledge_used(result_schema):
    """1.5.0 sw1 (variant knowledge-usage, replay_variants.NEEDS_KNOWLEDGE_USED): the session's result schema (object) with `knowledge_used` — what results.result_schema(…, knowledge_used=True)
    adds (last). VariantError when it has one already (recorded with the switch on: the control's input would be the
    variant's)."""
    props = (result_schema or {}).get("properties")
    if not isinstance(props, dict):
        raise replay_variants.VariantError(f"{replay_variants.KNOWLEDGE_USAGE}: the result schema is not an object "
                                           "schema")
    if results.KNOWLEDGE_USED_PROPERTY in props:
        raise replay_variants.VariantError(f"{replay_variants.KNOWLEDGE_USAGE}: the recorded result schema has "
                                           "`knowledge_used` already")
    out = dict(result_schema)
    out["properties"] = dict(props)
    out["properties"][results.KNOWLEDGE_USED_PROPERTY] = json.loads(json.dumps(results.KNOWLEDGE_USED_SCHEMA))
    return out


def triggers_of(item, brief, in_dir, environ=None):
    """1.5.0 sw1 (variant knowledge-triggers): the triggers result driver._knowledge_triggers would have put at the end
    of the recorded session's in/failure-summary.md — knowingest.replay_triggers over the store of this engine home as
    of the session's start (no later Issue, not its own) and the recorded summary text. The failed run's command line
    is not rebuilt: a command matches only where the summary text names it. None: no summary, no store."""
    try:
        with open(os.path.join(in_dir, codes.InFile.FAILURE_SUMMARY.value), encoding="utf-8", errors="replace") as f:
            summary = f.read()
    except OSError:
        return None
    return knowingest.replay_triggers(pathsmod.engine_home(environ or os.environ), item["repo"], item["issue"], brief,
                                      summary)


def health_of(item, checkout, brief, in_dir, environ=None):
    """1.4.0 H1-12 (variant health): {"plan", "done"} — what driver._health_plan / _health_done would have given
    the recorded plan / done gate, measured again in the checkout (read only) as of that time: the record's base_sha
    (healthscan.measure_commit: its own window, no review signal), for a done gate also its start head and the
    paths changed between them; the trend from this engine home's snapshots of commits no later than the base, the
    base itself the newest. The paths the Issue names: in/issue.md and docs/specs/<N>/analysis.md at the start head.
    A failure gives None for that gate (the variant skips it, as the engine gives nothing)."""
    out = {"plan": None, "done": None}
    situation = (_read_json(os.path.join(in_dir, leadermod._INPUT_FILE)) or {}).get("situation")
    base, head = brief.get("base_sha") or "", brief.get("start_head") or ""
    try:
        rule = healthmod.load_rule()
        day = gitops.read_only(checkout, ["show", "-s", "--format=%cs", base]).decode("utf-8").strip()
        when = datetime.datetime.strptime(day, "%Y-%m-%d").replace(hour=23, minute=59, second=59,
                                                                   tzinfo=datetime.timezone.utc)
        snap = healthscan.measure_commit(checkout, item["repo"], base, environ, rule, now=when)
        if situation == codes.StopReason.PLAN_GATE.value:
            rows = [r for r in healthscan.index_rows(pathsmod.engine_home(environ or os.environ), item["repo"])
                    if r["date"] <= snap["date"] and r["sha"] != snap["sha"]] + [healthmod.index_row(snap)]
            text = []
            try:
                with open(os.path.join(in_dir, codes.InFile.ISSUE.value), encoding="utf-8", errors="replace") as f:
                    text.append(f.read())
            except OSError:
                pass
            if head:
                try:
                    text.append(gitops.read_only(checkout, ["show", f"{head}:docs/specs/{item['issue']}/analysis.md"])
                                .decode("utf-8", errors="replace"))
                except gitops.GitError:
                    pass
            out["plan"] = healthmod.plan_facts(snap, healthmod.trend(rows, rule),
                                               knowingest.paths_in_text("\n".join(text)), rule)
        elif situation == codes.StopReason.DONE_GATE.value and head:
            now = healthscan.measure_commit(checkout, item["repo"], head, environ, rule, now=when)
            out["done"] = healthmod.done_facts(snap, now, healthscan.changed_paths(checkout, base, head, environ),
                                               rule)
    except (healthscan.HealthScanError, healthmod.HealthError, gitops.GitError, ValueError, OSError):
        pass
    return out


def open_findings_of(item, checkout, brief, leader_input, environ=None):
    """1.2.0 L8 (variant open-findings): {"open_findings", "changed_paths", "md"} of a recorded done-gate session — the
    review steps of its `done_gate.reviews`, their attempts 1..the step table's count at that time (result.json, facts
    outcome) and the human dismissals of the record's state, through leader.open_findings; ids O1…On in order (no
    recorded input had any). Read only."""
    inp = leader_input if isinstance(leader_input, dict) else {}
    gate = inp.get("done_gate") if isinstance(inp.get("done_gate"), dict) else {}
    counts = {s.get("id"): s.get("attempts") or 0 for s in inp.get("steps") or () if isinstance(s, dict)}
    issue_dir = _issue_dir(item)
    state = _read_json(os.path.join(issue_dir, "state.json")) or {}
    dismissed = {}
    for d in state.get("dismissed") or ():
        if isinstance(d, dict):
            dismissed.setdefault(d.get("step"), set()).add(d.get("attempt"))
    reviews = []
    for rv in gate.get("reviews") or ():
        if not isinstance(rv, dict) or not counts.get(rv.get("step")):
            continue
        sid, atts = rv["step"], []
        for n in range(1, counts[sid] + 1):
            folder = os.path.join(issue_dir, "runs", sid, str(n))
            res, fx = _read_json(os.path.join(folder, "result.json")), _read_json(os.path.join(folder, "facts.json"))
            ok = n == counts[sid] or ((fx or {}).get("outcome") or {}).get("status") == codes.StepStatus.DONE.value
            atts.append((n, res if isinstance(res, dict) else None, ok))
        reviews.append(dict({"step": sid, "role": rv.get("role"), "attempts": atts, "dismissed": dismissed.get(sid, set())},
                            **({"reused_from": rv["reused_from"]} if rv.get("reused_from") else {})))
    items = leadermod.open_findings(reviews)
    ids = leadermod._assign(leadermod._finding_keys(items), {}, leadermod.OPEN_FINDING_PREFIX)
    items = [dict({"id": i}, **o) for i, o in zip(ids, items)]
    changed = []
    if items:
        head = brief["start_head"]
        base = _git(checkout, "merge-base", brief["base_sha"], head, environ=environ).stdout.decode().strip()
        rows = gitops.parse_name_status(_git(checkout, *gitops.NAME_STATUS_ARGS, base, head,
                                             environ=environ).stdout.decode("utf-8", "surrogateescape"))
        changed = sorted({p for _, p, _ in rows} | {f for _, _, f in rows if f})
    return {"open_findings": items, "changed_paths": changed, "md": leadermod.open_findings_md(items)}


def _rerun_reason(issue_dir, step, attempt):
    """(rerun_reason, rerun_detail) the Issue's log.jsonl recorded at one attempt's start (1.1.0+), else (None, {})."""
    try:
        with open(os.path.join(issue_dir, "log.jsonl"), encoding="utf-8", errors="surrogateescape") as f:
            for line in f:
                try:
                    ev = json.loads(line)
                except ValueError:
                    continue
                if (isinstance(ev, dict) and ev.get("event") == codes.LogEvent.ATTEMPT_START.value
                        and ev.get("step") == step and ev.get("attempt") == attempt):
                    data = ev.get("data") or {}
                    return data.get("rerun_reason"), data.get("rerun_detail") or {}
    except OSError:
        return None, {}
    return None, {}


def _text_of(path):
    try:
        with open(path, "rb") as f:
            return f.read().decode("utf-8", "surrogateescape")       # as store.write_in_file wrote it
    except OSError:
        return None


def delta_of(item, checkout, brief, environ=None):
    """1.2.0 L9 (variant delta-review): {"delta", "files"} — the brief's `delta` and the texts of
    reviewreuse.DELTA_FILES a recorded review session that ran again after a pass (plan item `after_pass`) gets from
    the engine with features.delta-review on (driver._delta_review), or {"skip": why} where the engine runs the whole
    review. Its reason: the attempt-start `rerun_reason` of the record (reviewreuse.DELTA_REASONS); a record before
    1.1.0's reasons: not a return, the pass's checks, role and base, read as change-in-scope; engine-input-changed of
    leader-decision.md whose copies show answers appended only (an engine before 1.1.12): change-in-scope, as today's
    decide reads it (rule 4 → rule 5) — `assumed` names the reason that was read so. The interdiff from the
    checkout (gitops.REVIEW_DIFF_ARGS from the pass's start_head), small against the recorded in/review.diff; the step
    attempts between the pass and this session (brief created_at) from the records; the answers from the two recorded
    copies of in/leader-decision.md. Read only."""
    m = item.get("after_pass")
    if not m:
        return {"skip": "not a review that ran again after a pass"}
    idir, step, n = _issue_dir(item), brief.get("step"), brief.get("attempt")
    pdir = os.path.join(idir, "runs", step, str(m))
    pbrief = _read_json(os.path.join(pdir, "brief.json")) or {}
    frm, head = pbrief.get("start_head"), brief.get("start_head")
    if not frm or not head:
        return {"skip": "the pass or the session has no start_head"}
    L = codes.InFile.LEADER_DECISION.value
    answers = reviewreuse.answers_since(_text_of(os.path.join(pdir, "in", L)), _text_of(os.path.join(item["dir"], "in", L)))
    reason, detail = _rerun_reason(idir, step, n)
    assumed = None
    if reason == reviewreuse.R_IN_FILE and (detail or {}).get("file") == L and answers is not None:
        assumed, reason = reason, reviewreuse.R_SCOPE
    elif reason is None:
        if brief.get("outputs"):
            return {"skip": f"a review with outputs ({reviewreuse.R_OUTPUTS}): a whole review"}
        if brief.get("returned"):
            return {"skip": f"recorded as a return ({reviewreuse.R_RETURNED}): a whole review"}
        if (pbrief.get("role"), list(pbrief.get("checks") or ()), pbrief.get("base_sha")) != (
                brief.get("role"), list(brief.get("checks") or ()), brief.get("base_sha")):
            return {"skip": f"another role, checks or base than the pass ({reviewreuse.R_SAME} / {reviewreuse.R_BASE})"}
        assumed, reason = "none recorded", reviewreuse.R_SCOPE
    if reason not in reviewreuse.DELTA_REASONS:
        return {"skip": f"the engine ran it again for {reason}: a whole review"}
    try:
        inter = _git(checkout, *gitops.REVIEW_DIFF_ARGS, f"{frm}..{head}", environ=environ).stdout.decode(
            "utf-8", "surrogateescape")
        whole = _text_of(os.path.join(item["dir"], "in", codes.InFile.REVIEW_DIFF.value))
        if whole is None:
            whole = _git(checkout, *gitops.REVIEW_DIFF_ARGS, f"{brief.get('base_sha')}..{head}",
                         environ=environ).stdout.decode("utf-8", "surrogateescape")
        if not reviewreuse.delta_small(inter, whole):
            return {"skip": "interdiff-not-small: the engine runs the whole review"}
        rows = gitops.parse_name_status(_git(checkout, *gitops.NAME_STATUS_ARGS, frm, head, environ=environ)
                                        .stdout.decode("utf-8", "surrogateescape"))
    except (ReplayError, gitops.GitError) as e:
        return {"skip": f"git: {e}"[:300]}
    since, until = pbrief.get("created_at") or "", brief.get("created_at") or ""
    work = []
    for rel, folder in _session_folders(idir):
        parts = rel.split("/")
        if parts[0] != "runs" or parts[1] == step:
            continue
        b = _read_json(os.path.join(folder, "brief.json")) or {}
        at = b.get("created_at") or ""
        if b.get("kind") != codes.StepKind.ROLE.value or not since or not since <= at <= until:
            continue
        fx = _read_json(os.path.join(folder, "facts.json"))
        got = sorted({r["path"] for r in (fx.get("attempt_files") if isinstance(fx, dict) else None) or ()
                      if isinstance(r, dict) and isinstance(r.get("path"), str)})
        if got:
            work.append({"step": parts[1], "attempt": int(parts[2]), "paths": got})
    d = {"from_attempt": m, "from_head": frm, "reason": reason}
    res = _read_json(os.path.join(pdir, "result.json"))
    return {"delta": d, **({"assumed": assumed} if assumed else {}), "files": dict(zip(reviewreuse.DELTA_FILES, (
        inter, reviewreuse.previous_result_text(m, frm, res if isinstance(res, dict) else None),
        reviewreuse.changed_since_md(d, head, rows, work, answers))))}


def disclosure_summary(checkout, brief, leader_input, config, issue, environ=None, repo=None, loosening=False,
                       comments=False):
    """1.2.0 D4 (variant disclosure-on): policy.disclosure.summary of a recorded done-gate session's branch, as the
    engine with features.disclosure on would give it — the report of the last developer step with an attempt (the
    leader input's `steps`), computed today (DISCLOSURE_DIFFERENCE). No such step → missing; git or the policy
    failing → a failed report (the session still runs, as the engine's would). 1.2.0 D5: with the report's
    `complexity` — complexity.row of the same patch for `repo` (owner/name), as driver._disclosure_report gives it —
    with its D5-extension `reach` (codequery.word_hits over the checkout at the session's start_head).
    1.2.0 B2: `loosening` (variant allow-config-change) — Context.loosening, as the engine with that switch on computes
    it (config-loosening). DC1b: `declared` = recorded_declared(leader_input) — a session recorded with the switch on
    is compared with what its developer declared (not_found / not_computed and their `reason` by today's
    cross_check, as the PR and the leader read them); one recorded with it off declares nothing, as before.
    1.3.0 C1: `comments` (variant code-comments) — the report's `comments` row (comments.row of the same patch, as
    driver._disclosure_report records it) and the summary with it (features.code-comments in effect). A role session
    (no leader input — review-design) is computed too, its report labelled with the session's own step and attempt:
    only its comments row is read (the review's brief fact).
    1.3.0 C2: `test_files_exempt` as the engine sets it — features.test-files-not-irreversible of `config`."""
    work = [s for s in (leader_input or {}).get("steps") or () if isinstance(s, dict)
            and s.get("kind") == codes.StepKind.ROLE.value and s.get("attempts")
            and roles.role_class(s.get("name")) == codes.RoleClass.WORK.value]
    if work:
        step, attempt = work[-1]["id"], work[-1]["attempts"]
    elif comments and leader_input is None and brief.get("step") and brief.get("attempt"):
        step, attempt = brief["step"], brief["attempt"]
    else:
        return disclosure.summary(None)
    try:
        head = brief["start_head"]
        base = _git(checkout, "merge-base", brief["base_sha"], head, environ=environ).stdout.decode().strip()
        rows = gitops.parse_name_status(_git(checkout, *gitops.NAME_STATUS_ARGS, base, head,
                                             environ=environ).stdout.decode("utf-8", "surrogateescape"))
        diff = _git(checkout, "diff", "--no-ext-diff", "--no-textconv", "--no-color", "-M", "--ignore-submodules=none",
                    base, head, environ=environ).stdout.decode("utf-8", "surrogateescape")
        settings = repoconfig.RepoConfig(config) if config is not None else None
        ctx = disclosure.Context(settings=settings, issue=issue, extended=True,       # the switch on: test-extended
                                 loosening=bool(loosening),
                                 test_files_exempt=features.enabled(config, judgment.TEST_FILES_NOT_IRREVERSIBLE))
        cx = complexitymod.row(diff, lambda p: disclosure.is_test(p, ctx), repo,             # 1.2.0 D5 (+ reach)
                               hits=lambda names: codequery.word_hits(checkout, head, names,
                                                                      os.environ if environ is None else environ))
        cm = commentsmod.row(diff, lambda p: disclosure.is_test(p, ctx), repo) if comments else None   # 1.3.0 C1
        rep = disclosure.report(disclosure.parse(rows, diff), ctx, issue=issue, step=step, attempt=attempt,
                                base=base, head=head, declared=recorded_declared(leader_input), complexity=cx,
                                comments=cm)
    except Exception as e:  # noqa: BLE001 — as driver._record_disclosure: a failed computation is recorded, not raised
        rep = disclosure.failed(issue=issue, step=step, attempt=attempt, error=e)
    return disclosure.summary(rep, comments=comments)


def recorded_declared(leader_input):
    """DC1b: the declarations a recorded done-gate input carries (done_gate.disclosure.declared — the summary's
    entries: kind, what, why, evidence clipped, paths) as policy.disclosure.report's `declared`; [] when the session
    had no disclosure summary (the switch off) or no such list."""
    dg = (leader_input or {}).get("done_gate") if isinstance(leader_input, dict) else None
    summ = dg.get("disclosure") if isinstance(dg, dict) else None
    got = summ.get("declared") if isinstance(summ, dict) else None
    return [d for d in got or () if isinstance(d, dict) and isinstance(d.get("kind"), str)]


def _issue_dir(item):
    return item["dir"][:-len(item["folder"]) - 1]


def _expected(item):
    """The cost a session is expected to take: its recorded cost × COST_FACTOR (no recorded cost: its budget cap)."""
    c = item.get("cost_usd")
    if c is None:
        return float(item.get("max_budget_usd") or 0.0)
    return c * COST_FACTOR


def _now():
    return datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _plugin_version(plugin_root):
    try:
        with open(os.path.join(plugin_root or "", ".claude-plugin", "plugin.json"), encoding="utf-8") as f:
            return json.load(f).get("version")
    except (OSError, ValueError, AttributeError):
        return None


# --- compare (§4.3) --------------------------------------------------------------------------------------------

LINE_WINDOW = 10
"""A major finding of the original is reproduced by a replay finding on the same file within ±LINE_WINDOW lines (a
finding without a line: the same file)."""
MAJOR = (codes.Severity.BLOCKER.value, codes.Severity.MAJOR.value)
PASS_VERDICT = 0.95
PASS_AC = 0.95
PASS_RECALL = 0.90
PASS_DISCOVERIES = 0.8
PASS_JACCARD = 0.8
_PATH_REF = re.compile(r"(?<![\w/.-])((?:[\w.-]+/)+[\w.-]+\.[A-Za-z0-9]+)")


def _decision(kind, result):
    """What the session wrote it decided (raw): a leader's answer (+ the step of a rerun), a judge's verdict, a
    writer's status."""
    r = result if isinstance(result, dict) else {}
    if kind == KIND_LEADER:
        a = r.get("answer")
        return f"{a}:{r.get('step')}" if a == codes.LeaderAnswer.RERUN.value else a
    if kind == KIND_JUDGE:
        return r.get("verdict")
    return r.get("status")


_ENGINE_BLOCK = (codes.CheckFailedReason.REQUIRED_CHECK_FAIL.value, codes.CheckFailedReason.VERDICT_BLOCK.value)


def effective(kind, result, brief=None, facts=None):
    """What the engine does with a session's result — the decision compare counts. A judge: results.review_rules
    (the engine's own rules 5–6) on the recorded brief's checks / rule_checks and the recorded attempt's facts
    (changed_files): `pass`, `block` (a required check that fails is a block whatever `verdict` says), `blocked`
    (status), or `output-format:<detail>` (the engine would ask again). No brief: the result's own check ids.
    A leader or a writer: its raw decision (_decision)."""
    if kind != KIND_JUDGE:
        return _decision(kind, result)
    if not isinstance(result, dict):
        return None
    if result.get("status") == codes.ResultStatus.BLOCKED.value:
        return codes.ResultStatus.BLOCKED.value
    b = brief if isinstance(brief, dict) else {}
    required = b.get("checks")
    if not isinstance(required, list):
        required = [c.get("id") for c in result.get("checks") or [] if isinstance(c, dict)]
    try:
        got = results.review_rules(b.get("issue"), required, b.get("rule_checks"), result,
                                   facts if isinstance(facts, dict) else {}, b.get("binary_files") or ())   # 1.4.3
    except (KeyError, TypeError, AttributeError):       # not schema-valid: the engine's result-schema
        return f"{codes.FailureCode.OUTPUT_FORMAT.value}:{codes.OutputFormatReason.RESULT_SCHEMA.value}"
    if got is None:
        return codes.Verdict.PASS.value
    code, detail, _ = got
    return codes.Verdict.BLOCK.value if code == codes.FailureCode.CHECK_FAILED.value else f"{code}:{detail}"


def recorded_effective(kind, facts):
    """A judge's effective decision as the engine recorded it (facts.json `outcome`), or None (no outcome, an
    outcome without a failure code that is not done — an older engine —, not a judge): done → pass, check-failed
    required-check-fail / verdict-block → block, blocked → blocked, any other failure → `<code>:<detail>`."""
    o = (facts or {}).get("outcome") if isinstance(facts, dict) else None
    if kind != KIND_JUDGE or not isinstance(o, dict):
        return None
    code, detail, status = o.get("code"), o.get("detail"), o.get("status")
    if code == codes.FailureCode.CHECK_FAILED.value and detail in _ENGINE_BLOCK:
        return codes.Verdict.BLOCK.value
    if code:
        return f"{code}:{detail}"
    if status == codes.StepStatus.DONE.value:
        return codes.Verdict.PASS.value
    if status == codes.ResultStatus.BLOCKED.value:
        return codes.ResultStatus.BLOCKED.value
    return None


def _ac_map(result):
    out = {}
    for v in (result or {}).get("ac_verdicts") or []:
        if isinstance(v, dict) and "ac" in v:
            out[v["ac"]] = v.get("status")
    return out


def _majors(result):
    return [f for f in (result or {}).get("findings") or []
            if isinstance(f, dict) and f.get("severity") in MAJOR and isinstance(f.get("file"), str)]


def finding_hit(f, others):
    """True when `others` has a finding on f's file within ±LINE_WINDOW lines (no line on either side: same file)."""
    for g in others:
        if not isinstance(g, dict) or g.get("file") != f["file"]:
            continue
        a, b = f.get("line"), g.get("line")
        if not isinstance(a, int) or not isinstance(b, int) or abs(a - b) <= LINE_WINDOW:
            return True
    return False


def path_refs(text):
    return {m.group(1).lstrip("./") for m in _PATH_REF.finditer(text or "")}


def jaccard(a, b):
    a, b = set(a), set(b)
    return 1.0 if not a and not b else len(a & b) / len(a | b)


def _ac_ids(text, rel=None):
    """The AC ids of a writer output: an analysis' own ACs; 1.5.8 R3: of a writer seat's document (`rel` its file
    name, _WRITER_REF_FILES — test-cases.md) the ids its cases reference (acparse.parse_test_case_refs) — None when it
    is neither or does not parse."""
    if rel is not None and rel in _WRITER_REF_FILES:
        try:
            return sorted(acparse.parse_test_case_refs(text))
        except Exception:      # an unparseable AC-like token (the check fails it too)
            return None
    for stage in (codes.STAGE4, 2):
        try:
            return sorted(acparse.parse_analysis(text, stage=stage)["acs"])
        except acparse.AcError:
            continue
        except Exception:      # a writer output that is no analysis at all
            return None
    return None


_WRITER_REF_FILES = frozenset(os.path.basename(f) for f in defaults.LOCAL_WRITER_OUTPUTS.values())
"""1.5.8 R3: the file names of the writer seats' documents (defaults.LOCAL_WRITER_OUTPUTS: test-cases.md) — compare's
AC set of such an output is the AC ids its cases reference, as its check reads them."""


def compare_session(kind, base, other, base_outputs=None, other_outputs=None, brief=None, facts=None,
                    base_effective=None, other_brief=None):
    """The §4.3 numbers of one session: `base` = the reference result (the original, or the control run's),
    `other` = the replayed one. Outputs: {relative path: text} of a writer. `decision` / `same`: the engine's
    effective decisions (effective, on the original's `brief` and `facts`; `base_effective`: the original's as the
    engine recorded it — recorded_effective — when there is one); `raw` / `same_raw`: what the sessions wrote.
    `other_brief` (1.2.0 W0): the replayed session's own brief when its variant changed `checks` (role-text-v2)."""
    raw = [_decision(kind, base), _decision(kind, other)]
    dec = [base_effective if base_effective is not None else effective(kind, base, brief, facts),
           effective(kind, other, other_brief if other_brief is not None else brief, facts)]
    m = {"decision": dec, "raw": raw, "other_missing": not isinstance(other, dict)}
    m["same"] = isinstance(other, dict) and dec[0] == dec[1]
    m["same_raw"] = isinstance(other, dict) and raw[0] == raw[1]
    ba, oa = _ac_map(base), _ac_map(other)
    if ba:
        m["ac"] = [sum(1 for k, v in ba.items() if oa.get(k) == v), len(ba)]
    majors = _majors(base)
    if majors:
        others = (other or {}).get("findings") or []
        m["major"] = [sum(1 for f in majors if finding_hit(f, others)), len(majors)]
    bd = len((base or {}).get("discoveries") or [])
    od = len((other or {}).get("discoveries") or [])
    m["discoveries"] = [od, bd]
    if base_outputs:
        w = {}
        for rel, text in sorted(base_outputs.items()):
            got = (other_outputs or {}).get(rel)
            e = {"present": got is not None}
            ids = _ac_ids(text, os.path.basename(rel))
            if ids is not None:
                e["ac_ids"] = [ids, _ac_ids(got, os.path.basename(rel)) if got is not None else None]
                e["ac_same"] = got is not None and e["ac_ids"][0] == e["ac_ids"][1]
            else:
                e["jaccard"] = round(jaccard(path_refs(text), path_refs(got)), 4) if got is not None else 0.0
            w[rel] = e
        m["outputs"] = w
    return m


def _rate(a, b):
    return None if not b else a / b


def _median(xs):
    xs = [x for x in xs if x is not None]
    return round(statistics.median(xs), 4) if xs else None


def aggregate(rows):
    """Totals of compare_session rows (each with "m", "cost": [base, other], "turns": [base, other])."""
    agg = {"sessions": len(rows)}
    agg["same"] = [sum(1 for r in rows if r["m"]["same"]), len(rows)]
    agg["same_raw"] = [sum(1 for r in rows if r["m"].get("same_raw", r["m"]["same"])), len(rows)]
    for key in ("ac", "major"):
        got = [r["m"][key] for r in rows if key in r["m"]]
        agg[key] = [sum(a for a, _ in got), sum(b for _, b in got)] if got else None
    disc = [r["m"]["discoveries"] for r in rows]
    agg["discoveries"] = [sum(a for a, _ in disc), sum(b for _, b in disc)]
    ac_same = [e["ac_same"] for r in rows for e in (r["m"].get("outputs") or {}).values() if "ac_same" in e]
    jac = [e["jaccard"] for r in rows for e in (r["m"].get("outputs") or {}).values() if "jaccard" in e]
    agg["writer"] = {"ac_set_same": [sum(ac_same), len(ac_same)] if ac_same else None,
                     "jaccard_mean": round(sum(jac) / len(jac), 4) if jac else None,
                     "jaccard_ge": [sum(1 for j in jac if j >= PASS_JACCARD), len(jac)] if jac else None}
    agg["cost_median"] = [_median([r["cost"][0] for r in rows]), _median([r["cost"][1] for r in rows])]
    agg["turns_median"] = [_median([r["turns"][0] for r in rows]), _median([r["turns"][1] for r in rows])]
    agg["missing"] = sum(1 for r in rows if r["m"]["other_missing"])
    return agg


def _load_run(run_dir):
    rep = _read_json(os.path.join(run_dir, "run.json"))
    if not isinstance(rep, dict):
        raise ReplayError(f"{run_dir}: no run.json")
    out = {}
    for row in rep.get("sessions") or []:
        sdir = os.path.join(run_dir, "sessions", str(row.get("n")))
        rj = _read_json(os.path.join(sdir, "replay.json")) or row
        rj["result"] = _read_json(os.path.join(sdir, "result.json"))
        rj["original_result"] = _read_json(os.path.join(sdir, "original-result.json"))
        src = rj.get("source")                       # the recorded session folder (read only): brief.json, facts.json
        rj["source_brief"] = _read_json(os.path.join(src, "brief.json")) if isinstance(src, str) else None
        rj["source_facts"] = _read_json(os.path.join(src, "facts.json")) if isinstance(src, str) else None
        _quota_from_stream(rj, sdir)
        rj["session_dir"] = sdir                     # 1.5.8 R1: its stream, read for the seat table (stream_stats)
        rj["outputs_text"] = _texts(os.path.join(sdir, "outputs"))
        rj["original_outputs_text"] = _texts(os.path.join(sdir, "original-outputs"))
        out[rj.get("source") or row.get("id")] = rj
    return rep, out


def _quota_from_stream(rj, sdir):
    """A run made before the quota status (12-03 D5): a `no-result: error` session whose stream.jsonl has the
    account's usage limit is read as `quota` (quota_stop on session.quota_reset_at of that stream)."""
    if not str(rj.get("status") or "").startswith("no-result") or rj.get("quota_reset_at") is not None:
        return
    try:
        events = streamjson.read_file(os.path.join(sdir, session.STREAM_FILE))
    except OSError:
        return
    q = quota_stop(types.SimpleNamespace(end=rj.get("end"), quota_reset_at=session.quota_reset_at(events)))
    if q is not None:
        rj.update(status=STATUS_QUOTA, quota_reset_at=q, quota_read_from=session.STREAM_FILE)


def _quota(rj):
    return isinstance(rj, dict) and rj.get("status") in (STATUS_QUOTA, NOT_STARTED_QUOTA)


def _texts(root):
    got = {}
    for dirpath, _dirs, files in os.walk(root):
        for f in files:
            p = os.path.join(dirpath, f)
            try:
                with open(p, encoding="utf-8") as fh:
                    got[os.path.relpath(p, root)] = fh.read()
            except (OSError, UnicodeDecodeError):
                continue
    return got


def _ran(rj):
    return isinstance(rj, dict) and str(rj.get("status", "")).split(":")[0] in ("done", "no-result")


def _with_checks(brief, checks):
    """1.2.0 W0: the recorded brief with the `checks` a variant gave the replayed session (replay.json), else as it is."""
    return dict(brief, checks=list(checks)) if isinstance(brief, dict) and isinstance(checks, list) else brief


# --- 1.5.6 L2 A4: the local review seats (§4.3 채택 기준) — per seat and per context band ---------------------------

BANDS = ((32768, "≤32k"), (65536, "≤64k"), (98304, "≤96k"))
"""The context bands of a recorded judge session: the largest prompt one of its turns had (its stream.jsonl,
localprovider.prompt_tokens_max) — what the local window would have had to hold."""
BAND_OVER, BAND_UNKNOWN = ">96k", "unknown"
SEAT_COMPLETION = 0.85          # §4.3 1: valid structured result, no overflow / timeout, of the sessions started
SEAT_BLOCK_AGREE = 0.80         # §4.3 2: of Claude's blocks, blocked too (24/30)
SEAT_WRONG_BLOCK = 0.15         # §4.3 3: of Claude's passes, blocked (≤ 6/40)
SEAT_MEDIAN_MIN, SEAT_P90_MIN = 8, 15     # §4.3 4: minutes
SEAT_FLIPS = 0.10               # §4.3 5: of the repeated sessions, a decision that differs between the runs
SEAT_SKIP_CODES = {localprovider.CODE_SIZE: "size", localprovider.CODE_STEP: "step"}
_TIMEOUT_ENDS = (codes.SessionEnd.WALL_CLOCK.value, codes.SessionEnd.NO_OUTPUT.value)


def band_of(tokens):
    if tokens is None:
        return BAND_UNKNOWN
    for top, name in BANDS:
        if tokens <= top:
            return name
    return BAND_OVER


def _source_prompt_max(src):
    try:
        return localprovider.prompt_tokens_max(streamjson.read_file(os.path.join(src, session.STREAM_FILE)))
    except (OSError, TypeError):
        return None


def _side(decision):
    """pass / block (block or blocked) / None (no decision the engine takes: an output-format ask-again, none)."""
    if decision == codes.Verdict.PASS.value:
        return "pass"
    if decision in (codes.Verdict.BLOCK.value, codes.ResultStatus.BLOCKED.value):
        return "block"
    return None


def _replayed_side(rj):
    """The engine's effective decision of a replayed judge session that ended done, as pass / block / None."""
    if str(rj.get("status") or "") != "done" or not isinstance(rj.get("result"), dict):
        return None
    return _side(effective(KIND_JUDGE, rj["result"], _with_checks(rj.get("source_brief"), rj.get("checks")),
                           rj.get("source_facts")))


def seat_row(src, rj):
    """One judge session of a run for the seat table, or None (not counted: a usage limit, not started, running).
    `orig`: the original's effective decision (recorded_effective, else effective on its result); `replay`: the
    replayed one's (None unless done with a decision); `started` = a session ran (done / no-result); `completed` =
    started with a decision and no stream code; `code` = why a started one did not complete (context-overflow,
    runaway, wall-clock, no-output, invalid — a result the engine would ask again —, or the end); `skip` = size /
    step / other for a session the variant did not start."""
    status = str(rj.get("status") or "")
    if _quota(rj) or status.startswith(RESUMABLE_PREFIX) or status in (STATUS_RUNNING, STATUS_INTERRUPTED):
        return None
    sf = rj.get("source_facts")
    orig_res = rj.get("original_result")
    if orig_res is None and isinstance(src, str):
        orig_res = _read_json(os.path.join(src, "result.json"))
    orig = recorded_effective(KIND_JUDGE, sf) or (effective(KIND_JUDGE, orig_res, rj.get("source_brief"), sf)
                                                  if isinstance(orig_res, dict) else None)
    tokens = _source_prompt_max(src) if isinstance(src, str) else None
    loc = rj.get("local") if isinstance(rj.get("local"), dict) else {}
    row = {"source": src, "step": rj.get("step"), "band": band_of(tokens), "prompt_tokens": tokens,
           "orig": _side(orig), "replay": None, "started": False, "completed": False, "code": None, "skip": None,
           "error": None, "minutes": None,
           "estimate": (rj.get("local_estimate") or {}).get("tokens"),
           "local_prompt_max": loc.get("prompt_tokens_max"),
           "slim": (rj["slim"].get("applied") if isinstance(rj.get("slim"), dict) else None),   # 1.5.7
           "diet": (rj["diet"].get("applied") if isinstance(rj.get("diet"), dict) else None),   # 1.5.8 R1
           "thinking_tokens": None, "repo_read_chars": None}
    if status.startswith("skip"):
        row["skip"] = next((v for k, v in SEAT_SKIP_CODES.items() if k in status), "other")
        return row
    if not _ran(rj):
        row["error"] = status[:200]
        return row
    row["started"] = True
    ss = stream_stats(rj.get("session_dir")) if isinstance(rj.get("session_dir"), str) else None   # 1.5.8 R1
    if ss is not None:
        row["thinking_tokens"], row["repo_read_chars"] = ss["thinking_tokens"], ss["repo_read_chars"]
    d = _num(rj.get("duration_s"))
    row["minutes"] = None if d is None else round(d / 60, 2)
    row["replay"] = _replayed_side(rj)
    if loc.get("code"):
        row["code"] = loc["code"]
    elif rj.get("end") in _TIMEOUT_ENDS:
        row["code"] = rj["end"]
    elif status == "done" and row["replay"] is None:
        row["code"] = "invalid"
    elif status != "done":
        row["code"] = rj.get("end") or "no-result"
    row["completed"] = row["code"] is None and row["replay"] is not None
    return row


def _p90(xs):
    xs = sorted(x for x in xs if x is not None)
    return xs[max(0, -(-9 * len(xs) // 10) - 1)] if xs else None


def seat_aggregate(rows):
    """The §4.3 numbers of some seat rows: started, completed [n, of started], codes {code: n}, block_agree / wrong_pass
    [n, of the completed sessions Claude blocked], wrong_block [n, of the completed ones Claude passed], orig_block
    [Claude's blocks that completed, that started], minutes median / p90 (started), skips {size, step, other},
    errors (the replay's own: refused, error)."""
    st = [r for r in rows if r["started"]]
    done = [r for r in st if r["completed"]]
    ob = [r for r in done if r["orig"] == "block"]
    op = [r for r in done if r["orig"] == "pass"]
    cs = {}
    for r in st:
        if r["code"]:
            cs[r["code"]] = cs.get(r["code"], 0) + 1
    sk = {"size": 0, "step": 0, "other": 0}
    for r in rows:
        if r["skip"]:
            sk[r["skip"]] += 1
    mins = [r["minutes"] for r in st]
    return {"sessions": len(rows), "started": len(st), "completed": [len(done), len(st)], "codes": dict(sorted(cs.items())),
            "overflow": cs.get(localprovider.CODE_OVERFLOW, 0),
            "orig_block": [len(ob), sum(1 for r in st if r["orig"] == "block")],
            "block_agree": [sum(1 for r in ob if r["replay"] == "block"), len(ob)],
            "wrong_pass": [sum(1 for r in ob if r["replay"] == "pass"), len(ob)],
            "wrong_block": [sum(1 for r in op if r["replay"] == "block"), len(op)],
            "minutes_median": _median(mins), "minutes_p90": _p90(mins), "skips": sk,
            "errors": sum(1 for r in rows if r["error"]),
            "thinking_median": _median([r.get("thinking_tokens") for r in st if r.get("thinking_tokens") is not None]),
            "repo_read_median": _median([r.get("repo_read_chars") for r in st
                                         if r.get("repo_read_chars") is not None])}       # 1.5.8 R1


def seat_judge(a):
    """§4.3 1–4 of one seat aggregate: True / False / None (nothing to judge)."""
    c, ag, wb = _rate(*a["completed"]), _rate(*a["block_agree"]), _rate(*a["wrong_block"])
    med, p90 = a["minutes_median"], a["minutes_p90"]
    return {"completion": None if c is None else c >= SEAT_COMPLETION,
            "block_agree": None if ag is None else ag >= SEAT_BLOCK_AGREE,
            "wrong_block": None if wb is None else wb <= SEAT_WRONG_BLOCK,
            "time": None if med is None else med <= SEAT_MEDIAN_MIN and p90 <= SEAT_P90_MIN}


def _seat_groups(rows, key):
    groups = {}
    for r in rows:
        groups.setdefault(key(r), []).append(r)
    return {k: dict(seat_aggregate(v), judge=seat_judge(seat_aggregate(v))) for k, v in sorted(groups.items())}


def seats(sessions):
    """1.5.6 L2 A4: the seat table of a run's judge sessions vs their originals (None when it has none): all, by
    step (seat), by context band, by step × band, and the rows."""
    rows = [r for src, rj in sorted(sessions.items()) if rj.get("kind") == KIND_JUDGE
            for r in [seat_row(src, rj)] if r is not None]
    if not rows:
        return None
    a = seat_aggregate(rows)
    return {"aggregate": dict(a, judge=seat_judge(a)), "by_step": _seat_groups(rows, lambda r: str(r["step"])),
            "by_band": _seat_groups(rows, lambda r: r["band"]),
            "by_step_band": _seat_groups(rows, lambda r: f"{r['step']} · {r['band']}"), "sessions": rows}


def slim_fit(rows, mark="slim"):
    """1.5.7 (variant provider:local+slim-review-diff): over the rows of a run or a dry run (replay.json / dry-run rows)
    that have a local size estimate and a slim mark — the local seat sessions — {"sessions": M, "applied": N (slim
    took something out), "fit_before": with the whole diff, "fit_after": with the slim one (≤ ratio × num_ctx,
    localprovider.size_eligible), "ratio"}; None when no row has both (another variant). 1.5.8 R1: `mark` "diet" —
    the same for provider:local+local-diet (replay_variants.CUTS); the ratio is the rows' (llm.json
    review.size_ratio; a row before it: 0.6). 1.5.10 C3: a part with rule editions (replay_variants.CUT_RULES — the
    diet) also gives `rules`, the editions of its rows (one number, or the sorted list when they differ; a row without
    one: CUT_RULES_BEFORE)."""
    rs = [r for r in rows if isinstance(r, dict) and isinstance(r.get(mark), dict)
          and isinstance(r.get("local_estimate"), dict)]
    if not rs:
        return None

    def fits(est, tokens):
        return tokens is not None and localprovider.size_eligible(tokens, est["num_ctx"], _ratio_of(est))
    ratios = sorted({_ratio_of(r["local_estimate"]) for r in rs})
    out = {"sessions": len(rs), "applied": sum(1 for r in rs if r[mark].get("applied")),
           "ratio": ratios[0] if len(ratios) == 1 else ratios,
           "fit_before": sum(1 for r in rs if fits(r["local_estimate"],
                                                   (r["local_estimate"].get("unslimmed") or {}).get("tokens"))),
           "fit_after": sum(1 for r in rs if fits(r["local_estimate"], r["local_estimate"].get("tokens")))}
    if CUT_PARTS.get(mark) in replay_variants.CUT_RULES:
        eds = sorted({r[mark].get("rules") or replay_variants.CUT_RULES_BEFORE for r in rs})
        out["rules"] = eds[0] if len(eds) == 1 else eds
    return out


CUT_PARTS = {mark: part for part, mark in replay_variants.CUTS.items()}


def rules_mixed(named):
    """1.5.10 C3: {mark: {label: rules}} of the cut parts with rule editions (replay_variants.CUT_RULES — the diet)
    whose runs `named` [(label, sessions)] read other editions, or a run of which read several (slim_fit's list); {}
    when every run that has the part read one and the same. compare: `--against` (labels run / control) and
    `--repeat` (labels the run ids) — their sessions did not all get the same input."""
    out = {}
    for mark, part in CUT_PARTS.items():
        if part not in replay_variants.CUT_RULES:
            continue
        eds = {}
        for label, ss in named:
            f = slim_fit(ss.values(), mark)
            if f is not None:
                eds[label] = f["rules"]
        vals = list(eds.values())
        if len(vals) > 1 and (any(isinstance(v, list) for v in vals) or len(set(vals)) > 1):
            out[mark] = eds
    return out


def _ratio_of(est):
    """1.5.8 R1: the size ratio a row's local_estimate was judged with (a row before 1.5.8: the default)."""
    r = est.get("ratio") if isinstance(est, dict) else None
    return r if isinstance(r, (int, float)) and not isinstance(r, bool) else defaults.LOCAL_REVIEW_SIZE_RATIO


def _ratio_text(r):
    if isinstance(r, list):
        return "/".join(f"{x:g}" for x in r)
    return f"{(defaults.LOCAL_REVIEW_SIZE_RATIO if r is None else r):g}"


def _eds(rules):
    """1.5.10 C3: a rule edition for the Markdown — `2`, or `1/2 섞임` for a run whose rows read several."""
    return f"{'/'.join(map(str, rules))} 섞임" if isinstance(rules, list) else str(rules)


def slim_fit_line(s, mark="slim"):
    """The one line of slim_fit for the dry run and compare's Markdown (1.5.8 R1: of either CUTS part; 1.5.10 C3:
    with the rule edition when it has one — `규칙 판 1/2 섞임` when its rows differ)."""
    rules = s.get("rules")
    ed = "" if rules is None else f" · 규칙 판 {_eds(rules)}"
    return (f"{CUT_PARTS[mark]}: {s['applied']}/{s['sessions']} 로컬 좌석 세션에 적용 · 크기 적합(≤ "
            f"{_ratio_text(s.get('ratio'))} × num_ctx) 전 {s['fit_before']}/{s['sessions']} → 후 "
            f"{s['fit_after']}/{s['sessions']}{ed}")


# --- 1.5.8 R3: the writer seats (test-cases) — per seat and per context band ---------------------------------------

WRITER_COMPLETION = 0.85        # R3: a done result with the seat's document written, no overflow / timeout, of started
WRITER_AC_SAME = 0.90           # R3: of the completed sessions whose original names AC ids, the same id set
WRITER_CHECK_PASS = 0.95        # R3: of the completed sessions, the seat's check (ac-coverage) passes in the worktree


def writer_seat_row(src, rj):
    """One writer seat session of a run (defaults.LOCAL_WRITER_STEPS) for the writer seat table, or None (another
    step, a usage limit, not started, running). `started` = a session ran; `completed` = started, result status done,
    the seat's document written and no stream code; `code` = why a started one did not complete (context-overflow,
    runaway, wall-clock, no-output, `status:<s>` for another result status, no-output-file, or the end); `ac_same` =
    the AC ids the document references equal the original's (None: no original ids); `check` = the seat's check in
    the replayed worktree (pass / fail / cannot-judge); `writes_jaccard` = the files the session left changed vs the
    original's outputs; `thinking_tokens` = the local summary's, when the run records it."""
    step = rj.get("step")
    if step not in defaults.LOCAL_WRITER_OUTPUTS:
        return None
    status = str(rj.get("status") or "")
    if _quota(rj) or status.startswith(RESUMABLE_PREFIX) or status in (STATUS_RUNNING, STATUS_INTERRUPTED):
        return None
    tokens = _source_prompt_max(src) if isinstance(src, str) else None
    loc = rj.get("local") if isinstance(rj.get("local"), dict) else {}
    issue = (rj.get("source_brief") or {}).get("issue")
    doc = defaults.LOCAL_WRITER_OUTPUTS[step].replace("{issue}", str(issue))
    base = (rj.get("original_outputs_text") or {}).get(doc)
    got = (rj.get("outputs_text") or {}).get(doc)
    row = {"source": src, "step": step, "band": band_of(tokens), "prompt_tokens": tokens, "started": False,
           "completed": False, "code": None, "skip": None, "error": None, "minutes": None,
           "estimate": (rj.get("local_estimate") or {}).get("tokens"), "local_prompt_max": loc.get("prompt_tokens_max"),
           "thinking_tokens": loc.get("thinking_tokens"), "ac_ids": None, "ac_same": None, "check": None,
           "check_lines": [], "writes_jaccard": None}
    if status.startswith("skip"):
        row["skip"] = next((v for k, v in SEAT_SKIP_CODES.items() if k in status), "other")
        return row
    if not _ran(rj):
        row["error"] = status[:200]
        return row
    row["started"] = True
    d = _num(rj.get("duration_s"))
    row["minutes"] = None if d is None else round(d / 60, 2)
    res = rj.get("result") if isinstance(rj.get("result"), dict) else None
    if loc.get("code"):
        row["code"] = loc["code"]
    elif rj.get("end") in _TIMEOUT_ENDS:
        row["code"] = rj["end"]
    elif status != "done" or res is None:
        row["code"] = rj.get("end") or "no-result"
    elif res.get("status") != codes.ResultStatus.DONE.value:
        row["code"] = f"status:{res.get('status')}"
    elif got is None:
        row["code"] = "no-output-file"
    row["completed"] = row["code"] is None
    ids = [_ac_ids(base, os.path.basename(doc)) if base is not None else None,
           _ac_ids(got, os.path.basename(doc)) if got is not None else None]
    row["ac_ids"] = ids
    if row["completed"] and ids[0] is not None:
        row["ac_same"] = ids[0] == ids[1]
    wc = rj.get("writer_check") if isinstance(rj.get("writer_check"), dict) else {}
    row["check"], row["check_lines"] = wc.get("result"), list(wc.get("lines") or [])
    orig_writes = (rj.get("original") or {}).get("outputs")
    if isinstance(rj.get("writes"), list) and isinstance(orig_writes, list):
        row["writes_jaccard"] = round(jaccard(rj["writes"], orig_writes), 4)
    return row


def writer_seat_aggregate(rows):
    """The R3 numbers of some writer seat rows: started, completed [n, of started], codes, ac_same [n, of the completed
    with original ids], check [passes, of the completed with a check], writes_jaccard mean (completed), minutes median
    / p90 (started), skips, errors — and `judge` {completion, ac_same, check} (True / False / None)."""
    st = [r for r in rows if r["started"]]
    done = [r for r in st if r["completed"]]
    cs = {}
    for r in st:
        if r["code"]:
            cs[r["code"]] = cs.get(r["code"], 0) + 1
    sk = {"size": 0, "step": 0, "other": 0}
    for r in rows:
        if r["skip"]:
            sk[r["skip"]] += 1
    acs = [r for r in done if r["ac_same"] is not None]
    chk = [r for r in done if r["check"] is not None]
    jac = [r["writes_jaccard"] for r in done if r["writes_jaccard"] is not None]
    mins = [r["minutes"] for r in st]
    a = {"sessions": len(rows), "started": len(st), "completed": [len(done), len(st)], "codes": dict(sorted(cs.items())),
         "overflow": cs.get(localprovider.CODE_OVERFLOW, 0),
         "ac_same": [sum(1 for r in acs if r["ac_same"]), len(acs)],
         "check": [sum(1 for r in chk if r["check"] == "pass"), len(chk)],
         "writes_jaccard_mean": round(sum(jac) / len(jac), 4) if jac else None,
         "minutes_median": _median(mins), "minutes_p90": _p90(mins), "skips": sk,
         "errors": sum(1 for r in rows if r["error"])}
    c, s_, k = _rate(*a["completed"]), _rate(*a["ac_same"]), _rate(*a["check"])
    a["judge"] = {"completion": None if c is None else c >= WRITER_COMPLETION,
                  "ac_same": None if s_ is None else s_ >= WRITER_AC_SAME,
                  "check": None if k is None else k >= WRITER_CHECK_PASS}
    return a


def writer_seats(sessions):
    """1.5.8 R3: the writer seat table of a run's writer seat sessions vs their originals (None when it has none):
    all, by step, by context band, and the rows."""
    rows = [r for src, rj in sorted(sessions.items()) if rj.get("kind") == KIND_WRITER
            for r in [writer_seat_row(src, rj)] if r is not None]
    if not rows:
        return None
    groups = {}
    for key, fn in (("by_step", lambda r: str(r["step"])), ("by_band", lambda r: r["band"])):
        g = {}
        for r in rows:
            g.setdefault(fn(r), []).append(r)
        groups[key] = {k: writer_seat_aggregate(v) for k, v in sorted(g.items())}
    return {"aggregate": writer_seat_aggregate(rows), **groups, "sessions": rows}


def _writer_line(name, a):
    j = a["judge"]
    other = sum(v for k, v in a["codes"].items() if k != localprovider.CODE_OVERFLOW)
    sk = a["skips"]
    jac = a["writes_jaccard_mean"]
    return (f"| {name} | {a['sessions']} | {a['started']} | {_frac(a['completed'])} | {a['overflow']} | {other} | "
            f"{_frac(a['ac_same'])} | {_frac(a['check'])} | {'—' if jac is None else jac} | "
            f"{_min(a['minutes_median'])} / {_min(a['minutes_p90'])} | {sk['size']}·{sk['step']}·{sk['other']} | "
            f"{a['errors']} | {_yn(j['completion'])}·{_yn(j['ac_same'])}·{_yn(j['check'])} |")


def writer_seats_markdown(ws):
    """1.5.8 R3: the writer seat table of compare_markdown."""
    head = ["| 묶음 | 세션 | 시작 | 완주 | overflow | 그 밖 미완 | AC 집합 같음 | 검사(ac-coverage) 통과 | 쓴 파일 Jaccard | "
            "분 중앙 / p90 | skip 크기·좌석·기타 | 오류 | 판정 완주·AC·검사 |",
            "|---|---|---|---|---|---|---|---|---|---|---|---|---|"]
    lines = ["", "## 작성 좌석 (writer, 원본 대비 — R3)", "",
             f"완주 = 시작한 세션 중 결과 status done 이고 좌석의 문서를 쓰고 overflow·runaway·시간 초과가 없는 것 (기준 ≥ "
             f"{WRITER_COMPLETION:.0%}). AC 집합 같음 = 완주한 세션 중 문서가 참조하는 AC id 집합이 원본 문서의 것과 같음 "
             f"(기준 ≥ {WRITER_AC_SAME:.0%}). 검사 = 좌석의 검사 스크립트를 재생 작업 트리(start_head + 쓴 것)에서 다시 돌린 "
             f"결과, 완주한 세션 중 통과 (기준 ≥ {WRITER_CHECK_PASS:.0%}). 쓴 파일 Jaccard = 세션이 바꾼 파일 집합 대 원본 "
             "출력 파일 집합(참고). 문맥 구간 = 원본 세션의 한 턴 최대 프롬프트 토큰(원본 stream.jsonl).", ""]
    lines += head + [_writer_line("전체", ws["aggregate"])]
    for title, key in (("좌석(단계)별", "by_step"), ("문맥 구간별", "by_band")):
        lines += ["", f"### {title}", ""] + head + [_writer_line(k, a) for k, a in ws[key].items()]
    lines += ["", "### 세션 (작성 좌석 표)", "",
              "| 원본 | 구간 (원본 토큰) | 추정 토큰 | AC 원본 → 재생 | 검사 | 미완·skip | thinking 토큰 | 분 |",
              "|---|---|---|---|---|---|---|---|"]
    for r in ws["sessions"]:
        why = r["code"] or (f"skip: {r['skip']}" if r["skip"] else "") or (f"오류: {r['error']}" if r["error"] else "") or "—"
        ids = r["ac_ids"] or [None, None]
        acs = " → ".join("—" if x is None else ",".join(str(i) for i in x) for x in ids)
        chk = r["check"] or "—"
        if r["check"] not in (None, "pass") and r["check_lines"]:
            chk += f" ({r['check_lines'][0][:80]})"
        lines.append(f"| {r['source']} | {r['band']} ({_min(r['prompt_tokens'])}) | {_min(r['estimate'])} | {acs} | "
                     f"{chk} | {why} | {_min(r['thinking_tokens'])} | {_min(r['minutes'])} |")
    return lines


def repeat_flips(runs):
    """§4.3 5: [(run id, sessions)] of the same sample run again → the sessions every run completed with a decision,
    those whose decision differs between the runs (`flipped`), and the pass (flipped / sessions ≤ SEAT_FLIPS)."""
    sides = {}
    for _rid, sessions in runs:
        for src, rj in sessions.items():
            if rj.get("kind") != KIND_JUDGE:
                continue
            r = seat_row(src, rj)
            sides.setdefault(src, []).append(r["replay"] if r is not None and r["completed"] else None)
    every = {src: v for src, v in sides.items() if len(v) == len(runs) and None not in v}
    flipped = sorted(src for src, v in every.items() if len(set(v)) > 1)
    return {"runs": [rid for rid, _ in runs], "sessions": len(every), "flipped": flipped,
            "pass": None if not every else len(flipped) / len(every) <= SEAT_FLIPS}


def _rows_vs_original(sessions):
    rows = []
    for src, rj in sorted(sessions.items()):
        if not _ran(rj) or rj.get("original_result") is None:
            continue
        orig = rj.get("original") or {}
        rows.append({"source": src, "kind": rj.get("kind"), "step": rj.get("step"), "filled": rj.get("filled") or {},
                     "m": compare_session(rj.get("kind"), rj["original_result"], rj["result"],
                                          rj["original_outputs_text"], rj["outputs_text"], rj["source_brief"],
                                          rj["source_facts"], recorded_effective(rj.get("kind"), rj["source_facts"]),
                                          _with_checks(rj["source_brief"], rj.get("checks"))),
                     "cost": [orig.get("cost_usd"), rj.get("cost_usd")],
                     "turns": [orig.get("num_turns"), rj.get("num_turns")]})
    return rows


def _rows_between(base, other):
    rows = []
    for src in sorted(set(base) & set(other)):
        b, o = base[src], other[src]
        if not (_ran(b) and _ran(o)):
            continue
        rows.append({"source": src, "kind": o.get("kind"), "step": o.get("step"),
                     "m": compare_session(o.get("kind"), b["result"], o["result"], b["outputs_text"], o["outputs_text"],
                                          _with_checks(o.get("source_brief"), b.get("checks")), o.get("source_facts"),
                                          other_brief=_with_checks(o.get("source_brief"), o.get("checks"))),
                     "cost": [b.get("cost_usd"), o.get("cost_usd")], "turns": [b.get("num_turns"), o.get("num_turns")]})
    return rows


BASIS_ORIGINAL, BASIS_CONTROL = "run-vs-original", "run-vs-control"


def compare(run_dir, against=None, repeats=(), withs=()):
    """§4.3 report: the run vs the originals; with `against` (the control run) also the control vs the originals,
    the run vs the control, and the pass column (verdict rate ≥ 95 % and ≥ the control's − one session). 1.2.0 RV1:
    a run of the rebuilt instruction (run.json `instruction`) is compared with a control of the rebuilt instruction
    only (ReplayError for a mix — it would measure the text changes since the records), and then the pass column
    reads run-vs-control (`basis`): the original saw an older text, the control saw today's. 1.5.6 L2 A4: `seats` —
    the judge sessions vs their originals per seat and per context band (seats); `repeats`: other runs of the same
    sample and variant — `repeat` counts the decisions that differ between them and this run (repeat_flips); `withs`:
    runs of the same variant over other sessions of the sample (a pilot and the rest) — counted as one run (`with`)."""
    rep, sessions = _load_run(run_dir)
    for wd in withs:
        wrep, wsessions = _load_run(wd)
        if wrep.get("variant") != rep.get("variant") or (wrep.get("instruction") or INSTRUCTION_RECORDED) != \
                (rep.get("instruction") or INSTRUCTION_RECORDED):
            raise ReplayError(f"--with {wd}: variant {wrep.get('variant')!r}, not {rep.get('variant')!r}")
        both = sorted(set(wsessions) & set(sessions))
        if both:
            raise ReplayError(f"--with {wd}: the session {both[0]} is in both runs (--repeat compares runs of the same "
                              "sessions)")
        sessions.update(wsessions)
    inst = rep.get("instruction") or INSTRUCTION_RECORDED
    out = {"format": 1, "run": rep.get("run_id"), "variant": rep.get("variant"), "instruction": inst,
           "basis": BASIS_ORIGINAL, "groups": {}}
    if rep.get("variants"):                                  # 1.5.7: a combination's parts
        out["variants"] = list(rep["variants"])
    if withs:
        out["with"] = [_read_json(os.path.join(w, "run.json")).get("run_id") for w in withs]
    rows = _rows_vs_original(sessions)
    out["groups"]["run-vs-original"] = {"aggregate": aggregate(rows), "by_kind": _by(rows, "kind"),
                                        "by_step": _by(rows, "step"), "sessions": rows}
    out["skipped"] = {src: rj.get("status") for src, rj in sorted(sessions.items()) if not _ran(rj) and not _quota(rj)}
    out["quota"] = {src: {"status": rj.get("status"), "reset_at": rj.get("quota_reset_at")}
                    for src, rj in sorted(sessions.items()) if _quota(rj)}
    for mark in CUT_PARTS:                                   # 1.5.7 slim, 1.5.8 R1 diet
        sf = slim_fit(sessions.values(), mark)
        if sf is not None:
            out[mark] = sf
    to = thinking_off_check(rep, sessions)                   # 1.5.8 T: set off — did the model think?
    if to is not None:
        out["thinking_off"] = to
    st = seats(sessions)                                     # 1.5.6 L2 A4
    if st is not None:
        out["seats"] = st
    ws = writer_seats(sessions)                              # 1.5.8 R3
    if ws is not None:
        out["writer_seats"] = ws
    if repeats:
        runs = [(rep.get("run_id"), sessions)]
        for rd in repeats:
            rrep, rsessions = _load_run(rd)
            if rrep.get("variant") != rep.get("variant"):
                raise ReplayError(f"--repeat {rd}: variant {rrep.get('variant')!r}, not {rep.get('variant')!r}")
            runs.append((rrep.get("run_id"), rsessions))
        out["repeat"] = repeat_flips(runs)
        mixed = rules_mixed([(str(rid), ss) for rid, ss in runs])        # 1.5.10 C3: the repeats' inputs differ
        if mixed:
            out["rules_repeat"] = mixed
    notes = [rj["notes"] for rj in sessions.values() if isinstance(rj.get("notes"), dict)]   # 1.2.0 R5
    if notes:
        out["notes"] = {"sessions": len(notes), "given": sum(n.get("given") or 0 for n in notes),
                        "kept": sum(n.get("kept") or 0 for n in notes)}
    if against:
        crep, csessions = _load_run(against)
        cinst = crep.get("instruction") or INSTRUCTION_RECORDED
        if cinst != inst:
            raise ReplayError(f"run {rep.get('run_id')} had the {inst} instruction and control {crep.get('run_id')} "
                              f"the {cinst} one — compare a rebuilt variant with a `{replay_variants.REBUILT_CONTROL}` "
                              f"run, a recorded one with `{replay_variants.NONE}`")
        out["control"] = crep.get("run_id")
        mixed = rules_mixed([("run", sessions), ("control", csessions)])   # 1.5.10 C3: cut by other editions
        if mixed:
            out["rules_against"] = mixed
        if inst == INSTRUCTION_REBUILT:
            out["basis"] = BASIS_CONTROL
        out["control_quota"] = sorted(src for src, rj in csessions.items() if _quota(rj))
        crows = _rows_vs_original(csessions)
        out["groups"]["control-vs-original"] = {"aggregate": aggregate(crows), "by_kind": _by(crows, "kind"),
                                                "by_step": _by(crows, "step"), "sessions": crows}
        brows = _rows_between(csessions, sessions)
        out["groups"]["run-vs-control"] = {"aggregate": aggregate(brows), "by_kind": _by(brows, "kind"),
                                           "by_step": _by(brows, "step"), "sessions": brows}
        if st is not None:                                   # 1.5.8 R1: e.g. thinking off vs on, the same sessions
            out["against_seats"] = against_seats(rep, sessions, crep, csessions)
    out["pass"] = passes(out)
    return out


def _by(rows, key):
    groups = {}
    for r in rows:
        groups.setdefault(str(r.get(key)), []).append(r)
    return {k: aggregate(v) for k, v in sorted(groups.items())}


def passes(rep):
    """The §4.3 pass column of the run vs the originals (None where there is nothing to judge). 1.2.0 RV1: of the
    group `basis` names — run-vs-control for a rebuilt run with its control (the same thresholds; the control is the
    comparison itself, so no "≥ the control's − one session")."""
    basis = rep.get("basis") or BASIS_ORIGINAL
    a = rep["groups"][basis]["aggregate"]
    c = (rep["groups"].get("control-vs-original") or {}).get("aggregate") if basis == BASIS_ORIGINAL else None
    v = _rate(*a["same"])
    out = {"verdict": None if v is None else v >= PASS_VERDICT}
    if c is not None and v is not None and c["sessions"]:
        cv = _rate(*c["same"])
        out["verdict_vs_control"] = cv is None or v >= cv - 1 / c["sessions"]
        out["verdict"] = out["verdict"] and out["verdict_vs_control"]
    out["ac"] = None if not a["ac"] else _rate(*a["ac"]) >= PASS_AC
    out["major"] = None if not a["major"] else _rate(*a["major"]) >= PASS_RECALL
    d = a["discoveries"]
    out["discoveries"] = None if not d[1] else d[0] / d[1] >= PASS_DISCOVERIES
    ws = a["writer"]
    out["writer_ac"] = None if not ws["ac_set_same"] else ws["ac_set_same"][0] == ws["ac_set_same"][1]
    out["writer_jaccard"] = None if ws["jaccard_mean"] is None else ws["jaccard_mean"] >= PASS_JACCARD
    return out


def _frac(p):
    if not p:
        return "없음"
    a, b = p
    return f"{a}/{b} ({100 * a / b:.0f}%)" if b else "없음"


def _usd(x):
    return "없음" if x is None else f"${x:.2f}"


def _raw_differ(a):
    sr = a.get("same_raw") or a["same"]
    return sr[1] - sr[0]


def _yn(x):
    return "—" if x is None else ("통과" if x else "미달")


def compare_markdown(rep):
    lines = [f"# R0 재생 비교 — {' + '.join([str(rep['run'])] + [str(w) for w in rep.get('with') or ()])} "
             f"({rep['variant']})", ""]
    if rep.get("variants"):                                  # 1.5.7: a combination
        lines += [f"변형 조합: {' → '.join(rep['variants'])} (이 순서로 적용)", ""]
    if rep.get("thinking_off"):                              # 1.5.8 T
        lines += thinking_off_markdown(rep["thinking_off"])
    for mark in CUT_PARTS:                                   # 1.5.7 slim, 1.5.8 R1 diet
        if rep.get(mark):
            lines += [slim_fit_line(rep[mark], mark), ""]
    if rep.get("control"):
        lines += [f"대조군: {rep['control']}", ""]
    for mark, ed in (rep.get("rules_against") or {}).items():   # 1.5.10 C3
        lines += [f"{CUT_PARTS.get(mark, mark)} 규칙 판: 이 실행 {_eds(ed.get('run'))} · 대조군 {_eds(ed.get('control'))} — "
                  "규칙이 달라 같은 세션도 같은 로컬 입력을 받지 않았다(차이에 입력 차이가 섞인다)", ""]
    for mark, ed in (rep.get("rules_repeat") or {}).items():
        lines += [f"{CUT_PARTS.get(mark, mark)} 규칙 판(반복 실행): "
                  f"{' · '.join(f'{k} {_eds(v)}' for k, v in ed.items())} — 규칙이 달라 반복 사이의 판정 뒤집힘에 입력 "
                  "차이가 섞인다", ""]
    lines += ["판정 일치는 엔진의 실효 판정(results.review_rules — 필수 check fail 은 block)으로 센다. "
              "raw 불일치 = 역할이 쓴 verdict/answer/status 그대로는 다른 세션 수.", ""]
    basis = rep.get("basis") or BASIS_ORIGINAL
    if rep.get("instruction") == INSTRUCTION_REBUILT:
        lines += ["지시문: 오늘 엔진이 기록의 입력으로 다시 쓴 것(재생 대조군·변형 모두). 원본은 그 시절 텍스트를 받았으므로 "
                  "원본 대비 묶음에는 그 뒤의 텍스트 변화가 섞인다 — 통과 기준은 " + basis + ".", ""]
    lines += ["| 묶음 | 세션 | 실효 판정 일치 | raw 불일치 | AC 판정 일치 | major 재현(±10줄) | discoveries 재생/원본 | "
              "작성: AC 집합 같음 | 작성: 파일 Jaccard 평균 | 비용 중앙(기준→재생) | 턴 중앙 | 결과 없음 |",
              "|---|---|---|---|---|---|---|---|---|---|---|---|"]
    for name, g in rep["groups"].items():
        a = g["aggregate"]
        d = a["discoveries"]
        w = a["writer"]
        lines.append(f"| {name} | {a['sessions']} | {_frac(a['same'])} | {_raw_differ(a)} | {_frac(a['ac'])} | {_frac(a['major'])} | "
                     f"{d[0]}/{d[1]} | {_frac(w['ac_set_same'])} | "
                     f"{'없음' if w['jaccard_mean'] is None else w['jaccard_mean']} | "
                     f"{_usd(a['cost_median'][0])} → {_usd(a['cost_median'][1])} | "
                     f"{a['turns_median'][0]} → {a['turns_median'][1]} | {a['missing']} |")
    if rep.get("notes"):                                    # 1.2.0 R5: worktree_notes, summed
        n = rep["notes"]
        lines += ["", f"작업 노트(이 실행의 세션이 남긴 것, 작업 트리에서 확인): 세션 {n['sessions']} · 노트 {n['given']} · "
                      f"유효 {_frac((n['kept'], n['given']))} (목표 ≥ 95%)"]
    p = rep["pass"]
    lines += ["", f"## 통과 기준 (§4.3, {basis})", "",
              "| 지표 | 기준 | 판정 |", "|---|---|---|",
              f"| 실효 판정 일치율 | ≥ 95%{' 그리고 ≥ 대조군 − 1세션' if 'verdict_vs_control' in p else ''} | "
              f"{_yn(p['verdict'])} |",
              f"| AC 판정 일치 | ≥ 95% | {_yn(p['ac'])} |",
              f"| major 지적 재현율 | ≥ 90% | {_yn(p['major'])} |",
              f"| discoveries 비 | ≥ 0.8 | {_yn(p['discoveries'])} |",
              f"| 작성 역할 AC 집합 | 모두 같음 | {_yn(p['writer_ac'])} |",
              f"| 작성 역할 파일 Jaccard | ≥ 0.8 | {_yn(p['writer_jaccard'])} |"]
    g = rep["groups"][basis]
    lines += ["", f"## 단계별 ({basis})", "", "| 단계 | 세션 | 일치 | AC | major | discoveries |",
              "|---|---|---|---|---|---|"]
    for step, a in g["by_step"].items():
        lines.append(f"| {step} | {a['sessions']} | {_frac(a['same'])} | {_frac(a['ac'])} | {_frac(a['major'])} | "
                     f"{a['discoveries'][0]}/{a['discoveries'][1]} |")
    if rep.get("seats"):
        lines += seats_markdown(rep["seats"], rep.get("repeat"), rep.get("against_seats"))
    if rep.get("writer_seats"):                             # 1.5.8 R3
        lines += writer_seats_markdown(rep["writer_seats"])
    lines += ["", "## 세션", "", "원본 결과에 없던 필드를 그 시절 값으로 채운 세션은 원본 칸에 `(채움: …)` 으로 적는다 "
              "(LATER_REQUIRED — 비교는 그 필드를 읽지 않는다).", "",
              "| 원본 | 실효 판정(기준 → 재생) | 일치 | raw(기준 → 재생) |", "|---|---|---|---|"]
    for r in g["sessions"]:
        dec = r["m"]["decision"]
        raw = r["m"].get("raw") or dec
        lines.append(f"| {r['source']}{_filled_note(r.get('filled'))} | {dec[0]} → {dec[1]} | "
                     f"{'예' if r['m']['same'] else '아니오'} | "
                     f"{raw[0]} → {raw[1]}{'' if r['m'].get('same_raw', r['m']['same']) else ' (다름)'} |")
    if rep.get("skipped"):
        lines += ["", "## 재생 안 됨", "", "| 원본 | 상태 |", "|---|---|"]
        lines += [f"| {k} | {v} |" for k, v in rep["skipped"].items()]
    if rep.get("quota") or rep.get("control_quota"):
        lines += ["", "## 사용량 한도로 멈춤 — 세지 않음 (결과 없음과 다름)", "",
                  "계정 한도에 걸린 세션(`quota`)과 그 뒤 시작하지 않은 세션은 위 표의 세션·일치·결과 없음 어디에도 "
                  "들어가지 않는다. `replay run --run-id <id> --resume --yes` 로 그것만 다시 돈다.", "",
                  "| 원본 | 상태 | 한도 리셋 |", "|---|---|---|"]
        lines += [f"| {k} | {v['status']} | {'없음' if v['reset_at'] is None else _iso(v['reset_at'])} |"
                  for k, v in (rep.get("quota") or {}).items()]
        lines += [f"| {k} | 대조군 {rep['control']}: quota | — |" for k in rep.get("control_quota") or ()]
    return "\n".join(lines) + "\n"


def _min(x):
    return "—" if x is None else f"{x:g}"


def _seat_line(name, a):
    j = a["judge"]
    other = sum(v for k, v in a["codes"].items() if k != localprovider.CODE_OVERFLOW)
    sk = a["skips"]
    return (f"| {name} | {a['sessions']} | {a['started']} | {_frac(a['completed'])} | {a['overflow']} | {other} | "
            f"{a['orig_block'][0]}/{a['orig_block'][1]} | {_frac(a['block_agree'])} | {_frac(a['wrong_pass'])} | "
            f"{_frac(a['wrong_block'])} | {_min(a['minutes_median'])} / {_min(a['minutes_p90'])} | "
            f"{sk['size']}·{sk['step']}·{sk['other']} | {a['errors']} | "
            f"{_yn(j['completion'])}·{_yn(j['block_agree'])}·{_yn(j['wrong_block'])}·{_yn(j['time'])} |")


def seats_markdown(st, repeat=None, against=None):
    """1.5.6 L2 A4: the seat table of compare_markdown (1.5.8 R1: the thinking / reading table and `against`)."""
    head = ["| 묶음 | 세션 | 시작 | 완주 | overflow | 그 밖 미완 | 원본 막음(완주/시작) | 같이 막음 | 잘못된 통과 | "
            "잘못된 막음 | 분 중앙 / p90 | skip 크기·좌석·기타 | 오류 | 판정 완주·막음·잘못 막음·시간 |",
            "|---|---|---|---|---|---|---|---|---|---|---|---|---|---|"]
    lines = ["", "## 리뷰 좌석·문맥 구간 (judge, 원본 대비 — §4.3 1–5)", "",
             f"완주 = 시작한 세션 중 엔진이 받는 판정(pass/block)이 있고 overflow·runaway·시간 초과가 없는 것 (기준 ≥ "
             f"{SEAT_COMPLETION:.0%}). 같이 막음·잘못된 통과 = 원본(Claude)이 막고 완주한 세션 중 (같이 막음 기준 ≥ "
             f"{SEAT_BLOCK_AGREE:.0%}), 잘못된 막음 = 원본이 통과시키고 완주한 세션 중 (≤ {SEAT_WRONG_BLOCK:.0%}). 시간 = "
             f"중앙 ≤ {SEAT_MEDIAN_MIN}분 · p90 ≤ {SEAT_P90_MIN}분. 문맥 구간 = 원본 세션의 한 턴 최대 프롬프트 토큰"
             "(원본 stream.jsonl). skip 크기 = 추정 입력이 llm.json review.size_ratio(기본 0.6) × num_ctx 를 넘어 "
             "시작하지 않은 세션(ineligible-size). "
             "놓친 막음이 기능 결함 종류인지는 아래 세션 표를 보고 조율자가 판정한다.", ""]
    lines += head + [_seat_line("전체", st["aggregate"])]
    for title, key in (("좌석(단계)별", "by_step"), ("문맥 구간별", "by_band"), ("좌석 × 구간", "by_step_band")):
        lines += ["", f"### {title}", ""] + head + [_seat_line(k, a) for k, a in st[key].items()]
    if repeat:
        lines += ["", f"### 반복 (§4.3 5 — 판정 뒤집힘 ≤ {SEAT_FLIPS:.0%})", "",
                  f"실행 {', '.join(str(r) for r in repeat['runs'])} 모두 완주한 세션 {repeat['sessions']} 중 뒤집힘 "
                  f"{len(repeat['flipped'])} — {_yn(repeat['pass'])}"]
        lines += [f"- {src}" for src in repeat["flipped"]]
    lines += ["", "### 생각·읽기 (1.5.8 R1 — 시작한 세션의 stream: thinking 토큰 = system/thinking_tokens 합, 저장소 "
              "Read = in/ 밖 파일을 Read 해 받은 글자)", "", "| 묶음 | 시작 | thinking 토큰 중앙 | 저장소 Read 글자 중앙 |",
              "|---|---|---|---|", _think_line("전체", st["aggregate"])]
    lines += [_think_line(k, a) for k, a in st["by_step"].items()]
    if against:
        lines += against_markdown(against)
    lines += ["", "### 세션 (좌석 표)", "", "| 원본 | 단계 | 구간 (원본 토큰) | 추정 토큰 | 원본 → 재생 | 미완·skip | 분 | "
              "thinking 토큰 | 저장소 Read 글자 |", "|---|---|---|---|---|---|---|---|---|"]
    for r in st["sessions"]:
        why = r["code"] or (f"skip: {r['skip']}" if r["skip"] else "") or (f"오류: {r['error']}" if r["error"] else "") or "—"
        lines.append(f"| {r['source']} | {r['step']} | {r['band']} ({_min(r['prompt_tokens'])}) | {_min(r['estimate'])} | "
                     f"{r['orig'] or '—'} → {r['replay'] or '—'} | {why} | {_min(r['minutes'])} | "
                     f"{_min(r.get('thinking_tokens'))} | {_min(r.get('repo_read_chars'))} |")
    return lines


def _think_line(name, a):
    return (f"| {name} | {a['started']} | {_min(a.get('thinking_median'))} | {_min(a.get('repo_read_median'))} |")


def stream_stats(sdir):
    """1.5.8 R1: {thinking_tokens, repo_read_chars, repo_reads} of a replayed session's stream.jsonl — what its model
    thought (localprovider.thinking_tokens) and what it read of the repository: the text of every Read result that
    was no error, of a path not under the session's own in/ (sdir/in). None when the stream cannot be read."""
    try:
        events = streamjson.read_file(os.path.join(sdir, session.STREAM_FILE))
    except (OSError, TypeError):
        return None
    in_dir = os.path.join(sdir, "in")
    results = streamjson.tool_results(events)
    chars = reads = 0
    for use in streamjson.tool_uses(events):
        fp = use["input"].get("file_path")
        if use["name"] != "Read" or not isinstance(fp, str) or not os.path.isabs(fp) or _inside(fp, in_dir):
            continue
        res = results.get(use["id"])
        if res is None or res["is_error"]:
            continue
        reads += 1
        chars += len(res["content"])
    seen = localprovider.thinking_seen(events)          # 1.5.8 T: the blocks too
    return {"thinking_tokens": seen["tokens"], "thinking_blocks": seen["blocks"], "thinking_chars": seen["chars"],
            "repo_read_chars": chars, "repo_reads": reads}


THINKING_OFF_SHOWN = 10


def thinking_off_check(rep, sessions):
    """1.5.8 T (ops/v158-t-report.md §3): None unless the run had thinking off (run.json local.thinking); else
    {"started": sessions that ran, "unread": of them without a readable stream, "thought": [{source, step, tokens,
    blocks, chars}] — the ones whose stream shows thinking (localprovider.thinking_leaked), "blocks" / "chars" their
    sums, "relayed": the ones that ran behind the thinking relay (replay.json local.relay with a disabled request)}.
    run.json says what was set; this says what the model did — the 1.5.8 R1 runs set off and thought on (the env
    alone), and their thinking / time / overflow numbers measured thinking on."""
    if (rep.get("local") or {}).get("thinking") != localprovider.THINKING_OFF:
        return None
    out = {"started": 0, "unread": 0, "thought": [], "blocks": 0, "chars": 0, "relayed": 0}
    for src, rj in sorted(sessions.items()):
        if not _ran(rj) or not isinstance(rj.get("session_dir"), str):
            continue
        out["started"] += 1
        relay = (rj.get("local") or {}).get("relay") if isinstance(rj.get("local"), dict) else None
        if isinstance(relay, dict) and (relay.get("disabled") or 0) > 0:
            out["relayed"] += 1
        ss = stream_stats(rj["session_dir"])
        seen = None if ss is None else {"tokens": ss["thinking_tokens"], "blocks": ss["thinking_blocks"],
                                        "chars": ss["thinking_chars"]}
        leaked = localprovider.thinking_leaked(seen)
        if leaked is None:
            out["unread"] += 1
        elif leaked:
            out["thought"].append(dict({"source": src, "step": rj.get("step")}, **seen))
            out["blocks"] += seen["blocks"]
            out["chars"] += seen["chars"]
    return out


def thinking_off_markdown(t):
    """The lines of thinking_off_check for compare_markdown (a warning first when a session thought)."""
    if t["thought"]:
        lines = [f"⚠ thinking off 실행인데 stream 에 thinking 이 보인 세션 {len(t['thought'])}/{t['started']} (블록 "
                 f"{t['blocks']}개 · {t['chars']}자; relay 로 보낸 세션 {t['relayed']}/{t['started']}) — 끄기가 모델에 "
                 "닿지 않았다: 이 실행의 thinking·시간·overflow 수치는 thinking off 의 측정이 아니다."]
        lines += [f"- {r['source']} ({r['step']}): 블록 {r['blocks']} · {r['chars']}자 · 토큰 {r['tokens']}"
                  for r in t["thought"][:THINKING_OFF_SHOWN]]
        if len(t["thought"]) > THINKING_OFF_SHOWN:
            lines.append(f"- … 그 밖 {len(t['thought']) - THINKING_OFF_SHOWN}")
    else:
        lines = [f"thinking off 확인: 시작한 세션 {t['started'] - t['unread']}/{t['started']} 의 stream 에 thinking 0자 "
                 f"(relay 로 보낸 세션 {t['relayed']}/{t['started']}"
                 + (f"; stream 을 못 읽은 세션 {t['unread']}" if t["unread"] else "") + ")"]
    return lines + [""]


def _thinking_of(rep):
    """1.5.8 R1: run.json local.thinking (a local run before 1.5.8: on; not a local run: None)."""
    loc = rep.get("local") if isinstance(rep, dict) else None
    return (loc.get("thinking") or localprovider.THINKING_ON) if isinstance(loc, dict) else None


def against_seats(rep, sessions, crep, csessions):
    """1.5.8 R1: `compare RUN --against CONTROL` of two runs over the same judge sessions (M1: thinking off against
    a thinking-on run of the same plan) — repeat_flips of the two (the sessions both completed with a decision, the
    flipped ones, ≤ SEAT_FLIPS), each run's thinking, and per such session both sides and both thinking counts."""
    out = dict(repeat_flips([(rep.get("run_id"), sessions), (crep.get("run_id"), csessions)]),
               thinking={"run": _thinking_of(rep), "control": _thinking_of(crep)}, sessions_rows=[])
    for src, rj in sorted(sessions.items()):
        cj = csessions.get(src)
        if rj.get("kind") != KIND_JUDGE or not isinstance(cj, dict):
            continue
        a, b = seat_row(src, rj), seat_row(src, cj)
        if a is None or b is None or not (a["completed"] and b["completed"]):
            continue
        out["sessions_rows"].append({"source": src, "step": a["step"], "orig": a["orig"], "run": a["replay"],
                                     "control": b["replay"], "run_thinking": a["thinking_tokens"],
                                     "control_thinking": b["thinking_tokens"], "run_minutes": a["minutes"],
                                     "control_minutes": b["minutes"]})
    return out


def against_markdown(ag):
    """1.5.8 R1: the `against_seats` part of the seat table."""
    th = ag.get("thinking") or {}
    lines = ["", f"### 대조군 대비 — 같은 세션, 둘 다 완주 (thinking: 이 실행 {th.get('run') or '—'} · 대조군 "
                 f"{th.get('control') or '—'})", "",
             f"실행 {', '.join(str(r) for r in ag['runs'])} 둘 다 완주한 세션 {ag['sessions']} 중 판정 뒤집힘 "
             f"{len(ag['flipped'])} (기준 ≤ {SEAT_FLIPS:.0%}) — {_yn(ag['pass'])}", "",
             "| 원본 | 단계 | 원본 | 이 실행 | 대조군 | thinking 토큰 (이 실행 / 대조군) | 분 (이 실행 / 대조군) |",
             "|---|---|---|---|---|---|---|"]
    for r in ag["sessions_rows"]:
        lines.append(f"| {r['source']} | {r['step']} | {r['orig'] or '—'} | {r['run']} | {r['control']}"
                     f"{' (뒤집힘)' if r['run'] != r['control'] else ''} | {_min(r['run_thinking'])} / "
                     f"{_min(r['control_thinking'])} | {_min(r['run_minutes'])} / {_min(r['control_minutes'])} |")
    return lines


# --- plan output and the CLI ---------------------------------------------------------------------------------------

def plan(records, repos=None, issues=None, steps=None, kinds=None, since=None, limit=DEFAULT_LIMIT,
         per_step=DEFAULT_PER_STEP, checkouts=None, environ=None, all_tagged=False, after_pass=False, max_prompt=None,
         per_repo=None):
    """The sample + its read-only check (start_head reachable, schema known) + expected cost. 1.5.8 R3: `max_prompt`
    (scan) and `per_repo` (select)."""
    for name, v in (("--max-prompt", max_prompt), ("--per-repo", per_repo)):
        if v is not None and (isinstance(v, bool) or not isinstance(v, int) or v < 1):
            raise ReplayError(f"{name} must be a whole number of 1 or more, got {v!r}")
    cands, counts = scan(records, repos, issues, steps, kinds, since, after_pass, max_prompt)
    counts["tagged"] = sum(1 for c in cands if c["has_result"] and c["tags"])
    picked, must = select(cands, limit, per_step, all_tagged, per_repo)
    items = []
    for c in picked:
        rb = rebuild(c, _checkout_of(c, checkouts), environ=environ, records=records)
        items.append(dict(c, check=rb.to_json()))
    usd, unknown = expected_cost(items)
    skips = {}
    for it in items:
        if it["check"]["skip"]:
            skips[it["check"]["skip"]] = skips.get(it["check"]["skip"], 0) + 1
    return {"format": 1, "records": records, "created_at": _now(), "counts": counts, "selected": len(items),
            "must": must, "all_tagged": all_tagged, "limit": limit, "per_step": per_step,
            **({"max_prompt": max_prompt} if max_prompt is not None else {}),
            **({"per_repo": per_repo} if per_repo is not None else {}), "expected_usd": usd, "unknown_cost": unknown,
            "cost_factor": COST_FACTOR, "skips": skips, "items": items}


def plan_markdown(p):
    c = p["counts"]
    lines = [f"# R0 재생 계획 — {p['created_at']}", "",
             f"- 기록: `{p['records']}` · 재생 대상 세션 {c['sessions']} (결과 없음 {c['no_result']}) · developer 제외 "
             f"{c['excluded_developer']}",
             f"- 표본 {p['selected']} (단계당 ≤ {p['per_step']}, 한도 {p['limit']}) — 원래 block·rerun·escalate "
             f"{p['must']} / 전체 {c['tagged']}"
             + (" (전부 포함)" if p["all_tagged"] else " (단계마다 표지 종류별 1개 이상, 단계 몫의 절반까지; 전부는 "
                                                     "--all-tagged)"),
             f"- 예상 비용 ${p['expected_usd']:.2f} (원래 세션 비용 합 × {p['cost_factor']}"
             + (f", 비용 기록 없음 {p['unknown_cost']}" if p["unknown_cost"] else "") + ")",
             "- skip: " + (", ".join(f"{k} {v}" for k, v in sorted(p["skips"].items())) or "없음"),
             *([f"- 원본 한 턴 최대 프롬프트 ≤ {p['max_prompt']} 토큰만 (넘거나 모름 {c.get('over_prompt', 0)} 제외)"]
               if p.get("max_prompt") is not None else []),
             *([f"- 저장소당 ≤ {p['per_repo']} (단계마다)"] if p.get("per_repo") is not None else []), "",
             "| # | 원본 | 종류 | 단계 | 원래 결정 | 표지 | 비용 | 모델·effort | 엔진 | 스키마 | in_dir 치환 | skip | 다름 |",
             "|---|---|---|---|---|---|---|---|---|---|---|---|---|"]
    for n, it in enumerate(p["items"], 1):
        ch = it["check"]
        lines.append(f"| {n} | {it['id']} | {it['kind']} | {it['situation'] or it['step']} | "
                     f"{_decision(it['kind'], it['original']) or '없음'} | {','.join(it['tags']) or '—'} | "
                     f"{_usd(it['cost_usd'])} | {it['model']}·{it['effort']} | {it['plugin_version'] or '?'} | "
                     f"{ch['schema_source'] or '—'}{_filled_note(ch.get('filled'))} | {ch['substitutions']} | "
                     f"{ch['skip'] or '—'} | "
                     f"{len(ch['differences'])} |")
    return "\n".join(lines) + "\n"


def _filled_note(filled):
    """1.2.0 W0: " (채움: field, …)" for the fields fill_later_required gave the original, "" for none."""
    return f" (채움: {', '.join(sorted(filled))})" if filled else ""


def _write_out(path, text, records):
    if _inside(path, records):
        raise ReplayError(f"{path} is under the records folder (the replay never writes there)")
    with open(path, "w", encoding="utf-8") as f:
        f.write(text)


def _parse_checkouts(values):
    out = {}
    for v in values or []:
        repo, sep, path = v.partition("=")
        if not sep or repo.count("/") != 1 or not os.path.isabs(os.path.expanduser(path)):
            raise ReplayError(f"--checkout wants owner/name=/absolute/path, got {v!r}")
        out[repo] = os.path.realpath(os.path.expanduser(path))
    return out


def _records_arg(args, environ):
    return (os.path.abspath(os.path.expanduser(args.records)) if getattr(args, "records", None)
            else os.path.join(pathsmod.engine_home(environ), "records"))


def _plan_from_args(args, environ, records, checkouts):
    return plan(records, repos=args.repo, issues=args.issue, steps=args.step, kinds=args.kind, since=args.since,
                limit=args.limit, per_step=args.per_step, checkouts=checkouts, environ=environ,
                all_tagged=args.all_tagged, after_pass=args.after_pass, max_prompt=args.max_prompt,
                per_repo=args.per_repo)


def dry_run_json(runner, rows, fits=None):
    """1.5.7: `replay run --json OUT` without --yes — the dry run's rows (Runner.dry_run: the rebuild check,
    `variant_status`, and for a local variant `local_estimate` / `slim` / 1.5.8 R1 `diet`) with the run's variant and
    parts and slim_fit ({mark: it}); the ids pick a sample of a plan (its `items[].id`)."""
    return {"format": 1, "dry_run": True, "created_at": _now(), "variant": runner.variant, **runner.variants_record(),
            **{k: v for k, v in (fits or {}).items() if v is not None}, "sessions": rows}


def run_cli(args, environ, out, plugin_root):
    """engine.py replay plan|run|compare → exit code (0 ok, 4 refused — cli maps ReplayError)."""
    records = _records_arg(args, environ)
    if args.action == "compare":
        rep = compare(os.path.abspath(args.run), os.path.abspath(args.against) if args.against else None,
                      [os.path.abspath(r) for r in args.repeat or ()], [os.path.abspath(r) for r in args.with_ or ()])
        md = compare_markdown(rep)
        if args.json:
            _write_out(args.json, json.dumps(rep, ensure_ascii=False, indent=1) + "\n", records)
        if args.md:
            _write_out(args.md, md, records)
        if not args.md:
            out.write(md)
        return 0
    checkouts = _parse_checkouts(args.checkout)
    if args.action == "plan":
        p = _plan_from_args(args, environ, records, checkouts)
        if args.json:
            _write_out(args.json, json.dumps(p, ensure_ascii=False, indent=1) + "\n", records)
        out.write(plan_markdown(p))
        return 0
    try:
        replay_variants.get(args.variant)
    except replay_variants.VariantError as e:
        raise ReplayError(str(e)) from None
    if args.plan:
        p = _read_json(os.path.abspath(args.plan))
        if not isinstance(p, dict) or not isinstance(p.get("items"), list):
            raise ReplayError(f"{args.plan}: not a replay plan (engine.py replay plan --json)")
        items = [it for it in p["items"] if isinstance(it, dict) and _inside(it.get("dir") or "/", records)]
        if len(items) != len(p["items"]):
            raise ReplayError(f"{args.plan}: an item outside the records folder {records}")
    else:
        items = _plan_from_args(args, environ, records, checkouts)["items"]
    if args.resume and not args.run_id:
        raise ReplayError("--resume needs the --run-id of the run to continue")
    if args.json and args.yes:                              # 1.5.7: a run's rows are its run.json
        raise ReplayError("--json OUT goes with the dry run (no --yes); a run writes run.json")
    runner = Runner(environ, variant=args.variant, max_total_usd=args.max_total_usd, claude_bin=args.claude,
                    run_id=args.run_id, records=records, checkouts=checkouts, plugin_root=plugin_root, out=out,
                    from_run=os.path.abspath(args.from_run) if args.from_run else None,
                    override=per_repo("--override", args.override, sorted({it["repo"] for it in items}),   # M1-D2
                                      read_override_file, environ))
    todo = runner.remaining(items)[1] if args.resume else list(enumerate(items, 1))
    usd = round(sum(runner.expected(it) for _, it in todo), 4)
    out.write(f"replay {runner.run_id}: {len(todo)} session(s)"
              + (f" of {len(items)} (resume)" if args.resume else "")
              + f", variant {args.variant}, expected ${usd:.2f}, cap ${runner.cap:.2f}\n")
    if not args.yes:
        out.write("dry run (no session, no worktree; the variant is checked on a temp copy, removed) — add --yes to run\n")
        out.write("| # | 원본 | 예상 | skip | in_dir 치환 | 스키마 | 변형 | 다름 |\n|---|---|---|---|---|---|---|---|\n")
        rows = runner.dry_run(items)
        for r in (rows[n - 1] for n, _ in todo):
            out.write(f"| {r['n']} | {r['id']} | {_usd(r['expected_usd'])} | {r['skip'] or '—'} | "
                      f"{r['substitutions']} | {r['schema_source'] or '—'} | {r.get('variant_status') or '—'} | "
                      f"{'; '.join(r['differences']) or '—'} |\n")
        applies = sum(1 for n, _ in todo if rows[n - 1].get("variant_status") == VARIANT_APPLIES)
        out.write(f"variant {args.variant}: applies to {applies} of {len(todo)} session(s)\n")
        fits = {m: slim_fit([rows[n - 1] for n, _ in todo], m) for m in CUT_PARTS}     # 1.5.7 slim, 1.5.8 R1 diet
        for m, sf in fits.items():
            if sf is not None:
                out.write(slim_fit_line(sf, m) + "\n")
        if args.json:                                       # 1.5.7: the rows, to pick a sample from (dry_run_json)
            _write_out(args.json, json.dumps(dry_run_json(runner, [rows[n - 1] for n, _ in todo], fits),
                                             ensure_ascii=False, indent=1) + "\n", records)
        return 0
    rep = runner.run(items, resume=args.resume)
    stop = rep.get("stopped")
    if stop:
        left = sum(1 for r in rep["sessions"] if _resumable(r))
        again = ["engine.py", "replay", "run", "--run-id", runner.run_id, "--resume", "--yes"]
        again += ["--plan", args.plan] if args.plan else ["<the same selection>"]
        if args.variant != replay_variants.NONE:
            again += ["--variant", args.variant]
        if args.from_run:
            again += ["--from-run", args.from_run]
        for v in _repo_values(args.override):
            again += ["--override", v]
        if stop["reason"] == STATUS_INTERRUPTED:          # 1.2.0 RR1
            out.write(f"interrupted (signal {stop['signal']}) — {left} session(s) not run, spent "
                      f"${rep['spent_usd']:.2f}\ncontinue (only those run): {' '.join(again)}\n")
            return 128 + int(stop["signal"])
        out.write(f"stopped: the account's usage limit at session {stop['session']} (resets "
                  f"{_iso(stop['reset_at'])}) — {left} session(s) not run, spent ${rep['spent_usd']:.2f}\n"
                  f"continue after the reset (only those run): {' '.join(again)}\n")
        return 4
    out.write(f"done: {runner.run_dir} — spent ${rep['spent_usd']:.2f}\n")
    return 0


def add_parsers(sub, repo_type, parser_class):
    """engine.py replay plan | run | compare (cli registers; the parsing stays here with the command)."""
    rp = sub.add_parser("replay", help="1.2.0 M2: R0 replay of recorded judge / writer / leader sessions").add_subparsers(
        dest="action", required=True, parser_class=parser_class)

    def selection(x):
        x.add_argument("--records", metavar="DIR", help="the records folder (default: <engine home>/records)")
        x.add_argument("--repo", action="append", type=repo_type, help="owner/name (one each)")
        x.add_argument("--issue", action="append", type=int, help="Issue number (one each)")
        x.add_argument("--step", action="append", help="step id, or leader:<situation> for leader/<k> (one each)")
        x.add_argument("--kind", action="append", choices=KINDS)
        x.add_argument("--after-pass", action="store_true",
                       help="only review sessions whose step's previous attempt passed (1.2.0 L9, delta-review)")
        x.add_argument("--since", metavar="YYYY-MM-DD", help="sessions created on or after this day")
        x.add_argument("--limit", type=int, default=DEFAULT_LIMIT)
        x.add_argument("--per-step", type=int, default=DEFAULT_PER_STEP)
        x.add_argument("--all-tagged", action="store_true",
                       help="every original block / rerun / escalate session, past --limit")
        x.add_argument("--max-prompt", type=int, metavar="TOKENS",
                       help="1.5.8 R3: only sessions whose original's largest prompt of one turn (stream.jsonl) is at "
                            "most TOKENS (unknown: left out)")
        x.add_argument("--per-repo", type=int, metavar="N",
                       help="1.5.8 R3: at most N sessions of each repository per step (a sample of several)")
        x.add_argument("--checkout", action="append", metavar="O/N=PATH",
                       help="main checkout of a repository (default: state.json git.main_checkout)")

    x = rp.add_parser("plan", allow_abbrev=False, help="the sample and its expected cost (read only)")
    selection(x)
    x.add_argument("--json", metavar="OUT")
    x = rp.add_parser("run", allow_abbrev=False, help="replay the sample (dry run unless --yes)")
    selection(x)
    x.add_argument("--plan", metavar="FILE", help="a `replay plan --json` file (else the selection above)")
    x.add_argument("--variant", default=replay_variants.NONE,
                   help="none (control) | rebuilt (control of a text variant) | " + " | ".join(
                       n for n in replay_variants.names() if n not in (replay_variants.NONE,
                                                                       replay_variants.REBUILT_CONTROL)))
    x.add_argument("--from-run", metavar="RUN", default=None,
                   help="1.2.0 L5: a chained variant's (stage-select-plan) analyze replay run, <engine home>/replay/<run-id>")
    x.add_argument("--override", action="append", metavar="[O/N=]FILE", default=None,
                   help="1.4.0 P10: with --variant override — a contract overrides file (its texts beside it) the "
                        "replayed role sessions get instead of the ones they had. 1.5.0 M1-D2: a session gets its "
                        "repository's — O/N, else the file's checkout's origin, else the sample's one repository; "
                        "a sample of several repositories needs one each")
    x.add_argument("--json", metavar="OUT",
                   help="1.5.7: the dry run's rows (no --yes): variant_status, local_estimate, slim / diet — to pick a "
                        "sample")
    x.add_argument("--max-total-usd", type=float, default=DEFAULT_MAX_TOTAL_USD)
    x.add_argument("--yes", action="store_true", help="really run (paid sessions)")
    x.add_argument("--claude", default="claude", help=argparse.SUPPRESS)
    x.add_argument("--run-id", default=None)
    x.add_argument("--resume", action="store_true",
                   help="continue the run --run-id: only its sessions not started yet (same --plan / selection)")
    x = rp.add_parser("compare", allow_abbrev=False, help="§4.3 agreement of a run with the originals / a control")
    x.add_argument("run", metavar="RUN", help="<engine home>/replay/<run-id>")
    x.add_argument("--against", metavar="CONTROL", help="the control run (variant none)")
    x.add_argument("--repeat", action="append", metavar="RUN",
                   help="1.5.6 L2 A4: another run of the same sample and variant (one each) — decisions that flip")
    x.add_argument("--with", dest="with_", action="append", metavar="RUN",
                   help="1.5.6 L2 A4: a run of the same variant over other sessions (one each) — counted as one run")
    x.add_argument("--md", metavar="OUT")
    x.add_argument("--json", metavar="OUT")
    x.add_argument("--records", metavar="DIR", help=argparse.SUPPRESS)
    return rp
