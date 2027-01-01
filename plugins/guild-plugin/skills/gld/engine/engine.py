#!/usr/bin/env -S python3 -I
"""guild-plugin engine entry point. Run as `python3 -I <this file> <command> …` (gxengine/cli.py).

`-I` keeps the current directory and PYTHON* variables out of the import path, so this
file puts its own directory (the plugin install path) first — never the worktree.
No __pycache__ beside the plugin's modules (1.5.13 P2): `-I` ignores PYTHONDONTWRITEBYTECODE, so this file sets
sys.dont_write_bytecode itself, before any gxengine import — the documented line stays `python3 -I <this file> …`
(the prefix a person's sandbox.excludedCommands / permission rule lists, commands/engine/dev.md step 1.3) and writes
no bytecode without a `-B` word.
"""

import os
import sys

sys.dont_write_bytecode = True
sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))

from gxengine import cli, lifecycle  # noqa: E402

if __name__ == "__main__":
    lifecycle.line_buffered_output()          # 1.5.1 M3-D2: a log file gets each line as it is written
    sys.exit(cli.main(sys.argv[1:]))
