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

## Next

### Phase 4, staging and production (blocks everything else being seen)

- [ ] Push the three repositories and open their pull requests (backend `feat/jobs`, frontend `feat/jobs`, this repository on GitHub).
- [ ] Backend on Railway: set `JOBS_API_KEY`; the migration runs on start.
- [ ] This service on Railway as a cron job, daily `0 12 * * *`, with `DRY_RUN=false`, `BACKEND_API_KEY`, `HIMALAYAS_API_KEY`, `OPENROUTER_API_KEY`.
- [ ] Community feedback (clicks or reactions) as a ranking signal.

### Phase 2, the rest of the LLM extraction

- [ ] Extract the handoff's full schema in the same call as the summary (`extract.py`): `seniority` (`junior`, `semi-senior`, `senior`, `lead`, `desconocido`), `stack`, `remoto_latam` (`si`, `no`, `desconocido`; the ambiguous location cases the rules leave out), `salario` (`null` when the text has none), `ingles` (`basico`, `intermedio`, `avanzado`, `desconocido`), `resumen_es`, `score` (0 to 10 against `profile.yaml`) and `motivo_score`.
- [ ] Ranking by the LLM score plus diversity, instead of only by date.
- [ ] Langfuse traces, off when its environment variables are empty.
- [ ] Decide which LLM fields replace the rule-based ones (seniority, stack) once phase 3 measures both.

### Phase 3, evaluation

- [ ] 50 to 100 hand-labelled offers in `evals/dataset.jsonl`.
- [ ] Metrics: extraction accuracy per field, invented-salary rate, precision@10 of the ranking.
- [ ] Compare 2 or 3 free models and put the numbers in the README.
- [ ] No real LLM calls in CI.

### v2

- [ ] Discord publisher (postponed by decision, not by blocker).
- [ ] Optional experiment, on a separate branch: the same extraction with LangChain's `with_structured_output` against the phase 3 set, comparing valid JSON rate, latency and lines of code.

## Known limits

- A single company board or Get on Board category that answers 200 with an empty or partial list still prunes that company's offers; only a source with no offers at all is skipped.
- Removing a board or category from `profile.yaml` deletes its published offers on the next run.
- Himalayas sometimes tags roles like "Founding Engineer" as Entry-level, so they show as junior.
- During a Himalayas outage each published offer is retried 3 times, which slows the run (it never deletes anything).
- Offers published before the seniority and stack columns have no label until they close.

## Parked

- **Remotive:** its API README asks not to submit its jobs to third-party websites.
- **LinkedIn, Indeed, Glassdoor:** no scraping; only public APIs whose terms allow it.
- **Big trainee programs** (Mercado Libre, Globant, banks): they run on Workday, Eightfold or their own sites with no documented public API; the dashboard covers them by hand.
