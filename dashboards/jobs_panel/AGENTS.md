# Quant Jobs Watch Agent Guidelines

Quant Jobs Watch (`/quant-jobs-watch/`) is a standalone static tracker of Polish
quantitative finance, risk modelling, model validation, valuation, actuarial, and
markets engineering roles. `dashboards/jobs_panel/build.sh` builds it independently of
Quarto.

Before editing `dashboards/jobs_panel/`, load
**`quant-jobs-adapter`** (board onboarding, ATS helpers, classification regexes),
**`quant-jobs-triage`** (CI failure triage, guards, heuristic audits), and **`poe`**
(modular `poe_tasks.toml` conventions).

## Overview and Commands

Poe tasks for this subsystem live in `dashboards/jobs_panel/poe_tasks.toml` and are
gathered by `pyproject.toml` (`[tool.poe].include`):

| Command                       | Purpose                                                                                                                                     |
| :---------------------------- | :------------------------------------------------------------------------------------------------------------------------------------------ |
| `uv run poe build-jobs-panel` | Run `build.sh`: fetch, snapshot, render HTML + RSS + JSON                                                                                   |
| `uv run poe refresh-jobs`     | Discover jobs against `gh-pages`, update today's snapshot (set union), and push `quant-jobs-watch/` to `gh-pages` (`--no-push` for dry run) |
| `uv run poe review-jobs`      | Run unfiltered fetch into `/tmp/jobs-unfiltered.json`                                                                                       |

Useful direct and offline commands:

```bash
# Rebuild HTML/RSS from an existing snapshot without network fetches:
JOBS_PANEL_REUSE=1 JOBS_PANEL_PREVIOUS=.temp/jobs.json \
  uv run poe build-jobs-panel

# Render HTML/RSS directly into a scratch directory:
uv run python -m dashboards.jobs_panel.quant_jobs.render \
  .temp/jobs.json .temp/index.html --snapshots .temp/snapshots
```

### Build Script Environment Variables

`dashboards/jobs_panel/build.sh` reads these environment variables (used by CI in
`.github/workflows/deploy.yml` and local rebuilds):

- `JOBS_PANEL_REUSE`: Set to `1` with a non-empty `JOBS_PANEL_PREVIOUS` to skip
  Playwright installation, board scraping, and snapshot archiving, and rebuild HTML/RSS
  from the previous snapshot.
- `JOBS_PANEL_PREVIOUS`: Path to the prior `jobs.json` (defaults to
  `<output>/public/jobs.json`). Passed to `refresh.py --previous`.
- `JOBS_PANEL_VERDICTS`: Path to the prior `verdicts.json` (defaults to
  `<output>/public/verdicts.json`).
- `JOBS_PANEL_SNAPSHOTS`: Directory of archived `YYYY-MM-DD.json` snapshots (defaults
  to `<output>/public/snapshots`).
- `JOBS_PANEL_ALERTS`: If set by `refresh.py`, writes alert lines here; `deploy.yml`
  publishes first and fails the daily job afterward when non-empty.

## Architecture and Pipeline

End-to-end data flow:

```text
adapters/ (ADAPTERS)
  -> refresh.py (concurrent fetch + retry + same-day union merge)
  -> jobs.json + snapshots/YYYY-MM-DD.json + verdicts.json
  -> render.py + trends.py
  -> index.html + feed.xml + api/index.json + api/jobs.json + api/jobs.schema.json
     + palette.css + static assets
```

| File                                             | Responsibility                                                                           |
| :----------------------------------------------- | :--------------------------------------------------------------------------------------- |
| `dashboards/jobs_panel/index.html`               | `string.Template` HTML shell, tabs, filters, theme pre-script                            |
| `dashboards/jobs_panel/panel.css`                | Panel styling consuming `palette.css` tokens                                             |
| `dashboards/jobs_panel/panel.js`                 | Multi-select filters, URL sync, sorting, chart hover, theme                              |
| `dashboards/jobs_panel/build.sh`                 | Palette copy, refresh/reuse, archive, render staging                                     |
| `dashboards/jobs_panel/poe_tasks.toml`           | Subsystem Poe tasks (`build-jobs-panel`, `refresh-jobs`, etc.)                           |
| `dashboards/jobs_panel/quant_jobs/models.py`     | `Job` and `Source` `TypedDict` schemas                                                   |
| `dashboards/jobs_panel/quant_jobs/heuristics.py` | Title/description classification regexes and verdict cache                               |
| `dashboards/jobs_panel/quant_jobs/adapters/`     | Subpackage: `http`, `ats`, `banks`, `funds_trading`, `consulting_boards`, and `ADAPTERS` |
| `dashboards/jobs_panel/quant_jobs/refresh.py`    | Concurrent run loop, retry pass, same-day union, `alerts()`                              |
| `dashboards/jobs_panel/quant_jobs/sync.py`       | `poe refresh-jobs` wrapper: `gh-pages` worktree refresh & push                           |
| `dashboards/jobs_panel/quant_jobs/render.py`     | `BOARDS`, `INTERMEDIARIES`, HTML/table/bar rendering, RSS feed                           |
| `dashboards/jobs_panel/quant_jobs/trends.py`     | 90-day SVG trend plots, small multiples, median board lifetimes                          |

