from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, Field


JobStatus = Literal["queued", "running", "succeeded", "failed", "cancelled"]
DatasetStatus = Literal["uploaded", "profiling", "ready", "failed"]


class ColumnProfile(BaseModel):
    name: str
    dtype: str
    null_count: int
    non_null_count: int
    cardinality: int
    min: Any | None = None
    max: Any | None = None


class DatasetResponse(BaseModel):
    dataset_id: str
    filename: str
    status: DatasetStatus
    summary_status: JobStatus | None = None
    row_count: int | None = None
    column_count: int | None = None
    columns: list[ColumnProfile] = Field(default_factory=list)
    sample_rows: list[dict[str, Any]] = Field(default_factory=list)
    available_sheets: list[str] = Field(default_factory=list)
    selected_sheet: str | None = None
    error: str | None = None
    created_at: datetime
    updated_at: datetime
    profile_job_id: str | None = None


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


class SmartGoalOutput(BaseModel):
    question: str = Field(..., min_length=1)
    visualization: str = Field(..., min_length=1)
    rationale: str = Field(..., min_length=1)

