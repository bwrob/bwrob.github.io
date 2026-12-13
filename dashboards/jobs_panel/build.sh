#!/usr/bin/env bash
set -euo pipefail

output=${1:-_site/quant-jobs-watch}
source_dir=dashboards/jobs_panel
build_dir=$(mktemp -d)
trap 'rm -rf -- "$build_dir"' EXIT

# JOBS_PANEL_REUSE=1 rebuilds the page from the previous jobs.json without
# fetching any board. Without a previous file it falls back to a full refresh.
previous_jobs=${JOBS_PANEL_PREVIOUS:-$output/public/jobs.json}
reuse=0
if [ "${JOBS_PANEL_REUSE:-0}" = 1 ] && [ -s "$previous_jobs" ]; then
  reuse=1
fi

if [ "$reuse" = 0 ]; then
  uvx --python 3.13 playwright@1.65.2 install chromium --only-shell
fi
mkdir -p -- "$build_dir/panel"

# Reuse the Quarto site stylesheet and palette. The theme toggle sets
# data-theme on <html>; without JS the OS preference decides.
light_rules=$(sed -n '/^:root {$/,/^}$/p' css/theme-light.scss)
dark_rules=$(sed -n '/^:root {$/,/^}$/p' css/theme-dark.scss)
if [ -z "$light_rules" ] || [ -z "$dark_rules" ]; then
  echo "Error: failed to extract :root palette block from css/theme-*.scss" >&2
  exit 1
fi
dark_palette() {
  printf '%s\n' "$dark_rules" | sed "1s/^:root {$/$1 {/"
}
{
  printf '%s\n\n' "$light_rules"
  dark_palette ':root[data-theme="dark"]'
  printf '\n@media (prefers-color-scheme: dark) {\n'
  dark_palette ':root:not([data-theme])'
  printf '}\n'
} > "$build_dir/panel/palette.css"
cp "$source_dir/panel.css" "$source_dir/panel.js" "$build_dir/panel/"
cp assets/logo/logo_full.webp "$build_dir/panel/logo.webp"
cp assets/logo/favicon.webp "$build_dir/panel/favicon.webp"
cp assets/logo/quant-jobs-social.png "$build_dir/panel/social.png"
mkdir -p -- "$build_dir/panel/public"
# Description verdicts carry over between runs, rebuilds included, so each
# listing's description is read once rather than every day.
verdicts="$build_dir/panel/public/verdicts.json"
previous_verdicts=${JOBS_PANEL_VERDICTS:-$output/public/verdicts.json}
if [ -s "$previous_verdicts" ]; then
  cp -- "$previous_verdicts" "$verdicts"
fi
if [ "$reuse" = 1 ]; then
  cp -- "$previous_jobs" "$build_dir/panel/public/jobs.json"
else
  uv run --locked --with playwright==1.65.2 python -m scripts.quant_jobs.refresh "$build_dir/panel/public/jobs.json" \
    --previous "$previous_jobs" --verdicts "$verdicts"
fi

# Keep every day's full snapshot; trends are computed from the archive.
archive="$build_dir/panel/public/snapshots"
mkdir -p -- "$archive"
previous_archive=${JOBS_PANEL_SNAPSHOTS:-$output/public/snapshots}
if [ -d "$previous_archive" ]; then
  cp -- "$previous_archive"/????-??-??.json "$archive/" 2>/dev/null || true
fi
# Name the file by the run's own UTC date (the newest fresh "checked" stamp).
# Reruns on the same day update that day's snapshot with the union of
# positions discovered on that day (merged by refresh.py).
# A reuse run fetched nothing, so it leaves the archive as it is.
if [ "$reuse" = 0 ]; then
snapshot_day=$(uv run --locked python -c '
import json, sys
from pathlib import Path
sources = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8")).values()
fresh = [s["checked"] for s in sources if s["checked"] and not s["stale"]]
print(max(fresh)[:10] if fresh else "")
' "$build_dir/panel/public/jobs.json")
cp -- "$build_dir/panel/public/jobs.json" "$archive/${snapshot_day:-$(date -u +%F)}.json"
fi

uv run --locked python -m scripts.quant_jobs.render \
  "$build_dir/panel/public/jobs.json" "$build_dir/panel/index.html" \
  --snapshots "$archive"

mkdir -p -- "$output"
cp -a "$build_dir/panel/." "$output/"
