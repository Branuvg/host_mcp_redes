"""Tests for mcp_config.json parsing and path placeholder substitution."""

import json

from config import load_mcp_servers


def test_load_mcp_servers_substitutes_workspace_placeholder(tmp_path):
    config_file = tmp_path / "mcp_config.json"
    config_file.write_text(
        json.dumps(
            {
                "mcpServers": {
                    "filesystem": {
                        "command": "npx",
                        "args": ["-y", "@modelcontextprotocol/server-filesystem", "${WORKSPACE_DIR}"],
                    }
                }
            }
        ),
        encoding="utf-8",
    )

    servers = load_mcp_servers(config_file)

    assert "filesystem" in servers
    last_arg = servers["filesystem"]["args"][-1]
    assert "${WORKSPACE_DIR}" not in last_arg
    assert last_arg.endswith("workspace")


def test_load_mcp_servers_leaves_plain_args_untouched(tmp_path):
    config_file = tmp_path / "mcp_config.json"
    config_file.write_text(
        json.dumps({"mcpServers": {"git": {"command": "uvx", "args": ["mcp-server-git"]}}}),
        encoding="utf-8",
    )

    servers = load_mcp_servers(config_file)

    assert servers["git"]["args"] == ["mcp-server-git"]


def test_load_mcp_servers_substitutes_placeholders_in_cwd(tmp_path):
    config_file = tmp_path / "mcp_config.json"
    config_file.write_text(
        json.dumps(
            {
                "mcpServers": {
                    "construction_supervision": {
                        "command": "uv",
                        "args": ["run", "python", "-m", "construction_supervision_mcp"],
                        "cwd": "${PROJECT_ROOT}/../construction-supervision-mcp",
                    }
                }
            }
        ),
        encoding="utf-8",
    )

    servers = load_mcp_servers(config_file)

    cwd = servers["construction_supervision"]["cwd"]
    assert "${PROJECT_ROOT}" not in cwd
    assert cwd.endswith("construction-supervision-mcp")
