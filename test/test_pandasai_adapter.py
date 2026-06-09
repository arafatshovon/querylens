from pathlib import Path

import pandas as pd

from app.config import Settings
from app.pandasai_adapter import PandasAIAdapter
from app.repository import Repository
from app.storage import LocalStorage


PNG_BYTES = (
    b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01"
    b"\x00\x00\x00\x01\x08\x02\x00\x00\x00\x90wS\xde\x00"
    b"\x00\x00\x0cIDATx\x9cc\xf8\xff\xff?\x00\x05\xfe"
    b"\x02\xfeA\xe2!\xbc\x00\x00\x00\x00IEND\xaeB`\x82"
)


class StringResponse:
    def __init__(self, value):
        self.value = value
        self.last_code_executed = "print('string')"


class NumberResponse:
    def __init__(self, value):
        self.value = value


class DataFrameResponse:
    def __init__(self, value):
        self.value = value


class ChartResponse:
    def __init__(self, value):
        self.value = value


def make_adapter(tmp_path):
    settings = Settings(
        storage_dir=tmp_path / "storage",
        sqlite_path=tmp_path / "storage" / "querylens.db",
        database_url=f"sqlite:///{tmp_path / 'storage' / 'querylens.db'}",
        dataframe_preview_rows=1,
    )
    repo = Repository(settings.database_url)
    repo.init_db()
    storage = LocalStorage(settings)
    adapter = PandasAIAdapter(settings, storage, repo)
    dataset = {
        "id": "dataset-1",
        "owner_id": "local-user",
        "workspace_id": "local-workspace",
        "original_path": str(tmp_path / "storage" / "datasets" / "dataset-1" / "original" / "sales.csv"),
    }
    Path(dataset["original_path"]).parent.mkdir(parents=True, exist_ok=True)
    Path(dataset["original_path"]).write_text("region,sales\nNorth,10\n")
    repo.create_job(
        {
            "id": "job-1",
            "dataset_id": dataset["id"],
            "owner_id": dataset["owner_id"],
            "workspace_id": dataset["workspace_id"],
            "job_type": "test",
        }
    )
    return adapter, dataset


def test_normalizes_string_response(tmp_path):
    adapter, dataset = make_adapter(tmp_path)

    result = adapter._normalize_response(dataset, "job-1", StringResponse("Total sales are 25."), "code", "prompt")

    assert result["answer_type"] == "string"
    assert result["answer_text"] == "Total sales are 25."
    assert result["pandasai_code"] == "code"


def test_normalizes_number_response(tmp_path):
    adapter, dataset = make_adapter(tmp_path)

    result = adapter._normalize_response(dataset, "job-1", NumberResponse(25), None, "prompt")

    assert result["answer_type"] == "number"
    assert result["answer_text"] == "25"
    assert result["number"] == 25


def test_normalizes_dataframe_response_and_saves_csv_artifact(tmp_path):
    adapter, dataset = make_adapter(tmp_path)
    dataframe = pd.DataFrame({"region": ["North", "South"], "sales": [10, 15]})

    result = adapter._normalize_response(dataset, "job-1", DataFrameResponse(dataframe), None, "prompt")

    assert result["answer_type"] == "dataframe"
    assert result["dataframe_preview"]["preview_row_count"] == 1
    assert result["artifacts"][0]["artifact_type"] == "csv"


def test_normalizes_chart_response_and_saves_chart_artifact(tmp_path):
    adapter, dataset = make_adapter(tmp_path)
    source = tmp_path / "chart.png"
    source.write_bytes(PNG_BYTES)

    result = adapter._normalize_response(dataset, "job-1", ChartResponse(str(source)), None, "prompt")

    assert result["answer_type"] == "chart"
    assert result["charts"][0]["image_url"].startswith("/artifacts/")
    assert result["artifacts"][0]["artifact_type"] == "chart"
