import asyncio
import json
from contextlib import AsyncExitStack
from pathlib import Path
import sys
from typing import Any

PROJECT_ROOT = Path(__file__).resolve().parents[1]
APP_DIR = Path(__file__).resolve().parent
sys.path = [
    str(PROJECT_ROOT),
    *[path for path in sys.path if path not in {str(PROJECT_ROOT), str(APP_DIR)}],
]

from app.config import get_settings
from app.agent_types import McpToolResult, mcp_tool_to_openai_tool


ACTIVE_MCP_CONNECTION = "postgresql://agent_reader:agent_reader@postgres:5432/agentic_ai_demo"
TEST_SCHEMA = "public"
TEST_TABLE = "customers"
TEST_SQL = "select * from customers limit 2"
TEST_SAVE_SQL = """
select
    o.status,
    count(*) as order_count
from orders o
group by o.status
order by o.status
"""


def _plain(value: Any) -> Any:
    if hasattr(value, "model_dump"):
        return value.model_dump(mode="json", exclude_none=True)
    if isinstance(value, list):
        return [_plain(item) for item in value]
    if isinstance(value, dict):
        return {key: _plain(item) for key, item in value.items()}
    return value


def _print_json(title: str, value: Any) -> None:
    print(f"\n{title}")
    print(json.dumps(_plain(value), indent=2, default=str))


def _tool_definitions(tools: list[Any]) -> tuple[list[dict[str, Any]], set[str]]:
    definitions: list[dict[str, Any]] = []
    names: set[str] = set()
    for tool in tools:
        definition = mcp_tool_to_openai_tool(tool)
        if not definition:
            continue
        definitions.append(definition)
        names.add(definition["function"]["name"])
    return definitions, names


async def _call_tool(session: Any, tool_name: str, arguments: dict[str, Any]) -> McpToolResult:
    print(f"\nCalling tool: {tool_name}")
    call_arguments = {"conn": ACTIVE_MCP_CONNECTION, **arguments}
    _print_json("Tool arguments", call_arguments)

    raw_result = await session.call_tool(tool_name, call_arguments)
    _print_json("Raw MCP CallToolResult", raw_result)

    result = McpToolResult.from_call_tool_result(raw_result)
    _print_json("Normalized McpToolResult", result)

    print("\nContent passed back to LLM")
    print(result.to_llm_content())
    return result


async def _run() -> None:
    from mcp import ClientSession
    from mcp.client.sse import sse_client

    settings = get_settings()
    print(f"MCP URL: {settings.mcp_server_url}")

    async with AsyncExitStack() as stack:
        read_stream, write_stream = await stack.enter_async_context(
            sse_client(settings.mcp_server_url)
        )
        session = await stack.enter_async_context(ClientSession(read_stream, write_stream))
        await session.initialize()

        tools_response = await session.list_tools()
        tools = getattr(tools_response, "tools", [])
        definitions, tool_names = _tool_definitions(tools)

        print("\nTool names")
        for name in sorted(tool_names):
            print(f"- {name}")

        _print_json("OpenAI-compatible tool definitions", definitions)

        await _call_tool(session, "list_schemas", {})
        await _call_tool(session, "list_tables", {"schema": TEST_SCHEMA})
        await _call_tool(session, "inspect_schema", {"schema": TEST_SCHEMA})
        await _call_tool(session, "inspect_table", {"schema": TEST_SCHEMA, "table": TEST_TABLE})

        query_result = await _call_tool(
            session,
            "execute_read_only_sql",
            {"sql": TEST_SQL, "limit": 10},
        )
        _print_json("Query tool content", query_result.parsed_json())

        await _call_tool(
            session,
            "save_sql_result",
            {"sql": TEST_SAVE_SQL, "chunk_size": 2, "file_prefix": "debug_custom_mcp"},
        )


def main() -> None:
    asyncio.run(_run())


if __name__ == "__main__":
    main()
