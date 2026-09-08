"""Connection management for MCP servers declared in mcp_config.json.

Handles spawning each server over its configured transport (local `stdio` or
remote `streamable-http`), listing its tools, converting them to the
Anthropic tool format, and routing tool calls to the correct server session.

Speaks JSON-RPC 2.0 directly via `jsonrpc_client.py` — no `mcp` SDK involved
(see that module's docstring for why, and for the wire-level details).
"""

from __future__ import annotations

import asyncio
from typing import Any

import jsonrpc_client
from jsonrpc_client import HttpSession, MCPProtocolError, Session, StdioSession
from logger import log_mcp_call

DEFAULT_TRANSPORT = "stdio"
CLIENT_NAME = "host_mcp_redes"

# A broken streamable-http server can fail inside its own background
# request task without that error ever propagating to `session.initialize()`
# — the read stream just never receives a response, so the await would hang
# forever with no timeout of its own. Bounding each server's whole connect
# sequence (transport + initialize + list_tools) turns that into a normal,
# reported connection failure instead of freezing startup for every server,
# including ones later in the list that would otherwise never even be tried.
# Generous enough to cover a cold `npx`/`uv` package download on first launch.
CONNECT_TIMEOUT_SECONDS = 30

# Tools are exposed to Claude as "mcp__<server>__<tool>", the same namespacing
# convention Claude Code itself uses for MCP tools. This lets two servers that
# happen to expose identically-named tools (e.g. two mcp-server-git instances
# pointed at different repositories) coexist without a name collision in the
# Anthropic `tools` list, which requires unique names.
NAME_SEPARATOR = "__"


def _exposed_name(server_name: str, tool_name: str) -> str:
    """Build the namespaced tool name Claude sees for a given server/tool pair."""
    return f"mcp{NAME_SEPARATOR}{server_name}{NAME_SEPARATOR}{tool_name}"


def _mcp_tool_to_anthropic(tool: dict[str, Any], exposed_name: str, server_name: str) -> dict[str, Any]:
    """Convert a raw MCP `tools/list` tool entry into the tool schema expected
    by the Anthropic API. `tool` is a plain dict straight off the wire:
    `{"name": ..., "description": ..., "inputSchema": {...}}`.
    """
    description = tool.get("description") or ""
    return {
        "name": exposed_name,
        "description": f"{description} (MCP server: {server_name})".strip(),
        "input_schema": tool.get("inputSchema", {}),
    }


def _content_to_text(content_blocks: list[dict[str, Any]]) -> str:
    """Flatten MCP tool result content blocks into a single text string for
    Claude. Each block is a plain dict, e.g. `{"type": "text", "text": "..."}`.
    """
    parts = []
    for block in content_blocks:
        if block.get("type") == "text":
            parts.append(block.get("text", ""))
        else:
            parts.append(f"[unsupported content type: {block.get('type', 'unknown')}]")
    return "\n".join(parts) if parts else ""


