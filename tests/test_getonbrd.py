import asyncio
from datetime import UTC, datetime

import httpx
import respx

from pipeline.http import make_client
from pipeline.sources import getonbrd
from tests.conftest import GETONBRD_URL

OTHER_URL = "https://www.getonbrd.com/api/v0/categories/design-ux/jobs"


def fetch(categories: list[str]):
    async def go():
        async with make_client() as client:
            result = await getonbrd.fetch(client, categories, "AR")
            return result.jobs, result.failed

    return asyncio.run(go())


@respx.mock
def test_normalizes_the_recorded_response(getonbrd_page):
    route = respx.get(GETONBRD_URL).respond(json=getonbrd_page)

    jobs, failed = fetch(["programming"])

    assert failed == 0
    assert len(jobs) == len(getonbrd_page["data"])
    params = route.calls.last.request.url.params
    assert params["country_code"] == "AR"
    assert "shareit-jobs-pipeline" in route.calls.last.request.headers["User-Agent"]
    first = jobs[0]
    assert first.external_id == "lead-voip-engineer-asterisk-vicidial-ringvex-llc-remote"
    assert first.company == "RingVex LLC"
    assert first.modality == "remote"
    assert first.location == "Remoto"
    assert first.salary == "USD 5000-7000/mes"
    assert first.language == "en"
    assert first.url.startswith("https://www.getonbrd.com/jobs/")
    assert first.seniority == "senior"  # Get on Board's own seniority field
    assert first.stack == ["PHP", "MySQL", "Linux"]  # tags Asterisk, VoIP, SIP are not in the list
    assert first.published_at == datetime.fromtimestamp(1795680197, UTC)
    assert first.summary.startswith("Senior · Remoto · Asterisk")


@respx.mock
def test_detects_spanish_even_when_the_api_says_en(getonbrd_page):
    # Recorded offer: written in Spanish, but Get on Board reports lang "en".
    respx.get(GETONBRD_URL).respond(json=getonbrd_page)

    jobs, _ = fetch(["programming"])

    lira = next(j for j in jobs if j.company == "Lira Development")
    assert lira.language == "es"


@respx.mock
def test_follows_pages_until_total_pages(getonbrd_page):
    first = {**getonbrd_page, "meta": {"page": 1, "per_page": 100, "total_pages": 2}}
    second = {"data": getonbrd_page["data"][:1], "meta": {"page": 2, "total_pages": 2}}
    route = respx.get(GETONBRD_URL).mock(
        side_effect=[httpx.Response(200, json=first), httpx.Response(200, json=second)]
    )

    jobs, _ = fetch(["programming"])

    assert route.call_count == 2
    assert len(jobs) == len(getonbrd_page["data"]) + 1


@respx.mock
def test_a_failing_category_is_logged_and_the_rest_continue(getonbrd_page):
    respx.get(GETONBRD_URL).respond(json=getonbrd_page)
    failing = respx.get(OTHER_URL).respond(503)

    jobs, failed = fetch(["programming", "design-ux"])

    assert failed == 1
    assert failing.call_count == 3  # retried with backoff before giving up
    assert len(jobs) == len(getonbrd_page["data"])


@respx.mock
def test_skips_malformed_offers(getonbrd_page):
    broken = {"id": "broken", "attributes": {"title": "x"}}
    page = {**getonbrd_page, "data": [broken, *getonbrd_page["data"][:2]]}
    respx.get(GETONBRD_URL).respond(json=page)

    jobs, _ = fetch(["programming"])

    assert [j.external_id for j in jobs] == [i["id"] for i in getonbrd_page["data"][:2]]


@respx.mock
def test_a_category_past_the_page_limit_counts_as_failed_but_keeps_its_offers(getonbrd_page):
    # Offers past the last page read are unknown: closed-offer pruning must skip this source.
    page = {**getonbrd_page, "meta": {"page": 1, "per_page": 100, "total_pages": 99}}
    respx.get(GETONBRD_URL).respond(json=page)

    jobs, failed = fetch(["programming"])

    assert failed == 1
    assert len(jobs) == len(getonbrd_page["data"]) * getonbrd.MAX_PAGES


@respx.mock
def test_a_non_json_or_non_object_body_fails_only_that_category(getonbrd_page):
    respx.get(GETONBRD_URL).respond(json=getonbrd_page)
    respx.get(OTHER_URL).respond(200, text="<html>maintenance</html>")
    third = "https://www.getonbrd.com/api/v0/categories/data-science/jobs"
    respx.get(third).respond(json=[1, 2])

    jobs, failed = fetch(["programming", "design-ux", "data-science"])

    assert failed == 2
    assert len(jobs) == len(getonbrd_page["data"])
