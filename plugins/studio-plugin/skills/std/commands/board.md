# BOARD

The board stage, visual-check and gate ③, per output of the brief (the steps below say `youtube` — run them for every
output with its name; a 9:16 or 1:1 output's layout is `shorts`, the `--look` line): the visual director decides how
the approved script looks, the person approves each picture's credits, Studio checks every picture, s2v takes stills,
and the person approves them.

Rules: one command per Bash call, literal values (replace every `<…>` before the call), never a variable in command
position. Shared rules: `atoms/_contract.md`. The video id is the first argument of `/std board`.
Run Studio commands exactly as written: no `| head`, `; echo $?`, `2>&1 | …`, variables or `&&` chains (only
`cd <repo> &&`), and read the whole output. Do not repeat a call whose output is already in the conversation. Show
files to the person with `open <path>` only (never `code`, `vim` or another editor).

## board

1. `python3 .claude/studio/scripts/state.py next <video> --enter board --output youtube` — exit 3: go to the stage it
   names.
   - **Clips** (only when the script has a `::video{gen=…}` block an output shows; at the first output — for the
     others, skip when `clip-status` says `all recorded`). Only with the repository's consent to AI video clips
     (`/std config`).
     - Status: `python3 .claude/studio/scripts/state.py clip-status <video>` prints one line per pick key
       (`recorded`, `need-pick`, `need-build`, `failed`), `ready:`, `busy:` and, when keys need a build, the
       minutes, `studio-run:` and `command:`. A picked clip made with another model revision than the consent names
       shows `need-pick` with `made with another model revision — redo or keep the fallback` (the video commit
       would refuse it). Exit 3: clips are off or the consent is stale — tell the person the
       reason it prints; `/std config` consents (again).
     - A build: `busy:` not free → `state.py hold <video> lock --kind <gen|tts> --reason "<the busy line>"` and stop.
       `ready: no` → tell the person the reason (a machine that cannot make clips keeps the fallback). A `setup:`
       line: the model is not set up — ask the person to run that command in their own terminal (about 46 GB; s2v's
       README "AI video clips" says how to accept the model license and log in) and stop (`/std resume` comes back
       here); never run it yourself. `studio-run: yes` → ask "[<video>] <N> clips, <M> candidates,
       about <X> minutes — stops if this session closes (finished candidates stay)" with "Studio가 지금 실행",
       "내 터미널에서 실행", "생성 없이 대체 화면"; `studio-run: no` → the person's terminal (show `command:`).
       Studio runs `python3 .claude/studio/scripts/lock.py run --kind gen -- <the command: line>` with
       `run_in_background`; exit 73 → `hold <video> lock --kind gen --reason "<s2v's busy line>"`; 76 → tell the
       person the disk is low (s2v stops below 12 GB free; finished candidates stay) and stop; lock.py exit 2 (not
       Studio's form of the line) or 3 (no consent): tell the person and stop. The person's terminal: show the command and stop (`/std resume` comes back here).
     - Who is asked: every key that is not `recorded`, except a `need-build` key whose build runs now (ask after it).
       A round closed in a terminal with nothing to pick shows `need-pick`, not `need-build`: the person chooses
       (redo or keep the fallback), so nothing is built unasked.
       Show `node <s2v>/packages/cli/dist/main.js clip review <script> --no-open --no-commands`'s `review:` page
       with `open <path>` and say the pick is this question's answer. Then
       `python3 .claude/studio/scripts/state.py clip-pick-preview <video> <key8>` (add `--no-build` when the person
       chose no generation or `ready: no`) prints `hash12`, the `question` block and `options:`. Ask with
       AskUserQuestion: the question is the block pasted unchanged, the options exactly those labels. A
       `then, after 다른 선택 …` line: if the person answers `다른 선택`, ask again with the same block and the
       options it lists (no command for `다른 선택`). Several keys in one AskUserQuestion: run every `clip-pick`
       answered with a label first, then the second questions. A candidate made by another model revision is left
       out of the options (a `후보 … 다른 모델 revision` line says so): redo or keep the fallback.
     - The answer: alone as your next tool call after it,
       `python3 .claude/studio/scripts/state.py clip-pick <video> <key8> <keep|rN-n|redo|fallback> --expect <h12>`
       (`그대로` → keep, `고르기 … rN-n` → rN-n, `다시 만들기` → redo, `대체 유지` → fallback). Exit 1 "not what
       the question showed": preview and ask again. `redo` → back to Status for the new round. A prompt edit
       changes a clip's key: board's check then asks for `state.py credit-prune <video>`, which removes the old
       key's credit and pick record (exit 3 when an s2v older than 0.18.0 cannot tell what is shown). Never run
       `s2v clip pick`, `unpick` or `redo` yourself.
2. Spawn the visual director (`std-visual-director`) with the script, `work/assets.json`, `work/source.md`,
   `.claude/studio/brand.json` and the `picture:` lines of `work/brief.md` (captures the person asked for: the
   director takes each into the `::image` block the writer placed for it, below). It changes only how the script looks — the frontmatter's `theme`, `logo`,
   `outputs.youtube.layout` and `transition`, and the attributes and cues of the blocks already there (never on a
   teaching-note block) — and writes
   `work/<lang>/board.md` (ending with `## Applied`) and `CREDITS.draft.yaml` (JSON). The spawn prompt gives it two
   exact commands (a third for board captures, below), which it runs itself:
   `python3 "<<SKILL_DIR>>/scripts/setup.py" doc s2v-syntax` (s2v's script syntax) and `python3 .claude/studio/scripts/check_assets.py <video> --look --output youtube` (the brand's lines to
   apply: the accent, the brand logo, the layout). `--look` exit 1: brand.json or its logo is not usable or not
   committed — tell the person (a brand change is a harness commit: `/std config`).
   - **Board captures** (optional): a picture of a web page may take the place of the picture of an `::image` block
     already there (its `src` only — never a new block). The spawn prompt gives the director a third exact command
     form, `python3 .claude/studio/scripts/capture.py shot <video> <name> --url <https url>` (optionally
     `--selector <css>` for one element of the page and `--width`/`--height` from 320 to 4096), which it runs once per
     picture with literal values: `<name>` is lowercase letters, digits and `-`, and the picture is
     `assets/capture-<name>.png` (the `src` to use). The page must be on one of `public_domains` (a public video may
     also use the third-party pages of `capture.hosts`); the address has no query or fragment and is the final one (a
     redirect to another host, even `www.`, is not usable). Exit 1: not usable (the reason is printed; an earlier
     picture of that name is gone, so the block keeps its old `src`); exit 3: refused by the host lists or the
     internal overlay — leave that picture as it was; exit 4: the internal overlay is missing (tell the person:
     `/std config`). The director lists each capture in `board.md` under
     `## Captures` (name, address, scene, why) and reports the `blocked: <host>` lines: ask the person whether to add
     each host to `capture.allow_hosts` (`/std config`), then the director captures again. A `warning:` line (the page
     did not settle) and the `floor:` line come back in the ③ question.
3. **Credits** — for every picture the script shows, the brand logo included:
   - `python3 .claude/studio/scripts/state.py credit-preview <video> <script_src>` prints eight `key=value` lines
     (ten for a board capture: its `source` and `captured_at` come from the capture, never from the draft),
     `label 출처 <video> <h12>` and the `question` block (`[<video>] 출처 — <script_src> · hash <h12>` and those
     lines, up to `end of question`) (exit 1: fix the draft as it says). A capture taken again is a new picture: its
     credit is asked again.
   - Ask with AskUserQuestion (at most 4 pictures per call, one question each): the question is **the block pasted
     unchanged** — never retype a line (the guard compares each character); options `출처 <video> <h12>` and
     "고칠 곳이 있다". Then, alone as your next tool call, in the same turn, right after the answer — do not wait for the
     person; never in the same assistant message as the question — run
     `python3 .claude/studio/scripts/state.py credit <video> <script_src> --expect <h12>`. Exit 6 with
     `fields-not-shown`: the question missed the line it names — run `credit-preview` again and ask again with the
     block.
   - "이전 승인 <v>" means another video approved the same entry: ask anyway (every video records its own).
   - A picked clip's path is `clips/<key>.mp4`: its entry is Studio's — run `credit-preview` with that path (no draft
     item for it). Exit 1 for a clip made by another model revision than this machine's s2v pins: redo it or keep
     the fallback (the clip step).
4. `python3 .claude/studio/scripts/check_assets.py <video> --output youtube` — s2v check, content and voice unchanged
   since ②, every picture usable, unchanged and credited (a third-party or unknown image needs `public_ok: true` and
   a license), the brand's look: brand.json committed, `theme.accent` the brand's, the brand logo, no presenter
   layout without character art, no `::video`, and the teaching-note blocks as ① approved them (a cue or attribute
   on one: the director takes it off). Exit 1: fix what it lists (a changed entry needs `credit` again); a look problem is
   fixed in the frontmatter by the visual director (the `--look` lines) and the check runs again — no stage change.
   - A `no-visual` failure (a scene that shows only the background), `svg-color` or `chart-pie-total` (the drawing's
     or the chart's content), or any fix that needs a block added or removed (a dropped image too), is not fixed at
     board: blocks are in the content hash. Stop and go back to the script
     stage: run `/std script <video>` again (`python3 .claude/studio/scripts/state.py next <video> --enter script`);
     tell the writer to add, remove or change only that block (for `svg-color`: give its shapes `var(--s2v-…)`
     colors) and keep the rest of the script as it is — narration, cast, readings and presentation attributes, the
     cues included; no rewrite. A cue that no longer fits after that change (`reveal-no-cue`, `reveal-unreached`,
     `svg-part`: information at script and cast) is fixed here at board. Then verify → ① → the cast check (`check_assets.py <video>
     --actors`, whose s2v lint fails on `no-visual` too) → tts with `check_tts.py` (unchanged sentences reuse their
     audio) → ②, and board again.
5. `python3 .claude/studio/scripts/state.py stage-done <video> board --output youtube`.

## visual-check

1. `python3 .claude/studio/scripts/state.py next <video> --enter visual-check --output youtube`.
2. `python3 .claude/studio/scripts/run_s2v.py snapshot <video> --output youtube` — it records `shown 3 --begin`, takes
   the stills and records `--end` (exit 1 "changed during the snapshot": run it again).
3. `python3 .claude/studio/scripts/state.py stage-done <video> visual-check --output youtube`.

## Gate ③

1. External audit (public videos — `scope: public` in `state.py next`; none for `scope: internal`): as in
   `setup.py doc verify` step 5, with the contact sheet, the stills and every board capture the script uses
   (`assets/capture-<name>.png`).
2. Show the contact sheet and the stills that need a closer look, by file name — never the stills folder (the guard
   refuses `open <folder>`); board captures and other pictures of the repository from copies
   (`python3 "<<SKILL_DIR>>/scripts/setup.py" show-copy <path>…`, then `open` the printed copies: they are bound by
   their bytes, and a viewer may save what it opens). The last `shown 3 … --end` (printed by the snapshot) printed
   `hash12 <h12>` and the `question` block: `[<video>] ③ 정지 화면 — <stills folder> · hash <h12>`, then one
   `화면 캡처 <name>: <address> · png <sha12> · <floor>` line per board capture the script uses (with a warning when
   the page did not settle and the count of blocked hosts), then — when the output shows a picked AI clip — one
   `AI 클립 ③: clips/<key>.mp4 · <clip ids>` line per clip and `스틸은 클립의 한 프레임이다 — 클립 자체는 고르기에서
   봤다`, up to `end of question`. `approve` refuses an answer
   whose question lacks one of those lines (`gate-lines-not-shown`: paste the block again). With several outputs, the
   snapshot of each but the last prints `shown <output> (other scopes not shown yet)`; the last prints `hash12` and
   the block with every output's capture lines — one question and one `approve` (with any output) approve every
   output. The block's first line names only the last output's stills folder: after the block, name every output's
   stills folder in the question.
3. Ask with AskUserQuestion: the question is **the block pasted unchanged**, then the auditor's findings (quote file
   paths rather than retyping long Japanese terms); options `승인 <video> <h12>` and "고칠 곳이 있다". Then, alone as your next tool call, in the same turn, right after the answer —
   do not wait for the person; never in the same assistant message as the question — run
   `python3 .claude/studio/scripts/state.py approve <video> 3 --expect <h12> --output youtube`.
4. "고칠 곳이 있다": back to board with the person's notes.

Replacing an image after ③ sends the work back to board (② stays: the audio did not change); so does taking a board
capture the script uses again, and the video commit refuses a capture whose bytes ③ did not approve.

<!-- studio:guard-refusal -->
> **When the guard refuses something (INV9)**: stop. Do not reach the same effect another way
> (another command, a script, editing the file directly, removing environment markers, retrying
> with different flags). Tell the user what was refused and why, and ask how to proceed.
> Exception: when the refusal itself says 'This is not a stop', do what it says — that is not
> reaching the same effect another way.
<!-- /studio:guard-refusal -->
