---
description: >-
  Diagnose and fix failed Quant Jobs Watch CI runs, stale or rate-limited
  employer boards, and heuristic drift. Use when daily Refresh Jobs Panel
  workflows fail, boards go stale, Workday or ATS scrapers hit 429s or markup
  changes, or during periodic heuristic audits with poe review-jobs.
name: quant-jobs-triage
---

# Quant Jobs Watch CI Triage & Maintenance

Use this procedure whenever the daily `Refresh Jobs Panel` workflow fails, boards go
stale, or you want a periodic health check and heuristic audit of Quant Jobs Watch
(`/quant-jobs-watch/`). Load `quant-jobs-adapter` alongside this skill whenever an
adapter must be rewritten or migrated to a new ATS.

## Operating Principles

- **Respect access boundaries**: Read public career pages only and check `robots.txt`
  before adopting a sitemap or new endpoint. Never use Playwright to bypass an
  `Access Denied` or bot wall; Playwright is only for standard JS-rendered pages. If a
  site blocks automated clients outright, remove its adapter and keep it in
  `render.BOARDS` so it displays as `Unavailable`.
- **Keep tests time-independent**: Never hardcode calendar dates in tests that touch
  rolling windows (`NEW_WINDOW`, `VERDICT_DAYS`). Derive dates from `datetime.now(UTC)`
  or pass an explicit `now` timestamp.
- **Warm the verdict cache after editing `heuristics.py`**:
  `refresh._verdicts_version()` hashes `scripts/quant_jobs/heuristics.py`, so edits to
  classification rules clear `verdicts.json` and spike description fetches on the next
  run (edits to `adapters.py` alone preserve the cache). Run `uv run poe refresh-jobs`
  locally after editing `heuristics.py` so `gh-pages` carries a warm cache into the
  next CI cron.
- **Preserve listing identity across migrations**: When an employer changes careers
  hosts, check whether `refresh._job_key` can unify requisition IDs across old and new
  URLs so existing roles keep their `first_seen` history instead of reopening as `New`.
- **Remember that pushes reuse snapshots**: `deploy.yml` sets `JOBS_PANEL_REUSE=1` on
  pushes to `quarto-main`. To refresh live board data immediately, run
  `uv run poe refresh-jobs` locally or dispatch `jobs-panel-refresh.yml`.

## Phase 1: Inspect CI Failures and Live State

1. Check recent `Refresh Jobs Panel` runs:

   ```bash
   gh run list --workflow="jobs-panel-refresh.yml" --limit 10 \
     --json databaseId,conclusion,createdAt,displayTitle
   ```

2. Separate fast `lint` failures (`< 2m`) from `publish` failures
   (`Flag broken job sources` after ~15–20m):

   ```bash
   gh run view <run-id> --log-failed | tail -n 80
   ```

3. Extract board errors, retries, warnings, and unclassified counts from the last two
   runs to spot boards failing before they hit `STALE_DAYS = 3`:

   ```bash
   gh run view <run-id> --log \
     | grep -E "refresh failed|Trying again|::warning|unclassified"
   ```

4. Fetch `origin/gh-pages` and list stale boards in the published snapshot:

   ```bash
   git fetch origin +refs/heads/gh-pages:refs/remotes/origin/gh-pages --depth=1
   uv run python -c '
   import json, subprocess
   data = json.loads(
       subprocess.check_output(
           ["git", "show", "origin/gh-pages:quant-jobs-watch/public/jobs.json"],
           text=True,
       )
   )
   stale = [(k, v["checked"], len(v["jobs"])) for k, v in data.items() if v.get("stale")]
   print(f"Total: {len(data)}, Stale: {len(stale)}")
   for k, checked, count in sorted(stale, key=lambda x: x[1]):
       print(f"  {k:25s} checked={checked} jobs={count}")
   '
   ```

## Phase 2: Classify Root Causes and Apply Fixes

Map every failing board to its root cause before editing code:

