import asyncio
import csv
import io
import json
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Annotated

import aiofiles
import asyncpg
from fastmcp import FastMCP
from pydantic import BaseModel, Field
from sqlglot import exp, parse
from sqlglot.errors import ParseError

# Docker volume mounts and configuration are set up to use these paths inside the container.
CONFIG_PATH = Path("/srv/db-tools-mcp/mcp_server/config.json")
RESULTS_DIR = Path("/srv/db-tools-mcp/artifacts")
mcp = FastMCP("db-tools")
MAX_CHUNK_SIZE = 1000


class ServerSettings(BaseModel):
    results_dir: Path = RESULTS_DIR
    default_query_limit: int = Field(default=500, gt=0)
    statement_timeout_ms: int = Field(default=30000, gt=0)



def _normalize_sql(sql: str) -> str:
    try:
        statements = parse(sql, read="postgres")
    except ParseError as exc:
        raise ValueError(f"Invalid SQL: {exc}") from exc

    if len(statements) != 1:
        raise ValueError("Only a single SQL statement is allowed.")

    expression = statements[0]
    if not isinstance(expression, exp.Query):
        raise ValueError("This tool only supports row-returning SELECT or WITH queries.")

    forbidden_names = ["Insert", "Update", "Delete", "Merge", "Create", "Drop", "Alter", "Copy", "Command"]
    for name in forbidden_names:
        node_type = getattr(exp, name, None)
        if node_type is not None and expression.find(node_type) is not None:
            raise ValueError("This tool only supports read-only queries.")

    return expression.sql(dialect="postgres")


def _base_output_name(file_prefix: str | None) -> str:
    if file_prefix:
        return Path(file_prefix).name
    timestamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S")
    return f"query_result_{timestamp}"


class DatabaseRuntime:
    def __init__(self, config_path: Path):
        self._config_path = config_path
        self._pool: asyncpg.Pool | None = None
        self._pool_conn: str | None = None
        self._pool_lock = asyncio.Lock()

    def load_settings(self) -> ServerSettings:
        settings = ServerSettings.model_validate_json(self._config_path.read_text(encoding="utf-8"))
        return settings

    async def get_pool(self, conn: str) -> asyncpg.Pool:
        async with self._pool_lock:
            if self._pool is not None and self._pool_conn == conn:
                return self._pool

            self._pool = await asyncpg.create_pool(conn, min_size=1, max_size=10)
            self._pool_conn = conn
            return self._pool

    @asynccontextmanager
    async def connection(self, conn: str):
        settings = self.load_settings()
        pool = await self.get_pool(conn)
        connection = await pool.acquire()
        try:
            await connection.execute(f"SET statement_timeout = '{settings.statement_timeout_ms}ms'")
            yield settings, connection
        finally:
            await pool.release(connection)

    async def fetch_query_rows(self, conn: str, sql: str, limit: int | None) -> dict:
        async with self.connection(conn) as (settings, connection):
            effective_limit = settings.default_query_limit if limit is None else limit
            normalized_sql = _normalize_sql(sql)

            async with connection.transaction(readonly=True):
                query_sql = f"SELECT * FROM ({normalized_sql}) AS _mcp_query LIMIT {effective_limit + 1}"
                statement = await connection.prepare(query_sql)
                rows = [dict(row) for row in await statement.fetch()]
                columns = [attribute.name for attribute in statement.get_attributes()]

                truncated = len(rows) > effective_limit
                if truncated:
                    rows = rows[:effective_limit]

                return {
                    "metadata": {
                        "row_count": len(rows),
                        "truncated": truncated,
                        "columns": columns,
                    },
                    "rows": [[row.get(column) for column in columns] for row in rows],
                }

    async def write_chunk_file(
        self,
        results_dir: Path,
        output_path_prefix: str,
        file_index: int,
        columns: list[str],
        rows: list[list[object]],
    ) -> Path:
        file_path = results_dir / f"{output_path_prefix}.part{file_index}.csv"
        buffer = io.StringIO()
        writer = csv.writer(buffer)
        writer.writerow(columns)
        writer.writerows(rows)

        async with aiofiles.open(file_path, mode="w", encoding="utf-8", newline="") as file_handle:
            await file_handle.write(buffer.getvalue())
            await file_handle.flush()

        return file_path

    async def write_csv_chunks(self, conn: str, sql: str, chunk_size: int, output_path_prefix: str) -> dict:
        async with self.connection(conn) as (settings, connection):
            normalized_sql = _normalize_sql(sql)
            results_dir = settings.results_dir
            results_dir.mkdir(parents=True, exist_ok=True)

            async with connection.transaction(readonly=True):
                statement = await connection.prepare(normalized_sql)
                columns = [attribute.name for attribute in statement.get_attributes()]
                cursor = statement.cursor()

                row_count = 0
                file_index = 0
                file_paths: list[str] = []
                current_chunk_rows: list[list[object]] = []

                while True:
                    batch = await cursor.fetch(100)
                    if not batch:
                        break

                    for row in batch:
                        row_dict = dict(row)
                        current_chunk_rows.append([row_dict.get(column) for column in columns])
                        row_count += 1

                        if len(current_chunk_rows) >= chunk_size:
                            file_path = await self.write_chunk_file(
                                results_dir=results_dir,
                                output_path_prefix=output_path_prefix,
                                file_index=file_index,
                                columns=columns,
                                rows=current_chunk_rows,
                            )
                            file_paths.append(str(file_path))
                            file_index += 1
                            current_chunk_rows = []

                if current_chunk_rows or row_count == 0:
                    file_path = await self.write_chunk_file(
                        results_dir=results_dir,
                        output_path_prefix=output_path_prefix,
                        file_index=file_index,
                        columns=columns,
                        rows=current_chunk_rows,
                    )
                    file_paths.append(str(file_path))

                return {
                    "metadata": {
                        "row_count": row_count,
                        "columns": columns,
                        "chunk_size": chunk_size,
                        "files": file_paths,
                    }  
                }


