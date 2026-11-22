from __future__ import annotations

import time
from io import BytesIO
from pathlib import Path
from typing import Any

import requests
from PIL import Image


class QueryLensApiError(RuntimeError):
    pass


class QueryLensApiClient:
    def __init__(self, base_url: str, timeout: float = 30.0):
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout
        self.headers = {
            "owner-id": "local-user",
            "workspace-id": "local-workspace",
        }

    def upload_dataset(self, file_path: str | Path) -> dict[str, Any]:
        path = Path(file_path)
        with path.open("rb") as handle:
            response = requests.post(
                f"{self.base_url}/datasets/upload",
                files={"file": (path.name, handle)},
                headers=self.headers,
                timeout=self.timeout,
            )
        return self._json(response)

    def get_database_tables(self) -> list[dict[str, Any]]:
        response = requests.get(
            f"{self.base_url}/database/tables",
            headers=self.headers,
            timeout=self.timeout,
        )
        payload = self._json(response)
        if not isinstance(payload, list):
            raise QueryLensApiError("API returned an invalid database table list.")
        return payload

    def refresh_database(self) -> dict[str, Any]:
        response = requests.post(
            f"{self.base_url}/database/refresh",
            headers=self.headers,
            timeout=self.timeout,
        )
        return self._json(response)

    def select_database_table(self, table_key: str) -> dict[str, Any]:
        response = requests.post(
            f"{self.base_url}/database/tables/{table_key}/select",
            headers=self.headers,
            timeout=self.timeout,
        )
        return self._json(response)

    def create_chat_session(self, dataset_id: str, title: str = "Test") -> dict[str, Any]:
        response = requests.post(
            f"{self.base_url}/chat-sessions",
            json={"dataset_id": dataset_id, "title": title},
            headers=self.headers,
            timeout=self.timeout,
        )
        return self._json(response)

    def get_chat_session(self, chat_session_id: str) -> dict[str, Any]:
        response = requests.get(
            f"{self.base_url}/chat-sessions/{chat_session_id}",
            headers=self.headers,
            timeout=self.timeout,
        )
        return self._json(response)

    def create_chat_message(self, chat_session_id: str, prompt: str) -> dict[str, Any]:
        response = requests.post(
            f"{self.base_url}/chat-sessions/{chat_session_id}/messages",
            json={"prompt": prompt},
            headers=self.headers,
            timeout=self.timeout,
        )
        return self._json(response)

    def get_job(self, job_id: str) -> dict[str, Any]:
        response = requests.get(
            f"{self.base_url}/jobs/{job_id}",
            headers=self.headers,
            timeout=self.timeout,
        )
        return self._json(response)

    def poll_job(self, job_id: str, interval: float = 5.0, timeout: float = 120.0) -> dict[str, Any]:
        deadline = time.monotonic() + timeout
        last_job: dict[str, Any] | None = None
        while time.monotonic() < deadline:
            last_job = self.get_job(job_id)
            if last_job.get("status") in {"succeeded", "failed", "cancelled"}:
                return last_job
            time.sleep(interval)
        raise QueryLensApiError(f"Timed out waiting for job {job_id}. Last status: {last_job}")

    def wait_for_session_preview(
        self,
        chat_session_id: str,
        interval: float = 1.0,
        timeout: float = 45.0,
    ) -> dict[str, Any]:
        deadline = time.monotonic() + timeout
        session: dict[str, Any] | None = None
        while time.monotonic() < deadline:
            session = self.get_chat_session(chat_session_id)
            dataset = session.get("dataset") or {}
            if dataset.get("status") in {"ready", "failed"}:
                return session
            time.sleep(interval)
        return session or self.get_chat_session(chat_session_id)

    def fetch_artifact_image(self, image_url: str) -> Image.Image:
        url = image_url if image_url.startswith(("http://", "https://")) else f"{self.base_url}{image_url}"
        response = requests.get(url, headers=self.headers, timeout=self.timeout)
        response.raise_for_status()
        image = Image.open(BytesIO(response.content))
        return image.copy()

    def artifact_url(self, url: str) -> str:
        return url if url.startswith(("http://", "https://")) else f"{self.base_url}{url}"

    def _json(self, response: requests.Response) -> dict[str, Any]:
        try:
            payload = response.json()
        except ValueError as exc:
            raise QueryLensApiError(f"API returned non-JSON response: {response.text[:500]}") from exc
        if response.status_code >= 400:
            detail = payload.get("detail", payload)
            raise QueryLensApiError(f"API request failed ({response.status_code}): {detail}")
        return payload
