#!/usr/bin/env bash
# The release tool tools/promote/promote.py (single name since 11-28) on a synthetic development repository and a
# synthetic public repository: build (copy, version, PROMOTED.md, left-out records, executable bit, binary files,
# refusals), compare, release (one commit + annotated tag, the marketplace entry at the tag, nothing else touched,
# refusals, never a push), next-dev, check-names. Runs the same in the development tree and in a released tree (the
# public repository's CI runs it).
# Usage: bash plugins/guild-plugin/tests/promote_test.sh
set -uo pipefail
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd -P)"
ROOT="$(cd "$HERE/.." && pwd -P)"
PY="${PYTHON:-python3}"
TOOL="$ROOT/tools/promote/promote.py"
PASS=0; FAIL=0
ok()  { PASS=$((PASS+1)); echo "  PASS  $1"; }
bad() { FAIL=$((FAIL+1)); echo "  FAIL  $1"; [ -n "${2:-}" ] && echo "$2" | head -n 30; }
same() { [ "$2" = "$3" ] && ok "$1" || bad "$1" "$(printf 'expected: %s\n     got: %s' "$3" "$2")"; }
T="$(cd "$(mktemp -d)" && pwd -P)"; trap 'rm -rf "$T"' EXIT
tool() { "$PY" -I -B "$TOOL" "$@"; }
jq_() { "$PY" -I -c 'import json,sys; d=json.load(open(sys.argv[1])); print(eval(sys.argv[2], {"d": d}))' "$@"; }
export GIT_CONFIG_GLOBAL="$T/gitconfig" GIT_CONFIG_NOSYSTEM=1
printf '[user]\n\tname = t\n\temail = t@example.invalid\n[init]\n\tdefaultBranch = main\n[core]\n\thooksPath = /dev/null\n' > "$GIT_CONFIG_GLOBAL"
g() { git -C "$1" "${@:2}"; }

# --- a development repository -------------------------------------------------------------------------------------
E="$T/engine"; P="$E/plugins/guild-plugin"
mkdir -p "$P/.claude-plugin" "$P/skills/gld/engine/tools/out/app" "$P/skills/gld/engine/tools/decisions" \
         "$P/skills/gld/engine/tools/evalset/cases" \
         "$P/skills/gld/engine/gxengine/__pycache__" "$P/tools/promote" "$E/.claude-plugin"
cat > "$P/.claude-plugin/plugin.json" <<'J'
{
  "name": "guild-plugin",
  "description": "Guild",
  "version": "1.2.0-dev.3",
  "license": "MIT"
}
J
cat > "$E/.claude-plugin/marketplace.json" <<'J'
{
  "name": "m",
  "plugins": [
    {"name": "other-plugin", "source": "./plugins/other-plugin", "version": "9.9.9"},
    {"name": "guild-plugin", "source": "./plugins/guild-plugin",
     "description": "Guild", "version": "1.2.0-dev.3"}
  ]
}
J
printf 'run /gld dev 42 — labels guild:analyze, branch gld/42\n' > "$P/skills/gld/a.md"
printf '#!/bin/sh\necho hi\n' > "$P/skills/gld/run.sh"; chmod +x "$P/skills/gld/run.sh"
printf 'x\0y' > "$P/skills/gld/blob.bin"
printf 'record\n' > "$P/skills/gld/engine/tools/out/app/log.txt"
printf '{}\n' > "$P/skills/gld/engine/tools/decisions/app.json"
printf '{}\n' > "$P/skills/gld/engine/tools/evalset/cases/app-42.json"
printf 'junk' > "$P/skills/gld/engine/gxengine/__pycache__/x.pyc"
cp "$TOOL" "$P/tools/promote/promote.py"
printf '__pycache__/\n' > "$E/.gitignore"
g "$E" init -q && g "$E" add -A && g "$E" commit -q -m dev && DEV_SHA="$(g "$E" rev-parse HEAD)"

# --- a public repository (the first promotion's shape) --------------------------------------------------------------
U="$T/public"
mkdir -p "$U/.claude-plugin" "$U/plugins/guild-plugin/.claude-plugin" "$U/plugins/other-plugin" "$U/.github/workflows"
"$PY" -I -c '
import json, sys
m = {"name": "deku", "owner": {"name": "o"}, "plugins": [
    {"name": "other-plugin", "source": "./plugins/other-plugin", "description": "other", "version": "9.9.9"},
    {"name": "guild-plugin", "source": "./plugins/guild-plugin", "description": "Guild — 길드", "version": "1.1.0"}]}
open(sys.argv[1], "w", encoding="utf-8").write(json.dumps(m, indent=2, ensure_ascii=False) + "\n")' "$U/.claude-plugin/marketplace.json"
printf '{\n  "name": "guild-plugin",\n  "version": "1.1.0"\n}\n' > "$U/plugins/guild-plugin/.claude-plugin/plugin.json"
printf 'old\n' > "$U/plugins/guild-plugin/gone.md"
printf 'keep\n' > "$U/plugins/other-plugin/x.md"
printf 'name: ci\n' > "$U/.github/workflows/guild-channel.yml"
g "$U" init -q && g "$U" add -A && g "$U" commit -q -m public && PUB0="$(g "$U" rev-parse HEAD)"
cp -R "$U" "$T/public-pristine"

echo "== build"
OUT="$T/out"
tool build --src "$P" --out "$OUT" --json > "$T/b.json" 2>"$T/b.err" && ok "build" || bad "build" "$(cat "$T/b.err")"
D="$OUT/guild-plugin"
same "version: -dev.N dropped" "$(jq_ "$D/.claude-plugin/plugin.json" 'd["version"]')" "1.2.0"
same "plugin.json: only the version differs" "$(diff <(sed 's/1.2.0-dev.3/1.2.0/' "$P/.claude-plugin/plugin.json") "$D/.claude-plugin/plugin.json" && echo same)" same
grep -q "promoted from: guild-plugin 1.2.0-dev.3 (\`plugins/guild-plugin/\` of the development repository) at commit \`$DEV_SHA\`" "$D/PROMOTED.md" \
  && ok "PROMOTED.md: source version and commit" || bad "PROMOTED.md" "$(cat "$D/PROMOTED.md")"
