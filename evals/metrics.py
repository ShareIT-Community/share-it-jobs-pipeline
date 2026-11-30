"""Pure metrics over hand-reviewed offers and their successful predictions."""

from typing import TypedDict

from evals.dataset import DatasetRow, Prediction, job_id
from pipeline.models import Extraction, RawJob
from pipeline.rank import rank, score_candidates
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


class RankingPolicyReplay(TypedDict):
    reviewed_candidates: int
    score_candidate_limit: int
    score_candidates: int
    score_candidates_with_predictions: int
    top_n: int
    date_selected: int
    score_selected: int
    precision: dict[str, float | None]


def ratio(numerator: int, denominator: int) -> float | None:
    return numerator / denominator if denominator else None


def _with_prediction(job: RawJob, prediction: Prediction | None) -> RawJob:
    extraction = Extraction.model_construct(**prediction.extraction) if prediction else None
    return job.model_copy(update={"extraction": extraction})


def _precision(jobs: list[RawJob], relevant_ids: set[str]) -> float | None:
    return ratio(sum(job_id(job) in relevant_ids for job in jobs), len(jobs))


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
    # Both rankings are the production `rank`, so slots, quotas and the company cap apply.
    scored_jobs = [_with_prediction(row.job, predictions[row.id]) for row in scored]
    quota, slots, cap = profile.language_quota, profile.early_career_slots, profile.max_per_company
    model_top = rank(scored_jobs, K, quota, slots, cap, by_score=True)
    date_top = rank([row.job for row in scored], K, quota, slots, cap)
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
            "model": _precision(model_top, relevant_ids),
            "date": _precision(date_top, relevant_ids),
        },
    }


def replay_ranking_policy(
    rows: list[DatasetRow],
    predictions: dict[str, Prediction],
    profile: Profile,
    *,
    top_n: int,
    score_candidate_limit: int,
) -> RankingPolicyReplay:
    """Apply production selection to the reviewed snapshot, including unscored candidates."""
    reviewed = [row for row in rows if row.reviewed]
    jobs = [row.job for row in reviewed]
    relevant_ids = {job_id(row.job) for row in reviewed if row.labels.relevant is True}
    eligible = score_candidates(jobs, score_candidate_limit)
    model_jobs = [_with_prediction(job, predictions.get(job_id(job))) for job in eligible]
    quota, slots, cap = profile.language_quota, profile.early_career_slots, profile.max_per_company
    model_top = rank(model_jobs, top_n, quota, slots, cap, by_score=True)
    date_top = rank(jobs, top_n, quota, slots, cap)
    return {
        "reviewed_candidates": len(reviewed),
        "score_candidate_limit": score_candidate_limit,
        "score_candidates": len(eligible),
        "score_candidates_with_predictions": sum(job.extraction is not None for job in model_jobs),
        "top_n": top_n,
        "date_selected": len(date_top),
        "score_selected": len(model_top),
        "precision": {
            "model": _precision(model_top, relevant_ids),
            "date": _precision(date_top, relevant_ids),
        },
    }
