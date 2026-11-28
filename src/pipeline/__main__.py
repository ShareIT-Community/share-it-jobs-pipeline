"""python -m pipeline [--dry-run] [--limit N].

Fetch, filter, dedupe and rank job offers, then print them or publish them.
"""

import argparse
import asyncio
import logging
import sys
from datetime import UTC, datetime

from pipeline import filters, render
from pipeline.dedupe import dedupe
from pipeline.http import make_client
from pipeline.publish import publish
from pipeline.rank import rank
from pipeline.settings import Settings, load_profile
from pipeline.sources import ats, getonbrd

log = logging.getLogger("pipeline")


async def run(settings: Settings, dry_run: bool, limit: int, now: datetime | None = None) -> int:
    profile = load_profile(settings.PROFILE_PATH)
    categories, boards = profile.getonbrd_categories, profile.ats_boards
    async with make_client() as client:
        (gob_jobs, gob_failed), (ats_jobs, ats_failed) = await asyncio.gather(
            getonbrd.fetch(client, categories, profile.country_code),
            ats.fetch(client, boards, profile.tech_title_keywords),
        )
        jobs, failed = gob_jobs + ats_jobs, gob_failed + ats_failed
        if failed == len(categories) + len(boards):
            log.error("every source failed")
            return 1
        fresh = filters.apply(
            jobs, now or datetime.now(UTC), settings.MAX_AGE_DAYS, profile.exclude_words
        )
        top = rank(
            dedupe(fresh),
            limit,
            profile.language_quota,
            profile.early_career_slots,
            profile.max_per_company,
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
        return 1 if top and outcome["failed"] == len(top) else 0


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
