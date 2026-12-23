---
description: >-
  Guide for Prettier code formatter for YAML manifests and CSS/SCSS stylesheets.
  Use when formatting, linting, checking, or configuring YAML and CSS files.
  Triggers: prettier, yaml, css, scss, format-yaml, format-css.
name: tool-prettier
version: 1.0.0
---

# Prettier Code Formatter (`tool-prettier`)

`prettier` formats YAML manifests and CSS/SCSS stylesheets via `prek`
(`mirrors-prettier` `v3.1.0` in `prek.toml`). This repository uses Prettier's
defaults with `.editorconfig` setting 2-space indentation for
`*.{css,scss,yaml,yml}` (there is no `.prettierrc.yaml`).

## 1. Core CLI Commands

Format and check YAML and CSS/SCSS files through `prek` or Poe tasks:

```bash
uv run prek run prettier-yaml --all-files  # Format all YAML manifests
uv run prek run prettier-css --all-files   # Format all CSS & SCSS stylesheets
```

Poe task aliases:

```bash
uv run poe format-yaml                     # Runs prek run prettier-yaml --all-files
uv run poe format-css                      # Runs prek run prettier-css --all-files
uv run poe check-yaml                      # Non-mutating Prettier check on YAML
uv run poe check-css                       # Non-mutating Prettier check on CSS & SCSS
uv run poe fix                             # Includes format-css and format-yaml
uv run poe code-quality                    # Includes check-css and check-yaml
```

## 2. Scoped File Matching (`prek.toml`)

- **`prettier-css`**: Covers `css/`, `dashboards/`, and `_extensions/termynal/`
  for `css` and `scss` files.
- **`prettier-yaml`**: Covers YAML files while excluding `_extensions/`, `_site/`,
  `_freeze/`, and `.venv/`.

## 3. Best Practices & Troubleshooting

- **Run Through Poe or `prek`**: Both run `mirrors-prettier` hermetically with
  no global Node.js or npm required.
- **No Unwanted Global Rewrites**: Always target the `prettier-css` or
  `prettier-yaml` alias instead of bare `prettier`.
