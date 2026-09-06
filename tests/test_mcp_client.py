"""Tests for MCP <-> Anthropic tool/content conversion helpers."""

from types import SimpleNamespace

import pytest

from mcp_client import MCPClientManager, _content_to_text, _exposed_name, _mcp_tool_to_anthropic


def test_exposed_name_namespaces_by_server():
    assert _exposed_name("filesystem", "write_file") == "mcp__filesystem__write_file"


def test_mcp_tool_to_anthropic_maps_fields():
    tool = SimpleNamespace(
        name="write_file",
        description="Write a file to disk",
        input_schema={"type": "object", "properties": {"path": {"type": "string"}}},
    )

    result = _mcp_tool_to_anthropic(tool, "mcp__filesystem__write_file", "filesystem")

    assert result == {
        "name": "mcp__filesystem__write_file",
        "description": "Write a file to disk (MCP server: filesystem)",
        "input_schema": {"type": "object", "properties": {"path": {"type": "string"}}},
    }


def test_mcp_tool_to_anthropic_handles_missing_description():
    tool = SimpleNamespace(name="noop", description=None, input_schema={})

    result = _mcp_tool_to_anthropic(tool, "mcp__git__noop", "git")

    assert result["description"] == "(MCP server: git)"


def test_two_servers_with_same_tool_name_get_distinct_exposed_names():
    assert _exposed_name("git", "git_commit") != _exposed_name("git-test", "git_commit")


def test_content_to_text_joins_text_blocks():
    blocks = [SimpleNamespace(type="text", text="hello"), SimpleNamespace(type="text", text="world")]

    assert _content_to_text(blocks) == "hello\nworld"


def test_content_to_text_flags_unsupported_blocks():
    blocks = [SimpleNamespace(type="image")]

    assert "unsupported content type" in _content_to_text(blocks)


def test_content_to_text_empty_list():
    assert _content_to_text([]) == ""


async def test_connect_all_rejects_unsupported_transport():
    manager = MCPClientManager()

    with pytest.raises(ValueError, match="unsupported transport 'websocket'"):
        await manager.connect_all({"bad_server": {"transport": "websocket", "url": "ws://x"}})
