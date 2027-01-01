#!/usr/bin/env bash
# guild-plugin engine tests: unittest discover over skills/gld/engine/tests (standard library only).
#   python3 -I (no cwd / PYTHON* on the import path), -B (no __pycache__ in the plugin).
#   1.5.13 P X11: a heavy job of the machine like run_all — tests/engine_test.py holds the heavy-job lock for the run
#   (held by another heavy job: not started, exit 3; --wait-lock waits for it).
# Usage: bash plugins/guild-plugin/tests/engine_test.sh [--wait-lock] [-v] [-k pattern]
set -uo pipefail
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd -P)"
exec python3 -I -B "$HERE/engine_test.py" "$@"
