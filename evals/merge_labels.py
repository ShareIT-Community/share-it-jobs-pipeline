"""Merge the reviewers' label files into the dataset: python -m evals.merge_labels [--json].

A row labelled by one reviewer, or by several who agree, becomes reviewed. A row where they
disagree is left as it is and listed so the team can settle it. Rows nobody labelled are
untouched.
"""

import argparse
import json
from itertools import combinations
from pathlib import Path
from typing import Any

from evals.agreement import cohen_kappa, disagreements, field_agreement
from evals.dataset import (
    DATASET,
    LABELS,
    DatasetRow,
    Labels,
    read_jsonl,
    read_labels,
    write_dataset,
)

MIN_SHARED = 5  # kappa on fewer shared rows says nothing


def _kappa(by_row: dict[str, dict[str, Labels]], first: str, second: str) -> dict[str, Any]:
    ids = [r for r, judged in by_row.items() if first in judged and second in judged]
    entry: dict[str, Any] = {"pair": f"{first}/{second}", "shared": len(ids), "kappa": None}
    if len(ids) < MIN_SHARED:
        entry["note"] = f"not enough shared rows (need {MIN_SHARED})"
        return entry
    a = [bool(by_row[r][first].relevant) for r in ids]
    b = [bool(by_row[r][second].relevant) for r in ids]
    entry["kappa"] = cohen_kappa(a, b)
    if entry["kappa"] is None:
        entry["note"] = "undefined: chance agreement is 1"
    return entry


def merge_labels(dataset: Path, labels_dir: Path) -> dict[str, Any]:
    by_row: dict[str, dict[str, Labels]] = {}
    for path in sorted(labels_dir.glob("*.jsonl")):
        for row_id, record in read_labels(path).items():
            if record.labels.relevant is None:
                raise ValueError(f"{path.name}: {row_id}: set relevant to true or false")
            by_row.setdefault(row_id, {})[path.stem] = record.labels

    rows = read_jsonl(dataset, DatasetRow)
    known = {row.id for row in rows}
    by_row = {row_id: judged for row_id, judged in by_row.items() if row_id in known}
    conflicts: list[dict[str, Any]] = []
    for i, row in enumerate(rows):
        judged = by_row.get(row.id)
        if not judged:
            continue
        if fields := disagreements(judged):
            conflicts.append({"id": row.id, "fields": fields})
            rows[i] = row.model_copy(update={"reviewed": False, "reviewed_by": []})
        else:
            first = next(iter(judged.values()))
            rows[i] = row.model_copy(
                update={"labels": first, "reviewed": True, "reviewed_by": list(judged)}
            )
    write_dataset(dataset, rows)

    names = sorted({name for judged in by_row.values() for name in judged})
    return {
        "labelled": len(by_row),
        "agreed": len(by_row) - len(conflicts),
        "disagreements": len(conflicts),
        "reviewers": len(names),
        "agreement": field_agreement(list(by_row.values())),
        "kappa": [_kappa(by_row, a, b) for a, b in combinations(names, 2)],
        "disagreement_rows": conflicts,
    }


def render(report: dict[str, Any]) -> str:
    out = [
        f"Labelled rows: {report['labelled']}  agreed: {report['agreed']}  "
        f"disagreements: {report['disagreements']}  reviewers: {report['reviewers']}",
        "Agreement per field (rows with 2+ reviewers):",
    ]
    for field, pct in report["agreement"].items():
        out.append(f"  {field}: {'n/a' if pct is None else f'{pct:.1f}%'}")
    out.append("Cohen kappa for relevant:")
    for entry in report["kappa"]:
        value = entry["note"] if entry["kappa"] is None else f"{entry['kappa']:.2f}"
        out.append(f"  {entry['pair']} ({entry['shared']} shared rows): {value}")
    if report["disagreement_rows"]:
        out.append("Rows to discuss (dataset values kept until one reviewer re-saves):")
        for row in report["disagreement_rows"]:
            out.append(f"  {row['id']}")
            for field, values in row["fields"].items():
                out.append(f"    {field}: " + "; ".join(f"{n}={v!r}" for n, v in values.items()))
    return "\n".join(out)


def main() -> None:
    parser = argparse.ArgumentParser(description="Merge reviewer label files into the dataset.")
    parser.add_argument("--json", action="store_true", help="print the report as JSON")
    args = parser.parse_args()
    try:
        report = merge_labels(DATASET, LABELS)
    except ValueError as exc:
        parser.exit(1, f"{exc}\n")
    print(json.dumps(report, ensure_ascii=False, indent=2) if args.json else render(report))


if __name__ == "__main__":
    main()
