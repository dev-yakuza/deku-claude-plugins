#!/usr/bin/env bash
# The guild-plugin tests a change since <base-ref> can reach (import graph + file names; everything when unsure),
# run in parallel by run_all.py. For the development loop — a release runs run_all.sh (everything).
# Usage: bash plugins/guild-plugin/tests/affected.sh <base-ref> [--list] [run_all options…]
set -uo pipefail
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd -P)"
exec python3 -I -B "$HERE/affected.py" "$@"
