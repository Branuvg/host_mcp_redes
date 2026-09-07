"""Configuration loading: environment variables and mcp_config.json."""

from __future__ import annotations

import json
import os
import subprocess
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv

PROJECT_ROOT = Path(__file__).resolve().parent.parent
MCP_CONFIG_PATH = PROJECT_ROOT / "mcp_config.json"
WORKSPACE_DIR = PROJECT_ROOT / "workspace"

DEFAULT_MODEL = "claude-haiku-4-5-20251001"

# Tokens in mcp_config.json that get substituted with absolute paths before
# a server subprocess is spawned. Lets mcp_config.json stay portable across
# machines instead of hardcoding an absolute path. ${PROJECT_ROOT}/../<repo>
# covers any sibling MCP server repo without needing a dedicated token here.
PATH_PLACEHOLDERS = {
    "${WORKSPACE_DIR}": str(WORKSPACE_DIR),
    "${PROJECT_ROOT}": str(PROJECT_ROOT),
}


@dataclass
class Config:
    """Runtime configuration for the chatbot host."""

    api_key: str
    model: str
    mcp_servers: dict[str, dict]


def _substitute_placeholders(value: str) -> str:
    """Replace known ${PLACEHOLDER} tokens in a single argument string."""
    for token, replacement in PATH_PLACEHOLDERS.items():
        value = value.replace(token, replacement)
    return value


def load_mcp_servers(config_path: Path = MCP_CONFIG_PATH) -> dict[str, dict]:
    """Load the `mcpServers` section of mcp_config.json.

    Each server entry's `args` and `cwd` are scanned for path placeholders
    (e.g. ${WORKSPACE_DIR}) so new servers can be added to the JSON file
    without touching this module.
    """
    with open(config_path, encoding="utf-8") as f:
        data = json.load(f)

    servers = data.get("mcpServers", {})
    for server_cfg in servers.values():
        server_cfg["args"] = [_substitute_placeholders(arg) for arg in server_cfg.get("args", [])]
        if "cwd" in server_cfg:
            server_cfg["cwd"] = _substitute_placeholders(server_cfg["cwd"])
    return servers


def load_config() -> Config:
    """Load API credentials from .env and MCP server declarations from JSON."""
    load_dotenv(PROJECT_ROOT / ".env")

    api_key = os.environ.get("ANTHROPIC_API_KEY")
    if not api_key:
        raise RuntimeError(
            "ANTHROPIC_API_KEY is not set. Copy .env.example to .env and add your API key."
        )

    model = os.environ.get("ANTHROPIC_MODEL", DEFAULT_MODEL)
    mcp_servers = load_mcp_servers()

    WORKSPACE_DIR.mkdir(parents=True, exist_ok=True)
    _ensure_git_repo(WORKSPACE_DIR)

    return Config(api_key=api_key, model=model, mcp_servers=mcp_servers)


def _ensure_git_repo(path: Path) -> None:
    """Initialize `path` as a git repository if it isn't one yet.

    The official mcp-server-git only operates on an existing repository (it
    has no `git_init` tool: every tool call requires `repo_path` to already
    resolve via `git.Repo(repo_path)`). This bootstraps that precondition
    once, the same way `path.mkdir()` above bootstraps the directory itself.
    """
    if (path / ".git").exists():
        return
    subprocess.run(["git", "init", str(path)], check=True, capture_output=True)
