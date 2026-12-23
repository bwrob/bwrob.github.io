---
description: >-
  Guide for linting and formatting Python with Astral Ruff.
  Use when linting code, auto-fixing violations, formatting source files, or configuring rules.
  Triggers: ruff, lint, format, ruff.toml, code style.
name: tool-ruff
version: 1.2.0
---

# Ruff Linter & Formatter (`tool-ruff`)

`ruff` is a fast Python linter and code formatter written in Rust by
Astral. It replaces Flake8, Black, isort, pydocstyle, pyupgrade, and autoflake.

This project configures `ruff` via `ruff.toml` with `target-version = "py313"`,
`select = ["ALL"]`, and targeted letter-digit code ignores.

## 1. Core CLI Commands

Use these commands to lint, format, and inspect code violations across the
codebase.

### Linting & Fixing

```bash
uv run ruff check .                      # Check all files in repository
uv run ruff check path/to/file.py        # Check a specific file or folder
uv run ruff check --fix .                # Automatically apply safe fixes
uv run ruff check --fix --unsafe-fixes . # Apply safe and unsafe fixes
uv run ruff check --diff .               # Show proposed fixes without editing
uv run ruff check --watch .              # Continuous linting on file change
```

### Formatting

```bash
uv run ruff format .                     # Format all files in place
uv run ruff format --check .             # Check formatting without modifying
uv run ruff format --diff .              # Show formatting diffs
uv run ruff format path/to/file.py       # Format a single file
```

### Explaining Rules

```bash
uv run ruff rule E501                    # Display explanation for a rule
```

### Poe Tasks

```bash
uv run poe lint                          # Runs ruff check .
uv run poe format                        # Runs ruff format .
uv run poe format-check                  # Runs ruff format --check .
```

## 2. Configuration Location

This project configures Ruff via a standalone **`ruff.toml`** at the
repository root:

```toml
exclude        = ["_drafts/"]
line-length    = 88
target-version = "py313"

[lint]
    ignore = ["COM", "D203", "D211", "D213", "FA", "ISC", "T", "TC", "CPY001"]
    select = ["ALL"]

    [lint.flake8-bugbear]
        extend-immutable-calls = ["typer.Argument", "typer.Option"]

    [lint.flake8-boolean-trap]
        extend-allowed-calls = ["typer.Argument", "typer.Option"]

    [lint.isort]
        combine-as-imports = true

    [lint.pyupgrade]
        keep-runtime-typing = true

    [lint.per-file-ignores]
        ".agents/skills/**/examples/**" = ["INP001"]
        "tests/**" = ["INP001", "PLR2004", "S101", "SLF001"]

[format]
    docstring-code-format = true
    # rumdl formats embedded code blocks in .md/.qmd at code-block-line-length = 79.
    exclude = ["*.md", "*.qmd"]
```

## 3. Common Configuration Changes During Development

Because `lint.preview` is **not** enabled in `ruff.toml`, use standard
letter-digit rule codes (for example, `S603`, `INP001`, `PLR2004`) in
`ruff.toml` and inline suppressions. Full rule-name suppressions like
`# ruff: ignore[implicit-namespace-package]` trigger `RUF102` unless
`preview = true` is enabled.

### A. Ignoring a Specific Rule Globally

Add the rule code to `lint.ignore` in `ruff.toml` with a rationale comment:

```toml
[lint]
ignore = [
    "CPY001",  # No copyright headers required in this repo
]
```

### B. Relaxing Rules for Specific Subtrees (`per-file-ignores`)

Patterns are resolved relative to the directory containing `ruff.toml`, not the
process working directory:

```toml
[lint.per-file-ignores]
".agents/skills/**/examples/**" = ["INP001"]
"tests/**" = ["INP001", "PLR2004", "S101", "SLF001"]
```

### C. Inline Rule Suppression (`# noqa`)

When a single line legitimately conflicts with a rule, use a scoped
`# noqa: <CODE>` comment with a brief rationale if not obvious:

```python
# Suppress a specific rule code
result = eval(expr)  # noqa: S307
```

Always specify exact rule codes — never use a bare `# noqa`.

## 4. Guidelines and Gotchas

- **Always run check and format together**: A file is clean only when both
  `ruff check` and `ruff format` succeed.
- **Keep `.md`/`.qmd` out of `ruff format`**: `rumdl` formats embedded Python
  blocks in Markdown and Quarto at 79 columns.
- **CLI `--exclude` replaces `ruff.toml`'s `exclude` list**: If you pass
  `--exclude` on the command line, restate the configured exclusions.
- **Scope unsafe fixes**: Inspect diffs with `--diff` before applying
  `--unsafe-fixes` across multiple files.
