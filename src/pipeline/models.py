from datetime import datetime
from typing import Literal

from pydantic import BaseModel

Language = Literal["es", "en"]
Modality = Literal["remote", "hybrid", "onsite"]


class RawJob(BaseModel):
    """One offer normalized from any source; field names match the backend's JobOfferCreate."""

    source: str
    external_id: str
    title: str
    company: str
    location: str
    modality: Modality
    salary: str | None
    summary: str
    language: Language
    url: str
    published_at: datetime
