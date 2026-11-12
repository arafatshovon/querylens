from __future__ import annotations

from datetime import timedelta
from pathlib import Path

import pandas as pd

from app.config import Settings
from app.data_processing import prepare_dataset
from app.dispatcher import dispatch_once
from app.jobs import JobRunner
from app.main import dataset_response
from app.pandasai_adapter import PandasAIAdapter
from app.repository import Repository, utcnow
from app.storage import LocalStorage
from demo_frontend.renderers import job_result_to_chat_text


def make_repo(tmp_path: Path) -> Repository:
    repo = Repository(tmp_path / "querylens.db")
    repo.init_db()
    return repo


def test_prepare_dataset_keeps_only_lightweight_metadata(tmp_path):
    source = tmp_path / "sales.csv"
    pd.DataFrame({"brand": ["A", "B"], "sales": [12, 30], "optional": [None, "x"]}).to_csv(source, index=False)
    settings = Settings(storage_dir=tmp_path / "storage", sample_rows=1, max_lida_rows=1)

    prepared = prepare_dataset(source, "dataset-1", settings)

    assert prepared["row_count"] == 2
    assert prepared["column_count"] == 3
    assert prepared["columns"] == ["brand", "sales", "optional"]
    assert prepared["sample_rows"] == [{"brand": "A", "sales": 12, "optional": None}]
    assert set(prepared).isdisjoint({"null_counts", "cardinality", "inferred_types", "ranges"})
    assert len(pd.read_csv(prepared["prepared_path"])) == 2


def test_prepare_selected_excel_sheet_and_reject_empty_dataset(tmp_path):
    source = tmp_path / "sales.xlsx"
    with pd.ExcelWriter(source) as writer:
        pd.DataFrame({"region": ["North"], "sales": [10]}).to_excel(writer, sheet_name="Sales", index=False)
        pd.DataFrame({"region": ["South"], "sales": [20]}).to_excel(writer, sheet_name="Returns", index=False)
    settings = Settings(storage_dir=tmp_path / "storage")

    prepared = prepare_dataset(source, "dataset-xlsx", settings, sheet_name="Returns")

    assert prepared["selected_sheet"] == "Returns"
    assert prepared["available_sheets"] == ["Sales", "Returns"]
    assert prepared["sample_rows"][0]["region"] == "South"

    empty = tmp_path / "empty.csv"
    empty.write_text("region,sales\n", encoding="utf-8")
    try:
        prepare_dataset(empty, "empty", settings)
    except ValueError as exc:
        assert "no rows" in str(exc).lower()
    else:
        raise AssertionError("Header-only CSV must be rejected as empty data.")


def test_pandasai_reads_full_prepared_csv_and_adds_key_points(tmp_path, monkeypatch):
    settings = Settings(storage_dir=tmp_path / "storage", dataframe_preview_rows=2)
    repo = make_repo(tmp_path)
    storage = LocalStorage(settings)
    prepared = tmp_path / "data.csv"
    prepared.write_text("region,sales\nNorth,4\nSouth,7\n", encoding="utf-8")
    dataset = {"id": "dataset-1", "owner_id": "u", "workspace_id": "w", "prepared_path": str(prepared), "lida_path": "sample.csv"}
    repo.create_job({"id": "job-1", "owner_id": "u", "workspace_id": "w", "job_type": "chat_qa"})
    adapter = PandasAIAdapter(settings, storage, repo)
    captured = {}

    def fake_chat(path, prompt):
        captured["path"] = path
        captured["prompt"] = prompt
        return pd.DataFrame({"region": ["South", "North", "West"], "sales": [7, 4, 1]}), "generated-code"

    monkeypatch.setattr(adapter, "_chat", fake_chat)
    monkeypatch.setattr(adapter, "_summarize_dataframe", lambda prompt, preview: ["South leads in this result."])

    result = adapter.answer(dataset, "job-1", "Rank sales by region")

    assert captured["path"] == str(prepared)
    assert result["answer_type"] == "dataframe"
    assert result["dataframe_preview"]["row_count"] == 3
    assert len(result["dataframe_preview"]["rows"]) == 2
    assert result["key_points"] == ["South leads in this result."]
    assert result["artifacts"][0]["artifact_type"] == "csv"


def test_key_point_failure_keeps_dataframe_answer_and_adds_warning(tmp_path, monkeypatch):
    settings = Settings(storage_dir=tmp_path / "storage", dataframe_preview_rows=2)
    repo = make_repo(tmp_path)
    adapter = PandasAIAdapter(settings, LocalStorage(settings), repo)
    dataset = {"id": "dataset-1", "owner_id": "u", "workspace_id": "w", "prepared_path": "full.csv"}
    repo.create_job({"id": "job-1", "owner_id": "u", "workspace_id": "w", "job_type": "chat_qa"})
    monkeypatch.setattr(adapter, "_chat", lambda path, prompt: (pd.DataFrame({"sales": [10]}), "code"))

    def fail_summary(prompt, preview):
        raise TimeoutError("summary timed out")

    monkeypatch.setattr(adapter, "_summarize_dataframe", fail_summary)

    result = adapter.answer(dataset, "job-1", "Show sales")

    assert result["answer_type"] == "dataframe"
    assert result["dataframe_preview"]["rows"] == [{"sales": 10}]
    assert result["key_points"] == []
    assert any("Could not generate dataframe key points" in warning for warning in result["warnings"])


