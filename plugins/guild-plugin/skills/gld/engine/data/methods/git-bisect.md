# Method: git bisect

For a regression — it worked in an earlier version.

1. Write the reproduction first (an automated test or a command that exits non-zero while the bug is there).
2. Pick a known good point (a tagged release without the bug) and the current head as bad.
3. Run `git bisect start <bad> <good>` and `git bisect run <the reproduction command>`; note the first bad commit and
   end with `git bisect reset`.
4. Read that commit's change: the cause is in it or in what it relied on. Say the commit in the diagnosis.
