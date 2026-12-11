#!/usr/bin/env python3
"""Validate structural invariants of agent skills in .agents/skills/.

Ensures each skill adheres to the repository skill standard:
- Directory contains SKILL.md.
- Valid YAML frontmatter with `name` matching directory and bounded `description`.
- Relative links outside fenced code blocks resolve to existing files or directories.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Annotated
from urllib.parse import unquote

import typer
import yaml
from rich.console import Console

app = typer.Typer(
    add_completion=False,
    help="Validate agent skills structural invariants in .agents/skills/.",
)
console = Console(highlight=False)
error_console = Console(stderr=True, highlight=False)

MIN_DESCRIPTION_LENGTH = 20
MAX_DESCRIPTION_LENGTH = 1024
MIN_FRONTMATTER_PARTS = 3
FENCED_BLOCK_RE = re.compile(
    r"^\s*(?:`{3,}|~{3,}).*?^\s*(?:`{3,}|~{3,})[^\n]*$", re.MULTILINE | re.DOTALL
)
INLINE_CODE_RE = re.compile(r"`[^`\n]+`")
MARKDOWN_LINK_RE = re.compile(r"!?\[[^\]]*\]\((<[^>]+>|[^)\s]+)\)")


def parse_frontmatter(content: str) -> tuple[dict[str, object], str]:
    """Parse YAML frontmatter between leading `---` markers and return (meta, body)."""
    if not content.startswith("---\n"):
        msg = "Missing leading '---' frontmatter boundary"
        raise ValueError(msg)

    parts = content.split("---", 2)
    if len(parts) < MIN_FRONTMATTER_PARTS:
        msg = "Unclosed frontmatter; expected closing '---'"
        raise ValueError(msg)

    loaded = yaml.safe_load(parts[1])
    if not isinstance(loaded, dict):
        msg = "Frontmatter must parse to a YAML mapping"
        raise TypeError(msg)
    return loaded, parts[2]


def _strip_code(markdown_body: str) -> str:
    """Remove fenced code blocks and inline code spans before scanning prose links."""
    without_fences = FENCED_BLOCK_RE.sub("", markdown_body)
    return INLINE_CODE_RE.sub("", without_fences)


def _check_relative_links(skill_dir: Path, body: str) -> list[str]:
    """Verify relative links in skill prose point to real paths on disk."""
    errors: list[str] = []
    prose = _strip_code(body)
    for match in MARKDOWN_LINK_RE.finditer(prose):
        raw_target = match.group(1).strip("<>")
        if raw_target.startswith(("http://", "https://", "mailto:", "#", "/")):
            continue
        clean_target = unquote(raw_target.split("#", 1)[0].split("?", 1)[0])
        if not clean_target or "<" in clean_target or "{{" in clean_target:
            continue
        target_path = (skill_dir / clean_target).resolve()
        if not target_path.exists():
            errors.append(
                f"{skill_dir.name}/SKILL.md: broken relative link: {raw_target}"
            )
    return errors


def validate_skill(skill_dir: Path) -> list[str]:
    """Validate a single skill directory and report structural violations."""
    errors: list[str] = []
    skill_file = skill_dir / "SKILL.md"

    if not skill_file.is_file():
        return [f"Missing required SKILL.md in {skill_dir.name}"]

    try:
        content = skill_file.read_text(encoding="utf-8")
    except OSError as exc:
        return [f"Failed to read {skill_file}: {exc}"]

    try:
        frontmatter, body = parse_frontmatter(content)
    except (TypeError, ValueError, yaml.YAMLError) as exc:
        return [f"Invalid frontmatter in {skill_dir.name}/SKILL.md: {exc}"]

    name = frontmatter.get("name")
    if not isinstance(name, str) or not name.strip():
        errors.append(f"{skill_dir.name}/SKILL.md: missing 'name' in frontmatter")
    elif name != skill_dir.name:
        errors.append(
            f"{skill_dir.name}/SKILL.md: frontmatter name '{name}' does not "
            f"match directory '{skill_dir.name}'"
        )

    desc = frontmatter.get("description")
    if not isinstance(desc, str) or not desc.strip():
        errors.append(
            f"{skill_dir.name}/SKILL.md: missing 'description' in frontmatter"
        )
    elif len(desc.strip()) < MIN_DESCRIPTION_LENGTH:
        errors.append(
            f"{skill_dir.name}/SKILL.md: description is too brief (min 20 chars)"
        )
    elif len(desc.strip()) > MAX_DESCRIPTION_LENGTH:
        errors.append(
            f"{skill_dir.name}/SKILL.md: description exceeds {MAX_DESCRIPTION_LENGTH} "
            "chars (keep skill routing metadata compact)"
        )

    errors.extend(_check_relative_links(skill_dir, body))
    return errors


def _validate_all_skills(skill_subdirs: list[Path]) -> bool:
    """Validate all discovered skill directories and report results."""
    failed = False
    for skill_dir in skill_subdirs:
        errs = validate_skill(skill_dir)
        if errs:
            failed = True
            console.print(f"  [red bold]✗[/] {skill_dir.name}:")
            for err in errs:
                error_console.print(f"      [red]✗ {err}[/]")
        else:
            console.print(f"  [green]✓[/] {skill_dir.name}")
    return failed


@app.command()
def main(
    skills_dir: Annotated[
        Path,
        typer.Argument(
            help="Path to the .agents/skills directory.",
        ),
    ] = Path(".agents/skills"),
) -> None:
    """Validate structural invariants for every skill under skills_dir."""
    resolved_dir = skills_dir.resolve()
    if not resolved_dir.is_dir():
        error_console.print(
            f"[bold red]❌ Skills directory not found: {resolved_dir}[/]"
        )
        raise typer.Exit(code=1)

    skill_subdirs = sorted(
        d for d in resolved_dir.iterdir() if d.is_dir() and not d.name.startswith(".")
    )

    if not skill_subdirs:
        console.print(f"[bold yellow]⚠️ No skill directories found in {resolved_dir}[/]")
        return

    total_skills = len(skill_subdirs)
    console.print(
        f"[bold cyan]🔍 Validating {total_skills} agent skill(s) "
        f"in {resolved_dir}...[/]"
    )
    if _validate_all_skills(skill_subdirs):
        error_console.print("\n[bold red]❌ Skill validation failed with errors.[/]")
        raise typer.Exit(code=1)

    console.print(
        f"\n[bold green]✅ All {total_skills} skill(s) satisfied "
        "structural invariants![/]"
    )


if __name__ == "__main__":
    app()
