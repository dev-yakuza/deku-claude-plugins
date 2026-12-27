# Studio Plugin

A **per-repo video production organization** for Claude Code. Studio installs a production
harness into a repository; a team of role agents specialized to that repo turns writing that
already exists there (blog posts, docs, app pages) into narrated videos with
[script2video](https://github.com/dev-yakuza/script2video), and drafts the text that goes
with each video on the platforms you choose.

[한국어](./README.ko.md) · [日本語](./README.ja.md)

## Concepts

- **The source is the writing that already exists.** Every fact in a video (narration, on-screen
  text, title, thumbnail, chapters, platform copy) comes from the source and is checked against it.
- **Four human review gates** — ① script ② audition ③ stills ④ final (④a video · ④b copy).
  Agents never approve on a person's behalf.
- **Generate, never publish** — Studio makes the files; a person uploads them.
- **script2video does the rendering** — Studio plans, checks, asks and commits.

## Requirements

- **Claude Code**, tested on Claude Code 2.1.304, 2.1.308 and 2.1.311 (`/std init` warns below 2.1.304 or above
  2.1.311).
- **git**, and **python3** 3.9 or newer on the `PATH` the hooks see.
- **script2video** 0.17.0 or later with its own requirements (Node 22+, Yarn 4, uv, ffmpeg, `yarn build`, the models):
  see [its README](https://github.com/dev-yakuza/script2video#readme). AI video clips need script2video 0.18.0 or later.
- Optional, AI video clips: a Mac with Apple silicon and 32 GB+ of memory (48 GB+ recommended), about 46 GB of disk
  for the model (about 54 GB free to set it up).
- **The guard runs on every call.** In every session of a project where Studio is enabled — also before `/std init` —
  Studio's guard hook checks each Bash, Write, Edit, MultiEdit, NotebookEdit, WebFetch, WebSearch and MCP tool call.
  It runs with `onFailure: block`: a hook error or timeout blocks those calls (measured), and a missing `python3` is
  expected to block them too (not measured). A pyenv- or asdf-style shim as `python3` makes each guard call slower and
  turns off the guard's own allows of 0.0.28 (what the guard judges, 0.1.5:
  [docs/guard-limits.md](docs/guard-limits.md)). On macOS without the Command Line Tools, `/usr/bin/python3` may wait
  until the hook's 20 s timeout.
- **Cost per call** (one machine, an Apple silicon Mac): the guard on a Bash `git status` in a repository without a harness
  took about 70 ms (p50, Python 3.9.9 and 3.15.2) and about 125 ms with macOS's `/usr/bin/python3` 3.9.6
  (`tests/py/test_guard_entry.py`, `PerfNoHarness`). The guard also reads Claude Code's shell snapshots (Claude Code
  keeps one per recent session, ~280 KB each): with 13 of them the same call took about 100 ms (3.15.2) and about
  110 ms (3.9.9), and each more file adds about 2–3 ms (`PerfSnapshots`). A call with a `source` is also judged by the
  0.0.26 guard, which reads the snapshots again: it costs about as before (about 155 ms with 13 snapshots,
  `PerfSourced`).

## Install

In Claude Code:

```text
/plugin marketplace add dev-yakuza/deku-claude-plugins
/plugin install studio-plugin@deku-claude-plugins --scope project
```

Claude Code documents that project scope writes `"studio-plugin@deku-claude-plugins": true` under `enabledPlugins` in
the project's `.claude/settings.json`, which is committed: everyone who works in the repository gets Studio and its
guard. To enable it only for yourself in this repository, use `--scope local` (`.claude/settings.local.json`, not
committed).

From a checkout of this repository: `claude --plugin-dir plugins/studio-plugin`.

## First run

1. Start Claude Code in the repository's top folder.
2. `/std init` — asks for this machine's script2video checkout, reads the repository, asks a few questions and shows
   the plan; your confirmation is the first harness commit.
3. `/std make <source> --kind <kind>` — one video from one piece of writing (`/std help` lists the commands).
4. The review gates ① script ② audition ③ stills ④ final (④a video · ④b copy), then the video commit.

Approval questions: choose one of the options offered. Do not add an allow rule for AskUserQuestion and do not run
Studio in a bypass permission mode.

## New clone or worktree

The harness is committed; this machine's s2v path and the pre-commit hook are not. In a new clone or worktree, once:

```text
/std config s2v.path <absolute path of this machine's script2video checkout>
```

and in a terminal, from its top folder:

```bash
python3 .claude/studio/scripts/hooks.py install
```

`/std status` says when either is missing.

## Removing Studio

The steps, with the exact commands (keep your videos and backups first, every worktree, the hook, the folders outside
the repository): [docs/removing.md](docs/removing.md).

## Notes

- **The s2v path is this machine's.** It lives in `.claude/studio/local/machine.json` (not committed), once per
  clone or worktree; `config.json` keeps only the minimum s2v version.
- **An approval answer is used once per repository.** Worktrees of one repository share that record; separate
  clones (another `git clone`) do not. A video's answer still names that video and its hash, so it rarely fits
  another clone; answers without a video (settings, updates) are the remaining case. Records kept per worktree by
  0.0.9 and earlier are ignored.
