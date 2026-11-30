import asyncio
import json
from datetime import datetime

import respx

from pipeline.http import make_client
from pipeline.settings import Board
from pipeline.sources import ats
from tests.conftest import FIXTURES

GREENHOUSE_URL = "https://boards-api.greenhouse.io/v1/boards/clara/jobs"
LEVER_URL = "https://api.lever.co/v0/postings/despegar"
ASHBY_URL = "https://api.ashbyhq.com/posting-api/job-board/mural"
KEYWORDS = ["engineer", "data", "developer"]

CLARA = Board(ats="greenhouse", slug="clara", company="Clara")
DESPEGAR = Board(ats="lever", slug="despegar", company="Despegar")
MURAL = Board(ats="ashby", slug="mural", company="Mural")


def fixture(name: str):
    return json.loads((FIXTURES / name).read_text(encoding="utf-8"))


def fetch(boards: list[Board], keywords: list[str] = KEYWORDS):
    async def go():
        async with make_client() as client:
            result = await ats.fetch(client, boards, keywords)
            return result.jobs, result.failed

    return asyncio.run(go())


def test_open_to_argentina():
    for location in [
        "Buenos Aires / C / Argentina",
        "LatAm / Panama",
        "Remote, Global",
        "Remote, AMER",
        "Home Based - Americas",
        "Remote - Worldwide",
    ]:
        assert ats.is_open_to_argentina(location), location
    for location in ["Canada Remote", "NAMER [remote]", "Mexico City / CDMX / Mexico", ""]:
        assert not ats.is_open_to_argentina(location), location


def test_greenhouse_keeps_offers_open_to_argentina():
    jobs = [
        ats.parse("greenhouse", item, "Clara") for item in fixture("greenhouse_clara.json")["jobs"]
    ]

    kept = [j for j in jobs if j]
    assert len(kept) == 1  # the Mexico City offer is dropped
    job = kept[0]
    assert job.source == "greenhouse"
    assert job.external_id == "5283288007"
    assert job.title == "AI CRM Analyst - Hybrid"
    assert job.company == "Clara"
    assert "Argentina" in job.location
    assert job.modality == "hybrid"
    assert job.language == "en"
    assert job.url == "https://job-boards.greenhouse.io/clara/jobs/5283288007"
    assert job.published_at == datetime.fromisoformat("2026-11-03T13:58:52-05:00")
    assert job.summary == "Híbrido · Marketing/ GTM"


@respx.mock
def test_lever_keeps_only_tech_titles_open_to_argentina():
    route = respx.get(LEVER_URL).respond(json=fixture("lever_despegar.json"))

    jobs, failed = fetch([DESPEGAR])

    assert failed == 0
    assert route.calls.last.request.url.params["mode"] == "json"
    assert [j.title for j in jobs] == ["Sr Data Scientist"]  # Finance (AR) and Brazil dropped
    job = jobs[0]
    assert job.source == "lever"
    assert job.external_id == "bbca5db4-84c1-49d9-b22f-1869a630c7a7"
    assert job.modality == "hybrid"
    assert job.location == "Buenos Aires"
    assert job.language == "es"
    assert job.url == "https://jobs.lever.co/despegar/bbca5db4-84c1-49d9-b22f-1869a630c7a7"
    assert job.summary == "Híbrido · Marketing Performance"
    assert job.seniority == "senior"  # "Sr" in the title


@respx.mock
def test_ashby_normalizes_remote_offers_for_argentina():
    route = respx.get(ASHBY_URL).respond(json=fixture("ashby_mural.json"))

    jobs, _ = fetch([MURAL])

    assert route.calls.last.request.url.params["includeCompensation"] == "true"
    assert [j.external_id for j in jobs] == [
        "3493ea21-5b96-4383-964a-996249db3a14",
        "ab1be58a-fa75-48bd-90c1-8bdfac4336d2",
        "a279544b-33e8-4dc7-91f9-75fb0310917e",
    ]
    assert (
        jobs[2].location == "Canada Remote / Argentina Remote"
    )  # open through a secondary location
    job = jobs[0]
    assert job.source == "ashby"
    assert job.title == "Senior Software Engineer, Growth"
    assert job.location == "Argentina Remote"
    assert job.modality == "remote"
    assert job.salary is None
    assert job.language == "en"
    assert job.url == "https://jobs.ashbyhq.com/mural/3493ea21-5b96-4383-964a-996249db3a14"


@respx.mock
def test_greenhouse_drops_non_tech_titles():
    respx.get(GREENHOUSE_URL).respond(json=fixture("greenhouse_clara.json"))

    assert fetch([CLARA])[0] == []
    assert [j.title for j in fetch([CLARA], ["analyst"])[0]] == ["AI CRM Analyst - Hybrid"]


@respx.mock
def test_a_failing_board_is_logged_and_the_rest_continue():
    respx.get(ASHBY_URL).respond(json=fixture("ashby_mural.json"))
    failing = respx.get(LEVER_URL).respond(404)

    jobs, failed = fetch([DESPEGAR, MURAL])

    assert failed == 1
    assert failing.call_count == 1  # 404 is not retried
    assert len(jobs) == 3


@respx.mock
def test_skips_malformed_offers():
    page = fixture("ashby_mural.json")
    page["jobs"].insert(0, {"id": "broken", "title": "Engineer"})
    respx.get(ASHBY_URL).respond(json=page)

    jobs, failed = fetch([MURAL])

    assert failed == 0
    assert len(jobs) == 3


def test_open_to_argentina_rejects_a_city_name_in_another_country():
    for location in ["Córdoba, Spain", "Rosario, France", "Cordoba, Colombia"]:
        assert not ats.is_open_to_argentina(location), location
    for location in [
        "Córdoba",
        "Córdoba, Argentina",
        "Rosario, Santa Fe",
        "Buenos Aires",
        "Remote - LATAM",
        "Remote - Worldwide",
        "Global",
    ]:
        assert ats.is_open_to_argentina(location), location


def test_greenhouse_modality_reads_the_description_when_title_and_location_do_not_say():
    def job(content: str):
        item = {
            "id": 1,
            "title": "Backend Engineer",
            "location": {"name": "Buenos Aires"},
            "content": content,
            "absolute_url": "https://example.com/1",
            "first_published": "2026-11-03T13:58:52-05:00",
        }
        parsed = ats.parse("greenhouse", item, "Acme")
        assert parsed is not None
        return parsed

    assert job("This is a fully remote role.").modality == "remote"
    assert job("Hybrid schedule, 3 days in the office.").modality == "hybrid"
    assert job("Work from our office.").modality == "onsite"


@respx.mock
def test_a_board_with_a_non_json_body_counts_as_failed():
    respx.get(LEVER_URL).respond(200, text="not json")
    respx.get(ASHBY_URL).respond(json=[1])

    jobs, failed = fetch([DESPEGAR, MURAL])

    assert (jobs, failed) == ([], 2)


def test_open_to_argentina_accepts_ambiguous_cities_in_a_joined_location_list():
    # Lever joins allLocations with " / "; each part is checked on its own.
    assert ats.is_open_to_argentina("Córdoba / Rosario")
    assert ats.is_open_to_argentina("Madrid / Córdoba")
    assert not ats.is_open_to_argentina("Córdoba, Spain / Madrid")
