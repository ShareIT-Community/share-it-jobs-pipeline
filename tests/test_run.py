import asyncio
import json
from datetime import datetime, timedelta
from unittest.mock import AsyncMock

import httpx
import pytest
import respx
from pydantic import ValidationError

from pipeline.__main__ import main, run
from pipeline.http import make_client
from pipeline.models import Extraction
from pipeline.publish import publish
from pipeline.sources import getonbrd
from pipeline.sources.common import SourceFetch
from tests.conftest import BACKEND, FIXTURES, GETONBRD_URL, JOBS_URL, NOW, job
from tests.test_extract import GOOD, FakeLLM, answer
from tests.test_extract import llm as llm


@respx.mock
def test_dry_run_prints_the_top_and_never_publishes(settings, getonbrd_page, capsys):
    respx.get(GETONBRD_URL).respond(json=getonbrd_page)
    backend = respx.post(JOBS_URL)

    code = asyncio.run(run(settings, dry_run=True, limit=10, now=NOW))

    out = capsys.readouterr().out
    printed = json.loads(out[out.index("[") :])
    assert code == 0
    assert not backend.called
    assert [j["external_id"] for j in printed] == [
        "lead-voip-engineer-asterisk-vicidial-ringvex-llc-remote",
        "desarrollador-a-full-stack-remote-argentina-lira-development-remote",
        "tech-lead-grupo-mariposa-remote-ff58",
    ]
    assert "# Top 3 job offers" in out


@pytest.fixture
def ranking_offers(monkeypatch):
    newest = job(title="Newest Developer", description="Newest job description.")
    second = job(
        external_id="second",
        title="Second Developer",
        description="Second job description.",
        published_at=NOW - timedelta(days=1),
    )
    older = job(
        external_id="older",
        title="Older Developer",
        description="Older job description.",
        published_at=NOW - timedelta(days=2),
    )
    duplicate = newest.model_copy(update={"external_id": "duplicate"})
    stale = older.model_copy(update={"published_at": NOW - timedelta(days=8)})
    monkeypatch.setattr(
        getonbrd,
        "fetch",
        AsyncMock(return_value=SourceFetch([stale, older, newest, duplicate, second], 0, {})),
    )
    monkeypatch.delenv("RANK_BY", raising=False)


def test_default_date_rank_prints_unchanged_bytes_and_extracts_only_top(
    ranking_offers, settings, llm: FakeLLM, capsys
):
    settings.OPENROUTER_API_KEY = "test-key"
    llm.responses = [answer(GOOD)]

    assert asyncio.run(run(settings, dry_run=True, limit=1, now=NOW)) == 0

    assert len(llm.requests) == 1
    assert "Newest Developer" in llm.bodies()[0]["messages"][1]["content"]
    expected = (
        "# Top 1 job offers\n\n"
        "1. **Newest Developer** · Acme · Remoto · remote · es\n"
        f"   {NOW:%Y-%m-%d} · {GOOD} · https://www.getonbrd.com/jobs/x\n"
        "   LLM score: 8/10 · motivo_score: Accessible to early-career candidates. · "
        "ingles: intermedio · remoto_latam: si · salario: null · seniority: semi_senior · "
        "stack: Python, PostgreSQL\n\n"
        "[\n"
        "  {\n"
        '    "source": "getonbrd",\n'
        '    "external_id": "x",\n'
        '    "title": "Newest Developer",\n'
        '    "company": "Acme",\n'
        '    "location": "Remoto",\n'
        '    "modality": "remote",\n'
        '    "salary": null,\n'
        f'    "summary": "{GOOD}",\n'
        '    "language": "es",\n'
        '    "url": "https://www.getonbrd.com/jobs/x",\n'
        f'    "published_at": "{NOW:%Y-%m-%dT%H:%M:%S}Z",\n'
        '    "seniority": null,\n'
        '    "stack": []\n'
        "  }\n"
        "]\n"
    )
    assert capsys.readouterr().out.encode() == expected.encode()


def test_score_rank_extracts_only_the_newest_candidates_once_and_selects_by_score(
    settings, ranking_offers, llm: FakeLLM, capsys, monkeypatch
):
    monkeypatch.setenv("RANK_BY", "score")
    monkeypatch.setenv("LLM_MAX_CANDIDATES", "2")
    settings = type(settings)(
        _env_file=None, PROFILE_PATH=settings.PROFILE_PATH, OPENROUTER_API_KEY="test-key"
    )
    llm.responses = [answer(GOOD, score=1), answer(GOOD, score=9)]

    assert asyncio.run(run(settings, dry_run=True, limit=1, now=NOW)) == 0

    messages = [body["messages"][1]["content"] for body in llm.bodies()]
    assert len(messages) == 2
    assert "Newest Developer" in messages[0]
    assert "Second Developer" in messages[1]
    out = capsys.readouterr().out
    assert [j["external_id"] for j in json.loads(out[out.index("[") :])] == ["second"]
    assert "LLM score: 9/10" in out


