import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
from tenacity import wait_none

from pipeline.http import get_json, send
from pipeline.models import RawJob
from pipeline.settings import Settings

FIXTURES = Path(__file__).parent / "fixtures"
GETONBRD_URL = "https://www.getonbrd.com/api/v0/categories/programming/jobs"
# One hour after the newest offer in the recorded fixture.
NOW = datetime.fromtimestamp(1795680197 + 3600, UTC)
BACKEND = "http://backend.test"
JOBS_URL = f"{BACKEND}/api/v1/jobs"


@pytest.fixture(autouse=True)
def no_retry_wait():
    for fn in (get_json, send):
        fn.retry.wait = wait_none()  # type: ignore[attr-defined]


@pytest.fixture
def settings(tmp_path) -> Settings:
    profile = tmp_path / "profile.yaml"
    profile.write_text("getonbrd_categories: [programming]\n", encoding="utf-8")
    # _env_file=None: never read a developer's local .env inside tests.
    options: dict[str, Any] = {"_env_file": None}
    return Settings(
        PROFILE_PATH=profile,
        BACKEND_BASE_URL=BACKEND,
        BACKEND_API_KEY="k",
        OPENROUTER_API_KEY="",
        **options,
    )


@pytest.fixture
def getonbrd_page() -> dict:
    return json.loads((FIXTURES / "getonbrd_programming_ar.json").read_text(encoding="utf-8"))


def job(**overrides) -> RawJob:
    data = {
        "source": "getonbrd",
        "external_id": "x",
        "title": "Backend Developer",
        "company": "Acme",
        "location": "Remoto",
        "modality": "remote",
        "salary": None,
        "summary": "Senior · Remoto · Python",
        "language": "es",
        "url": "https://www.getonbrd.com/jobs/x",
        "published_at": NOW,
    }
    return RawJob.model_validate({**data, **overrides})
