from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Annotated
from uuid import uuid4

from fastapi import FastAPI, File, Form, Header, HTTPException, Query, UploadFile
from fastapi.responses import FileResponse

from .config import Settings, get_settings
from .context_resolver import ContextResolver
from .jobs import JobRunner
from .lida_adapter import LidaAdapter
from .pandasai_adapter import PandasAIAdapter
from .repository import Repository, from_json
from .schemas import (
    ChatMessageCreate,
    ChatMessageResponse,
    ChatSessionCreate,
    ChatSessionDetail,
    ChatSessionSummary,
    DatasetResponse,
    DatabaseTableResponse,
    JobResponse,
    UploadResponse,
    VisualizationRequest,
)
from .storage import LocalStorage
from dotenv import load_dotenv

load_dotenv()

logger = logging.getLogger(__name__)


def create_app(
    settings: Settings | None = None,
    lida_adapter: LidaAdapter | None = None,
    pandasai_adapter: PandasAIAdapter | None = None,
    context_resolver: ContextResolver | None = None,
) -> FastAPI:
    settings = settings or get_settings()
    repo = Repository(settings.database_url or settings.sqlite_path)
    repo.init_db()
    storage = LocalStorage(settings)
    lida = lida_adapter or LidaAdapter(settings, storage, repo)
    pandasai = pandasai_adapter or PandasAIAdapter(settings, storage, repo)
    resolver = context_resolver or ContextResolver(settings)
    runner = JobRunner(settings, repo, lida, pandasai, resolver)

    app = FastAPI(title=settings.app_name)
    app.state.settings = settings
    app.state.repo = repo
    app.state.storage = storage
    app.state.runner = runner
    app.state.pandasai = pandasai
    app.state.context_resolver = resolver

    @app.on_event("startup")
    def enqueue_database_initialization() -> None:
        if not settings.analytics_sqlserver_url:
            logger.info("Skipping automatic SQL Server initialization; target connection is not configured.")
            return
        owner_id = "local-user"
        workspace_id = "local-workspace"
        if repo.has_active_job("database_initialize", owner_id, workspace_id):
            return
        job_id = runner.enqueue(
            "database_initialize",
            owner_id,
            workspace_id,
            None,
        )
        logger.info("Queued automatic database table initialization. job_id=%s", job_id)

    @app.get("/health")
    def health() -> dict:
        db = repo.healthcheck()
        return {
            "status": "ok" if db["ok"] else "degraded",
            "database": db,
        }

    @app.get("/debug/lida-preflight")
    def lida_preflight() -> dict:
        try:
            return {"status": "ok", **lida.preflight()}
        except Exception as exc:
            return {
                "status": "failed",
                "error_type": exc.__class__.__name__,
                "error": str(exc),
                "openai_api_key_loaded": bool(settings.openai_api_key),
                "openai_model": settings.openai_model,
            }

    @app.get("/debug/pandasai-preflight")
    def pandasai_preflight(live: bool = Query(default=False)) -> dict:
        return pandasai.preflight(live=live)

    @app.get("/database/tables", response_model=list[DatabaseTableResponse])
    def list_database_tables() -> list[DatabaseTableResponse]:
        return [DatabaseTableResponse(**row) for row in runner.database_ingestion.list_tables()]

    @app.post("/database/refresh", response_model=JobResponse, status_code=202)
    def refresh_database(
        owner_id: Annotated[str, Header()] = "local-user",
        workspace_id: Annotated[str, Header()] = "local-workspace",
    ) -> JobResponse:
        job_id = runner.enqueue("database_refresh", owner_id, workspace_id, None)
        return job_response(require_job(job_id, owner_id, workspace_id))

    @app.post("/database/tables/{table_key}/select", response_model=ChatSessionDetail, status_code=201)
    def select_database_table(
        table_key: str,
        owner_id: Annotated[str, Header()] = "local-user",
        workspace_id: Annotated[str, Header()] = "local-workspace",
    ) -> ChatSessionDetail:
        try:
            dataset = runner.database_ingestion.prepare_selected_dataset(table_key)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        except Exception as exc:
            raise HTTPException(status_code=503, detail=f"Could not select database table: {exc}") from exc
        if dataset["owner_id"] != owner_id or dataset["workspace_id"] != workspace_id:
            raise HTTPException(status_code=404, detail="Database table not found.")
        chat_session_id = uuid4().hex
        repo.create_chat_session(
            {
                "id": chat_session_id,
                "owner_id": owner_id,
                "workspace_id": workspace_id,
                "dataset_id": dataset["id"],
                "title": dataset["filename"],
            }
        )
        session = require_chat_session(chat_session_id, owner_id, workspace_id)
        return ChatSessionDetail(
            **chat_session_response(session).model_dump(),
            dataset=dataset_response(dataset),
            messages=[],
        )

    @app.post("/datasets/upload", response_model=UploadResponse, status_code=202)
    async def upload_dataset(
        file: UploadFile = File(...),
        sheet_name: Annotated[str | None, Form()] = None,
        owner_id: Annotated[str, Header()] = "local-user",
        workspace_id: Annotated[str, Header()] = "local-workspace",
    ) -> UploadResponse:
        dataset_id = uuid4().hex
        path = await storage.save_upload(file, dataset_id)
        repo.create_dataset(
            {
                "id": dataset_id,
                "owner_id": owner_id,
                "workspace_id": workspace_id,
                "filename": Path(file.filename or path.name).name,
                "original_path": str(path),
                "status": "uploaded",
                "selected_sheet": sheet_name,
            }
        )
        profile_job_id = runner.enqueue(
            "profile_dataset",
            owner_id,
            workspace_id,
            dataset_id,
        )
        return UploadResponse(dataset_id=dataset_id, profile_job_id=profile_job_id, status="uploaded")

    @app.get("/datasets/{dataset_id}", response_model=DatasetResponse)
    def get_dataset(
        dataset_id: str,
        owner_id: Annotated[str, Header()] = "local-user",
        workspace_id: Annotated[str, Header()] = "local-workspace",
    ) -> DatasetResponse:
        dataset = require_dataset(dataset_id, owner_id, workspace_id)
        return dataset_response(dataset)

    @app.post("/chat-sessions", response_model=ChatSessionSummary, status_code=201)
    def create_chat_session(
        request: ChatSessionCreate,
        owner_id: Annotated[str, Header()] = "local-user",
        workspace_id: Annotated[str, Header()] = "local-workspace",
    ) -> ChatSessionSummary:
        dataset = require_dataset(request.dataset_id, owner_id, workspace_id)
        chat_session_id = uuid4().hex
        title = request.title or dataset["filename"]
        repo.create_chat_session(
            {
                "id": chat_session_id,
                "owner_id": owner_id,
                "workspace_id": workspace_id,
                "dataset_id": dataset["id"],
                "title": title,
            }
        )
        return chat_session_response(require_chat_session(chat_session_id, owner_id, workspace_id))

    @app.get("/chat-sessions", response_model=list[ChatSessionSummary])
    def list_chat_sessions(
        owner_id: Annotated[str, Header()] = "local-user",
        workspace_id: Annotated[str, Header()] = "local-workspace",
    ) -> list[ChatSessionSummary]:
        return [chat_session_response(row) for row in repo.list_chat_sessions(owner_id, workspace_id)]

    @app.get("/chat-sessions/{chat_session_id}", response_model=ChatSessionDetail)
    def get_chat_session(
        chat_session_id: str,
        owner_id: Annotated[str, Header()] = "local-user",
        workspace_id: Annotated[str, Header()] = "local-workspace",
    ) -> ChatSessionDetail:
        session = require_chat_session(chat_session_id, owner_id, workspace_id)
        dataset = require_dataset(session["dataset_id"], owner_id, workspace_id)
        messages = [chat_message_response(message, repo) for message in repo.list_chat_messages(chat_session_id)]
        return ChatSessionDetail(
            **chat_session_response(session).model_dump(),
            dataset=dataset_response(dataset),
            messages=messages,
        )

    @app.post("/chat-sessions/{chat_session_id}/messages", response_model=JobResponse, status_code=202)
    def create_chat_message(
        chat_session_id: str,
        request: ChatMessageCreate,
        owner_id: Annotated[str, Header()] = "local-user",
        workspace_id: Annotated[str, Header()] = "local-workspace",
    ) -> JobResponse:
        session = require_chat_session(chat_session_id, owner_id, workspace_id)
        job = repo.create_chat_job(
            session,
            request.prompt,
            request.library,
            message_id=uuid4().hex,
            job_id=uuid4().hex,
        )
        return job_response(job)

    @app.post("/datasets/{dataset_id}/visualizations", response_model=JobResponse, status_code=202)
    def create_visualization(
        dataset_id: str,
        request: VisualizationRequest,
        owner_id: Annotated[str, Header()] = "local-user",
        workspace_id: Annotated[str, Header()] = "local-workspace",
    ) -> JobResponse:
        dataset = require_dataset(dataset_id, owner_id, workspace_id)
        job_id = runner.enqueue(
            "lida_visualization",
            owner_id,
            workspace_id,
            dataset["id"],
            request={"prompt": request.prompt, "library": request.library},
        )
        return job_response(require_job(job_id, owner_id, workspace_id))

    @app.get("/jobs/{job_id}", response_model=JobResponse)
    def get_job(
        job_id: str,
        owner_id: Annotated[str, Header()] = "local-user",
        workspace_id: Annotated[str, Header()] = "local-workspace",
    ) -> JobResponse:
        return job_response(require_job(job_id, owner_id, workspace_id))

    @app.get("/artifacts/{artifact_id}")
    def get_artifact(
        artifact_id: str,
        owner_id: Annotated[str, Header()] = "local-user",
        workspace_id: Annotated[str, Header()] = "local-workspace",
    ) -> FileResponse:
        artifact = repo.get_artifact(artifact_id)
        if not artifact or artifact["owner_id"] != owner_id or artifact["workspace_id"] != workspace_id:
            raise HTTPException(status_code=404, detail="Artifact not found.")
        path = Path(artifact["path"])
        if not path.exists():
            raise HTTPException(status_code=404, detail="Artifact file is missing.")
        return FileResponse(path, media_type=artifact["mime_type"])

    def require_dataset(dataset_id: str, owner_id: str, workspace_id: str) -> dict:
        dataset = repo.get_dataset(dataset_id)
        if not dataset or dataset["owner_id"] != owner_id or dataset["workspace_id"] != workspace_id:
            raise HTTPException(status_code=404, detail="Dataset not found.")
        return dataset

    def require_chat_session(chat_session_id: str, owner_id: str, workspace_id: str) -> dict:
        session = repo.get_chat_session(chat_session_id)
        if not session or session["owner_id"] != owner_id or session["workspace_id"] != workspace_id:
            raise HTTPException(status_code=404, detail="Chat session not found.")
        return session

    def require_job(job_id: str, owner_id: str, workspace_id: str) -> dict:
        job = repo.get_job(job_id)
        if not job or job["owner_id"] != owner_id or job["workspace_id"] != workspace_id:
            raise HTTPException(status_code=404, detail="Job not found.")
        return job

    return app


