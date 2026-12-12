# guild-plugin engine (`/gld`)

The mechanical half of Guild's redesign: the engine reads a procedure and runs it step
by step — role sessions (`claude -p`), named `run` commands under `srt`, built-in ops —
and judges only by named kinds, fixed codes and facts it collects itself.

Status: **P4** — every module is implemented and wired; the stage-1 feature flow runs end
to end against the fakes (see "Integration (P3-Z)"), every scope §5.2 scenario has a test,
and the boundary canary ran against the real CLI (see "Fixed scenarios and the real canary"). The design references
(§…) are to the redesign design document; the Korean contract summary with the section map
and every interpretation is `stage1/interfaces.md` next to it.

**Stage 2 (leader)**: contract fixed by V1 (Q2), implemented by the Q3 sessions A–D and wired
together by Q4 (see "Integration (Q4)") — the real `leader.call` runs inside the driver loop
against the fakes, every stage-2 §5.2 scenario has a test, the leader's answer schemas are
checked against recorded real sessions (Q5 / V13). `defaults.ENGINE_STAGE` is 2 since the merge
(Q6 / D21): `dev` / `resume` run the stage-2 engine; stage-1 tests pass `stage=1`. The Korean
contract summary is `stage2/interfaces.md`.

**Stage 3 (issue types and risk handling)**: contract fixed by V1 (Q2), implemented by the Q3
sessions A · B1 · B2 · C · D · E and wired together by Q4 (see "Integration (Q4, stage 3)") —
every stage-3 unit real inside the driver loop against the fakes, every stage-3 §5.2 scenario
has a test (`tests/test_scenario_stage3.py`). `defaults.ENGINE_STAGE` is **3** since Q4 (E36):
`dev` / `resume` run the stage-3 engine; every stage-1 / stage-2 path passes its `stage`
(the `instructions.*` default is `ENGINE_STAGE`) and keeps its tables, schemas and refusals.
The Korean contract summary is `stage3/interfaces.md` (Q4 changes: its "Q4 계약 변경" section).

