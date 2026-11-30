# Architecture

This page follows one run of `python -m pipeline` from start to exit. Code references point to `src/pipeline/__main__.py` unless another file is named.

## Vocabulary used on this page

- **Async / await**: Python's way of waiting for slow operations (network calls) without blocking the whole program. A function declared `async def` can `await` a network call; while it waits, other `async` work runs. The pipeline fetches all its sources concurrently this way (`asyncio.gather`, `fetch.py:27-38`). It is concurrency inside one process, not several processes.
- **Rate limit**: a server's cap on how many requests a client may send in a period. Exceeding it yields HTTP status `429 Too Many Requests`.
- **Dedupe** (deduplicate): drop repeated items.
- **Pydantic model**: a Python class whose fields have types; Pydantic checks and converts data into it and raises an error if it does not fit. `RawJob` and `Extraction` are Pydantic models (`src/pipeline/models.py`).

## The run, step by step

```mermaid
flowchart TD
    START([python -m pipeline]) --> KEY0{"publishing and<br/>BACKEND_API_KEY empty?"}
    KEY0 -- yes --> EXIT1B([log error, exit 1])
    KEY0 -- no --> LOAD["Load config/profile.yaml<br/>(Settings already read in main)"]
    LOAD --> FETCH["FETCH, concurrently<br/>Get on Board, ATS boards, Himalayas<br/>(fetch_all)"]
    FETCH --> ALLFAIL{"every category,<br/>board and Himalayas failed?"}
    ALLFAIL -- yes --> EXIT1([log 'every source failed', exit 1])
    ALLFAIL -- no --> FILTER["FILTER<br/>published in last MAX_AGE_DAYS,<br/>no exclusion phrase or word"]
    FILTER --> DEDUPE["DEDUPE<br/>(source, id) and (company, title)"]
    DEDUPE --> LIST["PUBLISHED LIST (publish only)<br/>read every offer on the backend"]
    LIST --> MODE{"RANK_BY=score<br/>and OPENROUTER_API_KEY set?"}
    MODE -- "no (date path)" --> RANKD["RANK by date<br/>slots, language quota, company cap"]
    RANKD --> KEY1{"OPENROUTER_API_KEY?"}
    KEY1 -- yes --> EXTD["EXTRACT top N only,<br/>skipping offers already published<br/>(LLM)"]
    KEY1 -- no --> OUT
    EXTD --> OUT
    MODE -- "yes (score path)" --> CUT["newest LLM_MAX_CANDIDATES"]
    CUT --> EXTS["EXTRACT every candidate<br/>not already published (LLM)"]
    EXTS --> RANKS["RANK by score, then date<br/>same diversity rules"]
    RANKS --> OUT{"dry run?"}
    OUT -- yes --> PRINT["Print Markdown and JSON to stdout<br/>exit 0"]
    OUT -- no --> PUB["PUBLISH<br/>POST each offer (with retries)<br/>201 created, 409 duplicate"]
    PUB --> PRUNE["PRUNE<br/>reuse the published list,<br/>DELETE the ones their source closed<br/>(guarded by PRUNE_MAX_SHARE)"]
    PRUNE --> CODE{"every POST failed?"}
    CODE -- yes --> EXIT1C([exit 1])
    CODE -- no --> EXIT0([exit 0])
```

### 1. Load

`main()` (`__main__.py:201`) parses `--dry-run` and `--limit` (which must be a positive integer, `positive_int`, `__main__.py:194`), configures logging to stderr, builds `Settings()` (environment variables, then `.env`; `TOP_N`, `MAX_AGE_DAYS` and `LLM_MAX_CANDIDATES` must be at least 1 and `PRUNE_MAX_SHARE` above 0 and at most 1, so a bad value stops the program here, `settings.py:16-24`) and calls `run`. `dry_run` is true if the flag is given **or** `DRY_RUN` is true (the default), so the safe behaviour wins (`__main__.py:211`).

