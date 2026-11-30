import asyncio
import json
from datetime import timedelta

import httpx2
import pytest
import respx

from evals.build_dataset import build, draft, merge, sample
from evals.dataset import DatasetRow, Labels, Prediction, read_jsonl, write_dataset
from evals.metrics import evaluate
from evals.run_evals import model_filename, run
from pipeline import extract
from pipeline.settings import Profile
from tests.conftest import GETONBRD_URL, NOW, job
from tests.test_extract import GOOD, answer
from tests.test_extract import llm as llm


def test_extraction_metrics_count_only_reviewed_predictions():
    labels = Labels(
        seniority="junior",
        stack=["Python", "SQL"],
        remoto_latam="si",
        ingles="intermedio",
        salario=None,
        relevant=True,
    )
    rows = [
        DatasetRow(id=f"getonbrd:{i}", job=job(external_id=str(i)), labels=labels, reviewed=i < 4)
        for i in range(5)
    ]
    rows[2].labels = labels.model_copy(update={"salario": "USD 4000"})
    good = Prediction(
        id=rows[0].id,
        extraction={
            "seniority": "junior",
            "stack": ["python", "PYTHON", "Docker"],
            "remoto_latam": "si",
            "ingles": "intermedio",
            "salario": None,
            "score": 5,
            "resumen_es": "A stored response.",
            "motivo_score": "Matches the profile.",
        },
    )
    bad = Prediction(
        id=rows[1].id,
        extraction=good.extraction
        | {
            "seniority": "senior",
            "stack": ["SQL"],
            "remoto_latam": "no",
            "ingles": "basico",
            "salario": "USD 3000",
        },
    )
    paid = Prediction(
        id=rows[2].id,
        extraction=good.extraction | {"stack": [], "salario": "USD 4,000"},
    )
    report = evaluate(
        rows,
        {p.id: p for p in (good, bad, paid)} | {rows[4].id: good},
        Profile(getonbrd_categories=[]),
        failed_ids={rows[3].id, rows[4].id},
    )

    assert report["reviewed_rows"] == 4
    assert report["predicted_reviewed_rows"] == 3
    assert report["failed_rows"] == 1
    assert report["accuracy"] == {
        "seniority": 2 / 3,
        "remoto_latam": 2 / 3,
        "ingles": 2 / 3,
        "salario": 1 / 3,
    }
    assert report["stack"] == pytest.approx({"precision": 2 / 3, "recall": 1 / 3, "f1": 4 / 9})
    assert report["invented_salary_rate"] == 0.5


def test_ranking_uses_identical_reviewed_candidates():
    rows = [
        DatasetRow(
            id=f"getonbrd:{i}",
            job=job(external_id=str(i), published_at=NOW + timedelta(days=i)),
            labels=Labels(relevant=i == 0 or i >= 11),
            reviewed=i != 11,
        )
        for i in range(13)
    ]
    predictions = {
        row.id: Prediction(
            id=row.id,
            extraction={
                "score": 10 if i in (0, 11) else 3,
                "stack": [],
                "salario": None,
                "seniority": "desconocido",
                "remoto_latam": "desconocido",
                "ingles": "desconocido",
                "resumen_es": "",
                "motivo_score": "",
            },
        )
        for i, row in enumerate(rows[:-1])
    }

    report = evaluate(rows, predictions, Profile(getonbrd_categories=[]))

    assert report["precision_at_10"] == {"model": 0.1, "date": 0.0}
    assert report["stack"] == {"precision": 0.0, "recall": 0.0, "f1": 0.0}


