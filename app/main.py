import asyncio
import logging
from pathlib import Path
import sys

PROJECT_ROOT = Path(__file__).resolve().parents[1]
APP_DIR = Path(__file__).resolve().parent
sys.path = [
    str(PROJECT_ROOT),
    *[path for path in sys.path if path not in {str(PROJECT_ROOT), str(APP_DIR)}],
]

from app.agent.runner import QueryAgentRunner
from app.agent.run_record import RunStore
from app.config import get_settings
from app.hardcoded_queries import HARD_CODED_QUESTIONS
from app.mcp.client import DbToolsMcpClient


logger = logging.getLogger(__name__)
ACTIVE_MCP_CONNECTION = "postgresql://agent_reader:agent_reader@postgres:5432/agentic_ai_demo"


async def run_app() -> None:
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    settings = get_settings()

    mcp_client = DbToolsMcpClient(
        server_url=settings.mcp_server_url,
        conn=ACTIVE_MCP_CONNECTION,
    )
    try:
        await mcp_client.connect()
        if not mcp_client.tool_definitions:
            raise RuntimeError("The configured MCP server did not expose any tools.")

        agent_runner = QueryAgentRunner(
            llm_base_url=settings.llm_base_url,
            llm_api_key=settings.llm_api_key,
            model=settings.agent_model,
            max_turns=settings.agent_max_turns,
            mcp_client=mcp_client,
        )

        logger.info("Starting %s", settings.app_name)
        logger.info("Using model: %s", settings.agent_model)
        logger.info("-" * 80)

        if mcp_client.available_tools:
            logger.info("Available MCP tools: %s", ", ".join(sorted(mcp_client.available_tools)))
            logger.info("-" * 80)

        for index, question in enumerate(HARD_CODED_QUESTIONS, start=1):
            logger.info("[%s] Question: %s", index, question)
            run_record = RunStore.new(
                base_dir=settings.metadata_dir,
                question=question,
                model=settings.agent_model,
            )

            try:
                result = await agent_runner.run(question)
                run_record.status = "succeeded" if result["finished"] else "failed"
                run_record.final_answer = result["final_answer"]
                run_record.executed_queries = result["executed_queries"]
                run_record.saved_result_files = result["saved_result_files"]
                run_record.tool_trace = result["tool_trace"]
                run_record.row_count = result["row_count"]
                run_record.error_message = None if result["finished"] else result["final_answer"]

                logger.info("  Status: %s", run_record.status)
                logger.info("  Rows: %s", run_record.row_count)
                if run_record.saved_result_files:
                    logger.info("  Saved files: %s", ", ".join(run_record.saved_result_files))
                if run_record.final_answer:
                    logger.info("  Answer: %s", run_record.final_answer)
            except Exception as exc:
                run_record.status = "failed"
                run_record.error_message = str(exc)
                logger.info("  Status: %s", run_record.status)
                logger.error("  Error: %s", run_record.error_message)
            finally:
                metadata_path = run_record.save()
                logger.info("  Metadata: %s", metadata_path)
                logger.info("")
    finally:
        await mcp_client.close()


def main() -> None:
    asyncio.run(run_app())


if __name__ == "__main__":
    main()
