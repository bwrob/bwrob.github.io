---
description: >-
  Author and organize Poe the Poet tasks across modular subfolder files using
  [tool.poe].include. Use whenever adding, moving, or discovering poe tasks.
name: poe
---

# Poe the Poet Task Organization

[Poe the Poet](https://poethepoet.natn.io/) (`poe`) is the repository task runner.
Rather than keeping every command in one root file, Poe gathers task definitions
across modular TOML, YAML, or JSON files via `[tool.poe].include` in
`pyproject.toml`.

## Multi-File Task Discovery with Include

In `pyproject.toml`, `[tool.poe].include` accepts a single file path or a list of
paths (relative to the parent config file):

```toml
[tool.poe]
    executor = { type = "uv" }
    include = [
        "poe_tasks.toml",
        "dashboards/jobs_panel/poe_tasks.toml",
        "scripts/poe_tasks.toml",
        ".agents/poe_tasks.toml",
        "tests/poe_tasks.toml",
    ]
```

Table entries give per-file control when needed:

```toml
[[tool.poe.include]]
    cwd       = "dashboards/jobs_panel"
    path      = "dashboards/jobs_panel/poe_tasks.toml"
    recursive = false
```

### Resolution and Precedence Rules

- **Load order & duplicates**: Files load in the order listed in `include`. If two
  files define the same task name, the first definition wins and Poe ignores later
  duplicates.
- **Recursive includes**: By default (`recursive = true`), Poe follows `include`
  entries declared inside an included file depth-first. Set `recursive = false` on
  an `[[tool.poe.include]]` table to disable recursion for that file. Poe warns on
  cyclic includes and skips them.
- **Included file scope**: Included files support `tasks`, `groups`, `env`,
  `envfile`, and nested `include`. Declare them under `[tool.poe.*]` or directly at
  the top level such as `[tasks.<name>]`.
- **Project-only options**: Keep global runner settings (`executor`, `verbosity`,
  `shell_interpreter`, `include_script`) in `pyproject.toml` under `[tool.poe]`.
- **Working directory (`cwd`)**: By default, tasks in an included file execute from
  the project root (`pyproject.toml` directory). Set `cwd` on `[[tool.poe.include]]`
  only when every task in that file intentionally expects a subdirectory working
  directory.

## Repository Convention

Co-locate subsystem tasks in `<subdir>/poe_tasks.toml` and register every file in
[pyproject.toml](../../../pyproject.toml) under `[tool.poe].include`:

| File                                   | Scope                                               |
| :------------------------------------- | :-------------------------------------------------- |
| `poe_tasks.toml`                       | Repo-wide lint, format, prose checks, site, cleanup |
| `dashboards/jobs_panel/poe_tasks.toml` | Quant Jobs Watch build, discovery refresh, review   |
| `scripts/poe_tasks.toml`               | Media, PDF, and incremental Quarto CLI utilities    |
| `.agents/poe_tasks.toml`               | Agent skill and ASD-STE100 validation               |
| `tests/poe_tasks.toml`                 | Offline test suite                                  |

- Keep cross-cutting quality pipelines (`fix`, `code-quality`) and repo-level site
  commands (`preview`, `clean`) in root `poe_tasks.toml`.
- Keep global `[tool.poe.env]` variables (such as `QUARTO_PYTHON=.venv/bin/python`)
  and `executor = { type = "uv" }` in `pyproject.toml`.
- Omit `cwd` on includes unless a subsystem specifically requires running from its
  own directory. Repo-relative paths and cross-file `sequence` tasks (`code-quality`
  calling `check-skills` and `test`) then behave uniformly.
- For tasks that need extra packages via `uv run --with ...` (such as `review-jobs`
  with `playwright`), set `executor = { type = "simple" }` on that task. This stops
  the `uv` project executor from wrapping `uv run` twice.

## Verification

1. List all discovered tasks and arguments:

   ```bash
   uv run poe --help
   ```

2. Dry-run a task to check command expansion:

   ```bash
   uv run poe -d <task>
   ```

3. Run the repo quality suite (also verifies `tests/test_scripts.py` discovery
   invariants and `taplo` formatting across all `poe_tasks.toml` files):

   ```bash
   uv run poe fix && uv run poe code-quality
   ```
