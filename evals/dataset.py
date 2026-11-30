"""The JSONL formats shared by the evaluation commands."""

from pathlib import Path
from tempfile import NamedTemporaryFile
from typing import Any, Literal, Self

from pydantic import BaseModel, field_serializer, model_validator

from pipeline.models import RawJob

DATASET = Path(__file__).with_name("dataset.jsonl")
RESULTS = Path(__file__).with_name("results")
LABELS = Path(__file__).with_name("labels")


class Labels(BaseModel):
    seniority: Literal["junior", "semi_senior", "senior", "lead", "desconocido"] = "desconocido"
    stack: list[str] = []
    remoto_latam: Literal["si", "no", "desconocido"] = "desconocido"
    salario: str | None = None
    ingles: Literal["basico", "intermedio", "avanzado", "desconocido"] = "desconocido"
    relevant: bool | None = None


class DatasetRow(BaseModel):
    id: str
    job: RawJob
    labels: Labels
    reviewed: bool = False
    reviewed_by: list[str] = []

    @field_serializer("job")
    def dump_job(self, job: RawJob) -> dict[str, Any]:
        return job.model_dump(mode="json") | {"description": job.description}

    @model_validator(mode="after")
    def require_relevance(self) -> Self:
        if self.reviewed and self.labels.relevant is None:
            raise ValueError("Set relevant to true or false before marking a row reviewed")
        return self


class LabelRecord(BaseModel):
    """One saved judgement: a line of evals/labels/<reviewer>.jsonl."""

    id: str
    labels: Labels
    reviewer: str
    saved_at: str


class Prediction(BaseModel):
    id: str
    # Hash of model, prompt and job; a cached prediction is reused only when it matches.
    key: str | None = None
    # Already validated by extraction_of; validating again would need the original description.
    extraction: dict[str, Any]


def job_id(job: RawJob) -> str:
    return f"{job.source}:{job.external_id}"


def read_jsonl[Row: BaseModel](path: Path, row_type: type[Row]) -> list[Row]:
    with path.open(encoding="utf-8") as stream:
        return [row_type.model_validate_json(line) for line in stream if line.strip()]


def read_labels(path: Path) -> dict[str, LabelRecord]:
    """The reviewer file is append-only, so the last line of each id wins."""
    if not path.exists():
        return {}
    return {record.id: record for record in read_jsonl(path, LabelRecord)}


def write_dataset(path: Path, rows: list[DatasetRow]) -> None:
    # Replace only after the whole snapshot is written, so interrupted rebuilds keep labels.
    with NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent, delete=False) as stream:
        temporary = Path(stream.name)
        try:
            for row in rows:
                stream.write(row.model_dump_json() + "\n")
            stream.close()
            temporary.replace(path)
        finally:
            temporary.unlink(missing_ok=True)
