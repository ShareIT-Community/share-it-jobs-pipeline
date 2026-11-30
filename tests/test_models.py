import pytest
from pydantic import ValidationError

from pipeline.models import Extraction
from tests.conftest import job

# Spanish prose with no function words at all: a tie, which used to count as English.
TECH_SUMMARY = (
    "Backend senior Python Django AWS Docker Kubernetes. Remoto LATAM, inglés avanzado, "
    "stack moderno, cultura ágil, mentoring continuo."
)


def test_long_title_and_company_are_cut_to_the_backend_limits():
    offer = job(title="T" * 300, company="C" * 200)
    assert len(offer.title) == 200 and offer.title.endswith("…")
    assert len(offer.company) == 150 and offer.company.endswith("…")
    assert job(title="T" * 200).title == "T" * 200


def test_a_url_over_the_backend_limit_is_invalid():
    with pytest.raises(ValidationError):
        job(url="https://example.com/" + "a" * 500)


def test_spanish_summary_full_of_tech_terms_is_accepted():
    extraction = Extraction.model_validate(
        {
            "seniority": "senior",
            "stack": ["Python"],
            "remoto_latam": "si",
            "salario": None,
            "ingles": "intermedio",
            "resumen_es": TECH_SUMMARY,
            "score": 5,
            "motivo_score": "x",
        },
        context={"title": "Backend", "description": ""},
    )
    assert extraction.resumen_es == TECH_SUMMARY
