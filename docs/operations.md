# Operations

## Running locally

Requirements: Python 3.12 or newer and [uv](https://docs.astral.sh/uv/) (a Python package and project manager).

```bash
uv sync                                       # create .venv and install locked dependencies
uv run python -m pipeline --dry-run           # print the top 10, publish nothing
uv run python -m pipeline --dry-run --limit 5
```

Logs go to stderr and the offers to stdout. Without `OPENROUTER_API_KEY` no AI is used and no external service other than the sources is called.

### Dry run versus publish

| | Dry run (default) | Publish |
| --- | --- | --- |
| How | default, or `--dry-run`, or `DRY_RUN=true` | `DRY_RUN=false` and no `--dry-run` |
| Sources | read | read |
| LLM and Langfuse | used if their keys are set | used if their keys are set |
| Backend | **never contacted** (no POST, no listing, no DELETE) | POST each offer, list all, DELETE closed |
| Output | Markdown and JSON on stdout | counts in logs |
| Needs | nothing | `BACKEND_BASE_URL`, `BACKEND_API_KEY` |

A dry run still spends OpenRouter quota and sends data to Langfuse if those keys are set. The flag `--dry-run` always wins over `DRY_RUN=false`.

To publish to a local backend (`share-it-web-backend` with `JOBS_API_KEY` set, see its `docker compose`):

```bash
DRY_RUN=false BACKEND_BASE_URL=http://localhost:8000 BACKEND_API_KEY=<same as JOBS_API_KEY> \
  uv run python -m pipeline
```

This is idempotent: running again answers `409` for offers already stored and counts them as `duplicate`.

## Docker

```bash
docker build -t shareit-jobs-pipeline .
docker run --rm -e DRY_RUN=true shareit-jobs-pipeline
```

The image (`Dockerfile`) has two stages. The *build* stage (`python:3.12-slim` plus uv 0.11.1) installs the locked runtime dependencies without dev tools (`uv sync --locked --no-dev`), first without the project so that layer is cached while only code changes. The *runtime* stage starts again from a clean `python:3.12-slim`, copies only `/app` and `config/`, runs as a **non-root user** (`app`, uid 1000), and executes `python -m pipeline`. `PYTHONUNBUFFERED=1` makes logs appear immediately. Environment variables are provided at `docker run` or by the platform; the `.env` file is never copied in.

## CI

`.github/workflows/ci.yml` runs on pushes to `main` and on every pull request, with read-only permissions:

- **checks**: `uv sync --locked`, `ruff check`, `ruff format --check`, `pyright` (static type checking over `src`, `tests` and `evals`), `pytest`.
- **docker**: builds the image, then runs it with `--network none` and `DRY_RUN=true`. With no network every source fails, so the program must exit cleanly with the log line `every source failed`; the step greps for it. A crash would also exit 1, so the log text distinguishes a clean failure from a crash. This also proves the image can load `config/profile.yaml`.

Run the same locally:

```bash
uv run pytest
uv run ruff check . && uv run ruff format --check .
uv run pyright
```

Tests need no network and no keys (see [modules.md](modules.md#tests)). CI never publishes and has no deployment secrets; GitHub secrets are for CI only (README).

## Railway cron job

Railway is the hosting platform. The pipeline runs as a **cron service** (README "Deploy on Railway"):

1. In the Share IT Railway project, add a service from this repository; Railway builds the `Dockerfile`.
2. Set the cron schedule in UTC: `0 12 * * *` is 09:00 in Argentina (UTC-3, no daylight saving), every day. Each run publishes the new offers of the last 7 days (previous ones answer 409) and deletes the closed ones.
3. Set variables on the Railway service: `DRY_RUN=false`; `BACKEND_BASE_URL=http://<backend-service>.railway.internal:<port>` (the private network); `BACKEND_API_KEY` equal to the backend's `JOBS_API_KEY` (keep the key even on the private network, because the backend also has a public domain); optionally `OPENROUTER_API_KEY`, `HIMALAYAS_API_KEY`, `LANGFUSE_*`, `RANK_BY`.

The container starts, runs once and exits; the next start is the platform's job. The backend must have `JOBS_API_KEY` set and its migration applied (it runs on backend start).

Per the ROADMAP, the Railway services are still on the to-do list ("Phase 4"); whether they exist now is **Unverified**.

Checking a run: read the service logs for the `fetched ... top ...`, `published: ...` and `closed offers: ...` lines; with Langfuse on, look at the `pipeline-run` trace ([observability.md](observability.md)).

## What happens on failures

| Situation | Behaviour | Exit |
| --- | --- | --- |
| A Get on Board category fails (HTTP error, timeout) | Logged; that category yields nothing; the rest continue. Get on Board is then considered incomplete, so **no Get on Board offer is pruned this run**. | 0 |
| An ATS board fails | Logged; the rest continue. No ATS offers are pruned this run. | 0 |
| Himalayas search fails | Logged as one failed unit; no Himalayas offers this run. Published Himalayas offers are still checked one by one in prune and kept on error. | 0 |
| Every source fails | `every source failed`, nothing else happens. | 1 |
| A source answers 429 or 5xx | Retried up to 3 times with growing waits; if still failing, treated as a failure above. | |
| A single malformed offer | Logged and skipped. | |
| OpenRouter 429 | Extraction stops for the rest of the run; remaining offers keep their structured summaries; the run continues and publishes. | 0 |
| Model answer invalid 3 times, or a model/server error | That offer keeps its structured summary. | 0 |
| Langfuse unavailable | A warning; nothing else changes. | 0 |
| Publishing without `BACKEND_API_KEY` | `BACKEND_API_KEY is required to publish`. | 1 |
| Backend down for POST | Each offer is logged as failed (no retry). If **every** POST failed the run exits 1; otherwise 0. Prune then also fails (it needs the backend), is logged and does not change the code. | 1 or 0 |
| Backend returns 4xx/5xx for one POST (for example 422 validation) | That offer is counted `failed` with the first 200 characters of the response in the log. | 0 unless all fail |
| Prune fails midway | Logged as `pruning closed offers failed`; never fails the run. | unchanged |
| Himalayas per-offer check fails | The offer is kept (`unchecked`) until the next run. | |

Because the job runs daily and publishing is idempotent, a failed run is usually repaired by the next one. There is no retry of the whole run and no alert; failures are visible in logs and Langfuse.

## Safety rules

These are properties of the code, backed by tests, that make the job safe to run unattended:

- **Dry run never touches the backend**: tests assert no POST, no listing and no DELETE (`tests/test_run.py`, `tests/test_prune.py`).
- **Default is dry run**: `DRY_RUN` defaults to `true`; an unset variable cannot publish.
- **Manual offers are never deleted**: prune only deletes offers whose source it fetched completely this run, and `manual` is never such a source. The backend adds a second guard: the pipeline's API key gets `403` when deleting a manual offer.
- **An outage never deletes offers**: failed, partial (over 5 pages) or empty listings exclude their source from prune; errors on Himalayas checks keep the offer.
- **Descriptions and LLM metadata are never published**: `RawJob.description` and `.extraction` are excluded from serialization; only the summary changes.
- **Idempotent publishing**: the backend's `UNIQUE (source, external_id)` turns reruns into 409.
- **Secrets**: keys come from the environment only; `.env` is git-ignored and `.dockerignore`d; the container runs as non-root.
- **Tracing cannot break a run**: every Langfuse call is wrapped.
- **Source terms**: attribution, unchanged Apply links, no passing Himalayas offers to other boards, and removal on close are implemented as described in [sources.md](sources.md).

## Routine tasks

| Task | How |
| --- | --- |
| Add a company | Add `{ats, slug, company}` to `ats_boards`; dry-run; deploy. |
| Change the language mix | Edit `language_quota` (and `TOP_N`). |
| Turn off Himalayas | `himalayas_seniority: []`. |
| Try AI ranking | `RANK_BY=score` with an OpenRouter key, in a dry run, after reading [evaluation.md](evaluation.md). |
| Remove a wrong offer | Delete it in the admin dashboard. It may be republished if its source still lists it and it is in the top N; there is no blocklist (**not implemented**). |
