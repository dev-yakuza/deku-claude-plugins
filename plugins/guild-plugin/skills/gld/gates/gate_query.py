#!/usr/bin/env python3
"""
gate_query.py — the PreToolUse(Bash) gate of a judge or writer session in code mode (1.2.0 R4a, plan-4-5 §3.1).

Code mode gives a reading role Bash for exactly one thing: `gldq <subcommand> …`, the read-only code query tool
(engine/gxengine/codequery.py, engine/scripts/gldq). This gate is what makes "exactly one thing" true: a Bash call
passes only when its whole text is one plain `gldq` command the shell cannot turn into anything else. Every other
Bash call is denied. Nothing registers it yet — R4b puts it in the session settings (the `code-query` tool).

What passes (all of it, or the call is denied):
  * the text is at most COMMAND_MAX characters, has no control or invisible character (newline, tab, CR, NUL,
    zero-width, bidi, line / paragraph separator, private use, unassigned) and no non-ASCII space;
  * it is words separated by ASCII spaces; a word is made of
      - bare characters  A-Z a-z 0-9 _ . / : @ + , -   (no $ ` \\ " ; & | < > ( ) { } [ ] * ? ! # ~ ^ = % or space)
      - single-quoted text '…' (no ' inside; any printable character, letters of every script included), which
        neither bash nor zsh expands;
  * the first word is exactly `gldq` (bare: no path, no quote, no variable assignment in front) and the second is
    one of SUBCOMMANDS (bare).
So a pipe, a redirection, `;` / `&&` / `||` / `&`, a subshell, command or process substitution, a variable, a glob,
brace or tilde expansion, an environment assignment in front, a second line and a quoted command name are all
refused by construction — the gate never asks a shell how it would parse the text.
The Bash tool's own switches are refused too: `dangerouslyDisableSandbox` (any true value) and
`run_in_background`.

Decision: deny → the PreToolUse JSON (`permissionDecision: deny` + reason) on stdout, the reason on stderr, exit 2
(as gate_precommit.py). Pass → no output, exit 0: the call goes on to the session's permission rules and sandbox
(the gate grants nothing). A payload that is not a JSON object, or a Bash call without a command string → deny
(fail-closed). Another tool's call → no output, exit 0 (not this gate's tool; the settings match it to Bash only).

Standard library only, no engine import, no file or git access: it runs outside the sandbox (PreToolUse hooks do).
"""

import json
import sys
import unicodedata

COMMAND_WORD = "gldq"
SUBCOMMANDS = ("grep", "files", "log", "show", "blame", "defs")
COMMAND_MAX = 1000
BARE = frozenset("ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789_./:@+,-")
INVISIBLE = ("Cc", "Cf", "Cs", "Co", "Cn", "Zl", "Zp")
REFUSED_INPUT = ("dangerouslyDisableSandbox", "run_in_background")

REASON_HEAD = "🚫 Guild 코드 질의 게이트 (Bash 거부): "
ALLOWED_SHAPE = ("이 세션의 Bash 는 `gldq grep|files|log|show|blame|defs …` 한 명령만 실행할 수 있습니다 "
                 "(파이프·리다이렉트·; && ||·서브셸·$·따옴표 \" ·환경변수 앞붙임·여러 줄 불가, 인자의 특수 문자는 "
                 "작은따옴표 '…' 로). 세션 입력(in/)의 파일은 Read 도구로 읽습니다. 테스트·lint 실행은 엔진이 합니다.")
QUOTE_HINT = {
    '"': "큰따옴표 대신 작은따옴표로 감싸세요 (예: gldq grep -E 'a|b' lib)",
    "*": "glob 은 작은따옴표 안에 쓰세요 (예: gldq files 'env/*')",
    "?": "glob 은 작은따옴표 안에 쓰세요 (예: gldq files 'lib/?.dart')",
    "[": "glob 은 작은따옴표 안에 쓰세요 (예: gldq files 'lib/[ab]*.dart')",
    "=": "`--옵션=값` 은 받지 않습니다 — gldq 가 받는 옵션은 오류 메시지·역할 문장의 목록대로, 값이 든 인자는 작은따옴표로",
}
"""1.2.0 DC3 (replay 5, cm-v: 10 calls refused for `"`, `*`, `=` outside quotes): how to write the same query so it
passes — the refusal stays (a shell would expand them), the reason names the form that works."""


