"""MCP server connecting Antigravity (Gemini) to gpt-6-luna and gpt-6.2-sol via an OpenAI-compatible API."""

from __future__ import annotations

import asyncio
import json
import os
import re
import uuid
from collections import OrderedDict
from pathlib import Path
from typing import Any, Literal

from dotenv import load_dotenv
from mcp.server.mcpserver import MCPServer
from openai import AsyncOpenAI, BadRequestError

from prompts import (
    LUNA_WORKER_SYSTEM_PROMPT,
    SOL_COMPLEX_WORKER_SYSTEM_PROMPT,
    SOL_INDEPENDENT_PLAN_SYSTEM_PROMPT,
    SOL_REVIEW_SYSTEM_PROMPT,
)

# Load optional plugin-local .env without overriding explicitly set environment variables.
PLUGIN_ROOT = Path(__file__).resolve().parent.parent
ENV_FILE = PLUGIN_ROOT / ".env"
if ENV_FILE.exists():
    load_dotenv(dotenv_path=ENV_FILE, override=False)

mcp = MCPServer("tri-model-orchestrator-mcp")

# Bounded in-memory session storage for stateful consensus/review and worker retry loops.
MAX_SESSIONS = 50
MAX_MESSAGES_PER_SESSION = 24
MAX_FILE_BYTES = 150_000
MAX_TOTAL_CONTEXT_BYTES = 500_000

BLOCKED_FILE_PATTERNS = (
    re.compile(r"(^|[\\/])\.env(\..+)?$", re.IGNORECASE),
    re.compile(r"\.(pem|key|p12|pfx)$", re.IGNORECASE),
)

_SESSIONS: OrderedDict[str, list[dict[str, str]]] = OrderedDict()
_CLIENT: AsyncOpenAI | None = None
_CLIENT_KEY: tuple[str, str, float] | None = None


def _get_config() -> dict[str, Any]:
    # Re-read plugin .env if env vars aren't set yet (allows editing .env without restarting if desired).
    if ENV_FILE.exists() and (
        not os.environ.get("EXTERNAL_API_KEY") or not os.environ.get("EXTERNAL_API_BASE_URL")
    ):
        load_dotenv(dotenv_path=ENV_FILE, override=False)

    base_url = (os.environ.get("EXTERNAL_API_BASE_URL") or "").strip()
    api_key = (os.environ.get("EXTERNAL_API_KEY") or "").strip()
    luna_model = (os.environ.get("LUNA_MODEL") or "gpt-6-luna").strip()
    sol_model = (os.environ.get("SOL_MODEL") or "gpt-6.2-sol").strip()
    timeout = float(os.environ.get("EXTERNAL_API_TIMEOUT") or "180")
    omit_temp = (os.environ.get("OMIT_TEMPERATURE") or "").strip().lower() in ("1", "true", "yes")
    luna_reasoning = (os.environ.get("LUNA_REASONING_EFFORT") or "").strip() or None
    sol_reasoning = (os.environ.get("SOL_REASONING_EFFORT") or "").strip() or None

    return {
        "base_url": base_url,
        "api_key": api_key,
        "luna_model": luna_model,
        "sol_model": sol_model,
        "timeout": timeout,
        "omit_temperature": omit_temp,
        "luna_reasoning_effort": luna_reasoning,
        "sol_reasoning_effort": sol_reasoning,
    }


def _get_client(cfg: dict[str, Any]) -> AsyncOpenAI:
    global _CLIENT, _CLIENT_KEY
    base_url = cfg["base_url"]
    api_key = cfg["api_key"]
    timeout = cfg["timeout"]

    if not base_url or not api_key:
        raise RuntimeError(
            "External OpenAI-compatible API is not configured. "
            f"Set EXTERNAL_API_BASE_URL and EXTERNAL_API_KEY as environment variables or in {ENV_FILE}."
        )

    cache_key = (base_url, api_key, timeout)
    if _CLIENT is None or _CLIENT_KEY != cache_key:
        _CLIENT = AsyncOpenAI(
            base_url=base_url,
            api_key=api_key,
            timeout=timeout,
            max_retries=2,
        )
        _CLIENT_KEY = cache_key
    return _CLIENT


