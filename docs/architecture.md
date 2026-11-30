# Architecture

This page follows one run of `python -m pipeline` from start to exit. Code references point to `src/pipeline/__main__.py` unless another file is named.

## Vocabulary used on this page

- **Async / await**: Python's way of waiting for slow operations (network calls) without blocking the whole program. A function declared `async def` can `await` a network call; while it waits, other `async` work runs. The pipeline fetches all its sources concurrently this way (`asyncio.gather`, `__main__.py:73-88`). It is concurrency inside one process, not several processes.
- **Rate limit**: a server's cap on how many requests a client may send in a period. Exceeding it yields HTTP status `429 Too Many Requests`.
- **Dedupe** (deduplicate): drop repeated items.
- **Pydantic model**: a Python class whose fields have types; Pydantic checks and converts data into it and raises an error if it does not fit. `RawJob` and `Extraction` are Pydantic models (`src/pipeline/models.py`).

## The run, step by step

```mermaid
flowchart TD
    START([python -m pipeline]) --> LOAD["Load Settings from env/.env<br/>and config/profile.yaml<br/>(main, _run)"]
    LOAD --> FETCH["FETCH, concurrently<br/>Get on Board, ATS boards, Himalayas"]
    FETCH --> ALLFAIL{"every category,<br/>board and Himalayas failed?"}
    ALLFAIL -- yes --> EXIT1([log 'every source failed', exit 1])
    ALLFAIL -- no --> FILTER["FILTER<br/>published in last MAX_AGE_DAYS,<br/>no exclusion phrase or word"]
    FILTER --> DEDUPE["DEDUPE<br/>(source, id) and (company, title)"]
    DEDUPE --> MODE{"RANK_BY=score<br/>and OPENROUTER_API_KEY set?"}
    MODE -- "no (date path)" --> RANKD["RANK by date<br/>slots, language quota, company cap"]
    RANKD --> KEY1{"OPENROUTER_API_KEY?"}
    KEY1 -- yes --> EXTD["EXTRACT top N only<br/>(LLM)"]
    KEY1 -- no --> OUT
    EXTD --> OUT
    MODE -- "yes (score path)" --> CUT["newest LLM_MAX_CANDIDATES"]
    CUT --> EXTS["EXTRACT every candidate<br/>(LLM)"]
    EXTS --> RANKS["RANK by score, then date<br/>same diversity rules"]
    RANKS --> OUT{"dry run?"}
    OUT -- yes --> PRINT["Print Markdown and JSON to stdout<br/>exit 0"]
    OUT -- no --> KEY2{"BACKEND_API_KEY set?"}
    KEY2 -- no --> EXIT1B([log error, exit 1])
    KEY2 -- yes --> PUB["PUBLISH<br/>POST each offer<br/>201 created, 409 duplicate"]
    PUB --> PRUNE["PRUNE<br/>list published offers,<br/>DELETE the ones their source closed"]
    PRUNE --> CODE{"every POST failed?"}
    CODE -- yes --> EXIT1C([exit 1])
    CODE -- no --> EXIT0([exit 0])
```

### 1. Load

`main()` (`__main__.py:180`) parses `--dry-run` and `--limit`, configures logging to stderr, builds `Settings()` (environment variables, then `.env`) and calls `run`. `_run` loads `config/profile.yaml` into a `Profile` (`settings.py:54`). `dry_run` is true if the flag is given **or** `DRY_RUN` is true (the default), so the safe behaviour wins (`__main__.py:190`).

### 2. Fetch

Three source modules run concurrently and each returns `(jobs, failed_count)`; they never raise for ordinary HTTP failures, they log and count (details in [sources.md](sources.md)). All offers are normalized into one shape, `RawJob`, whatever their origin. If the failure count equals the number of configured units (categories + boards + 1 if Himalayas is on), the run logs `every source failed` and exits 1 (`__main__.py:92-94`). Otherwise it continues with whatever it got.

### 3. Filter

`filters.apply` (`filters.py:23`) keeps an offer if it was published within `MAX_AGE_DAYS` and its title/location does not match a built-in exclusion phrase (`us only`, `must be located in`, `open application`, ...) nor any `exclude_words` entry from the profile.

### 4. Dedupe

