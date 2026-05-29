import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from uuid import uuid4

from pydantic import BaseModel, Field


class RunStore(BaseModel):
    base_dir: Path = Field(exclude=True)
    run_id: str
    question: str
    status: str
    model: str
    final_answer: str | None = None
    executed_queries: list[str] = Field(default_factory=list)
    saved_result_files: list[str] = Field(default_factory=list)
    row_count: int | None = None
    error_message: str | None = None
    tool_trace: list[dict[str, Any]] = Field(default_factory=list)
    created_at: str

    @classmethod
    def new(cls, base_dir: Path, question: str, model: str) -> "RunStore":
        return cls(
            base_dir=base_dir,
            run_id=uuid4().hex[:8],
            question=question,
            status="pending",
            model=model,
            created_at=datetime.now(timezone.utc).isoformat(),
        )

    def save(self) -> Path:
        self.base_dir.mkdir(parents=True, exist_ok=True)
        file_path = self.base_dir / f"{self.run_id}.json"
        file_path.write_text(
            json.dumps(self.model_dump(mode="json"), indent=2, default=str),
            encoding="utf-8",
        )
        return file_path
