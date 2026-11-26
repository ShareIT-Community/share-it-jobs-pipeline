import re

from pipeline.models import RawJob

# Get on Board puts its seniority first in the summary ("Junior · ..."); ATS boards only in titles.
_EARLY_CAREER = re.compile(
    r"trainee|intern|pasant|junior|\bjr\b|semi.?senior|\bssr\b"
    r"|sin experiencia|entry.level|graduate",
    re.I,
)


def is_early_career(job: RawJob) -> bool:
    """Trainee, junior or semi senior: about half of the community (2026 survey)."""
    return bool(_EARLY_CAREER.search(f"{job.title} {job.summary}"))


def rank(
    jobs: list[RawJob], top_n: int, quota: dict[str, int], early_career_slots: int = 0
) -> list[RawJob]:
    """Newest first: early-career offers take up to `early_career_slots` first, then up to
    quota[language] per language (reserved slots count toward it); the rest fills any shortfall.

    Phase 1 ranks by date only; phase 2 adds the LLM score.
    """
    newest = sorted(jobs, key=lambda j: j.published_at, reverse=True)
    picked = [j for j in newest if is_early_career(j)][: min(early_career_slots, top_n)]
    for language, limit in quota.items():
        taken = sum(j.language == language for j in picked)
        picked += [j for j in newest if j.language == language and j not in picked][
            : max(0, limit - taken)
        ]
    picked = picked[:top_n]
    picked += [j for j in newest if j not in picked][: top_n - len(picked)]
    return sorted(picked, key=lambda j: j.published_at, reverse=True)
