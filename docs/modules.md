# Module reference

One section per file. Line numbers refer to the repository at the time of writing. The package is installed as `pipeline` (`pyproject.toml`), imported as `pipeline.*`; `evals` is a separate top-level folder run from the repository root.

Contents: [`__main__.py`](#srcpipeline__main__py) · [`settings.py`](#srcpipelinesettingspy) · [`models.py`](#srcpipelinemodelspy) · [`http.py`](#srcpipelinehttppy) · [`sources/getonbrd.py`](#srcpipelinesourcesgetonbrdpy) · [`sources/ats.py`](#srcpipelinesourcesatspy) · [`sources/himalayas.py`](#srcpipelinesourceshimalayaspy) · [`filters.py`](#srcpipelinefilterspy) · [`dedupe.py`](#srcpipelinededupepy) · [`rank.py`](#srcpipelinerankpy) · [`tags.py`](#srcpipelinetagspy) · [`language.py`](#srcpipelinelanguagepy) · [`extract.py`](#srcpipelineextractpy) · [`tracing.py`](#srcpipelinetracingpy) · [`render.py`](#srcpipelinerenderpy) · [`publish.py`](#srcpipelinepublishpy) · [`evals/`](#evals) · [other files](#other-files)

```mermaid
flowchart TD
    M["__main__"] --> SET[settings]
    M --> SRC["sources/getonbrd, ats, himalayas"]
    M --> FIL[filters]
    M --> DED[dedupe]
    M --> RNK[rank]
    M --> EXT[extract]
    M --> REN[render]
    M --> PUB[publish]
    M --> TRC[tracing]
    SRC --> HTTP[http]
    SRC --> TAGS[tags]
    SRC --> LANG[language]
    SRC --> MOD[models]
    MOD --> LANG
    MOD --> TAGS
    EXT --> MOD
    EXT --> TRC
    EXT --> SET
    FIL --> MOD
    DED --> MOD
    RNK --> MOD
    REN --> MOD
    PUB --> MOD
    TRC --> SET
    EV["evals/*"] --> SRC
    EV --> EXT
    EV --> RNK
    EV --> FIL
```

---

## `src/pipeline/__main__.py`

**Purpose.** The entry point and the orchestrator. `python -m pipeline` executes this file; it wires every other module in order.

**Functions**

- `main(argv=None) -> int` (`:180`). Parses `--dry-run` (flag) and `--limit N`, sets logging to stderr at INFO with format `LEVEL logger: message`, silences `httpx` request lines, builds `Settings()`, computes `dry_run = flag or DRY_RUN`, and runs `asyncio.run(run(...))`. `asyncio.run` starts the event loop that executes `async` functions. Returns the exit code. `--limit` overrides `TOP_N`; note that `args.limit or settings.TOP_N` means `--limit 0` silently falls back to `TOP_N`.
- `run(settings, dry_run, limit, now=None) -> int` (`:34`). Wraps `_run` in a Langfuse `pipeline-run` span (when tracing is on), records the run counters (`dry_run`, `fetched`, `recent`, `top`, `sources_failed`) in the span metadata in a `finally` block, and always flushes the tracer so a crash still sends what was recorded. `now` can be injected by tests.
- `_run(...)` (`:61`). The flow described in [architecture.md](architecture.md). Notable details:
  - sources are fetched with `asyncio.gather` (`:73`);
  - "every source failed" compares the failure count with `len(categories) + len(boards) + bool(himalayas_seniority)` (`:92`);
  - `enrich` (`:102`) parses `LLM_FALLBACK_MODELS` (comma-separated, blanks dropped) and calls `extract`;
  - the score path sorts candidates newest first and keeps `LLM_MAX_CANDIDATES` before extraction (`:113-117`);
  - the date path extracts only `top` (`:127`);
  - the backend key is checked only when publishing (`:142`);
  - `prune` is given `open_ids(...)` plus a per-offer checker for Himalayas (`:148-161`) and any `httpx.HTTPError`, `KeyError`, `TypeError` or `ValueError` from it is logged, not raised (`:163`).
- `open_ids(jobs, getonbrd_complete, complete_ats) -> dict[str, set[str]]` (`:168`). For each source considered *complete* this run, the set of offer ids it listed. A source whose listing is empty is dropped, because an empty list looks like an outage and must not delete everything.

**Called by**: the Python interpreter (`python -m pipeline`), the console script `pipeline` declared in `pyproject.toml` (`pipeline.__main__:main`), and tests (`tests/test_run.py`).

---

## `src/pipeline/settings.py`

**Purpose.** Typed configuration. Environment configuration (`Settings`) and the community profile (`Profile`).

- `ROOT` (`:8`): the repository root, computed as two directories above this file (`parents[2]`). `PROFILE_PATH` defaults to `ROOT/config/profile.yaml`. In the Docker image this resolves to `/app/config/profile.yaml`, because the project is installed in editable layout under `/app/src` (**Unverified**: the editable install is uv's default for `uv sync`; CI's offline Docker step would catch a wrong path because it needs the profile to load).
- `Settings(BaseSettings)` (`:12`). A `pydantic-settings` class: each field is read from the environment variable of the same name, then from a `.env` file in the current directory, then the default. `extra="ignore"` lets unrelated variables exist. Types are enforced: `DRY_RUN` accepts `true/false/1/0`; `RANK_BY` must be `date` or `score` (anything else raises at start-up). Field-by-field table in [configuration.md](configuration.md).
- `Board` (`:32`): `{ats, slug, company}`. `ats` is restricted to `greenhouse`, `lever`, `ashby`.
- `Profile` (`:40`): the parsed YAML; defaults make most keys optional, but `getonbrd_categories` is required.
- `load_profile(path) -> Profile` (`:54`): `yaml.safe_load` of the file, validated by Pydantic. `safe_load` refuses to construct arbitrary Python objects, which is why it is used.

**Called by**: `__main__`, `tracing` (imports `DEFAULT_LANGFUSE_HOST`), `extract` (`Profile`), `sources/ats` (`Board`), `evals/*`, tests.

---

## `src/pipeline/models.py`

**Purpose.** The two data shapes everything else shares.

- Constants (`:10-16`): `Language = "es" | "en"`, `Modality = "remote" | "hybrid" | "onsite"`, summary length bounds `MIN_CHARS=80`, `MAX_CHARS=600`, and the regexes `_THINK` (strips `<think>...</think>` reasoning blocks some models emit), `_SAFETY` (detects an answer that starts with `safe`, `unsafe` or `is_safe`), `_NUMBERS` (digit groups such as `3.000` or `4,500`).
- `Extraction` (`:19`): the validated LLM answer. Fields and the three validators (`normalize_stack` `:33`, `salary_has_evidence` `:42`, `usable` `:54`) are explained in [llm.md](llm.md). `score` uses `Field(ge=0, le=10, strict=True)`: an integer from 0 to 10, and `7.0` or `"7"` are rejected rather than converted.
- `RawJob` (`:69`): one offer from any source. Field names mirror the backend's `JobOfferCreate`. `description` and `extraction` are `exclude=True`, meaning `model_dump` skips them, so they are never published. `seniority` is the rule-based value (`tags.Seniority`) and `stack` the rule-based technology list.

**Called by**: every module. `models` imports `language` and `tags` only.

---

## `src/pipeline/http.py`

**Purpose.** One shared HTTP client configuration and one retrying "GET and parse JSON" helper, so every source behaves the same under network trouble.

- `USER_AGENT` (`:11`): identifies the program to the servers it calls. It contains a GitHub URL; whether that repository is public is **Unverified**.
- `TIMEOUT` (`:12`): 15 s overall, 5 s to connect.
- `make_client()` (`:21`): an `httpx.AsyncClient` with that header and timeout. Used as `async with make_client() as client:` so connections are closed at the end.
- `_retryable(exc)` (`:15`): true for HTTP 429, HTTP >= 500 and transport errors (connection, timeout). False for other 4xx and for JSON errors.
- `get_json(client, url, params, headers=None)` (`:31`): `GET`, `raise_for_status()`, `res.json()`. Decorated with `tenacity.retry`: up to **3 attempts**, exponential wait (`multiplier=1`, max 10 s), then re-raises the original error (`reraise=True`). *Exponential backoff* means waiting longer after each failure so a struggling server is not hammered.

**Edge cases.** A `200` whose body is not JSON raises `json.JSONDecodeError` (a `ValueError`), which is not retried. A `410` from Himalayas is a normal answer for `is_closed` and is not retried either (4xx). `Retry-After` headers are ignored. `publish`/`prune` use `client.post/get/delete` directly and do **not** go through this retry.

**Called by**: the three source modules.

---

## `src/pipeline/sources/getonbrd.py`

**Purpose.** Fetch and normalize [Get on Board](https://www.getonbrd.com) offers. Details of the API are in [sources.md](sources.md#get-on-board).

- `BASE_URL`, `SOURCE = "getonbrd"`, `MAX_PAGES = 5` (`:21-23`), `_MODALITY` mapping (`:24`): `fully_remote` and `remote_local` become `remote`, `hybrid` stays, `no_remote` becomes `onsite`.
- `_salary(attrs)` (`:33`): `"USD low-high/mes"` or `"USD x/mes"` from `min_salary`/`max_salary`, else `None`. It assumes USD and monthly.
- `_location(attrs, modality)` (`:42`): the listed countries without the pseudo-country `Remote`, else `Remoto` / `Sin especificar`.
- `_summary(attrs, modality)` (`:49`): the *phase 1* summary: Get on Board's seniority name, a Spanish modality word and up to 6 tag names, joined with `·`. Built from structured fields so it never copies the posting.
- `parse(item) -> RawJob | None` (`:62`): returns `None` when the modality is unknown or the company is missing. Strips HTML tags from the description with a regex (`_TAG`), detects the language **from the text** (the `lang` field is unreliable: a Spanish posting can come back as `en`), takes seniority from Get on Board's own level first then the title (`:85`), and the stack from title, description and tags.
- `fetch_category(client, category, country_code) -> (jobs, complete)` (`:91`): reads pages 1..5 (100 per page), `expand` asks the API to inline company, seniority and tags. A malformed offer (`KeyError`, `TypeError`, `ValueError`) is logged and skipped. `complete` is true when the last page read was the final one according to `meta.total_pages`.
- `fetch(client, categories, country_code, concurrency=2) -> (jobs, failed)` (`:120`): runs categories with at most 2 in flight (a `Semaphore`), catches `httpx.HTTPError` per category (logged, counted as failed). A category with more than 5 pages keeps what was read but counts as failed, so prune cannot treat unread pages as closed.

**Edge cases.** Only `httpx.HTTPError` is caught per category: a `200` response whose body is not JSON, or JSON that is not an object, raises out of `asyncio.gather` and ends the run (the other two sources also catch `ValueError`).

**Called by**: `__main__`, `evals/build_dataset`, tests. `SOURCE` is used by `open_ids`.

---

## `src/pipeline/sources/ats.py`

**Purpose.** Greenhouse, Lever and Ashby company boards through one module with three parsers. See [sources.md](sources.md#greenhouse-lever-and-ashby).

- `URLS` (`:25`): the endpoint and fixed query per ATS.
- `_OPEN` / `is_open_to_argentina(location)` (`:33-51`): a case-insensitive regex over the location text matching `argentin`, `buenos aires`, `córdoba`, `rosario`, `latam`, `latin america`, `south america`, `worldwide`, `global`, `anywhere`, `americas`, `AMER`.
- `_modality_from_text(text)` (`:54`): hybrid if the text says hybrid/híbrido, else remote if it says remote/remoto, else onsite.
- `_job(...)` (`:62`): builds the `RawJob`. Truncates `location` to 150 characters (the backend column size) and drops a salary longer than 100 characters. Summary is `Remoto · <team>` style. Language is detected from title plus text; seniority from the **title only** (`seniority_of(title)`); stack from title and text.
- `_greenhouse`, `_lever`, `_ashby` (`:94`, `:113`, `:135`): map each API's fields to `_job` arguments after the location gate. Lever also accepts `country == "AR"`. Ashby builds the location from the primary and secondary locations and takes the salary summary from `compensation.compensationTierSummary`.
- `parse(ats, item, company)` (`:161`): dispatches through `_PARSERS`.
- `is_tech(title, keywords)` (`:166`): true if any keyword starts a word in the title (`\b` + keyword, case-insensitive). So `engineer` matches `Software Engineer` and `data` matches `Database Admin`, but `ui` does not match `Build`.
- `fetch_board(client, board, keywords)` (`:170`): one `get_json`, then parse, location gate and tech-title gate. Lever returns a bare list; the other two wrap offers in a `jobs` key.
- `fetch(client, boards, keywords, concurrency=4) -> (jobs, failed)` (`:188`): 4 boards at a time; a board that raises `httpx.HTTPError`, `ValueError` or `AttributeError` is logged and counted failed.

**Called by**: `__main__`, `evals/build_dataset`. `himalayas` imports `MAX_LOCATION`, `MAX_SALARY` and `is_tech` from here.

---

## `src/pipeline/sources/himalayas.py`

**Purpose.** Fetch [Himalayas](https://himalayas.app/api) remote offers at the configured seniority levels, and check one offer at a time for closure. See [sources.md](sources.md#himalayas).

- Constants (`:22-37`): `SEARCH_URL`, `JOB_URL`, `GUID_PREFIX`, `MAX_PAGES = 10`, `MAX_EXTERNAL_ID = 200`, `_LEVEL` (Himalayas level to rule-based seniority: Entry-level to `junior`, Mid-level to `semi_senior`, Senior/Manager/Director/Executive to `senior`), `_ORDER`, `_PERIOD` (salary period words in Spanish).
- `_auth(api_key)` (`:41`): `{"Authorization": "Bearer <key>"}` or nothing.
- `_seniority(item)` (`:45`): takes the **lowest** of Himalayas' levels; promotes junior to `trainee` for `employmentType == "Intern"` or a title that says trainee/intern; falls back to title rules when there are no levels.
- `_location(countries)` (`:55`): all names when three or fewer, otherwise the hard-coded text `Argentina y N países más`; empty means `Remoto (todo el mundo)`.
- `_salary(item)` (`:63`): `"<currency> low-high/<period>"`, or `None` when currency or amounts are missing or the text is over 100 characters.
- `parse(item)` (`:73`): drops `Volunteer` offers and ids longer than 200 characters. `external_id` is the `guid` without `https://himalayas.app/`, for example `companies/acme/jobs/backend-dev`. `modality` is always `remote`. `url` is `applicationLink` unchanged (a term of use). Language is detected from title plus `excerpt` only.
- `fetch(client, seniority, country_code, keywords, since, api_key) -> (jobs, failed)` (`:100`): empty `seniority` returns `([], 0)` (source off). Pages newest first, up to 10; stops at the first empty page or the first page containing an offer older than `since` (`:138`). Any HTTP/parse failure anywhere returns `([], 1)`: the whole source counts as one failed unit, and offers already read are discarded.
- `is_closed(client, external_id, api_key) -> bool` (`:146`): `GET JOB_URL.format(id)`; `410` means closed (`True`), success means open (`False`), any other error is re-raised so the caller keeps the offer.

---

## `src/pipeline/filters.py`

**Purpose.** Remove offers that are too old or explicitly not for the audience.

- `_EXCLUDE` (`:8`): regex of phrases (`us only`, `usa only`, `remote - us`, `us remote`, `must be located in`, `solo chile`, `open application`) with word boundaries, matched against title plus location. A "second line of defence", because the sources already filter by country.
- `is_recent(job, now, max_age_days)` (`:14`): `now - published_at <= max_age_days` days.
- `is_allowed(job, exclude_words)` (`:18`): no `_EXCLUDE` match, and no profile word contained (substring, lower-case) in `"title location"`.
- `apply(jobs, now, max_age_days, exclude_words)` (`:23`).

**Edge case.** Profile words match as substrings, so `sales` also excludes `wholesale`.

---

## `src/pipeline/dedupe.py`

**Purpose.** Remove duplicates, keeping the first occurrence.

- `_norm(text)` (`:6`): Unicode NFKD decomposition, drop non-ASCII, lower-case, collapse spaces. So `Ingeniería ` and `ingenieria` compare equal.
- `dedupe(jobs)` (`:11`): skips an offer whose `(source, external_id)` or `(norm(company), norm(title))` was already seen. The order of the input list therefore decides which copy survives: Get on Board, then ATS boards, then Himalayas (`__main__.py:89`).

---

## `src/pipeline/rank.py`

**Purpose.** Choose the top N from the candidates, with rules that protect balance.

- `is_early_career(job)` (`:7`): `seniority in {trainee, junior, semi_senior}`.
- `_cap_per_company(jobs, limit)` (`:12`): keeps at most `limit` offers per company (case-insensitive), in the incoming order.
- `rank(jobs, top_n, quota, early_career_slots=0, max_per_company=None, *, by_score=False)` (`:22`):
  1. `order(job)` is the sort key: with `by_score`, `(has extraction, score, published_at)` sorted descending, so scored offers lead, higher scores first, newer first on ties; without, only the date matters (`:39-43`).
  2. Apply the company cap to the sorted list (`eligible`).
  3. Take up to `early_career_slots` early-career offers (but never more than `top_n`).
  4. For each language in `quota`, add offers of that language up to its quota, counting the early-career ones already picked.
  5. Cut to `top_n`, then fill with any remaining eligible offers, and finally with offers removed by the company cap if the list is still short (`:53`).
  6. Sort the result with the same key.
- This is the only ranking code: the evaluation metrics call it too (`evals/metrics.py`), so measured precision reflects production behaviour.

---

## `src/pipeline/tags.py`

**Purpose.** Rule-based seniority and technology detection with regular expressions, no AI.

- `Seniority` (`:6`): `trainee | junior | semi_senior | senior`.
- `_SENIORITY` (`:9`): patterns tried **in order**, so the lowest named level wins ("Junior/Semi-Senior" is junior). Trainee covers `trainee`, `intern`, `pasante`, `sin experiencia`, `graduate`, `entry-level`; senior covers `senior`, `sr`, `staff`, `principal`, `lead`, `expert`, `head of`.
- `seniority_of(*texts)` (`:28`): the first text that names a level decides. Callers pass the structured field first, then the title.
- `_tech(pattern, case_sensitive)` (`:37`): wraps a name with look-around guards so only whole names match: `Java` is not found in `JavaScript`, `SQL` not in `PostgreSQL`, `C` not in `C++`.
- `_STACK` (`:43`): the ordered catalogue of about 50 technologies (languages, frameworks, databases, cloud, data, testing). Names that are ordinary English words (`React`, `Spring`, `Swift`, `Rust`, `Spark`, `Snowflake`) are matched case-sensitively; `Go` and `C` are only searched in the title and tags (third tuple element `True`), because `go live` and `plan C` are common text.
- `stack_of(title, text, tags)` (`:102`): technologies found, in catalogue order, capped at `MAX_STACK = 20` (the backend rejects longer lists).

---

## `src/pipeline/language.py`

**Purpose.** Decide whether a text is Spanish or English.

- `_ES` and `_EN`: small sets of frequent function words (`de`, `la`, `para`... versus `the`, `and`, `with`...). Tech terms are English in both languages, so they carry no signal.
- `detect_language(text)` (`:47`): lowers the text, finds words made of letters including `áéíóúñü`, counts hits in each set; returns `"es"` only if Spanish hits are **strictly greater**, so ties (including empty text) go to English.
- Used to label every offer, and by the `Extraction` validator to reject a "Spanish" summary that is not Spanish.

---

## `src/pipeline/extract.py`

**Purpose.** The LLM step. Full design in [llm.md](llm.md).

- Constants (`:28-50`): `BASE_URL` of OpenRouter, `VALIDATION_RETRIES = 2` (3 attempts), `MAX_INPUT_CHARS = 6000`, `TIMEOUT = 60`, `ENGLISH_NOTE`, and `PROMPT` (the system message, in Spanish).
- `make_client(api_key, http_client=None, *, tracer=None)` (`:53`): an `openai.AsyncOpenAI` pointed at OpenRouter with `max_retries=0`, optionally instrumented for tracing, wrapped by `instructor.from_openai(..., mode=TOOLS)`. `http_client` exists so tests can inject a fake transport.
- `RateLimited` (`:71`): internal signal for HTTP 429.
- `_record_failure(span, reason)` (`:75`): writes `{"reason": ...}` to the offer's span.
- `extraction_of(client, job, model, fallbacks, prompt, span=None) -> Extraction | None` (`:81`): one validated extraction or `None`. Sends the system prompt plus the offer fields and the description truncated to 6000 characters, passes `context={"title", "description"}` to the validators, and `extra_body={"models": fallbacks}` when fallbacks exist. Maps `InstructorRetryException` (all attempts failed) to `None` or, if the underlying cause was a 429, to `RateLimited`; `openai.RateLimitError` to `RateLimited`; any other `openai.OpenAIError` to `None`.
- `build_prompt(profile)` (`:126`): the prompt plus the JSON of `country_code`, `language_quota`, `early_career_slots` from the profile, so the score reflects the community's priorities.
- `extract(jobs, api_key, model, fallbacks, profile, *, tracer=None) -> list[RawJob]` (`:133`): processes jobs **sequentially**, in order. Per job it opens an `extract` span, skips with a recorded reason if a rate limit was already hit or the description is empty, calls `extraction_of`, records the output and the `llm_score`, and returns a copy with `summary` replaced by `resumen_es` (plus `ENGLISH_NOTE` for English offers) and `extraction` attached. Order and every rule-based field are unchanged.

**Edge case.** The `AsyncOpenAI` client created in `extract` is not explicitly closed (the evals runner does close its own).

---

## `src/pipeline/tracing.py`

**Purpose.** Optional Langfuse tracing that can never break a run. See [observability.md](observability.md).

- `best_effort(operation)` (`:24`): context manager that swallows any exception from a tracing call and logs `Langfuse could not <operation> (<ExceptionType>)` at WARNING.
- `make_tracer(settings)` (`:32`): `None` unless both keys are set; imports `langfuse` lazily inside `best_effort`, so a broken install does not stop the pipeline; uses `LANGFUSE_HOST` or the cloud default.
- `observation(start)` (`:46`): context manager that starts an observation from a callable (or yields `None` when tracing is off), marks it `ERROR` with the exception type if the body raises, re-raises, and always closes it. This is the single place where "tracing off" and "tracing failed" collapse into the same `None` path.
- `trace_completions(llm, tracer)` (`:67`): replaces `llm.chat.completions.create` on this one client with a wrapper that records an `openrouter-completion` *generation* (model, messages, output, token usage). It is a deliberate alternative to Langfuse's OpenAI drop-in, which patches the library for the entire process.

---

## `src/pipeline/render.py`

**Purpose.** Dry-run output.

- `markdown(jobs)` (`:6`): `# Top N job offers` and a numbered list: title, company, location, modality, language, salary, date, summary, URL; when extraction exists, a line with `LLM score`, `motivo_score`, `ingles`, `remoto_latam`, `salario`, `seniority`, `stack` (`:14-22`).
- `as_json(jobs)` (`:26`): the exact payload that would be published (`model_dump(mode="json")`, so no description, no extraction), `ensure_ascii=False` so accents stay readable, indented.

`__main__` prints Markdown, a blank line, then the JSON, to **stdout**; all logs go to **stderr**, so the output can be piped.

---

## `src/pipeline/publish.py`

**Purpose.** The only module that talks to the backend.

- `publish(client, base_url, api_key, jobs) -> Counter` (`:13`): sequential `POST {base_url}/api/v1/jobs` with `X-API-Key`. Counts `created` (201), `duplicate` (409), `failed` (any other status, logged with the first 200 characters of the body; or `httpx.HTTPError`). A trailing `/` in `base_url` is tolerated.
- `prune(client, base_url, api_key, open_ids, closed_checks=None) -> Counter` (`:39`): pages `GET /api/v1/jobs` (`per_page=100`) until `page >= pages`; for each published offer:
  - if a `closed_checks[source]` function exists (Himalayas), it decides: `True` deletes, `False` keeps, an `HTTPError` or `ValueError` keeps and counts `unchecked`;
  - otherwise it deletes only when the source is in `open_ids` and the offer's id is not in that source's set (`:76-78`); sources not in `open_ids` (failed, empty or not configured) are never touched, and `manual` offers have no entry and so are never touched.
  - deletion treats `204` and `404` as `deleted`; anything else is `failed`.
  - `GET` errors (`raise_for_status`) propagate to `__main__`, which logs them.

---

## `evals/`

Run from the repository root: `uv run python -m evals.<module>`. Not part of the Docker image (`.dockerignore` keeps `tests/`; `evals/` is not copied by the `Dockerfile`). Concepts and metrics: [evaluation.md](evaluation.md).

### `evals/dataset.py`

The JSON Lines formats. *JSONL* is one JSON object per line.

- `DATASET = evals/dataset.jsonl`, `RESULTS = evals/results/` (`:11-12`).
- `Labels` (`:15`): `seniority`, `stack`, `remoto_latam`, `salario`, `ingles`, `relevant`; defaults mean "unknown".
- `DatasetRow` (`:24`): `id`, `job` (a `RawJob`), `labels`, `reviewed`. Its serializer re-adds `description` to the job (`:30-32`) because `RawJob` normally excludes it. A model validator rejects `reviewed: true` while `labels.relevant` is `None` (`:34-38`).
- `Prediction` (`:41`): `id` and the raw `extraction` dict.
- `job_id(job)` (`:47`): `"<source>:<external_id>"`.
- `read_jsonl(path, row_type)` (`:51`), `write_dataset(path, rows)` (`:56`): the write goes to a temporary file in the same folder and replaces the target only when complete, so an interrupted rebuild cannot truncate your hand-made labels.

### `evals/build_dataset.py`

Builds a draft snapshot **without calling an LLM**.

- `draft(job)` (`:19`): rule-based seniority mapped to the label vocabulary (`trainee` and `junior` to `junior`, `semi_senior` to `semi-senior`, unknown to `desconocido`), stack and salary copied from the rules.
- `merge(previous, fresh)` (`:33`): fresh drafts, then every previously **reviewed** row overrides or is kept, even if not sampled again. Unreviewed previous rows are replaced or dropped.
- `interleave`, `sample(jobs, limit)` (`:39-52`): newest first, grouped by source then language, then round-robin across groups so the sample is spread instead of dominated by one source.
- `build(settings, limit, path=DATASET, *, now=None)` (`:55`): fetches all sources like `_run`, raises `ValueError` if every configured source failed ("the dataset was not changed"), applies `filters` and `dedupe`, samples, merges, writes.
- `main()` (`:89`): `--limit` (default 80, must be positive); prints how many rows and how many reviewed.

### `evals/run_evals.py`

Runs one model over the reviewed rows and reports metrics.

- `model_filename(model)` (`:17`): a safe file name plus a 12-character SHA-256 prefix of the model id, so ids that sanitize to the same text never share a cache.
- `run(settings, model, dataset_path, results_dir, *, include_unreviewed=False, limit=None)` (`:23`): selects rows (reviewed only unless the flag is set; `limit` applies after selection), loads cached predictions from `<results>/<name>.jsonl`, and for rows without one calls `extract.extraction_of` with **no fallbacks** (so results belong to the requested id). Each successful prediction is appended and flushed immediately. A rate limit stops the loop (`rate_limited: true`); a failed extraction is counted in `failed_ids` and is not cached, so a rerun retries it. Writes `<name>.metrics.json`. Requires `OPENROUTER_API_KEY` only if there is something to predict.
- `main()` (`:78`): `--model` (default `LLM_MODEL`), `--limit`, `--include-unreviewed`; prints the report; missing dataset or missing key exit with a message.

### `evals/metrics.py`

Pure functions (no I/O, no network).

- `ratio(n, d)` (`:23`): division that returns `None` when the denominator is zero, so "not measurable" is never confused with 0.
- `evaluate(rows, predictions, profile, *, failed_ids=None) -> Metrics` (`:27`): the report. Worked examples of every metric are in [evaluation.md](evaluation.md#the-metrics).

### `evals/review.py` and `evals/review.html`

A local web page to review labels (see [evaluation.md](evaluation.md#proposed-labels-and-the-review-page)). Standard library only (`http.server`), bound to 127.0.0.1.

- `load(dataset, proposals)`: every dataset row plus its proposal from `evals/proposals.jsonl` (or `None`), and the progress counts.
- `save(dataset, row_id, labels)`: validates `labels` with `Labels`, rebuilds the row as `DatasetRow(..., reviewed=True)` (which requires `relevant`), and rewrites the file with `write_dataset`. Unknown ids raise `KeyError`; invalid labels raise a pydantic `ValidationError`. A lock serializes saves because each one rewrites the whole file.
- `make_handler(dataset, proposals)`: `GET /` serves `review.html`, `GET /api/rows` returns `load(...)`, `POST /api/rows` with `{"id", "labels"}` calls `save` and answers 400 with the validation message on bad input.
- `review.html`: one page, no build step; it shows the saved labels for reviewed rows and the proposal otherwise, highlights fields that differ from the rule-based draft, and supports keyboard shortcuts.

### `evals/proposals.jsonl`

Proposed labels with evidence quotes, one line per dataset id. Read only by the review page; metrics never read it.

### `evals/dataset.jsonl` and `evals/results/`

`dataset.jsonl` is tracked in git; `/evals/results/` is git-ignored (`.gitignore`).

---

## Other files

| File | Role |
| --- | --- |
| `config/profile.yaml` | The community profile ([configuration.md](configuration.md#profile-keys)). |
| `pyproject.toml` | Metadata, dependencies, `pipeline` console script, ruff, pyright and pytest settings. Requires Python 3.12 or newer. Build backend `uv_build`. |
| `uv.lock` | Exact versions of every dependency, committed so builds are reproducible. CI and Docker install with `--locked`. |
| `.python-version` | `3.12`, picked by uv. |
| `Dockerfile` | Two-stage image: a build stage with uv installs locked runtime dependencies; the runtime stage copies `/app`, adds `config/`, runs as non-root user `app` (uid 1000) and executes `python -m pipeline`. |
| `.dockerignore` | Keeps `.venv`, `.git`, `.env`, `tests/` and caches out of the image. |
| `.github/workflows/ci.yml` | CI: `checks` (ruff, ruff format, pyright, pytest) and `docker` (build and an offline start). See [operations.md](operations.md#ci). |
| `.env.example` | Template of environment variables. The real `.env` is git-ignored and never baked into the image. |
| `tests/` | Offline tests, see below. |
| `ROADMAP.md`, `README.md` | Status and operator guide. |

### Tests

Every test runs **without network** and without a real model:

- HTTP via `httpx` is mocked with `respx`, which intercepts `httpx` requests and returns canned responses (`tests/conftest.py`, most test files). Recorded real responses live in `tests/fixtures/` (one per source).
- The OpenAI SDK in this lock file runs on `httpx2`, a different package that `respx` does not patch, so `tests/test_extract.py` injects an `httpx2.MockTransport` through `make_client(http_client=...)` (`FakeLLM`, fixture `llm`).
- `tests/conftest.py` removes the retry wait so retries are instant, builds `Settings` with `_env_file=None` (never reads a developer's `.env`), and fixes `NOW` one hour after the newest offer in the Get on Board fixture.
- Langfuse is replaced with `unittest.mock` objects (`trace_client` in `test_extract.py`).

| File | Covers |
| --- | --- |
| `test_getonbrd.py`, `test_ats.py`, `test_himalayas.py` | Normalization against fixtures, pagination, failing categories/boards, malformed offers, Himalayas stop rule and closed check. |
| `test_selection.py`, `test_tags.py` | Language detection, filters, dedupe, ranking rules (slots, quotas, cap, score), seniority and stack rules. |
| `test_extract.py` | Validation retries, rate limit, fallbacks body, summary rules, salary rule, tracing on/off and failure isolation. |
| `test_run.py`, `test_prune.py` | End-to-end `run` with mocked sources and backend: dry run, publish, 409, exit codes, score path, prune rules. |
| `test_evals.py` | Metrics, dataset draft/merge/sample, runner resume and rate limit. |

No dedicated test of `http.get_json`'s retry policy (attempt count, which statuses retry) or of `settings.load_profile` was found; they are exercised indirectly.
