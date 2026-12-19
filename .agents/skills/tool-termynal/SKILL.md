---
description: >-
  Guide for Termynal animated terminal widgets in Quarto blog posts and teaching
  material. Covers comment-marker and Quarto class syntax, prompts, progress
  bars, timing options, theming, and exporting animations as standalone GIFs.
  Triggers: termynal, termy, terminal animation, cli animation, animated
  terminal, termynal gif.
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
MD031 blank-line rules and is automatically skipped by `.vale.ini`
`BlockIgnores`):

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

## 4. Prompt Recipes

| Use Case                  | Fence Header                                                                              |
| :------------------------ | :---------------------------------------------------------------------------------------- |
| Windows PowerShell        | ```` ```{.console .termynal title="PowerShell" buttons="windows" prompt="PS>"} ````       |
| Python REPL + `...` block | ```` ```{.console .termynal title="python" prompt=">>>,..."} ````                         |
| Unix venv activation      | ```` ```{.console .termynal title="bash" prompt="$,(.venv) $"} ````                       |
| Windows venv activation   | ```` ```{.console .termynal title="pwsh" buttons="windows" prompt="PS>,(.venv) PS>"} ```` |

## 5. Guidelines & Lint Pitfalls

1. **Keep fence headers and lines `<= 79` columns (`rumdl` `MD013`)**: Both
   the opening `{.console .termynal ...}` line and inner lines are checked by
   `rumdl`. Target `<= 75` columns for terminal content (wrap long commands with
   trailing `\`), and drop optional timing attributes or shorten `title` (e.g.,
   `pwsh`) when combining `buttons="windows"` and multi-prompt attributes.
2. **Spaces only, no hard tabs (`rumdl` `MD010`)**: Never put literal tabs
   inside `.termynal` blocks, even when mimicking `\t`-indented CLI output.
3. **Never pre-escape HTML entities**: `termynal.lua` escapes `<`, `>`, and
   `&` automatically in output lines while preserving safe inline tags (`<b>`,
   `<code>`, etc.). Writing `&lt;ROOT&gt;` or `-&gt;` causes double-escaping
   (`&amp;lt;ROOT&amp;gt;`). Write raw `<ROOT>`, `<class 'dict'>`, `->`, and
   `>>>`.
4. **No Quarto `# <1>` code annotations**: `termynal.lua` replaces the Pandoc
   `CodeBlock` with raw HTML `<div>`, so Quarto code annotations will not
   attach.
5. **Keep terminal text `typos`-clean**: `typos` spell-checks code blocks, so
   avoid misspelled mock commands or package names that trigger false
   positives.
6. **Use Termynal selectively**: Use it for interactive CLI workflows, REPL
   sessions, command-plus-output demos, and check/test runs. Keep plain code
   blocks for executable `{python}` chunks, static config/source files
   (`~/.tmux.conf`, YAML, `AGENTS.md`), and dense copy-paste catalogs (use one
   hero Termynal showcase instead of many stacked boxes). Never use executable
   `{bash}` for static shell setup commands.
7. **Use `#` for comments**, not `//`.
8. **Interactive controls**: Readers can click **`fast →`** to skip to the end
   or **`restart ↻`** to replay the animation.

## 6. Exporting a Termynal Animation to GIF

To turn a rendered Termynal block into a shareable GIF (for social posts, READMEs,
or slides without embedding GIFs inside blog posts), use
[scripts/termynal_to_gif.py](scripts/termynal_to_gif.py).

### Prerequisites

- Render the target post into `_site/` first if it is not already rendered:
  `uv run quarto render posts/<post-dir>/index.qmd`
- `ffmpeg` on `PATH` (used for 2-pass `palettegen`/`paletteuse` GIF encoding).
- Playwright is loaded ephemerally via `uv run --with playwright==1.65.2` (not
  pinned in the base project environment).

### Usage

```bash
uv run --with playwright==1.65.2 python \
  .agents/skills/tool-termynal/scripts/termynal_to_gif.py \
  posts/26-07-02-oom-python/index.html \
  --output assets/gif/memray-oom-termynal.gif
```

### Key Options

- `--index, -i`: 0-based index of the `.termy[data-termynal]` widget on the page
  (default `0`).
- `--theme`: `dark` (default, Tokyo Night) or `light`.
- `--padding`: margin around the terminal card in CSS pixels (default `16`).
- `--scale`: device pixel ratio for crisp Retina text (default `2.0`).
- `--hold-ms`: pause duration on the final frame before looping (default `2500`).

### Storage & Lint Rules

- Save repo GIFs under `assets/gif/` (never under `posts/`, `teaching/`, or
  `assets/images/`, which enforce WebP-only via `poe code-quality` and `prek`).
- The script serves `_site/` over localhost, hides interactive `fast →` /
  `restart ↻` buttons without shifting layout, deduplicates unchanged frames to
  preserve exact typing/line timings, and encodes a looping palette-optimized GIF.
