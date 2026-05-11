from pathlib import Path
from io import BytesIO

import pandas as pd
from fastapi.testclient import TestClient

from app.config import Settings
from app.main import create_app


PNG_BYTES = (
    b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01"
    b"\x00\x00\x00\x01\x08\x02\x00\x00\x00\x90wS\xde\x00"
    b"\x00\x00\x0cIDATx\x9cc\xf8\xff\xff?\x00\x05\xfe"
    b"\x02\xfeA\xe2!\xbc\x00\x00\x00\x00IEND\xaeB`\x82"
)


class FakeLidaAdapter:
    def summarize(self, data_path: Path):
        return {"fields": [{"column": "sales"}], "source": str(data_path)}

    def goals(self, summary, n: int):
        return [
            {
                "question": f"Goal {index}",
                "visualization": "Bar chart",
                "rationale": "Useful comparison",
            }
            for index in range(1, n + 1)
        ]

    def visualize(self, dataset, job_id, summary, prompt, library=None):
        artifact_dir = Path(dataset["original_path"]).parents[1] / ".." / ".." / "artifacts" / dataset["id"] / job_id
        artifact_dir = artifact_dir.resolve()
        artifact_dir.mkdir(parents=True, exist_ok=True)
        artifact_path = artifact_dir / "chart-1.png"
        artifact_path.write_bytes(PNG_BYTES)

        artifact_id = "artifact-" + job_id
        self.repo.create_artifact(
            {
                "id": artifact_id,
                "dataset_id": dataset["id"],
                "job_id": job_id,
                "owner_id": dataset["owner_id"],
                "workspace_id": dataset["workspace_id"],
                "path": str(artifact_path),
                "mime_type": "image/png",
                "metadata_json": "{}",
            }
        )
        return {
            "prompt": prompt,
            "charts": [
                {
                    "artifact_id": artifact_id,
                    "image_url": f"/artifacts/{artifact_id}",
                    "format": "png",
                    "title": prompt,
                    "generated_code": "print('fake')",
                    "warnings": [],
                }
            ],
        }


def make_client(tmp_path):
    settings = Settings(
        storage_dir=tmp_path / "storage",
        sqlite_path=tmp_path / "storage" / "querylens.db",
        max_upload_bytes=1024 * 1024,
        sample_rows=3,
        max_lida_rows=10,
    )
    fake_lida = FakeLidaAdapter()
    app = create_app(settings=settings, lida_adapter=fake_lida)
    fake_lida.repo = app.state.repo
    return TestClient(app)


def upload_csv(client: TestClient):
    response = client.post(
        "/datasets/upload",
        files={"file": ("sales.csv", b"region,sales\nNorth,10\nSouth,15\n", "text/csv")},
    )
    assert response.status_code == 202
    return response.json()["dataset_id"], response.json()["profile_job_id"]


def test_upload_profiles_csv_dataset(tmp_path):
    client = make_client(tmp_path)
    dataset_id, profile_job_id = upload_csv(client)

    job = client.get(f"/jobs/{profile_job_id}").json()
    assert job["status"] == "succeeded"

    dataset = client.get(f"/datasets/{dataset_id}").json()
    assert dataset["status"] == "ready"
    assert dataset["row_count"] == 2
    assert dataset["column_count"] == 2
    assert [column["name"] for column in dataset["columns"]] == ["region", "sales"]
    assert dataset["sample_rows"][0]["region"] == "North"


def test_rejects_invalid_upload_type(tmp_path):
    client = make_client(tmp_path)
    response = client.post(
        "/datasets/upload",
        files={"file": ("notes.txt", b"hello", "text/plain")},
    )
    assert response.status_code == 400


def test_upload_profiles_selected_excel_sheet(tmp_path):
    client = make_client(tmp_path)
    workbook = BytesIO()
    with pd.ExcelWriter(workbook, engine="openpyxl") as writer:
        pd.DataFrame({"region": ["North"], "sales": [10]}).to_excel(writer, sheet_name="First", index=False)
        pd.DataFrame({"brand": ["A"], "growth": [0.2]}).to_excel(writer, sheet_name="Second", index=False)
    workbook.seek(0)

    response = client.post(
        "/datasets/upload",
        data={"sheet_name": "Second"},
        files={
            "file": (
                "sales.xlsx",
                workbook.getvalue(),
                "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            )
        },
    )

    assert response.status_code == 202
    dataset = client.get(f"/datasets/{response.json()['dataset_id']}").json()
    assert dataset["status"] == "ready"
    assert dataset["available_sheets"] == ["First", "Second"]
    assert dataset["selected_sheet"] == "Second"
    assert [column["name"] for column in dataset["columns"]] == ["brand", "growth"]


def test_summary_goals_and_visualization_jobs(tmp_path):
    client = make_client(tmp_path)
    dataset_id, _ = upload_csv(client)

    summary_response = client.post(f"/datasets/{dataset_id}/summary")
    assert summary_response.status_code == 202
    summary_job = client.get(f"/jobs/{summary_response.json()['job_id']}").json()
    assert summary_job["status"] == "succeeded"
    assert summary_job["result"]["summary"]["fields"][0]["column"] == "sales"

    goals_response = client.post(f"/datasets/{dataset_id}/goals", json={"n": 2})
    assert goals_response.status_code == 202
    goals_job = client.get(f"/jobs/{goals_response.json()['job_id']}").json()
    assert goals_job["status"] == "succeeded"
    assert len(goals_job["result"]["goals"]) == 2

    chart_response = client.post(
        f"/datasets/{dataset_id}/visualizations",
        json={"prompt": "Show sales by region"},
    )
    assert chart_response.status_code == 202
    chart_job = client.get(f"/jobs/{chart_response.json()['job_id']}").json()
    assert chart_job["status"] == "succeeded"
    chart = chart_job["result"]["charts"][0]
    assert chart["image_url"].startswith("/artifacts/")

    artifact_response = client.get(chart["image_url"])
    assert artifact_response.status_code == 200
    assert artifact_response.headers["content-type"] == "image/png"
