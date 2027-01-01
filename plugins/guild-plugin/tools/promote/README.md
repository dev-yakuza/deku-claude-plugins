# The release tool (`tools/promote`)

`promote.py` makes a release of guild-plugin from the development tree (version `X.Y.Z-dev.N`) into the public
marketplace repository (version `X.Y.Z`, tag `guild-plugin--vX.Y.Z`). **It never pushes and never calls GitHub**: every
step that publishes is a command it prints for a person. The command reference is the docstring at the top of
`promote.py` (`python3 -I -B promote.py --help`, `promote.py <command> --help`).

The development line (`feat/gld-X.Y.Z`) and the public `main` live in one git repository; a release is made in a
**separate worktree** of it, so nobody's own checkout changes branch.

## The procedure

```bash
P=<development worktree>/plugins/guild-plugin          # the commit to release, clean
T="python3 -I -B $P/tools/promote/promote.py"
```

| # | Step | Command | Who |
|---|------|---------|-----|
| 1 | The whole suite green on the commit (writes `<engine home>/run-all/green-<commit>.json`) | `bash $P/tests/run_all.sh` | by hand (long; one heavy job on the machine at a time) |
| 2 | rc build + its checks | `$T build --rc --out ~/projects/.gx-promoted [--rev <commit>]` (→ `X.Y.Z-rc.N/guild-plugin`, N the next free) then `$T compare <rc>/guild-plugin`, `check-names`, `check-excluded` | tool numbers the rc; the checks by hand (or `ship` runs them at step 5) |
| 3 | Real runs on the rc (paid) | `tools/sbx` (`sbx.py run --from-tag guild-plugin--v<last>`), the K6 chains | by hand, a person decides |
| 4 | A public worktree at the remote's main | `$T public-worktree --path <DIR>` | tool (fetches `origin main`; makes `release/guild-X.Y.Z` at `origin/main`) |
| 5 | Release: no tag of the version yet → green record → build → compare → (`--rc`) the build = the rc → check-names → check-excluded → check-version → one commit + tag → check-version | `$T ship --public <DIR> --out ~/projects/.gx-promoted/X.Y.Z --rc ~/projects/.gx-promoted/X.Y.Z-rc.N [--rev <commit>]` | tool (local only) |
| 6 | Look at the commit | `git -C <DIR> show --stat HEAD` — only `plugins/guild-plugin/**` and `.claude-plugin/marketplace.json`; `$T compare <DIR>/plugins/guild-plugin --rc ~/projects/.gx-promoted/X.Y.Z-rc.N` — the public tree = the rc the real runs used | by hand (the compare: read only) |
| 7 | Push (main and the tag at once) | the **last line** `ship` / `release` prints: `git -C <DIR> push --atomic origin release/guild-X.Y.Z:main guild-plugin--vX.Y.Z` | **a person, after approval** |
| 7b | See it landed | the confirm line `ship` prints: `git -C <DIR> ls-remote origin refs/heads/main 'refs/tags/guild-plugin--vX.Y.Z^{}'` — both lines the release commit | a person (read only) |
| 8 | Update the installed plugin | Claude Code `/plugin` → marketplace update | a person |
| 9 | Open the next development version | `$T next-dev --worktree <DIR> --patch` (or `--minor`) | tool (branch `feat/gld-<next>`, worktree, version, one commit) |

### Step 2 — `build --rc`