def test_dataframe_renderer_shows_key_points():
    job = {
        "status": "succeeded",
        "result": {
            "answer_type": "dataframe",
            "answer_text": "Returned a dataframe.",
            "key_points": ["South has the highest sales."],
        },
    }

    rendered = job_result_to_chat_text(job)

    assert "Returned a dataframe." in rendered
    assert "South has the highest sales." in rendered


def test_existing_profile_rows_remain_compatible_with_light_dataset_response():
    now = utcnow()
    dataset = {
        "id": "dataset-old", "filename": "old.csv", "status": "ready", "summary_status": None,
        "row_count": 1, "column_count": 1,
        "columns_json": '[{"name":"sales","dtype":"int64","null_count":0}]',
        "sample_rows_json": "[]", "available_sheets_json": "[]", "selected_sheet": None,
        "error": None, "created_at": now, "updated_at": now,
    }

    response = dataset_response(dataset)

    assert response.columns == ["sales"]


def test_lida_failure_keeps_pandasai_answer_and_marks_warning(tmp_path):
    repo = make_repo(tmp_path)
    settings = Settings(storage_dir=tmp_path / "storage", context_history_pairs=3)
    prepared = tmp_path / "data.csv"
    prepared.write_text("region,sales\nNorth,10\nSouth,20\n", encoding="utf-8")
    lida_input = tmp_path / "lida.csv"
    lida_input.write_text("region,sales\nNorth,10\nSouth,20\n", encoding="utf-8")
    repo.create_dataset({
        "id": "dataset-1", "owner_id": "u", "workspace_id": "w", "filename": "sales.csv",
        "original_path": str(prepared), "prepared_path": str(prepared), "lida_path": str(lida_input), "status": "ready",
    })
    repo.create_chat_session({
        "id": "session-1", "owner_id": "u", "workspace_id": "w", "dataset_id": "dataset-1", "title": "Sales",
    })
    session = repo.get_chat_session("session-1")
    job = repo.create_chat_job(session, "Plot sales by region", None, "user-1", "job-1")

    class FakePandasAI:
        def answer(self, dataset, job_id, prompt):
            return {"answer_engine": "pandasai", "answer_type": "string", "answer_text": "South leads with 20.",
                    "dataframe_preview": None, "key_points": [], "artifacts": [], "charts": [], "warnings": []}

    class FakeLida:
        def summarize(self, path):
            return {"dataset_description": "Sales by region"}

        def visualize(self, *args, **kwargs):
            raise RuntimeError("chart provider unavailable")

    class FakeResolver:
        def resolve(self, prompt, history):
            return {"original_prompt": prompt, "standalone_prompt": prompt, "is_follow_up": False,
                    "source": "test", "reason": "standalone", "history_pair_count": len(history), "error": None}

    runner = JobRunner(settings, repo, FakeLida(), FakePandasAI(), FakeResolver())
    runner.answer_chat_message_with_pipeline(job["id"], "Plot sales by region", None)

    completed = repo.get_job(job["id"])
    from app.repository import from_json
    result = from_json(completed["result_json"], {})
    assert completed["status"] == "succeeded"
    assert result["answer_text"] == "South leads with 20."
    assert any("LIDA chart generation failed" in warning for warning in result["warnings"])


def test_chat_job_and_outbox_are_atomic_and_redelivery_is_claimed_once(tmp_path):
    repo = make_repo(tmp_path)
    repo.create_dataset({
        "id": "dataset-1", "owner_id": "u", "workspace_id": "w",
        "filename": "sales.csv", "original_path": str(tmp_path / "sales.csv"), "status": "ready",
    })
    repo.create_chat_session({
        "id": "session-1", "owner_id": "u", "workspace_id": "w",
        "dataset_id": "dataset-1", "title": "Sales",
    })
    session = repo.get_chat_session("session-1")

    job = repo.create_chat_job(session, "Total sales?", None, "message-1", "job-1")

    assert job["status"] == "queued"
    assert repo.get_chat_message("message-1")["job_id"] == "job-1"
    assert repo.claim_outbox()["job_id"] == "job-1"
    repo.mark_outbox_published("job-1")
    assert repo.claim_job("job-1", lease_seconds=60) is True
    assert repo.claim_job("job-1", lease_seconds=60) is False

    repo.update_job("job-1", lease_expires_at=utcnow() - timedelta(seconds=1))
    assert repo.recover_expired_jobs() == 1
    assert repo.claim_outbox()["job_id"] == "job-1"


