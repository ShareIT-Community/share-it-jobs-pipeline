# Job sources

The pipeline reads five public JSON APIs, grouped into three modules. This page explains what each one provides, what the pipeline keeps, and how it learns that an offer has closed.

## APIs, not scraping

*Web scraping* downloads a web page's HTML and digs data out of it. This pipeline never does that. Each source below publishes a documented (or at least stable and public) HTTP endpoint that answers with JSON, intended to be read by programs. The practical consequences:

- fields are named and typed (`published_at`, `min_salary`), so there is no guessing from page layout;
- a site redesign does not break the pipeline;
- there is no need to imitate a browser, so the program identifies itself honestly with a `User-Agent` header (`src/pipeline/http.py:11`);
- the terms of use of each API can be read and followed (see each section).

None of the sources needs a key, except that Himalayas accepts an optional one that raises its limits.

Every source module returns the same normalized shape, `RawJob`, and a count of failed units, so the rest of the pipeline does not care where an offer came from.

## Summary

| Source | Module | Endpoint (public) | Key | Pages / fetch unit | Closed offers found by |
| --- | --- | --- | --- | --- | --- |
| Get on Board | `sources/getonbrd.py` | `https://www.getonbrd.com/api/v0/categories/{category}/jobs` | none | up to 5 pages x 100 per category | absence from the listing |
| Greenhouse | `sources/ats.py` | `https://boards-api.greenhouse.io/v1/boards/{slug}/jobs?content=true` | none | one request per board | absence from the board |
| Lever | `sources/ats.py` | `https://api.lever.co/v0/postings/{slug}?mode=json` | none | one request per board | absence from the board |
| Ashby | `sources/ats.py` | `https://api.ashbyhq.com/posting-api/job-board/{slug}?includeCompensation=true` | none | one request per board | absence from the board |
| Himalayas | `sources/himalayas.py` | `https://himalayas.app/jobs/api/search` and `https://himalayas.app/jobs/api/{id}` | optional | up to 10 pages x 20, newest first | per-offer check (HTTP 410) |

## Get on Board

