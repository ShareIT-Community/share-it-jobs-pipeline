import asyncio
import json
from datetime import UTC, datetime, timedelta

import httpx
import respx

from pipeline.__main__ import run
from pipeline.http import make_client
from pipeline.sources import himalayas
from tests.conftest import FIXTURES, GETONBRD_URL, JOBS_URL

SEARCH = himalayas.SEARCH_URL
# One hour after the newest offer in the recorded fixture.
NOW = datetime.fromtimestamp(1795877387 + 3600, UTC)
KEYWORDS = ["engineer", "data", "developer"]
AI_ENGINEER = (
    "companies/tuxcare-inc/jobs/associate-gtm-ai-engineer-sales-marketing-remote-work-latam"
)


def recorded() -> dict:
    return json.loads((FIXTURES / "himalayas_entry_ar.json").read_text(encoding="utf-8"))


def fetch(seniority=("Entry-level",), api_key="", since=NOW - timedelta(days=7)):
    async def go():
        async with make_client() as client:
            return await himalayas.fetch(client, list(seniority), "AR", KEYWORDS, since, api_key)

    return asyncio.run(go())


@respx.mock
def test_keeps_tech_offers_with_the_application_link_unchanged():
    route = respx.get(SEARCH).mock(
        side_effect=[httpx.Response(200, json=recorded()), httpx.Response(200, json={"jobs": []})]
    )

    jobs, failed = fetch(api_key="hml_secret")

    assert failed == 0
    assert [j.title for j in jobs] == [
        "Associate GTM AI Engineer, Sales & Marketing (remote work, LATAM)",
        "Data Operations Associate, Expert Talent Pool",
    ]  # chat support and illustrator are not tech titles
    ai, data = jobs
    assert ai.source == "himalayas"
    assert ai.external_id == AI_ENGINEER
    assert ai.url.startswith(f"https://himalayas.app/{AI_ENGINEER}")
    assert ai.url.endswith("utm_source=api")
    assert (ai.modality, ai.location, ai.company) == ("remote", "Argentina", "TuxCare Inc.")
    assert data.seniority == "junior"  # Entry-level wins over "Expert" in the title
    assert data.salary == "USD 20-40/hora"
    assert data.location == "Remoto (todo el mundo)"
    params = route.calls[0].request.url.params
    assert (params["country"], params["seniority"], params["sort"]) == (
        "AR",
        "Entry-level",
        "recent",
    )
    assert route.calls[0].request.headers["Authorization"] == "Bearer hml_secret"


@respx.mock
def test_sends_no_authorization_without_a_key():
    route = respx.get(SEARCH).respond(json={"jobs": []})

    fetch(api_key="")

    assert "Authorization" not in route.calls[0].request.headers


@respx.mock
def test_stops_at_the_first_page_older_than_the_window():
    route = respx.get(SEARCH).respond(json=recorded())

    fetch(since=NOW - timedelta(hours=2))  # the page's oldest offer is older than that

    assert route.call_count == 1


@respx.mock
def test_an_empty_seniority_list_turns_the_source_off():
    route = respx.get(SEARCH)

    assert fetch(seniority=()) == ([], 0)
    assert not route.called


@respx.mock
def test_a_failing_search_counts_as_one_failed_source():
    respx.get(SEARCH).respond(503)

    assert fetch() == ([], 1)


def test_seniority_from_himalayas_levels():
    def level(seniority, title="Developer", employment="Full Time"):
        item = {"seniority": seniority, "title": title, "employmentType": employment}
        return himalayas._seniority(item)

    assert level(["Mid-level", "Entry-level"]) == "junior"  # the lowest one
    assert level(["Entry-level"], employment="Intern") == "trainee"
    assert level(["Entry-level"], title="Trainee Developer") == "trainee"
    assert level(["Mid-level"]) == "semi_senior"
    assert level([], title="Sr. Developer") == "senior"  # no level: the title decides


