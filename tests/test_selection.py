from datetime import timedelta

from pipeline import filters
from pipeline.dedupe import dedupe
from pipeline.language import detect_language
from pipeline.rank import rank
from tests.conftest import NOW, job


def test_detect_language():
    assert detect_language("Buscamos un desarrollador con experiencia en Python") == "es"
    assert detect_language("We are looking for a developer with experience in Python") == "en"


def test_keeps_only_the_last_seven_days():
    fresh = job(external_id="a", published_at=NOW - timedelta(days=7))
    old = job(external_id="b", published_at=NOW - timedelta(days=7, seconds=1))

    assert filters.apply([fresh, old], NOW, 7, []) == [fresh]


def test_excludes_location_restricted_and_profile_words():
    us_only = job(external_id="a", title="Backend Engineer (US only)")
    sales = job(external_id="b", title="Sales Engineer")
    ok = job(external_id="c")

    assert filters.apply([us_only, sales, ok], NOW, 7, ["sales"]) == [ok]


def test_excludes_us_remote_and_open_applications():
    us_remote = job(external_id="a", title="Senior Software Engineer - (US Remote)")
    evergreen = job(external_id="b", title="Senior Back-end Engineer - Open Application")
    ok = job(external_id="c")

    assert filters.apply([us_remote, evergreen, ok], NOW, 7, []) == [ok]


def test_dedupes_by_id_and_by_normalized_company_and_title():
    first = job(external_id="a", title="Desarrollador Backend")
    same_id = job(external_id="a", title="Otro")
    same_title = job(external_id="b", company=" acme ", title="DESARROLLADOR  BACKEND")
    other = job(external_id="c", title="Frontend")

    assert dedupe([first, same_id, same_title, other]) == [first, other]


def offers(language: str, count: int):
    return [
        job(
            external_id=f"{language}{i}",
            title=f"{language}{i}",
            language=language,
            published_at=NOW - timedelta(hours=i),
        )
        for i in range(count)
    ]


def test_rank_applies_the_language_quota_newest_first():
    top = rank(offers("es", 8) + offers("en", 8), 10, {"es": 6, "en": 4})

    assert [j.language for j in top].count("es") == 6
    assert [j.language for j in top].count("en") == 4
    assert top == sorted(top, key=lambda j: j.published_at, reverse=True)


def test_rank_fills_a_short_language_with_the_other():
    top = rank(offers("es", 2) + offers("en", 12), 10, {"es": 6, "en": 4})

    assert [j.language for j in top].count("es") == 2
    assert len(top) == 10
