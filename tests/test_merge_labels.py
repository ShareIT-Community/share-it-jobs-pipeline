import json

import pytest

from evals.dataset import DatasetRow, Labels, read_jsonl, write_dataset
from evals.merge_labels import merge_labels
from tests.conftest import job


def labelled(**fields):
    return {"seniority": "senior", "stack": ["Python"], "relevant": True} | fields


def put(directory, reviewer, row_id, labels):
    line = {
        "id": row_id,
        "labels": labels,
        "reviewer": reviewer,
        "saved_at": "2026-01-01T00:00:00Z",
    }
    with (directory / f"{reviewer}.jsonl").open("a", encoding="utf-8") as stream:
        stream.write(json.dumps(line) + "\n")


def make(tmp_path, count):
    dataset = tmp_path / "dataset.jsonl"
    rows = [
        DatasetRow(id=f"getonbrd:{i}", job=job(external_id=str(i)), labels=Labels())
        for i in range(count)
    ]
    write_dataset(dataset, rows)
    labels = tmp_path / "labels"
    labels.mkdir()
    return dataset, labels


@pytest.fixture
def files(tmp_path):
    dataset, labels = make(tmp_path, 4)
    rows = read_jsonl(dataset, DatasetRow)
    rows[3] = rows[3].model_copy(update={"labels": Labels(relevant=True), "reviewed": True})
    write_dataset(dataset, rows)
    return dataset, labels


def rows_of(dataset):
    return {row.id: row for row in read_jsonl(dataset, DatasetRow)}


def test_single_reviewer_marks_the_row_reviewed_with_their_name(files):
    put(files[1], "ana", "getonbrd:0", labelled())

    report = merge_labels(*files)

    row = rows_of(files[0])["getonbrd:0"]
    assert row.reviewed and row.reviewed_by == ["ana"] and row.labels.seniority == "senior"
    assert report["labelled"] == 1 and report["agreed"] == 1 and report["reviewers"] == 1


@pytest.mark.parametrize("incomplete", [{}, {"relevant": None}], ids=["missing", "null"])
def test_incomplete_latest_label_leaves_dataset_unchanged(files, incomplete):
    dataset, labels = files
    put(labels, "ana", "getonbrd:0", labelled())
    put(labels, "ana", "getonbrd:1", labelled())
    put(labels, "ana", "getonbrd:1", incomplete)
    before = dataset.read_bytes()

    with pytest.raises(ValueError, match=r"ana\.jsonl.*getonbrd:1.*relevant"):
        merge_labels(dataset, labels)

    assert dataset.read_bytes() == before


def test_a_valid_correction_supersedes_an_incomplete_label(files):
    dataset, labels = files
    put(labels, "ana", "getonbrd:0", {})
    put(labels, "ana", "getonbrd:0", labelled(relevant=False))

    merge_labels(dataset, labels)

    row = rows_of(dataset)["getonbrd:0"]
    assert row.reviewed and row.labels.relevant is False


def test_agreeing_reviewers_merge_even_with_stack_in_another_case_and_order(files):
    put(files[1], "ana", "getonbrd:0", labelled(stack=["Python", "SQL"]))
    put(files[1], "beto", "getonbrd:0", labelled(stack=["sql", "python"]))

    merge_labels(*files)

    row = rows_of(files[0])["getonbrd:0"]
    assert row.reviewed and row.reviewed_by == ["ana", "beto"]


def test_disagreement_keeps_the_row_and_reports_both_values(files):
    before = rows_of(files[0])["getonbrd:1"]
    put(files[1], "ana", "getonbrd:1", labelled(seniority="senior"))
    put(files[1], "beto", "getonbrd:1", labelled(seniority="junior"))

    report = merge_labels(*files)

    assert rows_of(files[0])["getonbrd:1"] == before and not before.reviewed
    assert report["disagreements"] == 1
    assert report["disagreement_rows"] == [
        {"id": "getonbrd:1", "fields": {"seniority": {"ana": "senior", "beto": "junior"}}}
    ]


def test_last_line_wins_and_unlabelled_rows_are_untouched(files):
    put(files[1], "ana", "getonbrd:0", labelled(seniority="junior"))
    put(files[1], "ana", "getonbrd:0", labelled(seniority="lead"))
    before = rows_of(files[0])

    merge_labels(*files)

    after = rows_of(files[0])
    assert after["getonbrd:0"].labels.seniority == "lead"
    assert after["getonbrd:3"] == before["getonbrd:3"] and after["getonbrd:3"].reviewed
    assert after["getonbrd:2"] == before["getonbrd:2"]


def test_rerun_is_idempotent(files):
    put(files[1], "ana", "getonbrd:0", labelled())
    put(files[1], "beto", "getonbrd:1", labelled())
    put(files[1], "ana", "getonbrd:1", labelled(seniority="junior"))
    merge_labels(*files)
    first = files[0].read_bytes()

    merge_labels(*files)

    assert files[0].read_bytes() == first


def test_report_has_agreement_and_kappa_only_for_pairs_with_enough_shared_rows(tmp_path):
    dataset, labels = make(tmp_path, 5)
    for i in range(5):
        put(labels, "ana", f"getonbrd:{i}", labelled(relevant=i % 2 == 0))
        put(labels, "beto", f"getonbrd:{i}", labelled(relevant=i % 2 == 0))
    put(labels, "carla", "getonbrd:0", labelled())

    report = merge_labels(dataset, labels)

    assert report["agreement"]["relevant"] == 100.0
    pairs = {p["pair"]: p for p in report["kappa"]}
    assert pairs["ana/beto"]["kappa"] == 1.0 and pairs["ana/beto"]["shared"] == 5
    assert pairs["ana/carla"]["kappa"] is None
    assert "not enough shared rows" in pairs["ana/carla"]["note"]
