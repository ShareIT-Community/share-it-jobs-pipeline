from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field

from pipeline.tags import Seniority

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
    seniority: Seniority | None = None
    stack: list[str] = []
    # Plain-text description, only for the summarizer; never published.
    description: str = Field(default="", exclude=True)
