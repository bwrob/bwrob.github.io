---
description: >
  Sets up, bootstraps, or fixes the local Python development environment:
  a uv-managed virtual environment, dependency groups, pre-commit hooks, and
  initial verification runs. Runs only when explicitly requested.
  Use when asked to set up or fix a development checkout.
  Use to install project dependencies, fix a missing or broken .venv,
  or prepare a machine for contributing. Do not use for routine code editing
  or individual test runs.
disable-model-invocation: true
name: workflow-setup
version: 1.0.0
---

# Project Setup & Bootstrap (`workflow-setup`)

This skill defines the process to set up, configure, and fix
a local development environment for this Python project.

> [!IMPORTANT]
> This skill operates with `disable-model-invocation: true`. Execute these
> commands only when the user explicitly asks to set up or fix the environment.

## 1. Prerequisites

Before you set up the environment, check that required system tools are available:

1. **Python 3.12+**:

   ```bash
   python3 --version
   ```

2. **uv (Astral)**:

   ```bash
   uv --version
   ```

   If your system lacks `uv`, install it with the official script:

   ```bash
   curl -LsSf https://astral.sh/uv/install.sh | sh
   ```

## 2. Environment Bootstrap Procedure

Run these steps from the repository root:

### Step 1: Synchronize Virtual Environment & Dependencies

Install all declared dependency groups in a virtual environment with `uv`:

```bash
uv sync
```

This command creates `.venv/` and syncs all packages defined in `uv.lock`.

### Step 2: Install Git Prek Hooks

Install git hooks via prek to run verification before commits:

```bash
uv run prek install
```

### Step 3: Sync Vale Prose Styles

Download the Vale style packages pinned in `.vale.ini`:

```bash
uv run poe vale-sync
```

### Step 4: Run Baseline Quality Verification

Check that all linters, prose checks, static type checkers, skill checks, and tests pass
cleanly:

```bash
uv run poe code-quality
```

## 3. Essential Command Reference

| Workflow                   | Command                     | Purpose                                             |
| :------------------------- | :-------------------------- | :-------------------------------------------------- |
| **Sync Environment**       | `uv sync`                   | Synchronize virtual environment with lockfile       |
| **Add Runtime Dependency** | `uv add <pkg>`              | Add package to `[project.dependencies]`             |
| **Add Dev Dependency**     | `uv add --group dev <pkg>`  | Add package to dev dependency group                 |
| **Run Poe Tasks**          | `uv run poe <task>`         | Run declared development tasks via Poe              |
| **Format & Lint**          | `uv run poe fix`            | Auto-format Python, Markdown, TOML, CSS, and YAML   |
| **Run Quality Gate**       | `uv run poe code-quality`   | Run full static verification and test pipeline      |
| **Render Changed Pages**   | `uv run poe render-changed` | Render `.qmd` pages changed vs `origin/quarto-main` |
| **Preview Site**           | `uv run poe preview`        | Run local Quarto preview on port 3333               |

## 4. Troubleshooting & Recovery

### Missing or Corrupted Virtual Environment

If `.venv/` breaks or becomes inconsistent:

```bash
rm -rf .venv
uv sync
```

### Dependency Cache Desynchronization

If you must refresh the dependency cache from PyPI:

```bash
uv sync --refresh
```

### Prek Hook Cache Issues

To reset prek hook environments:

```bash
uv run prek clean
uv run prek install --install-hooks
```
