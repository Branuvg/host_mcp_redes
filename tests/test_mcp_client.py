"""Tests for MCP <-> Anthropic tool/content conversion helpers.

Uses plain dicts (the shape raw JSON-RPC `tools/list`/`tools/call` results
actually come back as — see `jsonrpc_client.py`), not `mcp` SDK types.
"""

from mcp_client import MCPClientManager, _content_to_text, _exposed_name, _mcp_tool_to_anthropic


def test_exposed_name_namespaces_by_server():
    assert _exposed_name("filesystem", "write_file") == "mcp__filesystem__write_file"


def test_mcp_tool_to_anthropic_maps_fields():
    tool = {
        "name": "write_file",
        "description": "Write a file to disk",
        "inputSchema": {"type": "object", "properties": {"path": {"type": "string"}}},
    }

    result = _mcp_tool_to_anthropic(tool, "mcp__filesystem__write_file", "filesystem")

    assert result == {
        "name": "mcp__filesystem__write_file",
        "description": "Write a file to disk (MCP server: filesystem)",
        "input_schema": {"type": "object", "properties": {"path": {"type": "string"}}},
    }


def test_mcp_tool_to_anthropic_handles_missing_description():
    tool = {"name": "noop", "description": None, "inputSchema": {}}

    result = _mcp_tool_to_anthropic(tool, "mcp__git__noop", "git")

    assert result["description"] == "(MCP server: git)"


def test_two_servers_with_same_tool_name_get_distinct_exposed_names():
    assert _exposed_name("git", "git_commit") != _exposed_name("git-test", "git_commit")


def test_content_to_text_joins_text_blocks():
    blocks = [{"type": "text", "text": "hello"}, {"type": "text", "text": "world"}]

    assert _content_to_text(blocks) == "hello\nworld"


def test_content_to_text_flags_unsupported_blocks():
    blocks = [{"type": "image"}]

    assert "unsupported content type" in _content_to_text(blocks)


def test_content_to_text_empty_list():
    assert _content_to_text([]) == ""


async def test_connect_all_records_error_for_unsupported_transport_without_raising():
    manager = MCPClientManager()

    errors = await manager.connect_all({"bad_server": {"transport": "websocket", "url": "ws://x"}})

    assert "bad_server" in errors
    assert "unsupported transport 'websocket'" in errors["bad_server"]
    assert manager.get_connection_errors() == errors
    assert manager.get_anthropic_tools() == []


async def test_connect_all_keeps_good_servers_when_another_fails():
    manager = MCPClientManager()

    errors = await manager.connect_all(
        {
            "bad_server": {"transport": "websocket", "url": "ws://x"},
            "also_bad": {"transport": "carrier-pigeon"},
        }
    )

    assert set(errors) == {"bad_server", "also_bad"}
    # Neither failure should have raised or stopped the loop early.
    assert manager.get_server_tool_counts() == {}
