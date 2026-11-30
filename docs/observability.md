# Observability

*Observability* is the ability to understand what a running system did from the information it leaves behind. The pipeline leaves two kinds: **logs** (always) and **traces** in Langfuse (optional).

## Logging

Configured in `main()` (`src/pipeline/__main__.py:206-209`):

- level `INFO`, format `LEVEL logger: message`, destination **stderr**. Offers printed by a dry run go to **stdout**, so `python -m pipeline --dry-run > out.txt` captures only the offers;
- the `httpx` logger is raised to `WARNING`, because it would otherwise print one line per HTTP request.

Messages you will see, from the code:

| Level | Example | Source |
| --- | --- | --- |
| INFO | `fetched 120, recent 34, top 10 (0 sources failed)` | `__main__.py:133` |
| INFO | `published: {'created': 7, 'duplicate': 3}` | `__main__.py:147` |
| INFO | `closed offers: {'deleted': 2}` (also `blocked`, `unchecked`, `failed` when they happen) | `__main__.py:170` |
| WARNING | `getonbrd: category X has more than 5 pages` | `getonbrd.py:137` |
| WARNING | `extraction for <id> failed after 3 attempts: ...` | `extract.py:113` |
| WARNING | `OpenRouter rate limit reached: the rest keep their summaries` | `extract.py:174` |
| WARNING | `RANK_BY=score requires OPENROUTER_API_KEY; falling back to date ranking` | `__main__.py:90` |
| WARNING | `reading published offers failed: ...` | `__main__.py:97` |
| WARNING | `Langfuse could not <operation> (<ErrorType>)` | `tracing.py:29` |
| ERROR | `getonbrd: category X failed: ...`, `<ats>/<slug>: board failed: ...`, `himalayas: search failed: ...` | sources |
| ERROR | `every source failed`, `BACKEND_API_KEY is required to publish` | `__main__.py:83,73` |
| ERROR | `prune blocked for <source>: N of M published offers would be deleted (limit 0.5)` | `publish.py:100` |
| ERROR | `publish <id> failed: ...` / `publish <id>: HTTP <status> ...`, `delete <id> ...`, `pruning closed offers failed: ...` | `publish.py`, `__main__.py:172` |

On Railway the process output is captured as the service's logs.

## Tracing with Langfuse

**Langfuse** is an observability product for LLM applications. It stores *traces*: a trace is the record of one unit of work, made of nested *observations*. Terms used below:

- **Span**: a timed step with an input, an output and metadata.
- **Generation**: a span specialised for one LLM call: model name, prompt messages, output, token usage and latency.
- **Score**: a number attached to a trace or observation, for example a quality rating. Langfuse can chart and filter by score.
- **Flush**: send buffered events now. The Langfuse SDK batches events in the background; a short-lived process like this must flush before exiting or the last events are lost (`__main__.py:59-61`).

### Enabling it

Set **both** `LANGFUSE_PUBLIC_KEY` and `LANGFUSE_SECRET_KEY` (from a Langfuse project; a free cloud project is enough). If either is empty, tracing is off and no `langfuse` code runs (`tracing.make_tracer`, `tracing.py:32-43`). `LANGFUSE_HOST` defaults to `https://cloud.langfuse.com`; set it for a self-hosted instance. An empty `LANGFUSE_HOST` (as in `.env.example`) also falls back to the default.

Try it:

```bash
uv run python -m pipeline --dry-run --limit 3
```

Note that tracing also works in dry runs and sends prompts and offer data to the configured Langfuse instance (README "Observability").

### What a trace contains

```mermaid
flowchart TD
    R["span: pipeline-run<br/>metadata: dry_run, fetched, recent, top, sources_failed"]
    R --> E1["span: extract<br/>input: source, external_id, title<br/>output: Extraction JSON or {reason}<br/>score: llm_score"]
    R --> E2["span: extract ..."]
    E1 --> G1["generation: openrouter-completion<br/>model, input messages,<br/>output message, token usage"]
    E1 --> G2["generation (validation retry)"]
```

1. **`pipeline-run`** (`__main__.py:47-57`): one per process run. At the end its metadata is set to the counters `dry_run`, `fetched`, `recent`, `top` and `sources_failed`. If the run raises an exception the span is marked `ERROR` with the exception's type name (`tracing.observation`, `:56-61`).
2. **`extract`** (`extract.py:150-180`): one per offer given to `extract()`: the top N in the date path, up to `LLM_MAX_CANDIDATES` in the score path. Input: `source`, `external_id`, `title`. Output on success: the validated `Extraction` as JSON, and a score named `llm_score` with the 0 to 10 value. Output on failure: `{"reason": ...}` with one of `Offer has no description`, `Skipped after OpenRouter rate limit`, `OpenRouter rate limit`, `Extraction failed after N attempts`, or the SDK error class name.
3. **`openrouter-completion`** (`tracing.py:67-101`): a *generation* for **each** OpenRouter request, including every validation retry. Records the requested `model` and messages, then the answered `model` (which, with `openrouter/free`, reveals which model actually replied), the answer messages, and `usage_details` (input, output and total tokens) when the API returns them. If the request raises (for example a 429) the generation is marked `ERROR` and the error propagates unchanged.

Nesting of generations under their `extract` span relies on the Langfuse SDK's "current observation" context; the UI hierarchy was not verified in a live project (**Unverified**).

### Why it never breaks a run

Every Langfuse call goes through `best_effort`, which catches any exception and logs `Langfuse could not <operation> (<ErrorType>)`. Failing to start tracing, to record, to end an observation or to flush produces a warning, never a crash, and never repeats an LLM request (tests: `test_tracing_failure_does_not_change_extraction_or_repeat_request`). When tracing is off the same code paths receive `None` instead of a span.

### Why the OpenAI drop-in was not used

Langfuse offers a drop-in replacement, `from langfuse.openai import ...`, that traces automatically. The code comment at `tracing.py:68-69` gives the reason: that integration patches the OpenAI library **for the entire process**, so every OpenAI client in the process would be affected. The comment states the goal as keeping untraced runs and provider errors unchanged. Instead `trace_completions` wraps only the `create` method of the one client the pipeline owns, and only non-streaming completions. The wrapper is installed **before** `instructor.from_openai` captures the method (`extract.py:65-68`); reversing that order would make instructor call the untraced original.

### What to look at in the Langfuse UI

- **Traces list**: one row per run. Filter by name `pipeline-run`; the metadata shows how many offers were fetched, how many were recent, how many reached the top, and how many source units failed. `sources_failed` greater than 0 is the first thing to check.
- **A trace's tree**: for each `extract` span, did it return a result or a reason? A run full of `OpenRouter rate limit` or `Skipped after OpenRouter rate limit` means the free quota ran out.
- **Generations**: the number of generations under one `extract` is the number of attempts (1 to 3). Several attempts for most offers suggests the model struggles with the schema or the Spanish rule. Check token counts and latency. Check the `model` to see which free model answered.
- **Scores**: the `llm_score` distribution. If nearly everything scores 7 or more, the score will not discriminate (the ROADMAP notes a generous bias for senior roles).
- **Inputs and outputs**: read the prompt and the answer of a failed offer to see why validation rejected it.

Exact menu names in the Langfuse UI change over time and were not checked.
