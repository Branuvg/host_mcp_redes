"""Hand-rolled MCP client: JSON-RPC 2.0 over the `stdio` and `streamable-http`
transports, with no dependency on the `mcp` SDK package.

This is the raw-JSON-RPC implementation requested by the project's
extra-credit item (section 4.1): the host talks directly to MCP servers
(official ones like Filesystem/Git, and every student-built one, local or
remote) using only newline-delimited JSON-RPC 2.0 over a subprocess's
stdin/stdout, or JSON-RPC 2.0 over HTTP POST/DELETE for the Streamable HTTP
transport — no `mcp.ClientSession`, no `mcp.client.stdio`, no
`mcp.client.streamable_http`.

Implements just the lifecycle this host needs: `initialize`,
`notifications/initialized`, `tools/list`, `tools/call`, plus session
teardown for the HTTP transport.
"""

from __future__ import annotations

import asyncio
import itertools
import json
import os
import shutil
import sys
from typing import Any

import httpx

JSONRPC_VERSION = "2.0"
PROTOCOL_VERSION = "2025-06-18"
SESSION_HEADER = "Mcp-Session-Id"

_id_counter = itertools.count(1)


class MCPProtocolError(RuntimeError):
    """Raised when a server returns a JSON-RPC error object, or the
    transport produces something that isn't a well-formed JSON-RPC message."""


def _next_id() -> int:
    return next(_id_counter)


def _make_message(method: str, params: dict[str, Any] | None, msg_id: int | None) -> dict[str, Any]:
    msg: dict[str, Any] = {"jsonrpc": JSONRPC_VERSION, "method": method}
    if params is not None:
        msg["params"] = params
    if msg_id is not None:
        msg["id"] = msg_id
    return msg


def _resolve_windows_executable(command: str) -> str:
    """Resolve `command` to a real Windows executable path.

    Windows' process-creation API does not transparently run `.cmd`/`.bat`
    wrapper scripts the way a shell does — `npx`/`uvx` on Windows are exactly
    such wrapper scripts, so spawning the bare name can fail to launch at
    all unless the right extension is found first.
    """
    found = shutil.which(command)
    if found:
        return found
    for ext in (".cmd", ".bat", ".exe", ".ps1"):
        found = shutil.which(f"{command}{ext}")
        if found:
            return found
    return command


class StdioSession:
    """One JSON-RPC session over a subprocess's stdin/stdout, newline-delimited."""

    def __init__(self, process: asyncio.subprocess.Process) -> None:
        self._process = process
        self._pending: dict[int, asyncio.Future[dict[str, Any]]] = {}
        self._reader_task = asyncio.create_task(self._read_loop())

    @classmethod
    async def start(
        cls,
        command: str,
        args: list[str],
        env: dict[str, str] | None,
        cwd: str | None,
    ) -> "StdioSession":
        resolved_command = _resolve_windows_executable(command) if sys.platform == "win32" else command
        merged_env = {**os.environ, **env} if env else None
        process = await asyncio.create_subprocess_exec(
            resolved_command,
            *args,
            stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.DEVNULL,
            env=merged_env,
            cwd=cwd,
        )
        return cls(process)

    async def _read_loop(self) -> None:
        assert self._process.stdout is not None
        while True:
            line = await self._process.stdout.readline()
            if not line:
                break
            stripped = line.strip()
            if not stripped:
                continue
            try:
                msg = json.loads(stripped)
            except json.JSONDecodeError:
                continue
            msg_id = msg.get("id")
            future = self._pending.pop(msg_id, None) if msg_id is not None else None
            if future is not None and not future.done():
                future.set_result(msg)
            # Server-initiated requests/notifications: none used by this
            # host's servers, so anything else is silently dropped.

    async def _send(self, msg: dict[str, Any]) -> None:
        assert self._process.stdin is not None
        self._process.stdin.write((json.dumps(msg) + "\n").encode("utf-8"))
        await self._process.stdin.drain()

    async def request(self, method: str, params: dict[str, Any] | None = None) -> Any:
        msg_id = _next_id()
        future: asyncio.Future[dict[str, Any]] = asyncio.get_event_loop().create_future()
        self._pending[msg_id] = future
        await self._send(_make_message(method, params, msg_id))
        response = await future
        if "error" in response:
            err = response["error"]
            raise MCPProtocolError(f"{err.get('message')} (code {err.get('code')})")
        return response.get("result")

    async def notify(self, method: str, params: dict[str, Any] | None = None) -> None:
        await self._send(_make_message(method, params, msg_id=None))

    async def close(self) -> None:
        self._reader_task.cancel()
        try:
            await self._reader_task
        except (asyncio.CancelledError, Exception):
            pass
        if self._process.stdin is not None:
            try:
                self._process.stdin.close()
            except Exception:
                pass
        if self._process.returncode is None:
            self._process.terminate()
            try:
                await asyncio.wait_for(self._process.wait(), timeout=5)
            except asyncio.TimeoutError:
                self._process.kill()

        # asyncio's ProactorEventLoop (the Windows default) can leave a
        # subprocess transport's pipe-close still in flight after wait()
        # returns; if the loop shuts down before that finishes, garbage
        # collection later logs a spurious "unclosed transport" warning
        # while trying to repr() an already-closed pipe. Closing the
        # transport explicitly and yielding once avoids that race.
        transport = getattr(self._process, "_transport", None)
        if transport is not None:
            transport.close()
        await asyncio.sleep(0)


