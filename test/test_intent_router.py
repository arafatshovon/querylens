from app.intent_router import IntentRouter


def test_visualization_keywords_trigger_chart_generation():
    decision = IntentRouter().route("Show a bar chart of sales by region")

    assert decision.needs_data_answer is True
    assert decision.needs_visualization is True
    assert decision.source == "rules"


def test_metric_question_does_not_trigger_chart_generation():
    decision = IntentRouter().route("What is the total sales?")

    assert decision.needs_data_answer is True
    assert decision.needs_visualization is False


def test_ambiguous_analysis_prompt_defaults_to_visualization():
    decision = IntentRouter().route("Give me an overview of brand performance")

    assert decision.needs_data_answer is True
    assert decision.needs_visualization is True
    assert decision.source == "ambiguous_default"
