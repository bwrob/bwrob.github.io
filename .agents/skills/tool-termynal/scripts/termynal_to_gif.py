# ruff: noqa: INP001
r"""Export a rendered Quarto Termynal widget as an animated GIF.

Run with Playwright available via uv:

    uv run --with playwright==1.65.2 python \
        .agents/skills/tool-termynal/scripts/termynal_to_gif.py \
        posts/26-07-02-oom-python/index.html \
        --output assets/gif/memray-oom-termynal.gif
"""

from __future__ import annotations

import dataclasses
import functools
import http.server
import shutil
import socketserver
import subprocess
import tempfile
import threading
import time
from enum import StrEnum
from pathlib import Path
from typing import Annotated

import typer
from playwright.sync_api import sync_playwright

app = typer.Typer(
    add_completion=False,
    help="Capture a rendered Termynal widget from _site/ as an animated GIF.",
)

SAMPLE_INTERVAL_S = 0.04


class Theme(StrEnum):
    """Supported Quarto color themes for GIF capture."""

    DARK = "dark"
    LIGHT = "light"


@dataclasses.dataclass(frozen=True)
class CaptureConfig:
    """Parameters controlling headless browser capture."""

    url: str
    index: int
    theme: Theme
    padding: int
    scale: float
    hold_ms: int
    timeout: float


class _QuietHandler(http.server.SimpleHTTPRequestHandler):
    def log_message(
        self,
        format: str,  # noqa: A002, ARG002
        *args: object,  # noqa: ARG002
    ) -> None:
        return


def _start_server(directory: Path) -> tuple[socketserver.TCPServer, int]:
    handler = functools.partial(_QuietHandler, directory=str(directory))
    server = socketserver.TCPServer(("127.0.0.1", 0), handler)
    port = server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    return server, port


def _resolve_page_path(page: str, site_dir: Path) -> str:
    cleaned = page.lstrip("/")
    if cleaned.endswith(".qmd"):
        cleaned = f"{cleaned[:-4]}.html"
    candidate = site_dir / cleaned
    if candidate.is_dir():
        candidate = candidate / "index.html"
        cleaned = f"{cleaned.rstrip('/')}/index.html"
    if not candidate.exists():
        msg = (
            f"Rendered page not found: {candidate}\n"
            "Render the page first with `uv run quarto render <path>.qmd`."
        )
        raise typer.BadParameter(msg)
    return f"/{cleaned}"


def _record_frame(
    frames: list[tuple[Path, int]],
    tmp_dir: Path,
    img_bytes: bytes,
    elapsed_ms: int,
    default_ms: int = 40,
) -> None:
    if frames:
        frames[-1] = (frames[-1][0], max(20, elapsed_ms))
    frame_path = tmp_dir / f"frame_{len(frames):04d}.png"
    frame_path.write_bytes(img_bytes)
    frames.append((frame_path, default_ms))


def _capture_frames(config: CaptureConfig, tmp_dir: Path) -> list[tuple[Path, int]]:
    frames: list[tuple[Path, int]] = []

    with sync_playwright() as playwright:
        browser = playwright.chromium.launch()
        context = browser.new_context(
            viewport={"width": 1100, "height": 900},
            device_scale_factor=config.scale,
            color_scheme=config.theme.value,
        )
        tab = context.new_page()
        tab.goto(config.url, wait_until="networkidle")

        tab.evaluate(
            """(wantDark) => {
                const isDark = document.body.classList.contains('quarto-dark');
                if (window.quartoToggleColorScheme && isDark !== wantDark) {
                    window.quartoToggleColorScheme();
                }
            }""",
            config.theme is Theme.DARK,
        )
        tab.evaluate("() => document.fonts.ready")
        tab.add_style_tag(
            content=(
                ".termy button[data-terminal-control] { "
                "opacity: 0 !important; pointer-events: none !important; }"
            )
        )

        widgets = tab.locator(".termy[data-termynal]")
        count = widgets.count()
        if config.index >= count:
            msg = f"Widget index {config.index} out of range (found {count})."
            raise typer.BadParameter(msg)

        locator = widgets.nth(config.index)
        locator.scroll_into_view_if_needed()
        box = locator.bounding_box()
        if box is None:
            msg = "Could not measure Termynal bounding box."
            raise RuntimeError(msg)

        clip = {
            "x": max(0.0, box["x"] - config.padding),
            "y": max(0.0, box["y"] - config.padding),
            "width": box["width"] + 2 * config.padding,
            "height": box["height"] + 2 * config.padding,
        }

        prev_bytes: bytes | None = None
        last_change_t = start_t = time.monotonic()

        while True:
            now = time.monotonic()
            img_bytes = tab.screenshot(clip=clip, type="png")
            if prev_bytes is None or img_bytes != prev_bytes:
                _record_frame(
                    frames, tmp_dir, img_bytes, int((now - last_change_t) * 1000)
                )
                prev_bytes = img_bytes
                last_change_t = now

            is_done = locator.evaluate(
                """(el) => Array.from(
                    el.querySelectorAll('button[data-terminal-control]')
                ).some((b) => (b.textContent || '').includes('restart'))"""
            )
            if is_done:
                final_bytes = tab.screenshot(clip=clip, type="png")
                if final_bytes != prev_bytes:
                    elapsed = int((time.monotonic() - last_change_t) * 1000)
                    _record_frame(frames, tmp_dir, final_bytes, elapsed, config.hold_ms)
                else:
                    frames[-1] = (frames[-1][0], config.hold_ms)
                break

            if now - start_t > config.timeout:
                msg = f"Termynal animation did not finish within {config.timeout:.0f}s"
                raise TimeoutError(msg)
            time.sleep(SAMPLE_INTERVAL_S)

        browser.close()

    return frames


