---
name: tri-model-orchestrate
description: >-
  Orchestrate multi-model engineering workflows with Gemini as Main Orchestrator,
  gpt-6-luna as Main Worker, and gpt-6.2-sol as Reviewer and Complex Worker,
  including a bounded Gemini <-> gpt-6.2-sol consensus and review loop for complex tasks.
  Use for Tier 2 standard implementations, Tier 3 complex/architectural tasks, or
  whenever the user asks to delegate to luna/sol or verify orchestrator status.
---

# Tri-Model Orchestration Runbook

You (Gemini) are the **Main Orchestrator**. You own all workspace state: reading/writing files, running builds/tests, git diffs, and user communication. External models (`gpt-6-luna` and `gpt-6.2-sol`) are invoked through the `tri-model-orchestrator-mcp` tools.

Pass `workspace_root` and `context_files` (file paths) to MCP tools whenever possible so the MCP server loads file contents directly from disk rather than burning tokens pasting whole files into tool arguments.

---

## Step 0: Verify Connectivity (First Use or On Request)

If the user asks to verify setup or an MCP call reports missing credentials, call `orchestrator_status(ping=true)`. If `configured` is `false`, instruct the user to copy `.env.example` to `.env` inside `~/.gemini/config/plugins/tri-model-orchestrator/` (or set `EXTERNAL_API_BASE_URL` and `EXTERNAL_API_KEY` as environment variables).

---

## Step 1: Triage Complexity

Classify the request before writing code:

1. **Tier 1 — Trivial** (single-line fix, file lookup, explanation, simple shell command)
   - Handle directly as Gemini. Do not add external model latency.
2. **Tier 2 — Standard Implementation** (well-scoped feature, CRUD/boilerplate, isolated refactor, unit tests)
   - Follow the **Tier 2 Flow**.
3. **Tier 3 — Complex / High-Risk** (system architecture, subtle/concurrency/security bugs, cross-cutting refactors, schema/API design, algorithmic logic, ambiguous trade-offs)
   - Follow the **Tier 3 Flow** with **Gate A (Plan Consensus)** and **Gate B (Code Review)**.

---

## Tier 2 Flow: Gemini -> `gpt-6-luna` -> Verify -> `gpt-6.2-sol` Review

1. **Inspect & Spec (Gemini):** Read relevant files, identify exact interfaces and constraints, and formulate a tight task spec.
2. **Delegate Implementation (`gpt-6-luna`):**
   - For a single focused task, call `luna_work(task=..., context_files=[...], workspace_root=..., constraints=..., output_format="files_or_diff")`.
   - For 2+ independent files/modules, call `luna_batch(tasks=[...], workspace_root=...)` so subtasks run concurrently.
3. **Apply & Verify (Gemini):**
   - Apply the proposed edits to the workspace.
   - Run relevant linters, builds, and tests.
   - If verification fails, pass the exact error output back to `luna_work(..., session_id=<same>)` for up to **2 fix attempts**. If still failing after 2 attempts, escalate to `sol_work`.
4. **Diff Review (`gpt-6.2-sol`):**
   - Run `git diff` (or assemble the change summary) and call `sol_review(review_type="code", artifact=<diff + test summary>, requirements=..., context_files=[...], workspace_root=..., round_num=1)`.
   - If `verdict == "REVISE"`, address all `blocking_issues`, re-run tests, and run a follow-up `sol_review(..., round_num=2, session_id=<same>)` to confirm `APPROVE`.
5. **Cleanup:** Call `close_session` for any open `session_id`s when done.

---

## Tier 3 Flow: Consensus Loop (Gemini <-> `gpt-6.2-sol`) -> Execution -> Cross-Review

### Gate A: Plan Consensus Loop (Before Editing Code)

1. **Discovery (Gemini):** Explore the codebase and gather all relevant file paths and constraints.
2. **Anti-Sycophancy Start:**
   - **High-uncertainty / Architecture (Blind Draft):** First call `sol_independent_plan(problem=..., context_files=[...], workspace_root=..., constraints=...)` *without* showing Gemini's draft. Compare `sol`'s independent plan with your own mental model and synthesize a unified plan that takes the strongest elements of both.
   - **Scoped Complex Task:** Draft your concrete plan (files, interfaces, edge cases, failure modes, test plan) directly.
3. **Consensus Review Rounds (Max 3 Rounds):**
   - **Round 1:** Call `sol_review(review_type="plan", artifact=<unified plan>, requirements=..., context_files=[...], workspace_root=..., round_num=1)`. Save the returned `session_id`.
   - **Check Verdict:**
     - If `verdict == "APPROVE"` and `blocking_issues` is empty -> **Gate A Passed!** Proceed to Execution.
     - If `verdict == "ESCALATE"` or `open_questions_for_user` is non-empty -> **Stop looping** and present the open questions / trade-offs to the user before coding.
     - If `verdict == "REVISE"` -> Revise the plan to resolve each `blocking_issue`, or prepare an evidence-backed technical rebuttal where you disagree.
   - **Round 2 & Round 3:** Call `sol_review(..., round_num=2|3, gemini_rebuttal=<what changed or why you disagree>, session_id=<same>)`.
   - **Deadlock Rule:** If blocking issues remain after **Round 3**, **STOP looping immediately**. Present a concise side-by-side comparison of **Gemini's position** vs. **`gpt-6.2-sol`'s position** and ask the user to break the tie.

### Execution Phase (Hybrid Routing)

Split the approved plan by difficulty:
- **Hard core logic, concurrency, security, subtle bugfixes:** Delegate to `sol_work(task=..., agreed_plan=<approved plan>, context_files=[...], workspace_root=...)`.
- **Standard modules, adapters, boilerplate, unit tests:** Delegate to `luna_work` or `luna_batch`.
- **Workspace Integration & Verification (Gemini):** Apply all changes cleanly, resolve glue/imports, and run the full build & test suite until green.

### Gate B: Implementation Review Loop (After Tests Pass)

1. Collect the full `git diff` (plus test execution results).
2. Start a fresh review session with `sol_review(review_type="code", artifact=<diff + test results>, requirements=<requirements + agreed plan>, context_files=[...], workspace_root=..., round_num=1)`.
3. Loop up to **Max 3 Rounds** using the same `session_id`:
   - Fix every `blocking_issue` (re-running tests after each fix) or provide concrete evidence in `gemini_rebuttal`.
   - Exit as soon as `verdict == "APPROVE"`.
   - If unresolved after Round 3, stop and escalate the remaining diff concerns side-by-side to the user.
4. Call `close_session` on finished sessions, then report the final summary (what each model contributed, consensus outcomes, files changed, and test results).
