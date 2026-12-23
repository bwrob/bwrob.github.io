#!/usr/bin/env python3
"""Standardized Blog Post Scaffolding Script for bwrob.dev.

Creates a new blog post directory with proper date prefixes, placeholder cover
image, and normalized index.qmd frontmatter with a single canonical category.
"""

from __future__ import annotations

import dataclasses
import datetime as dt
import re
import shutil
import sys
from pathlib import Path
from typing import Annotated

import typer

app = typer.Typer(
    add_completion=False,
    help="Scaffold a new draft blog post for bwrob.dev.",
)

CANONICAL_CATEGORIES = [
    "Dev Env",
    "Python Recipes",
    "Design Patterns",
    "Data Science",
    "Performance",
    "Financial Markets",
    "Pythonic Distractions",
    "Career",
    "Python Academy",
]

DEFAULT_HOOK = (
    "Opening hook paragraph introducing the problem, tool, or pattern.\n"
    "Explain why this matters to developers and what the post demonstrates."
)
DEFAULT_CONTEXT = (
    "Provide background context. Why does this challenge arise?\n"
    "What alternatives exist? Outline the architecture or design choice."
)
DEFAULT_EXPLANATION = (
    "Explain the code mechanics, key arguments, and non-obvious nuances."
)


def validate_slug(slug: str) -> None:
    """Validate that the post slug follows kebab-case convention."""
    if not re.match(r"^[a-z0-9]+(-[a-z0-9]+)*$", slug):
        msg = (
            f"Invalid slug '{slug}'. Must be lower-case alphanumeric "
            "with hyphens (e.g., 'my-post-slug')."
        )
        raise typer.BadParameter(msg)


def resolve_post_date(date_str: str | None) -> dt.date:
    """Parse string date or return today's date."""
    if date_str:
        try:
            return dt.date.fromisoformat(date_str)
        except ValueError as exc:
            msg = f"Invalid date format '{date_str}'. Expected YYYY-MM-DD."
            raise typer.BadParameter(msg) from exc
    return dt.datetime.now(tz=dt.UTC).date()


def validate_category(category: str) -> str:
    """Enforce a single category and warn if outside the canonical taxonomy."""
    cleaned = category.strip()
    if not cleaned or "," in cleaned:
        msg = (
            f"Invalid category '{category}'. Assign exactly one category per article "
            "(no comma-separated lists)."
        )
        raise typer.BadParameter(msg)
    if cleaned not in CANONICAL_CATEGORIES:
        warning_msg = (
            f"Warning: Category '{cleaned}' is not in canonical list: "
            f"{CANONICAL_CATEGORIES}"
        )
        print(warning_msg, file=sys.stderr)
    return cleaned


def _resolve_draft_source(repo_root: Path, from_drafts: str) -> Path | None:
    """Resolve a draft directory or file under _drafts/ (or a direct path)."""
    drafts_root = repo_root / "_drafts"
    candidates = [
        drafts_root / from_drafts,
        drafts_root / f"xx-xx-xx-{from_drafts}",
        repo_root / from_drafts,
    ]
    for candidate in candidates:
        if candidate.exists():
            return candidate
    if drafts_root.is_dir():
        matches = sorted(drafts_root.rglob(from_drafts))
        if matches:
            return matches[0]
    return None


def promote_draft_dir(draft_dir: Path, target_post_dir: Path, iso_date: str) -> None:
    """Copy a staged _drafts/xx-xx-xx-<slug>/ folder and stamp its publication date."""
    target_post_dir.mkdir(parents=True, exist_ok=True)
    for item in draft_dir.iterdir():
        dest = target_post_dir / item.name
        if item.is_dir():
            shutil.copytree(item, dest, dirs_exist_ok=True)
        else:
            shutil.copy2(item, dest)

    for qmd in target_post_dir.glob("*.qmd"):
        text = qmd.read_text(encoding="utf-8")
        text = re.sub(
            r'^date:\s*"?[^"\n]+"?$',
            f'date: "{iso_date}"',
            text,
            count=1,
            flags=re.MULTILINE,
        )
        text = re.sub(
            r'^date-modified:\s*"?[^"\n]+"?$',
            f'date-modified: "{iso_date}"',
            text,
            count=1,
            flags=re.MULTILINE,
        )
        qmd.write_text(text, encoding="utf-8")


