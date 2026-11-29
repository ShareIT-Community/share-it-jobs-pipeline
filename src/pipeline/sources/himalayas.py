"""Himalayas remote jobs API (https://himalayas.app/api); the key is optional, it raises limits.

Terms: show Himalayas as the source with a visible link, use `applicationLink` unchanged for
Apply, show the offers only on our own site, and remove them once they close.
"""

import logging
import re
from datetime import UTC, datetime
from typing import Any

import httpx

from pipeline.http import get_json
from pipeline.language import detect_language
from pipeline.models import RawJob
from pipeline.sources.ats import MAX_LOCATION, MAX_SALARY, is_tech
from pipeline.tags import Seniority, seniority_of, stack_of

log = logging.getLogger(__name__)

SOURCE = "himalayas"
SEARCH_URL = "https://himalayas.app/jobs/api/search"
JOB_URL = "https://himalayas.app/jobs/api/{}"  # + the guid's path: 200 open, 410 closed
GUID_PREFIX = "https://himalayas.app/"
MAX_PAGES = 10  # 20 offers a page, newest first; a week of Entry-level offers fits
MAX_EXTERNAL_ID = 200  # backend column size
_LEVEL: dict[str, Seniority] = {
    "Entry-level": "junior",
    "Mid-level": "semi_senior",
    "Senior": "senior",
    "Manager": "senior",
    "Director": "senior",
    "Executive": "senior",
}
_ORDER: dict[Seniority, int] = {"trainee": 0, "junior": 1, "semi_senior": 2, "senior": 3}
_PERIOD = {"annual": "año", "monthly": "mes", "weekly": "semana", "daily": "día", "hourly": "hora"}
_TAG = re.compile(r"<[^>]+>")


def _auth(api_key: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {api_key}"} if api_key else {}


def _seniority(item: dict[str, Any]) -> Seniority | None:
    """Himalayas' own levels first (the lowest one); Entry-level is trainee for internships."""
    levels: list[Seniority] = [_LEVEL[s] for s in item.get("seniority") or [] if s in _LEVEL]
    if not levels:
        return seniority_of(item["title"])
    level = min(levels, key=_ORDER.__getitem__)
    intern = item.get("employmentType") == "Intern" or seniority_of(item["title"]) == "trainee"
    return "trainee" if level == "junior" and intern else level


def _location(countries: list[str]) -> str:
    if not countries:
        return "Remoto (todo el mundo)"
    if len(countries) <= 3:
        return ", ".join(countries)
    return f"Argentina y {len(countries) - 1} países más"


def _salary(item: dict[str, Any]) -> str | None:
    low, high, currency = item.get("minSalary"), item.get("maxSalary"), item.get("currency")
    if not currency or not (low or high):
        return None
    amount = f"{low}-{high}" if low and high else f"{low or high}"
    period = _PERIOD.get(item.get("salaryPeriod") or "")
    salary = f"{currency} {amount}" + (f"/{period}" if period else "")
    return salary if len(salary) <= MAX_SALARY else None


def parse(item: dict[str, Any]) -> RawJob | None:
    """The offer normalized, or None when it is volunteering or its id does not fit."""
    external_id = item["guid"].removeprefix(GUID_PREFIX)
    if item.get("employmentType") == "Volunteer" or len(external_id) > MAX_EXTERNAL_ID:
        return None
    title = item["title"].strip()
    description = _TAG.sub(" ", item.get("description") or "")
    categories = item.get("parentCategories") or []
    return RawJob(
        source=SOURCE,
        external_id=external_id,
        title=title,
        company=item["companyName"].strip(),
        location=_location(item.get("locationRestrictions") or [])[:MAX_LOCATION],
        modality="remote",  # Himalayas lists remote jobs only
        salary=_salary(item),
        # Summary from structured fields; never copies the posting's text.
        summary=" · ".join(p for p in ["Remoto", item.get("employmentType"), *categories[:2]] if p),
        language=detect_language(f"{title} {item.get('excerpt') or ''}"),  # type: ignore[arg-type]
        url=item["applicationLink"],  # the terms require it unchanged
        published_at=datetime.fromtimestamp(item["pubDate"], UTC),
        seniority=_seniority(item),
        stack=stack_of(title, description, []),
        description=description,
    )


async def fetch(
    client: httpx.AsyncClient,
    seniority: list[str],
    country_code: str,
    keywords: list[str],
    since: datetime,
    api_key: str,
) -> tuple[list[RawJob], int]:
    """Tech offers open to the country published since `since`, plus 1 when the source failed.

    An empty `seniority` turns the source off. The listing stops at the first page older than
    `since`, so it is never complete: closed offers are found one by one with `is_closed`.
    """
    if not seniority:
        return [], 0
    jobs: list[RawJob] = []
    try:
        for page in range(1, MAX_PAGES + 1):
            data = await get_json(
                client,
                SEARCH_URL,
                params={
                    "country": country_code,
                    "seniority": ",".join(seniority),
                    "sort": "recent",
                    "page": page,
                },
                headers=_auth(api_key),
            )
            items = data.get("jobs") or []
            for item in items:
                try:
                    job = parse(item)
                except (KeyError, TypeError, ValueError, AttributeError) as exc:
                    log.warning("himalayas: skipping malformed offer %s: %s", item.get("guid"), exc)
                    continue
                if job and is_tech(job.title, keywords):
                    jobs.append(job)
            if not items or min(i.get("pubDate") or 0 for i in items) < since.timestamp():
                break
    except (httpx.HTTPError, ValueError, AttributeError, TypeError) as exc:
        log.error("himalayas: search failed: %s", exc)
        return [], 1
    return jobs, 0


async def is_closed(client: httpx.AsyncClient, external_id: str, api_key: str) -> bool:
    """True only on 410 (closed); errors raise, so an unchecked offer is kept."""
    try:
        await get_json(client, JOB_URL.format(external_id), params={}, headers=_auth(api_key))
    except httpx.HTTPStatusError as exc:
        if exc.response.status_code == 410:
            return True
        raise
    return False
