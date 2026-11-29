import asyncio
import json

import httpx2
import openai
import pytest
import respx
from pydantic import ValidationError

from pipeline import summarize as summarize_module
from pipeline.__main__ import run
from pipeline.summarize import ENGLISH_NOTE, Summary, summarize
from tests.conftest import GETONBRD_URL, JOBS_URL, NOW, job

GOOD = (
    "Buscan una persona desarrolladora backend para mantener APIs en Python y PostgreSQL "
    "dentro de un equipo remoto. Piden experiencia con Docker y pruebas automatizadas, "
    "y ofrecen un salario en dólares."
)
ORIGINAL = "Senior · Remoto · Python"


def answer(resumen, model="some/free-model") -> httpx2.Response:
    """An OpenAI-style completion whose tool call carries `Summary`, as in instructor TOOLS mode."""
    call = {
        "id": "call_1",
        "type": "function",
        "function": {"name": "Summary", "arguments": json.dumps({"resumen_es": resumen})},
    }
    return httpx2.Response(
        200,
        json={
            "id": "gen-1",
            "object": "chat.completion",
            "created": 0,
            "model": model,
            "choices": [
                {
                    "index": 0,
                    "finish_reason": "tool_calls",
                    "message": {"role": "assistant", "content": None, "tool_calls": [call]},
                }
            ],
        },
    )


class FakeLLM:
    """Serves queued responses to the openai client (httpx2, which respx does not patch)."""

    def __init__(self) -> None:
        self.responses: list[httpx2.Response] = []
        self.requests: list[httpx2.Request] = []

    def handler(self, request: httpx2.Request) -> httpx2.Response:
        self.requests.append(request)
        # The last response repeats, so a single one answers every call.
        return self.responses.pop(0) if len(self.responses) > 1 else self.responses[0]

    def bodies(self) -> list[dict]:
        return [json.loads(r.content) for r in self.requests]


@pytest.fixture
def llm(monkeypatch) -> FakeLLM:
    fake = FakeLLM()
    real = summarize_module.make_client

    def mocked(api_key, http_client=None):
        transport = httpx2.MockTransport(fake.handler)
        return real(api_key, openai.DefaultAsyncHttpxClient(transport=transport))

    monkeypatch.setattr(summarize_module, "make_client", mocked)
    return fake


def go(jobs, fallbacks=()):
    return asyncio.run(summarize(jobs, "or-key", "openrouter/free", list(fallbacks)))


def described(**overrides):
    return job(
        description="We build APIs in Python. You will own the billing service.", **overrides
    )


@pytest.mark.parametrize(
    "text",
    [
        "safe",
        "is_safe: true",
        "unsafe\nS1 violent crimes and more text to pass the minimum length of the summary check",
        "Resumen corto.",
        "We are hiring a backend developer to build APIs in Python with our remote team and you.",
        "x" * 700,
    ],
)
def test_rejects_safety_verdicts_short_long_or_english_answers(text):
    with pytest.raises(ValidationError):
        Summary.model_validate({"resumen_es": text}, context={"title": "Backend Developer"})


def test_rejects_the_bare_title_and_drops_reasoning():
    title = (
        "Desarrollador backend con experiencia en Python y bases de datos para el equipo de pagos"
    )
    with pytest.raises(ValidationError):
        Summary.model_validate({"resumen_es": title}, context={"title": title})

    thought = Summary.model_validate({"resumen_es": f"<think>plan</think> {GOOD}"})
    assert thought.resumen_es == GOOD


def test_asks_again_with_the_error_until_the_summary_is_valid(llm):
    llm.responses = [answer("safe"), answer(GOOD)]

    [summarized] = go([described(language="es")], fallbacks=["some/model:free"])

    assert summarized.summary == GOOD
    first, retry = llm.bodies()
    assert str(llm.requests[0].url) == "https://openrouter.ai/api/v1/chat/completions"
    assert llm.requests[0].headers["Authorization"] == "Bearer or-key"
    assert first["model"] == "openrouter/free"
    assert first["models"] == ["some/model:free"]
    assert first["tools"][0]["function"]["name"] == "Summary"  # only tool-capable models
    assert "We build APIs in Python" in first["messages"][1]["content"]
    assert len(retry["messages"]) > len(first["messages"])  # the error goes back to the model


def test_keeps_the_structured_summary_after_three_invalid_answers(llm):
    llm.responses = [answer("safe"), answer("corto"), answer("safe")]

    [kept] = go([described()])

    assert kept.summary == ORIGINAL
    assert len(llm.requests) == 3


def test_a_server_error_keeps_that_offer_and_goes_on(llm):
    llm.responses = [httpx2.Response(500), answer(GOOD)]

    jobs = go([described(external_id="a"), described(external_id="b")])

    assert [j.summary for j in jobs] == [ORIGINAL, GOOD]
    assert len(llm.requests) == 2


def test_a_rate_limit_stops_asking_for_the_rest_of_the_run(llm):
    llm.responses = [httpx2.Response(429, json={"error": {"message": "rate limited"}})]

    jobs = go([described(external_id="a"), described(external_id="b")])

    assert len(llm.requests) == 1
    assert [j.summary for j in jobs] == [ORIGINAL, ORIGINAL]


def test_english_offers_say_the_application_is_in_english(llm):
    llm.responses = [answer(GOOD)]

    [summarized] = go([described(language="en")])

    assert summarized.summary == f"{GOOD} {ENGLISH_NOTE}"


def test_an_offer_without_description_is_not_sent(llm):
    llm.responses = [answer(GOOD)]

    [kept] = go([job()])

    assert kept.summary == ORIGINAL
    assert not llm.requests


@respx.mock
def test_published_offers_carry_the_summary_but_never_the_description(settings, getonbrd_page, llm):
    settings.OPENROUTER_API_KEY = "or-key"
    llm.responses = [answer(GOOD)]
    respx.get(GETONBRD_URL).respond(json=getonbrd_page)
    backend = respx.post(JOBS_URL).respond(201)
    respx.get(JOBS_URL).respond(json={"items": [], "page": 1, "pages": 0, "total": 0})

    assert asyncio.run(run(settings, dry_run=False, limit=10, now=NOW)) == 0

    bodies = [json.loads(c.request.content) for c in backend.calls]
    assert bodies and all(b["summary"].startswith(GOOD) for b in bodies)
    assert all("description" not in b for b in bodies)
