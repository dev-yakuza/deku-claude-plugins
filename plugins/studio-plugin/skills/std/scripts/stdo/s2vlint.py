"""s2v lint and s2v check, run by Studio's check scripts themselves (m1-plan §4.1 v4 R3 · §7.3 v3 N6, D-M1-21).

Their pass is never the agent's word: the check script runs `lint` (script · cast) or `check` (board) with this
machine's s2v and folds the exit code and the diagnostics s2v prints on stderr (`<file>[:<line>] <severity> [<code>]
<message>`) into its result. Every error fails, and so do the warnings Studio treats as failures — over maxDuration,
targetDuration ±15 % (s2v `lint-budget.ts`: warnings there, exit 0), subtitles that do not fit and, from s2v 0.13.0, a
scene that shows only the background (`no-visual`, s2v `lint-visual.ts`; pilot-1 P1) and, from s2v 0.17.0 (Studio
0.2.8), an svg shape drawn in black on a dark theme (`svg-color`) and a `unit=%` pie that does not add up to 100
(`chart-pie-total`). The cue warnings — a `reveal=cue` block no cue points into or whose items never all appear
(`reveal-no-cue`, `reveal-unreached`) and a `part=` cue naming no part of the picture (`svg-part`) — fail only where
cues are made, at board (`STAGE_CHECKS[<stage>]["fail_cues"]`): at script and cast they are information lines, since
the writer keeps board's cues and an added or removed block can leave one pointing elsewhere. From s2v 0.18 (Studio
0.2.9) s2v's information lines are read too: `video-cue-ignored` (a show= or zoom= cue after a generated video, not
drawn) is a cue failure at board like the cue warnings."""

import os
import re
import subprocess

DIAG = re.compile(r"^(?P<where>.+?) (?P<severity>error|warning|info) \[(?P<code>[\w-]+)\] (?P<message>.*)$")
# s2v's warning codes that fail a Studio check (fixed against real s2v by the --full format comparison, §12.3)
FAIL_WARNINGS = ("max-duration", "target-duration", "subtitle-budget", "subtitle-overflow", "no-visual",
                 "svg-color", "chart-pie-total")
# s2v's cue warnings (0.17.0): failures only with fail_cues (board), information lines elsewhere (Result.info)
CUE_WARNINGS = ("reveal-no-cue", "reveal-unreached", "svg-part")
# s2v's cue information lines (0.18): as the cue warnings — failures with fail_cues, information elsewhere
CUE_INFOS = ("video-cue-ignored",)
# Latin words left in Korean or Japanese narration: the TTS reads them as English (s2v lint-budget.ts) — a failure for
# those languages (M1b review Y8)
FAIL_WARNINGS_BY_LANG = {"ko": ("unread-word",), "ja": ("unread-word",)}
LANG_RE = re.compile(r"^lang:\s*[\"']?([A-Za-z-]+)", re.M)
MODES = ("lint", "check")
# every failure's s2v message is printed too: it names what to fix (`no-visual`: the output and the scene;
# `target-duration`: the estimate and the difference — 0.0.28 Q4), each cut, and at most this many lines
MESSAGE_MAX = 300
MESSAGES_SHOWN = 10


class Result(object):
    def __init__(self, mode, code, diagnostics, stderr_tail, lang=None, fail_unread=True, fail_cues=True):
        self.mode, self.code, self.diagnostics, self.stderr_tail = mode, code, diagnostics, stderr_tail
        self.lang, self.fail_unread, self.fail_cues = lang, fail_unread, fail_cues

    @property
    def failures(self):
        fail = FAIL_WARNINGS + (FAIL_WARNINGS_BY_LANG.get((self.lang or "").split("-")[0], ())
                                if self.fail_unread else ()) + (CUE_WARNINGS + CUE_INFOS if self.fail_cues else ())
        return [d for d in self.diagnostics if d["severity"] == "error" or d["code"] in fail]

    @property
    def passed(self):
        return self.code == 0 and not self.failures

    def problems(self, checks=None):
        """The check's problem lines: `s2v <mode>: <codes>` (or the exit code), then one line per failure with s2v's
        message (cut at MESSAGE_MAX characters, at most MESSAGES_SHOWN lines, then `… N more in <checks>`: the check
        file that keeps them all) — what the producer hands back to the role. Empty when it passed."""
        if self.passed:
            return []
        out = ["s2v %s: %s" % (self.mode, ", ".join(sorted(set(d["code"] for d in self.failures)))
                               or "exit %d" % self.code)]
        msgs = ["s2v %s: %s" % (self.mode, _cut(d["message"])) for d in self.failures]
        out += msgs[:MESSAGES_SHOWN]
        if len(msgs) > MESSAGES_SHOWN:
            out.append("… %d more in %s" % (len(msgs) - MESSAGES_SHOWN, checks or "the check file"))
        return out

    def info(self):
        """The cue warnings that do not fail here (fail_cues off): one line each — board fixes them."""
        if self.fail_cues:
            return []
        lines = ["s2v %s: %s (board fixes the cues): %s" % (self.mode, d["code"], _cut(d["message"]))
                 for d in self.diagnostics if (d["severity"] == "warning" and d["code"] in CUE_WARNINGS) or
                 (d["severity"] == "info" and d["code"] in CUE_INFOS)]
        if len(lines) > MESSAGES_SHOWN:
            return lines[:MESSAGES_SHOWN] + ["… %d more in the check file" % (len(lines) - MESSAGES_SHOWN)]
        return lines

    def details(self):
        return {"mode": self.mode, "exit": self.code, "lang": self.lang, "diagnostics": self.diagnostics,
                "failures": [d["code"] for d in self.failures], "stderr_tail": self.stderr_tail}


def _cut(message):
    m = str(message or "")
    return m if len(m) <= MESSAGE_MAX else m[:MESSAGE_MAX - 1] + "…"


def parse(stderr):
    out = []
    for line in stderr.splitlines():
        m = DIAG.match(line.rstrip("\r"))
        if m:
            out.append({"severity": m.group("severity"), "code": m.group("code"), "message": m.group("message")})
    return out


def script_lang(script):
    """The frontmatter `lang` of a script (None when it cannot be read)."""
    try:
        with open(script, encoding="utf-8") as f:
            head = f.read(8192)
    except OSError:
        return None
    if not head.startswith("---"):
        return None
    end = head.find("\n---", 3)
    m = LANG_RE.search(head[:end if end > 0 else len(head)])
    return m.group(1) if m else None


def run(s2v_path, script, mode="lint", env=None, runner=None, lang=None, fail_unread=True, fail_cues=True):
    """Run `s2v <mode> <script>` (no lock: neither synthesizes) and judge it (`lang`: the script's, read from its
    frontmatter when not given). `fail_unread=False`: `unread-word` is information only (the script stage; it fails
    from cast on — M1b re-review Z3, pinned by M1e/M1f). `fail_cues=False`: the cue warnings are information only
(script and cast; they fail at board — 0.2.8)."""
    if mode not in MODES:
        raise ValueError("mode is lint or check: %r" % (mode,))
    argv = ["node", os.path.join(s2v_path, "packages", "cli", "dist", "main.js"), mode, script]
    if runner is None:
        try:
            p = subprocess.run(argv, capture_output=True, text=True, env=env, timeout=600)
            code, err = p.returncode, p.stderr
        except (OSError, subprocess.TimeoutExpired) as e:
            code, err = 127, "cannot run s2v %s: %s" % (mode, e)
    else:
        code, err = runner(argv, env)
    return Result(mode, code, parse(err), err.strip().splitlines()[-20:], lang or script_lang(script), fail_unread,
                  fail_cues)
