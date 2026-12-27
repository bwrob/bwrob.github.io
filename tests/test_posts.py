"""Repository content, media, and link invariant tests enforced by the harness."""

from __future__ import annotations

import datetime as dt
import hashlib
import re
import tomllib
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
PLACEHOLDER_COVER_SHA256 = hashlib.sha256(
    (
        REPO_ROOT
        / ".agents"
        / "skills"
        / "create-post-stub"
        / "resources"
        / "placeholder-cover.webp"
    ).read_bytes()
).hexdigest()
EXTERNAL_SITE_ROOT_PREFIXES = ("/quant-jobs-watch/", "/index.xml")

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
    if not meta.get("draft"):
        cover_sha = hashlib.sha256(cover_path.read_bytes()).hexdigest()
        assert cover_sha != PLACEHOLDER_COVER_SHA256, (
            f"{rel}: published article still uses placeholder-cover.webp; "
            "generate bespoke cover art with the generate-post-image skill"
        )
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
        if raw.startswith(("http://", "https://", "mailto:", "#")):
            continue
        target_part = unquote(raw.split("#", 1)[0].split("?", 1)[0])
        if not target_part or target_part == "/":
            continue
        if target_part.startswith(EXTERNAL_SITE_ROOT_PREFIXES):
            continue
        if target_part.startswith("/"):
            rel_site = target_part.lstrip("/")
            resolved = (REPO_ROOT / rel_site).resolve()
            if not resolved.exists() and rel_site.endswith(".html"):
                resolved = (REPO_ROOT / rel_site.removesuffix(".html")).with_suffix(
                    ".qmd"
                )
        else:
            resolved = (qmd_path.parent / target_part).resolve()
        assert resolved.exists(), (
            f"{rel}: broken internal link '{raw}' -> {resolved} does not exist"
        )


def test_companion_python_scripts_are_linked_from_articles() -> None:
    """Every co-located companion script in posts/ or teaching/ is linked by a page."""
    scripts = {
        path.name
        for pattern in ("posts/*/*.py", "teaching/*/*/*.py")
        for path in REPO_ROOT.glob(pattern)
        if path.name != "__init__.py"
    }
    draft_qmds = sorted((REPO_ROOT / "_drafts").glob("*/*.qmd"))
    corpus = "\n".join(
        path.read_text(encoding="utf-8")
        for path in [*_all_site_qmd_paths(), *draft_qmds]
    )
    orphaned = sorted(name for name in scripts if name not in corpus)
    assert not orphaned, (
        "Unreferenced companion scripts in posts/ or teaching/ "
        f"(link from the article or remove): {orphaned}"
    )


# ---------------------------------------------------------------------------
# Prose quality invariants (rules in tests/prose_rules.toml)
# ---------------------------------------------------------------------------

PROSE_RULES_PATH = REPO_ROOT / "tests" / "prose_rules.toml"
MIN_DESCRIPTION_WORDS = 12
DISPLAY_MATH_RE = re.compile(r"(?<!\\)\$\$(.+?)(?<!\\)\$\$", re.DOTALL)
INLINE_MATH_RE = re.compile(r"(?<![\\$])\$(?![\s$])([^$\n]+?)(?<![\\\s$])\$(?!\d)")
LABELLED_LINK_RE = re.compile(r"(?<!!)\[([^\]]+)\]\((<[^>]+>|[^)\s]+)\)")
FILENAME_LABEL_RE = re.compile(r"[\w.!-]+\.(?:py|sh|pdf|ipynb|qmd|lnk|json|arrow)")
BAD_MATH_ESCAPES: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"\\\\[A-Za-z]"), r"'\\cmd' renders as a line break plus text"),
    (re.compile(r"\\_"), r"'\_' is a Markdown escape; use '_' inside math"),
    (re.compile(r"\\[\[\]]"), r"'\[' or '\]' inside math; use plain brackets"),
    (re.compile(r"(?<!\\)%"), "unescaped '%' starts a TeX comment; write '\\%'"),
)
CALLOUT_RE = re.compile(r"^:::+\s*\{?\.?callout", re.MULTILINE)
HEADING_RE = re.compile(r"^(#{1,6}) ", re.MULTILINE)
FENCE_OPEN_RE = re.compile(r"^\s*(?:`{3,}|~{3,})\S*", re.MULTILINE)


def _load_prose_rules() -> tuple[list[str], list[str], dict[str, list[str]]]:
    """Return banned word prefixes, banned phrases, and per-file allowances."""
    rules = tomllib.loads(PROSE_RULES_PATH.read_text(encoding="utf-8"))
    banned = rules["banned"]
    return list(banned["words"]), list(banned["phrases"]), dict(rules.get("allow", {}))


def _english_prose_paths() -> list[Path]:
    """Return English articles and pages whose prose follows the editorial rules."""
    posts = sorted((REPO_ROOT / "posts").glob("*/index.qmd"))
    academy = sorted((REPO_ROOT / "teaching" / "2025-python-academy").rglob("*.qmd"))
    return [
        *posts,
        *academy,
        REPO_ROOT / "teaching" / "index.qmd",
        REPO_ROOT / "resume" / "index.qmd",
        REPO_ROOT / "hobbies" / "index.qmd",
    ]


