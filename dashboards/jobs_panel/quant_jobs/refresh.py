"""Refresh every board and write the Jobs Panel snapshot."""

import hashlib
import json
import logging
import os
import re
import time
from collections import Counter
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Annotated

import typer

from dashboards.jobs_panel.quant_jobs import heuristics
from dashboards.jobs_panel.quant_jobs.adapters import (
    ADAPTERS,
    SOURCE_ERRORS,
    board_budget,
    is_transient,
)
from dashboards.jobs_panel.quant_jobs.heuristics import (
    VERDICT_DAYS,
    Verdict,
    set_unfiltered,
    set_verdicts,
)
from dashboards.jobs_panel.quant_jobs.models import Job, Source

LOGGER = logging.getLogger(__name__)
STALE_DAYS = 3
# A board still fetching after this long counts as stale, so one slow board
# cannot push the whole run past the job's time limit.
BOARD_BUDGET_SECONDS = 300
# Boards that turn away GitHub's runners but serve ordinary visitors. Per the
# access policy they stay unfetched in CI and show as Unavailable, so their
# staleness raises no alert. A drop in listings still does.
CI_BLOCKED = frozenset({"Respect Energy"})
# Confirmed third-party ATS outages with an explicit expiry date (YYYY-MM-DD UTC).
# Staleness alerts stay quiet until that date, then re-arm automatically so a
# permanent migration is never silently ignored. Listing-drop alerts still fire.
KNOWN_OUTAGES: dict[str, tuple[str, str]] = {
    "AXA XL": ("2027-01-14", "iCIMS/Jibe platform outage"),
    "Aon": ("2027-01-14", "iCIMS/Jibe platform outage"),
    "StoneX": ("2027-01-14", "iCIMS/Jibe platform outage"),
    "GTS": ("2027-01-14", "iCIMS platform outage"),
    "Management Solutions": (
        "2027-01-07",
        "recruiting.managementsolutions.com host outage",
    ),
}
ZERO_DROP_MIN_PREVIOUS = 3
DROP_MIN_PREVIOUS = 6
# Boards refused by a rate limit or a network error get one more try once every
# other board is done: the refusals come and go within minutes.
RETRY_PASS_DELAY_SECONDS = 90
DROP_RATIO = 0.5


def _job_key(job: Job) -> str:
    """Keep PwC requisitions identifiable across its Workday and Poland sites."""
    url = job["url"]
    if job["employer"] == "PwC" and (
        requisition := re.search(r"(?:/job/|_)(\d+WD)(?:-\d+)?/?$", url)
    ):
        return requisition[1]
    return url


def _carry_first_seen(jobs: list[Job], previous: Source | None, today: str) -> None:
    """Keep the date each listing first appeared, matching by URL or title."""
    seen: dict[str, str] = {}
    # Snapshots from before first-seen tracking know only when they were taken.
    taken = previous["checked"][:10] if previous else ""
    for job in previous["jobs"] if previous else []:
        if first_seen := job.get("first_seen") or taken:
            seen.setdefault(_job_key(job), first_seen)
            seen.setdefault(f"{job['title']}\n{job['location']}", first_seen)
    for job in jobs:
        job["first_seen"] = (
            seen.get(_job_key(job))
            or seen.get(f"{job['title']}\n{job['location']}")
            or today
        )


def _resolve_unchecked(
    name: str, jobs: list[Job], previous: Source | None
) -> list[Job]:
    """Keep a listing whose description could not be read if it was listed before.

    Its category comes from the last snapshot. A listing never seen before cannot
    be classified, so it waits for the next run.
    """
    known = {_job_key(job): job for job in previous["jobs"]} if previous else {}
    kept: list[Job] = []
    dropped = 0
    for job in jobs:
        if job.pop("unchecked", False):
            if (last := known.get(_job_key(job))) is None:
                dropped += 1
                continue
            job["category"] = last["category"]
            if last.get("weak"):
                job["weak"] = True
        kept.append(job)
    if dropped:
        LOGGER.warning("%s: %d new listings left unclassified", name, dropped)
    return kept


def _merge_same_day(jobs: list[Job], previous: Source | None, today: str) -> list[Job]:
    """Combine listings discovered across runs on the same UTC day."""
    if previous is None or previous["checked"][:10] != today:
        return jobs
    by_key: dict[str, Job] = {_job_key(job): job for job in jobs}
    for old in previous["jobs"]:
        key = _job_key(old)
        if key not in by_key:
            by_key[key] = {**old}
    return list(by_key.values())


