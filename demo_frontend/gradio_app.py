from __future__ import annotations

import os
from pathlib import Path
from typing import Any

import gradio as gr
import pandas as pd

from demo_frontend.api_client import QueryLensApiClient, QueryLensApiError
from demo_frontend.renderers import (
    ChatHistory,
    assistant_chat_content,
    dataset_info_to_markdown,
    dataset_preview_to_df,
    job_result_to_artifact_links,
    job_result_to_chat_text,
    messages_to_chat_history,
)


DEFAULT_API_BASE_URL = os.getenv("QUERYLENS_API_BASE_URL", "http://127.0.0.1:8000")
PUBLIC_API_BASE_URL = os.getenv("QUERYLENS_PUBLIC_API_BASE_URL", "http://127.0.0.1:8000")


def _client(api_base_url: str) -> QueryLensApiClient:
    return QueryLensApiClient(api_base_url or DEFAULT_API_BASE_URL)


def _file_path(file_value: Any) -> str:
    if file_value is None:
        raise QueryLensApiError("Please upload a CSV or Excel file first.")
    if isinstance(file_value, (str, Path)):
        return str(file_value)
    name = getattr(file_value, "name", None)
    if name:
        return str(name)
    raise QueryLensApiError("Could not read the uploaded file path.")


def _fetch_chart_images(client: QueryLensApiClient, charts: list[dict[str, Any]]) -> list[tuple[Any, str | None]]:
    images = []
    for chart in charts:
        url = chart.get("image_url") or chart.get("url")
        if not url:
            continue
        try:
            images.append((client.fetch_artifact_image(url), chart.get("title")))
        except Exception:
            continue
    return images


def _job_result_to_chat_content(job: dict[str, Any], client: QueryLensApiClient) -> Any:
    result = job.get("result") or {}
    text = job_result_to_chat_text(job)
    if job.get("status") != "succeeded":
        return text
    return assistant_chat_content(
        text,
        dataframe_preview=result.get("dataframe_preview"),
        chart_images=_fetch_chart_images(client, result.get("charts") or []),
        download_links=job_result_to_artifact_links(result, PUBLIC_API_BASE_URL),
    )


def _persisted_message_to_chat_content(message: dict[str, Any], client: QueryLensApiClient) -> Any:
    metadata = message.get("metadata") or {}
    answer = metadata.get("answer") or {}
    artifacts = message.get("artifacts") or []
    chart_artifacts = [
        artifact for artifact in artifacts
        if artifact.get("artifact_type") == "chart" or str(artifact.get("mime_type", "")).startswith("image/")
    ]
    links = job_result_to_artifact_links({"artifacts": artifacts}, PUBLIC_API_BASE_URL)
    return assistant_chat_content(
        str(message.get("content") or ""),
        dataframe_preview=answer.get("dataframe_preview"),
        chart_images=_fetch_chart_images(client, chart_artifacts),
        download_links=links,
    )


def handle_upload(file_value: Any, api_base_url: str):
    try:
        client = _client(api_base_url)
        upload = client.upload_dataset(_file_path(file_value))
        dataset_id = upload["dataset_id"]
        session = client.create_chat_session(dataset_id, title="Test")
        chat_session_id = session["chat_session_id"]
        session = client.wait_for_session_preview(chat_session_id)
        dataset = session.get("dataset") or {}
        history = messages_to_chat_history(
            session.get("messages"),
            assistant_content=lambda message: _persisted_message_to_chat_content(message, client),
        )
        info = dataset_info_to_markdown(session)
        if dataset.get("status") != "ready":
            info += "\n\nDataset preview is not ready yet. You can still ask a question; the backend will profile inline if needed."
        return (
            info,
            dataset_preview_to_df(dataset),
            history,
            dataset_id,
            chat_session_id,
            history,
            gr.update(interactive=True),
        )
    except Exception as exc:
        return (
            f"### Upload failed\n{exc}",
            pd.DataFrame(),
            [],
            None,
            None,
            [],
            gr.update(interactive=False),
        )


def handle_send(prompt: str, dataset_id: str | None, chat_session_id: str | None, history: ChatHistory, api_base_url: str):
    history = list(history or [])
    prompt = (prompt or "").strip()
    if not dataset_id or not chat_session_id:
        history.append({"role": "assistant", "content": "Upload a dataset before asking a question."})
        yield "", history, history
        return
    if len(prompt) < 3:
        history.append({"role": "assistant", "content": "Please enter a question with at least 3 characters."})
        yield prompt, history, history
        return

    history.append({"role": "user", "content": prompt})
    history.append({"role": "assistant", "content": "Processing..."})
    yield "", history, history

    try:
        client = _client(api_base_url)
        job = client.create_chat_message(chat_session_id, prompt)
        job = client.poll_job(job["job_id"])
        result = job.get("result") or {}
        history[-1] = {"role": "assistant", "content": _job_result_to_chat_content(job, client)}
        yield (
            "",
            history,
            history,
        )
    except Exception as exc:
        history[-1] = {"role": "assistant", "content": f"Failed to generate answer.\n\nError: {exc}"}
        yield "", history, history


def build_ui() -> gr.Blocks:
    with gr.Blocks(title="QueryLens Demo") as demo:
        dataset_id_state = gr.State(None)
        chat_session_id_state = gr.State(None)
        chat_history_state = gr.State([])
        api_base_url_state = gr.State(DEFAULT_API_BASE_URL)

        gr.Markdown("# QueryLens Demo")
        with gr.Row():
            upload = gr.File(label="Upload CSV or Excel", file_types=[".csv", ".xlsx", ".xls"])
            with gr.Column():
                gr.Button("Connect to Database", interactive=False)
                gr.Markdown("Database connection coming soon.")

        dataset_info = gr.Markdown("Upload a CSV or Excel file to start.")
        dataset_preview = gr.Dataframe(label="Dataset Preview", interactive=False, wrap=True)

        chatbot = gr.Chatbot(label="Chat", height=600, layout="bubble")
        with gr.Row():
            prompt = gr.Textbox(label="Question", placeholder="Ask a question about the uploaded dataset", scale=5)
            send = gr.Button("Send", interactive=False, scale=1)

        upload.change(
            handle_upload,
            inputs=[upload, api_base_url_state],
            outputs=[
                dataset_info,
                dataset_preview,
                chatbot,
                dataset_id_state,
                chat_session_id_state,
                chat_history_state,
                send,
            ],
        )
        prompt.submit(
            handle_send,
            inputs=[prompt, dataset_id_state, chat_session_id_state, chat_history_state, api_base_url_state],
            outputs=[prompt, chatbot, chat_history_state],
        )
        send.click(
            handle_send,
            inputs=[prompt, dataset_id_state, chat_session_id_state, chat_history_state, api_base_url_state],
            outputs=[prompt, chatbot, chat_history_state],
        )

    return demo


if __name__ == "__main__":
    port = int(os.getenv("GRADIO_SERVER_PORT", "7860"))
    build_ui().launch(server_name="0.0.0.0", server_port=port)
