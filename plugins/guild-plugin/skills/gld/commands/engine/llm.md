# LLM — the local model of this machine (`engine.py llm …`, 1.3.0 L1)

A local model (Ollama on this machine, loopback only) compresses and classifies **text fields of the engine records**
for people who look at them: an Issue's story on the dashboard, the kind of a red run (`lint`, `doc-lint`, …). Its
answers are a display and a clue only — **never** a judgement, a route, a GitHub write or a role's instruction, and an
engine run never waits for that work, calls it or reads it. With the model off or wrong the engine runs byte for byte
the same. (The one exception is a separate switch: with `features.local-test-cases` an engine run gives its test-cases
session to the review model first and falls back to Claude — "In an engine run" below.)

It runs only when both are on: the repository's switch `features.local-llm` (off by default — its engine settings
at the base commit, `.claude/guild/config.json`) **and** this machine's settings `<engine home>/llm.json` (written by `llm setup`; no file =
off). `GLD_LLM=off` in the environment turns every command and the worker off at once. The plugin installs neither
Ollama nor a model (`ollama pull qwen4:35b-a3b-q4_K_M`).

```bash
python3 -I <<SKILL_DIR>>/engine/engine.py llm status
python3 -I <<SKILL_DIR>>/engine/engine.py llm setup
python3 -I <<SKILL_DIR>>/engine/engine.py llm setup --review
python3 -I <<SKILL_DIR>>/engine/engine.py llm run --dry-run
python3 -I <<SKILL_DIR>>/engine/engine.py llm run --repo OWNER/REPO --issue N
python3 -I <<SKILL_DIR>>/engine/engine.py llm worker --detach
python3 -I <<SKILL_DIR>>/engine/engine.py llm eval-set build --task run-failure-kind --out DIR
python3 -I <<SKILL_DIR>>/engine/engine.py llm eval --task run-failure-kind --set DIR --runs 3
```

