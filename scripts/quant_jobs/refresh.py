"""Refresh every board and write the Jobs Panel snapshot."""

import json
import logging
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from pathlib import Path
from typing import Annotated

import typer

from scripts.quant_jobs.adapters import ADAPTERS, SOURCE_ERRORS
from scripts.quant_jobs.models import Job, Source

LOGGER = logging.getLogger(__name__)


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


def _refresh(
    name: str, adapter: Callable[[], list[Job]], previous: Source | None, now: str
) -> Source:
    """Fetch one board, stamped with the run's single UTC timestamp."""
    try:
        jobs = sorted(
            adapter(), key=lambda job: (job["updated"], job["title"]), reverse=True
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


def main(
    output: Annotated[Path, typer.Argument(help="Destination for the JSON snapshot.")],
    previous: Annotated[
        Path | None, typer.Option(help="Previously published snapshot.")
    ] = None,
) -> None:
    """Refresh each board independently and retain its last good results on failure."""
    # One timestamp for the whole run, so a run crossing midnight UTC stamps
    # every board, and the archive file, with the same day.
    now = datetime.now(UTC).isoformat(timespec="seconds")
    last: dict[str, Source] = {}
    if previous is not None and previous.is_file() and previous.stat().st_size:
        last = json.loads(previous.read_text(encoding="utf-8"))
    with ThreadPoolExecutor(max_workers=8) as pool:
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


if __name__ == "__main__":
    typer.run(main)
