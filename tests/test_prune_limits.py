import asyncio
from datetime import UTC, datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock, call

import httpx
import respx

from pipeline.__main__ import run
from pipeline.publish import PublishedOffer, prune
from tests.conftest import GETONBRD_URL, NOW
from tests.test_himalayas import SEARCH, job_url, with_himalayas
from tests.test_prune import deleted_ids, mock_backend, offer, page


def set_scan_day(monkeypatch, day):
    monkeypatch.setattr(
        "pipeline.publish.datetime",
        SimpleNamespace(now=lambda _tz: datetime(2026, 11, day, tzinfo=UTC)),
        raising=False,
    )


@respx.mock
def test_himalayas_rate_limit_stops_remaining_checks_without_blocking_other_prune(
    settings, getonbrd_page, monkeypatch
):
    set_scan_day(monkeypatch, 24)  # The UTC ordinal is divisible by three.
    respx.get(GETONBRD_URL).respond(json=getonbrd_page)
    respx.get(SEARCH).respond(json={"jobs": []})
    _, deleted = mock_backend(
        page(
            [
                offer(1, "himalayas", "companies/a/jobs/closed"),
                offer(2, "himalayas", "companies/a/jobs/limited"),
                offer(3, "himalayas", "companies/a/jobs/deferred"),
                offer(4, "getonbrd", "closed"),
            ]
        )
    )
    respx.get(job_url("companies/a/jobs/closed")).respond(410)
    limited = respx.get(job_url("companies/a/jobs/limited")).respond(429)
    deferred = respx.get(job_url("companies/a/jobs/deferred")).respond(410)

    assert asyncio.run(run(with_himalayas(settings), dry_run=False, limit=10, now=NOW)) == 0

    assert limited.call_count == 3  # Exhaust the ordinary retry policy first.
    assert not deferred.called
    assert deleted_ids(deleted) == ["1", "4"]


def detail_probe(check):
    offers = [
        PublishedOffer(id=1, source="himalayas", external_id="first"),
        PublishedOffer(id=2, source="himalayas", external_id="second"),
    ]

    async def go():
        async with httpx.AsyncClient(
            transport=httpx.MockTransport(lambda _: httpx.Response(204))
        ) as client:
            return await prune(
                client, "http://backend.test", "key", offers, {}, {"himalayas": check}
            )

    return asyncio.run(go())


def test_prune_rotates_detail_checks_that_exceed_the_count_budget(monkeypatch):
    monkeypatch.setattr("pipeline.publish.MAX_DETAIL_CHECKS", 1, raising=False)
    check = AsyncMock(return_value=False)

    set_scan_day(monkeypatch, 24)
    assert detail_probe(check) == {"unchecked": 1}
    set_scan_day(monkeypatch, 25)
    assert detail_probe(check) == {"unchecked": 1}

    assert check.await_args_list == [call("first"), call("second")]


def test_prune_cancels_in_flight_detail_check_at_time_budget(monkeypatch):
    monkeypatch.setattr("pipeline.publish.DETAIL_CHECK_SECONDS", 0.01, raising=False)
    check_started = []

    async def check(offer_id):
        check_started.append(offer_id)
        await asyncio.sleep(0.05)
        return True

    assert detail_probe(check) == {"unchecked": 2}
    assert len(check_started) == 1
