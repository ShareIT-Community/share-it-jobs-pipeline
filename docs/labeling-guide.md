# Labeling guide

This guide is for the Share IT team members who label the evaluation dataset (`evals/dataset.jsonl`). The labels are the ground truth the LLM is graded against, so two people looking at the same offer should reach the same answer. When they do not, the guide is what needs fixing, not the person.

Read [evaluation.md](evaluation.md) first if you want to know how the labels are used. You do not need it to label.

## The workflow

```mermaid
flowchart LR
    A["You: evals.review<br/>--reviewer your-name --rows ..."] --> B["evals/labels/your-name.jsonl<br/>(only your file)"]
    B --> C["Reviewer branch and PR into main"]
    C --> D["Maintainer: evals.merge_labels"]
    D -->|"everyone agrees"| E["evals/dataset.jsonl<br/>reviewed: true"]
    D -->|"disagreement"| F["Discuss and submit label corrections"]
    F --> C
```

### Reviewers: submit your own label file

1. Pick your reviewer ID once: lowercase letters, digits and dashes (`kani`, `juan-p`). Use the same ID every time. Start from an up-to-date `main` and create your own branch. The commands below are Kani's example; replace `kani` with your ID.
   ```bash
   git switch main
   git pull --ff-only origin main
   git switch -c evals/kani-shared
   ```
