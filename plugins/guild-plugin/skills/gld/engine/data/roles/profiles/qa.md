---json
{
  "format": 1,
  "role": "qa",
  "class": "judge",
  "tools": ["Read", "Write", "code-query"],
  "model": {"default": ["sonnet", "medium"]},
  "session_budget_usd": 8.0,
  "writes": ["docs/specs/{issue}/manual-test-checklist.md"],
  "judgment": 1,
  "instructions": ".claude/agents/qa.md"
}
---
