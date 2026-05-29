from functools import lru_cache
from pathlib import Path

from pydantic import BaseModel, field_validator, model_validator

PROJECT_ROOT = Path(__file__).resolve().parents[1]


class Settings(BaseModel):
    app_name: str = "Natural Language SQL Agent"
    database_uri: str = "postgresql://agent_reader:agent_reader@localhost:5433/agentic_ai_demo"
    agent_model: str = "llama3.2"
    llm_base_url: str = "http://localhost:11434/v1"
    llm_api_key: str = "ollama"
    agent_max_turns: int = 12
    mcp_server_url: str = "http://localhost:8000/sse"
    mcp_default_query_limit: int = 500
    mcp_statement_timeout_ms: int = 30000
    metadata_dir: Path = Path("app/artifacts/metadata")

    @field_validator("mcp_server_url")
    @classmethod
    def require_mcp_server_url(cls, value: str) -> str:
        url = value.strip()
        if not url:
            raise ValueError("mcp_server_url is required.")
        return url

    @field_validator("metadata_dir")
    @classmethod
    def resolve_path(cls, value: Path) -> Path:
        if value.is_absolute():
            return value.resolve()
        return (PROJECT_ROOT / value).resolve()

    @model_validator(mode="after")
    def create_storage_dirs(self) -> "Settings":
        try:
            self.metadata_dir.mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            raise ValueError(f"could not create storage directories: {exc}") from exc
        return self


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()
