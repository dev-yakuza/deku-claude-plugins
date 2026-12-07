---json
{
  "format": 1,
  "role": "tester",
  "class": "judge",
  "tools": ["Read", "Write", "code-query"],
  "model": {
    "phases": {"test-cases": ["sonnet", "high"], "review": ["sonnet", "medium"]}
  },
  "session_budget_usd": 8.0,
  "writes": ["docs/specs/{issue}/test-cases.md"],
  "judgment": 1,
  "instructions": ".claude/agents/tester.md"
}
---
