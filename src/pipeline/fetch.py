"""Fetch every configured source once; shared by the run and the evals dataset builder."""

from __future__ import annotations

import asyncio
from datetime import datetime, timedelta
from typing import NamedTuple

import httpx

from pipeline.models import RawJob
from pipeline.settings import Profile, Settings
from pipeline.sources import ats, getonbrd, himalayas


class Fetched(NamedTuple):
    jobs: list[RawJob]
    failed: int  # categories, boards and Himalayas fetches that failed
    configured: int  # how many there were to fetch
    open_ids: dict[str, set[str]]


async def fetch_all(
    client: httpx.AsyncClient, profile: Profile, settings: Settings, now: datetime
) -> Fetched:
    gob, boards, (hima_jobs, hima_failed) = await asyncio.gather(
        getonbrd.fetch(client, profile.getonbrd_categories, profile.country_code),
        ats.fetch(client, profile.ats_boards, profile.tech_title_keywords),
        himalayas.fetch(
            client,
            profile.himalayas_seniority,
            profile.country_code,
            profile.tech_title_keywords,
            now - timedelta(days=settings.MAX_AGE_DAYS),
            settings.HIMALAYAS_API_KEY,
        ),
    )
    configured = (
        len(profile.getonbrd_categories)
        + len(profile.ats_boards)
        + bool(profile.himalayas_seniority)
    )
    removed_ats = ats.URLS.keys() - {board.ats for board in profile.ats_boards}
    # Deliberate removal is distinct from an unexpectedly empty or incomplete listing.
    open_ids = gob.open_ids | boards.open_ids | {source: set() for source in removed_ats}
    return Fetched(
        gob.jobs + boards.jobs + hima_jobs,
        gob.failed + boards.failed + hima_failed,
        configured,
        open_ids,
    )
