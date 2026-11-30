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
    E --> S[Extract and summarize<br/>OpenRouter]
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
- **LLM extraction:** with `OPENROUTER_API_KEY` set, a structured request returns a Spanish summary, seniority, stack, remote eligibility from Latin America, salary, required English level, and a 0–10 fit score with a reason based on `config/profile.yaml`. The extra fields appear in dry-run Markdown; only the summary is published in place of its existing value. The original description, extracted metadata, and score are never published; rule-based seniority and stack stay in the backend payload.
- **Model and fallback:** the OpenAI SDK, pointed at OpenRouter, and instructor send a tool schema so `openrouter/free` selects only free models that support tool calls. OpenRouter can try `LLM_FALLBACK_MODELS` if `LLM_MODEL` fails. Validation re-asks for an invalid result up to three attempts total, including if the summary is unusable, the score is out of range, or salary numbers are missing from the submitted description. Use `null` for an unstated salary. An offer without a valid result keeps its structured summary; a 429 stops extraction for the rest of the run. Model-written summaries for English offers end with "La postulación es en inglés."
- **Seniority and stack:** `seniority` (trainee, junior, semi_senior, senior) comes from Get on Board's own field, else from the title; the lowest level named wins. `stack` lists the known technologies named in the title, description or tags (`src/pipeline/tags.py`); words that are also English, like React or Spark, match only with their capital letter, and Go and C only in the title or tags. The website shows both and filters by them.
- **Idempotent:** the backend has `UNIQUE (source, external_id)`. A rerun gets 409 for offers it already published and counts them as duplicates. When publishing, the run reads the published offers first and does not extract the ones already there, so the free LLM quota is not spent on summaries the 409 would discard.
- **Closed offers:** after publishing, the run reads every offer on the backend and deletes the pipeline offers that their source no longer lists, whatever their age: an offer from two months ago that is still open stays. Only sources whose every category or board was fetched in this run are checked, and a source that listed nothing is skipped, so an outage never deletes offers. Himalayas pages are not stable enough to prove an offer is gone, so each published Himalayas offer is asked for instead: only a 410 (closed) deletes it, and any other error keeps it until the next run. Manual offers are never touched, and the backend refuses to let the API key delete them. Removing a board or category from the profile removes its offers on the next run, unless that would delete more than `PRUNE_MAX_SHARE` of the source's offers: then nothing of that source is deleted and an error is logged (to clear a removed source, run once with `PRUNE_MAX_SHARE=1`; see `docs/operations.md`). Dry runs never read or delete.
- **Failures:** the backend calls (POST, GET, DELETE) are retried like the source requests; a failing category or board is logged and the run continues; a failing prune is logged and never fails the run. The process exits with code 1 when every source fails, or when every publish fails.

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