def test_score_rank_without_a_key_warns_and_uses_date_ranking(
    settings, ranking_offers, llm: FakeLLM, capsys, caplog, monkeypatch
):
    monkeypatch.setenv("RANK_BY", "score")
    monkeypatch.setenv("LLM_MAX_CANDIDATES", "1")
    settings = type(settings)(
        _env_file=None, PROFILE_PATH=settings.PROFILE_PATH, OPENROUTER_API_KEY=""
    )

    assert asyncio.run(run(settings, dry_run=True, limit=2, now=NOW)) == 0

    out = capsys.readouterr().out
    assert [j["external_id"] for j in json.loads(out[out.index("[") :])] == ["x", "second"]
    assert not llm.requests
    assert "OPENROUTER_API_KEY" in caplog.text
    assert "date ranking" in caplog.text


@respx.mock
def test_publishes_with_the_api_key_and_treats_409_as_already_published(settings, getonbrd_page):
    respx.get(GETONBRD_URL).respond(json=getonbrd_page)
    backend = respx.post(JOBS_URL).mock(
        side_effect=[httpx.Response(201), httpx.Response(409), httpx.Response(201)]
    )
    respx.get(JOBS_URL).respond(json={"items": [], "page": 1, "pages": 0, "total": 0})

    code = asyncio.run(run(settings, dry_run=False, limit=10, now=NOW))

    assert code == 0
    assert backend.call_count == 3
    request = backend.calls.last.request
    assert request.headers["X-API-Key"] == "k"
    body = json.loads(request.content)
    assert body["source"] == "getonbrd"
    assert set(body) == {
        "source",
        "external_id",
        "title",
        "company",
        "location",
        "modality",
        "salary",
        "summary",
        "language",
        "url",
        "published_at",
        "seniority",
        "stack",
    }
    assert body["seniority"] in {"trainee", "junior", "semi_senior", "senior", None}
    assert isinstance(body["stack"], list)


@respx.mock
def test_exits_1_when_every_source_fails(settings):
    respx.get(GETONBRD_URL).respond(500)

    assert asyncio.run(run(settings, dry_run=True, limit=10, now=NOW)) == 1


ASHBY_URL = "https://api.ashbyhq.com/posting-api/job-board/mural"
ASHBY_NOW = datetime.fromisoformat("2026-10-08T00:00:00+00:00")


def with_mural(settings):
    settings.PROFILE_PATH.write_text(
        "getonbrd_categories: [programming]\n"
        "ats_boards: [{ats: ashby, slug: mural, company: Mural}]\n"
        "tech_title_keywords: [engineer]\n",
        encoding="utf-8",
    )
    return settings


@respx.mock
def test_ats_offers_reach_the_top_when_get_on_board_fails(settings, capsys):
    respx.get(GETONBRD_URL).respond(500)
    mural = json.loads((FIXTURES / "ashby_mural.json").read_text(encoding="utf-8"))
    respx.get(ASHBY_URL).respond(json=mural)

    code = asyncio.run(run(with_mural(settings), dry_run=True, limit=10, now=ASHBY_NOW))

    out = capsys.readouterr().out
    printed = json.loads(out[out.index("[") :])
    assert code == 0
    assert [j["external_id"] for j in printed] == ["ab1be58a-fa75-48bd-90c1-8bdfac4336d2"]
    assert printed[0]["source"] == "ashby"


@respx.mock
def test_exits_1_when_get_on_board_and_every_board_fail(settings):
    respx.get(GETONBRD_URL).respond(500)
    respx.get(ASHBY_URL).respond(503)

    assert asyncio.run(run(with_mural(settings), dry_run=True, limit=10, now=NOW)) == 1


@respx.mock
def test_exits_1_when_every_publish_fails(settings, getonbrd_page):
    respx.get(GETONBRD_URL).respond(json=getonbrd_page)
    respx.post(JOBS_URL).respond(500)
    respx.get(JOBS_URL).respond(500)

    assert asyncio.run(run(settings, dry_run=False, limit=10, now=NOW)) == 1


def test_publishing_requires_an_api_key(settings):
    settings.BACKEND_API_KEY = ""
    with respx.mock:
        respx.get(GETONBRD_URL).respond(json={"data": [], "meta": {"total_pages": 1}})
        assert asyncio.run(run(settings, dry_run=False, limit=10, now=NOW)) == 1


@respx.mock
def test_publish_counts_outcomes_and_survives_connection_errors():
    respx.post(JOBS_URL).mock(
        side_effect=[
            httpx.Response(201),
            *[httpx.ConnectError("down")] * 3,  # retried, then given up
            httpx.Response(422),
        ]
    )

    async def go():
        async with make_client() as client:
            jobs = [job(external_id=str(i)) for i in range(3)]
            return await publish(client, BACKEND, "k", jobs)

    assert asyncio.run(go()) == {"created": 1, "failed": 2}


