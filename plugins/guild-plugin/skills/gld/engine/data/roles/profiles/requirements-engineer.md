---json
{
  "format": 1,
  "role": "requirements-engineer",
  "class": "judge",
  "tools": ["Read", "Write", "code-query"],
  "model": {"default": ["opus", "medium"]},
  "session_budget_usd": 8.0,
  "writes": ["docs/specs/{issue}/analysis.md"],
  "judgment": 1,
  "instructions": ".claude/guild/roles/requirements-engineer.md",
  "instructions_default": "roles/requirements-engineer.md"
}
---