def with_himalayas(settings):
    settings.PROFILE_PATH.write_text(
        "getonbrd_categories: [programming]\n"
        "himalayas_seniority: [Entry-level]\n"
        "tech_title_keywords: [engineer]\n",
        encoding="utf-8",
    )
    settings.HIMALAYAS_API_KEY = "hml_secret"
    return settings


def job_url(external_id: str) -> str:
    return himalayas.JOB_URL.format(external_id)


@respx.mock
def test_deletes_himalayas_offers_only_when_himalayas_says_closed(settings, getonbrd_page):
    respx.get(GETONBRD_URL).respond(json=getonbrd_page)
    respx.get(SEARCH).respond(json={"jobs": []})
    respx.post(JOBS_URL).respond(201)
    respx.get(JOBS_URL).respond(
        json={
            "items": [
                {"id": 1, "source": "himalayas", "external_id": "companies/a/jobs/open"},
                {"id": 2, "source": "himalayas", "external_id": "companies/a/jobs/closed"},
                {"id": 3, "source": "himalayas", "external_id": "companies/a/jobs/down"},
            ],
            "page": 1,
            "pages": 1,
            "total": 3,
        }
    )
    respx.get(job_url("companies/a/jobs/open")).respond(200, json={"job": {}})
    closed = respx.get(job_url("companies/a/jobs/closed")).respond(410)
    respx.get(job_url("companies/a/jobs/down")).respond(404)
    deleted = respx.delete(url__startswith=f"{JOBS_URL}/").respond(204)

    code = asyncio.run(run(with_himalayas(settings), dry_run=False, limit=10, now=NOW))

    assert code == 0
    assert [c.request.url.path for c in deleted.calls] == ["/api/v1/jobs/2"]
    assert closed.calls.last.request.headers["Authorization"] == "Bearer hml_secret"


@respx.mock
def test_himalayas_alone_reaches_the_top_when_get_on_board_fails(settings, capsys):
    respx.get(GETONBRD_URL).respond(500)
    respx.get(SEARCH).mock(
        side_effect=[httpx.Response(200, json=recorded()), httpx.Response(200, json={"jobs": []})]
    )

    code = asyncio.run(run(with_himalayas(settings), dry_run=True, limit=10, now=NOW))

    out = capsys.readouterr().out
    printed = json.loads(out[out.index("[") :])
    assert code == 0
    assert [j["external_id"] for j in printed] == [AI_ENGINEER]


@respx.mock
def test_exits_1_when_get_on_board_and_himalayas_fail(settings):
    respx.get(GETONBRD_URL).respond(500)
    respx.get(SEARCH).respond(503)

    assert asyncio.run(run(with_himalayas(settings), dry_run=True, limit=10, now=NOW)) == 1


@respx.mock
def test_a_check_that_is_not_json_keeps_that_offer_and_prunes_the_rest(settings, getonbrd_page):
    respx.get(GETONBRD_URL).respond(json=getonbrd_page)
    respx.get(SEARCH).respond(json={"jobs": []})
    respx.post(JOBS_URL).respond(201)
    respx.get(JOBS_URL).respond(
        json={
            "items": [
                {"id": 1, "source": "himalayas", "external_id": "companies/a/jobs/challenge"},
                {"id": 2, "source": "getonbrd", "external_id": "closed-offer"},
            ],
            "page": 1,
            "pages": 1,
            "total": 2,
        }
    )
    respx.get(job_url("companies/a/jobs/challenge")).respond(200, text="<html>challenge</html>")
    deleted = respx.delete(url__startswith=f"{JOBS_URL}/").respond(204)

    asyncio.run(run(with_himalayas(settings), dry_run=False, limit=10, now=NOW))

    assert [c.request.url.path for c in deleted.calls] == ["/api/v1/jobs/2"]


@respx.mock
def test_a_search_with_a_non_json_or_non_object_body_counts_as_failed():
    route = respx.get(SEARCH)
    route.respond(200, text="oops")
    assert fetch() == ([], 1)
    route.respond(json=[1])
    assert fetch() == ([], 1)
