from typing import Any

from openai import AsyncOpenAI

from app.agent_types import AgentToolCall, message_text


class QueryAgentRunner:
    def __init__(
        self,
        llm_base_url: str,
        llm_api_key: str,
        model: str,
        max_turns: int,
        mcp_client: Any,
    ):
        self._client = AsyncOpenAI(base_url=llm_base_url, api_key=llm_api_key)
        self._model = model
        self._max_turns = max_turns
        self._mcp_client = mcp_client

    async def run(self, question: str) -> dict[str, Any]:
        messages: list[dict[str, Any]] = [
            {
                "role": "system",
                "content": (
                    "You are a PostgreSQL data agent. "
                    "Use list_schemas, list_tables, inspect_schema, and inspect_table to inspect relevant tables before writing SQL. "
                    "Inspect what you need and commit to write a query."
                    "If you still don't have enough information to write a correct and complete query, or you hit error in execution,"
                    "you can inspect more by calling tools again."
                    "Do not finalize after an error; inspect schema and call execute_read_only_sql or save_sql_result again. "
                    "To avoid query errors, only reference tables and columns that appeared in tool-returned schema details. "
                    "Use execute_read_only_sql to execute a read-only SQL query. "
                    "Use save_sql_result when you want the result written to CSV files. "
                    "A successful result can come from either execute_read_only_sql or save_sql_result. "
                    "Do not show SQL in the final answer. "
                    "Do not give placeholders or offer to write SQL later. "
                    "When you are done, answer in plain business language for a non-technical user. "
                ),
            },
            {"role": "user", "content": question},
        ]
        tool_trace: list[dict[str, Any]] = []
        executed_queries: list[str] = []
        last_row_count: int | None = None
        saved_result_files: list[str] = []
        last_tool_result_had_error = False
        successful_action_count = 0

        for turn in range(1, self._max_turns + 1):
            response = await self._client.chat.completions.create(
                model=self._model,
                messages=messages,
                tools=self._mcp_client.tool_definitions,
                tool_choice="auto",
            )

            choice = response.choices[0]
            message = choice.message
            assistant_text = message_text(getattr(message, "content", None))
            raw_tool_calls = list(getattr(message, "tool_calls", None) or [])
            tool_calls = [AgentToolCall.from_openai_tool_call(call) for call in raw_tool_calls]

            if not tool_calls:
                if last_tool_result_had_error:
                    messages.append(
                        {
                                "role": "user",
                                "content": (
                                    "The previous tool result was an error. Do not finalize yet. "
                                    "Review the schema context and call execute_read_only_sql or save_sql_result with a corrected read-only query."
                                ),
                            }
                    )
                    last_tool_result_had_error = False
                    continue

                if successful_action_count == 0:
                    messages.append(
                        {
                            "role": "user",
                            "content": (
                                "You have not completed a successful data action yet. "
                                "Call execute_read_only_sql or save_sql_result before answering."
                            ),
                        }
                    )
                    continue

                return {
                    "final_answer": assistant_text.strip(),
                    "finished": True,
                    "executed_queries": executed_queries,
                    "row_count": last_row_count,
                    "saved_result_files": saved_result_files,
                    "tool_trace": tool_trace,
                }

            messages.append(message.model_dump(mode="json", exclude_none=True))

            for call in tool_calls:
                tool_trace.append(
                    {
                        "type": "tool_call",
                        "turn": turn,
                        "tool_call_id": call.tool_call_id,
                        "name": call.name,
                        "arguments": call.arguments,
                    }
                )

                sql = call.sql_text()

                tool_result = await self._mcp_client.call_tool(call.name, call.arguments)
                result_is_error = tool_result.is_error

                if sql and not result_is_error:
                    successful_action_count += 1
                    executed_queries.append(sql)

                    parsed = tool_result.parsed_json
                    metadata = parsed.get("metadata")
                    last_row_count = metadata.get("row_count")

                    if call.name == "save_sql_result":
                        saved_result_files.extend(metadata.get("saved_files", []))

                last_tool_result_had_error = result_is_error

                tool_trace.append(
                    {
                        "type": "tool_result",
                        "turn": turn,
                        "tool_call_id": call.tool_call_id,
                        "name": call.name,
                        "content": tool_result.raw,
                        "is_error": result_is_error,
                    }
                )
                messages.append(
                    {
                        "role": "tool",
                        "tool_call_id": call.tool_call_id,
                        "content": tool_result.raw or "",
                    }
                )
        return {
            "final_answer": f"The agent did not finish within {self._max_turns} turns.",
            "finished": False,
            "executed_queries": executed_queries,
            "row_count": last_row_count,
            "saved_result_files": saved_result_files,
            "tool_trace": tool_trace,
        }
