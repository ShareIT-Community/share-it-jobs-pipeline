import unicodedata

from pipeline.models import RawJob


def _norm(text: str) -> str:
    ascii_text = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode()
    return " ".join(ascii_text.lower().split())


def dedupe(jobs: list[RawJob]) -> list[RawJob]:
    """First occurrence wins, by (source, external_id) and by normalized (company, title)."""
    seen_ids: set[tuple[str, str]] = set()
    seen_titles: set[tuple[str, str]] = set()
    unique: list[RawJob] = []
    for job in jobs:
        key_id = (job.source, job.external_id)
        key_title = (_norm(job.company), _norm(job.title))
        if key_id in seen_ids or key_title in seen_titles:
            continue
        seen_ids.add(key_id)
        seen_titles.add(key_title)
        unique.append(job)
    return unique
