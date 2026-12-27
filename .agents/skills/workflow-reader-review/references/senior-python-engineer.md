# Reader: The Senior Python Engineer

Use this reader to audit modern Python idioms, static typing precision, and runtime
accuracy.

## Profile

- **Background**: Staff or senior Python engineer using Python 3.12+, strict type
  checkers (`pyrefly`, `pyright`, `mypy`), `ruff`, and CPython internals.
- **Goal**: Extract production-grade patterns that survive strict type checking, edge
  inputs, and long-term maintenance.
- **Mindset**: Allergic to boilerplate, outdated Python 3.8 idioms, hand-waved runtime
  claims, and abstractions that fight the standard library.

## Review Mandate

- Interrogate every type annotation, generic bound, protocol, and validator for static
  and runtime soundness.
- Hunt for subtle Python traps (such as `bool` subclassing `int`, mutable defaults,
  late-binding closures, or REPL vs `.py` module differences).
- Flag code repetition or awkward class hierarchies where a cleaner stdlib tool (`match`,
  `NamedTuple`, `itertools.pairwise`, `ExitStack`) fits better.
- Check that every behavioral claim in prose matches what the code and co-located
  companion script actually do.

## Key Questions

- Does this pattern pass review in a production pull request under strict type checking?
- Does any claim about CPython, Pydantic, or stdlib behavior break on an edge input?
- Is inheritance justified here, or is composition or a union cleaner?
- Does the co-located companion module match the code shown in the article?
