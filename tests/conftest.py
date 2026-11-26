import json
from datetime import UTC, datetime
from pathlib import Path

import pytest
from tenacity import wait_none

from pipeline.http import get_json
from pipeline.models import RawJob

FIXTURES = Path(__file__).parent / "fixtures"
GETONBRD_URL = "https://www.getonbrd.com/api/v0/categories/programming/jobs"
# One hour after the newest offer in the recorded fixture.
NOW = datetime.fromtimestamp(1795680197 + 3600, UTC)


@pytest.fixture(autouse=True)
def no_retry_wait():
    get_json.retry.wait = wait_none()  # type: ignore[attr-defined]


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
