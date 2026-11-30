# Module reference

One section per file. Line numbers refer to the repository at the time of writing. The package is installed as `pipeline` (`pyproject.toml`), imported as `pipeline.*`; `evals` is a separate top-level folder run from the repository root.

Contents: [`__main__.py`](#srcpipeline__main__py) · [`settings.py`](#srcpipelinesettingspy) · [`models.py`](#srcpipelinemodelspy) · [`http.py`](#srcpipelinehttppy) · [`fetch.py`](#srcpipelinefetchpy) · [`sources/getonbrd.py`](#srcpipelinesourcesgetonbrdpy) · [`sources/ats.py`](#srcpipelinesourcesatspy) · [`sources/himalayas.py`](#srcpipelinesourceshimalayaspy) · [`sources/common.py`](#srcpipelinesourcescommonpy) · [`filters.py`](#srcpipelinefilterspy) · [`dedupe.py`](#srcpipelinededupepy) · [`rank.py`](#srcpipelinerankpy) · [`tags.py`](#srcpipelinetagspy) · [`language.py`](#srcpipelinelanguagepy) · [`extract.py`](#srcpipelineextractpy) · [`tracing.py`](#srcpipelinetracingpy) · [`render.py`](#srcpipelinerenderpy) · [`publish.py`](#srcpipelinepublishpy) · [`evals/`](#evals) · [other files](#other-files)

```mermaid
flowchart TD
    M["__main__"] --> SET[settings]
    M --> FET[fetch]
    FET --> SRC["sources/getonbrd, ats, himalayas"]
    M --> FIL[filters]
    M --> DED[dedupe]
    M --> RNK[rank]
    M --> EXT[extract]
    M --> REN[render]
    M --> PUB[publish]
    M --> TRC[tracing]
    SRC --> HTTP[http]
    SRC --> COM["sources/common"]
    COM --> MOD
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
    PUB --> HTTP
    TRC --> SET
    EV["evals/*"] --> FET
    EV --> EXT
    EV --> RNK
    EV --> FIL
```

---

## `src/pipeline/__main__.py`

**Purpose.** The entry point and the orchestrator. `python -m pipeline` executes this file; it wires every other module in order.

**Functions**

- `main(argv=None) -> int` (`:201`). Parses `--dry-run` (flag) and `--limit N`, sets logging to stderr at INFO with format `LEVEL logger: message`, silences `httpx` request lines, builds `Settings()`, computes `dry_run = flag or DRY_RUN`, and runs `asyncio.run(run(...))`. `asyncio.run` starts the event loop that executes `async` functions. Returns the exit code. `--limit` overrides `TOP_N` (`:213`) and goes through `positive_int` (`:194`), so `--limit 0` or a negative value is rejected by argparse with exit code 2 instead of silently meaning `TOP_N`.
- `positive_int(text) -> int` (`:194`). The `argparse` type of `--limit`: an integer of at least 1, else `ArgumentTypeError("must be a positive integer")`.
- `KNOWN_ATS` (`:34`). The three ATS names (`greenhouse`, `lever`, `ashby`), read from the `Board.ats` type so a new ATS added there is covered automatically; used to find ATS types whose boards were all removed from the profile.
- `run(settings, dry_run, limit, now=None) -> int` (`:37`). Wraps `_run` in a Langfuse `pipeline-run` span (when tracing is on), records the run counters (`dry_run`, `fetched`, `recent`, `top`, `sources_failed`) in the span metadata in a `finally` block, and always flushes the tracer so a crash still sends what was recorded. `now` can be injected by tests.
- `_run(...)` (`:64`). The flow described in [architecture.md](architecture.md). Notable details:
  - the backend key is checked first, before the profile is loaded or anything is fetched, and only when publishing (`:72-74`);
  - sources are fetched with `fetch_all` (`:79`, see [`fetch.py`](#srcpipelinefetchpy));
  - "every source failed" compares the failure count with `fetched.configured`, the number of categories, boards and Himalayas (`:82`);
  - when publishing, `list_published` reads the backend once (`:92-98`); a failure is logged as a warning and leaves `published = None`;
  - `enrich` (`:100`) drops offers already on the backend from the extraction batch (`:101-104`), parses `LLM_FALLBACK_MODELS` (comma-separated, blanks dropped), calls `extract` on the rest and merges the results back in the original order (`:114-115`);
  - the score path sorts candidates newest first and keeps `LLM_MAX_CANDIDATES` before extraction (`:117-121`);
  - the date path extracts only `top` (`:131-132`);
  - `prune` is given the published list, `open_ids(...)`, a per-offer checker for Himalayas and `settings.PRUNE_MAX_SHARE` (`:148-169`). If `published is None` the call raises a `ValueError` first (`:149-150`). Any `httpx.HTTPError`, `KeyError`, `TypeError` or `ValueError` from the block is logged, not raised (`:171-172`).
- `open_ids(jobs, getonbrd_complete, complete_ats, removed_ats=frozenset()) -> dict[str, set[str]]` (`:176`). For each source considered *complete* this run, the set of offer ids it listed. A source whose listing is empty is dropped, because an empty list looks like an outage and must not delete everything. Caveat: the emptiness check is per ATS type, not per board, so one board answering `jobs: []` while another board of the same type lists offers has its offers deleted (capped by the guard). The exception is `removed_ats`: ATS types with no board left in the profile (`KNOWN_ATS` minus the configured ones, `:160`) are returned with an **empty** set, because there the empty list is deliberate, so all their published offers count as closed (`:191`). The prune guard still limits how many of them one run deletes.

**Called by**: the Python interpreter (`python -m pipeline`), the console script `pipeline` declared in `pyproject.toml` (`pipeline.__main__:main`), and tests (`tests/test_run.py`).

---

## `src/pipeline/settings.py`

**Purpose.** Typed configuration. Environment configuration (`Settings`) and the community profile (`Profile`).

- `ROOT` (`:8`): the repository root, computed as two directories above this file (`parents[2]`). `PROFILE_PATH` defaults to `ROOT/config/profile.yaml`. In the Docker image this resolves to `/app/config/profile.yaml`, because the project is installed in editable layout under `/app/src` (**Unverified**: the editable install is uv's default for `uv sync`; CI's offline Docker step would catch a wrong path because it needs the profile to load).
- `Settings(BaseSettings)` (`:12`). A `pydantic-settings` class: each field is read from the environment variable of the same name, then from a `.env` file in the current directory, then the default. `extra="ignore"` lets unrelated variables exist. Types and ranges are enforced: `DRY_RUN` accepts `true/false/1/0`; `RANK_BY` must be `date` or `score`; `TOP_N`, `MAX_AGE_DAYS` and `LLM_MAX_CANDIDATES` must be at least 1 (`Field(ge=1)`, `:16,17,24`); `PRUNE_MAX_SHARE` must be above 0 and at most 1 (`Field(gt=0, le=1)`, `:21`). A value outside these raises a validation error at start-up. Field-by-field table in [configuration.md](configuration.md).
- `Board` (`:33`): `{ats, slug, company}`. `ats` is restricted to `greenhouse`, `lever`, `ashby`.
- `Profile` (`:41`): the parsed YAML; defaults make most keys optional, but `getonbrd_categories` is required.
- `load_profile(path) -> Profile` (`:55`): `yaml.safe_load` of the file, validated by Pydantic. `safe_load` refuses to construct arbitrary Python objects, which is why it is used.

**Called by**: `__main__`, `tracing` (imports `DEFAULT_LANGFUSE_HOST`), `extract` (`Profile`), `sources/ats` (`Board`), `evals/*`, tests.

---

## `src/pipeline/models.py`

**Purpose.** The two data shapes everything else shares.

- Constants (`:10-17`): `Language = "es" | "en"`, `Modality = "remote" | "hybrid" | "onsite"`, summary length bounds `MIN_CHARS=80`, `MAX_CHARS=600`, the regexes `_THINK` (strips `<think>...</think>` reasoning blocks some models emit), `_SAFETY` (detects an answer that starts with `safe`, `unsafe` or `is_safe`), `_NUMBERS` (digit groups such as `3.000` or `4,500`), and `_LIMITS` (`:16`), the backend's column sizes for `title` (200) and `company` (150).
- `Extraction` (`:20`): the validated LLM answer. Fields and the three validators (`normalize_stack` `:36`, `salary_has_evidence` `:45`, `usable` `:57`) are explained in [llm.md](llm.md). `score` uses `Field(ge=0, le=10, strict=True)`: an integer from 0 to 10, and `7.0` or `"7"` are rejected rather than converted. `seniority` uses `semi_senior`, the same spelling as the rule-based value and the backend.
- `RawJob` (`:70`): one offer from any source. Field names mirror the backend's `JobOfferCreate`. `description` and `extraction` are `exclude=True`, meaning `model_dump` skips them, so they are never published. `seniority` is the rule-based value (`tags.Seniority`) and `stack` the rule-based technology list. Backend limits are enforced here, once, for every source:
  - `title` and `company` longer than 200 and 150 characters are cut so the result has exactly the limit, ending in `…` (`fit_backend_limit`, `:87-91`), instead of earning a `422` from the backend;
  - `url` has `max_length=500` (`:82`). A longer one raises a `ValidationError` (a `ValueError`), and the source's per-offer `except` logs and skips that offer. It is not cut because the sources require the Apply link unchanged.

**Called by**: every module. `models` imports `language` (`is_english`) and `tags` only.

---

## `src/pipeline/http.py`

**Purpose.** One shared HTTP client configuration, one retry policy, and the two helpers built on it ("GET and parse JSON" for sources, "send a request" for the backend), so everything behaves the same under network trouble.

- `USER_AGENT` (`:11`): identifies the program to the servers it calls. It links to the project repository, https://github.com/ShareIT-Community/share-it-jobs-pipeline, so the owners of an API can see who is calling.
- `TIMEOUT` (`:12`): 15 s overall, 5 s to connect.
- `make_client()` (`:25`): an `httpx.AsyncClient` with that header and timeout. Used as `async with make_client() as client:` so connections are closed at the end.
- `_retryable_status(status)` (`:15`) and `_retryable(exc)` (`:19`): true for HTTP 429, HTTP >= 500 and transport errors (connection, timeout). False for other 4xx and for JSON errors.
- `with_retries` (`:30`): the **one** retry policy, a `tenacity.retry` decorator: up to **3 attempts**, exponential wait (`multiplier=1`, max 10 s), then re-raises the original error (`reraise=True`). *Exponential backoff* means waiting longer after each failure so a struggling server is not hammered.
- `send(client, method, url, **kwargs)` (`:39`): one request under `with_retries`. A `429` or `5xx` answer is turned into an `HTTPStatusError` so it is retried; any other status (`201`, `204`, `404`, `409`...) is returned to the caller untouched. `publish`, `list_published` and `prune` use it for every backend POST, GET and DELETE.
- `get_json(client, url, params, headers=None)` (`:48`): `GET`, `raise_for_status()`, `res.json()`, under `with_retries`. Used by the sources.

**Edge cases.** A `200` whose body is not JSON raises `json.JSONDecodeError` (a `ValueError`), which is not retried. A `410` from Himalayas is a normal answer for `is_closed` and is not retried either (4xx). `Retry-After` headers are ignored. A `POST` whose answer is lost and is then retried can come back `409`; `publish` counts that as a duplicate, which is correct because the first attempt was stored.

**Called by**: the three source modules (`get_json`), `publish` (`send`). Tests: `tests/test_http.py`.

---

## `src/pipeline/fetch.py`

**Purpose.** Fetch every configured source once. Shared by the run and by `evals/build_dataset.py`, so the two cannot drift apart.

- `Fetched` (`:16`): a `NamedTuple` with `jobs`, `failed` (categories, boards and Himalayas fetches that failed), `configured` (how many there were to fetch), `getonbrd_failed` and `ats_failed`. The last two let prune decide which sources were fetched completely.
- `fetch_all(client, profile, settings, now) -> Fetched` (`:24`): runs `getonbrd.fetch`, `ats.fetch` and `himalayas.fetch` with `asyncio.gather` (`:27-38`), passing `now - MAX_AGE_DAYS` as Himalayas' stopping point, and sums the results. `configured` is `len(getonbrd_categories) + len(ats_boards) + bool(himalayas_seniority)` (`:39-43`). Callers treat `failed == configured` as "every source failed".

**Called by**: `__main__._run`, `evals/build_dataset.build`. Tests: `tests/test_run.py`, `tests/test_evals.py`.

---

## `src/pipeline/sources/getonbrd.py`

**Purpose.** Fetch and normalize [Get on Board](https://www.getonbrd.com) offers. Details of the API are in [sources.md](sources.md#get-on-board).

- `BASE_URL`, `SOURCE = "getonbrd"`, `MAX_PAGES = 5` (`:21-23`), `_MODALITY` mapping (`:24`): `fully_remote` and `remote_local` become `remote`, `hybrid` stays, `no_remote` becomes `onsite`.
- `_salary(attrs)` (`:32`): `"USD low-high/mes"` or `"USD x/mes"` from `min_salary`/`max_salary`, else `None`. It assumes USD and monthly.
- `_location(attrs, modality)` (`:41`): the listed countries without the pseudo-country `Remote`, else `Remoto` / `Sin especificar`.
- `_summary(attrs, modality)` (`:48`): the *phase 1* summary: Get on Board's seniority name, a Spanish modality word (`MODALITY_LABEL` from [`common.py`](#srcpipelinesourcescommonpy)) and up to 6 tag names, joined with `·`. Built from structured fields so it never copies the posting.
- `parse(item) -> RawJob | None` (`:61`): returns `None` when the modality is unknown or the company is missing. Strips HTML tags from the description with the shared regex `TAG` (`:67`), detects the language **from the text** (the `lang` field is unreliable: a Spanish posting can come back as `en`), takes seniority from Get on Board's own level first then the title (`:84`), and the stack from title, description and tags.
- `fetch_category(client, category, country_code) -> (jobs, complete)` (`:90`): reads pages 1..5 (100 per page), `expand` asks the API to inline company, seniority and tags. A malformed offer (`KeyError`, `TypeError`, `ValueError`) is logged and skipped. `complete` is true when the last page read was the final one according to `meta.total_pages`.
- `fetch(client, categories, country_code, concurrency=2) -> (jobs, failed)` (`:119`): runs categories with at most 2 in flight (a `Semaphore`), catches `httpx.HTTPError`, `ValueError`, `AttributeError` and `TypeError` per category (`:133`; logged, counted as failed). A category with more than 5 pages keeps what was read but counts as failed, so prune cannot treat unread pages as closed.

**Edge cases.** A `200` response whose body is not JSON (`ValueError`) or is JSON but not an object (`AttributeError`/`TypeError` on `.get`) fails only that category: it is logged, counted as failed, and the other categories and sources carry on. The ATS and Himalayas modules behave the same way. Tested in `tests/test_getonbrd.py`.

**Called by**: `fetch.py`, tests. `SOURCE` is used by `open_ids`.

---

## `src/pipeline/sources/ats.py`

**Purpose.** Greenhouse, Lever and Ashby company boards through one module with three parsers. See [sources.md](sources.md#greenhouse-lever-and-ashby).

- `URLS` (`:26`): the endpoint and fixed query per ATS.
- `_OPEN` / `_AMBIGUOUS_CITY` / `is_open_to_argentina(location)` (`:34-50`): the location gate. `_OPEN` is a case-insensitive regex over the location text matching `argentin`, `buenos aires`, `latam`, `latin america`, `south america`, `worldwide`, `global`, `anywhere`, `americas`, `AMER`. `Córdoba` and `Rosario` exist in other countries too, so they are **not** in `_OPEN`: `_AMBIGUOUS_CITY` accepts them only when the whole location is the city alone, or the city followed by an Argentine province (`Córdoba, Córdoba`, `Córdoba, Cba`, `Rosario, Santa Fe`). `Córdoba, Spain` is rejected; `Córdoba, Argentina` still passes through `argentin`. The function returns true when `_OPEN` matches anywhere or `_AMBIGUOUS_CITY` matches one whole part of the location split on `/`, `;` or `|` (Lever joins several locations with ` / `).
- `_modality_from_text(text)` (`:53`): hybrid if the text says hybrid/híbrido, else remote if it says remote/remoto, else onsite.
- `_greenhouse_modality(title, location, text)` (`:61`): Greenhouse's modality. It guesses from title plus location first; only when that gives `onsite` (nothing said) does it read the description. A remote role in "Buenos Aires" whose title and location do not say so is now `remote` if its description does. The code comment flags the limit: any "remote" in a long description counts, so an on-site role that mentions remote work can come out wrong.
- `_job(...)` (`:68`): builds the `RawJob`. Truncates `location` to 150 characters (`MAX_LOCATION`, the backend column size) and drops a salary longer than 100 characters (`MAX_SALARY`), both from [`common.py`](#srcpipelinesourcescommonpy). Title and company limits are enforced by `RawJob`. Summary is `Remoto · <team>` style, with the label from `MODALITY_LABEL`. Language is detected from title plus text; seniority from the **title only** (`seniority_of(title)`); stack from title and text.
- `_greenhouse`, `_lever`, `_ashby` (`:100`, `:120`, `:142`): map each API's fields to `_job` arguments after the location gate. Greenhouse strips the HTML of `content` once (`:105`) and uses it both as the description and for the modality fallback. Lever also accepts `country == "AR"`. Ashby builds the location from the primary and secondary locations and takes the salary summary from `compensation.compensationTierSummary`.
- `parse(ats, item, company)` (`:168`): dispatches through `_PARSERS`.
- `fetch_board(client, board, keywords)` (`:173`): one `get_json`, then parse, location gate and tech-title gate. Lever returns a bare list; the other two wrap offers in a `jobs` key.
- `fetch(client, boards, keywords, concurrency=4) -> (jobs, failed)` (`:191`): 4 boards at a time; a board that raises `httpx.HTTPError`, `ValueError` or `AttributeError` is logged and counted failed (`:201`), which includes a board that answers `200` with a body that is not JSON.

**Called by**: `fetch.py`. `is_tech`, the HTML regex and the length constants now live in [`sources/common.py`](#srcpipelinesourcescommonpy).

---

## `src/pipeline/sources/himalayas.py`

**Purpose.** Fetch [Himalayas](https://himalayas.app/api) remote offers at the configured seniority levels, and check one offer at a time for closure. See [sources.md](sources.md#himalayas).

- Constants (`:21-36`): `SOURCE`, `SEARCH_URL`, `JOB_URL`, `GUID_PREFIX`, `MAX_PAGES = 10`, `MAX_EXTERNAL_ID = 200`, `_LEVEL` (Himalayas level to rule-based seniority: Entry-level to `junior`, Mid-level to `semi_senior`, Senior/Manager/Director/Executive to `senior`), `_ORDER`, `_PERIOD` (salary period words in Spanish).
- `_auth(api_key)` (`:39`): `{"Authorization": "Bearer <key>"}` or nothing.
- `_seniority(item)` (`:43`): takes the **lowest** of Himalayas' levels; promotes junior to `trainee` for `employmentType == "Intern"` or a title that says trainee/intern; falls back to title rules when there are no levels.
- `_location(countries)` (`:53`): all names when three or fewer, otherwise the hard-coded text `Argentina y N países más`; empty means `Remoto (todo el mundo)`.
- `_salary(item)` (`:61`): `"<currency> low-high/<period>"`, or `None` when currency or amounts are missing or the text is over 100 characters.
- `parse(item)` (`:71`): drops `Volunteer` offers and ids longer than 200 characters. `external_id` is the `guid` without `https://himalayas.app/`, for example `companies/acme/jobs/backend-dev`. `modality` is always `remote`. `url` is `applicationLink` unchanged (a term of use; one over 500 characters makes `RawJob` invalid and that offer is skipped, `:129-133`). Language is detected from title plus `excerpt` only.
- `fetch(client, seniority, country_code, keywords, since, api_key) -> (jobs, failed)` (`:98`): empty `seniority` returns `([], 0)` (source off). Pages newest first, up to 10; stops at the first empty page or the first page containing an offer older than `since` (`:136`). Any HTTP/parse failure anywhere returns `([], 1)`: the whole source counts as one failed unit, and offers already read are discarded.
- `is_closed(client, external_id, api_key) -> bool` (`:144`): `GET JOB_URL.format(id)`; `410` means closed (`True`), success means open (`False`), any other error is re-raised so the caller keeps the offer.

---

## `src/pipeline/sources/common.py`

**Purpose.** The small pieces the three source modules share, so they are written once.

- `TAG` (`:7`): regex that matches an HTML tag, used with `TAG.sub(" ", html)` to turn a description into text (Get on Board, Greenhouse, Himalayas).
- `MODALITY_LABEL` (`:8`): the Spanish word shown in the structured summary for each modality (`Remoto`, `Híbrido`, `Presencial`).
- `MAX_LOCATION = 150` and `MAX_SALARY = 100` (`:13-14`): backend column sizes; sources cut a location and drop an over-long salary to fit.
- `is_tech(title, keywords)` (`:17`): true if any keyword starts a word in the title (`\b` + keyword, case-insensitive). So `engineer` matches `Software Engineer` and `data` matches `Database Admin`, but `ui` does not match `Build`.

**Called by**: `getonbrd`, `ats`, `himalayas`. Before this file existed `himalayas` imported these from `ats`, and `getonbrd` kept its own copies.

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
- `_counts(text)` (`:47`): lowers the text, finds words made of letters including `áéíóúñü`, and returns the number of Spanish and English function-word hits.
- `detect_language(text)` (`:52`): returns `"es"` only if Spanish hits are **strictly greater**, so ties (including empty text) go to English. Used to label every offer.
- `is_english(text)` (`:58`): true only if English hits are strictly greater, so a **tie is not English**. The `Extraction` validator uses this one to reject a summary that is not Spanish: a Spanish summary packed with technology names can tie, and it is now accepted instead of being sent back to the model.

---

## `src/pipeline/extract.py`

**Purpose.** The LLM step. Full design in [llm.md](llm.md).

- Constants (`:28-50`): `BASE_URL` of OpenRouter, `VALIDATION_RETRIES = 2` (3 attempts), `MAX_INPUT_CHARS = 6000`, `TIMEOUT = 60`, `ENGLISH_NOTE`, and `PROMPT` (the system message, in Spanish).
- `make_client(api_key, http_client=None, *, tracer=None)` (`:53`): an `openai.AsyncOpenAI` pointed at OpenRouter with `max_retries=0`, optionally instrumented for tracing, wrapped by `instructor.from_openai(..., mode=TOOLS)`. `http_client` exists so tests can inject a fake transport.
- `RateLimited` (`:71`): internal signal for HTTP 429.
- `_record_failure(span, reason)` (`:75`): writes `{"reason": ...}` to the offer's span.
- `extraction_of(client, job, model, fallbacks, prompt, span=None) -> Extraction | None` (`:81`): one validated extraction or `None`. Sends the system prompt plus the offer fields and the description truncated to 6000 characters, passes `context={"title", "description"}` to the validators, and `extra_body={"models": fallbacks}` when fallbacks exist. Maps `InstructorRetryException` (all attempts failed) to `None` or, if the underlying cause was a 429, to `RateLimited`; `openai.RateLimitError` to `RateLimited`; any other `openai.OpenAIError` to `None`.
- `build_prompt(profile)` (`:126`): the prompt plus the JSON of `country_code`, `language_quota`, `early_career_slots` from the profile, so the score reflects the community's priorities.
- `extract(jobs, api_key, model, fallbacks, profile, *, tracer=None) -> list[RawJob]` (`:133`): creates its own client and closes it in a `finally` block (`:188-190`), then processes jobs **sequentially**, in order. Per job it opens an `extract` span, skips with a recorded reason if a rate limit was already hit or the description is empty, calls `extraction_of`, records the output and the `llm_score`, and returns a copy with `summary` replaced by `resumen_es` (plus `ENGLISH_NOTE` for English offers) and `extraction` attached. Order and every rule-based field are unchanged.

**Client lifetime.** The OpenAI client created in `extract` is closed when the call ends, also after an error (`:188-190`, tested in `tests/test_extract.py`); the evals runner closes its own the same way (`run_evals.py:77-79`). The caller (`__main__.enrich`) passes only offers that are not already published.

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

- `GUARD_MIN_PUBLISHED = 4` (`:13`): the smallest source (by published offers) the prune guard applies to.
- `publish(client, base_url, api_key, jobs) -> Counter` (`:16`): sequential `POST {base_url}/api/v1/jobs` with `X-API-Key`, sent through `http.send` so `429`, `5xx` and connection errors are retried (3 attempts). Counts `created` (201), `duplicate` (409, including a 409 that follows a retried POST), `failed` (any other status, logged with the first 200 characters of the body; or an `httpx.HTTPError` once the retries are used up). A trailing `/` in `base_url` is tolerated.
- `list_published(client, base_url) -> list[dict]` (`:44`): pages `GET /api/v1/jobs` (`per_page=100`, through `send`) until `page >= pages` and returns every offer. `__main__` calls it once per publishing run; the result feeds both the "do not extract what is already published" step and `prune`. Errors (`raise_for_status`, a missing key, bad JSON) propagate to `__main__`, which logs a warning.
- `prune(client, base_url, api_key, published, open_ids, closed_checks=None, max_share=0.5) -> Counter` (`:59`): decides over the `published` list it is given (it no longer reads the backend itself). For each published offer:
  - if a `closed_checks[source]` function exists (Himalayas), it decides: `True` marks the offer for deletion as an *exact* closure, `False` keeps, an `HTTPError` or `ValueError` keeps and counts `unchecked` (`:84-90`);
  - otherwise it is a candidate only when the source is in `open_ids` and the offer's id is not in that source's set (`:91-94`); sources not in `open_ids` (failed, empty or not configured) are never touched, and `manual` offers have no entry and so are never touched.
  - **Guard** (`:96-109`): candidates are grouped per source. If the source has at least `GUARD_MIN_PUBLISHED` (4) published offers and the candidates are **more than** `max_share` of them, none of that source is deleted: it logs `prune blocked for <source>: N of M published offers would be deleted (limit 0.5)` at ERROR and counts them under `blocked`. Exactly the share, or any source with fewer than 4 offers, is not blocked. Himalayas' exact per-offer closures are exempt.
  - deletion goes through `http.send` (retried) and treats `204` and `404` as `deleted`; anything else is `failed` (`:111-124`).

---

## `evals/`

Run from the repository root: `uv run python -m evals.<module>`. Not part of the Docker image (`.dockerignore` keeps `tests/`; `evals/` is not copied by the `Dockerfile`). Concepts and metrics: [evaluation.md](evaluation.md).

### `evals/dataset.py`

The JSON Lines formats. *JSONL* is one JSON object per line.

- `DATASET = evals/dataset.jsonl`, `RESULTS = evals/results/` (`:11-12`).
- `Labels` (`:15`): `seniority` (`junior`, `semi_senior`, `senior`, `lead`, `desconocido`: the same spelling as `Extraction` and the backend), `stack`, `remoto_latam`, `salario`, `ingles`, `relevant`; defaults mean "unknown".
- `DatasetRow` (`:24`): `id`, `job` (a `RawJob`), `labels`, `reviewed`. Its serializer re-adds `description` to the job (`:30-32`) because `RawJob` normally excludes it. A model validator rejects `reviewed: true` while `labels.relevant` is `None` (`:34-38`).
- `Prediction` (`:41`): `id`, the raw `extraction` dict, and `key` (`:44`), the hash that says which model, prompt and job produced it. `key` is optional only so older files still load.
- `job_id(job)` (`:49`): `"<source>:<external_id>"`.
- `read_jsonl(path, row_type)` (`:53`), `write_dataset(path, rows)` (`:58`): the write goes to a temporary file in the same folder and replaces the target only when complete, so an interrupted rebuild cannot truncate your hand-made labels.

### `evals/build_dataset.py`

Builds a draft snapshot **without calling an LLM**.

- `draft(job)` (`:19`): rule-based seniority mapped to the label vocabulary (`trainee` and `junior` to `junior`, `semi_senior` and `senior` kept as they are, unknown to `desconocido`), stack and salary copied from the rules.
- `merge(previous, fresh)` (`:31`): fresh drafts, then every previously **reviewed** row overrides or is kept, even if not sampled again. Unreviewed previous rows are replaced or dropped.
- `interleave`, `sample(jobs, limit)` (`:37-50`): newest first, grouped by source then language, then round-robin across groups so the sample is spread instead of dominated by one source.
- `build(settings, limit, path=DATASET, *, now=None)` (`:53`): fetches all sources with the same `fetch_all` as `_run` (`:60`), raises `ValueError` if every configured source failed ("the dataset was not changed"), applies `filters` and `dedupe`, samples, merges, writes.
- `main()` (`:69`): `--limit` (default 80, must be positive); prints how many rows and how many reviewed.

### `evals/run_evals.py`

Runs one model over the reviewed rows and reports metrics.

- `model_filename(model)` (`:18`): a safe file name plus a 12-character SHA-256 prefix of the model id, so ids that sanitize to the same text never share a file.
- `prediction_key(model, prompt, job)` (`:24`): SHA-256 of the model id, the full prompt (`extract.build_prompt(profile)`, so profile changes count), the job's published JSON and its description.
- `run(settings, model, dataset_path, results_dir, *, include_unreviewed=False, limit=None)` (`:29`): selects rows (reviewed only unless the flag is set; `limit` applies after selection), loads cached predictions from `<results>/<name>.jsonl`, computes each row's key, and treats a row as pending when it has no prediction **or its cached prediction's key differs** (`:46-52`); a stale or key-less prediction is dropped from the scored set until it is predicted again. For pending rows it calls `extract.extraction_of` with **no fallbacks** (so results belong to the requested id). Each successful prediction is appended with its key and flushed immediately; on reload the later line for an id wins. A rate limit stops the loop (`rate_limited: true`); a failed extraction is counted in `failed_ids` and is not cached, so a rerun retries it. Writes `<name>.metrics.json`. Requires `OPENROUTER_API_KEY` only if there is something to predict.
- `main()` (`:92`): `--model` (default `LLM_MODEL`), `--limit`, `--include-unreviewed`; prints the report; missing dataset or missing key exit with a message.

### `evals/metrics.py`

Pure functions (no I/O, no network).

- `ratio(n, d)` (`:23`): division that returns `None` when the denominator is zero, so "not measurable" is never confused with 0.
- `evaluate(rows, predictions, profile, *, failed_ids=None) -> Metrics` (`:27`): the report. Worked examples of every metric are in [evaluation.md](evaluation.md#the-metrics).

### `evals/review.py` and `evals/review.html`

A local web page to label rows, one reviewer at a time (see [evaluation.md](evaluation.md#proposed-labels-and-the-review-page) and the [labeling guide](labeling-guide.md)). Standard library only (`http.server`), bound to 127.0.0.1.

- `reviewer_name(text)` (`:29`): the `--reviewer` argparse type; a lowercase slug `[a-z0-9][a-z0-9-]*`.
- `parse_rows(spec, total)` (`:37`): `--rows` such as `1-22,67-80`, 1-based and inclusive, into dataset indexes; all rows when empty; malformed or out-of-range specs raise `ValueError`.
- `load(...)` (`:64`): the rows in range, each with its proposal from `evals/proposals.jsonl` and this reviewer's own saved labels (never another reviewer's), plus this reviewer's progress in the range.
- `save(...)` (`:98`): validates the labels with `Labels` (`relevant` required) and appends one `LabelRecord` line to `evals/labels/<reviewer>.jsonl`. It never writes `evals/dataset.jsonl`. Ids outside the range or unknown are rejected.
- `make_handler(dataset, proposals, labels_dir, reviewer, spec)` (`:131`): `GET /` serves `review.html`, `GET /api/rows` returns `load(...)`, `POST /api/rows` with `{"id", "labels"}` calls `save` and answers 400 with the validation message on bad input.
- `review.html`: one page, no build step; shows the reviewer and range, the proposal or the reviewer's saved labels, highlights fields that differ from the rule-based draft, and supports keyboard shortcuts.

### `evals/merge_labels.py` and `evals/agreement.py`

- `merge_labels(dataset, labels_dir)` (`merge_labels.py:42`): reads every `evals/labels/*.jsonl` (`dataset.read_labels`: last line per id wins), then rewrites the dataset with `write_dataset`. Rows labelled by one reviewer, or by several who agree, become `reviewed: true` with `reviewed_by`; rows with a disagreement keep their values and `reviewed: false` and are reported; unlabelled rows are untouched. Running it twice gives the same file.
- `render(report)` (`:78`) prints the report; `--json` prints it as JSON.
- `agreement.disagreements(by_reviewer)` (`agreement.py:17`): the fields where reviewers differ, with each value; stack is compared as a case-insensitive set.
- `agreement.field_agreement(rows)` (`:26`): percent agreement per field over rows with two or more reviewers (`None` when there are none).
- `agreement.cohen_kappa(a, b)` (`:39`): kappa for two reviewers' `relevant` answers; `None` when chance agreement is 1 (both answered one constant value), where kappa is undefined. The merge reports it only for pairs with at least `MIN_SHARED` (5) shared rows.

### `evals/proposals.jsonl`

Proposed labels with evidence quotes, one line per dataset id. Read only by the review page; metrics never read it.

### `evals/labels/`

One append-only file per reviewer (`<name>.jsonl`), written by the review page and read by `merge_labels`. `DatasetRow.reviewed_by` records who labelled each reviewed row.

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
- `tests/conftest.py` removes the retry wait of `get_json` and `send` so retries are instant, builds `Settings` with `_env_file=None` (never reads a developer's `.env`), and fixes `NOW` one hour after the newest offer in the Get on Board fixture.
- Langfuse is replaced with `unittest.mock` objects (`trace_client` in `test_extract.py`).

| File | Covers |
| --- | --- |
| `test_getonbrd.py`, `test_ats.py`, `test_himalayas.py` | Normalization against fixtures, pagination, failing categories/boards, malformed offers, a non-JSON or non-object body failing only its category/board/source, Himalayas stop rule and closed check, the Córdoba/Rosario location rule, the Greenhouse modality fallback. |
| `test_selection.py`, `test_tags.py`, `test_language.py` | Filters, dedupe, ranking rules (slots, quotas, cap, score), seniority and stack rules, language of real offers. |
| `test_models.py` | `RawJob` limits (title and company cut to 200 and 150 characters, a `url` over 500 invalid) and a Spanish summary full of technology terms being accepted. |
| `test_extract.py` | Validation retries, rate limit, fallbacks body, summary rules, salary rule, tracing on/off and failure isolation, the OpenAI client being closed after success and after an error. |
| `test_http.py` | The retry policy of `send` and `get_json`: which statuses retry (429, 5xx), the three-attempt limit, other 4xx failing at once, transport errors retried. |
| `test_settings.py` | `Settings` defaults, the `PRUNE_MAX_SHARE` range (above 0, at most 1), and `load_profile` reading a sample and filling defaults. |
| `test_prune_guard.py` | The prune guard and removed-board prune: exact share deletes, over the share blocks, sources under 4 offers exempt, per-ATS independence, a removed ATS type with many offers blocked, Himalayas 410 exempt, empty or failed configured boards never delete; also the key check before any fetch, `--limit 0` rejected, a retried POST never double-creating, GET/DELETE retries, and published offers not being extracted. |
| `test_run.py`, `test_prune.py` | End-to-end `run` with mocked sources and backend: dry run, publish, 409, exit codes, the key check before any fetch, offers already published not being extracted, `--limit` and count validation, retries on POST and DELETE, score path, prune rules and the prune guard. |
| `test_evals.py` | Metrics, dataset draft/merge/sample, runner resume and rate limit, the prediction cache key, and that the committed dataset and proposals match the label schema. |