runtime = DatabaseRuntime(CONFIG_PATH)


@mcp.tool()
async def list_schemas(
    conn: Annotated[str, Field(min_length=1, description="Connection identifier")],
) -> str:
    """List user-defined PostgreSQL schemas."""
    sql = """
        SELECT schema_name
        FROM information_schema.schemata
        WHERE schema_name NOT IN ('information_schema', 'pg_catalog')
          AND schema_name NOT LIKE 'pg_toast%'
        ORDER BY schema_name
    """
    async with runtime.connection(conn) as (_, connection):
        async with connection.transaction(readonly=True):
            rows = await connection.fetch(sql)
    return json.dumps(
        {
            "metadata": {"schema_count": len(rows)},
            "schemas": [row["schema_name"] for row in rows],
        },
        default=str,
    )


@mcp.tool()
async def list_tables(
    conn: Annotated[str, Field(min_length=1, description="Connection identifier")],
    schema: Annotated[str, Field(min_length=1, description="Schema name")] = "public",
) -> str:
    """List all base tables in a PostgreSQL schema."""
    async with runtime.connection(conn) as (_, connection):
        async with connection.transaction(readonly=True):
            rows = await connection.fetch(
                """
                SELECT table_name
                FROM information_schema.tables
                WHERE table_schema = $1
                  AND table_type = 'BASE TABLE'
                ORDER BY table_name
                """,
                schema,
            )
    return json.dumps(
        {
            "metadata": {"schema": schema, "table_count": len(rows)},
            "tables": [row["table_name"] for row in rows],
        },
        default=str,
    )


@mcp.tool()
async def inspect_schema(
    conn: Annotated[str, Field(min_length=1, description="Connection identifier")],
    schema: Annotated[str, Field(min_length=1, description="Schema name")] = "public",
) -> str:
    """Inspect a schema and return its base tables with approximate row counts."""
    async with runtime.connection(conn) as (_, connection):
        async with connection.transaction(readonly=True):
            rows = await connection.fetch(
                """
                SELECT
                    t.table_name,
                    COALESCE(c.reltuples::bigint, 0) AS estimated_row_count
                FROM information_schema.tables t
                LEFT JOIN pg_class c ON c.relname = t.table_name
                LEFT JOIN pg_namespace n ON n.oid = c.relnamespace
                    AND n.nspname = t.table_schema
                WHERE t.table_schema = $1
                  AND t.table_type = 'BASE TABLE'
                ORDER BY t.table_name
                """,
                schema,
            )
    return json.dumps(
        {
            "metadata": {"schema": schema, "table_count": len(rows)},
            "tables": [dict(row) for row in rows],
        },
        default=str,
    )