def load_seed_code(repo_root: Path, from_drafts: str | None) -> str | None:
    """Read seed code from a file in _drafts/ if specified."""
    if not from_drafts:
        return None
    candidate = _resolve_draft_source(repo_root, from_drafts)
    if candidate is not None and candidate.is_file():
        code = candidate.read_text(encoding="utf-8").strip()
        print(f"📦 Seeded prototype from: {candidate.relative_to(repo_root)}")
        return code
    print(
        f"Warning: Seed file not found for '{from_drafts}'",
        file=sys.stderr,
    )
    return None


@dataclasses.dataclass(frozen=True)
class PostContext:
    """Encapsulates template rendering parameters."""

    title: str
    description: str
    iso_date: str
    category: str
    hook: str | None = None
    seed_code: str | None = None
    is_pl: bool = False
    is_bilingual: bool = False


def render_content(template: str, ctx: PostContext) -> str:
    """Render the post template with metadata and code."""
    switcher = ""
    if ctx.is_bilingual:
        en_active = "" if ctx.is_pl else " .active"
        pl_active = " .active" if ctx.is_pl else ""
        switcher = (
            "::: {.lang-switcher}\n"
            f"[English 🇬🇧](index.qmd){{.lang-btn{en_active}}}\n"
            f"[Polski 🇵🇱](index-pl.qmd){{.lang-btn{pl_active}}}\n"
            ":::\n\n"
        )

    hook_text = ctx.hook or DEFAULT_HOOK

    content = (
        template.replace("{{TITLE}}", ctx.title)
        .replace("{{DESCRIPTION}}", ctx.description)
        .replace("{{DATE}}", ctx.iso_date)
        .replace("{{CATEGORY}}", ctx.category)
        .replace("{{HOOK_PARAGRAPH}}", hook_text)
        .replace("{{CONTEXT_AND_BACKGROUND}}", DEFAULT_CONTEXT)
        .replace("{{EXPLANATION}}", DEFAULT_EXPLANATION)
        .replace("{{LANG_SWITCHER}}", switcher)
    )

    if ctx.seed_code:
        default_block = 'def main() -> None:\n    """Demonstrate the core pattern."""'
        content = content.replace(default_block, ctx.seed_code)

    return content


def _display_path(path: Path, repo_root: Path) -> Path:
    """Return path relative to repo_root when inside the repo, else path itself."""
    return path.relative_to(repo_root) if path.is_relative_to(repo_root) else path


def _resolve_slug(slug: str | None, draft_source: Path | None) -> str:
    """Resolve post slug from CLI flag or a staged _drafts/ directory name."""
    resolved = slug
    if resolved is None and draft_source is not None and draft_source.is_dir():
        resolved = re.sub(
            r"^(?:xx|\d{2})-(?:xx|\d{2})-(?:xx|\d{2})-",
            "",
            draft_source.name,
        )
    if not resolved:
        msg = "Missing required option '--slug' (or pass '--from-drafts <draft-dir>')."
        raise typer.BadParameter(msg)
    validate_slug(resolved)
    return resolved


