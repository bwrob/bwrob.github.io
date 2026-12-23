---
description: >-
  Add, debug, or tune employer board adapters and classification heuristics for
  Quant Jobs Watch (dashboards/jobs_panel/quant_jobs/). Use when onboarding a new career board,
  fixing a stale or broken scraper, adjusting quant, risk, or actuarial regexes,
  or testing jobs panel rendering.
name: quant-jobs-adapter
---

# Quant Jobs Watch Adapters & Heuristics

Quant Jobs Watch (`/quant-jobs-watch/`) tracks Polish quantitative finance, risk
modelling, model validation, actuarial, and markets engineering roles across 80+
sources. It is a standalone static application built by `uv run poe build-jobs-panel`
(`dashboards/jobs_panel/build.sh`), not a Quarto page.

## 1. Architecture & Registry Invariants

| File                                             | Responsibility                                                                        |
| :----------------------------------------------- | :------------------------------------------------------------------------------------ |
| `dashboards/jobs_panel/quant_jobs/models.py`     | `Job` and `Source` `TypedDict` schemas.                                               |
| `dashboards/jobs_panel/quant_jobs/heuristics.py` | Classification regexes, `DescriptionText`, and verdict cache.                         |
| `dashboards/jobs_panel/quant_jobs/adapters/`     | Subpackage: `http`, `ats`, `banks`, `funds_trading`, `consulting_boards`, `ADAPTERS`. |
| `dashboards/jobs_panel/quant_jobs/refresh.py`    | Concurrent run loop, retry pass, `verdicts.json`, and alert rules.                    |
| `dashboards/jobs_panel/quant_jobs/render.py`     | `BOARDS`, `INTERMEDIARIES`, HTML template rendering, and RSS feed.                    |
| `dashboards/jobs_panel/quant_jobs/trends.py`     | 90-day SVG trend charts and median board-lifetime tables.                             |
| `dashboards/jobs_panel/build.sh`                 | Orchestrates `palette.css` copy, refresh/reuse, and render.                           |

### Non-Negotiable Registry Rules

1. **`ADAPTERS <= BOARDS`**: Every key in `ADAPTERS` (`adapters/__init__.py`) **must** exist in
   `BOARDS` (`render.py`) with an `https://` public careers URL. Missing keys crash
   `render.py` and fail `tests/test_quant_jobs.py`.
2. **Intentional `BOARDS - ADAPTERS` entries**: Sites behind bot protection stay in
   `BOARDS` without an adapter. They display as `Unavailable` in the Fetch status tab.
3. **Agencies & Consultancies (`INTERMEDIARIES`)**: List recruitment agencies and
   consultancies in `INTERMEDIARIES` (`render.py`). The UI then groups them under
   `"Agencies and consultancies"` instead of `"Direct employers"` (including agencies
   surfaced via `JustJoin.it`).
4. **Aggregator Deduplication**: When adding a direct employer adapter, check
   `_justjoin_tracked()` and `JUSTJOIN_ALIASES` in `adapters/consulting_boards.py`. Ensure `JustJoin.it`
   does not duplicate postings for that employer.
5. **CI-Only Blocks (`CI_BLOCKED`)**: If a board works locally but blocks CI IPs, keep
   its adapter and add it to `CI_BLOCKED` in `refresh.py`. CI mutes staleness alerts
   while still alerting on listing drops.

## 2. Onboarding a New Employer Board

Follow this two-step sequence when adding an employer board to the tracker.

### Step 1: Check Reusable ATS Helpers First

Before writing custom HTML parsing, check whether the employer uses a supported ATS in
`dashboards/jobs_panel/quant_jobs/adapters/ats.py`:

- **Greenhouse**: `_greenhouse("Employer", f"{GREENHOUSE}/<board>/jobs")` (ensure
  `_greenhouse` allows any custom `absolute_url` hostname).
- **Lever (EU)**: `_lever("Employer", "<board>")`.
- **Workday**: `_workday("Employer", "https://<tenant>.wd3.myworkdayjobs.com", ...)`
  uses `curl` (`_workday_request`) and cluster pacing (`_workday_pace`). Workday
  rejects Python `urllib` TLS fingerprints and rate-limits shared `wd1`/`wd3`/`wd5`
  clusters.
- **Oracle Cloud HCM**: `_oracle("Employer", "https://<host>.oraclecloud.com", "CX_1")`.
- **iCIMS**: `_icims("Employer", "https://careers-<tenant>.icims.com")`.
- **TalentBrew**: `_talentbrew(...)` (used by ING, Citi).
- **Pracuj.pl Employer Fallback**: `_pracuj("Employer", "<query>", "<employer prefix>")`
  when an employer has no clean public ATS feed.

