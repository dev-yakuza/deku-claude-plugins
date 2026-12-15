# KNOWLEDGE — what the engine learned across Issues (`engine.py knowledge …`, 1.3.0 K1)

**Local and mechanical.** The engine keeps a knowledge store per repository in its own records
(`~/.gld/records/<owner>/<repo>/knowledge/`, or below `GLD_ENGINE_HOME`) — never in the repository, never shared.
Every item is collected from the engine's records or the repository's files by rule, never written by a model:
leader and human decisions (`leader-decision.md`), the roles' discoveries (with the done gate's disposition), major
review findings, kept work notes, follow-ups, the ACs of `docs/specs/<N>/analysis.md` and the curated knowledge ⑥
(`.claude/guild/knowledge/` — read, never changed: ⑥ wins, and a fact goes into ⑥ only through `/gld evolve`). The
same records give the same items on every machine; a machine without the store builds it with `ingest --backfill`.

```bash
python3 -I <<SKILL_DIR>>/engine/engine.py knowledge ingest --repo OWNER/REPO --checkout REPO_ROOT --backfill
python3 -I <<SKILL_DIR>>/engine/engine.py knowledge sync --repo OWNER/REPO --checkout REPO_ROOT
python3 -I <<SKILL_DIR>>/engine/engine.py knowledge compact --repo OWNER/REPO
python3 -I <<SKILL_DIR>>/engine/engine.py knowledge search --repo OWNER/REPO --query WORDS --paths PATH
python3 -I <<SKILL_DIR>>/engine/engine.py knowledge search --repo OWNER/REPO --issue N --json
python3 -I <<SKILL_DIR>>/engine/engine.py knowledge show ID --repo OWNER/REPO
python3 -I <<SKILL_DIR>>/engine/engine.py knowledge eval --repo OWNER/REPO --json
python3 -I <<SKILL_DIR>>/engine/engine.py knowledge stats --repo OWNER/REPO
python3 -I <<SKILL_DIR>>/engine/engine.py knowledge usage --repo OWNER/REPO --unused --min-given 10 --json
python3 -I <<SKILL_DIR>>/engine/engine.py knowledge forget ID --repo OWNER/REPO --reason WHY
python3 -I <<SKILL_DIR>>/engine/engine.py knowledge items --repo OWNER/REPO --needs-hook --json
python3 -I <<SKILL_DIR>>/engine/engine.py knowledge annotate ID --repo OWNER/REPO --hook TEXT --by MODEL
python3 -I <<SKILL_DIR>>/engine/engine.py knowledge applies-mine --repo OWNER/REPO --checkout REPO_ROOT --replay-match --json
```

