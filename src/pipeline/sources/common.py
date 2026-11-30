"""Pieces shared by the job sources."""

import re
from typing import NamedTuple

from pipeline.models import Modality, RawJob

TAG = re.compile(r"<[^>]+>")
MODALITY_LABEL: dict[Modality, str] = {
    "remote": "Remoto",
    "hybrid": "Híbrido",
    "onsite": "Presencial",
}
MAX_LOCATION = 150  # backend column size
MAX_SALARY = 100


class Listing(NamedTuple):
    jobs: list[RawJob]
    # None means the listing cannot prove absence; an empty set is a valid empty listing.
    observed_ids: set[str] | None


class SourceFetch(NamedTuple):
    jobs: list[RawJob]
    failed: int
    open_ids: dict[str, set[str]]


def listed_ids(items: list[object]) -> set[str] | None:
    """An unidentified row means absence cannot prove that a job closed."""
    ids: set[str] = set()
    for item in items:
        value = item.get("id") if isinstance(item, dict) else None
        if isinstance(value, str) and value.strip():
            ids.add(value)
        elif type(value) is int:
            ids.add(str(value))
        else:
            return None
    return ids


def is_tech(title: str, keywords: list[str]) -> bool:
    return any(re.search(rf"\b{re.escape(k)}", title, re.I) for k in keywords)
