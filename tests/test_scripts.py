"""Offline unit tests for repository CLI tools in scripts/ and assets/logo/."""

from __future__ import annotations

import asyncio
import importlib.util
import json
import re
import sys
import tomllib
from pathlib import Path

from PIL import Image
from poethepoet.config import PoeConfig
from typer.testing import CliRunner

from assets.logo import generate_logos
from scripts import build_post_nav, optimize_image, render_changed, render_post_pdf

REPO_ROOT = Path(__file__).resolve().parents[1]
runner = CliRunner()
ANSI_RE = re.compile(r"\x1b\[[0-9;]*m")


def test_find_post_entrypoint_discovers_nested_python_academy_and_posts() -> None:
    """find_post_entrypoint resolves both top-level posts and nested lessons."""
    lesson = render_post_pdf.find_post_entrypoint("python-academy-fibonacci", REPO_ROOT)
    assert lesson == (
        REPO_ROOT
        / "teaching"
        / "2025-python-academy"
        / "25-10-12-python-academy-fibonacci"
        / "index.qmd"
    )

    post = render_post_pdf.find_post_entrypoint("oom-python", REPO_ROOT)
    assert post == REPO_ROOT / "posts" / "26-07-02-oom-python" / "index.qmd"


def test_locate_and_clean_pdf_artifacts_respect_custom_qmd_stem(tmp_path: Path) -> None:
    """Non-index .qmd files (such as index-pl.qmd) locate and clean stem-named files."""
    post_dir = tmp_path / "posts" / "25-03-22-sample"
    post_dir.mkdir(parents=True)
    pl_qmd = post_dir / "index-pl.qmd"
    pl_qmd.write_text("---\ntitle: Sample\n---\n", encoding="utf-8")

    site_pdf = tmp_path / "_site" / "posts" / "25-03-22-sample" / "index-pl.pdf"
    site_pdf.parent.mkdir(parents=True)
    site_pdf.write_bytes(b"%PDF-1.4")

    (post_dir / "index-pl_files").mkdir()
    (post_dir / "index-pl.typ").write_text("// typst", encoding="utf-8")
    (post_dir / "index.typ").write_text("// keep sibling", encoding="utf-8")

    located = render_post_pdf._locate_rendered_pdf(tmp_path, pl_qmd)
    assert located == site_pdf

    render_post_pdf._clean_render_artifacts(pl_qmd)
    assert not (post_dir / "index-pl_files").exists()
    assert not (post_dir / "index-pl.typ").exists()
    assert (post_dir / "index.typ").is_file()


def test_optimize_image_processes_webp_and_resizes_cover(tmp_path: Path) -> None:
    """optimize_image collects .webp files in directories and resizes with --cover."""
    src_webp = tmp_path / "oversized.webp"
    Image.new("RGB", (1400, 1000), color=(26, 27, 38)).save(src_webp, format="WEBP")

    result = runner.invoke(
        optimize_image.app,
        [str(tmp_path), "--cover"],
    )
    assert result.exit_code == 0
    with Image.open(src_webp) as resized:
        assert resized.size == (900, 600)


def test_optimize_image_exits_nonzero_on_corrupt_file(tmp_path: Path) -> None:
    """Corrupt image inputs fail loudly with exit code 1 instead of succeeding."""
    bad = tmp_path / "corrupt.png"
    bad.write_bytes(b"not-an-image")

    result = runner.invoke(optimize_image.app, [str(bad)])
    assert result.exit_code == 1


def test_generate_logos_cli_help_and_output(tmp_path: Path) -> None:
    """generate_logos uses Typer cleanly and writes valid WebP outputs."""
    help_res = runner.invoke(generate_logos.app, ["--help"])
    assert help_res.exit_code == 0
    # CI forces Rich colors, which split option names with ANSI codes.
    assert "--font-size" in ANSI_RE.sub("", help_res.stdout)

    out_logo = tmp_path / "logo.webp"
    generate_logos.generate_logo(
        logo_text=generate_logos.ASCII_BW,
        font_size=24,
        output_path=str(out_logo),
    )
    assert out_logo.is_file()
    with Image.open(out_logo) as img:
        assert img.format == "WEBP"