same "names are not renamed" "$(cat "$D/skills/gld/a.md")" "run /gld dev 42 — labels guild:analyze, branch gld/42"
[ -x "$D/skills/gld/run.sh" ] && ok "the executable bit kept" || bad "the executable bit lost"
cmp -s "$P/skills/gld/blob.bin" "$D/skills/gld/blob.bin" && ok "a binary file as it is" || bad "binary changed"
[ ! -e "$D/skills/gld/engine/tools/out" ] && [ ! -e "$D/skills/gld/engine/tools/decisions" ] && ok "records left out" || bad "records copied"
[ ! -e "$D/skills/gld/engine/tools/evalset" ] && ok "the evaluation set left out (1.2.0 M10)" || bad "evaluation set copied"
[ ! -e "$D/skills/gld/engine/gxengine/__pycache__" ] && ok "junk left out" || bad "__pycache__ copied"
tool build --src "$P" --out "$OUT" >/dev/null 2>&1; same "an existing copy needs --replace" "$?" 2
tool build --src "$P" --out "$E/inside" >/dev/null 2>&1; same "refused inside the source repository" "$?" 2
printf 'local edit\n' >> "$P/skills/gld/a.md"
tool build --src "$P" --out "$T/dirty" >/dev/null 2>&1; same "a dirty development tree is refused" "$?" 2
tool build --src "$P" --out "$T/dirty" --allow-dirty >/dev/null 2>&1 && grep -q "with uncommitted changes" "$T/dirty/guild-plugin/PROMOTED.md" \
  && ok "--allow-dirty says so in PROMOTED.md" || bad "--allow-dirty"
g "$E" checkout -q -- .
mkdir -p "$T/rel"; cp -R "$P" "$T/rel/released"; sed -i.bak 's/1.2.0-dev.3/1.2.0/' "$T/rel/released/.claude-plugin/plugin.json"; rm "$T/rel/released/.claude-plugin/plugin.json.bak"
tool build --src "$T/rel/released" --out "$T/rel/o" >/dev/null 2>&1; same "a released tree is no build source" "$?" 2
RCS="$T/rcs"; mkdir -p "$RCS/1.1.0-rc.9"
tool build --src "$P" --out "$RCS" --rc --json > "$T/rc1.json" 2>"$T/rc1.err" \
  && same "build --rc: OUT/X.Y.Z-rc.1/guild-plugin (another version's rc folder does not count)" \
       "$(jq_ "$T/rc1.json" 'd["rc"]') $(jq_ "$RCS/1.2.0-rc.1/guild-plugin/.claude-plugin/plugin.json" 'd["version"]')" "1.2.0-rc.1 1.2.0" \
  || bad "build --rc" "$(cat "$T/rc1.err")"
tool build --src "$P" --out "$RCS" --rc > "$T/rc2.out" 2>&1; rc=$?
same "build --rc of the same clean commit as the last rc is refused (use it)" \
  "$rc $(grep -c '1.2.0-rc.1 is commit' "$T/rc2.out") $([ -e "$RCS/1.2.0-rc.2" ] && echo made || echo none)" "2 1 none"
mkdir -p "$RCS/1.2.0-rc.3/guild-plugin"; printf -- '- promoted from: guild-plugin 1.2.0-dev.2 (`x`) at commit `%s`\n' "0123456789abcdef0123456789abcdef01234567" > "$RCS/1.2.0-rc.3/guild-plugin/PROMOTED.md"
tool build --src "$P" --out "$RCS" --rc >/dev/null 2>&1 && [ -d "$RCS/1.2.0-rc.4/guild-plugin" ] \
  && ok "build --rc after an rc of another commit: the next number after the highest (rc.4)" || bad "build --rc numbering" "$(ls "$RCS")"
tool build --src "$P" --out "$RCS" --rc --replace >/dev/null 2>&1; same "--rc with --replace is refused" "$?" 2

echo "== compare"
tool compare "$D" --src "$P" >/dev/null && ok "the release copy = the development tree" || bad "compare" "$(tool compare "$D" --src "$P")"
printf 'changed\n' >> "$D/skills/gld/a.md"; printf 'new\n' > "$D/extra.md"
r="$(tool compare "$D" --src "$P")"; rc=$?
same "compare finds a changed and an extra file" "$rc $(echo "$r" | grep -c 'a.md: differs\|only in the release: extra.md')" "1 2"

echo "== release"
printf 'x\n' > "$U/untracked.txt"
tool release --src "$P" --public "$U" >/dev/null 2>&1; same "a dirty public checkout is refused" "$?" 2
rm "$U/untracked.txt"; g "$U" checkout -q -b side
tool release --src "$P" --public "$U" >/dev/null 2>&1; same "another branch than main is refused" "$?" 2
g "$U" checkout -q main
tool release --src "$P" --public "$U" --json > "$T/r.json" 2>"$T/r.err" && ok "release" || bad "release" "$(cat "$T/r.err")"
same "one new commit on main" "$(g "$U" rev-list --count "$PUB0"..HEAD) $(g "$U" rev-parse HEAD~1)" "1 $PUB0"
same "an annotated tag guild-plugin--v1.2.0 at it" "$(g "$U" cat-file -t guild-plugin--v1.2.0) $(g "$U" rev-parse 'guild-plugin--v1.2.0^{commit}')" "tag $(g "$U" rev-parse HEAD)"
same "the commit touches only the plugin folder and the marketplace" \
  "$(g "$U" diff --name-only HEAD~1 HEAD | grep -v '^plugins/guild-plugin/' | tr '\n' ' ')" ".claude-plugin/marketplace.json "
[ ! -e "$U/plugins/guild-plugin/gone.md" ] && ok "the old release's files are gone" || bad "gone.md stayed"
same "the public plugin is the release copy" "$(jq_ "$U/plugins/guild-plugin/.claude-plugin/plugin.json" 'd["version"]')" "1.2.0"
same "the public copy = the development tree" "$(tool compare "$U/plugins/guild-plugin" --src "$P" | tail -n 1)" "compare: OK (0 difference(s))"
same "marketplace: the entry points at the tag" \
  "$(jq_ "$U/.claude-plugin/marketplace.json" '[p for p in d["plugins"] if p["name"]=="guild-plugin"][0]')" \
  "{'name': 'guild-plugin', 'source': {'source': 'git-subdir', 'url': 'https://github.com/dev-yakuza/deku-claude-plugins.git', 'path': 'plugins/guild-plugin', 'ref': 'guild-plugin--v1.2.0'}, 'description': 'Guild — 길드', 'version': '1.2.0'}"
same "marketplace: every other entry and key unchanged" \
  "$("$PY" -I -c '
