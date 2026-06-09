from pathlib import Path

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
    def __init__(self, fail_visualize=False):
        self.summarize_calls = 0
        self.fail_visualize = fail_visualize

    def summarize(self, data_path: Path):
        self.summarize_calls += 1
        return {
            "name": "sales",
            "file_name": Path(data_path).name,
            "dataset_description": "Sales test data",
            "field_names": ["region", "sales"],
            "fields": [{"column": "sales", "properties": {"dtype": "number"}}],
        }

    def visualize(self, dataset, job_id, summary, prompt, library=None):
        if self.fail_visualize:
            raise RuntimeError("lida failed")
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
            "goal": {"question": prompt, "visualization": "bar chart", "rationale": "comparison"},
            "goal_source": "llm",
            "goal_error": None,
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


class FakePandasAIAdapter:
    def __init__(self):
        self.answer_calls = 0
        self.chart_calls = 0

    def answer(self, dataset, job_id, prompt):
        self.answer_calls += 1
        return {
            "answer_engine": "pandasai",
            "answer_type": "string",
            "answer_text": f"Answer: {prompt}",
            "dataframe_preview": None,
            "artifacts": [],
            "charts": [],
            "pandasai_code": "print('answer')",
            "warnings": [],
        }

    def chart(self, dataset, job_id, prompt):
        self.chart_calls += 1
        artifact_dir = Path(dataset["original_path"]).parents[1] / ".." / ".." / "artifacts" / dataset["id"] / job_id
        artifact_dir = artifact_dir.resolve()
        artifact_dir.mkdir(parents=True, exist_ok=True)
        artifact_path = artifact_dir / "pandasai-chart.png"
        artifact_path.write_bytes(PNG_BYTES)
        artifact_id = "pandasai-artifact-" + job_id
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
            "charts": [{"artifact_id": artifact_id, "image_url": f"/artifacts/{artifact_id}", "chart_engine": "pandasai"}],
            "artifacts": [{"artifact_id": artifact_id, "image_url": f"/artifacts/{artifact_id}", "chart_engine": "pandasai"}],
            "warnings": ["fake pandasai chart fallback"],
            "pandasai_code": "print('chart')",
        }


def make_client(tmp_path, fail_lida_visualize=False):
    settings = Settings(
        storage_dir=tmp_path / "storage",
        sqlite_path=tmp_path / "storage" / "querylens.db",
        database_url=f"sqlite:///{tmp_path / 'storage' / 'querylens.db'}",
        max_upload_bytes=1024 * 1024,
        sample_rows=3,
        max_lida_rows=10,
    )
    fake_lida = FakeLidaAdapter(fail_visualize=fail_lida_visualize)
    fake_pandasai = FakePandasAIAdapter()
    app = create_app(settings=settings, lida_adapter=fake_lida, pandasai_adapter=fake_pandasai)
    fake_lida.repo = app.state.repo
    fake_pandasai.repo = app.state.repo
    app.state.fake_lida = fake_lida
    app.state.fake_pandasai = fake_pandasai
    return TestClient(app)


def upload_csv(client: TestClient):
    response = client.post(
        "/datasets/upload",
        files={"file": ("sales.csv", b"region,sales\nNorth,10\nSouth,15\n", "text/csv")},
    )
    assert response.status_code == 202
    return response.json()["dataset_id"]


def test_chat_session_message_job_and_artifacts(tmp_path):
    client = make_client(tmp_path)
    dataset_id = upload_csv(client)

    session_response = client.post("/chat-sessions", json={"dataset_id": dataset_id, "title": "Sales chat"})
    assert session_response.status_code == 201
    chat_session_id = session_response.json()["chat_session_id"]

    message_response = client.post(
        f"/chat-sessions/{chat_session_id}/messages",
        json={"prompt": "Show sales by region"},
    )
    assert message_response.status_code == 202
    job = client.get(f"/jobs/{message_response.json()['job_id']}").json()
    assert job["status"] == "succeeded"
    assert job["result"]["assistant_message_id"]
    assert job["result"]["answer_engine"] == "pandasai"
    assert job["result"]["needs_visualization"] is True
    assert job["result"]["answer_text"] == "Answer: Show sales by region"
    assert client.app.state.fake_pandasai.answer_calls == 1

    detail = client.get(f"/chat-sessions/{chat_session_id}").json()
    assert detail["title"] == "Sales chat"
    assert len(detail["messages"]) == 2
    assert detail["messages"][0]["role"] == "user"
    assert detail["messages"][0]["job_id"] == job["job_id"]
    assert detail["messages"][1]["role"] == "assistant"
    assert detail["messages"][1]["artifacts"][0]["image_url"].startswith("/artifacts/")

    artifact_response = client.get(detail["messages"][1]["artifacts"][0]["image_url"])
    assert artifact_response.status_code == 200
    assert artifact_response.headers["content-type"] == "image/png"


def test_chat_data_only_prompt_skips_lida_chart(tmp_path):
    client = make_client(tmp_path)
    dataset_id = upload_csv(client)
    chat_session_id = client.post("/chat-sessions", json={"dataset_id": dataset_id}).json()["chat_session_id"]

    message_response = client.post(
        f"/chat-sessions/{chat_session_id}/messages",
        json={"prompt": "What is the total sales?"},
    )

    assert message_response.status_code == 202
    job = client.get(f"/jobs/{message_response.json()['job_id']}").json()
    assert job["status"] == "succeeded"
    assert job["result"]["needs_visualization"] is False
    assert job["result"]["charts"] == []
    assert client.app.state.fake_pandasai.answer_calls == 1
    assert client.app.state.fake_lida.summarize_calls == 0


def test_chat_visualization_uses_pandasai_chart_fallback_when_lida_fails(tmp_path):
    client = make_client(tmp_path, fail_lida_visualize=True)
    dataset_id = upload_csv(client)
    chat_session_id = client.post("/chat-sessions", json={"dataset_id": dataset_id}).json()["chat_session_id"]

    message_response = client.post(
        f"/chat-sessions/{chat_session_id}/messages",
        json={"prompt": "Show sales by region"},
    )

    assert message_response.status_code == 202
    job = client.get(f"/jobs/{message_response.json()['job_id']}").json()
    assert job["status"] == "succeeded"
    assert job["result"]["needs_visualization"] is True
    assert job["result"]["charts"][0]["chart_engine"] == "pandasai"
    assert job["result"]["warnings"]
    assert client.app.state.fake_pandasai.chart_calls == 1


def test_chat_session_owner_isolation(tmp_path):
    client = make_client(tmp_path)
    dataset_id = upload_csv(client)
    session = client.post("/chat-sessions", json={"dataset_id": dataset_id}).json()

    response = client.get(
        f"/chat-sessions/{session['chat_session_id']}",
        headers={"X-User-Id": "other-user"},
    )

    assert response.status_code == 404