| Command | Arguments | What it does |
|---|---|---|
| `llm status` | `[--json]` | the machine settings (on / off and why), the server (version — older than 0.9.0 is off), the model (digest, loaded or not), mode and limits, 1.5.6 L2: a `review:` line (the review model, its num_ctx set and on the server now, 1.5.8 R1 `thinking off` when off, the seats, the last smoke and its thinking tokens, `smoke-stale` and why), each repository's `local-llm`, the cache (ok · fallback · stale per task), the calls (today, 7 days, fallback rate, last code) — the server is asked without generating anything |
| `llm setup` | `[--model M]` (default `qwen4:35b-a3b-q4_K_M`) `[--base-url U]` (default `http://127.0.0.1:11434`) | asks the server for the model (`/api/tags`, no generation) and writes `<engine home>/llm.json` (0600, `enabled: true`, the model's digest). Refused (exit 4): an address that is not a loopback one, a model the server does not have, Ollama older than 0.9.0, `GLD_LLM=off` |
| `llm setup --review` | `[--model M]` (default `gld-review`) `[--base-url U]` `[--no-smoke]` `[--steps S,…]` `[--thinking on\|off]` `[--size-ratio R]` (1.5.8 R1) | 1.5.6 L2 stage A (the measurement; 1.5.11 R2: also an engine run's test-cases seat, "In an engine run" below): the review model — a Modelfile with `PARAMETER num_ctx 65536` made with `ollama create gld-review -f Modelfile` — on the loopback server: its digest, its num_ctx from `/api/show` (32768–98304, else refused) and one **smoke** session: a judge-shaped `claude -p` of the review-tests seat whose server is the local model (same argv, settings and sandbox; `ANTHROPIC_BASE_URL` the loopback address, the CLI's own config folder `<engine home>/llm/claude-config`), in a disposable layout, under the heavy-run lock (exit 4 when held), the model unloaded at the end. Writes `llm.json` `review` (enabled, model, base_url, num_ctx, digest, steps, the time limits, `smoke` {at, ok, CLI version, digest, end, code, turns, tokens}); the step-1 settings stay as they are. A failed smoke is written and exits 4; a new CLI version or model digest makes it stale (`smoke-stale`) until the next one passes. 1.5.8 R1: `--thinking off` sets `review.thinking` off (without the option the set value stays; a new block: on) — every local session then gets the CLI's `MAX_THINKING_TOKENS=0` (a Claude session never: a parent's value is scrubbed for all); the smoke runs with the set value and records `thinking` and the `thinking_tokens` its stream counted — with thinking off more than 200 fail it (`thinking-not-off`: the means does not reach the model), and a smoke of another thinking value is stale. 1.5.8 T: the env value alone never reached the model (CLI 2.1.352 sends no `thinking` field to a model it does not know; Ollama thinks without it) — a thinking-off session (smoke and replay alike) now runs behind the engine's loopback **thinking relay**, which sets `thinking: {"type": "disabled"}` on every `/v1/messages` body; the smoke asks for a small reckoning first and also records `thinking_blocks` / `thinking_chars` of its stream, `thinking_means` relay and the relay's counts — one thinking character, more than 200 tokens or no request disabled by the relay fail it; a thinking-off smoke without `thinking_means` (the R1 ones) is stale, so run `llm setup --review --thinking off` again. `replay compare` of a thinking-off run checks every started session's stream (`thinking_off`) and opens with a ⚠ line when one shows thinking. `--size-ratio R` (0.5–0.8; without it the set value stays, a new block 0.6) sets `review.size_ratio`: a local session starts when its estimated input is ≤ R × num_ctx (it changes no session: no smoke goes stale). `engine.py replay run --variant provider:local` and an engine run's local seat (1.5.11 R2) use it. 1.5.8 R3: `--steps review-tests,…,test-cases` sets `review.steps` (some of the seven review seats and the writer seat `test-cases`; without it the block's stay, a new block gets the review seats) |
| `llm run` | `[--task T]…` `[--repo OWNER/REPO]` `[--issue N]` (with `--repo`) `[--limit K]` `[--dry-run]` | one batch now, under the rules below (skipped: `skipped: <why>`). `--dry-run` lists the due work and calls nothing. Off: exit 4 |
| `llm worker` | `[--interval S]` (default 120) `[--idle-exit MIN]` (default 30; 0 = never) `[--detach]` | keeps the work done: one turn (as `llm run`) every interval; one worker per engine home (`<engine home>/llm/worker.pid`; a second one: `locked: …`, exit 3); it ends when the machine's local model is off or after `--idle-exit` minutes without a call. `--detach` starts it in the background (`<engine home>/llm/worker.log`, `worker.rc`) — nothing when one runs. A dashboard watcher (`engine.py dashboard watch`) starts one the same way when this machine's local model is on and a repository's `features.local-llm` is on; the watcher itself never calls the model |
| `llm eval-set build` | `--task T` `--out DIR` `[--repo OWNER/REPO]…` `[--limit N]` `[--since YYYY-MM-DD]` | freezes the inputs of the records into `DIR/cases/<id>.json` (0600) with `expected` empty — a person fills it (a red run the rules classify gets the rule's kind). An existing case (and its answer) is kept. Never inside the records; keep sets outside every repository (`~/.gld/llm-eval/<task>/`) |
| `llm eval` | `--task T` `--set DIR` `[--runs 3]` | every case `--runs` times without the cache; prints the scores and writes `DIR/runs/<ts>/` (`results.jsonl`, `summary.json`; issue-story also `stories.md` for a person to check the facts). Holds the worker and heavy-run locks for the whole run (exit 4 when either is held) |

Tasks (`llm.json` `tasks`): `issue-story` (an Issue finished or stopped in the last 14 days: one or two Korean
sentences of how it went — never how it ended; checked: every number and `#N` is in the input, no outcome word, at
most 240 characters) and `run-failure-kind` (a red run whose detail is run-nonzero / required-check-fail and that the
rules of `data/llm/run-failure-rules.json` leave `unknown`: a closed kind and one log line copied exactly). An
answer that fails its check is not shown (the fallback: the deterministic head line, the rule's kind).
`stop-class-hint` (off in `tasks` by default — turn it on in `llm.json`): `engine.py metrics` adds a 「추정」 column
to its unclassified stops — one class of `data/measure/stop-classes.json` and the part of the stop's note it rests on;
the stop itself stays unclassified (the table is a person's to change). `sprint-story` (off in `tasks` by default): a finished or halted sprint's story (at most three sentences, 360 characters, the same checks as issue-story) from its members and their checked stories — the sprint page's 「경위」 under its deterministic head line. `review-item-kind` (off in `tasks` by default):
`engine.py evolve signals` gives each person's review item `llm_kind` {kind (bug, test, naming, style, docs, design,
scope, question, praise, other), quote} — a clue; evolve's own judgement is unchanged. Neither command waits: an answer the cache
does not have yet is asked for (`<engine home>/llm/requests.jsonl`, 「요청함」) and the worker's next turn answers it.

The rules of a batch (the model is a heavy job — 37 GB on a 64 GB machine):

- one batch at a time per engine home (`<engine home>/llm/worker.lock`; the worker's batches and `llm run` take it);
- mode `idle` (default): nothing while an engine or a sprint runs; `between` (later): between their commands;
- another model loaded on the server → skipped (never two in memory);
- the machine's heavy-run lock is tried once, never waited for, and held at most `batch_max_s` (90) or
  `batch_max_calls` (6); the last call unloads the model (`keep_alive: 0`) before the lock is let go;
- `num_ctx` 16384 (above 32768 the settings are refused); one call at most `call_timeout_s` (120, loading included);
- a failed key is tried again once, 24 hours later.

The review measurement (1.5.6 L2 stage A; an engine run's own use — the test-cases seat only — is "In an engine run"
below): `engine.py replay run --variant
provider:local --plan FILE --yes` replays recorded judge sessions of the review seats (`llm.json` `review.steps`) with
the local model as the CLI's server. Refused at once: `GLD_LLM=off`, no `review` block or not enabled, the model's
digest or the CLI version not those of the last passed smoke (`smoke-stale`), the heavy-run lock held past
`review.lock_wait_s` (`lock-wait`). The run holds the heavy-run lock to its end (no engine's run step meanwhile) and
unloads the model after every session; a session whose estimated input (1.5.8 R1: instruction, system prompt, in/
and the worktree documents among its inputs at its start — `local_estimate.docs`) is above `review.size_ratio`
(default 0.6) × num_ctx is skipped
(`ineligible-size`), one whose turn reaches 0.95 × num_ctx is stopped (`context-overflow`), as is a turn above 8192
output tokens (`runaway`); cost is none. `engine.py replay compare RUN [--repeat RUN2 …]` adds the seat table: per
seat, per context band of the original (≤32k · ≤64k · ≤96k · >96k) and both — completion, Claude's blocks blocked too,
wrong pass, wrong block, minutes median / p90, overflow, skips, and with `--repeat` the decisions that flip.
1.5.8 R1: per started session its stream's thinking tokens and the characters it read of the repository (Read
results outside its in/, no error) — the 「생각·읽기」 medians per seat; `compare RUN --against CONTROL` of the same
sessions adds 「대조군 대비」: both runs' thinking (run.json `local.thinking`, a run without it: on), the sessions both
completed and the decisions that flip between them (≤ 10%), with each session's thinking tokens and minutes side by side.
1.5.7: `--variant provider:local+slim-review-diff` replays the same seats as the engine with
`features.slim-review-diff` on would give them to the local model — in/review.diff without the session's own
documents under docs/specs/<N>/ first, so the 0.6 × num_ctx size check reads the slim input. A session whose diff has
none of those documents is skipped (`skip: variant: slim-review-diff: …` — its input would be provider:local's) after
its size is estimated. The dry run (no `--yes`, free) prints `slim-review-diff: N/M 로컬 좌석 세션에 적용 · 크기 적합 전
a/M → 후 b/M` (M = the sessions of the seats in `review.steps` the size check reached); run.json has `variants`
[slim-review-diff, provider:local], compare the 「변형 조합」 and slim lines; `compare RUN --against <a provider:local run
of the same plan>` gives the verdicts slim changed. 1.5.8 R1: `--variant provider:local+local-diet` — the local model's
diet first: in/review.diff without every file of this Issue's docs/specs/<N>/ (not only the session's inputs), lock
files, assets and generated files — listed on top with their ±lines and kind, at most 60 rows; source, test,
configuration, other documents and l10n sections byte for byte (1.5.10 C1: a translation file stays wherever it is —
assets/translations/*.json, an ARB / PO / XLIFF / strings file, assets/ko.json; `policy.paths.l10n`; 1.5.10 C2: code
under an assets or gen folder too — assets/js/app.js, assets/package.json, cmd/gen/main.go — unless its section shows a
tool wrote it: a hashed bundle name with a minifier's line, a generator's name *.gen.dart / *_pb.ts or its mark on the
first lines; a lock file in an i18n folder is a lock) — and in/code-search.md left out (its line in the instruction says
`omitted for this session`); the size check reads the dieted input (`unslimmed` = before it). A session with nothing to
leave out is skipped after its estimate; the dry run prints `local-diet: N/M … 전 a/M → 후 b/M`, rows, run.json, `--json`
and compare carry `diet` (1.5.10 C3: with the diet's rule edition `rules` — 1 for a 1.5.8 row, 2 since C1 / C2; the line
ends `· 규칙 판 N`, and `compare --against` / `--repeat` of diet runs of other editions says so). `local-diet` alone is
refused (a part only: no Claude session gets that input). These two are the only combinations: another name with `+` is
refused.
`replay run … --json OUT` without `--yes` writes the dry run's rows (`variant_status`, `local_estimate` with
`unslimmed`, `slim`) — the ids of the sessions slim brings into the window (`unslimmed.tokens` > `limit` ≥ `tokens`)
pick a plan's `items` for the local run; with `--yes` it is refused (the run's rows are its run.json).
1.5.8 R3: the writer seat `test-cases` (a tester of Read / Write whose answer is `docs/specs/<N>/test-cases.md`) replays on the local model too once `review.steps` names it (`llm setup --review --steps …,test-cases` — the default list is the review seats). Its session may write that one file only (render refuses any other output list), and its Write turn carries the whole document, so a turn is `runaway` only above 16384 output tokens (the review seats keep 8192). Every other writer (analyze, diagnose, design …) stays `skip: variant: provider:local: ineligible-step`. Replay runs the seat's check script (`ac-coverage`) in the replayed worktree before it is removed — the analysis.md of the session's start plus what it wrote —, and `replay compare` adds the 「작성 좌석」 table (writer, vs the original): completion (a done result with the document written, no overflow / runaway / timeout; ≥ 85 %), the AC ids the document references equal to the original document's (≥ 90 %), the check passing (≥ 95 %), the files written vs the original's (Jaccard, for reading), minutes, per context band, and one row per session (AC ids original → replay, the check's first line when it fails). To pick its sample: `engine.py replay plan --step test-cases --max-prompt 50000 --per-repo 8 --limit 20 --per-step 20 --json FILE` (only sessions whose original's largest prompt of one turn is known and ≤ 50000 tokens; at most 8 of each repository).

**In an engine run (1.5.11 R2, `features.local-test-cases`, off by default — the user's decision of 12-30).** The
test-cases session of a real Issue run (`/gld dev`, `/gld resume`, a sprint member, the flow) goes to this machine's
review model first; the review seats stay on Claude (their measurement failed). `localseat.plan` lets it start only when
all hold, cheapest first, and any one that does not runs the Claude session at once (`facts.local_try` result `skipped`
with its code; nothing waits): `GLD_LLM` not `off`; `llm.json` `review` there and enabled (`llm-config`); test-cases in
`review.steps` (`ineligible-step` — `llm setup --review --steps …,test-cases`); `review.num_ctx` within 57344–73728 — the
measured 64k (`num-ctx`: 96k ran too slowly on the measuring machine); the last smoke passed for this CLI version, the
server's model digest and the thinking setting (`smoke-stale`); this step has not fallen back in this Issue yet
(`sticky`); the Issue's local seconds below `review.issue_local_max_s` (`issue-time-cap`); the estimated input —
instruction, system prompt, in/ and the worktree documents among the step's inputs (analysis.md) — at most
`review.size_ratio` × num_ctx (`ineligible-size`); the server answers and has the model (`server-down`, `no-model`); then
the machine's **heavy-run lock taken at once** — held by an engine's run step, a replay run, the step-1 worker or another
local session → `lock-busy`, never waited for — and no other model loaded on the server (`busy-model`). The session is
the same `claude -p` of the seat as in replay (Read / Write, that one document, effort low, the CLI's own config folder,
the thinking relay with thinking off), its wall clock min(`review.wall_clock_s`, 900 s — the measurement: median 4.6,
p90 11.1, longest done 12.2 minutes) and `review.no_output_s`; the model is unloaded before the lock goes. Its answer is
the attempt's only when the session completed without overflow or runaway, returned a done result, wrote
`docs/specs/<N>/test-cases.md` and **the seat's check (`ac-coverage`) passes in the worktree**; otherwise — codes
`context-overflow`, `runaway`, `timeout`, `no-output`, `session-error`, `no-result`, `not-done`, `no-output-file`,
`check-failed`, `local-refused`, `local-error` — what it wrote goes back (its document to the bytes before, any new file removed), its
stream / stderr / settings, brief and result move to `runs/test-cases/<n>/local/`, the brief is the Claude session's again
and the Claude session runs **in the same attempt**: no question, no attempt added, the step's judgment as before
(the attempt's `duration_s` includes the local session's time). A file or git error before the session spawned is the
skip `start-error`; after it started, the fallback `local-error`; an interrupt puts the Claude session's brief back. A
step that fell back once stays on Claude for the rest of the Issue (a replan to another template keeps the step's
counters). Records: `facts.local_try` {seat, result answered /
fallback / skipped, code, why, estimate, limits, duration_s, session numbers, check, lock_waited_s, unload, reverted,
set_aside}; an answered attempt's `session.provider` is `local` (cost null, `cost_basis` local) and its brief's
`session.provider` too; `state.steps[].local` {tried, answered, fallbacks, skipped, fallback_codes, skip_codes, seconds,
fallback_usd — the cost of the Claude sessions that took over}; log lines `local-seat` (answered / skipped) and
`local-fallback` (code). Where to read them: `/gld status` (`engine.py status`) adds `- local model (test-cases):
answered N · fell back N (codes; $x on Claude) · skipped N (codes) · local N s` (JSON `local`; no key when none was tried);
the digest ledger's issue line carries `local` (the same counts and the step ids) and `records digest` sums the latest
line of each Issue (`local model (N Issue(s)): …`); `engine.py metrics` counts the fallbacks as reruns
(`reruns.local_fallback` {count, codes, usd, tried, answered}, the reruns table's column 로컬 대체(코드별) `k/n (codes;
$x)` — the key, the column and its definition only when an Issue of the report has a local seat). An Issue that never
tried has none of these keys — the status, line and metrics of before.

Files (all in the engine home, never in the records): `llm.json` (the settings), `llm/cache/<task>/<owner>/<repo>/
<key>.json` (one answer; the key is the task, its input, the prompt and schema, the model's digest and options —
a change of any is a new key; stale entries go after 30 days), `llm/calls.jsonl` (one line per call: times,
tokens, status, code — no text).
