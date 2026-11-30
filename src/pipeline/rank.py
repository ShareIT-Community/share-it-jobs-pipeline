from collections import Counter
from datetime import datetime

from pipeline.models import RawJob


def is_early_career(job: RawJob) -> bool:
    """Trainee, junior or semi senior: about half of the community (2026 survey)."""
    return job.seniority in {"trainee", "junior", "semi_senior"}


def _cap_per_company(jobs: list[RawJob], limit: int) -> list[RawJob]:
    seen: Counter[str] = Counter()
    kept = []
    for job in jobs:
        seen[job.company.casefold()] += 1
        if seen[job.company.casefold()] <= limit:
            kept.append(job)
    return kept


def score_candidates(jobs: list[RawJob], limit: int) -> list[RawJob]:
    """Only the newest candidates are eligible for score-based selection."""
    return sorted(jobs, key=lambda job: job.published_at, reverse=True)[:limit]


def rank(
    jobs: list[RawJob],
    top_n: int,
    quota: dict[str, int],
    early_career_slots: int = 0,
    max_per_company: int | None = None,
    *,
    by_score: bool = False,
) -> list[RawJob]:
    """Early-career offers take up to `early_career_slots` first, then up to
    quota[language] per language (reserved slots count toward it); the rest fills any shortfall.
    Each company gets at most `max_per_company` offers unless the others cannot fill the top N.

    Newest first by default. With `by_score`, scored offers come first by descending score,
    then by date; unscored offers are ordered by date.
    """

    def order(job: RawJob) -> tuple[bool, int, datetime]:
        extraction = job.extraction if by_score else None
        return (extraction is not None, extraction.score if extraction else 0, job.published_at)

    every = sorted(jobs, key=order, reverse=True)
    eligible = _cap_per_company(every, max_per_company) if max_per_company else every
    picked = [j for j in eligible if is_early_career(j)][: min(early_career_slots, top_n)]
    for language, limit in quota.items():
        taken = sum(j.language == language for j in picked)
        picked += [j for j in eligible if j.language == language and j not in picked][
            : max(0, limit - taken)
        ]
    picked = picked[:top_n]
    picked += [j for j in eligible if j not in picked][: top_n - len(picked)]
    picked += [j for j in every if j not in picked][: top_n - len(picked)]
    return sorted(picked, key=order, reverse=True)
