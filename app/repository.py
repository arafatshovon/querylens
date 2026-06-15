from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from sqlalchemy import (
    Column,
    DateTime,
    Index,
    Integer,
    MetaData,
    String,
    Table,
    Text,
    create_engine,
    delete,
    insert,
    select,
    update,
)
from sqlalchemy.engine import Engine


metadata = MetaData()


datasets = Table(
    "datasets",
    metadata,
    Column("id", String, primary_key=True),
    Column("owner_id", String, nullable=False),
    Column("workspace_id", String, nullable=False),
    Column("chat_session_id", String, nullable=True),
    Column("filename", String, nullable=False),
    Column("original_path", Text, nullable=False),
    Column("prepared_path", Text, nullable=True),
    Column("lida_path", Text, nullable=True),
    Column("status", String, nullable=False),
    Column("summary_status", String, nullable=True),
    Column("summary_json", Text, nullable=True),
    Column("row_count", Integer, nullable=True),
    Column("column_count", Integer, nullable=True),
    Column("columns_json", Text, nullable=False, default="[]"),
    Column("sample_rows_json", Text, nullable=False, default="[]"),
    Column("available_sheets_json", Text, nullable=False, default="[]"),
    Column("selected_sheet", String, nullable=True),
    Column("error", Text, nullable=True),
    Column("created_at", DateTime(timezone=True), nullable=False),
    Column("updated_at", DateTime(timezone=True), nullable=False),
)

chat_sessions = Table(
    "chat_sessions",
    metadata,
    Column("id", String, primary_key=True),
    Column("owner_id", String, nullable=False),
    Column("workspace_id", String, nullable=False),
    Column("dataset_id", String, nullable=False),
    Column("title", String, nullable=False),
    Column("status", String, nullable=False),
    Column("created_at", DateTime(timezone=True), nullable=False),
    Column("updated_at", DateTime(timezone=True), nullable=False),
    Column("last_message_at", DateTime(timezone=True), nullable=False),
    Index("ix_chat_sessions_owner_workspace_last_message", "owner_id", "workspace_id", "last_message_at"),
)

chat_messages = Table(
    "chat_messages",
    metadata,
    Column("id", String, primary_key=True),
    Column("chat_session_id", String, nullable=False),
    Column("owner_id", String, nullable=False),
    Column("workspace_id", String, nullable=False),
    Column("role", String, nullable=False),
    Column("content", Text, nullable=False),
    Column("job_id", String, nullable=True),
    Column("metadata_json", Text, nullable=False, default="{}"),
    Column("created_at", DateTime(timezone=True), nullable=False),
    Index("ix_chat_messages_session_created", "chat_session_id", "created_at"),
)

jobs = Table(
    "jobs",
    metadata,
    Column("id", String, primary_key=True),
    Column("dataset_id", String, nullable=True),
    Column("chat_session_id", String, nullable=True),
    Column("user_message_id", String, nullable=True),
    Column("assistant_message_id", String, nullable=True),
    Column("owner_id", String, nullable=False),
    Column("workspace_id", String, nullable=False),
    Column("job_type", String, nullable=False),
    Column("status", String, nullable=False),
    Column("progress", Integer, nullable=False, default=0),
    Column("result_json", Text, nullable=True),
    Column("error", Text, nullable=True),
    Column("created_at", DateTime(timezone=True), nullable=False),
    Column("updated_at", DateTime(timezone=True), nullable=False),
    Column("started_at", DateTime(timezone=True), nullable=True),
    Column("completed_at", DateTime(timezone=True), nullable=True),
    Index("ix_jobs_chat_session_created", "chat_session_id", "created_at"),
)

artifacts = Table(
    "artifacts",
    metadata,
    Column("id", String, primary_key=True),
    Column("dataset_id", String, nullable=False),
    Column("job_id", String, nullable=False),
    Column("chat_session_id", String, nullable=True),
    Column("message_id", String, nullable=True),
    Column("owner_id", String, nullable=False),
    Column("workspace_id", String, nullable=False),
    Column("artifact_type", String, nullable=False, default="chart"),
    Column("path", Text, nullable=False),
    Column("mime_type", String, nullable=False),
    Column("metadata_json", Text, nullable=False, default="{}"),
    Column("created_at", DateTime(timezone=True), nullable=False),
    Index("ix_artifacts_chat_message", "chat_session_id", "message_id"),
)


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


