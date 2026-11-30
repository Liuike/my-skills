# Agent Workflows & Skills (Codex + Antigravity)

Personal agent configurations, multi-model orchestration workflows, and reusable skills:

## Codex Workflow & Skills

- `AGENTS.md`: general engineering, research, reproducibility, and W&B guidance.
- `multi-agent-workflow/`: global orchestration instructions, agent roles, and the Codex configuration fragment.
- `skills/codex-workflow-setup/`: setup skill for installing or updating the Codex workflow.
- `skills/oscar-sbatch-etiquette/`: Oscar SLURM/sbatch etiquette skill.

To install or update the Codex workflow, ask Codex to use `skills/codex-workflow-setup/SKILL.md`. Once installed, invoke it as `$codex-workflow-setup`.

See the [official Codex documentation](https://developers.openai.com/codex/) for platform details.

---

## Antigravity Tri-Model Orchestrator

- `antigravity-tri-model-orchestrator/`: global Google Antigravity plugin pairing **Gemini** (Main Orchestrator) with **`gpt-6-luna`** (Main Worker) and **`gpt-6.2-sol`** (Reviewer & Complex Worker) over any OpenAI-compatible external API, including a bounded Gemini ↔ `gpt-6.2-sol` consensus & review loop.
- `skills/antigravity-tri-model-setup/`: setup skill for installing or updating the Antigravity plugin from this repository.

Quick install:

```bash
python antigravity-tri-model-orchestrator/install.py
```

See [`antigravity-tri-model-orchestrator/README.md`](antigravity-tri-model-orchestrator/README.md) for architecture details, credential setup (`.env`), and verification steps.
