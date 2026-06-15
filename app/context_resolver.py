from __future__ import annotations

import json
from typing import Any

from .config import Settings
from .schemas import ContextResolutionOutput


CONTEXT_RESOLVER_SYSTEM_PROMPT = """You rewrite follow-up data-analysis questions into standalone questions.

Use the supplied recent conversation only when the new question depends on it. Resolve references such as
"it", "those", "the same period", "what about South", or omitted metrics using facts explicitly present in
the conversation. If the question is already standalone or unrelated, return it unchanged.

Do not answer the question. Do not invent filters, metrics, dates, columns, or entities.
Respond with ONLY valid JSON in this exact format:
{
  "is_follow_up": true,
  "standalone_prompt": "A complete standalone data question",
  "reason": "A short explanation of the resolution"
}"""


class ContextResolver:
    def __init__(self, settings: Settings):
        self.settings = settings

    def resolve(self, prompt: str, history: list[dict[str, Any]]) -> dict[str, Any]:
        if not history:
            return self._result(
                prompt=prompt,
                standalone_prompt=prompt,
                is_follow_up=False,
                source="no_history",
                reason="No completed previous question-answer pairs were available.",
                history=history,
            )

        try:
            from openai import OpenAI

            client = OpenAI(api_key=self.settings.openai_api_key)
            response = client.chat.completions.create(
                model=self.settings.context_resolver_model or self.settings.openai_model,
                messages=[
                    {"role": "system", "content": CONTEXT_RESOLVER_SYSTEM_PROMPT},
                    {"role": "user", "content": self._user_message(prompt, history)},
                ],
                temperature=self.settings.context_resolver_temperature,
                response_format={"type": "json_object"},
            )
            content = response.choices[0].message.content or ""
            output = ContextResolutionOutput.model_validate(json.loads(content))
            standalone_prompt = output.standalone_prompt.strip()
            if not output.is_follow_up:
                standalone_prompt = prompt
            return self._result(
                prompt=prompt,
                standalone_prompt=standalone_prompt,
                is_follow_up=output.is_follow_up,
                source="llm",
                reason=output.reason,
                history=history,
            )
        except Exception as exc:
            return self._result(
                prompt=prompt,
                standalone_prompt=prompt,
                is_follow_up=False,
                source="fallback",
                reason="Context resolution failed; the original question was used.",
                history=history,
                error=f"{exc.__class__.__name__}: {exc}",
            )

    def _user_message(self, prompt: str, history: list[dict[str, Any]]) -> str:
        return f"""Recent completed conversation:
{json.dumps(history, default=str, ensure_ascii=True)}

New user question:
{prompt}"""

    def _result(
        self,
        *,
        prompt: str,
        standalone_prompt: str,
        is_follow_up: bool,
        source: str,
        reason: str,
        history: list[dict[str, Any]],
        error: str | None = None,
    ) -> dict[str, Any]:
        return {
            "original_prompt": prompt,
            "standalone_prompt": standalone_prompt,
            "is_follow_up": is_follow_up,
            "source": source,
            "reason": reason,
            "history_pair_count": len(history),
            "history_message_ids": [
                message_id
                for pair in history
                for message_id in (pair.get("user_message_id"), pair.get("assistant_message_id"))
                if message_id
            ],
            "error": error,
        }
