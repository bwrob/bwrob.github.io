---
description: >-
  Run code quality, formatting, and linting checks on blog posts and scripts.
  Use this skill whenever formatting or checking Quarto Markdown files, Python code
  blocks, or preparing to commit changes.
name: check-quality
---

# Code & Markdown Quality

This skill standardizes formatting and linting across [bwrob.dev](https://bwrob.dev).
It keeps Quarto documents (`.qmd`), Markdown (`.md`), and Python files aligned with
project conventions.

## Tooling Suite Overview

| Tool           | Scope                 | Configuration                                                | Command                               |
| :------------- | :-------------------- | :----------------------------------------------------------- | :------------------------------------ |
| **`rumdl`**    | Markdown & Quarto     | `flavor = "quarto"`, 88/79 cols, `MD044`/`MD063` unfixable   | `uv run poe format-md` / `check-md`   |
| **`ruff`**     | Python files & blocks | `line-length = 88`, py313, docstring formatting              | `uv run poe format` / `lint`          |
| **`pyrefly`**  | Static Type Checker   | `pyrefly.toml` (`assets/`, `scripts/`, `tests/`, skills)     | `uv run poe type-check`               |
| **`taplo`**    | TOML files            | Configured via `.taplo.toml`                                 | `uv run poe format-toml`              |
| **`prettier`** | CSS, SCSS, and YAML   | Scoped hooks in `prek.toml`                                  | `uv run poe format-css` / `check-css` |
| **`typos`**    | English prose & code  | `typos.toml` (skips Polish and `[type.py.extend-words]`)     | `uv run poe typos`                    |
| **`vale`**     | English prose style   | `.vale.ini` (`StylesPath = .styles`, `ai-tells, write-good`) | `uv run poe vale` / `vale-review`     |
| **`zizmor`**   | GitHub Actions        | Configured via `.zizmor.yml`                                 | `uv run poe zizmor`                   |
| **`prek`**     | Git pre-commit/push   | `prek.toml` (`--stage pre-push` runs heavy gates)            | `uv run prek run --all-files`         |

> [!NOTE]
> `rumdl.toml` enables `code-block-tools`. Running `rumdl fmt` automatically runs
> `ruff` format and lint checks directly against embedded `{python}` chunks within
> `.qmd` files.

## Workflow

Follow these workflows to maintain consistent formatting and code quality:

### 1. Full Repository Suite (Recommended)

Auto-fix formatting and lint issues first:

```bash
uv run poe fix
```

Then run the non-mutating quality gate (identical to CI):

```bash
uv run poe code-quality
```

This quality pipeline runs:

1. WebP-only image format check across `posts/`, `teaching/`, and `assets/images/`.

2. `ruff format --check .` and `ruff check .` on Python files.

3. `taplo format --check` on TOML files.

4. `rumdl fmt --check` and `rumdl check` (`poe check-md`) on Markdown and Quarto files.

5. Non-mutating Prettier checks on CSS/SCSS (`poe check-css`) and YAML (`poe check-yaml`).

6. English spell check with `typos` (`uv run poe typos-fix` or `[type.py.extend-words]`
   in `typos.toml` for Python stems). Then Vale prose lint (`uv run poe vale`) runs
   `write-good` and `ai-tells` from `.styles/` across `posts/`, `teaching/`, `resume/`,
   and `hobbies/`.

   Vale fails only on errors. `uv run poe vale-review` also lists passive voice and
   filler such as "very" for an editing pass. To silence a false positive, turn the rule
   off or lower its level in `.vale.ini` and give the reason in a comment there. Do not
   reword valid prose to please the linter.

7. Strict static type checking with `pyrefly check` across `assets/`, `scripts/`,
   `tests/`, and skill scripts.

8. GitHub Actions security audit with `zizmor` (run `uv run poe audit` separately to
   check `uv.lock` against security advisories).

9. Agent skill structural, link, and ASD-STE100 checks (`check-skills` and `lint-ste`).

10. Offline invariant test suite with `pytest`. It checks frontmatter, WebP covers,
    `.qmd` and script links, Python Academy sync, SCSS `:root` tokens, Quant Jobs
    Watch, and prose rules.

The prose rules in `tests/test_posts.py` catch these failures:

- **Banned vocabulary**: words and stock phrases listed in `tests/prose_rules.toml`.
  When a banned word is the valid domain term (financial *leverage*), allow it for
  that one file under `[allow]` in the same TOML. Do not delete the rule.
- **Broken math**: `\\cmd`, `\_`, `\[` or an unescaped `%` inside `$...$` renders as
  literal text or swallows the rest of the line.
- **Filename link labels**: a label like `` [`foo.py`](...) `` must match the target
  file name.
- **Descriptions**: at least 12 words, and no backticks.
- **Bilingual drift**: `index-pl.qmd` must have the same code blocks, callouts, and
  headings per level as `index.qmd`.

Before you push changes to `.qmd` pages, render them:

```bash
uv run poe render-changed            # pages changed vs origin/quarto-main
uv run poe render-changed --dry-run  # list them only
```

`freeze: auto` re-executes every page whose source changed, even for a frontmatter
edit, and CI re-runs those cells from a clean checkout. The `prek` pre-push hook runs
the same command.

To check git hooks before committing or pushing (`--stage pre-push` runs `pyrefly`,
`render-changed`, and `zizmor`):

```bash
uv run prek run --all-files
uv run prek run --all-files --stage pre-push
```

### 2. Targeted Formatting for Single Post or Lesson

When editing a specific post or teaching lesson, format and check the file directly:

#### Format Markdown & Embedded Code Blocks

```bash
# Auto-format line wraps (88 chars), tables, and Python code blocks:
uv run rumdl fmt "posts/<post-slug>/index.qmd"
# Or for teaching modules:
uv run rumdl fmt "teaching/2025-python-academy/<lesson-slug>/index.qmd"

# Check for remaining Quarto / Markdown issues:
uv run rumdl check "posts/<post-slug>/index.qmd"
```

#### Format Standalone Python Scripts

```bash
uv run ruff format "assets/python/" "posts/<post-slug>/"
uv run ruff check --fix "assets/python/" "posts/<post-slug>/"
```

## Review the Diff After Scripted Edits

After a `sed`, a script, or any edit that touches many files, read every changed
paragraph before you commit:

```bash
git diff --word-diff -- posts teaching resume hobbies
```

Tests do not catch a sentence cut in half or a replacement that landed in the wrong
place. One earlier scripted edit left a truncated sentence in a published post.

## Report-Only Rules

`rumdl.toml` marks `MD063` (heading capitalization) and `MD044` (proper names) as
`unfixable`. `uv run poe fix` skips them because their auto-fixes rewrite words (`uv`
to `Uv`, `M&A` to `M&a`, `python_*.py` to `Python_*.py`). When `rumdl check` reports
one of them, fix the text by hand:

- **Tool or identifier names in headings**: add the word to `MD063` `ignore-words`
  (headings cannot use inline code, `MD093`).
- **File names in prose**: put them in inline code, which `MD044` skips.
- **Polish pages** use sentence-case headings and are exempt from `MD063`.

## Known Lint Traps & Best Practices

- **Termynal Blocks (`MD013`, `MD010`, `typos`)**: Opening `{.console .termynal ...}`
  fence headers count toward the 79-char `MD013` limit. Literal tabs inside blocks fail
  `MD010`, and `typos` spell-checks terminal output text.
- **Bash Annotation Backslashes**: In shell code blocks, never place Quarto callout
  annotations (`# <1>`) on lines ending with a continuation backslash (`\`). It breaks
  bash command execution. Place annotations on the terminal line or after closing
  quotes.
- **Descriptive Link Text (MD059)**: Never use generic link text like `[here]` or
  `[link]`. Always use descriptive labels like `[Pydantic tree walker script](...)`.
- **Unused `noqa` Directives (RUF100)**: Avoid blanket `# ruff: noqa: ...` comments
  inside `.qmd` code blocks unless the rule triggers actively. Otherwise, Ruff fails on
  unused `noqa` directives.
- **Python Import Sorting in QMD**: When importing modules inside `{python}` blocks:
  1. Standard library imports (for example `import dataclasses`).
  2. Blank line.
  3. Third-party standard imports (for example `import plotly.graph_objects as go`).
  4. Third-party `from` imports (for example `from IPython.display import display`).
- **88 vs 79 Column Split**: Prose paragraphs and standalone `.py` files wrap at **88**
  columns. Fenced code blocks inside `.qmd` and `.md` files wrap at **79** columns
  (`rumdl.toml` `MD013`). Keep comments and strings inside fenced code blocks `<= 79`
  chars.
- **Cover Image Alt Text (MD045)**: Never write empty `![](cover.webp)` or a generic
  `![Cover image](cover.webp)`. Describe what the image shows and add `.nolightbox`:
  `![Alt text](cover.webp){width="98%" fig-align="center" .nolightbox}`.
  `css/styles.css` automatically hides the `<figcaption>` on cover images.
- **Long Markdown Lines**: Use `uv run rumdl fmt <path>` to wrap prose paragraphs
  cleanly to the 88-column standard.
- **Frontmatter Syntax**: Wrap YAML title or description strings in quotes if they
  contain colons, ampersands, or apostrophes.
