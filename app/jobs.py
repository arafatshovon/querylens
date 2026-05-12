from __future__ import annotations

import logging
from pathlib import Path
from typing import Any, Callable
from uuid import uuid4

from fastapi import BackgroundTasks

from .config import Settings
from .data_processing import prepare_dataset
from .lida_adapter import LidaAdapter
from .repository import Repository, from_json, to_json, utcnow


logger = logging.getLogger(__name__)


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

    def visualize_with_pipeline(self, job_id: str, prompt: str, library: str | None) -> None:
        job, dataset = self._job_dataset(job_id)
        if not job or not dataset:
            return
        self._start(job_id)
        try:
            dataset, profiled_inline = self._ensure_dataset_ready(dataset)
            summary, summary_cached = self._get_or_create_summary(dataset)
            result = self.lida.visualize(dataset, job_id, summary, prompt, library)
            self._succeed(
                job_id,
                {
                    **result,
                    "summary_cached": summary_cached,
                    "profiled_inline": profiled_inline,
                },
            )
        except Exception as exc:
            self._fail(job_id, "LIDA visualization failed.", exc)

    def _ensure_dataset_ready(self, dataset: dict[str, Any]) -> tuple[dict[str, Any], bool]:
        if dataset["status"] == "ready" and dataset.get("lida_path"):
            return dataset, False

        self.repo.update_dataset(dataset["id"], status="profiling", error=None)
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
        refreshed = self.repo.get_dataset(dataset["id"])
        if not refreshed:
            raise RuntimeError("Dataset disappeared while profiling.")
        return refreshed, True

    def _get_or_create_summary(self, dataset: dict[str, Any]) -> tuple[dict[str, Any], bool]:
        if dataset.get("summary_json"):
            return from_json(dataset["summary_json"], {}), True
        if not dataset.get("lida_path"):
            raise RuntimeError("Dataset is missing a prepared LIDA input file.")

        self.repo.update_dataset(dataset["id"], summary_status="running")
        summary = self.lida.summarize(Path(dataset["lida_path"]))
        self.repo.update_dataset(dataset["id"], summary_status="succeeded", summary_json=to_json(summary))
        return summary, False

    def _job_dataset(self, job_id: str) -> tuple[dict[str, Any] | None, dict[str, Any] | None]:
        job = self.repo.get_job(job_id)
        dataset = self.repo.get_dataset(job["dataset_id"]) if job and job.get("dataset_id") else None
        return job, dataset

    def _start(self, job_id: str) -> None:
        self.repo.update_job(job_id, status="running", progress=10, started_at=utcnow(), error=None)

    def _succeed(self, job_id: str, result: dict[str, Any]) -> None:
        self.repo.update_job(job_id, status="succeeded", progress=100, result_json=to_json(result), completed_at=utcnow(), error=None)

    def _fail(self, job_id: str, public_error: str, exc: Exception) -> None:
        logger.exception("%s job_id=%s", public_error, job_id)
        self.repo.update_job(
            job_id,
            status="failed",
            progress=100,
            error=f"{public_error} {exc.__class__.__name__}: {exc}",
            completed_at=utcnow(),
        )
