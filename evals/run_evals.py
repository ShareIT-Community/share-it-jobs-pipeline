"""Evaluate a model against the hand-reviewed snapshot."""

import argparse
import asyncio
import json
import re
from hashlib import sha256
from pathlib import Path
from typing import Any

from evals.dataset import DATASET, RESULTS, DatasetRow, Prediction, read_jsonl
from evals.metrics import evaluate, replay_ranking_policy
from pipeline import extract
from pipeline.models import Extraction, RawJob
from pipeline.settings import Settings, load_profile


def model_filename(model: str) -> str:
    safe = re.sub(r"[^a-zA-Z0-9_-]+", "-", model).strip("-")[:80]
    # Windows device names, case folding and sanitized punctuation must not share caches.
    return f"{safe}-{sha256(model.encode()).hexdigest()[:12]}"


def prediction_key(model: str, prompt: str, job: RawJob) -> str:
    parts = (
        model,
        extract.extraction_input(job, prompt),
        Extraction.model_json_schema(),
        extract.VALIDATION_RETRIES,
        extract.EXTRACTION_VALIDATION_VERSION,
    )
    return sha256(json.dumps(parts).encode()).hexdigest()


async def run(
    settings: Settings,
    model: str,
    dataset_path: Path = DATASET,
    results_dir: Path = RESULTS,
    *,
    include_unreviewed: bool = False,
    limit: int | None = None,
) -> dict[str, Any]:
    rows = [
        row for row in read_jsonl(dataset_path, DatasetRow) if row.reviewed or include_unreviewed
    ][:limit]
    name = model_filename(model)
    path = results_dir / f"{name}.jsonl"
    predictions = {p.id: p for p in read_jsonl(path, Prediction)} if path.exists() else {}
    profile = load_profile(settings.PROFILE_PATH)
    prompt = extract.build_prompt(profile)
    keys = {row.id: prediction_key(model, prompt, row.job) for row in rows}
    # Stale (or key-less, older) predictions are re-predicted; the appended one wins on reload.
    pending = [
        row for row in rows if row.id not in predictions or predictions[row.id].key != keys[row.id]
    ]
    for row in pending:
        predictions.pop(row.id, None)  # a stale prediction must not be scored
    failed_ids: set[str] = set()
    limited = False
    results_dir.mkdir(parents=True, exist_ok=True)
    if pending:
        if not settings.OPENROUTER_API_KEY:
            raise ValueError("OPENROUTER_API_KEY is required for new predictions")
        client = extract.make_client(settings.OPENROUTER_API_KEY)
        try:
            with path.open("a", encoding="utf-8") as stream:
                for row in pending:
                    try:
                        result = await extract.extraction_of(client, row.job, model, [], prompt)
                    except extract.RateLimited:
                        limited = True
                        break
                    if result is None:
                        failed_ids.add(row.id)
                        continue
                    prediction = Prediction(
                        id=row.id, key=keys[row.id], extraction=result.model_dump(mode="json")
                    )
                    stream.write(prediction.model_dump_json() + "\n")
                    stream.flush()
                    predictions[row.id] = prediction
        finally:
            if client.client is not None:
                await client.client.close()

    report = {
        "model": model,
        "rate_limited": limited,
        **evaluate(rows, predictions, profile, failed_ids=failed_ids),
        "ranking_policy_replay": replay_ranking_policy(
            rows,
            predictions,
            profile,
            top_n=settings.TOP_N,
            score_candidate_limit=settings.LLM_MAX_CANDIDATES,
        ),
    }
    (results_dir / f"{name}.metrics.json").write_text(
        json.dumps(report, indent=2) + "\n", encoding="utf-8"
    )
    return report


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--model", help="OpenRouter model ID (default: LLM_MODEL)")
    parser.add_argument("--limit", type=int, help="only evaluate the first N eligible rows")
    parser.add_argument("--include-unreviewed", action="store_true", help="predict draft rows too")
    args = parser.parse_args()
    if args.limit is not None and args.limit < 1:
        parser.error("--limit must be a positive integer")
    settings = Settings()
    try:
        report = asyncio.run(
            run(
                settings,
                args.model or settings.LLM_MODEL,
                include_unreviewed=args.include_unreviewed,
                limit=args.limit,
            )
        )
    except (FileNotFoundError, ValueError) as exc:
        parser.exit(1, f"{exc}\n")
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
