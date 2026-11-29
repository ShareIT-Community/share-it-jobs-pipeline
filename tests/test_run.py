import asyncio
import json
from datetime import datetime

import httpx
import respx

from pipeline.__main__ import run
from pipeline.http import make_client
from pipeline.models import Extraction
from pipeline.publish import publish
from tests.conftest import BACKEND, FIXTURES, GETONBRD_URL, JOBS_URL, NOW, job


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
        side_effect=[httpx.Response(201), httpx.ConnectError("down"), httpx.Response(422)]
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
