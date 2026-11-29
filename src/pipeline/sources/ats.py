"""Public job boards of companies on Greenhouse, Lever and Ashby (no key).

Each board lists every offer of one company worldwide, so this module keeps only offers
open to Argentina (or LatAm, worldwide or Americas remote) with a tech title.
Attribution: the website shows the ATS as the source and links the company's own posting.
"""

import asyncio
import html
import logging
import re
from datetime import UTC, datetime
from typing import Any

import httpx

from pipeline.http import get_json
from pipeline.language import detect_language
from pipeline.models import Modality, RawJob
from pipeline.settings import Board
from pipeline.tags import seniority_of, stack_of

log = logging.getLogger(__name__)

URLS = {
    "greenhouse": ("https://boards-api.greenhouse.io/v1/boards/{}/jobs", {"content": "true"}),
    "lever": ("https://api.lever.co/v0/postings/{}", {"mode": "json"}),
    "ashby": (
        "https://api.ashbyhq.com/posting-api/job-board/{}",
        {"includeCompensation": "true"},
    ),
}
_OPEN = re.compile(
    r"argentin|buenos aires|c[oó]rdoba|rosario|latam|latin america|south america"
    r"|worldwide|global|anywhere|americas|\bamer\b",
    re.I,
)
_TAG = re.compile(r"<[^>]+>")
_LABEL = {"remote": "Remoto", "hybrid": "Híbrido", "onsite": "Presencial"}
_WORKPLACE: dict[str, Modality] = {
    "remote": "remote",
    "hybrid": "hybrid",
    "onsite": "onsite",
    "on-site": "onsite",
}
MAX_LOCATION = 150  # backend column size
MAX_SALARY = 100


def is_open_to_argentina(location: str) -> bool:
    return bool(_OPEN.search(location))


def _modality_from_text(text: str) -> Modality:
    if re.search(r"hybrid|h[ií]brido", text, re.I):
        return "hybrid"
    if re.search(r"remote|remoto", text, re.I):
        return "remote"
    return "onsite"


def _job(
    ats: str,
    item_id: Any,
    title: str,
    company: str,
    location: str,
    modality: Modality,
    team: str | None,
    text: str,
    url: str,
    published_at: datetime,
    salary: str | None = None,
) -> RawJob:
    return RawJob(
        source=ats,
        external_id=str(item_id),
        title=title.strip(),
        company=company,
        location=location[:MAX_LOCATION],
        modality=modality,
        salary=salary if salary and len(salary) <= MAX_SALARY else None,
        # Phase 1 summary from structured fields; never copies the posting's text.
        summary=" · ".join(p for p in [_LABEL[modality], team] if p),
        language=detect_language(f"{title} {text}"),  # type: ignore[arg-type]
        url=url,
        published_at=published_at,
        seniority=seniority_of(title),
        stack=stack_of(title, text, []),
        description=text,
    )


def _greenhouse(item: dict[str, Any], company: str) -> RawJob | None:
    location = (item.get("location") or {}).get("name") or ""
    if not is_open_to_argentina(location):
        return None
    departments = item.get("departments") or []
    return _job(
        "greenhouse",
        item["id"],
        item["title"],
        company,
        location,
        _modality_from_text(f"{item['title']} {location}"),
        departments[0]["name"] if departments else None,
        _TAG.sub(" ", html.unescape(item.get("content") or "")),
        item["absolute_url"],
        datetime.fromisoformat(item["first_published"]),
    )


def _lever(item: dict[str, Any], company: str) -> RawJob | None:
    categories = item.get("categories") or {}
    location = " / ".join(categories.get("allLocations") or [categories.get("location") or ""])
    if item.get("country") != "AR" and not is_open_to_argentina(location):
        return None
    modality = _WORKPLACE.get(item.get("workplaceType") or "") or _modality_from_text(
        f"{item['text']} {location}"
    )
    return _job(
        "lever",
        item["id"],
        item["text"],
        company,
        location,
        modality,
        categories.get("team") or categories.get("department"),
        item.get("descriptionPlain") or "",
        item["hostedUrl"],
        datetime.fromtimestamp(item["createdAt"] / 1000, UTC),
    )


def _ashby(item: dict[str, Any], company: str) -> RawJob | None:
    secondary = [s.get("location") or "" for s in item.get("secondaryLocations") or []]
    location = " / ".join(p for p in [item["location"], *secondary] if p)
    if not is_open_to_argentina(location):
        return None
    modality = _WORKPLACE.get((item.get("workplaceType") or "").lower()) or (
        "remote" if item.get("isRemote") else _modality_from_text(location)
    )
    return _job(
        "ashby",
        item["id"],
        item["title"],
        company,
        location,
        modality,
        item.get("team") or item.get("department"),
        item.get("descriptionPlain") or "",
        item["jobUrl"],
        datetime.fromisoformat(item["publishedAt"]),
        salary=(item.get("compensation") or {}).get("compensationTierSummary"),
    )


_PARSERS = {"greenhouse": _greenhouse, "lever": _lever, "ashby": _ashby}


def parse(ats: str, item: dict[str, Any], company: str) -> RawJob | None:
    """The offer normalized, or None when it is not open to Argentina."""
    return _PARSERS[ats](item, company)


def is_tech(title: str, keywords: list[str]) -> bool:
    return any(re.search(rf"\b{re.escape(k)}", title, re.I) for k in keywords)


async def fetch_board(client: httpx.AsyncClient, board: Board, keywords: list[str]) -> list[RawJob]:
    url, params = URLS[board.ats]
    data = await get_json(client, url.format(board.slug), params=params)
    items = data if board.ats == "lever" else data.get("jobs", [])
    jobs: list[RawJob] = []
    for item in items:
        try:
            job = parse(board.ats, item, board.company)
        except (KeyError, TypeError, ValueError) as exc:
            log.warning(
                "%s/%s: skipping malformed offer %s: %s", board.ats, board.slug, item.get("id"), exc
            )
            continue
        if job and is_tech(job.title, keywords):
            jobs.append(job)
    return jobs


async def fetch(
    client: httpx.AsyncClient, boards: list[Board], keywords: list[str], concurrency: int = 4
) -> tuple[list[RawJob], int]:
    """Every board's offers plus how many boards failed (logged, never raised)."""
    semaphore = asyncio.Semaphore(concurrency)

    async def one(board: Board) -> list[RawJob] | None:
        async with semaphore:
            try:
                return await fetch_board(client, board, keywords)
            except (httpx.HTTPError, ValueError, AttributeError) as exc:
                log.error("%s/%s: board failed: %s", board.ats, board.slug, exc)
                return None

    results = await asyncio.gather(*(one(b) for b in boards))
    return [j for r in results if r for j in r], sum(r is None for r in results)