- `--out` is the folder of the rc builds; the copy goes to `<out>/X.Y.Z-rc.N/guild-plugin` with N one above the
  highest `X.Y.Z-rc.*` there (other versions' folders do not count). The sbx / K6 chains take that folder name.
- Refused when the version is released already (its tag exists — the line needs `next-dev` first), when the last rc
  is the same clean commit (use it), and together with `--replace`.
- `--rev <commit>` (1.5.13; also without `--rc`) builds that commit of the repository holding `--src`, not its working
  tree — read the way `ship --rev` reads it (`git ls-tree` + `git cat-file` into a temporary folder removed at the
  end: no checkout, no worktree entry; the working tree, the index and the refs untouched). `PROMOTED.md` names the
  full commit, clean; the report's `from` names the commit and `--src`. Use it when the green commit is not the
  development line's `HEAD` — the rc then is the commit `ship --rev` releases. `--allow-dirty` does not go with it; a
  `TMPDIR` inside a git checkout is refused (git would read an ignored folder there as empty — `ship --rev` too).

### Step 4 — `public-worktree`

- Takes the version from `--src` (`X.Y.Z-dev.N` → `X.Y.Z`) and refuses when the tag `guild-plugin--vX.Y.Z` exists
  (the version is released — open the next one) or the branch `release/guild-X.Y.Z` or the path exists.
- `--repo`: any checkout of the public repository (default: the repository holding `--src`). `--no-fetch` uses
  `origin/main` as the checkout has it.
- To remove a worktree after the release is out: `git worktree remove <DIR>` and `git branch -D release/guild-X.Y.Z`.

### Step 5 — `ship --rev` and `ship --rc`

- `--rev <commit>` releases that commit, not the working tree of `--src` (which may be on another commit, or dirty):
  the green record must be that commit's (`green-<full sha>.json`), `PROMOTED.md` and the release commit's message
  name it, and `next-dev --worktree` later starts from it. The commit's `plugins/guild-plugin` is read with
  `git ls-tree` + `git cat-file` into a temporary folder — no checkout, no hook, no worktree entry, nothing written in
  the repository — and the folder is removed when ship ends, whatever happened. The first step, `source commit`,
  names the full commit. The tool that runs is the one of `--src` (its `tools/promote/promote.py`); the release copy
  holds the commit's own.
- `--rc <X.Y.Z-rc.N>` (the folder, or its `guild-plugin/`): after `compare`, the build must equal the rc the real runs
  (step 3) were made on — the same version, every file the same but `PROMOTED.md` (its `-dev.N` and commit). A
  difference stops ship before release and lists every file (content, an only-on-one-side file, the executable bit);
  the step's detail names the commit each was made from (an rc of another commit with the same content passes). An
  `--rc` folder without a build is refused before anything (exit 2).
- `compare <released> --rc <X.Y.Z-rc.N>` is the same check alone — on ship's build, on the public worktree after
  release, or on the public tree after the push.
- A failed step of `ship` lists all its problems (compare, compare rc, check-names, check-excluded, check-version) in
  the text output after its line (up to 40; `--json`: `problems`, every one).

### Step 5 — what `release` / `ship` check on the public checkout

- clean, the top of a checkout, holding `.claude-plugin/marketplace.json`;
- **the branch is the checkout's own**: `main` or `release/guild-X.Y.Z` (`--branch` only confirms it; a branch of
  another name or another version is refused);
- **HEAD is `origin/main`** when the checkout knows that ref: behind it, the push would be refused; ahead of it, the
  push would publish commits nobody released. `--any-base` releases on another base anyway;
- the tag does not exist — in the checkout nor (1.5.13) in the development repository holding `--src` (a released
  version is never made again).

`ship` stops at its first step, before any build, when the version's tag exists in the development repository or
the public checkout — the line went on after a release without `next-dev` (1.5.6 → 27 commits at 1.5.6-dev.1).

The text output of `release` and `ship` ends with the push command alone on the last line (`… | tail -n 1`); the
JSON report has it as `push` (and `confirm`). The push line maps a release branch onto `main` (`release/guild-X.Y.Z:main`) — never a new branch of its own name on
the remote.

### Step 9 — `next-dev --worktree`

- Makes the branch `feat/gld-<next X.Y.Z>` (`--branch` to name it otherwise) and its worktree `<DIR>` from the commit
  the release was made from (the tag's `PROMOTED.md`, `at commit …`), sets `plugin.json` and the repository's
  marketplace entry to the next `X.Y.Z-dev.1` there and commits them:
  `chore(gld): open X.Y.Z-dev.1 after the A.B.C release (guild-plugin--vA.B.C, public <commit>)`.
- `--minor` (X.(Y+1).0) or `--patch` (X.Y.(Z+1)) is required — the 1.5.x line took `--patch`, the in-place default
  is `--minor`.
- `--from REV` when the development line went on after the release without a new version (it must hold the released
  commit): `$T next-dev --worktree <DIR> --patch --from feat/gld-1.5.6`.
- Refused when the version is not released (no tag — `git fetch --tags`), the branch or the path exists. When the
  checkout's `origin/main` does not hold the tag yet it says so (the push is still to come).
- Without `--worktree`, `next-dev` changes the two files of the given tree in place and commits nothing (`--n` gives
  `X.Y.Z-dev.(N+1)` during development).

### A released version's tag — every path

A development tree `X.Y.Z-dev.N` whose repository holds `guild-plugin--vX.Y.Z` is a line that went on after the
release without step 9. Each path that could make X.Y.Z again looks for the tag:

| Path | When the tag exists |
|------|---------------------|
| `build --rc` | refused (an rc is of the next version) |
| `build` (no `--rc`; also `--rev`) | made — a trial or sbx build — with `warning: … this build is not a new release` (text) / `warnings` (`--json`) (1.5.13) |
| `check-version` of a development tree | passes (exit 0) with `warning: the tag … exists in <repository> …` and `(1 warning(s))` on the last line — the commit that was released warns the same (1.5.13) |
| `public-worktree` | refused — `--repo`'s tags and (1.5.13) the development repository's |
| `release` | refused — the public checkout's tags and (1.5.13) the development repository's |
| `ship` | stops at its first step, `version unreleased`, before any build |
| `tools/sbx` run | its builds warn as `build` does — on stderr before any claude call, and in the report's `warnings` (1.5.13) |

A tree whose repository has not fetched the tag (`git fetch --tags`) cannot see it; a released tree (`X.Y.Z`) is not
looked at (it sits beside its own tag).
