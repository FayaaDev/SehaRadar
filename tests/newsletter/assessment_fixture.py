"""Smoke-only SDK boundary; production adapter, rubric and validation still run."""
from smoke import FIXTURE, request
from test_assessment_adapter import response


class FixtureClient:
    def __init__(self, **kwargs):
        assert kwargs["base_url"] == "https://api.typesafe.ai"
        assert kwargs["model"] == "jev-1.13.0"
        assert kwargs["timeout"] == 60 and kwargs["retry"].max_retries == 0

    def __enter__(self):
        return self

    def __exit__(self, *args):
        pass

    def system_one(self, *, state, questions):
        assert set(questions) == {"fidelity", "preference", "evidence", "significance", "updates"}
        mode = request(FIXTURE + "/assessment", "POST", state)["mode"]
        if mode == "fail":
            raise RuntimeError("secret-provider-body smoke-assessment-key")
        if mode == "malformed":
            return None
        assert mode == "supported"
        return response()
