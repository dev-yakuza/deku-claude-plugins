#!/usr/bin/env bash
# The version rule (single name since 11-28) — `promote.py check-version`:
#   development tree: X.Y.Z-dev.N, X.Y.Z = the next public version (a marketplace entry, if any, has the same version);
#   released tree: X.Y.Z = the development version it was built from without -dev.N (PROMOTED.md; the first promotion's
#   1.0.0 came from -exp.N), the marketplace entry has the same version (plugin.json and marketplace.json change
#   together — CLAUDE.md) and, when it points at a git ref, at guild-plugin--vX.Y.Z.
#   This plugin is checked as it is (with the marketplace file of the repository it sits in, when there is one — the
#   public repository's CI runs this), then synthetic trees, good and broken.
# Usage: bash plugins/guild-plugin/tests/version_rule_test.sh
set -uo pipefail
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd -P)"
ROOT="$(cd "$HERE/.." && pwd -P)"
PY="${PYTHON:-python3}"
TOOL="$ROOT/tools/promote/promote.py"
PASS=0; FAIL=0
ok()  { PASS=$((PASS+1)); echo "  PASS  $1"; }
bad() { FAIL=$((FAIL+1)); echo "  FAIL  $1"; [ -n "${2:-}" ] && echo "$2" | head -n 20; }
T="$(mktemp -d)"; trap 'rm -rf "$T"' EXIT
check() { "$PY" -I -B "$TOOL" check-version "$@" > "$T/out" 2>&1; echo $?; }
same_rc() { [ "$2" = "$3" ] && ok "$1" || bad "$1 (rc $2, expected $3)" "$(cat "$T/out")"; }

# --- this plugin ---------------------------------------------------------------------------------------------------
MK=""
[ -f "$ROOT/../../.claude-plugin/marketplace.json" ] && MK="$(cd "$ROOT/../../.claude-plugin" && pwd -P)/marketplace.json"
if [ -n "$MK" ]; then rc="$(check "$ROOT" --marketplace "$MK")"; else rc="$(check "$ROOT")"; fi
[ "$rc" = 0 ] && ok "this plugin: $(tail -n 1 "$T/out")${MK:+ (with $MK)}" || bad "this plugin breaks the version rule" "$(cat "$T/out")"

