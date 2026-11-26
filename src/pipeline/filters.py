import re
from datetime import datetime, timedelta

from pipeline.models import RawJob

# Get on Board's country_code=AR already returns only offers open to Argentina;
# this is the second line of defense for wording that still restricts the location.
_EXCLUDE = re.compile(
    r"\b(us only|usa only|remote - us|us remote|must be located in|solo chile|open application)\b",
    re.I,
)


def is_recent(job: RawJob, now: datetime, max_age_days: int) -> bool:
    return now - job.published_at <= timedelta(days=max_age_days)


def is_allowed(job: RawJob, exclude_words: list[str]) -> bool:
    text = f"{job.title} {job.location}".lower()
    return not _EXCLUDE.search(text) and not any(w.lower() in text for w in exclude_words)


def apply(
    jobs: list[RawJob], now: datetime, max_age_days: int, exclude_words: list[str]
) -> list[RawJob]:
    return [j for j in jobs if is_recent(j, now, max_age_days) and is_allowed(j, exclude_words)]
