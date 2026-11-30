"""A local page to review the evaluation labels: python -m evals.review [--port 8765].

It shows each offer with the proposed labels and their evidence; saving validates the labels,
marks the row reviewed and rewrites evals/dataset.jsonl atomically. Standard library only, and
bound to 127.0.0.1 so nothing outside this machine can reach it.
"""

import argparse
import json
import threading
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

from pydantic import ValidationError

from evals.dataset import DATASET, DatasetRow, Labels, read_jsonl, write_dataset

PROPOSALS = Path(__file__).with_name("proposals.jsonl")
PAGE = Path(__file__).with_name("review.html")
_lock = threading.Lock()  # one save at a time: each save rewrites the whole file


def _proposals(path: Path) -> dict[str, dict[str, Any]]:
    if not path.exists():
        return {}
    with path.open(encoding="utf-8") as stream:
        rows = [json.loads(line) for line in stream if line.strip()]
    return {
        row["id"]: {"labels": row["labels"], "evidence": row.get("evidence", {})} for row in rows
    }


def load(dataset: Path, proposals: Path) -> dict[str, Any]:
    rows = read_jsonl(dataset, DatasetRow)
    proposed = _proposals(proposals)
    return {
        "progress": {"reviewed": sum(row.reviewed for row in rows), "total": len(rows)},
        "rows": [row.model_dump(mode="json") | {"proposal": proposed.get(row.id)} for row in rows],
    }


def save(dataset: Path, row_id: str, labels: dict[str, Any]) -> None:
    """Raises KeyError for an unknown id and ValueError (pydantic) for invalid labels."""
    with _lock:
        rows = read_jsonl(dataset, DatasetRow)
        index = next((i for i, row in enumerate(rows) if row.id == row_id), None)
        if index is None:
            raise KeyError(row_id)
        rows[index] = DatasetRow(
            id=row_id, job=rows[index].job, labels=Labels.model_validate(labels), reviewed=True
        )
        write_dataset(dataset, rows)


def _message(exc: ValidationError) -> str:
    return "; ".join(f"{'.'.join(map(str, e['loc'])) or 'row'}: {e['msg']}" for e in exc.errors())


def make_handler(dataset: Path, proposals: Path) -> type[BaseHTTPRequestHandler]:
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
                self._json(200, load(dataset, proposals))
            else:
                self._json(404, {"error": "not found"})

        def do_POST(self) -> None:
            if self.path != "/api/rows":
                self._json(404, {"error": "not found"})
                return
            try:
                body = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))))
                save(dataset, body["id"], body["labels"])
            except KeyError as exc:
                self._json(400, {"error": f"unknown row or missing field: {exc}"})
            except ValidationError as exc:
                self._json(400, {"error": _message(exc)})
            except (ValueError, TypeError) as exc:
                self._json(400, {"error": str(exc)})
            else:
                self._json(200, load(dataset, proposals)["progress"])

        def log_message(self, format: str, *args: Any) -> None:
            pass  # keep the terminal quiet; errors reach the page

    return Handler


def main() -> None:
    parser = argparse.ArgumentParser(description="Review the evaluation labels in a browser.")
    parser.add_argument("--port", type=int, default=8765)
    args = parser.parse_args()
    server = ThreadingHTTPServer(("127.0.0.1", args.port), make_handler(DATASET, PROPOSALS))
    url = f"http://127.0.0.1:{args.port}/"
    print(f"Reviewing {DATASET} at {url} (Ctrl+C to stop)")
    webbrowser.open(url)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