def _strip_math(text: str) -> str:
    """Remove display and inline math spans."""
    return INLINE_MATH_RE.sub(" ", DISPLAY_MATH_RE.sub(" ", text))


def _prose_only(text: str) -> str:
    """Strip code, math, link targets, HTML tags, and Quarto attributes from text."""
    text = INLINE_CODE_RE.sub(" ", FENCED_BLOCK_RE.sub(" ", text))
    text = _strip_math(text)
    text = re.sub(r"\]\([^)]*\)", "]", text)
    text = re.sub(r"<[^>]+>", " ", text)
    return re.sub(r"\{[^}]*\}", " ", text)


@pytest.mark.parametrize(
    "page_path",
    _english_prose_paths(),
    ids=lambda p: str(p.relative_to(REPO_ROOT)),
)
def test_english_prose_avoids_banned_vocabulary(page_path: Path) -> None:
    """English prose avoids the banned AI-filler words and stock phrases."""
    words, phrases, allow = _load_prose_rules()
    rel = page_path.relative_to(REPO_ROOT).as_posix()
    allowed = set(allow.get(rel, []))
    meta, body = _split_document(page_path)
    header = " ".join(str(meta.get(key, "")) for key in ("title", "description"))
    prose = _prose_only(f"{header}\n{body}").lower()

    hits: list[str] = []
    for prefix in words:
        if prefix in allowed:
            continue
        pattern = re.compile(rf"(?<![\w-]){re.escape(prefix)}[\w-]*")
        hits.extend(
            f"{m.group(0)!r} (rule '{prefix}')" for m in pattern.finditer(prose)
        )
    for phrase in phrases:
        pattern = re.compile(rf"(?<!\w)(?:{phrase})(?!\w)")
        hits.extend(f"{m.group(0).strip()!r}" for m in pattern.finditer(prose))
    assert not hits, (
        f"{rel}: banned vocabulary {hits}. Rewrite it, or if it is the correct domain "
        f"term, allow it for this file in {PROSE_RULES_PATH.relative_to(REPO_ROOT)}"
    )


def test_prose_rules_allowlist_entries_exist() -> None:
    """Every path under [allow] in tests/prose_rules.toml exists on disk."""
    _, _, allow = _load_prose_rules()
    missing = sorted(rel for rel in allow if not (REPO_ROOT / rel).is_file())
    assert not missing, (
        f"Stale [allow] entries in {PROSE_RULES_PATH.relative_to(REPO_ROOT)}: {missing}"
    )


@pytest.mark.parametrize(
    "qmd_path",
    _all_site_qmd_paths(),
    ids=lambda p: str(p.relative_to(REPO_ROOT)),
)
def test_math_spans_have_no_markdown_escaping(qmd_path: Path) -> None:
    """LaTeX inside $...$ and $$...$$ is plain TeX, not double-escaped Markdown."""
    _, body = _split_document(qmd_path)
    text = INLINE_CODE_RE.sub(" ", FENCED_BLOCK_RE.sub(" ", body))
    spans = [m.group(1) for m in DISPLAY_MATH_RE.finditer(text)]
    spans += [
        m.group(1) for m in INLINE_MATH_RE.finditer(DISPLAY_MATH_RE.sub(" ", text))
    ]
    rel = qmd_path.relative_to(REPO_ROOT)
    problems = [
        f"{reason}: ${span.strip()[:60]}$"
        for span in spans
        for pattern, reason in BAD_MATH_ESCAPES
        if pattern.search(span)
    ]
    assert not problems, f"{rel}: broken math markup:\n  " + "\n  ".join(problems)


@pytest.mark.parametrize(
    "qmd_path",
    _all_site_qmd_paths(),
    ids=lambda p: str(p.relative_to(REPO_ROOT)),
)
def test_filename_link_labels_match_their_target(qmd_path: Path) -> None:
    """A link whose label is a filename points at a file with exactly that name."""
    _, body = _split_document(qmd_path)
    rel = qmd_path.relative_to(REPO_ROOT)
    for match in LABELLED_LINK_RE.finditer(FENCED_BLOCK_RE.sub(" ", body)):
        label = match.group(1).strip().strip("`")
        if not FILENAME_LABEL_RE.fullmatch(label):
            continue
        target = unquote(match.group(2).strip("<>").split("#", 1)[0].split("?", 1)[0])
        target_name = target.rstrip("/").rsplit("/", 1)[-1]
        assert label == target_name, (
            f"{rel}: link label '{label}' does not match its target file "
            f"'{target_name}'"
        )


@pytest.mark.parametrize(
    "article_path",
    _article_paths(),
    ids=lambda p: str(p.relative_to(REPO_ROOT)),
)
def test_article_description_explains_why_it_matters(article_path: Path) -> None:
    """Descriptions are 1-2 real sentences, not labels, and contain no code spans."""
    meta, _ = _split_document(article_path)
    rel = article_path.relative_to(REPO_ROOT)
    description = str(meta.get("description", ""))
    word_count = len(description.split())
    assert word_count >= MIN_DESCRIPTION_WORDS, (
        f"{rel}: description has {word_count} words; write 1-2 sentences on why the "
        f"post matters (at least {MIN_DESCRIPTION_WORDS} words), not a topic label"
    )
    assert "`" not in description, (
        f"{rel}: description contains backticks, which listing cards show literally"
    )


