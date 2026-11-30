"""Pieces shared by the job sources."""

import re

from pipeline.models import Modality

TAG = re.compile(r"<[^>]+>")
MODALITY_LABEL: dict[Modality, str] = {
    "remote": "Remoto",
    "hybrid": "Híbrido",
    "onsite": "Presencial",
}
MAX_LOCATION = 150  # backend column size
MAX_SALARY = 100


def is_tech(title: str, keywords: list[str]) -> bool:
    return any(re.search(rf"\b{re.escape(k)}", title, re.I) for k in keywords)
