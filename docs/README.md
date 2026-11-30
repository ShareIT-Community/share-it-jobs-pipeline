# Documentation

Technical documentation for `shareit-jobs-pipeline`, the program that collects tech job offers for the [Share IT](https://share-it.tech) community and publishes them on its website.

These pages explain what every module, file and feature does, and why it was built that way. They assume no prior knowledge of web scraping, Python, or AI engineering: each concept is defined the first time it appears, and [the glossary](glossary.md) collects all of them.

Everything here was written against the code in this repository. File references use the form `path:line`; line numbers can drift as the code changes, so treat them as a pointer to the right neighbourhood. Statements that could not be checked against the code or an external service are marked **Unverified**.

## Pages

| Page | What it covers |
| --- | --- |
| [overview.md](overview.md) | What the pipeline is, the problem it solves, where it runs, and how it connects to the backend and the website. |
| [architecture.md](architecture.md) | The end-to-end flow of one run, the date and score ranking paths, and the data model, with diagrams. |
| [modules.md](modules.md) | One section per file in `src/pipeline/`, `src/pipeline/sources/` and `evals/`: purpose, functions, callers, edge cases. |
| [sources.md](sources.md) | Each job source (Get on Board, Greenhouse, Lever, Ashby, Himalayas): API used, filters, closed-offer detection, terms of use, parked sources. |
| [llm.md](llm.md) | The AI part: why a language model is used, how structured output is requested and validated, retries, rate limits and ranking by score. |
| [observability.md](observability.md) | Logging and Langfuse tracing: what is recorded, how to enable it, what to look at. |
| [evaluation.md](evaluation.md) | The `evals/` harness: dataset format, labels, metrics with worked examples, how to run and compare models. |
| [configuration.md](configuration.md) | Every environment variable and every `config/profile.yaml` key, with defaults and effects. |
| [operations.md](operations.md) | Running locally, dry run versus publish, Docker, CI, the Railway cron job, failure behaviour and safety rules. |
| [labeling-guide.md](labeling-guide.md) | For the team members who label the evaluation rows: the workflow, who labels what, and the rules for `relevant` and every field. |
| [glossary.md](glossary.md) | Plain-language definitions of every technical term used in these pages. |

## Suggested reading order for beginners

1. [overview.md](overview.md): what problem this solves and the big picture.
2. [glossary.md](glossary.md): skim it once; come back whenever a word is unfamiliar.
3. [architecture.md](architecture.md): the path an offer takes from a source to the website.
4. [sources.md](sources.md): where the offers come from, and why this is not "web scraping".
5. [configuration.md](configuration.md) and [operations.md](operations.md): how to run it safely.
6. [llm.md](llm.md) and [observability.md](observability.md): the AI engineering part.
7. [evaluation.md](evaluation.md): how to measure whether the AI part is any good.
   Labeling the dataset? Read [labeling-guide.md](labeling-guide.md).
8. [modules.md](modules.md): the file-by-file reference, to read next to the code.

The project's top-level [README](../README.md) is the short operator's guide and [ROADMAP](../ROADMAP.md) lists what is done and pending.
