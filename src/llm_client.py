"""Wrapper around the Anthropic API: conversation history and the tool_use loop.

Holds the full message history in memory for the life of the session so
follow-up questions ("when was he born?" after "who was Alan Turing?") are
resolved using prior turns as context.
"""

from __future__ import annotations

from typing import Any, Awaitable, Callable

from anthropic import AsyncAnthropic

MAX_TOKENS = 4096

# (tool_name, arguments) -> (result_text, is_error)
ToolExecutor = Callable[[str, dict[str, Any]], Awaitable[tuple[str, bool]]]

# Called once per tool invocation during a turn: (tool_name, arguments, result_text, is_error).
# Lets a UI (e.g. the Streamlit app) surface tool activity without changing the
# console/JSONL logging, which happens independently inside the tool_executor.
ToolCallObserver = Callable[[str, dict[str, Any], str, bool], None]


class LLMClient:
    """Drives one conversation with Claude, resolving tool_use turns via MCP."""

    def __init__(
        self,
        api_key: str,
        model: str,
        tools: list[dict[str, Any]],
        tool_executor: ToolExecutor,
    ) -> None:
        self._client = AsyncAnthropic(api_key=api_key)
        self._model = model
        self._tools = tools
        self._tool_executor = tool_executor
        self._messages: list[dict[str, Any]] = []

    async def send_user_message(self, text: str, on_tool_call: ToolCallObserver | None = None) -> str:
        """Send a user message, resolve any tool_use turns, and return Claude's final reply.

        `on_tool_call`, if given, is invoked synchronously once per tool call
        made while resolving this turn — purely for UI observability, it does
        not affect the conversation sent back to Claude.
        """
        self._messages.append({"role": "user", "content": text})

        while True:
            response = await self._client.messages.create(
                model=self._model,
                max_tokens=MAX_TOKENS,
                tools=self._tools,
                messages=self._messages,
            )

            self._messages.append({"role": "assistant", "content": response.content})

            tool_use_blocks = [block for block in response.content if block.type == "tool_use"]
            if not tool_use_blocks:
                return "".join(block.text for block in response.content if block.type == "text")

            tool_result_blocks = []
            for block in tool_use_blocks:
                result_text, is_error = await self._tool_executor(block.name, block.input)
                if on_tool_call is not None:
                    on_tool_call(block.name, block.input, result_text, is_error)
                tool_result_blocks.append(
                    {
                        "type": "tool_result",
                        "tool_use_id": block.id,
                        "content": result_text,
                        "is_error": is_error,
                    }
                )

            self._messages.append({"role": "user", "content": tool_result_blocks})

    def reset(self) -> None:
        """Clear the conversation history, starting a fresh session with the same tools."""
        self._messages = []
