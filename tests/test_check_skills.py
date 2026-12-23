"""Offline unit tests for scripts/check_skills.py."""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from scripts import check_skills


def test_parse_frontmatter_extracts_mapping_and_body() -> None:
    """parse_frontmatter splits YAML frontmatter from the Markdown body."""
    content = (
        "---\n"
        "name: sample-skill\n"
        "description: Useful sample skill for unit tests.\n"
        "---\n\n"
        "# Sample Skill\n"
    )
    meta, body = check_skills.parse_frontmatter(content)
    assert meta == {
        "name": "sample-skill",
        "description": "Useful sample skill for unit tests.",
    }
    assert body.strip() == "# Sample Skill"


@pytest.mark.parametrize(
    ("content", "exc_type"),
    [
        ("# No frontmatter\n", ValueError),
        ("---\nname: unclosed\n", ValueError),
        ("---\n- item-one\n---\nbody\n", TypeError),
    ],
)
def test_parse_frontmatter_rejects_invalid_headers(
    content: str,
    exc_type: type[Exception],
) -> None:
    """Malformed, unclosed, or non-mapping frontmatter raises an error."""
    with pytest.raises(exc_type):
        check_skills.parse_frontmatter(content)


def test_validate_skill_accepts_valid_skill_with_resolved_link(
    tmp_path: Path,
) -> None:
    """A valid skill with existing relative links and fenced code passes."""
    skill_dir = tmp_path / "demo-skill"
    (skill_dir / "references").mkdir(parents=True)
    (skill_dir / "references" / "guide.md").write_text("# Guide\n", encoding="utf-8")
    (skill_dir / "SKILL.md").write_text(
        "---\n"
        "name: demo-skill\n"
        "description: Demonstrates a valid skill structure for testing.\n"
        "---\n\n"
        "Read [guide](./references/guide.md).\n\n"
        "```markdown\n"
        "Ignore [placeholder](./missing.md) inside code fences.\n"
        "```\n",
        encoding="utf-8",
    )

    assert check_skills.validate_skill(skill_dir) == []


def test_validate_skill_reports_name_mismatch_and_broken_link(
    tmp_path: Path,
) -> None:
    """validate_skill flags mismatched names, short descriptions, and dead links."""
    skill_dir = tmp_path / "expected-name"
    skill_dir.mkdir(parents=True)
    (skill_dir / "SKILL.md").write_text(
        "---\n"
        "name: wrong-name\n"
        "description: Too short\n"
        "---\n\n"
        "See [missing](./templates/nope.md).\n",
        encoding="utf-8",
    )

    errors = check_skills.validate_skill(skill_dir)
    assert len(errors) == 3
    assert any("does not match directory" in err for err in errors)
    assert any("too brief" in err for err in errors)
    assert any("broken relative link: ./templates/nope.md" in err for err in errors)


def test_validate_skill_reports_missing_skill_md(tmp_path: Path) -> None:
    """A skill directory without SKILL.md returns a missing-file error."""
    empty_dir = tmp_path / "empty-skill"
    empty_dir.mkdir()
    assert check_skills.validate_skill(empty_dir) == [
        "Missing required SKILL.md in empty-skill"
    ]


def test_every_skill_on_disk_is_documented_in_agents_md() -> None:
    """AGENTS.md files and .agents/skills/ stay bidirectionally synchronized."""
    repo_root = Path(__file__).resolve().parents[1]
    skills_dir = repo_root / ".agents" / "skills"
    agents_md = (repo_root / "AGENTS.md").read_text(encoding="utf-8")
    jobs_agents_md = (repo_root / "dashboards" / "jobs_panel" / "AGENTS.md").read_text(
        encoding="utf-8"
    )

    disk_skills = {
        d.name
        for d in skills_dir.iterdir()
        if d.is_dir() and not d.name.startswith(".")
    }
    undocumented = sorted(name for name in disk_skills if f"`{name}`" not in agents_md)
    assert not undocumented, (
        f"Skills in .agents/skills/ missing from AGENTS.md: {undocumented}"
    )

    prefixed_refs = set(
        re.findall(
            r"`((?:tool|workflow|guide|quant-jobs)-[a-z0-9-]+)`",
            f"{agents_md}\n{jobs_agents_md}",
        )
    )
    stale_refs = sorted(prefixed_refs - disk_skills)
    assert not stale_refs, f"AGENTS.md references non-existent skill(s): {stale_refs}"
