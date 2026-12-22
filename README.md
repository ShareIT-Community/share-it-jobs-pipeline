# shareit-jobs-pipeline

Weekly curated tech job offers for the [Share IT](https://share-it.tech) community: Spanish and English offers open to Argentina, published on the community website.

Share IT is a non-profit tech community, mostly from Argentina. Members asked for job offers, and not everyone speaks conversational English, so the board mixes Spanish and English offers (by default up to 6 in Spanish and 4 in English out of 10).

Here to evaluate the project? Start with [Run it locally](#run-it-locally), then follow [Evaluation](#evaluation). You can review offers without an API key.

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

Install [Git](https://git-scm.com/downloads/) and [uv](https://docs.astral.sh/uv/getting-started/installation/). Make sure you have access to the repository. Run these commands in PowerShell, Bash, or Zsh:

```sh
git clone https://github.com/ShareIT-Community/share-it-jobs-pipeline.git
cd share-it-jobs-pipeline
uv sync --locked
```

The repo pins Python 3.12; uv can install it if needed. Run the remaining commands from the repository root.

**Verify the setup without credentials:** the first command runs the tests with fixtures; the second fetches live offers and prints a preview without publishing. On a fresh checkout, neither needs a `.env` file or a running backend.

```bash
uv run pytest
uv run python -m pipeline --dry-run --limit 5
```

To publish against a local backend, set `DRY_RUN=false`, `BACKEND_BASE_URL=http://localhost:8000`, and `BACKEND_API_KEY` in your local `.env`. Use the same value as the local backend's `JOBS_API_KEY`, not a production key. Then run:

```bash
uv run python -m pipeline
```

With Docker (the same image Railway runs):

```bash
docker build -t shareit-jobs-pipeline .
docker run --rm -e DRY_RUN=true shareit-jobs-pipeline
```

Additional checks (CI runs these, the tests, and the Docker build on pushes to `main` and on every pull request):

```bash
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

**Do not share an existing `.env` or a production API key.** Share this guide and the team's row assignments instead. Here is what each credential is for:

| Credential | When it is needed | Where to get it |
| --- | --- | --- |
| `OPENROUTER_API_KEY` | Required to generate new model predictions. Not needed for human review or merging labels. | Sign in to [OpenRouter API Keys](https://openrouter.ai/keys), create a key for this evaluation, and copy it into your local `.env`. No separate OpenAI key is needed. |
| `HIMALAYAS_API_KEY` | Optional for fetching live offers or rebuilding the snapshot. Not needed for the checked-in dataset. | [Himalayas developer signup](https://himalayas.app/signup/developer). |
| `LANGFUSE_PUBLIC_KEY` and `LANGFUSE_SECRET_KEY` | Optional for pipeline tracing. Not needed for model evaluation. | [Langfuse project settings](https://langfuse.com/docs/api-and-data-platform/features/public-api#authentication). |
| `BACKEND_API_KEY` | Only for publishing jobs. Not needed for any evaluation step. | A dedicated backend environment's `JOBS_API_KEY`. Leave it blank for evaluation. |

### 1. Review and merge labels (no key)

Use the checked-in `evals/dataset.jsonl` and `evals/proposals.jsonl`; do not rebuild them before labeling. Follow the [labeling guide](docs/labeling-guide.md#the-workflow) to create your branch, review the shared rows first, and submit your own label file in a pull request. For example, Kani starts with:

```sh
uv run python -m evals.review --reviewer kani --rows 67-80
```

If the browser does not open automatically, go to [http://127.0.0.1:8765](http://127.0.0.1:8765). The review page saves to `evals/labels/<name>.jsonl`. Include only that file in your pull request.

Once the label pull requests are merged, the coordinator runs this command on a separate branch and opens a pull request for the updated dataset:

```sh
uv run python -m evals.merge_labels
```

The merge marks a row as `reviewed: true` when one person labeled it or all its reviewers agree. It reports disagreements for the team to resolve. The checked-in snapshot starts with drafts; until there are reviewed rows, there are no model-quality metrics to interpret.

### 2. Configure OpenRouter (only for model predictions)

If you don't already have a local `.env`, copy the template from the repository root:

- macOS/Linux (Bash or Zsh): `cp .env.example .env`
- Windows (PowerShell): `Copy-Item .env.example .env`

Edit `OPENROUTER_API_KEY=` in `.env` and paste your own key after the equals sign. Keep `DRY_RUN=true` and leave the other keys blank. The application reads `.env` from the repository root; you do not need to source it. Git ignores `.env`; never commit or send it.

To check that the key works before labels are merged, generate one prediction:

```sh
uv run python -m evals.run_evals --model openrouter/free --include-unreviewed --limit 1
```

This calls OpenRouter unless the prediction is already cached. A prediction on a draft verifies connectivity, not model quality: drafts never count toward metrics.

### 3. Run the model evaluation

After labels are merged, choose a specific `:free` model that supports tools from the [OpenRouter model catalog](https://openrouter.ai/models). Put its exact ID in `LLM_MODEL` in your local `.env`, then run on the reviewed rows:

```sh
uv run python -m evals.run_evals
```

You can override `LLM_MODEL` with `--model`. The runner does not try fallback models. Use a specific model ID for comparisons: [`openrouter/free`](https://openrouter.ai/openrouter/free) can route different rows to different models.

The command prints a report and writes predictions (`.jsonl`) and metrics (`.metrics.json`) under `evals/results/`. Check reviewed-row coverage and failures before comparing scores. If you hit an [OpenRouter rate limit](https://openrouter.ai/docs/api/reference/limits), rerun the same command later; saved predictions are reused. See the [evaluation reference](docs/evaluation.md) for metric definitions and how to rebuild the snapshot when needed.

| Label | What to record |
| --- | --- |
| `seniority` | `junior` (including trainee), `semi_senior`, `senior`, `lead`, or `desconocido`. |
| `stack` | Technologies named in the offer, or an empty list. |
| `remoto_latam` | `si` if remote from Latin America is allowed, `no` if not, or `desconocido` if unclear. |
| `salario` | The explicit amount or range as written in the description, or `null` if absent. |
| `ingles` | Required level: `basico`, `intermedio`, `avanzado`, or `desconocido`. |
| `relevant` | `true` if this offer belongs in the community top 10; otherwise `false`. Leave `null` until decided. |

`--limit N` selects the first N eligible rows, including saved predictions. Cached predictions
are keyed by model, prompt and job, so a change to the job inputs, the prompt or the scoring
profile re-predicts the affected rows on the next run.

Metrics use only reviewed rows. Accuracy uses exact field matches (including salary strings
and `null`); stack precision, recall and F1 use case-insensitive tag sets pooled across offers.
Invented-salary rate is the share of predicted non-null salaries among rows labeled `null`.
Both rankings use the same reviewed rows with successful predictions: model score (ties by
date) versus the current date ranking. Precision@10 divides by the number returned, up to 10.
The report shows coverage and reviewed extraction failures from the current run, so a partial
run is visible. CI uses mocked responses; the real snapshot and model comparison run manually.

### Results (2026-12-22)

`openrouter/free` on the 80 reviewed rows, labeled by one person. The model predicted 79 rows;
1 timed out (`EXTRACTION_DEADLINE`). No salary was invented.

| Field | Accuracy |
| --- | --- |
| `seniority` | 0.72 |
| `remoto_latam` | 0.76 |
| `ingles` | 0.61 |
| `salario` | 0.82 |
| `stack` | F1 0.71 (precision 0.66, recall 0.77) |

Ranking precision@10 (`ranking_policy_replay`, production rules):

| `LLM_MAX_CANDIDATES` | `score` | `date` |
| --- | --- | --- |
| 15 | 0.4 | 0.4 |
| 40 | 0.5 | 0.4 |

With 15 candidates score ranking only ties date. With 40 it adds one relevant offer to the top 10,
a small gain on this sample, and needs 40 to 120 requests per run, more than the free daily
limit without purchased credits. The default stays `RANK_BY=date`; switch to `score` with
`LLM_MAX_CANDIDATES=40` once the OpenRouter account has the higher limit. Only one model has
been measured so far.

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
