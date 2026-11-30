"""Agreement between reviewers: pure functions over their Labels."""

from typing import Any

from evals.dataset import Labels

FIELDS = list(Labels.model_fields)


def _normal(labels: Labels, field: str) -> Any:
    value = getattr(labels, field)
    if field == "stack":
        return frozenset(tech.strip().lower() for tech in value)
    return value.strip() if field == "salario" and value is not None else value


def disagreements(by_reviewer: dict[str, Labels]) -> dict[str, dict[str, Any]]:
    """Fields where the reviewers differ, with each reviewer's own value."""
    return {
        field: {name: getattr(labels, field) for name, labels in by_reviewer.items()}
        for field in FIELDS
        if len({_normal(labels, field) for labels in by_reviewer.values()}) > 1
    }


def field_agreement(rows: list[dict[str, Labels]]) -> dict[str, float | None]:
    """Percent of rows with 2+ reviewers where all of them agree, per field."""
    shared = [row for row in rows if len(row) > 1]
    return {
        field: (
            100 * sum(field not in disagreements(row) for row in shared) / len(shared)
            if shared
            else None
        )
        for field in FIELDS
    }


def cohen_kappa(a: list[bool], b: list[bool]) -> float | None:
    """Cohen kappa for two yes/no raters; None when chance agreement is 1 (undefined)."""
    if len(a) != len(b) or not a:
        raise ValueError("Both reviewers need the same, non-empty list of rows")
    observed = sum(x == y for x, y in zip(a, b, strict=True)) / len(a)
    yes_a, yes_b = sum(a) / len(a), sum(b) / len(b)
    expected = yes_a * yes_b + (1 - yes_a) * (1 - yes_b)
    return None if expected == 1 else (observed - expected) / (1 - expected)
