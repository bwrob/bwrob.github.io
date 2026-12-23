"""Discover Quant Jobs Watch positions against gh-pages and publish updates."""

import json
import os
import shutil
import subprocess
import tempfile
from datetime import UTC, datetime
from pathlib import Path
from typing import Annotated

import typer

from dashboards.jobs_panel.quant_jobs.models import Job, Source
from dashboards.jobs_panel.quant_jobs.refresh import _job_key

REPO_ROOT = Path(__file__).resolve().parents[3]
BUILD_SCRIPT = REPO_ROOT / "dashboards" / "jobs_panel" / "build.sh"


def _tool(name: str) -> str:
    """Resolve an executable on PATH or fail loudly."""
    resolved = shutil.which(name)
    if resolved is None:
        msg = f"Required executable not found on PATH: {name}"
        raise FileNotFoundError(msg)
    return resolved


def _run(
    cmd: list[str],
    *,
    cwd: Path = REPO_ROOT,
    env: dict[str, str] | None = None,
    capture: bool = False,
    check: bool = True,
) -> subprocess.CompletedProcess[str]:
    """Run a fixed command cleanly with UTF-8 output."""
    merged_env = {**os.environ, **env} if env else None
    return subprocess.run(  # noqa: S603
        cmd,
        cwd=cwd,
        env=merged_env,
        check=check,
        text=True,
        encoding="utf-8",
        capture_output=capture,
    )


def _load_snapshot(path: Path) -> dict[str, Source]:
    """Read a snapshot JSON file if present and non-empty."""
    if not path.is_file() or not path.stat().st_size:
        return {}
    return json.loads(path.read_text(encoding="utf-8"))


def _snapshot_day(snapshot: dict[str, Source]) -> str:
    """Return the UTC date of the newest fresh board check, or today UTC."""
    fresh = [
        source["checked"]
        for source in snapshot.values()
        if source["checked"] and not source["stale"]
    ]
    return max(fresh)[:10] if fresh else datetime.now(UTC).date().isoformat()


def summarize_diff(
    before: dict[str, Source], after: dict[str, Source]
) -> tuple[int, int, list[tuple[str, Job]], list[str], list[str]]:
    """Summarize total counts, newly discovered roles, recovered, and stale boards."""
    before_total = sum(len(source["jobs"]) for source in before.values())
    after_total = sum(len(source["jobs"]) for source in after.values())
    newly_discovered: list[tuple[str, Job]] = []
    recovered: list[str] = []
    stale: list[str] = []

    for name in sorted(set(before) | set(after)):
        old_source = before.get(name)
        new_source = after.get(name)
        old_keys = (
            {_job_key(job) for job in old_source["jobs"]} if old_source else set()
        )
        new_by_key = (
            {_job_key(job): job for job in new_source["jobs"]} if new_source else {}
        )
        newly_discovered.extend(
            (name, new_by_key[key]) for key in sorted(set(new_by_key) - old_keys)
        )
        if (
            old_source
            and new_source
            and old_source["stale"]
            and not new_source["stale"]
        ):
            recovered.append(name)
        if new_source and new_source["stale"]:
            stale.append(name)

    return before_total, after_total, newly_discovered, recovered, stale


def _print_summary(
    before: dict[str, Source], after: dict[str, Source], day: str
) -> int:
    """Print a concise summary of the refresh diff and return the new total."""
    before_total, after_total, newly_discovered, recovered, stale = summarize_diff(
        before, after
    )
    typer.echo(
        f"\nSnapshot {day}: {before_total} -> {after_total} listings "
        f"(+{len(newly_discovered)} newly discovered)"
    )
    for board, job in newly_discovered:
        typer.echo(
            f"  + [{board}] {job['title']} | {job['location']} | {job['category']}"
        )
    if recovered:
        typer.echo(f"Recovered from stale: {', '.join(recovered)}")
    if stale:
        typer.echo(f"Stale boards retained: {', '.join(stale)}")
    return after_total


def main(
    *,
    push: Annotated[
        bool,
        typer.Option(
            "--push/--no-push",
            help="Commit and push quant-jobs-watch/ changes to gh-pages.",
        ),
    ] = True,
    remote: Annotated[
        str,
        typer.Option(help="Git remote hosting the Pages branch."),
    ] = "origin",
    branch: Annotated[
        str,
        typer.Option(help="Published Pages branch name."),
    ] = "gh-pages",
) -> None:
    """Refresh jobs against gh-pages, update today's snapshot, and optionally push."""
    git = _tool("git")
    bash = _tool("bash")
    _run(
        [
            git,
            "fetch",
            remote,
            f"+refs/heads/{branch}:refs/remotes/{remote}/{branch}",
            "--depth=1",
        ]
    )

    worktree = Path(tempfile.mkdtemp(prefix="jobs-panel-sync-"))
    _run([git, "worktree", "add", "--detach", str(worktree), f"{remote}/{branch}"])
    try:
        panel_dir = worktree / "quant-jobs-watch"
        jobs_path = panel_dir / "public" / "jobs.json"
        before = _load_snapshot(jobs_path)

        _run(
            [bash, str(BUILD_SCRIPT), str(panel_dir)],
            cwd=REPO_ROOT,
            env={"JOBS_PANEL_REUSE": "0"},
        )

        after = _load_snapshot(jobs_path)
        day = _snapshot_day(after)
        after_total = _print_summary(before, after, day)

        status = _run(
            [git, "-C", str(worktree), "status", "--porcelain"],
            capture=True,
        ).stdout.splitlines()
        if not status:
            typer.echo("No changes to publish.")
            return

        for line in status:
            changed = line[3:].strip().strip('"')
            if not changed.startswith("quant-jobs-watch/"):
                msg = f"Unexpected change outside quant-jobs-watch/: {line}"
                raise RuntimeError(msg)

        if not push:
            typer.echo("Skipping commit and push (--no-push).")
            return

        prek_env = {"PREK_ALLOW_NO_CONFIG": "1"}
        _run([git, "-C", str(worktree), "add", "quant-jobs-watch"])
        _run(
            [
                git,
                "-C",
                str(worktree),
                "commit",
                "-m",
                f"chore(jobs): refresh {day} snapshot ({after_total} positions)",
            ],
            env=prek_env,
        )
        _run(
            [
                git,
                "-C",
                str(worktree),
                "push",
                remote,
                f"HEAD:refs/heads/{branch}",
            ],
            env=prek_env,
        )
    finally:
        _run(
            [git, "worktree", "remove", "--force", str(worktree)],
            check=False,
        )
        shutil.rmtree(worktree, ignore_errors=True)


if __name__ == "__main__":
    typer.run(main)