def _get_or_create_session(session_id: str | None, system_prompt: str) -> tuple[str, list[dict[str, str]]]:
    sid = (session_id or "").strip() or str(uuid.uuid4())[:8]
    if sid in _SESSIONS:
        _SESSIONS.move_to_end(sid)
        return sid, _SESSIONS[sid]

    history = [{"role": "system", "content": system_prompt}]
    _SESSIONS[sid] = history
    while len(_SESSIONS) > MAX_SESSIONS:
        _SESSIONS.popitem(last=False)
    return sid, history


def _trim_history(history: list[dict[str, str]]) -> None:
    if len(history) <= MAX_MESSAGES_PER_SESSION:
        return
    # Always keep the initial system prompt at index 0.
    keep_tail = MAX_MESSAGES_PER_SESSION - 1
    history[:] = [history[0], *history[-keep_tail:]]


def _is_blocked_file(path: Path) -> bool:
    s = str(path)
    return any(p.search(s) for p in BLOCKED_FILE_PATTERNS)


def _load_context_files(
    context_files: list[str] | None,
    workspace_root: str | None = None,
) -> tuple[str, list[str]]:
    """Read local text files from disk so Gemini doesn't have to paste huge files into tool args."""
    if not context_files:
        return "", []

    root = Path(workspace_root).resolve() if workspace_root else None
    blocks: list[str] = []
    warnings: list[str] = []
    total_bytes = 0

    for raw_path in context_files:
        if not raw_path or not raw_path.strip():
            continue
        p = Path(raw_path.strip())
        if not p.is_absolute():
            if root is not None:
                p = (root / p).resolve()
            else:
                p = p.resolve()
        else:
            p = p.resolve()

        if _is_blocked_file(p):
            warnings.append(f"Skipped sensitive file: {raw_path}")
            continue

        if not p.exists() or not p.is_file():
            warnings.append(f"File not found: {raw_path}")
            continue

        try:
            data = p.read_bytes()
        except OSError as exc:
            warnings.append(f"Could not read {raw_path}: {exc}")
            continue

        if b"\x00" in data[:4096]:
            warnings.append(f"Skipped binary file: {raw_path}")
            continue

        if len(data) > MAX_FILE_BYTES:
            data = data[:MAX_FILE_BYTES]
            truncated_note = f"\n[...truncated at {MAX_FILE_BYTES} bytes...]"
        else:
            truncated_note = ""

        if total_bytes + len(data) > MAX_TOTAL_CONTEXT_BYTES:
            warnings.append(
                f"Skipped {raw_path}: total file context limit ({MAX_TOTAL_CONTEXT_BYTES} bytes) reached"
            )
            continue

        total_bytes += len(data)
        text = data.decode("utf-8", errors="replace")
        label = str(p.relative_to(root)) if (root and p.is_relative_to(root)) else str(p)
        blocks.append(f"### File: `{label}`\n```\n{text}{truncated_note}\n```")

    return "\n\n".join(blocks), warnings


def _extract_json_object(raw_text: str) -> dict[str, Any] | None:
    text = raw_text.strip()
    if text.startswith("```"):
        text = re.sub(r"^```(?:json)?\s*", "", text, flags=re.IGNORECASE)
        text = re.sub(r"\s*```$", "", text)
    try:
        parsed = json.loads(text)
        if isinstance(parsed, dict):
            return parsed
    except json.JSONDecodeError:
        pass

    start = text.find("{")
    end = text.rfind("}")
    if start != -1 and end > start:
        try:
            parsed = json.loads(text[start : end + 1])
            if isinstance(parsed, dict):
                return parsed
        except json.JSONDecodeError:
            return None
    return None


