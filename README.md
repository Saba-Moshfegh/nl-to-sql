# Natural Language SQL Agent

Local agent for asking business questions against Postgres. It uses:

- Ollama as a local OpenAI-compatible LLM server
- an external Postgres MCP server over SSE
- a manual tool-calling loop in Python
- local CSV result files and JSON metadata

SQL is not shown in the user-facing answer. Executed SQL is saved only in local metadata for debugging.

## Architecture

```mermaid
flowchart LR
    User["Developer"]
    Main["app.main"]
    Agent["Manual agent loop"]
    LLM["Ollama<br/>OpenAI-compatible API"]
    MCPClient["MCP SSE client"]
    MCPServer["Postgres MCP SSE service"]
    DB["Postgres"]
    Files["artifacts/<br/>CSV + JSON"]

    User --> Main
    Main --> Agent
    Agent --> LLM
    Agent --> MCPClient
    MCPClient --> MCPServer
    MCPServer --> DB
    Main --> Files
```

## Setup

Install Python dependencies:

```bash
pip install -r requirements.txt
```

Start the local test database and MCP service:

```bash
docker compose up -d postgres postgres-mcp
```

Install and start Ollama:

```bash
brew install ollama
nohup ollama serve > /tmp/ollama.log 2>&1 &
ollama pull llama3.2
```

## Configuration

Local defaults live in `app/config.py`:

- `database_uri`: local Docker Postgres on `localhost:5433`, using the read-only `agent_reader` user
- `mcp_database_uri`: container-to-container Postgres URI for the MCP service
- `agent_model`: `llama3.2`
- `llm_base_url`: `http://localhost:11434/v1`
- `mcp_server_url`: `http://localhost:8000/sse`
- `results_dir`: `artifacts/results`
- `metadata_dir`: `artifacts/metadata`

Artifact paths are resolved relative to the project root, not the user home directory.

The MCP server runs as a background Docker Compose service. The Python agent connects to it over SSE at `mcp_server_url`.

`mcp_database_uri` documents the URI the MCP container uses inside Docker Compose. Keep it in sync with the `DATABASE_URI` value in `docker-compose.yml` if you change database settings.

Read-only SQL is protected in two places:

- The MCP server is configured with `--access-mode=restricted`.
- The local test database connection uses the `agent_reader` Postgres role, which only has `SELECT` grants.

For a real company database, use a database-team-managed read-only user in `mcp_database_uri`. The prompt also tells the LLM to use read-only tools, but the prompt is not a security boundary.

## Healthcheck

Check local dependencies:

```bash
python3 -m app.healthcheck
```

Optional explicit actions:

```bash
python3 -m app.healthcheck --start-ollama
python3 -m app.healthcheck --pull-model
```

The healthcheck validates config, checks the Ollama endpoint/model, checks the Postgres host socket, and checks the MCP SSE URL. It only starts/pulls Ollama when explicitly asked.

## Run

Run the hardcoded questions:

```bash
python3 -m app.main
```

Stop the test database when done:

```bash
docker compose stop postgres postgres-mcp
```

## Output

Each run writes:

- CSV results to `artifacts/results`
- JSON metadata to `artifacts/metadata`

Metadata includes the question, final natural-language answer, executed SQL queries, row count, CSV path, tool trace, and status/error.

## Type Flow

```mermaid
flowchart TD
    MCPTools["MCP tool objects"]
    ToolDef["McpToolDefinition"]
    OpenAITools["OpenAI tool definitions"]
    RawCall["OpenAI SDK tool_call object"]
    AgentCall["AgentToolCall"]
    MCPArgs["Python dict arguments"]
    MCPResult["MCP CallToolResult"]
    QueryResult["QueryResult"]
    Trace["ToolTraceEntry"]
    AgentResult["AgentRunResult"]
    RunRecord["RunRecord JSON"]
    CSV["CSV"]

    MCPTools --> ToolDef
    ToolDef --> OpenAITools
    RawCall --> AgentCall
    AgentCall --> MCPArgs
    MCPArgs --> MCPResult
    MCPResult --> QueryResult
    AgentCall --> Trace
    MCPResult --> Trace
    QueryResult --> AgentResult
    Trace --> AgentResult
    AgentResult --> RunRecord
    QueryResult --> CSV
```

Type boundary rules:

- MCP tool metadata becomes `McpToolDefinition`, then OpenAI-compatible tool definitions.
- OpenAI SDK tool calls stay in OpenAI format for message history, but are parsed into `AgentToolCall` for validation and MCP execution.
- MCP results prefer `structuredContent`; otherwise text content is parsed as JSON when possible.
- Only `execute_sql` results become `QueryResult` for CSV output.

## Local Test Database

The Docker database uses:

- database: `agentic_ai_demo`
- read-only app user: `agent_reader`
- read-only app password: `agent_reader`
- admin user: `postgres`
- admin password: `postgres`
- port: `5433`

Seed tables: `customers`, `products`, `orders`, and `order_items`.

If you created the local Docker database before the `agent_reader` role existed, recreate only the local test database volume:

```bash
docker compose down -v
docker compose up -d postgres
```
