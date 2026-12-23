# ruff: noqa: INP001
"""Render every Quarto page changed relative to a base ref, failing on any error.

With `freeze: auto`, Quarto re-executes a page's Python cells whenever its source
changes, even for a one-word frontmatter edit. CI then re-runs those cells from a
clean checkout. This tool renders the same set of pages locally first, so a broken
cell or a missing data file fails here instead of in the deploy.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Annotated

import typer

app = typer.Typer(
    add_completion=False,
    help="Render Quarto pages changed vs a base ref (default origin/quarto-main).",
)

REPO_ROOT = Path(__file__).resolve().parents[1]
CONTENT_ROOTS = ("posts", "teaching", "resume", "hobbies")


def _is_site_page(rel_path: Path) -> bool:
    """Return True for a published .qmd page (not drafts, build output, or hidden)."""
    return rel_path.suffix == ".qmd" and not any(
        part.startswith(("_", ".")) for part in rel_path.parts
    )


def select_renderable(changed: list[str], repo_root: Path) -> list[Path]:
    """Map changed repo-relative paths to the existing Quarto pages to re-render.

    A changed .qmd page is rendered directly. A changed non-.qmd file inside a
    content folder (for example a co-located JSON data file) re-renders the pages
    in that folder, because their executed cells may read it.
    """
    pages: set[Path] = set()
    for raw in changed:
        rel = Path(raw)
        if not rel.parts:
            continue
        if len(rel.parts) == 1 and _is_site_page(rel):
            if (repo_root / rel).is_file():
                pages.add(rel)
            continue
        if rel.parts[0] not in CONTENT_ROOTS:
            continue
        if _is_site_page(rel):
            if (repo_root / rel).is_file():
                pages.add(rel)
            continue
        folder = repo_root / rel.parent
        if folder.is_dir() and folder != repo_root / rel.parts[0]:
            pages.update(
                page.relative_to(repo_root)
                for page in folder.glob("*.qmd")
                if _is_site_page(page.relative_to(repo_root))
            )
    return sorted(pages)


def _git_lines(args: list[str], repo_root: Path) -> list[str]:
    """Run a git command and return its non-empty output lines."""
    git_bin = shutil.which("git")
    if not git_bin:
        msg = "git binary not found in PATH."
        raise RuntimeError(msg)
    result = subprocess.run(  # noqa: S603
        [git_bin, *args],
        cwd=repo_root,
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=False,
    )
    if result.returncode != 0:
        msg = f"git {' '.join(args)} failed: {result.stderr.strip()}"
        raise RuntimeError(msg)
    return [line for line in result.stdout.splitlines() if line.strip()]


def changed_paths(base: str, repo_root: Path, *, include_worktree: bool) -> list[str]:
    """Return repo-relative paths changed since base (and optionally uncommitted)."""
    paths = _git_lines(
        ["diff", "--name-only", "--diff-filter=ACMR", f"{base}...HEAD"], repo_root
    )
    if include_worktree:
        paths += _git_lines(
            ["diff", "--name-only", "--diff-filter=ACMR", "HEAD"], repo_root
        )
        paths += _git_lines(["ls-files", "--others", "--exclude-standard"], repo_root)
    return sorted(set(paths))


def render_page(page: Path, repo_root: Path) -> bool:
    """Render one page with the locked interpreter; return True on success."""
    quarto_bin = shutil.which("quarto")
    if not quarto_bin:
        msg = "quarto binary not found in PATH."
        raise RuntimeError(msg)
    env = os.environ.copy()
    venv_python = repo_root / ".venv" / "bin" / "python"
    if venv_python.is_file():
        env["QUARTO_PYTHON"] = str(venv_python)
    result = subprocess.run(  # noqa: S603
        [quarto_bin, "render", str(page)],
        cwd=repo_root,
        env=env,
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=False,
    )
    if result.returncode != 0:
        tail = "\n".join((result.stdout + result.stderr).strip().splitlines()[-15:])
        print(f"❌ {page}\n{tail}", file=sys.stderr)
        return False
    print(f"✅ {page}")
    return True


@app.command()
def main(
    *,
    base: Annotated[
        str,
        typer.Option("--base", help="Git ref to diff against (merge-base is used)."),
    ] = "origin/quarto-main",
    worktree: Annotated[
        bool,
        typer.Option(
            "--worktree/--no-worktree",
            help="Also include uncommitted and untracked changes.",
        ),
    ] = True,
    dry_run: Annotated[
        bool,
        typer.Option("--dry-run", help="List the pages to render without rendering."),
    ] = False,
) -> None:
    """Render every changed Quarto page and exit non-zero if any render fails."""
    try:
        pages = select_renderable(
            changed_paths(base, REPO_ROOT, include_worktree=worktree), REPO_ROOT
        )
    except RuntimeError as exc:
        print(f"❌ {exc}", file=sys.stderr)
        raise typer.Exit(code=2) from exc

    if not pages:
        print(f"No changed Quarto pages relative to {base}.")
        return
    print(f"📄 {len(pages)} changed page(s) relative to {base}:")
    if dry_run:
        for page in pages:
            print(f"  {page}")
        return

    failures = [page for page in pages if not render_page(page, REPO_ROOT)]
    if failures:
        print(f"\n❌ {len(failures)} page(s) failed to render.", file=sys.stderr)
        raise typer.Exit(code=1)
    print(f"\n✅ All {len(pages)} page(s) rendered.")


if __name__ == "__main__":
    app()
