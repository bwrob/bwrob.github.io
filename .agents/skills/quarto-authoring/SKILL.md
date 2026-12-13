---
description: >-
  Author and maintain Quarto (.qmd) articles, executable Python chunks,
  interactive Plotly and Mermaid visuals, companion scripts, bilingual editions,
  and Typst PDF exports on bwrob.dev. Use when writing or editing .qmd posts,
  Python Academy lessons, charts, or downloadable assets.
name: quarto-authoring
---

# Quarto Authoring & Content Mechanics

This skill captures the non-obvious Quarto conventions, execution rules, and CSS/lint
couplings across `posts/`, `teaching/`, and `assets/`.

## 1. Frontmatter, Cover Art & Taxonomy Traps

Every post and lesson must satisfy the repository frontmatter and cover invariants.

### Cover Image Alt-Text Contract (MD045 vs Hidden Figcaption)

Always include descriptive alt text on the cover image embed right below frontmatter:

```markdown
![Descriptive cover alt text](cover.webp){width="98%" fig-align="center" .nolightbox}
```

- **Never write empty `![](cover.webp)`**: `rumdl` enforces `MD045` (images must have
  alt text) and will fail CI.
- **Why no caption appears**: Quarto turns image alt text into a `<figcaption>`, which
  `css/styles.css` (`figure:has(img[src*="cover."]) > figcaption`) hides automatically.
  You get full accessibility and `MD045` compliance without visual clutter.
- **Cover Specs**: Co-located `cover.webp`, exact **900×600** WebP, `< 200 KB` (target
  20–60 KB via `uv run poe optimize-image --cover <path>`).

### Category Rules Across Content Types

`tests/test_posts.py` enforces **exactly one** category per article:

- **English blog posts (`posts/*/index.qmd`)**: Must use one canonical tag: `Dev Env`,
  `Python Recipes`, `Data Science`, `Performance`, `Financial Markets`,
  `Pythonic Distractions`, `Career`, or `Design Patterns`.
- **Python Academy modules (`teaching/2025-python-academy/*/index.qmd`)**: Must use
  `categories: [Python Academy]`. Note that `index.qmd` includes
  `teaching/2025-python-academy/*/` directly in the homepage card grid!
- **Folder prefix invariant**: Every `posts/<YY-MM-DD>-<slug>/` and
  `teaching/2025-python-academy/<YY-MM-DD>-<slug>/` prefix must match frontmatter
  `date: "YYYY-MM-DD"`.

## 2. Line-Length Split: 88 vs 79 Columns

`rumdl.toml` and `ruff.toml` enforce two different widths depending on context:

- **88 columns**: Markdown prose paragraphs and standalone `.py` files (`scripts/`,
  `assets/python/`, `tests/`).
- **79 columns**: All fenced code blocks inside `.qmd` and `.md` files (`MD013`
  `code-block-line-length = 79`, formatted automatically by `uv run rumdl fmt` via
  `ruff format --line-length=79`). Keep comments, strings, and shell commands inside
  fenced blocks `<= 79` characters so `rumdl check` passes cleanly.

## 3. Executable Python Chunks & Freeze Cache Lifecycle

- **Freeze policy**: `posts/_metadata.yml` and `teaching/_metadata.yml` set
  `freeze: auto`. Legacy Polish university pages under `teaching/2025-pwr-programming/`
  set `freeze: true` so project renders never re-execute them.

- **`_freeze/` lives on `gh-pages`**: `_freeze/` is gitignored on `quarto-main`. CI
  (`deploy.yml`) restores `_freeze/` from `origin/gh-pages` before `quarto render` and
  copies it back into `_site/_freeze` before publishing. Never delete `_freeze/` during
  routine cleanup (`uv run poe clean` preserves it).

- **Hermetic interpreter**: Always render via `uv run` with
  `QUARTO_PYTHON=.venv/bin/python` (preconfigured in `pyproject.toml` under
  `[tool.poe.env]`) so Quarto uses
  the locked Python 3.13 environment rather than host Python.

- **Data file paths in `{python}` cells**: Support both post-directory and repo-root
  working directories when loading co-located files:

  ```python
  data_path = Path("job_skills_en.json")
  if not data_path.exists():
      data_path = Path(
          "posts/25-03-22-mathematician-in-finance/job_skills_en.json"
      )
  ```

## 4. Visuals, Interactive Charts & Components

- **Dynamic Tabsets & Plotly**: Use `# | echo: false` and `# | output: asis` with
  `IPython.display.Markdown` to emit `:::{.panel-tabset}` tabs dynamically. Always
  render Plotly figures with
  `IPython.display.HTML(fig.to_html(full_html=False, include_plotlyjs="cdn", include_mathjax=False))`
  (never `fig.show()` or `display(fig)`, which inject MathJax 3.2.2 and break Quarto's
  MathJax 4 LaTeX typesetting). Avoid hardcoding white plot backgrounds so charts remain
  legible in both Tokyo Night dark mode and Deep Tech light mode.
- **Mermaid Diagrams**:
  - In `.qmd` pages, use executable ```` ```{mermaid} ```` cells (supports
    `%%| fig-width: 6.5`). `css/styles.css` themes nodes, clusters, and edge labels for
    dark and light mode automatically.
  - Always double-quote node labels containing parentheses, brackets, or `<br/>`
    (e.g., `A["Base context<br/>(AGENTS.md)"]`).
- **Code Annotations**: End annotated lines with `# <1>`, `# <2>` and place the matching
  numbered list (`1. Explanation`) immediately below the code fence. Never place `# <1>`
  after a trailing line-continuation backslash (`\`) in `bash` blocks.
- **Animated Terminals**: Use `{.console .termynal title="bash"}` per the
  `tool-termynal` skill for CLI/REPL walkthroughs. Keep opening fence lines
  `<= 79` chars, never attach `# <1>` annotations to `.termynal` blocks, and
  never use executable `{bash}` for static shell setup commands (use `.termynal`
  or plain `bash`).

## 5. Companion Scripts, Bilingual Posts & PDF Exports

- **Companion Python Scripts (`assets/python/`)**:
  - Standalone downloadable scripts live in `assets/python/<descriptive_snake_case>.py`.
  - They are strictly type-checked by `pyrefly` and linted by `ruff`.
  - **Every script in `assets/python/` must be linked from at least one `.qmd` page**
    (enforced by `tests/test_posts.py`), typically in a closing `::: {.callout-note}`
    using a relative path (`../../assets/python/<file>.py` from `posts/*/` or
    `../../../assets/python/<file>.py` from `teaching/2025-python-academy/*/`).
- **Bilingual Editions (`index-pl.qmd`)**:
  - Co-locate `index-pl.qmd` next to `index.qmd` and cross-link at the top using either
    `::: {.lang-switcher}` (`.lang-btn` / `.lang-btn.active`, styled in
    `css/styles.css`) or an inline italic link.
  - `index.qmd` excludes `*-pl.qmd` from the main English feed (`!posts/**/*-pl.qmd`),
    and `typos.toml` excludes `*-pl.qmd` and `*_pl.json` from English spell-checking.
  - Give `index-pl.qmd` a single localized Polish category tag (e.g.
    `[Rynki Finansowe]`).
- **PDF Exports (`assets/pdf/`)**:
  - Render any post or lesson to PDF via Quarto Typst:

    ```bash
    uv run poe render-pdf posts/<YY-MM-DD-slug>
    ```

    This outputs `assets/pdf/<slug>.pdf` and cleans up intermediate Typst artifacts.
