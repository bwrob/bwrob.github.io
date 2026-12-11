"""Repository content, media, and link invariant tests enforced by the harness."""

from __future__ import annotations

import datetime as dt
import re
from pathlib import Path
from urllib.parse import unquote

import pytest
import yaml
from PIL import Image

REPO_ROOT = Path(__file__).resolve().parents[1]

CANONICAL_POST_CATEGORIES = frozenset(
    {
        "Career",
        "Data Science",
        "Design Patterns",
        "Dev Env",
        "Financial Markets",
        "Performance",
        "Python Recipes",
        "Pythonic Distractions",
    }
)
COVER_DIMENSIONS = (900, 600)
MAX_COVER_SIZE_BYTES = 200 * 1024

FENCED_BLOCK_RE = re.compile(
    r"^\s*(?:`{3,}|~{3,}).*?^\s*(?:`{3,}|~{3,})[^\n]*$",
    re.MULTILINE | re.DOTALL,
)
INLINE_CODE_RE = re.compile(r"`[^`\n]+`")
MARKDOWN_LINK_RE = re.compile(r"!?\[[^\]]*\]\((<[^>]+>|[^)\s]+)\)")
COVER_EMBED_RE = re.compile(r"!\[([^\]]*)\]\(cover\.webp\)(\{[^}]*\})?")
GENERIC_COVER_ALT = {"cover", "cover image", "image"}


def _article_paths() -> list[Path]:
    """Return all blog post and curriculum lesson Quarto entrypoints."""
    posts = sorted((REPO_ROOT / "posts").glob("*/*.qmd"))
    lessons = sorted((REPO_ROOT / "teaching").glob("*/*/*.qmd"))
    return [*posts, *lessons]


def _all_site_qmd_paths() -> list[Path]:
    """Return all active Quarto pages across the site (excluding drafts/build dirs)."""
    return sorted(
        path
        for path in REPO_ROOT.rglob("*.qmd")
        if not any(
            part.startswith(("_", ".")) for part in path.relative_to(REPO_ROOT).parts
        )
    )


def _split_document(path: Path) -> tuple[dict[str, object], str]:
    """Extract parsed YAML frontmatter and Markdown body from a Quarto document."""
    text = path.read_text(encoding="utf-8")
    assert text.startswith("---\n"), f"{path} is missing YAML frontmatter"
    _, frontmatter, body = text.split("---", 2)
    loaded = yaml.safe_load(frontmatter)
    assert isinstance(loaded, dict), f"{path} frontmatter must parse to a mapping"
    return loaded, body


@pytest.mark.parametrize(
    "article_path",
    _article_paths(),
    ids=lambda p: str(p.relative_to(REPO_ROOT)),
)
def test_article_frontmatter_and_category_invariants(article_path: Path) -> None:
    """Every article declares required metadata, valid dates, and one canonical tag."""
    meta, _ = _split_document(article_path)
    rel = article_path.relative_to(REPO_ROOT)

    for required_key in ("title", "description", "date", "categories", "image"):
        val = meta.get(required_key)
        assert val, f"{rel}: missing or empty frontmatter key '{required_key}'"

    raw_date = str(meta["date"])
    pub_date = dt.date.fromisoformat(raw_date)
    expected_prefix = pub_date.strftime("%y-%m-%d-")
    assert article_path.parent.name.startswith(expected_prefix), (
        f"{rel}: folder '{article_path.parent.name}' must match frontmatter "
        f"date '{raw_date}' (expected prefix '{expected_prefix}')"
    )

    if "date-modified" in meta:
        mod_date = dt.date.fromisoformat(str(meta["date-modified"]))
        assert mod_date >= pub_date, (
            f"{rel}: date-modified ({mod_date}) cannot precede date ({pub_date})"
        )

    categories = meta.get("categories")
    assert isinstance(categories, list), f"{rel}: 'categories' must be a YAML list"
    assert len(categories) == 1, (
        f"{rel}: expected exactly 1 category tag per article, got {categories!r}"
    )
    tag = categories[0]
    assert isinstance(tag, str), f"{rel}: category tag must be a string"
    assert tag.strip(), f"{rel}: category tag must be non-empty"

    if article_path.name.endswith("-pl.qmd"):
        sibling = article_path.with_name("index.qmd")
        assert sibling.is_file(), f"{rel}: Polish edition requires co-located index.qmd"
    elif "2025-python-academy" in rel.parts:
        assert tag == "Python Academy", (
            f"{rel}: Python Academy modules must use category 'Python Academy'"
        )
    else:
        assert tag in CANONICAL_POST_CATEGORIES, (
            f"{rel}: category {tag!r} is not in canonical taxonomy "
            f"{sorted(CANONICAL_POST_CATEGORIES)}"
        )