import json, sys
a, b = (json.load(open(p, encoding="utf-8")) for p in sys.argv[1:3])
strip = lambda m: dict(m, plugins=[p for p in m["plugins"] if p["name"] != "guild-plugin"])
print(strip(a) == strip(b))' "$T/public-pristine/.claude-plugin/marketplace.json" "$U/.claude-plugin/marketplace.json")" True
same "nothing pushed: the push command is printed" "$(jq_ "$T/r.json" 'd["push"]')" "git -C $U push --atomic origin main guild-plugin--v1.2.0"
U7="$T/public7"; cp -R "$T/public-pristine" "$U7"; g "$U7" checkout -q -b release/guild-1.2.0
tool release --src "$P" --public "$U7" --branch release/guild-1.2.0 --json > "$T/r7.json" 2>"$T/r7.err" \
  || bad "release on a release branch" "$(cat "$T/r7.err")"
same "a release made on a local release branch is pushed to main" "$(jq_ "$T/r7.json" 'd["push"]')" \
  "git -C $U7 push --atomic origin release/guild-1.2.0:main guild-plugin--v1.2.0"
[ -z "$(g "$U" status --porcelain)" ] && ok "the public checkout is clean after the commit" || bad "left changes" "$(g "$U" status --porcelain)"
(cd "$U" && "$PY" -I -B plugins/guild-plugin/tools/promote/promote.py check-version plugins/guild-plugin --marketplace .claude-plugin/marketplace.json >/dev/null) \
  && ok "the public CI's check-version passes on the release" || bad "check-version on the release"
(cd "$U" && "$PY" -I -B plugins/guild-plugin/tools/promote/promote.py check-names plugins/guild-plugin >/dev/null) \
  && ok "the public CI's check-names passes on the release" || bad "check-names on the release"
tool release --src "$P" --public "$U" >/dev/null 2>&1; same "a released version is never made again (the tag exists)" "$?" 2
U2="$T/public2"; cp -R "$T/public-pristine" "$U2"
tool release --src "$P" --public "$U2" --source relative >/dev/null 2>&1 && \
same "--source relative keeps the path entry" "$(jq_ "$U2/.claude-plugin/marketplace.json" '[p["source"] for p in d["plugins"] if p["name"]=="guild-plugin"][0]')" "./plugins/guild-plugin"
U3="$T/public3"; cp -R "$T/public-pristine" "$U3"
"$PY" -I -c 'import json,sys; p=sys.argv[1]; json.dump(json.load(open(p)), open(p,"w"))' "$U3/.claude-plugin/marketplace.json"
g "$U3" commit -q -am "one-line json"; H3="$(g "$U3" rev-parse HEAD)"
tool release --src "$P" --public "$U3" >/dev/null 2>&1; rc=$?
same "a marketplace file not in the 2-space form is refused before anything is written" \
  "$rc $(g "$U3" rev-parse HEAD) $(g "$U3" status --porcelain | wc -l | tr -d ' ')" "2 $H3 0"

echo "== public-worktree and the release branch (1.5.7 R)"
U9="$T/public9"; cp -R "$T/public-pristine" "$U9"; g "$U9" checkout -q -b release/guild-9.9.9
tool release --src "$P" --public "$U9" >/dev/null 2>&1; same "a release branch of another version is refused" "$?" 2
R="$T/remote.git"; git clone -q --bare "$T/public-pristine" "$R"
C="$T/clone"; git clone -q "$R" "$C"
W0="$T/w0"; git clone -q "$R" "$W0"; printf 'ci\n' >> "$W0/.github/workflows/guild-channel.yml"
g "$W0" commit -q -am "the remote main moves on after the clone"; PUB1="$(g "$W0" rev-parse HEAD)"; g "$R" fetch -q "$W0" main:main
tool public-worktree --src "$P" --repo "$C" --path "$T/pubwt" --json > "$T/w.json" 2>"$T/w.err" \
  && ok "public-worktree" || bad "public-worktree" "$(cat "$T/w.err")"
same "the worktree is on release/guild-1.2.0 at the fetched origin/main" \
  "$(g "$T/pubwt" rev-parse --abbrev-ref HEAD) $(g "$T/pubwt" rev-parse HEAD)" "release/guild-1.2.0 $PUB1"
same "the checkout it was made from is untouched" "$(g "$C" rev-parse --abbrev-ref HEAD) $(g "$C" rev-parse HEAD)" "main $PUB0"
grep -q "ship --src $P --public $T/pubwt --out" "$T/w.json" && ok "public-worktree names the release command" \
  || bad "public-worktree next" "$(cat "$T/w.json")"
tool public-worktree --src "$P" --repo "$C" --path "$T/pubwt" >/dev/null 2>&1; same "an existing path is refused" "$?" 2
tool public-worktree --src "$P" --repo "$C" --path "$T/pubwt2" >/dev/null 2>&1; rc=$?
same "an existing release branch is refused, nothing made" "$rc $([ -e "$T/pubwt2" ] && echo made || echo none)" "2 none"
tool release --src "$P" --public "$C" > "$T/r9.out" 2>&1; rc=$?
same "a checkout behind origin/main is refused (its push would be refused)" "$rc $(grep -c '0 ahead, 1 behind' "$T/r9.out")" "2 1"
tool release --src "$P" --public "$T/pubwt" --json > "$T/r8.json" 2>"$T/r8.err" \
  && ok "release takes the worktree's release branch without --branch" || bad "release in the public worktree" "$(cat "$T/r8.err")"
same "its push line puts the release branch on main" "$(jq_ "$T/r8.json" 'd["push"]')" \
  "git -C $T/pubwt push --atomic origin release/guild-1.2.0:main guild-plugin--v1.2.0"
( eval "$(jq_ "$T/r8.json" 'd["push"]')" ) >/dev/null 2>&1      # the human's line, run on this test's local bare remote
same "the printed push line works: the remote's main is the release commit, the tag is there" \
  "$(g "$R" rev-parse main) $(g "$R" rev-parse 'guild-plugin--v1.2.0^{commit}')" "$(jq_ "$T/r8.json" 'd["commit"]') $(jq_ "$T/r8.json" 'd["commit"]')"
RC="$(jq_ "$T/r8.json" 'd["commit"]')"
same "the printed confirm line shows the remote's main and the tag's commit = the release commit" \
  "$( ( eval "$(jq_ "$T/r8.json" 'd["confirm"]')" ) 2>&1 | tr '\t\n' ' ')" "$RC refs/heads/main $RC refs/tags/guild-plugin--v1.2.0^{} "
tool public-worktree --src "$P" --repo "$C" --path "$T/pubwt3" >/dev/null 2>&1; rc=$?
same "public-worktree of a released version is refused" "$rc $([ -e "$T/pubwt3" ] && echo made || echo none)" "2 none"
C3="$T/clone3"; git clone -q "$R" "$C3"; g "$C3" commit -q --allow-empty -m "a local commit nobody released"
tool release --src "$P" --public "$C3" > "$T/r10.out" 2>&1; rc=$?
same "a checkout ahead of origin/main is refused (its push would publish more)" "$rc $(grep -c '1 ahead, 0 behind' "$T/r10.out")" "2 1"

