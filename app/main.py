from __future__ import annotations

import json
from pathlib import Path
from typing import Annotated
from uuid import uuid4

from fastapi import BackgroundTasks, FastAPI, File, Form, Header, HTTPException, UploadFile
from fastapi.responses import FileResponse

from .config import Settings, get_settings
from .jobs import JobRunner
from .lida_adapter import LidaAdapter
from .repository import Repository, from_json
from .schemas import DatasetResponse, JobResponse, UploadResponse, VisualizationRequest
from .storage import LocalStorage
from dotenv import load_dotenv

load_dotenv()


def create_app(settings: Settings | None = None, lida_adapter: LidaAdapter | None = None) -> FastAPI:
    settings = settings or get_settings()
    repo = Repository(settings.sqlite_path)
    repo.init_db()
    storage = LocalStorage(settings)
    lida = lida_adapter or LidaAdapter(settings, storage, repo)
    runner = JobRunner(settings, repo, lida)

    app = FastAPI(title=settings.app_name)
    app.state.settings = settings
    app.state.repo = repo
    app.state.storage = storage
    app.state.runner = runner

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

    @app.post("/datasets/upload", response_model=UploadResponse, status_code=202)
    async def upload_dataset(
        background_tasks: BackgroundTasks,
        file: UploadFile = File(...),
        sheet_name: Annotated[str | None, Form()] = None,
        owner_id: Annotated[str, Header(alias="X-User-Id")] = "local-user",
        workspace_id: Annotated[str, Header(alias="X-Workspace-Id")] = "local-workspace",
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
            background_tasks,
            "profile_dataset",
            owner_id,
            workspace_id,
            dataset_id,
            runner.profile_dataset,
        )
        return UploadResponse(dataset_id=dataset_id, profile_job_id=profile_job_id, status="uploaded")

    @app.get("/datasets/{dataset_id}", response_model=DatasetResponse)
    def get_dataset(
        dataset_id: str,
        owner_id: Annotated[str, Header(alias="X-User-Id")] = "local-user",
        workspace_id: Annotated[str, Header(alias="X-Workspace-Id")] = "local-workspace",
    ) -> DatasetResponse:
        dataset = require_dataset(dataset_id, owner_id, workspace_id)
        return dataset_response(dataset)

    @app.post("/datasets/{dataset_id}/visualizations", response_model=JobResponse, status_code=202)
    def create_visualization(
        dataset_id: str,
        request: VisualizationRequest,
        background_tasks: BackgroundTasks,
        owner_id: Annotated[str, Header(alias="X-User-Id")] = "local-user",
        workspace_id: Annotated[str, Header(alias="X-Workspace-Id")] = "local-workspace",
    ) -> JobResponse:
        dataset = require_dataset(dataset_id, owner_id, workspace_id)
        job_id = runner.enqueue(
            background_tasks,
            "lida_visualization",
            owner_id,
            workspace_id,
            dataset["id"],
            lambda created_job_id: runner.visualize_with_pipeline(created_job_id, request.prompt, request.library),
        )
        return job_response(require_job(job_id, owner_id, workspace_id))

    @app.get("/jobs/{job_id}", response_model=JobResponse)
    def get_job(
        job_id: str,
        owner_id: Annotated[str, Header(alias="X-User-Id")] = "local-user",
        workspace_id: Annotated[str, Header(alias="X-Workspace-Id")] = "local-workspace",
    ) -> JobResponse:
        return job_response(require_job(job_id, owner_id, workspace_id))

    @app.get("/artifacts/{artifact_id}")
    def get_artifact(
        artifact_id: str,
        owner_id: Annotated[str, Header(alias="X-User-Id")] = "local-user",
        workspace_id: Annotated[str, Header(alias="X-Workspace-Id")] = "local-workspace",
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

    def require_job(job_id: str, owner_id: str, workspace_id: str) -> dict:
        job = repo.get_job(job_id)
        if not job or job["owner_id"] != owner_id or job["workspace_id"] != workspace_id:
            raise HTTPException(status_code=404, detail="Job not found.")
        return job

    return app


def dataset_response(dataset: dict) -> DatasetResponse:
    return DatasetResponse(
        dataset_id=dataset["id"],
        filename=dataset["filename"],
        status=dataset["status"],
        summary_status=dataset["summary_status"],
        row_count=dataset["row_count"],
        column_count=dataset["column_count"],
        columns=from_json(dataset["columns_json"], []),
        sample_rows=from_json(dataset["sample_rows_json"], []),
        available_sheets=from_json(dataset["available_sheets_json"], []),
        selected_sheet=dataset["selected_sheet"],
        error=dataset["error"],
        created_at=dataset["created_at"],
        updated_at=dataset["updated_at"],
    )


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
