---
description: >
  Performs a pre-flight code review against project engineering,
  content, and tooling standards before submitting changes or opening a PR.
  Mandatory before opening a pull request or reporting an autonomous task as complete,
  even without prompt triggers.
  Use when asked to review code, conduct pre-PR audits, check typing precision,
  or audit scripts and tests.
name: workflow-code-review
---

# Pre-Flight Code Review (`workflow-code-review`)

This skill defines the code review protocol for Python repositories.
It establishes the quality gates that all code changes must satisfy before merge.

## 1. Read-Only & Grounded Review Contract

1. **Strict Read-Only Contract**: When asked to review a working tree or pull request
   diff, **report findings and stop**. Never edit any file during a review turn. Do
   not mix unrequested fixes with review output. Apply fixes only after the user
   explicitly asks you to fix specific items.
2. **Bias Ordering (Diff Before Context)**:
   Inspect `git status` and `git diff` **before** reading surrounding files or PR
   descriptions. This anchors your review to the actual code change rather than the
   author's stated intent.
3. **Risk-Tiered Review Depth**:
   Allocate review scrutiny proportionally to the risk surface of the diff:
   - **Low risk** (docs, comments, isolated test additions): Check for accuracy and
     hollow assertions.
   - **Medium risk** (standard module logic, internal refactors): Complete full 5-Point
     Matrix check.
   - **High risk** (public API signatures, concurrency/async state, serialization,
     security/subprocess boundaries, dependency changes): Trace failure modes,
     edge-case inputs, and backward compatibility.
4. **Ground Every Finding & Suppress False Positives**:
   Before reporting a finding, resolve symbols through base classes and protocols.
   - For a **correctness finding**, name the concrete input or state that triggers the
     failure.
   - For an **architectural, typing, or style finding**, quote the exact rule or
     convention it violates.
   - **Causal Root-Cause Attribution**:
     Never dismiss a failing test or lint gate as unrelated without proof.
     Check that it fails identically on the base commit and name the cause.
   - **False-Positive Suppression Filter**: Omit speculative nitpicks and hypothetical
     race conditions without a concrete trigger path. Skip issues enforced by automated
     CI gates unless currently failing. Omit stylistic preferences not codified in
     `guide-python`. If you cannot ground a finding in a failing input or an explicit
     rule, leave it out.

## 2. The 5-Point Review Matrix

Review changes across five dimensions:

### 1. Code Clarity & Diff Hygiene

- [ ] **Clear Intent**: Does the change solve the root cause rather than piling on
  defensive hacks?
- [ ] **No Diff-Narrative Comments**: Are all comments relevant to the *current*
  state of the code? Remove comments that narrate what changed relative to the
  previous version.

### 2. Type Precision & Python 3.13 Standards (`guide-python`)

- [ ] **PEP 695 Generics**: Does code use modern `def func[T]()` and `type Alias = ...`
  syntax instead of legacy `TypeVar` or `TypeAlias`?
- [ ] **Standard Collections**: Are collection protocols imported from
  `collections.abc` (`Sequence`, `Mapping`, `Iterable`), never from `typing`?
- [ ] **Immutable Data Models**: Are domain entities modeled as frozen, slotted
  dataclasses (`@dataclass(frozen=True, slots=True)`) or `TypedDict` for JSON wire
  schemas?
- [ ] **Typer CLIs**: Do CLI scripts use `typer.Typer()` with `typing.Annotated`
  rather than `argparse`?
- [ ] **Pyrefly Strict**: Does static type checking pass without bare suppressions
  (only rule-scoped `# pyrefly: ignore[code]` when unavoidable)?

### 3. Content & Rendering Hygiene (Quarto & Vale)

- [ ] **Word-Diff Check**: After multi-file or scripted prose edits, was
  `git diff --word-diff` reviewed for truncated sentences?
- [ ] **Render Verification**: If `.qmd` files changed, does `uv run poe render-changed`
  succeed without execution errors?
- [ ] **Prose & Image Rules**: Do `vale` and WebP-only checks pass?

### 4. Testing & Quality Assurance (`tests/`)

- [ ] **Targeted Tests**: Are new tests placed in the canonical
  `tests/test_<module>.py` file?
- [ ] **Transformation Assertions**: Do assertions check computed outputs rather than
  echoing input arguments? Do bug fixes include regression tests?

### 5. Hermetic Dependencies (`pyproject.toml`)

- [ ] **Declared Dependencies**: Are all third-party imports declared in
  `[project.dependencies]` or `[dependency-groups]`?
- [ ] **Lockfile Sync**: Does `uv.lock` match `pyproject.toml`?

## 3. Review Execution Workflow

Follow these steps to conduct a pre-flight review:

```bash
# 1. Inspect working tree status and diff
git status
git diff

# 2. Run all static quality gates (linting, types, prose, skills, and tests)
uv run poe code-quality

# 3. Render changed Quarto pages when .qmd files changed
uv run poe render-changed

# 4. Verify all git hooks pass via prek
uv run prek run --all-files
```

## 4. Output Review Template

Format code review feedback using the standard structure defined in
[templates/review_output.md](./templates/review_output.md).

Always include:

- Executive verdict (`APPROVE` or `CHANGES REQUESTED`).
- Verification gate outcomes (`poe code-quality`, `poe render-changed`, `prek`).
- Prioritized findings with concrete `file:line` locations and failing inputs or
  violated rules.
