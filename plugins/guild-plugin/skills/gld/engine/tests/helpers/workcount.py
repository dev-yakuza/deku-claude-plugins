"""1.5.7 K1: the work a call does, counted — not timed.

A test that guards speed with a wall-clock bound fails on a loaded machine with no change in the code (1.5.6 run_all-1:
test_knowledge_search's 5000 items took 1.18 s at load 31 against a 0.8 s bound; 1.5.5 took 0.75-0.91 s at the same
load). A count does not move with the machine: the Python lines a module's code executed and how many times each of
its functions was entered are the same on every run of the same code and input (design ops/v156-a-report.md A2 — a
performance regression shows as a count the code makes deterministically; a time is never the evidence).

`count(modules, fn)` runs `fn()` with a trace on and counts, inside the given modules' files only, every line event
and every call by function name. Code of other files (the standard library, the test) is not traced, so the count
is the module's own work. What a line count cannot see: work done in C inside one line (a builtin over a long list,
a regex over a long text) — a test that must see that counts the calls of the function that does it instead.

The line counts of one code differ a little between Python versions (3.9-3.15 put line events on a comprehension or
a loop head differently): budget a count per item with room for that, not to the exact number.
"""

import sys


class Work:
    """What `count` saw: `lines` (line events in the modules), `calls` ({function name: times entered})."""

    def __init__(self):
        self.lines = 0
        self.calls = {}

    def per(self, n):
        return self.lines / n if n else 0.0

    def __repr__(self):
        return f"Work(lines={self.lines}, calls={self.calls})"


def count(modules, fn):
    """(fn's return value, Work) — `modules`: module objects (or file paths) whose own code is counted."""
    files = {getattr(m, "__file__", m) for m in modules}
    work = Work()

    def local(frame, event, arg):
        if event == "line":
            work.lines += 1
        return local

    def enter(frame, event, arg):
        if frame.f_code.co_filename not in files:
            return None
        name = frame.f_code.co_name
        work.calls[name] = work.calls.get(name, 0) + 1
        return local

    old = sys.gettrace()
    sys.settrace(enter)
    try:
        out = fn()
    finally:
        sys.settrace(old)
    return out, work