The first thing `_run` does is the key check: when publishing, an empty `BACKEND_API_KEY` logs `BACKEND_API_KEY is required to publish` and exits 1 **before anything is fetched or sent to the LLM** (`__main__.py:72-74`), so a misconfigured cron job wastes no free quota. Only then does it load `config/profile.yaml` into a `Profile` (`settings.py:55`).

### 2. Fetch

`fetch_all` (`fetch.py:24`) runs the three source modules concurrently; each returns `(jobs, failed_count)` and they never raise for ordinary HTTP failures or a response body they cannot read, they log and count (details in [sources.md](sources.md)). `fetch_all` returns a `Fetched` tuple (`fetch.py:16`): the jobs, the total failures, how many units were configured, and the Get on Board and ATS failure counts that prune needs later. The evals dataset builder calls the same function, so the run and the evals fetch identically. All offers are normalized into one shape, `RawJob`, whatever their origin. If the failure count equals the number of configured units (categories + boards + 1 if Himalayas is on), the run logs `every source failed` and exits 1 (`__main__.py:82-84`). Otherwise it continues with whatever it got.

### 3. Filter

`filters.apply` (`filters.py:23`) keeps an offer if it was published within `MAX_AGE_DAYS` and its title/location does not match a built-in exclusion phrase (`us only`, `must be located in`, `open application`, ...) nor any `exclude_words` entry from the profile.

### 4. Dedupe

`dedupe` (`dedupe.py:11`) drops an offer if an earlier one has the same `(source, external_id)` or the same normalized `(company, title)`. The first occurrence wins, and the list order is Get on Board, then ATS boards, then Himalayas, so the same job found on two sources keeps the Get on Board copy.

### 5. Rank

`rank` (`rank.py:22`) chooses the top N (see the next section for the date versus score paths).

### 6. Extract (optional, LLM)

With an OpenRouter key set, `extract` (`extract.py:133`) sends each selected offer to a language model, which returns structured fields and a Spanish summary. Without a key this step is skipped and offers keep a summary built from structured fields (for example `Semi Senior · Remoto · Python, Docker`). See [llm.md](llm.md).

When publishing, the run first reads every offer already on the backend (`list_published`, `publish.py:44`, called at `__main__.py:92-98`) and does **not** extract offers that are already there: the backend would answer `409` and throw the new summary away, so the call would only waste quota (`enrich`, `__main__.py:100-115`). The same list is reused by prune, so the backend is read once per run. If that read fails, a warning is logged (`reading published offers failed`), every offer is extracted as before, and prune is skipped (see step 8). A dry run never reads the backend, so it extracts every selected offer.

### 7. Render or publish