def _refresh(
    name: str,
    adapter: Callable[[], list[Job]],
    previous: Source | None,
    now: str,
    *,
    merge_same_day: bool = True,
) -> tuple[Source, bool]:
    """Fetch one board, stamped with the run's single UTC timestamp.

    Also tell whether a failure looked temporary and is worth another try.
    """
    try:
        with board_budget(BOARD_BUDGET_SECONDS):
            fetched = adapter()
        resolved = _resolve_unchecked(name, fetched, previous)
    except SOURCE_ERRORS as error:
        LOGGER.warning("%s refresh failed: %s", name, error)
        stale: Source = (
            {**previous, "stale": True}
            if previous
            else Source(jobs=[], checked="", stale=True)
        )
        return stale, is_transient(error)
    today = now[:10]
    merged = _merge_same_day(resolved, previous, today) if merge_same_day else resolved
    jobs = sorted(
        merged,
        key=lambda job: (job["updated"], job["title"]),
        reverse=True,
    )
    _carry_first_seen(jobs, previous, today)
    # First-seen dates are only meaningful from the first run that recorded them.
    tracked_since = (previous or {}).get("tracked_since") or now
    fresh = Source(jobs=jobs, checked=now, stale=False, tracked_since=tracked_since)
    return fresh, False


def _refresh_all(
    names: list[str],
    last: dict[str, Source],
    now: str,
    *,
    workers: int,
    merge_same_day: bool = True,
) -> dict[str, tuple[Source, bool]]:
    with ThreadPoolExecutor(max_workers=workers) as pool:
        pending = {
            name: pool.submit(
                _refresh,
                name,
                ADAPTERS[name],
                last.get(name),
                now,
                merge_same_day=merge_same_day,
            )
            for name in names
        }
        return {name: future.result() for name, future in pending.items()}


def _verdicts_version() -> str:
    """Name the heuristics in use: only changes to heuristics.py reset the cache."""
    source = Path(heuristics.__file__).read_bytes()
    return hashlib.sha256(source).hexdigest()[:16]


def load_verdicts(path: Path | None) -> dict[str, Verdict]:
    """Read stored description verdicts, unless the heuristics have changed."""
    if path is None or not path.is_file() or not path.stat().st_size:
        return {}
    data = json.loads(path.read_text(encoding="utf-8"))
    if data.get("version") != _verdicts_version():
        LOGGER.info("Heuristics changed: reading every description again")
        return {}
    return data["verdicts"]


def save_verdicts(path: Path, verdicts: dict[str, Verdict], now: str) -> None:
    """Write the verdicts, dropping those too old to be trusted."""
    oldest = (datetime.fromisoformat(now) - timedelta(days=VERDICT_DAYS)).date()
    kept = {
        key: verdict
        for key, verdict in sorted(verdicts.items())
        if datetime.fromisoformat(verdict["checked"]).date() >= oldest
    }
    path.parent.mkdir(parents=True, exist_ok=True)
    data = {"version": _verdicts_version(), "verdicts": kept}
    path.write_text(json.dumps(data, ensure_ascii=False) + "\n", encoding="utf-8")


def alerts(last: dict[str, Source], snapshot: dict[str, Source], now: str) -> list[str]:
    """Describe sources that look broken, for people to look at."""
    problems: list[str] = []
    today = datetime.fromisoformat(now)
    today_str = today.date().isoformat()
    for name, source in snapshot.items():
        before = len(last[name]["jobs"]) if name in last else 0
        after = len(source["jobs"])
        if source["stale"] and name in CI_BLOCKED:
            continue
        if source["stale"] and (outage := KNOWN_OUTAGES.get(name)):
            until, _reason = outage
            if today_str <= until:
                continue
        if source["stale"]:
            checked = source["checked"]
            age = (today - datetime.fromisoformat(checked)).days if checked else None
            if age is None:
                problems.append(f"{name} has never been fetched successfully")
            elif age >= STALE_DAYS:
                problems.append(f"{name} has been stale for {age} days")
        elif before >= ZERO_DROP_MIN_PREVIOUS and not after:
            problems.append(f"{name} went from {before} listings to none")
        elif before >= DROP_MIN_PREVIOUS and after < before * DROP_RATIO:
            problems.append(f"{name} dropped from {before} listings to {after}")
    return problems