echo "== ship (1.5.6 G1 N5)"
GD="$T/green"; mkdir -p "$GD"
green() { printf '{"format": 1, "commit": "%s", "ok": true, "full": true, "dirty": %s, "tests": 9}\n' "$1" "${2:-false}" > "$GD/green-$1.json"; }
U4="$T/public4"; cp -R "$T/public-pristine" "$U4"
tool ship --src "$P" --public "$U4" --out "$T/ship0" --green-dir "$GD" > "$T/s0.out" 2>&1; rc=$?
same "no green run_all record of the commit: stopped before anything (exit 1, no build, no commit)" \
  "$rc $([ -e "$T/ship0" ] && echo built || echo none) $(g "$U4" rev-parse HEAD)" "1 none $PUB0"
grep -q "FAIL run_all green — no green run_all of ${DEV_SHA:0:12}" "$T/s0.out" && grep -q "nothing pushed" "$T/s0.out" \
  && ok "it says which commit needs a green run_all" || bad "ship without a record" "$(cat "$T/s0.out")"
green "$DEV_SHA" true
tool ship --src "$P" --public "$U4" --out "$T/ship0" --green-dir "$GD" > "$T/s0.out" 2>&1; rc=$?
same "a record of a dirty tree is no green record" "$rc $(grep -c 'no whole green run of a clean tree' "$T/s0.out")" "1 1"
green "$DEV_SHA"
tool ship --src "$P" --public "$U4" --out "$T/ship1" --green-dir "$GD" --json > "$T/s1.json" 2>"$T/s1.err"; rc=$?
same "ship: every step in order, each ok" "$rc $(jq_ "$T/s1.json" '" ".join(s["step"].replace(" ", "_") + ("" if s["ok"] else "!") for s in d["steps"])')" \
  "0 version_unreleased run_all_green build compare check-names check-excluded check-version_(build) release check-version_(public)"
same "ship: one release commit and its tag in the public checkout, nothing else" \
  "$(g "$U4" rev-list --count "$PUB0"..HEAD) $(g "$U4" cat-file -t guild-plugin--v1.2.0) $(g "$U4" status --porcelain | wc -l | tr -d ' ')" "1 tag 0"
same "ship: the build is kept where --out says" "$(jq_ "$T/ship1/guild-plugin/.claude-plugin/plugin.json" 'd["version"]')" "1.2.0"
same "ship: never pushes — the push for a human first among the next steps" "$(jq_ "$T/s1.json" 'd["next"][0]')" \
  "git -C $U4 push --atomic origin main guild-plugin--v1.2.0"
grep -q "next-dev $P --worktree <DIR> --patch" "$T/s1.json" && ok "ship: the next development version named (a new line, next-dev --worktree)" || bad "ship next steps" "$(cat "$T/s1.json")"
same "ship: the push line also on the report's top level" "$(jq_ "$T/s1.json" 'd["push"]')" "$(jq_ "$T/s1.json" 'd["next"][0]')"
grep -q "ls-remote origin refs/heads/main 'refs/tags/guild-plugin--v1.2.0^{}'" "$T/s1.json" && ok "ship: how to see the push landed is named" \
  || bad "ship confirm line" "$(cat "$T/s1.json")"
tool ship --src "$P" --public "$U4" --out "$T/ship3" --green-dir "$GD" > "$T/s3.out" 2>&1; rc=$?
same "a released version (its tag exists): stopped before anything (exit 1, no build, no new commit)" \
  "$rc $(grep -c 'FAIL version unreleased — the tag guild-plugin--v1.2.0 exists' "$T/s3.out") $([ -e "$T/ship3" ] && echo built || echo none) $(g "$U4" rev-list --count "$PUB0"..HEAD)" \
  "1 1 none 1"
U6="$T/public6"; cp -R "$T/public-pristine" "$U6"
tool ship --src "$P" --public "$U6" --out "$T/ship4" --green-dir "$GD" > "$T/s4.out" 2>&1 \
  && same "ship's text output: the push command alone on the last line" "$(tail -n 1 "$T/s4.out")" \
       "git -C $U6 push --atomic origin main guild-plugin--v1.2.0" || bad "ship text" "$(cat "$T/s4.out")"
U8="$T/public8"; cp -R "$T/public-pristine" "$U8"
tool release --src "$P" --public "$U8" > "$T/r11.out" 2>&1 \
  && same "release's text output: the push command alone on the last line" "$(tail -n 1 "$T/r11.out")" \
       "git -C $U8 push --atomic origin main guild-plugin--v1.2.0" || bad "release text" "$(cat "$T/r11.out")"
U5="$T/public5"; cp -R "$T/public-pristine" "$U5"
printf 'refuse %s\n' 'gx:analyze' > "$P/skills/gld/old.md"     # old-channel: the test input
printf 'refuse %s\n' 'guild''-exp' > "$P/skills/gld/old2.md"
g "$E" add -A && g "$E" commit -q -m "an old name" && green "$(g "$E" rev-parse HEAD)"
tool ship --src "$P" --public "$U5" --out "$T/ship2" --green-dir "$GD" > "$T/s2.out" 2>&1; rc=$?
same "a failed check stops ship before release (exit 1, the public checkout untouched)" \
  "$rc $(grep -c 'FAIL check-names' "$T/s2.out") $(g "$U5" rev-parse HEAD) $(g "$U5" tag | wc -l | tr -d ' ')" "1 1 $PUB0 0"
same "1.5.8 R: the failed check's every problem listed (both files), not the first only" \
  "$(grep -c 'check-names: all 2 —' "$T/s2.out") $(grep -c '^    skills/gld/old2\?.md:1: refuse' "$T/s2.out")" "1 2"
g "$E" reset -q --hard "$DEV_SHA"

echo "== compare --rc, ship --rc (1.5.8 R)"
tool compare "$T/ship1/guild-plugin" --rc "$RCS/1.2.0-rc.1" > "$T/c1.out" 2>&1 \
  && grep -q "made from $DEV_SHA; the release from $DEV_SHA" "$T/c1.out" \
  && ok "compare --rc: ship's build = the rc of the same commit (PROMOTED.md aside), both commits named" || bad "compare --rc" "$(cat "$T/c1.out")"
