from pathlib import Path

import pytest

from pipeline.settings import DEFAULT_LANGFUSE_HOST, Profile, Settings, load_profile


def test_settings_defaults(monkeypatch):
    for name in Settings.model_fields:
        monkeypatch.delenv(name, raising=False)

    s = Settings(_env_file=None)  # type: ignore[call-arg]

    assert s.DRY_RUN is True
    assert (s.TOP_N, s.MAX_AGE_DAYS, s.LLM_MAX_CANDIDATES) == (10, 7, 40)
    assert s.RANK_BY == "date"
    assert s.BACKEND_BASE_URL == "http://localhost:8000"
    assert s.BACKEND_API_KEY == s.OPENROUTER_API_KEY == s.HIMALAYAS_API_KEY == ""
    assert s.LLM_MODEL == "openrouter/free"
    assert s.LLM_FALLBACK_MODELS == ""
    assert s.LANGFUSE_HOST == DEFAULT_LANGFUSE_HOST
    assert s.PRUNE_MAX_SHARE == 0.5
    assert s.PROFILE_PATH.name == "profile.yaml"


@pytest.mark.parametrize("value", [0, -0.1, 1.5])
def test_prune_share_must_be_above_zero_and_at_most_one(value):
    with pytest.raises(ValueError):
        Settings(_env_file=None, PRUNE_MAX_SHARE=value)  # type: ignore[call-arg]


def test_prune_share_of_one_is_allowed():
    assert Settings(_env_file=None, PRUNE_MAX_SHARE=1).PRUNE_MAX_SHARE == 1  # type: ignore[call-arg]


def test_load_profile_reads_a_sample_and_fills_defaults(tmp_path: Path):
    path = tmp_path / "profile.yaml"
    path.write_text(
        "getonbrd_categories: [programming]\n"
        "language_quota: {es: 3, en: 2}\n"
        "ats_boards: [{ats: lever, slug: acme, company: Acme}]\n"
        "exclude_words: [unpaid]\n",
        encoding="utf-8",
    )

    profile = load_profile(path)

    assert profile.getonbrd_categories == ["programming"]
    assert profile.language_quota == {"es": 3, "en": 2}
    assert [(b.ats, b.slug, b.company) for b in profile.ats_boards] == [("lever", "acme", "Acme")]
    assert profile.exclude_words == ["unpaid"]
    assert (profile.country_code, profile.early_career_slots) == ("AR", 0)
    assert profile.max_per_company is None
    assert profile.himalayas_seniority == profile.tech_title_keywords == []


def test_profile_defaults_split_the_top_between_spanish_and_english():
    assert Profile(getonbrd_categories=[]).language_quota == {"es": 6, "en": 4}


@pytest.mark.parametrize(
    ("field", "invalid"),
    [
        ("early_career_slots", -1),
        ("language_quota", {"es": -1}),
        ("max_per_company", 0),
        ("max_per_company", -1),
    ],
)
def test_profile_rejects_invalid_ranking_bounds(field, invalid):
    with pytest.raises(ValueError, match=field):
        Profile.model_validate({"getonbrd_categories": [], field: invalid})


@pytest.mark.parametrize("cap", [None, 1])
def test_profile_accepts_ranking_boundary_values(cap):
    profile = Profile(
        getonbrd_categories=[], early_career_slots=0, language_quota={"en": 0}, max_per_company=cap
    )

    assert profile.early_career_slots == 0
    assert profile.language_quota == {"en": 0}
    assert profile.max_per_company == cap