@pytest.mark.parametrize("reviewed", [None, False, True])
def test_no_scored_rows_produce_no_metrics(reviewed):
    rows = (
        []
        if reviewed is None
        else [
            DatasetRow(
                id="getonbrd:x", job=job(), labels=Labels(relevant=False), reviewed=reviewed
            ),
        ]
    )
    predictions = (
        {}
        if reviewed
        else {
            "getonbrd:x": Prediction(
                id="getonbrd:x",
                extraction={
                    "score": 10,
                    "stack": [],
                    "salario": None,
                    "seniority": "desconocido",
                    "remoto_latam": "desconocido",
                    "ingles": "desconocido",
                    "resumen_es": "",
                    "motivo_score": "",
                },
            ),
        }
    )
    report = evaluate(rows, predictions, Profile(getonbrd_categories=[]))

    assert report["reviewed_rows"] == int(bool(reviewed))
    assert report["predicted_reviewed_rows"] == 0
    assert report["failed_rows"] == 0
    assert all(value is None for value in report["accuracy"].values())
    assert all(value is None for value in report["stack"].values())
    assert report["invented_salary_rate"] is None
    assert report["precision_at_10"] == {"model": None, "date": None}


@pytest.mark.parametrize(
    "source_level,label",
    [
        ("trainee", "junior"),
        ("junior", "junior"),
        ("semi_senior", "semi_senior"),
        ("senior", "senior"),
        (None, "desconocido"),
    ],
)
def test_draft_uses_source_fields_and_preserves_description(source_level, label):
    row = draft(job(seniority=source_level, stack=["Python"], salary="USD 3000", description="Raw"))

    assert row.id == "getonbrd:x"
    assert row.model_dump()["job"]["description"] == "Raw"
    assert not row.reviewed
    assert row.labels.model_dump() == {
        "seniority": label,
        "stack": ["Python"],
        "salario": "USD 3000",
        "remoto_latam": "desconocido",
        "ingles": "desconocido",
        "relevant": None,
    }


def test_sample_spreads_sources_and_languages():
    jobs = [
        job(external_id="a", source="getonbrd", language="es"),
        job(external_id="b", source="getonbrd", language="es"),
        job(external_id="c", source="getonbrd", language="en"),
        job(external_id="d", source="lever", language="en"),
    ]

    assert [row.external_id for row in sample(jobs, 3)] == ["a", "d", "c"]


def test_merge_preserves_reviewed_rows_even_when_not_sampled(tmp_path):
    old = [
        DatasetRow(
            id=f"getonbrd:{external_id}",
            job=job(external_id=external_id, description="Old"),
            labels=Labels(relevant=True),
            reviewed=True,
        )
        for external_id in ("kept", "unsampled")
    ]
    path = tmp_path / "dataset.jsonl"
    write_dataset(path, old + [draft(job(description="Stale draft"))])
    new = [draft(job(external_id=external_id, description="New")) for external_id in ("kept", "x")]

    write_dataset(path, merge(read_jsonl(path, DatasetRow), new))

    assert read_jsonl(path, DatasetRow) == [old[0], new[1], old[1]]


@respx.mock
def test_builder_fetches_without_calling_the_llm(settings, getonbrd_page, llm, tmp_path):
    path = tmp_path / "dataset.jsonl"
    settings.OPENROUTER_API_KEY = "fake-key"
    route = respx.get(GETONBRD_URL).respond(json=getonbrd_page)

    [row] = asyncio.run(build(settings, 1, path, now=NOW))

    assert route.called and not llm.requests
    assert row.job.description and row == read_jsonl(path, DatasetRow)[0]


