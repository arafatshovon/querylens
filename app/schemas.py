from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, Field


JobStatus = Literal["queued", "running", "succeeded", "failed", "cancelled"]
DatasetStatus = Literal["uploaded", "profiling", "ready", "failed"]


class DatasetResponse(BaseModel):
    dataset_id: str
    filename: str
    status: DatasetStatus
    summary_status: JobStatus | None = None
    row_count: int | None = None
    column_count: int | None = None
    columns: list[str] = Field(default_factory=list)
    sample_rows: list[dict[str, Any]] = Field(default_factory=list)
    available_sheets: list[str] = Field(default_factory=list)
    selected_sheet: str | None = None
    error: str | None = None
    created_at: datetime
    updated_at: datetime
    profile_job_id: str | None = None
    source_type: str = "file"
    source_table: str | None = None


class DatabaseTableResponse(BaseModel):
    table_key: str
    title: str
    table_name: str
    status: str
    row_count: int | None = None
    column_count: int | None = None
    last_refreshed: datetime | None = None
    sample_rows: list[dict[str, Any]] = Field(default_factory=list)
    columns: list[str] = Field(default_factory=list)
    error: str | None = None


class UploadResponse(BaseModel):
    dataset_id: str
    profile_job_id: str
    status: DatasetStatus


class JobResponse(BaseModel):
    job_id: str
    dataset_id: str | None = None
    job_type: str
    status: JobStatus
    progress: int
    result: dict[str, Any] | None = None
    error: str | None = None
    created_at: datetime
    updated_at: datetime
    started_at: datetime | None = None
    completed_at: datetime | None = None


class VisualizationRequest(BaseModel):
    prompt: str = Field(..., min_length=3)
    library: str | None = None


class ChatSessionCreate(BaseModel):
    dataset_id: str
    title: str | None = None


class ChatSessionSummary(BaseModel):
    chat_session_id: str
    dataset_id: str
    title: str
    status: str
    created_at: datetime
    updated_at: datetime
    last_message_at: datetime


class ChatMessageResponse(BaseModel):
    message_id: str
    chat_session_id: str
    role: str
    content: str
    job_id: str | None = None
    metadata: dict[str, Any] = Field(default_factory=dict)
    artifacts: list[dict[str, Any]] = Field(default_factory=list)
    created_at: datetime


class ChatSessionDetail(ChatSessionSummary):
    dataset: DatasetResponse
    messages: list[ChatMessageResponse] = Field(default_factory=list)


class ChatMessageCreate(BaseModel):
    prompt: str = Field(..., min_length=3)
    library: str | None = None


class SmartGoalOutput(BaseModel):
    question: str = Field(..., min_length=1)
    visualization: str = Field(..., min_length=1)
    rationale: str = Field(..., min_length=1)


class ContextResolutionOutput(BaseModel):
    is_follow_up: bool
    standalone_prompt: str = Field(..., min_length=1)
    reason: str = Field(..., min_length=1)