@respx.mock
def test_publish_payload_bytes_are_unchanged_except_for_the_extracted_summary():
    backend = respx.post(JOBS_URL).respond(201)
    extraction = Extraction(
        seniority="lead",
        stack=["Python"],
        remoto_latam="si",
        salario=None,
        ingles="avanzado",
        resumen_es=(
            "El equipo busca una persona para mantener las interfaces del servicio y mejorar "
            "su cobertura de pruebas. Se requiere experiencia con Python."
        ),
        score=8,
        motivo_score="The role is open to applicants in Latin America.",
    )
    enriched = job(description="Private description", seniority="junior", stack=["Docker"])
    enriched = enriched.model_copy(
        update={"summary": extraction.resumen_es, "extraction": extraction}
    )

    async def go():
        async with make_client() as client:
            return await publish(client, BACKEND, "k", [enriched])

    assert asyncio.run(go()) == {"created": 1}
    expected = {
        "source": "getonbrd",
        "external_id": "x",
        "title": "Backend Developer",
        "company": "Acme",
        "location": "Remoto",
        "modality": "remote",
        "salary": None,
        "summary": extraction.resumen_es,
        "language": "es",
        "url": "https://www.getonbrd.com/jobs/x",
        "published_at": NOW.isoformat().replace("+00:00", "Z"),
        "seniority": "junior",
        "stack": ["Docker"],
    }
    assert (
        backend.calls.last.request.content == httpx.Request("POST", JOBS_URL, json=expected).content
    )


@respx.mock
def test_publishing_without_a_backend_key_fails_before_any_fetch_or_llm_call(
    settings, llm: FakeLLM, caplog
):
    settings.BACKEND_API_KEY = ""
    settings.OPENROUTER_API_KEY = "test-key"
    source = respx.get(GETONBRD_URL)

    assert asyncio.run(run(settings, dry_run=False, limit=10, now=NOW)) == 1

    assert not source.called
    assert not llm.requests
    assert "BACKEND_API_KEY is required to publish" in caplog.text


@respx.mock
def test_offers_already_published_are_not_extracted(settings, getonbrd_page, llm: FakeLLM):
    settings.OPENROUTER_API_KEY = "test-key"
    respx.get(GETONBRD_URL).respond(json=getonbrd_page)
    respx.post(JOBS_URL).respond(201)
    first = "lead-voip-engineer-asterisk-vicidial-ringvex-llc-remote"
    respx.get(JOBS_URL).respond(
        json={
            "items": [{"id": 1, "source": "getonbrd", "external_id": first}],
            "page": 1,
            "pages": 1,
            "total": 1,
        }
    )
    llm.responses = [answer(GOOD)]

    assert asyncio.run(run(settings, dry_run=False, limit=10, now=NOW)) == 0

    assert len(llm.requests) == 2  # the top has 3 offers; the published one is skipped


@respx.mock
def test_a_dry_run_extracts_every_offer_and_never_reads_the_backend(
    settings, getonbrd_page, llm: FakeLLM
):
    settings.OPENROUTER_API_KEY = "test-key"
    respx.get(GETONBRD_URL).respond(json=getonbrd_page)
    listing = respx.get(JOBS_URL)
    llm.responses = [answer(GOOD)]

    asyncio.run(run(settings, dry_run=True, limit=10, now=NOW))

    assert len(llm.requests) == 3
    assert not listing.called


@pytest.mark.parametrize("value", ["0", "-1", "x"])
def test_limit_must_be_a_positive_integer(value):
    with pytest.raises(SystemExit) as exc:
        main(["--dry-run", "--limit", value])
    assert exc.value.code == 2


@pytest.mark.parametrize("name", ["TOP_N", "LLM_MAX_CANDIDATES", "MAX_AGE_DAYS"])
def test_counts_in_settings_must_be_positive(settings, name):
    with pytest.raises(ValidationError):
        type(settings)(_env_file=None, **{name: 0})


@respx.mock
def test_publish_retries_server_errors_and_a_409_after_a_retry_is_a_duplicate():
    respx.post(JOBS_URL).mock(
        side_effect=[
            httpx.Response(503),
            httpx.Response(201),
            httpx.ConnectError("down"),
            httpx.Response(409),
            httpx.Response(500),
            httpx.Response(500),
            httpx.Response(500),
        ]
    )

    async def go():
        async with make_client() as client:
            jobs = [job(external_id=str(i)) for i in range(3)]
            return await publish(client, BACKEND, "k", jobs)

    assert asyncio.run(go()) == {"created": 1, "duplicate": 1, "failed": 1}
