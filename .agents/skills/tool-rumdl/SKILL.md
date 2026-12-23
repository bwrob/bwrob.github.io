---
description: >-
  Guide for rumdl Markdown and Quarto linter/formatter in Rust.
  Use when checking, formatting, and linting .md/.qmd files and embedded code blocks.
  Triggers: rumdl, markdown, quarto, check_md, format-md, rumdl.toml.
name: tool-rumdl
version: 1.0.0
---

# rumdl Markdown Linter & Formatter (`tool-rumdl`)

`rumdl` is a fast Markdown and Quarto linter and formatter written in Rust.
In this repository, `rumdl` checks `.md` and `.qmd` files and formats embedded
Python code blocks with Ruff and JSON blocks with `jq`.

This project configures `rumdl` in `rumdl.toml` with `flavor = "quarto"`,
an 88-character prose limit, and a 79-character code-block limit
(`.agents/**/*.md` overrides to `flavor = "gfm"`).

## 1. Core CLI Commands

Lint and format Markdown and Quarto files with these commands:

```bash
uv run rumdl check                     # Lint all .md and .qmd files
uv run rumdl check path/to/post.qmd    # Lint a single file
uv run rumdl fmt                       # Format all .md, .qmd, and code blocks
uv run rumdl fmt --check               # Check formatting without modifying files
```

This project wires task aliases into Poe:

```bash
uv run poe check_md                    # Runs rumdl check
uv run poe format-md                   # Runs rumdl fmt
uv run poe format-check-md             # Runs rumdl fmt --check
```

## 2. Configuration Location

Configure `rumdl` through **`rumdl.toml`** at the project root:

```toml
enable = ["ALL"]
disable = ["MD078"]
extend-enable = ["MD060", "MD080", "MD082", "MD083"]
flavor = "quarto"
line-length = 88
respect-gitignore = true
# Report wording rules without rewriting prose during `poe fix`.
unfixable = ["MD044", "MD063"]

[per-file-flavor]
    ".agents/**/*.md" = "gfm"

[code-block-tools]
    enabled = true
    on-error = "warn"
    on-missing-tool-binary = "warn"

    [code-block-tools.language-aliases]
        "bash"     = "shell"
        "python3"  = "python"
        "{bash}"   = "shell"
        "{json}"   = "json"
        "{python}" = "python"

    [code-block-tools.languages.python]
        format = ["ruff:format"]
        lint   = ["ruff:check"]

    [code-block-tools.tools."ruff:format"]
        command = ["ruff", "format", "--line-length=79", "-"]
```

`rumdl.toml` enables `MD060` (aligned tables), `MD063` (title-case headings,
unfixable), `MD080` (unique heading anchors), `MD082`, `MD083`, `MD090`, and
`MD093` on posts and teaching pages. Polish posts and `.agents/skills/**/*.md`
have scoped `[per-file-ignores]`.

## 3. Common Configuration Changes During Development

### A. Allowing Additional HTML Elements (MD033)

Add custom HTML tags to `[MD033].allowed-elements` in `rumdl.toml`:

```toml
[MD033]
    allowed-elements = [
        "a", "audio", "br", "details", "div", "iframe", "img", "kbd",
        "span", "sub", "summary", "sup", "table", "tbody", "td", "th",
        "thead", "tr", "video",
    ]
```

### B. Line Length Rules (MD013)

```toml
[MD013]
    code-block-line-length = 79
    code-blocks            = true
    headings               = false
    line-length            = 88
    math-blocks            = false
    reflow                 = true
    tables                 = false
```

### C. Proper Names (MD044) & Title Case (MD063)

`MD044` and `MD063` are in `unfixable`, so `poe fix` reports them without
rewriting words. Fix violations by hand or extend `[MD063].ignore-words` for
lowercase tool/identifier names (such as `uv`, `uvx`, `fzf`, or `venv`).

## 4. Important Markdown Rules

1. **Put blank lines before lists (MD032)**.
2. **Do not put trailing punctuation on headings (MD026)**.
3. **Put blank lines before and after code fences (MD031)**.
4. **Always specify fence languages (MD040)**: Use ```` ```python ````,
   ```` ```bash ````, ```` ```mermaid ````, never bare ```` ``` ````.
5. **Always provide cover alt text (MD045)**: Never use empty `![](cover.webp)`.
   `css/styles.css` automatically hides `<figcaption>` on `cover.*` images.
