from __future__ import annotations

import json
import sqlite3
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


def utcnow() -> str:
    return datetime.now(timezone.utc).isoformat()


class Repository:
    def __init__(self, db_path: Path):
        self.db_path = db_path
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._conn = sqlite3.connect(self.db_path, check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._lock = threading.RLock()

    def init_db(self) -> None:
        with self._lock, self._conn:
            self._conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS datasets (
                    id TEXT PRIMARY KEY,
                    owner_id TEXT NOT NULL,
                    workspace_id TEXT NOT NULL,
                    filename TEXT NOT NULL,
                    original_path TEXT NOT NULL,
                    prepared_path TEXT,
                    lida_path TEXT,
                    status TEXT NOT NULL,
                    summary_status TEXT,
                    summary_json TEXT,
                    row_count INTEGER,
                    column_count INTEGER,
                    columns_json TEXT NOT NULL DEFAULT '[]',
                    sample_rows_json TEXT NOT NULL DEFAULT '[]',
                    available_sheets_json TEXT NOT NULL DEFAULT '[]',
                    selected_sheet TEXT,
                    error TEXT,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS jobs (
                    id TEXT PRIMARY KEY,
                    dataset_id TEXT,
                    owner_id TEXT NOT NULL,
                    workspace_id TEXT NOT NULL,
                    job_type TEXT NOT NULL,
                    status TEXT NOT NULL,
                    progress INTEGER NOT NULL DEFAULT 0,
                    result_json TEXT,
                    error TEXT,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    started_at TEXT,
                    completed_at TEXT
                );

                CREATE TABLE IF NOT EXISTS artifacts (
                    id TEXT PRIMARY KEY,
                    dataset_id TEXT NOT NULL,
                    job_id TEXT NOT NULL,
                    owner_id TEXT NOT NULL,
                    workspace_id TEXT NOT NULL,
                    path TEXT NOT NULL,
                    mime_type TEXT NOT NULL,
                    metadata_json TEXT NOT NULL DEFAULT '{}',
                    created_at TEXT NOT NULL
                );
                """
            )

    def healthcheck(self) -> dict[str, Any]:
        try:
            with self._lock, self._conn:
                self._conn.execute("CREATE TABLE IF NOT EXISTS db_healthcheck (id INTEGER PRIMARY KEY)")
                self._conn.execute("INSERT INTO db_healthcheck DEFAULT VALUES")
                self._conn.execute("DELETE FROM db_healthcheck")
                self._conn.commit()
            return {"ok": True, "path": str(self.db_path)}
        except Exception as exc:
            return {
                "ok": False,
                "path": str(self.db_path),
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
            "error": None,
            **row,
        }
        with self._lock, self._conn:
            self._conn.execute(
                """
                INSERT INTO datasets (
                    id, owner_id, workspace_id, filename, original_path, prepared_path,
                    lida_path, status, summary_status, summary_json, row_count,
                    column_count, columns_json, sample_rows_json, available_sheets_json,
                    selected_sheet, error, created_at, updated_at
                ) VALUES (
                    :id, :owner_id, :workspace_id, :filename, :original_path, :prepared_path,
                    :lida_path, :status, :summary_status, :summary_json, :row_count,
                    :column_count, :columns_json, :sample_rows_json, :available_sheets_json,
                    :selected_sheet, :error, :created_at, :updated_at
                )
                """,
                payload,
            )

    def get_dataset(self, dataset_id: str) -> dict[str, Any] | None:
        return self._fetch_one("SELECT * FROM datasets WHERE id = ?", (dataset_id,))

    def update_dataset(self, dataset_id: str, **fields: Any) -> None:
        self._update("datasets", dataset_id, fields)

    def create_job(self, row: dict[str, Any]) -> None:
        now = utcnow()
        payload = {
            "dataset_id": None,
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
        with self._lock, self._conn:
            self._conn.execute(
                """
                INSERT INTO jobs (
                    id, dataset_id, owner_id, workspace_id, job_type, status,
                    progress, result_json, error, created_at, updated_at,
                    started_at, completed_at
                ) VALUES (
                    :id, :dataset_id, :owner_id, :workspace_id, :job_type, :status,
                    :progress, :result_json, :error, :created_at, :updated_at,
                    :started_at, :completed_at
                )
                """,
                payload,
            )

    def get_job(self, job_id: str) -> dict[str, Any] | None:
        return self._fetch_one("SELECT * FROM jobs WHERE id = ?", (job_id,))

    def update_job(self, job_id: str, **fields: Any) -> None:
        self._update("jobs", job_id, fields)

    def create_artifact(self, row: dict[str, Any]) -> None:
        payload = {"metadata_json": "{}", "created_at": utcnow(), **row}
        with self._lock, self._conn:
            self._conn.execute(
                """
                INSERT INTO artifacts (
                    id, dataset_id, job_id, owner_id, workspace_id, path,
                    mime_type, metadata_json, created_at
                ) VALUES (
                    :id, :dataset_id, :job_id, :owner_id, :workspace_id, :path,
                    :mime_type, :metadata_json, :created_at
                )
                """,
                payload,
            )

    def get_artifact(self, artifact_id: str) -> dict[str, Any] | None:
        return self._fetch_one("SELECT * FROM artifacts WHERE id = ?", (artifact_id,))

    def _fetch_one(self, sql: str, params: tuple[Any, ...]) -> dict[str, Any] | None:
        with self._lock:
            row = self._conn.execute(sql, params).fetchone()
        return dict(row) if row else None

    def _update(self, table: str, row_id: str, fields: dict[str, Any]) -> None:
        if not fields:
            return
        fields["updated_at"] = utcnow()
        assignments = ", ".join(f"{key} = :{key}" for key in fields)
        payload = {**fields, "id": row_id}
        with self._lock, self._conn:
            self._conn.execute(f"UPDATE {table} SET {assignments} WHERE id = :id", payload)


def to_json(value: Any) -> str:
    return json.dumps(value, default=str)


def from_json(value: str | None, default: Any) -> Any:
    if not value:
        return default
    return json.loads(value)