tool compare "$T/ship1/guild-plugin" --rc "$RCS/1.2.0-rc.1/guild-plugin" >/dev/null 2>&1; same "compare --rc takes the guild-plugin folder too" "$?" 0
RCX="$T/rcx/1.2.0-rc.7"; mkdir -p "$RCX"; cp -R "$RCS/1.2.0-rc.1/guild-plugin" "$RCX/"
printf 'changed after the rc\n' >> "$RCX/guild-plugin/skills/gld/a.md"; chmod -x "$RCX/guild-plugin/skills/gld/run.sh"
r="$(tool compare "$T/ship1/guild-plugin" --rc "$RCX")"; rc=$?
same "compare --rc names every file that differs (content, executable bit)" \
  "$rc $(echo "$r" | grep -c '^skills/gld/a.md: differs\|^skills/gld/run.sh: the executable bit differs')" "1 2"
RCV="$T/rcv/1.1.0-rc.1"; mkdir -p "$RCV"; cp -R "$RCS/1.2.0-rc.1/guild-plugin" "$RCV/"
sed -i.bak 's/"1.2.0"/"1.1.0"/' "$RCV/guild-plugin/.claude-plugin/plugin.json"; rm "$RCV/guild-plugin/.claude-plugin/plugin.json.bak"
r="$(tool compare "$T/ship1/guild-plugin" --rc "$RCV")"; rc=$?
same "compare --rc: an rc of another version fails on the version alone" "$rc $(echo "$r" | grep -c '^version: the rc is 1.1.0, the release 1.2.0')" "1 1"
tool compare "$T/ship1/guild-plugin" --rc "$T/nowhere" >/dev/null 2>&1; same "compare --rc of a folder without a build is refused" "$?" 2
U10="$T/public10"; cp -R "$T/public-pristine" "$U10"
tool ship --src "$P" --public "$U10" --out "$T/ship10" --green-dir "$GD" --rc "$RCX" > "$T/s10.out" 2>&1; rc=$?
same "ship --rc: an rc that differs stops it before release (exit 1, the public checkout untouched)" \
  "$rc $(grep -c 'FAIL compare rc' "$T/s10.out") $(g "$U10" rev-parse HEAD) $(g "$U10" tag | wc -l | tr -d ' ')" "1 1 $PUB0 0"
grep -q "compare rc: all 2 —" "$T/s10.out" && grep -q "^    skills/gld/run.sh: the executable bit differs" "$T/s10.out" \
  && ok "ship's text output lists every problem of the failed step, not the first only" || bad "ship --rc list" "$(cat "$T/s10.out")"
tool ship --src "$P" --public "$U10" --out "$T/ship10" --replace --green-dir "$GD" --rc "$RCX" --json > "$T/s10.json" 2>/dev/null
same "ship --json: the failed step's problems in full" "$(jq_ "$T/s10.json" 'len(d["problems"]), d["steps"][-1]["step"]')" "(2, 'compare rc')"
tool ship --src "$P" --public "$U10" --out "$T/ship10" --replace --green-dir "$GD" --rc "$RCS/1.2.0-rc.1" --json > "$T/s11.json" 2>"$T/s11.err"; rc=$?
same "ship --rc: the same rc → compare rc between compare and check-names, then the release" \
  "$rc $(jq_ "$T/s11.json" '" ".join(s["step"].replace(" ", "_") for s in d["steps"])')" \
  "0 version_unreleased run_all_green build compare compare_rc check-names check-excluded check-version_(build) release check-version_(public)"
U13="$T/public13"; cp -R "$T/public-pristine" "$U13"
tool ship --src "$P" --public "$U13" --out "$T/ship15" --green-dir "$GD" --rc "$T/nowhere" >/dev/null 2>&1; rc=$?
same "ship --rc of a folder without a build is refused before anything" "$rc $([ -e "$T/ship15" ] && echo built || echo none) $(g "$U13" rev-parse HEAD)" "2 none $PUB0"

echo "== ship --rev (1.5.8 R)"
U11="$T/public11"; cp -R "$T/public-pristine" "$U11"
printf 'a later change, not released\n' >> "$P/skills/gld/a.md"; g "$E" commit -q -am "later"; LATER2="$(g "$E" rev-parse HEAD)"
printf 'uncommitted\n' > "$P/skills/gld/wip.md"; chmod -x "$P/skills/gld/run.sh"     # the working tree: another commit, dirty
n_wt() { g "$E" worktree list --porcelain | wc -l | tr -d ' '; }
n_refs() { g "$E" for-each-ref | wc -l | tr -d ' '; }
WT0="$(n_wt)"; REFS0="$(n_refs)"; ST0="$(g "$E" status --porcelain)"; TD="$T/tmpd"; mkdir -p "$TD"
TMPDIR="$TD" tool ship --src "$P" --public "$U11" --out "$T/ship11" --green-dir "$GD" --rev "${DEV_SHA:0:10}" --json > "$T/s12.json" 2>"$T/s12.err"; rc=$?
same "ship --rev: a source commit step first, then every step, each ok" \
  "$rc $(jq_ "$T/s12.json" '" ".join(s["step"].replace(" ", "_") + ("" if s["ok"] else "!") for s in d["steps"])')" \
  "0 source_commit version_unreleased run_all_green build compare check-names check-excluded check-version_(build) release check-version_(public)"
grep -q "\"detail\": \"$DEV_SHA (plugins/guild-plugin of that commit" "$T/s12.json" && ok "ship --rev: the source commit step names the full commit" \
  || bad "ship --rev source step" "$(cat "$T/s12.json" "$T/s12.err")"
same "ship --rev: the release is the commit's tree, not the working tree (a later commit, an untracked file, a lost x bit)" \
  "$(cat "$U11/plugins/guild-plugin/skills/gld/a.md")|$([ -e "$U11/plugins/guild-plugin/skills/gld/wip.md" ] && echo wip || echo no-wip)|$([ -x "$U11/plugins/guild-plugin/skills/gld/run.sh" ] && echo x || echo no-x)" \
  "run /gld dev 42 — labels guild:analyze, branch gld/42|no-wip|x"
grep -q "at commit \`$DEV_SHA\`" "$U11/plugins/guild-plugin/PROMOTED.md" && ! grep -q "uncommitted" "$U11/plugins/guild-plugin/PROMOTED.md" \
  && ok "ship --rev: PROMOTED.md names that commit, clean" || bad "ship --rev PROMOTED.md" "$(cat "$U11/plugins/guild-plugin/PROMOTED.md")"
same "ship --rev: the release commit's message names that commit" "$(g "$U11" log -1 --format=%s)" \
  "guild-plugin 1.2.0 — released from guild-plugin 1.2.0-dev.3 (${DEV_SHA:0:7})"