def test_select_renderable_maps_changes_to_published_pages(tmp_path: Path) -> None:
    """Changed pages render; co-located data re-renders its folder; drafts skip."""
    (tmp_path / "index.qmd").write_text("---\n---\n", encoding="utf-8")
    (tmp_path / "404.qmd").write_text("---\n---\n", encoding="utf-8")
    post = tmp_path / "posts" / "26-01-01-demo"
    post.mkdir(parents=True)
    (post / "index.qmd").write_text("---\n---\n", encoding="utf-8")
    (post / "index-pl.qmd").write_text("---\n---\n", encoding="utf-8")
    (post / "data.json").write_text("{}", encoding="utf-8")
    lesson = tmp_path / "teaching" / "course" / "lesson"
    lesson.mkdir(parents=True)
    (lesson / "index.qmd").write_text("---\n---\n", encoding="utf-8")
    (tmp_path / "_drafts").mkdir()
    (tmp_path / "_drafts" / "draft.qmd").write_text("---\n---\n", encoding="utf-8")

    selected = render_changed.select_renderable(
        [
            "index.qmd",
            "404.qmd",
            "posts/26-01-01-demo/data.json",
            "teaching/course/lesson/index.qmd",
            "_drafts/draft.qmd",
            "posts/26-01-01-demo/deleted.qmd",
            "scripts/tool.py",
        ],
        tmp_path,
    )

    assert selected == [
        Path("404.qmd"),
        Path("index.qmd"),
        Path("posts/26-01-01-demo/index-pl.qmd"),
        Path("posts/26-01-01-demo/index.qmd"),
        Path("teaching/course/lesson/index.qmd"),
    ]


def test_poe_discovers_all_subfolder_task_files() -> None:
    """Every poe_tasks.toml is included in pyproject.toml and loaded by Poe."""
    ignored_roots = {".venv", ".venv-omarchy", "_site", "_freeze", ".temp"}
    task_files = {
        path.relative_to(REPO_ROOT).as_posix()
        for path in REPO_ROOT.rglob("poe_tasks.toml")
        if path.relative_to(REPO_ROOT).parts[0] not in ignored_roots
    }

    pyproject = tomllib.loads(
        (REPO_ROOT / "pyproject.toml").read_text(encoding="utf-8")
    )
    includes = pyproject["tool"]["poe"]["include"]
    included_paths = {
        entry["path"] if isinstance(entry, dict) else entry for entry in includes
    }
    assert task_files <= included_paths

    config = PoeConfig()
    asyncio.run(config.load(REPO_ROOT))
    names = set(config.task_names)
    assert {
        "code-quality",
        "build-jobs-panel",
        "refresh-jobs",
        "render-changed",
        "check-skills",
        "test",
    } <= names


def test_build_post_nav_extracts_ordered_entries(tmp_path: Path) -> None:
    """build_post_nav reads listings.json and extracts post metadata cleanly."""
    post_dir = tmp_path / "posts" / "26-10-01-demo"
    post_dir.mkdir(parents=True)
    (post_dir / "index.html").write_text(
        "<html><head>"
        '<meta name="dcterms.date" content="2026-10-01" />'
        "<title>Demo Post \u2013 bwrob.dev</title>"
        "</head><body>"
        '<h1 class="title">Demo Post</h1>'
        '<div class="quarto-category">Dev Env</div>'
        "</body></html>",
        encoding="utf-8",
    )
    academy_dir = tmp_path / "teaching" / "2025-python-academy" / "25-10-12-demo-lesson"
    academy_dir.mkdir(parents=True)
    (academy_dir / "index.html").write_text(
        "<html><head>"
        '<meta name="dcterms.date" content="2025-10-12" />'
        "</head><body>"
        '<h1 class="title">Lesson One</h1>'
        '<div class="quarto-category">Python Academy</div>'
        "</body></html>",
        encoding="utf-8",
    )
    listings = [
        {
            "listing": "/index.html",
            "items": [
                "/posts/26-10-01-demo/index.html",
                "/teaching/2025-python-academy/25-10-12-demo-lesson/index.html",
            ],
        }
    ]
    (tmp_path / "listings.json").write_text(json.dumps(listings), encoding="utf-8")

    entries = build_post_nav.build_nav_entries(tmp_path)
    assert entries == [
        {
            "href": "/posts/26-10-01-demo/index.html",
            "title": "Demo Post",
            "date": "2026-10-01",
            "category": "Dev Env",
            "reading_time": "1 min read",
            "kind": "post",
        },
        {
            "href": "/teaching/2025-python-academy/25-10-12-demo-lesson/index.html",
            "title": "Lesson One",
            "date": "2025-10-12",
            "category": "Python Academy",
            "reading_time": "1 min read",
            "kind": "academy",
        },
    ]


