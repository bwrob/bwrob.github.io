"""Refresh every board and write the Jobs Panel snapshot."""

import json
import logging
import os
from collections import Counter
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from pathlib import Path
from typing import Annotated

import typer

from scripts.quant_jobs.adapters import (
    ADAPTERS,
    SOURCE_ERRORS,
    board_budget,
    set_unfiltered,
)
from scripts.quant_jobs.models import Job, Source

LOGGER = logging.getLogger(__name__)
STALE_DAYS = 3
# A board still fetching after this long counts as stale, so one slow board
# cannot push the whole run past the job's time limit.
BOARD_BUDGET_SECONDS = 300
# Boards that turn away GitHub's runners but serve ordinary visitors. Per the
# access policy they stay unfetched in CI and show as Unavailable, so their
# staleness raises no alert. A drop in listings still does.
CI_BLOCKED = frozenset({"Respect Energy"})
DROP_MIN_PREVIOUS = 6
DROP_RATIO = 0.5


def _carry_first_seen(jobs: list[Job], previous: Source | None, today: str) -> None:
    """Keep the date each listing first appeared, matching by URL or title."""
    seen: dict[str, str] = {}
    # Snapshots from before first-seen tracking know only when they were taken.
    taken = previous["checked"][:10] if previous else ""
    for job in previous["jobs"] if previous else []:
        if first_seen := job.get("first_seen") or taken:
            seen.setdefault(job["url"], first_seen)
            seen.setdefault(f"{job['title']}\n{job['location']}", first_seen)
    for job in jobs:
        job["first_seen"] = (
            seen.get(job["url"])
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
    known = {job["url"]: job for job in previous["jobs"]} if previous else {}
    kept: list[Job] = []
    dropped = 0
    for job in jobs:
        if job.pop("unchecked", False):
            if (last := known.get(job["url"])) is None:
                dropped += 1
                continue
            job["category"] = last["category"]
            if last.get("weak"):
                job["weak"] = True
        kept.append(job)
    if dropped:
        LOGGER.warning("%s: %d new listings left unclassified", name, dropped)
    return kept


def _refresh(
    name: str, adapter: Callable[[], list[Job]], previous: Source | None, now: str
) -> Source:
    """Fetch one board, stamped with the run's single UTC timestamp."""
    try:
        with board_budget(BOARD_BUDGET_SECONDS):
            fetched = adapter()
        jobs = sorted(
            _resolve_unchecked(name, fetched, previous),
            key=lambda job: (job["updated"], job["title"]),
            reverse=True,
        )
    except SOURCE_ERRORS as error:
        LOGGER.warning("%s refresh failed: %s", name, error)
        return (
            {**previous, "stale": True}
            if previous
            else Source(jobs=[], checked="", stale=True)
        )
    _carry_first_seen(jobs, previous, now[:10])
    # First-seen dates are only meaningful from the first run that recorded them.
    tracked_since = (previous or {}).get("tracked_since") or now
    return Source(jobs=jobs, checked=now, stale=False, tracked_since=tracked_since)


def alerts(last: dict[str, Source], snapshot: dict[str, Source], now: str) -> list[str]:
    """Describe sources that look broken, for people to look at."""
    problems: list[str] = []
    today = datetime.fromisoformat(now)
    for name, source in snapshot.items():
        before = len(last[name]["jobs"]) if name in last else 0
        after = len(source["jobs"])
        if source["stale"] and name in CI_BLOCKED:
            continue
        if source["stale"]:
            checked = source["checked"]
            age = (today - datetime.fromisoformat(checked)).days if checked else None
            if age is None:
                problems.append(f"{name} has never been fetched successfully")
            elif age >= STALE_DAYS:
                problems.append(f"{name} has been stale for {age} days")
        elif before and not after:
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


def report(problems: list[str], review: list[str]) -> None:
    """Print alerts as workflow warnings and a summary, and save them for CI."""
    for problem in problems:
        typer.echo(f"::warning title=Jobs source::{problem}")
    if summary := os.environ.get("GITHUB_STEP_SUMMARY"):
        lines = [f"- {problem}" for problem in problems] or ["All sources look fine."]
        text = "### Quant Jobs sources\n\n" + "\n".join(lines) + "\n"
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
) -> None:
    """Refresh each board independently and retain its last good results on failure."""
    set_unfiltered(enabled=unfiltered)
    # One timestamp for the whole run, so a run crossing midnight UTC stamps
    # every board, and the archive file, with the same day.
    now = datetime.now(UTC).isoformat(timespec="seconds")
    last: dict[str, Source] = {}
    if previous is not None and previous.is_file() and previous.stat().st_size:
        last = json.loads(previous.read_text(encoding="utf-8"))
    with ThreadPoolExecutor(max_workers=4) as pool:
        pending = {
            name: pool.submit(_refresh, name, adapter, last.get(name), now)
            for name, adapter in ADAPTERS.items()
        }
        snapshot = {name: future.result() for name, future in pending.items()}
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
    report(alerts(last, snapshot, now), weak_matches(snapshot))


if __name__ == "__main__":
    typer.run(main)
