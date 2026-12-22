# EVAL — the evaluation set's tools (`engine.py evalset`, 1.2.0 M10 · 1.3.0 V1)

The engine's development tools that score an engine version on frozen real Issues (design
`v130/v1-eval-evolve-design.md`). They change no repository flow and need no feature switch. The cases quote
private Issues: they live outside every repository (default `<engine home>/evalset/cases`), and every command refuses
a cases or drafts folder inside a tree of this plugin.

## Drafts from the merged PRs — `evalset propose --from-merged` (1.3.0 V3)

```
python3 -I <<SKILL_DIR>>/engine/engine.py evalset propose --from-merged --git REPO_ROOT --repo OWNER/REPO --out DRAFT_DIR
```

Read only over the checkout `--git` (its default line: `origin/HEAD`, `origin/main`, …) and GitHub (unless
`--no-github`):

- every case of `--repo` in the cases folder (`--cases DIR`, default `<engine home>/evalset/cases` when it is there)
  whose engine PR is merged on the line gets a **`hidden`** block — the tests that PR added or changed, by blob sha
  (never the text), each `behavior` (imports only what the base has) or `api` (imports a file the PR created —
  reported, never scored), the support files (helpers, fixtures), the command by the repository kind (`pnpm … vitest
  run {files}`, `flutter test {files}`, `python3 -m pytest {files}`) and `human_touched` for the tests changed on the
  branch after the PR was created (the original's records, `--records DIR`). The copy goes to `--out` as a draft;
- every person's merged PR (`--since YYYY-MM-DD` on) that closed an Issue and changed a test becomes a new draft: the
  Issue as it was before the PR's base (comments after it cut, state OPEN; the body is today's), base = the PR's
  change base, `hidden` from the PR, must_change = its production paths. A PR that closed no Issue gives none (its
  text alone would give the answer away); so does every person's PR under `--no-github` (the Issue is read from
  GitHub). Small first, the templates in turn, at most `--count`.

`DRAFT_DIR/MERGED.md` lists the drafts and what was skipped and why. Nothing is written over a file. A person checks
each block (files, kind, cmd, cwd), verifies it (below) and copies it into the cases folder.

`evalset propose` without `--from-merged` drafts cases from the engine records (`--records DIR`, `--repo OWNER/REPO`,
`--count N`, `--checkout OWNER/REPO=PATH`), as in 1.2.0.

## Fail to pass — `evalset hidden verify` (1.3.0 V4)

```
python3 -I <<SKILL_DIR>>/engine/engine.py evalset hidden verify --case CASE_ID --checkout OWNER/REPO=REPO_ROOT --write
```

A hidden test counts only when it is a fail-to-pass pair: written over the case's base it **fails**, and on the
merged commit it **passes every one of `--runs` runs** (default 3; a mixed answer is flaky — not verified). For each
case (`--case ID`, default every case with `hidden` in `--cases DIR`): a clone of the user's checkout pinned at the
base (the checkout is only read — `--checkout OWNER/REPO=PATH`, else the original's main checkout under
`--records DIR`), a detached worktree with the repository's worktree_prepare files, the behavior files' command run
through the run boundary (srt, the heavy-run lock — as an Issue's run step), then the merged commit. The api files
are run beside it and only reported. No session, no cost. A table; exit 0 when every case is verified, 1 when one is
not. `--write` puts `hidden.verified` (at, base_fail, merge_pass, merge_runs, flaky, engine) into each case file —
nothing else of it changes.

## Running with hidden tests — `evalset run` (1.3.0 V5)

```
python3 -I <<SKILL_DIR>>/engine/engine.py evalset run --checkout OWNER/REPO=REPO_ROOT --max-total-usd 60 --yes
```

`evalset run` (1.2.0 M10b: each case — `--case ID`, default every case of `--cases DIR` — end to end with an engine
tree, `--engine DIR`, on a clone pinned at its base, the user's checkout `--checkout OWNER/REPO=PATH` only read, else
the original's main checkout under `--records DIR`; a fake GitHub; a dry run unless `--yes` and `--max-total-usd`;
`--run-id ID --resume` goes on with a stopped run) runs a case's hidden tests **after the engine ended** — the clone never holds them while the
engine runs: a worktree at the run's branch head with the prepare files, the hidden files written over it (a path the
branch changed too is listed in `overlaid_branch_file`), the behavior files' command (Solved = exit 0) and the api
files' (reported) through the run boundary. The result's `hidden` says ran / not-run (with the reason), solved,
whether the case's tests are F2P-verified (only then does Solved count), each run's exit and log
(`<run dir>/cases/<n>-<id>/hidden/`). A case without `hidden` gives the same result as before.

