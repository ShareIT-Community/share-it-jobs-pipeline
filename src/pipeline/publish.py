import asyncio
import logging
from collections import Counter
from collections.abc import Awaitable, Callable, Mapping
from datetime import UTC, datetime

import httpx
from pydantic import BaseModel, ConfigDict, Field

from pipeline.http import send
from pipeline.models import RawJob

log = logging.getLogger(__name__)

GUARD_MIN_PUBLISHED = 4  # a smaller source is too small for a share to mean anything
MAX_DETAIL_CHECKS = 50
DETAIL_CHECK_SECONDS = 30


class PublishedOffer(BaseModel):
    id: int
    source: str = Field(min_length=1)
    external_id: str | None = Field(min_length=1)


class _PublishedPage(BaseModel):
    model_config = ConfigDict(hide_input_in_errors=True)

    items: list[PublishedOffer]
    page: int = Field(ge=1)
    pages: int = Field(ge=0)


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


async def list_published(client: httpx.AsyncClient, base_url: str) -> list[PublishedOffer]:
    """Read and validate the complete published listing before using it."""
    url = f"{base_url.rstrip('/')}/api/v1/jobs"
    published: list[PublishedOffer] = []
    page = 1
    total_pages: int | None = None
    while True:
        res = await send(client, "GET", url, params={"page": page, "per_page": 100})
        res.raise_for_status()
        data = _PublishedPage.model_validate(res.json(), strict=True)
        if (
            data.page != page
            or (total_pages is not None and data.pages != total_pages)
            or bool(data.items) != bool(data.pages)
        ):
            raise ValueError(f"inconsistent published listing on page {page}")
        published.extend(data.items)
        if page >= data.pages:
            return published
        total_pages = data.pages
        page += 1


async def _confirm_closed(
    candidates: list[tuple[PublishedOffer, str]],
    checks: Mapping[str, Callable[[str], Awaitable[bool]]],
    outcome: Counter[str],
) -> list[PublishedOffer]:
    if not candidates:
        return []
    # A daily rotation keeps a stable backlog from always deferring the same offers.
    start = datetime.now(UTC).date().toordinal() % len(candidates)
    ordered = candidates[start:] + candidates[:start]
    loop = asyncio.get_running_loop()
    deadline = loop.time() + DETAIL_CHECK_SECONDS
    closed: list[PublishedOffer] = []
    rate_limited: set[str] = set()
    attempts = 0
    for index, (offer, external_id) in enumerate(ordered):
        if offer.source in rate_limited:
            outcome["unchecked"] += 1
            continue
        if attempts >= MAX_DETAIL_CHECKS or loop.time() >= deadline:
            outcome["unchecked"] += len(ordered) - index
            log.warning("prune detail check budget exhausted")
            break
        attempts += 1
        try:
            async with asyncio.timeout_at(deadline):
                if await checks[offer.source](external_id):
                    closed.append(offer)
        except TimeoutError:
            outcome["unchecked"] += len(ordered) - index
            log.warning("prune detail check budget exhausted")
            break
        except (httpx.HTTPError, ValueError) as exc:
            log.warning("check %s failed, kept: %s", external_id, exc)
            outcome["unchecked"] += 1
            if isinstance(exc, httpx.HTTPStatusError) and exc.response.status_code == 429:
                rate_limited.add(offer.source)
                log.warning("prune detail checks paused for %s: rate limited", offer.source)
    return closed


async def prune(
    client: httpx.AsyncClient,
    base_url: str,
    api_key: str,
    published: list[PublishedOffer],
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
    checks = closed_checks or {}
    detail_candidates: list[tuple[PublishedOffer, str]] = []
    missing: dict[str, list[PublishedOffer]] = {}
    for offer in published:
        if offer.external_id is None:
            continue
        if offer.source in checks:
            detail_candidates.append((offer, offer.external_id))
            continue
        ids = open_ids.get(offer.source)
        if ids is not None and offer.external_id not in ids:
            missing.setdefault(offer.source, []).append(offer)

    doomed = await _confirm_closed(detail_candidates, checks, outcome)
    for source, offers in missing.items():
        total = sum(o.source == source for o in published)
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
            res = await send(client, "DELETE", f"{url}/{offer.id}", headers={"X-API-Key": api_key})
        except httpx.HTTPError as exc:
            log.error("delete %s failed: %s", offer.id, exc)
            outcome["failed"] += 1
            continue
        if res.status_code in (204, 404):  # 404: already gone
            outcome["deleted"] += 1
        else:
            log.error("delete %s: HTTP %s %s", offer.id, res.status_code, res.text[:200])
            outcome["failed"] += 1
    return outcome