# --- synthetic trees -----------------------------------------------------------------------------------------------
tree() {  # tree DIR NAME VERSION [PROMOTED-FROM]
  mkdir -p "$1/.claude-plugin"
  printf '{"name": "%s", "version": "%s"}\n' "$2" "$3" > "$1/.claude-plugin/plugin.json"
  [ -n "${4:-}" ] && printf -- '- promoted from: guild-plugin %s (`x`)\n' "$4" > "$1/PROMOTED.md"
  return 0
}
market() { printf '{"plugins": [{"name": "%s", "version": "%s"%s}]}\n' "$2" "$3" "${4:-}" > "$1"; }
tree "$T/dev" guild-plugin 1.2.0-dev.2
same_rc "development X.Y.Z-dev.N passes" "$(check "$T/dev")" 0
tree "$T/dev2" guild-plugin 1.2.0-exp.2
same_rc "the retired -exp.N without PROMOTED.md fails" "$(check "$T/dev2")" 1
market "$T/m1.json" guild-plugin 1.2.0-dev.1
same_rc "development: a marketplace entry with another version fails" "$(check "$T/dev" --marketplace "$T/m1.json")" 1
market "$T/m0.json" other-plugin 1.0.0
same_rc "development: no entry of its own in the marketplace passes" "$(check "$T/dev" --marketplace "$T/m0.json")" 0
tree "$T/other" guild-exp 1.2.0-dev.2                                      # old-channel: another plugin's tree
same_rc "another plugin name is refused" "$(check "$T/other")" 2
tree "$T/st" guild-plugin 1.2.0 1.2.0-dev.7
market "$T/m2.json" guild-plugin 1.2.0
same_rc "release X.Y.Z built from X.Y.Z-dev.N passes" "$(check "$T/st" --marketplace "$T/m2.json")" 0
same_rc "release without a marketplace file passes" "$(check "$T/st")" 0
tree "$T/first" guild-plugin 1.0.0 1.0.0-exp.5
same_rc "the first promotion (1.0.0 from -exp.5) passes" "$(check "$T/first")" 0
tree "$T/st3" guild-plugin 1.2.1 1.2.0-dev.7
same_rc "release that is not its source version without -dev.N fails" "$(check "$T/st3")" 1
grep -q "so the version is 1.2.0, not 1.2.1" "$T/out" && ok "… and says which version it should be" || bad "no expected version" "$(cat "$T/out")"
tree "$T/st4" guild-plugin 1.2.0
same_rc "release without PROMOTED.md fails (made by hand)" "$(check "$T/st4")" 1
market "$T/m3.json" guild-plugin 1.1.0
same_rc "release: plugin.json and the marketplace entry differ → fails" "$(check "$T/st" --marketplace "$T/m3.json")" 1
grep -q "update both" "$T/out" && ok "… and says to update both files" || bad "no 'update both'" "$(cat "$T/out")"
printf '{"plugins": []}\n' > "$T/m4.json"
same_rc "release: no marketplace entry fails" "$(check "$T/st" --marketplace "$T/m4.json")" 1
market "$T/m5.json" guild-plugin 1.2.0 ', "source": {"source": "git-subdir", "ref": "guild-plugin--v1.2.0"}'
same_rc "release: an entry at its own tag passes" "$(check "$T/st" --marketplace "$T/m5.json")" 0
market "$T/m6.json" guild-plugin 1.2.0 ', "source": {"source": "git-subdir", "ref": "guild-plugin--v1.1.0"}'
same_rc "release: an entry at another tag fails" "$(check "$T/st" --marketplace "$T/m6.json")" 1
tree "$T/bad" guild-plugin 1.2
same_rc "a version that is neither form fails" "$(check "$T/bad")" 1

# --- 1.5.13 T: a development tree at a released version (its repository holds the tag) — a warning, not a failure --
export GIT_CONFIG_GLOBAL="$T/gitconfig" GIT_CONFIG_NOSYSTEM=1
printf '[user]\n\tname = t\n\temail = t@example.invalid\n[core]\n\thooksPath = /dev/null\n' > "$GIT_CONFIG_GLOBAL"
G="$T/repo"; tree "$G/plugins/guild-plugin" guild-plugin 1.2.0-dev.2
git -C "$G" init -q && git -C "$G" add -A && git -C "$G" commit -q -m dev && git -C "$G" tag guild-plugin--v1.1.0
same_rc "development, the tag of another version only: passes" "$(check "$G/plugins/guild-plugin")" 0
grep -q "^warning:" "$T/out" && bad "… with no warning" "$(cat "$T/out")" || ok "… with no warning"
git -C "$G" tag -a guild-plugin--v1.2.0 -m released
same_rc "development at a released version (the tag of X.Y.Z exists): still passes" "$(check "$G/plugins/guild-plugin")" 0
grep -q "^warning: the tag guild-plugin--v1.2.0 exists in $(cd "$G" && pwd -P) — 1.2.0 is released; open the next development version" "$T/out" \
  && [ "$(tail -n 1 "$T/out")" = "check-version: development 1.2.0-dev.2 OK (1 warning(s))" ] \
  && ok "… warns: the tag, the repository, next-dev; the last line counts it" || bad "no warning for a released version" "$(cat "$T/out")"
tree "$G/plugins/guild-plugin" guild-plugin 1.2.0 1.2.0-dev.2
same_rc "a released tree beside its own tag: passes, no warning (the public CI)" "$(check "$G/plugins/guild-plugin")" 0
grep -q "^warning:" "$T/out" && bad "… a released tree warned" "$(cat "$T/out")" || ok "… no warning for a released tree"

echo; echo "PASS=$PASS FAIL=$FAIL"
[ "$FAIL" = 0 ]
