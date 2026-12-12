# Repository Agent Guidelines: Bwrob.dev

Welcome to the codebase for [bwrob.dev](https://bwrob.dev), a personal software
engineering, data systems, and quantitative computing blog built with Quarto.

## 1. Architecture & Tooling Stack

- **Framework**: [Quarto](https://quarto.org/) static site generator (`_quarto.yml`).
- **Runtime & Environment**: Python 3.13 managed via [`uv`](https://docs.astral.sh/uv/).
  Always run commands inside the hermetic environment with `uv run <command>` or
  `uv run poe <task>`. Store temporary or scratch files in `.temp/`.
- **Task Runner**: [Poe the Poet](https://poethepoet.natn.io/) (`poe_tasks.toml`).
  Always use `uv run poe <task>` (inspect available tasks with `uv run poe --help`):
  - `poe fix`: Auto-fixes formatting and lint issues (`ruff`, `taplo`, `rumdl`,
    `prettier` via `prek`). Re-read files modified by `poe fix` or `prek` before
    making further edits.
  - `poe code-quality`: Non-mutating verification gate (WebP check, `ruff`, `taplo`,
    `rumdl`, `typos`, `vale`, `pyrefly`, `zizmor`, `check-skills`, and `pytest`).
    Mirrors CI.
  - `poe vale` / `poe vale-review`: Vale prose lint (fails on errors) / every alert,
    including passive-voice suggestions, for editing. `poe vale-sync` updates the
    style packages pinned in `.vale.ini`.
  - `poe typos` / `poe typos-fix`: Spell-checks English prose and code (`typos.toml`).
  - `poe audit`: Runs `uv audit` against locked dependencies in `uv.lock`.
  - `poe zizmor`: Audits `.github/workflows/` for GitHub Actions security issues.
  - `poe check-skills`: Validates `.agents/skills/` frontmatter and relative links.
  - `poe clean`: Purges stale linter, bytecode, and test caches (preserves `_freeze/`).
  - `poe optimize-image`: Converts/resizes images to WebP (`--cover` for 900×600).
  - `poe preview`: Launches local Quarto preview on port 3333 via `hap`.
  - `poe publish`: Runs `prek` hooks and publishes to GitHub Pages (`gh-pages`).
  - `poe render-pdf`: Renders blog posts or curricula to PDF in `assets/pdf/`.
  - `poe render-changed`: Renders every `.qmd` changed vs `origin/quarto-main`
    (`--dry-run` lists them). Also runs as a `pre-push` hook.
- **Git Hooks**: Managed by [`prek`](https://prek.j178.dev/) (`prek.toml`) with
  concurrent priority stages and `pre-push` gates for `pyrefly` and `zizmor`. Run
  `uv run prek run --all-files` to verify hooks locally.
- **CLI & Scripting**: Always use [Typer](https://typer.tiangolo.com/) for Python CLI
  tools and utility scripts (e.g. in `scripts/`). Never use `argparse`. Ensure all
  scripts are strictly typed (`typing.Annotated`) and pass `pyrefly check`.
- **Linters & Formatters**:
  - **`prettier`**: CSS, SCSS, and YAML formatter (run via `prek`).
  - **`taplo`**: TOML formatter and linter.
  - **`rumdl`**: Markdown and Quarto linter/formatter (`flavor = "quarto"`, prose
    line-length 88, fenced code-block line-length 79, `ruff` embedded code formatting).
    `MD063` (heading case) and `MD044` (proper names) are `unfixable`: they report but
    `poe fix` never rewrites words. Fix by hand or extend `MD063` `ignore-words`.
  - **`ruff`**: Python linter and formatter (`target-version = "py313"`, line-length 88,
    docstring formatting enabled).
  - **`pyrefly`**: Strict static type checker (`pyrefly.toml`; covers `assets/`,
    `scripts/`, `tests/`, and skill scripts).
  - **`typos`**: Spell checker (`typos.toml`; ignores Polish posts/courses and has
    scoped per-file overrides).
  - **`vale`**: Prose linter (`.vale.ini`) for English `posts/`, `teaching/`, and
    `resume/`: `proselint` and `write-good` packages (pinned, synced into
    `.vale/styles/`, gitignored) plus the house style in `.vale/styles/Bwrob/`.
    Polish pages are skipped. Spelling stays with `typos`; banned AI vocabulary stays
    in `tests/prose_rules.toml`.
  - **`zizmor`**: GitHub Actions security auditor (`.zizmor.yml`).
- **Verification & CI Hygiene**:
  - Before finalizing changes, run `uv run poe code-quality` and
    `uv run prek run --all-files`. When `.qmd` pages changed, also run
    `uv run poe render-changed`: `freeze: auto` makes CI re-execute every edited page.
  - After a scripted or multi-file edit, read `git diff --word-diff` for every changed
    paragraph before committing. Tests cannot catch a truncated sentence.
  - When fixing bugs, reproduce the failure with a minimal test first, trace the root
    cause, and check for sibling occurrences before editing. If a fix starts requiring
    layered hacks or fighting the type checker, step back and simplify the design.
  - After pushing, monitor CI with `gh run list --limit 5` and inspect failures via
    `gh run view <run-id> --log-failed`.
- **Multi-Agent Discovery**: `CLAUDE.md` symlinks to `AGENTS.md`; tool configs live in
  `.claude/settings.json`, `.gemini/settings.json`, `.codex/config.toml`,
  `.github/copilot-instructions.md`, `opencode.json`, and `.zed/`.

## 2. Content Standards & Conventions

All technical blog posts reside in `posts/`, and course curricula reside in
`teaching/` (e.g. `teaching/2025-python-academy/`).

### Directory & File Structure

- **Folder naming**: `posts/<YY-MM-DD>-<slug>/` (e.g.
  `posts/26-09-20-tmux-cheatsheet/`) or `teaching/<curriculum>/<YY-MM-DD-slug>/`. The
  `<YY-MM-DD>-` folder prefix must match frontmatter `date: "YYYY-MM-DD"`.
- **Entrypoint**: `index.qmd` inside the post folder (`index.qmd` homepage grid lists
  both `posts/` and `teaching/2025-python-academy/*/` while excluding `*-pl.qmd`).
- **Bilingual Editions**: Optional Polish translations use `index-pl.qmd` co-located
  alongside `index.qmd`, cross-linked via `.lang-switcher` or an inline link, with a
  localized Polish category tag.
- **Cover art**: `cover.webp` (exact 900×600 px WebP, ~20–60 KB, `< 200 KB`) co-located
  directly in the post folder.
- **Companion scripts**: Standalone downloadable Python modules live in `assets/python/`
  and must be linked from at least one `.qmd` page (typically in a closing
  `::: {.callout-note}`).
- **Freeze cache (`_freeze/`)**: Executed `{python}` cells use `freeze: auto`.
  `_freeze/` is gitignored on `quarto-main` and persisted exclusively on `gh-pages`
  (restored and re-published by `deploy.yml`). Never delete `_freeze/`, and keep
  `QUARTO_PYTHON=.venv/bin/python`.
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

![Descriptive cover alt text](cover.webp){width="98%" fig-align="center" .nolightbox}
```

*(Never use empty `![](cover.webp)`: `rumdl` `MD045` requires alt text, while
`css/styles.css` automatically hides `<figcaption>` on `cover.*` images.)*

### Canonical Category Taxonomy

Assign **exactly one** category per article (never multiple tags) from the canonical
taxonomy to avoid tag fragmentation:

- **`Dev Env`**: Shell, tmux, terminal tools, Linux/macOS workflows, agentic harnesses.
- **`Python Recipes`**: Idiomatic Python, standard library tricks, modern typing.
- **`Design Patterns`**: Object-oriented and functional software architecture patterns.
- **`Data Science`**: Polars, PyArrow, Marimo, Pandas, data engineering.
- **`Performance`**: Profiling (Memray), memory optimization, OOM debugging, compiled
  extensions.
- **`Financial Markets`**: Quantitative finance, merger arbitrage, market structure,
  risk modeling.
- **`Pythonic Distractions`**: Recreational math, puzzles, algorithms, creative coding.
- **`Career`**: Software engineering reflections, developer growth.
- **`Python Academy`**: Reserved exclusively for `teaching/2025-python-academy/`
  modules.

Tie-breaks: a tool named in a category's definition decides it (a Polars cheat sheet
is `Data Science`, not `Python Recipes`). A standard-library technique is
`Python Recipes` even when the example is financial (ExitStack on a risk system).
Learning resources and job-market posts are `Career`. `Pythonic Distractions` is only
for puzzles, recreational math, and creative coding.

## 3. Editorial Philosophy & Writing Tone

- **Conversational & Pragmatic**: Write like an experienced engineer talking to a
  colleague over coffee. Avoid academic stuffiness, dry textbook exposition, and generic
  AI filler phrases. Keep it punchy, witty, and grounded.
- **Zero AI Speech**: Strictly eradicate AI-generated writing tropes and clichés:
  - Banned filler words: *delve*, *tapestry*, *testament*, *pivotal*, *beacon*,
    *foster*, *harness*, *leverage*, *plethora*, *demystify*, *unleash*, *game-changer*.
    `tests/prose_rules.toml` is the enforced list (words and stock phrases). When a
    banned word is the correct domain term, allow it per file there.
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

The repository includes specialized on-demand skills in `.agents/skills/`:

1. **Scaffold a new draft**: `create-post-stub` generates `posts/<YY-MM-DD>-<slug>/`
   with the placeholder cover and template.
2. **Quarto Authoring & Visuals**: `quarto-authoring` covers executable `{python}`
   chunks, `_freeze/` rules, 79-col code fences, Plotly/Mermaid dark-mode compatibility,
   `assets/python/` companion scripts, bilingual posts, and Typst PDF exports.
3. **Animated Terminal Demos**: `tool-termynal` (backed by `_extensions/termynal/`)
   embeds animated CLI/REPL recordings in `.qmd` posts and teaching pages. Keep
   `.termynal` opening fence lines `<= 79` chars, omit `# <1>` annotations, and use
   static `.console .termynal` (never executable `{python}` or `{bash}`).
4. **Interactive Browser Notebooks**: `marimo-wasm-dashboard` exports and verifies
   Pyodide/WebAssembly Marimo dashboards under `assets/`.
5. **Quality & Formatting**: `check-quality` runs `poe fix`, `poe code-quality`, and
   `prek` hooks.
6. **Editorial Review**: `editorial-review` audits tone, technical clarity, AI-speech
   eradication, and Socratic teaching flow.
7. **Finalize & Publish**: `finalize-post` undrafts, updates dates, generates bespoke
   cover art via `generate-post-image`, and verifies rendering.
8. **Quant Jobs Watch Engineering**: `quant-jobs-adapter` guides onboarding employer
   career boards, Workday/ATS helpers, pacing/budget propagation, and heuristic tuning.
9. **Controlled Technical English**: `asd-ste100` eliminates ambiguity in prompt
   instructions, tool descriptions, or procedural docs using ASD-STE100 rules.

## 5. Quant Jobs Watch

A daily tracker of Polish quant, risk, and actuarial job listings, published at
`/quant-jobs-watch/`. It is not a Quarto page: `poe build-jobs-panel` builds it. Load
the **`quant-jobs-adapter`** skill before editing `scripts/quant_jobs/` or
`dashboards/jobs_panel/`.

### Layout & Non-Obvious Couplings

- `dashboards/jobs_panel/`: the page (`index.html` template, `panel.css`,
  `panel.js`) and `build.sh`.
  - **SCSS Palette Coupling**: `build.sh` extracts `palette.css` from
    `css/theme-light.scss` and `css/theme-dark.scss` using
    `sed -n '/^:root {$/,/^}$/p'`, and `index.html` shares Quarto's
    `localStorage["quarto-color-scheme"]`. Preserve top-level `:root { ... }` block
    markers and shared `--color-*` custom properties in both SCSS files.
- `scripts/quant_jobs/adapters.py`: one adapter per board, plus the `ADAPTERS`
  registry. Every key in `ADAPTERS` **must** also exist in `BOARDS` in `render.py` (add
  recruitment/consulting firms to `INTERMEDIARIES` in `render.py` as well). Use
  `ContextPool` (never raw `ThreadPoolExecutor`) so `board_budget` deadlines reach
  worker threads, and use `_workday_request` (`curl` + `_workday_pace`) for Workday
  clusters.
- `scripts/quant_jobs/refresh.py`: the run loop. It fetches every board, keeps the
  last good data when one fails, retries transient rate limits in a second pass, and
  raises alerts for sources that look broken (`CI_BLOCKED` suppresses staleness alerts
  for boards that block GitHub Actions runner IPs).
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
