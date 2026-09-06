"""Streamlit web UI for the MCP chatbot host.

Wraps the same config/mcp_client/llm_client core used by the console app
(src/main.py) in a browser chat interface. The MCP connections and the
Claude conversation are kept in one shared, process-wide resource (built
once via st.cache_resource) so that every rerun Streamlit does on each
user interaction reuses the already-connected servers instead of
respawning subprocesses each time.

Run with: streamlit run src/streamlit_app.py
(default port 8501 - does not collide with the remote MCP server's
Cloud Run proxy on port 8080; see README "Web UI" section.)
"""

from __future__ import annotations

import asyncio
import threading
from dataclasses import dataclass, field
from typing import Any

import streamlit as st

from config import load_config
from llm_client import LLMClient
from mcp_client import MCPClientManager

st.set_page_config(page_title="MCP Chat Host", page_icon="🛰️", layout="wide")


class _BackgroundLoop:
    """Runs one asyncio event loop forever on a dedicated background thread.

    Streamlit's own execution model is synchronous, but the MCP client and
    the Anthropic client are async. Rather than opening and closing a new
    event loop on every rerun (which would drop the long-lived MCP stdio/HTTP
    connections), one loop is created once and every coroutine is submitted
    to it from Streamlit's thread with `run()`, blocking until it completes.
    """

    def __init__(self) -> None:
        self.loop = asyncio.new_event_loop()
        self._thread = threading.Thread(target=self._run_forever, daemon=True)
        self._thread.start()

    def _run_forever(self) -> None:
        asyncio.set_event_loop(self.loop)
        self.loop.run_forever()

    def run(self, coro: Any) -> Any:
        return asyncio.run_coroutine_threadsafe(coro, self.loop).result()


@dataclass
class ToolCallRecord:
    """One tool invocation, captured for display alongside the assistant's reply."""

    server: str
    tool: str
    arguments: dict[str, Any]
    result: str
    is_error: bool


@dataclass
class Host:
    """Everything the UI needs: the background loop plus the connected MCP+LLM stack."""

    background: _BackgroundLoop
    manager: MCPClientManager
    llm: LLMClient
    model: str
    server_tool_counts: dict[str, int] = field(default_factory=dict)
    connection_errors: dict[str, str] = field(default_factory=dict)


@st.cache_resource(show_spinner="Connecting to MCP servers...")
def get_host() -> Host:
    """Build the shared MCP+LLM stack once for the life of the Streamlit process.

    A server that fails to connect (e.g. a remote server whose proxy isn't
    running) does not stop this from succeeding — `connect_all` skips it and
    reports it in `connection_errors` instead of raising, so the rest of the
    chatbot (and every server that did connect) stays usable. Only a failure
    that leaves the host with no usable LLM client at all (e.g. a missing
    `ANTHROPIC_API_KEY`) should reach the caller as an exception.
    """
    config = load_config()
    background = _BackgroundLoop()

    manager = MCPClientManager()
    connection_errors = background.run(manager.connect_all(config.mcp_servers))

    llm = LLMClient(
        api_key=config.api_key,
        model=config.model,
        tools=manager.get_anthropic_tools(),
        tool_executor=manager.call_tool,
    )

    return Host(
        background=background,
        manager=manager,
        llm=llm,
        model=config.model,
        server_tool_counts=manager.get_server_tool_counts(),
        connection_errors=connection_errors,
    )


def render_tool_calls(tool_calls: list[ToolCallRecord]) -> None:
    """Render a turn's tool activity in a collapsed, scannable expander.

    Kept collapsed by default and separate from the main reply bubble so the
    conversation itself stays the primary focus (progressive disclosure) -
    the detail is one click away for anyone verifying what actually ran,
    which doubles as the visible "MCP interaction log" the project asks for.
    """
    if not tool_calls:
        return
    label = f"🔧 {len(tool_calls)} tool call{'s' if len(tool_calls) != 1 else ''}"
    with st.expander(label):
        for call in tool_calls:
            status_icon = "❌" if call.is_error else "✅"
            st.markdown(f"{status_icon} **{call.server}** · `{call.tool}`")
            st.json(call.arguments, expanded=False)
            st.code(call.result, language=None)


def render_sidebar(host: Host) -> None:
    st.sidebar.markdown("## MCP Chat Host")
    st.sidebar.caption("CC3067 Redes — Project 1")

    st.sidebar.markdown("### Connected servers")
    for server_name, tool_count in host.server_tool_counts.items():
        st.sidebar.markdown(f"🟢 **{server_name}** — {tool_count} tools")

    if host.connection_errors:
        st.sidebar.markdown("### Unavailable servers")
        for server_name, message in host.connection_errors.items():
            st.sidebar.markdown(f"🔴 **{server_name}**")
            with st.sidebar.expander("Why?"):
                st.code(message, language=None)
        st.sidebar.caption(
            "These failed to connect at startup and won't be usable this "
            "session, but everything else still works. Restart the app after "
            "fixing the cause (e.g. start a missing proxy) to retry."
        )

    st.sidebar.markdown("### Model")
    st.sidebar.code(host.model, language=None)

    st.sidebar.markdown("---")
    if st.sidebar.button("Clear conversation", use_container_width=True):
        host.llm.reset()
        st.session_state.messages = []
        st.rerun()


def main() -> None:
    try:
        host = get_host()
    except Exception as exc:  # noqa: BLE001 - surfaced to the user, not swallowed
        st.error(
            "Could not start the MCP chatbot host.\n\n"
            f"**{type(exc).__name__}:** {exc}\n\n"
            "Common causes: `ANTHROPIC_API_KEY` missing from `.env`, or a "
            "`streamable-http` server (e.g. the remote MCP's Cloud Run proxy) "
            "not running yet."
        )
        st.stop()
        return

    render_sidebar(host)

    st.title("🛰️ MCP Chat Host")
    st.caption(
        "A console chatbot's web front-end: Claude, backed by every MCP server "
        "listed in the sidebar."
    )

    if "messages" not in st.session_state:
        st.session_state.messages = []

    for message in st.session_state.messages:
        with st.chat_message(message["role"]):
            st.markdown(message["content"])
            render_tool_calls(message.get("tool_calls", []))

    prompt = st.chat_input("Ask a question, or ask me to use a tool...")
    if not prompt:
        return

    st.session_state.messages.append({"role": "user", "content": prompt, "tool_calls": []})
    with st.chat_message("user"):
        st.markdown(prompt)

    with st.chat_message("assistant"):
        tool_calls: list[ToolCallRecord] = []

        def on_tool_call(name: str, arguments: dict[str, Any], result: str, is_error: bool) -> None:
            server_name, mcp_tool_name = host.manager.resolve_tool_name(name) or ("unknown", name)
            tool_calls.append(ToolCallRecord(server_name, mcp_tool_name, arguments, result, is_error))

        with st.spinner("Thinking..."):
            reply = host.background.run(host.llm.send_user_message(prompt, on_tool_call=on_tool_call))

        st.markdown(reply)
        render_tool_calls(tool_calls)

    st.session_state.messages.append(
        {
            "role": "assistant",
            "content": reply,
            "tool_calls": tool_calls,
        }
    )


main()
