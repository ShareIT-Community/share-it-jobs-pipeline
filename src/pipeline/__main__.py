"""python -m pipeline [--dry-run] [--limit N].

Fetch, filter, dedupe and rank job offers, then print them or publish them.
"""

from __future__ import annotations

import argparse
import asyncio
import logging
import sys
from datetime import UTC, datetime
from functools import partial
from typing import TYPE_CHECKING

import httpx

from pipeline import filters, render, tracing
from pipeline.dedupe import dedupe
from pipeline.extract import extract
from pipeline.fetch import fetch_all
from pipeline.http import make_client
from pipeline.models import RawJob
from pipeline.publish import list_published, prune, publish
from pipeline.rank import rank
from pipeline.settings import Settings, load_profile
from pipeline.sources import himalayas

if TYPE_CHECKING:
    from langfuse import Langfuse

log = logging.getLogger("pipeline")


async def run(settings: Settings, dry_run: bool, limit: int, now: datetime | None = None) -> int:
    tracer = tracing.make_tracer(settings)
    metadata: dict[str, int | bool] = {
        "dry_run": dry_run,
        "fetched": 0,
        "recent": 0,
        "top": 0,
        "sources_failed": 0,
    }
    try:
        with tracing.observation(
            (lambda: tracer.start_as_current_observation(name="pipeline-run"))
            if tracer is not None
            else None,
        ) as span:
            try:
                return await _run(settings, dry_run, limit, now, tracer if span else None, metadata)
            finally:
                if span is not None:
                    with tracing.best_effort("record run metadata"):
                        span.update(metadata=metadata)
    finally:
        if tracer is not None:
            with tracing.best_effort("flush tracing"):
                tracer.flush()


async def _run(
    settings: Settings,
    dry_run: bool,
    limit: int,
    now: datetime | None,
    tracer: Langfuse | None,
    metadata: dict[str, int | bool],
) -> int:
    if not dry_run and not settings.BACKEND_API_KEY:
        log.error("BACKEND_API_KEY is required to publish")
        return 1
    profile = load_profile(settings.PROFILE_PATH)
    now = now or datetime.now(UTC)
    async with make_client() as client:
        fetched = await fetch_all(client, profile, settings, now)
        jobs, failed = fetched.jobs, fetched.failed
        metadata.update(fetched=len(jobs), sources_failed=failed)
        if failed == fetched.configured:
            log.error("every source failed")
            return 1
        fresh = filters.apply(jobs, now, settings.MAX_AGE_DAYS, profile.exclude_words)
        metadata["recent"] = len(fresh)
        candidates = dedupe(fresh)
        by_score = settings.RANK_BY == "score" and bool(settings.OPENROUTER_API_KEY)
        if settings.RANK_BY == "score" and not by_score:
            log.warning("RANK_BY=score requires OPENROUTER_API_KEY; falling back to date ranking")

        published = None
        if not dry_run:
            try:
                published = await list_published(client, settings.BACKEND_BASE_URL)
            except (httpx.HTTPError, KeyError, TypeError, ValueError) as exc:
                log.warning("reading published offers failed: %s", exc)
        known = {(o["source"], o["external_id"]) for o in published or []}

        async def enrich(jobs: list[RawJob]) -> list[RawJob]:
            # An offer already published would answer 409 and its new summary be thrown away.
            new = [j for j in jobs if (j.source, j.external_id) not in known]
            if not new:
                return jobs
            fallbacks = [m.strip() for m in settings.LLM_FALLBACK_MODELS.split(",") if m.strip()]
            done = await extract(
                new,
                settings.OPENROUTER_API_KEY,
                settings.LLM_MODEL,
                fallbacks,
                profile,
                tracer=tracer,
            )
            by_key = {(j.source, j.external_id): j for j in done}
            return [by_key.get((j.source, j.external_id), j) for j in jobs]

        if by_score:
            candidates = sorted(candidates, key=lambda j: j.published_at, reverse=True)[
                : settings.LLM_MAX_CANDIDATES
            ]
            candidates = await enrich(candidates)
        top = rank(
            candidates,
            limit,
            profile.language_quota,
            profile.early_career_slots,
            profile.max_per_company,
            by_score=by_score,
        )
        metadata["top"] = len(top)
        if settings.OPENROUTER_API_KEY and not by_score:
            top = await enrich(top)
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
        outcome = await publish(client, settings.BACKEND_BASE_URL, settings.BACKEND_API_KEY, top)
        log.info("published: %s", dict(outcome))
        try:
            if published is None:
                raise ValueError("the published offers could not be read")
            pruned = await prune(
                client,
                settings.BACKEND_BASE_URL,
                settings.BACKEND_API_KEY,
                published,
                fetched.open_ids,
                # Himalayas pages are not stable enough to prove absence: ask per offer.
                {
                    himalayas.SOURCE: partial(
                        himalayas.is_closed, client, api_key=settings.HIMALAYAS_API_KEY
                    )
                },
                settings.PRUNE_MAX_SHARE,
            )
            log.info("closed offers: %s", dict(pruned))
        except (httpx.HTTPError, KeyError, TypeError, ValueError) as exc:
            log.error("pruning closed offers failed: %s", exc)
        return 1 if top and outcome["failed"] == len(top) else 0


def positive_int(text: str) -> int:
    value = int(text)
    if value < 1:
        raise argparse.ArgumentTypeError("must be a positive integer")
    return value


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="pipeline")
    parser.add_argument("--dry-run", action="store_true", help="print the top N, never publish")
    parser.add_argument("--limit", type=positive_int, help="top N (default: TOP_N)")
    args = parser.parse_args(argv)
    logging.basicConfig(
        level=logging.INFO, format="%(levelname)s %(name)s: %(message)s", stream=sys.stderr
    )
    logging.getLogger("httpx").setLevel(logging.WARNING)  # one line per request is noise
    settings = Settings()
    dry_run = args.dry_run or settings.DRY_RUN
    return asyncio.run(
        run(settings, dry_run=dry_run, limit=settings.TOP_N if args.limit is None else args.limit)
    )


if __name__ == "__main__":
    sys.exit(main())