async def _call_chat_completion(
    *,
    model: str,
    messages: list[dict[str, str]],
    temperature: float | None = None,
    json_mode: bool = False,
    reasoning_effort: str | None = None,
) -> dict[str, Any]:
    cfg = _get_config()
    client = _get_client(cfg)

    kwargs: dict[str, Any] = {
        "model": model,
        "messages": messages,
    }
    if temperature is not None and not cfg["omit_temperature"]:
        kwargs["temperature"] = temperature
    if json_mode:
        kwargs["response_format"] = {"type": "json_object"}
    if reasoning_effort:
        kwargs["reasoning_effort"] = reasoning_effort

    # Gracefully fall back if a third-party gateway/model rejects temperature, response_format, or reasoning_effort.
    for _ in range(3):
        try:
            resp = await client.chat.completions.create(**kwargs)
            content = resp.choices[0].message.content or ""
            usage = None
            if resp.usage is not None:
                usage = {
                    "prompt_tokens": resp.usage.prompt_tokens,
                    "completion_tokens": resp.usage.completion_tokens,
                    "total_tokens": resp.usage.total_tokens,
                }
            return {
                "model": resp.model or model,
                "content": content,
                "usage": usage,
                "finish_reason": resp.choices[0].finish_reason,
            }
        except BadRequestError as exc:
            err_msg = str(exc).lower()
            retried = False
            if "temperature" in err_msg and "temperature" in kwargs:
                kwargs.pop("temperature", None)
                retried = True
            if ("response_format" in err_msg or "json_object" in err_msg) and "response_format" in kwargs:
                kwargs.pop("response_format", None)
                retried = True
            if "reasoning_effort" in err_msg and "reasoning_effort" in kwargs:
                kwargs.pop("reasoning_effort", None)
                retried = True
            if not retried:
                raise
    raise RuntimeError("Failed to complete chat request after parameter fallback retries.")


@mcp.tool()
async def orchestrator_status(ping: bool = False) -> str:
    """Check Tri-Model Orchestrator configuration, active sessions, and optionally verify API connectivity."""
    cfg = _get_config()
    status: dict[str, Any] = {
        "configured": bool(cfg["base_url"] and cfg["api_key"]),
        "base_url": cfg["base_url"] or "(not set)",
        "api_key_present": bool(cfg["api_key"]),
        "env_file_path": str(ENV_FILE),
        "env_file_exists": ENV_FILE.exists(),
        "models": {
            "worker_luna": cfg["luna_model"],
            "reviewer_and_complex_sol": cfg["sol_model"],
        },
        "active_sessions": list(_SESSIONS.keys()),
    }

    if ping:
        if not status["configured"]:
            status["ping"] = {
                "ok": False,
                "error": "Set EXTERNAL_API_BASE_URL and EXTERNAL_API_KEY first.",
            }
        else:
            try:
                client = _get_client(cfg)
                models_page = await client.models.list()
                available_ids = [m.id for m in models_page.data]
                status["ping"] = {
                    "ok": True,
                    "models_listed": len(available_ids),
                    "luna_model_found": cfg["luna_model"] in available_ids,
                    "sol_model_found": cfg["sol_model"] in available_ids,
                }
            except Exception as exc:  # noqa: BLE001
                status["ping"] = {"ok": False, "error": str(exc)}

    return json.dumps(status, indent=2)


@mcp.tool()
async def luna_work(
    task: str,
    context_files: list[str] | None = None,
    inline_context: str | None = None,
    constraints: str | None = None,
    output_format: Literal["files_or_diff", "unified_diff", "full_files", "freeform"] = "files_or_diff",
    workspace_root: str | None = None,
    session_id: str | None = None,
    temperature: float = 0.2,
) -> str:
    """Delegate a well-scoped implementation, refactor, or test task to gpt-6-luna (Main Worker)."""
    cfg = _get_config()
    file_context, warnings = _load_context_files(context_files, workspace_root)
    sid, history = _get_or_create_session(session_id, LUNA_WORKER_SYSTEM_PROMPT)

    parts = [f"## Task\n{task}", f"## Requested Output Format\n{output_format}"]
    if constraints:
        parts.append(f"## Constraints\n{constraints}")
    if inline_context:
        parts.append(f"## Additional Context\n{inline_context}")
    if file_context:
        parts.append(f"## Workspace Files\n{file_context}")

    user_msg = "\n\n".join(parts)
    history.append({"role": "user", "content": user_msg})
    _trim_history(history)

    try:
        result = await _call_chat_completion(
            model=cfg["luna_model"],
            messages=history,
            temperature=temperature,
            reasoning_effort=cfg["luna_reasoning_effort"],
        )
    except Exception:
        history.pop()
        raise

    history.append({"role": "assistant", "content": result["content"]})
    _trim_history(history)

    payload = {
        "session_id": sid,
        "model": result["model"],
        "warnings": warnings,
        "usage": result["usage"],
        "response": result["content"],
    }
    return json.dumps(payload, indent=2)


