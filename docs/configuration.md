# Configuration

The pipeline has two configuration layers:

1. **Environment variables** (`Settings`, `src/pipeline/settings.py:12`): secrets and run behaviour. Read from the process environment first, then from a `.env` file in the current directory, then defaults. Variable names must match the field names exactly. Unknown variables are ignored.
2. **The community profile** (`config/profile.yaml`, `Profile`, `settings.py:40`): what the community wants. Committed to git; contains no secrets.

Never commit a `.env` file: it is git-ignored and excluded from the Docker image. Copy `.env.example` to start.

## Environment variables

Booleans accept `true/false`, `1/0`, `yes/no` (Pydantic's rules); integers must be integers; an invalid value stops the program at start with a validation error.

| Variable | Default | Effect | Example |
| --- | --- | --- | --- |
| `DRY_RUN` | `true` | Only `false` publishes. A dry run prints Markdown and JSON and touches neither the backend nor prune. The command-line flag `--dry-run` forces a dry run even if this is `false` (`__main__.py:190`). | `DRY_RUN=false` |
| `TOP_N` | `10` | How many offers are selected per run. `--limit N` overrides it (`--limit 0` is treated as unset). | `TOP_N=5` |
| `MAX_AGE_DAYS` | `7` | Only offers published within this many days pass the filter; also the stopping point for Himalayas pagination. | `MAX_AGE_DAYS=30` (used when building the eval dataset) |
| `RANK_BY` | `date` | `date` ranks newest first; `score` ranks by the LLM score and requires `OPENROUTER_API_KEY`, otherwise a warning is logged and `date` is used. Any other value is an error. | `RANK_BY=score` |
| `BACKEND_BASE_URL` | `http://localhost:8000` | Base URL of the Share IT backend; a trailing `/` is tolerated. | `http://api.railway.internal:8000` |
| `BACKEND_API_KEY` | empty | Sent as header `X-API-Key`; must equal the backend's `JOBS_API_KEY`. Required to publish; without it a non-dry run exits 1 (after extraction). | a long random string |
| `HIMALAYAS_API_KEY` | empty | Optional. Sent as `Authorization: Bearer`; raises Himalayas' rate limits. | |
| `OPENROUTER_API_KEY` | empty | Enables LLM extraction and Spanish summaries. Empty means no LLM call at all. | `sk-or-...` from https://openrouter.ai/keys |
| `LLM_MAX_CANDIDATES` | `40` | Score mode only: the newest N fresh, deduplicated offers are scored. Negative values count as 0. | `LLM_MAX_CANDIDATES=20` |
| `LLM_MODEL` | `openrouter/free` | OpenRouter model id. Keep a `:free` id to stay free. `openrouter/free` picks a free tool-capable model per request. Also the default model for `evals.run_evals`. | `meta-llama/llama-3.3-70b-instruct:free` (illustrative; availability not checked) |
| `LLM_FALLBACK_MODELS` | empty | Comma-separated ids OpenRouter tries in order if `LLM_MODEL` fails. Blank items are ignored. Not used by evals. | `a/model:free, b/model:free` |
| `LANGFUSE_PUBLIC_KEY` | empty | With the secret key, enables tracing. | |
| `LANGFUSE_SECRET_KEY` | empty | With the public key, enables tracing. | |
| `LANGFUSE_HOST` | `https://cloud.langfuse.com` | Langfuse server URL; empty falls back to the default. | `https://langfuse.example.org` |
| `PROFILE_PATH` | `<repo>/config/profile.yaml` | Path of the profile file. Not listed in `.env.example` or the README; used by tests and available for alternative profiles. | `PROFILE_PATH=/tmp/profile.yaml` |

Key combinations:

| Goal | Set |
| --- | --- |
| Look at the result, change nothing | nothing (defaults), or `--dry-run` |
| Same, with AI summaries | `OPENROUTER_API_KEY` |
| Publish | `DRY_RUN=false`, `BACKEND_BASE_URL`, `BACKEND_API_KEY` |
| Trace LLM calls | both `LANGFUSE_*` keys |
| Rank by AI score | `RANK_BY=score` and `OPENROUTER_API_KEY` |

## Profile keys

`config/profile.yaml` (v1, informed by the 2026 community survey). `getonbrd_categories` is the only required key.

| Key | Type | Default | Effect |
| --- | --- | --- | --- |
| `country_code` | string | `AR` | Passed to Get on Board and Himalayas as the country the offer must be open to. Also given to the LLM as part of the scoring profile. |
| `getonbrd_categories` | list of strings | required | Get on Board category ids to read (`programming`, `data-science-analytics`, ...). One request series per category. The list of valid ids is at https://www.getonbrd.com/api/v0/categories. |
| `language_quota` | map language to int | `{es: 6, en: 4}` | Up to this many offers per language in the top N; any shortfall is filled by other offers. |
| `early_career_slots` | int | `0` (profile sets `3`) | Slots reserved first for trainee, junior and semi-senior offers, when they exist. |
| `max_per_company` | int or null | `null` (profile sets `2`) | At most this many offers per company, unless the others cannot fill the top N. Case-insensitive company match. |
| `exclude_words` | list of strings | `[]` | An offer is dropped if any word appears (as a substring, case-insensitive) in `"<title> <location>"`. |
| `ats_boards` | list of `{ats, slug, company}` | `[]` | Company boards to read. `ats` is `greenhouse`, `lever` or `ashby`. `company` is the name shown on the website. |
| `himalayas_seniority` | list of strings | `[]` (profile sets `[Entry-level]`) | Himalayas levels to fetch (`Entry-level`, `Mid-level`, `Senior`, ...). Empty list turns Himalayas off. |
| `tech_title_keywords` | list of strings | `[]` | For ATS and Himalayas offers: the title must contain one of these at the start of a word. An empty list keeps none of those offers. |

Example: add a company and exclude sales roles.

```yaml
exclude_words: ["sales"]
ats_boards:
  - {ats: lever, slug: despegar, company: Despegar}
  - {ats: greenhouse, slug: examplecorp, company: ExampleCorp}   # hypothetical slug
```

Behaviours worth knowing:

- Removing a board or category makes the next publishing run delete its offers (see [sources.md](sources.md#how-closed-offers-are-detected-prune)).
- The profile is read on every run; no restart is needed. In Docker it is baked into the image, so changing it means rebuilding and redeploying.
- Four profile keys also shape the LLM's score: `country_code`, `language_quota`, `early_career_slots` (`extract.build_prompt`). Changing them changes scores; eval predictions cached before the change should be set aside ([evaluation.md](evaluation.md#running-and-resuming)).

## Other fixed values (in code)

| Value | Where | Meaning |
| --- | --- | --- |
| 15 s timeout, 5 s connect | `http.py:12` | HTTP timeout for sources and backend. |
| 3 attempts, exponential wait up to 10 s | `http.py:25-30` | Retries on 429, 5xx and transport errors for source `GET`s. |
| 5 pages x 100 | `getonbrd.py:23` | Get on Board page cap per category. |
| 10 pages x 20 | `himalayas.py:26` | Himalayas page cap. |
| 2 / 4 concurrent | `getonbrd.py:121`, `ats.py:189` | Concurrent categories / boards. |
| 6000 characters | `extract.py:30` | Description sent to the model. |
| 60 s, 3 attempts | `extract.py:29,31` | LLM timeout and validation attempts. |
| 80 to 600 characters | `models.py:13` | Allowed summary length. |
| 20 technologies | `tags.py:99` | Maximum stack length (backend limit). |
