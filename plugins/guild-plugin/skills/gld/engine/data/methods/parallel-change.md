# Method: parallel change (expand, migrate, contract)

1. Expand: add the new interface or format beside the old one; the old one keeps working.
2. Migrate: move the callers (or the stored data) to the new one, a group at a time, the tests green after each.
3. Contract: remove the old one once nothing uses it — in this pull request only when every caller is in this
   repository; otherwise a follow-up Issue.
