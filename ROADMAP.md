# Roadmap

What is done, what comes next, and what is parked. The original plan is the handoff for this pipeline (phases 0 to 4); every item from it that is not done yet is listed here so it is never lost. Update this file in the same commit as the change that moves an item.

## Done

- **Phase 1:** Get on Board source, filters (last 7 days, exclusions), dedupe, ranking by date with a language quota, dry run, publishing to the backend, tests without network.
- **Slice 2:** Greenhouse, Lever and Ashby company boards; multi-stage Dockerfile; GitHub Actions (ruff, pyright, pytest).
- **Community profile v1** from the 2026 survey: 3 reserved slots for trainee, junior and semi senior offers; at most 2 offers per company in the top N.
- **Seniority and stack** detected by rules for every offer; the website shows and filters them.
- **Closed offers** deleted every run (daily cron): by absence for sources listed completely, per offer for Himalayas (410).
- **Himalayas** as a source of entry-level offers.
- **Phase 2, first step:** a Spanish summary per top offer through OpenRouter's free router, with the `openai` SDK and `instructor` (validated answer, asked again on error, fallback models, structured summary when it fails).
- [x] **Phase 2, full schema:** `extract.py` extracts `seniority`, `stack`, `remoto_latam`, `salario`, `ingles`, `resumen_es`, `score` (0–10 against `profile.yaml`), and `motivo_score` in one request per top offer. The extracted fields appear in dry-run Markdown; only the summary changes in the published offer.

- [x] **Phase 2, observability:** Langfuse traces, off when either credential is empty.

## Waiting on the owner

These need a person; everything else in this file can be done without one.

1. **Label the eval rows with the team** following `docs/labeling-guide.md`: everyone labels the shared rows 67-80, rows 1-66 are split; each person runs `uv run python -m evals.review --reviewer <name> --rows <ranges>` and pushes their `evals/labels/<name>.jsonl`; then run `uv run python -m evals.merge_labels`, discuss the disagreements, and re-run it. If kappa for `relevant` is under about 0.6, improve the guide before labeling the rest.
2. **Model comparison** (after step 1): pick 2 or 3 free OpenRouter models and run `uv run python -m evals.run_evals --model <id>` for each; the free plan's daily request limit may need several days for 80 rows. The numbers go in the README.
3. **Decide the default ranking** with those numbers: keep `RANK_BY=date` or switch to `score` (one LLM call per candidate, up to `LLM_MAX_CANDIDATES`).
4. **Phase 4, when you decide to publish:** push the three repositories, open the pull requests, and set on Railway `JOBS_API_KEY` (backend) and, for this cron service, `DRY_RUN=false`, `BACKEND_API_KEY`, `HIMALAYAS_API_KEY`, `OPENROUTER_API_KEY`, `LANGFUSE_*` and `RANK_BY`.

## Next

### Phase 4, staging and production (blocks everything else being seen)

- [ ] Push the three repositories and open their pull requests (backend `feat/jobs`, frontend `feat/jobs`, this repository on GitHub).
- [ ] Backend on Railway: set `JOBS_API_KEY`; the migration runs on start.
- [ ] This service on Railway as a cron job, daily `0 12 * * *`, with `DRY_RUN=false`, `BACKEND_API_KEY`, `HIMALAYAS_API_KEY`, `OPENROUTER_API_KEY`.
- [ ] Community feedback (clicks or reactions) as a ranking signal.

### Phase 2, the rest of the LLM extraction

- [ ] Ranking by the LLM score plus diversity, instead of only by date (implemented behind `RANK_BY=score`; default switch pending evals).
- [ ] Decide which LLM fields replace the rule-based ones (seniority, stack) once phase 3 measures both.

### Phase 3, evaluation

- [ ] 50 to 100 hand-labelled offers in `evals/dataset.jsonl` (harness done, labels pending review).
- [x] Metrics: extraction accuracy per field, invented-salary rate, precision@10 of the ranking.
- [ ] Compare 2 or 3 free models and put the numbers in the README.
- [x] No real LLM calls in CI.

### v2

- [ ] Discord publisher (postponed by decision, not by blocker).
- [ ] Optional experiment, on a separate branch: the same extraction with LangChain's `with_structured_output` against the phase 3 set, comparing valid JSON rate, latency and lines of code.

## Review findings (2026-11-30)

From the documentation pass. "Confirmed" means the code was checked; the rest are reported and need a look before fixing.

