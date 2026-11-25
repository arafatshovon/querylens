from __future__ import annotations

import base64
import os
from pathlib import Path
from typing import Any
from uuid import NAMESPACE_URL, uuid5

import pandas as pd
from fastapi.encoders import jsonable_encoder

from .config import Settings
from .goal_generation import generate_smart_goal
from .repository import Repository, to_json
from .storage import LocalStorage


class LidaAdapter:
    def __init__(self, settings: Settings, storage: LocalStorage, repo: Repository):
        self.settings = settings
        self.storage = storage
        self.repo = repo

    def summarize(self, data_path: Path) -> dict[str, Any]:
        manager, config = self._manager()
        summary = manager.summarize(
            data=str(data_path),
            summary_method="default",
            textgen_config=config,
        )
        return jsonable_encoder(summary)

    def visualize(
        self,
        dataset: dict[str, Any],
        job_id: str,
        summary: dict[str, Any],
        prompt: str,
        library: str | None = None,
    ) -> dict[str, Any]:
        manager, config = self._manager()
        manager.data = pd.read_csv(dataset["lida_path"])
        summary = self._as_lida_summary(summary)
        goal, goal_source, goal_error = generate_smart_goal(
            user_prompt=prompt,
            summary=summary,
            text_gen=manager.text_gen,
            model=self.settings.openai_model,
        )
        charts = manager.visualize(
            summary=summary,
            goal=goal,
            textgen_config=config,
            library=library or self.settings.lida_library,
        )

        artifacts: list[dict[str, Any]] = []
        artifact_dir = self.storage.artifact_dir(dataset["id"], job_id)
        for index, chart in enumerate(charts, start=1):
            artifact = self._persist_chart(dataset, job_id, artifact_dir, chart, index, prompt, goal, library)
            if artifact:
                artifacts.append(artifact)

        return {
            "prompt": prompt,
            "goal": jsonable_encoder(goal),
            "goal_source": goal_source,
            "goal_error": goal_error,
            "charts": artifacts,
        }

    def _persist_chart(
        self,
        dataset: dict[str, Any],
        job_id: str,
        artifact_dir: Path,
        chart: Any,
        index: int,
        prompt: str,
        goal: Any,
        library: str | None,
    ) -> dict[str, Any] | None:
        raster = getattr(chart, "raster", None)
        if not raster:
            return None
        image_bytes = base64.b64decode(raster) if isinstance(raster, str) else raster
        artifact_id = uuid5(NAMESPACE_URL, f"querylens:chart:{job_id}:{index}").hex
        path = artifact_dir / f"chart-{index}.png"
        path.write_bytes(image_bytes)
        metadata = {
            "user_prompt": prompt,
            "goal": jsonable_encoder(goal),
            "rationale": getattr(goal, "rationale", None),
            "library": library or self.settings.lida_library,
            "generated_code": getattr(chart, "code", None),
            "warnings": [getattr(chart, "error", None)] if getattr(chart, "error", None) else [],
            "format": "png",
        }
        self.repo.create_artifact(
            {
                "id": artifact_id,
                "dataset_id": dataset["id"],
                "job_id": job_id,
                "owner_id": dataset["owner_id"],
                "workspace_id": dataset["workspace_id"],
                "path": str(path),
                "mime_type": "image/png",
                "metadata_json": to_json(metadata),
            }
        )
        return {
            "artifact_id": artifact_id,
            "image_url": f"/artifacts/{artifact_id}",
            **metadata,
        }

    def _manager(self) -> tuple[Any, Any]:
        if not self.settings.openai_api_key:
            raise RuntimeError("OPENAI_API_KEY is required for LIDA generation.")
        self._require_ready_preflight()
        os.environ.setdefault("MPLBACKEND", "Agg")
        os.environ.setdefault("MPLCONFIGDIR", str(self.settings.storage_dir / "matplotlib"))
        import matplotlib

        matplotlib.use("Agg", force=True)
        from lida import Manager, TextGenerationConfig, llm

        text_gen = llm(provider="openai", api_key=self.settings.openai_api_key)
        config = TextGenerationConfig(
            n=1,
            temperature=1.0,
            model=self.settings.openai_model,
            use_cache=False,
        )
        return Manager(text_gen=text_gen), config

    def preflight(self) -> dict[str, Any]:
        import tiktoken

        encoding = tiktoken.get_encoding("cl100k_base")
        dns = self._check_openai_dns()
        return {
            "openai_api_key_loaded": bool(self.settings.openai_api_key),
            "openai_model": self.settings.openai_model,
            "tiktoken_encoding": encoding.name,
            "openai_dns": dns,
            "matplotlib_backend": self._matplotlib_backend(),
        }

    def _matplotlib_backend(self) -> str:
        try:
            import matplotlib

            return matplotlib.get_backend()
        except Exception as exc:
            return f"unavailable: {exc.__class__.__name__}: {exc}"

    def _require_ready_preflight(self) -> None:
        result = self.preflight()
        dns = result["openai_dns"]
        if not dns["ok"]:
            raise RuntimeError(
                "OpenAI DNS lookup failed for api.openai.com. "
                f"{dns['error_type']}: {dns['error']}. "
                "Fix local DNS/network/proxy settings before running LIDA visualization."
            )

    def _check_openai_dns(self) -> dict[str, Any]:
        import socket

        try:
            resolved = socket.getaddrinfo("api.openai.com", 443)
            return {
                "ok": True,
                "host": "api.openai.com",
                "resolved_address": resolved[0][4][0] if resolved else None,
            }
        except Exception as exc:
            return {
                "ok": False,
                "host": "api.openai.com",
                "error_type": exc.__class__.__name__,
                "error": str(exc),
            }

    def _as_lida_summary(self, summary: Any) -> Any:
        if not isinstance(summary, dict):
            return summary

        from lida.datamodel import Summary

        return Summary(
            name=summary.get("name") or summary.get("file_name") or "dataset",
            file_name=summary.get("file_name") or "data.csv",
            dataset_description=summary.get("dataset_description") or "",
            field_names=summary.get("field_names") or [field.get("column") for field in summary.get("fields", [])],
            fields=summary.get("fields") or [],
        )