@app.command()
def main(  # noqa: PLR0913
    *,
    slug: Annotated[
        str | None,
        typer.Option(
            "--slug",
            help="Kebab-case post slug (optional when promoting a _drafts/ folder).",
        ),
    ] = None,
    title: Annotated[
        str | None,
        typer.Option(
            "--title",
            help="Post title (optional when promoting a _drafts/ folder).",
        ),
    ] = None,
    description: Annotated[
        str,
        typer.Option(
            "--description",
            help="Brief 1-2 sentence description of the post (at least 12 words).",
        ),
    ] = (
        "Draft technical walkthrough explaining the problem, trade-offs, and runnable "
        "implementation details for developers."
    ),
    category: Annotated[
        str,
        typer.Option(
            "--category",
            help="Single category name from the canonical taxonomy (one per article).",
        ),
    ] = "Dev Env",
    date: Annotated[
        str | None,
        typer.Option(
            "--date",
            help="Post date in YYYY-MM-DD format (defaults to current date).",
        ),
    ] = None,
    hook: Annotated[
        str | None,
        typer.Option(
            "--hook",
            help="Optional opening hook paragraph for the post body.",
        ),
    ] = None,
    target_dir: Annotated[
        str,
        typer.Option(
            "--target-dir",
            help="Target base directory relative to repo root.",
        ),
    ] = "posts",
    from_drafts: Annotated[
        str | None,
        typer.Option(
            "--from-drafts",
            help="Promote a staged folder or seed code from _drafts/.",
        ),
    ] = None,
    bilingual: Annotated[
        bool,
        typer.Option(
            "--bilingual",
            help="Scaffold bilingual edition (index.qmd and index-pl.qmd).",
        ),
    ] = False,
    force: Annotated[
        bool,
        typer.Option(
            "--force",
            help="Overwrite existing post folder if it already exists.",
        ),
    ] = False,
) -> None:
    """Scaffold a new blog post directory and template files."""
    script_dir = Path(__file__).resolve().parent
    skill_dir = script_dir.parent
    repo_root = skill_dir.parents[2]

    draft_source = (
        _resolve_draft_source(repo_root, from_drafts) if from_drafts else None
    )
    resolved_slug = _resolve_slug(slug, draft_source)
    validated_category = validate_category(category)

    post_date = resolve_post_date(date)
    iso_date = post_date.strftime("%Y-%m-%d")
    folder_name = f"{post_date.strftime('%y-%m-%d')}-{resolved_slug}"
    target_post_dir = repo_root / target_dir / folder_name

    if target_post_dir.exists() and not force:
        err_msg = (
            f"Error: Target directory already exists: {target_post_dir}\n"
            "Use --force to overwrite."
        )
        print(err_msg, file=sys.stderr)
        raise typer.Exit(code=1)

    rel_post_dir = _display_path(target_post_dir, repo_root)
    if draft_source is not None and draft_source.is_dir():
        promote_draft_dir(draft_source, target_post_dir, iso_date)
        src_disp = _display_path(draft_source, repo_root)
        print(f"✅ Promoted staged draft '{src_disp}' to '{rel_post_dir}' ({iso_date})")
        return

    if not title:
        msg = "Missing required option '--title' when scaffolding a new post stub."
        raise typer.BadParameter(msg)

    placeholder_cover = skill_dir / "resources" / "placeholder-cover.webp"
    template_file = skill_dir / "resources" / "post-template.qmd"
    for asset in (placeholder_cover, template_file):
        if not asset.exists():
            print(f"Error: Required asset not found at {asset}", file=sys.stderr)
            raise typer.Exit(code=1)

    target_post_dir.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(placeholder_cover, target_post_dir / "cover.webp")

    template_text = template_file.read_text(encoding="utf-8")
    seed_code = load_seed_code(repo_root, from_drafts)
    for is_pl, filename in ((False, "index.qmd"), (True, "index-pl.qmd")):
        if is_pl and not bilingual:
            continue
        ctx = PostContext(
            title=title,
            description=description,
            iso_date=iso_date,
            category=validated_category,
            hook=hook,
            seed_code=seed_code,
            is_pl=is_pl,
            is_bilingual=bilingual,
        )
        (target_post_dir / filename).write_text(
            render_content(template_text, ctx), encoding="utf-8"
        )

    print(f"✅ Successfully scaffolded post stub in '{rel_post_dir}':")
    print(f"   - Index file:  {rel_post_dir / 'index.qmd'}")
    if bilingual:
        print(f"   - Polish file: {rel_post_dir / 'index-pl.qmd'}")
    print(f"   - Cover image: {rel_post_dir / 'cover.webp'} (900x600 placeholder)")
    print("   - Status:      draft: true")
    print(f"   - Category:    [{validated_category}]")


if __name__ == "__main__":
    app()
