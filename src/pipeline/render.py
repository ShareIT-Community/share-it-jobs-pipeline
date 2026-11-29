import json

from pipeline.models import RawJob


def markdown(jobs: list[RawJob]) -> str:
    lines = [f"# Top {len(jobs)} job offers", ""]
    for i, j in enumerate(jobs, 1):
        salary = f" · {j.salary}" if j.salary else ""
        lines.append(
            f"{i}. **{j.title}** · {j.company} · {j.location} · {j.modality} · {j.language}{salary}"
        )
        lines.append(f"   {j.published_at:%Y-%m-%d} · {j.summary} · {j.url}")
        if extraction := j.extraction:
            stack = ", ".join(extraction.stack) or "none"
            details = (
                f"LLM score: {extraction.score}/10 · motivo_score: {extraction.motivo_score} · "
                f"ingles: {extraction.ingles} · remoto_latam: {extraction.remoto_latam} · "
                f"salario: {extraction.salario or 'null'} · seniority: {extraction.seniority} · "
                f"stack: {stack}"
            )
            lines.append(f"   {' '.join(details.split())}")
    return "\n".join(lines)


def as_json(jobs: list[RawJob]) -> str:
    return json.dumps([j.model_dump(mode="json") for j in jobs], ensure_ascii=False, indent=2)
