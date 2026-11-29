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

1. **Review the eval labels** in `evals/dataset.jsonl` (80 draft rows). For each row: fix `seniority`, `stack` and `salario` (pre-filled by rules), set `remoto_latam` (`si`, `no`, `desconocido`) and `ingles` (`basico`, `intermedio`, `avanzado`, `desconocido`), which all start as `desconocido`, set `relevant` to `true` or `false` (would this offer belong in the community's top 10?), then set `reviewed: true`. Metrics count only reviewed rows; rebuilding the dataset keeps them.
2. **Langfuse keys:** create a free project at cloud.langfuse.com and put `LANGFUSE_PUBLIC_KEY` and `LANGFUSE_SECRET_KEY` in `.env`; then run `uv run python -m pipeline --dry-run --limit 3` and check the trace (`pipeline-run`, `extract` spans, `llm_score`).
3. **Model comparison** (after step 1): pick 2 or 3 free OpenRouter models and run `uv run python -m evals.run_evals --model <id>` for each; the free plan's daily request limit may need several days for 80 rows. The numbers go in the README.
4. **Decide the default ranking** with those numbers: keep `RANK_BY=date` or switch to `score` (one LLM call per candidate, up to `LLM_MAX_CANDIDATES`).
5. **Phase 4, when you decide to publish:** push the three repositories, open the pull requests, and set on Railway `JOBS_API_KEY` (backend) and, for this cron service, `DRY_RUN=false`, `BACKEND_API_KEY`, `HIMALAYAS_API_KEY`, `OPENROUTER_API_KEY`, `LANGFUSE_*` and `RANK_BY`.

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

## Known limits

- The LLM score is generous with senior roles (a senior SAP offer got 7/10 in a live run); the evals should show whether the prompt needs the seniority focus spelled out.
- A single company board or Get on Board category that answers 200 with an empty or partial list still prunes that company's offers; only a source with no offers at all is skipped.
- Removing a board or category from `profile.yaml` deletes its published offers on the next run.
- Himalayas sometimes tags roles like "Founding Engineer" as Entry-level, so they show as junior.
- During a Himalayas outage each published offer is retried 3 times, which slows the run (it never deletes anything).
- Offers published before the seniority and stack columns have no label until they close.

## Parked

- **Remotive:** its API README asks not to submit its jobs to third-party websites.
- **LinkedIn, Indeed, Glassdoor:** no scraping; only public APIs whose terms allow it.
- **Big trainee programs** (Mercado Libre, Globant, banks): they run on Workday, Eightfold or their own sites with no documented public API; the dashboard covers them by hand.