### Registry and Concurrency Invariants

- **`ADAPTERS <= BOARDS`**: Every key in `ADAPTERS` (`adapters/__init__.py`) must exist
  in `BOARDS` (`render.py`) with an `https://` public careers URL. Boards without an
  adapter stay in `BOARDS` and display as `Unavailable` on the Fetch status tab.
- **Agencies and consultancies**: Add recruitment and consulting firms (including those
  surfaced indirectly via `JustJoin.it`) to `INTERMEDIARIES` in `render.py` so the UI
  groups them separately from direct employers.
- **`ContextPool` required**: Never use `ThreadPoolExecutor` directly inside
  `adapters/`. Use `ContextPool` so `refresh.py`'s `board_budget(300)` `ContextVar`
  deadline propagates to worker threads.
- **Workday and shared-host pacing**: Use `_workday_request` (`curl` + `_workday_pace`)
  for Workday tenants, and register shared rate-limited hosts in `HOST_GAPS`.
- **`CI_BLOCKED` and `KNOWN_OUTAGES`**: Boards in `refresh.CI_BLOCKED` block GitHub
  Actions runner IPs; boards in `refresh.KNOWN_OUTAGES` have a confirmed third-party
  outage with an explicit `YYYY-MM-DD` expiry date. CI suppresses their staleness
  alerts (until expiry for `KNOWN_OUTAGES`) while still alerting on listing drops.

## Data Contracts and History

- **Schemas (`dashboards/jobs_panel/quant_jobs/models.py`)**:
  - `Job`: required `title`, `employer`, `location`, `category`, `updated`, `url`;
    optional `early_career`, `first_seen`, `weak`, and internal `unchecked` (stripped
    by `refresh._resolve_unchecked` and never published).
  - `Source`: `jobs`, `checked` (single run-level ISO UTC timestamp), `stale`, and
    optional `tracked_since`.
- **Listing identity (`refresh._job_key`)**: Uses `job["url"]`, except for `PwC`, where
  requisition IDs (`(?:/job/|_)(\d+WD)(?:-\d+)?/?$`) unify listings across its Workday
  and Polish career portals.
- **Same-day set-union merging (`refresh._merge_same_day`)**: When
  `previous["checked"][:10] == now[:10]`, `_refresh` merges `previous["jobs"]` with the
  current run's resolved listings keyed by `_job_key`. Overlapping listings take the
  latest run's fields while keeping `first_seen`; positions seen earlier that UTC day
  but absent in a rerun remain in the daily pool (`jobs.json` and
  `snapshots/YYYY-MM-DD.json`). Runs on a new UTC day do not inherit closed listings,
  and `--unfiltered` (`poe review-jobs`) disables merging.
- **`gh-pages` state**: `jobs.json`, `verdicts.json`, and `snapshots/YYYY-MM-DD.json`
  live only on `gh-pages` under `quant-jobs-watch/public/`. `deploy.yml` restores them
  before every build; never rebuild production without them.
- **Verdict cache (`verdicts.json`)**: Caches description classifications so each
  listing's description is fetched once. Verdicts expire after `VERDICT_DAYS = 30`, and
  `refresh._verdicts_version()` hashes `heuristics.py` so only edits to `heuristics.py`
  invalidate the cache automatically. Unreadable descriptions set `unchecked = True`
  without caching a rejection.
- **New badge & RSS (`render.py`)**: `first_seen` records when a listing appeared;
  `tracked_since` records when a source's history began. Baseline listings
  (`first_seen <= tracked_since[:10]`) never count as `New`; later listings with no
  board posting date count as `New` for `NEW_WINDOW = 7` days. `feed.xml` publishes up
  to `FEED_ITEMS = 50` newest `New` listings.

