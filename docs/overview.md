# Overview

## What it is

`shareit-jobs-pipeline` is a small Python program. Each time it runs it:

1. downloads current tech job offers from several public job sources;
2. keeps the ones relevant to the Share IT community (open to Argentina, recent, technology roles);
3. picks the best 10 with a few fairness rules (language mix, room for juniors, no company flooding the list);
4. optionally asks an AI model to write a Spanish summary and score each offer;
5. sends the result to the Share IT backend, which stores it so the website can show it;
6. deletes from the backend the offers that their source has since closed.

Then it exits. It is a *batch job*: it runs once, finishes, and is started again later by a scheduler. It never stays running.

## The problem it solves

Share IT is a non-profit tech community, mostly from Argentina. Members asked for job offers. Finding them by hand is slow, most boards are in English, and not everyone is comfortable reading English postings. The pipeline automates the search and keeps the board:

- **Relevant**: only offers open to Argentina (or Latin America / worldwide remote) with a technology title.
- **Fresh**: only offers published in the last 7 days (`MAX_AGE_DAYS`), and offers that closed are removed.
- **Bilingual and balanced**: by default up to 6 Spanish and 4 English offers out of 10, plus up to 3 slots reserved for trainee, junior and semi-senior roles, because about half of the community is early in their career (the 2026 community survey, per `config/profile.yaml` and `src/pipeline/rank.py:8`).
- **Safe to republish**: running it twice does not create duplicates.

## It does not scrape web pages

The owner may think of this project as "web scraping". It is not, and the difference matters.

- **Web scraping** means downloading the HTML of a web page (the thing a browser shows) and extracting data from its layout. It is fragile, because a site redesign breaks it, and it often violates a site's terms of use.
- This pipeline reads **public JSON APIs**. An *API* (Application Programming Interface) is an address a program can call to get data in a structured, documented form. *JSON* (JavaScript Object Notation) is the text format those APIs answer with: nested lists and key/value pairs, for example `{"title": "Backend Developer", "company": "Acme"}`. An API that follows the *REST* style is called with plain HTTP requests (`GET https://.../jobs`) and returns JSON.

So the code uses an HTTP client (`httpx`) to call documented endpoints and parses JSON. There is no HTML parsing, no browser, and no attempt to bypass anything. Sources whose terms forbid reuse, or that only offer HTML, are deliberately left out (see [sources.md](sources.md#parked-sources)).

Several of the sources are *ATS* APIs. An ATS (Applicant Tracking System) is the software a company uses to publish openings and receive applications; Greenhouse, Lever and Ashby are three popular ones. Each exposes the company's public job board as JSON.

## Where it runs

| Where | How | Purpose |
| --- | --- | --- |
| Your machine | `uv run python -m pipeline --dry-run` | Development and checks. A *dry run* prints the result and publishes nothing. |
| Docker | `docker build` then `docker run` (see `Dockerfile`) | The same image that runs in production. |
| Railway | A *cron job* service built from the `Dockerfile`, scheduled `0 12 * * *` (09:00 in Argentina, UTC-3) | Production: runs daily, publishes with `DRY_RUN=false`. |
| GitHub Actions | `.github/workflows/ci.yml` | Checks only (lint, types, tests, Docker build). It never publishes. |

*Cron* is a Unix scheduling facility: a line like `0 12 * * *` means "at minute 0 of hour 12, every day". Railway offers it as a service type that starts your container on that schedule.

**Status caveat.** The [ROADMAP](../ROADMAP.md) lists the production deployment (Phase 4: Railway service, pull requests, backend variables) as not done yet. These docs describe how it is designed to run; whether a given Railway service exists today is **Unverified**.

## How it connects to the rest of Share IT

```mermaid
flowchart LR
    subgraph Sources["Public job sources (JSON APIs)"]
        GOB[Get on Board]
        GH[Greenhouse boards]
        LV[Lever boards]
        AS[Ashby boards]
        HM[Himalayas]
    end

    CFG[/"config/profile.yaml<br/>(community profile)"/]

    subgraph PIPE["shareit-jobs-pipeline (this repo)"]
        RUN["python -m pipeline<br/>fetch, filter, dedupe, rank,<br/>extract, publish, prune"]
    end

    OR["OpenRouter<br/>free LLM models"]
    LF["Langfuse<br/>traces (optional)"]
    BE["Share IT backend<br/>FastAPI + Postgres<br/>/api/v1/jobs"]
    WEB["Share IT website<br/>Astro + React"]
    ADM(["Admins<br/>dashboard"])

    GOB --> RUN
    GH --> RUN
    LV --> RUN
    AS --> RUN
    HM --> RUN
    CFG --> RUN
    RUN <-->|"structured extraction<br/>(only if OPENROUTER_API_KEY)"| OR
    RUN -->|"traces<br/>(only if both Langfuse keys)"| LF
    RUN -->|"POST, GET, DELETE<br/>X-API-Key"| BE
    BE -->|"GET /api/v1/jobs"| WEB
    ADM -->|"manual offers, edits<br/>(JWT)"| BE
```

The pipeline does not have its own database and does not talk to the website. Its only output is HTTP calls to the backend (`src/pipeline/publish.py`):

- `POST /api/v1/jobs` creates an offer. The backend answers `201` (created) or `409` (that `source` + `external_id` already exists).
- `GET /api/v1/jobs?page=N&per_page=100` lists everything published, so the run can find closed offers.
- `DELETE /api/v1/jobs/{id}` removes a closed offer.

All three authenticate with the header `X-API-Key`, whose value must equal the backend's `JOBS_API_KEY` setting. The backend side (`share-it-web-backend`, `app/api/routers/jobs_router.py`) accepts either an admin JWT or this key (`require_jobs_publisher` in `app/api/deps.py`). Two backend rules matter to the pipeline:

- the API key can delete only offers the pipeline published; offers with `source=manual` (created by admins from the dashboard) are refused with 403, so the pipeline can never delete a person's manual offer;
- `PATCH` (editing an offer) is admin-only, so the pipeline cannot update an offer after publishing it.

The website then reads `GET /api/v1/jobs` (public, filterable by `language`, `seniority` and `stack`) and displays the offers, showing the source name (Get on Board, Himalayas, or the ATS) and a link to the original posting.

## Design stance

The pipeline favours plain code over frameworks and keeps the surface small (from the README's "Design decisions"):

- no orchestration framework (LangChain, LlamaIndex): the flow is fetch, filter and an HTTP POST, and one structured model call per offer;
- no database of its own: the backend already stores offers and its unique constraint makes reruns idempotent (*idempotent* means repeating an operation has no extra effect after the first time);
- no vector database: ten offers a day do not need similarity search;
- no scraping, no LinkedIn/Indeed/Glassdoor, no recruiter personal data.

Continue with [architecture.md](architecture.md).