### Step 2: Custom Adapter Rules

When building a custom adapter function `def _employer() -> list[Job]:`:

1. **Access Policy**: Public career pages only. Always send `USER_AGENT` (automatic in
   `_get()`), respect `robots.txt`, and never bypass CAPTCHAs, logins, or anti-bot
   walls. Use Playwright (`playwright` imported lazily in `build.sh` via
   `uv run --with playwright==1.65.2`) only for standard JS-rendered career pages.
2. **HTTP & Pacing**:
   - Use `_get()` / `_post_json()` for HTTP calls. `_get()` retries `429/502/503/504`
     with jittered backoff (`RETRY_DELAYS`) and honors `Retry-After` up to 120s. It
     retries timeouts at most `NETWORK_RETRIES` (2) times and fails immediately on
     `403`/`404`.
   - If multiple boards share a rate-limited host, register the host in `HOST_GAPS`.
3. **Thread Pools Must Use `ContextPool`**:
   - Never use `ThreadPoolExecutor` directly inside an adapter. Always use
     `ContextPool(max_workers=4)` so `refresh.py`'s per-board `board_budget(300)`
     `ContextVar` deadline propagates to worker threads.
4. **Polish Location Normalization**:
   - Pass location strings through `_polish_cities(raw)` to normalize Polish city names
     (for example `Warsaw` -> `Warszawa`, `Cracow` -> `Kraków`) and filter out
     non-Polish offices.
5. **Fail Loudly on Broken Markup**:
   - If an HTML container, preload payload, or pagination counter vanishes because the
     site changed layout, raise `ValueError("Employer listings markup missing")` rather
     than returning `[]`. Returning `[]` silently wipes open jobs and looks like mass
     closures. Raising `ValueError` marks the source `stale: True` and preserves the
     last good snapshot!
6. **Two-Stage Description Classification**:
   - Stream candidate `Job` records into
     `_classify_postings(postings, _read_html_description)`. Title-matched roles skip
     description fetches. Ambiguous engineering, risk, or research titles check
     `verdicts.json` first and only fetch unread descriptions.

## 3. Classification Heuristics & Verdict Cache

`_heuristic_category(title, description=...)` evaluates postings in strict order:

1. **`_NOT_QUANT_TITLE`**: Rejects corporate finance, M&A, fund accounting, and real
   estate valuation false positives.
2. **`Quant engineering`**: Engineering title (`_ENGINEERING_TITLE`) + quantitative
   domain in title (`_QUANT_TITLE_DOMAIN`).
3. **`Markets technology`**: Engineering title + broader trading/market-data domain in
   title (`_ENGINEERING_DOMAIN_IN_TITLE`), or Murex/Calypso/Front Arena/Kondor dev.
4. **Description inspection (`_description_category`)**: Reads stripped HTML text
   (`DescriptionText` inserts `.` at block boundaries so regexes with `[^.!?]{0,120}`
   never bridge unrelated bullet points!). Can promote roles to `Quant engineering`,
   `Quant research & analysis`, `Model validation`, or `Risk modelling`.
5. **Title category patterns (`_CATEGORIES`)**: `Model validation`,
   `Valuation & pricing`, `Risk modelling`, `Quant research & analysis`,
   `Actuarial & insurance pricing`.

### Verdict Cache & Heuristic Review

- **`verdicts.json` invalidation**: `refresh._verdicts_version()` hashes the bytes of
  `dashboards/jobs_panel/quant_jobs/heuristics.py`. **Only edits to `heuristics.py` clear cached
  description verdicts** on the next refresh. Scraper and pacing edits in `adapters/`
  preserve the warm cache.

- **Unreadable descriptions**: When a description fetch fails transiently (for example
  `429`), `_classify_postings` sets `job["unchecked"] = True` and does **not** cache a
  rejection. `refresh._resolve_unchecked` carries forward the listing's previous
  category if known, or defers brand-new listings to the next run.

- **Auditing false positives/negatives**:

  ```bash
  uv run poe review-jobs
  ```

  Writes unfiltered results to `/tmp/jobs-unfiltered.json` with rejected roles tagged
  `Unmatched` or `Excluded`. Inspect this file locally and **never** commit or deploy
  it.

## 4. Theme Coupling & Verification

- `dashboards/jobs_panel/build.sh` copies `css/palette.css` into the panel bundle, and
  `index.html` reads Quarto's `localStorage.getItem("quarto-color-scheme")`. Never
  remove shared `--color-*` variables from `css/palette.css`.

- Add offline unit tests in `tests/test_quant_jobs.py` (the autouse `no_sleep` fixture
  records backoff waits without sleeping) and run:

  ```bash
  uv run poe code-quality
  ```
