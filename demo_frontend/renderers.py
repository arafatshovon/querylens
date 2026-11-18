from __future__ import annotations

from html import escape
from typing import Any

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
    public_api_base_url: str = "",
) -> ChatHistory:
    history: ChatHistory = []
    for message in messages or []:
        role = message.get("role")
        if role not in {"user", "assistant"}:
            continue
        entry: ChatMessage = {"role": role, "content": str(message.get("content") or "")}
        if role == "assistant":
            metadata = message.get("metadata") or {}
            answer = metadata.get("answer") or {}
            artifacts = message.get("artifacts") or []
            entry["content"] = _assistant_markdown(
                entry["content"],
                answer.get("dataframe_preview"),
                _chart_artifacts(metadata, artifacts),
                artifacts,
                public_api_base_url,
            )
        history.append(entry)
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
        parts.append(f"Returned a dataframe with {row_count} row(s) and {column_count} column(s). The table preview follows.")

    if charts:
        parts.append(f"Generated {len(charts)} chart(s):")

    warnings = result.get("warnings") or []
    if warnings:
        parts.append("Warnings:\n" + "\n".join(f"- {warning}" for warning in warnings))

    return "\n\n".join(parts) or "I generated a response for your question."


def job_result_to_chat_history_item(job: dict[str, Any], public_api_base_url: str = "") -> ChatMessage:
    result = job.get("result") or {}
    if job.get("status") != "succeeded":
        return {"role": "assistant", "content": job_result_to_chat_text(job)}
    artifacts = result.get("artifacts") or []
    charts = _chart_artifacts(result, artifacts)
    return {
        "role": "assistant",
        "content": _assistant_markdown(
            job_result_to_chat_text(job),
            result.get("dataframe_preview"),
            charts,
            artifacts,
            public_api_base_url,
        ),
    }


def _chart_artifacts(result: dict[str, Any], artifacts: list[dict[str, Any]]) -> list[dict[str, Any]]:
    charts = list(result.get("charts") or [])
    seen = {chart.get("artifact_id") for chart in charts if chart.get("artifact_id")}
    for artifact in artifacts:
        if artifact.get("artifact_type") != "chart" and not str(artifact.get("mime_type", "")).startswith("image/"):
            continue
        artifact_id = artifact.get("artifact_id")
        if artifact_id and artifact_id in seen:
            continue
        metadata = artifact.get("metadata") or {}
        charts.append(
            {
                **artifact,
                "image_url": artifact.get("image_url") or artifact.get("url"),
                "title": artifact.get("title") or metadata.get("title"),
            }
        )
        if artifact_id:
            seen.add(artifact_id)
    return charts


def _assistant_markdown(
    text: str,
    dataframe_preview: dict[str, Any] | None,
    charts: list[dict[str, Any]],
    artifacts: list[dict[str, Any]],
    public_api_base_url: str,
) -> str:
    parts = [text] if text else []
    table = dataframe_preview_to_html(dataframe_preview)
    chart_panels = [_chart_to_html(chart, public_api_base_url) for chart in charts]
    chart_panels = [panel for panel in chart_panels if panel]

    if table and chart_panels:
        parts.append(
            '<table><tbody><tr>'
            f'<td valign="top"><strong>Result table</strong>{table}</td>'
            f'<td valign="top"><strong>Visualization</strong>{"<br><br>".join(chart_panels)}</td>'
            '</tr></tbody></table>'
        )
    else:
        if table:
            parts.append(f"<strong>Result table</strong>{table}")
        parts.extend(chart_panels)

    downloads = job_result_to_artifact_links({"artifacts": artifacts}, public_api_base_url)
    if downloads:
        parts.append(downloads)
    return "\n\n".join(parts)


def _chart_to_html(chart: dict[str, Any], public_api_base_url: str) -> str:
    url = chart.get("image_url") or chart.get("url")
    if not url:
        return ""
    href = url if url.startswith(("http://", "https://")) else f"{public_api_base_url.rstrip('/')}{url}"
    title = str(chart.get("title") or chart.get("user_prompt") or "Generated chart")
    safe_url = escape(href, quote=True)
    safe_title = escape(title, quote=True)
    return (
        f'<a href="{safe_url}" target="_blank" rel="noopener noreferrer">'
        f'<img src="{safe_url}" alt="{safe_title}" width="640"></a><br>'
        f'<a href="{safe_url}" target="_blank" rel="noopener noreferrer">'
        '⛶ View full size</a>'
    )


def dataframe_preview_to_markdown(preview: dict[str, Any] | None) -> str:
    if not preview:
        return ""
    columns = [str(column) for column in preview.get("columns") or []]
    rows = preview.get("rows") or []
    if not columns:
        return ""

    def cell(value: Any) -> str:
        if value is None:
            return ""
        return str(value).replace("|", "\\|").replace("\r\n", "<br>").replace("\n", "<br>")

    lines = [
        "| " + " | ".join(cell(column) for column in columns) + " |",
        "| " + " | ".join("---" for _ in columns) + " |",
    ]
    for row in rows:
        lines.append("| " + " | ".join(cell(row.get(column)) for column in columns) + " |")
    return "### Result table\n\n" + "\n".join(lines)


def dataframe_preview_to_html(preview: dict[str, Any] | None) -> str:
    if not preview:
        return ""
    columns = [str(column) for column in preview.get("columns") or []]
    rows = preview.get("rows") or []
    if not columns:
        return ""

    header = "".join(f"<th>{escape(column)}</th>" for column in columns)
    body_rows = []
    for row in rows:
        cells = []
        for column in columns:
            value = row.get(column)
            cells.append(f"<td>{escape(str(value)) if value is not None else ''}</td>")
        body_rows.append("<tr>" + "".join(cells) + "</tr>")
    body = "".join(body_rows)
    return f"<table><thead><tr>{header}</tr></thead><tbody>{body}</tbody></table>"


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
