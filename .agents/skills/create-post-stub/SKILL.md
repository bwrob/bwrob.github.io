---
description: >-
  Scaffold a new draft blog post stub with frontmatter, current date, draft status,
  basic paragraph structure, and a Tokyo Night placeholder cover image.
  Use this skill whenever the user asks to create, scaffold, or start a new blog post.
  Defer bespoke cover image generation until you finalize and undraft the post.
name: create-post-stub
---

# Create Post Stub

This skill scaffolds a new blog post draft on [bwrob.dev](https://bwrob.dev) with proper
naming conventions, draft status, structured outline, and a 900×600 placeholder cover
image.

## Post Lifecycle Overview

```mermaid
flowchart LR
    A["1. create-post-stub<br/>(draft: true + placeholder cover)"]
    B["2. Author & Refine<br/>(Write content & code)"]
    C["3. Finalize Post<br/>(Remove draft status)"]
    D["4. generate-post-image<br/>(Generate final bespoke cover.webp)"]
    A --> B
    B --> C
    C --> D
```

> [!IMPORTANT]
> **Do not generate custom cover art during stub creation.** The stub uses the bundled
> placeholder cover image. Defer custom AI image generation until you finish the post
> content and undraft the post.

## Blog Conventions & Taxonomy

Adhere to the following conventions when structuring post directories and metadata:

### Folder & File Rules

- **Directory Pattern**: `posts/<YY-MM-DD>-<slug>/` (two-digit year, month, day prefix).
- **Slug**: Lowercase alphanumeric with hyphens (for example `fast-ipc-pyarrow`).
- **Co-located Cover**: `posts/<YY-MM-DD>-<slug>/cover.webp` (must **always** live
  directly inside the post folder).
- **Post Entrypoint**: `posts/<YY-MM-DD>-<slug>/index.qmd`.

### Canonical Categories

Assign **exactly one** category per article from the blog's standard taxonomy (never
assign multiple tags):

| Category                    | Typical Topics                                                                             |
| :-------------------------- | :----------------------------------------------------------------------------------------- |
| **`Dev Env`**               | Terminal multiplexers (tmux), shell configuration, Linux/macOS workflows, editor setups.   |
| **`Python Recipes`**        | Idiomatic Python patterns, standard library utilities, modern typing, clean code snippets. |
| **`Design Patterns`**       | Object-oriented and functional software architecture patterns in Python.                   |
| **`Data Science`**          | Polars, PyArrow, Marimo dashboards, Pandas workflows, data pipelines.                      |
| **`Performance`**           | Profiling (Memray), memory optimization, Out-of-Memory debugging, native extensions.       |
| **`Financial Markets`**     | Quantitative finance, merger arbitrage, market structure, risk modeling.                   |
| **`Pythonic Distractions`** | Recreational math, algorithmic puzzles, creative coding.                                   |
| **`Career`**                | Engineering reflections, developer growth, industry observations.                          |
| **`Python Academy`**        | Reserved exclusively for `teaching/2025-python-academy/` curriculum modules.               |

## Standardized Workflow

Follow these steps to scaffold and initialize a new post stub:

### Primary Method: Automated Scaffolding Script

Run the Poe scaffolding task to generate the folder, placeholder image, and initialized
`index.qmd` in a single command:

```bash
uv run poe scaffold-post \
  --slug "<slug>" \
  --title "<Post Title>" \
  --category "<Category>" \
  --description "<1-2 sentence description>"
```

**Common Options**:

- **Target Directory**: `--target-dir "teaching/2025-python-academy"` (defaults to
  `posts`).
- **Draft Promotion (`_drafts/`)**: `uv run poe scaffold-post --from-drafts "<slug>"`
  promotes a staged `_drafts/xx-xx-xx-<slug>/` folder and stamps `date` and
  `date-modified`. Passing a standalone file path seeds its code into the stub.
- **Bilingual Edition**: `--bilingual` scaffolds both `index.qmd` (English) and
  `index-pl.qmd` (Polish) with `.lang-switcher` buttons.
- **Single Category Only**: Pass `--category` once (articles must carry exactly one
  tag).
- **Custom Date**: Override default today's date with `--date "YYYY-MM-DD"`.
- **Custom Opening Hook**: Pass `--hook "Opening introductory sentence..."`.

### Fallback Method: Manual Step-by-Step

If running the script is not viable, follow these manual steps:

#### 1. Compute Date & Folder Prefix

```bash
POST_DATE=$(date +%Y-%m-%d)
FOLDER_PREFIX=$(date +%y-%m-%d)
POST_DIR="posts/${FOLDER_PREFIX}-${SLUG}"
mkdir -p "$POST_DIR"
```

#### 2. Copy Placeholder Cover Image

```bash
cp .agents/skills/create-post-stub/resources/placeholder-cover.webp "$POST_DIR/cover.webp"
```

#### 3. Render the Post from the Template

Copy and substitute variables from
[resources/post-template.qmd](./resources/post-template.qmd) (`{{TITLE}}`,
`{{DESCRIPTION}}`, `{{DATE}}`, `{{CATEGORY}}`, `{{HOOK_PARAGRAPH}}`). Ensure
`description` has at least 12 words and no backticks so `tests/test_posts.py` passes.

## Verification

After scaffolding, verify the stub:

1. **Verify Placeholder Cover**:

   ```bash
   file posts/<YY-MM-DD>-<slug>/cover.webp
   ```

   Verify that it exists and is a 900×600 WebP.

2. **Verify Frontmatter**: Inspect `posts/<YY-MM-DD>-<slug>/index.qmd` for
   `draft: true`, `image: cover.webp`, and the `.nolightbox` cover embed.
   `rumdl` MD045 requires alt text, and `css/styles.css` hides `<figcaption>` on covers.

## Finalization Handoff (When Ready to Publish)

Once the post content is fully authored and ready to publish:

1. **Undraft the post**: Remove `draft: true` (or set `draft: false`) in `index.qmd`.
2. **Update modified date**: Set `date-modified: "YYYY-MM-DD"` to the current date.
3. **Generate Final Cover**: Invoke the **`generate-post-image`** skill to replace the
   placeholder `cover.webp` with bespoke cover artwork.