same "ship --rev: the public copy = the rc of that commit" "$(tool compare "$U11/plugins/guild-plugin" --rc "$RCS/1.2.0-rc.1" | tail -n 1)" \
  "compare --rc: OK (0 difference(s))"
same "ship --rev leaves nothing: no worktree, no ref, the working tree as it was, the temporary folder empty" \
  "$(n_wt) $(n_refs) $([ "$(g "$E" status --porcelain)" = "$ST0" ] && echo same || echo changed) $(ls -A "$TD" | wc -l | tr -d ' ')" "$WT0 $REFS0 same 0"
grep -q "next-dev $P --worktree <DIR> --patch" "$T/s12.json" && ok "ship --rev: the next steps name the development tree's tool" || bad "ship --rev next" "$(cat "$T/s12.json")"
U12="$T/public12"; cp -R "$T/public-pristine" "$U12"
TMPDIR="$TD" tool ship --src "$P" --public "$U12" --out "$T/ship13" --green-dir "$GD" --rev HEAD > "$T/s13.out" 2>&1; rc=$?
same "ship --rev of a commit without a green record: stopped there, whatever the working tree (nothing built, nothing left)" \
  "$rc $(grep -c "FAIL run_all green — no green run_all of ${LATER2:0:12}" "$T/s13.out") $([ -e "$T/ship13" ] && echo built || echo none) $(ls -A "$TD" | wc -l | tr -d ' ')" "1 1 none 0"
TMPDIR="$TD" tool ship --src "$P" --public "$U11" --out "$T/ship16" --green-dir "$GD" --rev "$DEV_SHA" > "$T/s16.out" 2>&1; rc=$?
same "ship --rev of a released commit: stopped at version unreleased" "$rc $(grep -c 'FAIL version unreleased' "$T/s16.out") $([ -e "$T/ship16" ] && echo built || echo none)" "1 1 none"
tool ship --src "$P" --public "$U12" --out "$T/ship14" --green-dir "$GD" --rev no-such-rev > "$T/s14.out" 2>&1; rc=$?
same "ship --rev of no commit is refused before anything" "$rc $(grep -c 'no-such-rev is no commit' "$T/s14.out") $([ -e "$T/ship14" ] && echo built || echo none)" "2 1 none"
EMPTY="$(g "$E" commit-tree "$(g "$E" mktree < /dev/null)" -m "a commit without the plugin")"
TMPDIR="$TD" tool ship --src "$P" --public "$U12" --out "$T/ship14" --green-dir "$GD" --rev "$EMPTY" > "$T/s14.out" 2>&1; rc=$?
same "ship --rev of a commit without the plugin is refused, nothing left" \
  "$rc $(grep -c "has no plugins/guild-plugin/.claude-plugin/plugin.json" "$T/s14.out") $(ls -A "$TD" | wc -l | tr -d ' ') $(g "$U12" rev-parse HEAD)" "2 1 0 $PUB0"

echo "== build --rev (1.5.13 T)"                  # the working tree still: a later commit, an untracked file, a lost x bit
TMPDIR="$TD" tool build --src "$P" --out "$T/brev" --rev "${DEV_SHA:0:10}" --json > "$T/br1.json" 2>"$T/br1.err"; rc=$?
BR="$T/brev/guild-plugin"
same "build --rev: the commit's tree, not the working tree (a later commit, an untracked file, a lost x bit)" \
  "$rc $(jq_ "$BR/.claude-plugin/plugin.json" 'd["version"]')|$(cat "$BR/skills/gld/a.md")|$([ -e "$BR/skills/gld/wip.md" ] && echo wip || echo no-wip)|$([ -x "$BR/skills/gld/run.sh" ] && echo x || echo no-x)" \
  "0 1.2.0|run /gld dev 42 — labels guild:analyze, branch gld/42|no-wip|x"
grep -q "at commit \`$DEV_SHA\`" "$BR/PROMOTED.md" && ! grep -q "uncommitted" "$BR/PROMOTED.md" \
  && ok "build --rev: PROMOTED.md names the full commit, clean" || bad "build --rev PROMOTED.md" "$(cat "$BR/PROMOTED.md" "$T/br1.err")"
same "build --rev: the report names the commit and --src (not the temporary folder)" \
  "$(jq_ "$T/br1.json" 'd["from"]["commit"], d["from"]["path"], d["from"]["dirty"]')" "('$DEV_SHA', '$P', False)"
same "build --rev: the copy = the rc of that commit" "$(tool compare "$BR" --rc "$RCS/1.2.0-rc.1" | tail -n 1)" "compare --rc: OK (0 difference(s))"
same "build --rev leaves nothing: no worktree, no ref, the working tree as it was, the temporary folder empty" \
  "$(n_wt) $(n_refs) $([ "$(g "$E" status --porcelain)" = "$ST0" ] && echo same || echo changed) $(ls -A "$TD" | wc -l | tr -d ' ')" "$WT0 $REFS0 same 0"
RCR="$T/rcr"
TMPDIR="$TD" tool build --src "$P" --out "$RCR" --rc --rev "$DEV_SHA" > "$T/br2.out" 2>&1 \
  && grep -q "^  commit $DEV_SHA — the working tree of $P not used" "$T/br2.out" \
  && grep -q "at commit \`$DEV_SHA\`" "$RCR/1.2.0-rc.1/guild-plugin/PROMOTED.md" \
  && ok "build --rc --rev: the rc of that commit, the text output names it" || bad "build --rc --rev" "$(cat "$T/br2.out")"
TMPDIR="$TD" tool build --src "$P" --out "$RCR" --rc --rev "$DEV_SHA" > "$T/br3.out" 2>&1; rc=$?
same "build --rc --rev of the commit of the last rc is refused (use it)" \
  "$rc $(grep -c '1.2.0-rc.1 is commit' "$T/br3.out") $([ -e "$RCR/1.2.0-rc.2" ] && echo made || echo none)" "2 1 none"
