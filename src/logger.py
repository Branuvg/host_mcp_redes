"""Logging for MCP tool interactions: a readable console line plus a JSONL file."""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

LOG_PATH = Path(__file__).resolve().parent.parent / "logs" / "mcp_interactions.jsonl"

_MAX_CONSOLE_FIELD_LEN = 200


def _truncate(value: str, max_len: int = _MAX_CONSOLE_FIELD_LEN) -> str:
    """Shorten a string for console display, keeping full detail only in the log file."""
    if len(value) <= max_len:
        return value
    return value[:max_len] + "...(truncated)"


def log_mcp_call(server: str, tool: str, request: dict[str, Any], response: dict[str, Any]) -> None:
    """Record one MCP tool call: a summary line to the console, full detail to the JSONL log."""
    timestamp = datetime.now(timezone.utc).isoformat()

    request_summary = _truncate(json.dumps(request, ensure_ascii=False))
    response_summary = _truncate(json.dumps(response, ensure_ascii=False))
    print(f"[{timestamp}] MCP -> server={server} tool={tool} params={request_summary} result={response_summary}")

    entry = {
        "timestamp": timestamp,
        "server": server,
        "tool": tool,
        "request": request,
        "response": response,
    }

    LOG_PATH.parent.mkdir(parents=True, exist_ok=True)
    with open(LOG_PATH, "a", encoding="utf-8") as f:
        f.write(json.dumps(entry, ensure_ascii=False) + "\n")
