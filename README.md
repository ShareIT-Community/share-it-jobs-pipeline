# shareit-jobs-pipeline

Weekly curated tech job offers for the [Share IT](https://share-it.tech) community: Spanish and English offers open to Argentina, published on the community website.

Share IT is a non-profit tech community, mostly from Argentina. Members asked for job offers, and not everyone speaks conversational English, so the board mixes Spanish and English offers (by default up to 6 in Spanish and 4 in English out of 10).

## How it works

```mermaid
flowchart LR
    A[Get on Board API<br/>country_code=AR] --> B[Normalize<br/>RawJob]
    H[Greenhouse, Lever, Ashby<br/>company boards] -->|open to AR, tech title| B
    M[Himalayas API<br/>country=AR, Entry-level] -->|tech title| B
    B --> C[Filter<br/>last 7 days, exclusions]
    C --> D[Dedupe<br/>source+id, company+title]
    D --> E[Rank<br/>early-career slots, language quota,<br/>max per company]
    E --> S[Summarize<br/>Spanish, free model on OpenRouter]
    S -->|DRY_RUN=true| F[stdout<br/>markdown + JSON]
    S -->|DRY_RUN=false| G[POST /api/v1/jobs<br/>Share IT backend]
    G --> P[Prune<br/>DELETE offers their source closed]
```

The process runs once and exits (Railway cron job). It never keeps a scheduler alive.

- **Source:** [Get on Board](https://www.getonbrd.com), a LatAm tech job board with a public API and no key. `country_code=AR` returns only offers open to Argentina. The website shows "Get on Board" as the source and links every original offer.
- **Company boards:** the public Greenhouse, Lever and Ashby job boards of companies listed in `config/profile.yaml` (no key). A board lists a company's offers worldwide, so the pipeline keeps an offer only when one of its locations mentions Argentina, LatAm, or worldwide/Americas remote, and its title contains a word from `tech_title_keywords`. The website shows the ATS as the source and links the company's posting.
- **Himalayas:** the [Himalayas](https://himalayas.app/api) remote jobs API, for the junior offers the other sources lack: offers open to `country_code` at the levels in `himalayas_seniority` (`Entry-level` by default; `[]` turns it off), newest first, until the first page older than `MAX_AGE_DAYS`, keeping tech titles only. The key is optional (`HIMALAYAS_API_KEY`, sent as `Authorization: Bearer`); it raises the limits to 60 requests a minute. Its terms: the website shows "Himalayas" as the source, Apply links use `applicationLink` unchanged, the offers are shown only on Share IT and never passed to other boards, and they are removed once they close.
- **Language:** detected from the offer text. Get on Board's `lang` field does not say which language the posting is written in: a recorded offer written in Spanish comes back as `en`.
- **Summary:** phase 1 builds it from structured fields (seniority, modality, tags), so it never copies the posting.
- **Summaries:** when `OPENROUTER_API_KEY` is set, each top offer gets a two- or three-sentence summary in Spanish (role, key requirements, a highlight) written from its description by `OPENROUTER_MODEL` (default `openrouter/free`, a random free model per request, so it costs nothing). English offers end with "La postulación es en inglés." Every answer is checked: empty, a safety verdict such as `safe` (classifier models), shorter than 80 or longer than 600 characters, the bare title, or not Spanish is retried, up to 3 attempts. An offer that never gets a good one keeps the summary built from structured fields, and a 429 stops asking for the rest of the run. The description is sent to OpenRouter but never published.
- **Seniority and stack:** `seniority` (trainee, junior, semi_senior, senior) comes from Get on Board's own field, else from the title; the lowest level named wins. `stack` lists the known technologies named in the title, description or tags (`src/pipeline/tags.py`); words that are also English, like React or Spark, match only with their capital letter, and Go and C only in the title or tags. The website shows both and filters by them.
- **Idempotent:** the backend has `UNIQUE (source, external_id)`. A rerun gets 409 for offers it already published and counts them as duplicates.
- **Closed offers:** after publishing, the run reads every offer on the backend and deletes the pipeline offers that their source no longer lists, whatever their age: an offer from two months ago that is still open stays. Only sources whose every category or board was fetched in this run are checked, and a source that listed nothing is skipped, so an outage never deletes offers. Himalayas pages are not stable enough to prove an offer is gone, so each published Himalayas offer is asked for instead: only a 410 (closed) deletes it, and any other error keeps it until the next run. Manual offers are never touched, and the backend refuses to let the API key delete them. Removing a board or category from the profile removes its offers on the next run. Dry runs never read or delete.
- **Failures:** a failing category or board is logged and the run continues; a failing prune is logged and never fails the run. The process exits with code 1 when every source fails, or when every publish fails.

## Run it locally

```bash
uv sync
uv run python -m pipeline --dry-run          # prints the top 10, publishes nothing
uv run python -m pipeline --dry-run --limit 5
```

To publish against a local backend (`share-it-web-backend` with `JOBS_API_KEY` set):

```bash
DRY_RUN=false BACKEND_BASE_URL=http://localhost:8000 BACKEND_API_KEY=<same as JOBS_API_KEY> uv run python -m pipeline
```

With Docker (the same image Railway runs):

```bash
docker build -t shareit-jobs-pipeline .
docker run --rm -e DRY_RUN=true shareit-jobs-pipeline
```

Checks (no network: tests use recorded fixtures and respx; CI runs them plus the Docker build on every push and pull request):

```bash
uv run pytest
uv run ruff check . && uv run ruff format --check .
uv run pyright
```

## Configuration

Environment variables (see `.env.example`):

| Variable | Default | Meaning |
|---|---|---|
| `DRY_RUN` | `true` | Only `false` publishes. `--dry-run` always forces a dry run. |
| `TOP_N` | `10` | Offers per run (`--limit` overrides it). |
| `MAX_AGE_DAYS` | `7` | Only offers published in the last N days. |
| `BACKEND_BASE_URL` | `http://localhost:8000` | Share IT backend. |
| `BACKEND_API_KEY` | empty | Sent as `X-API-Key`; must equal the backend's `JOBS_API_KEY`. |
| `OPENROUTER_API_KEY` | empty | Set to write Spanish summaries with a free model (https://openrouter.ai/keys). |
| `OPENROUTER_MODEL` | `openrouter/free` | Any OpenRouter model id; keep a `:free` one to stay free. |
| `HIMALAYAS_API_KEY` | empty | Optional free key from https://himalayas.app/signup/developer; without it Himalayas has lower limits. |

`config/profile.yaml` is the community profile (v1, informed by the 2026 community survey): country, Get on Board categories, language quota, reserved slots for trainee, junior and semi senior offers (`early_career_slots`), the maximum offers per company (`max_per_company`), words that exclude an offer, company boards (`ats_boards`), Himalayas levels (`himalayas_seniority`) and the tech title keywords for boards and Himalayas. Adjust it with the community survey.

To add a company, find its board slug in its careers URL (`job-boards.greenhouse.io/<slug>`, `jobs.lever.co/<slug>`, `jobs.ashbyhq.com/<slug>`), check that it lists offers open to Argentina, and add `{ats, slug, company}` to `ats_boards`.

## Deploy on Railway

1. In the Share IT project, add a new service from this repository. Railway builds the `Dockerfile` (non-root image, runs `python -m pipeline` once and exits).
2. Cron schedule, in UTC: every day at 9:00 in Argentina is `0 12 * * *`. Each daily run publishes the new offers of the last 7 days (reruns get 409) and deletes the closed ones.
3. Variables on the Railway service (GitHub secrets are for CI only):
   - `DRY_RUN=false`
   - `BACKEND_BASE_URL=http://<backend-service>.railway.internal:<port>` (private network)
   - `BACKEND_API_KEY`: the same value as the backend's `JOBS_API_KEY`. Keep the key even on the private network, because the backend also has a public domain.
   - `OPENROUTER_API_KEY` (optional): turns on the Spanish summaries.
   - `HIMALAYAS_API_KEY` (optional): a free key from https://himalayas.app/signup/developer.

## Roadmap

- **Slice 2:** Greenhouse/Lever/Ashby boards from companies hiring in Argentina, multi-stage Dockerfile and GitHub Actions (ruff, pyright, pytest). Done.
- **Phase 2, LLM extraction:** structured fields and an original Spanish summary through OpenRouter (`openai` SDK + `instructor`), free models with fallbacks, Langfuse traces. Score against `profile.yaml`, at most one offer per company in the top 10.
- **Phase 3, evals:** 50 to 100 hand-labelled offers; per-field extraction accuracy, invented-salary rate (salary must be `null` when the text has none), precision@10; compare 2 or 3 models.
- **Phase 4, production:** automatic publishing, community feedback (clicks or reactions) as a signal.
- Remotive (remote jobs in English) is parked: its API README asks not to submit its jobs to third-party websites.

## Design decisions

- **No LangChain or LlamaIndex.** The pipeline is fetch, filter and an HTTP POST. In phase 2 a single structured-output call does not need an orchestration framework, and plain code is easier to test and to evaluate.
- **No database of its own.** The backend already stores the offers, and its unique constraint makes reruns idempotent. A second database would only duplicate that state.
- **No pgvector.** Ten offers a week are ranked with rules and, later, one LLM score. Similarity search is not needed at this volume.
- **No scraping.** Only public APIs whose terms allow it; no LinkedIn, Indeed or Glassdoor, and no recruiter personal data.

## License

MIT
