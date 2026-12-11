"""Repository content invariant tests enforced by the agentic harness."""

from pathlib import Path

import pytest
import yaml

REPO_ROOT = Path(__file__).resolve().parents[1]


def _article_paths() -> list[Path]:
    """Return all blog post and curriculum lesson Quarto entrypoints."""
    posts = sorted((REPO_ROOT / "posts").glob("*/*.qmd"))
    lessons = sorted((REPO_ROOT / "teaching").glob("*/*/*.qmd"))
    return [*posts, *lessons]


def _parse_frontmatter(path: Path) -> dict[str, object]:
    """Extract YAML frontmatter from a Quarto document."""
    text = path.read_text(encoding="utf-8")
    assert text.startswith("---\n"), f"{path} is missing YAML frontmatter"
    _, frontmatter, _ = text.split("---", 2)
    loaded = yaml.safe_load(frontmatter)
    assert isinstance(loaded, dict), f"{path} frontmatter must parse to a mapping"
    return loaded


@pytest.mark.parametrize(
    "article_path",
    _article_paths(),
    ids=lambda p: str(p.relative_to(REPO_ROOT)),
)
def test_one_category_per_article(article_path: Path) -> None:
    """Every article must declare exactly one category tag in its frontmatter."""
    meta = _parse_frontmatter(article_path)
    categories = meta.get("categories")
    rel = article_path.relative_to(REPO_ROOT)

    assert isinstance(categories, list), f"{rel}: 'categories' must be a YAML list"
    assert len(categories) == 1, (
        f"{rel}: expected exactly 1 category tag per article, got {categories!r}"
    )
    tag = categories[0]
    assert isinstance(tag, str), f"{rel}: category tag must be a string"
    assert tag.strip(), f"{rel}: category tag must be non-empty"
