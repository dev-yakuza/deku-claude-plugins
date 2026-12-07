---json
{
  "format": 1,
  "role": "developer",
  "class": "work",
  "tools": ["Bash", "Read", "Edit", "Write"],
  "model": {
    "default": ["sonnet", "high"],
    "phases": {
      "reproduce": ["sonnet", "high"],
      "safety-net": ["sonnet", "high"],
      "fix-discovery": ["sonnet", "high"]
    },
    "phases_from_stage": {"reproduce": 3, "safety-net": 3, "fix-discovery": 3}
  },
  "session_budget_usd": 15.0,
  "writes": ["{path:safety-net}", "{path:test-code}"],
  "judgment": 1,
  "instructions": ".claude/agents/developer.md"
}
---
