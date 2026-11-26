from pipeline.models import RawJob


def rank(jobs: list[RawJob], top_n: int, quota: dict[str, int]) -> list[RawJob]:
    """Newest first, up to quota[language] per language; any shortfall is filled with the rest.

    Phase 1 ranks by date only; phase 2 adds the LLM score.
    """
    newest = sorted(jobs, key=lambda j: j.published_at, reverse=True)
    picked: list[RawJob] = []
    for language, limit in quota.items():
        picked += [j for j in newest if j.language == language][:limit]
    picked = picked[:top_n]
    picked += [j for j in newest if j not in picked][: top_n - len(picked)]
    return sorted(picked, key=lambda j: j.published_at, reverse=True)