def dataset_response(dataset: dict) -> DatasetResponse:
    stored_columns = from_json(dataset["columns_json"], [])
    columns = [
        str(column.get("name", "")) if isinstance(column, dict) else str(column)
        for column in stored_columns
    ]
    return DatasetResponse(
        dataset_id=dataset["id"],
        filename=dataset["filename"],
        status=dataset["status"],
        summary_status=dataset["summary_status"],
        row_count=dataset["row_count"],
        column_count=dataset["column_count"],
        columns=columns,
        sample_rows=from_json(dataset["sample_rows_json"], []),
        available_sheets=from_json(dataset["available_sheets_json"], []),
        selected_sheet=dataset["selected_sheet"],
        source_type=dataset.get("source_type", "file"),
        source_table=dataset.get("source_table"),
        error=dataset["error"],
        created_at=dataset["created_at"],
        updated_at=dataset["updated_at"],
    )


def chat_session_response(session: dict) -> ChatSessionSummary:
    return ChatSessionSummary(
        chat_session_id=session["id"],
        dataset_id=session["dataset_id"],
        title=session["title"],
        status=session["status"],
        created_at=session["created_at"],
        updated_at=session["updated_at"],
        last_message_at=session["last_message_at"],
    )


def chat_message_response(message: dict, repo: Repository) -> ChatMessageResponse:
    artifacts = repo_artifacts_for_message(message, repo)
    return ChatMessageResponse(
        message_id=message["id"],
        chat_session_id=message["chat_session_id"],
        role=message["role"],
        content=message["content"],
        job_id=message["job_id"],
        metadata=from_json(message["metadata_json"], {}),
        artifacts=artifacts,
        created_at=message["created_at"],
    )


def repo_artifacts_for_message(message: dict, repo: Repository) -> list[dict]:
    return [
        {
            "artifact_id": artifact["id"],
            "image_url": f"/artifacts/{artifact['id']}",
            "artifact_type": artifact["artifact_type"],
            "mime_type": artifact["mime_type"],
            "metadata": from_json(artifact["metadata_json"], {}),
            "created_at": artifact["created_at"],
        }
        for artifact in repo.list_artifacts_for_message(message["id"])
    ]


def job_response(job: dict) -> JobResponse:
    result = json.loads(job["result_json"]) if job.get("result_json") else None
    return JobResponse(
        job_id=job["id"],
        dataset_id=job["dataset_id"],
        job_type=job["job_type"],
        status=job["status"],
        progress=job["progress"],
        result=result,
        error=job["error"],
        created_at=job["created_at"],
        updated_at=job["updated_at"],
        started_at=job["started_at"],
        completed_at=job["completed_at"],
    )


app = create_app()
