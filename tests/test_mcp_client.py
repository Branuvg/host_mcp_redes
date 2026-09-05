"""Tests for MCP <-> Anthropic tool/content conversion helpers."""

from types import SimpleNamespace

from mcp_client import _content_to_text, _mcp_tool_to_anthropic


def test_mcp_tool_to_anthropic_maps_fields():
    tool = SimpleNamespace(
        name="write_file",
        description="Write a file to disk",
        input_schema={"type": "object", "properties": {"path": {"type": "string"}}},
    )

    result = _mcp_tool_to_anthropic(tool)

    assert result == {
        "name": "write_file",
        "description": "Write a file to disk",
        "input_schema": {"type": "object", "properties": {"path": {"type": "string"}}},
    }


def test_mcp_tool_to_anthropic_handles_missing_description():
    tool = SimpleNamespace(name="noop", description=None, input_schema={})

    result = _mcp_tool_to_anthropic(tool)

    assert result["description"] == ""


def test_content_to_text_joins_text_blocks():
    blocks = [SimpleNamespace(type="text", text="hello"), SimpleNamespace(type="text", text="world")]

    assert _content_to_text(blocks) == "hello\nworld"


def test_content_to_text_flags_unsupported_blocks():
    blocks = [SimpleNamespace(type="image")]

    assert "unsupported content type" in _content_to_text(blocks)


def test_content_to_text_empty_list():
    assert _content_to_text([]) == ""