## Frontend, Template, and Theme Contracts

- **Template placeholders (`index.html`)**: Rendered via Python `string.Template`.
  Escape any literal `$` in `index.html` as `$$`. `$assets_version` is a 12-char
  SHA-256 prefix over `panel.js + panel.css` for cache busting.
- **DOM and URL contract (`panel.js` <-> `render.py` / `trends.py`)**:
  - Tabs (`jobs`, `stats`, `fetch-status`, `api`) and filters (`q`, `source`, `role`,
    `location`, `career`, `new`, `sort`, `graph-source`) sync with `URL.searchParams`.
    (`tab=graphs` is accepted as a legacy alias for `stats`).
  - Each `.quant-job` row carries `data-employer`, `data-group`, `data-category`,
    `data-location`, `data-title`, `data-career-stage`, `data-date`, and `data-new`.
  - Each `.quant-plot` carries `data-kind`, `data-label`, `data-dates`, and
    `data-values` (JSON arrays of calendar dates and counts/`null` gaps) for hover
    crosshairs and tooltips.
  - Client-side JS also promotes `[data-status="Current"]` cells older than 36 hours to
    `Stale` based on `data-checked`.
- **Shared palette (`css/palette.css`)**: `build.sh` copies `css/palette.css` into
  the panel bundle, and `index.html` reads `localStorage.getItem("quarto-color-scheme")`
  (defaulting to dark). Preserve all tokens checked by
  `tests/test_quant_jobs.py::REQUIRED_PALETTE_TOKENS`.
- **Published files**: `build.sh` copies only explicit assets (`palette.css`,
  `panel.css`, `panel.js`, logos, `index.html`, `feed.xml`, `api/index.json`,
  `api/jobs.json`, `api/jobs.schema.json`, and `public/`). Files such as `AGENTS.md`
  and `poe_tasks.toml` are not copied to `_site/quant-jobs-watch/`.

## Resilience, Alerts, and Trends

- **Failure handling (`refresh.py`)**: Per-board fetches run with
  `BOARD_BUDGET_SECONDS = 300`. On `SOURCE_ERRORS`, the board retains its previous
  snapshot with `stale: True`; transient rate limits or network errors get one retry
  pass after `RETRY_PASS_DELAY_SECONDS = 90` (`workers = 2`).
- **Alert rules (`refresh.alerts`)**: Reports boards that have never succeeded, have
  been stale `>= STALE_DAYS` (3 days, unless in `CI_BLOCKED`), dropped to 0 from
  `>= ZERO_DROP_MIN_PREVIOUS` (3), or dropped below `DROP_RATIO` (0.5) from
  `>= DROP_MIN_PREVIOUS` (6).
- **Trends (`trends.py`)**: Renders up to `WINDOW_DAYS = 90` calendar days once at
  least `MIN_DAYS = 2` snapshots exist. Listings count as closed only when their source
  was fresh in both consecutive daily snapshots, and the median time-on-board table
  appears once `MIN_CLOSED = 5` tracked listings close.

## Reviewing Heuristics, Schedule, and Access Policy

- **Reviewing heuristics**: `uv run poe review-jobs` fetches every board unfiltered into
  `/tmp/jobs-unfiltered.json`, tagging rejected roles `Unmatched` or `Excluded`. Inspect
  locally; never commit or deploy it.
- **Schedule**: `.github/workflows/jobs-panel-refresh.yml` runs daily at 04:17 UTC on
  `quarto-main` and publishes `quant-jobs-watch/` via `uv run poe refresh-jobs`
  (`sync.py`). Pushes to `quarto-main` run `deploy.yml` with `JOBS_PANEL_REUSE=1`,
  rebuilding the page from `gh-pages` snapshots without scraping.
- **Access policy**: Read public career pages only. Respect `robots.txt`, send
  `adapters.USER_AGENT`, and never log in or bypass bot protection. Use Playwright only
  for standard JS-rendered pages that serve normal visitors.

## Testing and Verification

Offline unit tests live in `tests/test_quant_jobs.py` (the autouse `no_sleep` fixture
records backoff waits without sleeping) and cover pacing, retries, budgets, verdict
caching, same-day union merging, `ADAPTERS <= BOARDS` and `CI_BLOCKED <= ADAPTERS`
invariants, HTTPS `BOARDS` URLs, SCSS `:root` palette tokens, and full HTML + RSS
rendering.

```bash
uv run pytest tests/test_quant_jobs.py
uv run poe fix && uv run poe code-quality
uv run prek run --all-files
```