## Scoring — Solved, merge-ready, codebase-fit (1.3.0 V6)

`evalset run` also records, for every case it ran, **merge-ready** — (a) the last exit of the repository's `lint`,
`typecheck` and `build` commands (the engine's run step of that name; a command the settings name that the run did
not run is run once after it, `setup` first) and (b) the run's own review judgment (the last verdict of every review
step, the last done-gate answer; no new session) — and **codebase-fit**, reported only: the complexity numbers of the
run's change, its new files, the base test files it deleted, the comment facts, and with hidden tests the merged PR's
numbers, the ratio of production lines added and the paths the run changed that the PR did not. The names and
numbers are `data/evalset/score.json`. 1.5.0: a case without hidden tests gets `fit.outside_pr` instead — the changed
paths outside the case's `must_change`, test paths and `docs/specs/` left out — and every ran case
`done_gate_reruns`, how many times the done-gate answered `rerun` (an older result has neither: `evalset compare`
works them out from the case and the kept case folder).

`evalset score` (`--cases DIR`, `--control VERSION`, `--md OUT`, `--json OUT`) adds a table of its own for them — Solved counts only F2P-verified cases; merge-ready (a) is absolute,
(b) and fit are for a comparison with a control. A report of results without them has no such table.

1.5.0: `evalset score` gives one row per **engine version and run** — two arms of one engine version (a control and
a variant) are two rows, `VERSION (RUN)` (a version with one run keeps its plain name); `--by version` mixes the runs
of a version in one row as before. `--control` takes a run id or such a row name too. The case rows are
`case #repeat (run)` with the minutes and the arm's variant (`--variant` name, else `patch <sha>` / `override <sha>`).
The AC cell adds `채점 n/m · 미채점 k`: how many results the AC agreement judged, and how many it could not (no
done-gate in the case, or ACs that do not pair) — those still pass as before; the count only shows it. 1.5.6: the
done-gate's AC verdicts are paired by **AC text** when the case's ACs and the run's analysis both have it (one to one,
each the other's single best, at least half alike by character bigrams — the numbers play no part): an analysis
that numbers the same ACs otherwise is judged, and one that says other things under the same numbers is not (a row
cell `AC 내용 다름`). Without texts on both sides the AC numbers decide as before (`AC 번호 다름`).

## Trying a switch — `evalset run --config-patch FILE` (1.3.0 V7)

```
python3 -I <<SKILL_DIR>>/engine/engine.py evalset run --config-patch PATCH_FILE --max-total-usd 60 --yes
```