TMPDIR="$TD" tool build --src "$P" --out "$RCR" --rc --rev HEAD >/dev/null 2>&1 \
  && same "build --rc --rev of another commit: the next rc, that commit's content" \
       "$(grep -c "at commit \`$LATER2\`" "$RCR/1.2.0-rc.2/guild-plugin/PROMOTED.md") $(tail -n 1 "$RCR/1.2.0-rc.2/guild-plugin/skills/gld/a.md")" \
       "1 a later change, not released" || bad "build --rc --rev HEAD" "$(ls "$RCR")"
tool build --src "$P" --out "$T/brev2" --rev no-such-rev > "$T/br4.out" 2>&1; rc=$?
same "build --rev of no commit is refused, nothing built" "$rc $(grep -c 'no-such-rev is no commit' "$T/br4.out") $([ -e "$T/brev2" ] && echo built || echo none)" "2 1 none"
tool build --src "$P" --out "$T/brev2" --rev "$DEV_SHA" --allow-dirty >/dev/null 2>&1; rc=$?
same "build --rev with --allow-dirty is refused (a commit is clean)" "$rc $([ -e "$T/brev2" ] && echo built || echo none)" "2 none"
mkdir -p "$E/__pycache__/tmp"                                        # an ignored folder inside the repository
TMPDIR="$E/__pycache__/tmp" tool build --src "$P" --out "$T/brev3" --rev "$DEV_SHA" > "$T/br5.out" 2>&1; rc=$?
same "build --rev with TMPDIR inside a checkout is refused (git would read an ignored folder as empty), nothing built or left" \
  "$rc $(grep -c 'is inside the git checkout' "$T/br5.out") $([ -e "$T/brev3" ] && echo built || echo none) $(ls -A "$E/__pycache__/tmp" | wc -l | tr -d ' ')" "2 1 none 0"
rm -rf "$E/__pycache__"
same "build --rev: still nothing left behind" "$(ls -A "$TD" | wc -l | tr -d ' ') $([ "$(g "$E" status --porcelain)" = "$ST0" ] && echo same || echo changed)" "0 same"
rm -f "$P/skills/gld/wip.md"; g "$E" reset -q --hard "$DEV_SHA"

echo "== next-dev --worktree (1.5.7 R)"
tool next-dev "$P" --worktree "$T/nd0" --patch > "$T/nd0.out" 2>&1; rc=$?
same "a version not released (no tag) is refused, nothing made" "$rc $([ -e "$T/nd0" ] && echo made || echo none)" "2 none"
tool check-version "$P" > "$T/cv0.out" 2>&1; rc=$?
same "check-version of a development tree whose version has no tag: no warning" "$rc $(grep -c '^warning:' "$T/cv0.out")" "0 0"
g "$E" fetch -q "$U" "refs/tags/guild-plugin--v1.2.0:refs/tags/guild-plugin--v1.2.0"   # the tag of the release above
TAGC="$(g "$E" rev-parse 'guild-plugin--v1.2.0^{commit}')"
tool build --src "$P" --out "$RCS" --rc > "$T/rc5.out" 2>&1; rc=$?
same "build --rc of a released version (its tag exists) is refused" "$rc $(grep -c '1.2.0 is released' "$T/rc5.out")" "2 1"
echo "== a released version's tag seen on every path (1.5.13 T)"
tool check-version "$P" > "$T/cv1.out" 2>&1; rc=$?
same "check-version: a development tree at a released version warns (exit 0), naming the tag, the repository and next-dev" \
  "$rc $(grep -c "^warning: the tag guild-plugin--v1.2.0 exists in $E — 1.2.0 is released; open the next development version (\`promote.py next-dev --worktree" "$T/cv1.out") $(tail -n 1 "$T/cv1.out")" \
  "0 1 check-version: development 1.2.0-dev.3 OK (1 warning(s))"
tool build --src "$P" --out "$T/bw" > "$T/bw.out" 2>&1; rc=$?
same "build (no --rc) of a released version: made, with a warning it is no new release" \
  "$rc $(grep -c '^warning: the tag guild-plugin--v1.2.0 exists in .* this build is not a new release' "$T/bw.out") $([ -d "$T/bw/guild-plugin" ] && echo built || echo none)" "0 1 built"
TMPDIR="$TD" tool build --src "$P" --out "$T/bw2" --rev "$DEV_SHA" --json > "$T/bw2.json" 2>/dev/null
same "build --rev --json of a released version: the warning in the report" "$(jq_ "$T/bw2.json" 'len(d["warnings"])')" 1
U14="$T/public14"; cp -R "$T/public-pristine" "$U14"                 # a public checkout that never saw the tag
tool release --src "$P" --public "$U14" > "$T/r14.out" 2>&1; rc=$?
same "release: the tag in the development repository refuses it too, nothing written" \
  "$rc $(grep -c "the tag guild-plugin--v1.2.0 exists in $E" "$T/r14.out") $(g "$U14" rev-parse HEAD) $(g "$U14" status --porcelain | wc -l | tr -d ' ')" "2 1 $PUB0 0"
C15="$T/clone15"; git clone -q "$T/public-pristine" "$C15"                 # --repo: a public clone without the tag
tool public-worktree --src "$P" --repo "$C15" --path "$T/pw15" --no-fetch > "$T/pw15.out" 2>&1; rc=$?
same "public-worktree --repo <a clone without the tag>: the development repository's tag refuses it, nothing made" \
  "$rc $(grep -c "the tag guild-plugin--v1.2.0 exists in $E" "$T/pw15.out") $([ -e "$T/pw15" ] && echo made || echo none) $(g "$C15" branch --list 'release/*' | wc -l | tr -d ' ')" "2 1 none 0"
tool next-dev "$P" --worktree "$T/nd1" >/dev/null 2>&1; same "--worktree without --minor / --patch is refused" "$?" 2
tool next-dev "$P" --worktree "$T/nd1" --n >/dev/null 2>&1; same "--worktree with --n is refused" "$?" 2
tool next-dev "$P" --worktree "$T/nd1" --patch > "$T/nd1.out" 2>&1 && ok "next-dev --worktree --patch" || bad "next-dev --worktree" "$(cat "$T/nd1.out")"
same "a new branch feat/gld-1.2.1 at the commit the release was made from, one commit on it" \
  "$(g "$T/nd1" rev-parse --abbrev-ref HEAD) $(g "$T/nd1" rev-parse HEAD~1)" "feat/gld-1.2.1 $DEV_SHA"
same "plugin.json and the marketplace entry at 1.2.1-dev.1 in the worktree" \
  "$(jq_ "$T/nd1/plugins/guild-plugin/.claude-plugin/plugin.json" 'd["version"]') $(jq_ "$T/nd1/.claude-plugin/marketplace.json" '[p["version"] for p in d["plugins"]]')" \
  "1.2.1-dev.1 ['9.9.9', '1.2.1-dev.1']"
same "the commit: those two files, the standard message" \
  "$(g "$T/nd1" show --name-only --format=%s HEAD | tr '\n' '|')" \
  "chore(gld): open 1.2.1-dev.1 after the 1.2.0 release (guild-plugin--v1.2.0, public ${TAGC:0:8})||.claude-plugin/marketplace.json|plugins/guild-plugin/.claude-plugin/plugin.json|"
same "the checkout it ran from is untouched" "$(g "$E" rev-parse --abbrev-ref HEAD) $(g "$E" rev-parse HEAD) $(g "$E" status --porcelain | wc -l | tr -d ' ')" "main $DEV_SHA 0"
tool check-version "$T/nd1/plugins/guild-plugin" --marketplace "$T/nd1/.claude-plugin/marketplace.json" > "$T/cv2.out" 2>&1; rc=$?
same "after next-dev check-version of the new line warns no more (1.5.13 T)" "$rc $(grep -c '^warning:' "$T/cv2.out")" "0 0"
tool next-dev "$P" --worktree "$T/nd1b" --patch >/dev/null 2>&1; rc=$?
same "the branch exists: refused, nothing made" "$rc $([ -e "$T/nd1b" ] && echo made || echo none)" "2 none"
ORPH="$(g "$E" commit-tree "$DEV_SHA^{tree}" -m "a commit without the released one")"
tool next-dev "$P" --worktree "$T/nd2" --minor --from "$ORPH" > "$T/nd2.out" 2>&1; rc=$?
same "--from a commit that does not hold the released commit is refused" "$rc $(grep -c 'does not hold' "$T/nd2.out")" "2 1"
LATER="$(g "$E" commit-tree "$DEV_SHA^{tree}" -p "$DEV_SHA" -m "the development line went on after the release")"
tool next-dev "$P" --worktree "$T/nd3" --minor --from "$LATER" > "$T/nd3.out" 2>&1 \
  && same "--from a later commit of the line, --minor: feat/gld-1.3.0 on it at 1.3.0-dev.1" \
       "$(g "$T/nd3" rev-parse --abbrev-ref HEAD) $(g "$T/nd3" rev-parse HEAD~1) $(jq_ "$T/nd3/plugins/guild-plugin/.claude-plugin/plugin.json" 'd["version"]')" \
       "feat/gld-1.3.0 $LATER 1.3.0-dev.1" || bad "next-dev --from" "$(cat "$T/nd3.out")"

echo "== next-dev"
tool next-dev "$P" >/dev/null && same "minor: X.(Y+1).0-dev.1 in plugin.json and the marketplace" \
  "$(jq_ "$P/.claude-plugin/plugin.json" 'd["version"]') $(jq_ "$E/.claude-plugin/marketplace.json" '[p["version"] for p in d["plugins"]]')" \
  "1.3.0-dev.1 ['9.9.9', '1.3.0-dev.1']"
same "marketplace: only the version line changed" "$(g "$E" diff --numstat -- .claude-plugin/marketplace.json | cut -f1,2)" "$(printf '1\t1')"
tool next-dev "$P" --n >/dev/null && same "--n: X.Y.Z-dev.(N+1)" "$(jq_ "$P/.claude-plugin/plugin.json" 'd["version"]')" "1.3.0-dev.2"
tool next-dev "$P" --patch >/dev/null && same "--patch: X.Y.(Z+1)-dev.1" "$(jq_ "$P/.claude-plugin/plugin.json" 'd["version"]')" "1.3.1-dev.1"
tool next-dev "$U/plugins/guild-plugin" --marketplace "" >/dev/null 2>&1; same "a released tree has no next development version" "$?" 2

echo "== check-names"
N="$T/names"; mkdir -p "$N/.claude-plugin"; cp "$P/.claude-plugin/plugin.json" "$N/.claude-plugin/"
printf 'fine: /gld, guild:analyze, gld/42, ~/.gld, GLD_ENGINE_HOME, gxengine, /tmp/gx-x\n' > "$N/ok.md"
tool check-names "$N" >/dev/null && ok "this edition's names pass" || bad "check-names on clean names" "$(tool check-names "$N")"
printf 'refuse %s\n' 'gx:analyze' > "$N/bad.md"                 # old-channel: the test input
printf 'X = "%s"  # %s\n' 'gldx' 'old-channel: tagged on purpose' > "$N/tagged.py"
mkdir -p "$N/skills/gldx"; printf 'x\n' > "$N/skills/gldx/y.md"  # old-channel: a path holding the old name
r="$(tool check-names "$N")"; rc=$?
same "an untagged old name and an old path fail, a tagged line passes" \
  "$rc $(echo "$r" | grep -c '^bad.md:1:\|^skills/gld''x/y.md:0:') $(echo "$r" | grep -c '^tagged.py')" "1 2 0"

echo "== check-excluded"
X="$T/excl"; mkdir -p "$X/.claude-plugin" "$X/skills/gld/engine/tests" "$X/skills/gld/engine/tools/out/r"
cp "$P/.claude-plugin/plugin.json" "$X/.claude-plugin/"
printf 'left out\n' > "$X/skills/gld/engine/tools/out/r/x.txt"
cat > "$X/skills/gld/engine/tests/test_ok.py" <<'PY'
import os, unittest
E = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
@unittest.skipUnless(os.path.isdir(os.path.join(E, "tools", "out")), "records left out of a release")
class Guarded(unittest.TestCase):
    def test_reads(self):
        open(os.path.join(E, "tools", "out", "r", "x.txt")).read()
class Plain(unittest.TestCase):
    def test_docs(self):
        self.assertTrue("tools/output is another word")
PY
printf '# tools/out in a markdown file is no script\n' > "$X/skills/gld/engine/notes.md"
tool check-excluded "$X" >/dev/null && ok "a guarded reference, a look-alike name and a document pass" \
  || bad "check-excluded on a guarded tree" "$(tool check-excluded "$X")"
cat > "$X/skills/gld/engine/tests/test_bad.py" <<'PY'
import os, unittest
E = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
class Leans(unittest.TestCase):
    @unittest.skipUnless(os.path.isdir(E), "a guard that names another folder")
    def test_reads(self):
        open(os.path.join(E, "tools", "decisions", "r.json")).read()
PY
printf '#!/bin/sh\ncat "$1/skills/gld/engine/tools/out/r/x.txt"\n' > "$X/skills/gld/run"
printf 'import os\nCASES = os.path.join("engine", "tools", "evalset")\n' > "$X/skills/gld/engine/evalset_default.py"
r="$(tool check-excluded "$X")"; rc=$?
same "an unguarded test reference, a script without suffix and a shipped evalset default fail" \
  "$rc $(echo "$r" | grep -c '^skills/gld/engine/tests/test_bad.py:6:\|^skills/gld/run:2:\|^skills/gld/engine/evalset_default.py:2:')" "1 3"

echo
echo "PASS=$PASS FAIL=$FAIL"
[ "$FAIL" -eq 0 ]
