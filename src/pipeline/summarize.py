"""Spanish summaries for the top offers, written by a free model on OpenRouter.

The openai SDK talks to OpenRouter (`base_url`) and instructor asks for a validated `Summary`:
the request carries a tool schema, so `openrouter/free` only picks free models that support
tool calls (classifiers such as Llama Guard, which answer "safe", are left out). An answer that
fails validation is asked again with the error; an offer that never gets a good one keeps its
summary built from structured fields.
"""

import logging
import re

import instructor
import openai
from instructor.core.exceptions import InstructorRetryException
from pydantic import BaseModel, Field, ValidationInfo, field_validator

from pipeline.language import detect_language
from pipeline.models import RawJob

log = logging.getLogger(__name__)

BASE_URL = "https://openrouter.ai/api/v1"
VALIDATION_RETRIES = 2  # 3 attempts; on the free plan failed attempts count for the daily limit
MIN_CHARS, MAX_CHARS = 80, 600
MAX_INPUT_CHARS = 6000  # the description's start holds the role and requirements
TIMEOUT = 60.0  # free models can be slow
ENGLISH_NOTE = "La postulación es en inglés."
PROMPT = (
    "Resumí ofertas de empleo para una comunidad tech de Argentina. Escribí en español neutro "
    "dos o tres oraciones, de 200 a 400 caracteres en total: qué hace el rol, los requisitos "
    "clave y un dato que se destaque (salario, modalidad o beneficio). No copies frases "
    "textuales de la oferta y no inventes datos que la oferta no diga. Sin título, viñetas "
    "ni comillas."
)
_THINK = re.compile(r"<think>.*?</think>", re.S | re.I)
_SAFETY = re.compile(r"^\W*(is_?safe|safe|unsafe)\b", re.I)


class Summary(BaseModel):
    resumen_es: str = Field(
        description="Two or three sentences in Spanish, 200-400 characters, written from scratch."
    )

    @field_validator("resumen_es")
    @classmethod
    def usable(cls, value: str, info: ValidationInfo) -> str:
        """A summary in Spanish of sensible length; not a safety verdict or the bare title."""
        text = " ".join(_THINK.sub(" ", value).split()).strip("\"' ")
        title = (info.context or {}).get("title", "")
        if not MIN_CHARS <= len(text) <= MAX_CHARS:
            raise ValueError(f"must be {MIN_CHARS}-{MAX_CHARS} characters, got {len(text)}")
        if _SAFETY.match(text) or text.casefold() == title.casefold():
            raise ValueError("must summarize the offer, not classify it or repeat its title")
        if detect_language(text) != "es":
            raise ValueError("must be written in Spanish")
        return text


def make_client(
    api_key: str, http_client: openai.DefaultAsyncHttpxClient | None = None
) -> instructor.AsyncInstructor:
    """`http_client` lets tests mock the transport: the openai SDK runs on httpx2, which respx
    does not patch."""
    # max_retries=0: a 429 means the free daily quota is used up, so retrying only wastes it.
    llm = openai.AsyncOpenAI(
        base_url=BASE_URL, api_key=api_key, timeout=TIMEOUT, max_retries=0, http_client=http_client
    )
    return instructor.from_openai(llm, mode=instructor.Mode.TOOLS)


class RateLimited(Exception):
    """429: the free daily quota is used up."""


async def summary_of(
    client: instructor.AsyncInstructor, job: RawJob, model: str, fallbacks: list[str]
) -> str | None:
    """A validated Spanish summary, or None when every attempt failed."""
    try:
        summary = await client.create(
            model=model,
            response_model=Summary,
            max_retries=VALIDATION_RETRIES,
            context={"title": job.title},
            messages=[
                {"role": "system", "content": PROMPT},
                {
                    "role": "user",
                    "content": f"Puesto: {job.title}\nEmpresa: {job.company}\n\n"
                    f"{job.description[:MAX_INPUT_CHARS]}",
                },
            ],
            # OpenRouter tries these in order when `model` fails or is unavailable.
            extra_body={"models": fallbacks} if fallbacks else None,
        )
    except InstructorRetryException as exc:
        if isinstance(exc.__cause__, openai.RateLimitError):
            raise RateLimited from exc
        log.warning(
            "summary for %s failed after %s attempts: %s", job.external_id, exc.n_attempts, exc
        )
        return None
    except openai.RateLimitError as exc:
        raise RateLimited from exc
    except openai.OpenAIError as exc:
        log.warning("summary for %s failed: %s", job.external_id, exc)
        return None
    text = summary.resumen_es
    return f"{text} {ENGLISH_NOTE}" if job.language == "en" else text


async def summarize(
    jobs: list[RawJob], api_key: str, model: str, fallbacks: list[str]
) -> list[RawJob]:
    """The jobs with a model-written summary where one was obtained; never raises."""
    client = make_client(api_key)
    out: list[RawJob] = []
    limited = False
    for job in jobs:
        text = None
        if not limited and job.description.strip():
            try:
                text = await summary_of(client, job, model, fallbacks)
            except RateLimited:
                log.warning("OpenRouter rate limit reached: the rest keep their summaries")
                limited = True
        out.append(job.model_copy(update={"summary": text}) if text else job)
    return out
