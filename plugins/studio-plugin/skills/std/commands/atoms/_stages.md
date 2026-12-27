# Stage spine

Status: the stage spine. Entry checks, hashes and routing are implemented by `state.py`; the stage procedures are in
each stage's command document.

```
source → brief → script → verify ─[①]→ cast → tts → audition ─[②]→ board → visual-check ─[③]→ render ─[④a]→ copy ─[④b]→ commit
```

| Stage | Owner | Output | Exit (deterministic checks) |
|---|---|---|---|
| source | source analyst | `source/` (pinned copy) · `source.md` · `source_hash` | `check_scope` · `resolve_assets` |
| brief | content strategist | `brief.md` · `brief_core` · output list | expected length within the format · `state.py record-brief` |
| script | script writer (`next --enter script` prints `clips:` when the repository has a consent record: `::video{gen}` only with `clips: on`) | script (with the default narrator's `cast:` block) · `claims-map.json` | `check_claims --narration` (s2v lint with its length warnings, the targetDuration range, the cast block, claims map, narration, images, `::video{gen}` only with consent and its rules, no `::video{src}`) |
| verify | fact-checker | `verify.draft.json` (kinds `fact` · `link` · `note`; `clips` verdicts for generated videos) → `verify.json` · `verify.md` (written by `check_claims`) | no unsupported or contradicted claim · teaching notes as marked, each with a basis · every generated video `ok` for its prompt · `check_claims` |
| ① | person | approved content | approval record |
| cast | producer / casting director | pronunciation (`pronounce-changes.json`), faces (the cast block is the script's, from ①) | `check_assets --actors` (s2v lint, content hash unchanged, the roster, the readings) |
| tts | producer | audio lock | machine lock (tts) · `check_tts` (failures retried twice, then exempted and shown at ②) |
| audition | producer | `narrator.wav` · `audition.md` | `audition.py` (its check file) |
| ② | person | approved voice and audio (the question shows the sentences played, each exempted line and reading change, and `read:` audition.md) | approval record · `pronounce-approved.json` |
| board | visual director | presentation (the frontmatter's theme · logo · layout · transition, block attributes and cues; `check_assets --look`) · `board.md` · `CREDITS.draft.yaml` → `CREDITS.yaml` (`state.py credit`) | `check_assets --output` (s2v check · content and voice unchanged · every picture usable, unchanged and credited · the brand's look · no `::video` · teaching notes as ① approved) |
| visual-check | producer | stills per output | — (frozen audio, no machine lock) |
| ③ | person | approved presentation (per output) | approval record |
| render | producer | video, subtitles, thumbnail, chapters per output | `--frozen-audio --out-dir`; exit code and file sha per output |
| ④a | person | approved render (per output) | approval record |
| copy | distributor | `<platform>.md` in the `copy:` folder `state.py next` prints · claims-map `copy_excerpts` (fact-checker) | `validate_copy` (platform rules checked by a person · limits · notices · credits · chapters · excerpts) |
| ④b | person | approved copy (per platform) | approval record |
| commit | producer | one commit per language (an internal video: `state.py done`, no commit) | every hash and approval matches · `check_commit` (internal: `done` checks the same, without a commit) |

Every stage calls `state.py next --enter <stage>` on entry: when an upstream hash differs from its
approved value, the flow goes back to the stage that must be redone and never past it.
**Every stage calls `state.py stage-done <stage> [--output o | --platform p]` at its exit** (after its
deterministic checks passed). That records the stage's completion against its section's current
hashes, so the next stage of the section (up to the gate) may be entered even while the gate's
approval is stale; a later change of those hashes makes the record stale again. `stage-done`
records no person's decision (the guard treats it as evidence-free); gates are approved only with
`state.py approve`.

**A person gate**: `state.py shown <video> <gate> [--output o | --platform p]` for every scope as the artifact
is shown (③: `--begin` right before the snapshot and `--end` right after it) → the last `shown`
prints `hash12` → AskUserQuestion whose text starts with `[<video>]` and shows the hash, with the fixed label
`승인 <video> <hash12>` (other options: changes, or `거부 <video> <hash12>` for a source diff) → only on that label,
`state.py approve <video> <gate> --expect <hash12>` once — **alone as your next tool call, in the same turn, right
after the answer — do not wait for the person; never in the same assistant message as the question** (the guard
refuses an approval sent together with its question). Anything changed after showing (upstream included) needs showing again. `source` and `brief` have their own records (the frozen copy,
`record-brief`).
Each person gate is approved only with a fixed answer `승인 <video> <hash12>` (in the repo's language
the label stays this token) to an `AskUserQuestion` that showed `[<video>]`, the artifact and its hash. The hash12
covers the video, the language and the gate, so two videos with the same content still have different labels.
