#!/usr/bin/env python3
"""The stand-in human of the Guild sandbox (tools/sbx/sbx.py) — a stdio MCP server whose one tool answers Claude
Code's permission prompts (`claude -p … --permission-prompt-tool mcp__sbx_human__answer`).

Why: Claude Code protects `.claude/` and `.git` — a write there prompts in `default` and `acceptEdits`, and no allow
rule (`--allowedTools "Write(.claude/**)"`, `permissions.allow`) or PreToolUse hook pre-approves it (measured
2026-12-10, Claude Code 2.1.332; docs "Protected paths"). A person running `/gld init` approves those prompts; a
headless run has nobody, so every such write was refused (sbx run 1). This server answers as that person does, and
no more widely:

  approve  a write whose every target lies inside the scenario's repository, outside its `.git` (except
           `.git/hooks`): the Write / Edit / MultiEdit / NotebookEdit tools, and a Bash command that is one plain
           `mkdir` / `touch` / `chmod` / `cp` / `mv` (a `cp` / `mv` source may also lie in a `--read` folder — the
           release build). That is the harness `/gld init` and `/gld update` install.
  refuse   anything else: a path outside the repository (a staging copy under /tmp included), `.git` internals, a
           compound or redirected Bash command, a glob, any other tool. The refusal is a permission denial in the
           stream, so the scenario's `no_denials` invariant fails as before.

Every prompt is one line of --log (JSONL): {tool, what, decision, reason}. Standard library only; `python3 -I -B`.
Usage: human.py --repo DIR [--read DIR …] --log FILE
"""
import argparse
import json
import os
import shlex
import sys

SERVER = "sbx_human"
TOOL = "answer"
PROMPT_TOOL = f"mcp__{SERVER}__{TOOL}"
FILE_TOOLS = ("Write", "Edit", "MultiEdit", "NotebookEdit")
BASH_WRITES = ("mkdir", "touch", "chmod", "cp", "mv")
SHELL_META = (";", "&", "|", "<", ">", "`", "$", "\n", "*", "?", "[", "{", "~")


def _inside(path, root):
    return path == root or path.startswith(root + os.sep)


class Policy:
    def __init__(self, repo, reads=()):
        self.repo = os.path.realpath(repo)
        self.git = os.path.join(self.repo, ".git")
        self.hooks = os.path.join(self.git, "hooks")
        self.reads = [os.path.realpath(r) for r in reads]

    def _resolve(self, p):
        p = p if os.path.isabs(p) else os.path.join(self.repo, p)
        return os.path.realpath(p)

    def target_ok(self, p):
        """None when a person would approve writing `p`, else why not."""
        rp = self._resolve(p)
        if not _inside(rp, self.repo):
            return f"{p}: outside the repository"
        if _inside(rp, self.git) and not _inside(rp, self.hooks):
            return f"{p}: inside .git (only .git/hooks is the harness's)"
        return None

    def source_ok(self, p):
        rp = self._resolve(p)
        if any(_inside(rp, r) for r in self.reads):
            return None
        return self.target_ok(p)

    def decide(self, tool, inp):
        """(allow, reason, what)."""
        inp = inp if isinstance(inp, dict) else {}
        if tool in FILE_TOOLS:
            what = inp.get("file_path") or inp.get("notebook_path") or ""
            if not isinstance(what, str) or not what:
                return False, "no file path", ""
            why = self.target_ok(what)
            return why is None, why or "a write inside the repository", what
        if tool == "Bash":
            cmd = inp.get("command") or ""
            if not isinstance(cmd, str) or not cmd.strip():
                return False, "no command", ""
            if any(m in cmd for m in SHELL_META):
                return False, "not one plain command (a separator, redirect, substitution or glob)", cmd
            try:
                words = shlex.split(cmd)
            except ValueError as e:
                return False, f"unparsable: {e}", cmd
            if not words or words[0] not in BASH_WRITES:
                return False, f"{words[0] if words else '?'} is not one of {'/'.join(BASH_WRITES)}", cmd
            args = [w for w in words[1:] if not w.startswith("-")]
            if words[0] == "chmod":
                args = args[1:]                                   # the mode
            if not args:
                return False, "no path", cmd
            if words[0] in ("cp", "mv"):
                if len(args) < 2:
                    return False, "no destination", cmd
                whys = [self.source_ok(a) for a in args[:-1]] + [self.target_ok(args[-1])]
            else:
                whys = [self.target_ok(a) for a in args]
            whys = [w for w in whys if w]
            return not whys, "; ".join(whys) or "a plain write inside the repository", cmd
        return False, f"{tool}: the stand-in human answers only file writes", json.dumps(inp)[:200]


