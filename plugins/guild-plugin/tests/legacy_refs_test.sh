#!/usr/bin/env bash
# 1.2.0 K2 (v120/plan-6-7.md): the old stage commands analyze·design·implement·debug·refactor·test·qa and batch are
# gone, and what the remaining LLM commands point at is there — read only, nothing runs.
#   A  the eight command files are gone; SKILL.md routes exactly the command files that exist
#   B  no user-facing text (SKILL.md, help.md, the READMEs, the CLAUDE.md template) offers a removed command
#   C  no remaining command reads or routes to a removed file, or tells the human to type a removed command; the
#      0.98.7 bodies of dev.md, resume.md and status.md are skipped only while they say "do not execute them"
#   D  every <<SKILL_DIR>>/ path, commands/ path, `_atom.md` and .claude/agents/<role>.md a command or atom names is
#      there: the role has its template (installed by init/update) and its 1.2.0 profile (data/roles/profiles)
# Atoms (commands/atoms/) still cite the removed files as the 0.98.7 rule a sentence came from (SKILL.md says so);
# those citations are not checked by C.
set -uo pipefail
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd -P)"
GLD="${1:-$HERE/../skills/gld}"
[ -d "$GLD/commands" ] || { echo "missing: $GLD/commands" >&2; exit 1; }
PY="${PY:-python3}"
"$PY" -c "pass" >/dev/null 2>&1 || { echo "FAIL  $PY is not usable — this suite is python-based" >&2; exit 1; }

"$PY" -I - "$GLD" <<'PYX'
import glob, os, re, sys

gld = sys.argv[1]
plugin = os.path.dirname(os.path.dirname(gld))
REMOVED = ("analyze", "design", "implement", "debug", "refactor", "test", "qa", "batch")
LEGACY = ("dev.md", "resume.md", "status.md")          # 0.98.7 body kept as the reference, not executed
LEGACY_BANNER = "do not execute them"
ok = bad = 0


def check(name, cond, why=""):
    global ok, bad
    if cond:
        ok += 1
        print(f"  PASS  {name}")
    else:
        bad += 1
        print(f"  FAIL  {name}" + (f" — {why}" if why else ""))


def read(rel, base=gld):
    with open(os.path.join(base, rel), encoding="utf-8") as f:
        return f.read()


def lines_of(rel):
    return list(enumerate(read(rel).split("\n"), 1))


cmd_docs = sorted(os.path.relpath(p, gld) for p in glob.glob(os.path.join(gld, "commands", "**", "*.md"), recursive=True))
atoms = [r for r in cmd_docs if r.startswith("commands/atoms/")]
commands = [r for r in cmd_docs if r not in atoms]
skill = read("SKILL.md")
valid_line = next((l for l in skill.split("\n") if l.startswith("- Valid commands: ")), "")
valid = re.findall(r"`([a-z-]+)`", valid_line)
top = sorted(os.path.basename(r)[:-3] for r in commands if r.count("/") == 1)

print("== A  the removed command files and the routing")
for name in REMOVED:
    check(f"commands/{name}.md is gone", not os.path.exists(os.path.join(gld, "commands", f"{name}.md")))
check("SKILL.md has a Valid commands line", bool(valid))
check("SKILL.md routes no removed command", not set(valid) & set(REMOVED), f"{sorted(set(valid) & set(REMOVED))}")
check("every routed command has its file", set(valid) <= set(top), f"no file: {sorted(set(valid) - set(top))}")
check("every top-level command file is routed", set(top) <= set(valid), f"not routed: {sorted(set(top) - set(valid))}")
check("SKILL.md says the stage commands were removed in 1.2.0", "were removed in 1.2.0" in skill)

print("== B  user-facing text offers no removed command")
gld_removed = re.compile(r"/gld (%s)\b" % "|".join(REMOVED))
facing = [("SKILL.md", gld), ("commands/help.md", gld), ("templates/CLAUDE.md.tmpl", gld),
          ("README.md", plugin), ("README.ko.md", plugin), ("README.ja.md", plugin)]
for rel, base in facing:
    hits = [n for n, l in enumerate(read(rel, base).split("\n"), 1) if gld_removed.search(l)]
    check(f"{rel}: no /gld <removed>", not hits, f"lines {hits}")