def test_runner_saves_resumes_and_stops_on_rate_limit(settings, llm, tmp_path):
    dataset = tmp_path / "dataset.jsonl"
    results = tmp_path / "results"
    model = "some/free-model:free"
    filename = model_filename(model)
    rows = [
        draft(job(external_id=str(i), description=f"Original description {i}")) for i in range(5)
    ]
    for row in rows[:4]:
        row.labels.relevant = True
        row.reviewed = True
    write_dataset(dataset, rows)
    settings.OPENROUTER_API_KEY = "fake-key"
    settings.LLM_FALLBACK_MODELS = "not/this-model"
    llm.responses = [answer(GOOD), httpx2.Response(500), httpx2.Response(429)]

    report = asyncio.run(run(settings, model, dataset, results, limit=4))
    assert report["rate_limited"]
    assert report["reviewed_rows"] == 4
    assert report["predicted_reviewed_rows"] == report["failed_rows"] == 1
    assert len(llm.requests) == 3
    [first] = read_jsonl(results / f"{filename}.jsonl", Prediction)
    assert first.id == rows[0].id
    assert json.loads((results / f"{filename}.metrics.json").read_text(encoding="utf-8")) == report
    for body in llm.bodies():
        assert body["model"] == model and "models" not in body
        assert '"country_code":"AR"' in body["messages"][0]["content"]

    llm.requests.clear()
    llm.responses = [answer(GOOD)]
    report = asyncio.run(run(settings, model, dataset, results, limit=3))
    assert not report["rate_limited"]
    assert report["predicted_reviewed_rows"] == 3 and report["failed_rows"] == 0
    assert len(llm.requests) == 2
    assert "Original description 1" in llm.bodies()[0]["messages"][1]["content"]
    assert "Original description 2" in llm.bodies()[1]["messages"][1]["content"]

    llm.requests.clear()
    report = asyncio.run(run(settings, model, dataset, results, include_unreviewed=True))
    assert len(llm.requests) == 2
    assert report["reviewed_rows"] == report["predicted_reviewed_rows"] == 4
    assert len(read_jsonl(results / f"{filename}.jsonl", Prediction)) == 5


@pytest.mark.parametrize(
    ("candidate_limit", "scored_candidates", "model_precision"), [(4, 2, 1 / 3), (10, 3, 0.0)]
)
def test_runner_replays_ranking_with_the_production_cutoff_and_unscored_fallback(
    settings, llm, tmp_path, candidate_limit, scored_candidates, model_precision
):
    dataset = tmp_path / "dataset.jsonl"
    rows = [
        DatasetRow(
            id=f"getonbrd:{i}",
            job=job(external_id=str(i), published_at=NOW + timedelta(minutes=i)),
            labels=Labels(relevant=i == 4),
            reviewed=True,
        )
        for i in range(5)
    ]
    write_dataset(dataset, rows)
    settings.TOP_N = 3
    settings.LLM_MAX_CANDIDATES = candidate_limit
    settings.OPENROUTER_API_KEY = "fake-key"
    llm.responses = [
        answer(GOOD, score=10),
        answer(GOOD, score=5),
        answer(GOOD, score=4),
        httpx2.Response(500),
        httpx2.Response(500),
    ]

    report = asyncio.run(run(settings, "some/model", dataset, tmp_path / "results"))

    assert report["precision_at_10"] == {"model": 0.0, "date": 0.0}
    assert report["ranking_policy_replay"] == {
        "reviewed_candidates": 5,
        "score_candidate_limit": candidate_limit,
        "score_candidates": min(candidate_limit, 5),
        "score_candidates_with_predictions": scored_candidates,
        "top_n": 3,
        "date_selected": 3,
        "score_selected": 3,
        # The cutoff excludes the oldest scored row, freeing a slot for a relevant unscored row.
        "precision": {"model": model_precision, "date": 1 / 3},
    }


def test_cached_predictions_are_reused_only_while_prompt_and_job_match(settings, llm, tmp_path):
    dataset = tmp_path / "dataset.jsonl"
    results = tmp_path / "results"
    row = draft(job(description="First description"))
    row.labels.relevant = True
    row.reviewed = True
    write_dataset(dataset, [row])
    settings.OPENROUTER_API_KEY = "fake-key"
    llm.responses = [answer(GOOD)] * 3

    asyncio.run(run(settings, "some/model", dataset, results))
    asyncio.run(run(settings, "some/model", dataset, results))
    assert len(llm.requests) == 1

    row.job.description = "Edited description"
    write_dataset(dataset, [row])
    asyncio.run(run(settings, "some/model", dataset, results))
    assert len(llm.requests) == 2

    settings.PROFILE_PATH.write_text(
        "getonbrd_categories: [programming]\nearly_career_slots: 1\n", encoding="utf-8"
    )
    asyncio.run(run(settings, "some/model", dataset, results))
    assert len(llm.requests) == 3