def _document_structure(path: Path) -> dict[str, object]:
    """Summarize the language-independent structure of a Quarto document."""
    _, body = _split_document(path)
    prose = FENCED_BLOCK_RE.sub(" ", body)
    levels = [len(m.group(1)) for m in HEADING_RE.finditer(prose)]
    return {
        "code blocks": len(FENCE_OPEN_RE.findall(body)) // 2,
        "callouts": len(CALLOUT_RE.findall(body)),
        "headings per level": {
            level: levels.count(level) for level in sorted(set(levels))
        },
    }


@pytest.mark.parametrize(
    "polish_path",
    sorted((REPO_ROOT / "posts").glob("*/index-pl.qmd")),
    ids=lambda p: str(p.relative_to(REPO_ROOT)),
)
def test_bilingual_editions_share_structure(polish_path: Path) -> None:
    """A Polish edition mirrors its English original: same code, callouts, headings."""
    english_path = polish_path.with_name("index.qmd")
    english = _document_structure(english_path)
    polish = _document_structure(polish_path)
    rel = polish_path.relative_to(REPO_ROOT)
    assert polish == english, (
        f"{rel}: structure drifted from index.qmd.\n  EN: {english}\n  PL: {polish}\n"
        "Mirror the structural change in both editions."
    )


EXEC_PYTHON_CHUNK_RE = re.compile(
    r"^\s*```\{python\}.*?^\s*```\s*$",
    re.MULTILINE | re.DOTALL,
)


@pytest.mark.parametrize(
    "qmd_path",
    _all_site_qmd_paths(),
    ids=lambda p: str(p.relative_to(REPO_ROOT)),
)
def test_plotly_chunks_disable_bundled_mathjax(qmd_path: Path) -> None:
    """Executed Plotly chunks must pass include_mathjax=False to avoid MathJax clash.

    Plotly's NotebookRenderer (invoked by ``fig.show()`` and ``display(fig)``)
    hardcodes ``include_mathjax="cdn"``, injecting a synchronous MathJax 3.2.2
    ``tex-svg.min.js`` script that collides with Quarto's MathJax 4 ``tex-chtml.js``
    and breaks every LaTeX formula on the page.
    """
    _, body = _split_document(qmd_path)
    rel = qmd_path.relative_to(REPO_ROOT)
    for chunk in EXEC_PYTHON_CHUNK_RE.findall(body):
        if re.search(r"#\s*\|\s*eval:\s*false", chunk):
            continue
        if "plotly" not in chunk:
            continue
        assert "include_mathjax=False" in chunk, (
            f"{rel}: executed Plotly chunk must render via "
            "HTML(fig.to_html(full_html=False, include_plotlyjs='cdn', "
            "include_mathjax=False)) so Plotly does not inject MathJax 3.2.2 over "
            "Quarto's MathJax 4"
        )


def test_python_academy_modules_stay_in_sync() -> None:
    """Python Academy folders match _quarto.yml, teaching pages, and post-meta.html."""
    academy_root = REPO_ROOT / "teaching" / "2025-python-academy"
    disk_slugs = sorted(
        path.name
        for path in academy_root.iterdir()
        if path.is_dir() and (path / "index.qmd").is_file()
    )

    quarto_cfg = yaml.safe_load((REPO_ROOT / "_quarto.yml").read_text(encoding="utf-8"))
    sidebars = quarto_cfg["website"]["sidebar"]
    academy_sidebar = next(sb for sb in sidebars if sb.get("id") == "python-academy")
    sidebar_slugs = sorted(
        Path(item["file"]).parent.name
        for item in academy_sidebar["contents"]
        if item["file"].count("/") == 3
    )
    assert sidebar_slugs == disk_slugs, (
        "_quarto.yml python-academy sidebar drifted from teaching/2025-python-academy/"
    )

    post_meta = (REPO_ROOT / "js" / "post-meta.html").read_text(encoding="utf-8")
    js_block = re.search(r"const moduleSlugs = \[(.*?)\];", post_meta, re.DOTALL)
    assert js_block is not None, "js/post-meta.html is missing moduleSlugs array"
    js_slugs = sorted(re.findall(r'"([^"]+)"', js_block.group(1)))
    assert js_slugs == disk_slugs, (
        "js/post-meta.html moduleSlugs drifted from teaching/2025-python-academy/"
    )

    for page_rel in (
        "teaching/index.qmd",
        "teaching/2025-python-academy/index.qmd",
    ):
        page_text = (REPO_ROOT / page_rel).read_text(encoding="utf-8")
        missing = [slug for slug in disk_slugs if slug not in page_text]
        assert not missing, f"{page_rel} is missing Python Academy module(s): {missing}"