@mcp.tool()
async def luna_batch(
    tasks: list[dict[str, Any]],
    workspace_root: str | None = None,
    max_concurrency: int = 4,
    temperature: float = 0.2,
) -> str:
    """Run multiple independent gpt-6-luna worker subtasks concurrently inside the MCP server.

    Each item in `tasks` should be an object with keys:
      - id (str, optional): label for the subtask
      - task (str, required): clear subtask prompt
      - context_files (list[str], optional): files to load from disk
      - inline_context (str, optional): extra context or diff snippet
      - constraints (str, optional): subtask constraints
      - output_format (str, optional): defaults to "files_or_diff"
    """
    cfg = _get_config()
    sem = asyncio.Semaphore(max(1, min(max_concurrency, 10)))

    async def _run_one(idx: int, item: dict[str, Any]) -> dict[str, Any]:
        task_id = str(item.get("id") or f"task-{idx + 1}")
        task_text = str(item.get("task") or "").strip()
        if not task_text:
            return {"id": task_id, "ok": False, "error": "Missing required 'task' field."}

        file_context, warnings = _load_context_files(item.get("context_files"), workspace_root)
        parts = [
            f"## Task ({task_id})\n{task_text}",
            f"## Requested Output Format\n{item.get('output_format') or 'files_or_diff'}",
        ]
        if item.get("constraints"):
            parts.append(f"## Constraints\n{item['constraints']}")
        if item.get("inline_context"):
            parts.append(f"## Additional Context\n{item['inline_context']}")
        if file_context:
            parts.append(f"## Workspace Files\n{file_context}")

        messages = [
            {"role": "system", "content": LUNA_WORKER_SYSTEM_PROMPT},
            {"role": "user", "content": "\n\n".join(parts)},
        ]

        async with sem:
            try:
                res = await _call_chat_completion(
                    model=cfg["luna_model"],
                    messages=messages,
                    temperature=temperature,
                    reasoning_effort=cfg["luna_reasoning_effort"],
                )
                return {
                    "id": task_id,
                    "ok": True,
                    "model": res["model"],
                    "warnings": warnings,
                    "usage": res["usage"],
                    "response": res["content"],
                }
            except Exception as exc:  # noqa: BLE001
                return {
                    "id": task_id,
                    "ok": False,
                    "warnings": warnings,
                    "error": str(exc),
                }

    results = await asyncio.gather(*(_run_one(i, item) for i, item in enumerate(tasks)))
    return json.dumps({"results": results}, indent=2)


@mcp.tool()
async def sol_independent_plan(
    problem: str,
    context_files: list[str] | None = None,
    inline_context: str | None = None,
    constraints: str | None = None,
    workspace_root: str | None = None,
    session_id: str | None = None,
    temperature: float = 0.2,
) -> str:
    """Ask gpt-6.2-sol for an unanchored Blind Draft plan BEFORE showing it Gemini's proposal."""
    cfg = _get_config()
    file_context, warnings = _load_context_files(context_files, workspace_root)
    sid, history = _get_or_create_session(session_id, SOL_INDEPENDENT_PLAN_SYSTEM_PROMPT)

    parts = [f"## Problem Statement\n{problem}"]
    if constraints:
        parts.append(f"## Constraints & Goals\n{constraints}")
    if inline_context:
        parts.append(f"## Additional Context\n{inline_context}")
    if file_context:
        parts.append(f"## Workspace Files\n{file_context}")

    history.append({"role": "user", "content": "\n\n".join(parts)})
    _trim_history(history)

    try:
        result = await _call_chat_completion(
            model=cfg["sol_model"],
            messages=history,
            temperature=temperature,
            reasoning_effort=cfg["sol_reasoning_effort"],
        )
    except Exception:
        history.pop()
        raise

    history.append({"role": "assistant", "content": result["content"]})
    _trim_history(history)

    return json.dumps(
        {
            "session_id": sid,
            "model": result["model"],
            "warnings": warnings,
            "usage": result["usage"],
            "plan": result["content"],
        },
        indent=2,
    )