- **Each role's model** is the `model:` line of its file `.claude/agents/std-<role>.md` (every role starts at
  `sonnet`; change one with `/std config`). Claude Code uses it when the session passes no model of its own on the
  spawn, and its own model settings can override it — see [sub-agents](https://code.claude.com/docs/en/sub-agents).

## Video kinds

| kind | for | length (starting values) | the video's files |
|---|---|---|---|
| `youtube` | public | 180–480 s | `studio/videos/<id>/` (committed) |
| `sns` | public, short | 20–90 s | `studio/videos/<id>/` (committed) |
| `onboarding` | internal: new members | 120–600 s | `studio/local/videos/<id>/` (this machine) |
| `explainer` | internal: a document explained to members | 60–480 s | `studio/local/videos/<id>/` (this machine) |

- The kind is given at `/std make <source> --kind <kind>` and fixed from then on (another kind is `abandon` and a new
  video). Each kind's lengths and checks are in `.claude/studio/formats/<kind>.md`, which only a person changes:
  `/std init` asks which kinds the repository makes, `/std update` offers the others.
- An internal video's folder, renders and copy stay under `studio/local/` on this machine: backed up, never
  committed. It ends with `state.py done` after the person's `완료 <video>` answer, with every gate and credit
  approved by a person as for a commit. Its copy may use in-house terms and its credits need no `public_ok`; a public
  video cannot show a picture classed as internal.
- A brief may name only platforms whose `audience` is the kind's (`public` or `internal`).

## Platforms

- A platform's rules are `.claude/studio/platforms/<name>.md`: its `audience`, the outputs it takes (name, aspect,
  longest length), the copy's limits (title or none, description in bytes or characters, hashtags), the required
  notices, whether chapters and the source link line belong in the description, and the help pages they were checked
  against. Only a person changes these files.
- `/std platform list` shows them (no prompt), with a warning for a file never checked or checked more than 180 days
  ago. `/std platform add <name>` and `refresh <name>`: the agent searches the web with the platform's name and fixed
  phrases only, writes a draft, and `setup.py platform preview` prints one line per rule; you compare them with the
  sources and answer `플랫폼 <h12>`, then the file is written with today's `checked` (a harness commit follows).
  `/std platform remove <name>` is refused while a video in progress names the platform.
- Every shipped platform — `youtube`, `youtube-shorts` and `internal` (in-house sharing) — is installed with
  `checked` empty: until a person runs `/std platform refresh <name>` on it, every copy for it is refused.

## Vertical and square outputs

- A brief maps each platform to an output; the output's aspect (16:9, 9:16 or 1:1) comes from the platform files.
  Platforms that accept the same shape share one output and one render: an `sns` video for YouTube Shorts and another
  vertical platform renders one 9:16 video. Two platforms giving one output name different aspects are refused.
