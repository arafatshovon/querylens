from __future__ import annotations

import importlib
import json
import logging
import os
import shutil
import sys
from types import ModuleType
from pathlib import Path
from typing import Any
from uuid import NAMESPACE_URL, uuid5

import pandas as pd
from fastapi.encoders import jsonable_encoder

from .config import Settings
from .database_ingestion import REPORT_BY_KEY
from .repository import Repository, to_json
from .storage import LocalStorage


logger = logging.getLogger(__name__)


class PandasAIAdapter:
    def __init__(self, settings: Settings, storage: LocalStorage, repo: Repository):
        self.settings = settings
        self.storage = storage
        self.repo = repo

    def answer(self, dataset: dict[str, Any], job_id: str, prompt: str) -> dict[str, Any]:
        response, code = self._chat(dataset, prompt)
        result = self._normalize_response(dataset, job_id, response, code, prompt)
        if result.get("answer_type") == "dataframe":
            preview = result["dataframe_preview"]
            if preview.get("row_count", 0) and preview.get("rows"):
                try:
                    result["key_points"] = self._summarize_dataframe(prompt, preview)
                except Exception as exc:
                    logger.exception("Could not summarize PandasAI dataframe result. job_id=%s", job_id)
                    result["key_points"] = []
                    result["warnings"].append(
                        f"Could not generate dataframe key points ({exc.__class__.__name__}); the table is still available."
                    )
            else:
                result["key_points"] = []
        return result

    def chart(self, dataset: dict[str, Any], job_id: str, prompt: str) -> dict[str, Any]:
        chart_prompt = (
            "Create the best chart for this request and return the chart. "
            "Do not add a chart title, figure title, subtitle, or axes title; leave the chart untitled. "
            f"Request: {prompt}"
        )
        response, code = self._chat(dataset, chart_prompt)
        result = self._normalize_response(dataset, job_id, response, code, chart_prompt)
        return {
            "charts": result.get("charts", []),
            "artifacts": result.get("artifacts", []),
            "warnings": result.get("warnings", []),
            "pandasai_code": result.get("pandasai_code"),
            "fallback_answer": result,
        }

    def _chat(self, dataset: dict[str, Any], prompt: str) -> tuple[Any, str | None]:
        if not self.settings.openai_api_key:
            raise RuntimeError("OPENAI_API_KEY is required for PandasAI generation.")
        import pandasai as pai
        from pandasai_litellm.litellm import LiteLLM

        self._install_sqlserver_connector()

        llm = LiteLLM(model=self.settings.pandasai_model, api_key=self.settings.openai_api_key)
        pai.config.set(
            {
                "llm": llm,
                "max_retries": self.settings.pandasai_max_retries,
                "verbose": self.settings.pandasai_verbose,
                "save_logs": True,
            }
        )
        if dataset.get("source_type") == "sqlserver":
            df = self._sqlserver_dataset(pai, dataset)
        else:
            df = pai.read_csv(dataset["prepared_path"])
        try:
            response = df.chat(prompt)
        except Exception as exc:
            logger.exception(
                "PandasAI chat failed. model=%s dataset_id=%s",
                self.settings.pandasai_model,
                dataset.get("id"),
            )
            raise RuntimeError(
                f"PandasAI chat failed using model '{self.settings.pandasai_model}'. "
                f"{exc.__class__.__name__}: {exc}"
            ) from exc
        code = getattr(response, "last_code_executed", None) or getattr(df, "last_code_executed", None)
        response_error = getattr(response, "error", None)
        if response_error or response.__class__.__name__.lower() == "errorresponse":
            raise RuntimeError(
                "PandasAI returned an error response. "
                f"Error: {response_error or getattr(response, 'value', response)}. "
                f"Last code: {code or 'not generated'}"
            )
        return response, code

    @staticmethod
    def _install_sqlserver_connector() -> None:
        """Register the app's SQLAlchemy implementation with PandasAI's SQL loader."""
        from sqlglot import Dialect

        # SQLGlot calls the SQL Server dialect "tsql" while PandasAI passes
        # "sqlserver" to both SQL transpilation and query-safety parsing.
        if not Dialect.get("sqlserver"):
            tsql_dialect = Dialect.get("tsql")
            if not tsql_dialect:
                raise RuntimeError("SQLGlot's T-SQL dialect is unavailable.")
            Dialect.classes["sqlserver"] = tsql_dialect

        try:
            sql_module = importlib.import_module("pandasai_sql")
        except ModuleNotFoundError as exc:
            if exc.name != "pandasai_sql":
                raise
            # Keep the connector available in local installs that omit the
            # optional pandasai-sql package as well as in the Docker image.
            sql_module = ModuleType("pandasai_sql")
            sys.modules["pandasai_sql"] = sql_module

        if not hasattr(sql_module, "load_from_sqlserver"):
            from .pandasai_sqlserver import load_from_sqlserver

            sql_module.load_from_sqlserver = load_from_sqlserver

    def _sqlserver_dataset(self, pai: Any, dataset: dict[str, Any]) -> Any:
        table_key = dataset.get("source_table")
        report = REPORT_BY_KEY.get(str(table_key))
        if not report:
            raise RuntimeError("Database dataset is missing a supported report table key.")
        if not self.settings.analytics_sqlserver_url:
            raise RuntimeError("ANALYTICS_SQLSERVER_URL is not configured.")

        from sqlalchemy.engine import make_url

        url = make_url(self.settings.analytics_sqlserver_url)
        username = url.username or ""
        password = url.password or ""
        os.environ["QUERYLENS_ANALYTICS_DB_USERNAME"] = username
        os.environ["QUERYLENS_ANALYTICS_DB_PASSWORD"] = password
        source = {
            "type": "sqlserver",
            "connection": {
                "host": url.host,
                "port": url.port or 1433,
                "database": url.database,
                "user": "${QUERYLENS_ANALYTICS_DB_USERNAME}",
                "password": "${QUERYLENS_ANALYTICS_DB_PASSWORD}",
                "schema": self.settings.analytics_sqlserver_schema,
            },
            "table": report.table_name,
        }
        # PandasAI semantic-layer paths allow lowercase names with hyphens;
        # report keys intentionally retain underscores for API/table IDs.
        path = f"querylens/{report.key.replace('_', '-')}"
        from pandasai.exceptions import DatasetNotFound

        try:
            return pai.load(path)
        except DatasetNotFound:
            return pai.create(
                path=path,
                source=source,
                description=report.description,
            )

    def _summarize_dataframe(self, prompt: str, preview: dict[str, Any]) -> list[str]:
        if not self.settings.openai_api_key:
            raise RuntimeError("OPENAI_API_KEY is required to summarize dataframe results.")
        from openai import OpenAI

        client = OpenAI(api_key=self.settings.openai_api_key)
        response = client.chat.completions.create(
            model=self.settings.openai_model,
            response_format={"type": "json_object"},
            messages=[
                {
                    "role": "system",
                    "content": (
                        "Summarize only the supplied dataframe result for the user's question. "
                        "Do not infer facts not shown in the table. Return JSON with one key, "
                        "key_points, containing at most 5 concise strings. If the preview is "
                        "truncated, do not claim the preview is the complete result."
                    ),
                },
                {
                    "role": "user",
                    "content": json.dumps(
                        {"question": prompt, "dataframe_preview": preview},
                        default=str,
                        ensure_ascii=True,
                    ),
                },
            ],
        )
        payload = json.loads(response.choices[0].message.content or "{}")
        points = payload.get("key_points", [])
        if not isinstance(points, list) or any(not isinstance(point, str) for point in points):
            raise ValueError("The key-point response did not match the expected structure.")
        return [point.strip() for point in points[:5] if point.strip()]

    def preflight(self, live: bool = False) -> dict[str, Any]:
        if not self.settings.openai_api_key:
            return {
                "status": "failed",
                "openai_api_key_loaded": False,
                "model": self.settings.pandasai_model,
                "error": "OPENAI_API_KEY is not loaded.",
            }

        from litellm import get_llm_provider

        model, provider, _, _ = get_llm_provider(self.settings.pandasai_model)
        result = {
            "status": "ok",
            "openai_api_key_loaded": True,
            "configured_model": self.settings.pandasai_model,
            "resolved_model": model,
            "provider": provider,
            "live_check": live,
        }
        if not live:
            return result

        try:
            from litellm import completion

            response = completion(
                model=self.settings.pandasai_model,
                api_key=self.settings.openai_api_key,
                messages=[{"role": "user", "content": "Reply with OK."}],
                max_tokens=5,
                timeout=20,
                num_retries=0,
            )
            result["live_response"] = response.choices[0].message.content
            return result
        except Exception as exc:
            logger.exception("PandasAI/LiteLLM live preflight failed.")
            return {
                **result,
                "status": "failed",
                "error_type": exc.__class__.__name__,
                "error": str(exc),
            }

    def _normalize_response(self, dataset: dict[str, Any], job_id: str, response: Any, code: str | None, prompt: str) -> dict[str, Any]:
        value = getattr(response, "value", response)
        response_type = self._response_type(response, value)
        result = {
            "answer_engine": "pandasai",
            "answer_type": response_type,
            "answer_text": "",
            "dataframe_preview": None,
            "artifacts": [],
            "charts": [],
            "pandasai_code": code,
            "warnings": [],
            "raw_response_type": response.__class__.__name__,
        }

        if response_type == "dataframe":
            dataframe = value if isinstance(value, pd.DataFrame) else pd.DataFrame(value)
            result["answer_text"] = f"Returned a dataframe with {len(dataframe)} row(s) and {len(dataframe.columns)} column(s)."
            result["dataframe_preview"] = self._dataframe_preview(dataframe)
            artifact = self._persist_dataframe(dataset, job_id, dataframe, prompt)
            result["artifacts"].append(artifact)
            return result

        if response_type == "number":
            result["answer_text"] = str(value)
            result["number"] = value
            return result

        if response_type == "chart":
            chart = self._persist_chart_response(dataset, job_id, value, prompt)
            if chart:
                result["answer_text"] = "Generated a chart."
                result["charts"].append(chart)
                result["artifacts"].append(chart)
            else:
                result["answer_text"] = str(value)
                result["warnings"].append("PandasAI returned a chart response, but no chart file could be persisted.")
            return result

        result["answer_text"] = str(value)
        return result

    def _response_type(self, response: Any, value: Any) -> str:
        class_name = response.__class__.__name__.lower()
        if "error" in class_name or getattr(response, "error", None):
            return "error"
        if isinstance(value, pd.DataFrame) or "dataframe" in class_name:
            return "dataframe"
        if isinstance(value, (int, float)) or "number" in class_name:
            return "number"
        if "chart" in class_name or self._looks_like_file(value):
            return "chart"
        if "string" in class_name or isinstance(value, str):
            return "string"
        return "unknown"

    def _dataframe_preview(self, dataframe: pd.DataFrame) -> dict[str, Any]:
        preview = dataframe.head(self.settings.dataframe_preview_rows)
        return {
            "columns": [str(column) for column in preview.columns],
            "rows": jsonable_encoder(preview.to_dict(orient="records")),
            "row_count": int(len(dataframe)),
            "preview_row_count": int(len(preview)),
        }

    def _persist_dataframe(self, dataset: dict[str, Any], job_id: str, dataframe: pd.DataFrame, prompt: str) -> dict[str, Any]:
        artifact_id = uuid5(NAMESPACE_URL, f"querylens:dataframe:{job_id}").hex
        artifact_dir = self.storage.artifact_dir(dataset["id"], job_id)
        path = artifact_dir / "pandasai-dataframe.csv"
        dataframe.to_csv(path, index=False)
        metadata = {
            "title": prompt,
            "format": "csv",
            "row_count": int(len(dataframe)),
            "column_count": int(len(dataframe.columns)),
        }
        self.repo.create_artifact(
            {
                "id": artifact_id,
                "dataset_id": dataset["id"],
                "job_id": job_id,
                "owner_id": dataset["owner_id"],
                "workspace_id": dataset["workspace_id"],
                "artifact_type": "csv",
                "path": str(path),
                "mime_type": "text/csv",
                "metadata_json": to_json(metadata),
            }
        )
        return {
            "artifact_id": artifact_id,
            "artifact_type": "csv",
            "url": f"/artifacts/{artifact_id}",
            **metadata,
        }

    def _persist_chart_response(self, dataset: dict[str, Any], job_id: str, value: Any, prompt: str) -> dict[str, Any] | None:
        if not self._looks_like_file(value):
            return None
        source = Path(str(value))
        if not source.exists():
            return None

        artifact_id = uuid5(NAMESPACE_URL, f"querylens:pandasai-chart:{job_id}").hex
        artifact_dir = self.storage.artifact_dir(dataset["id"], job_id)
        suffix = source.suffix or ".png"
        path = artifact_dir / f"pandasai-chart{suffix}"
        shutil.copyfile(source, path)
        mime_type = "image/svg+xml" if suffix.lower() == ".svg" else "image/png"
        metadata = {
            "format": suffix.lstrip(".") or "png",
            "chart_engine": "pandasai",
        }
        self.repo.create_artifact(
            {
                "id": artifact_id,
                "dataset_id": dataset["id"],
                "job_id": job_id,
                "owner_id": dataset["owner_id"],
                "workspace_id": dataset["workspace_id"],
                "artifact_type": "chart",
                "path": str(path),
                "mime_type": mime_type,
                "metadata_json": to_json(metadata),
            }
        )
        return {
            "artifact_id": artifact_id,
            "image_url": f"/artifacts/{artifact_id}",
            "artifact_type": "chart",
            **metadata,
        }

    def _looks_like_file(self, value: Any) -> bool:
        if not isinstance(value, str):
            return False
        suffix = Path(value).suffix.lower()
        return suffix in {".png", ".jpg", ".jpeg", ".svg", ".webp"}
