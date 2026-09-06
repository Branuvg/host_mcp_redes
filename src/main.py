"""Console entry point for the MCP chatbot host.

Connects to every MCP server declared in mcp_config.json, exposes their
tools to Claude, and runs a simple read-eval-print loop in the terminal.
"""

from __future__ import annotations

import asyncio
import sys

from config import load_config
from llm_client import LLMClient
from mcp_client import MCPClientManager

EXIT_COMMANDS = {"exit", "quit", "salir"}

# Claude's replies may contain characters (emoji, accented text) outside the
# legacy code page some terminals default to on Windows (e.g. cp1252).
sys.stdout.reconfigure(encoding="utf-8", errors="replace")
sys.stderr.reconfigure(encoding="utf-8", errors="replace")


async def main() -> None:
    config = load_config()

    manager = MCPClientManager()
    errors = await manager.connect_all(config.mcp_servers)
    if errors:
        print(
            f"\n{len(errors)} of {len(config.mcp_servers)} MCP server(s) failed to connect "
            "and will be unavailable this session:"
        )
        for server_name, message in errors.items():
            print(f"  - {server_name}: {message}")
        print("Continuing with the servers that did connect.\n")

    llm = LLMClient(
        api_key=config.api_key,
        model=config.model,
        tools=manager.get_anthropic_tools(),
        tool_executor=manager.call_tool,
    )

    print("\nMCP chatbot host ready. Type 'exit' to quit.\n")

    try:
        while True:
            try:
                user_input = input("You: ").strip()
            except (EOFError, KeyboardInterrupt):
                print()
                break

            if not user_input:
                continue
            if user_input.lower() in EXIT_COMMANDS:
                break

            reply = await llm.send_user_message(user_input)
            print(f"\nClaude: {reply}\n")
    finally:
        await manager.aclose()


if __name__ == "__main__":
    asyncio.run(main())
