# Evaluation

## Why evaluate

A language model's output looks fluent whether or not it is right. Without measurement, "the AI works" is an impression. An *eval* (evaluation) is a repeatable test of a model against answers a human has checked, producing numbers you can compare across models, prompts and settings. Here it answers questions the ROADMAP leaves open: which free model is most accurate, does it invent salaries, and does ranking by the LLM score pick better offers than ranking by date (which decides the `RANK_BY` default).

Unit tests in `tests/` check that the code behaves; evals check that the **model** is good. Evals call real models, so they run by hand and never in CI (CI uses mocked responses).

## Workflow

```mermaid
flowchart LR
    A["build_dataset<br/>fetch real offers, draft labels by rules<br/>(no LLM)"] --> B["evals/dataset.jsonl<br/>reviewed: false"]
    B --> C["Human review<br/>fix labels, set relevant,<br/>reviewed: true"]
    C --> D["run_evals --model X<br/>one extraction per reviewed row"]
    D --> E["evals/results/X.jsonl<br/>(predictions, resumable)"]
    D --> F["evals/results/X.metrics.json<br/>+ printed report"]
```

1. Build a draft: `MAX_AGE_DAYS=30 uv run python -m evals.build_dataset --limit 80`. A wider window is needed because 7 days yields only about 27 offers (README). It fetches with the same `fetch_all` as the pipeline run (`evals/build_dataset.py:60`), so the sample has the same source rules.
2. Review labels by hand in `evals/dataset.jsonl`.
3. Run: `uv run python -m evals.run_evals --model provider/model:free` (needs `OPENROUTER_API_KEY`).

## Dataset format

`evals/dataset.jsonl` is *JSON Lines*: one JSON object per line, each a `DatasetRow` (`evals/dataset.py:24`):

```json
{"id": "himalayas:companies/acme/jobs/dev", "job": { ...RawJob fields + "description"... },
 "labels": {"seniority": "junior", "stack": ["Python"], "remoto_latam": "desconocido",
            "salario": null, "ingles": "desconocido", "relevant": null},
 "reviewed": false}
```

| Field | Meaning |
| --- | --- |
| `id` | `<source>:<external_id>`. Never edit it: it ties the row to its predictions. |
| `job` | The normalized offer, **including the full description** (normally excluded from `RawJob`). It is the exact input the model sees, so do not edit it. |
| `labels` | The correct answers you record (below). |
| `reviewed` | `true` only when every label was checked by a person. |

Labels (`Labels`, `dataset.py:15`):

| Label | Values | What to record |
| --- | --- | --- |
| `seniority` | `junior` (includes trainee), `semi_senior`, `senior`, `lead`, `desconocido` | The level the posting asks for. Spelled `semi_senior` (underscore) like `Extraction` and the backend; a dataset file still using `semi-senior` fails to load. |
| `stack` | list of strings | Technologies the offer names; empty if none. |
| `remoto_latam` | `si`, `no`, `desconocido` | `si` if remote work from Latin America is allowed. |
| `salario` | string or `null` | The explicit amount or range **as written** in the description; `null` if absent. |
| `ingles` | `basico`, `intermedio`, `avanzado`, `desconocido` | Required English level. |
| `relevant` | `true`, `false`, `null` | Would this offer belong in the community's top 10? `null` until decided. |

### Proposed labels and the review page

`evals/proposals.jsonl` is an optional set of review hints, with at most one proposal per offer ID. Rebuilding the dataset refreshes only the dataset: new offers may have no proposal, and proposals for removed offers are ignored. The review page still shows the job and its draft labels when no proposal is available. Verify any proposed evidence against the current description, particularly after a rebuild.

The checked-in proposals were written by Claude. Each includes `evidence`: short quotes for fields such as `seniority`, `remoto_latam`, `salario` and `ingles`. Two rules were applied on top: remote Get on Board offers are `remoto_latam: si`, because the source is queried with `country_code=AR` and returns only offers open to Argentina; and "strong English" with no stated level is `ingles: desconocido`. Proposals never count as human labels on their own.

Labeling is a team task; the rules for each field and for `relevant` are in the [labeling guide](labeling-guide.md).

`uv run python -m evals.review --reviewer <name> [--rows 1-22,67-80] [--port 8765]` (`evals/review.py`) serves a local page on 127.0.0.1 only. It shows only the given rows (1-based, inclusive; all rows by default) and only this reviewer's own answers, never another reviewer's, so each judgement is independent. For each row it shows the offer and its description, the proposal with its evidence, and the rule-based draft for comparison (changed fields are highlighted). Saving validates the labels with the same `Labels` model, requires `relevant`, and appends one line to `evals/labels/<name>.jsonl` (`id`, `labels`, `reviewer`, `saved_at`); the last line per id wins. It never writes `evals/dataset.jsonl`, and each person writes only their own file, so several people can push their work without git conflicts. Keys: `a` accept and save, `y`/`x` relevant yes/no, `n`/`p` next/previous, `u` next unreviewed.

