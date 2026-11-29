"""Best-effort Langfuse observations for the pipeline's non-streaming LLM calls."""

from __future__ import annotations

import logging
from contextlib import ExitStack, contextmanager
from typing import TYPE_CHECKING, Any

from pipeline.settings import DEFAULT_LANGFUSE_HOST

if TYPE_CHECKING:
    from collections.abc import Callable, Iterator
    from contextlib import AbstractContextManager

    from langfuse import Langfuse, LangfuseGeneration, LangfuseSpan
    from openai import AsyncOpenAI
    from openai.types.chat import ChatCompletion

    from pipeline.settings import Settings

log = logging.getLogger(__name__)


@contextmanager
def best_effort(operation: str) -> Iterator[None]:
    try:
        yield
    except Exception as exc:
        log.warning("Langfuse could not %s (%s)", operation, type(exc).__name__)


def make_tracer(settings: Settings) -> Langfuse | None:
    if not (settings.LANGFUSE_PUBLIC_KEY and settings.LANGFUSE_SECRET_KEY):
        return None
    with best_effort("initialize tracing"):
        from langfuse import Langfuse

        return Langfuse(
            public_key=settings.LANGFUSE_PUBLIC_KEY,
            secret_key=settings.LANGFUSE_SECRET_KEY,
            base_url=settings.LANGFUSE_HOST or DEFAULT_LANGFUSE_HOST,
        )
    return None


@contextmanager
def observation[T: (LangfuseSpan, LangfuseGeneration)](
    start: Callable[[], AbstractContextManager[T]] | None,
) -> Iterator[T | None]:
    stack = ExitStack()
    span = None
    if start is not None:
        with best_effort("start an observation"):
            span = stack.enter_context(start())
    try:
        yield span
    except Exception as exc:
        if span is not None:
            with best_effort("record an observation error"):
                span.update(level="ERROR", status_message=type(exc).__name__)
        raise
    finally:
        with best_effort("end an observation"):
            stack.close()


def trace_completions(llm: AsyncOpenAI, tracer: Langfuse) -> None:
    # The SDK's OpenAI drop-in patches the entire process. Wrap only this client's
    # non-streaming completion method so untraced runs and provider errors stay unchanged.
    completions = llm.chat.completions
    create = completions.create

    async def traced(**kwargs: Any) -> ChatCompletion:
        with observation(
            lambda: tracer.start_as_current_observation(
                as_type="generation",
                name="openrouter-completion",
                model=kwargs.get("model"),
                input=kwargs.get("messages"),
            )
        ) as generation:
            response = await create(**kwargs)
            if generation is not None:
                with best_effort("record a completion"):
                    usage = response.usage
                    generation.update(
                        model=response.model,
                        output=[
                            choice.message.model_dump(mode="json") for choice in response.choices
                        ],
                        usage_details={
                            "input": usage.prompt_tokens,
                            "output": usage.completion_tokens,
                            "total": usage.total_tokens,
                        }
                        if usage is not None
                        else None,
                    )
            return response

    completions.create = traced  # pyright: ignore[reportAttributeAccessIssue]
