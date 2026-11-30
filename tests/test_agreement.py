import pytest

from evals.agreement import cohen_kappa, disagreements, field_agreement
from evals.dataset import Labels


def test_kappa_is_one_for_perfect_agreement():
    a = [True, False, True, False, True]
    assert cohen_kappa(a, a) == 1.0


def test_kappa_is_zero_at_chance_level():
    assert cohen_kappa([True, True, False, False], [True, False, True, False]) == 0.0


def test_kappa_is_undefined_when_chance_agreement_is_one():
    assert cohen_kappa([True] * 5, [True] * 5) is None


def test_kappa_rejects_different_lengths():
    with pytest.raises(ValueError):
        cohen_kappa([True], [True, False])


def labels(**fields):
    return Labels(relevant=True, **fields)


def test_disagreements_compare_stack_as_case_insensitive_sets_and_salary_trimmed():
    same = {
        "a": labels(stack=["Python", "SQL"], salario=" 3000 USD "),
        "b": labels(stack=["sql", "python"], salario="3000 USD"),
    }
    assert disagreements(same) == {}

    different = {"a": labels(seniority="senior"), "b": labels(seniority="junior")}
    assert disagreements(different) == {"seniority": {"a": "senior", "b": "junior"}}


def test_field_agreement_counts_only_rows_with_two_reviewers():
    rows = [
        {"a": labels(seniority="senior"), "b": labels(seniority="senior")},
        {"a": labels(seniority="senior"), "b": labels(seniority="junior")},
        {"a": labels(seniority="senior")},
    ]
    result = field_agreement(rows)
    assert result["seniority"] == 50.0
    assert result["relevant"] == 100.0
    assert set(field_agreement(rows[2:]).values()) == {None}
