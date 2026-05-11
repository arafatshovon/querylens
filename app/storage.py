from __future__ import annotations

import shutil
from pathlib import Path
from uuid import uuid4

from fastapi import HTTPException, UploadFile, status

from .config import Settings


ALLOWED_EXTENSIONS = {".csv", ".xlsx", ".xls"}


class LocalStorage:
    def __init__(self, settings: Settings):
        self.settings = settings
        self.root = settings.storage_dir
        self.root.mkdir(parents=True, exist_ok=True)

    def dataset_dir(self, dataset_id: str) -> Path:
        path = self.root / "datasets" / dataset_id
        path.mkdir(parents=True, exist_ok=True)
        return path

    def artifact_dir(self, dataset_id: str, job_id: str) -> Path:
        path = self.root / "artifacts" / dataset_id / job_id
        path.mkdir(parents=True, exist_ok=True)
        return path

    async def save_upload(self, upload: UploadFile, dataset_id: str) -> Path:
        filename = Path(upload.filename or "").name
        extension = Path(filename).suffix.lower()
        if extension not in ALLOWED_EXTENSIONS:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Unsupported file type '{extension}'. Upload CSV, XLSX, or XLS.",
            )

        original_dir = self.dataset_dir(dataset_id) / "original"
        original_dir.mkdir(parents=True, exist_ok=True)
        destination = original_dir / filename
        total = 0
        with destination.open("wb") as output:
            while chunk := await upload.read(1024 * 1024):
                total += len(chunk)
                if total > self.settings.max_upload_bytes:
                    destination.unlink(missing_ok=True)
                    raise HTTPException(
                        status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
                        detail="Uploaded file exceeds the configured size limit.",
                    )
                output.write(chunk)

        if total == 0:
            destination.unlink(missing_ok=True)
            raise HTTPException(status_code=400, detail="Uploaded file is empty.")
        return destination

    def copy_query_result(self, source: Path, dataset_id: str) -> Path:
        prepared_dir = self.dataset_dir(dataset_id) / "original"
        prepared_dir.mkdir(parents=True, exist_ok=True)
        destination = prepared_dir / f"{uuid4().hex}{source.suffix}"
        shutil.copyfile(source, destination)
        return destination

