---
name: antigravity-tri-model-setup
description: Install or update the Antigravity Tri-Model Orchestrator plugin (Gemini orchestrator + gpt-6-luna worker + gpt-6.2-sol reviewer/complex worker) from Liuike/my-skills. Use when setting up Antigravity from this repository or refreshing an existing installation.
---

# Antigravity Tri-Model Orchestrator Setup

Install or update the global `tri-model-orchestrator` Antigravity plugin packaged under `antigravity-tri-model-orchestrator/` in this repository.

## Procedure

1. Locate the repository root containing `antigravity-tri-model-orchestrator/install.py` and `antigravity-tri-model-orchestrator/plugin/`. If unavailable, ask the user for the clone path rather than reconstructing files.
2. Inspect the destination (`~/.gemini/config/plugins/tri-model-orchestrator`) before writing.
3. Run the cross-platform installer (prefer `--dry-run` first if the user wants to preview changes):
   ```bash
   python antigravity-tri-model-orchestrator/install.py
   ```
   - The installer backs up any existing plugin directory (excluding `.venv`), copies all plugin files, preserves any existing `.env`, creates `server/.venv`, installs `requirements.txt`, and writes a machine-local `mcp_config.json`.
   - Pass `--luna-model` or `--sol-model` if the user wants different model IDs than `gpt-6-luna` and `gpt-6.2-sol`.
4. Never copy credentials or `.env` files between machines or into git. If `~/.gemini/config/plugins/tri-model-orchestrator/.env` does not exist and `EXTERNAL_API_BASE_URL` / `EXTERNAL_API_KEY` are not set in the environment, instruct the user to copy `.env.example` to `.env` and fill in their OpenAI-compatible base URL and API key.
5. Verify the installation:
   - Confirm all 7 MCP tools (`orchestrator_status`, `luna_work`, `luna_batch`, `sol_independent_plan`, `sol_work`, `sol_review`, `close_session`) load cleanly over stdio.
   - Confirm Antigravity discovers the `tri-model-orchestrator` plugin (rule, skill, and MCP server).
   - Remind the user to check the plugin's MCP tool toggles in Antigravity Customizations if any tools are disabled, and verify connectivity with `orchestrator_status(ping=true)` or quick `luna_work` / `sol_work` checks.
