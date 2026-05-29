import json
from typing import Any

from pydantic import BaseModel, Field


def _read_value(source: Any, key: str) -> Any:
    if isinstance(source, dict):
        return source.get(key)
    return getattr(source, key, None)


def _tool_parameters_without_conn(input_schema: Any) -> dict[str, Any]:
    if not isinstance(input_schema, dict):
        return {"type": "object", "properties": {}}

    parameters = dict(input_schema)
    properties = parameters.get("properties")
    if isinstance(properties, dict):
        cleaned_properties = dict(properties)
        cleaned_properties.pop("conn", None)
        parameters["properties"] = cleaned_properties

    required = parameters.get("required")
    if isinstance(required, list):
        parameters["required"] = [item for item in required if item != "conn"]

    return parameters


def mcp_tool_to_openai_tool(tool: Any) -> dict[str, Any] | None:
    name = _read_value(tool, "name")
    if not isinstance(name, str) or not name:
        return None

    description = _read_value(tool, "description")
    input_schema = _tool_parameters_without_conn(_read_value(tool, "inputSchema"))

    return {
        "type": "function",
        "function": {
            "name": name,
            "description": description if isinstance(description, str) else f"MCP tool {name}",
            "parameters": input_schema,
        },
    }


def parse_tool_arguments(raw_arguments: Any) -> dict[str, Any]:
    if isinstance(raw_arguments, dict):
        return raw_arguments
    if isinstance(raw_arguments, str):
        try:
            parsed = json.loads(raw_arguments)
        except json.JSONDecodeError:
            return {}
        return parsed if isinstance(parsed, dict) else {}
    return {}


def message_text(content: Any) -> str:
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts: list[str] = []
        for item in content:
            if _read_value(item, "type") == "text":
                text_value = _read_value(item, "text")
                if isinstance(text_value, str):
                    parts.append(text_value)
        return "\n".join(parts).strip()
    return ""


class AgentToolCall(BaseModel):
    turn: int
    tool_call_id: str
    name: str
    arguments: dict[str, Any] = Field(default_factory=dict)

    @classmethod
    def from_openai_tool_call(cls, call: Any) -> "AgentToolCall":
        function = _read_value(call, "function")
        tool_call_id = _read_value(call, "id")
        name = _read_value(function, "name")
        raw_arguments = _read_value(function, "arguments")

        if not isinstance(tool_call_id, str) or not tool_call_id:
            raise ValueError("Model returned a tool call without an id.")
        if not isinstance(name, str) or not name:
            raise ValueError("Model returned a tool call without a function name.")

        return cls(
            tool_call_id=tool_call_id,
            name=name,
            arguments=parse_tool_arguments(raw_arguments),
        )

    def sql_text(self) -> str | None:
        if self.name not in {"execute_read_only_sql", "save_sql_result"}:
            return None
        sql = self.arguments.get("sql")
        if isinstance(sql, str) and sql.strip():
            return sql.strip()
        return None


class McpToolResult(BaseModel):
    raw: str | None = None
    is_error: bool = False

    @classmethod
    def from_call_tool_result(cls, result: Any) -> "McpToolResult":
        is_error = bool(_read_value(result, "isError"))
        content_blocks = _read_value(result, "content")
        if isinstance(content_blocks, list):
            text_parts: list[str] = []
            for block in content_blocks:
                if _read_value(block, "type") == "text":
                    text_value = _read_value(block, "text")
                    if isinstance(text_value, str):
                        text_parts.append(text_value)
            raw = "\n".join(text_parts).strip() or None
            return cls(raw=raw, is_error=is_error)

        structured_content = _read_value(result, "structuredContent")
        if structured_content is not None:
            return cls(raw=json.dumps(structured_content, default=str), is_error=is_error)
        return cls(is_error=is_error)

    def parsed_json(self) -> Any:
        if not self.raw:
            return None
        parsed = json.loads(self.raw)
        if isinstance(parsed, dict):
            if isinstance(parsed["metadata"], dict):
                return parsed["metadata"]
        return None
