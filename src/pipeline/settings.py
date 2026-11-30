from pathlib import Path
from typing import Literal

import yaml
from pydantic import BaseModel, Field, NonNegativeInt, PositiveInt
from pydantic_settings import BaseSettings, SettingsConfigDict

ROOT = Path(__file__).resolve().parents[2]
DEFAULT_LANGFUSE_HOST = "https://cloud.langfuse.com"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    DRY_RUN: bool = True
    TOP_N: int = Field(default=10, ge=1)
    MAX_AGE_DAYS: int = Field(default=7, ge=1)
    RANK_BY: Literal["date", "score"] = "date"
    BACKEND_BASE_URL: str = "http://localhost:8000"
    BACKEND_API_KEY: str = ""
    PRUNE_MAX_SHARE: float = Field(default=0.5, gt=0, le=1)  # per-source cap on one run's deletions
    HIMALAYAS_API_KEY: str = ""  # optional: Himalayas works without it, with lower limits
    OPENROUTER_API_KEY: str = ""  # optional: enables LLM extraction
    LLM_MAX_CANDIDATES: int = Field(default=40, ge=1)
    LLM_MODEL: str = "openrouter/free"  # a random free model per request
    LLM_FALLBACK_MODELS: str = ""  # comma-separated OpenRouter ids tried when LLM_MODEL fails
    LANGFUSE_PUBLIC_KEY: str = ""
    LANGFUSE_SECRET_KEY: str = ""
    LANGFUSE_HOST: str = DEFAULT_LANGFUSE_HOST
    PROFILE_PATH: Path = ROOT / "config" / "profile.yaml"


class Board(BaseModel):
    """A company's public job board on an applicant tracking system."""

    ats: Literal["greenhouse", "lever", "ashby"]
    slug: str
    company: str


class Profile(BaseModel):
    """Community profile (v0); tune it with the community survey."""

    country_code: str = "AR"
    getonbrd_categories: list[str]
    language_quota: dict[str, NonNegativeInt] = Field(default_factory=lambda: {"es": 6, "en": 4})
    early_career_slots: NonNegativeInt = 0
    max_per_company: PositiveInt | None = None
    exclude_words: list[str] = []
    ats_boards: list[Board] = []
    tech_title_keywords: list[str] = []
    himalayas_seniority: list[str] = []  # Himalayas levels to fetch; empty turns the source off


def load_profile(path: Path) -> Profile:
    return Profile.model_validate(yaml.safe_load(path.read_text(encoding="utf-8")))