def weak_matches(snapshot: dict[str, Source]) -> list[str]:
    """List listings classified only from their description, to be reviewed."""
    return [
        f"{job['employer']}: {job['title']} ({job['category']})"
        for source in snapshot.values()
        for job in source["jobs"]
        if job.get("weak")
    ]


def suppressed_outages(snapshot: dict[str, Source], now: str) -> list[str]:
    """List stale sources currently muted under an active KNOWN_OUTAGES entry."""
    today_str = datetime.fromisoformat(now).date().isoformat()
    notes: list[str] = []
    for name, source in snapshot.items():
        if not source["stale"]:
            continue
        if outage := KNOWN_OUTAGES.get(name):
            until, reason = outage
            if today_str <= until:
                notes.append(f"{name}: {reason} (muted until {until})")
    return notes


def report(
    problems: list[str],
    review: list[str],
    outages: list[str] | None = None,
) -> None:
    """Print alerts as workflow warnings and a summary, and save them for CI."""
    for problem in problems:
        typer.echo(f"::warning title=Jobs source::{problem}")
    if summary := os.environ.get("GITHUB_STEP_SUMMARY"):
        lines = [f"- {problem}" for problem in problems] or ["All sources look fine."]
        text = "### Quant Jobs sources\n\n" + "\n".join(lines) + "\n"
        if outages:
            text += "\n### Known vendor outages (alerts muted)\n\n"
            text += "\n".join(f"- {line}" for line in sorted(outages)) + "\n"
        if review:
            text += "\n### Matched from the description only: worth a look\n\n"
            text += "\n".join(f"- {line}" for line in sorted(review)) + "\n"
        with Path(summary).open("a", encoding="utf-8") as handle:
            handle.write(text)
    if alert_file := os.environ.get("JOBS_PANEL_ALERTS"):
        Path(alert_file).write_text("\n".join(problems), encoding="utf-8")


def main(
    output: Annotated[Path, typer.Argument(help="Destination for the JSON snapshot.")],
    previous: Annotated[
        Path | None, typer.Option(help="Previously published snapshot.")
    ] = None,
    *,
    unfiltered: Annotated[
        bool,
        typer.Option(
            help="Review mode: keep every listing, labelled Unmatched or Excluded "
            "when the heuristics reject it. Never publish this output."
        ),
    ] = False,
    verdicts: Annotated[
        Path | None,
        typer.Option(
            help="Description verdicts kept between runs: read, then updated."
        ),
    ] = None,
) -> None:
    """Refresh each board independently and retain its last good results on failure."""
    set_unfiltered(enabled=unfiltered)
    known_verdicts = load_verdicts(verdicts)
    set_verdicts(known_verdicts)
    # One timestamp for the whole run, so a run crossing midnight UTC stamps
    # every board, and the archive file, with the same day.
    now = datetime.now(UTC).isoformat(timespec="seconds")
    last: dict[str, Source] = {}
    if previous is not None and previous.is_file() and previous.stat().st_size:
        last = json.loads(previous.read_text(encoding="utf-8"))
    results = _refresh_all(
        list(ADAPTERS), last, now, workers=4, merge_same_day=not unfiltered
    )
    if retry := [name for name, (_, transient) in results.items() if transient]:
        typer.echo(f"Trying again in {RETRY_PASS_DELAY_SECONDS} s: {', '.join(retry)}")
        time.sleep(RETRY_PASS_DELAY_SECONDS)
        results |= _refresh_all(
            retry, last, now, workers=2, merge_same_day=not unfiltered
        )
    snapshot = {name: source for name, (source, _) in results.items()}
    if verdicts is not None and not unfiltered:
        save_verdicts(verdicts, known_verdicts, now)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(snapshot, ensure_ascii=False) + "\n", encoding="utf-8")
    for name, source in snapshot.items():
        status = "stale" if source["stale"] else "fresh"
        typer.echo(f"{name}: {len(source['jobs'])} matches ({status})")
    if unfiltered:
        counts = Counter(
            job["category"] for source in snapshot.values() for job in source["jobs"]
        )
        typer.echo("\nUnfiltered review, listings per category:")
        for category, count in counts.most_common():
            typer.echo(f"  {category}: {count}")
        return
    report(
        alerts(last, snapshot, now),
        weak_matches(snapshot),
        suppressed_outages(snapshot, now),
    )


if __name__ == "__main__":
    typer.run(main)
