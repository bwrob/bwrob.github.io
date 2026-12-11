# Repository Agent Guidelines: Bwrob.dev

Welcome to the codebase for [bwrob.dev](https://bwrob.dev), a personal software
engineering, data systems, and quantitative computing blog built with Quarto.

## 1. Architecture & Tooling Stack

- **Framework**: [Quarto](https://quarto.org/) static site generator (`_quarto.yml`).
- **Runtime & Environment**: Python 3.13 managed via [`uv`](https://docs.astral.sh/uv/).
- **Task Runner**: [Poe the Poet](https://poethepoet.natn.io/) (`poe_tasks.toml`).
  Always use `poe <task>` or `uv run poe <task>` for maintenance operations:
  - `poe code-quality`: Runs `ruff format`, `rumdl fmt`, `prettier` (CSS/SCSS),
    `prettier` (YAML), `taplo` (TOML), `ruff check --fix`, and `pyrefly check`.
  - `poe preview`: Launches local Quarto preview on port 3333 via `hap`.
  - `poe publish`: Runs pre-commit checks and publishes to GitHub Pages (`gh-pages`).
  - `poe render-pdf`: Renders blog posts or curricula to PDF in the `assets/` directory.
- **CLI & Scripting**: Always use [Typer](https://typer.tiangolo.com/) for Python CLI
  tools and utility scripts (e.g. in `scripts/`). Never use `argparse`. Ensure all
  scripts are strictly typed (`typing.Annotated`) and pass `pyrefly check`.
- **Linters & Formatters**:
  - **`prettier`**: CSS, SCSS, and YAML formatter.
  - **`taplo`**: TOML formatter and linter.
  - **`rumdl`**: Markdown and Quarto linter/formatter (`flavor = "quarto"`, line-length
    88).
  - **`ruff`**: Python linter and formatter (`target-version = "py313"`, line-length 88,
    docstring formatting enabled).
  - **`pyrefly`**: Static type checker.

## 2. Content Standards & Conventions

All technical blog posts reside in `posts/`, and course curricula reside in
`teaching/` (e.g. `teaching/2025-python-academy/`).

### Directory & File Structure

- **Folder naming**: `posts/<YY-MM-DD>-<slug>/` (e.g.
  `posts/26-09-20-tmux-cheatsheet/`) or `teaching/<curriculum>/<YY-MM-DD-slug>/`.
- **Entrypoint**: `index.qmd` inside the post folder.
- **Bilingual Editions**: Optional Polish translations use `index-pl.qmd` co-located
  alongside `index.qmd`, paired with a `.lang-switcher` component.
- **Cover art**: `cover.webp` (900×600 px WebP, ~20–60 KB) co-located directly in the
  post folder.
- **Drafts Drawer**: Staged drafts, benchmarks, and prototype notes live in
  `_drafts/`. When ready, promote them using `create-post-stub --from-drafts`.

### Required Frontmatter

```yaml
---
title: "Engaging, Concise Post Title"
description: "1-2 sentence description explaining why this matters to developers."
date: "YYYY-MM-DD"
date-modified: "YYYY-MM-DD"
draft: true
categories: [Dev Env]
image: cover.webp
format-links: [html]
toc-depth: 2
---

![](cover.webp){width="98%" fig-align="center"}
```

### Canonical Category Taxonomy

Assign **exactly one** category per article (never multiple tags) from the canonical
taxonomy to avoid tag fragmentation:

- **`Dev Env`**: Shell, tmux, terminal tools, Linux/macOS workflows.
- **`Python Recipes`**: Idiomatic Python, design patterns, standard library tricks,
  modern typing.
- **`Data Science`**: Polars, PyArrow, Marimo, Pandas, data engineering.
- **`Performance`**: Profiling (Memray), memory optimization, OOM debugging, compiled
  extensions.
- **`Financial Markets`**: Quantitative finance, merger arbitrage, market structure,
  risk modeling.
- **`Pythonic Distractions`**: Recreational math, puzzles, algorithms, creative coding.
- **`Career`**: Software engineering reflections, developer growth.

## 3. Editorial Philosophy & Writing Tone

- **Conversational & Pragmatic**: Write like an experienced engineer talking to a
  colleague over coffee. Avoid academic stuffiness, dry textbook exposition, and generic
  AI filler phrases. Keep it punchy, witty, and grounded.
- **Zero AI Speech**: Strictly eradicate AI-generated writing tropes and clichés:
  - Banned filler words: *delve*, *tapestry*, *testament*, *pivotal*, *beacon*,
    *foster*, *harness*, *leverage*, *plethora*, *demystify*, *unleash*, *game-changer*.
  - Banned structural tropes: "Rule of three" buzzwords (*fast, scalable, and robust*),
    throat-clearing openings (*"In today's fast-paced tech world..."*), superficial
    cheerleading, and patronizing moralizing conclusions (*"Remember, the journey of
    a thousand commits begins with..."*).
  - Write with authentic engineer conviction: state trade-offs, show concrete
    benchmarks, and acknowledge awkward edges or clunky APIs directly.
- **Socratic Method for Teaching**: When explaining complex patterns, algorithms, or
  mechanics, guide the reader through inquiry:
  - Frame a real problem or surprise ("What happens when your dataset exceeds RAM by
    10MB?").
  - Ask guiding questions before presenting the answer ("Why did this line trigger a
    copy instead of a view?").
  - Lead the reader to discover the solution through code experiments and tangible
    observations.
- **Code First**: Provide runnable, copy-pasteable, verified snippets with clear
  annotations (`<1>`, `<2>`) instead of hand-waving pseudocode.

## 4. Post Lifecycle & Skills

The repository includes specialized skills in `.agents/skills/`:

1. **Scaffold a new draft**: Use `create-post-stub` to generate
   `posts/<YY-MM-DD>-<slug>/` with the placeholder cover and template.
2. **Quality & Formatting**: Use `check-quality` to format markdown (`rumdl fmt`) and
   run Python linters.
3. **Editorial Review**: Use `editorial-review` to audit tone, technical clarity, and
   Socratic structure.
4. **Finalize & Publish**: Use `finalize-post` to undraft, bump dates, generate final
   cover art via `generate-post-image`, and verify rendering.
5. **Technical Clarity & Controlled Language**: Use `asd-ste100` to eliminate ambiguity,
   overlong sentences, and misleading phrasing in prompt instructions, tool
   descriptions, or procedural docs using Simplified Technical English.

## 5. Quant Jobs Watch

A daily tracker of Polish quant, risk, and actuarial job listings, published at
`/quant-jobs-watch/`. It is not a Quarto page: `poe build-jobs-panel` builds it.

### Layout

- `dashboards/jobs_panel/`: the page (`index.html` template, `panel.css`,
  `panel.js`) and `build.sh`.
- `scripts/quant_jobs/adapters.py`: one adapter per board, plus the `ADAPTERS`
  registry. Add a source in `ADAPTERS` and give it a link in `BOARDS` in `render.py`.
- `scripts/quant_jobs/refresh.py`: the run loop. It fetches every board, keeps the
  last good data when one fails, and raises alerts for sources that look broken.
- `scripts/quant_jobs/render.py` and `trends.py`: the page, the RSS feed, and the
  Stats charts. Run them with `python -m scripts.quant_jobs.<module>`.

### Reviewing the Heuristics

`poe review-jobs` fetches every board without the quant filter and writes
`/tmp/jobs-unfiltered.json`. Rejected listings get the category `Unmatched`, or
`Excluded` when the not-quant title rule caught them. It never writes the published
snapshot, so never deploy its output.

### Data and History

- Snapshots live only on `gh-pages`, under `quant-jobs-watch/public/`:
  `jobs.json` is the latest, and `snapshots/YYYY-MM-DD.json` is one file per UTC day.
  The deploy restores them before each build. Never rebuild without them.
- A second run on the same UTC day overwrites that day's file: the latest wins.
- `verdicts.json` sits next to `jobs.json`. It records what each listing's
  description said, so each description is read once and not every day. A
  verdict expires after 30 days. Any change to `adapters.py` clears the file.
- `first_seen` is the date a listing first appeared. `tracked_since` is when a
  source's history began. Listings already there on that day are baseline and never
  count as New. Later listings count as New for a week from the date seen.
- Trends are computed from the snapshots when the page is rendered.

### Schedule

GitHub runs schedules from the default branch, which is `quarto-main`. The
workflow `.github/workflows/jobs-panel-refresh.yml` runs at 04:17 UTC and calls
`deploy.yml`. A push to `quarto-main` rebuilds the page from the last
`jobs.json` on `gh-pages` (`JOBS_PANEL_REUSE=1`): it fetches no board and writes no
snapshot. Only the daily run fetches. A daily run goes red after publishing when a
source looks broken.

### Access Policy

Read public career pages only. Respect `robots.txt`, send the QuantJobsWatch user
agent, and never log in or get past bot protection. A site that blocks plain
requests stays unfetched and shows as Unavailable. Use a browser only for sites
that serve their listings to normal visitors.
