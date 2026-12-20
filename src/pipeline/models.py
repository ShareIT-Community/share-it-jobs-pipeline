import re
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field, ValidationInfo, field_validator

from pipeline.language import is_english
from pipeline.tags import Seniority

Language = Literal["es", "en"]
Modality = Literal["remote", "hybrid", "onsite"]

MIN_CHARS, MAX_CHARS = 80, 600
_THINK = re.compile(r"<think>.*?</think>", re.S | re.I)
_SAFETY = re.compile(r"^\W*(is_?safe|safe|unsafe)\b", re.I)
_LIMITS = {"title": 200, "company": 150}  # the backend JobOffer column sizes
_NUMBERS = re.compile(r"\d+(?:[.,]\d+)*")


class Extraction(BaseModel):
    """Validated fields extracted and scored by the LLM."""

    seniority: Literal["junior", "semi_senior", "senior", "lead", "desconocido"]
    stack: list[str]
    remoto_latam: Literal["si", "no", "desconocido"]
    salario: str | None
    ingles: Literal["basico", "intermedio", "avanzado", "desconocido"]
    resumen_es: str = Field(
        description="Two or three sentences in Spanish, 200-400 characters, written from scratch."
    )
    score: int = Field(ge=0, le=10, strict=True)
    motivo_score: str

    @field_validator("stack")
    @classmethod
    def normalize_stack(cls, value: list[str]) -> list[str]:
        unique: dict[str, str] = {}
        for entry in value:
            if technology := entry.strip():
                unique.setdefault(technology.casefold(), technology)
        return list(unique.values())

    @field_validator("salario")
    @classmethod
    def salary_has_evidence(cls, value: str | None, info: ValidationInfo) -> str | None:
        # Free models often write the JSON null as text.
        if value is None or value.strip().casefold() in {"", "null", "none"}:
            return None
        # This checks numeric evidence only; the prompt requires explicit compensation.
        amounts = set(_NUMBERS.findall(value))
        description = (info.context or {}).get("description", "")
        if not amounts or not amounts.issubset(_NUMBERS.findall(description)):
            raise ValueError("copy explicit salary amounts from the description, or use null")
        return value

    @field_validator("resumen_es")
    @classmethod
    def usable(cls, value: str, info: ValidationInfo) -> str:
        """A summary in Spanish of sensible length; not a safety verdict or the bare title."""
        text = " ".join(_THINK.sub(" ", value).split()).strip("\"' ")
        title = (info.context or {}).get("title", "")
        if not MIN_CHARS <= len(text) <= MAX_CHARS:
            raise ValueError(f"must be {MIN_CHARS}-{MAX_CHARS} characters, got {len(text)}")
        if _SAFETY.match(text) or text.casefold() == title.casefold():
            raise ValueError("must summarize the offer, not classify it or repeat its title")
        if is_english(text):
            raise ValueError("must be written in Spanish")
        return text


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
    url: str = Field(max_length=500)
    published_at: datetime
    seniority: Seniority | None = None
    stack: list[str] = []

    @field_validator("title", "company")
    @classmethod
    def fit_backend_limit(cls, value: str, info: ValidationInfo) -> str:
        limit = _LIMITS[str(info.field_name)]
        return value if len(value) <= limit else value[: limit - 1] + "…"

    # Extraction inputs and results stay local; only the summary is published.
    description: str = Field(default="", exclude=True)
    extraction: Extraction | None = Field(default=None, exclude=True)
