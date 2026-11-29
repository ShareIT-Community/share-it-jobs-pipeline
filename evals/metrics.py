"""Pure metrics over hand-reviewed offers and their successful predictions."""

from typing import TypedDict

from evals.dataset import DatasetRow, Prediction, job_id
from pipeline.rank import rank
from pipeline.settings import Profile

K = 10


class Metrics(TypedDict):
    reviewed_rows: int
    predicted_reviewed_rows: int
    failed_rows: int
    accuracy: dict[str, float | None]
    stack: dict[str, float | None]
    invented_salary_rate: float | None
    precision_at_10: dict[str, float | None]


def ratio(numerator: int, denominator: int) -> float | None:
    return numerator / denominator if denominator else None


def evaluate(
    rows: list[DatasetRow],
    predictions: dict[str, Prediction],
    profile: Profile,
    *,
    failed_ids: set[str] | None = None,
) -> Metrics:
    reviewed = [row for row in rows if row.reviewed]
    scored = [row for row in reviewed if row.id in predictions]
    pairs = [(row.labels, predictions[row.id].extraction) for row in scored]
    accuracy = {
        name: ratio(sum(getattr(labels, name) == pred[name] for labels, pred in pairs), len(pairs))
        for name in ("seniority", "remoto_latam", "ingles", "salario")
    }
    salaries = [pred["salario"] for labels, pred in pairs if labels.salario is None]

    true_positives = predicted_tags = labelled_tags = 0
    for labels, prediction in pairs:
        actual = {tag.casefold() for tag in prediction["stack"]}
        expected = {tag.casefold() for tag in labels.stack}
        true_positives += len(actual & expected)
        predicted_tags += len(actual)
        labelled_tags += len(expected)

    relevant_ids = {row.id for row in scored if row.labels.relevant is True}
    model_top = sorted(
        scored,
        key=lambda row: (predictions[row.id].extraction["score"], row.job.published_at),
        reverse=True,
    )[:K]
    date_top = rank(
        [row.job for row in scored],
        K,
        profile.language_quota,
        profile.early_career_slots,
        profile.max_per_company,
    )
    return {
        "reviewed_rows": len(reviewed),
        "predicted_reviewed_rows": len(scored),
        "failed_rows": len({row.id for row in reviewed} & (failed_ids or set())),
        "accuracy": accuracy,
        "stack": {
            "precision": (ratio(true_positives, predicted_tags) or 0.0) if scored else None,
            "recall": (ratio(true_positives, labelled_tags) or 0.0) if scored else None,
            "f1": (ratio(2 * true_positives, predicted_tags + labelled_tags) or 0.0)
            if scored
            else None,
        },
        "invented_salary_rate": ratio(
            sum(salary is not None for salary in salaries), len(salaries)
        ),
        "precision_at_10": {
            "model": ratio(sum(row.id in relevant_ids for row in model_top), len(model_top)),
            "date": ratio(sum(job_id(job) in relevant_ids for job in date_top), len(date_top)),
        },
    }
