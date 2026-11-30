import logging
from collections import Counter
from collections.abc import Awaitable, Callable, Mapping
from typing import Any

import httpx

from pipeline.http import send
from pipeline.models import RawJob

log = logging.getLogger(__name__)

GUARD_MIN_PUBLISHED = 4  # a smaller source is too small for a share to mean anything


async def publish(
    client: httpx.AsyncClient, base_url: str, api_key: str, jobs: list[RawJob]
) -> Counter[str]:
    """POST each offer; 201 = created, 409 = already published (idempotent reruns)."""
    outcome: Counter[str] = Counter()
    for job in jobs:
        try:
            res = await send(
                client,
                "POST",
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


async def list_published(client: httpx.AsyncClient, base_url: str) -> list[dict[str, Any]]:
    """Every offer the backend holds, read page by page."""
    url = f"{base_url.rstrip('/')}/api/v1/jobs"
    published: list[dict[str, Any]] = []
    page = 1
    while True:
        res = await send(client, "GET", url, params={"page": page, "per_page": 100})
        res.raise_for_status()
        data = res.json()
        published += data["items"]
        if page >= data["pages"]:
            return published
        page += 1


async def prune(
    client: httpx.AsyncClient,
    base_url: str,
    api_key: str,
    published: list[dict[str, Any]],
    open_ids: dict[str, set[str]],
    closed_checks: Mapping[str, Callable[[str], Awaitable[bool]]] | None = None,
    max_share: float = 0.5,
) -> Counter[str]:
    """DELETE published offers whose source closed them.

    `open_ids` holds every offer id per source, only for sources fetched completely this run:
    an offer missing there is closed. `closed_checks` asks the source per offer instead; an
    offer it cannot check is kept. Other sources and manual offers are never touched.

    Guard: when a source has 4 or more published offers and more than `max_share` of them would
    go, none of that source is deleted: that looks like a bad listing, not like closed offers.
    Offers closed by a per-offer check are exact, so the guard does not apply to them.
    """
    url = f"{base_url.rstrip('/')}/api/v1/jobs"
    outcome: Counter[str] = Counter()
    exact: list[dict[str, Any]] = []
    missing: dict[str, list[dict[str, Any]]] = {}
    for offer in published:
        check = (closed_checks or {}).get(offer["source"])
        if check:
            try:
                if await check(offer["external_id"]):
                    exact.append(offer)
            except (httpx.HTTPError, ValueError) as exc:  # ValueError: a 200 that is not JSON
                log.warning("check %s failed, kept: %s", offer["external_id"], exc)
                outcome["unchecked"] += 1
        else:
            ids = open_ids.get(offer["source"])
            if ids is not None and offer["external_id"] not in ids:
                missing.setdefault(offer["source"], []).append(offer)

    doomed = exact
    for source, offers in missing.items():
        total = sum(o["source"] == source for o in published)
        if total >= GUARD_MIN_PUBLISHED and len(offers) > max_share * total:
            log.error(
                "prune blocked for %s: %d of %d published offers would be deleted (limit %s)",
                source,
                len(offers),
                total,
                max_share,
            )
            outcome["blocked"] += len(offers)
        else:
            doomed += offers

    for offer in doomed:
        try:
            res = await send(
                client, "DELETE", f"{url}/{offer['id']}", headers={"X-API-Key": api_key}
            )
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
