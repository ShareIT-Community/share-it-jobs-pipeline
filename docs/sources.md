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

**Request.** For each category in `getonbrd_categories` (for example `programming`, `data-science-analytics`), `GET /categories/{category}/jobs` with `per_page=100`, `page`, `country_code=<profile country>` and `expand=["company","seniority","tags"]` (`:97-106`). `expand` makes the API inline related objects instead of returning only their ids. `country_code=AR` makes Get on Board return only offers open to Argentina, so no location filtering is needed in the pipeline.

**What is kept.** Every offer with a known modality (`fully_remote`, `remote_local`, `hybrid`, `no_remote`) and a company name (`parse`, `:62-88`). Others are dropped. The pipeline derives:

- `language` from the text itself (`detect_language`), not from the API's `lang` field, because that field does not say which language the posting is written in (README; a recorded Spanish offer came back as `en`);
- `seniority` from Get on Board's level field first, then the title (`:85`), because titles often say "Senior" for what Get on Board labels Semi Senior;
- `stack` from title, description and tags;
- `salary` as `USD low-high/mes` (assumes USD per month; **Unverified** against Get on Board's documentation);
- `summary`, a *phase 1* summary built only from structured fields.

**Pagination and completeness.** `fetch_category` reads up to `MAX_PAGES = 5` pages and stops at `meta.total_pages`. If a category has more pages than that, it keeps what it read but reports `complete = False`, and `fetch` counts that category as failed (`:130-142`). That prevents the prune step from deleting offers that live on unread pages. Categories are fetched two at a time (`concurrency=2`) to be gentle on the API.

**Terms.** Attribution: show "Get on Board" as the source and link the original offer (module docstring). The website does this (per the README). The text of Get on Board's terms was not checked for this document.

## Greenhouse, Lever and Ashby

These are *applicant tracking systems*. A company that uses one can expose its public career page as JSON. The profile lists specific boards (`ats_boards`), each `{ats, slug, company}`. The *slug* is the company's identifier in the URL: `job-boards.greenhouse.io/<slug>`, `jobs.lever.co/<slug>`, `jobs.ashbyhq.com/<slug>`.

Unlike Get on Board, a board lists **every** opening of the company worldwide, so the pipeline must filter itself. An offer is kept only if **both** hold (`fetch_board`, `ats.py:170-185`):

1. **Location gate**: the location text matches the open-to-Argentina pattern `_OPEN` (`ats.py:33-37`): `argentin`, `buenos aires`, `córdoba`, `rosario`, `latam`, `latin america`, `south america`, `worldwide`, `global`, `anywhere`, `americas`, `AMER`. Lever also accepts an offer whose `country` field is `AR`.
2. **Tech title gate**: the title contains one of `tech_title_keywords` at the start of a word (`is_tech`).

Per-ATS mapping:

| | Greenhouse | Lever | Ashby |
| --- | --- | --- | --- |
| List key | `jobs` | the response is a list | `jobs` |
| Location | `location.name` | `categories.allLocations` joined with ` / ` | `location` plus `secondaryLocations` |
| Modality | guessed from title and location text | `workplaceType`, else guessed from text | `workplaceType`, else `isRemote`, else guessed |
| Published at | `first_published` | `createdAt` (milliseconds) | `publishedAt` |
| Description | `content` (HTML-escaped HTML, unescaped then tags stripped) | `descriptionPlain` | `descriptionPlain` |
| Salary | not available | not available | `compensation.compensationTierSummary`, dropped if over 100 characters |
| Team shown in summary | first department | team or department | team or department |
| Link | `absolute_url` | `hostedUrl` | `jobUrl` |

The `source` stored in the backend is the ATS name (`greenhouse`, `lever`, `ashby`), and the website shows the ATS as the source with a link to the company's posting. Seniority is detected from the **title only**; the stack from title and description.

**Failure handling.** `fetch` runs four boards at a time. A board that fails is logged and counted; the run goes on with the others. A single malformed offer is logged and skipped (`KeyError`, `TypeError`, `ValueError`).

**Adding a company.** Find the slug in the company's careers URL, check that the board lists offers open to Argentina, and add `{ats, slug, company}` to `ats_boards` (README). Terms of use of these APIs were not reviewed for this document (**Unverified**); they are the same public endpoints the companies' own career pages use.

## Himalayas

[Himalayas](https://himalayas.app/api) lists remote jobs worldwide. It is used for the junior offers the other sources lack. Module: `src/pipeline/sources/himalayas.py`.

**Request.** `GET https://himalayas.app/jobs/api/search` with `country=<country_code>`, `seniority=<levels joined by comma>`, `sort=recent` and `page` (`:118-128`). The levels come from `himalayas_seniority` (`Entry-level` by default). An empty list turns the source off entirely and it is not counted when deciding if "every source failed".

**Stopping rule.** Pages are newest first. Fetching stops at the first empty page, or at the first page whose oldest offer is older than `now - MAX_AGE_DAYS` (`:138`), or after `MAX_PAGES = 10`. Because it stops early, the list is never "complete", which is why closed offers are detected differently (below).

**What is kept.** Offers whose title contains a tech keyword; volunteer offers and offers whose id exceeds 200 characters are dropped. All offers are `remote`. The `url` is the offer's `applicationLink` unchanged. Seniority is the lowest Himalayas level named, with Entry-level promoted to `trainee` for internships. The rule-based seniority can be wrong: Himalayas sometimes tags roles like "Founding Engineer" as Entry-level (ROADMAP "Known limits").

**Authentication.** With `HIMALAYAS_API_KEY` set, requests send `Authorization: Bearer <key>`; the README states this raises the limit to 60 requests per minute. Without a key the source works with lower limits.

**Failure handling.** Any HTTP or parsing failure anywhere in the pagination returns no offers and counts the source as one failed unit (`:140-142`), even if earlier pages succeeded.

**Terms (from the module docstring and README).** Show Himalayas as the source with a visible link, use `applicationLink` unchanged for Apply, show the offers only on Share IT and never pass them to other boards, and remove them once they close.

## How closed offers are detected (prune)

After publishing, the pipeline asks the backend for every published offer and decides which to delete (`publish.py:39-90`).

```mermaid
flowchart TD
    A["Every offer on the backend<br/>(GET /api/v1/jobs, 100 per page)"] --> B{"source has a<br/>per-offer check?<br/>(himalayas)"}
    B -- yes --> C["GET himalayas jobs/api/{id}"]
    C --> D{"answer"}
    D -- "410 closed" --> DEL[DELETE offer]
    D -- "200 open" --> KEEP[keep]
    D -- "other error or not JSON" --> UNCH["keep, count 'unchecked'"]
    B -- no --> E{"source fetched completely<br/>and non-empty this run?"}
    E -- no --> KEEP
    E -- yes --> F{"offer id in this run's listing?"}
    F -- yes --> KEEP
    F -- no --> DEL
```

- **Get on Board.** Its ids are complete when no category failed or exceeded 5 pages (`gob_failed == 0`). The listing used is every offer fetched, **before** the 7-day filter, so an offer from two months ago that is still listed stays.
- **Greenhouse, Lever, Ashby.** Complete when no board of any ATS failed (`ats_failed == 0`); the pipeline then checks the ATS types that appear in `ats_boards` (`__main__.py:153`). The listing used is every offer that passed the location and tech-title gates, again before the date filter.
- **Himalayas.** Not complete by construction, so each published Himalayas offer is asked for individually: `410` means closed and deletes; success keeps; any other error keeps it until the next run.
- **Empty listing.** A source that returned zero offers is skipped, because that looks like an outage, not like everything closing (`open_ids`, `__main__.py:168`).
- **Manual offers** (`source=manual`) have no source in `open_ids`, so they are never touched; the backend also refuses to let the pipeline's key delete them (403).
- **Dry run** never reads or deletes.

Known limits (README and ROADMAP): a single board or category that answers 200 with an empty or partial list still prunes that company's offers; removing a board or category from the profile deletes its offers on the next run, except that the last board of an ATS type is no longer checked at all (an ATS type absent from `ats_boards` is never pruned, `__main__.py:153`); during a Himalayas outage each published offer is retried three times, which slows the run but never deletes anything.

## Parked sources

Not implemented, by decision (ROADMAP "Parked"):

| Source | Reason |
| --- | --- |
| Remotive | Its API README asks that its jobs not be submitted to third-party websites. |
| LinkedIn, Indeed, Glassdoor | No scraping; only public APIs whose terms allow reuse. The README also excludes recruiter personal data. |
| Big trainee programs (Mercado Libre, Globant, banks) | They run on Workday, Eightfold or their own sites with no documented public API; the admin dashboard covers them by hand. |

A Discord publisher is planned for a later version (ROADMAP "v2"); it is a new output, not a new source.
