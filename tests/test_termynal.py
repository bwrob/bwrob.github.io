"""Tests for the local Quarto Termynal Lua filter extension."""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
FILTER = ROOT / "_extensions" / "termynal" / "termynal.lua"
QUARTO = shutil.which("quarto")

pytestmark = pytest.mark.skipif(
    QUARTO is None,
    reason="quarto CLI is not installed in this environment",
)


def _render(markdown: str, *, to_format: str = "html") -> str:
    assert QUARTO is not None
    result = subprocess.run(  # noqa: S603
        [
            QUARTO,
            "pandoc",
            "--from",
            "markdown",
            "--to",
            to_format,
            "--lua-filter",
            str(FILTER),
        ],
        input=markdown,
        encoding="utf-8",
        capture_output=True,
        check=True,
    )
    return result.stdout


def test_comment_marker_with_prompts_comment_progress_and_output() -> None:
    """Comment marker converts fenced code block into Termynal HTML."""
    md = (
        '<!-- termynal: {title: "python", prompt_literal_start: ["$", ">>>"]} -->\n\n'
        "```console\n"
        "$ uv run python\n"
        "# Start REPL\n"
        ">>> 2 + 2\n"
        "---> 100%\n"
        "<b>4</b>\n"
        "```\n"
    )
    html = _render(md)
    assert 'class="termy" data-termynal data-ty-macos data-ty-title="python"' in html
    assert '<span data-ty="input" data-ty-prompt="$">uv run python</span>' in html
    assert '<span class="termynal-comment" data-ty># Start REPL</span>' in html
    assert '<span data-ty="input" data-ty-prompt="&gt;&gt;&gt;">2 + 2</span>' in html
    assert '<span data-ty="progress" data-ty-progressPercent="100"></span>' in html
    assert "<span data-ty><b>4</b></span>" in html


def test_quarto_class_syntax_and_multiline_input() -> None:
    r"""Quarto `.termynal` class supports attributes and multiline `\\` commands."""
    md = (
        '```{.console .termynal title="zsh" buttons="windows" type-delay="40"}\n'
        "$ echo hello \\\n"
        "  world\n"
        "hello world\n"
        "```\n"
    )
    html = _render(md)
    assert 'data-ty-windows data-ty-title="zsh" data-ty-typeDelay="40"' in html
    assert (
        '<span data-ty="input" data-ty-prompt="$">echo hello \\\n  world</span>' in html
    )
    assert "<span data-ty>hello world</span>" in html


def test_non_html_format_preserves_code_block() -> None:
    """Non-HTML targets (such as LaTeX/PDF) leave the code block untouched."""
    md = "<!-- termynal -->\n\n```console\n$ echo hi\nhi\n```\n"
    latex = _render(md, to_format="latex")
    assert "data-termynal" not in latex
    assert "$ echo hi" in latex


def test_output_escapes_angle_brackets_while_keeping_safe_inline_tags() -> None:
    """Python reprs like `<class 'int'>` and `&` stay visible alongside `<b>` tags."""
    md = (
        '```{.console .termynal prompt=">>>"}\n'
        ">>> type(42)\n"
        "<class 'int'>\n"
        "a < b && c > d\n"
        "<script>alert(1)</script>\n"
        "<b>ok</b> <code>done</code>\n"
        "```\n"
    )
    html = _render(md)
    assert "<span data-ty>&lt;class 'int'&gt;</span>" in html
    assert "<span data-ty>a &lt; b &amp;&amp; c &gt; d</span>" in html
    assert "<span data-ty>&lt;script&gt;alert(1)&lt;/script&gt;</span>" in html
    assert "<span data-ty><b>ok</b> <code>done</code></span>" in html
