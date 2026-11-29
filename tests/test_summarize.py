import asyncio
import json

import httpx
import pytest
import respx

from pipeline.__main__ import run
from pipeline.http import make_client
from pipeline.summarize import ENGLISH_NOTE, URL, summarize, usable
from tests.conftest import GETONBRD_URL, JOBS_URL, NOW, job

GOOD = (
    "Buscan una persona desarrolladora backend para mantener APIs en Python y PostgreSQL "
    "dentro de un equipo remoto. Piden experiencia con Docker y pruebas automatizadas, "
    "y ofrecen un salario en dólares."
)
ORIGINAL = "Senior · Remoto · Python"


def answer(content, model="some/free-model") -> httpx.Response:
    return httpx.Response(
        200,
        json={"model": model, "choices": [{"message": {"role": "assistant", "content": content}}]},
    )


def go(jobs):
    async def inner():
        async with make_client() as client:
            return await summarize(client, jobs, "or-key", "openrouter/free")

    return asyncio.run(inner())


def described(**overrides):
    return job(
        description="We build APIs in Python. You will own the billing service.", **overrides
    )


@pytest.mark.parametrize(
    "text",
    [
        "safe",
        "is_safe: true",
        '{"is_safe": true}',
        "unsafe\nS1",
        "Resumen corto.",
        "We are hiring a backend developer to build APIs in Python with our remote team and you.",
        "x" * 700,
    ],
)
def test_rejects_safety_verdicts_short_long_or_english_answers(text):
    assert not usable(text, "Backend Developer")


def test_accepts_a_spanish_summary():
    assert usable(GOOD, "Backend Developer")


@respx.mock
def test_retries_until_a_model_writes_a_usable_summary():
    route = respx.post(URL).mock(
        side_effect=[answer("safe", "meta-llama/llama-guard"), answer(GOOD)]
    )

    [summarized] = go([described(language="es")])

    assert summarized.summary == GOOD
    assert route.call_count == 2
    request = route.calls.last.request
    assert request.headers["Authorization"] == "Bearer or-key"
    body = json.loads(request.content)
    assert body["model"] == "openrouter/free"
    assert "We build APIs in Python" in body["messages"][1]["content"]


@respx.mock
def test_keeps_the_structured_summary_after_three_bad_answers():
    route = respx.post(URL).mock(
        side_effect=[answer("safe"), httpx.Response(500), httpx.ConnectError("down")]
    )

    [kept] = go([described()])

    assert kept.summary == ORIGINAL
    assert route.call_count == 3


@respx.mock
def test_a_rate_limit_stops_asking_for_the_rest_of_the_run():
    route = respx.post(URL).respond(429)

    jobs = go([described(external_id="a"), described(external_id="b")])

    assert route.call_count == 1
    assert [j.summary for j in jobs] == [ORIGINAL, ORIGINAL]


@respx.mock
def test_english_offers_say_the_application_is_in_english_and_reasoning_is_dropped():
    respx.post(URL).mock(return_value=answer(f"<think>plan the answer</think>\n{GOOD}"))

    [summarized] = go([described(language="en")])

    assert summarized.summary == f"{GOOD} {ENGLISH_NOTE}"


@respx.mock
def test_an_offer_without_description_is_not_sent():
    route = respx.post(URL)

    [kept] = go([job()])

    assert kept.summary == ORIGINAL
    assert not route.called


@respx.mock
def test_published_offers_carry_the_summary_but_never_the_description(settings, getonbrd_page):
    settings.OPENROUTER_API_KEY = "or-key"
    respx.get(GETONBRD_URL).respond(json=getonbrd_page)
    respx.post(URL).mock(return_value=answer(GOOD))
    backend = respx.post(JOBS_URL).respond(201)
    respx.get(JOBS_URL).respond(json={"items": [], "page": 1, "pages": 0, "total": 0})

    assert asyncio.run(run(settings, dry_run=False, limit=10, now=NOW)) == 0

    bodies = [json.loads(c.request.content) for c in backend.calls]
    assert bodies and all(b["summary"].startswith(GOOD) for b in bodies)
    assert all("description" not in b for b in bodies)