| Command | Arguments | What it does |
|---|---|---|
| `knowledge ingest` | `--repo OWNER/REPO` `[--checkout REPO_ROOT]` `[--ref REF]` (default HEAD) `[--backfill]` `[--json]` | collects every records Issue not collected yet; with `--checkout` also ⑥ at `REF` (again only when a file's blob changed; a section that is gone becomes `stale`); `--backfill` (needs `--checkout`) collects every records Issue again and every `docs/specs/<N>/analysis.md` at `REF` — an Issue of the SDD era without records gives its ACs only. Collecting the same bytes again adds nothing |
| `knowledge sync` | `--repo OWNER/REPO --checkout REPO_ROOT` `[--ref REF]` (default origin/HEAD, origin/main, origin/master, main, master, HEAD) `[--json]` | the decay rules against the base line (below); ⑥ again when a blob changed; the compaction past 20 MB. An engine start does it too |
| `knowledge compact` | `--repo OWNER/REPO` `[--force]` `[--json]` | rewrites the items file as one line per item (its latest state; a tombstone stays) when it is above 20 MB, or whenever with `--force` |
| `knowledge search` | `--repo OWNER/REPO` (`--query WORDS` \| `--issue N`) `[--paths P…]` `[--budget-tokens T]` (default 1200) `[--kinds K…]` `[--trust T…]` `[--hops 0\|1]` (default 1) `[--include-stale]` `[--json]` | the items best first inside the token budget, and every candidate left out with why (`budget`, `stale`, `superseded`, `resolved`, `kind`, `trust`, `dup-current-issue`). `--issue N` asks with the Issue's `issue.md` and ACs and leaves its own items out. `--paths` weigh by place (the same file, the same folder, one hop through files changed together); `--json` is `gld-knowledge` v1 (`engine/schemas/knowledge-search-result.schema.json`) |
| `knowledge show` | `ID --repo OWNER/REPO` `[--json]` | one item (its text, anchors, source, state, uses, a local model's annotations) and its edges |
| `knowledge stats` | `--repo OWNER/REPO` `[--json]` | items by kind, state and trust; edges; files changed together; how often items were given and opened; conflict candidates (one file, items of different trust — the store keeps both, evolve or a person decides) |
| `knowledge eval` | `--repo OWNER/REPO` `[--json]` | M0, no model: each records Issue in time order searched in the store **as it could have been at its start** (no later Issue, not its own, no ⑥ item — its text has no time) with its issue text and the paths it names, against the files it really changed (`file_recall`, mark ≥ 0.4) and the other Issues' `docs/specs` its sessions read (`specs_hit`, mark ≥ 0.6); run twice, `deterministic` says both gave the same bytes |
| `knowledge usage` | `--repo OWNER/REPO` `[--unused]` `[--min-given N]` (default 10) `[--json]` | 1.4.1, reads only: each item given at least once — how often it was given, opened (an anchor read) and named as used (`knowledge_used`, counted with `features.knowledge-usage`; `—` for an item counted before), the givings since it was last named and the Issues of the last giving / use; `*` marks a cleanup candidate (counted with the switch and given N times or more since last named — evolve's `knowledge-unused`); `--unused` lists only those. Removing one stays a person's (`forget`, or evolve's PR) |
| `knowledge forget` | `ID --repo OWNER/REPO --reason WHY` `[--by NAME]` | tombstones an item: never searched again, its events stay |
| `knowledge items` | `--repo OWNER/REPO --needs-hook` `[--json]` | for a local model (L1): the items without a hook yet, each with the deterministic one (its first sentence, 80 characters) |
| `knowledge applies-mine` | `--repo OWNER/REPO --checkout REPO_ROOT` `[--ref REF]` (default HEAD) `[--replay-match]` `[--json]` | 1.5.0, reads only, deterministic: for each ⑥ `facts/*.md` section at `REF`, the recorded retries (a role attempt sent back: its `in/failure-summary.md` and the tail of the failed run step's `run.log`) whose failure names one of the section's paths, and from them **Applies candidates** — `error` lines (normalized, 4–200 characters; a line in more than half of all retries is the summary's own words and left out; the lines of more Issues first), the failed run's `command`, the section's `path`s — each with its Issues. A section that has an Applies line already is listed, not mined. The `when …` sentence and the PR that adds the lines are a person's (or the coordinator's; the merge is a person's). `--replay-match` (after such a PR): how many recorded retries the sections' Applies lines would have matched, a retry of an Issue the section was mined from left out — the knowledge-triggers measurement's first gate |
| `knowledge annotate` | `ID --repo OWNER/REPO` (`--hook TEXT` \| `--keywords K…`) `--by MODEL` | keeps a local model's hook (one line, ≤ 80 characters) or keywords (≤ 8, each in the item's text or paths) on the item, marked `provenance: llm` — shown by `show`, never used in a score; the item's text stays as collected |

- **The switch** `features.knowledge` (off by default; the collection above needs none): with it, a writing step of
  stage 3+ (analyze, design, test-cases, the developer's steps — never a review, qa or the done gate) and the leader's
  plan gate / stopped calls get `in/knowledge.md` — the search for that step (`engine/data/policy/knowledge.json`:
  query, budget, kinds), its head line (budget, used, candidates, left out by reason), each item with its anchors and
  two lines of source, then the titles left out — and the frame says the engine matched them.
- **Triggers** `features.knowledge-triggers` (1.4.1, off by default, requires `knowledge`): a ⑥ fact may carry one
  `- **Applies**: when|before|after … — path \`…\` · command \`…\` · error \`…\`` line (`commands/atoms/_knowledge.md`
  Section B; the item's `applies`). When a role attempt is sent back, the engine looks for each live fact's error
  strings (case and spacing folded) and commands in the failure output and the failed run's command line, and ends
  that attempt's `in/failure-summary.md` with the matches — the matched error and the failure line it is on, the
  Applies text, two lines of the fact, its id; at most 3 in 1,500 bytes (`runs/<step>/<attempt>/knowledge-triggers.json`
  keeps them, and they count as given). A path alone never matches; nothing matched, the summary is the one of before.
- **Usage** `features.knowledge-usage` (1.4.1, off by default, requires `knowledge`): a role session that was given
  knowledge (`in/knowledge.md`, or the end of `in/failure-summary.md`) has an optional `knowledge_used` in its result
  schema — `[{"id": "k:…", "how": one line}]`, the items that changed what it did — and the file it got ends with the
  line asking for it (a session given nothing: the schema and files of before). The engine logs a non-empty one
  (`log.jsonl` event `knowledge-used`: the given ids named, the ones it was not given, how many it was given) and, at
  the Issue's end, counts each given item's `use` with `used` 1 / 0 — the item's `uses.used`, `since_used` (givings
  since it was last named), `last_given`, `last_used`.
- **Exit codes**: 0 done; 2 bad arguments; 4 refused (`refused: …` — no engine records of the repository, no store
  yet, an unknown item id, a hook or keyword that fails its check, `--backfill` without `--checkout`).
- **Items** (`engine/schemas/knowledge-item.schema.json`): `kind` decision · discovery · finding · fact · note · ac ·
  followup; `trust` curated (⑥) · engine (a leader's or person's answer, a disposition) · role (a role's report — to be
  checked); `state` pending (its Issue's work is not on the base branch yet) · live · changed · stale · superseded ·
  resolved · tombstoned. The id is a hash of the content: the same text again only counts as seen again.
- **Decay** (`sync`; time alone never removes anything): (1) an Issue's items are `pending` until its work is on the
  base line (its last head is an ancestor, or its `docs/specs/<N>/` is there), then `live`; 60 days without that →
  `stale` (unmerged). (2) Every anchor gone from the base (a rename is followed) → `stale` (⑥ items are only listed).
  (3) A later decision of the same situation on mostly the same files (Jaccard ≥ 0.5) → the earlier one `superseded`.
  (4) A discovery whose follow-up Issue is merged, or whose file a later merged Issue changed with no discovery there
  again → `resolved`. (5) A person's answer at the same stop of the same Issue overturns the leader's → `superseded`.
  (6) An anchor whose recorded blob differs at the base → `changed` (weighs 0.7). (7) Given 10 times and never opened
  → weighs half. (8) `forget` → `tombstoned`. (9) `compact` past 20 MB. A curated (⑥) item is never superseded or
  made stale by the engine — evolve and a person keep ⑥.
- **Never in the store**: an absolute path (a user's home is written `~`), a secret (texts pass the incident bundle's
  redaction), a model's summary in place of the source's words.
