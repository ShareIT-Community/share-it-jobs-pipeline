import asyncio
import json
from contextlib import nullcontext
from unittest.mock import Mock

import httpx2
import langfuse
import openai
import pytest
import respx
from pydantic import ValidationError

from pipeline import extract as extract_module
from pipeline.__main__ import run
from pipeline.extract import ENGLISH_NOTE, extract
from pipeline.models import Extraction
from pipeline.settings import Profile
from tests.conftest import GETONBRD_URL, JOBS_URL, NOW, job

GOOD = (
    "Buscan una persona desarrolladora backend para mantener APIs en Python y PostgreSQL "
    "dentro de un equipo remoto. Piden experiencia con Docker y pruebas automatizadas, "
    "y ofrecen un salario en dólares."
)
ORIGINAL = "Senior · Remoto · Python"


def fields(**overrides):
    return {
        "seniority": "semi_senior",
        "stack": [" Python ", "", "PYTHON", " PostgreSQL "],
        "remoto_latam": "si",
        "salario": None,
        "ingles": "intermedio",
        "resumen_es": GOOD,
        "score": 8,
        "motivo_score": "Accessible to early-career candidates.",
    } | overrides


def answer(resumen, model="some/free-model", **overrides) -> httpx2.Response:
    """An OpenAI-style completion with a tool call, as in instructor TOOLS mode."""
    call = {
        "id": "call_1",
        "type": "function",
        "function": {
            "name": "Extraction",
            "arguments": json.dumps(fields(resumen_es=resumen, **overrides)),
        },
    }
    return httpx2.Response(
        200,
        json={
            "id": "gen-1",
            "object": "chat.completion",
            "created": 0,
            "model": model,
            "usage": {"prompt_tokens": 12, "completion_tokens": 7, "total_tokens": 19},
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
    real = extract_module.make_client

    def mocked(api_key, http_client=None, **options):
        transport = httpx2.MockTransport(fake.handler)
        return real(api_key, openai.DefaultAsyncHttpxClient(transport=transport), **options)

    monkeypatch.setattr(extract_module, "make_client", mocked)
    return fake


def go(jobs, fallbacks=()):
    profile = Profile(getonbrd_categories=["programming"])
    return asyncio.run(extract(jobs, "or-key", "openrouter/free", list(fallbacks), profile))


def described(**overrides):
    overrides.setdefault(
        "description", "We build APIs in Python. You will own the billing service."
    )
    return job(**overrides)


@pytest.fixture
def trace_client(monkeypatch):
    client = Mock()
    run_span, offer_span, generation = Mock(), Mock(), Mock()

    def observation(*, name, **kwargs):
        span = {
            "pipeline-run": run_span,
            "extract": offer_span,
            "openrouter-completion": generation,
        }[name]
        return nullcontext(span)

    client.start_as_current_observation.side_effect = observation
    constructor = Mock(return_value=client)
    monkeypatch.setattr(langfuse, "Langfuse", constructor)
    return constructor, client, run_span, offer_span, generation


@pytest.mark.parametrize("public_key,secret_key", [("", ""), ("public", ""), ("", "secret")])
@respx.mock
def test_tracing_off_without_both_keys(
    settings, getonbrd_page, llm, trace_client, public_key, secret_key
):
    constructor, *_ = trace_client
    respx.get(GETONBRD_URL).respond(json=getonbrd_page)
    llm.responses = [answer(GOOD)]
    settings.OPENROUTER_API_KEY = "or-key"
    settings = settings.model_copy(
        update={"LANGFUSE_PUBLIC_KEY": public_key, "LANGFUSE_SECRET_KEY": secret_key}
    )

    assert asyncio.run(run(settings, dry_run=True, limit=1, now=NOW)) == 0
    constructor.assert_not_called()
    assert len(llm.requests) == 1


@respx.mock
def test_tracing_records_each_attempt_and_the_score(
    settings, getonbrd_page, llm, trace_client, capsys
):
    constructor, client, run_span, offer_span, generation = trace_client
    respx.get(GETONBRD_URL).respond(json=getonbrd_page)
    llm.responses = [answer("Too short."), answer(GOOD)]
    settings.OPENROUTER_API_KEY = "or-key"
    settings = settings.model_copy(
        update={
            "LANGFUSE_PUBLIC_KEY": "public",
            "LANGFUSE_SECRET_KEY": "secret",
            "LANGFUSE_HOST": "https://tracing.example",
        }
    )

    assert asyncio.run(run(settings, dry_run=True, limit=1, now=NOW)) == 0
    constructor.assert_called_once_with(
        public_key="public", secret_key="secret", base_url="https://tracing.example"
    )
    assert [call.kwargs["name"] for call in client.start_as_current_observation.call_args_list] == [
        "pipeline-run",
        "extract",
        "openrouter-completion",
        "openrouter-completion",
    ]
    assert len(llm.requests) == 2
    assert generation.update.call_args.kwargs["model"] == "some/free-model"
    assert generation.update.call_args.kwargs["usage_details"] == {
        "input": 12,
        "output": 7,
        "total": 19,
    }
    offer_span.score.assert_called_once_with(name="llm_score", value=8)
    assert offer_span.update.call_args.kwargs["output"]["score"] == 8
    assert run_span.update.call_args.kwargs["metadata"]["top"] == 1
    client.flush.assert_called_once_with()

    settings.LANGFUSE_PUBLIC_KEY = ""
    assert asyncio.run(run(settings, dry_run=True, limit=1, now=NOW)) == 0
    assert len(llm.requests) == 3
    assert client.start_as_current_observation.call_count == 4
    client.flush.assert_called_once_with()


@respx.mock
def test_tracing_failure_does_not_change_extraction_or_repeat_request(
    settings, getonbrd_page, llm, trace_client, caplog, capsys
):
    _, client, _, _, generation = trace_client
    generation.update.side_effect = RuntimeError("telemetry unavailable")
    respx.get(GETONBRD_URL).respond(json=getonbrd_page)
    llm.responses = [answer(GOOD)]
    settings.OPENROUTER_API_KEY = "or-key"
    settings = settings.model_copy(
        update={"LANGFUSE_PUBLIC_KEY": "public", "LANGFUSE_SECRET_KEY": "secret"}
    )

    assert asyncio.run(run(settings, dry_run=True, limit=1, now=NOW)) == 0
    assert GOOD in capsys.readouterr().out
    assert len(llm.requests) == 1
    assert "Langfuse" in caplog.text
    client.flush.assert_called_once_with()


@respx.mock
def test_tracing_preserves_rate_limit_handling(settings, getonbrd_page, llm, trace_client, caplog):
    _, client, _, offer_span, generation = trace_client
    generation.update.side_effect = RuntimeError("telemetry unavailable")
    respx.get(GETONBRD_URL).respond(json=getonbrd_page)
    llm.responses = [httpx2.Response(429)]
    settings.OPENROUTER_API_KEY = "or-key"
    settings = settings.model_copy(
        update={"LANGFUSE_PUBLIC_KEY": "public", "LANGFUSE_SECRET_KEY": "secret"}
    )

    assert asyncio.run(run(settings, dry_run=True, limit=2, now=NOW)) == 0
    assert len(llm.requests) == 1
    assert "OpenRouter rate limit reached" in caplog.text
    assert generation.update.call_args.kwargs["status_message"] == "RateLimitError"
    assert offer_span.update.call_args_list[0].kwargs["output"]["reason"] == "OpenRouter rate limit"
    client.flush.assert_called_once_with()


def test_flushes_tracing_when_run_raises(settings, trace_client, monkeypatch):
    _, client, *_ = trace_client
    settings = settings.model_copy(
        update={"LANGFUSE_PUBLIC_KEY": "public", "LANGFUSE_SECRET_KEY": "secret"}
    )
    monkeypatch.setattr("pipeline.__main__.load_profile", Mock(side_effect=OSError("bad profile")))

    with pytest.raises(OSError, match="bad profile"):
        asyncio.run(run(settings, dry_run=True, limit=1, now=NOW))

    client.flush.assert_called_once_with()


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
        Extraction.model_validate(fields(resumen_es=text), context={"title": "Backend Developer"})


def test_rejects_the_bare_title_and_drops_reasoning():
    title = (
        "Desarrollador backend con experiencia en Python y bases de datos para el equipo de pagos"
    )
    with pytest.raises(ValidationError):
        Extraction.model_validate(fields(resumen_es=title), context={"title": title})

    thought = Extraction.model_validate(fields(resumen_es=f"<think>plan</think> {GOOD}"))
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
    assert first["tools"][0]["function"]["name"] == "Extraction"  # only tool-capable models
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
    assert summarized.extraction is not None and summarized.extraction.resumen_es == GOOD


def test_an_offer_without_description_is_not_sent(llm):
    llm.responses = [answer(GOOD)]

    [kept] = go([job()])

    assert kept.summary == ORIGINAL
    assert not llm.requests


def test_full_extraction_is_attached_without_replacing_rule_based_fields(llm):
    llm.responses = [answer(GOOD, salario="USD 3,000–4,500")]
    original = described(
        description="Salary: USD 3,000–4,500. We build APIs in Python.",
        seniority="junior",
        stack=["Docker"],
    )
    [result] = go([original])

    assert result.extraction is not None
    assert result.extraction.model_dump() == fields(
        stack=["Python", "PostgreSQL"], salario="USD 3,000–4,500"
    )
    assert result.summary == GOOD
    assert result.seniority == "junior"
    assert result.stack == ["Docker"]
    assert len(llm.requests) == 1


@pytest.mark.parametrize("score", [-1, 11, 3.5, 8.0, "8", True])
def test_asks_again_when_score_is_not_an_integer_between_zero_and_ten(llm, score):
    llm.responses = [answer(GOOD, score=score), answer(GOOD, score=10)]
    [result] = go([described()])

    assert len(llm.requests) == 2
    assert result.extraction is not None and result.extraction.score == 10


def test_asks_again_for_invented_salary_and_accepts_null(llm):
    llm.responses = [answer(GOOD, salario="USD 5000"), answer(GOOD)]
    [result] = go([described(description="Requires 5 years of experience and 1000 commits.")])

    assert len(llm.requests) == 2
    assert result.extraction is not None and result.extraction.salario is None


def test_keeps_original_offer_if_invented_salary_is_never_corrected(llm):
    llm.responses = [answer(GOOD, salario="USD 5000")]
    original = described()

    assert go([original]) == [original]
    assert len(llm.requests) == 3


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
    assert all("description" not in b and "extraction" not in b for b in bodies)


@respx.mock
def test_dry_run_prints_extraction_and_only_calls_llm_for_top_offers(
    settings, getonbrd_page, llm, capsys
):
    settings.OPENROUTER_API_KEY = "or-key"
    settings.PROFILE_PATH.write_text(
        "getonbrd_categories: [programming]\ncountry_code: AR\n"
        "language_quota: {es: 2, en: 1}\nearly_career_slots: 2\n",
        encoding="utf-8",
    )
    llm.responses = [answer(GOOD)]
    respx.get(GETONBRD_URL).respond(json=getonbrd_page)
    backend = respx.post(JOBS_URL)

    assert asyncio.run(run(settings, dry_run=True, limit=1, now=NOW)) == 0

    assert not backend.called
    assert len(llm.requests) == 1
    prompt = llm.bodies()[0]["messages"][0]["content"]
    for setting in ('"country_code":"AR"', '"early_career_slots":2', '"es":2', '"en":1'):
        assert setting in prompt
    output = capsys.readouterr().out.split("\n\n[", 1)[0]
    assert (
        "   LLM score: 8/10 · motivo_score: Accessible to early-career candidates. · "
        "ingles: intermedio · remoto_latam: si · salario: null · seniority: semi_senior · "
        "stack: Python, PostgreSQL"
    ) in output.splitlines()


def test_the_openai_client_is_closed_after_extracting_and_after_an_error(llm, monkeypatch):
    closed = []
    real = openai.AsyncOpenAI.close

    async def spy(self):
        closed.append(self)
        await real(self)

    monkeypatch.setattr(openai.AsyncOpenAI, "close", spy)
    llm.responses = [answer(GOOD)]
    go([described()])
    assert len(closed) == 1

    def boom(*args, **kwargs):
        raise RuntimeError("prompt broke")

    monkeypatch.setattr(extract_module, "build_prompt", boom)
    with pytest.raises(RuntimeError):
        go([described()])
    assert len(closed) == 2


@pytest.mark.parametrize("placeholder", ["null", "None", " NULL ", ""])
def test_salary_placeholder_text_counts_as_no_salary(llm, placeholder):
    llm.responses = [answer(GOOD, salario=placeholder)]
    [result] = go([described()])

    assert len(llm.requests) == 1
    assert result.extraction is not None and result.extraction.salario is None


def test_slow_extraction_keeps_original_offer_and_moves_on(llm, monkeypatch, caplog):
    monkeypatch.setattr(extract_module, "EXTRACTION_DEADLINE", 0.05)

    async def stalled(request):
        llm.requests.append(request)
        if len(llm.requests) == 1:
            await asyncio.sleep(1)
        return answer(GOOD)

    llm.handler = stalled
    slow, fast = described(external_id="slow"), described(external_id="fast")

    first, second = go([slow, fast])

    assert first == slow
    assert second.extraction is not None
    assert "extraction for slow timed out after 0.05s" in caplog.text
