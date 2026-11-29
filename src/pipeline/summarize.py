"""Spanish summaries for the top offers, written by a free model on OpenRouter.

`openrouter/free` picks a random free model per request, and some only classify (Llama Guard
answers "safe"). Every answer is checked; a bad one is retried (likely on another model), and
an offer that never gets a good one keeps its summary built from structured fields.
"""

import logging
import re

import httpx

from pipeline.language import detect_language
from pipeline.models import RawJob

log = logging.getLogger(__name__)

URL = "https://openrouter.ai/api/v1/chat/completions"
MAX_ATTEMPTS = 3
MIN_CHARS, MAX_CHARS = 80, 600
MAX_INPUT_CHARS = 6000  # the description's start holds the role and requirements
TIMEOUT = httpx.Timeout(60.0, connect=5.0)  # free models can be slow
ENGLISH_NOTE = "La postulación es en inglés."
PROMPT = (
    "Resumí ofertas de empleo para una comunidad tech de Argentina. Escribí en español neutro "
    "dos o tres oraciones, de 200 a 400 caracteres en total: qué hace el rol, los requisitos "
    "clave y un dato que se destaque (salario, modalidad o beneficio). No copies frases "
    "textuales de la oferta y no inventes datos que la oferta no diga. Respondé solo con el "
    "resumen, sin título, viñetas ni comillas."
)
_THINK = re.compile(r"<think>.*?</think>", re.S | re.I)
_SAFETY = re.compile(r"^\W*(is_?safe|safe|unsafe)\b", re.I)


def usable(text: str, title: str) -> bool:
    """A summary in Spanish of sensible length; not a safety verdict or the bare title."""
    return (
        MIN_CHARS <= len(text) <= MAX_CHARS
        and not _SAFETY.match(text)
        and text.casefold() != title.casefold()
        and detect_language(text) == "es"
    )


def _clean(content: str | None) -> str:
    return " ".join(_THINK.sub(" ", content or "").split()).strip("\"' ")


class RateLimited(Exception):
    """429: the free daily quota is used up, so asking again only wastes requests."""


async def _ask(client: httpx.AsyncClient, job: RawJob, api_key: str, model: str) -> str | None:
    res = await client.post(
        URL,
        headers={"Authorization": f"Bearer {api_key}"},
        json={
            "model": model,
            "messages": [
                {"role": "system", "content": PROMPT},
                {
                    "role": "user",
                    "content": f"Puesto: {job.title}\nEmpresa: {job.company}\n\n"
                    f"{job.description[:MAX_INPUT_CHARS]}",
                },
            ],
        },
        timeout=TIMEOUT,
    )
    if res.status_code == 429:
        raise RateLimited
    res.raise_for_status()
    data = res.json()
    text = _clean(data["choices"][0]["message"].get("content"))
    if usable(text, job.title):
        return text
    log.warning(
        "summary for %s rejected (model %s): %r", job.external_id, data.get("model"), text[:80]
    )
    return None


async def summary_of(
    client: httpx.AsyncClient, job: RawJob, api_key: str, model: str
) -> str | None:
    """A checked Spanish summary, or None after MAX_ATTEMPTS bad or failed answers."""
    for _ in range(MAX_ATTEMPTS):
        try:
            text = await _ask(client, job, api_key, model)
        except (
            httpx.HTTPError,
            KeyError,
            IndexError,
            TypeError,
            ValueError,
            AttributeError,
        ) as exc:
            log.warning("summary for %s failed: %s", job.external_id, exc)
            continue
        if text:
            return f"{text} {ENGLISH_NOTE}" if job.language == "en" else text
    return None


async def summarize(
    client: httpx.AsyncClient, jobs: list[RawJob], api_key: str, model: str
) -> list[RawJob]:
    """The jobs with a model-written summary where one was obtained; never raises."""
    out: list[RawJob] = []
    limited = False
    for job in jobs:
        text = None
        if not limited and job.description.strip():
            try:
                text = await summary_of(client, job, api_key, model)
            except RateLimited:
                log.warning("OpenRouter rate limit reached: the rest keep their summaries")
                limited = True
        out.append(job.model_copy(update={"summary": text}) if text else job)
    return out
