import asyncio

import httpx
import pytest
import respx

from pipeline.http import get_json, make_client

URL = "https://api.example.test/jobs"


def call() -> object:
    async def go():
        async with make_client() as client:
            return await get_json(client, URL, params={})

    return asyncio.run(go())


@pytest.mark.parametrize("status", [429, 500, 502, 503])
@respx.mock
def test_retryable_statuses_are_retried_until_one_succeeds(status):
    route = respx.get(URL).mock(
        side_effect=[httpx.Response(status), httpx.Response(status), httpx.Response(200, json=[1])]
    )

    assert call() == [1]
    assert route.call_count == 3


@respx.mock
def test_gives_up_after_three_attempts_and_raises_the_last_error():
    route = respx.get(URL).respond(503)

    with pytest.raises(httpx.HTTPStatusError):
        call()
    assert route.call_count == 3


@pytest.mark.parametrize("status", [400, 401, 403, 404, 410])
@respx.mock
def test_other_client_errors_fail_at_once(status):
    route = respx.get(URL).respond(status)

    with pytest.raises(httpx.HTTPStatusError):
        call()
    assert route.call_count == 1


@respx.mock
def test_transport_errors_are_retried():
    route = respx.get(URL).mock(
        side_effect=[httpx.ConnectError("down"), httpx.Response(200, json=2)]
    )

    assert call() == 2
    assert route.call_count == 2
