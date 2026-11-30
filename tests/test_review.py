import json
import threading
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer

import pytest

from evals.dataset import DatasetRow, Labels, read_jsonl, write_dataset
from evals.review import load, make_handler, save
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
        for i in range(2)
    ]
    write_dataset(dataset, rows)
    proposals = tmp_path / "proposals.jsonl"
    proposal = {
        "id": "getonbrd:0",
        "labels": {k: v for k, v in ACCEPTED.items() if k != "relevant"},
        "evidence": {"seniority": "5+ years"},
    }
    proposals.write_text(json.dumps(proposal) + "\n", encoding="utf-8")
    return dataset, proposals


def test_load_merges_proposals_and_counts_progress(files):
    data = load(*files)

    assert data["progress"] == {"reviewed": 0, "total": 2}
    first, second = data["rows"]
    assert first["proposal"]["labels"]["seniority"] == "senior"
    assert first["proposal"]["evidence"] == {"seniority": "5+ years"}
    assert first["job"]["description"] == "Python backend role."
    assert second["proposal"] is None


def test_load_works_without_a_proposals_file(files, tmp_path):
    data = load(files[0], tmp_path / "missing.jsonl")

    assert [row["proposal"] for row in data["rows"]] == [None, None]


def test_save_marks_the_row_reviewed_and_keeps_the_rest(files):
    save(files[0], "getonbrd:0", ACCEPTED)

    first, second = read_jsonl(files[0], DatasetRow)
    assert first.reviewed and first.labels.model_dump() == ACCEPTED
    assert first.job.description == "Python backend role."
    assert not second.reviewed and second.labels == Labels()


@pytest.mark.parametrize(
    "change", [{"seniority": "guru"}, {"relevant": None}], ids=["bad-value", "no-relevant"]
)
def test_invalid_labels_leave_the_file_unchanged(files, change):
    before = files[0].read_bytes()

    with pytest.raises(ValueError):
        save(files[0], "getonbrd:0", ACCEPTED | change)

    assert files[0].read_bytes() == before


def test_unknown_id_is_rejected(files):
    with pytest.raises(KeyError):
        save(files[0], "getonbrd:404", ACCEPTED)


@pytest.fixture
def server(files):
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(*files))
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{httpd.server_address[1]}"
    httpd.shutdown()
    httpd.server_close()


def post(url: str, body: dict) -> urllib.request.Request:
    return urllib.request.Request(
        url, data=json.dumps(body).encode(), headers={"Content-Type": "application/json"}
    )


def test_http_serves_the_page_rows_and_saves(server, files):
    page = urllib.request.urlopen(server + "/").read().decode()
    assert "<title>" in page

    rows = json.load(urllib.request.urlopen(server + "/api/rows"))
    assert rows["progress"]["total"] == 2

    urllib.request.urlopen(post(server + "/api/rows", {"id": "getonbrd:0", "labels": ACCEPTED}))
    assert read_jsonl(files[0], DatasetRow)[0].reviewed


def test_http_answers_400_with_the_validation_message(server, files):
    with pytest.raises(urllib.error.HTTPError) as error:
        urllib.request.urlopen(
            post(
                server + "/api/rows", {"id": "getonbrd:0", "labels": ACCEPTED | {"relevant": None}}
            )
        )

    assert error.value.code == 400
    assert "relevant" in json.load(error.value)["error"]