`PATCH_FILE` is a JSON object (for a switch: `{"features": {"dashboard": true}}`) merged into each case's
`.claude/guild/config.json` at its base (a JSON merge patch: an object merges key by key, `null` deletes). The clone's
default branch is pinned at **one commit over the base** whose only change is that file — the run starts from it, the
changed paths are counted from it, and the user's checkout gets no ref and no object. Patched settings the engine
would refuse are refused before anything runs. run.json and every result carry the file's sha256 (and the commit), so
a control and a variant are told apart; `--resume` with another file is refused. 1.5.6: the one patch goes into
every case's base, so when the cases are of several repositories it may set only an arm's condition — `features`,
`allowed_models`, `allowed_efforts`, `run_timeout_min`, `irreversible_levels`, `followups_dry_run`; a key of one
repository's own settings (`commands`, `toolchain_prepare`, `path_rules`, `registry_hosts`, `cache_env`, …) is
refused before anything runs (run each repository's cases apart with `--case`, and compare them apart).

## Trying contract overrides — `evalset run --override FILE` (1.4.0 P11)

```
python3 -I <<SKILL_DIR>>/engine/engine.py evalset run --override DIR/overrides.json --max-total-usd 60 --yes
```

`FILE` is a repository contract overrides file (`commands/engine/contracts.md`) with its texts beside it as in the
repository (`DIR/text/…`), checked as the engine's start checks it — an invalid one is refused before anything runs.
The file, its texts and `features.repo-contracts` on go into the same one commit over each base as `--config-patch`
(with both, one commit). run.json `overrides` {sha256, file}, every result `overrides` {sha256, commit, blob — the
manifest's git blob, as the Issue's state records it}; the control key holds it (a run with other overrides is no
control of one without); `--resume` with another file is refused.

The file is one repository's, and a run's cases may be of several (1.5.0 M1-D2): `--override [O/N=]FILE` goes over the
bases of its repository's cases only — `O/N=` names the repository, else it is the origin of the checkout the file is
in, else (all cases of one repository) that one. Cases of several repositories need one each (`--override
O/N=FILE --override O2/N2=FILE2`); a file whose repository cannot be told, an `O/N` its checkout's origin
contradicts, one of no case and a repository with none are refused before anything runs. run.json `overrides` of
several repositories: file null, sha256 of all, `repos` {O/N: {sha256, file}}; a result carries its repository's.

## Trying a persona — `evalset run --variant persona-lean` (1.4.1 lean ④)

```
python3 -I <<SKILL_DIR>>/engine/engine.py evalset run --variant persona-lean --repeat 2 --max-total-usd 130 --yes
```

`persona-lean` puts the lines 1.4.1 lean ① changed (the reuse order, every place a change reaches) into each base's
`.claude/agents/developer.md` and `tech-lead.md` — the files the engine reads as those roles' session bodies — inside
their persona region; `persona-lean-off` takes them out of a base that has them (after `/gld update`). A base whose
persona does not hold the lines it replaces exactly once (it has them already, or the repository edited them) is
refused for that case. The files go into the same one commit over each base as `--config-patch` (with either, one
commit); run.json `variant`, every result `variant` {name, commit}; the control key holds the name;
`--resume` with another variant is refused. The control is the same cases without `--variant`.

## Knowledge in a case — `evalset run --seed-knowledge [--seed-knowledge-from DIR]` (1.5.0)

```
python3 -I <<SKILL_DIR>>/engine/engine.py evalset run --config-patch PATCH_FILE --seed-knowledge-from FACTS_DIR --repeat 2 --max-total-usd 80 --yes
```

A case's engine home is new, so the knowledge switches (`knowledge`, `knowledge-triggers`, `knowledge-usage`) have no
store there and do nothing. `--seed-knowledge` puts the base's ⑥ facts into each case's engine home before its
engine runs — `knowledge ingest --checkout <the clone> --ref <the base>` with the engine tree under evaluation; a
refused ingest is the case's infra failure (a knowledge arm without its store would measure nothing).
`--seed-knowledge-from DIR` (implies it) writes the `*.md` of DIR — a repository's facts folder today, with the
Applies lines a merged PR added — over the base's `.claude/guild/knowledge/facts/` in the same one commit over each
base as `--config-patch` (both arms the same commit), so a case's old base still gets today's Applies lines — 1.5.6:
in place of the base's facts: a base facts file DIR has not is taken out in that commit (the row's notes name it), so
the case starts with DIR's facts and no others. Turn the
switches on with `--config-patch` (`{"features": {"knowledge": true, …}}`), in both arms when only the switches on
top of knowledge are measured. run.json and every result carry `seed_knowledge` {from, sha256} (a result also the
commit); the control key holds it; `--resume` with another seed is refused.

