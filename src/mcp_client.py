"""Connection management for MCP servers declared in mcp_config.json.

Handles spawning each server over its configured transport (local `stdio` or
remote `streamable-http`), listing its tools, converting them to the
Anthropic tool format, and routing tool calls to the correct server session.
"""

from __future__ import annotations

import asyncio
from contextlib import AsyncExitStack
from typing import Any

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
from mcp.client.streamable_http import streamable_http_client
from mcp.types import ListToolsResult

from logger import log_mcp_call

DEFAULT_TRANSPORT = "stdio"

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
    """Owns the lifecycle of every configured MCP server connection.

    Each server gets its own `AsyncExitStack` (instead of one shared stack for
    every server) so that one server failing to connect can be torn down and
    reported on its own, without affecting servers that already connected
    successfully or ones still to be tried.
    """

    def __init__(self) -> None:
        self._server_stacks: dict[str, AsyncExitStack] = {}
        self._sessions: dict[str, ClientSession] = {}
        # exposed (namespaced) tool name -> (server_name, original mcp tool name)
        self._tool_lookup: dict[str, tuple[str, str]] = {}
        self._anthropic_tools: list[dict[str, Any]] = []
        self._connection_errors: dict[str, str] = {}

    async def _connect_one(
        self, name: str, server_cfg: dict[str, Any], stack: AsyncExitStack
    ) -> tuple[ClientSession, ListToolsResult]:
        """Open the transport, initialize the session, and list tools for one server."""
        transport = server_cfg.get("transport", DEFAULT_TRANSPORT)

        if transport == "stdio":
            params = StdioServerParameters(
                command=server_cfg["command"],
                args=server_cfg.get("args", []),
                env=server_cfg.get("env"),
                cwd=server_cfg.get("cwd"),
            )
            read_stream, write_stream = await stack.enter_async_context(stdio_client(params))
        elif transport == "streamable-http":
            read_stream, write_stream = await stack.enter_async_context(
                streamable_http_client(server_cfg["url"])
            )
        else:
            raise ValueError(
                f"MCP server '{name}' declares unsupported transport '{transport}' "
                "(expected 'stdio' or 'streamable-http')"
            )

        session = await stack.enter_async_context(ClientSession(read_stream, write_stream))
        await session.initialize()
        tools_result = await session.list_tools()
        return session, tools_result

    @staticmethod
    async def _safe_close(stack: AsyncExitStack, name: str) -> None:
        """Close a server's stack, tolerating the stack's own cleanup blowing up.

        Observed in practice: when the streamable-http transport fails to
        connect, its background request task's error can surface only when
        the transport is torn down, and doing so raises out of anyio's task
        group with a cancel-scope RuntimeError instead of a clean exception —
        an upstream `mcp`-SDK rough edge, not something callers can prevent.
        The real failure was already recorded by the caller before this is
        invoked; a broken cleanup afterward must not also abort the rest of
        `connect_all`'s loop or the manager's own `aclose()`.
        """
        try:
            await stack.aclose()
        except (KeyboardInterrupt, SystemExit):
            raise
        except BaseException as exc:
            print(f"Warning: cleanup for MCP server '{name}' raised {type(exc).__name__} (ignored).")

    async def connect_all(self, servers: dict[str, dict]) -> dict[str, str]:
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
            stack = AsyncExitStack()
            try:
                session, tools_result = await asyncio.wait_for(
                    self._connect_one(name, server_cfg, stack), timeout=CONNECT_TIMEOUT_SECONDS
                )
                self._sessions[name] = session
                self._server_stacks[name] = stack

                for tool in tools_result.tools:
                    exposed_name = _exposed_name(name, tool.name)
                    self._tool_lookup[exposed_name] = (name, tool.name)
                    self._anthropic_tools.append(_mcp_tool_to_anthropic(tool, exposed_name, name))

                print(f"Connected to MCP server '{name}' ({len(tools_result.tools)} tools).")
            except (KeyboardInterrupt, SystemExit):
                raise
            except BaseException as exc:
                # Broad on purpose: a broken transport (observed with the
                # streamable-http one) can surface its real failure wrapped in
                # a BaseExceptionGroup — which is a BaseException, not an
                # Exception, so `except Exception` alone would miss it and
                # let it crash the whole connect_all loop.
                await self._safe_close(stack, name)
                if isinstance(exc, TimeoutError):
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
        """Terminate every successfully connected MCP server subprocess/session.

        Uses the same tolerant `_safe_close` as `connect_all`: one server's
        transport misbehaving on shutdown (the same anyio rough edge) must not
        stop the others from being closed, or crash the whole process on exit.
        """
        for name, stack in self._server_stacks.items():
            await self._safe_close(stack, name)
