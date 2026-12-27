---
description: >-
  Finalize a blog post draft for publication on bwrob.dev.
  Use this skill when a draft is fully written and ready to be polished, undrafted,
  quality-checked, paired with bespoke cover artwork, and verified for publishing.
name: finalize-post
---

# Finalize Post

This skill orchestrates the end-of-lifecycle process for publishing a blog post on
[bwrob.dev](https://bwrob.dev), transitioning a draft into a polished, production-ready
article.

## Finalization Checklist

```mermaid
flowchart TD
    A["1. Inspect Post Content<br/>(Ensure body is complete)"]
    B["2. Undraft & Update Date<br/>(draft: false, date-modified)"]
    C["3. Run Quality Checks<br/>(poe code-quality / rumdl fmt)"]
    D["4. Check / Generate Cover Art<br/>(Invoke generate-post-image)"]
    E["5. Verify Quarto Render<br/>(quarto render or preview)"]
    A --> B
    B --> C
    C --> D
    D --> E
```

## Workflow Steps

Execute the following steps in sequence when preparing a draft for publication:

### 1. Inspect Post Content

Read `posts/<post-slug>/index.qmd`:

- Check that real content replaces all placeholder tokens (`{{...}}`).
- Check that the article follows the blog's structure: Hook $\rightarrow$ Motivation
  $\rightarrow$ Walkthrough $\rightarrow$ Key Takeaways.
- Check that code blocks have proper language identifiers (for example `python` or
  `bash`) and stay within the 79-column code-block limit enforced by `rumdl`.
- For cheatsheets or command-reference posts, set `code-line-numbers: false` in
  frontmatter so readers can scan and copy commands cleanly.
- Run an editorial pass with the `editorial-review` skill and inspect
  `uv run poe vale-review`.
- If the post provides a standalone companion script (`posts/<post-slug>/*.py`),
  link it from a `::: {.callout-note}` in the post and run `uv run pyrefly check`.

### 2. Undraft and Update Timestamp

In `posts/<post-slug>/index.qmd` frontmatter (and `index-pl.qmd` if bilingual):

1. Remove `draft: true` (or change to `draft: false`).

2. Update `date-modified` to today's date:

   ```yaml
   date-modified: "YYYY-MM-DD"
   ```

### 3. Run Quality & Formatting Checks

Execute the repository auto-fixer and quality suite to format Markdown (`rumdl`),
format/lint Python (`ruff`), lint prose (`vale`), and check types (`pyrefly`):

```bash
uv run poe fix
uv run poe code-quality
```

If specific Markdown files need targeted reformatting to the 88-column limit:

```bash
uv run rumdl fmt "posts/<post-slug>/index.qmd"
# If bilingual:
uv run rumdl fmt "posts/<post-slug>/index-pl.qmd"
```

### 4. Replace Placeholder Cover Art

Check if `posts/<post-slug>/cover.webp` is still the placeholder or needs bespoke art:

- If the cover is still the placeholder (or needs an update), invoke the
  **`generate-post-image`** skill.
- Follow the visual art direction in
  [../generate-post-image/references/style-guide.md](../generate-post-image/references/style-guide.md)
  to produce an optimized 900×600 WebP at `posts/<post-slug>/cover.webp`.

### 5. Check Quarto Rendering

Test rendering the post locally to check for Quarto syntax errors or broken references:

```bash
uv run quarto render "posts/<post-slug>/index.qmd"
# Or every page changed vs origin/quarto-main (what CI will re-execute):
uv run poe render-changed
```

To export a downloadable PDF version alongside the post, render it via Quarto Typst:

```bash
uv run poe render-pdf "posts/<post-slug>"
```

Or view the rendered post in the browser via the background preview task:

```bash
uv run poe preview
```

Visit `http://localhost:3333/` to inspect layout, figure alignment, and code block
formatting.

## Publication Handoff

When all checks succeed, commit the post to `quarto-main` using the repository's
conventional commit format. Pushing to `quarto-main` triggers
`.github/workflows/deploy.yml`, which restores `_freeze/` and `/quant-jobs-watch/`
and publishes to `gh-pages`:

```bash
git add posts/<post-slug>/
git commit -m "feat(posts): publish <post-slug>"
```
