#!/usr/bin/env bash
set -euo pipefail

output=${1:-_site/quant-jobs-watch}
source_dir=dashboards/jobs_panel
build_dir=$(mktemp -d)
trap 'rm -rf -- "$build_dir"' EXIT

uvx --python 3.13 playwright@1.65.2 install chromium --only-shell
mkdir -p -- "$build_dir/panel"

# Reuse the Quarto site stylesheet and palette. The theme toggle sets
# data-theme on <html>; without JS the OS preference decides.
dark_palette() {
  sed -n '/^:root {$/,/^}$/p' css/theme-dark.scss | sed "1s/^:root {$/$1 {/"
}
{
  sed -n '/^:root {$/,/^}$/p' css/theme-light.scss
  printf '\n'
  dark_palette ':root[data-theme="dark"]'
  printf '\n@media (prefers-color-scheme: dark) {\n'
  dark_palette ':root:not([data-theme])'
  printf '}\n'
} > "$build_dir/panel/palette.css"
cp "$source_dir/panel.css" "$source_dir/panel.js" "$build_dir/panel/"
cp assets/logo/logo_full.webp "$build_dir/panel/logo.webp"
cp assets/logo/favicon.webp "$build_dir/panel/favicon.webp"
cp assets/logo/quant-jobs-social.png "$build_dir/panel/social.png"
uv run --locked --with playwright==1.65.2 python -m scripts.quant_jobs.refresh "$build_dir/panel/public/jobs.json" \
  --previous "${JOBS_PANEL_PREVIOUS:-$output/public/jobs.json}"

# Keep every day's full snapshot; trends are computed from the archive.
archive="$build_dir/panel/public/snapshots"
mkdir -p -- "$archive"
previous_archive=${JOBS_PANEL_SNAPSHOTS:-$output/public/snapshots}
if [ -d "$previous_archive" ]; then
  cp -- "$previous_archive"/????-??-??.json "$archive/" 2>/dev/null || true
fi
# Name the file by the run's own UTC date (the newest fresh "checked" stamp),
# so reruns on the same day overwrite it: the latest snapshot wins.
snapshot_day=$(uv run --locked python -c '
import json, sys
sources = json.load(open(sys.argv[1], encoding="utf-8")).values()
fresh = [s["checked"] for s in sources if s["checked"] and not s["stale"]]
print(max(fresh)[:10] if fresh else "")
' "$build_dir/panel/public/jobs.json")
cp -- "$build_dir/panel/public/jobs.json" "$archive/${snapshot_day:-$(date -u +%F)}.json"

uv run --locked python -m scripts.quant_jobs.render \
  "$build_dir/panel/public/jobs.json" "$build_dir/panel/index.html" \
  --snapshots "$archive"

mkdir -p -- "$output"
cp -a "$build_dir/panel/." "$output/"