@pytest.mark.parametrize(
    ("protocol_attribute", "changed_value"),
    [
        ("MAX_INPUT_CHARS", 24),
        ("VALIDATION_RETRIES", 1),
        ("EXTRACTION_VALIDATION_VERSION", 99),
    ],
)
def test_cache_refreshes_when_the_extraction_protocol_changes(
    settings, llm, tmp_path, monkeypatch, protocol_attribute, changed_value
):
    dataset = tmp_path / "dataset.jsonl"
    results = tmp_path / "results"
    row = draft(job(description="Original description with a tail that can be truncated"))
    row.labels.relevant = True
    row.reviewed = True
    write_dataset(dataset, [row])
    settings.OPENROUTER_API_KEY = "fake-key"
    llm.responses = [answer(GOOD)] * 2

    asyncio.run(run(settings, "some/model", dataset, results))
    monkeypatch.setattr(extract, protocol_attribute, changed_value, raising=False)
    asyncio.run(run(settings, "some/model", dataset, results))

    assert len(llm.requests) == 2
    if protocol_attribute == "MAX_INPUT_CHARS":
        assert llm.bodies()[-1]["messages"][1]["content"].endswith(row.job.description[:24])


def test_predictions_without_a_key_are_predicted_again(settings, llm, tmp_path):
    dataset = tmp_path / "dataset.jsonl"
    results = tmp_path / "results"
    row = draft(job())
    row.labels.relevant = True
    row.reviewed = True
    write_dataset(dataset, [row])
    results.mkdir()
    old = Prediction(id=row.id, extraction={})
    (results / f"{model_filename('some/model')}.jsonl").write_text(
        old.model_dump_json(exclude={"key"}) + "\n", encoding="utf-8"
    )
    settings.OPENROUTER_API_KEY = "fake-key"
    llm.responses = [answer(GOOD)]

    asyncio.run(run(settings, "some/model", dataset, results))

    assert len(llm.requests) == 1


def test_unreviewed_rows_are_skipped_by_default(settings, llm, tmp_path):
    dataset = tmp_path / "dataset.jsonl"
    write_dataset(dataset, [draft(job())])

    report = asyncio.run(run(settings, "some/model", dataset, tmp_path / "results"))

    assert report["reviewed_rows"] == report["predicted_reviewed_rows"] == 0
    assert not llm.requests


def test_model_ranking_applies_the_company_cap():
    rows = [
        DatasetRow(
            id=f"getonbrd:{i}",
            job=job(external_id=str(i), company="Acme" if i < 2 else f"Company {i}"),
            labels=Labels(relevant=i < 2),
            reviewed=True,
        )
        for i in range(11)
    ]
    predictions = {
        row.id: Prediction(
            id=row.id,
            extraction={
                "score": 10 if i < 2 else 1,
                "stack": [],
                "salario": None,
                "seniority": "desconocido",
                "remoto_latam": "desconocido",
                "ingles": "desconocido",
                "resumen_es": "",
                "motivo_score": "",
            },
        )
        for i, row in enumerate(rows)
    }

    report = evaluate(rows, predictions, Profile(getonbrd_categories=[], max_per_company=1))

    # Acme's second top-scored offer gives way to another company, as in production.
    assert report["precision_at_10"]["model"] == 0.1


def test_committed_dataset_and_proposals_have_unique_ids_and_valid_labels():
    from evals.dataset import DATASET
    from evals.review import PROPOSALS, read_proposals

    rows = read_jsonl(DATASET, DatasetRow)
    assert len({row.id for row in rows}) == len(rows)
    read_proposals(PROPOSALS)


def test_runner_rejects_a_zero_limit(monkeypatch):
    from evals import run_evals

    monkeypatch.setattr("sys.argv", ["run_evals", "--limit", "0"])
    with pytest.raises(SystemExit) as exit_info:
        run_evals.main()
    assert exit_info.value.code == 2