class HttpSession:
    """One JSON-RPC session over the MCP Streamable HTTP transport."""

    def __init__(self, url: str) -> None:
        self._url = url
        self._client = httpx.AsyncClient(timeout=30.0)
        self._session_id: str | None = None

    async def _post(self, msg: dict[str, Any]) -> httpx.Response:
        headers = {
            "Content-Type": "application/json",
            "Accept": "application/json, text/event-stream",
        }
        if self._session_id:
            headers[SESSION_HEADER] = self._session_id
        response = await self._client.post(self._url, json=msg, headers=headers)
        if SESSION_HEADER in response.headers:
            self._session_id = response.headers[SESSION_HEADER]
        return response

    @staticmethod
    def _parse_body(response: httpx.Response) -> dict[str, Any] | None:
        content_type = response.headers.get("content-type", "")
        text = response.text
        if not text.strip():
            return None
        if "text/event-stream" in content_type:
            for line in text.splitlines():
                if line.startswith("data:"):
                    return json.loads(line[len("data:"):].strip())
            return None
        return json.loads(text)

    async def request(self, method: str, params: dict[str, Any] | None = None) -> Any:
        msg_id = _next_id()
        response = await self._post(_make_message(method, params, msg_id))
        response.raise_for_status()
        body = self._parse_body(response)
        if body is None:
            raise MCPProtocolError(f"No JSON-RPC response body for method '{method}'")
        if "error" in body:
            err = body["error"]
            raise MCPProtocolError(f"{err.get('message')} (code {err.get('code')})")
        return body.get("result")

    async def notify(self, method: str, params: dict[str, Any] | None = None) -> None:
        response = await self._post(_make_message(method, params, msg_id=None))
        response.raise_for_status()

    async def close(self) -> None:
        try:
            if self._session_id:
                await self._client.delete(self._url, headers={SESSION_HEADER: self._session_id})
        except Exception:
            pass  # best-effort session teardown; don't block shutdown on it
        finally:
            await self._client.aclose()


Session = StdioSession | HttpSession


async def initialize_session(session: Session, client_name: str) -> dict[str, Any]:
    result = await session.request(
        "initialize",
        {
            "protocolVersion": PROTOCOL_VERSION,
            "capabilities": {},
            "clientInfo": {"name": client_name, "version": "0.1.0"},
        },
    )
    await session.notify("notifications/initialized")
    return result


async def list_tools(session: Session) -> list[dict[str, Any]]:
    result = await session.request("tools/list")
    return result.get("tools", []) if result else []


async def call_tool(session: Session, name: str, arguments: dict[str, Any]) -> dict[str, Any]:
    result = await session.request("tools/call", {"name": name, "arguments": arguments})
    return result or {}
