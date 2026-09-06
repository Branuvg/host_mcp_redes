"""Connection management for MCP servers declared in mcp_config.json.

Handles spawning each server over its configured transport (local `stdio` or
remote `streamable-http`), listing its tools, converting them to the
Anthropic tool format, and routing tool calls to the correct server session.
"""

from __future__ import annotations

from contextlib import AsyncExitStack
from typing import Any

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
from mcp.client.streamable_http import streamable_http_client

from logger import log_mcp_call

DEFAULT_TRANSPORT = "stdio"

# Tools are exposed to Claude as "mcp__<server>__<tool>", the same namespacing
# convention Claude Code itself uses for MCP tools. This lets two servers that
# happen to expose identically-named tools (e.g. two mcp-server-git instances
# pointed at different repositories) coexist without a name collision in the
# Anthropic `tools` list, which requires unique names.
NAME_SEPARATOR = "__"


def _exposed_name(server_name: str, tool_name: str) -> str:
    """Build the namespaced tool name Claude sees for a given server/tool pair."""
    return f"mcp{NAME_SEPARATOR}{server_name}{NAME_SEPARATOR}{tool_name}"


def _mcp_tool_to_anthropic(tool: Any, exposed_name: str, server_name: str) -> dict[str, Any]:
    """Convert an mcp.types.Tool into the tool schema expected by the Anthropic API."""
    description = tool.description or ""
    return {
        "name": exposed_name,
        "description": f"{description} (MCP server: {server_name})".strip(),
        "input_schema": tool.input_schema,
    }


def _content_to_text(content_blocks: list[Any]) -> str:
    """Flatten MCP tool result content blocks into a single text string for Claude."""
    parts = []
    for block in content_blocks:
        if getattr(block, "type", None) == "text":
            parts.append(block.text)
        else:
            parts.append(f"[unsupported content type: {getattr(block, 'type', 'unknown')}]")
    return "\n".join(parts) if parts else ""


class MCPClientManager:
    """Owns the lifecycle of every configured MCP server connection."""

    def __init__(self) -> None:
        self._exit_stack = AsyncExitStack()
        self._sessions: dict[str, ClientSession] = {}
        # exposed (namespaced) tool name -> (server_name, original mcp tool name)
        self._tool_lookup: dict[str, tuple[str, str]] = {}
        self._anthropic_tools: list[dict[str, Any]] = []

    async def connect_all(self, servers: dict[str, dict]) -> None:
        """Spawn/connect every server in `servers` (from mcp_config.json) and list its tools.

        If any server fails to connect, every connection opened so far in this
        call is torn down before the exception propagates — otherwise a
        partial failure would leak already-spawned subprocesses that nothing
        holds a reference to any more (the caller never gets a manager back
        to call `aclose()` on).
        """
        try:
            for name, server_cfg in servers.items():
                transport = server_cfg.get("transport", DEFAULT_TRANSPORT)

                if transport == "stdio":
                    params = StdioServerParameters(
                        command=server_cfg["command"],
                        args=server_cfg.get("args", []),
                        env=server_cfg.get("env"),
                    )
                    read_stream, write_stream = await self._exit_stack.enter_async_context(
                        stdio_client(params)
                    )
                elif transport == "streamable-http":
                    read_stream, write_stream = await self._exit_stack.enter_async_context(
                        streamable_http_client(server_cfg["url"])
                    )
                else:
                    raise ValueError(
                        f"MCP server '{name}' declares unsupported transport '{transport}' "
                        "(expected 'stdio' or 'streamable-http')"
                    )

                session = await self._exit_stack.enter_async_context(ClientSession(read_stream, write_stream))
                await session.initialize()

                tools_result = await session.list_tools()
                self._sessions[name] = session

                for tool in tools_result.tools:
                    exposed_name = _exposed_name(name, tool.name)
                    self._tool_lookup[exposed_name] = (name, tool.name)
                    self._anthropic_tools.append(_mcp_tool_to_anthropic(tool, exposed_name, name))

                print(f"Connected to MCP server '{name}' ({len(tools_result.tools)} tools).")
        except Exception:
            await self._exit_stack.aclose()
            raise

    def get_anthropic_tools(self) -> list[dict[str, Any]]:
        """Return every discovered tool in the format expected by the Anthropic `tools` param."""
        return self._anthropic_tools

    def get_server_tool_counts(self) -> dict[str, int]:
        """Return {server_name: tool_count}, in connection order — for status displays."""
        counts: dict[str, int] = {}
        for server_name, _ in self._tool_lookup.values():
            counts[server_name] = counts.get(server_name, 0) + 1
        return counts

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
        result = await session.call_tool(mcp_tool_name, arguments)
        result_text = _content_to_text(result.content)
        is_error = bool(result.is_error)

        log_mcp_call(
            server=server_name,
            tool=mcp_tool_name,
            request=arguments,
            response={"is_error": is_error, "content": result_text},
        )
        return result_text, is_error

    async def aclose(self) -> None:
        """Terminate every MCP server subprocess and close its session."""
        await self._exit_stack.aclose()
