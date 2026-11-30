from typing import Any

import httpx
from tenacity import (
    retry,
    retry_if_exception,
    stop_after_attempt,
    wait_exponential,
)

USER_AGENT = "shareit-jobs-pipeline (+https://github.com/ShareIT-Community/share-it-jobs-pipeline)"
TIMEOUT = httpx.Timeout(15.0, connect=5.0)


def _retryable_status(status: int) -> bool:
    return status == 429 or status >= 500


def _retryable(exc: BaseException) -> bool:
    if isinstance(exc, httpx.HTTPStatusError):
        return _retryable_status(exc.response.status_code)
    return isinstance(exc, httpx.TransportError)


def make_client() -> httpx.AsyncClient:
    return httpx.AsyncClient(headers={"User-Agent": USER_AGENT}, timeout=TIMEOUT)


# The one retry policy: 429, 5xx and transport errors, three attempts.
with_retries = retry(
    retry=retry_if_exception(_retryable),
    stop=stop_after_attempt(3),
    wait=wait_exponential(multiplier=1, max=10),
    reraise=True,
)


@with_retries
async def send(client: httpx.AsyncClient, method: str, url: str, **kwargs: Any) -> httpx.Response:
    """A request that retries like `get_json`; any other status comes back for the caller."""
    res = await client.request(method, url, **kwargs)
    if _retryable_status(res.status_code):
        res.raise_for_status()
    return res


@with_retries
async def get_json(
    client: httpx.AsyncClient,
    url: str,
    params: dict[str, Any],
    headers: dict[str, str] | None = None,
) -> Any:
    res = await client.get(url, params=params, headers=headers)
    res.raise_for_status()
    return res.json()
