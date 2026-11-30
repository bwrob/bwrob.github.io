#!/usr/bin/env bash
set -euo pipefail

output=${1:-_site/quant-jobs-watch}
source_dir=dashboards/jobs_panel
build_dir=$(mktemp -d)
trap 'rm -rf -- "$build_dir"' EXIT

uvx --python 3.13 playwright@1.65.2 install chromium --only-shell
uvx --python 3.13 --with playwright==1.65.2 marimo@0.26.0 export html-wasm \
  "$source_dir/app.py" --mode run --output "$build_dir/panel" --offline \
  --pyodide-index-url https://cdn.jsdelivr.net/pyodide/v314.0.0/full/

# Reuse the Quarto site stylesheet and palette without loading Bootstrap into Marimo.
{
  sed -n '/^:root {$/,/^}$/p' css/theme-light.scss
  printf '\n@media (prefers-color-scheme: dark) {\n'
  sed -n '/^:root {$/,/^}$/p' css/theme-dark.scss
  printf '}\n'
} > "$build_dir/panel/palette.css"
cp "$source_dir/panel.css" "$build_dir/panel/panel.css"
sed -i '/<\/head>/i\  <link rel="stylesheet" href="../css/styles.css">\n  <link rel="stylesheet" href="./palette.css">\n  <link rel="stylesheet" href="./panel.css">' "$build_dir/panel/index.html"
rm -f -- "$build_dir/panel/CLAUDE.md"
uv run --locked --with playwright==1.65.2 python scripts/refresh_quant_jobs.py "$build_dir/panel/public/jobs.json" \
  --previous "${JOBS_PANEL_PREVIOUS:-$output/public/jobs.json}"

mkdir -p -- "$output"
cp -a "$build_dir/panel/." "$output/"
