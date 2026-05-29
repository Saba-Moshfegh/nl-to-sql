from contextlib import AsyncExitStack
from typing import Any, Optional

from app.agent_types import McpToolResult, mcp_tool_to_openai_tool


class DbToolsMcpClient:
    def __init__(self, server_url: str, conn: str):
        self._server_url = server_url
        self._conn = conn
        self._exit_stack: Optional[AsyncExitStack] = None
        self._session = None
        self._tool_definitions: list[dict[str, Any]] = []
        self._available_tools: set[str] = set()

    @property
    def available_tools(self) -> set[str]:
        return self._available_tools

    @property
    def tool_definitions(self) -> list[dict[str, Any]]:
        return self._tool_definitions

    async def connect(self) -> None:
        from mcp import ClientSession
        from mcp.client.sse import sse_client

        self._exit_stack = AsyncExitStack()

        read_stream, write_stream = await self._exit_stack.enter_async_context(
            sse_client(self._server_url)
        )
        self._session = await self._exit_stack.enter_async_context(ClientSession(read_stream, write_stream))
        await self._session.initialize()

        tool_response = await self._session.list_tools()
        self._tool_definitions, self._available_tools = self._build_tool_definitions(
            getattr(tool_response, "tools", [])
        )

    async def call_tool(self, tool_name: str, arguments: dict[str, Any]) -> McpToolResult:
        if self._session is None:
            raise RuntimeError("MCP session is not initialized.")

        result = await self._session.call_tool(tool_name, {"conn": self._conn, **arguments})
        return McpToolResult.from_call_tool_result(result)

    async def close(self) -> None:
        if self._exit_stack is None:
            return
        await self._exit_stack.aclose()
        self._exit_stack = None

    def _build_tool_definitions(self, tools: list[Any]) -> tuple[list[dict[str, Any]], set[str]]:
        definitions: list[dict[str, Any]] = []
        names: set[str] = set()
        for tool in tools:
            definition = mcp_tool_to_openai_tool(tool)
            if not definition:
                continue

            definitions.append(definition)
            names.add(definition["function"]["name"])

        return definitions, names
