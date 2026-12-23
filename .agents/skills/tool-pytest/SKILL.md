---
description: >-
  Guide for the pytest testing framework in this repository.
  Use when writing, running, debugging, or configuring unit tests.
  Triggers: pytest, testing, unit tests, tmp_path, CliRunner.
name: tool-pytest
version: 1.0.0
---

# pytest Testing Stack (`tool-pytest`)

This repository uses `pytest>=9.2.0` for the offline test suite in `tests/`.
Optional plugins (`pytest-cov`, `pytest-xdist`, `pytest-randomly`, `syrupy`,
`hypothesis`) are **not** installed by default — add them via
`uv add --group dev <pkg>` only when needed.

## 1. Core CLI Commands

```bash
uv run poe test                        # Run the full offline test suite
uv run pytest tests/test_scripts.py    # Run a single test file
uv run pytest -k "check_skills"        # Run tests matching expression
uv run pytest -m "not slow"            # Run tests excluding markers
```

## 2. Configuration (`pyproject.toml`)

Pytest is configured inline under `[tool.pytest.ini_options]` in
`pyproject.toml` (there is no standalone `pytest.ini` or `.coveragerc`):

```toml
[tool.pytest.ini_options]
    addopts              = "-q -ra --durations=3 --import-mode=importlib --strict-config --strict-markers"
    faulthandler_timeout = 60
    filterwarnings       = [ "error" ]
    minversion           = "9.0"
    pythonpath           = [ "." ]
    testpaths            = [ "tests" ]
    xfail_strict         = true
```

Key behaviors:

- **`filterwarnings = ["error"]`**: Any warning fails the test run.
- **`--import-mode=importlib`**: Prevents import collisions across test modules.
- **`--strict-config` / `--strict-markers`**: Unknown config keys or
  unregistered markers fail immediately.
- **`xfail_strict = true`**: Unexpected passes (`@pytest.mark.xfail`) fail.
- **`PYTHONWARNDEFAULTENCODING = "1"`**: Set globally in `[tool.poe.env]`, so
  missing `encoding="utf-8"` on `open()` or `Path.read_text()` raises an
  `EncodingWarning` that fails tests.

## 3. Common Test Patterns in This Repository

### Testing Typer CLIs

```python
from typer.testing import CliRunner

runner = CliRunner()
result = runner.invoke(app, ["--help"])
assert result.exit_code == 0
```

When CI forces Rich colors that split option names with ANSI codes, strip ANSI
escape sequences before substring assertions (see `tests/test_scripts.py`).

### Testing File Pipelines with `tmp_path`

Always pass `encoding="utf-8"` when reading or writing text files in tests:

```python
def test_example(tmp_path: Path) -> None:
    file = tmp_path / "example.txt"
    file.write_text("hello\n", encoding="utf-8")
    assert file.read_text(encoding="utf-8") == "hello\n"
```

## 4. Agent Test Engineering Standards

1. **One Test File Per Unit Under Test**: Place new tests in the canonical
   `tests/test_<module>.py` file instead of change-named grab-bag files.
2. **Behavior-Sentence Naming**: Name tests clearly after the behavior verified
   (`test_<action>_when_<condition>` or `test_<subject>_<outcome>`).
3. **Transformation Assertions**: Assert computed outputs rather than echoing
   input arguments. Never weaken or delete an assertion just to pass a test.
4. **Regression Provenance Docstrings**: Document bug-fix tests with a concise
   `Bug / Root cause / Fix` docstring so future refactors keep them intact.
5. **No `time.sleep()` Synchronization**: Coordinate threads or async tasks
   with explicit primitives (`threading.Event`, `asyncio.Event`).
