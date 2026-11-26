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
    return "\n".join(lines)


def as_json(jobs: list[RawJob]) -> str:
    return json.dumps([j.model_dump(mode="json") for j in jobs], ensure_ascii=False, indent=2)
