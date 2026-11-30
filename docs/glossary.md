# Glossary

Plain-language definitions of the terms used in these docs, in alphabetical order.

**Accuracy.** Share of cases where a prediction exactly equals the correct label. See [evaluation.md](evaluation.md#accuracy-seniority-remoto_latam-ingles-salario).

**API (Application Programming Interface).** An address and a set of rules that let one program ask another for data or actions. Here, the job sources and the Share IT backend are called through their APIs.

**ATS (Applicant Tracking System).** Software companies use to publish job openings and manage applicants. Greenhouse, Lever and Ashby are ATSs; their public job boards are readable as JSON.

**async / await.** Python syntax for waiting on slow operations (such as network calls) without blocking everything else. `async def` declares a function that can pause; `await` marks where it pauses. `asyncio` runs them. The pipeline fetches sources concurrently this way.

**Backend.** The Share IT server (FastAPI and Postgres) that stores offers and serves them to the website. The pipeline is a client of it.

**Cron.** A scheduler that starts a program at set times. `0 12 * * *` means every day at 12:00 UTC. Railway runs this pipeline as a cron service.

**CI (continuous integration).** Automatic checks (lint, type check, tests, Docker build) that run on every pull request. Here: GitHub Actions.

**Concurrency.** Having several tasks in progress at once. A `Semaphore` limits how many run together, to be polite to servers.

**Dedupe (deduplicate).** Remove repeated items. Here by `(source, external_id)` and by normalized `(company, title)`.

**Docker.** A tool that packages a program and its dependencies into an *image* that runs the same everywhere. A running image is a *container*.

**Dry run.** A run that does everything except the final side effects: it prints what it would publish and never contacts the backend.

**Early career.** Trainee, junior and semi-senior roles. The profile reserves slots for them.

**Eval (evaluation).** A repeatable measurement of a model against human-checked answers. See [evaluation.md](evaluation.md).

**Exponential backoff.** Retrying after waits that grow (1 s, 2 s, 4 s...), so a struggling server is not overloaded.

**External ID.** The identifier a source gives to an offer. With `source` it uniquely identifies an offer in the backend.

**F1 score.** A single number combining precision and recall (their harmonic mean).

**Fallback model.** Another model OpenRouter tries if the first fails. Set by `LLM_FALLBACK_MODELS`.

**Flush.** Send buffered data now. Needed before a short program exits so tracing events are not lost.

**Generation (Langfuse).** A trace entry for one LLM call, with prompt, output, model and tokens.

**HTTP status codes.** `200` OK; `201` created; `204` no content (a successful delete); `403` forbidden; `404` not found; `409` conflict (already exists); `410` gone (permanently removed); `422` invalid data; `429` too many requests (rate limit); `5xx` server errors.

**Idempotency.** An operation that has the same effect whether done once or many times. Publishing the same offer twice leaves one copy because the second POST gets 409.

**instructor.** A Python library that makes an LLM return a validated instance of a Pydantic class, asking again with the error message when validation fails.

**JSON (JavaScript Object Notation).** A text format for structured data: objects (`{"key": value}`), lists (`[1, 2]`), strings, numbers, `true`, `false` and `null`. **JSONL** (JSON Lines) is one JSON object per line.

**JWT (JSON Web Token).** A signed token the backend gives a logged-in admin. The pipeline uses an API key instead.

**Langfuse.** An observability service for LLM applications: stores traces, prompts, token usage and scores.

**LLM (large language model).** A model trained on text that generates text from a prompt. It can be wrong while sounding confident.

**Manual offer.** An offer an admin created in the dashboard (`source=manual`). The pipeline never deletes these.

**Modality.** Where the work happens: `remote`, `hybrid` or `onsite`.

**Observability.** Understanding what a running system did from its logs, traces and metrics.

**OpenRouter.** A service with one OpenAI-compatible API in front of many models, including free ones.

**Pagination.** Splitting a long list into pages (`page=1`, `page=2`...). Each request returns one page.

**Precision.** Of the things you returned, the fraction that were correct. **Recall**: of the things that were correct, the fraction you returned. **Precision@k**: precision among the top k results (here k = 10).

**Profile.** `config/profile.yaml`: the community's preferences (country, categories, quotas, boards).

**Prompt.** The text sent to an LLM. A *system prompt* is the standing instructions; the *user message* is the specific input.

**Prompt injection.** Text inside the input (for example inside a job posting) that tries to instruct the model. The prompt tells the model to treat posting text as data; this reduces but does not remove the risk.

**Prune.** Delete published offers that their source no longer lists (closed offers).

**Prune guard.** The `PRUNE_MAX_SHARE` safety cap: if a run would delete more than that share of one source's published offers (and the source has 4 or more), it deletes none of that source and logs an error.

**Pydantic model.** A Python class with typed fields that validates and converts data. `RawJob`, `Extraction`, `Profile` and `Settings` are Pydantic models. A *validator* is an extra check on a field.

**Rank.** Order and select offers to build the top N, applying slots, quotas and caps.

**Rate limit.** A server's cap on requests per period; exceeding it returns 429. On OpenRouter's free models it is typically a daily quota.

**Railway.** The hosting platform where the backend and the cron job run.

**respx.** A test library that intercepts `httpx` requests and returns canned answers, so tests need no network.

**REST API.** An API used with plain HTTP requests (`GET`, `POST`, `DELETE`) on URLs that name resources, usually answering JSON. The backend's `/api/v1/jobs` is one.

**Retry (HTTP).** Repeating a failed request. Done for 429, 5xx and network errors, up to 3 attempts, with exponential backoff, for source requests and for every backend POST, GET and DELETE.

**Seniority.** Level of the role: `trainee`, `junior`, `semi_senior`, `senior` (and `lead` in LLM output). The same spelling is used in the rules, the LLM schema, the eval labels and the backend.

**Slug.** The short URL-friendly identifier of a company or category, such as `despegar` in `jobs.lever.co/despegar`.

**Source.** Where an offer comes from: `getonbrd`, `greenhouse`, `lever`, `ashby`, `himalayas`, or `manual` in the backend.

**Span (tracing).** A timed step inside a trace, with input, output and metadata.

**Stack.** The technologies an offer asks for (Python, Docker...).

**Structured output.** Making a model answer in a fixed schema instead of free prose, so a program can use it directly.

**Tenacity.** The Python library that implements the HTTP retry policy.

**Tool calling (function calling).** An API feature where the model "calls" a described function with JSON arguments matching a schema. It is how structured output is requested here; it also steers `openrouter/free` toward models that support it.

**Trace.** The record of one run in Langfuse, made of nested spans and generations.

**uv.** A fast Python package and project manager used to install dependencies (`uv sync`) and run commands (`uv run`). `uv.lock` pins exact versions.

**Validation retry.** When an LLM answer fails validation, send it back with the error message and ask again, up to 3 attempts in total.

**Web scraping.** Extracting data from the HTML of web pages. Not what this project does: it reads public JSON APIs.

**Reviewed (dataset flag).** In the eval dataset, `reviewed: true` means a person verified all labels; only reviewed rows count in metrics.
