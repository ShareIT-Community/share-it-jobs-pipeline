from collections import Counter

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


def rank(
    jobs: list[RawJob],
    top_n: int,
    quota: dict[str, int],
    early_career_slots: int = 0,
    max_per_company: int | None = None,
) -> list[RawJob]:
    """Newest first: early-career offers take up to `early_career_slots` first, then up to
    quota[language] per language (reserved slots count toward it); the rest fills any shortfall.
    Each company gets at most `max_per_company` offers unless the others cannot fill the top N.

    Phase 1 ranks by date only; phase 2 adds the LLM score.
    """
    every = sorted(jobs, key=lambda j: j.published_at, reverse=True)
    newest = _cap_per_company(every, max_per_company) if max_per_company else every
    picked = [j for j in newest if is_early_career(j)][: min(early_career_slots, top_n)]
    for language, limit in quota.items():
        taken = sum(j.language == language for j in picked)
        picked += [j for j in newest if j.language == language and j not in picked][
            : max(0, limit - taken)
        ]
    picked = picked[:top_n]
    picked += [j for j in newest if j not in picked][: top_n - len(picked)]
    picked += [j for j in every if j not in picked][: top_n - len(picked)]
    return sorted(picked, key=lambda j: j.published_at, reverse=True)