@pytest.mark.parametrize(
    "article_path",
    _article_paths(),
    ids=lambda p: str(p.relative_to(REPO_ROOT)),
)
def test_article_cover_image_and_alt_text(article_path: Path) -> None:
    """Every article has an optimized 900x600 WebP cover and non-empty alt text."""
    meta, body = _split_document(article_path)
    rel = article_path.relative_to(REPO_ROOT)

    image_name = str(meta["image"])
    cover_path = article_path.parent / image_name
    assert cover_path.is_file(), f"{rel}: missing co-located cover image '{image_name}'"
    assert cover_path.stat().st_size <= MAX_COVER_SIZE_BYTES, (
        f"{rel}: cover image exceeds {MAX_COVER_SIZE_BYTES // 1024} KB; "
        "optimize with `uv run poe optimize-image --cover`"
    )

    with Image.open(cover_path) as img:
        assert img.format == "WEBP", (
            f"{rel}: cover image must be WebP, got {img.format}"
        )
        assert img.size == COVER_DIMENSIONS, (
            f"{rel}: cover image must be {COVER_DIMENSIONS[0]}x{COVER_DIMENSIONS[1]}, "
            f"got {img.size[0]}x{img.size[1]}"
        )

    embed_match = COVER_EMBED_RE.search(body)
    assert embed_match is not None, f"{rel}: body is missing cover.webp image embed"
    alt_text = embed_match.group(1).strip()
    assert alt_text, (
        f"{rel}: cover.webp embed must have descriptive alt text "
        "(rumdl MD045 requires alt text; css/styles.css hides the figcaption)"
    )
    assert alt_text.lower() not in GENERIC_COVER_ALT, (
        f"{rel}: cover alt text '{alt_text}' is generic; describe what the image shows"
    )
    assert ".nolightbox" in (embed_match.group(2) or ""), (
        f"{rel}: cover embed must carry .nolightbox so _quarto.yml lightbox skips it"
    )


@pytest.mark.parametrize(
    "qmd_path",
    _all_site_qmd_paths(),
    ids=lambda p: str(p.relative_to(REPO_ROOT)),
)
def test_qmd_internal_relative_links_resolve(qmd_path: Path) -> None:
    """All relative file, asset, PDF, and script links in Quarto pages exist on disk."""
    _, body = _split_document(qmd_path)
    prose = INLINE_CODE_RE.sub("", FENCED_BLOCK_RE.sub("", body))
    rel = qmd_path.relative_to(REPO_ROOT)

    for match in MARKDOWN_LINK_RE.finditer(prose):
        raw = match.group(1).strip("<>")
        if raw.startswith(("http://", "https://", "mailto:", "#", "/")):
            continue
        target_part = unquote(raw.split("#", 1)[0].split("?", 1)[0])
        if not target_part:
            continue
        resolved = (qmd_path.parent / target_part).resolve()
        assert resolved.exists(), (
            f"{rel}: broken relative link '{raw}' -> {resolved} does not exist"
        )


def test_companion_python_scripts_are_linked_from_articles() -> None:
    """Every downloadable script in assets/python/ is linked by at least one page."""
    scripts = {
        path.name
        for path in (REPO_ROOT / "assets" / "python").glob("*.py")
        if path.name != "__init__.py"
    }
    corpus = "\n".join(
        path.read_text(encoding="utf-8") for path in _all_site_qmd_paths()
    )
    orphaned = sorted(name for name in scripts if name not in corpus)
    assert not orphaned, (
        "Unreferenced scripts in assets/python/ (link from a post or remove): "
        f"{orphaned}"
    )
