---
description: >-
  Guide for Typst layout engine and Quarto Typst PDF exports.
  Use when authoring vector SVG assets, customizing Typst PDF templates, or
  debugging `poe render-pdf` exports.
  Triggers: typst, vector, svg, logo, typesetting, render-pdf.
name: tool-typst
version: 1.0.0
---

# Typst Layout Engine (`tool-typst`)

`typst` is a fast typesetting and document layout engine written in Rust.
Quarto bundles `typst` internally for PDF exports (`format: typst`).

## 1. Core CLI Commands

In this repository, invoke Typst via Quarto's bundled binary or the Poe PDF
task:

```bash
uv run poe render-pdf <slug>              # Render post/curriculum to assets/pdf/
quarto typst compile input.typ output.svg # Compile Typst source to vector SVG
quarto typst compile input.typ output.pdf # Compile Typst source to PDF
quarto typst fonts                        # List fonts visible to Quarto Typst
```

*(Note: standalone `typst` is not a dependency in `pyproject.toml`; use
`quarto typst` unless you install the standalone CLI.)*

## 2. Syntax Fundamentals

Typst uses three distinct syntactic modes:

1. **Markup Mode** (default): Plain text, headings (`= Title`), bold
   (`*text*`), and italics (`_text_`).
2. **Code Mode** (prefixed with `#`): Function calls, variable assignments,
   and layout blocks.
3. **Content Blocks** (enclosed in `[...]`): Pass formatted markup into
   functions.

## 3. Guidelines and Troubleshooting

- **Missing Fonts**: Check available fonts with `quarto typst fonts`.
- **Clean Build Artifacts**: `render_post_pdf.py` removes temporary `.typ` and
  `*_files/` artifacts after moving the PDF into `assets/pdf/`.
- **WebP for Post Assets**: Raster cover images and post figures must remain
  WebP (`_check_image_formats` blocks `.png`, `.jpg`, `.jpeg`, `.gif` under
  `posts/`, `teaching/`, and `assets/images/`).
