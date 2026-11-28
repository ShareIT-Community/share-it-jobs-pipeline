import logging
from collections import Counter
from collections.abc import Awaitable, Callable, Mapping
from typing import Any

import httpx

from pipeline.models import RawJob

log = logging.getLogger(__name__)


async def publish(
    client: httpx.AsyncClient, base_url: str, api_key: str, jobs: list[RawJob]
) -> Counter[str]:
    """POST each offer; 201 = created, 409 = already published (idempotent reruns)."""
    outcome: Counter[str] = Counter()
    for job in jobs:
        try:
            res = await client.post(
                f"{base_url.rstrip('/')}/api/v1/jobs",
                json=job.model_dump(mode="json"),
                headers={"X-API-Key": api_key},
            )
        except httpx.HTTPError as exc:
            log.error("publish %s failed: %s", job.external_id, exc)
            outcome["failed"] += 1
            continue
        if res.status_code == 201:
            outcome["created"] += 1
        elif res.status_code == 409:
            outcome["duplicate"] += 1
        else:
            log.error("publish %s: HTTP %s %s", job.external_id, res.status_code, res.text[:200])
            outcome["failed"] += 1
    return outcome


async def prune(
    client: httpx.AsyncClient,
    base_url: str,
    api_key: str,
    open_ids: dict[str, set[str]],
    closed_checks: Mapping[str, Callable[[str], Awaitable[bool]]] | None = None,
) -> Counter[str]:
    """DELETE published offers whose source closed them.

    `open_ids` holds every offer id per source, only for sources fetched completely this run:
    an offer missing there is closed. `closed_checks` asks the source per offer instead; an
    offer it cannot check is kept. Other sources and manual offers are never touched.
    """
    url = f"{base_url.rstrip('/')}/api/v1/jobs"
    published: list[dict[str, Any]] = []
    page = 1
    while True:
        res = await client.get(url, params={"page": page, "per_page": 100})
        res.raise_for_status()
        data = res.json()
        published += data["items"]
        if page >= data["pages"]:
            break
        page += 1

    outcome: Counter[str] = Counter()
    for offer in published:
        check = (closed_checks or {}).get(offer["source"])
        if check:
            try:
                if not await check(offer["external_id"]):
                    continue
            except (httpx.HTTPError, ValueError) as exc:  # ValueError: a 200 that is not JSON
                log.warning("check %s failed, kept: %s", offer["external_id"], exc)
                outcome["unchecked"] += 1
                continue
        else:
            ids = open_ids.get(offer["source"])
            if ids is None or offer["external_id"] in ids:
                continue
        try:
            res = await client.delete(f"{url}/{offer['id']}", headers={"X-API-Key": api_key})
        except httpx.HTTPError as exc:
            log.error("delete %s failed: %s", offer["id"], exc)
            outcome["failed"] += 1
            continue
        if res.status_code in (204, 404):  # 404: already gone
            outcome["deleted"] += 1
        else:
            log.error("delete %s: HTTP %s %s", offer["id"], res.status_code, res.text[:200])
            outcome["failed"] += 1
    return outcome
