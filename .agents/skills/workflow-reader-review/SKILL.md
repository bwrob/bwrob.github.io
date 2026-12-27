---
description: >-
  Review and stress-test blog posts, Python Academy lessons, and site pages through
  simulated reader subagents. Dispatches independent readers in parallel to surface
  jargon barriers, missing domain context, shaky claims, and skimming friction.
  Runs only when explicitly requested because it dispatches several subagents.
  Use when auditing a draft or published post from complementary reader viewpoints.
  Triggers: reader review, simulate readers, review with readers, test readers,
  audience audit, reader feedback.
disable-model-invocation: true
name: workflow-reader-review
---

# Reader Review Workflow (`workflow-reader-review`)

This skill defines the workflow to review articles, lessons, and pages on
[bwrob.dev](https://bwrob.dev) through simulated readers.

Authors know their own domain context and often skip crucial steps or definitions.
This workflow dispatches independent reader subagents with distinct backgrounds to audit
a page before publication.

> [!IMPORTANT]
> This skill uses `disable-model-invocation: true`.
> Run it only when the user explicitly asks for a reader review.

## 1. Five Reader Archetypes

Reviewing an article from one viewpoint leaves blind spots.
Select from five reader kinds tailored to this site:

```mermaid
flowchart TD
    Target["Target Page & Scripts<br/>(posts/, teaching/)"] --> Main["Main Thread Orchestrator"]

    subgraph Parallel["Parallel Reader Subagents"]
        direction TB
        R1["Python Academy Learner"]
        R2["Senior Python Engineer"]
        R3["Quant & Risk Practitioner"]
        R4["Data & Performance Engineer"]
        R5["Skimming Practitioner"]
    end

    Main -->|Parallel Dispatch| R1
    Main -->|Parallel Dispatch| R2
    Main -->|Parallel Dispatch| R3
    Main -->|Parallel Dispatch| R4
    Main -->|Parallel Dispatch| R5

    subgraph Scratch["Report Directory (.temp/reader-review/)"]
        F1["python-learner.md"]
        F2["senior-python-engineer.md"]
        F3["quant-practitioner.md"]
        F4["data-systems-engineer.md"]
        F5["skimming-practitioner.md"]
    end

    R1 --> F1
    R2 --> F2
    R3 --> F3
    R4 --> F4
    R5 --> F5

    F1 --> Synth["Main Thread: Compact Findings & Propose Edits"]
    F2 --> Synth
    F3 --> Synth
    F4 --> Synth
    F5 --> Synth

    Synth --> Report["Synthesis Matrix<br/>(.temp/reader-review/synthesis.md)"]
```

Read [references/readers.md](./references/readers.md) for the full catalog and pairing
guide.

## 2. Execution Procedure

Follow these four steps to run a reader review.

### Step 1: Select Readers for the Target Page

Select two to five readers that match the category and goal of the target page:

- **Python Academy & Tutorials**: Pair **The Python Academy Learner** and **The Skimming
  Practitioner**.
- **Python Recipes & Design Patterns**: Pair **The Senior Python Engineer** and **The
  Skimming Practitioner**.
- **Financial Markets & Risk Posts**: Pair **The Quant & Risk Practitioner** and **The
  Senior Python Engineer**.
- **Data Science & Performance Posts**: Pair **The Data & Performance Engineer** and
  **The Senior Python Engineer**.
- **Full Pre-Publish Audit**: Dispatch all five readers before undrafting a flagship
  post.

### Step 2: Dispatch Independent Reader Subagents in Parallel

Launch the selected readers at the same time in one turn:

1. Build each subagent prompt from [templates/reader_prompt.md](./templates/reader_prompt.md)
   and paste the profile from `references/<reader-slug>.md`.
2. Use read-only `research` subagents if they return their report in the reply message,
   or `self` subagents restricted to writing only `.temp/reader-review/<reader-slug>.md`.
3. Do not edit the target `.qmd` or `.py` files from any reader subagent.
4. Save every reader report to `.temp/reader-review/<reader-slug>.md` using
   [templates/reader_report.md](./templates/reader_report.md).

### Step 3: Synthesize Reader Findings

When all reader subagents finish, collect their reports in the main thread:

1. **Merge Overlapping Points**: Group duplicate complaints from different readers into
   one concrete issue.
2. **Resolve Reader Tensions**: Balance beginner clarity against senior rigor with
   progressive disclosure, `# <1>` code annotations, or brief callouts.
3. **Propose Concrete Edits**: Write `.temp/reader-review/synthesis.md` with prioritized
   findings, exact line references, and proposed fixes.
4. **Stop for User Approval**: Present the synthesis and wait for the user to select
   which edits to apply.

### Step 4: Apply Approved Edits and Check Quality

After the user approves specific items, apply the edits and run the repository checks:

```bash
uv run poe fix
uv run poe code-quality
uv run poe render-changed
```

## 3. Templates and Reader Profiles

- [templates/reader_prompt.md](./templates/reader_prompt.md) — Prompt skeleton for
  dispatching a reader subagent.
- [templates/reader_report.md](./templates/reader_report.md) — Report format for
  individual reader findings.
- [references/readers.md](./references/readers.md) — Overview and pairing guide for all
  five readers.
  - [references/python-learner.md](./references/python-learner.md) — Python Academy
    student and early-career developer viewpoint.
  - [references/senior-python-engineer.md](./references/senior-python-engineer.md) —
    Python 3.12+, typing, stdlib, and architecture viewpoint.
  - [references/quant-practitioner.md](./references/quant-practitioner.md) — Quantitative
    finance, market conventions, and risk-system viewpoint.
  - [references/data-systems-engineer.md](./references/data-systems-engineer.md) —
    Polars, PyArrow, memory layout, and benchmark rigor viewpoint.
  - [references/skimming-practitioner.md](./references/skimming-practitioner.md) —
    Time-pressed reader scanning hooks, headings, diagrams, and code snippets.