2. Start with the shared rows. For the individual round, create a new branch from the updated `main` (for example, `evals/kani-individual`) and use your individual range from [Who labels what](#who-labels-what).
   ```bash
   uv run python -m evals.review --reviewer kani --rows 67-80
   ```
   It opens http://127.0.0.1:8765. You only see your rows and your own answers, never someone else's: the point is that each judgement is independent.
3. For each offer, read the description, check each proposed label against its evidence quote, correct what is wrong, decide `relevant`, and save (`a`). Shortcuts: `y`/`x` relevant yes/no, `n`/`p` next/previous, `u` next unreviewed.
4. Commit and push only your label file, then open a pull request into `main`. Do not push directly to `main` or include changes to `evals/dataset.jsonl` in your PR.
   ```bash
   git add evals/labels/kani.jsonl
   git commit -m "chore(evals): add Kani's shared labels" -- evals/labels/kani.jsonl
   git push -u origin evals/kani-shared
   ```

You can stop any time; saved rows stay saved and the page resumes at your next unreviewed row. Saving the same row again replaces your previous answer.

### Maintainer: merge PRs, then merge labels

1. After everyone submits the round, merge the label PRs into `main`. Update your local `main`, then create a separate branch for the combined dataset:
   ```bash
   git switch main
   git pull --ff-only origin main
   git switch -c evals/merge-shared-labels
   uv run python -m evals.merge_labels
   ```
2. Check the agreement report. The command updates `evals/dataset.jsonl` locally; it does not merge Git branches. If there are disagreements, discuss them and have reviewers submit corrections to their own files. Set aside the generated dataset changes, then update the integration branch from `main` and rerun after the correction PRs are merged.
3. When the report is ready, commit only `evals/dataset.jsonl` and open a separate PR into `main`. Repeat for the individual round with a new branch name.

## Who labels what

Everyone labels **rows 67-80**. Those shared rows measure how much labelers agree (the merge prints the percentage per field and Cohen's kappa for `relevant`); none of them appears in this guide's examples, so the guide does not give their answers away. Each of the remaining rows (**1-66**) has one assigned labeler:

| Person | Rows |
|---|---|
| Kani | 1-17, 67-80 |
| Vic | 18-34, 67-80 |
| Mau | 35-50, 67-80 |
| Santi | 51-66, 67-80 |

Label the shared rows first. If agreement on `relevant` over rows 67-80 is low (kappa under about 0.6), stop, discuss the disagreements, and improve this guide before labeling the rest.

## Relevant: would this offer belong in the community's top 10?

The pipeline publishes about 10 offers a day to the Share IT site. `relevant: true` means "a Share IT member could realistically apply to this, and it deserves one of those slots".

### Who the community is

From the 2026 community survey (125 answers):

- **Where:** Argentina 75%, Mexico 7%, Colombia 6%, Venezuela 6%.
- **Situation:** working in IT 40%, looking for a first IT job 24%, experienced and looking 19%, studying 12%, changing role 5%.
- **Experience:** none 20%, trainee 12%, junior 16%, mid 23%, senior 17%, lead 7%. About half are junior or less.
- **Roles:** data and AI 38%, web development 31%, students 8%, QA 4%, management 4%, security and DevOps 3%, cloud 3%, product and UX 1%.

Early-career offers are scarce: in one 30-day sample there was 1 junior offer against 51 senior or above. That is why early-career offers are especially valuable, but senior offers are still relevant: a quarter of the community is senior or lead.

### The checklist

Answer **No** if any of the first four fails. Otherwise answer **Yes**, unless point 5 applies.

1. **Someone in Argentina can apply.** Remote open to Argentina, Latin America, the Americas or worldwide, or onsite or hybrid in Argentina. Remote "US only", "Europe only", or onsite abroad: No. Remote Get on Board offers count as open to Argentina (the source is queried for Argentina).
2. **It is a tech role the community does.** Software development (web, mobile, backend), data and AI, QA, DevOps, SRE, cloud, security, product or UX design, tech management. Sales, support, recruiting, marketing or generic operations: No, even at a tech company.
3. **It is a real job.** A specific role at an identified employer. Gig marketplaces and per-task work (AI training tasks, data labeling, "expert talent pools", tutoring paid per task): No.
4. **The language is feasible.** Spanish or English requirements are fine, at any English level. A third language at a professional level (for example advanced German): No.
5. **Clearly poor conditions.** Unpaid, or pay that is obviously far below the market for the role: No. Missing salary is **not** a reason; most offers do not publish it.

Level is **not** on the checklist: a senior or lead offer that passes 1-4 is relevant. Do not mark an offer No because you personally would not take it.

**If you are still unsure** after the checklist, ask: "Would I post this in the Share IT channel tomorrow?" Save that answer and move on; disagreements are found and discussed later, that is what the shared rows are for.

### Examples from the dataset

| Offer | relevant | Why |
|---|---|---|
| Associate GTM AI Engineer, TuxCare (remote, LATAM) | Yes | Open to LatAm, AI engineering, entry level, English B2. |
| Senior Site Reliability Engineer (remote, open to Argentina) | Yes | Senior is fine; passes 1-4. |
| SAP Datasphere Engineer, Improving (Remoto, Get on Board) | Yes | Get on Board remote is open to Argentina; data role. |
| Data Operations Associate, Expert Talent Pool, Clera (USD 20-40/hour) | No | A talent pool with hourly gig work, not a specific job (3). |
| AI Agent Tester restricted to Europe | No | Cannot be done from Argentina (1). |
| Data labeling or AI training tasks (micro1, TELUS) | No | Per-task gig work (3). |
| An offer asking for advanced German and English C2 (seen in a live run, not in the dataset) | No | Third language at a professional level (4). |

A case to settle as a team: **Junior Machine Learning Engineer at micro1** (row 51). It names an engineering role and a level, but micro1 is a marketplace of contract and per-task work. Read the description, decide with rule 3, and if you disagree, add the outcome to this table.

## The other labels

The page pre-fills a proposal for every field, written by Claude with a quote from the description as evidence. Treat it as a suggestion: check the quote and correct what is wrong. Label only what the text says.

| Field | Values | Rule |
|---|---|---|
| `seniority` | `junior`, `semi_senior`, `senior`, `lead`, `desconocido` | junior: trainee, intern, junior, entry-level, associate or 0-2 years. semi_senior: mid-level, semi senior, about 2-4 years. senior: senior in the title or 5+ years. lead: lead, staff, principal, head, or manager of engineers. desconocido when neither the title nor the requirements say. The title wins over years, except "Associate" asking 3+ years, which is semi_senior. |
| `stack` | list | Technologies named in the title or description: languages, frameworks, libraries, databases, cloud services, dev and data tools. Use canonical names (`Node.js`, `PostgreSQL`, `AWS`). No soft skills, no methodologies (Agile, Scrum), no generic words ("APIs", "cloud") unless a named product. |
| `remoto_latam` | `si`, `no`, `desconocido` | si: remote and the text or location allows Argentina, Latin America, the Americas or worldwide (Get on Board remote counts). no: onsite or hybrid outside Argentina, or remote limited to countries that exclude Argentina. desconocido: not clear. |
| `salario` | text or empty | Copy the compensation exactly as written, with currency and period (`USD 2000-3000/mes`). Empty when no amount appears. Never compute, convert or guess; "competitive salary" is empty. |
| `ingles` | `basico`, `intermedio`, `avanzado`, `desconocido` | Only an explicit requirement. basico: basic, A1-A2. intermedio: intermediate, B1-B2, conversational, "good English". avanzado: advanced, fluent, C1-C2, native, "excellent English". A range ("B2/C1") takes the lower bound. An offer written in English with no stated level, or "strong English" with no level: desconocido. |

## When the guide does not cover a case

Label it the way you think is right, then tell the team which row and why. If the team agrees on an answer, add the case to the examples above in the same pull request, so the next person does not have to guess.
