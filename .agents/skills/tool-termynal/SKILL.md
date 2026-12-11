---
description: >-
  Guide for Termynal animated terminal widgets in Quarto blog posts and teaching
  material. Covers comment-marker and Quarto class syntax, prompts, progress
  bars, timing options, and theming. Triggers: termynal, termy, terminal
  animation, cli animation, animated terminal.
name: tool-termynal
---

# Termynal Animated Terminal

This repository includes a local Quarto filter extension at
`_extensions/termynal/` (registered globally in `_quarto.yml`). It converts
marked static code blocks into animated Termynal widgets on HTML pages while
leaving PDF exports as normal code blocks.

Assets (`termynal.css`, `termynal.js`) are injected only on pages that contain
a Termynal block. Animations start when scrolled into view
(`IntersectionObserver`) and respect `prefers-reduced-motion: reduce`.

## 1. Authoring Syntax

Two equivalent authoring styles are supported:

### Option A: Quarto Code-Block Class (Recommended)

Add the `.termynal` class to a fenced code block (plays nicely with `rumdl`
MD031 blank-line rules):

````markdown
```{.console .termynal title="bash"}
$ uv run poe code-quality
# Run linters, type checks, and tests
---> 100%
All checks passed!
```
````

Custom prompts (e.g., Python REPL) and timing overrides use standard Quarto
attributes:

````markdown
```{.console .termynal title="python" prompt="$,>>>" type-delay="50"}
$ uv run python
>>> print("Hello from bwrob.dev")
Hello from bwrob.dev
```
````

### Option B: HTML Comment Marker

Place `<!-- termynal -->` (or with inline config) directly before a fenced code
block:

````markdown
<!-- termynal: {title: "python", prompt_literal_start: ["$", ">>>"]} -->

```console
$ python
>>> 2 + 2
4
```
````

> [!NOTE]
> Leave a blank line between `<!-- termynal -->` and the fenced block so
> `rumdl` MD031 stays happy; Pandoc parses both as adjacent blocks.

## 2. Line Syntax Mapping

| Syntax        | Parsed Type     | Animation Behavior                                           |
| :------------ | :-------------- | :----------------------------------------------------------- |
| `$ <cmd>`     | `input`         | Types characters with animated cursor and `$` prompt.        |
| `>>> <cmd>`   | `input`         | Types command when `>>>` is listed in `prompt`.              |
| `<cmd> \`     | `input` (multi) | Continues input command across lines ending with `\`.        |
| `# <comment>` | `comment`       | Displays instant comment styled with `--termynal-comment`.   |
| `---> 100%`   | `progress`      | Animates a progress bar up to the specified percentage.      |
| `<b>text</b>` | `output`        | Output preserving safe tags (`b`, `i`, `code`); `<` escaped. |
| `plain text`  | `output`        | Plain output revealed after `line-delay`.                    |

## 3. Supported Options

| Quarto Attribute | Comment Config Key     | Default   | Description                                      |
| :--------------- | :--------------------- | :-------- | :----------------------------------------------- |
| `title`          | `title`                | `"bash"`  | Title displayed in the terminal top bar.         |
| `prompt`         | `prompt_literal_start` | `"$"`     | Comma-separated prompts (or JSON array in HTML). |
| `buttons`        | `buttons`              | `"macos"` | Window controls style (`"macos"` or `"windows"`).|
| `start-delay`    | —                      | `600`     | Delay (ms) before animation starts.              |
| `type-delay`     | —                      | `60`      | Delay (ms) per typed character.                  |
| `line-delay`     | —                      | `500`     | Delay (ms) between output lines.                 |
| `cursor`         | —                      | `"▋"`     | Blinking cursor glyph during typing.             |

## 4. Guidelines

1. **Keep lines concise (under 65–75 columns)** so terminals do not require
   horizontal scrolling on narrow viewports.
2. **Use static code blocks** (`console`, `bash`), never executable `{python}`
   chunks.
3. **Use `#` for comments**, not `//`.
4. **Interactive controls**: Readers can click **`fast →`** to skip to the end
   or **`restart ↻`** to replay the animation.
