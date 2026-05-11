from __future__ import annotations

from pathlib import Path
from typing import Any, Callable
from uuid import uuid4

from fastapi import BackgroundTasks

from .config import Settings
from .data_processing import prepare_dataset
from .lida_adapter import LidaAdapter, load_summary
from .repository import Repository, to_json, utcnow


class JobRunner:
    def __init__(self, settings: Settings, repo: Repository, lida: LidaAdapter):
        self.settings = settings
        self.repo = repo
        self.lida = lida

    def enqueue(
        self,
        background_tasks: BackgroundTasks,
        job_type: str,
        owner_id: str,
        workspace_id: str,
        dataset_id: str | None,
        handler: Callable[[str], None],
    ) -> str:
        job_id = uuid4().hex
        self.repo.create_job(
            {
                "id": job_id,
                "dataset_id": dataset_id,
                "owner_id": owner_id,
                "workspace_id": workspace_id,
                "job_type": job_type,
            }
        )
        background_tasks.add_task(handler, job_id)
        return job_id

    def profile_dataset(self, job_id: str) -> None:
        job = self.repo.get_job(job_id)
        if not job or not job["dataset_id"]:
            return
        dataset = self.repo.get_dataset(job["dataset_id"])
        if not dataset:
            return

        self._start(job_id)
        self.repo.update_dataset(dataset["id"], status="profiling", error=None)
        try:
            profile = prepare_dataset(
                Path(dataset["original_path"]),
                dataset["id"],
                self.settings,
                sheet_name=dataset.get("selected_sheet"),
            )
            self.repo.update_dataset(
                dataset["id"],
                status="ready",
                prepared_path=profile["prepared_path"],
                lida_path=profile["lida_path"],
                row_count=profile["row_count"],
                column_count=profile["column_count"],
                columns_json=to_json(profile["columns"]),
                sample_rows_json=to_json(profile["sample_rows"]),
                available_sheets_json=to_json(profile["available_sheets"]),
                selected_sheet=profile["selected_sheet"],
                error=None,
            )
            self._succeed(job_id, {"dataset_id": dataset["id"], "row_count": profile["row_count"], "column_count": profile["column_count"]})
        except Exception as exc:
            self.repo.update_dataset(dataset["id"], status="failed", error=str(exc))
            self._fail(job_id, "Dataset profiling failed.", exc)

    def summarize_dataset(self, job_id: str) -> None:
        job, dataset = self._job_dataset(job_id)
        if not job or not dataset:
            return
        self._start(job_id)
        self.repo.update_dataset(dataset["id"], summary_status="running")
        try:
            if not dataset.get("lida_path"):
                raise RuntimeError("Dataset is not profiled yet.")
            summary = self.lida.summarize(Path(dataset["lida_path"]))
            self.repo.update_dataset(dataset["id"], summary_status="succeeded", summary_json=to_json(summary))
            self._succeed(job_id, {"dataset_id": dataset["id"], "summary": summary})
        except Exception as exc:
            self.repo.update_dataset(dataset["id"], summary_status="failed")
            self._fail(job_id, "LIDA summary generation failed.", exc)

    def generate_goals(self, job_id: str, n: int) -> None:
        job, dataset = self._job_dataset(job_id)
        if not job or not dataset:
            return
        self._start(job_id)
        try:
            goals = self.lida.goals(load_summary(dataset), n=n)
            self._succeed(job_id, {"dataset_id": dataset["id"], "goals": goals})
        except Exception as exc:
            self._fail(job_id, "LIDA goal generation failed.", exc)

    def visualize(self, job_id: str, prompt: str, library: str | None) -> None:
        job, dataset = self._job_dataset(job_id)
        if not job or not dataset:
            return
        self._start(job_id)
        try:
            result = self.lida.visualize(dataset, job_id, load_summary(dataset), prompt, library)
            self._succeed(job_id, result)
        except Exception as exc:
            self._fail(job_id, "LIDA visualization failed.", exc)

    def _job_dataset(self, job_id: str) -> tuple[dict[str, Any] | None, dict[str, Any] | None]:
        job = self.repo.get_job(job_id)
        dataset = self.repo.get_dataset(job["dataset_id"]) if job and job.get("dataset_id") else None
        return job, dataset

    def _start(self, job_id: str) -> None:
        self.repo.update_job(job_id, status="running", progress=10, started_at=utcnow(), error=None)

    def _succeed(self, job_id: str, result: dict[str, Any]) -> None:
        self.repo.update_job(job_id, status="succeeded", progress=100, result_json=to_json(result), completed_at=utcnow(), error=None)

    def _fail(self, job_id: str, public_error: str, exc: Exception) -> None:
        self.repo.update_job(
            job_id,
            status="failed",
            progress=100,
            error=f"{public_error} {exc}",
            completed_at=utcnow(),
        )