| Failure Pattern                                  | Verification                                                | Fix & Guard                                                                               |
| :----------------------------------------------- | :---------------------------------------------------------- | :---------------------------------------------------------------------------------------- |
| **Shared ATS / vendor outage**                   | Check DNS (`getent hosts`), `curl`, main `/careers` page    | Keep adapters; add time-bounded `(YYYY-MM-DD, reason)` to `KNOWN_OUTAGES` in `refresh.py` |
| **CI-only IP block**                             | Fails in CI (`403`/timeout), succeeds locally               | Keep adapter; add board name to `CI_BLOCKED` in `refresh.py`                              |
| **Single stale sitemap URL** (`404`/`410`/error) | Probe failing URL vs sibling URLs in the same sitemap       | Skip `HTTP_MISSING` (`404`/`410`) or unrelated error pages; fail if `parsed == 0`         |
| **Cluster rate limits (`429`)**                  | Group failing boards by shared cluster (`wd1`/`wd3`/`wd5`)  | Increase `WORKDAY_GAPS` / `HOST_GAPS`, ensure `_cool_down` pauses siblings, or use sitemap|
| **Pagination drift / silent empty results**      | Compare search totals across offsets vs `sitemap.xml`       | Reject repeated pages, require confirmed empty-search markers, or backfill from sitemap   |
| **Site redesign or ATS migration**               | Inspect live careers page and `robots.txt` for new ATS URL  | Update adapter per `quant-jobs-adapter`; unify `_job_key` if URLs changed; check `BOARDS` |

> [!IMPORTANT]
> Never suppress a stale board indefinitely without cause. `KNOWN_OUTAGES` entries must
> carry a short `YYYY-MM-DD` expiry date so alerts automatically re-arm if an outage
> becomes a permanent migration.

Live-test the affected boards concurrently before running a full refresh:

```bash
uv run python -c '
from concurrent.futures import ThreadPoolExecutor
from scripts.quant_jobs import adapters

boards = ["Board A", "Board B"]
def check(name):
    try:
        with adapters.board_budget(300):
            return name, f"OK ({len(adapters.ADAPTERS[name]())} jobs)"
    except Exception as exc:
        return name, f"FAIL: {type(exc).__name__}: {exc}"

with ThreadPoolExecutor(max_workers=4) as pool:
    for name, status in pool.map(check, boards):
        print(f"  {name:25s}: {status}")
'
```

## Phase 3: Add Guards and Offline Regression Tests

Add an offline regression test in `tests/test_quant_jobs.py` for every failure class
you fix (the autouse `no_sleep` fixture records waits without sleeping):

- **Sitemap / error-page guards**: verify missing (`404`/`410`) or unrelated broken
  pages are skipped when valid postings exist, while a matching quant title or a total
  outage (`parsed == 0`) still raises `ValueError`.
- **Rate-limit guards**: verify a `429` cools down the shared cluster or host key for
  sibling threads and respects `Retry-After`.
- **Unreadable descriptions**: verify failed description fetches set `unchecked = True`
  and never cache a rejection in `verdicts.json`.
- **Registry invariants**: keep `test_adapter_registry_and_boards_invariants` verifying
  `ADAPTERS <= BOARDS`, `CI_BLOCKED <= ADAPTERS`, and `KNOWN_OUTAGES <= ADAPTERS` with
  valid `YYYY-MM-DD` expiry dates.

Run targeted tests immediately:

```bash
uv run pytest tests/test_quant_jobs.py
```

## Phase 4: Audit Classification Heuristics

Run the unfiltered review command to re-check filtering assumptions across all boards:

```bash
uv run poe review-jobs
```

This writes `/tmp/jobs-unfiltered.json` with rejected roles labelled `Unmatched` or
`Excluded`. **Never commit or deploy `/tmp/jobs-unfiltered.json`.**

Inspect `/tmp/jobs-unfiltered.json` for four classes of drift:

1. **False negatives**: `Unmatched` or `Excluded` titles mentioning quant, risk,
   model, validation, valuation, pricing, actuarial, derivatives, trading, or
   Murex/Calypso/Front Arena/Kondor.
2. **False positives**: matched listings — especially `weak: true` description-only
   matches — that belong to corporate finance, M&A, fund accounting, real estate
   valuation, or generic software engineering without quantitative modelling.
3. **Category boundaries**: keep `Quant engineering` (quantitative/pricing/risk models)
   distinct from `Markets technology` (trading systems, market data, vendor-platform
   development).
4. **Stale or silent-empty boards**: boards returning `stale: true` or unexpectedly
   zero total listings.

Pin any regex change with test cases in `test_heuristic_category_catches_tuned_titles`
in `tests/test_quant_jobs.py`.

## Phase 5: Quality Gates, Local Refresh, and Publish

1. Run the full quality and hook suite:

   ```bash
   uv run poe fix && uv run poe code-quality && uv run prek run --all-files
   ```

2. Commit and push your code, guard, and test changes to `quarto-main`.

3. Refresh live snapshots against `gh-pages` and publish the updated panel:

   ```bash
   uv run poe refresh-jobs
   ```

   Use `uv run poe refresh-jobs --no-push` for a dry run first when verifying large
   changes. Same-day runs merge via set union into `jobs.json` and
   `snapshots/YYYY-MM-DD.json`.

4. Monitor the resulting CI workflow run and confirm green status:

   ```bash
   gh run list --limit 5
   ```