A facts folder is one repository's (1.5.0 M1-D2 — one folder written over every case's base wrote one repository's
facts over another's): `--seed-knowledge-from [O/N=]DIR` is for its repository's cases only, its repository told as
`--override`'s (`O/N=`, else the origin of the checkout DIR is in, else the cases' one repository), one for each
repository of the cases (`--seed-knowledge-from acme/app=DIR1 --seed-knowledge-from acme/web=DIR2`). Refused before
anything runs, besides `--override`'s refusals: a base that has facts files none of whose names is a file of DIR
(another repository's facts). A result carries its repository's `seed_knowledge`; run.json's of several
repositories has from null, the sha256 of all and `repos` {O/N: {from, sha256}}.

## Control and variant — `evalset run --repeat 2`, `evalset compare` (1.3.0 V8)

```
python3 -I <<SKILL_DIR>>/engine/engine.py evalset run --repeat 2 --run-id CONTROL_ID --max-total-usd 300 --yes
python3 -I <<SKILL_DIR>>/engine/engine.py evalset compare CONTROL_ID VARIANT_ID --md COMPARE_MD
```

A change is adopted only when it moves the set by more than the set's own noise (design §2.2). Run the unchanged
engine twice (`--repeat 2`: the cases repeat by repeat; the second repeat's results are `<id>.r2.json`) — the
control — and the changed engine (`--engine DIR`, or `--config-patch FILE`) twice — the variant. `evalset compare
CONTROL VARIANT` (run ids or run folders; `--cases DIR`, `--md OUT`, `--json OUT`) pairs them by case:

- **f** = the control's cases whose Solved flipped between its repeats; **c** = the control's median cost spread
  (at least 10%);
- **adopt** when Σ Solved of the variant ≥ the control's + f + 1 with no merge-ready (a) failure and no
  must_not_change path changed; **discard** when ≤ the control's − f − 1, or when the variant deleted a base test
  file or changed a must_not_change path (an absolute line); **adopt-cost** when it is not worse and its median cost
  is lower by more than c; otherwise **inconclusive** — the normal answer for a small change (run a third repeat of
  each only when the expected gain is large).

**An arm of several runs** (1.5.0): `evalset compare A-r1,A-r2,A-2117 V-r1,V-r2,V-2117` — each arm a comma-separated
list of runs (a long case or a repeat run apart, e.g. to stay inside a two-hour background limit). The runs' results
are pooled and each case's repeats numbered again in the order given; runs of one arm that differ in engine commit or
version, config patch, overrides or variant are refused (one arm is one condition).

**Leaving a void result out** (1.5.6): `evalset compare A-r1,A-r2 V --exclude A-r2:word_app-2146 --exclude
A-r1:app-3:2` — `RUN:CASE[:N]`, repeatable: the results of CASE in RUN (that run's own repeat N, else every repeat)
are left out before the pooling, from the verdict and the 적합·결말 table alike. Use it for a repeat an
infrastructure failure ended but recorded as an ending (a disk-full engine error that became `needs_human`, a runner
that died collecting) — it would otherwise sit in the control's range and mean. An exclude that names no result of
the two arms is refused (a typo is not silently nothing); the report lists what was left out (`excluded` in
`--json`, a line above the table).

**적합·결말** (1.5.0): below the verdict a second table, shown only — the verdict, f and c never read it. Per case,
control → variant: the ending (done runs / runs, the stop steps of the others), minutes, production lines added
(`fit.run.prod_added`), new files (`fit.new_files`), changed paths, paths outside the PR (`fit.outside` with hidden
tests, else `fit.outside_pr`), the done-gate's reruns (a sum) and cost; beside the control's value its range between
repeats, and ↑ / ↓ when the variant's mean is outside that range. `--json` has the same rows (`fit_rows`). The header
names each run's `--variant` and `--config-patch` file.

The rule's numbers are `data/evalset/deviation.json` (a person changes them). Solved counts only F2P-verified hidden
tests. **Control cache**: a run from a committed engine tree records its engine commit and a control key (engine
commit + config patch + case ids) in run.json; the dry run of a run with the same key names the finished runs that
have it — compare against one of them instead of paying for the control again.

## Long runs — cut cases and their cost (1.5.0)

A case cut short — the runner stopped (`kill <pid>`: SIGTERM), killed, or the usage limit — keeps what its sessions
spent: the runner sums every recorded session of the case's engine home (its facts, else its stream's last result —
the engine's totals are written only when a session ends) into `cost_usd_partial` on the case's row in run.json and
on its result, and the case's cost is the larger of that and the engine's totals. A runner that was killed outright
gets the same sum when `--resume` starts (`killed_cost_usd`). The run's spend and so the `--max-total-usd` cap hold
it; `evalset compare` marks such a cost `A*` / `V*`.

`--resume` (1.5.0) goes on with a cut case **where it was** — an interrupted case, or one a killed runner left
`running` — when its folders are still there: the case folder (the engine's state, the fake GitHub) and the run's
temp folder (the clone and its bare origin; an interrupted case's is kept for this). The engine is started on it
again (`dev` continues an Issue with state), the human answers go on from where they were, the result's minutes add
up the segments and its cost holds every session; the row and the result say `resumed`, the run's resume entry
`continued`, and `evalset compare` marks the ending `↻`. A case without its folders runs from the start as before
(its folder set aside as `.attempt-k`; `restarted` with the reason). `--case-wall-min N` bounds one case's engine
calls (minutes, default 480).

1.5.6: the human answers a case took are written to `<case folder>/human.json` before each is handed to the engine,
so a runner killed outright (no row.json) goes on from there instead of from the first answer (the row says
`human_answers_from`). A cut case nobody resumes keeps its clone and bare origin under
`<engine home>/tmp/evalset/<run>/<n>` — every `evalset run` (the dry run too) names such folders of runs whose runner
is gone (`kept for --resume: …`); `--resume` of that run continues them, removing the folder gives them up (a later
`--resume` runs them from the start).

## A runner that outlives the conversation — `--detach`, `evalset wait`, `evalset stop` (1.5.0)

```
python3 -I <<SKILL_DIR>>/engine/engine.py evalset run --run-id RUN_ID --max-total-usd 80 --yes --detach
python3 -I <<SKILL_DIR>>/engine/engine.py evalset wait --run-id RUN_ID --until case --timeout-min 110
python3 -I <<SKILL_DIR>>/engine/engine.py evalset stop --run-id RUN_ID
```

A run of several hours does not fit a two-hour background command, and the conversation may not start one with a
shell `&`. `evalset run … --detach` has the engine start the runner in a session of its own — the same detached
supervisor `sprint run` and `flow run` use — and returns at once with the run id, the pid and the log
(`<run dir>/runner.log`; the exit code in `runner.rc`). Every runner writes `<run dir>/runner.pid` (its pid and start
time). A runner of the same run id that still lives is refused (exit 3). It holds the heavy-run lock per case as
before. A dry run (`--detach` without `--yes` / `--max-total-usd`) starts nothing.

- `evalset wait --run-id ID` reads run.json and the runner every minute — no session, no token: exit 0 when the run
  ended (`--until done`, the default) or a case ended (`--until case`, one line per case), 3 after `--timeout-min`
  (default 100), 4 when the runner is gone and the run has not ended (continue it with `--resume --detach`). The
  conversation waits with it as a background command and wakes per case.
- `evalset stop --run-id ID` sends SIGTERM to that one pid (never a process group or a name match): the runner stops
  cleanly, the running case is cut and `--resume` goes on with it. Exit 3 when no runner lives.

The dry run also gives each case's expected minutes (the original's × 1.2) and their sum, marks a case expected past
half of `--case-wall-min` (⚠: it may be cut), and suggests `--detach` for a run past two hours.

## The machine, not the engine — one run per cases folder, a full disk, a failed collect (1.5.0 M2)

```
python3 -I <<SKILL_DIR>>/engine/engine.py evalset run --run-id RUN_ID --max-total-usd 80 --yes --min-free-gb 20
```

A case can fail for the machine it runs on rather than for the engine under evaluation. Such a case is infra-failed
with `env` {kind} on its run.json row — never a scored ending — and `--resume` runs it again:

- **One run per cases folder.** A run holds the cases folder's lease (`<folder>.gld-run`, a lock released when its
  process ends however it ends) from before it writes anything to its end; a second `evalset run` of the same folder
  (`--detach` too) — or `evalset hidden verify --write` — is refused before it starts, naming the run that holds it
  (wait for it with `evalset wait`); the dry run says so (⚠). The per-case lock (mode 0 while an engine runs) never
  takes over another live run's lock and never gives a folder back a mode its owner cannot list. A case that still
  meets a locked folder is `cases-locked`; the run stops there and the rest are `not-started: cases-locked`.
- **A full disk.** The run is refused, and before each case the rest are `not-started: disk-full`, when the run's disk
  has less than `--min-free-gb` free (default 10; 0: no check). An engine that stopped on `No space left on device`
  (its engine error is recorded as a needs_human stop) is `disk-full`, not that stop; the run stops there. When a case
  ends, its engine caches (`<case>/gld/cache`, `<case>/hidden/gld/cache` — toolchain copies, a flutter SDK ≈4.7 GB)
  are removed; its records, engine output and fake GitHub stay (`caches_removed` on the row). A cut case keeps them
  to go on.
- **A failed collect.** An exception while the result is read after the engine ended is `collect-failed`: the case's
  temp folder (its clone) is kept and `--resume` collects the result again from its folders — no engine call
  (`recollected` on the row). An ImportError there (the runner's python changed under it — no `brew upgrade` during a
  run) is `runner-broken` and stops the run. An exception in the after-run checks or the hidden tests (a refused run
  render) leaves that check out (`after_run_error` on the row) and never ends the run; neither does any one case's
  exception.

A run that stops for one of these exits 4 with the `--resume` line. `--resume` also reads the rows an earlier runner
wrote this way: an infra-failed row whose PermissionError is in the cases folder, a `ran` row with no outcome, a `ran`
row whose engine stopped on a full disk.

## The experiment ledger — `engine.py experiment` (1.3.0 V9)

```
python3 -I <<SKILL_DIR>>/engine/engine.py experiment new --hypothesis HYPOTHESIS --kind instruction --patch PATCH_FILE --evidence EVIDENCE_ID
python3 -I <<SKILL_DIR>>/engine/engine.py experiment record EXPERIMENT_ID --compare COMPARE_JSON --verdict inconclusive --approver NAME
python3 -I <<SKILL_DIR>>/engine/engine.py experiment list
python3 -I <<SKILL_DIR>>/engine/engine.py experiment show EXPERIMENT_ID
```

Every change tried on the engine is one experiment, **the discarded and inconclusive ones too**, in
`<engine home>/evolve/engine/experiments.jsonl` (append only; outside every repository — it points at private
evaluation runs) with its `experiments/<id>/change.patch`.

- `new`: the hypothesis, the kind (`instruction` · `switch` · `model` · `threshold` — the evaluation set, the scorer
  and the deviation rule are no kind: a person changes them), the change (`--patch`: a `git diff` of the engine
  development tree's `exp/<id>` branch, never pushed), what led to it (`--evidence ID`, one each), the engine base
  (`--base COMMIT`), `--json`. Earlier experiments on the same paths whose verdict was discard or inconclusive are
  shown first.
- `record ID`: `--replay RUN`, `--control RUN`, `--variant RUN`, `--compare FILE` (an `evalset compare --json`
  file: its numbers and computed verdict are copied), `--verdict`, `--reason` (needed when the verdict is not the
  compare's: an exception to the deviation rule is a person's), `--approver NAME`, `--account DIR` (the account's
  directory name; default the name of `GLD_ACCOUNT_DIR`), `--cost USD`, `--commit SHA` (where an adopted change
  landed), `--followup TEXT` (after release: the prediction against what happened), `--json`.
- `list` / `show ID` (`--json`): every line of an experiment merged.

No email address is ever written into the ledger — such a value is refused.

## Locking the evaluation — `evalset freeze`, the cases' lock, `eval_touched` (1.3.0 V10)

```
python3 -I <<SKILL_DIR>>/engine/engine.py evalset freeze --reason REASON
```

The set the engine is judged by is changed only by a person (design §3.4):

- `evalset freeze --reason TEXT` (`--cases DIR`) writes `<engine home>/evalset/freeze.json`: the sha256 of every
  case file and snapshot, each case's hidden blob shas and command, and the deviation / scoring data
  (`data/evalset/deviation.json`, `score.json`). From then on `evalset score` and `evalset compare` over that folder
  check it first: anything different puts **평가 바뀜** at the top and judges nothing (no verdict, no AC or control
  judgment) until a person freezes again.
- While an evaluation run's engine runs, the cases folder is unreadable (mode 0; a `<folder>.gld-lock` marker beside
  it — the next evalset command gives a folder back its mode when the run that locked it is gone). 1.5.6: the marker
  also names the engine's process group — a runner killed outright leaves its engine running in a session of its
  own, and the folder stays locked (every evalset command over it refused, naming that group and `kill -TERM -<group>`)
  until that engine is gone too; before, the next run took the dead runner's marker as stale and opened the folder
  while the orphan engine could still read it. Each run starts by locking it and trying to read it as the same user
  its sessions run as; if that still reads, the run is refused.
- An experiment whose patch touches the evaluation itself (`gxengine/evalset.py`, `evalrun.py`, `evalgh.py`,
  `evalhidden.py`, `evalcompare.py`, `schemas/evalset-*`, `data/evalset/*`) is marked `eval_touched`; the ledger
  refuses `adopt` / `adopt-cost` for it — a person decides.

## After the merge — `metrics aftermath` (1.3.0 V11)

```
python3 -I <<SKILL_DIR>>/engine/engine.py metrics aftermath --git REPO_ROOT --repo OWNER/REPO --json AFTERMATH_JSON
```

What became of the merged PRs, read only from the checkout `--git` (its default line), the engine records
(`--records DIR`: which PRs are the engine's — their `pr-created` numbers) and the digest (`reverted` lines); GitHub
only with `--github` (a PR labelled bug also counts as a fix):

- **reverted** — a commit that says `This reverts commit <one of the PR's commits>` or is titled `Revert "<the PR's
  title>"`, or a digest `reverted` line;
- **follow-up fix** — a `fix` / `hotfix` / `bugfix` commit within `--window-days` (default 60) after the PR whose
  removed or changed lines (whitespace changes left out) were made by the PR (`git blame -w`, a simplified SZZ);
- **churn** — the share of the PR's added lines that are no longer its own at the end of the window.

Engine PRs and the PRs outside the engine side by side (`--since` / `--until` by merge day). A PR the records name
that is not on the line is listed with the reason. Reported only (1.3.0): the fitness rows `post-merge-revert` and
`post-merge-fix` read its `--json` (`metrics fitness --aftermath FILE`), target null. 1.4.0 G1: the fitness row `goal-proposal-adoption`
(increase, target null) reads `engine.py evolve outcomes --json` files (`metrics fitness --outcomes FILE`, one per
repository): (adopted + done) / made of the goal proposal issues — `commands/engine/evolve.md` 「EVOLVE OUTCOMES」.

1.4.0 H1-5: the fitness code health rows `health-long-per-kloc`, `health-deep-per-100`, `health-dup-per-100`,
`health-untested-hotspots` and `health-import-cycles` read a code health snapshot of the repository
(`engine.py health show --repo OWNER/REPO --json`, commands/engine/health.md) given as `metrics fitness --health FILE`
(one per repository), target null; without one they say `--health` is needed.
