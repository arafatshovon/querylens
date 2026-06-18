from __future__ import annotations

import json
from typing import Any

from fastapi.encoders import jsonable_encoder
from lida.datamodel import Goal

from .schemas import SmartGoalOutput


SMART_GOAL_SYSTEM_PROMPT = """You are a data visualization expert. Given a user's business question and dataset summary,
generate a precise LIDA visualization goal.

You MUST respond with ONLY valid JSON in this exact format:
{
  "question": "The refined business question",
  "visualization": "Specific chart instruction, e.g. horizontal bar chart of [col_x] vs [col_y], sorted descending by [col_y], colored by [col_z]",
  "rationale": "Why this specific chart type and encoding best answers the question"
}

Rules for the visualization field:
- Always specify chart type explicitly: horizontal bar, vertical bar, line, scatter, pie, heatmap, etc.
- Name the exact columns to use for X, Y, and color when relevant.
- Mention sorting if relevant, such as top 10 sorted by value.
- Mention aggregation if needed, such as sum, average, or count.
- Keep it under 2 sentences but be precise.
- Use only columns that exist in the dataset summary.
- Do not add a chart title, figure title, subtitle, or axes title. The chart must be untitled."""


NO_CHART_TITLE_INSTRUCTION = (
    " Do not add a chart title, figure title, subtitle, or axes title; leave the chart untitled."
)


def generate_smart_goal(
    user_prompt: str,
    summary: Any,
    text_gen: Any,
    model: str,
) -> tuple[Goal, str, str | None]:
    """Generate a precise LIDA Goal, falling back to a generic prompt-goal."""
    try:
        payload = _request_goal_json(user_prompt, summary, text_gen, model)
        goal_output = SmartGoalOutput.model_validate(payload)
        return (
            Goal(
                question=goal_output.question,
                visualization=_without_chart_title(goal_output.visualization),
                rationale=goal_output.rationale,
                index=0,
            ),
            "llm",
            None,
        )
    except Exception as exc:
        return fallback_goal(user_prompt), "fallback", f"{exc.__class__.__name__}: {exc}"


def fallback_goal(user_prompt: str) -> Goal:
    visualization = f"Create the clearest useful chart that answers this business question: {user_prompt}"
    return Goal(
        question=user_prompt,
        visualization=_without_chart_title(visualization),
        rationale="The chart should focus on the most relevant columns and make the answer easy to compare.",
        index=0,
    )


def _without_chart_title(visualization: str) -> str:
    if "chart title" in visualization.lower() or "untitled" in visualization.lower():
        return visualization
    return f"{visualization.rstrip('.')}.{NO_CHART_TITLE_INSTRUCTION}"


def _request_goal_json(user_prompt: str, summary: Any, text_gen: Any, model: str) -> dict[str, Any]:
    messages = [
        {"role": "system", "content": SMART_GOAL_SYSTEM_PROMPT},
        {"role": "user", "content": _build_user_message(user_prompt, summary)},
    ]

    if hasattr(text_gen, "client"):
        response = text_gen.client.chat.completions.create(
            model=model,
            messages=messages,
            temperature=0.3,
            response_format={"type": "json_object"},
        )
        content = response.choices[0].message.content
    else:
        from lida import TextGenerationConfig

        response = text_gen.generate(
            messages=messages,
            config=TextGenerationConfig(n=1, temperature=0.3, model=model, use_cache=True),
        )
        content = response.text[0].content

    return json.loads(_strip_code_fence(content or ""))


def _build_user_message(user_prompt: str, summary: Any) -> str:
    summary_dict = jsonable_encoder(summary)
    fields = summary_dict.get("fields") or []
    columns_info = "\n".join(_field_line(field) for field in fields)
    dataset_description = summary_dict.get("dataset_description") or ""

    return f"""User question: {user_prompt}

Dataset columns:
{columns_info}

Dataset description: {dataset_description}"""


def _field_line(field: dict[str, Any]) -> str:
    column = field.get("column") or field.get("name") or "unknown"
    properties = field.get("properties") or {}
    dtype = field.get("dtype") or properties.get("dtype") or "unknown"
    description = field.get("description") or properties.get("description") or ""
    samples = properties.get("samples") or field.get("samples") or []
    samples_text = f" samples={samples[:3]}" if samples else ""
    return f"- {column} ({dtype}): {description}{samples_text}"


def _strip_code_fence(content: str) -> str:
    text = content.strip()
    if text.startswith("```"):
        lines = text.splitlines()
        if lines and lines[0].startswith("```"):
            lines = lines[1:]
        if lines and lines[-1].startswith("```"):
            lines = lines[:-1]
        return "\n".join(lines).strip()
    return text