def test_init_db_adds_dispatch_fields_to_existing_outbox_table(tmp_path):
    from sqlalchemy import create_engine, inspect

    database = tmp_path / "legacy.db"
    engine = create_engine(f"sqlite:///{database}")
    with engine.begin() as connection:
        connection.exec_driver_sql(
            "CREATE TABLE dispatch_outbox (job_id VARCHAR PRIMARY KEY, created_at TIMESTAMP)"
        )
    engine.dispose()

    repo = Repository(database)
    repo.init_db()

    columns = {column["name"] for column in inspect(repo.engine).get_columns("dispatch_outbox")}
    assert {
        "next_delivery_at", "dispatched_at", "updated_at", "locked_until", "published_at", "attempts",
    }.issubset(columns)


def test_job_enqueue_supports_legacy_outbox_not_null_columns(tmp_path):
    from sqlalchemy import create_engine

    database = tmp_path / "legacy-outbox.db"
    engine = create_engine(f"sqlite:///{database}")
    with engine.begin() as connection:
        connection.exec_driver_sql(
            "CREATE TABLE dispatch_outbox ("
            "job_id VARCHAR PRIMARY KEY, next_delivery_at TIMESTAMP NOT NULL, "
            "attempts INTEGER NOT NULL DEFAULT 0, dispatched_at TIMESTAMP NULL, "
            "created_at TIMESTAMP NOT NULL, updated_at TIMESTAMP NOT NULL)"
        )
    engine.dispose()

    repo = Repository(database)
    repo.init_db()
    job = repo.create_job({
        "id": "job-legacy-outbox", "owner_id": "u", "workspace_id": "w",
        "job_type": "profile_dataset",
    })

    assert job["id"] == "job-legacy-outbox"
    assert repo.claim_outbox()["job_id"] == "job-legacy-outbox"


def test_dispatcher_publishes_only_job_id_and_marks_outbox(monkeypatch, tmp_path):
    repo = make_repo(tmp_path)
    repo.create_job({
        "id": "job-queue", "owner_id": "u", "workspace_id": "w", "job_type": "chat_qa",
        "request_json": {"prompt": "private question"},
    })
    published = {}

    def fake_send_task(name, **kwargs):
        published["name"] = name
        published.update(kwargs)

    monkeypatch.setattr("app.dispatcher.celery_app.send_task", fake_send_task)

    assert dispatch_once(repo) is True
    assert published == {
        "name": "querylens.execute_job", "args": ["job-queue"],
        "task_id": "job-queue", "queue": "querylens.jobs",
    }
    assert repo.claim_outbox() is None


def test_job_request_json_round_trips_as_structured_payload(tmp_path):
    repo = make_repo(tmp_path)
    request = {"prompt": "summarize sales", "library": "seaborn"}

    job = repo.create_job({
        "id": "job-json", "owner_id": "u", "workspace_id": "w",
        "job_type": "chat_qa", "request_json": request,
    })

    assert job["request_json"] == request


def test_dispatcher_backs_off_after_redis_publish_failure(monkeypatch, tmp_path):
    repo = make_repo(tmp_path)
    repo.create_job({
        "id": "job-fail", "owner_id": "u", "workspace_id": "w", "job_type": "chat_qa",
    })

    def fail_send_task(*args, **kwargs):
        raise ConnectionError("Redis is unavailable")

    monkeypatch.setattr("app.dispatcher.celery_app.send_task", fail_send_task)

    assert dispatch_once(repo) is True
    assert repo.claim_outbox() is None


def test_duplicate_assistant_message_and_artifact_ids_are_idempotent(tmp_path):
    repo = make_repo(tmp_path)
    repo.create_dataset({
        "id": "dataset-1", "owner_id": "u", "workspace_id": "w",
        "filename": "sales.csv", "original_path": str(tmp_path / "sales.csv"), "status": "ready",
    })
    repo.create_chat_session({
        "id": "session-1", "owner_id": "u", "workspace_id": "w",
        "dataset_id": "dataset-1", "title": "Sales",
    })
    session = repo.get_chat_session("session-1")
    repo.create_chat_job(session, "Total sales?", None, "user-1", "job-1")
    repo.create_chat_message({
        "id": "assistant-stable", "chat_session_id": "session-1", "owner_id": "u",
        "workspace_id": "w", "role": "assistant", "content": "Answer one", "job_id": "job-1",
    })
    repo.create_chat_message({
        "id": "assistant-stable", "chat_session_id": "session-1", "owner_id": "u",
        "workspace_id": "w", "role": "assistant", "content": "Answer final", "job_id": "job-1",
    })
    artifact = {
        "id": "artifact-stable", "dataset_id": "dataset-1", "job_id": "job-1",
        "owner_id": "u", "workspace_id": "w", "path": str(tmp_path / "chart.png"),
        "mime_type": "image/png", "metadata_json": "{}",
    }
    repo.create_artifact(artifact)
    repo.create_artifact(artifact)

    messages = repo.list_chat_messages("session-1")
    assert [message["role"] for message in messages].count("assistant") == 1
    assert repo.get_chat_message("assistant-stable")["content"] == "Answer final"
    assert repo.get_artifact("artifact-stable")["id"] == "artifact-stable"

