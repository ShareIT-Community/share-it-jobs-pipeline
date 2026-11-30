"""Get on Board public API (no key).

Attribution: show "Get on Board" as the source and link the original offer.
"""

import asyncio
import logging
from datetime import UTC, datetime
from typing import Any

import httpx

from pipeline.http import get_json
from pipeline.language import detect_language
from pipeline.models import Modality, RawJob
from pipeline.sources.common import MODALITY_LABEL, TAG
from pipeline.tags import seniority_of, stack_of

log = logging.getLogger(__name__)

BASE_URL = "https://www.getonbrd.com/api/v0"
SOURCE = "getonbrd"
MAX_PAGES = 5
_MODALITY: dict[str, Modality] = {
    "fully_remote": "remote",
    "remote_local": "remote",
    "hybrid": "hybrid",
    "no_remote": "onsite",
}


def _salary(attrs: dict[str, Any]) -> str | None:
    low, high = attrs.get("min_salary"), attrs.get("max_salary")
    if low and high:
        return f"USD {low}-{high}/mes"
    if low or high:
        return f"USD {low or high}/mes"
    return None


def _location(attrs: dict[str, Any], modality: Modality) -> str:
    countries = [c for c in attrs.get("countries") or [] if c != "Remote"]
    if countries:
        return ", ".join(countries)
    return "Remoto" if modality == "remote" else "Sin especificar"


def _summary(attrs: dict[str, Any], modality: Modality) -> str:
    """Phase 1 summary built from structured fields; never copies the posting's text."""
    seniority = ((attrs.get("seniority") or {}).get("data") or {}).get("attributes") or {}
    tags = [t["attributes"]["name"] for t in (attrs.get("tags") or {}).get("data", [])][:6]
    parts = [
        seniority.get("name"),
        MODALITY_LABEL[modality],
    ]
    if tags:
        parts.append(", ".join(tags))
    return " · ".join(p for p in parts if p)


def parse(item: dict[str, Any]) -> RawJob | None:
    attrs = item["attributes"]
    modality = _MODALITY.get(attrs.get("remote_modality") or "")
    company = (((attrs.get("company") or {}).get("data") or {}).get("attributes") or {}).get("name")
    if modality is None or not company:
        return None
    description = TAG.sub(" ", attrs.get("description") or "")
    text = f"{attrs['title']} {description}"
    level = ((attrs.get("seniority") or {}).get("data") or {}).get("attributes") or {}
    tags = [t["attributes"]["name"] for t in (attrs.get("tags") or {}).get("data", [])]
    return RawJob(
        source=SOURCE,
        external_id=item["id"],
        title=attrs["title"].strip(),
        company=company.strip(),
        location=_location(attrs, modality),
        modality=modality,
        salary=_salary(attrs),
        summary=_summary(attrs, modality),
        language=detect_language(text),  # type: ignore[arg-type]  # 'lang' in the API is unreliable
        url=item["links"]["public_url"],
        published_at=datetime.fromtimestamp(attrs["published_at"], UTC),
        # Get on Board's own seniority first: titles often say "Senior" for a Semi Senior offer.
        seniority=seniority_of(level.get("name") or "", attrs["title"]),
        stack=stack_of(attrs["title"], description, tags),
        description=description,
    )


async def fetch_category(
    client: httpx.AsyncClient, category: str, country_code: str
) -> tuple[list[RawJob], bool]:
    """The category's offers, and whether every page was read (MAX_PAGES caps it)."""
    jobs: list[RawJob] = []
    for page in range(1, MAX_PAGES + 1):
        data = await get_json(
            client,
            f"{BASE_URL}/categories/{category}/jobs",
            params={
                "per_page": 100,
                "page": page,
                "country_code": country_code,
                "expand": '["company","seniority","tags"]',
            },
        )
        for item in data.get("data", []):
            try:
                job = parse(item)
            except (KeyError, TypeError, ValueError) as exc:
                log.warning("getonbrd: skipping malformed offer %s: %s", item.get("id"), exc)
                continue
            if job:
                jobs.append(job)
        if page >= (data.get("meta") or {}).get("total_pages", 1):
            return jobs, True
    return jobs, False


async def fetch(
    client: httpx.AsyncClient, categories: list[str], country_code: str, concurrency: int = 2
) -> tuple[list[RawJob], int]:
    """Every category's offers plus how many categories failed (logged, never raised).

    A category with more than MAX_PAGES pages keeps the offers read but counts as failed,
    so closed-offer pruning never treats the unread pages as closed.
    """
    semaphore = asyncio.Semaphore(concurrency)

    async def one(category: str) -> tuple[list[RawJob], bool]:
        async with semaphore:
            try:
                jobs, complete = await fetch_category(client, category, country_code)
            except (httpx.HTTPError, ValueError, AttributeError, TypeError) as exc:
                log.error("getonbrd: category %s failed: %s", category, exc)
                return [], False
            if not complete:
                log.warning("getonbrd: category %s has more than %d pages", category, MAX_PAGES)
            return jobs, complete

    results = await asyncio.gather(*(one(c) for c in categories))
    return [j for jobs, _ in results for j in jobs], sum(not ok for _, ok in results)