`dedupe` (`dedupe.py:11`) drops an offer if an earlier one has the same `(source, external_id)` or the same normalized `(company, title)`. The first occurrence wins, and the list order is Get on Board, then ATS boards, then Himalayas, so the same job found on two sources keeps the Get on Board copy.

### 5. Rank

`rank` (`rank.py:22`) chooses the top N (see the next section for the date versus score paths).

### 6. Extract (optional, LLM)

With an OpenRouter key set, `extract` (`extract.py:133`) sends each selected offer to a language model, which returns structured fields and a Spanish summary. Without a key this step is skipped and offers keep a summary built from structured fields (for example `Semi Senior · Remoto · Python, Docker`). See [llm.md](llm.md).

### 7. Render or publish

- **Dry run**: `render.markdown` and `render.as_json` print to stdout (`__main__.py:137-141`). Nothing is sent to the backend and the backend is never read.
- **Publish**: requires `BACKEND_API_KEY` (checked here, after the extraction work, at `__main__.py:142`). `publish` POSTs each offer sequentially: `201` is `created`, `409` is `duplicate`, anything else or a connection error is `failed`.

### 8. Prune

After publishing, `prune` (`publish.py:39`) pages through every offer on the backend and deletes pipeline offers that their source no longer lists. It is wrapped in `try/except` so a pruning failure is logged and never changes the exit code (`__main__.py:163-164`). The rules, and which sources count as "completely fetched", are in [sources.md](sources.md#how-closed-offers-are-detected-prune).

### Exit codes

| Code | When |
| --- | --- |
| 0 | A dry run finished, or publishing finished with at least one POST not failing. |
| 1 | Every source failed; or publishing was requested without `BACKEND_API_KEY`; or every POST failed (`top` non-empty and `failed == len(top)`, `__main__.py:165`). |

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
    par concurrently
        P->>S: Get on Board: GET categories/{c}/jobs (pages, 2 at a time)
        P->>S: Greenhouse/Lever/Ashby: GET board JSON (4 at a time)
        P->>S: Himalayas: GET search (newest first, up to 10 pages)
    end
    S-->>P: JSON offers
    Note over P: filter, dedupe, rank (date path)
    loop each top offer (stops asking after a 429)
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
            P->>B: POST /api/v1/jobs (X-API-Key)
            B-->>P: 201 created or 409 duplicate
        end
        loop each page of 100
            P->>B: GET /api/v1/jobs?page=n&per_page=100
            B-->>P: items, pages
        end
        opt Himalayas offers
            P->>S: GET jobs/api/{id} (410 means closed)
        end
        loop each closed offer
            P->>B: DELETE /api/v1/jobs/{id} (X-API-Key)
            B-->>P: 204 (or 404 already gone)
        end
    end
    P->>L: update metadata, flush
```

Notes on the diagram: Langfuse messages are sent asynchronously in the background by the Langfuse SDK and only happen when both keys are set; all OpenRouter calls are skipped without `OPENROUTER_API_KEY`. In the score path the extract loop runs before ranking, over more offers (below).

## Date path versus score path

`RANK_BY` selects how the top N is chosen (`__main__.py:98-128`).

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
| Without `OPENROUTER_API_KEY` | works | logs a warning and falls back to the date path (`__main__.py:99-100`) |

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
        +seniority: junior|semi-senior|senior|lead|desconocido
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

- `RawJob` (`models.py:69`) is the single shape every source produces. Its field names match the backend's `JobOfferCreate`, so `job.model_dump(mode="json")` is exactly the POST body. `description` and `extraction` have `exclude=True`, so they are never serialized: the original posting text and the LLM metadata (including the score) stay on the machine. Only `summary` changes when an extraction succeeds.
- `Extraction` (`models.py:19`) holds the validated LLM output. Each field and validator is explained in [llm.md](llm.md).
- `Profile` and `Board` (`settings.py`) are the parsed `config/profile.yaml` ([configuration.md](configuration.md)).

Two seniority vocabularies exist side by side: the rule-based `RawJob.seniority` (`trainee`, `junior`, `semi_senior`, `senior`, published and used for ranking slots) and the LLM's `Extraction.seniority` (`junior`, `semi-senior`, `senior`, `lead`, `desconocido`, never published). They are not merged yet; the ROADMAP lists "decide which LLM fields replace the rule-based ones" as pending.

Next: [modules.md](modules.md) walks through each file.
