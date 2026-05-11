from __future__ import annotations

import base64
import json
from pathlib import Path
from typing import Any
from uuid import uuid4

from fastapi.encoders import jsonable_encoder

from .config import Settings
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

    def goals(self, summary: dict[str, Any], n: int) -> list[dict[str, Any]]:
        manager, config = self._manager()
        goals = manager.goals(summary, n=n, textgen_config=config)
        return [jsonable_encoder(goal) for goal in goals]

    def visualize(
        self,
        dataset: dict[str, Any],
        job_id: str,
        summary: dict[str, Any],
        prompt: str,
        library: str | None = None,
    ) -> dict[str, Any]:
        from lida.datamodel import Goal

        manager, config = self._manager()
        goal = Goal(
            question=prompt,
            visualization=f"Create the clearest useful chart that answers this business question: {prompt}",
            rationale="The chart should focus on the most relevant columns and make the answer easy to compare.",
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
        artifact_id = uuid4().hex
        path = artifact_dir / f"chart-{index}.png"
        path.write_bytes(image_bytes)
        metadata = {
            "title": prompt,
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
        from lida import Manager, TextGenerationConfig, llm

        text_gen = llm(provider="openai", api_key=self.settings.openai_api_key)
        config = TextGenerationConfig(
            n=1,
            temperature=0.5,
            model=self.settings.openai_model,
            use_cache=True,
        )
        return Manager(text_gen=text_gen), config


def load_summary(dataset: dict[str, Any]) -> dict[str, Any]:
    if not dataset.get("summary_json"):
        raise RuntimeError("Generate a dataset summary before requesting this operation.")
    return json.loads(dataset["summary_json"])

