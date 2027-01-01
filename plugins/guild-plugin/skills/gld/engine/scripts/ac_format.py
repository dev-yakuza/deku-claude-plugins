#!/usr/bin/env -S python3 -I -B
"""Plugin check script `ac-format` (design §3.1 start procedure, I6) — U15.

Contract of every plugin check script (codes.PluginCommand):
  run by the engine under srt with the developer boundary, cwd = the Issue worktree,
  `python3 -I -B <plugin root>/skills/gld/engine/scripts/<script>.py --issue <N>`
  (ac-format also takes `--stage <n>` — the engine stage, 2 when absent — and, from stage 3,
  `--deferred R3,R5` — the requirement rows a replan deferred, E30; 1.2.0 L5: `--fields stage-select` — the
  analysis may also say docs-only / config-only and `surfaces`, acparse.STAGE_SELECT_*; 1.2.0 R8b: `--fields methods`
  — it may also have a `## Methods` section naming methods of policy.methods' table; both: `stage-select,methods`;
  1.4.0 P8: `--repo-methods id:kind,…` with `--fields methods` — the methods a repository's contract overrides add);
  exit 0 = pass, 1 = fail (reasons on stdout, one per line), 2 = cannot judge (also red).
  Writes nothing (the tree must stay clean, §4.4-2).

ac-format: docs/specs/<N>/analysis.md has a parseable AC set and the analysis structure
fields (gxengine.acparse.check_format). on_fail back_to analyze (max 2) — plugin-fixed.
The priority mark is written `(must)` / `(should)` (lint-safe); it is part of the AC text
and not checked, so the old `[must]` still passes.
Exit 2: the file is a link / not a regular file / not UTF-8, bad arguments, or a crash.
"""

import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.realpath(__file__))))

from gxengine import acparse  # noqa: E402


USAGE = ("usage: ac_format.py --issue <N> [--stage <n>] [--deferred R3,R5] [--fields stage-select,methods] "
         "[--repo-methods <id>:<kind>,…]\n")
FIELDS = ("stage-select", "methods")
_NAME = re.compile(r"[a-z][a-z0-9]*(-[a-z0-9]+)*")


def _number(text):
    return int(text) if text.isascii() and text.isdigit() and int(text) >= 1 else None


def _rows(text):
    rows = text.split(",")
    return rows if len(set(rows)) == len(rows) and all(acparse.ROW_ID.fullmatch(r) for r in rows) else None


def _fields(text):
    names = text.split(",")
    return frozenset(names) if len(set(names)) == len(names) and set(names) <= set(FIELDS) else None


def _repo_methods(text):
    """1.4.0 P8: `id:kind,…` — the methods a repository's contract overrides add for the Issue (the engine gives them;
    the plugin's table does not have them)."""
    out = {}
    for pair in text.split(","):
        mid, sep, kind = pair.partition(":")
        if not sep or mid in out or not _NAME.fullmatch(mid) or not _NAME.fullmatch(kind):
            return None
        out[mid] = kind
    return out


OPTIONS = {"--issue": ("issue", _number), "--stage": ("stage", _number), "--deferred": ("deferred", _rows),
           "--fields": ("fields", _fields), "--repo-methods": ("repo_methods", _repo_methods)}


def parse_args(argv):
    """{"issue", "stage", "deferred", "stage_select", "methods"} from `--issue <N> [--stage <n>] [--deferred R3,R5]
    [--fields stage-select,methods]` (each option once, any order; --deferred and --fields need stage ≥ 3; --fields
    names FIELDS, each once); None when the arguments are anything else (fail-closed)."""
    if len(argv) % 2:
        return None
    out = {}
    for opt, value in zip(argv[::2], argv[1::2]):
        key, read = OPTIONS.get(opt, (None, None))
        if key is None or key in out:
            return None
        out[key] = read(value)
        if out[key] is None:
            return None
    if "issue" not in out or (("deferred" in out or "fields" in out) and out.get("stage", 2) < 3):
        return None
    if "repo_methods" in out and "methods" not in out.get("fields", ()):
        return None
    fields = out.pop("fields", frozenset())
    return {"stage": 2, "deferred": [], "repo_methods": {}, **out, "stage_select": "stage-select" in fields,
            "methods": "methods" in fields}


def _methods(repo=None):
    """{method id: kind} of policy.methods' table (1.2.0 R8b) — read only with `--fields methods` — and the
    repository's (`--repo-methods`, 1.4.0 P8; an id of the plugin's or a kind it lacks is not added)."""
    from gxengine.policy import methods
    out = {m["id"]: kind for kind, t in methods.table().items() for m in t["methods"]}
    out.update({mid: kind for mid, kind in (repo or {}).items() if mid not in out and kind in methods.table()})
    return out


def main(argv):
    args = parse_args(argv)
    if args is None:
        sys.stderr.write(USAGE)
        return acparse.EXIT_CANNOT_JUDGE
    try:
        code, lines = acparse.check_format(os.getcwd(), args["issue"], args["stage"], args["deferred"],
                                           args["stage_select"],
                                           _methods(args["repo_methods"]) if args["methods"] else None)
    except Exception as e:  # a crash is "cannot judge", never a pass
        sys.stderr.write(f"ac-format: internal error — NOT judged ({type(e).__name__}: {e})\n")
        return acparse.EXIT_CANNOT_JUDGE
    for line in lines:
        sys.stdout.write(line + "\n")
    return code


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