- **Dry run**: `render.markdown` and `render.as_json` print to stdout (`__main__.py:141-145`). Nothing is sent to the backend and the backend is never read.
- **Publish**: `BACKEND_API_KEY` was already checked at the very start (step 1). `publish` (`publish.py:16`) POSTs each offer sequentially through `http.send`, which retries `429`, `5xx` and connection errors up to 3 attempts like the source requests ([modules.md](modules.md#srcpipelinehttppy)). Then `201` is `created`, `409` is `duplicate`, anything else or a connection error that survived the retries is `failed`. A `409` that arrives after a retry still counts as a duplicate: the first attempt may have been stored even though its answer was lost.

### 8. Prune

After publishing, `prune` (`publish.py:59`) takes the published list read in step 6 and deletes pipeline offers that their source no longer lists, with a guard that refuses to delete most of a source in one run (`PRUNE_MAX_SHARE`). The DELETE calls are retried like the POSTs. It is wrapped in `try/except` so a pruning failure is logged and never changes the exit code (`__main__.py:148-172`); if the published list could not be read, prune is skipped with the same log line (`pruning closed offers failed: the published offers could not be read`). A removed ATS type with 4 or more published offers is blocked by the guard every run until `PRUNE_MAX_SHARE` is raised for one run ([operations.md](operations.md#removing-a-source-that-the-prune-guard-blocks)). The rules, the guard, and which sources count as "completely fetched", are in [sources.md](sources.md#how-closed-offers-are-detected-prune).

### Exit codes

| Code | When |
| --- | --- |
| 0 | A dry run finished, or publishing finished with at least one POST not failing. |
| 1 | Every source failed; or publishing was requested without `BACKEND_API_KEY` (checked first, before any fetch); or every POST failed (`top` non-empty and `failed == len(top)`, `__main__.py:173`). |
| 2 | Invalid command line, for example `--limit 0` or `--limit -1` (argparse rejects it before the run starts, `__main__.py:194-198`). An invalid environment value (for example `TOP_N=0`) stops the program with a validation error traceback instead. |

## Run with the backend, OpenRouter and Langfuse

```mermaid
sequenceDiagram
    autonumber
    participant P as pipeline
    participant S as Sources (JSON APIs)
    participant O as OpenRouter
    participant L as Langfuse
    participant B as Backend /api/v1/jobs

    P->>L: start trace "pipeline-run" (if both keys set)
    Note over P: publishing without BACKEND_API_KEY exits 1 here
    par concurrently
        P->>S: Get on Board: GET categories/{c}/jobs (pages, 2 at a time)
        P->>S: Greenhouse/Lever/Ashby: GET board JSON (4 at a time)
        P->>S: Himalayas: GET search (newest first, up to 10 pages)
    end
    S-->>P: JSON offers
    Note over P: filter, dedupe
    opt publish only
        loop each page of 100
            P->>B: GET /api/v1/jobs?page=n&per_page=100
            B-->>P: items, pages (read once, reused by prune)
        end
    end
    Note over P: rank (date path); offers already on the backend are not extracted
    loop each top offer not yet published (stops asking after a 429)
        P->>L: start span "extract"
        P->>O: POST chat/completions (tool schema Extraction)
        P->>L: generation "openrouter-completion" (prompt, tokens)
        O-->>P: tool call with fields
        Note over P: validate; on error re-ask (max 3 attempts)
        P->>L: span output + score "llm_score"
    end
    alt dry run
        P-->>P: print Markdown + JSON, exit 0
    else publish
        loop each top offer
            P->>B: POST /api/v1/jobs (X-API-Key, 3 attempts on 429/5xx)
            B-->>P: 201 created or 409 duplicate
        end
        opt Himalayas offers
            P->>S: GET jobs/api/{id} (410 means closed)
        end
        Note over P: prune guard: a source with 4+ offers loses none<br/>if more than PRUNE_MAX_SHARE would go
        loop each closed offer
            P->>B: DELETE /api/v1/jobs/{id} (X-API-Key, 3 attempts on 429/5xx)
            B-->>P: 204 (or 404 already gone)
        end
    end
    P->>L: update metadata, flush
```

Notes on the diagram: Langfuse messages are sent asynchronously in the background by the Langfuse SDK and only happen when both keys are set; all OpenRouter calls are skipped without `OPENROUTER_API_KEY`. In the score path the extract loop runs before ranking, over more offers (below). In a dry run the published-list read, the POSTs, the checks and the DELETEs do not happen.

## Date path versus score path

`RANK_BY` selects how the top N is chosen (`__main__.py:88-132`).

```mermaid
flowchart LR
    subgraph DATE["RANK_BY=date (default)"]
        D1["candidates<br/>(deduped, fresh)"] --> D2["rank: newest first<br/>+ slots, quota, cap"]
        D2 --> D3["top N"]
        D3 --> D4["extract top N<br/>(only if key set)"]
        D4 --> D5["publish or print"]
    end
    subgraph SCORE["RANK_BY=score and OPENROUTER_API_KEY"]
        S1["candidates<br/>(deduped, fresh)"] --> S2["sort newest first,<br/>keep LLM_MAX_CANDIDATES"]
        S2 --> S3["extract every candidate<br/>1 to 3 LLM calls each"]
        S3 --> S4["rank: scored first by score desc,<br/>then date; same slots, quota, cap"]
        S4 --> S5["top N (already extracted)"]
        S5 --> S6["publish or print"]
    end
```

| | Date path | Score path |
| --- | --- | --- |
| Ranking key | newest first | extracted score descending, ties by date; offers with no extraction after all scored ones, by date |
| Offers sent to the LLM | at most N (the top) | up to `LLM_MAX_CANDIDATES` (default 40) |
| LLM calls per offer | 1 to 3 (validation retries) | 1 to 3 |
| Offers extracted twice | never | never (the winners are not extracted again) |
| Offers already published (publish run) | not extracted | not extracted, so they have no score and rank after every scored offer, by date |
| Without `OPENROUTER_API_KEY` | works | logs a warning and falls back to the date path (`__main__.py:89-90`) |

In both paths the diversity rules in `rank` are the same: reserved early-career slots, language quota, at most `max_per_company` per company, and a fill step if a rule cannot be met. The default stays `date` until evaluations show scoring is better (ROADMAP "Waiting on the owner").

## Data model

```mermaid
classDiagram
    class RawJob {
        +str source
        +str external_id
        +str title
        +str company
        +str location
        +Modality modality
        +str|None salary
        +str summary
        +Language language
        +str url
        +datetime published_at
        +Seniority|None seniority
        +list~str~ stack
        -str description  (not published)
        -Extraction|None extraction  (not published)
    }
    class Extraction {
        +seniority: junior|semi_senior|senior|lead|desconocido
        +list~str~ stack
        +remoto_latam: si|no|desconocido
        +str|None salario
        +ingles: basico|intermedio|avanzado|desconocido
        +str resumen_es
        +int score  (0..10)
        +str motivo_score
    }
    class Board {
        +ats: greenhouse|lever|ashby
        +str slug
        +str company
    }
    class Profile {
        +str country_code
        +list~str~ getonbrd_categories
        +dict language_quota
        +int early_career_slots
        +int|None max_per_company
        +list~str~ exclude_words
        +list~Board~ ats_boards
        +list~str~ tech_title_keywords
        +list~str~ himalayas_seniority
    }
    RawJob "1" o-- "0..1" Extraction : extraction (local only)
    Profile "1" o-- "*" Board : ats_boards
```

- `RawJob` (`models.py:70`) is the single shape every source produces. Its field names match the backend's `JobOfferCreate`, so `job.model_dump(mode="json")` is exactly the POST body. `description` and `extraction` have `exclude=True`, so they are never serialized: the original posting text and the LLM metadata (including the score) stay on the machine. Only `summary` changes when an extraction succeeds. Two fields are fitted to the backend's column sizes so a long value cannot earn a `422`: `title` (200) and `company` (150) are cut to the limit and end with `…` (`fit_backend_limit`, `models.py:87-91`), while a `url` longer than 500 characters makes the offer invalid, so its source logs and skips it (`models.py:82`). The `url` is never cut because the sources' terms require the Apply link unchanged.
- `Extraction` (`models.py:20`) holds the validated LLM output. Each field and validator is explained in [llm.md](llm.md).
- `Profile` and `Board` (`settings.py`) are the parsed `config/profile.yaml` ([configuration.md](configuration.md)).

The rule-based `RawJob.seniority` (`trainee`, `junior`, `semi_senior`, `senior`, published and used for ranking slots) and the LLM's `Extraction.seniority` (`junior`, `semi_senior`, `senior`, `lead`, `desconocido`, never published) spell the middle level the same way, `semi_senior`, as the backend does. The two fields are still separate: the LLM one has `lead` and `desconocido` and no `trainee`, and the ROADMAP lists "decide which LLM fields replace the rule-based ones" as pending.

Next: [modules.md](modules.md) walks through each file.
