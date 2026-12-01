# Tri-Model Orchestrator Plugin

Global Antigravity plugin that connects your OpenAI-compatible external API endpoint so **Gemini** (Antigravity) orchestrates **`gpt-6-luna`** (Main Worker) and **`gpt-6.2-sol`** (Reviewer & Complex Worker) with a bounded Gemini ↔ `gpt-6.2-sol` consensus loop.

## Setup

1. Copy `.env.example` to `.env` in this folder (`~/.gemini/config/plugins/tri-model-orchestrator/.env`) and set:
   ```env
   EXTERNAL_API_BASE_URL=https://your-provider-endpoint/v1
   EXTERNAL_API_KEY=your-api-key-here
   ```
   *(Alternatively, set `EXTERNAL_API_BASE_URL` and `EXTERNAL_API_KEY` as Windows user environment variables.)*
2. Start a new Antigravity turn and ask:
   > "Check Tri-Model Orchestrator status and verify API connectivity"

## Included Components

- **MCP Server (`tri-model-orchestrator_mcp`):** `orchestrator_status`, `luna_work`, `luna_batch`, `sol_independent_plan`, `sol_work`, `sol_review`, `close_session`.
- **Rule (`rules/AGENTS.md`):** Always-on triage policy for Tier 1/2/3 routing.
- **Skill (`skills/tri-model-orchestrate/SKILL.md`):** Complete execution & Gemini ↔ `gpt-6.2-sol` consensus runbook.
