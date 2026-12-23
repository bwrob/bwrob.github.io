---
description: >-
  Guide for Meta Pyrefly static type checker in Python 3.12+.
  Use when type checking, configuring types, fixing type errors, or optimizing generic models.
  Triggers: pyrefly, type check, static typing, pyrefly.toml, types.
name: tool-pyrefly
version: 1.0.0
---

# Pyrefly Static Type Checker (`tool-pyrefly`)

`pyrefly` is a static type checker and Language Server Protocol (LSP)
for Python, written in Rust. It enforces strict type safety, generic checking,
and zero implicit `Any` types.

This project configures `pyrefly` with the `strict` preset mode to
guarantee type coverage across the codebase.

## 1. Core CLI Commands

Use these commands to check static typing and type completeness across the
project:

```bash
uv run pyrefly check                                # Check entire project config
uv run pyrefly check path/to/file.py                # Check a specific file or module
uv run pyrefly check --output-format json           # Output machine-readable JSON
uv run pyrefly check --remove-unused-ignores        # Clean up stale ignore comments
```

### Poe Task

```bash
uv run poe type-check            # Runs pyrefly check
```

`type-check` executes automatically in `uv run poe code-quality` and as a
`pre-push` hook in `prek.toml`.

## 2. Configuration Location

Configure Pyrefly in `pyrefly.toml` at the project root with `kebab-case` keys:

```toml
infer-with-first-use = false
preset = "strict"
project-excludes = [ "**/_drafts", "**/_site", "**/_freeze", "**/.*" ]
project-includes = [
    ".agents/skills/create-post-stub/scripts",
    ".agents/skills/guide-ste100/scripts",
    ".agents/skills/tool-termynal/scripts",
    ".agents/skills/tool-typer/examples",
    "assets/logo",
    "assets/python",
    "scripts",
    "tests",
]
python-version = "3.13.0"
```

## 3. Common Configuration Changes

Adjust type checking rules and module search paths using these standard
patterns:

### A. Suppressing Type Errors on a Specific Line

Use scoped `# pyrefly: ignore[error-code]` comments (avoid bare ignores):

```python
# Suppress a specific error code
result = untyped_library.call()  # pyrefly: ignore[unknown-attribute]

# Suppress multiple errors
data = legacy_payload.parse()  # pyrefly: ignore[bad-arg, missing-attribute]
```

> [!NOTE]
> Always specify the exact error code inside brackets. Never use bare
> ignores. To remove stale ignore comments across the codebase,
> run `uv run pyrefly check --remove-unused-ignores`.

### B. Handling Untyped or Heavy Third-Party Imports

When a third-party dependency lacks type stubs (`py.typed`) or has slow
internal annotations:

1. **Ignore missing imports** (`ignore-missing-imports`):

   ```toml
   ignore-missing-imports = [
       "untyped_pkg.*",
   ]
   ```

2. **Skip following imports into heavy packages** (`replace-imports-with-any`):

   ```toml
   replace-imports-with-any = [
       "heavy_legacy_sdk.*",
   ]
   ```

3. **Provide custom `.pyi` stubs** in `stubs/` and add to `search-path`:

   ```toml
   search-path = ["src", "stubs"]
   ```

### C. Per-Directory Rule Overrides (`[[sub-config]]`)

To relax specific error codes in a subdirectory (such as `tests/**`)
while keeping `scripts/**` at full strictness:

```toml
[[sub-config]]
matches = "tests/**"

[sub-config.errors]
bad-return = false
```

### D. Adding a New Directory to Type Checking

When adding a new directory such as `scripts/` or `benchmarks/`:

```toml
project-includes = ["src", "tests", "scripts"]
```

### E. Toggling Presets

While the project defaults to `strict`, projects during active prototyping can
adjust the preset level:

- **`strict`**: Requires full type coverage, disallows implicit `Any`,
  enforces exhaustive matching and protocol variance.
- **`recommended`**: Balanced enforcement suitable for general applications.
- **`lenient`**: Minimal barrier to entry, warnings only for overt mismatches.

```toml
preset = "recommended"
```

## 5. Modern Python 3.12+ Typing Patterns for Pyrefly

Write typed code with standard library features:

### Native Generics (PEP 695)

Use Python 3.12+ type parameter syntax instead of legacy `TypeVar`:

```python
# Correct (PEP 695)
type Matrix[T] = list[list[T]]


def first[T](items: list[T]) -> T | None:
    return items[0] if items else None
```

```python
# Legacy syntax to avoid
from typing import Optional, TypeVar

T = TypeVar("T")
```

### Protocol Contracts over Nominal Inheritance

Define interfaces with structural typing:

```python
from typing import Protocol


class Greeter(Protocol):
    def greet(self, name: str) -> str: ...
```

## 6. Best Practices & Troubleshooting

Follow these guidelines when type checking code:

- **Check frequently with Poe**: Run `uv run poe type-check` before
  committing code.
- **Avoid `typing.Any`**: Use specific union types, generics, or `object`
  with narrowing (`isinstance`).
- **Missing `py.typed`**: If an installed library warns of missing types,
  install its stub package (for example, `uv add --dev types-requests`).