@mcp.tool()
async def inspect_table(
    conn: Annotated[str, Field(min_length=1, description="Connection identifier")],
    table: Annotated[str, Field(min_length=1, description="Table name")],
    schema: Annotated[str, Field(min_length=1, description="Schema name")] = "public",
) -> str:
    """Inspect a PostgreSQL table and return columns, primary keys, and foreign keys."""
    async with runtime.connection(conn) as (_, connection):
        async with connection.transaction(readonly=True):
            columns = [
                dict(row)
                for row in await connection.fetch(
                    """
                    SELECT
                        column_name,
                        data_type,
                        is_nullable,
                        column_default
                    FROM information_schema.columns
                    WHERE table_schema = $1
                      AND table_name = $2
                    ORDER BY ordinal_position
                    """,
                    schema,
                    table,
                )
            ]
            primary_key_rows = await connection.fetch(
                """
                SELECT kcu.column_name
                FROM information_schema.table_constraints tc
                JOIN information_schema.key_column_usage kcu
                  ON tc.constraint_name = kcu.constraint_name
                 AND tc.table_schema = kcu.table_schema
                WHERE tc.table_schema = $1
                  AND tc.table_name = $2
                  AND tc.constraint_type = 'PRIMARY KEY'
                ORDER BY kcu.ordinal_position
                """,
                schema,
                table,
            )
            foreign_keys = await connection.fetch(
                    """
                    SELECT
                        kcu.column_name,
                        ccu.table_schema AS foreign_table_schema,
                        ccu.table_name AS foreign_table_name,
                        ccu.column_name AS foreign_column_name
                    FROM information_schema.table_constraints tc
                    JOIN information_schema.key_column_usage kcu
                      ON tc.constraint_name = kcu.constraint_name
                     AND tc.table_schema = kcu.table_schema
                    JOIN information_schema.constraint_column_usage ccu
                      ON ccu.constraint_name = tc.constraint_name
                     AND ccu.table_schema = tc.table_schema
                    WHERE tc.table_schema = $1
                      AND tc.table_name = $2
                      AND tc.constraint_type = 'FOREIGN KEY'
                    ORDER BY kcu.column_name
                    """,
                    schema,
                    table,
                )

    return json.dumps(
        {
            "metadata": {"schema": schema, "table": table, "column_count": len(columns)},
            "columns": columns,
            "primary_keys": [row["column_name"] for row in primary_key_rows],
            "foreign_keys": [dict(row) for row in foreign_keys],
        },
        default=str,
    )


@mcp.tool()
async def execute_read_only_sql(
    conn: Annotated[str, Field(min_length=1, description="Connection identifier")],
    sql: Annotated[str, Field(min_length=1, description="Read-only SQL query")],
    limit: Annotated[int | None, Field(gt=0, default=None, description="Maximum rows to return")] = None,
) -> str:
    """Run a read-only SQL query and return metadata plus row values."""
    return json.dumps(await runtime.fetch_query_rows(conn, sql, limit=limit), default=str)


@mcp.tool()
async def save_sql_result(
    conn: Annotated[str, Field(min_length=1, description="Connection identifier")],
    sql: Annotated[str, Field(min_length=1, description="Read-only SQL query")],
    chunk_size: Annotated[int, Field(gt=0, le=MAX_CHUNK_SIZE, description="Rows per CSV chunk")] = 100,
    file_prefix: Annotated[str | None, Field(default=None, description="Optional file name prefix")] = None,
) -> str:
    """Run a read-only SQL query and save the full result to chunked CSV files."""
    output_name = _base_output_name(Path(file_prefix).name if file_prefix else None)
    payload = await runtime.write_csv_chunks(conn, sql, chunk_size=chunk_size, output_path_prefix=output_name)
    payload["metadata"]["output_name"] = output_name
    return json.dumps(payload, default=str)


if __name__ == "__main__":
    mcp.run(transport="sse", host="0.0.0.0", port=8000)