[Get on Board](https://www.getonbrd.com) is a Latin American tech job board. Module: `src/pipeline/sources/getonbrd.py`.

**Request.** For each category in `getonbrd_categories` (for example `programming`, `data-science-analytics`), `GET /categories/{category}/jobs` with `per_page=100`, `page`, `country_code=<profile country>` and `expand=["company","seniority","tags"]` (`:95-105`). `expand` makes the API inline related objects instead of returning only their ids. `country_code=AR` makes Get on Board return only offers open to Argentina, so no location filtering is needed in the pipeline.

**What is kept.** Every offer with a known modality (`fully_remote`, `remote_local`, `hybrid`, `no_remote`) and a company name (`parse`, `:61-87`). Others are dropped. The pipeline derives:

- `language` from the text itself (`detect_language`), not from the API's `lang` field, because that field does not say which language the posting is written in (README; a recorded Spanish offer came back as `en`);
- `seniority` from Get on Board's level field first, then the title (`:84`), because titles often say "Senior" for what Get on Board labels Semi Senior;
- `stack` from title, description and tags;
- `salary` as `USD low-high/mes` (assumes USD per month; **Unverified** against Get on Board's documentation);
- `summary`, a *phase 1* summary built only from structured fields.

**Pagination and completeness.** `fetch_category` reads up to `MAX_PAGES = 5` pages and stops at `meta.total_pages`. If a category has more pages than that, it keeps what it read but reports `complete = False`, and `fetch` counts that category as failed (`:119-141`). That prevents the prune step from deleting offers that live on unread pages. Categories are fetched two at a time (`concurrency=2`) to be gentle on the API.

**Failure handling.** A category that fails for any reason is logged, counted as failed, and the others carry on: an HTTP error or timeout, a `200` whose body is not JSON, or JSON that is not an object (`getonbrd.py:133`). A single malformed offer is logged and skipped (`KeyError`, `TypeError`, `ValueError`, `:109`).

**Terms.** Attribution: show "Get on Board" as the source and link the original offer (module docstring). The website does this (per the README). The text of Get on Board's terms was not checked for this document.

## Greenhouse, Lever and Ashby

These are *applicant tracking systems*. A company that uses one can expose its public career page as JSON. The profile lists specific boards (`ats_boards`), each `{ats, slug, company}`. The *slug* is the company's identifier in the URL: `job-boards.greenhouse.io/<slug>`, `jobs.lever.co/<slug>`, `jobs.ashbyhq.com/<slug>`.

Unlike Get on Board, a board lists **every** opening of the company worldwide, so the pipeline must filter itself. An offer is kept only if **both** hold (`fetch_board`, `ats.py:173-188`):

1. **Location gate** (`is_open_to_argentina`, `ats.py:49-50`): the location text matches the open-to-Argentina pattern `_OPEN` (`ats.py:34-38`): `argentin`, `buenos aires`, `latam`, `latin america`, `south america`, `worldwide`, `global`, `anywhere`, `americas`, `AMER`; **or** it is `Córdoba` or `Rosario` written alone or followed by an Argentine province (`Córdoba, Córdoba`, `Córdoba, Cba`, `Rosario, Santa Fe`), matched as a whole by `_AMBIGUOUS_CITY` (`ats.py:40`). Both cities also exist elsewhere, so `Córdoba, Spain` is rejected, while `Córdoba, Argentina` passes through `argentin`. Lever joins several locations with ` / `; the city rule is checked on each part (`ats.py:51`), so `Córdoba / Rosario` passes. Lever also accepts an offer whose `country` field is `AR`.
2. **Tech title gate**: the title contains one of `tech_title_keywords` at the start of a word (`is_tech`, `sources/common.py:17`).

Per-ATS mapping:

| | Greenhouse | Lever | Ashby |
| --- | --- | --- | --- |
| List key | `jobs` | the response is a list | `jobs` |
| Location | `location.name` | `categories.allLocations` joined with ` / ` | `location` plus `secondaryLocations` |
| Modality | guessed from title and location text; if that says nothing, from the description (`ats.py:61-65`) | `workplaceType`, else guessed from text | `workplaceType`, else `isRemote`, else guessed |
| Published at | `first_published` | `createdAt` (milliseconds) | `publishedAt` |
| Description | `content` (HTML-escaped HTML, unescaped then tags stripped) | `descriptionPlain` | `descriptionPlain` |
| Salary | not available | not available | `compensation.compensationTierSummary`, dropped if over 100 characters |
| Team shown in summary | first department | team or department | team or department |
| Link | `absolute_url` | `hostedUrl` | `jobUrl` |

The `source` stored in the backend is the ATS name (`greenhouse`, `lever`, `ashby`), and the website shows the ATS as the source with a link to the company's posting. Seniority is detected from the **title only**; the stack from title and description.

**Modality from the description (Greenhouse).** A Greenhouse remote role listed under "Buenos Aires" often says nothing about remote work in its title or location. Title and location are read first; only when they give no answer does the pipeline look for hybrid or remote words in the description (`_greenhouse_modality`). This is a shortcut: any "remote" in a long description counts, so an on-site role that mentions remote work can show as remote.

**Failure handling.** `fetch` runs four boards at a time. A board that fails is logged and counted; the run goes on with the others. This includes a board that answers `200` with a body that is not JSON (`ats.py:201`). A single malformed offer is logged and skipped (`KeyError`, `TypeError`, `ValueError`). A `title` or `company` longer than the backend allows (200 and 150 characters) is cut with a trailing `…`, and an offer whose `url` exceeds 500 characters is skipped, by `RawJob` (`models.py:82,87-91`).

**Adding a company.** Find the slug in the company's careers URL, check that the board lists offers open to Argentina, and add `{ats, slug, company}` to `ats_boards` (README). Terms of use of these APIs were not reviewed for this document (**Unverified**); they are the same public endpoints the companies' own career pages use.

## Himalayas

[Himalayas](https://himalayas.app/api) lists remote jobs worldwide. It is used for the junior offers the other sources lack. Module: `src/pipeline/sources/himalayas.py`.

**Request.** `GET https://himalayas.app/jobs/api/search` with `country=<country_code>`, `seniority=<levels joined by comma>`, `sort=recent` and `page` (`:115-125`). The levels come from `himalayas_seniority` (`Entry-level` by default). An empty list turns the source off entirely and it is not counted when deciding if "every source failed".

**Stopping rule.** Pages are newest first. Fetching stops at the first empty page, or at the first page whose oldest offer is older than `now - MAX_AGE_DAYS` (`:136`), or after `MAX_PAGES = 10`. Because it stops early, the list is never "complete", which is why closed offers are detected differently (below).

**What is kept.** Offers whose title contains a tech keyword; volunteer offers and offers whose id exceeds 200 characters are dropped. All offers are `remote`. The `url` is the offer's `applicationLink` unchanged. Seniority is the lowest Himalayas level named, with Entry-level promoted to `trainee` for internships. The rule-based seniority can be wrong: Himalayas sometimes tags roles like "Founding Engineer" as Entry-level (ROADMAP "Known limits").

**Authentication.** With `HIMALAYAS_API_KEY` set, requests send `Authorization: Bearer <key>`; the README states this raises the limit to 60 requests per minute. Without a key the source works with lower limits.

**Failure handling.** Any HTTP or parsing failure anywhere in the pagination returns no offers and counts the source as one failed unit (`:138-140`), even if earlier pages succeeded. A body that is not JSON, or not an object, counts the same way. A single malformed offer (including a `url` over 500 characters) is logged and skipped (`:129-133`).

**Terms (from the module docstring and README).** Show Himalayas as the source with a visible link, use `applicationLink` unchanged for Apply, show the offers only on Share IT and never pass them to other boards, and remove them once they close.

## How closed offers are detected (prune)

After publishing, the pipeline decides which of the offers already on the backend to delete (`publish.py:59`). It does not read the backend again for this: the list of published offers was read once, before extraction, and is reused (`list_published`, `publish.py:44`; if that read failed, prune is skipped and a line is logged).

```mermaid
flowchart TD
    A["Every offer on the backend<br/>(read once per run, 100 per page)"] --> B{"source has a<br/>per-offer check?<br/>(himalayas)"}
    B -- yes --> C["GET himalayas jobs/api/{id}"]
    C --> D{"answer"}
    D -- "410 closed" --> DEL[DELETE offer]
    D -- "200 open" --> KEEP[keep]
    D -- "other error or not JSON" --> UNCH["keep, count 'unchecked'"]
    B -- no --> E{"source fetched completely this run,<br/>and non-empty or an ATS type<br/>with no board left in the profile?"}
    E -- no --> KEEP
    E -- yes --> F{"offer id in this run's listing?"}
    F -- yes --> KEEP
    F -- no --> G{"source has 4+ published offers and<br/>more than PRUNE_MAX_SHARE of them<br/>would be deleted?"}
    G -- yes --> BLOCK["delete none of that source,<br/>log an error, count 'blocked'"]
    G -- no --> DEL
```

- **Get on Board.** Its ids are complete when no category failed or exceeded 5 pages (`fetched.getonbrd_failed == 0`, `__main__.py:158`). The listing used is every offer fetched, **before** the 7-day filter, so an offer from two months ago that is still listed stays.
- **Greenhouse, Lever, Ashby.** Complete when no board of any ATS failed (`fetched.ats_failed == 0`); the pipeline then checks the ATS types that appear in `ats_boards` (`__main__.py:159`). The listing used is every offer that passed the location and tech-title gates, again before the date filter.
- **ATS types with no board left.** If you remove the last board of an ATS type (say the only Lever board), that type is no longer fetched, but its published offers are still checked: `open_ids` gets an empty listing for it on purpose and every offer of that type counts as closed (`__main__.py:34,160,191`). This runs even when other ATS boards failed this run, because no listing is needed to know the type was removed.
- **Himalayas.** Not complete by construction, so each published Himalayas offer is asked for individually: `410` means closed and deletes; success keeps; any other error keeps it until the next run.
- **Empty listing.** A source that returned zero offers is skipped, because that looks like an outage, not like everything closing (`open_ids`, `__main__.py:176-191`). The exception is the removed ATS type above, where empty is the expected answer.
- **Manual offers** (`source=manual`) have no source in `open_ids`, so they are never touched; the backend also refuses to let the pipeline's key delete them (403).
- **Dry run** never reads or deletes.

### The prune guard (`PRUNE_MAX_SHARE`)

A listing that answers `200` but is wrong (empty for one company, cut short, or a profile edit that removes a whole source) would look like "everything closed". The guard (`publish.py:96-109`) limits that damage per source in one run:

- It applies to a source with at least **4** published offers (`GUARD_MIN_PUBLISHED`, `publish.py:13`). A smaller source is too small for a share to mean anything, so its offers are deleted normally.
- If the offers about to be deleted are **more than** `PRUNE_MAX_SHARE` (default `0.5`) of that source's published offers, **none** of that source is deleted. The run logs `prune blocked for <source>: N of M published offers would be deleted (limit 0.5)` at ERROR and counts the offers under `blocked` in the `closed offers:` line.
- Exactly the share is allowed: with 10 published offers and the default, 5 may go and 6 are blocked.
- "Source" is the stored `source` value: `getonbrd`, or the ATS name (`greenhouse`, `lever`, `ashby`), not a single company.
- Himalayas is exempt: each of its closures was confirmed by a `410` for that exact offer, so a bad listing cannot cause one.
- A blocked source stays blocked on every run until the situation changes. To delete the offers of a source you really removed from the profile, see [operations.md](operations.md#removing-a-source-that-the-prune-guard-blocks).

Known limits (README and ROADMAP): Removing the last board of an ATS type that has 4 or more published offers is 100% of that source, so the guard blocks it on every run and logs an error each day until you act (see [operations.md](operations.md#removing-a-source-that-the-prune-guard-blocks)). An empty board is skipped only when its whole ATS type listed nothing: if one board answers `jobs: []` while another board of the same type lists offers, the empty board's offers look closed and are deleted, capped by the guard (`__main__.py:189-190`, `open_ids`). A single board or category that answers 200 with an empty or partial list can still prune that company's offers, but the guard bounds it: only when those offers are no more than `PRUNE_MAX_SHARE` of the source's published offers (or the source has fewer than four) are they deleted. Removing a board or category from the profile deletes its offers on the next run under the same rule, including the last board of an ATS type. During a Himalayas outage each published offer is retried three times, which slows the run but never deletes anything.

## Parked sources

Not implemented, by decision (ROADMAP "Parked"):

| Source | Reason |
| --- | --- |
| Remotive | Its API README asks that its jobs not be submitted to third-party websites. |
| LinkedIn, Indeed, Glassdoor | No scraping; only public APIs whose terms allow reuse. The README also excludes recruiter personal data. |
| Big trainee programs (Mercado Libre, Globant, banks) | They run on Workday, Eightfold or their own sites with no documented public API; the admin dashboard covers them by hand. |

A Discord publisher is planned for a later version (ROADMAP "v2"); it is a new output, not a new source.
