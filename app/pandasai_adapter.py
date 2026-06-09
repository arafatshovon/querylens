from __future__ import annotations

import shutil
from pathlib import Path
from typing import Any
from uuid import uuid4

import pandas as pd
from fastapi.encoders import jsonable_encoder

from .config import Settings
from .repository import Repository, to_json
from .storage import LocalStorage


class PandasAIAdapter:
    def __init__(self, settings: Settings, storage: LocalStorage, repo: Repository):
        self.settings = settings
        self.storage = storage
        self.repo = repo

    def answer(self, dataset: dict[str, Any], job_id: str, prompt: str) -> dict[str, Any]:
        response, code = self._chat(dataset["lida_path"], prompt)
        return self._normalize_response(dataset, job_id, response, code, prompt)

    def chart(self, dataset: dict[str, Any], job_id: str, prompt: str) -> dict[str, Any]:
        chart_prompt = f"Create the best chart for this request and return the chart: {prompt}"
        response, code = self._chat(dataset["lida_path"], chart_prompt)
        result = self._normalize_response(dataset, job_id, response, code, chart_prompt)
        return {
            "charts": result.get("charts", []),
            "artifacts": result.get("artifacts", []),
            "warnings": result.get("warnings", []),
            "pandasai_code": result.get("pandasai_code"),
            "fallback_answer": result,
        }

    def _chat(self, data_path: str, prompt: str) -> tuple[Any, str | None]:
        if not self.settings.openai_api_key:
            raise RuntimeError("OPENAI_API_KEY is required for PandasAI generation.")
        import pandasai as pai
        from pandasai_litellm.litellm import LiteLLM

        llm = LiteLLM(model=self.settings.pandasai_model, api_key=self.settings.openai_api_key)
        pai.config.set(
            {
                "llm": llm,
                "temperature": self.settings.pandasai_temperature,
            }
        )
        df = pai.read_csv(data_path)
        response = df.chat(prompt)
        code = getattr(response, "last_code_executed", None) or getattr(df, "last_code_executed", None)
        return response, code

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
        artifact_id = uuid4().hex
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

        artifact_id = uuid4().hex
        artifact_dir = self.storage.artifact_dir(dataset["id"], job_id)
        suffix = source.suffix or ".png"
        path = artifact_dir / f"pandasai-chart{suffix}"
        shutil.copyfile(source, path)
        mime_type = "image/svg+xml" if suffix.lower() == ".svg" else "image/png"
        metadata = {
            "title": prompt,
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
