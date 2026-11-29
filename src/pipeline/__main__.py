"""python -m pipeline [--dry-run] [--limit N].

Fetch, filter, dedupe and rank job offers, then print them or publish them.
"""

import argparse
import asyncio
import logging
import sys
from datetime import UTC, datetime, timedelta
from functools import partial

import httpx

from pipeline import filters, render
from pipeline.dedupe import dedupe
from pipeline.extract import extract
from pipeline.http import make_client
from pipeline.models import RawJob
from pipeline.publish import prune, publish
from pipeline.rank import rank
from pipeline.settings import Settings, load_profile
from pipeline.sources import ats, getonbrd, himalayas

log = logging.getLogger("pipeline")


async def run(settings: Settings, dry_run: bool, limit: int, now: datetime | None = None) -> int:
    profile = load_profile(settings.PROFILE_PATH)
    categories, boards = profile.getonbrd_categories, profile.ats_boards
    now = now or datetime.now(UTC)
    async with make_client() as client:
        (
            (gob_jobs, gob_failed),
            (ats_jobs, ats_failed),
            (hima_jobs, hima_failed),
        ) = await asyncio.gather(
            getonbrd.fetch(client, categories, profile.country_code),
            ats.fetch(client, boards, profile.tech_title_keywords),
            himalayas.fetch(
                client,
                profile.himalayas_seniority,
                profile.country_code,
                profile.tech_title_keywords,
                now - timedelta(days=settings.MAX_AGE_DAYS),
                settings.HIMALAYAS_API_KEY,
            ),
        )
        jobs = gob_jobs + ats_jobs + hima_jobs
        failed = gob_failed + ats_failed + hima_failed
        if failed == len(categories) + len(boards) + bool(profile.himalayas_seniority):
            log.error("every source failed")
            return 1
        fresh = filters.apply(jobs, now, settings.MAX_AGE_DAYS, profile.exclude_words)
        top = rank(
            dedupe(fresh),
            limit,
            profile.language_quota,
            profile.early_career_slots,
            profile.max_per_company,
        )
        if settings.OPENROUTER_API_KEY:
            fallbacks = [m.strip() for m in settings.LLM_FALLBACK_MODELS.split(",") if m.strip()]
            top = await extract(
                top, settings.OPENROUTER_API_KEY, settings.LLM_MODEL, fallbacks, profile
            )
        log.info(
            "fetched %d, recent %d, top %d (%d sources failed)",
            len(jobs),
            len(fresh),
            len(top),
            failed,
        )

        if dry_run:
            print(render.markdown(top))
            print()
            print(render.as_json(top))
            return 0
        if not settings.BACKEND_API_KEY:
            log.error("BACKEND_API_KEY is required to publish")
            return 1
        outcome = await publish(client, settings.BACKEND_BASE_URL, settings.BACKEND_API_KEY, top)
        log.info("published: %s", dict(outcome))
        try:
            pruned = await prune(
                client,
                settings.BACKEND_BASE_URL,
                settings.BACKEND_API_KEY,
                open_ids(
                    jobs, gob_failed == 0, {b.ats for b in boards} if not ats_failed else set()
                ),
                # Himalayas pages are not stable enough to prove absence: ask per offer.
                {
                    himalayas.SOURCE: partial(
                        himalayas.is_closed, client, api_key=settings.HIMALAYAS_API_KEY
                    )
                },
            )
            log.info("closed offers: %s", dict(pruned))
        except (httpx.HTTPError, KeyError, TypeError, ValueError) as exc:
            log.error("pruning closed offers failed: %s", exc)
        return 1 if top and outcome["failed"] == len(top) else 0


def open_ids(
    jobs: list[RawJob], getonbrd_complete: bool, complete_ats: set[str]
) -> dict[str, set[str]]:
    """Offer ids per source, for sources whose every listing was fetched this run.

    An empty listing looks like an outage, not like every offer closed, so it is left out too.
    """
    sources = complete_ats | ({getonbrd.SOURCE} if getonbrd_complete else set())
    ids = {s: {j.external_id for j in jobs if j.source == s} for s in sources}
    return {s: found for s, found in ids.items() if found}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="pipeline")
    parser.add_argument("--dry-run", action="store_true", help="print the top N, never publish")
    parser.add_argument("--limit", type=int, help="top N (default: TOP_N)")
    args = parser.parse_args(argv)
    logging.basicConfig(
        level=logging.INFO, format="%(levelname)s %(name)s: %(message)s", stream=sys.stderr
    )
    logging.getLogger("httpx").setLevel(logging.WARNING)  # one line per request is noise
    settings = Settings()
    dry_run = args.dry_run or settings.DRY_RUN
    return asyncio.run(run(settings, dry_run=dry_run, limit=args.limit or settings.TOP_N))


if __name__ == "__main__":
    sys.exit(main())
