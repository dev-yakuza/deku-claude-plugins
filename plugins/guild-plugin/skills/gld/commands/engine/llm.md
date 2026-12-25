# LLM — the local model of this machine (`engine.py llm …`, 1.3.0 L1)

A local model (Ollama on this machine, loopback only) compresses and classifies **text fields of the engine records**
for people who look at them: an Issue's story on the dashboard, the kind of a red run (`lint`, `doc-lint`, …). Its
answers are a display and a clue only — **never** a judgement, a route, a GitHub write or a role's instruction, and an
engine run never waits for it, calls it or reads it. With the model off or wrong the engine runs byte for byte the
same.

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
| `llm status` | `[--json]` | the machine settings (on / off and why), the server (version — older than 0.9.0 is off), the model (digest, loaded or not), mode and limits, 1.5.6 L2: a `review:` line (the review model, its num_ctx set and on the server now, the seats, the last smoke, `smoke-stale` and why), each repository's `local-llm`, the cache (ok · fallback · stale per task), the calls (today, 7 days, fallback rate, last code) — the server is asked without generating anything |
| `llm setup` | `[--model M]` (default `qwen4:35b-a3b-q4_K_M`) `[--base-url U]` (default `http://127.0.0.1:11434`) | asks the server for the model (`/api/tags`, no generation) and writes `<engine home>/llm.json` (0600, `enabled: true`, the model's digest). Refused (exit 4): an address that is not a loopback one, a model the server does not have, Ollama older than 0.9.0, `GLD_LLM=off` |
| `llm setup --review` | `[--model M]` (default `gld-review`) `[--base-url U]` `[--no-smoke]` | 1.5.6 L2 stage A (measurement only): the review model — a Modelfile with `PARAMETER num_ctx 65536` made with `ollama create gld-review -f Modelfile` — on the loopback server: its digest, its num_ctx from `/api/show` (32768–98304, else refused) and one **smoke** session: a judge-shaped `claude -p` of the review-tests seat whose server is the local model (same argv, settings and sandbox; `ANTHROPIC_BASE_URL` the loopback address, the CLI's own config folder `<engine home>/llm/claude-config`), in a disposable layout, under the heavy-run lock (exit 4 when held), the model unloaded at the end. Writes `llm.json` `review` (enabled, model, base_url, num_ctx, digest, steps, the time limits, `smoke` {at, ok, CLI version, digest, end, code, turns, tokens}); the step-1 settings stay as they are. A failed smoke is written and exits 4; a new CLI version or model digest makes it stale (`smoke-stale`) until the next one passes. Only `engine.py replay run --variant provider:local` uses it — no engine run does |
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

The review measurement (1.5.6 L2 stage A — no engine run uses the local model): `engine.py replay run --variant
provider:local --plan FILE --yes` replays recorded judge sessions of the review seats (`llm.json` `review.steps`) with
the local model as the CLI's server. Refused at once: `GLD_LLM=off`, no `review` block or not enabled, the model's
digest or the CLI version not those of the last passed smoke (`smoke-stale`), the heavy-run lock held past
`review.lock_wait_s` (`lock-wait`). The run holds the heavy-run lock to its end (no engine's run step meanwhile) and
unloads the model after every session; a session whose estimated input is above 0.6 × num_ctx is skipped
(`ineligible-size`), one whose turn reaches 0.95 × num_ctx is stopped (`context-overflow`), as is a turn above 8192
output tokens (`runaway`); cost is none. `engine.py replay compare RUN [--repeat RUN2 …]` adds the seat table: per
seat, per context band of the original (≤32k · ≤64k · ≤96k · >96k) and both — completion, Claude's blocks blocked too,
wrong pass, wrong block, minutes median / p90, overflow, skips, and with `--repeat` the decisions that flip.
1.5.7: `--variant provider:local+slim-review-diff` replays the same seats as the engine with
`features.slim-review-diff` on would give them to the local model — in/review.diff without the session's own
documents under docs/specs/<N>/ first, so the 0.6 × num_ctx size check reads the slim input. A session whose diff has
none of those documents is skipped (`skip: variant: slim-review-diff: …` — its input would be provider:local's) after
its size is estimated. The dry run (no `--yes`, free) prints `slim-review-diff: N/M 로컬 좌석 세션에 적용 · 크기 적합 전
a/M → 후 b/M` (M = the sessions of the seats in `review.steps` the size check reached); run.json has `variants`
[slim-review-diff, provider:local], compare the 「변형 조합」 and slim lines; `compare RUN --against <a provider:local run
of the same plan>` gives the verdicts slim changed. This is the only combination: another name with `+` is refused.
`replay run … --json OUT` without `--yes` writes the dry run's rows (`variant_status`, `local_estimate` with
`unslimmed`, `slim`) — the ids of the sessions slim brings into the window (`unslimmed.tokens` > `limit` ≥ `tokens`)
pick a plan's `items` for the local run; with `--yes` it is refused (the run's rows are its run.json).

Files (all in the engine home, never in the records): `llm.json` (the settings), `llm/cache/<task>/<owner>/<repo>/
<key>.json` (one answer; the key is the task, its input, the prompt and schema, the model's digest and options —
a change of any is a new key; stale entries go after 30 days), `llm/calls.jsonl` (one line per call: times,
tokens, status, code — no text).
