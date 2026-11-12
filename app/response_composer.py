from __future__ import annotations

from typing import Any


def compose_assistant_response(
    prompt: str,
    route: dict[str, Any],
    answer: dict[str, Any],
    chart_result: dict[str, Any] | None = None,
    warnings: list[str] | None = None,
    original_prompt: str | None = None,
    context_resolution: dict[str, Any] | None = None,
) -> dict[str, Any]:
    chart_result = chart_result or {}
    warnings = warnings or []
    charts = chart_result.get("charts", [])
    artifacts = [*answer.get("artifacts", []), *chart_result.get("artifacts", [])]

    answer_text = answer.get("answer_text") or "I generated a response for your question."
    content_parts = [answer_text]
    key_points = answer.get("key_points") or []
    if key_points:
        content_parts.append("Key points:\n" + "\n".join(f"- {point}" for point in key_points))
    if charts and "chart" not in answer_text.lower():
        content_parts.append(f"I also generated {len(charts)} chart(s) for this question.")
    content = "\n\n".join(content_parts)

    metadata = {
        "prompt": prompt,
        "original_prompt": original_prompt or prompt,
        "resolved_prompt": prompt,
        "context_resolution": context_resolution,
        "route": route,
        "answer": answer,
        "chart_result": chart_result,
        "charts": charts,
        "artifacts": artifacts,
        "warnings": warnings,
    }
    result = {
        "answer_text": answer_text,
        "answer_type": answer.get("answer_type"),
        "answer_engine": answer.get("answer_engine", "pandasai"),
        "needs_data_answer": route.get("needs_data_answer", True),
        "needs_visualization": route.get("needs_visualization", False),
        "charts": charts,
        "dataframe_preview": answer.get("dataframe_preview"),
        "key_points": key_points,
        "artifacts": artifacts,
        "pandasai_code": answer.get("pandasai_code") or chart_result.get("pandasai_code"),
        "warnings": warnings,
    }
    return {
        "content": content,
        "metadata": metadata,
        "result": result,
    }
