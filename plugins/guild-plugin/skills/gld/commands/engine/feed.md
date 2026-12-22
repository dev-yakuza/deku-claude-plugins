# FEED — the engine records as JSON for tools (`engine.py feed …`, 1.3.0 D1)

**Read-only.** The feed reads the engine home (`~/.gld`, or `GLD_ENGINE_HOME`) and prints one JSON document in the
promised shape **feed v1** (`engine/data/feed/v1-fields.json`, `engine/schemas/feed-v1-*.schema.json`). It never
writes, never calls GitHub or a model, and never creates the engine home. `status --json` stays as it is and is
**not** part of the promise — a tool outside the engine reads the feed.

```bash
python3 -I <<SKILL_DIR>>/engine/engine.py feed snapshot
python3 -I <<SKILL_DIR>>/engine/engine.py feed issue --repo OWNER/REPO --issue N
python3 -I <<SKILL_DIR>>/engine/engine.py feed review --repo OWNER/REPO --issue N
python3 -I <<SKILL_DIR>>/engine/engine.py feed sprint --repo OWNER/REPO --tracker T
python3 -I <<SKILL_DIR>>/engine/engine.py feed watch --no-text
```

| Command | Arguments | Output (`data`) |
|---|---|---|
| `feed snapshot` | `[--repo OWNER/REPO]…` (default every repository) `[--since YYYY-MM-DD]` (default the last 90 days; a running Issue always) `[--changed-since CURSOR]` `[--no-text]` | `repos` (Issues, running, private, the base commit's switches), `issues` (one summary per Issue folder, a rolled-back run's too — `archived`; newest first), `active` (running engines: step, attempt, role, since, last event), `review_inbox` (`needs-human`, `needs-leader`, `irreversible-waiting`, `pr-open`), `sprints`, `flows` (1.4.0 F1-8: each repository's flow from its flow.json — state, halt / finish, what it waits for, the running item and step, this run's counts, the caps against their counts, spend, segment, `evolve_due`, waits by reason, the last queue and its skips; never GitHub), `engine` (the digest per repository, incidents, usage per day for 30 days, the running cost, a quota wait, the heavy-run lock, the known switches) |
| `feed issue` | `--repo OWNER/REPO --issue N` `[--attempts latest\|all]` (default latest) `[--no-text]` | one Issue: its column, stop, question, cost, procedure, every step with its latest attempt (`--attempts all`: every attempt in `all`), the leader calls, the last 30 events, irreversible changes, follow-ups, included fixes, requests, the security findings' **count**, the switches of its base commit |
| `feed review` | `--repo OWNER/REPO --issue N` `[--no-text]` `[--repo-dir DIR]` (1.5.6: decide `features.review-feed` from the settings committed on DIR's default line — off: one `off: …` line and nothing else, exit 0) | what the engine checked, first: `evidence` (every `run` step's latest exit code, command and `outcome`), `mutations` (killed / survived at the last head), `reviews` (each review-* / security-review / qa step's latest verdict, checks and note), `done_gate` (answer, reason, note), irreversible changes, included fixes, follow-ups, test changes allowed, `disclosure` (declared / undeclared, the added `comments` counted), the security findings' count, `changed_files` (the latest developer attempt's) — `/gld review` opens with it when `features.review-feed` is on |
| `feed sprint` | `--repo OWNER/REPO --tracker T` | one sprint: the supervisor (running, pid, rc), `sprint` (run, state, halt, started / ended, window, base check, quota reset, order) and each member with its engine's step, stop and cost split — `sprint status --json` without paths |
| `feed watch` | `[--interval S]` (default 5) `[--repo OWNER/REPO]…` `[--no-text]` | JSON lines on standard output for a pipe: the first line is the whole snapshot, then a `snapshot-delta` line whenever an Issue summary, a sprint, the running engines or the review inbox change (only the changed Issues and sprints in it). It stats the records every interval and reads only what changed; it ends when the pipe closes |

- **Board columns** (`issues[].column`, a closed list — the first that holds): `running` (the lock's engine is alive)
  · `needs-leader` · `needs-human` (also an irreversible change waiting) · `crashed` (the engine died in a step) ·
  `closed` (close-as-decided) · `rolled-back` (an archived folder, or a digest `reverted` line) · `in-review` (every step
  done, a pull request — whether it is merged is not known locally) · `done` (no pull request) · `stopped` · `idle`.
- **Polling** (`--changed-since`): give back the `cursor` of the last output — the answer (kind `snapshot-delta`) has
  only the Issues and sprints whose files changed since (a running Issue always), `delta.removed` the Issue folders
  that are gone; a cursor of another engine home, or one that does not read, gives everything (`delta.full`).
- **Exit codes** (part of the promise): 0 done — a record that could not be read is an entry of `problems[]`
  (`{where, code, detail}`, `where` below `$GLD`) and the rest stands; 2 bad arguments; 4 refused (`refused: …` —
  no records of that Issue, repository or sprint, a linked folder, a bad `--since`).
- **The envelope** of every output: `schema` ("gld-feed"), `version` (1 — raised only by a breaking change),
  `minor`, `kind`, `generated_at`, `engine {plugin_version, engine_stage}`, `cursor`, `text`, `problems`, `data`.
- **Texts** (the title, the role's note, the stream's last line, an outcome detail): secrets and the values of
  secret-looking environment variables are replaced (`[REDACTED:…]`), the length is capped. `--no-text` makes every
  text field null — use it whenever the output leaves this machine (a private repository's titles and notes are in
  the texts).
- **Never in the output:** an absolute path (the engine home is `$GLD`, its records `$RECORDS`, the user's home
  `~`), the remote URL, session ids, GitHub comment ids, the role's instruction, settings.json / srt.json / `in/`
  texts, stop notes, leader notes, a human's answer text, the security findings' text (`/gld status N` shows it).
- **The local model's fields** (minor 1, 1.3.0 L4 — `commands/engine/llm.md`): `issue.head` is deterministic and always
  there (`#N · column · PR #n · $cost · duration · 되돌아감 n회`); `attempt.failure_kind {kind, source}` of a red run
  (run-nonzero / required-check-fail) comes from the rules of `data/llm/run-failure-rules.json` (`source: rule`). Only
  with the repository's `local-llm` switch on **and** this machine's local model on (`<engine home>/llm.json`, not
  `GLD_LLM=off`) the feed also reads the local model's cache — never the server: `issue.llm.story {text, status, code,
  model, at}` and `issues[].llm_story` (a checked answer only; a fallback has no text), `failure_kind` with
  `source: llm` where the rules say `unknown` (an estimate). Off: `llm` and `llm_story` are null — the output as
  before. `engine.local_llm {enabled, model, calls_today, fallback_rate, last_code}` reads `calls.jsonl`. `feed sprint` has `head` (deterministic, always) and `llm.story` (sprint-story, the same rule).
- **Minor 2** (1.4.0, fields added — the v1 promise holds): `issue.overrides` (`{manifest_blob, applied, stale,
  skipped}` — the repository contract overrides the Issue runs with, from its state; null when it started with
  `features.repo-contracts` off) and the snapshot's `flows` (above; an empty list when no repository has a flow).
- **Minor 3** (1.5.0, fields added — the v1 promise holds): `disclosure.comments` of `feed review` (`{status, prod, test}`,
  each part `{tracking_strong, tracking_weak, commented_out, suppressions, suppressions_without_reason, todo,
  todo_unlinked}` — the comments the branch adds, counted, never which lines; null in a report without them, both parts
  null when `status` is `failed`); `evidence[].outcome` (an open value: the engine's own reason first —
  `evidence-env-failed` and `evidence-not-collected` are **no verdict**, not a failure; `repro-not-red`,
  `run-dirty-tree`, … — and without one `green` / `red` / `timed-out`; null before the run has facts);
  `attempt.run.source` (`engine`, or `human`: a person ran it with the evidence helper and the engine judged the logs);
  `human_runs` of `issue` and `issues[]` (the person's evidence runs in this run's last digest line; null: none) and
  `engine.digest.<repo>.issues.human_runs` (their sum in the period) — apart from human answers; the snapshot's
  `flows[].adjustments` (item 1: the last ten changes the checkpoints made to the flow's caps — `features.retro-tune`,
  `commands/engine/flow.md` "Small adjustments": `{id, knob, from, to, state, at}`, oldest first; empty without one)
  and `flows[].maintenance` (item 2: `{share_used, share_max, security_open, deps_issue}` — the dependency share and
  the maintenance collector's last numbers from flow.json, `commands/engine/flow.md` "The maintenance slot"; null with
  `features.maintenance` off). 1.5.6 (minor 4): `flows[].aftercare` (`features.flow-aftercare`,
  `commands/engine/flow.md` "After the pull requests": `{last_tick, watched, merged, issues_closed, github_closed,
  reopened_left, labels_removed, notified: {kind: n}, pending, errors, recent: [{at, kind, issue, pr}]}` from
  flow/aftercare.json; null without one).
- A running engine's files are read as they are: a log line still being written is left out (one problem), the
  stream's last line comes from its last 64 KB.