def _encode_gif(frames: list[tuple[Path, int]], output: Path, tmp_dir: Path) -> None:
    ffmpeg = shutil.which("ffmpeg")
    if ffmpeg is None:
        msg = "ffmpeg executable not found on PATH."
        raise FileNotFoundError(msg)

    concat_file = tmp_dir / "frames.txt"
    lines: list[str] = []
    for frame_path, duration_ms in frames:
        lines.append(f"file '{frame_path}'")
        lines.append(f"duration {duration_ms / 1000.0:.4f}")
    # ffmpeg concat demuxer requires repeating the final file without duration.
    lines.append(f"file '{frames[-1][0]}'")
    concat_file.write_text("\n".join(lines) + "\n", encoding="utf-8")

    palette_path = tmp_dir / "palette.png"
    subprocess.run(  # noqa: S603
        [
            ffmpeg,
            "-y",
            "-f",
            "concat",
            "-safe",
            "0",
            "-i",
            str(concat_file),
            "-vf",
            "palettegen=max_colors=128:stats_mode=diff",
            str(palette_path),
        ],
        check=True,
        capture_output=True,
    )
    subprocess.run(  # noqa: S603
        [
            ffmpeg,
            "-y",
            "-f",
            "concat",
            "-safe",
            "0",
            "-i",
            str(concat_file),
            "-i",
            str(palette_path),
            "-lavfi",
            "paletteuse=dither=none:diff_mode=rectangle",
            "-loop",
            "0",
            str(output),
        ],
        check=True,
        capture_output=True,
    )


@app.command()
def main(  # noqa: PLR0913
    page: Annotated[
        str,
        typer.Argument(
            help="Page path under _site/ (e.g. posts/26-07-02-oom-python/index.html).",
        ),
    ],
    *,
    output: Annotated[
        Path,
        typer.Option(
            "--output",
            "-o",
            help="Destination .gif file path (store repo GIFs under assets/gif/).",
        ),
    ],
    index: Annotated[
        int,
        typer.Option(
            "--index",
            "-i",
            min=0,
            help="0-based index of the Termynal widget on the page.",
        ),
    ] = 0,
    theme: Annotated[
        Theme,
        typer.Option("--theme", help="Quarto color theme for the capture."),
    ] = Theme.DARK,
    site_dir: Annotated[
        Path,
        typer.Option("--site-dir", help="Rendered Quarto output directory."),
    ] = Path("_site"),
    padding: Annotated[
        int,
        typer.Option("--padding", min=0, help="Margin around widget in CSS pixels."),
    ] = 16,
    scale: Annotated[
        float,
        typer.Option("--scale", min=1.0, max=3.0, help="Device pixel ratio."),
    ] = 2.0,
    hold_ms: Annotated[
        int,
        typer.Option(
            "--hold-ms",
            min=0,
            help="Duration (ms) to hold the final frame before looping.",
        ),
    ] = 2500,
    timeout: Annotated[
        float,
        typer.Option(
            "--timeout",
            min=1.0,
            help="Maximum seconds to wait for the Termynal animation to finish.",
        ),
    ] = 30.0,
) -> None:
    """Capture a Termynal widget from a rendered Quarto HTML page as a GIF."""
    resolved_site = site_dir.resolve()
    page_url_path = _resolve_page_path(page, resolved_site)
    output_path = output.resolve()
    output_path.parent.mkdir(parents=True, exist_ok=True)

    server, port = _start_server(resolved_site)
    config = CaptureConfig(
        url=f"http://127.0.0.1:{port}{page_url_path}",
        index=index,
        theme=theme,
        padding=padding,
        scale=scale,
        hold_ms=hold_ms,
        timeout=timeout,
    )

    try:
        with tempfile.TemporaryDirectory(prefix="termynal_gif_") as tmp:
            tmp_dir = Path(tmp)
            frames = _capture_frames(config, tmp_dir)
            _encode_gif(frames, output_path, tmp_dir)
    finally:
        server.shutdown()

    size_kb = output_path.stat().st_size / 1024
    typer.echo(f"Saved {output_path} ({len(frames)} unique frames, {size_kb:.1f} KB)")


if __name__ == "__main__":
    app()
