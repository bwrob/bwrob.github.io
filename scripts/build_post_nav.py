# ruff: noqa: INP001
"""Build a lightweight post navigation index for Prev/Next and Related links.

Runs automatically via Quarto's `project.post-render` hook after a full site
render. Reads `_site/listings.json`, extracts title/date/category/reading-time
from each rendered HTML page, and writes `_site/assets/data/post-nav.json`.
Skips cleanly when `_site/listings.json` does not exist (e.g. single-page
renders).
"""

from __future__ import annotations

import html
import json
import re
from pathlib import Path
from typing import Annotated, TypedDict

import typer

app = typer.Typer(
    add_completion=False,
    help="Generate _site/assets/data/post-nav.json from rendered HTML output.",
)

REPO_ROOT = Path(__file__).resolve().parents[1]

TITLE_RE = re.compile(r'<h1[^>]*class="[^"]*\btitle\b[^"]*"[^>]*>(.*?)</h1>', re.DOTALL)
META_TITLE_RE = re.compile(r"<title>(.*?)</title>", re.DOTALL)
DATE_META_RE = re.compile(
    r'<meta[^>]*name="dcterms\.date"[^>]*content="([^"]+)"', re.IGNORECASE
)
CATEGORY_RE = re.compile(
    r'<div[^>]*class="[^"]*\bquarto-category\b[^"]*"[^>]*>(.*?)</div>', re.DOTALL
)
DOC_BODY_RE = re.compile(
    r'<main[^>]*id="quarto-document-content"[^>]*>(.*?)</main>', re.DOTALL
)
SCRIPT_STYLE_RE = re.compile(r"<(script|style)\b[^>]*>.*?</\1>", re.DOTALL)
TAG_RE = re.compile(r"<[^>]+>")


class NavEntry(TypedDict):
    """Single item in the generated post navigation manifest."""

    href: str
    title: str
    date: str
    category: str
    reading_time: str
    kind: str


def _strip_tags(raw: str) -> str:
    """Remove HTML tags and decode entities into normalized plain text."""
    return " ".join(html.unescape(TAG_RE.sub(" ", raw)).split())


def _estimate_reading_time(content: str) -> str:
    """Estimate article reading time at ~220 words per minute."""
    body_match = DOC_BODY_RE.search(content)
    region = body_match.group(1) if body_match else content
    cleaned = _strip_tags(SCRIPT_STYLE_RE.sub(" ", region))
    words = len(cleaned.split()) if cleaned else 0
    minutes = max(1, round(words / 220))
    return f"{minutes} min read"


def _extract_entry(site_dir: Path, href: str) -> NavEntry | None:
    """Read metadata for one listing href from its rendered HTML file."""
    rel = href.lstrip("/")
    html_path = site_dir / rel
    if not html_path.is_file():
        return None

    content = html_path.read_text(encoding="utf-8", errors="replace")
    title_match = TITLE_RE.search(content) or META_TITLE_RE.search(content)
    raw_title = _strip_tags(title_match.group(1)) if title_match else rel
    title = re.sub(r"\s*[\u2013-]\s*bwrob\.dev\s*$", "", raw_title).strip()

    date_match = DATE_META_RE.search(content)
    date_str = date_match.group(1).strip()[:10] if date_match else ""

    cat_match = CATEGORY_RE.search(content)
    category = _strip_tags(cat_match.group(1)) if cat_match else ""

    kind = "academy" if "/2025-python-academy/" in href else "post"
    return NavEntry(
        href=href,
        title=title,
        date=date_str,
        category=category,
        reading_time=_estimate_reading_time(content),
        kind=kind,
    )


def build_nav_entries(site_dir: Path) -> list[NavEntry]:
    """Return ordered navigation entries from `_site/listings.json`."""
    listings_path = site_dir / "listings.json"
    if not listings_path.is_file():
        return []

    raw_listings = json.loads(listings_path.read_text(encoding="utf-8"))
    if not isinstance(raw_listings, list):
        return []

    hrefs: list[str] = []
    for block in raw_listings:
        if isinstance(block, dict) and block.get("listing") == "/index.html":
            items = block.get("items", [])
            if isinstance(items, list):
                hrefs = [item for item in items if isinstance(item, str)]
            break

    entries: list[NavEntry] = []
    for href in hrefs:
        entry = _extract_entry(site_dir, href)
        if entry is not None:
            entries.append(entry)
    return entries


@app.command()
def main(
    site_dir: Annotated[
        Path,
        typer.Option("--site-dir", help="Rendered Quarto output directory."),
    ] = REPO_ROOT / "_site",
) -> None:
    """Write `<site-dir>/assets/data/post-nav.json` from rendered site files."""
    entries = build_nav_entries(site_dir)
    if not entries:
        return

    output_path = site_dir / "assets" / "data" / "post-nav.json"
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(
        json.dumps(entries, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )


if __name__ == "__main__":
    app()
