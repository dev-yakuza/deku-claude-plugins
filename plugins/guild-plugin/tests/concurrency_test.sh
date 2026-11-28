#!/usr/bin/env bash
# 1.0.1 T11 (repo-lock §6): two engines of ONE repository at the same time, on real git.
#
# Two processes each run N rounds of what an engine does to the checkout's shared git state, through the
# engine's own gitops functions: Issue worktree add (new branch) → commit → temporary detached worktree
# add / remove / prune → fetch_branches → push (file:// remote) → Issue worktree remove.
# Expected with the shared git lock (gitops.shared_git): no failure, no worktree left, fsck clean, every
# branch pushed. A CONTROL run with the lock (and its retry) switched off is recorded for evidence that the
# race is real — informational only (a control without failures is written down as "rare").
#
# Default: a fresh repository + bare remote under mktemp -d. `--checkout DIR`: run against an existing
# DISPOSABLE clone instead (repo-lock §7-2: a real repository's .git size) — its `origin` must be a
# file:// (or local path) remote; local branches the test made are deleted again, pushed ones stay in that
# remote under gld-cc/<token>/. Never point it at a checkout you work in.
#
# Usage: bash plugins/guild-plugin/tests/concurrency_test.sh [--rounds N] [--checkout DIR] [--no-control]
set -uo pipefail
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd -P)"
ENGINE="$HERE/../skills/gld/engine"
ROUNDS=50
CHECKOUT=""
CONTROL=1
while [ $# -gt 0 ]; do
  case "$1" in
    --rounds) ROUNDS="$2"; shift 2 ;;
    --checkout) CHECKOUT="$2"; shift 2 ;;
    --no-control) CONTROL=0; shift ;;
    *) echo "usage: $0 [--rounds N] [--checkout DIR] [--no-control]" >&2; exit 2 ;;
  esac
done