class MCPClientManager:
    """Owns the lifecycle of every configured MCP server connection.

    Each server's session is independent, so one server failing to connect
    can be torn down and reported on its own, without affecting servers that
    already connected successfully or ones still to be tried.
    """

    def __init__(self) -> None:
        self._sessions: dict[str, Session] = {}
        # exposed (namespaced) tool name -> (server_name, original mcp tool name)
        self._tool_lookup: dict[str, tuple[str, str]] = {}
        self._anthropic_tools: list[dict[str, Any]] = []
        self._connection_errors: dict[str, str] = {}

    async def _connect_one(self, name: str, server_cfg: dict[str, Any]) -> tuple[Session, list[dict[str, Any]]]:
        """Open the transport, initialize the session, and list tools for one server."""
        transport = server_cfg.get("transport", DEFAULT_TRANSPORT)

        if transport == "stdio":
            session: Session = await StdioSession.start(
                command=server_cfg["command"],
                args=server_cfg.get("args", []),
                env=server_cfg.get("env"),
                cwd=server_cfg.get("cwd"),
            )
        elif transport == "streamable-http":
            session = HttpSession(server_cfg["url"])
        else:
            raise ValueError(
                f"MCP server '{name}' declares unsupported transport '{transport}' "
                "(expected 'stdio' or 'streamable-http')"
            )

        try:
            await jsonrpc_client.initialize_session(session, CLIENT_NAME)
            tools = await jsonrpc_client.list_tools(session)
        except BaseException:
            await session.close()
            raise
        return session, tools

    async def connect_all(self, servers: dict[str, dict[str, Any]]) -> dict[str, str]:
        """Try to connect every server in `servers` (from mcp_config.json).

        A server that fails to connect (bad command, connection refused,
        times out, unsupported transport, ...) is skipped, not fatal: every
        other server is still attempted, and the ones that succeed remain
        usable — the chatbot should not become entirely unusable because one
        MCP server (e.g. a remote one whose proxy isn't running yet) is
        unavailable.

        Returns {server_name: error_message} for servers that failed to
        connect; empty if every server connected.
        """
        for name, server_cfg in servers.items():
            try:
                session, tools = await asyncio.wait_for(
                    self._connect_one(name, server_cfg), timeout=CONNECT_TIMEOUT_SECONDS
                )
                self._sessions[name] = session

                for tool in tools:
                    exposed_name = _exposed_name(name, tool["name"])
                    self._tool_lookup[exposed_name] = (name, tool["name"])
                    self._anthropic_tools.append(_mcp_tool_to_anthropic(tool, exposed_name, name))

                print(f"Connected to MCP server '{name}' ({len(tools)} tools).")
            except (KeyboardInterrupt, SystemExit):
                raise
            except BaseException as exc:
                if isinstance(exc, (TimeoutError, asyncio.TimeoutError)):
                    message = f"Timed out after {CONNECT_TIMEOUT_SECONDS}s trying to connect"
                else:
                    message = f"{type(exc).__name__}: {exc}"
                self._connection_errors[name] = message
                print(f"Warning: could not connect to MCP server '{name}': {message}")

        return dict(self._connection_errors)

    def get_anthropic_tools(self) -> list[dict[str, Any]]:
        """Return every discovered tool in the format expected by the Anthropic `tools` param."""
        return self._anthropic_tools

    def get_server_tool_counts(self) -> dict[str, int]:
        """Return {server_name: tool_count}, in connection order — for status displays."""
        counts: dict[str, int] = {}
        for server_name, _ in self._tool_lookup.values():
            counts[server_name] = counts.get(server_name, 0) + 1
        return counts

    def get_connection_errors(self) -> dict[str, str]:
        """Return {server_name: error_message} for servers that failed to connect."""
        return dict(self._connection_errors)

    def resolve_tool_name(self, exposed_name: str) -> tuple[str, str] | None:
        """Map a namespaced exposed name back to (server_name, original_tool_name), if known."""
        return self._tool_lookup.get(exposed_name)

    async def call_tool(self, name: str, arguments: dict[str, Any]) -> tuple[str, bool]:
        """Invoke `name` (the namespaced exposed name) on its owning MCP server.

        Returns (result_text, is_error) so the caller can build a tool_result block.
        """
        entry = self._tool_lookup.get(name)
        if entry is None:
            error_text = f"Tool '{name}' is not provided by any connected MCP server."
            log_mcp_call(server="unknown", tool=name, request=arguments, response={"error": error_text})
            return error_text, True

        server_name, mcp_tool_name = entry
        session = self._sessions[server_name]
        try:
            result = await jsonrpc_client.call_tool(session, mcp_tool_name, arguments)
        except MCPProtocolError as exc:
            log_mcp_call(
                server=server_name, tool=mcp_tool_name, request=arguments, response={"error": str(exc)}
            )
            return str(exc), True

        result_text = _content_to_text(result.get("content", []))
        is_error = bool(result.get("isError"))

        log_mcp_call(
            server=server_name,
            tool=mcp_tool_name,
            request=arguments,
            response={"is_error": is_error, "content": result_text},
        )
        return result_text, is_error

    async def aclose(self) -> None:
        """Terminate every successfully connected MCP server subprocess/session."""
        for name, session in self._sessions.items():
            try:
                await session.close()
            except (KeyboardInterrupt, SystemExit):
                raise
            except BaseException as exc:
                print(f"Warning: cleanup for MCP server '{name}' raised {type(exc).__name__} (ignored).")