help_cmds = set(re.findall(r"^  /gld ([a-z-]+)", read("commands/help.md"), re.M))
check("help.md lists only routed commands", help_cmds <= set(valid), f"{sorted(help_cmds - set(valid))}")
for rel, base in facing[3:]:
    dev_line = next((l for l in read(rel, base).split("\n") if l.startswith(("**Develop**", "**개발**", "**開発**"))), "")
    listed = set(re.findall(r"`([a-z]+)(?: [^`]*)?`", dev_line.split("—")[-1] if "—" in dev_line else dev_line))
    check(f"{rel}: the Develop command line lists no removed command", dev_line and not listed & set(REMOVED),
          f"{sorted(listed & set(REMOVED))}")

print("== C  no remaining command reads, routes to or offers a removed command")
removed_path = re.compile(r"commands/(%s)\.md\b" % "|".join(REMOVED))
gld_any = re.compile(r"/gld ([a-z][a-z-]*)")
for rel in commands:
    if os.path.basename(rel) in LEGACY and rel.count("/") == 1:
        check(f"{rel}: its 0.98.7 body says it is not executed", LEGACY_BANNER in read(rel))
        continue
    hits = [n for n, l in lines_of(rel) if removed_path.search(l)]
    check(f"{rel}: no path to a removed command file", not hits, f"lines {hits}")
    offered = [(n, m.group(1)) for n, l in lines_of(rel) for m in gld_any.finditer(l) if m.group(1) not in valid]
    check(f"{rel}: every /gld <command> is routed", not offered, f"{offered}")
hits = [n for n, l in enumerate(skill.split("\n"), 1) if removed_path.search(l)]
check("SKILL.md: no path to a removed command file", not hits, f"lines {hits}")

print("== D  what the commands and atoms name is there")
skill_path = re.compile(r"<<SKILL_DIR>>/([A-Za-z0-9_./-]+)")
cmd_path = re.compile(r"(?<![\w/.<>-])commands/([A-Za-z0-9_./-]+\.(?:md|py))")
atom_name = re.compile(r"`(_[a-z_]+\.md)`")
role_path = re.compile(r"\.claude/agents/([a-z-]+)\.md")
seen = {"skill": 0, "cmd": 0, "atom": 0, "role": 0}
for rel in ["SKILL.md"] + cmd_docs:
    legacy = os.path.basename(rel) in LEGACY and rel.count("/") == 1
    missing = []
    for n, l in lines_of(rel):
        for m in skill_path.finditer(l):
            p = m.group(1).rstrip(".,/")
            seen["skill"] += 1
            if legacy and removed_path.search("commands/" + p.split("commands/")[-1]):
                continue                                   # the 0.98.7 stage table of dev.md
            if not os.path.exists(os.path.join(gld, p)):
                missing.append((n, p))
        for m in cmd_path.finditer(l):
            if legacy or removed_path.search(m.group(0)):
                continue                                   # C judges the removed ones
            seen["cmd"] += 1
            if not os.path.exists(os.path.join(gld, "commands", m.group(1))):
                missing.append((n, "commands/" + m.group(1)))
        for m in atom_name.finditer(l):
            seen["atom"] += 1
            if not os.path.exists(os.path.join(gld, "commands", "atoms", m.group(1))):
                missing.append((n, m.group(1)))
        for m in role_path.finditer(l):
            r = m.group(1)
            seen["role"] += 1
            if not os.path.exists(os.path.join(gld, "templates", "agents", r + ".md")):
                missing.append((n, f"templates/agents/{r}.md"))
            if not os.path.exists(os.path.join(gld, "engine", "data", "roles", "profiles", r + ".md")):
                missing.append((n, f"engine/data/roles/profiles/{r}.md"))
    check(f"{rel}: every named file is there", not missing, f"{missing[:6]}")

check(f"the scan saw the references (not vacuous): {seen}",
      seen["skill"] >= 50 and seen["cmd"] >= 20 and seen["atom"] >= 50 and seen["role"] >= 10)

print(f"결과: PASS={ok} FAIL={bad}")
sys.exit(1 if bad else 0)
PYX
