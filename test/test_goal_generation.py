from app.goal_generation import generate_smart_goal


class FakeMessage:
    def __init__(self, content):
        self.content = content


class FakeChoice:
    def __init__(self, content):
        self.message = FakeMessage(content)


class FakeResponse:
    def __init__(self, content):
        self.choices = [FakeChoice(content)]


class FakeCompletions:
    def __init__(self, content=None, error=None):
        self.content = content
        self.error = error

    def create(self, **kwargs):
        if self.error:
            raise self.error
        self.kwargs = kwargs
        return FakeResponse(self.content)


class FakeChat:
    def __init__(self, completions):
        self.completions = completions


class FakeClient:
    def __init__(self, completions):
        self.chat = FakeChat(completions)


class FakeTextGen:
    def __init__(self, content=None, error=None):
        self.completions = FakeCompletions(content=content, error=error)
        self.client = FakeClient(self.completions)


def test_generate_smart_goal_from_llm_json():
    text_gen = FakeTextGen(
        content="""{
            "question": "Which regions have the highest sales?",
            "visualization": "horizontal bar chart of Region vs sum of Sales, sorted descending by Sales",
            "rationale": "A sorted horizontal bar chart makes regional ranking easy to compare."
        }"""
    )
    summary = {
        "dataset_description": "Sales by region",
        "fields": [
            {"column": "Region", "properties": {"dtype": "category", "samples": ["North"]}},
            {"column": "Sales", "properties": {"dtype": "number", "samples": [100]}},
        ],
    }

    goal, source, error = generate_smart_goal("show sales by region", summary, text_gen, "gpt-4o-mini")

    assert source == "llm"
    assert error is None
    assert goal.question == "Which regions have the highest sales?"
    assert "horizontal bar chart" in goal.visualization
    assert text_gen.completions.kwargs["response_format"] == {"type": "json_object"}


def test_generate_smart_goal_falls_back_on_llm_failure():
    text_gen = FakeTextGen(error=RuntimeError("model unavailable"))

    goal, source, error = generate_smart_goal("show sales by region", {"fields": []}, text_gen, "gpt-4o-mini")

    assert source == "fallback"
    assert "RuntimeError" in error
    assert goal.question == "show sales by region"
    assert "Create the clearest useful chart" in goal.visualization