`uv run python -m evals.merge_labels [--json]` (`evals/merge_labels.py`) turns the label files into the dataset, through `write_dataset` (atomic):

- if the latest record for a row does not set `relevant` to true or false, the command names the reviewer file and row and stops without changing the dataset;
- a row labelled by one reviewer, or by several who agree on every field (stack compared as case-insensitive sets), becomes `reviewed: true` with those labels and `reviewed_by: [names]`;
- a row where reviewers disagree keeps its dataset values, stays `reviewed: false`, and is printed with each reviewer's value for each differing field, to be discussed; one reviewer then re-saves and the merge is run again;
- rows nobody labelled are left as they are, so rows reviewed by hand in the file stay reviewed.

It also prints how much reviewers agree (`evals/agreement.py`): the percent agreement per field over rows with two or more reviewers, and Cohen's kappa for `relevant` for each pair of reviewers with at least 5 shared rows. Kappa corrects raw agreement for the agreement two people would reach by chance: 1 is perfect, 0 is chance level; below about 0.6 the guide is not clear enough yet.

```mermaid
flowchart LR
    P["evals/proposals.jsonl<br/>(Claude, with evidence)"] --> R["evals.review page<br/>--reviewer --rows"]
    D["evals/dataset.jsonl<br/>rule-based drafts"] --> R
    R -->|"person accepts or corrects,<br/>sets relevant"| L["evals/labels/name.jsonl<br/>(one file per person)"]
    L --> M["evals.merge_labels"]
    M -->|"agreed: reviewed true,<br/>atomic rewrite"| D
    M -->|"disagreements and<br/>kappa report"| T["team discussion"]
```

### How labels are drafted, and why `reviewed: true` matters

