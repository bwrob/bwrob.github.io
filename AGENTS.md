# Repository Agent Guidelines: Bwrob.dev

Welcome to the codebase for [bwrob.dev](https://bwrob.dev), a personal software
engineering, data systems, and quantitative computing blog built with Quarto.

## 1. Architecture & Tooling Stack

- **Framework**: [Quarto](https://quarto.org/) static site generator (`_quarto.yml`).
- **Runtime & Environment**: Python 3.13 managed via [`uv`](https://docs.astral.sh/uv/).
  Always run commands inside the hermetic environment with `uv run <command>` or
  `uv run poe <task>`. Store temporary or scratch files in `.temp/`.
- **Task Runner**: [Poe the Poet](https://poethepoet.natn.io/), configured in
  `pyproject.toml` (`[tool.poe].include`) to gather tasks from root `poe_tasks.toml`
  and subsystem `poe_tasks.toml` files (`dashboards/jobs_panel/`, `scripts/`,
  `.agents/`, `tests/`). Place new subsystem tasks in the relevant subfolder's
  `poe_tasks.toml` and register it in `pyproject.toml` (see the `poe` skill). Always
  use `uv run poe <task>` (inspect available tasks with `uv run poe --help`):
  - `poe fix`: Auto-fixes formatting and lint issues (`ruff`, `taplo`, `rumdl`,
    `prettier` via `prek`). Re-read files modified by `poe fix` or `prek` before
    making further edits.
  - `poe code-quality`: Non-mutating verification gate (WebP check, `ruff`, `taplo`,
    `rumdl`, `prettier` `--check`, `typos`, `vale`, `pyrefly`, `zizmor`,
    `check-skills`, `lint-ste`, and `pytest`). Mirrors CI.
  - `poe vale` / `poe vale-review`: Vale prose lint (fails on errors) / every alert,
    including passive-voice suggestions, for editing. `poe vale-sync` updates the
    style packages pinned in `.vale.ini`.
  - `poe typos` / `poe typos-fix`: Spell-checks English prose and code (`typos.toml`).
  - `poe audit`: Runs `uv audit` against locked dependencies in `uv.lock`.
  - `poe zizmor`: Audits `.github/workflows/` for GitHub Actions security issues.
  - `poe check-skills` / `poe lint-ste`: Validates `.agents/skills/` frontmatter,
    relative links, and ASD-STE100 controlled-language compliance.
  - `poe scaffold-post`: Scaffolds a new draft stub or promotes a staged folder from
    `_drafts/` (`--from-drafts <slug>`).
  - `poe clean`: Purges stale linter, bytecode, and test caches (preserves `_freeze/`).
  - `poe optimize-image`: Converts/resizes images to WebP (`--cover` for 900×600).
  - `poe preview`: Launches local Quarto preview on port 3333 via `hap`.
  - `poe render`: Renders the full Quarto site with `QUARTO_PYTHON=.venv/bin/python`.
  - `poe render-pdf`: Renders blog posts or curricula to PDF alongside the article.
  - `poe render-changed`: Renders every `.qmd` changed vs `origin/quarto-main`
    (`--dry-run` lists them). Also runs as a `pre-push` hook.
- **Publishing**: Pushing to `quarto-main` triggers `.github/workflows/deploy.yml`,
  which restores `_freeze/` and `quant-jobs-watch/` from `gh-pages` before publishing.
  Never run `quarto publish gh-pages` locally without preserving those directories.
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
  - **`pyrefly`**: Strict static type checker (`pyrefly.toml`; covers `posts/`,
    `teaching/`, `scripts/`, `tests/`, and skill scripts).
  - **`typos`**: Spell checker (`typos.toml`; ignores Polish posts/courses and has
    scoped per-file overrides).
  - **`vale`**: Prose linter (`.vale.ini`) for English `posts/`, `teaching/`,
    `resume/`, and `hobbies/`: `ai-tells` and `write-good` packages (synced into
    `.styles/`, gitignored). Polish pages are skipped. Spelling stays with `typos`;
    banned AI vocabulary stays in `tests/prose_rules.toml`.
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
- **Multi-Agent Discovery & Settings**: Instruction files and harness profiles live
  in the repository root for the active coding agents:
  - **Claude Code**: `CLAUDE.md` symlink (`AGENTS.md`) and `.claude/settings.json`.
  - **OpenAI Codex CLI**: `.codex/config.toml`.
  - **Google Antigravity / Gemini CLI**: `.gemini/settings.json`.
  - **Zed**: `.zed/settings.json` and `.zed/tasks.json`.
- **Automatic Skill Activation by Domain**: Activate the matching skill automatically
  when working in these domains, even without explicit prompt triggers:
  - **Python scripts, companion modules & tests (`scripts/`, `posts/`, `teaching/`,
    `tests/`)**: `guide-python`.
  - **Site theme, layout, navigation & landing pages (`css/`, `js/`, `_quarto.yml`,
    `scripts/build_post_nav.py`, `index.qmd`, `resume/`, `teaching/index.qmd`,
    `hobbies/`, `404.qmd`)**: `site-ui`.
  - **Agent skills (`.agents/skills/`)**: `workflow-skill-creator` and `guide-ste100`.
  - **Git branches, commits & PRs**: `workflow-git`.
  - **Pre-PR & code audits**: `workflow-code-review`.
  - **Quarto posts & teaching pages (`posts/`, `teaching/`)**: `quarto-authoring`.
  - **Quant Jobs Watch (`dashboards/jobs_panel/`)**:
    `quant-jobs-adapter` (or `quant-jobs-triage` for CI failures).
  - **Manual only**: Never self-activate skills marked `disable-model-invocation: true`
    (`workflow-setup`, `workflow-reader-review`); run them only on explicit user
    request.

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
- **Companion scripts**: Standalone downloadable Python modules live alongside their
  article (`posts/<YY-MM-DD>-<slug>/<name>.py` or `teaching/.../<name>.py`) with PEP 723
  `# /// script` metadata, published via `resources: ["*.py"]`, and must be linked from
  the article (typically in a closing `::: {.callout-note}`).
- **Freeze cache (`_freeze/`)**: Executed `{python}` cells use `freeze: auto`.
  `_freeze/` is gitignored on `quarto-main` and persisted exclusively on `gh-pages`
  (restored and re-published by `deploy.yml`). Never delete `_freeze/`, and keep
  `QUARTO_PYTHON=.venv/bin/python`.
- **Drafts Drawer**: Staged drafts (`xx-xx-xx-<slug>/` with `index.qmd` and
  `cover.webp`) live in `_drafts/`. Promote them with
  `uv run poe scaffold-post --from-drafts <slug>`.
- **Reference & Cheatsheet Posts**: `_quarto.yml` enables `code-line-numbers: true`
  globally; disable it (`code-line-numbers: false` in frontmatter) on copy-heavy
  reference and cheatsheet pages.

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
   co-located companion scripts, bilingual posts, and Typst PDF exports.
3. **Animated Terminal Demos**: `tool-termynal` (backed by `_extensions/termynal/`)
   embeds animated CLI/REPL recordings in `.qmd` posts and teaching pages. Keep
   `.termynal` opening fence lines `<= 79` chars, omit `# <1>` annotations, and use
   static `.console .termynal` (never executable `{python}` or `{bash}`).
4. **Interactive Browser Notebooks**: `marimo-wasm-dashboard` exports and verifies
   Pyodide/WebAssembly Marimo dashboards co-located inside their post folder.
5. **Quality & Formatting**: `check-quality` runs `poe fix`, `poe code-quality`, and
   `prek` hooks.
6. **Editorial & Reader Review**: `editorial-review` audits tone, technical clarity,
   AI-speech eradication, and Socratic teaching flow; `workflow-reader-review`
   (manual-only) dispatches parallel simulated reader subagents across five reader
   archetypes.
7. **Finalize & Publish**: `finalize-post` undrafts, updates dates, generates bespoke
   cover art via `generate-post-image`, and verifies rendering.
8. **Quant Jobs Watch Engineering**: `quant-jobs-adapter` guides onboarding employer
   career boards, Workday/ATS helpers, pacing/budget propagation, and heuristic tuning.
9. **Quant Jobs Watch CI Triage**: `quant-jobs-triage` walks through diagnosing failed
   daily refreshes, classifying vendor outages vs adapter bugs, adding guards, auditing
   heuristics with `poe review-jobs`, and refreshing locally.
10. **Controlled Technical English**: `guide-ste100` eliminates ambiguity in prompt
    instructions, skill docs, and procedural guides using ASD-STE100 rules.
11. **Site Theme, Layout & Navigation**: `site-ui` documents the shared
    `css/palette.css` tokens (used by both Quarto and Quant Jobs Watch),
    `js/portal-ui.html`, `js/post-meta.html`, `scripts/build_post_nav.py`, landing
    pages, and Python Academy 4-place module sync.
12. **Poe Task Organization**: `poe` explains how `[tool.poe].include` gathers
    modular `poe_tasks.toml` files from relevant subfolders.
13. **Engineering & Workflow Guides**: `guide-python`, `workflow-git`,
    `workflow-code-review`, `workflow-skill-creator`, and `workflow-setup`
    (manual-only environment bootstrap).

## 5. Quant Jobs Watch

Quant Jobs Watch (`/quant-jobs-watch/`) is a standalone static tracker built by
`poe build-jobs-panel`, not a Quarto page. Before editing `dashboards/jobs_panel/`,
read [dashboards/jobs_panel/AGENTS.md](dashboards/jobs_panel/AGENTS.md) and load the
**`quant-jobs-adapter`** skill.
