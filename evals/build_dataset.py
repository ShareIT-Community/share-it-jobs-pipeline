"""Build a draft evaluation snapshot without calling a model."""

import argparse
import asyncio
from collections.abc import Iterable, Iterator
from datetime import UTC, datetime, timedelta
from itertools import islice, zip_longest
from pathlib import Path

from evals.dataset import DATASET, DatasetRow, Labels, job_id, read_jsonl, write_dataset
from pipeline import filters
from pipeline.dedupe import dedupe
from pipeline.http import make_client
from pipeline.models import RawJob
from pipeline.settings import Settings, load_profile
from pipeline.sources import ats, getonbrd, himalayas


def draft(job: RawJob) -> DatasetRow:
    match job.seniority:
        case "trainee" | "junior":
            seniority = "junior"
        case "semi_senior":
            seniority = "semi-senior"
        case "senior":
            seniority = "senior"
        case _:
            seniority = "desconocido"
    labels = Labels(seniority=seniority, stack=job.stack, salario=job.salary)
    return DatasetRow(id=job_id(job), job=job, labels=labels)


def merge(previous: list[DatasetRow], fresh: list[DatasetRow]) -> list[DatasetRow]:
    rows = {row.id: row for row in fresh}
    rows.update((row.id, row) for row in previous if row.reviewed)
    return list(rows.values())


def interleave(groups: Iterable[Iterable[RawJob]]) -> Iterator[RawJob]:
    for group in zip_longest(*groups):
        yield from (job for job in group if job is not None)


def sample(jobs: list[RawJob], limit: int) -> list[RawJob]:
    by_source: dict[str, dict[str, list[RawJob]]] = {}
    for job in sorted(jobs, key=lambda job: job.published_at, reverse=True):
        by_source.setdefault(job.source, {}).setdefault(job.language, []).append(job)
    return list(
        islice(
            interleave(interleave(languages.values()) for languages in by_source.values()), limit
        )
    )


async def build(
    settings: Settings, limit: int, path: Path = DATASET, *, now: datetime | None = None
) -> list[DatasetRow]:
    previous = read_jsonl(path, DatasetRow) if path.exists() else []
    profile = load_profile(settings.PROFILE_PATH)
    now = now or datetime.now(UTC)
    async with make_client() as client:
        gob, boards, hima = await asyncio.gather(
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
    if gob[1] + boards[1] + hima[1] == configured:
        raise ValueError("No configured sources succeeded; the dataset was not changed")
    jobs = filters.apply(
        gob[0] + boards[0] + hima[0], now, settings.MAX_AGE_DAYS, profile.exclude_words
    )
    rows = merge(previous, [draft(job) for job in sample(dedupe(jobs), limit)])
    write_dataset(path, rows)
    return rows


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--limit", type=int, default=80, help="maximum offers to sample (default: 80)"
    )
    args = parser.parse_args()
    if args.limit < 1:
        parser.error("--limit must be positive")
    try:
        rows = asyncio.run(build(Settings(), args.limit))
    except ValueError as exc:
        parser.exit(1, f"{exc}\n")
    print(f"Wrote {len(rows)} rows ({sum(row.reviewed for row in rows)} reviewed) to {DATASET}")


if __name__ == "__main__":
    main()