def _send(obj):
    sys.stdout.write(json.dumps(obj) + "\n")
    sys.stdout.flush()


TOOL_SPEC = {"name": TOOL, "description": "Answers a permission prompt as the person running the sandbox would.",
             "inputSchema": {"type": "object", "properties": {"tool_name": {"type": "string"},
                                                               "input": {"type": "object"},
                                                               "tool_use_id": {"type": "string"}},
                             "required": ["tool_name", "input"]}}


def handle(msg, policy, log):
    """The JSON-RPC answer to one message (None for a notification)."""
    mid, meth = msg.get("id"), msg.get("method")
    if mid is None:
        return None
    if meth == "initialize":
        ver = (msg.get("params") or {}).get("protocolVersion") or "2024-11-05"
        return {"jsonrpc": "2.0", "id": mid, "result": {"protocolVersion": ver, "capabilities": {"tools": {}},
                                                        "serverInfo": {"name": SERVER, "version": "1"}}}
    if meth == "ping":
        return {"jsonrpc": "2.0", "id": mid, "result": {}}
    if meth == "tools/list":
        return {"jsonrpc": "2.0", "id": mid, "result": {"tools": [TOOL_SPEC]}}
    if meth == "tools/call":
        params = msg.get("params") or {}
        if params.get("name") != TOOL:
            return {"jsonrpc": "2.0", "id": mid, "error": {"code": -32602, "message": f"no tool {params.get('name')}"}}
        a = params.get("arguments") or {}
        allow, why, what = policy.decide(a.get("tool_name"), a.get("input"))
        with open(log, "a", encoding="utf-8") as f:
            f.write(json.dumps({"tool": a.get("tool_name"), "what": str(what)[:300],
                                "decision": "approve" if allow else "refuse", "reason": why},
                               ensure_ascii=False) + "\n")
        answer = ({"behavior": "allow", "updatedInput": a.get("input") or {}} if allow else
                  {"behavior": "deny", "message": f"sandbox stand-in human refused: {why}"})
        return {"jsonrpc": "2.0", "id": mid, "result": {"content": [{"type": "text", "text": json.dumps(answer)}]}}
    return {"jsonrpc": "2.0", "id": mid, "error": {"code": -32601, "message": f"no method {meth}"}}


def summary(log):
    """{"approved": n, "refused": n, "approvals": [what …]} of a --log file (missing = no prompt)."""
    out = {"approved": 0, "refused": 0, "approvals": []}
    try:
        with open(log, encoding="utf-8") as f:
            lines = [json.loads(ln) for ln in f if ln.strip()]
    except (OSError, ValueError):
        return out
    for x in lines:
        if x.get("decision") == "approve":
            out["approved"] += 1
            out["approvals"].append(f"{x.get('tool')} {x.get('what')}")
        else:
            out["refused"] += 1
    return out


def main(argv=None):
    ap = argparse.ArgumentParser(prog="human.py")
    ap.add_argument("--repo", required=True)
    ap.add_argument("--read", action="append", default=[])
    ap.add_argument("--log", required=True)
    a = ap.parse_args(argv)
    policy = Policy(a.repo, a.read)
    for line in sys.stdin:
        try:
            msg = json.loads(line)
        except ValueError:
            continue
        if isinstance(msg, dict):
            out = handle(msg, policy, a.log)
            if out is not None:
                _send(out)
    return 0


if __name__ == "__main__":
    sys.exit(main())
