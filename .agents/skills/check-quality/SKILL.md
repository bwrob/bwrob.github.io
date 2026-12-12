---
description: >-
  Run code quality, formatting, and linting checks on blog posts and scripts.
  Use this skill whenever formatting or verifying Quarto Markdown files, Python code
  blocks, or preparing to commit changes.
name: check-quality
---

# Code & Markdown Quality

This skill standardizes formatting and linting across [bwrob.dev](https://bwrob.dev),
ensuring Quarto documents (`.qmd`), Markdown (`.md`), and Python files adhere to project
conventions.

## Tooling Suite Overview

| Tool          | Scope                  | Configuration                                    | Command                        |
| :------------ | :--------------------- | :----------------------------------------------- | :----------------------------- |
| **`rumdl`**   | Markdown & Quarto      | `flavor = "quarto"`, line-length 88, code tools  | `uv run rumdl fmt` / `check`   |
| **`ruff`**    | Python files & blocks  | `line-length = 88`, py313, docstring formatting  | `uv run ruff check` / `format` |
| **`pyrefly`** | Static Type Checker    | `pyrefly.toml` (`assets/`, `scripts/`, `tests/`) | `uv run pyrefly check`         |
| **`taplo`**   | TOML files             | Configured via `.taplo.toml`                     | `uv run taplo format`          |
| **`typos`**   | English prose & code   | Configured via `typos.toml` (skips Polish)       | `uv run poe typos`             |
| **`vale`**    | English prose style    | `.vale.ini`, house style `.vale/styles/Bwrob/`   | `uv run poe vale`              |
| **`zizmor`**  | GitHub Actions         | Configured via `.zizmor.yml`                     | `uv run poe zizmor`            |
| **`prek`**    | Git pre-commit hooks   | Configured via `prek.toml`                       | `uv run prek run --all-files`  |

> [!NOTE]
> `rumdl` is configured with `code-block-tools` enabled in `rumdl.toml`. Running
> `rumdl fmt` automatically runs `ruff` format and lint checks directly against
> embedded `{python}` chunks within `.qmd` files.

## Workflow

Follow these workflows to maintain consistent formatting and code quality:

### 1. Full Repository Suite (Recommended)

Auto-fix formatting and lint issues first:

```bash
uv run poe fix
```

Then run the non-mutating verification gate (identical to CI):

```bash
uv run poe code-quality
```

This verification pipeline runs:

1. WebP-only image format check across `posts/`, `teaching/`, and `assets/images/`.

2. `ruff format --check .` and `ruff check .` on Python files.

3. `taplo format --check` on TOML files.

4. `rumdl fmt --check` and `rumdl check` on Markdown and Quarto files.

5. English spell check with `typos` (use `uv run poe typos-fix` or add scoped rules in
   `typos.toml` for domain terms), then Vale prose lint (`uv run poe vale`): clichés,
   redundancy ("exact same"), skunked terms, repeated words, and moralizing wrap-ups.

   Vale fails only on errors. `uv run poe vale-review` also lists passive voice and
   filler such as "very" for an editing pass. To silence a false positive, turn the rule
   off or lower its level in `.vale.ini` and give the reason in a comment there. Do not
   reword correct prose to please the linter.

6. Strict static type checking with `pyrefly check` across `assets/`, `scripts/`,
   `tests/`, and skill scripts.

7. GitHub Actions security audit with `zizmor`.

8. Agent skill structural and link validation with `scripts/check_skills.py`.

9. Offline invariant test suite with `pytest`: frontmatter, 900×600 WebP covers with
   descriptive alt text and `.nolightbox`, `.qmd` relative link integrity, companion
   script links, SCSS `:root` palette tokens, Quant Jobs Watch logic, and the prose
   rules below.

The prose rules in `tests/test_posts.py` catch these failures:

- **Banned vocabulary**: words and stock phrases listed in `tests/prose_rules.toml`.
  When a banned word is the correct domain term (financial *leverage*), allow it for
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

To verify git pre-commit hooks before committing:

```bash
uv run prek run --all-files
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
git diff --word-diff -- posts teaching resume
```

Tests do not catch a sentence cut in half or a replacement that landed in the wrong
place. One earlier scripted edit left a truncated sentence in a published post.

## Report-Only Rules

`rumdl.toml` marks `MD063` (heading capitalization) and `MD044` (proper names) as
`unfixable`. `uv run poe fix` does not change them, because their "fixes" rewrite
words: `uv` became `Uv`, `M&A` became `M&a`, and a `python_*.py` file name became
`Python_*.py`. When `rumdl check` reports one of them, fix the text by hand:

- **Tool or identifier names in headings**: add the word to `MD063` `ignore-words`
  (headings cannot use inline code, `MD093`).
- **File names in prose**: put them in inline code, which `MD044` skips.
- **Polish pages** use sentence-case headings and are exempt from `MD063`.

## Known Lint Traps & Best Practices

- **Termynal Blocks (`MD013`, `MD010`, `typos`)**: Opening `{.console .termynal ...}`
  fence headers count toward the 79-char `MD013` limit, literal tabs inside blocks fail
  `MD010`, and `typos` spell-checks terminal output text.
- **Bash Annotation Backslashes**: In shell code blocks, never place Quarto callout
  annotations (`# <1>`) on lines ending with a continuation backslash (`\`). It breaks
  bash command execution. Place annotations on the terminal line or after closing
  quotes.
- **Descriptive Link Text (MD059)**: Never use generic link text like `[here]` or
  `[link]`. Always use descriptive labels like `[Pydantic tree walker script](...)`.
- **Unused `noqa` Directives (RUF100)**: Avoid blanket `# ruff: noqa: ...` comments
  inside `.qmd` code blocks unless the rule is actively triggered; otherwise, Ruff will
  fail on unused `noqa` directives.
- **Python Import Sorting in QMD**: When importing modules inside `{python}` blocks:
  1. Standard library imports (e.g. `import dataclasses`).
  2. Blank line.
  3. Third-party standard imports (e.g. `import plotly.graph_objects as go`).
  4. Third-party `from` imports (e.g. `from IPython.display import Markdown, display`).
- **88 vs 79 Column Split**: Prose paragraphs and standalone `.py` files wrap at **88**
  columns, whereas fenced code blocks inside `.qmd`/`.md` files wrap at **79** columns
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
