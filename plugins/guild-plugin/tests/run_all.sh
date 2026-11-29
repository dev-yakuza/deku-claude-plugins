#!/usr/bin/env bash
# Every guild-plugin test at once: the engine unittest suite in shards beside the shell tests (tests/run_all.py).
# The same tests and checks as engine_test.sh + every other tests/*_test.sh in a row; standard library only,
# python3 -I -B (no __pycache__ in the plugin from the runner).
# Usage: bash plugins/guild-plugin/tests/run_all.sh [--shards N] [-j J] [--only engine|shell] [--save-times] [--keep]
set -uo pipefail
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd -P)"
exec python3 -I -B "$HERE/run_all.py" "$@"
