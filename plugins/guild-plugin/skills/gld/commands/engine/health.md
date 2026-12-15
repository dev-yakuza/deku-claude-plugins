# HEALTH — the code health of a repository's default line (`engine.py health`, 1.4.0 H1)

**Read-only for the repository.** `health scan` reads the repository with git (never its working folder) and writes
one snapshot to the engine home: `<engine home>/health/<owner>/<repo>/<sha>.json` and one line of `index.jsonl`.
Nothing in an engine run reads it unless the repository turns `features.health-facts` on (below).

```bash
python3 -I <<SKILL_DIR>>/engine/engine.py health scan --repo OWNER/REPO --git REPO_ROOT
python3 -I <<SKILL_DIR>>/engine/engine.py health show --repo OWNER/REPO
python3 -I <<SKILL_DIR>>/engine/engine.py health trend --repo OWNER/REPO
python3 -I <<SKILL_DIR>>/engine/engine.py health candidates --repo OWNER/REPO --github
python3 -I <<SKILL_DIR>>/engine/engine.py health propose --repo OWNER/REPO --git REPO_ROOT --github --dry-run
```

| Action | Options | What it does |
|---|---|---|
| `health scan` | `--git DIR` (required, a local clone) · `--ref REF` · `--signals FILE` · `--force` · `--json` | The commit of the default line (`origin/HEAD`, `origin/main`, `origin/master`, `main`, `master`, `HEAD` — the line the engine reads the settings of) or `--ref`, measured once: a commit already scanned is `cached` unless `--force`. `--signals` = an `engine.py evolve signals --json` file: its review items counted per path (a local-model kind other than design / naming left out) |
| `health show` | `--sha SHA` (default the newest) · `--top N` (default 10) · `--json` | Totals, the top hotspots, the import cycles, the `shortcut: <limit>, <when to revisit>` comments (1.4.1 — the ones with no revisit condition first; the snapshot's `shortcuts`: every code file of the commit, so nothing git ignores), what was left out |
| `health trend` | `--json` | The newest snapshot's totals against the median of the snapshots 30–90 days older (base window): worse / better when the change is ≥ 5% and ≥ the metric's minimum (`data/health/rule.json` `trend`) |
| `health candidates` | `--github` or `--state FILE` · `--paths P …` · `--backpressure` · `--records DIR` · `--json` | 1.4.0 H1-4, read only: the refactor / safety-net Issue candidates of the newest snapshot and how many the caps allow now (below). Nothing is created |
| `health propose` | `--git DIR` (required: the switch of its default line) · `--github` or `--state FILE` (one required) · `--paths P …` · `--backpressure` · `--records DIR` · `--dry-run` · `--json` | 1.4.0 H1-9, `features.health-propose` (off: refused — except `--dry-run`, 1.5.0: the preview before a repository turns it on writes nothing, the report's `switch` `{on, why}` and one 「스위치 꺼짐」 line say it is off): the Issues the caps allow now as deterministic drafts (below), opened by the proposal-Issue device (the `health` row of `evolve issues`); `--dry-run`: a report, nothing is created |

All actions take `--repo OWNER/REPO` (required). Exit 0, 2 bad arguments, 4 refused (`refused: …`).

**What a snapshot holds** (schemas/health-snapshot, `gxengine/health.py`): the diff of the empty tree against the
commit makes every line an added line, so the D5 complexity numbers (`complexity.per_file`) are the numbers of the
whole tree — per production file: lines, functions, long functions (≥ 50 lines), the longest, max nesting, deep and
duplicated lines; the first-parent commits of the window (90 days before the commit — not the clock) that changed it
and those whose subject is a fix; the import graph (dart own `package:` and relative, ts / js relative, python
relative and package-internal; an alias or an import with no file is an `unknown` edge; barrels are no node),
fan-in / fan-out and import cycles; the test link (`tested` when a test imports it or is its name pair, `untested`,
or `unknown` for a language without an import table); the hotspot score (percentiles: complexity × change frequency
+ fixes + review items + untested). Left out: binary, generated and non-code files, `data/health/rule.json`
`exclude` globs (`.claude/**`), data-like files, barrels. What the engine cannot read is `unknown` / null, never 0.

**Fitness** (1.4.0 H1-5): `engine.py metrics fitness --health FILE` reads a `health show --json` file for the five
code health rows of `data/fitness.default.json` (target null; baselines of 2026-12-09).

**Retention**: the newest 30 snapshot files and the newest of each month are kept; `index.jsonl` keeps every line.
A scan takes 2–6 seconds on the two measured repositories.

**Candidates** (`health candidates`, design §5): the scored files in score order — a file whose folder or path the
next Issues touch (`--paths`) gets `next_overlap_bonus`; `safety-net` when it has no test, else `refactor`, with goal
numbers (the longest function under 50 lines and the cycle undone; otherwise nesting 2 less or the duplicated
lines halved). 1.4.1 lean ②: a file of the snapshot whose `shortcut:` comments name no revisit condition and
that is no such candidate already is a `shortcut` candidate (any language) — its rank is its hotspot score (0 when
unscored) + `shortcut_bonus`, its goal: write each one's condition or replace the shortcut; its draft
`refactor(health): <file> — 다시 볼 조건 없는 지름길 <n>개` lists the lines. Left out: a
language without an import table (not for `shortcut`), a file an open health Issue is about, a file an open pull request changes, a folder
cooling down (60 days after a health Issue closed as completed, 90 after one closed as not planned). Allowed now
(`data/health/rule.json` `caps`): at most 1 per cycle, 2 open `guild:health` Issues, 4 created in 30 days, 2 health
Issues among the last 10 the engine started, 4 open engine proposals of G1 (`guild:proposal`) and H1 together (1.4.0 merge 2: the device table's `total_open_max` in `data/evolve/issues.json` — one number with `evolve issues`), a
snapshot at most 7 days old, and none while the flow's merge queue is full (`--backpressure`). The cap state comes
from `--github` (gh, read only, at most 10 calls: the `guild:health` Issues with their `<!-- guild:health path=… -->`
first line, the open count of the device table's other rows (`guild:proposal`), the open pull requests' files; the last started Issues from the engine
records) or from `--state FILE` (a JSON object of `health_issues`, `proposals_open`, `held_paths`, `started`,
`next_paths`, `backpressure` — sprint plan passes it; the flow's checkpoint calls `--github --backpressure` when its
merge queue is full, `commands/engine/flow.md` 「The checkpoint's code health」); with neither, nothing is allowed (`no-state`) and the
list is shown.

**Propose** (`health propose`, design §5.4, `features.health-propose` — requires `health-facts`; read from the
settings committed on the default line of `--git`): the first `allowed` candidates of `health candidates` (the same
caps and state) as Issue drafts without a model session (decision H-5) — the title (`refactor(health): <file> — <goal>`
or `test(health): safety net for <file>`), the labels `guild:health` and `type:refactor` (the device adds a type label
only when the repository has it), and a body whose first line is `<!-- guild:health path=<file> -->` (what `health
candidates` reads back for the caps and the cooling), the evidence table (rank and hotspot score, lines, longest
function, nesting, deep and duplicated lines, changes and fix commits in 90 days, review items, test link, fan-in,
import cycle), the goal numbers with 「동작 불변, 기존 테스트 그대로 초록」 (a safety net: tests only, no production
change), and the scope (the folder cools 60 days after a merge, 90 after a close without one). The AC are that
Issue's analyze's. The drafts go to the proposal-Issue device (1.4.0 merge 2: the `health` row of `data/evolve/issues.json`,
`evolveissues.make_drafts` — the same device as `engine.py evolve issues`, `commands/engine/evolve.md` 「EVOLVE
ISSUES」): `features.health-propose` read again on the default branch through GitHub, the ledger
`<engine home>/evolve/<owner>/<repo>/proposals.jsonl` (a `created` line with `run` null, `source` health-propose, the
snapshot), one open Issue per path (the mark), duplicates and declines by fingerprint (a declined file comes back only
with new evidence — a later snapshot), at most 1 per call (the row's `run_max`) and the one open cap of every row's
label together (`total_open_max` 4). The body is the draft's (the device writes the mark line), the labels
`guild:health` and `type:refactor` when the repository has it. No `guild:triage` label: the triage meeting reads only
the engine's follow-ups (`guild:followup` with its marker), and a health Issue starts only when it is Ready
(`guild:ready`, or a sprint's refactor slot) — that is its wait for a person. Each result: `created`, `exists` (the
open Issue of that mark) or `skipped` with the reason. `--dry-run`: every draft reported with status `dry-run`, no
GitHub call. Starting a health Issue needs no question to a
person (decision H-7): the leader starts it inside the refactor slot or the flow's share, and a person merges.

**Sprint plan** (`commands/sprint/plan.md` 「Refactor slot」 step 2): with the switch on the leader passes the
`health candidates` output to the tech-lead, which drafts from those hotspots instead of reading git itself; the slot
rules and Phase 5's approval are unchanged.

## Method statistics — `metrics methods` (1.4.0 H1-7)

```bash
python3 -I <<SKILL_DIR>>/engine/engine.py metrics methods --repo OWNER/REPO
```

**Read-only** (the engine records only; writes nothing but `--md OUT` / `--json OUT`, never under the records).
Options: `--records DIR` (default `<engine home>/records`) · `--repo OWNER/REPO` (one each — what is shown; every
repository of the records is read, because the engine-level judgment needs them all) · `--since` / `--until
YYYY-MM-DD` · `--md OUT` · `--json OUT` · `--followup` (1.4.0 merge 2 H1-11, below; with `--github` the PRs' states
are read first — `--github` without `--followup` is refused).

Per template × step, in the template's window (its Issues of the last 90 days, or its last 30 when fewer): Issues,
retry share (attempts > 1 in the digest), returns, cost share, findings → change (the step's findings whose file the
next developer attempt changed), what the current step selection rules would have missed (`stages simulate`),
escapes (a rerun after the done gate, a PR review or a new comment, to that step). Flags (`data/health/rule.json`
`methods`): **sample-short** (fewer than 8 Issues — reported only), **drop candidate** (findings never acted on, and a
cost share ≥ 5% or findings → change < 10%), **add candidate** (escapes in ≥ 3 Issues, 2 of them under one path
prefix), **retry high** (≥ 80%); repeated new-template candidates (≥ 3). A flag in two repositories or more is
**engine level** — watch / the experiment ledger, never a repository proposal. How each may be applied (coordinator
decision 12-09): a drop is `p1-unsupported` (a proposal Issue for a person), an add a P1 override PR (after P1 is
merged). Nothing applies anything: `/gld evolve` and a person decide.

**Follow-up of a method change** (`--followup`, 1.4.0 merge 2 H1-11, design §6 M4): the method ledger
`<engine home>/evolve/<owner>/<repo>/method-ledger.jsonl` — `evolve pr` writes one `proposed` line per `method`
proposal its PR carries; `--github` reads each open one's PR (`gh pr view`, read only) and appends `merged` (the merge
time and commit) or `closed`. For a merged change: the template and step of its `method:<template>:<step>:<flag>`
evidence, the template's last 10 Issues (rule `methods.followup_issues`) before the merge against the first 10 after
it — escapes to the step, its retry and cost share. `waiting n/10` until ten ran, then `met` (escapes not up, and down
by the prediction's `escapes_fewer` when it names one) or `not-met`; escapes up → `revert-candidate` (a person
decides: the removal is an evolve `override` with a `delete_reason`). Its only write is the ledger's state lines.

## In an engine run — `features.health-facts` (1.4.0 H1-8, off by default)

Facts only — never a stop, a question or a new answer (design §4). With the switch on in the repository's settings
(stage 3+):

| Who | Gets | What |
|---|---|---|
| plan-gate leader | `plan_gate.health` + a generated section | the trend (`trend`: the totals worse than 30–90 days before) and the hotspots among the paths the Issue's title, body and `analysis.md` name (`hotspots`, at most 5). The leader may ask in its plan note that design judge the structure's fitness first |
| the design author (`data/health/rule.json` `plan_gate.roles`: tech-lead) | `in/health.md` | the same table within 1,500 tokens — never a review, qa or the done gate |
| done-gate leader | `done_gate.health` + a generated section | the changed production files of HEAD against the base snapshot: a longest function that grew to 50 lines or more, nesting up by 2 or more, a new production file without a test link, a new import cycle holding a changed file |
| the work log | 「코드 건강」 fold | the done gate's facts (`<records>/<N>/health-done.json`); the PR body and its disclosure ranking are unchanged |

The base commit's snapshot is the stored one; without it the engine scans the base once (a few seconds, the
engine home only). When the repository's last scan took longer than 10 seconds the engine does not scan: the
plan gate gets that last snapshot marked `stale` and the done gate gets nothing. A failure is one `health not
given` line in engine.log — the step goes on.