WORK="$(mktemp -d)" || { echo "mktemp -d failed" >&2; exit 1; }
[ -n "$WORK" ] && [ -d "$WORK" ] || { echo "mktemp -d gave no directory" >&2; exit 1; }
WORK_REAL="$(cd "$WORK" && pwd -P)" || { echo "cannot resolve $WORK" >&2; exit 1; }
case "$WORK_REAL" in
  /*/*) WORK="$WORK_REAL" ;;
  *) echo "refusing to use [$WORK_REAL] as a scratch dir" >&2; exit 1 ;;
esac
if [ "$WORK" = "/" ] || [ "$WORK" = "$HOME" ] || [ "$WORK" = "$(pwd -P)" ]; then
  echo "refusing to use [$WORK] as a scratch dir" >&2; exit 1
fi
trap 'chmod -R u+w "$WORK" 2>/dev/null; rm -rf "$WORK"' EXIT

PASS=0; FAIL=0
ok()  { PASS=$((PASS + 1)); echo "ok    $1"; }
bad() { FAIL=$((FAIL + 1)); echo "FAIL  $1"; }

export GIT_CONFIG_GLOBAL="$WORK/gitconfig" GIT_CONFIG_NOSYSTEM=1 GIT_TERMINAL_PROMPT=0
export GIT_AUTHOR_NAME=gx GIT_AUTHOR_EMAIL=gx@example.invalid GIT_COMMITTER_NAME=gx GIT_COMMITTER_EMAIL=gx@example.invalid
git config --file "$GIT_CONFIG_GLOBAL" init.defaultBranch main
git config --file "$GIT_CONFIG_GLOBAL" protocol.file.allow always

if [ -z "$CHECKOUT" ]; then
  git init -q --bare "$WORK/remote.git" || exit 1
  git init -q "$WORK/repo" || exit 1
  printf 'init\n' > "$WORK/repo/README.md"
  git -C "$WORK/repo" add README.md && git -C "$WORK/repo" commit -q -m init || exit 1
  git -C "$WORK/repo" remote add origin "file://$WORK/remote.git"
  git -C "$WORK/repo" push -q origin main || exit 1
  CHECKOUT="$WORK/repo"
else
  CHECKOUT="$(cd "$CHECKOUT" && pwd -P)" || { echo "no checkout $CHECKOUT" >&2; exit 2; }
  url="$(git -C "$CHECKOUT" remote get-url --push origin)" || exit 2
  case "$url" in
    file://*|/*) ;;
    *) echo "refusing: origin of $CHECKOUT is $url, not a local/file:// remote (no network writes)" >&2; exit 2 ;;
  esac
fi
DEFAULT="$(git -C "$CHECKOUT" rev-parse --abbrev-ref HEAD)"
TOKEN="t$$"

cat > "$WORK/worker.py" <<'PY'
import json, os, sys, time
engine, checkout, parent, proc, rounds, mode, token, default = sys.argv[1:9]
sys.path.insert(0, engine)
from gxengine import gitops
if mode == "nolock":
    import contextlib
    gitops.shared_git = lambda *a, **k: contextlib.nullcontext()
    gitops.is_git_lock_error = lambda e: False
gitops._say_wait = lambda path: None
base = gitops._plain_git(checkout, ["rev-parse", "HEAD"])
fails, waited = {}, 0.0
def step(name, fn):
    try:
        return fn()
    except Exception as e:  # noqa: BLE001 — the test counts every failure
        fails.setdefault(name, []).append(str(e)[:300])
        return None
for i in range(int(rounds)):
    wt = os.path.join(parent, f"cc-{proc}-{i}")
    branch = f"gld-cc/{token}/{mode}-{proc}-{i}"
    ctx = step("worktree-add", lambda: gitops.create_issue_worktree(checkout, wt, branch, base))
    if ctx is None:
        continue
    with open(os.path.join(ctx.work_tree, f"cc-{proc}-{i}.txt"), "w") as f:
        f.write(f"{proc} {i}\n")
    head = step("commit", lambda: gitops.commit_paths(ctx, [f"cc-{proc}-{i}.txt"], f"cc {proc} {i}"))
    tmp = step("tmp-add", lambda: gitops.detached_worktree(ctx, os.path.join(parent, f"tmp-{proc}-{i}"), base))
    if tmp is not None:
        step("tmp-remove", lambda: gitops.remove_worktree(ctx, tmp.work_tree))
    step("prune", lambda: gitops.prune_worktrees(ctx))
    step("fetch", lambda: gitops.fetch_branches(ctx, [default]))
    step("push", lambda: gitops.push(ctx, gitops.head(ctx)))
    main = gitops.GitContext(ctx.common_dir, ctx.common_dir, checkout, checkout, base, None, None)
    step("worktree-remove", lambda: gitops.drop_worktree(main, ctx.work_tree, check=True))
print(json.dumps({"proc": proc, "mode": mode, "fails": {k: len(v) for k, v in fails.items()},
                  "first": {k: v[0] for k, v in fails.items()}}))
PY

run_pair() {   # mode → two workers at once; prints their JSON lines
  local mode="$1" parent="$WORK/wt-$1"
  mkdir -p "$parent"
  python3 -I -B "$WORK/worker.py" "$ENGINE" "$CHECKOUT" "$parent" a "$ROUNDS" "$mode" "$TOKEN" "$DEFAULT" > "$WORK/$mode-a.json" 2> "$WORK/$mode-a.err" &
  local pa=$!
  python3 -I -B "$WORK/worker.py" "$ENGINE" "$CHECKOUT" "$parent" b "$ROUNDS" "$mode" "$TOKEN" "$DEFAULT" > "$WORK/$mode-b.json" 2> "$WORK/$mode-b.err" &
  local pb=$!
  wait "$pa"; wait "$pb"
  cat "$WORK/$mode-a.json" "$WORK/$mode-b.json"
}

before_wt="$(git -C "$CHECKOUT" worktree list --porcelain | grep -c '^worktree ')"
echo "checkout: $CHECKOUT ($(du -sh "$(git -C "$CHECKOUT" rev-parse --path-format=absolute --git-common-dir)" 2>/dev/null | cut -f1) .git, $before_wt worktrees), rounds: $ROUNDS x 2"

start=$(date +%s)
out="$(run_pair lock)"
echo "$out"
echo "lock run: $(( $(date +%s) - start )) s"
if [ "$(printf '%s\n' "$out" | grep -c '"fails": {}')" = 2 ]; then ok "with the shared git lock: no failure in 2 x $ROUNDS rounds"
else bad "with the shared git lock: failures (above; stderr: $WORK/lock-*.err)"; cat "$WORK"/lock-*.err >&2; fi
after_wt="$(git -C "$CHECKOUT" worktree list --porcelain | grep -c '^worktree ')"
[ "$after_wt" = "$before_wt" ] && ok "no worktree left ($after_wt registered, as before)" || bad "worktrees: $before_wt before, $after_wt after"
[ -z "$(ls -A "$WORK/wt-lock")" ] && ok "no worktree folder left" || bad "folders left: $(ls "$WORK/wt-lock" | head -5)"
if git -C "$CHECKOUT" fsck --no-progress --connectivity-only >"$WORK/fsck.log" 2>&1; then ok "fsck clean"; else bad "fsck: $(head -5 "$WORK/fsck.log")"; fi
pushed="$(git -C "$CHECKOUT" ls-remote --heads origin "refs/heads/gld-cc/$TOKEN/lock-*" | wc -l | tr -d ' ')"
[ "$pushed" = "$((2 * ROUNDS))" ] && ok "every branch pushed ($pushed)" || bad "pushed $pushed of $((2 * ROUNDS))"
[ -z "$(git -C "$CHECKOUT" status --porcelain)" ] && ok "the main checkout stays clean (git ignores gld-git.lock)" || bad "main checkout: $(git -C "$CHECKOUT" status --porcelain | head -3)"

if [ "$CONTROL" = 1 ]; then
  start=$(date +%s)
  ctl="$(run_pair nolock)"
  echo "$ctl"
  n="$(printf '%s\n' "$ctl" | python3 -I -c 'import json,sys; print(sum(sum(json.loads(l)["fails"].values()) for l in sys.stdin if l.strip()))')"
  echo "control run (no shared git lock, no retry): $n failures in $(( $(date +%s) - start )) s — $( [ "$n" -gt 0 ] && echo 'the race is real' || echo 'none this time: rare')"
  git -C "$CHECKOUT" worktree prune
fi

git -C "$CHECKOUT" for-each-ref --format='%(refname)' "refs/heads/gld-cc/$TOKEN/" | while read -r ref; do
  git -C "$CHECKOUT" update-ref -d "$ref"
done

echo
printf 'concurrency: %d passed, %d failed\n' "$PASS" "$FAIL"
CC_MIN_CHECKS=6
if [ "$((PASS + FAIL))" -lt "$CC_MIN_CHECKS" ]; then
  echo "FAIL  only $((PASS + FAIL)) checks ran (at least $CC_MIN_CHECKS)"; exit 1
fi
[ "$FAIL" -eq 0 ]
