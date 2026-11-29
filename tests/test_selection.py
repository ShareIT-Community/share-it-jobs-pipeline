from datetime import timedelta

from pipeline import filters
from pipeline.dedupe import dedupe
from pipeline.language import detect_language
from pipeline.models import Extraction, RawJob
from pipeline.rank import is_early_career, rank
from tests.conftest import NOW, job
from tests.test_extract import fields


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


def test_early_career_is_trainee_junior_or_semi_senior():
    assert all(is_early_career(job(seniority=s)) for s in ["trainee", "junior", "semi_senior"])
    assert not any(is_early_career(job(seniority=s)) for s in ["senior", None])


def early_career(count: int):
    return [
        job(
            external_id=f"jr{i}",
            title=f"Junior Developer {i}",
            seniority="junior",
            language="es",
            published_at=NOW - timedelta(days=5, hours=i),  # older than every senior offer
        )
        for i in range(count)
    ]


def test_rank_reserves_slots_for_early_career_offers():
    top = rank(offers("es", 8) + offers("en", 8) + early_career(5), 10, {"es": 6, "en": 4}, 3)

    assert len(top) == 10
    assert sum(is_early_career(j) for j in top) == 3
    assert [j.language for j in top].count("es") == 6  # reserved slots count toward the quota
    assert top == sorted(top, key=lambda j: j.published_at, reverse=True)


def test_rank_uses_fewer_reserved_slots_when_there_are_fewer_offers():
    top = rank(offers("es", 8) + offers("en", 8) + early_career(1), 10, {"es": 6, "en": 4}, 3)

    assert len(top) == 10
    assert sum(is_early_career(j) for j in top) == 1


def from_company(company: str, count: int, hours: int = 0):
    return [
        job(
            external_id=f"{company}{i}",
            title=f"Developer {i}",
            company=company,
            published_at=NOW - timedelta(hours=hours + i),
        )
        for i in range(count)
    ]


def test_rank_caps_offers_per_company():
    jobs = (
        from_company("Truelogic", 9)
        + from_company("Clara", 3, hours=20)
        + from_company("Nubank", 3, hours=30)
    )

    top = rank(jobs, 6, {"es": 6}, max_per_company=2)

    assert [j.company for j in top] == ["Truelogic"] * 2 + ["Clara"] * 2 + ["Nubank"] * 2


def test_rank_fills_with_capped_offers_when_there_are_not_enough_companies():
    top = rank(from_company("Truelogic", 9), 5, {"es": 6}, max_per_company=2)

    assert len(top) == 5


def scored(score: int, **overrides) -> RawJob:
    return job(extraction=Extraction.model_validate(fields(score=score)), **overrides)


def test_rank_by_score_breaks_ties_by_date():
    low = scored(2)
    older = scored(8, published_at=NOW - timedelta(days=2))
    newer = scored(8, published_at=NOW - timedelta(days=1))

    assert rank([low, older, newer], 3, {}, by_score=True) == [newer, older, low]


def test_rank_by_score_puts_unscored_offers_last_by_date():
    unscored_new = job()
    unscored_old = job(published_at=NOW - timedelta(days=1))
    zero = scored(0, published_at=NOW - timedelta(days=2))

    assert rank([unscored_old, unscored_new, zero], 3, {}, by_score=True) == [
        zero,
        unscored_new,
        unscored_old,
    ]


def test_rank_by_score_keeps_early_career_slots_language_quota_and_company_cap():
    acme_new = scored(8)
    acme_best = scored(10, published_at=NOW - timedelta(days=1))
    english = scored(9, company="English", language="en")
    spanish = scored(5, company="Spanish")
    junior = scored(2, company="Junior", language="en", seniority="junior")

    top = rank(
        [acme_new, acme_best, english, spanish, junior],
        3,
        {"es": 2, "en": 1},
        early_career_slots=1,
        max_per_company=1,
        by_score=True,
    )

    assert top == [acme_best, spanish, junior]
