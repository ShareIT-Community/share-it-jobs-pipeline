import argparse
import json
import threading
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer

import pytest

from evals.dataset import DatasetRow, Labels, read_labels, write_dataset
from evals.review import load, make_handler, parse_rows, reviewer_name, save
from tests.conftest import job

ACCEPTED = {
    "seniority": "senior",
    "stack": ["Python"],
    "remoto_latam": "si",
    "salario": None,
    "ingles": "avanzado",
    "relevant": False,
}


@pytest.fixture
def files(tmp_path):
    dataset = tmp_path / "dataset.jsonl"
    rows = [
        DatasetRow(
            id=f"getonbrd:{i}",
            job=job(external_id=str(i), description="Python backend role."),
            labels=Labels(),
        )
        for i in range(3)
    ]
    write_dataset(dataset, rows)
    proposals = tmp_path / "proposals.jsonl"
    proposal = {
        "id": "getonbrd:0",
        "labels": {k: v for k, v in ACCEPTED.items() if k != "relevant"},
        "evidence": {"seniority": "5+ years"},
    }
    proposals.write_text(json.dumps(proposal) + "\n", encoding="utf-8")
    return dataset, proposals, tmp_path / "labels"


def saved(files, reviewer, row_id, labels, rows=None):
    save(files[0], files[2], reviewer, row_id, labels, rows)


def lines(path):
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]


def test_reviewer_must_be_a_lowercase_slug():
    assert reviewer_name("ana-2") == "ana-2"
    for bad in ["Ana", "-ana", "a b", "a/b", ""]:
        with pytest.raises(argparse.ArgumentTypeError):
            reviewer_name(bad)


def test_parse_rows_ranges_default_and_errors():
    assert parse_rows(None, 5) == [0, 1, 2, 3, 4]
    assert parse_rows("1-2,4", 5) == [0, 1, 3]
    assert parse_rows("2-3,3-4", 5) == [1, 2, 3]
    for bad in ["x", "0-2", "3-2", "1-6", "1-", "-2", "1,,2", "1-2-3"]:
        with pytest.raises(ValueError):
            parse_rows(bad, 5)


def test_load_merges_proposals_and_counts_this_reviewers_progress(files):
    data = load(files[0], files[1], files[2], "ana")

    assert data["progress"] == {"reviewed": 0, "total": 3}
    assert data["reviewer"] == "ana" and data["range"] == "all"
    first, _, third = data["rows"]
    assert first["proposal"]["labels"]["seniority"] == "senior"
    assert first["job"]["description"] == "Python backend role."
    assert third["proposal"] is None and first["number"] == 1


def test_proposals_can_lag_behind_the_dataset(files):
    dataset, proposals, labels = files
    current = json.loads(proposals.read_text(encoding="utf-8"))
    stale = current | {"id": "getonbrd:removed"}
    proposals.write_text(json.dumps(stale) + "\n" + json.dumps(current) + "\n", encoding="utf-8")

    rows = load(dataset, proposals, labels, "ana")["rows"]

    assert [row["id"] for row in rows] == ["getonbrd:0", "getonbrd:1", "getonbrd:2"]
    assert rows[0]["proposal"]["labels"] == current["labels"]
    assert rows[1]["proposal"] is None


def test_duplicate_proposal_ids_are_rejected(files):
    dataset, proposals, labels = files
    line = proposals.read_text(encoding="utf-8")
    proposals.write_text(line * 2, encoding="utf-8")

    with pytest.raises(ValueError, match=r"Duplicate proposal.*getonbrd:0"):
        load(dataset, proposals, labels, "ana")


def test_load_shows_only_the_range_and_only_own_saved_labels(files):
    saved(files, "ana", "getonbrd:1", ACCEPTED | {"seniority": "lead"})
    saved(files, "beto", "getonbrd:2", ACCEPTED | {"seniority": "junior"})

    data = load(files[0], files[1], files[2], "ana", "2-3")

    assert [r["id"] for r in data["rows"]] == ["getonbrd:1", "getonbrd:2"]
    assert data["progress"] == {"reviewed": 1, "total": 2} and data["range"] == "2-3"
    mine, theirs = data["rows"]
    assert mine["reviewed"] and mine["labels"]["seniority"] == "lead"
    assert not theirs["reviewed"] and theirs["labels"]["seniority"] == "desconocido"
    assert "junior" not in json.dumps(data)


def test_save_appends_a_line_and_leaves_the_dataset_untouched(files):
    before = files[0].read_bytes()

    saved(files, "ana", "getonbrd:0", ACCEPTED)
    saved(files, "ana", "getonbrd:0", ACCEPTED | {"relevant": True})

    first, second = lines(files[2] / "ana.jsonl")
    assert first["id"] == "getonbrd:0" and first["reviewer"] == "ana"
    assert first["labels"] == ACCEPTED and first["saved_at"].endswith("+00:00")
    assert second["labels"]["relevant"] is True
    assert read_labels(files[2] / "ana.jsonl")["getonbrd:0"].labels.relevant is True
    assert files[0].read_bytes() == before


@pytest.mark.parametrize(
    "change", [{"seniority": "guru"}, {"relevant": None}], ids=["bad-value", "no-relevant"]
)
def test_invalid_labels_write_nothing(files, change):
    saved(files, "ana", "getonbrd:1", ACCEPTED)
    before = (files[2] / "ana.jsonl").read_bytes()

    with pytest.raises(ValueError):
        saved(files, "ana", "getonbrd:0", ACCEPTED | change)

    assert (files[2] / "ana.jsonl").read_bytes() == before


def test_unknown_or_out_of_range_id_is_rejected(files):
    with pytest.raises(KeyError):
        saved(files, "ana", "getonbrd:404", ACCEPTED)
    with pytest.raises(KeyError):
        saved(files, "ana", "getonbrd:2", ACCEPTED, "1-2")
    assert not files[2].exists()


@pytest.fixture
def server(files):
    httpd = ThreadingHTTPServer(
        ("127.0.0.1", 0), make_handler(files[0], files[1], files[2], "ana", "1-2")
    )
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{httpd.server_address[1]}"
    httpd.shutdown()
    httpd.server_close()


def post(url: str, body: dict) -> urllib.request.Request:
    return urllib.request.Request(
        url, data=json.dumps(body).encode(), headers={"Content-Type": "application/json"}
    )


def test_http_serves_the_page_rows_and_saves_to_the_reviewer_file(server, files):
    page = urllib.request.urlopen(server + "/").read().decode()
    assert "<title>" in page

    rows = json.load(urllib.request.urlopen(server + "/api/rows"))
    assert rows["progress"]["total"] == 2

    body = {"id": "getonbrd:0", "labels": ACCEPTED}
    done = urllib.request.urlopen(post(server + "/api/rows", body))
    assert json.load(done) == {"reviewed": 1, "total": 2}
    assert lines(files[2] / "ana.jsonl")[0]["id"] == "getonbrd:0"


def test_http_answers_400_with_the_validation_message(server, files):
    body = {"id": "getonbrd:0", "labels": ACCEPTED | {"relevant": None}}
    with pytest.raises(urllib.error.HTTPError) as error:
        urllib.request.urlopen(post(server + "/api/rows", body))

    assert error.value.code == 400
    assert "relevant" in json.load(error.value)["error"]
    assert not files[2].exists()
