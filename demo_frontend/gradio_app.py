from __future__ import annotations

import copy
import os
from pathlib import Path
from typing import Any

import gradio as gr
import pandas as pd

from demo_frontend.api_client import QueryLensApiClient, QueryLensApiError
from demo_frontend.renderers import (
    ChatHistory,
    dataset_info_to_markdown,
    dataset_preview_to_df,
    job_result_to_chat_history_item,
    messages_to_chat_history,
)


DEFAULT_API_BASE_URL = os.getenv("QUERYLENS_API_BASE_URL", "http://127.0.0.1:8000")
PUBLIC_API_BASE_URL = os.getenv("QUERYLENS_PUBLIC_API_BASE_URL", "http://127.0.0.1:8000")
CHAT_FULLSCREEN_JS = """() => {
    if (window.queryLensFullscreenListener) return;
    window.queryLensFullscreenListener = true;
    document.addEventListener("click", async (event) => {
        const action = event.target.closest("a");
        if (!action || !action.textContent.includes("View full size")) return;
        const imageLink = action.previousElementSibling?.previousElementSibling;
        const image = imageLink?.querySelector("img");
        if (!image) return;
        event.preventDefault();
        try {
            if (document.fullscreenElement) await document.exitFullscreen();
            else await image.requestFullscreen();
        } catch {
            window.open(image.src, "_blank", "noopener");
        }
    });
}"""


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


def _render_chat_history(history: ChatHistory) -> ChatHistory:
    # Chatbot messages are Markdown strings; nested Gradio components are not
    # reliably rendered inside message bubbles across Gradio versions.
    return [{"role": message["role"], "content": str(message.get("content", ""))} for message in history]


def handle_upload(file_value: Any, api_base_url: str):
    try:
        client = _client(api_base_url)
        upload = client.upload_dataset(_file_path(file_value))
        dataset_id = upload["dataset_id"]
        session = client.create_chat_session(dataset_id, title="Test")
        chat_session_id = session["chat_session_id"]
        session = client.wait_for_session_preview(chat_session_id)
        dataset = session.get("dataset") or {}
        history = messages_to_chat_history(session.get("messages"), PUBLIC_API_BASE_URL)
        info = dataset_info_to_markdown(session)
        if dataset.get("status") != "ready":
            info += "\n\nDataset preview is not ready yet. You can still ask a question; the backend will profile inline if needed."
        return (
            info,
            dataset_preview_to_df(dataset),
            _render_chat_history(history),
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
    history = copy.deepcopy(history or [])
    client = _client(api_base_url)
    prompt = (prompt or "").strip()
    if not dataset_id or not chat_session_id:
        history.append({"role": "assistant", "content": "Upload a dataset before asking a question."})
        yield "", _render_chat_history(history), history
        return
    if len(prompt) < 3:
        history.append({"role": "assistant", "content": "Please enter a question with at least 3 characters."})
        yield prompt, _render_chat_history(history), history
        return

    history.append({"role": "user", "content": prompt})
    history.append({"role": "assistant", "content": "Processing..."})
    yield "", _render_chat_history(history), history

    try:
        job = client.create_chat_message(chat_session_id, prompt)
        job = client.poll_job(job["job_id"])
        history[-1] = job_result_to_chat_history_item(job, PUBLIC_API_BASE_URL)
        yield "", _render_chat_history(history), history
    except Exception as exc:
        history[-1] = {"role": "assistant", "content": f"Failed to generate answer.\n\nError: {exc}"}
        yield "", _render_chat_history(history), history


def build_ui() -> gr.Blocks:
    with gr.Blocks(title="QueryLens Demo") as demo:
        demo.load(js=CHAT_FULLSCREEN_JS)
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