class Repository:
    def __init__(self, database_url: str | Path):
        self.database_url = self._normalize_url(database_url)
        self.engine = create_engine(self.database_url, future=True)

    def init_db(self) -> None:
        metadata.create_all(self.engine)

    def healthcheck(self) -> dict[str, Any]:
        try:
            with self.engine.begin() as conn:
                conn.execute(select(1))
            return {"ok": True, "database_url": self._safe_database_url()}
        except Exception as exc:
            return {
                "ok": False,
                "database_url": self._safe_database_url(),
                "error_type": exc.__class__.__name__,
                "error": str(exc),
            }

    def create_dataset(self, row: dict[str, Any]) -> None:
        now = utcnow()
        payload = {
            "columns_json": "[]",
            "sample_rows_json": "[]",
            "available_sheets_json": "[]",
            "created_at": now,
            "updated_at": now,
            "summary_status": None,
            "summary_json": None,
            "prepared_path": None,
            "lida_path": None,
            "row_count": None,
            "column_count": None,
            "selected_sheet": None,
            "chat_session_id": None,
            "error": None,
            **row,
        }
        self._insert(datasets, payload)

    def get_dataset(self, dataset_id: str) -> dict[str, Any] | None:
        return self._fetch_one(select(datasets).where(datasets.c.id == dataset_id))

    def update_dataset(self, dataset_id: str, **fields: Any) -> None:
        self._update(datasets, dataset_id, fields)

    def create_chat_session(self, row: dict[str, Any]) -> None:
        now = utcnow()
        payload = {
            "status": "active",
            "created_at": now,
            "updated_at": now,
            "last_message_at": now,
            **row,
        }
        self._insert(chat_sessions, payload)

    def list_chat_sessions(self, owner_id: str, workspace_id: str) -> list[dict[str, Any]]:
        stmt = (
            select(chat_sessions)
            .where(chat_sessions.c.owner_id == owner_id, chat_sessions.c.workspace_id == workspace_id)
            .order_by(chat_sessions.c.last_message_at.desc())
        )
        return self._fetch_all(stmt)

    def get_chat_session(self, chat_session_id: str) -> dict[str, Any] | None:
        return self._fetch_one(select(chat_sessions).where(chat_sessions.c.id == chat_session_id))

    def update_chat_session(self, chat_session_id: str, **fields: Any) -> None:
        self._update(chat_sessions, chat_session_id, fields)

    def touch_chat_session(self, chat_session_id: str) -> None:
        now = utcnow()
        self.update_chat_session(chat_session_id, last_message_at=now)

    def create_chat_message(self, row: dict[str, Any]) -> None:
        payload = {
            "metadata_json": "{}",
            "created_at": utcnow(),
            **row,
        }
        self._insert(chat_messages, payload)

    def get_chat_message(self, message_id: str) -> dict[str, Any] | None:
        return self._fetch_one(select(chat_messages).where(chat_messages.c.id == message_id))

    def update_chat_message(self, message_id: str, **fields: Any) -> None:
        if not fields:
            return
        with self.engine.begin() as conn:
            conn.execute(update(chat_messages).where(chat_messages.c.id == message_id).values(**fields))

    def list_chat_messages(self, chat_session_id: str) -> list[dict[str, Any]]:
        stmt = select(chat_messages).where(chat_messages.c.chat_session_id == chat_session_id).order_by(chat_messages.c.created_at)
        return self._fetch_all(stmt)

    def list_recent_completed_chat_turns(
        self,
        chat_session_id: str,
        before_message_id: str | None,
        limit: int = 3,
    ) -> list[dict[str, Any]]:
        messages = self.list_chat_messages(chat_session_id)
        messages_by_id = {message["id"]: message for message in messages}
        current_message = messages_by_id.get(before_message_id) if before_message_id else None
        stmt = (
            select(jobs)
            .where(
                jobs.c.chat_session_id == chat_session_id,
                jobs.c.user_message_id.is_not(None),
                jobs.c.assistant_message_id.is_not(None),
                jobs.c.status == "succeeded",
            )
            .order_by(jobs.c.created_at)
        )
        turns: list[dict[str, Any]] = []
        for job in self._fetch_all(stmt):
            user_message = messages_by_id.get(job["user_message_id"])
            assistant_message = messages_by_id.get(job["assistant_message_id"])
            if not user_message or not assistant_message:
                continue
            if current_message and user_message["created_at"] >= current_message["created_at"]:
                continue
            metadata = from_json(assistant_message.get("metadata_json"), {})
            turns.append(
                {
                    "user_message_id": user_message["id"],
                    "assistant_message_id": assistant_message["id"],
                    "question": user_message["content"],
                    "answer": assistant_message["content"],
                    "answer_type": metadata.get("answer", {}).get("answer_type"),
                    "dataframe_preview": metadata.get("answer", {}).get("dataframe_preview"),
                    "chart_goal": metadata.get("chart_result", {}).get("goal"),
                }
            )
        return turns[-max(limit, 0) :] if limit else []

    def create_job(self, row: dict[str, Any]) -> None:
        now = utcnow()
        payload = {
            "dataset_id": None,
            "chat_session_id": None,
            "user_message_id": None,
            "assistant_message_id": None,
            "status": "queued",
            "progress": 0,
            "result_json": None,
            "error": None,
            "created_at": now,
            "updated_at": now,
            "started_at": None,
            "completed_at": None,
            **row,
        }
        self._insert(jobs, payload)

    def get_job(self, job_id: str) -> dict[str, Any] | None:
        return self._fetch_one(select(jobs).where(jobs.c.id == job_id))

    def update_job(self, job_id: str, **fields: Any) -> None:
        self._update(jobs, job_id, fields)

    def create_artifact(self, row: dict[str, Any]) -> None:
        job = self.get_job(row["job_id"])
        payload = {
            "metadata_json": "{}",
            "created_at": utcnow(),
            "chat_session_id": job.get("chat_session_id") if job else None,
            "message_id": job.get("assistant_message_id") if job else None,
            "artifact_type": "chart",
            **row,
        }
        self._insert(artifacts, payload)

    def get_artifact(self, artifact_id: str) -> dict[str, Any] | None:
        return self._fetch_one(select(artifacts).where(artifacts.c.id == artifact_id))

    def list_artifacts_for_message(self, message_id: str) -> list[dict[str, Any]]:
        return self._fetch_all(select(artifacts).where(artifacts.c.message_id == message_id).order_by(artifacts.c.created_at))

    def update_artifacts_for_job(self, job_id: str, **fields: Any) -> None:
        with self.engine.begin() as conn:
            conn.execute(update(artifacts).where(artifacts.c.job_id == job_id).values(**fields))

    def _insert(self, table: Table, payload: dict[str, Any]) -> None:
        with self.engine.begin() as conn:
            conn.execute(insert(table).values(**payload))

    def _fetch_one(self, stmt: Any) -> dict[str, Any] | None:
        with self.engine.begin() as conn:
            row = conn.execute(stmt).mappings().first()
        return self._row_to_dict(row) if row else None

    def _fetch_all(self, stmt: Any) -> list[dict[str, Any]]:
        with self.engine.begin() as conn:
            rows = conn.execute(stmt).mappings().all()
        return [self._row_to_dict(row) for row in rows]

    def _update(self, table: Table, row_id: str, fields: dict[str, Any]) -> None:
        if not fields:
            return
        fields["updated_at"] = utcnow()
        with self.engine.begin() as conn:
            conn.execute(update(table).where(table.c.id == row_id).values(**fields))

    def _row_to_dict(self, row: Any) -> dict[str, Any]:
        result = dict(row)
        for key, value in list(result.items()):
            if isinstance(value, datetime):
                result[key] = value.isoformat()
        return result

    def _normalize_url(self, database_url: str | Path) -> str:
        value = str(database_url)
        if "://" in value:
            parsed = urlparse(value)
            if parsed.scheme == "sqlite" and parsed.path and parsed.path != "/:memory:":
                Path(parsed.path).parent.mkdir(parents=True, exist_ok=True)
            return value
        path = Path(value)
        path.parent.mkdir(parents=True, exist_ok=True)
        return f"sqlite:///{path}"

    def _safe_database_url(self) -> str:
        if "@" not in self.database_url:
            return self.database_url
        scheme, rest = self.database_url.split("://", 1)
        return f"{scheme}://***@{rest.split('@', 1)[1]}"


def to_json(value: Any) -> str:
    return json.dumps(value, default=str)


def from_json(value: str | None, default: Any) -> Any:
    if not value:
        return default
    return json.loads(value)
