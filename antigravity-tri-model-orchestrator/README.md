# Antigravity Tri-Model Orchestrator

A global **Google Antigravity** plugin that connects any standard OpenAI-compatible external API endpoint so **Gemini** (Antigravity) orchestrates **`gpt-6-luna`** (Main Worker) and **`gpt-6.2-sol`** (Reviewer & Complex Worker), including a bounded **Gemini ↔ `gpt-6.2-sol` consensus & review loop** for complex tasks.

---

## Architecture Overview

Gemini remains the **sole owner of workspace state** (reading/writing files, running builds/tests, git diffs, and user approvals). External models are called through a local Stdio MCP server (`tri-model-orchestrator_mcp`, configured under key `"mcp"` to stay within Antigravity's 64-character tool-name limit) with role-specific tools and disk-backed file context loading.

| Model | Role | Responsibilities |
| :--- | :--- | :--- |
| **Gemini (Antigravity)** | **Main Orchestrator** | Triages task complexity, inspects the codebase, decomposes work, dispatches workers, applies edits, runs tests, and drives the consensus loop. |
| **`gpt-6-luna`** | **Main Worker** | Standard implementation, refactoring, unit tests, docs, and concurrent multi-file subtasks (`luna_work`, `luna_batch`). |
| **`gpt-6.2-sol`** | **Reviewer & Complex Worker** | Complex architecture/algorithms/debugging (`sol_work`), unanchored Blind Draft planning (`sol_independent_plan`), and structured JSON plan/code reviews (`sol_review`). |

---

## Three-Tier Workflow

```text
User Request
     │
     ▼
[ Gemini: Triage & Codebase Discovery ]
     │
     ├──► Tier 1: Trivial (1-file tweak, lookup, CLI command)
     │         └─► Gemini handles directly (no external API latency)
     │
     ├──► Tier 2: Standard Implementation
     │         1. Gemini inspects codebase & writes a scoped spec
     │         2. gpt-6-luna implements (luna_work or parallel luna_batch)
     │         3. Gemini applies edits & runs build/tests (up to 2 luna fix loops; escalate to sol if stuck)
     │         4. gpt-6.2-sol reviews git diff (sol_review) → Gemini fixes blocking issues
     │
     └──► Tier 3: Complex / High-Risk (architecture, subtle bugs, cross-cutting refactors)
               │
               ├──► [ Gate A: Gemini ↔ gpt-6.2-sol Plan Consensus Loop ]
               │      • Optional Blind Draft via sol_independent_plan
               │      • Structured JSON verdicts: APPROVE | REVISE | ESCALATE
               │      • Stateful session_id thread, capped at 3 rounds
               │      • Deadlock after Round 3 → side-by-side escalation to user
               │
               ├──► [ Hybrid Execution ]
               │      • Hard core/concurrency/security logic → gpt-6.2-sol (sol_work)
               │      • Standard modules & tests             → gpt-6-luna (luna_work / luna_batch)
               │      • Apply edits & run full tests         → Gemini
               │
               └──► [ Gate B: Gemini ↔ gpt-6.2-sol Diff Review Loop ]
                      • Up to 3 structured review rounds on git diff + test results
                      • Exits on APPROVE; escalates remaining blockers after Round 3
```

---

## Bundle Layout

```text
antigravity-tri-model-orchestrator/
├── README.md                          # This guide
├── install.py                         # Cross-platform installer (Windows / macOS / Linux)
└── plugin/
    ├── plugin.json                    # Antigravity plugin manifest
    ├── mcp_config.template.json       # Portable template (install.py renders mcp_config.json)
    ├── .env.example                   # Credentials & model override template
    ├── README.md                      # Quick plugin reference
    ├── rules/
    │   └── AGENTS.md                  # Always-on global routing policy
    ├── skills/
    │   └── tri-model-orchestrate/
    │       └── SKILL.md               # Full Tier 1/2/3 & consensus loop runbook
    └── server/
        ├── orchestrator_mcp.py        # Stdio MCP server (MCP SDK v2 + AsyncOpenAI)
        ├── prompts.py                 # Role system prompts & JSON verdict contract
        └── requirements.txt           # mcp>=2.0.0, openai>=1.60.0, python-dotenv>=1.0.0
```

---

## Installation

### Prerequisites
- **Google Antigravity** (App, IDE, or CLI)
- **Python 3.10+** (and optionally [`uv`](https://docs.astral.sh/uv/) for faster virtual environment setup)
- An **OpenAI-compatible API endpoint** (`base_url` + `api_key`) with access to `gpt-6-luna` and `gpt-6.2-sol` (or custom model IDs)

### Option 1: Automated Installer (Recommended)

Run from the root of this repository:

```bash
python antigravity-tri-model-orchestrator/install.py
```

Useful flags:
- `--dry-run`: preview all file copies and commands without making changes.
- `--luna-model <id>` / `--sol-model <id>`: override the default model IDs.
- `--target <path>`: install to a custom directory (default: `~/.gemini/config/plugins/tri-model-orchestrator`).
- `--skip-venv`: refresh plugin files without rebuilding `.venv`.

The installer automatically:
1. Backs up any existing installation (excluding `.venv`).
2. Copies all plugin files while preserving any existing `.env`.
3. Creates an isolated virtual environment at `server/.venv` and installs `requirements.txt`.
4. Generates a machine-local `mcp_config.json` pointing to `server/.venv` and `server/orchestrator_mcp.py`.

### Option 2: Agent-Guided Setup

Point Antigravity at [`skills/antigravity-tri-model-setup/SKILL.md`](../skills/antigravity-tri-model-setup/SKILL.md) and ask it to install or update the tri-model plugin from your local clone.

---

## Configuring Credentials

Never commit API keys to git. Configure your endpoint in either of two ways:

1. **Plugin-local `.env` file (recommended):**
   Copy `~/.gemini/config/plugins/tri-model-orchestrator/.env.example` to `~/.gemini/config/plugins/tri-model-orchestrator/.env`:
   ```env
   EXTERNAL_API_BASE_URL=https://your-provider-endpoint/v1
   EXTERNAL_API_KEY=your-api-key-here

   LUNA_MODEL=gpt-6-luna
   SOL_MODEL=gpt-6.2-sol

   # Optional tuning
   # EXTERNAL_API_TIMEOUT=180
   # OMIT_TEMPERATURE=false
   # LUNA_REASONING_EFFORT=
   # SOL_REASONING_EFFORT=
   ```
2. **Environment variables:** Set `EXTERNAL_API_BASE_URL` and `EXTERNAL_API_KEY` as user/system environment variables.

---

## Verifying Setup

1. Open Antigravity and check **Customizations → Plugins → Tri-Model Orchestrator** to confirm the plugin is enabled and its MCP tools are toggled on (`orchestrator_status`, `luna_work`, `luna_batch`, `sol_independent_plan`, `sol_work`, `sol_review`, `close_session`).
2. In any chat, ask:
   > *"Check Tri-Model Orchestrator status and verify API connectivity to gpt-6-luna and gpt-6.2-sol."*

---

## MCP Tools Reference

| Tool | Target Model | Purpose |
| :--- | :--- | :--- |
| `orchestrator_status(ping=False)` | Local / API | Reports config status, active sessions, and (with `ping=True`) checks model availability via `/models`. |
| `luna_work(...)` | `gpt-6-luna` | Executes a scoped implementation/refactor/test task; supports `session_id` for fix iterations and `context_files` disk reading. |
| `luna_batch(tasks, ...)` | `gpt-6-luna` | Runs multiple independent subtasks concurrently inside the MCP server (`asyncio.gather` + concurrency cap). |
| `sol_independent_plan(...)` | `gpt-6.2-sol` | Produces an unanchored Blind Draft plan before seeing Gemini's proposal. |
| `sol_work(...)` | `gpt-6.2-sol` | Handles high-complexity coding, concurrency, security, or root-cause debugging against an agreed plan. |
| `sol_review(...)` | `gpt-6.2-sol` | Runs Gate A (`plan`/`architecture`) or Gate B (`code`) review returning a strict JSON verdict (`APPROVE` / `REVISE` / `ESCALATE`). |
| `close_session(session_id)` | Local | Releases cached thread memory for a finished `session_id` (or `"*"` for all). |

---

## Security & Behavior Notes

- **Secret hygiene:** `orchestrator_mcp.py` automatically skips `.env`, `.env.*`, `.pem`, `.key`, `.p12`, and `.pfx` files if accidentally passed in `context_files`.
- **Gateway compatibility:** If your OpenAI-compatible gateway rejects `temperature`, `response_format`, or `reasoning_effort` on a model, the server automatically retries without the rejected parameter.
- **Global default vs. toggle:** Because `rules/AGENTS.md` ships inside the plugin, the workflow is active across all projects while the plugin is enabled. Disabling **Tri-Model Orchestrator** in Antigravity's Plugins settings turns off the rule, skill, and MCP server immediately without restarting.