def check_command(cmd):
    """None when `cmd` is one plain gldq command, else the reason (one line, Korean, for the role)."""
    if not isinstance(cmd, str) or not cmd.strip(" "):
        return "명령이 비어 있습니다"
    if len(cmd) > COMMAND_MAX:
        return f"명령이 {COMMAND_MAX}자를 넘습니다"
    for ch in cmd:
        cat = unicodedata.category(ch)
        if cat in INVISIBLE:
            return f"제어·보이지 않는 문자 U+{ord(ch):04X} 가 있습니다 (개행·탭·폭 없는 문자 등)"
        if cat == "Zs" and ch != " ":
            return f"ASCII 공백이 아닌 공백 U+{ord(ch):04X} 가 있습니다"
    words, err = split_words(cmd)
    if err:
        return err
    if not words or words[0] != (COMMAND_WORD, False):
        return f"첫 낱말이 그대로의 `{COMMAND_WORD}` 가 아닙니다 (경로·따옴표·환경변수 앞붙임 불가)"
    if len(words) < 2 or words[1][1] or words[1][0] not in SUBCOMMANDS:
        return f"두 번째 낱말이 하위 명령({'|'.join(SUBCOMMANDS)})이 아닙니다"
    return None


def split_words(cmd):
    """([(text, quoted)], None) or (None, reason). `quoted` = the word had a single-quoted part. Only ASCII spaces
    separate words; anything else outside quotes must be a BARE character."""
    words, cur, quoted, i, n = [], [], False, 0, len(cmd)
    in_word = False
    while i < n:
        ch = cmd[i]
        if ch == " ":
            if in_word:
                words.append(("".join(cur), quoted))
                cur, quoted, in_word = [], False, False
            i += 1
        elif ch == "'":
            j = cmd.find("'", i + 1)
            if j < 0:
                return None, "닫히지 않은 작은따옴표가 있습니다"
            cur.append(cmd[i + 1:j])
            quoted, in_word = True, True
            i = j + 1
        elif ch in BARE:
            cur.append(ch)
            in_word = True
            i += 1
        else:
            hint = QUOTE_HINT.get(ch, "그 문자가 든 인자는 작은따옴표 '…' 로 감싸세요")
            return None, f"따옴표 밖에 쓸 수 없는 문자 {ch!r} 가 있습니다 — {hint}"
    if in_word:
        words.append(("".join(cur), quoted))
    return words, None


def decide(payload):
    """None (no decision: pass / not this gate's tool) or the deny reason."""
    if not isinstance(payload, dict):
        return "훅 입력이 JSON 객체가 아닙니다"
    if payload.get("tool_name") != "Bash":
        return None
    ti = payload.get("tool_input")
    if not isinstance(ti, dict):
        return "Bash 입력이 객체가 아닙니다"
    for k in REFUSED_INPUT:
        if ti.get(k) not in (None, False):
            return f"Bash 의 `{k}` 는 쓸 수 없습니다"
    return check_command(ti.get("command"))


def deny(reason):
    msg = REASON_HEAD + reason + "\n" + ALLOWED_SHAPE
    print(json.dumps({"hookSpecificOutput": {
        "hookEventName": "PreToolUse",
        "permissionDecision": "deny",
        "permissionDecisionReason": msg,
    }}, ensure_ascii=False))
    sys.stderr.write(msg + "\n")
    sys.exit(2)


def main():
    raw = sys.stdin.read() if not sys.stdin.isatty() else ""
    try:
        payload = json.loads(raw)
    except ValueError:
        deny("훅 입력을 JSON 으로 읽을 수 없습니다")
    reason = decide(payload)
    if reason:
        deny(reason)
    sys.exit(0)


if __name__ == "__main__":
    main()
