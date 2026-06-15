from app.config import Settings
from app.context_resolver import ContextResolver


def test_context_resolver_skips_llm_when_no_history():
    resolver = ContextResolver(Settings(openai_api_key=None))

    result = resolver.resolve("What is total sales?", [])

    assert result["standalone_prompt"] == "What is total sales?"
    assert result["is_follow_up"] is False
    assert result["source"] == "no_history"
    assert result["history_pair_count"] == 0
