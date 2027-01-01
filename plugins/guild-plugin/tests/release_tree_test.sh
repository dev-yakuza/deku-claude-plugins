#!/usr/bin/env bash
# The real plugin tree and the release tool (single name since 11-28): no name of the retired development channel
# outside an `old-channel:` line (check-names), no shipped script leaning on a folder build leaves out (check-excluded),
# and — in the development tree — a release copy built from it is the
# same tree but its version and PROMOTED.md (build + compare + check-version). In a released tree the build part is
# skipped (a release is no build source).
# Usage: bash plugins/guild-plugin/tests/release_tree_test.sh
set -uo pipefail
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd -P)"
ROOT="$(cd "$HERE/.." && pwd -P)"
PY="${PYTHON:-python3}"
TOOL="$ROOT/tools/promote/promote.py"
PASS=0; FAIL=0
ok()  { PASS=$((PASS+1)); echo "  PASS  $1"; }
bad() { FAIL=$((FAIL+1)); echo "  FAIL  $1"; [ -n "${2:-}" ] && echo "$2" | head -n 30; }
T="$(mktemp -d)"; trap 'rm -rf "$T"' EXIT
tool() { "$PY" -I -B "$TOOL" "$@"; }

out="$(tool check-names "$ROOT" 2>&1)" && ok "check-names: $(echo "$out" | tail -n 1)" || bad "check-names" "$out"
# what build leaves out is needed by no test outside a skip guard → the dev tree's green run speaks for the copy
out="$(tool check-excluded "$ROOT" 2>&1)" && ok "check-excluded: $(echo "$out" | tail -n 1)" || bad "check-excluded" "$out"
VER="$("$PY" -I -c 'import json,sys; print(json.load(open(sys.argv[1]))["version"])' "$ROOT/.claude-plugin/plugin.json")"
case "$VER" in
  *-dev.*)
    out="$(tool build --src "$ROOT" --out "$T/b" --allow-dirty 2>&1)" && ok "build: $(echo "$out" | head -n 1 | sed "s|$T|<tmp>|")" \
      || bad "build" "$out"
    B="$T/b/guild-plugin"
    out="$(tool compare "$B" --src "$ROOT" 2>&1)" && ok "compare: the release copy = this tree" || bad "compare" "$out"
    printf '{"plugins": [{"name": "guild-plugin", "version": "%s"}]}\n' "${VER%-dev.*}" > "$T/m.json"
    out="$("$PY" -I -B "$B/tools/promote/promote.py" check-version "$B" --marketplace "$T/m.json" 2>&1)" \
      && ok "the copy's own tool: $(echo "$out" | tail -n 1)" || bad "check-version of the copy" "$out"
    [ ! -e "$B/skills/gld/engine/tools/out" ] && ok "the development records are not released" || bad "tools/out released"
    [ -f "$B/tools/sbx/sbx.py" ] && grep -q "Shipped in the public release" "$B/tools/sbx/README.md" \
      && ok "tools/sbx is released and its README says so (H10)" || bad "tools/sbx left out, or its README does not say it ships"
    ;;
  *) ok "a released tree ($VER): no build from it" ;;
esac

echo; echo "PASS=$PASS FAIL=$FAIL"
[ "$FAIL" = 0 ]
