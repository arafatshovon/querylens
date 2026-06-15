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
        self.answer_prompts = []
        self.chart_prompts = []

    def answer(self, dataset, job_id, prompt):
        self.answer_calls += 1
        self.answer_prompts.append(prompt)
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
        self.chart_prompts.append(prompt)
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


class FakeContextResolver:
    def __init__(self):
        self.calls = []

    def resolve(self, prompt, history):
        self.calls.append({"prompt": prompt, "history": history})
        resolved = "What is the total sales for South?" if history and prompt == "What about South?" else prompt
        return {
            "original_prompt": prompt,
            "standalone_prompt": resolved,
            "is_follow_up": resolved != prompt,
            "source": "fake",
            "reason": "Resolved from prior sales question." if resolved != prompt else "Already standalone.",
            "history_pair_count": len(history),
            "history_message_ids": [],
            "error": None,
        }


def make_client(tmp_path, fail_lida_visualize=False, context_resolver=None):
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
    app = create_app(
        settings=settings,
        lida_adapter=fake_lida,
        pandasai_adapter=fake_pandasai,
        context_resolver=context_resolver,
    )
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


def test_follow_up_uses_resolved_prompt_and_keeps_original_message(tmp_path):
    resolver = FakeContextResolver()
    client = make_client(tmp_path, context_resolver=resolver)
    dataset_id = upload_csv(client)
    chat_session_id = client.post("/chat-sessions", json={"dataset_id": dataset_id}).json()["chat_session_id"]

    first = client.post(
        f"/chat-sessions/{chat_session_id}/messages",
        json={"prompt": "What is the total sales for North?"},
    )
    assert client.get(f"/jobs/{first.json()['job_id']}").json()["status"] == "succeeded"

    follow_up = client.post(
        f"/chat-sessions/{chat_session_id}/messages",
        json={"prompt": "What about South?"},
    )
    job = client.get(f"/jobs/{follow_up.json()['job_id']}").json()

    assert job["status"] == "succeeded"
    assert job["result"]["original_prompt"] == "What about South?"
    assert job["result"]["resolved_prompt"] == "What is the total sales for South?"
    assert job["result"]["context_resolution"]["is_follow_up"] is True
    assert client.app.state.fake_pandasai.answer_prompts[-1] == "What is the total sales for South?"
    assert resolver.calls[-1]["history"][0]["question"] == "What is the total sales for North?"

    detail = client.get(f"/chat-sessions/{chat_session_id}").json()
    follow_up_message = detail["messages"][-2]
    assert follow_up_message["role"] == "user"
    assert follow_up_message["content"] == "What about South?"
    assert follow_up_message["metadata"]["context_resolution"]["standalone_prompt"] == "What is the total sales for South?"


def test_context_uses_only_latest_three_completed_turns(tmp_path):
    resolver = FakeContextResolver()
    client = make_client(tmp_path, context_resolver=resolver)
    dataset_id = upload_csv(client)
    chat_session_id = client.post("/chat-sessions", json={"dataset_id": dataset_id}).json()["chat_session_id"]

    for number in range(1, 5):
        response = client.post(
            f"/chat-sessions/{chat_session_id}/messages",
            json={"prompt": f"Question {number}"},
        )
        assert client.get(f"/jobs/{response.json()['job_id']}").json()["status"] == "succeeded"

    response = client.post(
        f"/chat-sessions/{chat_session_id}/messages",
        json={"prompt": "Final question"},
    )
    assert client.get(f"/jobs/{response.json()['job_id']}").json()["status"] == "succeeded"

    assert [turn["question"] for turn in resolver.calls[-1]["history"]] == [
        "Question 2",
        "Question 3",
        "Question 4",
    ]