@mcp.tool()
async def sol_work(
    task: str,
    context_files: list[str] | None = None,
    inline_context: str | None = None,
    agreed_plan: str | None = None,
    constraints: str | None = None,
    output_format: Literal["files_or_diff", "unified_diff", "full_files", "freeform"] = "files_or_diff",
    workspace_root: str | None = None,
    session_id: str | None = None,
    temperature: float = 0.15,
) -> str:
    """Delegate a complex implementation, debugging, concurrency, or architectural coding task to gpt-6.2-sol."""
    cfg = _get_config()
    file_context, warnings = _load_context_files(context_files, workspace_root)
    sid, history = _get_or_create_session(session_id, SOL_COMPLEX_WORKER_SYSTEM_PROMPT)

    parts = [f"## Complex Task\n{task}", f"## Requested Output Format\n{output_format}"]
    if agreed_plan:
        parts.append(f"## Agreed Consensus Plan\n{agreed_plan}")
    if constraints:
        parts.append(f"## Constraints\n{constraints}")
    if inline_context:
        parts.append(f"## Additional Context\n{inline_context}")
    if file_context:
        parts.append(f"## Workspace Files\n{file_context}")

    history.append({"role": "user", "content": "\n\n".join(parts)})
    _trim_history(history)

    try:
        result = await _call_chat_completion(
            model=cfg["sol_model"],
            messages=history,
            temperature=temperature,
            reasoning_effort=cfg["sol_reasoning_effort"],
        )
    except Exception:
        history.pop()
        raise

    history.append({"role": "assistant", "content": result["content"]})
    _trim_history(history)

    return json.dumps(
        {
            "session_id": sid,
            "model": result["model"],
            "warnings": warnings,
            "usage": result["usage"],
            "response": result["content"],
        },
        indent=2,
    )


@mcp.tool()
async def sol_review(
    review_type: Literal["plan", "code", "architecture"],
    artifact: str,
    requirements: str,
    context_files: list[str] | None = None,
    workspace_root: str | None = None,
    round_num: int = 1,
    gemini_rebuttal: str | None = None,
    session_id: str | None = None,
    temperature: float = 0.1,
) -> str:
    """Run a structured Gemini <-> gpt-6.2-sol consensus or code-review round returning a strict JSON verdict."""
    cfg = _get_config()
    file_context, warnings = _load_context_files(context_files, workspace_root)
    sid, history = _get_or_create_session(session_id, SOL_REVIEW_SYSTEM_PROMPT)

    parts = [
        f"## Review Round\nRound {round_num} (max 3) — Review Type: {review_type}",
        f"## Requirements & Goal\n{requirements}",
        f"## Artifact Under Review\n{artifact}",
    ]
    if gemini_rebuttal:
        parts.append(f"## Gemini's Revisions / Technical Rebuttal\n{gemini_rebuttal}")
    if file_context:
        parts.append(f"## Supporting Workspace Files\n{file_context}")

    history.append({"role": "user", "content": "\n\n".join(parts)})
    _trim_history(history)

    try:
        result = await _call_chat_completion(
            model=cfg["sol_model"],
            messages=history,
            temperature=temperature,
            json_mode=True,
            reasoning_effort=cfg["sol_reasoning_effort"],
        )
    except Exception:
        history.pop()
        raise

    history.append({"role": "assistant", "content": result["content"]})
    _trim_history(history)

    parsed = _extract_json_object(result["content"])
    guardrail_note = None
    if parsed is not None:
        verdict = str(parsed.get("verdict") or "").upper()
        blocking = parsed.get("blocking_issues") or []
        open_qs = parsed.get("open_questions_for_user") or []
        if verdict == "APPROVE" and (blocking or open_qs):
            parsed["verdict"] = "REVISE" if blocking else "ESCALATE"
            verdict = parsed["verdict"]
        if round_num >= 3 and verdict != "APPROVE":
            guardrail_note = (
                "Round cap (3) reached without full approval. STOP looping and present a concise "
                "side-by-side summary of Gemini's position vs. gpt-6.2-sol's blocking concerns to the user."
            )
    else:
        warnings.append("gpt-6.2-sol did not return valid JSON; raw_response included.")

    return json.dumps(
        {
            "session_id": sid,
            "round_num": round_num,
            "model": result["model"],
            "warnings": warnings,
            "guardrail_note": guardrail_note,
            "usage": result["usage"],
            "review": parsed,
            "raw_response": None if parsed is not None else result["content"],
        },
        indent=2,
    )


@mcp.tool()
async def close_session(session_id: str) -> str:
    """Release cached conversation state for a finished session_id (or '*' to clear all sessions)."""
    sid = session_id.strip()
    if sid == "*":
        count = len(_SESSIONS)
        _SESSIONS.clear()
        return json.dumps({"cleared": count, "active_sessions": []})

    existed = _SESSIONS.pop(sid, None) is not None
    return json.dumps({"session_id": sid, "closed": existed, "active_sessions": list(_SESSIONS.keys())})


if __name__ == "__main__":
    mcp.run(transport="stdio")
