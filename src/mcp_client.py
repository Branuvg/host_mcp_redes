"""Connection management for MCP servers declared in mcp_config.json.

Handles spawning each server over the stdio transport, listing its tools,
converting them to the Anthropic tool format, and routing tool calls to the
correct server session.
"""

from __future__ import annotations

from contextlib import AsyncExitStack
from typing import Any

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

from logger import log_mcp_call


def _mcp_tool_to_anthropic(tool: Any) -> dict[str, Any]:
    """Convert an mcp.types.Tool into the tool schema expected by the Anthropic API."""
    return {
        "name": tool.name,
        "description": tool.description or "",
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
        self._tool_to_server: dict[str, str] = {}
        self._anthropic_tools: list[dict[str, Any]] = []

    async def connect_all(self, servers: dict[str, dict]) -> None:
        """Spawn every server in `servers` (from mcp_config.json) and list its tools."""
        for name, server_cfg in servers.items():
            params = StdioServerParameters(
                command=server_cfg["command"],
                args=server_cfg.get("args", []),
                env=server_cfg.get("env"),
            )
            read_stream, write_stream = await self._exit_stack.enter_async_context(stdio_client(params))
            session = await self._exit_stack.enter_async_context(ClientSession(read_stream, write_stream))
            await session.initialize()

            tools_result = await session.list_tools()
            self._sessions[name] = session

            for tool in tools_result.tools:
                if tool.name in self._tool_to_server:
                    print(
                        f"Warning: tool '{tool.name}' from server '{name}' overrides the same "
                        f"tool name already provided by '{self._tool_to_server[tool.name]}'."
                    )
                self._tool_to_server[tool.name] = name
                self._anthropic_tools.append(_mcp_tool_to_anthropic(tool))

            print(f"Connected to MCP server '{name}' ({len(tools_result.tools)} tools).")

    def get_anthropic_tools(self) -> list[dict[str, Any]]:
        """Return every discovered tool in the format expected by the Anthropic `tools` param."""
        return self._anthropic_tools

    async def call_tool(self, name: str, arguments: dict[str, Any]) -> tuple[str, bool]:
        """Invoke `name` on whichever MCP server exposes it, logging the interaction.

        Returns (result_text, is_error) so the caller can build a tool_result block.
        """
        server_name = self._tool_to_server.get(name)
        if server_name is None:
            error_text = f"Tool '{name}' is not provided by any connected MCP server."
            log_mcp_call(server="unknown", tool=name, request=arguments, response={"error": error_text})
            return error_text, True

        session = self._sessions[server_name]
        result = await session.call_tool(name, arguments)
        result_text = _content_to_text(result.content)
        is_error = bool(result.is_error)

        log_mcp_call(
            server=server_name,
            tool=name,
            request=arguments,
            response={"is_error": is_error, "content": result_text},
        )
        return result_text, is_error

    async def aclose(self) -> None:
        """Terminate every MCP server subprocess and close its session."""
        await self._exit_stack.aclose()