def test_render_post_pdf_respects_code_line_numbers_false(tmp_path: Path) -> None:
    """Cheatsheets setting code-line-numbers: false are not overridden by -M."""
    cheatsheet = tmp_path / "cheatsheet.qmd"
    cheatsheet.write_text(
        "---\ntitle: Sheet\ncode-line-numbers: false\n---\n",
        encoding="utf-8",
    )
    normal = tmp_path / "normal.qmd"
    normal.write_text("---\ntitle: Normal\n---\n", encoding="utf-8")

    assert render_post_pdf._uses_code_line_numbers(cheatsheet) is False
    assert render_post_pdf._uses_code_line_numbers(normal) is True

    sheet_cmd = render_post_pdf._build_quarto_cmd(
        "quarto",
        Path("cheatsheet.qmd"),
        toc=False,
        toc_depth=None,
        code_line_numbers=False,
    )
    normal_cmd = render_post_pdf._build_quarto_cmd(
        "quarto",
        Path("normal.qmd"),
        toc=False,
        toc_depth=None,
        code_line_numbers=True,
    )
    assert "code-line-numbers:true" not in sheet_cmd
    assert "code-line-numbers:true" in normal_cmd


def test_scaffold_creates_88col_stub_and_promotes_staged_draft(tmp_path: Path) -> None:
    """scaffold.py emits <=88-col stubs and promotes _drafts/xx-xx-xx-<slug>/ dirs."""
    scaffold_path = (
        REPO_ROOT
        / ".agents"
        / "skills"
        / "create-post-stub"
        / "scripts"
        / "scaffold.py"
    )
    spec = importlib.util.spec_from_file_location("scaffold_cli", scaffold_path)
    assert spec is not None
    assert spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    sys.modules["scaffold_cli"] = mod
    spec.loader.exec_module(mod)

    target_rel = tmp_path / "stub_out"
    res = runner.invoke(
        mod.app,
        [
            "--slug",
            "demo-stub",
            "--title",
            "Demo Stub Post",
            "--category",
            "Dev Env",
            "--date",
            "2026-12-23",
            "--target-dir",
            str(target_rel),
        ],
    )
    assert res.exit_code == 0, res.output
    stub_qmd = target_rel / "26-12-23-demo-stub" / "index.qmd"
    assert stub_qmd.is_file()
    stub_body = stub_qmd.read_text(encoding="utf-8").split("---", 2)[2]
    for line in stub_body.splitlines():
        if not line.startswith("!["):
            assert len(line) <= 88, f"Stub line exceeds 88 cols: {line!r}"

    staged_dir = tmp_path / "xx-xx-xx-staged-topic"
    staged_dir.mkdir(parents=True)
    (staged_dir / "index.qmd").write_text(
        '---\ntitle: "Staged"\ndate: "2026-01-01"\ndate-modified: "2026-01-01"\n---\n',
        encoding="utf-8",
    )
    (staged_dir / "cover.webp").write_bytes(b"WEBP")

    promo_target = tmp_path / "promoted_out"
    promo_res = runner.invoke(
        mod.app,
        [
            "--from-drafts",
            str(staged_dir),
            "--date",
            "2026-12-23",
            "--target-dir",
            str(promo_target),
        ],
    )
    assert promo_res.exit_code == 0, promo_res.output
    promoted_qmd = promo_target / "26-12-23-staged-topic" / "index.qmd"
    assert promoted_qmd.is_file()
    promoted_text = promoted_qmd.read_text(encoding="utf-8")
    assert 'date: "2026-12-23"' in promoted_text
    assert 'date-modified: "2026-12-23"' in promoted_text