`build_dataset.draft` (`:19-28`) pre-fills only what rules can supply: `seniority` (the rule-based value, with `trainee` folded into `junior`), `stack` and `salario` (from the source's structured salary). Everything else starts as `desconocido` or `null`. These drafts come from the same rules the model is compared against, so scoring a model against unreviewed drafts would measure agreement with the rules, not correctness.

Hence:

- **Metrics use only rows with `reviewed: true`** (`metrics.py:34`). Unreviewed rows are ignored even if they have predictions.
- A row cannot be marked reviewed while `relevant` is `null` (`dataset.py:36-41`; loading the file fails with `Set relevant to true or false before marking a row reviewed`).
- Rebuilding keeps every reviewed row and replaces the drafts (`merge`, `:31-34`). Because unreviewed rows are replaced, finish a batch and set `reviewed` before rebuilding, or you will lose labels you typed on unreviewed rows.
- `--include-unreviewed` lets a smoke run produce predictions for drafts, but they never enter the metrics.

## The metrics

Computed by `evals/metrics.py:evaluate`, over reviewed rows that have a successful prediction ("scored rows"). A metric with nothing to measure is `null`, not `0`.

### Coverage fields

- `reviewed_rows`: reviewed rows in the run.
- `predicted_reviewed_rows`: how many of them have a prediction.
- `failed_rows`: reviewed rows whose extraction failed **in this run** (invalid after 3 attempts or an API error). Failures from earlier runs are not remembered.
- `rate_limited`: the run stopped early on a 429.

Read these first: a high accuracy over 5 rows means little.

### Accuracy (seniority, remoto_latam, ingles, salario)

Share of scored rows where the prediction equals the label **exactly**.

*Example*: 4 scored rows, seniority labels `junior, senior, junior, lead`, predictions `junior, senior, semi_senior, lead`. Three match: accuracy = 3/4 = 0.75.

For `salario`, exact means the identical string, or both `null`. Free-form salary text is rarely identical, so expect this number to be low.

### Stack precision, recall and F1

Compares sets of technologies, case-insensitively, **pooled across all rows** (summing counts first, then dividing).

- *Precision*: of the technologies the model named, what fraction were in the label? It drops when the model adds technologies.
- *Recall*: of the labelled technologies, what fraction did the model find? It drops when the model misses some.
- *F1*: the harmonic mean, `2*TP / (predicted + labelled)`, a single number that is low if either is low.

*Example*: row A label `{python, docker}`, prediction `{Python, AWS}`: true positives 1, predicted 2, labelled 2. Row B label `{react}`, prediction `{React}`: true positives 1, predicted 1, labelled 1. Pooled: TP = 2, predicted = 3, labelled = 3. Precision = 2/3 = 0.67, recall = 2/3 = 0.67, F1 = 2x2 / (3+3) = 0.67.

### Invented-salary rate

Among rows labelled `salario: null` (the posting states no salary), the fraction where the model still returned a salary.

*Example*: 5 rows labelled null; the model returned a salary on 1. Rate = 1/5 = 0.2. Lower is better; 0 is ideal. The salary validator ([llm.md](llm.md#the-validators-and-why-they-exist)) already pushes this down, and failed extractions are not counted, so it measures the model's answers **after** validation.

### Precision@10 (model versus date)

Which of the offers a ranking puts in the top 10 are ones a human marked `relevant: true`? It is computed twice on the same scored rows, using the production `rank` function, so slots, language quota and the company cap apply:

- `model`: ranked by the model's score (`by_score=True`), ties by date;
- `date`: ranked by date only, the current production default.

Precision@10 = (relevant offers in the top) / (offers returned, at most 10).

*Example*: the model ranking returns 10 offers and 6 are relevant: 0.6. If only 7 offers could be returned and 4 are relevant: 4/7 = 0.57. This benchmark isolates ranking on rows with predictions; it is not a test of the complete production policy.

### Ranking policy replay

`ranking_policy_replay` applies the production ranking rules to the reviewed rows in the run. Date ranking considers all those rows. Score ranking considers up to `LLM_MAX_CANDIDATES` newest rows and keeps candidates without a prediction as unscored, ordered by date within their rank group. Both rankings use the configured `TOP_N` and community profile. Check the reviewed candidate count, score coverage, and selection counts alongside the precision for each policy.

This replays selection on a snapshot, not a live run: it does not model fetching, recency filtering or which offers were already published. A small sample might never reach the cutoff; low prediction coverage or a limited sample cannot justify switching the production default.

`Extraction.model_construct` is used to build extractions from saved predictions without re-validating them (`metrics.py:55`), because validation needs the original description and predictions were already validated when they were produced.

## Running and resuming

```bash
uv run python -m evals.run_evals --model provider/model:free
uv run python -m evals.run_evals --limit 20                  # first 20 eligible rows
uv run python -m evals.run_evals --include-unreviewed --limit 5   # smoke test
```

- Without `--model`, `LLM_MODEL` is used. No fallback models are sent, so the results belong to the id you named. With `openrouter/free` the router picks a different free model per request, so those numbers mix models (**the file name does not show which**).
- Each prediction is written to `evals/results/<name>.jsonl` and flushed immediately. `<name>` is the sanitized model id plus a hash. The metrics are in `<name>.metrics.json` and printed. `evals/results/` is git-ignored.
- On a rate limit the run stops and writes the metrics for what exists. **Run the same command again later** and it skips saved predictions and retries only the rest. Failed rows are not saved, so they are retried too.
- A prediction is reused only when its key matches the model, messages, validation context, extraction schema, retry count and validation revision. Changes to the prompt or to the portion of the job description sent to the model refresh affected rows. Stale results are not scored while they await a new prediction. When changing validator behavior without changing the schema, bump `EXTRACTION_VALIDATION_VERSION`.
- Older cache keys need one refresh under the current scheme, which costs quota (see below). A refreshed prediction is appended to the file; the latest line for an ID wins.

## Comparing models

Run the same reviewed dataset against each candidate and compare the `.metrics.json` files:

1. Pick 2 or 3 free OpenRouter ids.
2. Run `run_evals --model <id>` for each, finishing any rate-limited runs.
3. Compare in this order: coverage (`predicted_reviewed_rows` and `failed_rows`, a model that fails often is unusable), `invented_salary_rate` (lower), `accuracy` per field, stack F1, then `precision_at_10.model` against `.date`.
4. The ROADMAP says the numbers should go in the README; this has not been done yet.

## Quota cost

Each row without a current saved prediction (new, changed since it was predicted, or saved before keys existed) costs 1 to 3 OpenRouter requests (validation retries count). With 80 reviewed rows, one model costs between 80 and 240 requests. OpenRouter's free daily request limit applies; its exact value was not verified here, and the ROADMAP warns that 80 rows may take several days (resume with the same command). Only reviewed rows are sent by default, so the cost grows as you review. Evals are the main consumer of free quota besides the daily pipeline run itself; avoid running both at once on the same key.

## Current state

`evals/dataset.jsonl` holds 80 draft rows and, per the ROADMAP, none reviewed yet; hand review is the first item of "Waiting on the owner". With zero reviewed rows every metric is `null` (the saved `evals/results/*.metrics.json` of a smoke run shows this).
