---
description: >-
  Maintain site themes, layout, navigation scripts, and landing pages on bwrob.dev.
  Mandatory whenever editing css/, js/, _quarto.yml, scripts/build_post_nav.py,
  index.qmd, resume/index.qmd, teaching/index.qmd, hobbies/index.qmd, or 404.qmd,
  even without prompt triggers.
  Triggers: theme, styles.css, scss, palette, portal-ui, post-meta, post-nav,
  navbar, sidebar, landing page, layout.
name: site-ui
---

# Site Theme, Layout, and Portal UI (`site-ui`)

This skill documents the styling, theme-token, navigation, and landing-page
contracts across [bwrob.dev](https://bwrob.dev).

## 1. Theme Palette Coupling (`css/theme-*.scss`)

`css/theme-dark.scss` (Tokyo Night dark mode) and `css/theme-light.scss` (Deep Tech
light mode) define the site color tokens inside top-level `:root { ... }` blocks.

- **Shared with Quant Jobs Watch**: `dashboards/jobs_panel/build.sh` extracts
  `palette.css` from both SCSS files using `sed -n '/^:root {$/,/^}$/p'`.
- **Enforced by tests**: `tests/test_quant_jobs.py::REQUIRED_PALETTE_TOKENS` checks
  that all required CSS custom properties stay present in both `:root` blocks.
- **Formatting**: Format CSS and SCSS files with `uv run poe format-css` (Prettier
  via `prek`). Check without mutating via `uv run poe check-css`.

## 2. Quarto Micro-Scripts (`js/` and `scripts/build_post_nav.py`)

`_quarto.yml` injects two scripts after `<body>` on every rendered page:

| File                        | Responsibility                                                                               |
| :-------------------------- | :------------------------------------------------------------------------------------------- |
| `js/portal-ui.html`         | Top reading progress bar, active navbar state, external link icons, `Cmd/Ctrl+K` search      |
| `js/post-meta.html`         | Reading time, `.lang-switcher` promotion, Python Academy breadcrumbs, Prev/Next/Related nav  |
| `scripts/build_post_nav.py` | Quarto `project.post-render` hook building `_site/assets/data/post-nav.json` from listings   |

- `scripts/build_post_nav.py` skips cleanly during single-page renders when
  `_site/listings.json` does not exist.
- `js/post-meta.html` reads `assets/data/post-nav.json` at runtime to render
  Prev/Next and Related post cards at the bottom of articles.

## 3. Landing Pages and Shared Layout Classes

The top-level pages (`resume/index.qmd`, `teaching/index.qmd`, `hobbies/index.qmd`,
and `404.qmd`) share a unified layout:

- Use `page-layout: article`, `toc: false`, and a page-specific `body-classes` entry
  (`resume-page`, `teaching-page`, `hobbies-page`, `error-page`).
- Start each landing page with a `::: {.page-header-block}` container so header
  spacing and max-width stay aligned across sections.
- `index.qmd` uses `page-layout: full` with a 3-column Quarto grid listing `posts`
  and `teaching/2025-python-academy/*/` while excluding `!posts/**/*-pl.qmd`.

## 4. Python Academy Module Wiring (4-Place Sync)

When adding, renaming, or reordering a module under `teaching/2025-python-academy/`,
update all four locations:

1. `teaching/2025-python-academy/<YY-MM-DD>-<slug>/index.qmd` (lesson folder).
2. `_quarto.yml` under `website.sidebar` (`id: python-academy`).
3. `teaching/index.qmd` (`.academy-module-grid`) and
   `teaching/2025-python-academy/index.qmd` (syllabus list).
4. `js/post-meta.html` (`moduleSlugs` array for breadcrumb numbering).

`tests/test_posts.py::test_python_academy_modules_stay_in_sync` enforces this
invariant automatically.

## 5. Verification

```bash
uv run poe fix
uv run poe code-quality
uv run poe preview
```