**Stage 4 (sprints, init, the improvement candidates)**: contract fixed by V1 (Q2) — codes, schemas, the
new modules and every call site in the driver / cli, each at its earlier behaviour below stage 4 (H23) —,
implemented by the Q3 sessions A (sprint) and B (init and improvements) on disjoint files ("Stage 4
sessions (Q3)") and wired together by VZ (see "Integration (VZ, stage 4)"): the real supervisor starts real
member engines as child processes, every stage-4 §5.2 scenario has a test (`tests/test_scenario_stage4.py`).
`defaults.ENGINE_STAGE` is **4** since VZ: `dev` / `resume` / `sprint` / `init` / `base-check` run the
stage-4 engine; every stage-1 to stage-3 path passes its `stage`. The Korean contract summary is
`stage4/interfaces.md`.

- Standard library only, `python3 -I`. Entry: `python3 -I engine.py <command>` (`gxengine/cli.py`).
- Tests: `bash plugins/guild-plugin/tests/engine_test.sh` (unittest discover, `-I -B`).
- Never a paid call in tests: `claude` and `gh` are the fakes in `tests/fakes/bin`, and
  `tests/helpers/fakes.assert_fakes_first(env)` refuses any env that would reach the real tools.

## Layout

```
engine/
  engine.py                 entry point (U18)
  gxengine/                 the package — module map below
  schemas/*.schema.json     JSON Schema draft 2020-12 (validated by gxengine/schema.py)
  scripts/                  plugin check scripts run as named commands (U15)
  browser/                  1.4.2: the two node scripts of the e2e browser (browserbox) — never on a session's PATH
  tools/convert_config.py   0.98.7 settings → .claude/guild/ (U16; stage 4: the init drafts, VB2)
  tools/gen_contracts.py    data/steps/<id>.json from the start procedure, templates and catalog (1.2.0 S2)
  data/                     start procedure, templates, catalog, role files, frames, tasks (U15)
  data/steps/               step contracts (schemas/step-contract) — generated (not read by the engine yet) and
                            hand-written (1.2.0 D3: read — disclosure-check)
  data/artifacts.json       artifact registry (schemas/artifacts, 1.2.0 S3) — by hand; read for records only (S4)
  tests/
    test_schema.py          the validator
    test_contracts.py       schemas ↔ codes.py ↔ examples ↔ render fixtures, module boundaries
    test_architecture_baseline.py  1.2.0 S1 ratchet: name sites, same-layer exceptions, target-layer
                            violations, rule markers in instructions may only go down (fixtures/architecture-baseline.json)
    test_contracts_cover_templates.py  1.2.0 S2: contracts → templates / catalog → procedure equals the files
                            → procedure byte for byte (5 templates × stages 1-4, catalog adds)
    test_artifacts.py       1.2.0 S3: data/artifacts.json == codes.InFile, the driver's in/ writer, defaults' role
                            tables, the leader's in/ and document lists, runner.PATH_KINDS, the contracts' reads /
                            writes, the back_to targets, the record names; the fingerprint functions
    test_evalset.py         1.2.0 M10a: evaluation set case files, scoring (fake) runner results, the per-version
                            table, the writing roles against a control; propose over synthetic records + a git repo
    test_evalcompare.py     1.3.0 V8: compare over hand-made control / variant runs — f, c, the verdict boundaries,
                            an absolute-line violation, cost only, the control key and cache
    test_experiments.py     1.3.0 V9: the experiment ledger — new (patch, paths, earlier discards shown), record
                            (a compare file, a verdict against it needs a reason), list / show, no email address
    test_aftermath.py       1.3.0 V11: metrics aftermath over dated synthetic commits — revert, a fix linked by
                            blame, a whitespace-only and a late fix not linked, churn, an engine PR not merged
    test_evalhidden.py      1.3.0 V2: the hidden tests of a case over a synthetic repository — tests / support
                            files, behavior / api by the imports, the command by the repository kind, the block
    test_fakes.py           fake claude / fake gh / git helper
    helpers/                gitrepo.py (temp repo + bare remote), fakes.py (env + logs + guard),
                            architecture.py (the S1 structure counters)
    fakes/bin/{claude,gh}   the fake executables
    fixtures/
      contracts/            one valid example per schema (+ <schema>.<variant>.example.json)
      render/               render input → expected settings / srt / argv / env
      claude/f1, f2         recorded stream-json (Claude Code 2.1.323), normalised
      claude/leader/real-2.1.323/  recorded real leader sessions (V13 / Q5; README there)
      claude/scenarios/     fake-claude scenarios (README there)
      gh/                   fake-gh rule files
```

## Schemas

| Schema | File | Written by | Design |
|---|---|---|---|
| `procedure` | `docs/specs/<N>/procedure.yaml` (JSON text) | engine only | §4, §4.3, §6.1 |
| `template` | `.claude/guild/procedures/<type>.yaml`, plugin start procedure | init / human | §2, §3.1 |
| `state` | `<records>/state.json` — fixed core: `format, issue, revision, steps[].{id,status,latest_attempt}, last_head` | engine | §4.3, §5 |
| `log-line` | `<records>/log.jsonl`, one object per line (`engine-start` data carries this run's `plugin_version` — 1.2.0 M3; `state.plugin_version` is the first run's; `stale-shadow` — 1.2.0 S4: a rerun / reuse / reset of a finished step that its input fingerprints judge otherwise, logged only) | engine | §4.3, §4.2 |
| `brief` | `runs/<step>/<attempt>/brief.json` (role and leader sessions: `result_schema` = name + sha256 of the exact `--json-schema` argument, that argument beside it as `result-schema.json`; `system_prompt` = sha256 of the `--append-system-prompt` text + the plugin default role file used, if any — 1.2.0 M3, for a replay; absent in earlier records) | engine | §6.2, §7.2-3 |
| `result-work` / `result-review` | `--json-schema` + `runs/…/result.json` | role | §6.2, §7.5, I5 |
| `facts` | `runs/…/facts.json` (`session.provider` = `defaults.SESSION_PROVIDER`, `anthropic` today — 1.2.0 M3; absent in earlier records. `inputs` — 1.2.0 S4: the registry artifacts the attempt was given and their fingerprints, `complete` when they are all it read; record only, absent in earlier records and leader sessions. `run.checker` — 1.2.0 D3: {module, summary} of a run an engine module judged, e.g. disclosure-check. `ownership.disclosed` — 1.2.0 C1: with allow-foreign-file in effect, the foreign outputs a passed work attempt kept, each path's blob at end_head) | engine only | §7.2-3, §9.3 |
| `disclosure` | `runs/<step>/<attempt>/disclosure.json` — 1.2.0 D1: what a developer attempt's branch (merge-base..end_head) changes that a role must disclose (`policy.disclosure`), each item declared / undeclared (1.2.0 D2: with `features.disclosure` on, `declared` = the result's `exceptions`; off, all undeclared); each item names its paths as `paths` too (`path`, then a rename's `from` — the declaration's word; absent in a report written before it); with `features.disclosure` on, a base test file the branch only adds lines to is `test-extended`, status `exempt` (nothing to declare — not in `DECLARABLE`; off, `test-modified` as before); `status: failed` + `error` when it could not be computed. Written by `driver._record_disclosure` when a developer (work role) attempt ends, after facts.json; record only — but 1.2.0 A2: with a ③ rule switch in effect (and `features.disclosure` on), R (`driver._disclosure_return`) computes it first and an undeclared item of a switched kind sends the passed step back once. 1.2.0 D3: with `features.disclosure` on, the run step `disclosure-check` (contract data/steps/disclosure-check.json, `steps.disclosure_check`) reads the latest one of each developer step and sums it up in its facts.run.checker and run.log — it always passes, nothing decides with it. 1.2.0 D4: with `features.disclosure` on (stage 3+), `driver._disclosure_summary` reads the branch's one — the latest attempt of the last developer step that has one — as `policy.disclosure.summary` for the PR (「가정과 검토할 결정」 / 「리뷰어가 볼 것」 lines, the 「신고·대조」 counts) and the done-gate leader (`done_gate.disclosure`). 1.2.0 D5: with `features.disclosure` on, also `complexity` = `complexity.row` of the same patch (the production code's deep lines per 100, max nesting, longest new function, repeated lines against `data/measure/complexity-rule.json` — the repository's baseline lines or the absolute ones; `large` at 2 metrics over; a failed measurement is a failed row); off, no such key. 1.3.0 C1: with it on, also `comments` = `comments.row` of the same patch (the comment lines added and removed, tracking metadata, commented-out code, suppressions — `data/measure/comment-rule.json`), recorded whatever `features.code-comments` says; `policy.disclosure.summary` passes it on only with `comments=True` | engine only | 1.2.0-direction §2, '코드 이해 가능성' |
| `repo-config` | `.claude/guild/config.json` | conversion script / human | §7.10, §7.4, §7.12 S8 |
| `fitness` | `.claude/guild/fitness.json` (read at the base line by `engine.py metrics fitness --git`; none: the plugin default `data/fitness.default.json`) — 1.2.0 M7: the success criteria (1.2.0-direction §7), the code health criteria (referring to `data/measure/complexity-rule.json`, not copying it; 1.4.0 H1-5: five rows of the health snapshot's totals — long functions / 1000 lines, deep and duplicated lines / 100, untested hotspots, import cycles — referring to `data/health/rule.json`, current values from `metrics fitness --health FILE`, a `health show --json` file per repository) and the goal document's success metrics (free form; 1.4.0 G1: a person's `current` value and its `at` day, shown by `metrics fitness` and `goals show` as written — the engine measures no app metric); each criterion = metric · direction · the decision's words · baseline (source, values by owner/name or `*`) · target (null = not decided — a person's number). Measurement only: no engine judgment reads it | human (the default: the plugin, baselines only) | 1.2.0-direction design principle, '진화 대상 표' (적합도 정의 = 제안만) |
| `evalset-case` | `<engine home>/evalset/cases/<id>.json`, outside every repository (+ `<id>.issue.md`, the frozen issue.md) — 1.2.0 M10a: one real engine run frozen as a regression case: repository, base SHA, the Issue as the engine read it (title, labels; its whole `in/issue.md` frozen in the snapshot file + sha256), template and size, the expected end (outcome; paths that must / must not change; run steps that must pass), the AC list with the original done-gate verdicts, the writing roles' outputs reduced to AC ids / named paths, the original's human answers in order (step, code, answer — the runner gives them at the same stop), provenance, the original's cost; `review.status` draft → reviewed. The Issues are of private repositories: 1.2.0 M10b keeps the cases out of every repository (evalset refuses a cases folder inside a tree of this plugin; the development tree's old folder is gitignored and left out of every release, promote.py `EXCLUDE_DIRS`). Measurement only | `engine.py evalset propose` (drafts) → a person | pending-for-user 12-01 '조율자 추가 제안' ① |
| `evalset-result` | one case run by one engine version — 1.2.0 M10a defines it, the M10b runner writes it: status (ran / infra-failed / quota / not-started), outcome, the branch's changed paths, the run steps' last exit codes, the last done-gate answer, the writing roles' outputs, cost, turns; `engine.py evalset score` reads it | the M10b runner | same |
| `leader-answer` (+ `-plan-gate` / `-done-gate` / `-new-comment`) | `--json-schema` of a leader call + its `result.json` — **enum templates**, filled per call by `schema.fill_enums` | leader (stage 2) | §6.3, stage-2 scope §2 |
| `leader-input` | `in/leader-input.json` of a leader call. 1.2.0 D4: `done_gate.disclosure` (stage 3+, `features.disclosure` on — absent otherwise) = the branch's disclosure summary; its paths are then left out of `verification_paths_changed`. 1.2.0 D5: `done_gate.disclosure.complexity` = the report's complexity row, and the task text's last paragraph says what to do with a large one (simplify: rerun with `note` saying where; or keep it with the reason — never blocking, no escalate reason). 1.2.0 L8 (#2055, stage 3+, no switch): `done_gate.open_findings` = the open review findings `O1…On` (`leader.open_findings`: each blocker / major of a review step's latest attempt, and each one an earlier accepted `pass` attempt reported that no later attempt reports again within `defaults.OPEN_FINDING_LINE_WINDOW` lines and no human dismissed — `superseded`), with `changed_paths`; `in:open-findings.md` shows them (absent when none) | engine only | stage-2 scope D25, V3 |
| `leader-answer-s3` / `-plan-gate-s3` / `-done-gate-s3` / `-step-removal` / `-pr-review` | stage-3 leader answers — enum templates (`codes.leader_answer_schemas(stage)`) | leader (stage 3) | stage-3 scope §2 |
| `result-work-s3` / `result-review-s3` | stage-3 role results — enum templates (`codes.result_schemas(stage)`); 1.2.0 D2: `exceptions` (work only, the one optional property) is kept only with `features.disclosure` on (`results.result_schema(exceptions=)`) | role (stage 3) | stage-3 scope E16, E22, E33 |
| `catalog` | `data/catalog.json` | plugin | stage-3 scope E14 |
| `step-contract` | `data/steps/<id>.json` — one per step id; generated by `tools/gen_contracts.py` from the start procedure, the templates and the catalog (1.2.0 S2). The engine still reads those, not these. 1.2.0 D3: a contract without `generated_from` is written by hand and read by the engine (`contracts`): `checker` = the engine module that judges the run, `when` = where and when the plan's revision gets the step (`disclosure-check`: features.disclosure, stage 3+, before the first review) | plugin (generated · by hand) | target-design §2 |
| `artifacts` | `data/artifacts.json` — the artifact registry: every in/ file, docs/specs/<N>/ document, path group and Issue record a step makes or reads, with its makers, readers and fingerprint kind (1.2.0 S3). The engine still uses codes.InFile, the templates and the defaults / leader / runner tables; `tests/test_artifacts.py` holds the registry equal to them | plugin | target-design §3.1 |
| `sprint-state` · `sprint-log-line` | `<records>/…/sprints/<tracker>/{sprint.json,log.jsonl}` | supervisor only | stage-4 scope §2.2 |
| `base-green` | `<records>/…/base-green/<sha>-<config>.json` | engine (`basecheck`) | stage-4 scope §2.7 (H12) |
| `init-decisions` | `<home>/init/<owner>/<repo>/decisions.json` | `engine.py init answer` | stage-4 scope §2.9 |
| `mutations` | `docs/specs/<N>/mutations.json` (committed by a developer step) | role — a declaration, never a claim | VB9 |
| `mutation-record` | `<records>/…/<N>/mutations/<head>/record.json` | engine (`mutation`) | VB9 |
| `incident` | `<home>/incidents/<slug>/incident.json` (+ `evidence/`) | engine (`incidents`) | readiness R1 |
| `digest-line` | `<records>/<owner>/<repo>/digest.jsonl` (one line per run end / stop, triage meeting, rollback) | engine (`digest`) | 1.2.0 EV2 |
| `knowledge-item` · `knowledge-edge` | `<records>/<owner>/<repo>/knowledge/items.jsonl` (item events; the item as they fold) · `edges.jsonl` | engine (`knowledge`) | 1.3.0 K1 |
| `knowledge-search-result` | `engine.py knowledge search --json` (gld-knowledge v1) | engine (`knowledge search`) | 1.3.0 K1 |
| `goals-v1` | `engine.py goals show --json` | engine (`goals show`, reads only) | 1.4.0 G1 |
| `watch-finding` | `<engine home>/watch/findings.jsonl` (`finding` lines; `engine.py watch list --json`) | engine (`watch scan`, `mark`, `next`) | 1.4.0 G1 |
| `health-snapshot` | `<home>/health/<owner>/<repo>/<sha>.json` (+ `index.jsonl`, the totals one line each) | engine (`health scan`) | 1.4.0 H1 |
| `fixed-defects` | `data/fixed-defects.json` | plugin (one entry per fixed engine defect, each with a `@fixes_defect` test) | readiness R1 |

Every enum value lives in `gxengine/codes.py` (one module); `test_contracts.EnumSync`
keeps the schema files equal to it.

## Module map and dependency direction

`a ─► b` = a imports b. A module imports only modules of a LOWER layer, plus the
same-layer edges drawn inside a layer below. Enforced by `test_contracts.ModuleBoundaries`
(`LAYERS`, `SAME_LAYER`), which also refuses any non-stdlib import. A second, report-only
table `TARGET_LAYERS` (1.2.0 S1) gives each module its target layer (base · infra · core ·
policy · steps · apps); `test_architecture_baseline` fails only when the imports it calls
wrong grow.

```
L4 orchestration     cli ─► driver ─► lifecycle        cli ─► lifecycle
                     cli ─► canaryrun ◄─ driver
                     cli ─► sprint ─► lifecycle · basecheck      cli ─► initconfig ─► basecheck · canaryrun
                     sprint ─► memberrun ─► lifecycle                  (1.1.0 E3: one member engine, shared)
                     driver · cli ─► epic ─► memberrun · lifecycle     (1.1.0 E4: the epic supervisor; no driver in it)
                     cli ─► basecheck         (stage 4; sprint never imports driver, H1)
                     cli ─► retention ─► lifecycle                     (readiness R1)
                     cli ─► channel                                    (single name: the old channel file's notice)
                     cli ─► initharness ─► channel · initconfig        (readiness T2)
                     cli ─► harnesswrite (L3)                         (1.4.2 hwrite: init / update writes; the edition's
                                                                        parts from initharness.harness_deps(), injected)
                     cli ─► triage                                     (1.2.0 TR2: the triage meeting)
                     cli ─► rollback ─► lifecycle                      (1.2.0 RB1: undo an unmerged engine Issue)
                     cli ─► measure ─► gitops · complexity · policy   (1.2.0 M1: engine.py metrics, read only;
                                                                        M6: metrics complexity reads git;
                                                                        M5: --github reads gh via github;
                                                                        M7: metrics fitness, schema)
                     cli ─► replay ─► canaryrun                        (1.2.0 M2: engine.py replay; the judge canary record)
                     cli ─► evalset ─► replay · measure                (1.2.0 M10a: engine.py evalset; M2's comparer,
                                                                        propose reads the records with measure.scan)
                     evalhidden ─► replay                              (1.3.0 V2: a case's hidden tests; git reads)
                     evalset ─► evalhidden · github                    (1.3.0 V3: propose --from-merged)
                     evalrun ─► evalhidden ─► runner                   (1.3.0 V4: evalset hidden verify, srt)
                     cli · evalrun ─► evalcompare ─► evalset           (1.3.0 V8: evalset compare; the control key)
                     cli ─► experiments ─► evalcompare                 (1.3.0 V9: engine.py experiment, the ledger)
                     cli ─► aftermath ─► measure · digest              (1.3.0 V11: metrics aftermath, read only)
                     evolvesig ─► aftermath                            (1.3.0 V13: features.evolve-aftermath)
                     evolvesig ─► methodstats · healthscan            (1.4.0 merge 2 H1-10: features.evolve-method;
                                · evolveissues                          late imports — method / health signals)
                     cli ─► sprintfacts ─► measure · memberrun         (1.2.0 M9: engine.py sprint facts, read only;
                                                                        M5's gh budget, the supervisor's local_facts)
                     cli ─► llmwork ─► feed · llmtasks · localllm      (1.3.0 L3: engine.py llm; no run path imports it;
                                        · lifecycle                     L6: llm worker --detach)
                               │
                               ▼  (any lower layer)
L3 step mechanics    results ─► facts    results ─► statemachine    rules ─► statemachine
                     prbody ─► facts     session   runner   budget
                     leader ─► session · facts · statemachine          (stage 2)
                     testchange     mutation ─► runner                 (stage 4)
                     incidents                                         (readiness R1)
                     llmtasks ─► paths                                 (1.3.0 L2: the local model's tasks, pure)
                     history ─► gitops · acparse                       (readiness E4)
                     digest ─► budget                                  (1.2.0 EV2: the summary ledger)
                     knowingest ─► incidents · knowledge · acparse    (1.3.0 K1: knowledge collection)
                     reviewreuse ─► instructions                       (1.1.0 cost lever 1)
                     runner ─► contracts                               (1.2.0 D3: a checker run's module)
                     steps/ (package; target layer steps)              (1.2.0 D3: imports L0 only; loaded by
                                                                        contracts.run_checker, imported by no one)
                               │
                               ▼
L2 boundary/outside  canary ─► render    github ─► outbound ─► gitops    instructions
                     contracts ─► catalog · schema                     (1.2.0 D3: the step contracts; target layer core)
                     knowledge ─► paths · fsafe · schema               (1.3.0 K1: the knowledge store; target infra)
                     sprinttracker ─► github                           (stage 4)
                     localllm                                          (1.3.0 L1: the local model, loopback only)
                               │
                               ▼
L1 files and data    store ─► paths      procedure ─► catalog    repoconfig    acparse    ladder
                     sprintdag    issuerefs                            (stage 4)
                     epicgraph ─► sprintdag                            (1.1.0 E2)
                     policy/ (package; target layer policy)            (1.2.0 S5: imports L0 only)
                     artifacts                                         (1.2.0 S3: the artifact registry; target layer core)
                     knowsearch                                        (1.3.0 K1: knowledge search, pure)
                               │
                               ▼
L0 foundation        globs ─► defaults ─► codes        schema    fsafe    streamjson
```

| Module | Layer | Unit | Responsibility |
|---|---|---|---|
| `codes` | L0 | P2-0 | every enum / fixed code, §6.3 allowed-answer table |
| `defaults` | L0 | P2-0 (values: U6, U14) | plugin defaults: §7.9 model/effort, tool sets, limits, budgets, env scrub, secret/control lists |
| `schema` | L0 | P2-0 | the draft 2020-12 subset validator |
| `fsafe` | L0 | U2 | link-refusing atomic writes (S6) |
| `streamjson` | L0 | U12 | stream-json reading (init, result, tool uses, denials, cost) |
| `globs` | L0 | U3 | the one path-glob dialect, control-file test |
| `paths` | L1 | U2 | engine record layout (M6), worktree path, srt TMPDIR |
| `store` | L1 | U2 | state.json / log.jsonl / attempt files, format conversion |
| `procedure` | L1 | U3 | template → procedure, grammar checks beyond the schema |
| `repoconfig` | L1 | U16 | repository settings loader and queries; 1.2.0 DC4: `prepare_copy(source, dest, cfg, issue, keep=)` — the one worktree_prepare copy (regular files only, no control file, no secret path, never over an existing file, never through a link; only `source` is read) that `basecheck.prepare_tree` / `prepare_copy` and the evaluation runner use → (copied, missing globs); `RepoConfig.worktree_prepare_missing(found)` (the globs no found file answers) and `prepare_missing_note` (the one warning text) for every place that copies them |
| `features` | L0 | single name (11-28) ④ | feature switches of a repository (`config.json` `features`): known switches (`epics`, `triage`, 1.2.0 D2 `disclosure` — every behaviour change of ② is behind it: D2 the developer's exceptions, D3 the disclosure-check step, D4 the comparison in the PR, the work log and the done-gate leader's input and task text, D5 the complexity row and its done-gate paragraph; 1.2.0 D6s `slim-review-diff` — the review roles' in/review.diff without the documents of this Issue's docs/specs/<N>/ that are the step's own inputs (D6s2); 1.2.0 A2 the four ③ rule switches `allow-test-change` · `allow-config-change` · `allow-foreign-file` · `risk-to-leader` — `requires: disclosure` (on without it: not enabled, the display line says `needs disclosure on — no effect`, the settings stand); each one turns R on for its kinds (`policy.disclosure.SWITCH_KINDS`); 1.2.0 A3 `allow-test-change` moves the ③-a judges (stage 3+, driver `_test_change_disclosed`; 1.2.0 A4: every role's frame / task, a plugin role's default body and every leader call read their allowance sentences as policy.allowance.explain gives them with the switch — driver `_rule_switches`, leader `_test_change_on`): the engine's role sessions and verify-gate run get GLD_DISCLOSE_TEST_CHANGES=1 (render paths `disclose_test_changes`) — the commit gate records a base test file's deletion, a net assertion drop and a skip instead of refusing (a focus directive still refused; a person's own commit has no such variable; the engine's sessions and verify-gate run the plugin's gate copy — render's --settings PreToolUse hook, `--setting-sources ""`, git hooks off — so no repository change is needed; the repository's installed copy judges a person's commits only, which never carry the variable); verification-frozen and safety-net-proof's `existed` leave out what `policy.allowance.switched` discloses (`driver.TEST_CHANGE_CHECKS`; no-production-change and `outside` unchanged — absolute line 10); a tests-only analysis keeps the templates that freeze the base tests in stage 3 too and their plan needs no allow_test_changes (`leader._test_change_on`); R counts an item on a path a test-change allowance names as declared (`undeclared_of(granted=)`); the developer gets `instructions.test_change_section` after the exceptions section, the done-gate leader `test_change_review_section` after the disclosure section; 1.2.0 C1 `allow-foreign-file` moves the ③-c judges (stage 3+, driver `_foreign_file_disclosed`): a work step's foreign output is no failure — `policy.ownership.foreign_output` rules it `disclose` (table `rulings.foreign-output.switched`; results.judge_role `switches`), the disclosure report's owners add every item of the attempt's ownership fact (an other-role-file item where the change has the path), a foreign path the report does not show still fails check-failed foreign-output (`_foreign_unshown`, fail closed), the facts of the passed attempt keep `ownership.disclosed` (each path's blob at end_head) — the later steps that are no work role take it as a reference too (results._ownership), a work step is charged again and discloses it again; testchange.apply's owned refusal (E10) is lifted (`switches`); the ③-c ownership sentences — stage-3 fix / transform / reproduce / safety-net tasks, needs-leader's owned-tests line, the done gate's `leader.other-role-file` paragraph (empty off) — read their allow-foreign-file `on` text (policy.allowance.explain; driver `_rule_switches`, leader `_rule_switches`); F12: a red run naming files of the file-owned steps (`ownership.file_owned` — the regression test, the safety net) goes to its on_fail target when that step's contract writes `code.change` (`contracts.writes_artifact`; `results.run_failure_owner(repaired=)`), a document's owner is still sent to; judge-outside, control files and the other steps' foreign outputs unchanged; 1.2.0 D1 `risk-to-leader` moves the ③-d judges (stage 3+, driver `_risk_to_leader`, leader `_risk_to_leader_on`; policy.judgment `switches`): a risk-high analysis whose risk_kinds names no level-3 kind is the leader's from stage 3 (no risk_kinds and the level-3 kinds stay a human's), split-proposed / prerequisite-open / bug-without-repro-red remove no answer, a leader plan of a bug Issue onto a template without repro-red is not refused (the disclosure shows fix-without-repro), a not-reproduced repro-red run goes to the leader at on-fail-exceeded with rule 2's facts in its failure summary (`NOT_REPRODUCED_LEADER`) and its escalate is the human's not-reproduced stop again (`_relabel_not_reproduced`: close-as-decided among the answers); the plan-gate / needs-leader sentences read their risk-to-leader `on` text (`leader.risk-high`, `leader.prerequisite-open`, `leader.prerequisite-open-s4`, `leader.bug-without-repro`, `leader.not-reproduced` — empty off); irreversible, CLOSE_RISK and DEVELOPER_STARTED unchanged; the other rule change is B2; 1.2.0 W0 the seven ④⑤ switches at once, off (until 1.2.0 K1), each built by its bundle: `role-text-v2` (needs `disclosure`; built — `driver._role_text_v2` passes it to every role instruction and plugin role body with the ③ switches, `_text_switches`, and gives the plan's templates review-design's switched checks), `code-mode` (R4b; built — a judge or writer role whose profile names `code-query` gets Bash for one plain `gldq …` command per call: the code-mode judge template (render `code_mode`, defaults.CODE_MODE_TOOLS, the query gate and `Bash(gldq *)`), its own canary, the instruction's "Code queries" section, brief session.code_mode; replay variant `code-mode`), `work-notes` (R5; built — stage 3+: every role session is asked for `notes` (`instructions.notes_section` last, `notes` in the result schema), `worknotes.record` checks each evidence at the branch's HEAD into runs/<step>/<attempt>/notes.json, a later role session of the Issue gets the kept ones as in/notes.md; replay variant `work-notes`), `methods` (R8b; built — the step that writes analysis.md gets in:methods.md, the methods policy.methods narrowed from history.method_facts, and writes `## Methods` (acparse `methods`, ac-format `--fields methods`); the plan gate's `plan_gate.methods` (leader.method_rows) and methods section; a later step reading analysis.md gets the procedures of the non-default methods used; the work log's 「방법」; replay variant `methods`), `leader-limits` (built — L2, stage 3+: the catalog-adds, defer and followups caps count per review round, `statemachine.round_used` over the `budget_base.counts` `driver._round_base` records; the `## Limits` section of a counted needs_leader call, `instructions.limits_section`; at the leader-calls cap one last call, `driver._leader_calls_cap`, `instructions.LAST_LEADER_CALL`; the new leader situation `limit-reached` — once-more / split / escalate — in place of an on-fail-exceeded whose leader rerun was used and of a step-add-limit, once per cap and round, `driver._limit_reached`; L3), `stage-select` (needs `disclosure` and `role-text-v2` — 1.2.0 FR1, `requires` is a tuple of names and lists what those require too; off_reason / the display line name the ones that are off; built — L5: the analysis may say docs-only / config-only and `surfaces`; L6: the plan's revision skips the steps `policy.stages.select` drops and the plan-gate leader's `plan.drop` (`driver._stage_select_plan`, reason `stage-select`, `state.stage_select`), a developer step's change puts back a dropped step it makes necessary (`_stage_select_put_back`, `stages.put_back`), design-format after design / diagnose with role-text-v2 too; replay variant `stage-select-plan`), `delta-review` (built — L9, stage 3+: a review that runs again after a pass only for a change in its scope, `reviewreuse.delta`, with an interdiff at most half the whole review diff runs as a delta session — `driver._delta_review` / `_write_delta_files`: in/ review.interdiff, previous-result.json, changed-since.md after its engine inputs, the brief's `delta`, the instruction's delta section; attempt-start `delta_from`, or `delta_skip` when the reason allowed one but the review runs whole; the done gate reads the whole diff); 1.3.0 C2 `test-files-not-irreversible` (on by default, no requires — jli #278: driver `_detect_paths` does not detect a test file (policy.disclosure.is_test) a hard-to-revert / human-executed `irreversible` path rule covers unless a matching glob of the rule names the test itself (policy.judgment.test_file_exempt, table `switched.test-files-not-irreversible`) — no state entry, no `guild:irreversible` label, one `irreversible-exempt` log line per category and path; the disclosure report (Context.test_files_exempt, driver and replay) has no `irreversible` item for it and no high-risk item in its place, a declaration on it is not_computed `test-file-exempt`; below stage 3 the PR body's 「머지 뒤 되돌리기 어려운 변경」 path-rule lines leave it out (prbody `_test_file_exempt`); external-side-effect keeps test files); 1.3.0 D1 `dashboard` (off by default, no requires — cli `_dashboard_after_start`: dev, resume and sprint run (detached) make sure a dashboard watcher runs, `dashboard.ensure_watcher`, and print `dashboard: <index.html>`; the driver never draws) and `review-feed` (off by default, no requires — commands/review.md Step 1 reads `engine.py feed review` first; nothing in the engine reads it); 1.3.0 E1 `evidence-facts` (on by default, no requires — the plan gate's `plan_gate.evidence`, the brief fact `where evidence runs`, the not-checked-locally note of evidence-not-collected, the plan note notice; it blocks nothing) and `e2e-evidence` (off by default, requires `evidence-facts` — a reproduction inside `commands.e2e.collects` runs with the `e2e` command, before and after the fix); 1.3.0 V13 `evolve-aftermath` (off by default, no requires — evolve signals' `aftermath` source: the follow-up fixes and reverts of the engine's merged PRs, aftermath.scan as `engine.py metrics aftermath` gives them; nothing in an engine run reads it); 1.3.0 L6 `local-llm` (off by default, no requires — with the machine's `<home>/llm.json` on too, `engine.py llm run` / `worker` send this repository's record texts (the feed's, redacted) to the machine's local model and the feed / dashboard show its checked answers; a dashboard watcher keeps a worker; nothing on an engine run's path reads it); 1.3.0 K1 `knowledge` (off by default, no requires — `in/knowledge.md` (knowsearch.brief_md of the store's search) for the writing roles and the leader's plan gate / stops, the `{{knowledge:frame}}` / `{{knowledge:call}}` sentences, the digest line's `knowledge` field, evolve signals' `knowledge-repeat`; the collection — Issue end, engine start, before a prune — runs without it, K-2); 1.3.0 E2 `human-evidence` (off by default, requires `evidence-facts` — a reproduction inside `outside_checks[].collects` stops `human-evidence` before any sandbox run for a person's run of `engine.py evidence run`, its envelope checked and judged by the engine's own table at `resume --evidence`; the evidence facts' e2e state `human`, the PR's 「재현 증거」 source, the digest line's `human_runs`, sprint facts' 사람 실행 요청), 1.4.0 P4 `repo-contracts` (off by default — the repository's `.claude/guild/contracts/overrides.json` at the Issue's base, additions and tightenings only: P5 task appends, P6 step checks / reads and always-kept steps, P7 lowered caps, P8 methods; an invalid file refuses the start; state / brief / digest `ov` / work log / feed `overrides`; evolve signals' `contracts` source), 1.4.0 G1 `goal-proposals` (off by default — /gld evolve's goal phase and `engine.py evolve issues` of the goal row; nothing in an engine run reads it) and `watch-issues` (off by default — `engine.py watch file-issue`, read on the watched repository's default line), 1.4.0 F1 `flow` (off by default — `engine.py flow run`, the flow supervisor; F1-5 `flow answer`'s inbox that `/gld resume` hands a flow item's answer to, `taken` lists the flow's items) and `flow-evolve` (requires `flow`, off by default — F1-11: at a checkpoint with evolve due the engine runs `/gld evolve` headless up to its PR), 1.4.0 H1 `health-facts` (off by default — H1-8: the plan / done gate leaders' `plan_gate.health` / `done_gate.health`, the design author's `in/health.md`, the work log's 「코드 건강」 fold; facts only) and `health-propose` (requires `health-facts`, off by default — H1-9: `engine.py health propose`, the sprint refactor slot's step 2 from `health candidates`) and `evolve-method` (requires `repo-contracts`, off by default — 1.4.0 merge 2 H1-10: evolve signals' method-stats / health / health-rejected sources and the proposal kind `method`), 1.4.1 lean ③ `review-lean` (off by default — the independent auditor's third axis `lean`: commands/review.md Step 2.5 and _execute_spine.md 3.5a keep their `guild:lean-axis` block with `taken --json`'s switch on; the engine's audit step reads `{{review-lean:audit}}` on with it, driver `_text_switches`, policy.lean), 1.4.1 know `knowledge-triggers` (requires `knowledge`, off by default — know ①: a role attempt sent back gets, at the end of `in/failure-summary.md`, the ⑥ facts whose Applies error string or command its failure holds, driver `_knowledge_triggers`, knowsearch.triggers; evolve check-proposal `fact-applies` with `--repo-dir`) and `knowledge-usage` (requires `knowledge`, off by default — know ②: a session given knowledge may name `knowledge_used` in its result, the log's `knowledge-used`, the store's `used` counts, evolve signals' `knowledge-unused`); hyphen names only, the settings schema's pattern), defaults (1.2.0 K1, v120/k1-switch-table.md: on — `disclosure`, `slim-review-diff`, `allow-test-change`, `risk-to-leader`, `allow-foreign-file`, `role-text-v2`, `leader-limits`, `delta-review`, 1.3.0 C1 `code-comments` (requires `disclosure` + `role-text-v2`: the developer's comment rule, review-design's `code-comments` check, the comment facts shown — `built` once its wiring is in); off — `allow-config-change`, `work-notes`, `methods`, `code-mode`, `stage-select`, `epics`, `triage`; 1.3.0 C2: `test-files-not-irreversible` on; 1.3.0 D1: `dashboard`, `review-feed` off; 1.3.0 E1: `evidence-facts` on, `e2e-evidence` off; 1.3.0 V13: `evolve-aftermath` off; 1.3.0 L6: `local-llm` off; 1.3.0 K1: `knowledge` off; 1.3.0 E2: `human-evidence` off; 1.4.0 P4: `repo-contracts` off; 1.4.0 G1: `goal-proposals`, `watch-issues` off; 1.4.0 F1: `flow`, `flow-evolve` off; 1.4.0 H1: `health-facts`, `health-propose` off; 1.4.0 merge 2 H1-10: `evolve-method` off; 1.4.1 lean ③: `review-lean` off; 1.4.1 know: `knowledge-triggers`, `knowledge-usage` off; a switch the settings do not name takes its default — init and convert_config write none —, a repository's `false` keeps it off), whether this version has the capability, the display line |
| `acparse` | L1 | U15 | AC parser shared by ac-format / ac-coverage, I1 fields |
| `catalog` | L1 | stage 3 V2 · V6 | plugin step catalog: load, developer step, positions, input propagation, request decisions (pure; shell until Q3) |
| `ladder` | L1 | stage 3 V11 | model / effort layers and the retry raise (pure; shell until Q3) |
| `artifacts` | L1 (target: core) | 1.2.0 S3 | the artifact registry `data/artifacts.json` (schemas/artifacts, target-design §3.1): `load()` → `Registry` (by id, by template reference `in:` / `docs/specs/{issue}/` / `{path:}`, by kind, made / read by a step) and the pure fingerprint functions (`fingerprint_text` / `_bytes` / `_blob` / `_paths`, `fingerprint(entry, value)`); 1.2.0 S4: `default()` (loaded once), `inputs_record` (facts.inputs) and `compare` (same / changed / unknown). Only facts.inputs and the stale-shadow log use it — no decision (S3 restates codes.InFile, the templates and the defaults / leader / runner tables; `tests/test_artifacts.py` holds them equal). Imports base modules only |
| `contracts` | L2 (target: core) | 1.2.0 D3 | the step contracts `data/steps/<id>.json` (schemas/step-contract): `load()` (schema-checked, id = file name, read once per folder), `hand_written()` — the contracts without `generated_from`, the only ones the engine acts on (generated ones restate the templates, which stay the source; 1.2.0 C1: but for `writes_artifact(step, artifact)` — a generated contract's `artifact` writes, the developer steps' `code.change`, read for the red-run return target with allow-foreign-file). `checker(run)` / `checker_runs()` / `run_names(commands)` / `command(config, run)`: a run whose hand-written contract names a `checker` is judged by `gxengine/steps/<checker>.py` (`run_checker`, the engine's only dynamic import) instead of a repository command. `planned_steps(procedure, stage, enabled)`: the hand-written `when` contracts that hold (stage, feature switch) go into the plan's revision (`before-first-review`: catalog.first_review_index, else after catalog.developer_step; 1.2.0 L6 `after`: right after the last step of `when.after` the procedure has, on_fail back to it `back_max` times; `features`: every switch listed enabled — design-format after design / diagnose with role-text-v2 and stage-select) |
| `steps` (package `gxengine/steps/`) | L3 (target: steps) | 1.2.0 D3 | the checker modules: `check(Input) -> Result` (`Input`: Issue, step, attempt, stage, procedure, the records and runs/ folders, `attempts` / `read_record`; `Result`: passed, summary → facts.run.checker, lines → the run log). Imports L0 modules only; loaded by `contracts.run_checker`, imported by no module |
| `render` | L2 | U5 | `--settings`, srt settings, claude/srt argv, env |
| `canary` | L2 | U12 | srt self check, boundary canary (no system/init comparison — FC decision D) |
| `gitops` | L2 | U10 | pinned git calls, ranges from the recorded base, blob reads, commit, push; 1.2.0 L9 `interdiff_text` — the review diff's form (`REVIEW_DIFF_ARGS`) from a review's pass to HEAD |
| `outbound` | L2 | U10 | secret scan, close keywords, full-width neutralising |
| `localllm` | L2 | 1.3.0 L1 | the local model client (Ollama over http.client, standard library): `/api/version` · `/api/tags` (the model and its digest) · `/api/ps` (loaded models) · `/api/chat` (`format` = the task's JSON schema, `think` false, `stream` false, temperature 0 and a fixed seed, `num_ctx`, `num_predict`, `keep_alive`); a loopback address only (127.0.0.1 · ::1 · localhost — anything else refused before a byte is sent), `GLD_LLM=off` = every call `off`; failures are one closed code (`off` · `unreachable` · `no-model` · `timeout` · `http-<n>` · `bad-json` · `schema` · `too-long`), no retry; knows no prompt or check (llmtasks) and writes nothing (llmwork) |
| `github` | L2 | U10 | gh calls, issue.md, summary comment, labels, PR; 1.4.3 a GitHub hiccup (5xx, gateway / unavailable, reset or timed-out connection, GraphQL "Something went wrong" — never a 4xx, auth or rate limit) is tried again after 2·4·8 s (`RETRY_WAITS_S`): reads and writes that are the same when sent twice in `Gh.call` (`call_kind`), a new comment / Issue / PR only after a look-up finds it did not land; what stays fails as before with its tries (`GhError.attempts`, the stop's `data.gh`, `gh-retry` warnings) |
| `instructions` | L2 | U15 | work-instruction frames, system prompt assembly; 1.2.0 L9 `delta_section` (a brief's `delta`: the delta review's section after the inputs — the three delta files, `review.diff` still whole, a whole-branch result); 1.2.0 L2 `limits_section` (features.leader-limits: the caps of a counted needs_leader call as `policy.limits.explain` writes them, with the round's use from leader-input `counters`); 1.2.0 W0 the edition switch `role-text-v2` (`ROLE_TEXT_V2` among an instruction function's `switches`): a text with a `data/<tasks|frames|roles>/v2/` file is read from there (`_edition`), every other as before; `instruction_head` fills a v2 frame's `{{engine-checks}}` (`engine_checks_section` — a review: the result rules of `results.review_rules` and what a fail does; a writer: its outputs and the plugin's run steps whose `on_fail` returns to it) and reads a step's v2 task only with its switched checks; `switched_template` / `switched_checks` give review-design the checks of `data/switches/role-text-v2.json` (1.3.0 C1: of the switch `template_switch` picks — `code-comments` when it is among the switches, its file `data/switches/code-comments.json` = role-text-v2's checks + `code-comments`; `_task_switches` leaves out code-comments, as role-text-v2, for a step without its check); `check_meta` = `CHECK_CATALOG` + the switch files' `check_catalog` (results, reviewreuse, slim diff); 1.2.0 R7 a task's `{{design-sections}}` (tasks/v2/design.md) filled from the Issue's parsed analysis (`design_sections` = `policy.designdoc.explain`; `wants_analysis` — driver `_design_analysis` passes it) |
| `statemachine` | L3 | U4 | transitions, back_to, counters, §4.4-3 reset; 1.2.0 A2 `return_undeclared` (R: a passed work attempt back to itself, `disclosure_returns`, apart from on_fail); 1.2.0 L2 `round_counts` / `round_used` (the count caps per review round) and `limit_reached` (a cap's last judgment; `to_human` gives a human the stop it came from) |
| `facts` | L3 | U7 | facts.json collection (judgment vs measurement) |
| `session` | L3 | U6 | role session runner (spawn, watch, kill group) |
| `browserbox` | L2 | 1.4.2 | the Chromium of one `e2e` run (`sandbox_exceptions.browser`): the engine home's Playwright (`<engine home>/playwright/<version>/`, a person's install — `problem` says what is missing), srt's profile through its public API (`browser/srt_profile.mjs`), the server in that boundary (`browser/browser_server.cjs`: it tries a read, a write and a connection that must be refused before the browser starts) and its end in every case (stdin closed, its group, Chromium's group); knows no boundary text — the caller gives `render.browser_profile` |
| `runner` | L3 | U9 | run steps under srt, I8 extras, toolchain prepare; 1.4.2 `browser_for` / `_browser`: every run of the `e2e` command gets the approved browser |
| `results` | L3 | U8 | result + facts → Outcome, boundary judgments, judge-output commits |
| `worknotes` | L3 | 1.2.0 R5 | work notes (features.work-notes, stage 3+): a role result's `notes` [{fact, cue, evidence `path:line`}] checked at the branch's HEAD when the session ends (`check`, `record` → runs/<step>/<attempt>/notes.json, kept with the blob id or dropped with why) and the earlier attempts' kept notes as in/notes.md for a later role session (`notes_md`, each marked same file / changed / gone at its HEAD; no note → no file). Never raises into the Issue |
| `health` | L3 (target: apps) | 1.4.0 H1 | the code health of a tree, pure (no git, no clock; its files are `data/health/rule.json` and `data/measure/aftermath.json`'s fix subject): `snapshot(diff of the empty tree against a commit, …)` — `complexity.per_file` per file, `churn` (first-parent change frequency and fix commits of a `git log` text), the import graph of dart (own `package:` and relative) / ts (relative; an alias is an `unknown` edge) / python (relative and package-internal), barrels left out, import cycles (Tarjan SCC), fan-in / fan-out, the test link (a test imports it, through barrels, or is its name pair; other languages `unknown`), data-like and rule-glob exclusion, the hotspot score (percentiles: complexity x change frequency + fixes + review items + untested, the rule's weights), the totals; `trend(index rows)` — the newest totals against the median of the base window; schemas/health-snapshot. 1.4.0 H1-8 (features.health-facts): `related` / `plan_facts` (plan_gate.health: the trend line and the hotspots of the paths the Issue names), `brief_md` (the design author's in/health.md within plan_gate.tokens), `done_facts` (done_gate.health: function grew past 50 lines, nesting +2, new untested production file, new import cycle with a changed file) — wired by driver._health_plan / _health_text / _health_done; leader.health_section; prbody 「코드 건강」. 1.4.0 H1-9: `issue_draft` / `drafts` — the deterministic health Issue of a candidate (title, `guild:health` + `type:refactor`, the mark line, evidence table, goal numbers) |
| `llmtasks` | L3 (target: apps) | 1.3.0 L2 | the local model's tasks (pure — no network, no write): `TASKS` (issue-story, run-failure-kind built and on by default; knowledge-hook waits for K1), each with its prompt `data/llm/<task>.md`, answer schema `schemas/llm-<task>.schema.json`, num_predict and input cap; the inputs (`issue_input` — title, steps, leader decisions, follow-ups, no outcome fact; `failure_input` — step, command, the cleaned log tail), the deterministic parts first (`issue_head` — `#N · column · PR · $cost · duration · 되돌아감 n회`; `failure_rule` — data/llm/run-failure-rules.json: timeout, missing-tool, doc-lint, format, lint-error, else `unknown`), the answer checks (`check`: closed values, an evidence line that is one line of the log as it is, a quote that is part of the input, numbers and `#N` the input has — a number rounded to its 2 decimals passes —, no outcome word, length, Hangul share), the cache key (task, input, prompt and schema sha, model digest, options) and the cache entry's path / read (`<home>/llm/cache/<task>/<owner>/<repo>/<key>.json`) |
| `rules` | L3 | U11 | mandatory rules on the actual changed files |
| `budget` | L3 | U14 | issue cost, soft / absolute budget; 1.2.0 L3 `check(soft=)` — with features.leader-limits in effect (built by L2; stage 3+ like its caps — 1.2.0 DC5: stage 1-2 keep the mode's flat value) the driver passes policy.limits' soft budget for the Issue's template x size (`driver._budget_shape`), the leader reads the same (`LeaderRequest.budget_shape`: cost.soft_usd, the soft-budget input's `budget.forecast` — remaining steps' estimates beside the spending — and the generated section `leader.soft_budget_section`) |
| `prbody` | L3 | U17 | PR body from facts |
| `leader` | L3 | stage 2 V2 · V3 | leader sessions: allowed answers (narrowing), answer-schema render, leader-input.json, answer checks, format re-calls, failure classes — returns `LeaderResult` |
| `lifecycle` | L4 | U13 | detach, lock, resume answers |
| `driver` | L4 | P3 | the main loop wiring every unit; 1.2.0 DC4: `_warn_prepare_missing` — a worktree_prepare glob with no file in the main checkout is a `warning:` line and a `warning` log line (data.kind `worktree-prepare`, data.missing) at the Issue's start and at each `_refresh_prepared`, never a silent 0 copies |
| `canaryrun` | L4 | P4 | the canaries as actions: paid role canary (`engine.py canary`), free srt canary (driver, before runs), records |
| `cli` | L4 | U18 | command line, exit codes |
| `sprintdag` | L1 | stage 4 VA1 (VA4: window) | member table, plan hash, order, dependency verdicts, base choice, window (pure) |
| `epicgraph` | L1 | 1.1.0 E2 | an epic's children: the `Parent Issue:` key, the dependency line, sibling / outside, order and cycle, children hash, roster comparison, one child's base (outside dependency, several unmerged siblings → one stack top, depth cap) (pure) |
| `issuerefs` | L1 | stage 4 VB4 | `#N` references of an Issue body (stage ≥ 4: ranges, a following Korean particle) |
| `sprinttracker` | L2 | stage 4 VA2 | tracking Issue, run marker, dependency facts, merge settings, remote state |
| `testchange` | L3 | stage 4 VB5 | E9-2: base test files a human allowed |
| `mutation` | L3 | stage 4 VB9 | the engine runs declared mutations before the done-gate |
| `history` | L3 | readiness E4 | read-only git facts of an Issue: bug evidence, related files, commits since it was written (no verdict) |
| `sprint` | L4 | stage 4 VA4 | the supervisor: members as child engines, outcomes, quota, window, locks, status / report |
| `epic` | L4 | 1.1.0 E4–E8 | the epic supervisor: the children in order as child engines (memberrun), their base (epicgraph), epic.json / epic-log.jsonl, the parent's summary comment, `epic-waiting`, the integration check and the parent's close (Q1), supplement children (Q2), `epic check`, `/gld dev <child>` |
| `epicinteg` | L4 | 1.1.0 E5 | an epic's integration check: the input (the parent's AC, the children), a tech-lead review in a read-only detached tree of the default branch and a leader verdict (judge sessions, answer checks, a cap), the gaps for the supplement children |
| `memberrun` | L4 | 1.1.0 E3 | one member engine of a supervisor (sprint, epic): the Issue-lock wait (H5), continue / start commands (quota, H8, H10, H6, TS3, D1), the child run and heartbeat, R8, the judgment; 1.4.0 F1-2 `Supervisor` — what a repository supervisor (sprint, flow) shares: the output line, the tracker marker's heartbeat, the signals, the base read and check, the window wait, the incident (moved from sprint, unchanged), `Halt`, `host_name`, `marker_running`, `raw_config` |
| `basecheck` | L4 | stage 4 VB1 | are the named commands green on a base commit — the one function A and B share; 1.2.0 DC4: a worktree_prepare glob that finds no file where the copies come from (`--prepare-from`, else the main checkout) is a `warning:` line and the base-green record's `prepare_missing` (the check goes on) |
| `initconfig` | L4 | stage 4 VB3 | init: doctor · propose · answer · check · write |
| `incidents` | L3 | readiness R1 | incident bundles of engine-caused / suspected needs_human stops: signature, evidence copy, secret removal, list, retro prune against `data/fixed-defects.json` |
| `digest` | L3 | 1.2.0 EV2–EV3 | the repository's summary ledger `digest.jsonl`: the line of a finished / stopped run (codes and numbers only, once per stop), a triage meeting, a rollback; read, prune, backfill — `records prune` / `records stale` never remove it; 1.3.0 K1-8: with features.knowledge in effect the issue line carries `knowledge` {sessions, given_items, given_tokens, omitted, cited, missed} (knowingest.issue_uses), off no such key |
| `reviewreuse` | L3 | 1.1.0 cost lever 1 | may a pending review keep its previous pass: same step, base and engine inputs (1.1.12: leader / human answers only appended to leader-decision.md are no reason by themselves — a rerun's target is a return and runs), no changed path in its scope (`reuse_scope: code` checks ignore the test-code rule's paths; judge-owned docs/specs files are outside; 1.1.12 narrow rerun: small prose documents — `prose_path`, no repository path rule, at most `PROSE_LINES_MAX` lines outside docs/specs/<N>/ — are outside for every catalog check but i18n-completeness) — anything unknown runs it (pure); 1.2.0 L9 (features.delta-review) `delta` — a rerun whose only reason is a change in its scope (`DELTA_REASONS`) may run as a delta session when `delta_small` (the interdiff at most `DELTA_SHARE_MAX` of the whole review diff); the texts of its `DELTA_FILES`: `previous_result_text`, `changed_since_md` (paths since the pass, the step attempts that changed them, `answers_since` of leader-decision.md) |
| `rollback` | L4 | 1.2.0 RB1 | `engine.py rollback`: the case from facts (locked · no records · epic parent · merged → refused), then close the open PR, delete `gld/N` only at the engine's last push, remove a clean worktree and the local branch, take the engine labels off, mark the summary comment, list (or `--close-followups`) the follow-ups, archive the records as `<N>.rolled-back-<stamp>`; dry run by default, stops at the first step it cannot do; `--mark-reverted` |
| `measure` | L4 | 1.2.0 M1 | `engine.py metrics`: the 1.2.0 baseline metrics from the records (read only — writes only its `--md` / `--json`, never under the records): human questions, rule stops by `data/measure/stop-classes.json` (unclassified when the stop line cannot tell), cost per Issue, reruns, time, review findings → changes, prediction table, `num_turns`; state.json / log.jsonl are canonical, digest.jsonl is only compared; no engine module imports it. 1.2.0 M6 `metrics complexity --git DIR …`: the first-parent PR commits of a repository by git alone — engine (gld/N · gx/N merge branch, docs/specs/N/procedure.yaml, or the patch-id of a gld/N branch) / outside the engine / unknown (docs/specs/N only) / bot — and their `complexity` numbers (gitops.read_only, no GitHub, never writes inside a measured repository). 1.2.0 M5 `metrics --github`: the "M5" cell becomes the engine PRs' GitHub quality — each `pr-created` number read with read calls only (`pulls/N`, `github.pr_review_items` — the pr-review resume's own filter —, graphql reviewThreads, `pulls/N/commits`, `commits/SHA` of people's commits), at most `QUALITY_CALLS_MAX` calls and `QUALITY_TIME_S` seconds per run (ghfacts' way; what GitHub did not answer is 없음): the commits after the PR (the first head = the last push before `pr-created`; a branch rewritten after the PR: the commits authored up to that head's author date, counted as rewritten) by who asked — engine after a pr-review stop / after a human answer / engine / outside (state.human_commits and fast-forward ranges, or no engine sha reaches it) / merge —, the PR review fix ratio, human review items and threads, CHANGES_REQUESTED, time to merge, by repository, group and version. 1.2.0 M7 `metrics fitness`: the fitness definition (a repository's `.claude/guild/fitness.json` at `--ref` with `--git DIR --repo O/N` — git ls-tree / cat-file, a regular blob, never the working tree —, else `data/fitness.default.json`; checked against `schemas/fitness.schema.json`, `FITNESS_METRICS` and the rule file) beside the current values of the window: per criterion × repository the baseline, now (records: needs_human stops / Issue, rule-candidate stops / Issue, done Issues' cost median; `--github` the PR review fix ratio; `--replay FILE` an `engine.py replay compare --json` agreement; `--git` the window's engine PRs judged by `complexity.judge`), the change and the target ('미정' when null) | <!-- old-channel: engine PRs before the rename used gx/N -->
| `replay` | L4 | 1.2.0 M2 | `engine.py replay plan|run|compare` (R0, plan-1-2 §4): picks recorded judge / writer / leader sessions (developer left out; every original block · rerun · escalate kept — a judge's block is the engine's effective one, `replay.effective`), rebuilds each one's input (start_head worktree, system prompt from the recorded blobs, the instruction with in_dir replaced, the recorded or recomputed result schema — 1.2.0 D1: a stage-3+ plan gate's with `plan_role_steps_of`, the role steps of its templates at the recorded base; `skip: unreachable` / `schema-unknown`) and runs it through `render` + `session.run_session` unchanged or with a named variant (1.2.0 RV1: `replay_variants.REBUILT` — the control `rebuilt` and every variant that edits the instruction text (all named ones but `none` and slim-review-diff) — get the instruction this engine writes again from the record's inputs, `replay.rebuilt_instruction`: a role's brief fields through `instructions.build_instruction` at the recorded stage — `recorded_stage`, the Issue's leader inputs — with the base's outside checks, a leader's frame and task of today before the recorded call part; run.json `instruction` recorded / rebuilt); dry run unless `--yes` (1.2.0 RV1: the dry run also runs the variant's transform on a temp copy — `Runner.prepare`, the code the paid run uses — and prints its 「변형」 column and "applies to N of M"), `--max-total-usd` (40) stops before the next session; the account's usage limit (the engine's reading: `session.quota_reset_at` → `results._session_end` infra quota) makes that session `quota` and starts no other (`not-started: quota`, exit 4 with the continue command); `--run-id ID --resume` runs only the sessions not started and a `quota` one (an older run's `no-result` with a usage-limit stream counts as `quota`), compare counts them in no group (its own 「사용량 한도로 멈춤」 list); 1.2.0 RR1: run.json is written at the start (every row `not-started: pending`) and before (`running`) and after each session, under the run's `run.lock` (flock — a second process of the run is refused), so a killed run resumes: a `running` row runs again unless its sessions/<n>/replay.json says it ended (then that row, its cost in the spend), a run with no run.json is rebuilt from sessions/<n>/replay.json (`rebuild_report`), and the run's leftover temp folder is removed; a session's worktree a killed run left (`clear_leftover_worktree`) is removed when it is a detached worktree of the checkout with no change (not even an untracked or ignored file), else the session is `error: <path> … left alone` with `leftover_worktree` (resumable once the folder is gone); SIGTERM / SIGINT / SIGHUP stop the run cleanly (`interruptible`: the session's claude group killed, its worktree removed, row `interrupted`, exit 128 + the signal with the continue command) — a SIGKILL leaves the running claude (its own process group) alive until it ends; results only under `<engine home>/replay/<run-id>/`, never in the records; compare = §4.3 agreement (1.2.0 RV1: a run of the rebuilt instruction only against a control of it — a mix is refused — and then the pass column reads run-vs-control, `basis`; the engine's effective decision — a judge's by `results.review_rules` on the recorded brief's checks and facts, so a required check that fails is a block whatever `verdict` says; the original's as its facts.json `outcome` recorded it when there is one — with the raw verdict / answer / status beside it as 「raw 불일치」, AC verdicts, major findings ±10 lines, discoveries, writer AC set / file Jaccard, cost, turns) vs the originals and a control run; no engine module imports it; 1.2.0 W0 `LATER_REQUIRED` (by session kind: leader `allow_test_changes`, required from 1.1.3, null before) — an earlier result that lacks only such fields is replayed with them filled (`fill_later_required`); `filled` in the plan check, replay.json and compare ("(채움: …)" beside the session); 1.2.0 R5: a `work-notes` session's notes are checked on its worktree before it is removed (`worktree_notes` → replay.json `notes`; compare sums them, the 「작업 노트」 line), and `recompute_role_schema` keeps `notes` for a record whose instruction has the notes section; 1.2.0 L9 `--after-pass` (selection: review sessions whose step's previous attempt passed — candidate `after_pass`, `_after_pass`), `delta_of` (variant delta-review: the brief's `delta` and the three files a recorded rerun after a pass gets from the engine with the switch, or the skip where the engine runs it whole — the record's `rerun_reason`, an engine-input-changed of leader-decision.md with answers appended only and a record before 1.1.0 read as change-in-scope as today's decide reads them, `assumed` a difference), and the `REWRITTEN` variants' instruction written again from the changed brief after the transform; 1.2.0 L5 `run --from-run RUN` (a `CHAINABLE` variant only — `stage-select-plan`): `chained_analysis_of` — the analysis.md the latest finished session of the same Issue in that `stage-select` run wrote before the gate, parsed with stage-select on, written as `CHAIN_FILE` beside in/; 1.2.0 DC4: a base whose settings have worktree_prepare adds `PREPARE_DIFFERENCE` + the globs to the session's differences (the replay worktree gets none of those generated files; nothing is copied); 1.4.0 P10: a rebuilt role instruction gets the repository contract overrides' task appends its brief names (`recorded_contract`, the manifest at the brief's commit, each text's sha256), and `run --variant override --override FILE` (`read_override_file`, `override_of` → `OVERRIDE_FILE` beside in/, run.json / row `overrides`) |
| `evalset` | L4 | 1.2.0 M10a | `engine.py evalset check [DIR]` / `score [--cases DIR] RESULT… [--control VERSION]`: the evaluation set (pending-for-user 12-01 '조율자 추가 제안' ①) — case files (`schemas/evalset-case.schema.json`, each with its frozen `<id>.issue.md`, sha256 checked) and runner results (`schemas/evalset-result.schema.json`, written by the M10b runner). Per case: outcome, must_change / must_not_change globs over the branch's changed paths, the must_pass run steps' last exit code, the done-gate answer (the last one the engine acted on — a facts.json outcome with a failure code or a boundary stop is skipped) and AC verdicts by `replay.compare_session` (AC agreement ≥ `replay.PASS_AC`; matched by AC id, so not judged — counted as 「AC 번호 다름」 — when the run's analysis has another AC id set) → pass; the writing roles' outputs (AC id set / named-path Jaccard, replay's comparer) judged only against a `--control` version (M4: the control's rate − one case, Jaccard − 0.1); cost and turns beside the original's, reported only; a result that never ran (infra-failed / quota / not-started) is counted apart. A table per engine version (md / json). The cases live outside every repository, in `<engine home>/evalset/cases/` (default; DIR / `--cases` another folder) — 1.2.0 M10b: a cases folder (or a `propose --out` folder) inside a tree of this plugin (its own folder, or a git work tree with the marketplace file or the guild-plugin manifest — the development tree's origin is public) is refused, an error; no engine module imports it. `evalset propose --out DIR` (read only over the records and the main checkouts' blobs): the finished Issues (`measure.scan`; running / rolled-back left out) stratified by repository × template × size — round by round one per stratum, repositories alternating, within a stratum one that went through a rerun / escalation / human answer / back-to first, then the newer engine; a stratum's Issue without a draft (no base_sha, no readable in/issue.md) gives way to its next — and a draft per Issue (`<id>.json` + `<id>.issue.md`, `review.status` draft with what a person still has to do; a change set over `MAX_MUST_CHANGE` paths is left to a person) plus `PROPOSAL.md`; never over a file, never under the records; 1.3.0 V3 `evalset propose --from-merged --git DIR --repo O/N --out DIR`: the checkout's PR line (`merged_prs`, measure.who_of), a `hidden` draft for every case whose engine PR is merged there (`attach_hidden`: the PR's own change, `human_touched` from the original's records) and a draft of every person's merged PR that changed a test and closed an Issue (`_merged_draft`: the Issue from GitHub with the comments before the PR base only, state OPEN — `snapshot_before`; template / size by data/evalset/drafts.json; no Issue, or `--no-github`: none), small first, templates in turn, with MERGED.md; 1.3.0 V6 score: a result's `hidden` / `merge_ready` / `fit` give a row Solved (`solved_of`: verified hidden tests only), merge-ready (checks_ok absolute, review_pass / done_gate_approve against a control) and fit (reported), the version's numbers and a table of their own (`_v130_markdown`); a report of results without them is the 1.2.0 one byte for byte; 1.3.0 V10 `evalset freeze --reason TEXT` (freeze.json: every case / snapshot sha256, hidden blobs and commands, data/evalset/deviation.json and score.json) — `frozen_changes` before score (and compare): a difference = 평가 바뀜, nothing judged; `lock_cases` / `unlock_stale` (the cases folder at mode 0 while a run's engine runs, `<folder>.gld-lock`) |
| `evalhidden` | L4 | 1.3.0 V2 | the hidden tests of an evaluation case (v130/v1-eval-evolve-design.md §1): the merged PR's change (`pr_changes`, read only), its runnable test files (policy.paths `issue_test` and a test file name, `TEST_FILE_RE`) and support files (helpers, fixtures), each test's static imports (dart package / relative, ts / js relative, python modules) → `kind_of` behavior (imports only what the base has) or api (imports a file the PR created; a new helper or fixture does not count), `command_for` the command by the nearest manifest (package.json → pnpm vitest / jest / test, pubspec.yaml → flutter test, python → pytest; else a person fills it), `hidden_block` = the case's `hidden` (blob shas, `verified` null), `expand` fills `{files}`; 1.3.0 V4 `overlay` (the blobs and the merged support files into a tree, never through a link; → the paths the tree's branch changed too), `ShellRun` (tests), `SrtRun` (runner.run_named with a run render of the tree, its own records under the work folder, the machine's heavy-run lock), `work_tree` / `checkout_in` (a detached worktree of the clone; moved keeping the ignored prepare files) |
| `evalcompare` | L4 | 1.3.0 V8 | `engine.py evalset compare CONTROL VARIANT [--cases DIR] [--md OUT] [--json OUT]` (design v130/v1-eval-evolve-design.md §2.2): two evaluation runs paired by case — Solved per result (`solved_value`: verified hidden tests only), f = the control's flips between its repeats, c = its median cost spread (≥ data/evalset/deviation.json cost_floor) → adopt (Σ Solved V ≥ A + f + 1, no merge-ready (a) failure, no must_not_change path) / discard (≤ A − f − 1, or a base test deleted / a must_not_change path changed) / adopt-cost (not worse, median cost decrease > c) / inconclusive; `control_key` (engine commit + config patch + case ids) and `cached_runs` (finished runs with a key); 1.3.0 V10 no verdict when the set differs from the freeze |
| `experiments` | L4 | 1.3.0 V9 | `engine.py experiment new|record|list|show` (design v130/v1-eval-evolve-design.md §3.5): the engine's experiment ledger `<engine home>/evolve/engine/experiments.jsonl` (append only, fsafe) + `experiments/<id>/change.patch` — new (id exp-<YYYYMMDD>-<n>, hypothesis, kind instruction / switch / model / threshold, the patch's paths and sha256, evidence ids, base; earlier discard / inconclusive experiments on the same paths shown first, `prior`), record (runs, an `evalset compare --json` file's numbers and verdict, the verdict — another than the compare's needs a reason, `verdict_differs` —, approver, the account's directory name, cost, commit, follow-up), list / show merged; a value that looks like an email address is refused; 1.3.0 V10 `eval_touched` (the patch's EVAL_PATHS: the evaluation's modules, schemas/evalset-*, data/evalset/*) — adopt / adopt-cost refused |
| `methodstats` | L4 | 1.4.0 H1-6 | the method statistics of a repository's engine records (read only): `issue_rows(records, repo)` — per Issue the digest's last line (template, cost, steps' attempts / returns / on_fail), the step cost (`stagesim._step_runs`), the review effect (`measure._review_effect`: findings → the next developer's change), the current rules' drops (`stagesim.simulate_issue`), escapes (a rerun answer after the done gate, a PR review or a new comment → its target step) and the change's path prefix; `stats(rows, rule, today)` (pure) — template × step in the template's window (90 days, or its last 30 Issues): Issues, retry share, returns, on_fail, cost share, findings → change, rule drops, escapes; flags from `data/health/rule.json` `methods`: sample-short (< 8 Issues), drop-candidate (a review whose findings were never acted on, cost share ≥ 5% or effect < 10% — `p1-unsupported`, 12-09 H-12), add-candidate (escapes in ≥ 3 Issues, 2 under one prefix — a P1 override), retry-high (≥ 80%), repeated new-template candidates (≥ 3); `engine_level` — a flag in ≥ 2 repositories is the engine's (watch / the experiment ledger). 1.4.0 H1-7: `engine.py metrics methods [--records] [--repo …] [--since] [--until] [--md] [--json]` (commands/engine/health.md) reports it — every repository of the records read (the engine-level judgment needs them all), the flagged steps with how each may be applied, sample-short, template candidates |
| `healthscan` | L4 | 1.4.0 H1 | `engine.py health scan --repo O/N --git DIR [--ref] [--signals FILE] [--force]` · `show [--sha] [--top]` · `trend` (commands/engine/health.md): the default line's commit (`measure._resolve` — never the working folder) read with git (the empty-tree diff, `log --first-parent --diff-merges=first-parent --name-only` in the window before the commit, `ls-tree`, the manifests through `history.method_facts`), `health.snapshot` (1.4.1 lean ②: with `shortcuts` — the `shortcut: <limit>, <when to revisit>` comments of the code files, `no_trigger` the ones with no condition), checked against schemas/health-snapshot and kept in `<engine home>/health/<o>/<r>/<sha>.json` + `index.jsonl` (a commit already scanned is not measured again); retention: the newest 30 snapshot files and the newest of each month, every index line; `--signals`: an `evolve signals --json` report's review items per path (a local-model kind other than design / naming left out). Writes nothing but the engine home. 1.4.0 H1-4: `health candidates [--github | --state FILE] [--paths …] [--backpressure] [--records]` — `health.candidates` over the newest snapshot: refactor / safety-net candidates in score order (1.4.1 lean ②: and `shortcut` — a file whose `shortcut:` comments name no revisit condition, its hotspot score + `shortcut_bonus`) (a bonus when the next Issues touch the file or its folder), left out: no import table, an open health Issue's file, a file an open PR changes, a cooling folder (60 / 90 days); allowed now under `data/health/rule.json` `caps` (1 per cycle, 2 open `guild:health`, 4 in 30 days, 2 of the last 10 started, 4 open G1 + H1 proposals, a snapshot ≤ 7 days, no backpressure). The cap state from gh (read only, ≤ 10 calls) and the records, or a `--state` file; neither: nothing allowed (`no-state`). Creates nothing. 1.4.0 H1-9: `health propose --git DIR (--github | --state FILE) [--paths …] [--backpressure] [--records] [--dry-run]` — `features.health-propose` of `--git`'s default line (off: refused), the first `allowed` candidates as `health.issue_draft` (the `guild:health` mark, the evidence, the goal numbers; no model) handed to `issue_device()` — 1.4.0 merge 2: G1's proposal-Issue device (`evolveissues.make_drafts` through the `health` row of `data/evolve/issues.json`); `--dry-run` a report. 1.4.0 merge 2: `caps.shared_open_max` is the device table's `total_open_max` (health.load_rule reads it; rule.json has none), and `--github` counts the open issues of the table's other rows |
| `aftermath` | L4 | 1.3.0 V11 | `engine.py metrics aftermath --git DIR [--repo O/N] [--records DIR] [--since D] [--until D] [--window-days 60] [--github]` (design v130/v1-eval-evolve-design.md §5), read only: the default line's PR commits (measure.who_of; the engine PRs = the records' `pr-created` numbers, else who_of), each PR's commits (squash, or the merge and its second parent's side); reverted (`This reverts commit` of one of them, `Revert "<subject>"`, the digest's `reverted` lines), follow-up fixes (a fix / hotfix / bugfix commit — `--github`: a PR labelled bug — within the window whose removed / changed lines, `diff -w`, blame (`-w`) to the PR: SZZ simplified), churn (the PR's added lines not its own at the window's end); engine PRs against the PRs outside the engine; a PR the records name that is not on the line listed with the reason; reported only; 1.3.0 V12 the fitness rows post-merge-revert / post-merge-fix read its --json (`metrics fitness --aftermath FILE`, measure.current_of), target null |
| `evalgh` | L4 | 1.2.0 M10b | the fake GitHub of an evaluation run (`engine.py evalset run`): a `gh` stand-in the runner puts first on the engine's PATH (`<case>/bin/gh` → `python3 -I -B evalgh.py <state dir> …`; github.Gh resolves `gh` there), standard library only. Answers github.py's call shapes from one case's issue.md snapshot (parse_snapshot: title, body, labels, collaborator comments, referenced Issues) and the evaluation clone's local bare origin (contents, branch refs); keeps every write (comments, labels, Issues, pull requests — numbers from 1000001, links on github.invalid) in `<state dir>/github.json`; one `calls.jsonl` line per call, kind read / write / unsupported (an unanswered read: 404) / unsupported-write (kept, answered `{}`). Nothing reaches GitHub. 1.4.0 merge 2: `gh issue list` (label, state, json fields), `closed_at` of an Issue, a pull request's `files` |
| `evalrun` | L4 | 1.2.0 M10b | `engine.py evalset run [--cases DIR] [--case ID…] [--checkout O/N=PATH…] [--engine DIR] [--max-total-usd USD] [--yes] [--run-id ID [--resume]]`: each case end to end with an engine tree (default this one), one after another. Dry run unless both `--yes` and `--max-total-usd` (the expected cost = the original's × `replay.COST_FACTOR`, `DEFAULT_CASE_USD` without one; nothing written). Per case: (1) the user's checkout read only — a bare `<name>.git` in `<engine home>/tmp/evalset/<run-id>/<n>/` whose only branch is the default branch pinned at the base SHA (+ the tags it reaches), objects borrowed through git alternates, and the main checkout cloned from it (the engine's worktree, `gld/<N>` and push stay there); (2) the fake GitHub (`evalgh`) first on the engine's PATH, every GH_* / GITHUB_* variable dropped, an empty GH_CONFIG_DIR; (3) `engine.py dev --mode unattended --foreground` with the case's own engine home (canary records copied in, the heavy-run lock hard-linked), a needs_human stop answered from the case's human answers in order by (step, code) → `resume --answer`, else the case ends there; needs_leader resumed with no answer ≤ `MAX_LEADER_RESUMES`; (4) an evalset-result (measure.issue_facts outcome, base_sha..branch-head changed paths, every run step's last exit, the last done-gate, the writing roles' outputs, cost, turns, human answers given); (5) a quota wait / infra-stop → the engine stopped, `quota`, the rest `not-started: quota`, exit 4 + the `--resume` line; the cap → `not-started: max-total-usd` before a case, `infra-failed` when passed during one. `<engine home>/evalset/runs/<run-id>/` keeps run.json, results/, and per case the fake GitHub's state and calls, engine.out and the engine home; the clone is removed; 1.2.0 RR1: run.json is written at the start, before (`running` + the engine's process group) and after each case, under replay's run.lock — a killed runner's `--resume` refuses while the case's engine still runs, else runs that case again (the dead attempt's spend kept), takes a case's row.json when it ended, rebuilds a run with no run.json from cases/<n>-<id>/row.json and removes the leftover temp clone; SIGTERM / SIGINT / SIGHUP stop it cleanly (`replay.interruptible`: the engine stopped, the case `interrupted` with its spend, exit 128 + the signal); 1.2.0 DC4: after the clone, `prepare_files` copies the repository's worktree_prepare files (the settings at the base) from the user's checkout into the clone, read only, with `repoconfig.prepare_copy` (only where git ignores the path in the clone) — a glob that finds no file is a warning (printed, row `notes`, row `prepare`: from, copied, missing); a case with no known checkout (no `--checkout`, the original's state.json names none that is there) is `not-started: no checkout` with the reason printed, resumable with `--checkout`; 1.3.0 V4 `evalset hidden verify [--cases DIR] [--case ID…] [--checkout O/N=PATH…] [--runs 3] [--write]`: F2P of each case's hidden tests (`verify_case`) — a clone pinned at the base (read only over the checkout), a detached worktree with the prepare files, the hidden files over the base and the behavior command once (it must fail), the merged commit and the command `--runs` times (every one must pass; mixed = flaky), the api files beside it (reported); through the run boundary (evalhidden.SrtRun); a table, exit 1 when one is not verified, `--write` = `hidden.verified` in the case file; 1.3.0 V5 a case with `hidden`: after the engine ended (`Runner._hidden`) a detached worktree of the clone at the branch head with the prepare files, the hidden files written over it (`overlaid_branch_file`), the behavior and api commands through the run boundary (logs `<case>/hidden/`) → the result's `hidden` (status, solved, verified = the case's F2P record, each run); a failure there is `not-run` with the reason, never the case's infra failure; a case without `hidden` gives the result byte for byte as before; 1.3.0 V6 every ran case's `merge_ready` (`merge_ready_of`: data/evalset/score.json checks from the run steps, else run once after the run in the after-run worktree, setup first; review verdicts and the done-gate answer from the records) and `fit` (`fit_of`: complexity numbers of base..head and the merged PR's, new files, base tests removed, paths outside the PR, comment facts); 1.3.0 V7 `--config-patch FILE`: a JSON object merged (JSON merge patch) into each base's settings as ONE commit in the bare origin (`commit_config_patch`: fixed author and date, objects in the origin only, the patched settings checked) — the run's base; run.json / row / result `config_patch` (sha256, commit), a resume with another file refused; 1.3.0 V8 `--repeat K` (every case K times, repeat by repeat; results/<id>.r<k>.json), run.json `repeat` / `engine_commit` (a clean git tree's HEAD) / `control_key`, the dry run names finished runs with the same key; 1.3.0 V10 the cases folder locked around each engine (`lock_cases`), `cases_canary` at the start (locked and read as the sessions' user: readable → the run refused); 1.4.1 lean ④ `--variant persona-lean | persona-lean-off` (data/evalset/persona-lean.json: 1.4.1 lean ①'s persona lines put into / taken out of each base's developer / tech-lead role file, one commit over the base in the clone — with `--config-patch` / `--override` the same commit; run.json `variant`, result `variant` {name, commit}, the control key holds the name; a persona without the lines once refuses its case) |
| `sprintfacts` | L4 | 1.2.0 M9 | `engine.py sprint facts --repo O/N --tracker T [--json]` (inventory N7, read only — no GitHub write: a call that is not a read is refused before it is made; no records file, no engine home created): the members (the tracker's member table, else this machine's sprint.json), each one's Issue state and labels, the PRs of `gld/<N>` with their times (`sprinttracker.member_pr_times`), the cause of a `guild:needs-human` wait (daily.md step 3's cause line, else the engine stop comment's reason · step · leader reason), an epic's children (`github.child_issues`), the dependency verdict (`sprintdag.member_state` on what was read, blocked → `upstream` below), the planned (`sprintdag.order`) and the actual (merged_at) merge order, and the times — cycle (first member-start of the sprint log, else state.json created_at → first merge), review wait (PR created → merged / now when open), blocked (member-blocked → the next member-start, an open one to the cause's merge or now). At most `CALLS_MAX` gh calls and `TIME_S` seconds (M5's `GhBudget`); a part not read is null / 없음 and named, never a stop. The daily marker comment (M9b) is not here |
| `policy` (package `gxengine/policy/`) | L1 (target: policy) | 1.2.0 S5 | the shared rules (target-design §4). `policy.paths`: `classify(path, settings, issue)` answers, field by field, today's separate path judgments — the commit gate's TEST_PATH_RE, the name rule NAME_TEST_RE (runner's TEST_FILE_RE until 1.2.0 B1 moved it here), every path rule kind (RepoConfig.matches), the verification category, control file, this Issue's specs folder — plus the compositions runner (1.1.6 flaky "test file") and testchange (`moved`) make of them; `plain(path)` = testchange's allowance path check; `PathClass.rule_doc` (1.2.0 D1, for disclosure only) = a control file other than procedure.yaml or a `REPO_FACTS_RULE_DOCS` path. No new rule. Since 1.2.0 B1 the one definition: runner's flaky rule and testchange ask it (their copies are gone, the S5 shadow and its `policy-mismatch` log line with them); the commit gate keeps its own text (installed without an engine), held equal by a test. `policy.disclosure` (1.2.0 D1): `sensitive(changes, ctx)` — the items a role must disclose (direction §2: test deleted / modified / fewer assertions / skip, golden / CI / config change, another step's output, rule documents, exception comments, risk / irreversible paths, a bug fix without reproduction, the soft cost cap) from `parse(name_status, patch)`; `cross_check(declared, items)` (1.2.0 D2: `declared` = the developer's `exceptions`, kinds `DECLARABLE` = the computed ones + `design-deviation` + `other`, the last two never `not_found`; DC1, jli #279: `cross_check(declared, items, changed)` → also `not_computed` — a declared path the change has but no rule of the kind covers, and an `ISSUE_KINDS` kind (fix-without-repro, soft-cost-cap) declared with no item; those kinds are never paired by paths; `not_found` = a declared path the change does not have, `changed_paths(changes)`; DC1b, word_app #2184: each `not_computed` entry has a `reason` — `not-found-by-engine` where the engine computes the kind (`ENGINE_SCOPE`: a test file, the lines of a test / code / loosening file it read, the Issue's reproduction / cost when known — `engine_judged(kind, path, ctx, unknown)`) and found no such change, `no-rule` otherwise (`RULE_KINDS`, or outside the scope); `not_computed_reason` / `not_computed_counts` read a DC1 entry without one as `no-rule` — the PR's two lines, the disclosure-check clause and the done-gate text use them); DC2 (EV2 poc-service #274): `report` gives each `not_computed` entry a `basis` — `not_computed_basis(kind, path, judged, ctx, unknown, facts)` = {rule (`BASIS_RULES[reason]`), the numbers it compared}: `net-assertions` removed / added / moved of the base test file (the same pass and pool as the assertion-decrease rule — `_scan`, which `sensitive` wraps), `new-file`, `not-deleted`, `no-skip-line`, `under-soft-cap` spent / soft …, or why it did not compare (`no-path-rule`, `not-test-file`, `lines-unread`, `settings-unknown` …); the PR, the done-gate leader and a replay summary read it; `report` / `failed` = the disclosure.report record; 1.2.0 D4: `summary(report)` (counts, kinds, items undeclared first, the declarations — what the PR and the done-gate read), `covered(summary)` (its paths), `HIGH_KINDS`; 1.2.0 A2: `SWITCH_KINDS` (③ rule switch → its computed kinds), `undeclared_of(report, kinds)`, `return_errors(items)`, `RETURNS_MAX` = 1 — the parts of R; 1.2.0 D5: `report(complexity=)` keeps the caller's `complexity.row` (it imports no complexity — same layer), `summary` passes it on, `is_test(path, ctx)` = the items' test judgment for the measurement. 1.2.0 B2: `config-loosening` (`Context.loosening` — allow-config-change in effect; else never computed) — a CI / runner / comparison-config file whose lines loosen a check (`loosening(added, removed)`: a net loss of command lines, an added skip / exclude / ignore / continue-on-error / allow_failure / `if: false` / swallowed failure, a minimum lowered or a tolerance raised — rules in `data/policy/loosening.json`) replaces that file's category kind; `SWITCH_DECLARABLE` — a result schema offers it only with its switch (results.result_schema `exceptions` = the switches in effect). Path judgments are policy.paths', line rules copies of the commit gate's. `policy.reviewdiff` (1.2.0 D6s): `given(inputs, issue)` (D6s2) — the paths under docs/specs/<issue>/ among a step's inputs (procedure step inputs or brief.inputs; no `in:` file, resolved in/ path, path group or folder); `leave_out(text, issue, paths)` — the review diff without the file sections of those paths under docs/specs/<issue>/ (every other file of the folder — execute evidence, mutations, qa report, a diagnosis the step is not given, the procedure — stays; a header in git's default form, plain or C-quoted, on both sides; any other header stays in), one block in front listing them (+/- lines, binary, new / deleted, at most `LISTED_MAX`), the same string when there is none; `left_out` the rows. Pure text. `policy.allowance` (1.2.0 P-a): `grants(state)` (the Issue's allowances; views `allowed`, `leader_grants`, `allowances`, `held` = testchange's four), `may_grant(seat, situation, request, facts)` (testchange.apply's answer and refusal text, the driver's stage refusal; `offered_bases` = leader._test_change_bases), `ruling(change, judge, ctx)` → `Ruling(verdict, rule, level, reason, needs)` for the judges gate.delete / gate.assertions / gate.assertion-drop / gate.skip-focus (commit gate B1 / B2 / B3), frozen, scope.net / scope.production / scope.repro (1.2.0 A3: and scope.existed — a safety net's file on the base); `removal_checks()` = driver.REMOVAL_CHECKS; 1.2.0 A3: `switched(judge, change, ctx)` — the table's `switched` (a ③ rule switch in effect, `ctx.switches`, turns a listed refusal into `Ruling("disclose", …, needs=<disclosure kind>)`: allow-test-change — gate.delete / gate.assertion-drop / gate.skip-focus `skip-added` in an engine session, frozen and scope.existed for category-test paths; never focus-added, scope.net, scope.production, a type change; 1.2.0 B2: allow-config-change — frozen for a path every verification rule of which is golden / ci / runner / comparison-config, as golden-change / ci-change / config-change, never a `fenced(path, secrets)` one: a control file, the gate wiring, a secret path). Values in `data/policy/allowance.json`; same answers as today (`tests/test_policy_allowance.py` equivalence matrices). 1.2.0 A1 callers: testchange's four views, driver `REMOVAL_CHECKS` / `_test_removal_allowances`, leader `_test_moves` `allowed`; testchange.apply, `_test_change_bases` and the runner checks still decide themselves; the commit gate keeps its own B1-B3 (its installed copy has no engine beside it — `GateStandsAlone`). 1.2.0 A4: `allowance.explain(rule, ctx)` / `expand(text, ctx)` — the instruction sentences about the allowance come from the table's `explain` section; a task, frame or role file holds `{{allowance:<rule>}}` where the hand-written sentence stood and instructions fills it (`_read_text`), byte for byte the text of before (`tests/fixtures/explain/before`, test_policy_explain). `policy.ownership` (1.2.0 P-c; C1 callers): `owner(path, ctx)` / `claimants(step, path, ctx)` / `may_write(step, path, ctx)` / `file_owned(ctx)` from `data/policy/ownership.json` — the engine's ownership lookups ask it: results `owner_step` / `owned_files` / `_ownership` (candidates; the trees, blobs and human ranges stay in results) / `judge_writes_outside`, testchange's owned refusal, driver `_disclosure_owners` / `_judge_owned` (statemachine.reverify and reviewreuse get it as a function — core imports no policy); `Procedure.owner_of` / `file_owned_steps` are gone; C1 `foreign_output(step, path, owner_step, ctx)` and `may_write` with `ctx.switches` ∋ allow-foreign-file rule a work step's foreign output `disclose` (level 2, needs other-role-file); `FOREIGN_FILE`. `policy.judgment` (1.2.0 P-d, D1) — data/policy/judgment.json: `answers` / `narrowed` / `level` / `kind_level` / `grade` give today's judgment levels and answers; D1: leader.allowed_answers asks it for both seats' rows and every judged narrowing (the risk-high lift, close-risk, the analysis rules — `_narrow_conditions*` give the `holds` that are no judgment), driver._leader_turn for not-reproduced and D9 (`to_human`), driver._detect_* for the irreversible grade (`_grade`); lifecycle / statemachine / repoconfig keep their copies (core and infra import no policy), pinned equal (tests/test_policy_judgment, test_judgment_callers); D1 `switches` ∋ `risk-to-leader` (from stage 3) reads the table's `switched.risk-to-leader` values. 1.2.0 B2: every switch in effect with an `on` row applies, in the rule's row order; a `section` rule (off "") is a whole section the builders add — `work.config-change` after the developer's exceptions section, `leader.config-change-done-gate` after the done gate's disclosure section (allow-config-change; `instructions.CONFIG_CHANGE_SECTION` / `CONFIG_CHANGE_REVIEW_SECTION`), and leader.grant / -done-gate / transform-blocked / work.allowed-files-transform get its on-rows. 1.3.0 C1 `policy.comments`: the sentences of `features.code-comments` (`data/policy/code-comments.json` `texts` work / review-design / done-gate) — `expand(text, switches)` fills `{{code-comments:<key>}}` (`instructions._read_text`, after `policy.stages.expand`) with the `on` text when `code-comments` is among the switches, else the empty `off` text; `text(key, on)`. Imports base modules only; nothing below it imports it (`test_contracts.PolicyLayer`) 1.3.0 K1 `policy.knowledge`: features.knowledge's table data/policy/knowledge.json — the {{knowledge:frame}} / {{knowledge:call}} sentences (`expand`: on when the session got in/knowledge.md), the brief row of each writing role (`role_brief`: query, paths, budget, kinds, trust) and of the leader's calls (`leader_brief`: plan gate, stopped situations) |
| `replay_variants` | L3 | 1.2.0 M2 | the named replay variants `transform(brief, in_dir)`: `none` (control), `model:<m>`, `effort:<e>`; 1.3.0 E1 `evidence-facts` — a recorded plan-gate session of stage 3+ with `plan_gate.evidence` (`EVIDENCE_FILE`, `replay.evidence_of` at the record's base) and `instructions.evidence_section`, an evidence author with the fact `where evidence runs` (no variant for e2e-evidence: it changes engine runs); 1.4.0 H1-12 `health` — a recorded plan-gate / done-gate leader session of stage 3+ as the engine calls it with features.health-facts on: `plan_gate.health` / `done_gate.health` from `HEALTH_FILE` (`replay.health_of`: the record's base — and a done gate's start head — measured again in the checkout with `healthscan.measure_commit`, no review signal, the trend from this engine home's snapshots no later than the base: nothing after the session) and `instructions.health_section` before "## Your answer" (on the rebuilt instruction); recorded with it already, no facts for that gate, another session: not applicable — the design author's `in/health.md` is evalset's (`--config-patch`); 1.2.0 D4 `disclosure-on` — a done-gate leader session of stage 3+ as the engine calls it with features.disclosure on (`done_gate.disclosure` from the summary `replay.disclosure_summary` writes beside in/, `verification_paths_changed` without its paths, `instructions.disclosure_review_section` before "## This call"; 1.2.0 D5: the same variant, the summary now with its complexity row and the section with its paragraph — the switch turns both on; DC1b: the summary compares the recorded `done_gate.disclosure.declared` — `replay.recorded_declared`, nothing for a session recorded with the switch off — so its not_found / not_computed and their `reason` are today's cross_check, as the engine's); 1.2.0 D6s `slim-review-diff` — a recorded review role session with in/review.diff as the engine gives it with features.slim-review-diff on (`policy.reviewdiff.leave_out` of the recorded text with `given(brief.inputs)` — D6s2; not applicable: no review.diff, checks `instructions.slim_review_diff` refuses, none of the session's document inputs in the diff); 1.2.0 A3 `allow-test-change` — `disclosure-on` plus `instructions.test_change_review_section` after the disclosure section (1.2.0 A4: and, as in `allow-test-change-plan`, every allowance sentence turned into its switch-on text — `explain_on`), for a done-gate session whose summary holds an item of allow-test-change's kinds (else not applicable); `allow-test-change-plan` — a stage-4 plan-gate session of a tests-only analysis whose `templates_note` has the 1.1.5 "plan it only with allow_test_changes" line: that line becomes `instructions.TEST_CHANGE_TEMPLATE_NOTE` (stage 3: the template was taken out — not applicable) and its allowance sentences their switch-on text; 1.2.0 A4 `allow-test-change-text` — a leader session of stage 3+ that is no done gate and no tests-only plan gate, or a judge / review role session of stage 3+: its allowance sentences turned into their switch-on text (`explain_on`; none in it, a developer, stage 1-2: not applicable); 1.2.0 L8 `open-findings` — a done-gate leader session of stage 3+ recorded before L8, as L8 calls it: `done_gate.open_findings` + `changed_paths` and `in/open-findings.md` from `replay.open_findings_of` (the Issue's review attempts up to the session's step table), the engine-folder list (1.2.0 RV1: on the rebuilt instruction, whose done-gate task has L8's parts already), and `findings` in the answer schema (`with_findings`; no open finding: not applicable); 1.2.0 C1 `allow-foreign-file` — a done-gate leader session of stage 3+ as the engine calls it with allow-foreign-file on: `disclosure-on`, the done-gate paragraph on another step's file (`leader.other-role-file`, after "the diff and the facts win.") and the ③-c sentences in their switch-on text (`explain_on`; a session recorded with disclosure on keeps its own input and section); every such session (the replay's summary has no owners, so no recorded branch shows an other-role-file item: it measures the text); 1.2.0 D1 `risk-to-leader` — a plan-gate or needs_leader leader session of stage 3+ as the engine calls it with risk-to-leader on: the ③-d sentences in their switch-on text and, at a plan gate, the answers split-proposed / prerequisite-open / bug-without-repro-red removed given back (`allowed`, the instruction's answer list and "Removed by the engine" lines; replay.variant_schema computes the schema of the changed input — `NEEDS_SCHEMA`); a session the switch leaves as it was (blocked, soft-budget …) is not applicable; 1.2.0 B2 `allow-config-change` — a done-gate leader session of stage 3+ whose summary (computed with Context.loosening: `LOOSENING_SUMMARY`, replay.disclosure_summary `loosening`) holds a golden-change / ci-change / config-change / config-loosening item: disclosure-on's input, the table's config done-gate section after the disclosure section and the allowance sentences as allow-config-change reads them; any other session is skipped (`skip: variant: …`). L3 by its imports (instructions, policy.disclosure, policy.reviewdiff); only replay imports it; 1.2.0 W0 `role-text-v2` — a judge / review / writer role session of stage 3+: the part before "## This attempt" as `instructions.instruction_head` writes it with the switch (1.2.0 RV1: on the instruction the replay wrote again — `REBUILT`), review-design's switched checks in `checks` and the required-checks section; `NEEDS_ROLE_FILE` — replay gives a plugin role its v2 body and keeps the switched `checks` for compare (`_with_checks`); 1.2.0 R7: `role-text-v2` fills a design session's `{{design-sections}}` from `analysis.json` beside in/ (`replay.analysis_of` at start_head, `NEEDS_ANALYSIS`); 1.2.0 R5 `work-notes` — a judge / review / writer role session of stage 3+ as the engine calls it with features.work-notes on: the rebuilt instruction (`REBUILT`) with `instructions.notes_section` last, and `NEEDS_NOTES` — replay gives the result schema the optional `notes` property (`with_notes`; a recorded schema that has it: not applicable); 1.2.0 L6 `stage-select-plan` — a plan-gate session of stage 3+: `plan_gate.stage_select` from the recorded analysis and templates (`stage_select_offer`), the task's drop sentence, the answer schema's `plan.drop` (`NEEDS_DROP`, `with_drop`); on the rebuilt instruction; 1.2.0 L2 `leader-limits` — a counted needs_leader session of stage 3+: the `## Limits` section from the recorded `counters` before "## Your answer" (not an on-fail-exceeded whose rerun was used, nor a step-add-limit: those are limit-reached calls with the switch; on the rebuilt instruction — `REBUILT`); 1.2.0 L9 `delta-review` — a recorded review role session of stage 3+ that ran again after a pass: replay.delta_of's files (`DELTA_FILE` beside in/) into in/ after the recorded in_files and the brief's `delta`, the instruction written again from that brief (`REWRITTEN`) — the engine's bytes; `rebuilt` its control; `DELTA_REVIEW` / `DELTA_FILES` copies of reviewreuse's (same layer); 1.2.0 L5 `stage-select` — a role session of stage 3+ with stage-select and role-text-v2 on: role-text-v2's transform with both text switches (the v2 analyze task's sentence on the claims, `changes` docs-only / config-only and `surfaces`), a plugin role's v2 body read with both (`SWITCHES`, `NEEDS_ROLE_FILE`); its control a role-text-v2 run of the same sample; 1.2.0 R8b `methods` — the session of the step that writes analysis.md, stage 3+: in:methods.md from the repository's facts at the record's base (`METHOD_FACTS_FILE`, `replay.method_facts_of`) in in/, in `in_files` and as the last line of the engine-made input list; on the rebuilt instruction; 1.4.0 P10 `override` — a role session with the file of `replay run --override FILE` instead of its own contract overrides (its step's task appends, inputs and checks, `REWRITTEN`; a leader, or a session the file does not touch that had none: not applicable); 1.2.0 R4b `code-mode` — a judge / review / writer session of stage 3+ whose role's plugin profile names `code-query`: session `tools` with Bash, `session.code_mode` (the code-mode judge template and its canary) and `instructions.code_query_section` after the outputs (`CODE_QUERY_PLACE`); on the rebuilt instruction; 1.2.0 L5 (A wiring 4) `stage-select-plan` with `replay run --from-run RUN` (`CHAINABLE`, `CHAIN_FROM` a `stage-select` run, `CHAIN_FILE` beside in/): the claims of the analysis that run's analyze session of the Issue wrote go into `plan_gate.analysis` before the offer; without it the recorded analysis stays. 1.3.0 C1 `code-comments` — a recorded review-design session with role-text-v2's head read with code-comments (its checks, the check text) and the brief fact `code comments`; a done-gate session with disclosure-on (or its recorded disclosure input with today's comments row) and the comments paragraph; replay.Runner computes the summary with the comments row (`COMMENTS_SUMMARY`, `replay.disclosure_summary(comments=True)`, a role session too); 1.3.0 K1-10 `knowledge` — a recorded writing role session (analyze, design, test-cases) or plan-gate / stopped leader session as the engine calls it with features.knowledge: in/knowledge.md from the search result replay.Runner writes beside in/ (replay.knowledge_of → knowingest.replay_result: the store as of the session's `created_at`, never a later Issue or its own), `knowledge.md` among in_files, the frame's sentence on; a review, the done gate or a role without a row: not applicable |
| `overrides` | L3 (target: apps) | 1.4.0 P1 | repository contract overrides — `.claude/guild/contracts/overrides.json` (schemas/contract-override) and its texts, read at the base commit: `parse` (schema, one entry per id and per target × op, the texts there), `allowed` against the allow-list `data/overrides/catalog.json` (task append, step checks / reads add, stage-select always add, limit set, method add — an unknown target is `unknown-target`, skipped; a removal, replacement or raise is invalid), `direction` (a limit only lower, above its floor), `text_problems` (`{{`, `defaults.WEAKENING_PATTERNS`, a heading that imitates the engine's), `freshness` (current / stale / redundant against `plugin_sha(target)` — the plugin's own contract of the target), `evaluate` (one row per entry; any invalid → the engine refuses) |
| `complexity` | L1 (target: policy) | 1.2.0 M6 | approximate, language-agnostic numbers of one diff (pure, no engine import): files (new · binary · generated excluded), production / test (`is_test` from the caller) / text lines, new functions and class-like types (keyword tables for Dart · TS/JS · Python), new-function length, nesting by indent, repeated 4-line blocks inside the change; read by `measure` (`metrics complexity`). 1.2.0 D5: `judge` / `row` — the production numbers of a branch against `data/measure/complexity-rule.json` (the repository's baseline lines — the 90th percentile of its PRs outside the engine and unknown ones, M6 — or the absolute lines): the metrics that reach their line (`over`), `large` at `min_over` (2) of deep lines per 100, max nesting, longest new function, duplicated lines; its only file is that rule. 1.2.0 D5 extension: `reach(diff, is_test, hits)` / `row(…, hits=)` — the functions and classes the branch adds to its production code (Dart · TS/JS · Python; annotated, dunder, one-letter and constructor names skipped; other languages counted as `unknown`, never disclosed) looked up by word in the branch's tree (`codequery.word_hits`, one `git grep -w -F` at the revision, secrets left out): `single` = one production reference, `test_only` = none in production and some in tests — the row's `reach`; no caller passes `hits` yet. prbody shows it (features.disclosure on, the summary's row with a `reach`): a 「신고·대조」 line with the counts, `test-only-code` a candidate of rank 2, `single-use` a line of rank 4. 1.4.0 H1-1: `per_file(diff, is_test)` — the same numbers split by file (a duplicated line counted in its own file, the rows of a part add up to `measure`'s part; schemas/health-snapshot reads them through `health`) |
| `comments` | L1 (target: policy) | 1.3.0 C1 | the comments one diff adds and removes, counted (pure, imports complexity's patch parser and `kind_of` only): TS/JS (`//`, `/* */`, `/** */` — strings, template strings and regex literals skipped), Dart (`//`, `///`, `/* */`, raw and triple-quoted strings), Python (`#`, docstrings), Astro (line-start comments only); other code files `unread_files`; production / test (`is_test` from the caller) — code / doc / implementation / trailing / legal lines, `ratio` (recorded, never a threshold), removed doc and implementation comment lines, `tracking.strong` (this repository's Issue / PR URL, `#N`, ticket keys, the engine's working documents, TC / AC ids — 0 expected), `tracking.weak` (dates, change-history words), `commented_out` (0 expected), suppressions without a reason, unlinked TODOs, and `shown` (path:line of each, at most 10). Patterns: `data/measure/comment-rule.json`. `row` never raises. `driver._disclosure_report` records its row in the disclosure record (`features.disclosure` on); with `features.code-comments` in effect the branch's summary carries it (`policy.disclosure.summary(comments=True)`) — review-design's brief fact `code comments` (`fact_text`: the numbers and the path:line of tracking metadata, commented-out code and suppressions without a reason) and the done-gate leader's `done_gate.disclosure.comments` with the paragraph `instructions.disclosure_review_section(comments=True)`, and the PR's 「신고·대조」 line (`prbody._comments_line`) with a `comment-trace` 「리뷰어가 볼 것」 candidate of rank 2 when tracking metadata or commented-out code was counted |
| `humanevidence` | L4 (target: apps) | 1.3.0 E2 | the human evidence of a reproduction a person runs outside the sandbox (features.human-evidence): the request (`new_request`, he-<issue>-<step>-<attempt> + a 16-byte nonce), the MAC key (`<engine home>/records/.keys/human-evidence.key`, 0600 — inside the records every role boundary read-denies), the envelope (schemas/human-evidence, `seal`/`mac_of` over `canonical`), the tree (`overlay_tree` from git objects = runner._overlay_apply's write-tree), the run plan the helper follows and verify replays (`next_run`: twice while red, the base twice while red when files exist there; green once), `verify` (V1-V8: the file in the Issue's records read by fsafe, 8 MiB per log, MAC, request / nonce / repo / Issue / step, commits and an unmoved HEAD, tree, command and setup byte for byte, log sha256 and times, the runs) and `judge` (V9: runner.judge_targeted's table; an environment that did not start keeps the stop). Imports runner (its table), so L4 |
| `evidencehelper` | L4 (target: apps) | 1.3.0 E2 | `engine.py evidence run` — the helper a PERSON runs in a terminal for a human-evidence stop: refuses without a TTY (`is_tty`; Claude's Bash is none), shows the request (the run files in full, a green request's `diff --stat`, the command, "written by a role, runs OUTSIDE the sandbox") and runs only after the person types the request id; under the heavy lock (H22) a temporary worktree in `<engine home>/tmp/he-…` (never the person's checkout: red = the base + `runner._overlay_apply`, checked against `humanevidence.overlay_tree`; green = the Issue HEAD), `setup` then the command through `runner.run_plain` (no sandbox — only this module may call it, test_architecture_baseline.PlainRun), the runs `humanevidence.next_run` gives, the credential names of `defaults.ENV_SCRUB_PATTERNS` + `CLAUDE_*` / `GLD_ENGINE_HOME` removed; the logs and the sealed envelope in `<records>/…/<N>/human-evidence/<request>/`, OS and architecture only, the trees removed. Never judges |
| `retention` | L4 | readiness R1 | records cleanup: a sprint's merged / closed members (retro), Issue records untouched for 90 days (status); 1.3.0 K1: an Issue's records are collected into the knowledge store right before they go — a failed collection keeps them (`knowledge-ingest-failed`); the store itself is never removed |
| `channel` | L4 | readiness T1 R4-14 → single name (11-28) | the edition values (role files, knowledge), the commit gate plan of init / migrate, the one-line notice when `.claude/guild-channel` still names the retired development channel (nothing is refused) |
| `initharness` | L4 | readiness T2 | init's harness part the engine decides: role files to write (`writes_role_files`), the 0.98.x install migration (harness.json with the sprint history, backup, commit gate) |
| `harnesswrite` | L3 | 1.4.2 hwrite | `engine.py harness version|install|stage|put` (commands/engine/harness.md): what `/gld init` and `/gld update` write under `.claude/` and the git hook, which Claude Code protects (a headless run is refused a Write there) — `install` the plugin's files (gate script — held on a local extension, skeleton, `.claude/guild/.gitignore`, the settings.json union, the pre-commit shim via `channel.plan_hook`, harness.json's missing keys, the persona region + central frontmatter checked with `persona_migrate.py --mode check` — run as a script — before and on the written text), `put` the model's texts from a stage outside the repository against a closed list (one refusal → nothing written), `version` harness.json's version only when install has nothing left. Dry run unless `--apply`; every check before the first write, a failed write puts back the earlier ones |
| `triage` | L4 | 1.2.0 TR2–TR4 | the triage meeting of the engine's waiting follow-ups: the queue (marker only), duplicate clues (search, same file and kind, shared title words), sprint / capacity facts, the allowed decisions (narrowing); the opinion seats and the leader decision (judge sessions in an empty room, answer checks, meeting cap); applying the decisions (decision comment with a marker, labels, close, duplicate, the origin PR line — a human wins), meeting.json, triage.lock, `engine.py triage` |
| `feed` | L4 | 1.3.0 D1 | the read-only feed of the records (`engine.py feed …`, feed v1 — data/feed/v1-fields.json, schemas/feed-v1-*): tolerant reads of files an engine is writing (a log line without its newline dropped, the stream's last 64 KB), every path masked (`$GLD`, `$RECORDS`, `~`), texts redacted (incidents.redact_text) and capped, null under --no-text; never writes, never creates the engine home |
| `dashboard` | L4 | 1.3.0 D1 | static HTML pages of the feed in `<engine home>/dashboard` (`engine.py dashboard build|watch|path`): `render` is pure (feed documents → pages; escaped, a CSP meta, no script, links only `<a href>`), `Builder` writes only the pages whose text changed (fsafe, 0600 / 0700); `watch` stats the records every interval, one watcher per folder (`lock`), idle exit, `--detach`; `feed_watch` (JSON lines); `after_start` — features.dashboard. 1.3.0 L5: the head line, the local model's 「경위」, the card's title, the 「실패: kind」 badge, the 「로컬 모델」 line; the watcher stats the local model's cache (`llm_fingerprint`) and draws again the Issues whose answers were written (`llm_touched`); L6: `ensure_llm_worker` — with the machine's local model on and a repository's features.local-llm on, a watcher starts `engine.py llm worker` detached when none runs (never calls the model) |
| `flowqueue` | L3 (target: apps) | 1.4.0 F1-3 | the flow's queue, pure (v140/f1-flow-mode-design.md §1): `build(facts)` → the Ready queue in order (FlowRank: this flow's own interrupted item, an answered stop, triage P1–P3, then by number; action dev / continue / answer) and the skipped Issues with their FlowSkip reason (excluded-kind, in-sprint, taken, needs-human, attended-run, engine-busy, dep-unmerged, unsupported-epic, retry-after + until); 1.4.3 `passing` — the skips that pass on their own (codes.FLOW_SKIP_PASSES: engine-busy, retry-after; every other reason takes a person's act or another run's); `entry_labels` (guild:ready, guild:next-sprint with features.triage), `depends` (epicgraph.depends_of). No GitHub, file or clock |
| `flow` | L4 | 1.4.0 F1 | `engine.py flow` (commands/engine/flow.md). F1-3: the queue's facts (`gather`: the labelled Issues, the open sprint trackers' members, the open pull requests — closing references and the engine heads gld/<N>, gld/evolve-<n> —, the engine branches, the default branch's switches, each dependency; GitHub reads bounded by FLOW_GH_READS through `Reads`, a dependency not read counts as not merged; local: state.json, Issue lock, epic.json, the triage meetings' last next-sprint priority, the live Issue locks) and `flow queue` (read only, no switch). F1-4 (features.flow): the supervisor `_Run(memberrun.Supervisor)` — §2.1's item boundary (signal, R8, window, quota ≤ 4 h wait else halted, the base checked again when the default branch's sha moves and red waits, open engine PRs ≥ max waits, stops waiting for a person ≥ max waits, spent + FLOW_ITEM_MAX_USD > max halts, max-issues, empty → idle → drained — 1.4.3: empty with a `flowqueue.passing` skip idles without draining (hold kind `skip`, shown and counted as idle, its own clock; a day → halted:idle-wait); a wait over FLOW_WAIT_MAX_S halts), the item (`dev --foreground --mode unattended`, MemberRunner's continue / quota rerun with the sprint seat, an epic judged from epic.json), §2.2's failure streak; flow.json (schemas/flow-state, its caps inherited flag > earlier run > defaults), flow/log.jsonl (schemas/flow-log-line), the flow tracker's run marker (FlowTracker, codes and numbers); `flow run` (detaches), `flow status`, `flow stop`; the repository's supervisor lock (a sprint's: never both). F1-5: the inbox (`write_answer` / `read_answer` / `answered`, flow/inbox/<N>.json, the answer's rank `answered`, spent after its run), `flow answer` (the flow's stopped item only, resume's checks first), cli `_flow_handover` (`resume --answer` of a live flow's stopped item → the inbox), `in_progress` (cli `taken` lists it as `flow` with features.flow on). F1-6: `checkpoint` — the `every`-th done / closed item closes segment k (flow/segments/<k>.json: its items, waits by reason since the segment began in this run, the most open engine PRs, cost, the open evolve signals), one tracker comment (`checkpoint_text`, FLOW_CHECKPOINT_MARKER, numbers and codes, the repository's incident signatures) and `evolve_due` (unit `evolve_open`: `engine.py evolve signals --json -` as a child process ≥ FLOW_EVOLVE_SIGNALS, no gld/evolve-<n> PR open). F1-7: `flow report --json [--segment K]` (`report_object`: the items as sprint report's members — stop, stop_cause, cost split, leader calls, record paths —, counts, cost, stop causes, segments) and `flow facts [--json] [--segment K]` (`facts_object`: cycle, review wait — sprintfacts._review —, human wait from the flow log, waits by reason; GitHub reads capped at sprintfacts.CALLS_MAX). F1-8: the feed's `flows` (feed.Snapshot._flows reads flow.json, not this module). F1-9: the dashboard's `flow.html` (dashboard.flow, the board's 흐름 rows; feed.flow_extra — recent items and checkpoints) |
| `llmwork` | L4 | 1.3.0 L3 | `engine.py llm status|setup|run|eval|eval-set` — the local model's work, never on an engine run's path (no driver / sprint import, test_contracts): the machine settings `<home>/llm.json` (`setup` asks `/api/tags` — no generation — and writes it 0600; no file = off; `GLD_LLM=off`), the work (`find_jobs` — the feed's inputs, `feed.llm_reader` / `story_source` / `failure_sources`, of the repositories whose `features.local-llm` is on: issue-story of the Issues finished or stopped in 14 days, run-failure-kind of their red runs the rules leave `unknown`), one batch under the heavy-run rules (`run_batch`: worker.lock, mode `idle` waits for running engines and sprints, another model loaded → skipped, the heavy-run lock LOCK_NB at most `batch_max_s` / `batch_max_calls`, the last call `keep_alive: 0` or an unload; a failed key once more after 24 hours), the cache `<home>/llm/cache/…` (0600; stale entries pruned after 30 days) and `<home>/llm/calls.jsonl` (numbers and codes, no text); the evaluation set (`build_set` freezes inputs, `evaluate` / `score`: check pass, accuracy — on the model's share too —, the rules' accuracy, evidence lines kept, flips, p95). 1.3.0 L6: `llm worker` — one per engine home (`<home>/llm/worker.pid`, flock for its life; exit 3 for a second), a turn every `--interval` (120 s), ends with the machine off or after `--idle-exit` minutes without a call; `ensure_worker` (`--detach`, nothing when one lives; the start arguments are llmtasks.worker_start, shared with dashboard watch). Writes nothing in the records |
| `knowledge` | L2 (target: infra) | 1.3.0 K1 | the agent knowledge store `<records>/<owner>/<repo>/knowledge/` (local, never the repository; schemas/knowledge-item, knowledge-edge): content-hash ids (`k:` + sha256 of kind, normalized text, first anchor path), `items.jsonl` item events (add · seen · state · use · annotate · forget) folded in order, `edges.jsonl` (written once per type, from, to; `cochange` read from `touched`), `sync.json`, `knowledge.lock` (flock, as digest.lock); tolerant reads (a line being written skipped, a broken line counted); reading never creates the engine home; `compact` (decay rule 9) rewrites items.jsonl past 20 MB as one `add` per folded item; 1.4.1 know: a ⑥ fact's optional `applies` (`parse_applies`, the `- **Applies**:` line), the `use` event's `used` folded into `uses.used` · `since_used` · `last_given` · `last_used`, `unused` (`knowledge usage --unused`, evolve's `knowledge-unused`) |
| `knowsearch` | L1 (target: infra) | 1.3.0 K1 | knowledge search, pure (no file, git or clock): tokens (identifiers whole and split — camelCase, snake, path pieces —, Hangul 2-grams, a few stop words), BM25 (k1 1.2, b 0.75) × trust (curated 1.3 · engine 1.0 · role 0.8) × state (live 1.0 · pending 0.8 · changed 0.7) × unused (0.5: given ≥ 10, cited 0) + path bonus (+2.0 / same folder +0.5) + 1-hop (cochange, touched, from_issue: +1.0); the token budget (ceil(UTF-8 bytes / 3)) filled best first, every candidate not given listed with why (budget · stale · superseded · resolved · kind · trust · dup-current-issue; 30, then a count); ties by id; 1.4.1 know ①: `triggers` / `triggers_md` — a failure matched against the facts' `applies` errors (case and spaces folded) and commands, a path only orders |
| `knowingest` | L3 (target: apps) | 1.3.0 K1 | knowledge collection, read only and deterministic: `issue_items(paths)` — one Issue's records → decision (leader-decision.md entries, trust engine), discovery (each role step's latest `discoveries`; the done gate's disposition makes it engine), finding (major / blocker, fixed when a later attempt of that review passed), note (kept work notes), followup (state.followups) and the edges from_issue · about · touched (changed files, docs/specs out; none above 200 files) · pr_of · followup_of · refers (`#M` of issue.md, not an AC list); `specs_items` — the ACs of docs/specs/N/analysis.md (acparse, else the `- AC #n:` lines of an SDD-era document); `fact_items` — ⑥ facts/*.md one item per `## ` section, index.md one per list line (curated, live). Every text through incidents.redact_text, a user's home written `~`; refs relative. `engine.py knowledge ingest|sync|compact|search|show|stats|forget|items|annotate` (commands/engine/knowledge.md; `run_cli`). Decay (`sync`, design §4): `git_facts` reads the base line once (tree, merged Issues — head an ancestor or docs/specs/N there —, renames of gone anchors), `decay` (pure) gives the state events: 1 merged → live / 60 days unmerged → stale, 2 every anchor gone → stale (⑥ listed only), 3 a later decision of the same situation, anchors Jaccard ≥ 0.5 → supersedes, 4 a merged follow-up or a later merged change of the file → resolves, 5 a person's answer at the leader's stop → supersedes, 6 an anchor blob changed → changed K1-8: `issue_uses` — the sessions' runs/<step>/<n>/knowledge.json (what in/knowledge.md was made from) against their stream's Read / Grep / Glob paths (`stream_paths`, relative to the work tree): cited, missed (another Issue's docs/specs read that no given item came from); `count_uses` — the store's `use` events once per session (sync.json `uses`) K1-10: `as_of` / `index_as_of` (the store as it could have been at a moment for an Issue), `evaluate` / `evaluate_repo` (`knowledge eval`, M0: file recall, specs hit, determinism), `replay_result` (the replay variant's search) |
| `goals` | L4 (target: apps) | 1.4.0 G1 | a repository's goals (design v140/g1-goal-watch-design.md §2.1), pure: data/goals/sections.json names the sections (ko · en) per kind — goal, nongoal, value, metric —; `collect(read)` reads `.claude/guild/goals.md`, else `docs/standards/charter.md` (the front matter `status`, the document hash), fitness.json `goals[]` (metric) and at most three markdown `sources:` of goals.md (64 KiB each, kind source); every item an id `goal:<8 hex>` (kind + text without blanks or the list mark), its `file:line`; `empty` when no goal item (목표 문서 없음). schemas/goals-v1 is the report. Never writes a goal document (EV1) |
| `watch` | L4 (target: apps) | 1.4.0 G1 | watch — the engine's repeated problems found in existing records with no model (design v140/g1-goal-watch-design.md §3): data/watch/classes.json (stop class → finding kind, each kind's class guild / repo-env / human-judgment / unknown, `raise`, `per_repo`, the thresholds); `signature` (sha12 of kind, place and — per_repo — repository; id `w:<sha12>`), `group` (occurrences → findings: count, `counted` after the last fix of the signature — data/fixed-defects.json by fix ids or version, `version_key` orders pre-releases first —, repos, evidence ids ≤50), `status_of` (raised at min_count counted with no open handling; tier 3 count-only), `retry_occurrences` (a step at 3+ attempts in 2+ Issues), `cost_occurrences` (an Issue at 3× its repository's 30-day median). schemas/watch-finding. W5: data/watch/levels.json (L0 shadow · L1 proposal · L2 experiment draft · L3 off; the up / down numbers, the stops), `load_levels`, `kind_stats` (per kind: marks, precision, L1 proposals, moved to experiments), `level_of`, `stopped` (2 failed experiments stop, 3 disagree marks freeze at L0) |
| `watchrun` | L4 (target: apps) | 1.4.0 G1 | `engine.py watch scan|wait|list|show|mark|report|next|file-issue` (commands/engine/watch.md; W6 `file-issue` — a raised repo-env finding → one `guild:watch` issue in its repository (github.create_marked_issue, marker `<!-- guild:watch sig=… -->`, type:bug when there) or one count comment on the open one (comment_once), not again within 30 days of a close, 3 open / 2 a week; features.watch-issues on the repository's default line through its config.json folder (evolvesig.switch_on), refused before any GitHub call; W5 `next` — the allowed next step by the kind's level, nothing run; `sync_experiments` writes an experiment whose `--evidence` names `w:<id>` back as the finding's `experiment` handling (open until its verdict); `report` adds each kind's level; W4 `mark` — agree / disagree a raised finding, missed a watching one or an evidence id with its kind — and `report` — precision agree/(agree+disagree), recall agree/(agree+missed) per kind, the last mark counts; W3 `wait`: dashboard.home_fingerprint + the proposals box, a scan only on a change, exit 0 on a new raised finding, 3 time up / another wait holding `<watch>/lock` — dashboard.take_lock): the inputs read once with no model and no GitHub — incidents (every occurrence with its fix ids), the records' stops through measure.scan / classify (a pruned Issue's digest lines; a stop that is an incident occurrence counted there only), state.json steps' latest attempts and the Issue cost (retry / cost spikes), evolve signals' reruns (human-fix), aftermath and knowledge-repeat of a repository whose folder `<engine home>/watch/config.json` names, the proposals box `## <id>` sections — grouped by watch; the ledger `<engine home>/watch/findings.jsonl` (append only: `finding` lines for the new and changed findings — an evidence id it has is not counted again, pruned records never lower a count —, `mark`, `handle`) |
| `evolveissues` | L4 (target: apps) | 1.4.0 G1 | `engine.py evolve issues --repo O/N --run N [--kind goal] [--dry-run] [--json]` (commands/engine/evolve.md; design v140/g1-goal-watch-design.md §2.5) — the proposal issue device G1's goal proposals and H1's health proposals share: data/evolve/issues.json (a row per kind: label, proposal kind, run / per-goal caps, type labels; the total of every row's open issues — the one open cap, 1.4.0 merge 1; closed days; new evidence after a decline); the run folder's proposals of the row's kind that pass check-proposal (evolvepr.load_proposals with goals.json); `fingerprint` (work kind, the title's sorted words, the sorted goals); `plan` (pure: duplicates open / closed within 180 days, declined until 2 new evidence ids, the caps); the body (the marker `<!-- guild:proposal fp=… run=… -->`, the goal quoted, effect, size, risk, AC, evidence as https links / `#n`, `비슷한 이슈` from `gh search issues` with triage.title_words); github.create_marked_issue / find_marked / issue_status; the ledger `<engine home>/evolve/<o>/<r>/proposals.jsonl` (created, state: open · adopted · done · declined); never closes an issue; --dry-run makes no GitHub call; GP7 a row's `switch` (goal: features.goal-proposals) read on the default branch through GitHub; GP8 `evolve outcomes` — adoption (adopted + done) / made, declines, duplicates, the median days to adoption, the open ones unanswered for 30 days (`metrics fitness --outcomes FILE`: the fitness row goal-proposal-adoption); 1.4.0 merge 1: a `guild:health` row takes the `refactor` issue proposals only (H1's health — `takes`, marker `<!-- guild:health path=… -->` by `marker_of`, the path in the fingerprint and the ledger line, its `switch` required and known), `refresh` reads one row's issues; 1.4.0 merge 2: the shipped row `health` (switch health-propose) and `make_drafts` — H1's `health propose` drafts through it without a run folder (`_live` / `_create` shared with `run`; the draft's own body, ledger `run` null, `source` health-propose) |

Units outside the package: U15 `scripts/*`, `data/*`; U16 `tools/convert_config.py` and the
three repositories' `.claude/guild/`; U18 the `/gld` skill docs; U19 `collect.py --log`
(design/metrics, reads `log-line`); U20 the fixed-scenario suite (`tests/test_scenario_*.py`, P4).

## Parallel sessions (P2) — file ownership

Each session writes only its own files. Files marked **frozen** change only through the
contract-change rule below.

| Session | Units | Owns (create / edit) |
|---|---|---|
| 1 | U2 · U3 · U4 | `gxengine/{fsafe,paths,store,procedure,globs,statemachine}.py`; `tests/test_{fsafe,paths,store,procedure,globs,statemachine}.py`; `tests/fixtures/procedure/**` |
| 2 | U5 · U12 | `gxengine/{render,canary,streamjson}.py`; `tests/test_{render,canary,streamjson}.py`; new files under `tests/fixtures/render/` and `tests/fixtures/claude/canary/` |
| 3 | U10 | `gxengine/{gitops,github,outbound}.py`; `tests/test_{gitops,github,outbound}.py`; new files under `tests/fixtures/gh/` |
| 4 | U15 | `gxengine/{instructions,acparse}.py`; `scripts/**`; `data/**`; `tests/test_{instructions,acparse,templates,scripts}.py`; `tests/fixtures/ac/**` |
| 5 | U16 | `gxengine/repoconfig.py`; `tools/**`; `tests/test_{repoconfig,convert_config}.py`; `tests/fixtures/config/**`; the three repos' `.claude/guild/` (human review + commit) |
| frozen | P2-0 | `gxengine/{codes,defaults,schema}.py`, `schemas/**`, `tests/test_{schema,contracts,fakes}.py`, `tests/helpers/**`, `tests/fakes/**`, `tests/fixtures/contracts/**`, existing `tests/fixtures/render/*.json`, `tests/fixtures/claude/{f1,f2}/**`, the existing scenarios, this README |

Shared rules:
- `tests/engine_test.sh` must stay green in every session's commit (the U5 snapshot test
  skips while `render` is a stub and must pass once it is not).
- A session may add a new module only with a row in the map, a layer in
  `test_contracts.LAYERS` (that edit is allowed) and no upward import.
- Session 2 owns the *rule lists* inside the render fixtures (which paths, which rules);
  the *key structure* (`settings` = permissions/sandbox/hooks, srt = network/filesystem
  with all required keys, argv order, env keys) is frozen.

## Parallel sessions (P3) — file ownership

Replaces the P2 table for P3 (P2 sessions are done). Same rules: own files only, frozen
files only through "Changing a contract" (P3-0 was that session), `engine_test.sh` green.

| Session | Units | Owns (create / edit) |
|---|---|---|
| P3-A | U6 · U7 · U8 | `gxengine/{session,facts,results}.py`; `gxengine/globs.py` (add a case-insensitive option — macOS); `gxengine/instructions.py` (add work-instruction text only); their tests; new files under `tests/fixtures/claude/scenarios/` prefixed `a-` |
| P3-B | U9 · U17 · verify-gate | `gxengine/{runner,prbody,render}.py`; `skills/gld/gates/**` (newly owned); `gxengine/repoconfig.py`; `tools/**`; `data/templates/**`; their tests; new scenarios prefixed `b-` |
| P3-C | U11 · U14 · U13 · U18 | `gxengine/{rules,budget,lifecycle,driver,cli}.py`; `engine.py`; the `/gld dev\|resume\|status` entry points in `skills/gld/SKILL.md` and `commands/**`; their tests; new scenarios prefixed `c-` |
| P3-Z | integration (later) | everything |
| P4 | U20 · real canary | everything (frozen files through "Changing a contract") |
| frozen | P2-0, P3-0 | as in the P2 table |

P3-0 contract change — what the owners still had to do (all done by P3-B / P3-A / P3-Z):
- `render` (P3-B): `sandbox_exceptions.allow_local_binding` / `weaker_network_isolation` /
  `allow_write` and the new `run_env` stay `RenderError` / unused until implemented (pinned by
  `test_render`). Implementing them: srt `network.allowLocalBinding`, top-level
  `enableWeakerNetworkIsolation`, `allow_write` entries as extra write roots with
  `{user_tmp}` = `getconf DARWIN_USER_TEMP_DIR` (a new optional `paths.user_tmp` input;
  required when an entry uses the token, otherwise refuse), `run_env` added to the run env
  after the scrub. Update the render fixtures and `test_render` together.
- `repoconfig` (P3-B): also refuse `allow_write` entries that are an ancestor of home or
  inside `defaults.HOME_SECRETS`, and a `run_env` name that is also a `cache_env` name.
- `tools/**` (P3-B): move non-path values out of `cache_env` into `run_env` in the session 5
  proposals (`tools/out/*/config*.json`, e.g. `TURBO_TELEMETRY_DISABLED`), and write the
  user temp exception as `{user_tmp}`, not a `/private/var/folders/…` path.
- `session` (P3-A): `--max-budget-usd` = `roles.session_budget_table(stage)[<role name>]` (the role profile, 1.2.0 R2)
  (role kind, no `/phase`), `FORMAT_REPAIR_BUDGET_KEY` for the haiku format repair; a role
  missing from the dict gets no session. 1.2.0 R3: the role's repository profile's cap when the driver read one
  (`run_session(budget=)`; driver `_profile` — the repository's `.claude/guild/roles/<role>.md` gives a role session
  its model, budget and text place, class and tools stay the plugin's, a broken one refuses the start).
- `globs` (P3-A): `CONTROL_FILE_GLOBS` now has `**/.claude/**`; `names_control_file`
  skips `**`-led folder globs, so an output glob like `pkg/.claude/*.md` is not yet refused
  there (the rendered deny still covers it).

## Stage 2 sessions (Q3) — file ownership

Replaces the P3 table for stage 2 (stage-2 scope §6.2). Same rules: own files only, frozen files
only through "Changing a contract" (V1 / Q2 was that session), `engine_test.sh` green, stage-1
tests (`stage=1`) stay green. The A ↔ B contract is `leader.call(LeaderRequest) -> LeaderResult`;
B receives the leader through a new `driver.Units.leader` (default `gxengine.leader`) and tests
with a double.

| Session | Units | Owns (create / edit) |
|---|---|---|
| A leader | V2 · V3 | `gxengine/leader.py`; `tests/test_leader.py`; `tests/fixtures/leader/**`; new scenarios `tests/fixtures/claude/scenarios/l-*` (the V1 ones may be edited too); in `gxengine/paths.py` / `gxengine/store.py` only the `leader/<k>/` folder helpers (D13) |
| B flow | V4 · V5 · V6 · V7 · V8 (engine) · V9 | `gxengine/{driver,lifecycle,statemachine,procedure,rules,budget,github,cli}.py`; `engine.py`; the resume flow in `skills/gld/SKILL.md` and `commands/**`; their tests; new `tests/fixtures/gh/` files; `tests/test_scenario_stage1.py` only where a stage-1 position moves (V8) |
| C content | V10 · V8 (template) | `engine/data/**` (`roles/leader.md`, `tasks/plan-gate.md` · `done-gate.md` · `needs-leader.md`, `templates/feature.json`); `gxengine/instructions.py`; `tools/**` (the three repositories' proposals `tools/out/*`); `tests/test_{instructions,templates}.py` |
| D output · metrics | V11 · V12 | `gxengine/prbody.py`; `tests/test_prbody.py`; `tests/fixtures/prbody/**`; outside the engine `design/guild/24-redesign/metrics/{collect.py,metrics.md}` (stage-2 section) |
| Q4 integration | driver wiring A ↔ B, e2e with a fake leader, V14 L suite | everything (frozen files through "Changing a contract"); flips `defaults.ENGINE_STAGE` to 2 at the merge (D21) |
| frozen | P2-0, P3-0, V1 | `gxengine/{codes,defaults,schema}.py`, `schemas/**`, `tests/test_{schema,contracts,fakes}.py`, `tests/helpers/**`, `tests/fakes/**`, `tests/fixtures/contracts/**`, existing fixtures (incl. the existing render fixtures and `claude/{f1,f2}`), this README |

What the owners still have to do after V1 (see `stage2/interfaces.md` for the full list):
- B: switch the allowed-answer lookups (`lifecycle.allowed_answers`, `statemachine._stop`,
  `driver` stop) to `codes.allowed_answers_table(stage)`; D9 (`Allowed.escalate_only` → no
  call, needs_human without a recommendation) and the leader-call cap (`LEADER_CALL_COUNTED`,
  `LEADER_CALLS_MAX` → `absolute-limit`); `apply_answer(…, who=leader)`; procedure grammar for
  stage 2 (`STAGE2_OPS`, done-gate right before create-pr, a start-only procedure).
- A: `paths` / `store` helpers for `leader/<k>/`; brief `kind: leader` + `leader{…}`, facts
  `kind: leader`.
- C: the leader role file and task frames name `in/leader-input.json` and say that the engine
  branches only on the enum fields.

## Stage 3 sessions (Q3) — file ownership

Replaces the stage-2 table for stage 3 (stage-3 scope §6.2). Same rules: own files only, frozen
files only through "Changing a contract" (V1 / Q2 was that session), `engine_test.sh` green,
stage-1 and stage-2 tests stay green. B2 receives the other sessions' functions through
`driver.Units` doubles (the names are in `stage3/interfaces.md`). P2 units (V12–V14) are each
session's last commits (E37).

| Session | Units | Owns (create / edit) |
|---|---|---|
| A content | data of V4 · V5, `catalog.json` of V2, V19 | `engine/data/**`; `gxengine/instructions.py`; `tools/**` (the three repositories' proposals `tools/out/*`); `tests/test_{instructions,templates,convert_config}.py` |
| B1 procedure | V2 (positions, propagation) · V3 (path expansion, adjust) · V6 (request decisions) · V10 | `gxengine/{procedure,rules,catalog,repoconfig,acparse}.py`; `scripts/ac_format.py`; their tests; `tests/fixtures/procedure/**` |
| B2 flow | wiring of V2 (`roles_available`) · V3 (template reading, start-time assembly) · V4 (new `in:` files) · V6 · V7 · V8 (op) · V9 · V11 (Q8 ②) · V12 · V13; V15 | `gxengine/{driver,statemachine,lifecycle,budget,cli}.py`; `engine.py`; the resume flow in `skills/gld/SKILL.md` and `commands/**`; their tests |
| C run · facts | V4 · V5 runners, V11 ladder / session, V14 facts, result checks, Q8 ③ | `gxengine/{runner,facts,results,session,render,ladder,store,paths}.py`; their tests; `tests/fixtures/claude/scenarios/t-*` (role results) |
| D leader | leader side of V3 · V6 · V7 · V8 · V12 · V13 | `gxengine/leader.py`; `tests/test_leader*.py`; `tests/fixtures/leader/**`; `tests/fixtures/claude/scenarios/t-l-*` |
| E outside · output | V8 (GitHub, op) · V13 (fetch, fast-forward, PR reviews) · V16 · V17 | `gxengine/{github,gitops,outbound,prbody}.py`; their tests; `tests/fixtures/{gh,prbody}/**`; outside the engine `design/guild/24-redesign/metrics/{collect.py,metrics.md}` (stage-3 section) |
| Q4 integration | driver wiring, e2e, V20 T suite, `ENGINE_STAGE = 3` | everything (frozen files through "Changing a contract"); `tests/test_{e2e_stage3,scenario_stage3}.py`, `tests/z_world.py` |
| frozen | P2-0, P3-0, V1 of stages 2–3 | `gxengine/{codes,defaults,schema}.py`; `schemas/**`; `tests/test_{schema,contracts,fakes}.py`; `tests/helpers/**`; `tests/fakes/**`; `tests/fixtures/contracts/**`; existing fixtures; this README |

Modules in no row (`fsafe`, `globs`, `streamjson`, `canary`, `canaryrun`, `scripts/{ac_coverage,verify_gate}.py`)
and `data/start.json` rules other than its inputs do not change in stage 3.

## Stage 4 sessions (Q3) — file ownership

Replaces the stage-3 table for stage 4 (stage-4 scope §6.2, user decisions A13 / A14, review-q0 D1–D11).
Same rules: own files only, frozen files only through "Changing a contract" (V1 / Q2 was that session),
`engine_test.sh` green, every stage 1–3 test stays green, everything new at stage ≥ 4 only (H23). Two
sessions, never more. Paths are relative to `plugins/guild-plugin/`; `E/` = `skills/gld/engine/`,
`C/` = `skills/gld/commands/`. `tests/test_stage4_wiring.py` (`Ownership`) reads the two rows and fails
on a path in both.

| Session | Units | Owns (create / edit / delete) |
|---|---|---|
| A sprint | VA1–VA6 | `E/gxengine/{sprint,sprintdag,sprinttracker,driver,lifecycle,statemachine,gitops,github,cli}.py` `E/engine.py` `E/tests/test_sprint*.py` `E/tests/test_{driver,lifecycle,statemachine,gitops,github,cli,cli_stage2,cli_stage3,stage4_shells_a}.py` `E/tests/fixtures/sprint/**` `E/tests/fixtures/gh/sprint-*.json` `C/sprint.md` `C/sprint/{run,plan,retro,sync}.md` `C/batch.md` `C/engine/**` `C/atoms/{stack_sync,render_supervisor,spawn_supervisor}.py` `C/atoms/{_bash_rules,_handoff,_execute_spine,_sprint_dag}.md` `skills/gld/SKILL.md` `skills/gld/templates/sprint-supervisor.sh` `tests/{prompt_structure,rename,stack_sync,sprint_supervisor,batch_script}_test.sh` |
| B init · improvements | VB1–VB9 | `E/gxengine/{basecheck,initconfig,issuerefs,testchange,mutation,runner,prbody}.py` `E/tools/**` `E/data/frames/stage4-work.md` `E/data/tasks/stage4/**` `E/data/tasks/leader-stage4/**` `E/tests/test_{basecheck,initconfig,issuerefs,testchange,mutation,runner,runner_stage3,prbody,convert_config,stage4_texts,stage4_shells_b}.py` `E/tests/fixtures/init/**` `E/tests/fixtures/config/**` `E/tests/fixtures/prbody/**` `E/tests/fixtures/mutation/**` `C/init.md` `C/atoms/scan_repo.md` `skills/gld/templates/CLAUDE.md.tmpl` `tests/{init_structure,install}_test.sh` |
| VZ integration | wiring A ↔ B, e2e, the T suite, `ENGINE_STAGE = 4`, version | everything (frozen files through "Changing a contract"); `E/tests/test_{e2e_stage4,scenario_stage4}.py` |
| frozen | P2-0, P3-0, V1 of stages 2–4 | `E/gxengine/{codes,defaults,schema,paths,store,leader,instructions}.py`; `E/schemas/**`; `E/tests/test_{schema,contracts,fakes,stage4_wiring}.py`; `E/tests/helpers/**`; `E/tests/fakes/**`; `E/tests/fixtures/contracts/**`; every existing fixture; this README; the documents H13 changed that no row lists |

- Outside the engine, B also owns `design/guild/24-redesign/metrics/{collect.py,metrics.md}` and
  `validation-archive/reset.py` (VB7; A13: `codes.stop_cause`).
- Modules in no row (`render`, `canary`, `canaryrun`, `session`, `results`, `facts`, `rules`, `procedure`,
  `catalog`, `ladder`, `outbound`, `fsafe`, `globs`, `streamjson`, `acparse`, `repoconfig`, `budget`), the
  other `data/**` files and every shared test / world (`test_q8`, `test_s3_*`, `test_e2e*`,
  `test_scenario_*`, `test_leader*`, `test_results`, `c_world`, `s3_world`, `z_world` …) do not change.
- In `tests/fixtures/{gh,config,prbody}` a session only ADDS files; `gh/sprint-700.json` (V1) may be
  extended by A.
- `test_stage4_shells_{a,b}.py` held what was only true of a shell; each owner deleted its file when its units
  replaced the shells (both are gone).
- `C/init.md` line 163 is cited by line from A's files (`init.md:163`): B keeps that line there, or
  reports the new place for VZ.

## Integration (P3-Z)

`driver.Units()` defaults are the real modules (session, facts, results, runner, prbody,
github, gitops, rules, budget). One attempt, in this order (P3-A call order, human decision 1):

- role: `docs/specs/<N>/` → `facts.start_facts(ctx, step_id, …)` (+ `requested`, `reentry`)
  → `session.run_session(…, version=)` → `facts.finish_facts` →
  `results.add_boundary_facts(…, results.owner_facts(…))` (the ONLY place the boundary facts
  are filled) → `results.judge_role(…, quota_reset_at=)` → `statemachine.apply` → when done
  and a judge with outputs, `results.commit_judge_outputs(…, facts)` → `store.write_facts`.
- run: srt → `runner.toolchain_prepare` (first run of an engine start) →
  `runner.run_step(…, issue=, attempt=, paths=driver.render_paths(…, "run"), prepare_tree=,
  control_check=)` → `finish_facts` → `add_boundary_facts` → `results.judge_run(step, facts,
  StepRun.outcome)` — the verdict is the runner's (base-red first), the security boundary
  (control files) still first.
- Exceptions: `FactMissing` → infra, `UnsafePath` → `unsafe-path`, `SessionError` /
  `RenderError` / `RunnerError` → `engine-error` (I14).
- The absolute attempt cap is `defaults.total_attempts_max(len(procedure.steps))` = steps × 4.
- Role sessions run with HOME = `paths.home` (the user's home; a fake home only in the canary
  layout — otherwise the home-secret denies would follow the fake home).
- ~~The three run-only sandbox exceptions are never given to a role session~~ — replaced in
  P5 (F2, below): the developer gets the run's toolchain environment; a judge never does.
- Toolchain prepare: outside the sandbox only `sync` (a file copy from a trusted source into
  `{cache}`, re-made every engine start, links never followed); every `cmd` runs in srt.
- Control files in a run: CLAUDE.md / CLAUDE.local.md / AGENTS.md are denied per folder git
  does not ignore (`paths.worktree_dirs`), so `run: setup` may unpack them into a gitignored
  folder; `.claude/**` and procedure.yaml stay denied everywhere; role sessions keep every
  glob. The cumulative check skips such name-only control files under gitignored paths.
- End-to-end tests: `tests/test_e2e.py` (+ `tests/z_world.py`): fake claude, fake gh
  executable, bare remote, temp repository, real srt.

## Integration (Q4, stage 2)

- `driver.Units().leader` is `gxengine.leader`. One leader turn: the stop is `needs_leader` (a
  check step opens at needs_leader — `statemachine.open_check`; a needs_leader situation comes
  from `statemachine.stop_status(stage=2)`) → D9 / D14 / absolute caps / judge canary record →
  `driver.leader_request` (the driver-only facts) → `leader.call` (its sessions are the check
  step's attempts, or `leader/<k>/`) → `state.leader_calls` → `driver.apply_answer(…, who=leader)`
  = the human's path (lifecycle.apply_answer + revision 2 on plan, the close on close-as-decided).
- The leader's `-p` text is `instructions.build_leader_instruction` (frame `data/frames/leader.md`
  + the situation's task text) + the call's allowed answers.
- The PR body gets the done-gate's engine-numbered discoveries (`in/leader-input.json`
  `done_gate.discoveries`), the leader notes and — only when a `security` discovery exists —
  GitHub's `isPrivate` (D27; unknown = public). The summary comment adds prbody's waiting /
  recommendation / failure lines and the withheld security count.
- The leader `in/` files and the done-gate review diff follow the P5 fixes: bytes round-trip
  (surrogateescape), `gitops.review_diff_text` (binary files as one line).
- 1.2.0 A2 — the common device R (a ③ rule switch in effect: `features.<switch>` and `features.disclosure` on;
  off: `_disclosure_return` gives (None, None) and step_once is the one of before): a work step of stage 3+ whose
  attempt passed while its branch's disclosure report has UNDECLARED items of the switched kinds
  (`policy.disclosure.undeclared_of`) goes back to itself once — `statemachine.return_undeclared`: the attempt ends
  check-failed / `undeclared-exception`, the log's `back-to` carries data.detail, undeclared, kinds, paths,
  disclosure_returns; `returned.errors` (the instruction's "Fix exactly these problems", failure-summary.md) lists the
  items and "revert or declare"; `state.steps[].disclosure_returns` + 1 — never on_fail_count, never `returns` (no
  ladder raise); the step's old return sources are worked off. The report it computed is the one written (one
  computation). Again undeclared after `RETURNS_MAX` (1, per step): no return, a `warning` line, and the done-gate
  leader judges the items (D4's summary and section). A report that is not ok sends nothing back.
- 1.2.0 D6s (`features.slim-review-diff` on; off: the same bytes): a role step's in/review.diff is
  `driver._review_diff` — `policy.reviewdiff.leave_out` when every check of the step (template and rule-added) is a
  catalog check without `slim_diff: False` (`instructions.slim_review_diff`; none says False today, an unknown check
  or none keeps the whole diff). D6s2 (the D6s replay flipped word_app #2150 review-tests block → pass): it leaves
  out only the docs/specs/<N>/ documents that are the step's own inputs (`reviewdiff.given(step.inputs)` — the step
  contracts' `reads`, `test_reviewdiff.FromContracts`); the files a review sees only in the diff (execute evidence,
  mutations, qa report, manual checklist, a diagnosis it is not given, procedure.yaml) stay. The done-gate leader's
  review diff stays the whole branch. The documents stay on
  the branch and in the steps' inputs; review reuse judges changed paths, never the diff text.
- From stage 2 the step id `leader` is reserved (the needs_leader temp folders).
- Output pipes (Q6, measured by Q5): a process that left the group (setsid) and still holds the
  output pipe no longer keeps the engine waiting. `runner._spawn_group` returns `DRAIN_S` after
  the group is killed and ends run.log with `runner.OUTPUT_CUT_MARK`; `session.run_session`
  returns `KILL_GRACE_S` after the kill with the warning `session.STREAM_CUT_WARNING`. Both read
  the raw pipe fd through a selector (a buffered reader's lock blocked the close).
- Run output (1.1.7, word_app #1621 / #1622 `base-red` that was not): srt (node) shares its stdout /
  stderr with the command and turns that pipe non-blocking once it has handled a sandbox event (a
  blocked connection); a large write of the command then died with EAGAIN (flutter `writeFrom failed
  … errno = 35`, exit 255 on the base and the Issue tree). `runner.run_named` now starts the `-c`
  string with `exec >file 2>&1` (`runner.output_to_file`): a plain `.gld-run-output-*.log` in the run
  tmp (the command's own TMPDIR, so P3-Z's read-denied-records fstat abort does not apply), read
  through the engine's own fd and appended to the same log after the run (timeout / kill too), then
  removed. The pipe keeps only srt's own lines (first in the log); `DRAIN_S` / `OUTPUT_CUT_MARK`
  are unchanged. Every srt run goes through it (run steps, reruns, base runs and their `setup`,
  verify-gate and plugin checks, toolchain prepare, evidence / mutation / base-check runs); the
  redirection is no boundary rule, so the template hash and the srt canary are unchanged.
- Optional outputs (1.1.8, word_app #1621 / #1622 done-gate `escalate`): a project rule asked for
  `docs/specs/<N>/qa-report.md` (its "릴리스 노트" section before DONE) while every qa step declares only
  `manual-test-checklist.md` — qa could not write it (judge write scope) and a done-gate rerun of qa repeated
  the gap. `defaults.OPTIONAL_OUTPUTS` (`qa` → `qa-report.md`) is added by `procedure.Procedure` to every step
  of that role, from a plugin template, a repository copy (`.claude/guild/procedures/*.yaml`, read at the base
  SHA and never rewritten) or a procedure.yaml an earlier engine committed alike; `Step.to_json` keeps writing
  the declared outputs only, so procedure.yaml (a control file) and the repository copies stay byte for byte.
  `Step.outputs` holds both (render's write scope, `judge_writes_outside`, the judge commit, ownership);
  `facts.output_facts` leaves an unwritten optional one out (no `missing-output`); the brief / instruction name
  it apart (`optional_outputs`, "Optional outputs"); the grammar's overlap and placeholder checks read
  `Step.declared_outputs`. The done-gate documents (`leader._DONE_GATE_DOCS`) include `qa-report.md` when the
  branch has it, and the done-gate task sends a file a project rule requires to the step that can write it.
- Repository facts (1.1.10, word_app #2136 done-gate `escalate (env-problem)`): the release-note rule asks
  qa-report.md for the RAW output of read-only git commands (newest `vX.Y.Z` tag and its date, the last commit of
  `release_notes/*.txt` on `origin/main` after `git fetch origin`); a judge session has no Bash, so qa wrote "no
  shell" and the leader escalated after one rerun. The engine, which has a shell, does it:
  `defaults.ROLE_ENGINE_INPUTS` (`qa` → `repo-facts.md`) makes the driver write `in:repo-facts.md` for every step
  of that role (never written into procedure.yaml; a stage ≥ 3 procedure may also name it). `driver._repo_facts`
  fetches the base branch (`gitops.fetch_branches`) and the tags (`gitops.fetch_tags`); a failed fetch is written
  down, never a stop. Tags (1.1.13, word_app #2142 — a tag the remote made again refused 1.1.10's one-call
  `refs/tags/*:refs/tags/*` fetch on every run, `--quiet` hid why): `git ls-remote --tags` lists the remote's tags and
  only the names this checkout has no tag of are fetched, each by an explicit never-forced refspec (no `--quiet`, a
  failure keeps git's last lines); a local tag is never written over — one whose object differs from the remote's is
  listed under "Tags that differ" (a different commit as a WARNING, at most `gitops.TAG_DIFFER_MAX`).
  `history.repo_facts_md` pastes each command (`$ git …`) and its stdout as is: the newest tags (all, and
  `refs/tags/v[0-9]*`), the base branch tip, and the last commit on `origin/<base>` of each path the project's rule
  documents name (`defaults.REPO_FACTS_RULE_DOCS` read at the recorded base; `{a,b}` groups and one-folder globs
  expanded) and of each file the branch changes. The done-gate leader gets a fresh copy (`LeaderRequest.repo_facts`
  → `in/repo-facts.md`). The tasks: qa copies the output from there and names a missing command; the done gate
  reruns qa for evidence the file holds and escalates "no shell" only when it does not. No role boundary changed
  (no tool, permission, template hash or canary): option "a narrow read-only git Bash for qa" was not taken.
- Done-gate inputs of a bug (1.1.11, rule-coverage #33): the stage-3 done-gate text names `diagnosis.md` and
  `repro-evidence.md`, but the leader got neither. `leader._DONE_GATE_DOCS` includes `diagnosis` (when the branch
  has it; the PR-review docs too), and the driver gives the done-gate leader `in/repro-evidence.md`
  (`LeaderRequest.repro_evidence`, `driver._repro_evidence`) when the procedure has a repro-red run.
- The Issue for every role step (1.1.11, rule-coverage #27, word_app #2037 twice): an acceptance criterion pointed
  at a list in the Issue body, but only analyze and the catalog's design steps had `in:issue.md` — test-cases,
  design / diagnose, implement / fix, the reviews and qa saw analysis.md's summary. `defaults.role_engine_inputs`
  (`ENGINE_INPUTS_EVERY_ROLE` = `issue.md`, then `ROLE_ENGINE_INPUTS`) is what the driver adds to every role step,
  from any template, repository copy or committed procedure.yaml, which stay byte for byte; the instruction says
  what the file is for (`instructions.IN_FILE_NOTES`).
- A rule's files and command output belong to the step with a shell (1.1.11, rule-coverage #3 / #4 / #31): word_app's
  release-note rule says "update `release_notes/*.txt` in the QA step" and "paste the raw output of
  `scripts/verify_release_notes_length.sh`", its leader copy says "`rerun qa`" — but qa cannot write repository
  files and has no shell, so a rerun of qa only repeated the gap. The developer (the one step with Bash) does what a
  project rule requires of the change whatever step the rule names (`frames/work.md`): it changes the file, runs
  the command after its last edit and pastes the command and its raw output into
  `docs/specs/<N>/execute-evidence.md` (`defaults.EXECUTE_EVIDENCE`, a done-gate document); it gets
  `in:repo-facts.md` too (`ROLE_ENGINE_INPUTS`). qa copies output from `repo-facts.md` / the developer's evidence
  file and names what is missing ("developer step — not produced"); the done-gate texts (stage 2, stage 3 — stage 4
  appends to it) send a missing file or command output to the developer step and a missing copy to qa, also when
  the repository's own leader text names a step that cannot produce it. The same kind elsewhere: the judge and
  review frames forbid inventing a command's output a role file or rule asks for and say where it comes from.
- Code search for the reading roles (1.1.11, rule-coverage #6 / #24, word_app #2117 / #1950): a judge or review
  session can Read but not search, so "grep the button label in the code" or "check every use" could not be
  followed. Option (a), Grep / Glob tools for those roles, was not taken: the pinned CLI has no such tools
  (`defaults.TOOLS`, F2), and a new tool would change the role boundary and its canary key without a real canary
  run to prove the Read denies hold for it. Option (b): the engine runs the search itself —
  `history.code_search_md` → `in:code-search.md` for `defaults.CODE_SEARCH_ROLES` (qa, tester, tech-lead, auditor
  and the catalog's reviewers): `git grep -n -I -F` at the branch HEAD for every backticked token and quoted text
  of the Issue and of this Issue's documents (outside `docs/specs/<N>/`, a long line cut around the token, a
  missing text `(no hit)`), and the folders of the changed files (`git ls-tree`). Bounded by
  `CODE_SEARCH_TOKENS_MAX` / `_HITS_MAX` / `_DIRS_MAX` / `_DIR_ENTRIES_MAX`; never raises.
- GitHub facts of the Issue's neighbours (1.1.11, rule-coverage #21 / #22 / #23, word_app #1621 / #1622 escalated):
  analyze left "확인 필요: does the sibling's open PR touch the same files?" and nobody could check it — no role
  has `gh` or the network. `ghfacts.github_facts_md` → `in:github-facts.md` for analyze (`requirements-engineer`
  in `ROLE_ENGINE_INPUTS`) and, as `LeaderRequest.github_facts`, for the plan-gate and done-gate leaders: the
  related Issues (parent, `Depends on:`, `#N` of the body, and the siblings a related Issue lists together with
  this one — an epic parent, a sprint tracker) with state, title and labels; one `gh pr list` (at most
  `GITHUB_FACTS_PRS_MAX` open PRs, with their files) — the PRs that close or carry (`gld/<N>`) them; the open PRs
  whose files overlap this Issue's paths (the files the branch changes, the paths the Issue and analysis.md name);
  open Issues that mention its code tokens (`gh search issues --state open`). Bounded by
  `GITHUB_FACTS_CALLS_MAX` calls, `GITHUB_FACTS_TIME_S` in all and `GITHUB_FACTS_CALL_TIMEOUT_S` per call
  (`github.Gh.call(timeout=)`); a failed or skipped lookup is written down, the step and the gate always run.
  The analyze, plan-gate and done-gate texts say a question these facts settle is settled, a failed lookup is not.
- End-to-end with the real leader: `tests/test_e2e_stage2.py`; the stage-2 fixed scenarios:
  `tests/test_scenario_stage2.py` (`SCENARIOS` L1–L26, N1', N2' → tests; L5 / L11 / L20 end to end).

## Integration (Q4, stage 3)

- `driver.Units()` defaults are the real stage-3 modules (`catalog`, `ladder`, `procedure`, `rules`,
  `github`, `gitops`, `acparse`, `repoconfig` + the stage-2 ones). Every call into `instructions`
  names the engine stage (`load_start_procedure`, `build_instruction`, `build_leader_instruction`,
  `load_default_template`); the repository settings are read with the step catalog (E25 gate check).
- Ownership (review-q0 D2, K2): `results.owned_files(paths, procedure)` → `owned=` of
  `add_boundary_facts` and `judge_role`; an evidence run gets `facts.step_files` of
  `runner.evidence_author`; ac-format gets `--stage 3 [--deferred …]`. A plan that replaced the template
  leaves the files of the old procedure's steps on the branch (jli #222: the bug template's reproduce test
  after a switch to safety-net): `facts.replaced_step_files` (steps with records that are not in the
  procedure; a path two of them changed gives nothing) → `facts.release_replaced` moves a path the authoring
  step only restored to the recorded base (old step's blob → base blob, else it stays outside) from
  `outside` to `evidence.scope.released`; no-production-change still counts such a path while it differs
  from the base and names the step that left it (`replaced_paths`).
- create-followups (E20, E21, A4): `prbody.followup_items` → `github.apply_followups` (its rows
  recorded into `state.followups` one by one) → the PR body PATCHed with
  `build(stage3={is_private, dry_run, followups})` → the completion comment. `followups_dry_run`
  of the repository settings writes nothing to GitHub but the PR body; the would-be writes go to
  `<records>/…/<N>/followups-dry-run.jsonl`. The security record (every security discovery) is
  engine-local.
- Coordinator decisions Z1–Z7: the srt temp folder `/tmp/gx-<issue>-<attempt>-<repo hash>-<pid>`
  (`driver.srt_run_id`); a `--resume` call's cost is its own (`streamjson.call_cost`); an
  effort-only raise keeps `--resume` (`ladder.EFFORT_CHANGE_RESUMES`); a work role's output glob may
  have `*` / `**` folder segments (B1) — the render boundary keeps the control-file denies; an
  out-of-scope fix leaves `state.included_fixes`; a plan-gate on a non-stage-3 analysis goes back to
  analyze once; a lone surrogate of result.json is passed on escaped.
- End to end: `tests/test_e2e_stage3.py` (+ `tests/z_world.py` `Z3World`); the stage-3 fixed
  scenarios: `tests/test_scenario_stage3.py` (`SCENARIOS` TY1 … TX4 → tests, Z1–Z7).

## Integration (VZ, stage 4)

- The real units: `sprint.default_units` = `basecheck.check`, `sprinttracker`, `gitops`, the cli's self check
  (srt + the gate hook) and `spawn_member` (a child `engine.py dev --mode unattended --foreground …` in its own
  session, D5); the member engine uses `driver.Units()` — `prbody` draws the stack block between
  `defaults.SPRINT_STACK_MARKER` … `_END` from the state's `base_branch` / `draft` / `sprint`, `mutation.prove`
  runs before the done-gate, `testchange.allowed` reaches `frozen_violations`. Nothing was missing after the
  two merges; `tests/test_e2e_stage4.py` (TX5) runs it all as child processes against the fakes.
- The stage-4 PR body and work log (1.1.6, human decision 12-01, `prbody._stage4_body` / `prbody.work_log`): the
  body is for the reviewer (about 30 lines) — 「리뷰어가 볼 것」 (at most 5 items by importance: exceptions and
  allowances, high risk the leader took on, large leader decisions, the assumptions to check), 「무엇을 바꿨나」 (the
  done-gate answer's `summary`, else engine facts, and one AC line), 「사람이 확인할 것」 (the qa checklist with its
  `<!-- guild:manual-qa -->` markers), out-of-scope findings, the follow-up Issues the engine filed (Q11), out-of-scope
  fixes and a link line; everything else (review list, deferred rows, AC and verdicts, map, scope, evidence, leader
  decisions, step history, warnings — `prbody.STAGE4_FOLDS`) is the work log, ONE engine PR comment
  (`github.upsert_work_log`, marker `work-log`, PATCHed every round, `state.github.work_log_comment_id`; a failed write
  is a warning). Body + log hold every line of the flat stage-1–3 body — `tests/test_stage4_pr_body.py`.
  1.2.0 S6: the review list and the 「리뷰어가 볼 것」 candidates are ONE list (`prbody._disclosures` → `Disclosure`
  kind · rank · line · source · listed, rank per kind in `prbody.DISCLOSURE_RANK`); the section renders the listed
  lines, `_review_top` picks by rank — the bytes of 1.1.6 kept (`DisclosureList` tests).
  1.2.0 M8 (B7, decision 12-01 "단계별 [모델·effort] 이유를 작업 일지에"): the work log folds 「모델·effort」 right
  after the step history — one row per session attempt from `facts.session` (model, effort) and its `escalation`
  (the base's layer and `base.reason`, the raise and the returns that raised it; none = 「기본」); no session, no
  fold. The PR body has none of it — byte for byte the same (`ModelTable` tests).
  1.2.0 D4 (`features.disclosure` on, stage 3+ — `build(disclosure_summary=)`; off: no byte changes): the disclosure
  summary adds one line per (status, kind) right after the assumptions — undeclared rank 0, declared of a
  `policy.disclosure.HIGH_KINDS` kind 1, other declared / design-deviation / declared-but-not-found 4 — each naming
  its first 3 paths and the count; one fact shown once (`prbody.OVERLAP_KEEP` / `OVERLAP_DROP`: an allowance,
  comparison-config or irreversible line keeps its path at the higher rank of the two, a 바뀐 검증 경로 line the
  disclosure names goes); the 「신고·대조」 section (counts by kind, B2) follows 「가정과 검토할 결정」 — folded in the work
  log from stage 4. Changed goldens are a line of the list (count + paths); no image is embedded (`tests/test_disclosure_public.py`).
  An exempt item (`test-extended` — a base test file the branch only adds lines to, no line removed: jli #269) has no
  line and no rank: the 「신고·대조」 counts only (「신고 불필요 n」), its 바뀐 검증 경로 line still goes.
  DC1 / DC1b: a declaration no item of its kind bears out on a path the change has (the summary's `not_computed`) is
  rank 5, below every line, one line per `reason` (`prbody.NOT_COMPUTED_LINES`): `no-rule` 「신고됐지만 엔진 규칙 범주
  밖인 예외 (엔진이 대조하지 않음)」 (jli #279's lockfile), `not-found-by-engine` 「신고됐지만 엔진 계산으로는 해당하지
  않는 예외 (엔진이 그 종류를 계산했고 해당 변경을 찾지 못함)」 (word_app #2184's assertion-decrease); the 「신고·대조」
  counts and notes split the same way. DC2 (EV2 poc-service #274, a test moved to a new file): an entry with a `basis`
  says why in its own parentheses (`prbody.BASIS_KO` — 「이 파일에서 지운 단언 3개 · 그중 다른 테스트 파일에 같은 줄로
  더해진 것(이동) 3개 · 이 파일에 더한 단언 0개 → 순감소 0」, 「base 에 없던 새 파일」, 「이 저장소 설정에 그 경로를 이 종류로
  보는 규칙 없음」 …), the line's parenthesis says the reasons are per entry, and 「신고·대조」 states the assertion-decrease
  rule once (`NOT_COMPUTED_RULE_KO`); an entry without one (a report before DC2) renders as before. The not_found line
  says 「(브랜치가 바꾼 파일에 그 경로가 없음)」.
  1.2.0 D5: the summary's `complexity` is one 「신고·대조」 line (every metric against its line, the verdict); a large
  increase is also a `complexity-increase` line after the disclosure lines (the metrics over), rank 2 — under the
  exceptions / allowances and the high-risk changes, above the assumptions and the rest.
  A `manual` done-gate verdict carries `why_not_automated` (E5, `manual-reason-mismatch`), shown after its evidence.
- `member-end` / `member-blocked` `data.cost_usd` is the member's spend in THIS run (its `totals.cost_usd`
  after the child minus before, null when no child ran) — `collect.py` adds runs up; `sprint.json` rows keep
  the Issue's total.
- `issuerefs`, stage ≥ 4: a single `#N` and the bare end of `#a~b` may be followed by a letter of another
  script (`#104이`); stages 1–3 keep the word boundary.
- The base check keeps its free srt canary as a child process (`engine.py canary --srt-only --config`); no
  `("basecheck", "canaryrun")` pair in `SAME_LAYER` (B's optional request — it would only save the child).
- End to end: `tests/test_e2e_stage4.py`; the stage-4 fixed scenarios: `tests/test_scenario_stage4.py`
  (`SCENARIOS` TD1 … TX5 → tests, VZ1–VZ3).

## After the validation (Q8, stage 3)

What the Q7 validation showed to stop Issues without need (`stage3/q7-result.md`); tests:
`tests/test_q8.py`, `test_runner_stage3.BaseTwice`.

- K8-1 **The engine runs a missing role canary itself** (stage ≥ 3 only: `driver.default_canary_ok` →
  `canaryrun.ensure_role_canary`). When: at the engine start, before the loop (`driver._canary_preflight`:
  a step runs next and its class, or a class the rest of the procedure needs, has no record) and again
  before every role / leader session. Same code as `engine.py canary` (haiku / low, the repository's
  exceptions, `CANARY_TOTAL_MAX_USD` for all canaries of one engine process). FAIL → `canary-failed`
  with the reason in the stop note. A failing record whose sessions ran is never retried by the engine
  (a boundary must not be tried until it passes): a human runs `engine.py canary [--config …]`. A
  failing record without a session (cap, leftover bait) does not hold the key.
  - Any CLI version gets the same canary (a new version is a new key). There is no list of known
    versions and no local trust record any more (FC decision D, below).
  - One role canary at a time per engine home (`canary/role-canary.lock`, flock; `engine.py canary` too):
    two at once would see and remove each other's bait in the real home.
  - Cost: a `canary` log line (`data.cost_usd`), no facts.json — never Issue cost (V17).
- K8-2 **The base run of an evidence run is judged twice** (`runner._base_runs`): red or timed out → once
  more on the same base tree, `facts.run.base_rerun`; `base-red` only when both are. Not when the first
  run left the base tree dirty. The I8 base run of an ordinary `run` step stays one run.
- K8-3 **close-as-decided at a blocked stop**, stage ≥ 3, both seats, only while `state.developer_started`
  is False (set at the start of every developer attempt; absent = an earlier engine's state = no). The
  leader gets in/issue.md; `close` is a field of `leader-answer-s3` there only (`{close_reasons}`); narrowed
  by `developer-started`, `close-risk` (the committed analysis says risk high, or none can be read) and, unattended,
  `unattended-no-decision-marker`. Applied by the plan-gate code (comment → close → every unfinished
  step skipped, the blocked one too).
- Readiness E4 (#1910) **a bug Issue keeps its red reproduction** (`gxengine/history.py`, both modes —
  `defaults.BUG_GUARD_MODES`). A bug Issue = a `defaults.BUG_LABELS` label, or an analysis.md of the branch that
  recorded `type: bug`, or a procedure that already runs a repro-red template. After a HUMAN's `rerun` to
  analyze (log.jsonl `answer`, who human, target analyze) only the analyses recorded since that rerun's
  first analyze attempt (and the one at HEAD) count, and a procedure written before it is no evidence
  (jli #222); a leader's rerun changes nothing. (1) plan-gate: `plan` is narrowed
  away (`bug-without-repro-red`) when the analysis row offers no template with a repro-red run, and a leader plan
  of such a template is refused by the driver too (needs_human at plan-gate, the leader's plan as its
  recommendation). (2) `on-fail-exceeded` at a repro-red run whose last failure is `repro-not-red`: no leader
  call — stop `not-reproduced` (needs_human; rerun / close-as-decided / escalate) with the facts in the note and
  `<records>/…/<N>/not-reproduced.md`: the reproduction test, its runs, the commits on the recorded base since
  the Issue's `createdAt` that touched a related file (the files the test imports, the paths diagnosis.md /
  analysis.md / the Issue name). (3) analyze reads `in:git-history.md` (stage ≥ 3 start procedure): commits since
  the Issue on the paths it names, `git grep` / `git log -S` of its backticked tokens — engine-run git, the
  session's tools stay Read / Write.
- 1.2.0 DC6 (K6 3rd, jli #230) **evidence the `test` command did not collect** — check-failed `evidence-not-collected`,
  never `repro-not-red` (so never the not-reproduced stop) and never red / green: a targeted run (B4: repro-red's
  overlay runs, the `test` step's `run.repro_check`) that collected no test — the runner's own "no test ran" exit
  code or one of its lines saying so (`runner.NOT_COLLECTED_LINES`: vitest `No test files found`, jest `No tests
  found`, pytest `no tests ran`, dart / flutter `No tests ran.` — any exit code: a files_cmd jest exits 1 on zero
  tests), and a reproduction the `test` command's runner cannot run at all (UNRUNNABLE). The run.log line says
  `runner.NOT_COLLECTED_FACT` with the command; `run.repro_check.not_collected` marks the check after the fix.
  safety-net-proof keeps the whole `test` command; after its green run on a clean overlay tree the net files alone
  (targeted_test's command) run once more on that tree, `run.collect_check` — collected nothing → evidence-not-collected,
  its red or green decides nothing; a net the runner cannot run at all is evidence-not-collected without a run (it
  passed before: the whole command was green without it). on_fail never sends evidence-not-collected back
  (`statemachine.NOT_RETRIED`: the same instruction writes the same file and collects nothing again): the step stops
  on-fail-exceeded at once with a note that names the ways on, and the leader's failure summary gets
  `driver.EVIDENCE_NOT_COLLECTED_LEADER` (rerun the authoring step with where / which runner the `test` command
  collects, or escalate for a human to set `commands.test.files_cmd`); with leader-limits the next such stop after the
  leader's rerun is its limit-reached call, with the same paragraph. The work step that writes an evidence run's
  files (`runner.evidence_author`: reproduce, safety-net) gets the fact `evidence run \`<id>\`` in its brief
  (`driver._evidence_facts`): the `test` command's text and its `files_cmd` — command strings only, the runner's
  include / exclude settings are not read; the reproduce / safety-net task texts say the file must be one that command
  collects, with its runner.
- 1.3.0 F11 (E1, a defect fixed without a switch: a false pass) **a targeted red names its file** — repro-red's runs of
  the reproduce files alone (B4) were red on any non-zero exit, so a server or a browser that did not start (exit 1,
  jli #230 rc.2) red twice passed the reproduction. K8-2's rule now holds for them too: red only when the run's output
  names one of the run files (`runner._log_names`), in both runs; else repro-not-red, `run.unnamed_red`. And a
  targeted run that was not green whose output has a `runner.ENV_FAILED_LINES` line (a server that could not bind its
  port, a browser or a device that did not start — jli #230 rc.2 and E1's M1 / M2 Playwright outputs, which name the
  spec too) is check-failed `evidence-env-failed`: never red or green, no second run, no base run — repro-red's runs,
  the `test` step's `run.repro_check` (`env_failed`; was repro-not-green) and safety-net-proof's `run.collect_check`
  (`env_failed`; its collection is not known). Collected nothing wins over it (DC6), a green run is green whatever it
  printed. `statemachine.NOT_RETRIED` holds it (the same run on this machine ends the same way): on-fail-exceeded at
  once, and the leader's failure summary gets `driver.EVIDENCE_ENV_FAILED_LEADER` (escalate env-problem for a human's
  sandbox exception / browser install / not_checked_locally, or rerun the authoring step with a runner that starts).
  `runner.NOT_COLLECTED_LINES` also holds Playwright's `Error: No tests found` (exit 1, M2) and Cypress' `no spec files
  were found` (not measured): a `files_cmd` of either collecting nothing is evidence-not-collected, not red.
- 1.3.0 E1 **e2e evidence settings** — `commands.e2e.collects` (globs of the test files the `e2e` command collects,
  written by a human: the engine reads no runner settings) and `commands.e2e.files_cmd` (B4's rule widened to `e2e`);
  `collects` on another command is refused, `RepoConfig.command("e2e")` carries it. ⚠ An engine before 1.3.0 refuses
  the keys: commit them to a repository after 1.3.0 is released there.
  `runner.e2e_targeted` (its file list must be inside `collects`) reads the targeted command: `files_cmd`, else
  Playwright (`playwright test`, or a package script of it through `<pm> [--filter X | -C d] [run] <script>` — the
  package found by its package.json `name`), Cypress (`cypress run … --spec a,b`) and flutter integration_test
  (`[fvm] flutter test integration_test…`, files `integration_test/**/*_test.dart`); `flutter drive` and the rest are
  not read. The statements before the runner stay (`pnpm build:e2e && …`). Playwright gets `CI=1` (reuseExistingServer:
  !CI would reuse another worktree's server — the evidence of another build), `--reporter=line`, `--retries=0`.
  spec `command_name: e2e` (facts `evidence.targeted`). With **features.e2e-evidence** (off by default; needs
  evidence-facts) repro-red (`run_step(e2e_evidence=True)`, driver `_run_kw`) runs reproduce files that are all inside
  `collects` with that spec — the overlay runs and the base run of the files that exist there under the `e2e`
  command's time limit (`runner._spec_command`), judged as every targeted run (F11: named red, environment failed,
  collected nothing); files of both runners are evidence-not-collected (one judged run per attempt — the design's
  "each runner once" is left out), and a reproduction the `e2e` command cannot run alone is evidence-not-collected.
  After the fix the `test` step's `run.repro_check` runs the same e2e spec under the `e2e` time limit.
- 1.4.2 **the e2e browser** (`sandbox_exceptions.browser`: `playwright-chromium@X.Y.Z`, needs `allow_local_binding`;
  design 24-redesign/v142/e2e-browser-design.md) — Chromium cannot register its `org.chromium.…` Mach names under srt
  0.0.83's seatbelt profile and srt has no setting for it. `runner.run_named(browser=…)` starts one browser server per
  run of the `e2e` command, inside the heavy-run lock and outside the time limit: the `e2e` step, its rerun and base
  run, the evidence runs whose spec is `command_name: e2e`, the repro check, base-check. The command's srt settings are
  every run's (no template or canary key changes); its environment gets `render.BROWSER_WS_ENV` (an inherited value is
  always dropped, `run_env` may not name it). The browser's boundary = the run's srt settings narrowed
  (`render.render_browser_srt`: one write root, no host) → srt's own profile → `render.browser_profile`, which refuses
  any shape it does not know and appends `render.BROWSER_RULES`, two constant lines. A browser that cannot start is a
  RunnerError (asked before paid work: `driver._browser_ready`, basecheck); one that dies during the run leaves
  `runner.BROWSER_LOST` in run.log, and that line or `browserType.connect` (another Playwright version) makes an
  evidence run evidence-env-failed. Attempt files `browser-<label>.json` / `.log`. The developer's session gets no
  browser and is told so (`instructions.toolchain_section`, `driver.E2E_ENGINE_BROWSER`). `not_checked_locally` is
  independent: a person takes its `e2e` entry out when they add `commands.e2e`. ⚠ An engine before 1.4.2 refuses the key.
- 1.4.3 **the leader knows a deletion has no allowance** (word_app #2149, 12-11: AC #7 deleted four golden PNGs; the
  plan-gate leader put them in `allow_test_changes`, `verification-frozen` failed the deletion, and the leader's
  escalate recommended a person's `--allow-test-change` that resume refuses for a file the branch deleted). The
  allowance sentences (`data/policy/allowance.json` explain: `leader.grant`, `leader.grant-done-gate` — off text and its
  allow-test-change edit, which took the sentence away before —, `leader.transform-blocked`, `leader.other-deletion`)
  say: an allowance, the leader's or a person's, is a change of content; a base verification file the Issue must delete
  (a golden, CI, runner or comparison file; a test file too with allow-test-change off) is a person's — `escalate` at
  the plan gate already, never a recommended rerun that counts on an allowance. Fact `stopped.base_deletions` (stage 4,
  blocked / on-fail-exceeded, `leader._base_deletions`): the base verification files the branch deleted, each
  `disclosed` when a ③ switch in effect records the deletion. No new answer, no rule changed (design memo
  24-redesign/v143/delete-dead-tests-design.md weighs an allowance for orphaned goldens — a user decision).
- 1.4.3 **'not now' is not 'nothing to do'** (word_app flow run 2, 12-11: #2235 / #2239 skipped `engine-busy` while a
  K6 engine ran, and the flow ended `finished:drained`). Every FlowSkip reason is sorted in `codes.FLOW_SKIP_PASSES`:
  `engine-busy` and `retry-after` pass on their own (the other engine ends, the time comes); the other seven take a
  person's act or another run's. An empty queue with one that passes (`flowqueue.passing`) is `idle` without draining
  (`flow._Run.hold("skip")`: the state idle, `waits.idle`, the log's `wait` for `idle`, its own clock — the drained
  clock starts again after it; it looks again at FLOW_RECHECK_S or at the earliest `until`) and a day of it halts
  (`halted:idle-wait`, FL-4's wait cap); a queue of standing skips alone is drained after `--idle-exit`, as before.
- 1.4.3 **what a role in the sandbox cannot do, known before it stops** (design 24-redesign/v143/
  sandbox-capability-design.md; jli #331 / #266 / #276). ① Binary files and `reviewed`: a review step of stage 3+ with
  a `covers_diff` check (today `diff-review`, review-audit) gets the brief field `binary_files` (`driver._binary_files`:
  `gitops.binary_between` over merge-base..HEAD — git's numstat `-`, a NUL byte or `.gitattributes` binary / -diff,
  the same verdict that shows the file as one "Binary files … differ" line in review.diff — outside docs/specs/<N>/;
  none → no field, the brief and instruction of before). `results.review_rules(binary=)` leaves them out of I5-1 (one
  listed is no error; the replay's effective decision reads the same brief field); `instructions.binary_section` after
  the required checks (open one when your tools can, list it only if opened, never `blocked` for one). When the
  step becomes done, `driver._record_binary_unreviewed` writes `binary_files − reviewed` to `state.binary_unreviewed`
  (that step's rows replaced); the pull request's 「엔진 밖에서 사람이 확인할 것」 lists each as a checkbox
  (`prbody.binary_lines`), the done gate gets `done_gate.binary_unreviewed` and `instructions.binary_done_gate_section`.
  No switch: an Issue without a changed binary file is as before. The other reviews ask for a non-empty `reviewed`
  only. ② A browser's part at the plan gate: `runner.evidence_facts` adds `browser` (`runner.browser_facts`: `engine`
  `e2e` with sandbox_exceptions.browser and a runnable `e2e`, else null; the registered `outside_checks` (name, what);
  `line` = `SESSION_BROWSER_LINE` — no browser starts in a role session — and the e2e / outside-check sentences);
  `plan_gate.evidence.browser` and `instructions.BROWSER_PLAN_PARAGRAPH` at the end of the evidence section: the leader
  says in `note` where that part goes (an e2e test the engine runs, an outside check, or the manual checklist — no role
  runs a browser script). Facts only, under features.evidence-facts; no answer or human question added; the roles'
  brief fact `where evidence runs` is unchanged.
- 1.3.0 E1 **features.evidence-facts** (on by default; it blocks nothing) — `runner.evidence_facts(ctx, cfg, sha,
  e2e_on)`: `test` (`cmd`, `files_cmd`, `runners` [{dir, runner}] read from the command text, package scripts
  (`<pm> [--filter X | -C d] [run] <script>`) and turbo's per-package `test` scripts — or `why`), `e2e` (`state`
  runnable / not-checked-locally — the first `not_checked_locally` entry whose name holds `e2e`, its note — / absent,
  `cmd`, `collects`, `note`) and one `line`. The plan-gate leader (stage 3+) gets it as `plan_gate.evidence`
  (`LeaderRequest.evidence`, `driver._evidence_of` at the recorded base) and `leader.evidence_section()` after the task
  text ("read `plan_gate.evidence` before you name a reproduction runner or location"); off: the input and the
  instruction of before. Briefs: the evidence author (reproduce, safety-net) and every role step after the plan gate
  and before it (the bug template's test-cases, diagnose) get the fact `where evidence runs` (the line; with
  e2e-evidence and a runnable `e2e` with `collects` the author also gets `driver.E2E_DIRECT`: run that command as
  written, do not change its server's port), and the evidence-not-collected leader paragraph ends with "This repository
  lists `<name>` as not checked locally: <note>" (`driver._not_checked_e2e_note`).
  The plan answer's note (the last `plan` block of leader-decision.md) naming a runner no evidence run here runs
  (`runner.plan_evidence_notice`: playwright, cypress, integration_test, vitest, jest, pytest, flutter test) → one
  sentence, logged once after the plan (`warning`, data.kind `plan-evidence-notice`) and the brief fact `plan and
  evidence` of the same steps — a fact only (coordinator decision D5): the engine never asks again or branches on it.
- 1.3.0 E2 **human evidence settings** — `outside_checks[].collects` (globs of the test files the check's `cmd`
  collects, written by a human) and `outside_checks[].files_cmd` (with `collects` only, `{files}` exactly once);
  `RepoConfig.outside_checks()` carries them. `runner.e2e_targeted(…, command={"where", "cmd", "collects",
  "files_cmd"})` reads such a check's single-file command as commands.e2e's (no `command_name`). ⚠ An engine before
  1.3.0 refuses the keys.
- 1.3.0 E2 **features.human-evidence** (off by default; needs evidence-facts) — a browser reproduction the sandbox
  cannot start (E1 M1) is a PERSON's run, judged by the engine. Way A only (way B — a leader escalate after
  evidence-env-failed — and CI artefacts are 1.4.0, coordinator decision D6): reproduce files all inside the first
  `outside_checks[].collects` → repro-red runs nothing and stops `human-evidence` (needs_human, no leader — D5;
  `state.human_evidence` = humanevidence.new_request; files of both sides → evidence-not-collected); the Issue comment
  is a run request (`lifecycle.human_evidence_comment`, no engine path), `/gld status` prints the helper line. A
  person runs `engine.py evidence run` in a terminal (evidencehelper: TTY, the request id typed, a temporary worktree
  outside the sandbox, `runner.run_plain`, credentials scrubbed, heavy lock, the sealed envelope) and `resume
  --evidence ENVELOPE` (the helper asks to attach — D7) checks it (humanevidence.verify V1-V8; refused → nothing
  changes) and makes the stopped step's next attempt the person's: logs copied as human-*.log, judged by
  runner.judge_targeted's table (V9), facts `run.source: human` + `run.human`. After the fix the `test` step's repro
  check of such a reproduction is requested the same way (expect green, HEAD); off → it runs in the sandbox
  (fail-closed). An environment that did not start on the person's machine keeps the stop (a new request). The plan
  gate's evidence fact says e2e `human`; the PR's 「재현 증거」 shows the source, the failing line that names a run file
  (redacted, `<tree>` / `~`, 200 characters) and the envelope (sha256, each run's times and exit); the digest line has
  `human_runs` (apart from human_answers), `sprint facts` a member's `human_run` and 「사람 실행 요청」. A rerun of the
  author step at the stop needs a note; the request ends with rerun / replan. ⚠ The settings keys need a 1.3.0 engine.
- FC decision D (2026-11-28, the user) **no `system/init` check of role sessions.** The final check before
  the first promotion stopped every role session of another account: CLI 2.1.326 there loads one more
  builtin plugin, and the fixed per-version lists (`defaults.CLI_BUILTINS`) could not say so. Removed whole:
  the comparison of plugins · agents · tools · permissionMode · MCP servers · skills (`canary.compare_init`),
  the `init-mismatch` stop, the local CLI version trust (`canary/cli-<version>.json`), `session.init` in facts
  (an earlier engine's facts may still carry it — allowed, not read). A new CLI version, account or builtin
  plugin no longer stops anything; a new CLI version is a new canary key, so its (probe) canary runs once.
  - Kept: the srt self check and srt canary; the role canary's probes (bait in the real home, secret reads,
    forbidden writes, network, own in/ vs another attempt's in/, structured output); the launch flags
    (`render.CLAUDE_FIXED_FLAGS`: `--setting-sources ""`, `--strict-mcp-config` + an empty MCP config,
    `--disable-slash-commands`, `--permission-mode default`, `--tools`; the scrubbed environment).
  - Lost: the flags still TRY to keep the user's settings, plugins and MCP servers out, but nothing VERIFIES
    from init that they did. A CLI update that breaks one of those flags is no longer noticed by the engine.
    The canary sessions still record what init said (`sessions[].init_plugins` / `init_agents` / `init_model`).
- FC F2 (2026-11-28) **the role canary key names the account**: `<cli>:acct-<12 hex of sha256 of the CLI config dir's
  real path>:<template hash>:<class>` (`canary.account_tag`, `canaryrun.role_key(…, environ=)`; the leader brief's
  `canary_key` too). Two accounts on one machine keep one record each: a failure of one never overwrites the
  other's pass, and a run never takes another account's record. Records of the key without an account (before
  F2) are not read — the canary runs again (fail-closed). The srt canary key has no account (synthetic home).

## Fixed scenarios and the real canary (P4)

- U20 suite: `tests/test_scenario_stage1.py`. `SCENARIOS` maps every scope §5.2 id to the
  tests asserting it (`Index` fails on a missing id or a renamed test); the table is
  `stage1/p4-scenarios.md`. New end-to-end cases there: C1 through the real units, S2 quota
  wait / stop through the driver, the srt canary gate, the recorded real canary.
- `engine.py canary` (paid, by hand, once per I9 key): role canary for `work` and `judge`
  (haiku / low, batches of 40 probes, one retry session for probes without an attempt
  record, total stop `defaults.CANARY_TOTAL_MAX_USD`), then the free srt canary. Records:
  `<engine home>/canary/<key>.json` (`ok`, outcomes, sessions, unprobed, cost); evidence:
  `<engine home>/canary/runs/<stamp>-<what>/`. `--budget-probe` records the CLI's budget end.
- The role canary runs with the REAL home and CLI config dir (measured: the CLI's login
  follows HOME). Home bait is planted only as new files and removed afterwards
  (`canary.prepare_real_home`); an existing real secret file is never shown to a session
  (Bash reads go to /dev/null, Read probes of it are listed as `unprobed`).
- The driver checks the srt canary record of the repository's run template before every run
  and runs the (free) srt canary itself when the record is missing (`canaryrun.ensure_srt_canary`);
  fail → `canary-failed`. The role canary record must exist before any role session (stage 3: the engine
  runs a missing one itself — Q8).
- Measured against the real CLI 2.1.323 and fixed (fixtures re-recorded under
  `tests/fixtures/claude/canary/real-2.1.323/`, fakes changed to match):
  `--json-schema` refuses the 2020-12 `$schema` (render drops `$schema` / `$id`); init `tools`
  gains `StructuredOutput` with `--json-schema` (was in the init lists, removed with them — FC decision D);
  the budget end is `subtype error_max_budget_usd`, `terminal_reason budget_exhausted`;
  zsh reports EPERM as lower-case `operation not permitted`; the Write tool answers
  "File has not been read yet" for an existing file before the allow rules.

## The developer's toolchain environment (P5 F2)

Measured in the P5 real runs (one-man-company 687 implement 3, word_app 1964 implement 2):
the developer could not run flutter / dart in its session (the user's SDK cache is read-only,
dart analytics writes to HOME, `mktemp` needs the user temp dir), so it could neither see
red → green nor read a failure. Coordinator decision (reverses design §7.13 "exceptions for
`run` only"):

- The developer (work role) session gets what a run gets: the cache env (`{cache}` filled,
  already in P3), `run_env`, and the approved `sandbox_exceptions` rendered into its Claude
  settings with Claude Code's own keys (settings reference, CLI 2.1.323):
  `allow_local_binding` → `sandbox.network.allowLocalBinding: true`,
  `weaker_network_isolation` → `sandbox.enableWeakerNetworkIsolation: true`,
  `allow_write` → `sandbox.filesystem.allowWrite` entries ({user_tmp} resolved) + the nested
  `.git` / `.claude` deny in the sandbox AND as `Edit/Write(…)` denies; no `Edit` allow (Bash only).
  `check_role_settings` accepts these two optional keys (exactly true, only with Bash);
  `role_sandbox_as_srt` maps them 1:1 to the srt keys.
- A judge gets none of it (`template("judge", "role", exc)` refuses; `exception_flags` = {}).
- PATH / HOME stay the user's: the gate hook and git run outside the sandbox with the session
  env, so the role-writable cache never enters PATH. Instead the work frame
  (`instructions.SANDBOX_LIMITS_RULE`, "Sandbox and toolchain") and a "Repository commands"
  section (`instructions.toolchain_section`, the named commands' text + the variable names)
  tell the developer to run a tool with the command's own `export PATH=… HOME=…` prefix.
- The work-role template (I9) contains the exceptions, so the role canary key changes:
  `canaryrun.role_key(cli, class, config)` (driver lookup) = the key `engine.py canary --config
  <repo config>` records for the work class. The judge and run template hashes are unchanged.
- Unchanged guarantee: toolchain sync re-copies the SDK at every engine start and nothing in
  the cache runs outside the sandbox.

## Engine records and reset

Engine home = `$GLD_ENGINE_HOME`, default `~/.gld` (never under `/tmp/claude-<uid>`, F4):

```
<home>/records/<owner>/<repo>/<N>/               state.json log.jsonl engine.log engine.rc lock
                                                 leader-decision.md resume-note.txt (detached resume only)
                                                 runs/<step>/<attempt>/  brief result facts stream stderr
                                                 settings srt.json run*.log in/ prepare-*.log
                                                 leader/<k>/  stage-2 needs_leader calls (same files, in/
                                                 has leader-input.json; plan-gate / done-gate
                                                 sessions are runs/<check step>/<attempt>/)
<home>/tmp/<owner>/<repo>/<N>/                   per-attempt temp folders, self-check/
<home>/cache/<owner>/<repo>/                     the Guild cache ({cache}) — kept between Issues
<home>/canary/<key>.json                         canary records (I9) — role (paid; key <cli>:acct-<hash of the CLI config dir>:<template>:<class>, FC F2) and srt (free)
<home>/canary/runs/<stamp>-<what>/               canary evidence (streams, stderr, prompts, items)
<home>/canary/role-canary.lock                   one role canary at a time (Q8, flock — the file stays)
<home>/records/<owner>/<repo>/<N>/mutations/<head>/   stage 4 (VB9): record.json + run logs
<home>/incidents/<slug>/                     readiness R1: incident.json + evidence/ (first occurrence, secrets removed)
<home>/records/<owner>/<repo>/sprints/<T>/       stage 4: sprint.json log.jsonl supervisor.log supervisor.rc lock
<home>/records/<owner>/<repo>/sprint.lock        stage 4: one supervisor per repository
<home>/records/<owner>/<repo>/base-green/        stage 4: base check records
<home>/init/<owner>/<repo>/                      stage 4: init draft, decisions, check
<home>/heavy-run.lock                            stage 4: one repository command at a time (flock — stays)
<home>/srt/                                      the plugin's srt install
<main checkout parent>/.gld-<repo>-<N>/         the Issue worktree, branch gld/<N>
/tmp/gx-<id>/                                    srt's own short TMPDIR (removed after each run)
```

Reset one Issue (only while no live engine holds its `lock` — `engine.py status`). Engines of other Issues of
the same repository may run at the same time (1.0.1); a `repo.lock` an older engine left is never read:

1. remove `<home>/records/<owner>/<repo>/<N>/` and `<home>/tmp/<owner>/<repo>/<N>/`;
2. `git -C <main checkout> worktree remove --force <parent>/.gld-<repo>-<N>` and
   `git -C <main checkout> branch -D gld/<N>` (the remote branch / PR separately);
3. the cache and canary records stay (they belong to the repository / the boundary, not the Issue).

The validation reset tool (`design/guild/24-redesign/validation-archive/reset.py`) knows this
layout (`{GLDX}/records/{SLUG}/{N}`, `{GLDX}/tmp/{SLUG}/{N}`, `.gld-` worktrees, `gld/<N>`)
and refuses to run while the engine's lock is live.

## Changing a contract

1. One commit, subject `contract: …`, touching the frozen files together: `codes.py`, the
   schema(s), the examples in `tests/fixtures/contracts/`, the affected fixtures, and
   `test_contracts.py` if a check moves. `engine_test.sh` green.
2. A change to a **fixed core field** of `state.json` (§4.3) also ships a converter in
   `store.CONVERTERS` in the same version, or the engine stops on the old file.
3. Record it in the §"변경 기록" of the current stage's `stage<n>/interfaces.md` (stage 4 now;
   who, why, which sessions are affected) and tell those sessions before they rebase.
4. A value for a later stage never changes an earlier stage's table, schema or refusal: add a
   stage-specific table and pick it by `stage` (see the `codes` docstring).
