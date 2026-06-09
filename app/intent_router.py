from __future__ import annotations

from dataclasses import dataclass


VISUALIZATION_KEYWORDS = {
    "show",
    "plot",
    "chart",
    "graph",
    "visualize",
    "visualise",
    "trend",
    "compare",
    "comparison",
    "distribution",
    "bar chart",
    "line chart",
    "scatter",
    "pie",
    "infographic",
    "dashboard",
}

AMBIGUOUS_ANALYSIS_KEYWORDS = {
    "analyze",
    "analyse",
    "overview",
    "performance",
    "behavior",
    "behaviour",
    "insight",
    "summary",
}


@dataclass
class IntentDecision:
    needs_data_answer: bool
    needs_visualization: bool
    source: str
    confidence: float
    reason: str

    def to_dict(self) -> dict:
        return {
            "needs_data_answer": self.needs_data_answer,
            "needs_visualization": self.needs_visualization,
            "source": self.source,
            "confidence": self.confidence,
            "reason": self.reason,
        }


class IntentRouter:
    def route(self, prompt: str) -> IntentDecision:
        normalized = prompt.lower()
        matched_visual_terms = [term for term in VISUALIZATION_KEYWORDS if term in normalized]
        if matched_visual_terms:
            return IntentDecision(
                needs_data_answer=True,
                needs_visualization=True,
                source="rules",
                confidence=0.95,
                reason=f"Matched visualization keyword(s): {', '.join(sorted(matched_visual_terms))}.",
            )

        matched_ambiguous_terms = [term for term in AMBIGUOUS_ANALYSIS_KEYWORDS if term in normalized]
        if matched_ambiguous_terms:
            return IntentDecision(
                needs_data_answer=True,
                needs_visualization=True,
                source="ambiguous_default",
                confidence=0.65,
                reason=f"Ambiguous analysis prompt matched: {', '.join(sorted(matched_ambiguous_terms))}; include a chart when useful.",
            )

        return IntentDecision(
            needs_data_answer=True,
            needs_visualization=False,
            source="rules",
            confidence=0.8,
            reason="No visualization keyword matched; PandasAI answer only.",
        )
