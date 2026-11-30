"""A local page to label the evaluation rows:
python -m evals.review --reviewer <name> [--rows 1-20,41-45] [--port 8765].

It shows each offer with the proposed labels and their evidence. Saving validates the labels and
appends one line to evals/labels/<reviewer>.jsonl, so each person writes only their own file and
pushes never conflict; python -m evals.merge_labels folds the files into the dataset. The page
shows only this reviewer's own judgements. Standard library only, bound to 127.0.0.1.
"""

import argparse
import json
import re
import threading
import webbrowser
from datetime import UTC, datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

from pydantic import ValidationError

from evals.dataset import DATASET, LABELS, DatasetRow, Labels, read_jsonl, read_labels

PROPOSALS = Path(__file__).with_name("proposals.jsonl")
PAGE = Path(__file__).with_name("review.html")
_lock = threading.Lock()  # one save at a time


def reviewer_name(text: str) -> str:
    if not re.fullmatch(r"[a-z0-9][a-z0-9-]*", text):
        raise argparse.ArgumentTypeError(
            f"{text!r} is not valid: use lowercase letters, digits and dashes, e.g. ana-perez"
        )
    return text


def parse_rows(spec: str | None, total: int) -> list[int]:
    """1-based inclusive ranges like '1-20,41-45' to sorted 0-based indexes; None means all."""
    if spec is None:
        return list(range(total))
    picked: set[int] = set()
    for part in spec.split(","):
        low, dash, high = part.strip().partition("-")
        try:
            start, end = int(low), int(high) if dash else int(low)
        except ValueError:
            raise ValueError(f"Malformed rows {part!r}: use ranges like 1-20,41-45") from None
        if not 1 <= start <= end <= total:
            raise ValueError(f"Rows {part!r} are out of range: the dataset has {total} rows")
        picked.update(range(start - 1, end))
    return sorted(picked)


def read_proposals(path: Path) -> dict[str, dict[str, Any]]:
    """Read optional review hints keyed by unique offer IDs."""
    if not path.exists():
        return {}
    proposals: dict[str, dict[str, Any]] = {}
    with path.open(encoding="utf-8") as stream:
        for line in stream:
            if not line.strip():
                continue
            row = json.loads(line)
            row_id = row["id"]
            if row_id in proposals:
                raise ValueError(f"Duplicate proposal in {path.name}: {row_id}")
            Labels.model_validate(row["labels"])
            proposals[row_id] = {"labels": row["labels"], "evidence": row.get("evidence", {})}
    return proposals


def load(
    dataset: Path,
    proposals: Path,
    labels_dir: Path,
    reviewer: str,
    spec: str | None = None,
) -> dict[str, Any]:
    rows = read_jsonl(dataset, DatasetRow)
    proposed = read_proposals(proposals)
    mine = read_labels(labels_dir / f"{reviewer}.jsonl")
    shown = []
    for i in parse_rows(spec, len(rows)):
        row, own = rows[i], mine.get(rows[i].id)
        data = row.model_dump(mode="json", exclude={"reviewed_by"})
        # A row already reviewed in the dataset carries other people's labels: never show them.
        labels = own.labels if own else Labels() if row.reviewed else row.labels
        shown.append(
            data
            | {
                "number": i + 1,
                "labels": labels.model_dump(),
                "reviewed": own is not None,
                "draft": not row.reviewed,
                "proposal": proposed.get(row.id),
            }
        )
    return {
        "reviewer": reviewer,
        "range": spec or "all",
        "progress": {"reviewed": sum(r["reviewed"] for r in shown), "total": len(shown)},
        "rows": shown,
    }


def save(
    dataset: Path,
    labels_dir: Path,
    reviewer: str,
    row_id: str,
    labels: dict[str, Any],
    spec: str | None = None,
) -> None:
    """Raises KeyError for an id outside the range and ValueError (pydantic) for invalid labels."""
    with _lock:
        rows = read_jsonl(dataset, DatasetRow)
        row = next((rows[i] for i in parse_rows(spec, len(rows)) if rows[i].id == row_id), None)
        if row is None:
            raise KeyError(row_id)
        valid = DatasetRow(
            id=row_id, job=row.job, labels=Labels.model_validate(labels), reviewed=True
        )
        line = {
            "id": row_id,
            "labels": valid.labels.model_dump(),
            "reviewer": reviewer,
            "saved_at": datetime.now(UTC).isoformat(),
        }
        labels_dir.mkdir(parents=True, exist_ok=True)
        with (labels_dir / f"{reviewer}.jsonl").open("a", encoding="utf-8", newline="\n") as out:
            out.write(json.dumps(line, ensure_ascii=False) + "\n")
            out.flush()


def _message(exc: ValidationError) -> str:
    return "; ".join(f"{'.'.join(map(str, e['loc'])) or 'row'}: {e['msg']}" for e in exc.errors())


def make_handler(
    dataset: Path,
    proposals: Path,
    labels_dir: Path,
    reviewer: str,
    spec: str | None = None,
) -> type[BaseHTTPRequestHandler]:
    class Handler(BaseHTTPRequestHandler):
        def _send(self, status: int, body: bytes, content_type: str) -> None:
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def _json(self, status: int, data: Any) -> None:
            self._send(status, json.dumps(data, ensure_ascii=False).encode(), "application/json")

        def do_GET(self) -> None:
            if self.path == "/":
                self._send(200, PAGE.read_bytes(), "text/html; charset=utf-8")
            elif self.path == "/api/rows":
                self._json(200, load(dataset, proposals, labels_dir, reviewer, spec))
            else:
                self._json(404, {"error": "not found"})

        def do_POST(self) -> None:
            if self.path != "/api/rows":
                self._json(404, {"error": "not found"})
                return
            try:
                body = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))))
                save(dataset, labels_dir, reviewer, body["id"], body["labels"], spec)
            except KeyError as exc:
                self._json(400, {"error": f"unknown row or missing field: {exc}"})
            except ValidationError as exc:
                self._json(400, {"error": _message(exc)})
            except (ValueError, TypeError) as exc:
                self._json(400, {"error": str(exc)})
            else:
                self._json(200, load(dataset, proposals, labels_dir, reviewer, spec)["progress"])

        def log_message(self, format: str, *args: Any) -> None:
            pass  # keep the terminal quiet; errors reach the page

    return Handler


def main() -> None:
    parser = argparse.ArgumentParser(description="Label the evaluation rows in a browser.")
    parser.add_argument("--reviewer", required=True, type=reviewer_name, help="your name, e.g. ana")
    parser.add_argument("--rows", help="1-based ranges of dataset rows, e.g. 1-20,41-45")
    parser.add_argument("--port", type=int, default=8765)
    args = parser.parse_args()
    try:
        parse_rows(args.rows, len(read_jsonl(DATASET, DatasetRow)))
    except ValueError as exc:
        parser.error(str(exc))
    handler = make_handler(DATASET, PROPOSALS, LABELS, args.reviewer, args.rows)
    server = ThreadingHTTPServer(("127.0.0.1", args.port), handler)
    url = f"http://127.0.0.1:{args.port}/"
    print(f"{args.reviewer} labelling rows {args.rows or 'all'} at {url} (Ctrl+C to stop)")
    webbrowser.open(url)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
