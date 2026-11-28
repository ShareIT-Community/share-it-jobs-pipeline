import asyncio
from typing import Any

import httpx
import respx

from pipeline.__main__ import run
from tests.conftest import GETONBRD_URL, JOBS_URL, NOW

OPEN = "lead-voip-engineer-asterisk-vicidial-ringvex-llc-remote"  # in the recorded listing
OTHER_URL = "https://www.getonbrd.com/api/v0/categories/design-ux/jobs"


def offer(id: int, source: str, external_id: str | None) -> dict[str, Any]:
    return {"id": id, "source": source, "external_id": external_id}


def page(items, number=1, pages=1):
    return {"items": items, "page": number, "pages": pages, "total": len(items)}


def mock_backend(*pages):
    respx.post(JOBS_URL).respond(201)
    listing = respx.get(JOBS_URL).mock(side_effect=[httpx.Response(200, json=p) for p in pages])
    deleted = respx.delete(url__startswith=f"{JOBS_URL}/").respond(204)
    return listing, deleted


def deleted_ids(route) -> list[str]:
    return [c.request.url.path.rsplit("/", 1)[1] for c in route.calls]


@respx.mock
def test_deletes_pipeline_offers_their_source_no_longer_lists(settings, getonbrd_page):
    respx.get(GETONBRD_URL).respond(json=getonbrd_page)
    listing, deleted = mock_backend(
        page(
            [
                offer(1, "getonbrd", OPEN),
                offer(2, "getonbrd", "closed-offer"),
                offer(3, "manual", None),
                offer(4, "greenhouse", "123"),  # no Greenhouse board was fetched this run
            ]
        )
    )

    assert asyncio.run(run(settings, dry_run=False, limit=10, now=NOW)) == 0

    assert listing.calls.last.request.url.params["per_page"] == "100"
    assert deleted_ids(deleted) == ["2"]
    assert deleted.calls.last.request.headers["X-API-Key"] == "k"


@respx.mock
def test_reads_every_page_of_published_offers(settings, getonbrd_page):
    respx.get(GETONBRD_URL).respond(json=getonbrd_page)
    listing, deleted = mock_backend(
        page([offer(1, "getonbrd", OPEN)], 1, 2),
        page([offer(2, "getonbrd", "closed-offer")], 2, 2),
    )

    asyncio.run(run(settings, dry_run=False, limit=10, now=NOW))

    assert [c.request.url.params["page"] for c in listing.calls] == ["1", "2"]
    assert deleted_ids(deleted) == ["2"]


@respx.mock
def test_keeps_offers_of_a_source_that_failed_or_listed_nothing(settings, getonbrd_page):
    settings.PROFILE_PATH.write_text("getonbrd_categories: [programming, design-ux]\n")
    respx.get(GETONBRD_URL).respond(json=getonbrd_page)
    respx.get(OTHER_URL).respond(500)
    _, deleted = mock_backend(page([offer(2, "getonbrd", "closed-offer")]))

    asyncio.run(run(settings, dry_run=False, limit=10, now=NOW))

    assert not deleted.called  # the listing is incomplete: absence proves nothing

    settings.PROFILE_PATH.write_text("getonbrd_categories: [programming]\n")
    respx.get(GETONBRD_URL).respond(json={"data": [], "meta": {"total_pages": 1}})
    respx.get(JOBS_URL).respond(json=page([offer(2, "getonbrd", "closed-offer")]))

    asyncio.run(run(settings, dry_run=False, limit=10, now=NOW))

    assert not deleted.called  # an empty listing looks like an outage, not like every offer closed


@respx.mock
def test_a_failing_prune_never_fails_the_run(settings, getonbrd_page):
    respx.get(GETONBRD_URL).respond(json=getonbrd_page)
    respx.post(JOBS_URL).respond(201)
    respx.get(JOBS_URL).respond(503)

    assert asyncio.run(run(settings, dry_run=False, limit=10, now=NOW)) == 0


@respx.mock
def test_dry_run_never_reads_or_deletes_published_offers(settings, getonbrd_page):
    respx.get(GETONBRD_URL).respond(json=getonbrd_page)
    listing = respx.get(JOBS_URL)
    deleted = respx.delete(url__startswith=f"{JOBS_URL}/")

    asyncio.run(run(settings, dry_run=True, limit=10, now=NOW))

    assert not listing.called
    assert not deleted.called


@respx.mock
def test_a_failing_board_keeps_every_board_offer(settings, getonbrd_page):
    settings.PROFILE_PATH.write_text(
        "getonbrd_categories: [programming]\n"
        "ats_boards: [{ats: ashby, slug: mural, company: Mural}]\n",
        encoding="utf-8",
    )
    respx.get(GETONBRD_URL).respond(json=getonbrd_page)
    respx.get("https://api.ashbyhq.com/posting-api/job-board/mural").respond(503)
    _, deleted = mock_backend(
        page([offer(1, "ashby", "closed-board-offer"), offer(2, "getonbrd", "closed-offer")])
    )

    asyncio.run(run(settings, dry_run=False, limit=10, now=NOW))

    assert deleted_ids(deleted) == ["2"]
