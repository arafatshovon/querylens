from __future__ import annotations

import logging
from pathlib import Path
from typing import Any
from uuid import NAMESPACE_URL, uuid4, uuid5

from .config import Settings
from .context_resolver import ContextResolver
from .data_processing import prepare_dataset
from .database_ingestion import DatabaseIngestion
from .intent_router import IntentRouter
from .lida_adapter import LidaAdapter
from .pandasai_adapter import PandasAIAdapter
from .repository import Repository, from_json, to_json, utcnow
from .response_composer import compose_assistant_response


logger = logging.getLogger(__name__)


class JobRunner:
    def __init__(
        self,
        settings: Settings,
        repo: Repository,
        lida: LidaAdapter,
        pandasai: PandasAIAdapter | None = None,
        context_resolver: ContextResolver | None = None,
    ):
        self.settings = settings
        self.repo = repo
        self.lida = lida
        self.pandasai = pandasai
        self.context_resolver = context_resolver or ContextResolver(settings)
        self.intent_router = IntentRouter()
        self.database_ingestion = DatabaseIngestion(settings, repo)

    def enqueue(
        self,
        job_type: str,
        owner_id: str,
        workspace_id: str,
        dataset_id: str | None,
        request: dict[str, Any] | None = None,
        chat_session_id: str | None = None,
        user_message_id: str | None = None,
    ) -> str:
        job_id = uuid4().hex
        self.repo.create_job(
            {
                "id": job_id,
                "dataset_id": dataset_id,
                "chat_session_id": chat_session_id,
                "user_message_id": user_message_id,
                "owner_id": owner_id,
                "workspace_id": workspace_id,
                "job_type": job_type,
                "request_json": request or {},
            }
        )
        return job_id

    def execute_job(self, job_id: str) -> None:
        job, _ = self._job_dataset(job_id)
        if not job:
            return
        request = from_json(job.get("request_json"), {})
        if not request.get("prompt") and job.get("user_message_id"):
            user_message = self.repo.get_chat_message(job["user_message_id"])
            request["prompt"] = user_message.get("content", "") if user_message else ""
        if job["job_type"] == "profile_dataset":
            self.profile_dataset(job_id)
        elif job["job_type"] == "chat_qa":
            self.answer_chat_message_with_pipeline(
                job_id, request.get("prompt", ""), request.get("library")
            )
        elif job["job_type"] == "lida_visualization":
            self.visualize_with_pipeline(
                job_id, request.get("prompt", ""), request.get("library")
            )
        elif job["job_type"] == "database_refresh":
            self.refresh_database_tables(job_id)
        elif job["job_type"] == "database_initialize":
            self.initialize_database_tables(job_id)
        else:
            self._fail(job_id, "Job failed.", ValueError(f"Unknown job type: {job['job_type']}"))

    def refresh_database_tables(self, job_id: str) -> None:
        self._start(job_id)
        try:
            result = self.database_ingestion.refresh_all(job_id)
            self._succeed(job_id, result)
        except Exception as exc:
            self._fail(job_id, "Database report refresh failed.", exc)

    def initialize_database_tables(self, job_id: str) -> None:
        self._start(job_id)
        try:
            result = self.database_ingestion.initialize_missing_tables(job_id)
            self._succeed(job_id, result)
        except Exception as exc:
            self._fail(job_id, "Database report initialization failed.", exc)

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
            result = self._persist_chat_assistant_message(job, result, prompt)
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

    def answer_chat_message_with_pipeline(self, job_id: str, prompt: str, library: str | None) -> None:
        job, dataset = self._job_dataset(job_id)
        if not job or not dataset:
            return
        if not self.pandasai:
            self._fail(job_id, "Chat QA failed.", RuntimeError("PandasAI adapter is not configured."))
            return

        self._start(job_id)
        try:
            dataset, profiled_inline = self._ensure_dataset_ready(dataset)
            history = self.repo.list_recent_completed_chat_turns(
                job["chat_session_id"],
                job["user_message_id"],
                self.settings.context_history_pairs,
            )
            context_resolution = self.context_resolver.resolve(prompt, history)
            resolved_prompt = context_resolution["standalone_prompt"]
            if job.get("user_message_id"):
                self.repo.update_chat_message(job["user_message_id"], metadata_json=to_json({"context_resolution": context_resolution}))

            route = self.intent_router.route(resolved_prompt).to_dict()
            answer = self.pandasai.answer(dataset, job_id, resolved_prompt)
            chart_result: dict[str, Any] | None = None
            warnings: list[str] = []
            summary_cached = None
            if context_resolution.get("error"):
                warnings.append(f"Context resolution failed; used original prompt. {context_resolution['error']}")

            if route["needs_visualization"]:
                try:
                    summary, summary_cached = self._get_or_create_summary(dataset)
                    chart_result = self.lida.visualize(dataset, job_id, summary, resolved_prompt, library)
                    chart_result = {
                        **chart_result,
                        "chart_engine": "lida",
                        "fallback_used": False,
                    }
                except Exception as exc:
                    logger.exception("LIDA chart generation failed. job_id=%s", job_id)
                    warnings.append(f"LIDA chart generation failed; the PandasAI answer is still available. {exc.__class__.__name__}: {exc}")

            composed = compose_assistant_response(
                prompt=resolved_prompt,
                route=route,
                answer=answer,
                chart_result=chart_result,
                warnings=warnings,
                original_prompt=prompt,
                context_resolution=context_resolution,
            )
            result = self._persist_chat_assistant_message(
                job,
                {
                    **composed["result"],
                    "prompt": resolved_prompt,
                    "original_prompt": prompt,
                    "resolved_prompt": resolved_prompt,
                    "context_resolution": context_resolution,
                    "route": route,
                    "summary_cached": summary_cached,
                    "profiled_inline": profiled_inline,
                },
                prompt,
                content=composed["content"],
                metadata=composed["metadata"],
            )
            self._succeed(job_id, result)
        except Exception as exc:
            self._fail(job_id, "Chat QA failed.", exc)

    def _persist_chat_assistant_message(
        self,
        job: dict[str, Any],
        result: dict[str, Any],
        prompt: str,
        content: str | None = None,
        metadata: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        if not job.get("chat_session_id"):
            return result

        assistant_message_id = uuid5(NAMESPACE_URL, f"querylens:assistant:{job['id']}").hex
        content = content or f"Generated visualization for: {prompt}"
        metadata = metadata or {
            "prompt": prompt,
            "goal": result.get("goal"),
            "goal_source": result.get("goal_source"),
            "goal_error": result.get("goal_error"),
            "charts": result.get("charts", []),
        }
        self.repo.create_chat_message(
            {
                "id": assistant_message_id,
                "chat_session_id": job["chat_session_id"],
                "owner_id": job["owner_id"],
                "workspace_id": job["workspace_id"],
                "role": "assistant",
                "content": content,
                "job_id": job["id"],
                "metadata_json": to_json(metadata),
            }
        )
        self.repo.update_artifacts_for_job(
            job["id"],
            chat_session_id=job["chat_session_id"],
            message_id=assistant_message_id,
        )
        self.repo.update_job(job["id"], assistant_message_id=assistant_message_id)
        self.repo.touch_chat_session(job["chat_session_id"])
        return {**result, "assistant_message_id": assistant_message_id}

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
        self.repo.update_job(job_id, status="succeeded", progress=100, result_json=to_json(result), completed_at=utcnow(), error=None, lease_expires_at=None)

    def _fail(self, job_id: str, public_error: str, exc: Exception) -> None:
        logger.exception("%s job_id=%s", public_error, job_id)
        self.repo.update_job(
            job_id,
            status="failed",
            progress=100,
            error=f"{public_error} {exc.__class__.__name__}: {exc}",
            completed_at=utcnow(),
            lease_expires_at=None,
        )