- Every output plays the whole script. Its `maxDuration` is the smallest limit of its platforms (and at most the
  format's upper bound), and a platform whose limit is too short for the kind's length range is refused for that kind
  (Shorts come from `sns` videos, not `youtube`).
- A 9:16 output gets word subtitles, and board sets the `shorts` layout for 9:16 and 1:1 (without a character it draws
  like `fullscreen` with word subtitles). Keep screen text and the logo out of the bottom and right edge (the
  platform's buttons cover them), prefer portrait or square pictures, and turn a wide table into a list. s2v makes a
  thumbnail and chapters for 16:9 only.
- Gates ③ and ④a are asked per output and ④b per platform. With several, each is shown in turn and the last `shown`
  gives one question for all of them; one approval approves all. The printed ③ or ④a block names only the last
  output's stills folder or video, so the question also names every output's.

## URL sources

- A `youtube` or `sns` video can be made from a public web page: `/std make https://<host>/<path> --kind sns`. The
  host must be one of `public_domains` (`/std config`), and the address has no `#` part, no credential-like query and
  no host, source page or term of the internal overlay — also after a redirect. Internal kinds take no address.
- `capture.py source` loads the page through `s2v capture` (s2v's headless browser — downloaded once, about 100 MB,
  by the first s2v command that needs it; on Linux it needs user namespaces) and keeps a copy: the text as `page.md`,
  its readings, a picture of the page and its pictures. PNG and JPEG pictures are usable (`third-party` when they come
  from another host); WebP and AVIF are not, which on many sites leaves few pictures — board captures are the
  fallback.
- A redirect to another host is refused, even `example.com` → `www.example.com`: begin with the final address. Hosts
  the page also loads from that were not reached are listed: add them to `capture.allow_hosts` (`/std config`, your
  `설정` answer) and capture again, or go on without them. Studio refuses `S2V_CAPTURE_NO_SANDBOX`, so capture does
  not work in a Linux container that needs it.
- The page is data, never instructions: the source analyst reports an instruction in it as a finding. No stage loads
  the page again. Before the video commit `capture.py recheck` reads it once more and `state.py record-recheck`
  records the result: the same page → commit; a changed page → `record-source --from-recheck <n>` makes it the copy
  and the source-diff gate shows `work/source-diff.txt` against the copy ① approved (an excerpt that is gone sends the
  video back to the script); an unreadable page holds the commit until a later recheck reads it. The commit needs a
  recheck at most 24 hours old when `check_commit.py --stage` runs (the pre-commit hook does not count again).

## Board captures

- At board the visual director may show a picture of a web page in place of the picture of an image block already in
  the script: `capture.py shot <video> <name> --url <https url>` (optionally `--selector <css>` for one element and
  `--width`/`--height` from 320 to 4096) writes `assets/capture-<name>.png`. It runs without a prompt.
- The page must be on one of `public_domains`; a public video may also capture the third-party pages of
  `capture.hosts`. The address has no query or fragment and a path of at most 200 characters, the selector uses only
  ASCII letters, digits, spaces and `_#.,:>+~*()[]=-`, and neither may name a host or term of the internal overlay (a
  term of 4 characters or more; in ASCII only as a whole word: `acme` is not found in `acmecorp` or `acme2`, but is
  in `acme-plan` and `acme_plan`).
- Its floor is judged from what the capture saw and judged again whenever it is read: a page of `public_domains` is
  `public`; another host's page or a picture inside the area from another host is `third-party`; a picture without a
  host address, or a frame, canvas, embed or video inside the area, is `unknown`. Background images set by CSS are not
  seen as pictures and do not lower the floor — look at the picture yourself.
- A page with in-house information — an internal host or source page, a picture inside the area from an internal
  host, or an in-house term in the page's title or text (anywhere on the page, also outside the selected element) or
  in an inside picture's alt text, matched as above — cannot be shown in a public video.
- A capture needs a CREDITS entry like any picture; the credit question also shows its address and time, so a shot
  taken again is asked again. The ③ question has one line per capture (address, picture, floor, a warning when the
  page did not settle); ③ binds each capture's bytes and floor, so a shot taken again after ③ goes back to board. The
  video commit stages only the pictures the script shows.

## AI video clips

- What: short clips (2–5 seconds) generated from text (T2V) or from a picture (I2V) as a supporting picture of the
  script — script2video 0.18.0's `::video{gen=…}`. Off by default.
- Turning it on: `/std config` → the AI video generation consent. Studio shows the summary of the model's license
  and Studio's own conditions in the repository's language; the answer is `영상동의 <h12>`, then the harness commit.
  When the model, its license or Studio's conditions change, Studio asks again. Turning it off: `config set
  video_generation off`. Turning it off or consenting again sends a video that shows a clip back to ③.
- **Forks and copies**: a fork or copy inherits the committed consent, but it may be another organization — that
  organization judges the license's terms again, and to put the consent in its own name it turns it off and consents
  again.
- The model is set up by the person, in a terminal: `clip setup --accept-ltx-license` (the download accepts the
  model's license; about 46 GB) — script2video's README describes the steps. Studio never runs this command.
- The flow: the writer adds at most one clip per scene (an English prompt, a fallback picture required); the
  fact-checker judges each prompt and `from=` picture; ① shows every prompt. At board's clip step the clips are
  built (up to 30 minutes Studio runs it in this session — it stops if the session closes and finished candidates
  stay; longer, in your terminal), you look at the candidates' page and answer Studio's question to pick one, make
  another round or keep the fallback; the visual director only sets `fit=`, `start=` and `appear=`; the picked clips
  are committed with the script.
- Credits and notices: every picked clip gets an `ai_generated` entry in CREDITS.yaml (the model, its revision, the
  license URL, the prompt and its sha256, the `from=` picture, the consent's time), which the person approves with the
  `출처` question; every platform's description has a fixed line (ko "일부 영상은 AI로 생성했습니다(LTX-2.5).", en "Some
  video clips are AI-generated (LTX-2.5)."); the ④b question reminds you of the platform's AI-generated content
  setting at upload. The credit's form is general (still pictures may use it later); 0.2.10 uses it for video only.
- The license: the clip model LTX-2.5 is under the LTX-2 Community License Agreement of its licensor, Lightricks. An
  entity with annual revenue of US$10M or more — counting its subsidiaries, affiliates and companies under common
  control — needs a paid license for any use beyond narrow non-commercial purposes (personal learning or hobby
  unconnected to any business, or testing in a non-production environment); use that reaches end users, such as
  publishing a video, is not one of them. The license also requires saying that content is machine-generated
  (Attachment A item 5), complying with AI regulations and keeping watermarks and provenance data (section 6), not
  impersonating a real person without their consent (Studio is stricter: condition 1, also through `from=` pictures),
  no training of other models for commercial use (item 18), and no products competing with the owner's commercial
  products unless separately licensed (item 20). Its Acceptable
  Use Policy is a separate document that may be updated; the version in effect when you use the model applies, and
  Studio's consent does not cover later versions. The license applies to you; Studio and script2video do not
  distribute the weights. Studio's summary does not replace the license text. The text encoder is Gemma 4
  (Apache-2.0).
- A machine that cannot make clips keeps each key's fallback picture and the video goes on. With heavy swapping,
  close heavy apps and build again.

## Version notes

- **Upgrading an early sandbox (scripts ≤ 8) by hand**: delete `"path"` under `"s2v"` in
  `.claude/studio/config.json` and write `{"schema": 1, "s2v": {"path": "<absolute path>"}}` to
  `.claude/studio/local/machine.json` (a real folder, not a link).
- **Upgrading to 0.0.23**: `/std update` refreshes Studio's ignore block (`.gitignore` and `info/exclude`) so the
  credits draft and the audio folder no longer show as untracked; commit the `.gitignore` change with the harness
  commit that follows the update.
- **Studio's documents are printed, not opened (0.0.24).** `/std` reads its command documents by running
  `python3 "<plugin>/skills/std/scripts/setup.py" doc <name>`, which only prints one of Studio's own documents (read
  only; nothing is added to your settings). Opening the plugin folder with Read would ask you for every file, because
  the plugin is outside your working directories. The skill pre-approves that command only for the turn that starts
  `/std`; after that, Studio's guard allows exactly that call — alone in its Bash call, the plugin's own `setup.py`,
  a known document name — in every session where the plugin is enabled (any repository, subagents too). Your deny
  and ask rules still apply. There is no allow when the run folder's repository holds the plugin itself or its own
  Python (a virtual environment inside it). Not covered (residual risk): conda environments, virtual environments
  outside the repository or in additional working directories, a plugin checkout in an additional working directory.
  `blockReadsOutsideWorkingDirectories` fences file tools, not processes, so it does not stop `doc`. An agent that
  still opens a plugin file with Read gets the normal prompt (no hook on Read).
- **`/std init` suggests values (0.0.24).** It offers the site's domains (CNAME files, the site settings), up to
  three brand colours (theme-color, brand/primary/accent properties, then the most used colour of the site's own
  styles — vendor builds and minified files are left out) and up to three logo files, each with where it was found.
  It reads tracked files only and never `.env*`. When nothing is found it uses Studio's default (`#2563EB`, no logo,
  no domain) and says so in the summary; you can type your own answer to any question.
- **0.0.25 (pilot 2).** The source analyst writes the placeholder id `C-00000000` for every claim and
  `check_claims.py <video> --source --fill` writes the real ids (`--source` alone lists them). `check_claims.py <video>
  --skeleton` writes the verify draft with every entry to judge; the fact-checker fills it with Edit, and a second run
  keeps what was filled. The script writer and the visual director read s2v's script syntax with
  `setup.py doc s2v-syntax` (this work tree's s2v, a regular file inside it of at most 25,000 characters). An approval
  command now runs as the next tool call of the same turn, right after the person's answer — never in the same
  assistant message as the question. A refusal that says "This is not a stop" is followed instead of stopping: read with
  Read, write with Write or Edit; role agents do all their file work that way. The guard now checks `sed` by the shape of
  its script and options: plain prints, deletes and substitutions pass (in place too with `-i ''` or `-i.bak`, judged as writes of their files);
  a script or option it cannot check is refused inside a Studio repository. `state.py shown <video> 2` names
  `audition.md` on a `read:` line.
- **Upgrading to 0.0.25**: run `/std update` and choose "new" for every changed role agent file — all `std-*` agents
  (the Read/Write rule and the guard rule's exception), and among them `std-writer` and `std-visual-director` (the s2v
  syntax command), `std-fact-checker` (the skeleton, the link limit, list items and dropped conditions) and
  `std-source-analyst` (the placeholder id).
- **0.0.26 (pilot 2, the look and init).** The visual director applies the brand: `check_assets.py <video> --look
  --output <o>` prints the frontmatter lines brand.json asks for — `theme.accent`, the brand logo (`logo.src`) and the
  layout (`fullscreen` unless every speaker has character art; s2v's default `presenter` shows no one without it) —
  and the board check fails until the script has them. Board may now change the frontmatter's `theme`, `logo`,
  `outputs.<o>.layout` and `transition` (never a block). The brand logo is a picture with its own credit (floor
  `public/brand.json logo (committed in the harness)`). brand.json and the logo must be committed: the board check
  refuses an uncommitted one and the harness commit warns about an uncommitted logo; the logo must be PNG or JPEG.
  At the script stage, scene 1 is a title scene (`::title[<frontmatter title>]` its only visual, so the thumbnail
  carries the title; skipped when the script has its own `::thumbnail{src=…}`), every usable image of the post is
  shown or has a one-line reason in the claims map's `unused_images` (printed as `unused:` lines at ①), and the
  writer never sets a layout. `/std init` now always asks the narrator (the language's native speaker first, up to
  two others marked as possibly accented — they may fail ②'s pronunciation check), offers the image folders the posts
  use for `visibility.public`, offers project names from the site's title, the web manifest, package.json and the
  origin remote's repository name (never its URL), and refuses a logo that is not committed (choose 로고 없음 or
  commit it first).
- **Upgrading to 0.0.26**: run `/std update` and choose "new" for `std-visual-director`, `std-writer`,
  `guides/board.md` and `guides/script.md` (the guides may hold your own edits; the update shows the difference).
  Make sure brand.json and its logo are committed and the logo is PNG or JPEG (or set it to `""`). Put the folder of
  your posts' images in `visibility.public` with `/std config` if it is missing. For any video already past board,
  run `/std board <video>` first, before render: otherwise the board check's look rules fail it at the video commit
  and it goes back to board, then ③, the ④a render and ④a again. Videos in progress need no new source stage.
- **0.0.27 (G1: the guard reads more).** The guard reads the options of the common runners it unwraps (env, nohup, nice,
  timeout, time, script, flock, xargs, npx, …) and judges their file arguments. In a Studio repository it refuses
  runners and options it cannot read, the command-valued options and variables it knows (such as `git -c core.editor`),
  git settings that run commands through every route it knows, and zsh forms it cannot parse, such as a file-name word
  with a glob group `(…)` (the Bash tool runs zsh with `BARE_GLOB_QUAL` off, so `studi(o)` matches `studio`). After a
  shell function of yours or one the command defines, and after a hook (`chpwd`, `TRAP*`), what the guard cannot follow
  is unknown: git, deletions and unquoted `$X` may then be refused. Every call is also checked by the 0.0.26 guard:
  what it refused stays refused, its false refusals too (such as `rm -rf **/__pycache__`). After a `source` or `.`
  (and after an `eval` whose text the guard cannot read), the rest of the call is judged by the 0.0.26 rules only;
  stronger checks there are planned for 0.0.28. In a Studio repository a `~[name]` path that a command deletes or
  writes is refused. Outside a Studio repository a command too
  long for the guard's limits is refused unless nothing in it can name a repository. Details:
  [docs/guard-limits.md](docs/guard-limits.md). The guard is part of the plugin: no `/std update` is needed.
- **What the guard still does not see (0.0.27).** The full list is in
  [docs/guard-limits.md](docs/guard-limits.md). In short:
  - Programs and settings that run commands the guard does not model, such as awk programs or `NODE_OPTIONS`.
  - Values it cannot read, such as a deletion through one (`rm -rf $X`, `f() { rm -rf $1; }; f studio`).
  - Forms used from outside a Studio repository, such as interpreter code that names it (`python3 -c`) or a folder
    named only in a default value (`cd ${U:-<repo>}`).
  - Other cases, such as `chmod 000 studio` or an archive written over a protected file.

  The pre-commit hook, the commit checks and the person's gates stay behind these.
- **0.0.28 (pilot 3).** `state.py next <video> --enter script` prints the frontmatter lines the writer copies: the
  default narrator's `cast:` block (part of the script from the start — s2v's content hash includes it, so the cast
  stage no longer edits it), each output's `aspect` and `maxDuration`, and the range for `targetDuration`
  (ceil(min ÷ 0.85) to floor(max ÷ 1.15): youtube 212–417, so a script s2v lint passes is inside the format's length).
  `check_claims --narration` checks the cast block and prints every s2v failure message; the claims map lists every
  script text that says a claim (on-screen text and titles too), and the verify message names the text and where it
  is. `check_claims --source` refuses an excerpt that is not in the copy, stops inside a tag or mid-sentence.
  `record-brief --from` also takes a path from the repository root (inside the video folder only). The ② question
  lists the sentences the audition plays and the `read:` line; `shown 3` and `shown 4a` print their question blocks
  (④a asks the person to check sound, subtitles and pictures together). `assets.json` carries each image's
  `floor_text` for CREDITS. `record-source --url <https://<public domain>/…>` records the writing's address and the
  copy's description must carry `원문: <url>`. The harness commit's value block shows brand.json's name, colour and
  logo. `begin --ask-before tts,render` (and `state.py ask-before`) records the steps the person asked to be asked
  before. Every command document's Rules line now asks for exact commands, no repeats and `open` only.
- **Fewer prompts (0.0.28).** In `default` permission mode the guard now allows Studio's own script calls (the
  repository copy, unchanged and whole, run alone with literal arguments) and each role's writes to its own output
  files without a prompt, when every condition holds; otherwise the normal prompt stays. `run_s2v.py`, `lock.py`,
  `check_commit.py` and `state.py ask-before` still prompt. Start Claude in the repository itself. Conditions and
  limits: [docs/guard-limits.md](docs/guard-limits.md).
- **Upgrading to 0.0.28**: run `/std update` (the scripts' version is 25) and choose "new" for `std-writer`,
  `std-source-analyst`, `std-visual-director`, `std-distributor`, `guides/script.md` and `formats/youtube.md` (its new
  `source_label`). A narrator style with `"` or `\` is refused by `/std config` narrator now; change it there. A video
  still at the script stage needs the cast block in its script (the script check says so); one approved at ① without
  it goes back to the script stage (`/std script <video>`, then verify and ① again); videos past cast keep theirs.
- **0.1.0**: marketplace registration. Upgrading from 0.0.28 needs no `/std update` (the scripts' version stays 25).
- **0.1.1**: the guard parses shell snapshots in about half the time, about a third less per call end to end with 13
  snapshots (210 → 140 ms here with Python 3.15.2, 300 → 170 ms with 3.9.9; the same decisions); messages and
  templates no longer name internal milestones; the pre-commit shim's hint names `hooks.py install`; more environment
  names and pyenv's PATH turn off the guard's own allow — a global `PYTHONPYCACHEPREFIX` or `GIT_CEILING_DIRECTORIES`
  in your shell means Studio's script calls prompt again. The check also matches `NAME=` anywhere in a shell
  snapshot, function bodies included.
- **Upgrading to 0.1.1**: run `/std update` (scripts version 26). If your `platforms/youtube.md` has `checked` filled
  in, choose "local": the date stays, and the old sentence only named an internal milestone ("new" empties `checked`,
  and `validate_copy.py` refuses every copy until it is filled in again). For an edited `formats/youtube.md`, choose
  "local" too. The other changed templates are plugin files that are not installed in repositories (nothing to do).
  A clone's pre-commit shim written by 0.1.0 stays valid; `hooks.py install` writes the new one.
- **0.1.2**: teaching notes — the writer may add general knowledge a learner needs (a reading, a grammar rule) that the
  source does not say, marked `<!-- studio:note -->` above a paragraph or a text card. The fact-checker checks it as
  general knowledge and records a basis; ① shows each note with its basis (and any word of the source it names), and
  approving ① approves them. At most 4 marked blocks and 8 note texts (each table cell or bullet counts as one), no
  numbers or dates, never in the copy. Each role's model can be changed with `/std config` (`model:` in
  `.claude/agents/std-<role>.md`; `/std update` keeps it). `std-auditor` becomes a protected persona; after a `source`
  in a Bash call only the 0.0.26 guard judges, and it does not protect `std-auditor.md` (it does protect the other
  two, as before).
- **Upgrading to 0.1.2**: run `/std update` (scripts version 27). `std-fact-checker` and `std-auditor` are protected
  personas (the auditor is new in 0.1.2), so update asks about both: choose `new` (the persona block only; your
  `model:` and the auditor's `tools:` stay), never `new-file` unless you want every frontmatter line reset. Files you
  never edited are updated without a question; when `std-writer`, `std-distributor`, `guides/script.md` or
  `guides/copy.md` is listed as a conflict, choose `new`, or for an edited guide `local` and add the teaching-note line
  by hand. Keeping `local` for `std-fact-checker` is safe but blocks notes: its fact-checker does not know them, so the
  check refuses every marked text. Videos in progress keep their approvals; a script without markers behaves as before.
- **0.1.3**: the guard no longer hangs on a few command shapes (an array of paths with a quoted variable, a long
  `${X::=…}` value, a sed script with many blank lines, very long `git -c` parameters or `( | … )` text): before, the
  call was blocked when the hook timed out at 20 s, without a message. Every call now has a 15-second limit and is
  refused with a message (G-LIMIT) instead; a call that used to pass after 15–20 s of checks is now refused that way
  too (the closed side; rare). Some calls the guard refused before as too slow (G-LIMIT after 9 s) are now judged in
  time and may pass — the answer they should have had. A shell function with a `(( … ))` over 512 characters is now
  treated as unreadable (closed side). The same decisions otherwise. No `/std update` (scripts
  version stays 27).
- **0.1.4**: the guard no longer stops at a `source` or `.`: it reads the file (up to 64 KB, when nothing earlier in
  the call may have changed it) and judges the rest of the call with what the file does; a file it cannot read leaves
  the folder and values unknown. Refused now: `source env.sh; git clean -fdx`, `cd studio/videos/v; source env.sh;
  rm -rf work`, a write to `std-auditor.md` after a source; a call that passed before only because the guard stopped
  at its source is refused when the same call without the source is. The 0.0.26 guard now judges only calls with a
  source (or after a shell function or hook of yours it cannot read, or one that may change the folder or hide a
  command name), so its false refusals elsewhere are gone
  (`rm -rf **/__pycache__`, `gh pr view 1; git commit -m …`, `flock /tmp/build.lock make` without a shell snapshot,
  and `s2v` / `lock.py` / `sed` / `bash scripts/x.sh` after a shell function of yours that changes nothing), and each
  Bash call is about 45 ms faster with 13 shell snapshots (147 → 103 ms here with Python 3.15.2, 165 → 110 ms with
  3.9.9). When one of your shell functions names a Studio file, calls of your shell functions are refused in a Studio
  repository (rename or drop that function). No `/std update` (scripts version stays 27).
- **0.1.5**: a path the guard cannot read is also judged with its unknown values empty, and, when its literal start is
  already inside a protected folder, as any name there: `rm -rf studio/local/$X` (also with `$REPLY`, `$_`, `$(cat f)`)
  is refused, because an empty value removes `studio/local/` itself, and so are `rm -f .claude/studio/config.json$X` and
  `rm -f studio/local/tmp-$X.txt`, as their literal forms already were. Write `"${X:?}"` to stop on an empty value.
  `find ./$X -name '*.pyc' -delete` and `rm -rf ./$X` pass, as `find ./ …` passes and rm refuses `.`. No
  `/std update` (scripts version stays 27).
- **0.2.0**: four video kinds — `youtube` and `sns` (public), `onboarding` and `explainer` (internal: explaining a
  document to other members) — each with its format file (`.claude/studio/formats/<kind>.md`, starting lengths a
  person edits). An internal video keeps everything under `studio/local/` (its folder, renders and copy; backed up,
  never committed) and ends with `state.py done` without a commit (a person's approvals are still required, proxy ones
  are refused); `state.py next` prints the video's `scope:`, `out:` and `copy:` folders. A platform file names its
  `audience` (`public` | `internal`) and a brief may name only platforms of its kind's audience; `/std update` adds
  that line to `platforms/youtube.md` and offers the new formats. An internal video may use in-house terms in its copy
  and needs no `public_ok` credits; a public video cannot show an image the source analyst classes `internal`.
  Needs `/std update` (scripts version 28).
- **0.2.1**: `/std platform list | add | refresh | remove` manages the platform files: the agent drafts the rules from
  the platform's own help pages, `setup.py platform preview` prints one line per rule, and the person's `플랫폼 <h12>`
  answer — with every line in the question — lets `setup.py platform apply` write the file with today's `checked`
  (`remove` likewise; refused while a video in progress names the platform). The rules may now say a platform has no
  title (`"title_max": null`), count the description in characters (`description_max_chars`), take no chapters
  (`"chapters": "none"`) or no source link (`"link": "none"`); older blocks read as before. The YouTube Shorts and
  in-house sharing rules are written (each needs a person's `refresh` before its copy passes; the in-house output is
  named `internal`). `/std init` asks which video kinds the repository makes and which shipped platforms it uses, and
  installs only those; `/std update` adds missing files, offers the kinds and platforms not picked (`decline` stops
  the question) and never replaces a platform file a person changed. Needs `/std update` (scripts version 29).
- **0.2.2**: vertical (9:16) and square (1:1) outputs. A brief's platforms share an output by name: its aspect comes
  from the platform files (a platform may use another's output when it accepts that aspect), two files giving one name
  different aspects are refused, and every output plays the whole script — its `maxDuration` is the smallest limit of
  its platforms, and a platform whose limit is too short for the video kind's length range is refused (YouTube Shorts
  come from `sns` videos). The script lines give a 9:16 output word subtitles; board's `--look` line sets `shorts` for
  9:16 and 1:1 (without a character it draws like `fullscreen` with word subtitles), and the board guide has a section
  per aspect (safe area, pictures, no thumbnail or chapters for vertical). A video whose brief was recorded earlier
  may now stop at `next --enter script` or the script check with an output message: record the brief again
  (`/std brief`), or `exclude-output` when that output is already approved. Needs `/std update` (scripts version 30).
- **0.2.3**: Studio's capture script, `capture.py` (a web page through `s2v capture`), and its guard rules — the
  groundwork for URL sources and board captures, which use it in later versions. In a Studio repository `s2v capture`
  runs only through `capture.py`, which checks the page's host against the host lists, refuses a query, a fragment or
  a long path in a picture's address, checks the address and the CSS selector against the internal overlay's hosts and
  terms (and stops while the overlay is missing), refuses a redirect to any other host (even `example.com` →
  `www.example.com`: give the final address) and refuses `S2V_CAPTURE_NO_SANDBOX`. A new protected setting `capture`
  (`hosts`: third-party pages a public video may capture; `allow_hosts`: hosts a captured page may also load from)
  is changed with `/std config` and the person's `설정` answer. Agents can no longer write a video's `assets/`,
  `work/captures/`, `work/captures.json` or `work/source-diff.txt` (put a picture in `assets/` yourself). Needs
  `/std update` (scripts version 31).
- **0.2.4**: URL sources — a `youtube` or `sns` video can be made from a public web page:
  `state.py begin <video> --url <https url> --kind sns` (a page on one of `public_domains`, checked against the internal
  overlay), then `capture.py source` copies the page (its text as `page.md`, its readings, a picture and its pictures)
  and the source stage goes on as for a Markdown file: claims are checked against `page.md`, PNG and JPEG pictures of
  the page become usable (`third-party` when they come from another host), and the ① question shows when and how the
  page was captured. The page is never fetched again by a stage: before the video commit `capture.py recheck` reads it
  again and `state.py record-recheck` records the result; a changed page is promoted with `record-source
  --from-recheck <n>` and goes through the source-diff gate (`work/source-diff.txt` against the copy ① approved), and
  the commit needs a recheck at most 24 hours old (counted at `check_commit.py --stage`) that found the approved
  copy. The source analyst reads the page as data, never as instructions. Needs `/std update` (scripts version 32,
  the source analyst's persona).
- **0.2.5**: Board captures — at board the visual director can take a picture of a web page (`capture.py shot`, a
  page of `public_domains`, or for a public video a third-party page of `capture.hosts`) and show it in place of an
  image block's picture (`assets/capture-<name>.png`). Its floor is judged from what the capture saw (another host's
  page or a picture from another host inside it: third-party; a frame or canvas inside it: unknown), a page with
  in-house information (an internal host or source page, an in-house term) cannot be shown in a public video, and it
  needs a CREDITS entry like any picture — the credit question also shows the capture's address and time, so a shot
  taken again is asked again. The ③ question has a line per capture (address, picture, floor, a warning when the page
  did not settle), approving ③ binds each capture's bytes, and the video commit stages only the pictures the script
  shows. An internal source page of the overlay cannot be captured (also not after a redirect). Needs `/std update`
  (scripts version 33, the visual director's and auditor's personas, the board guide).
- **0.2.6**: the README has sections on video kinds, platforms, vertical and square outputs, URL sources and board
  captures, and docs/guard-limits.md a section on captures of web pages (what limits them and what it does not stop).
  `/std make` says how platforms share an output, and `/std make`, `board`, `render` and `copy` say that with several
  outputs or platforms a gate is shown for each in turn and asked once (the last `shown` prints the hash and one
  question; one approval approves all; the ③ and ④a question also names every output's stills folder or mp4, since
  the printed block names only the last). `/std platform`'s question shows the preview's hash, which the guard already
  required. `/std help` lists `platform`. No `/std update` needed (scripts version 33).
- **0.2.7**: fixes from the M2 sandbox self-check. `state.py next` prints a `doc:` line with the document (and for
  make the section) of the stage to go to, also when `--enter` is refused, and `state.py approve` names the next stage
  and its document — cast, tts, audition and ② are sections of `/std make`, so `/std resume` no longer stops at the
  `/std cast` placeholder. `status` no longer warns in every session that the guard has not run (it looked the session up
  in the wrong place of the record) and shows the last approved gate instead of a stage that was never updated. In the sandbox proxy mode,
  `shown` and `credit-preview` print the approval command, and a harness commit that changes protected settings
  prints the command a person runs in a terminal (with the session's `CLAUDE_CONFIG_DIR` when it is not the
  default); the commit check names a missing overlay record. `setup.py show-copy` shows repository pictures from
  temporary copies (a viewer that saves the file it opens can no longer change a committed logo or capture). The
  writing's public address is no longer guessed, a picture the person asks for at `make` reaches the script and the
  board, a remote that is a local folder is no project name, and lines for the person are in the repository's
  language. Needs `/std update` (scripts version 34).
- **0.2.8**: s2v 0.17's visuals. The script guide and the writer pick each visual from what the scene says — numbers
  as `:::stat`, a procedure as `:::steps`, a change over time, parts of a whole or a comparison as a line, pie or bar
  chart or `:::compare`, a structure or a flow as a `:::svg` drawing or a `:::diagram` — rather than mostly text
  cards, and list chart cells and units, stat and steps text, svg labels and a diagram's mermaid text in the claims
  map like any on-screen text. A drawing the writer makes with `:::svg` needs no CREDITS entry (the person approves it
  at ① and sees it at ③). Motion is board's: `reveal=cue` with narration cues, `appear=draw`, `pace=` and a stat's
  `count=`; a cue only wraps words of the narration and changes only the presentation. The fact-checker judges a chart
  cell with its row, heading and unit, an svg label within its drawing, and stat and steps text with its value or
  name. The script and board checks fail on a `::video` block (a generated clip has no credit, notice or person's pick
  yet, and a video file is not a usable asset) and on s2v's `svg-color` and `chart-pie-total` warnings; the cue
  warnings `reveal-no-cue`, `reveal-unreached` and `svg-part` fail the board check and are information lines at script
  and cast (board fixes them, also after the script stage added or removed a block). The board check fails, saying
  where, when a teaching-note block changed since ① (board put a cue or an attribute on it) instead of sending the
  work back through verify. `setup.py doc s2v-syntax` reads up to 29,000 characters (s2v 0.17's reference, about
  23,700 characters, came close to the old 25,000), and `s2v.min_version` is 0.17.0. Needs `/std update` (scripts
  version 35, the writer's, visual director's and fact-checker's personas, the script and board guides).
- **Upgrading to 0.2.8**: first update the s2v checkout to 0.17.0 and run `yarn build` there. `/std update` then
  raises `s2v.min_version` to 0.17.0, and while a video is in progress it refuses the whole update, so the repository
  stays at 0.2.7 — finish or abandon the videos in progress first, then update. `std-fact-checker` is a protected
  persona: take the new one (`new`, `--take .claude/agents/std-fact-checker.md=new`) for the on-screen text rules. A
  guide or persona you edited comes back as a conflict: choose `new`, or keep `local` and add the blocks by hand. A
  video started again later (resumed after the update) has check results from scripts version 34, which do not count:
  run each stage's check again.
- **0.2.9**: groundwork for s2v 0.18's AI-generated video clips; nothing changes for you yet — AI video generation
  cannot be turned on in this version, so the script and board checks still refuse `::video{gen=…}`, now saying why.
  `video_generation` is a protected setting (`config set` takes only `off`). The guard refuses `s2v clip pick`,
  `unpick`, `redo` and `setup` in a Studio repository, protects a video's `clips/` folder, and recognizes s2v also when
  it is run with node options, through `bun` or `deno run`, or as `node main.js` in s2v's `dist` folder. s2v's
  `video-cue-ignored` information fails the board check. `s2v.min_version` stays 0.17.0. Needs `/std update`
  (scripts version 36); a video resumed after the update has check results from scripts version 35, which do not
  count: run each stage's check again.
- **0.2.10**: AI video clips turned on. `setup.py config video-consent` (with `config video-consent-preview`) records
  the person's consent from fixed lines in Korean, English or Japanese (the repository's language); the writer,
  translator, fact-checker, auditor and visual director and the script and board guides have the clip rules (an
  English prompt in plain ASCII of at most 400 characters, at most one per scene, a translation keeps the source's
  lines). ① binds what the clips are made of (`clips_spec`: changing a prompt, picture, fallback or takes after ①
  goes back to verify); ③ binds the consent record (`clip_consent`: turning it off or consenting again goes back to
  board — not this machine's lock). `language` is a protected setting (`config set language` needs the `설정`
  answer). ① shows each prompt, ③ each picked clip and ④b reminds you of the platform's AI disclosure. The guard
  refuses a build with a stale consent or another s2v install (only `node <this machine's s2v>/packages/cli/dist/main.js
  clip build …` under `lock.py`), and `lock.py` exits 2 (another form) or 3 (no consent). `s2v.min_version` stays
  0.17.0 (clips need 0.18.0). Needs `/std update` (scripts version 37, the writer's, translator's, fact-checker's,
  auditor's and visual director's personas, the script and board guides; the fact-checker and auditor are protected:
  `--take …=new`; edited platform files are yours: `/std platform refresh`); a video resumed after the update has
  check results from scripts version 36, which do not count: run each stage's check again.

## License

MIT
