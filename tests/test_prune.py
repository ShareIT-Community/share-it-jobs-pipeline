import asyncio
from typing import Any

import httpx
import pytest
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
                offer(4, "greenhouse", "123"),  # no Greenhouse board is configured any more
            ]
        )
    )

    assert asyncio.run(run(settings, dry_run=False, limit=10, now=NOW)) == 0

    assert listing.calls.last.request.url.params["per_page"] == "100"
    assert deleted_ids(deleted) == ["2", "4"]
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


@pytest.mark.parametrize(
    "pages",
    [
        [page([{"id": 1, "source": "getonbrd"}])],
        [page([offer(1, "getonbrd", "closed-offer")], pages=0)],
        [
            page([offer(1, "getonbrd", "closed-offer")], pages=2),
            page([offer(2, "getonbrd", "possibly-open")], number=1, pages=2),
        ],
    ],
    ids=["missing-external-id", "items-with-zero-pages", "incorrect-later-page-number"],
)
@respx.mock
def test_a_malformed_backend_listing_allows_publish_but_prevents_prune(
    settings, getonbrd_page, pages
):
    respx.get(GETONBRD_URL).respond(json=getonbrd_page)
    _, deleted = mock_backend(*pages)

    assert asyncio.run(run(settings, dry_run=False, limit=10, now=NOW)) == 0

    assert any(call.request.method == "POST" for call in respx.calls)
    assert not deleted.called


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


def listed_ids(getonbrd_page, n: int) -> list[str]:
    return [item["id"] for item in getonbrd_page["data"][:n]]


@respx.mock
def test_removing_the_last_board_of_an_ats_deletes_its_offers(settings, getonbrd_page):
    respx.get(GETONBRD_URL).respond(json=getonbrd_page)  # profile has no lever board any more
    _, deleted = mock_backend(
        page([offer(1, "getonbrd", OPEN), offer(2, "lever", "gone"), offer(3, "manual", None)])
    )

    asyncio.run(run(settings, dry_run=False, limit=10, now=NOW))

    assert deleted_ids(deleted) == ["2"]


@respx.mock
def test_a_failed_listing_keeps_offers_of_a_still_configured_board(settings, getonbrd_page):
    settings.PROFILE_PATH.write_text(
        "getonbrd_categories: [programming]\n"
        "ats_boards: [{ats: lever, slug: acme, company: Acme}]\n",
        encoding="utf-8",
    )
    respx.get(GETONBRD_URL).respond(json=getonbrd_page)
    respx.get("https://api.lever.co/v0/postings/acme").respond(503)
    _, deleted = mock_backend(page([offer(2, "lever", "x"), offer(3, "greenhouse", "y")]))

    asyncio.run(run(settings, dry_run=False, limit=10, now=NOW))

    assert deleted_ids(deleted) == ["3"]  # lever failed: kept; greenhouse has no board: removed


@respx.mock
def test_guard_blocks_a_source_when_more_than_the_share_would_go(settings, getonbrd_page, caplog):
    respx.get(GETONBRD_URL).respond(json=getonbrd_page)
    live = listed_ids(getonbrd_page, 1)
    _, deleted = mock_backend(
        page(
            [offer(1, "getonbrd", live[0])]
            + [offer(i, "getonbrd", f"closed-{i}") for i in (2, 3, 4)]
            + [offer(9, "manual", None)]
        )
    )

    assert asyncio.run(run(settings, dry_run=False, limit=10, now=NOW)) == 0

    assert not deleted.called  # 3 of 4 is above 0.5
    assert "getonbrd" in caplog.text
    assert "3 of 4" in caplog.text


@respx.mock
def test_guard_allows_exactly_the_share_and_below(settings, getonbrd_page):
    respx.get(GETONBRD_URL).respond(json=getonbrd_page)
    live = listed_ids(getonbrd_page, 2)
    _, deleted = mock_backend(
        page(
            [offer(1, "getonbrd", live[0]), offer(2, "getonbrd", live[1])]
            + [offer(i, "getonbrd", f"closed-{i}") for i in (3, 4)]
        )
    )

    asyncio.run(run(settings, dry_run=False, limit=10, now=NOW))

    assert deleted_ids(deleted) == ["3", "4"]  # 2 of 4 is exactly 0.5: allowed


@respx.mock
def test_guard_exempts_sources_with_fewer_than_four_published_offers(settings, getonbrd_page):
    respx.get(GETONBRD_URL).respond(json=getonbrd_page)
    _, deleted = mock_backend(page([offer(i, "getonbrd", f"closed-{i}") for i in (1, 2, 3)]))

    asyncio.run(run(settings, dry_run=False, limit=10, now=NOW))

    assert deleted_ids(deleted) == ["1", "2", "3"]


@respx.mock
def test_guard_is_per_source_and_never_applies_to_himalayas_exact_checks(settings, getonbrd_page):
    respx.get(GETONBRD_URL).respond(json=getonbrd_page)
    respx.get(url__startswith="https://himalayas.app/").respond(410)
    live = listed_ids(getonbrd_page, 4)
    _, deleted = mock_backend(
        page(
            [offer(i, "getonbrd", live[i]) for i in range(4)]
            + [offer(10 + i, "himalayas", f"h{i}") for i in range(4)]
            + [offer(20 + i, "lever", f"l{i}") for i in range(4)]
        )
    )

    asyncio.run(run(settings, dry_run=False, limit=10, now=NOW))

    # Himalayas 410 deletes all four; lever (no board, 4 of 4) is blocked; getonbrd is intact.
    assert sorted(deleted_ids(deleted)) == ["10", "11", "12", "13"]


@respx.mock
def test_a_delete_that_hits_a_server_error_is_retried(settings, getonbrd_page):
    respx.get(GETONBRD_URL).respond(json=getonbrd_page)
    respx.post(JOBS_URL).respond(201)
    respx.get(JOBS_URL).mock(
        side_effect=[
            httpx.Response(502),
            httpx.Response(200, json=page([offer(2, "getonbrd", "closed-offer")])),
        ]
    )
    deleted = respx.delete(url__startswith=f"{JOBS_URL}/").mock(
        side_effect=[httpx.Response(503), httpx.Response(204)]
    )

    asyncio.run(run(settings, dry_run=False, limit=10, now=NOW))

    assert deleted_ids(deleted) == ["2", "2"]
