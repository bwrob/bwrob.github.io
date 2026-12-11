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
    "Opening hook paragraph introducing the problem, tool, or pattern. "
    "Explain why this matters to developers and what the post demonstrates."
)
DEFAULT_CONTEXT = (
    "Provide background context. Why does this challenge arise? "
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


def load_seed_code(repo_root: Path, from_drafts: str | None) -> str | None:
    """Read seed code from _drafts or _not_posted if specified."""
    if not from_drafts:
        return None
    candidate = repo_root / "_drafts" / from_drafts
    if not candidate.exists():
        candidate = repo_root / "_not_posted" / from_drafts
    if not candidate.exists():
        candidate = repo_root / from_drafts
    if not candidate.exists():
        matches = list((repo_root / "_drafts").rglob(from_drafts)) or list(
            (repo_root / "_not_posted").rglob(from_drafts)
        )
        if matches and matches[0].is_file():
            candidate = matches[0]
    if candidate.exists() and candidate.is_file():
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


@app.command()
def main(  # noqa: PLR0913
    *,
    slug: Annotated[
        str,
        typer.Option(
            "--slug",
            help="Kebab-case post slug identifier (e.g., 'fast-ipc-pyarrow').",
        ),
    ],
    title: Annotated[
        str,
        typer.Option(
            "--title",
            help="Post title (e.g., 'Fast IPC with PyArrow').",
        ),
    ],
    description: Annotated[
        str,
        typer.Option(
            "--description",
            help="Brief 1-2 sentence description of the post.",
        ),
    ] = "A short, engaging description of the post topic.",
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
            "--from-not-posted",
            help="Seed implementation code from a draft in _drafts/.",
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
    validate_slug(slug)
    validated_category = validate_category(category)

    post_date = resolve_post_date(date)
    iso_date = post_date.strftime("%Y-%m-%d")
    folder_prefix = post_date.strftime("%y-%m-%d")
    folder_name = f"{folder_prefix}-{slug}"

    script_dir = Path(__file__).resolve().parent
    skill_dir = script_dir.parent
    repo_root = skill_dir.parents[2]
    target_post_dir = repo_root / target_dir / folder_name

    if target_post_dir.exists() and not force:
        err_msg = (
            f"Error: Target directory already exists: {target_post_dir}\n"
            "Use --force to overwrite."
        )
        print(err_msg, file=sys.stderr)
        raise typer.Exit(code=1)

    placeholder_cover = skill_dir / "resources" / "placeholder-cover.webp"
    template_file = skill_dir / "resources" / "post-template.qmd"

    if not placeholder_cover.exists():
        print(
            f"Error: Placeholder cover not found at {placeholder_cover}",
            file=sys.stderr,
        )
        raise typer.Exit(code=1)
    if not template_file.exists():
        print(f"Error: Template file not found at {template_file}", file=sys.stderr)
        raise typer.Exit(code=1)

    target_post_dir.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(placeholder_cover, target_post_dir / "cover.webp")

    template_text = template_file.read_text(encoding="utf-8")
    seed_code = load_seed_code(repo_root, from_drafts)

    ctx_en = PostContext(
        title=title,
        description=description,
        iso_date=iso_date,
        category=validated_category,
        hook=hook,
        seed_code=seed_code,
        is_pl=False,
        is_bilingual=bilingual,
    )
    (target_post_dir / "index.qmd").write_text(
        render_content(template_text, ctx_en), encoding="utf-8"
    )

    if bilingual:
        ctx_pl = PostContext(
            title=title,
            description=description,
            iso_date=iso_date,
            category=validated_category,
            hook=hook,
            seed_code=seed_code,
            is_pl=True,
            is_bilingual=True,
        )
        (target_post_dir / "index-pl.qmd").write_text(
            render_content(template_text, ctx_pl), encoding="utf-8"
        )

    rel_post_dir = target_post_dir.relative_to(repo_root)
    print(f"✅ Successfully scaffolded post stub in '{rel_post_dir}':")
    print(f"   - Index file:  {rel_post_dir / 'index.qmd'}")
    if bilingual:
        print(f"   - Polish file: {rel_post_dir / 'index-pl.qmd'}")
    print(f"   - Cover image: {rel_post_dir / 'cover.webp'} (900x600 placeholder)")
    print("   - Status:      draft: true")
    print(f"   - Category:    [{validated_category}]")


if __name__ == "__main__":
    app()