Likely bugs:
- [x] **Confirmed:** `sources/getonbrd.py` catches only `httpx.HTTPError` per category; a 200 with a non-JSON body (`ValueError`) crashes the whole run instead of failing one category, unlike `ats.py` and `himalayas.py`. Fixed in a5f743f.
- [x] **Confirmed:** `__main__.py` checks `BACKEND_API_KEY` only after extraction, so a misconfigured cron spends the free LLM quota and then exits 1. Check it before fetching when not in a dry run. Fixed in a6139c9.
- [x] The same top offers are extracted every day on the date path and the backend's 409 discards the new summary: wasted quota. Skip extraction for offers already published. Fixed in a6139c9.
- [x] Prune covers only ATS types still in `ats_boards`; removing the last Lever board leaves Lever offers published forever. Fixed in a6139c9 (the guard may block it, see Known limits).
- [x] `title` and `company` are not truncated to the backend limits (200 and 150), so a long one gets a 422. Fixed in 94b160b (an over-long `url` is skipped).
- [x] Greenhouse modality comes only from title and location, so a remote role in "Buenos Aires" shows as onsite. Fixed in a5f743f.
- [x] The location regex accepts "Córdoba, Spain" (matches `córdoba` anywhere). Fixed in a5f743f.
- [x] `--limit 0` silently means `TOP_N`; negative values are not validated. Fixed in a6139c9 (`--limit` and the count settings must be at least 1).
- [x] Spanish summaries heavy with tech terms can be classified as English and re-asked. Fixed in 94b160b.
- [x] README says CI runs on every push; it runs on pushes to `main` and on pull requests. Fixed in 94b160b.

Refactor and improvement:
- [x] Retries for the backend POST, GET and DELETE (only `get_json` retries). Fixed in a6139c9.
- [x] One `fetch_all` shared by `_run` and `evals.build_dataset` (the gather block is duplicated); shared `_TAG` and modality labels across sources. Fixed in a6139c9 (`fetch_all`) and a5f743f (`sources/common.py`).
- [x] One seniority vocabulary (`semi_senior` in rules, `semi-senior` in `Extraction`). Fixed in dd47c44 (`semi_senior` everywhere).
- [x] Close the `AsyncOpenAI` client in `extract`. Fixed in a6139c9.
- [x] Eval prediction cache keyed by model, prompt and job text, not only by model id. Fixed in 94b160b.
- [x] A prune guard: refuse to delete more than a share of a source's offers in one run. Fixed in a6139c9 (`PRUNE_MAX_SHARE`); pinned by tests in 894413c.
- [x] Tests for `http.get_json` retries, `load_profile` and `Settings` defaults, and the location regex. Fixed in a6139c9 (`test_http.py`, `test_settings.py`) and a5f743f (`test_ats.py`).

## Known limits

- The LLM score is generous with senior roles (a senior SAP offer got 7/10 in a live run); the evals should show whether the prompt needs the seniority focus spelled out.
- A single company board or Get on Board category that answers 200 with an empty or partial list can still prune that company's offers, but the prune guard now caps it: when a source with 4 or more published offers would lose more than `PRUNE_MAX_SHARE` (default half) in one run, none of that source is deleted and an error is logged.
- An empty board is skipped only when its whole ATS type listed nothing: if one board of a type answers `jobs: []` while another board of the same type lists offers, the empty board's offers are deleted (within the guard).
- Removing a board or category from `profile.yaml` deletes its published offers on the next run, subject to the guard. Removing the last board of an ATS type with 4 or more published offers is blocked every run (an error is logged daily); run once with `PRUNE_MAX_SHARE=1` or delete those offers from the dashboard.
- Lever offers whose location lists several Argentine cities joined with ` / ` and no `Argentina` text are rejected by the Córdoba/Rosario rule unless the offer's `country` is `AR`.
- Himalayas sometimes tags roles like "Founding Engineer" as Entry-level, so they show as junior.
- During a Himalayas outage each published offer is retried 3 times, which slows the run (it never deletes anything).
- Offers published before the seniority and stack columns have no label until they close.

## Parked

- **Remotive:** its API README asks not to submit its jobs to third-party websites.
- **LinkedIn, Indeed, Glassdoor:** no scraping; only public APIs whose terms allow it.
- **Big trainee programs** (Mercado Libre, Globant, banks): they run on Workday, Eightfold or their own sites with no documented public API; the dashboard covers them by hand.
