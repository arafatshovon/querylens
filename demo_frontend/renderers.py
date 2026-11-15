from __future__ import annotations

from typing import Any, Callable

import pandas as pd


def dataset_info_to_markdown(session: dict[str, Any] | None) -> str:
    if not session:
        return "Upload a CSV or Excel file to start."

    dataset = session.get("dataset") or {}
    lines = [
        "### Dataset",
        f"- **dataset_id:** `{dataset.get('dataset_id', '-')}`",
        f"- **chat_session_id:** `{session.get('chat_session_id', '-')}`",
        f"- **filename:** {dataset.get('filename', '-')}",
        f"- **status:** {dataset.get('status', '-')}",
    ]
    if dataset.get("row_count") is not None or dataset.get("column_count") is not None:
        lines.append(f"- **shape:** {dataset.get('row_count', '-')} rows x {dataset.get('column_count', '-')} columns")
    if dataset.get("error"):
        lines.append(f"- **error:** {dataset['error']}")
    return "\n".join(lines)


def dataset_preview_to_df(dataset: dict[str, Any] | None, limit: int = 30) -> pd.DataFrame:
    dataset = dataset or {}
    rows = dataset.get("sample_rows") or []
    return pd.DataFrame(rows[:limit])


ChatMessage = dict[str, Any]
ChatHistory = list[ChatMessage]


def messages_to_chat_history(
    messages: list[dict[str, Any]] | None,
    assistant_content: Callable[[dict[str, Any]], Any] | None = None,
) -> ChatHistory:
    history: ChatHistory = []
    for message in messages or []:
        role = message.get("role")
        if role not in {"user", "assistant"}:
            continue
        content = str(message.get("content") or "")
        if role == "assistant" and assistant_content:
            content = assistant_content(message)
        history.append({"role": role, "content": content})
    return history


def job_result_to_chat_text(job: dict[str, Any]) -> str:
    status = job.get("status")
    if status != "succeeded":
        error = job.get("error") or "The job did not complete successfully."
        return f"Failed to generate answer.\n\nError: {error}"

    result = job.get("result") or {}
    parts: list[str] = []
    answer_text = result.get("answer_text")
    answer_type = result.get("answer_type")
    dataframe_preview = result.get("dataframe_preview")
    key_points = result.get("key_points") or []
    charts = result.get("charts") or []

    if answer_text:
        prefix = "**Answer:** " if answer_type in {"number", "string"} else ""
        parts.append(f"{prefix}{answer_text}")

    if key_points:
        parts.append("Key points:\n" + "\n".join(f"- {point}" for point in key_points))

    if dataframe_preview:
        row_count = dataframe_preview.get("row_count") or len(dataframe_preview.get("rows") or [])
        column_count = len(dataframe_preview.get("columns") or [])
        parts.append(f"Returned a dataframe with {row_count} row(s) and {column_count} column(s). The preview is included here.")

    if charts:
        parts.append(f"Generated {len(charts)} chart(s), included with this reply.")

    warnings = result.get("warnings") or []
    if warnings:
        parts.append("Warnings:\n" + "\n".join(f"- {warning}" for warning in warnings))

    return "\n\n".join(parts) or "I generated a response for your question."


def job_result_to_dataframe(result: dict[str, Any] | None) -> pd.DataFrame:
    preview = (result or {}).get("dataframe_preview") or {}
    rows = preview.get("rows") or []
    columns = preview.get("columns") or None
    if rows:
        return pd.DataFrame(rows)
    return pd.DataFrame(columns=columns)


def job_result_to_artifact_links(result: dict[str, Any] | None, base_url: str) -> str:
    links: list[str] = []
    for artifact in (result or {}).get("artifacts") or []:
        url = artifact.get("url") or artifact.get("image_url")
        if not url:
            continue
        href = url if url.startswith(("http://", "https://")) else f"{base_url.rstrip('/')}{url}"
        metadata = artifact.get("metadata") or {}
        title = (
            artifact.get("title")
            or metadata.get("title")
            or artifact.get("artifact_type")
            or artifact.get("format")
            or metadata.get("format")
            or "artifact"
        )
        links.append(f"- [{title}]({href})")
    return "### Downloads\n" + "\n".join(links) if links else ""


def assistant_chat_content(
    text: str,
    *,
    dataframe_preview: dict[str, Any] | None = None,
    chart_images: list[tuple[Any, str | None]] | None = None,
    download_links: str = "",
    gradio_module: Any | None = None,
) -> str | list[Any]:
    components: list[Any] = [text] if text else []
    if dataframe_preview is not None:
        dataframe = job_result_to_dataframe({"dataframe_preview": dataframe_preview})
        if gradio_module is None:
            import gradio as gradio_module
        components.append(
            gradio_module.Dataframe(
                value=dataframe,
                label="Answer table",
                interactive=False,
                wrap=True,
                max_height=420,
            )
        )
    for image, title in chart_images or []:
        if gradio_module is None:
            import gradio as gradio_module
        components.append(
            gradio_module.Image(
                value=image,
                label=title,
                interactive=False,
            )
        )
    if download_links:
        if gradio_module is None:
            import gradio as gradio_module
        components.append(gradio_module.Markdown(download_links))
    if not components:
        return "I generated a response for your question."
    return components if len(components) > 1 else components[0]
