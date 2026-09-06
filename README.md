# host_mcp_redes

A console chatbot that acts as an **MCP host**: it talks to the Anthropic API (Claude) and gives it tools by connecting to one or more [Model Context Protocol](https://modelcontextprotocol.io/) servers over the stdio transport.

Built for Project 1 ("Uso de un protocolo existente") of CC3067 Redes at Universidad del Valle de Guatemala.

## Overview

The host:

1. Reads a list of MCP servers from `mcp_config.json` and launches each one as a subprocess.
2. Asks every server for its tools (`list_tools`) and converts them into the `tools` format expected by the Anthropic Messages API.
3. Runs a console chat loop: your message and the full conversation history are sent to Claude on every turn, so follow-up questions are resolved with context.
4. When Claude responds with a `tool_use` block, the host looks up which MCP server owns that tool, calls it (`call_tool`), and feeds the result back to Claude as a `tool_result` — repeating until Claude produces a final text answer.
5. Every tool call is logged to the console and appended to `logs/mcp_interactions.jsonl`.

No JSON-RPC is implemented by hand: all MCP wire communication goes through the official `mcp` Python SDK.

## Features implemented

- Direct connection to the Anthropic API, answering general knowledge questions with no tools involved.
- Full in-memory conversation history sent on every request, so multi-turn context is preserved (e.g. "Who was Alan Turing?" → "When was he born?").
- A readable console log plus a structured `logs/mcp_interactions.jsonl` file for every MCP request/response.
- Config-driven MCP server connections (`mcp_config.json`): adding a server never requires touching Python code.
- Integration with the official **Filesystem MCP server** and **Git MCP server**, demonstrated by a scenario where Claude creates a README file and commits it to a Git repository using only MCP tools.

## Prerequisites

- **Python 3.10+**
- **[uv](https://docs.astral.sh/uv/)** (used for all dependency/environment management — no bare `pip`/`venv`)
- **Node.js** (provides `npx`, needed to run `@modelcontextprotocol/server-filesystem`)
- **Git** (the host bootstraps a local repo for the demo; the Git MCP server also shells out to `git`)
- An **Anthropic API key** ([console.anthropic.com](https://console.anthropic.com/) — the $5 free credit is enough for this project)

## Installation

```bash
# 1. Clone the repository and move into it
git clone <your-repo-url>
cd host_mcp_redes

# 2. Create the virtual environment and install dependencies
uv venv
uv sync

# 3. Configure your API key
cp .env.example .env
# then edit .env and set ANTHROPIC_API_KEY=sk-ant-...
```

`uv sync` installs everything declared in `pyproject.toml` (`anthropic`, `mcp`, `python-dotenv`, plus dev dependencies). The Filesystem and Git MCP servers themselves are **not** Python/Node dependencies you install manually — they're launched on demand via `npx` and `uvx` the first time the host runs (see `mcp_config.json`), and `uv`/`npx` will download them automatically.

## Running the chatbot

```bash
uv run python src/main.py
```

On startup the host prints which MCP servers it connected to and how many tools each exposed, then drops you into a prompt:

```
Connected to MCP server 'filesystem' (14 tools).
Connected to MCP server 'git' (12 tools).
Connected to MCP server 'f1_strategy' (9 tools).
Connected to MCP server 'text_conversion' (6 tools).

MCP chatbot host ready. Type 'exit' to quit.

You: _
```

Type `exit`, `quit`, `salir`, or press Ctrl+C/Ctrl+D to end the session.

## Configuring MCP servers (`mcp_config.json`)

Servers are declared the same way Claude Desktop does it:

```json
{
  "mcpServers": {
    "filesystem": {
      "command": "npx",
      "args": ["-y", "@modelcontextprotocol/server-filesystem", "${WORKSPACE_DIR}"]
    },
    "git": {
      "command": "uvx",
      "args": ["mcp-server-git", "--repository", "${WORKSPACE_DIR}"]
    },
    "text_conversion": {
      "transport": "streamable-http",
      "url": "http://127.0.0.1:8080/mcp"
    }
  }
}
```

Two transports are supported, selected per-server by the `transport` field
(`stdio` is the default when it's omitted, for backward compatibility with
existing entries):

- **`stdio`** (local servers, spawned as a subprocess): `command`, `args`,
  optional `env`.
- **`streamable-http`** (remote servers, reached over HTTP): `url` — the
  server's MCP endpoint. This is how the remote `remote_mcp_convertion`
  server (project item 7) is consumed: run
  `gcloud run services proxy remote-mcp-convertion --region=us-central1`
  in a separate terminal first, which exposes the authenticated Cloud Run
  service locally at `http://127.0.0.1:8080/mcp`.

Adding a new server means adding a new entry under `mcpServers` — no Python
changes needed for either transport.

`args` (for `stdio` servers) may use two placeholders that the host substitutes with absolute paths before spawning the process:

- `${WORKSPACE_DIR}` → `<project_root>/workspace` (the sandboxed directory used for the filesystem/git demo)
- `${PROJECT_ROOT}` → the repository root

Every tool the host discovers is exposed to Claude as `mcp__<server>__<tool>` (e.g. `mcp__git__git_commit`) — the same namespacing convention Claude Code itself uses. This means two servers can safely expose identically-named tools (e.g. two `mcp-server-git` instances pointed at different repositories) without colliding, since the Anthropic API requires every tool name to be unique. This also shows up in the console/JSONL logs, which record the server and the tool's original (non-namespaced) name.

## Demo scenario: Filesystem + Git MCP servers

The `workspace/` directory is the sandbox: it's the only path the Filesystem MCP server is allowed to touch, and the only repository the Git MCP server is allowed to operate on (`--repository` above; without it, `mcp-server-git` places no restriction on `repo_path` at all). The host also automatically runs `git init` inside `workspace/` on first launch — the official `mcp-server-git` has no `git_init` tool, every one of its tools requires an already-existing repository, so this one-time bootstrap plays the same role as creating the directory itself.

With the chatbot running, try:

```
You: Create a file named README.md inside the workspace with a one-line description
     of this project, then stage it and commit it to the git repository with the
     message "Add README".
```

Claude will chain multiple tool calls across both servers — `write_file` (filesystem), then `git_add` and `git_commit` (git) — using the `repo_path`/`path` arguments it infers from the conversation. Each call is printed to the console and appended to `logs/mcp_interactions.jsonl`. You can verify the result directly:

```bash
cd workspace
git log --oneline
cat README.md
```

## Demo scenario: remote MCP server (`text_conversion`)

With the Cloud Run proxy running (see above) and `text_conversion` present in
`mcp_config.json`, try:

```
You: Encode the text "Redes CC3067" to Morse code using your tools, then
     decode it back to confirm it round-trips correctly.
```

Claude calls `encode_to_morse` and `decode_from_morse` on the remote server —
the request/response round-trips over HTTPS to Cloud Run (via the local
authenticated proxy) instead of a local subprocess, but shows up in the
console/JSONL logs exactly like any other MCP server call.

## Logging

- **Console**: one line per MCP tool call — timestamp, server, tool name, a truncated summary of the parameters, and a truncated summary of the result.
- **File** (`logs/mcp_interactions.jsonl`, generated at runtime, not committed to version control): one JSON object per line with the full, untruncated request and response:

  ```json
  {"timestamp": "2026-09-05T20:14:03.123456+00:00", "server": "filesystem", "tool": "write_file", "request": {"path": "...", "content": "..."}, "response": {"is_error": false, "content": "..."}}
  ```

## Project structure

```
host_mcp_redes/
├── src/
│   ├── main.py          # entry point: console chat loop
│   ├── llm_client.py    # Anthropic API wrapper (messages, tool_use, tool_result)
│   ├── mcp_client.py     # MCP server connections, tool discovery, tool invocation
│   ├── config.py         # .env / mcp_config.json loading
│   └── logger.py         # console + JSONL logging
├── tests/                 # pytest unit tests for the pure-logic pieces
├── logs/                  # mcp_interactions.jsonl (generated, gitignored)
├── workspace/             # sandbox dir for the filesystem/git demo (gitignored)
├── mcp_config.json        # declares which MCP servers to launch
├── .env.example           # template for ANTHROPIC_API_KEY
└── pyproject.toml         # dependencies, managed with uv
```

## Running tests

```bash
uv run pytest
```

## Notes on scope

- Item 5 of the project (a non-trivial custom local MCP server, `mcp_f1_strategy`) lives in a separate repository and is wired in here purely by an entry in `mcp_config.json` — no host code changes needed, since it uses the same `stdio` transport as the official servers.
- Classmates' MCP servers (project part 6) are added the same way, as more `stdio` entries.
- The remote MCP server (part 7, `remote_mcp_convertion`) uses the `streamable-http` transport instead, which required adding transport branching to `mcp_client.py` (see "Configuring MCP servers" above) — `stdio`-only assumptions don't carry over to a server that isn't a local subprocess.