Checks (no network: tests use recorded fixtures and respx; CI runs them plus the Docker build on pushes to `main` and on every pull request):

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
| `RANK_BY` | `date` | Set to `score` to rank by LLM score, then date, with the same diversity rules. Requires an OpenRouter key; otherwise logs a warning and uses date. |
| `BACKEND_BASE_URL` | `http://localhost:8000` | Share IT backend. |
| `BACKEND_API_KEY` | empty | Sent as `X-API-Key`; must equal the backend's `JOBS_API_KEY`. Required to publish: checked first, before anything is fetched. |
| `PRUNE_MAX_SHARE` | `0.5` | Prune guard: if a run would delete more than this share of one source's published offers (sources with 4 or more), it deletes none of that source and logs an error. |
| `OPENROUTER_API_KEY` | empty | Enables extraction and Spanish summaries with a free model (https://openrouter.ai/keys). |
| `LLM_MAX_CANDIDATES` | `40` | In score mode, only the newest N fresh, deduplicated offers are scored and considered for the top. |
| `LLM_MODEL` | `openrouter/free` | Any OpenRouter model id; keep a `:free` one to stay free. |
| `LLM_FALLBACK_MODELS` | empty | Comma-separated OpenRouter ids tried in order when `LLM_MODEL` fails. |
| `HIMALAYAS_API_KEY` | empty | Optional free key from https://himalayas.app/signup/developer; without it Himalayas has lower limits. |

The diagram shows the default date mode: select the top offers first, then extract only those.
Score mode extracts before ranking, using one LLM call per candidate before any validation
retries, and does not extract the winners again. Offers without a score sort after scored
ones by date. The default stays `date` until evaluations show score ranking is better.

`config/profile.yaml` is the community profile (v1, informed by the 2026 community survey): country, Get on Board categories, language quota, reserved slots for trainee, junior and semi senior offers (`early_career_slots`), the maximum offers per company (`max_per_company`), words that exclude an offer, company boards (`ats_boards`), Himalayas levels (`himalayas_seniority`) and the tech title keywords for boards and Himalayas. Adjust it with the community survey.

To add a company, find its board slug in its careers URL (`job-boards.greenhouse.io/<slug>`, `jobs.lever.co/<slug>`, `jobs.ashbyhq.com/<slug>`), check that it lists offers open to Argentina, and add `{ats, slug, company}` to `ats_boards`.

## Observability

Set both `LANGFUSE_PUBLIC_KEY` and `LANGFUSE_SECRET_KEY` to enable tracing. Leave either
key empty to disable it. `LANGFUSE_HOST` defaults to `https://cloud.langfuse.com`; set it
to the URL of your Langfuse instance if different.

Each run records its counts and whether it was a dry run. When LLM extraction runs, each
offer has an extraction span with its result or failure reason and, on success, an
`llm_score`. Each OpenRouter attempt, including validation retries, records its prompt,
model, token usage (when returned), and latency. Tracing sends prompts and offer data to
the configured Langfuse instance, including during dry runs.

## Evaluation

1. **Build a draft snapshot** from the repository root with
   `MAX_AGE_DAYS=30 uv run python -m evals.build_dataset --limit 80` (the default 7-day window yields only about 27 offers). This fetches real offers, applies the
   pipeline's filters and dedupe, and spreads the sample across sources and languages. It
   writes `evals/dataset.jsonl` with the original descriptions, without calling an LLM.
   Rebuilding refreshes drafts but keeps every reviewed row, even if it is no longer sampled.
2. **Review the labels** with `uv run python -m evals.review` (opens http://127.0.0.1:8765).
   It shows each offer next to the proposed labels in `evals/proposals.jsonl` and the quote
   that supports each one; accept or correct them, choose `relevant`, and save (`a` accepts,
   `y`/`x` set relevant). Saving validates the labels and marks the row `reviewed: true`.
   Editing `evals/dataset.jsonl` by hand works too: correct the labels below, set `reviewed` to
   `true` only when all labels are checked, and leave the job and ID unchanged.
3. **Run an evaluation** with `uv run python -m evals.run_evals --model provider/model:free`
   and an `OPENROUTER_API_KEY`. Omit `--model` to use `LLM_MODEL`; no fallback is used, so
   results belong to the requested model ID.

| Label | What to record |
| --- | --- |
| `seniority` | `junior` (including trainee), `semi_senior`, `senior`, `lead`, or `desconocido`. |
| `stack` | Technologies named in the offer, or an empty list. |
| `remoto_latam` | `si` if remote from Latin America is allowed, `no` if not, or `desconocido` if unclear. |
| `salario` | The explicit amount or range as written in the description, or `null` if absent. |
| `ingles` | Required level: `basico`, `intermedio`, `avanzado`, or `desconocido`. |
| `relevant` | `true` if this offer belongs in the community top 10; otherwise `false`. Leave `null` until decided. |

Predictions and the printed metrics are saved under `evals/results/`. Rerun the same command
after a rate limit to skip saved predictions and retry the rest. `--limit N` selects the first
N eligible rows, including saved predictions. `--include-unreviewed` allows draft predictions
for a smoke run but never includes them in metrics. Cached predictions are keyed by model, prompt and job, so a change to the job inputs, the prompt or the scoring profile re-predicts the affected rows on the next run.

Metrics use only reviewed rows. Accuracy uses exact field matches (including salary strings
and `null`); stack precision, recall and F1 use case-insensitive tag sets pooled across offers.
Invented-salary rate is the share of predicted non-null salaries among rows labeled `null`.
Both rankings use the same reviewed rows with successful predictions: model score (ties by
date) versus the current date ranking. Precision@10 divides by the number returned, up to 10.
The report shows coverage and reviewed extraction failures from the current run, so a partial
run is visible. CI uses mocked responses; the real snapshot and model comparison run manually.

## Deploy on Railway

1. In the Share IT project, add a new service from this repository. Railway builds the `Dockerfile` (non-root image, runs `python -m pipeline` once and exits).
2. Cron schedule, in UTC: every day at 9:00 in Argentina is `0 12 * * *`. Each daily run publishes the new offers of the last 7 days (reruns get 409) and deletes the closed ones.
3. Variables on the Railway service (GitHub secrets are for CI only):
   - `DRY_RUN=false`
   - `BACKEND_BASE_URL=http://<backend-service>.railway.internal:<port>` (private network)
   - `BACKEND_API_KEY`: the same value as the backend's `JOBS_API_KEY`. Keep the key even on the private network, because the backend also has a public domain.
   - `OPENROUTER_API_KEY` (optional): turns on LLM extraction and Spanish summaries.
   - `HIMALAYAS_API_KEY` (optional): a free key from https://himalayas.app/signup/developer.

## Roadmap

[ROADMAP.md](ROADMAP.md) lists what is done, what comes next (staging, the rest of the LLM extraction, evals, the Discord publisher) and what is parked. Update it with the change that moves an item.

## Design decisions

- **No LangChain or LlamaIndex.** The pipeline is fetch, filter and an HTTP POST. In phase 2 a single structured-output call does not need an orchestration framework, and plain code is easier to test and to evaluate.
- **No database of its own.** The backend already stores the offers, and its unique constraint makes reruns idempotent. A second database would only duplicate that state.
- **No pgvector.** Ten offers a week are ranked with rules and, later, one LLM score. Similarity search is not needed at this volume.
- **No scraping.** Only public APIs whose terms allow it; no LinkedIn, Indeed or Glassdoor, and no recruiter personal data.

## Documentation

Technical documentation for every module and feature, written for newcomers, is in [docs/README.md](docs/README.md).

## License

MIT
