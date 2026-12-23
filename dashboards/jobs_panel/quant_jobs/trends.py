"""Render counts from the daily snapshot archive as trend charts for Stats."""

import json
from collections.abc import Callable
from datetime import date, timedelta
from html import escape
from math import ceil, log10
from statistics import median
from typing import Literal, TypedDict

WINDOW_DAYS = 90
TOP_TILES = 8
MIN_DAYS = 2
MIN_CLOSED = 5
type Dimension = Literal["role", "location", "stage", "employer"]
DIMENSIONS: dict[Dimension, str] = {
    "role": "Role family",
    "location": "Location",
    "stage": "Career stage",
    "employer": "Employer",
}
LONG_DIMENSIONS: set[Dimension] = {"location", "employer"}


class Counts(TypedDict):
    """Listing counts for one source group on one day."""

    total: int
    added: int
    removed: int
    role: dict[str, int]
    location: dict[str, int]
    stage: dict[str, int]
    employer: dict[str, int]


class Day(TypedDict):
    """One row of history: the counts recorded on a UTC date."""

    date: str
    groups: dict[str, Counts]
    # Listings that closed since the previous snapshot: (role family, days listed).
    closed: dict[str, list[tuple[str, int]]]


def nice_max(value: int) -> int:
    """Round up to an even multiple of a fifth of the power of ten below it."""
    if value <= 1:
        return 2
    unit = max(1, 10 ** int(log10(value)) // 5)
    return ceil(value / (2 * unit)) * 2 * unit


def short_date(iso: str) -> str:
    """Format 2026-12-01 as 1 Dec."""
    day = date.fromisoformat(iso)
    return f"{day.day} {day:%b}"


def delta_text(values: list[int], dates: list[str]) -> str:
    """Describe the change against a week ago, or the first recorded day."""
    latest = date.fromisoformat(dates[-1])
    week_ago = (latest - timedelta(days=7)).isoformat()
    base = next((i for i, d in enumerate(dates) if d >= week_ago), 0)
    change = values[-1] - values[base]
    period = (
        "in 7 days" if dates[base] == week_ago else f"since {short_date(dates[base])}"
    )
    return f"{change:+d} {period}" if change else f"no change {period}"


def calendar(dates: list[str], values: list[int]) -> tuple[list[str], list[int | None]]:
    """Spread values over every calendar day; days without a snapshot are None."""
    first = date.fromisoformat(dates[0])
    span = (date.fromisoformat(dates[-1]) - first).days
    by_date = dict(zip(dates, values, strict=True))
    days = [(first + timedelta(days=i)).isoformat() for i in range(span + 1)]
    return days, [by_date.get(day) for day in days]


def path(slots: list[int | None], y: Callable[[int], float], *, area: bool) -> str:
    """Draw runs of consecutive days, leaving gaps where a snapshot is missing."""
    last = len(slots) - 1
    runs: list[list[tuple[float, float]]] = [[]]
    for i, value in enumerate(slots):
        if value is None:
            runs.append([])
        else:
            runs[-1].append((i / last * 100 if last else 50, y(value)))
    parts: list[str] = []
    for run in filter(None, runs):
        line = " L ".join(f"{x:.2f},{v:.2f}" for x, v in run)
        if area:
            parts.append(f"M {run[0][0]:.2f},100 L {line} L {run[-1][0]:.2f},100 Z")
        else:
            parts.append(f"M {line}")
    return " ".join(parts)


def plot(values: list[int], dates: list[str], kind: str, label: str) -> str:
    """Render one plot over calendar days: a line with an area wash, or columns."""
    top = nice_max(max(values))
    grid = "".join(
        f'<span class="quant-grid" style="top: {100 - level / top * 100:.2f}%">'
        f"<span>{level}</span></span>"
        for level in (top, top // 2, 0)
    )
    days, slots = calendar(dates, values)

    def y(value: int) -> float:
        return 100 - value / top * 100

    if kind == "line":
        last = len(slots) - 1
        marks = (
            '<svg viewBox="0 0 100 100" preserveAspectRatio="none" aria-hidden="true">'
            f'<path class="quant-area" d="{path(slots, y, area=True)}"/>'
            f'<path class="quant-line" d="{path(slots, y, area=False)}" '
            'vector-effect="non-scaling-stroke"/></svg>'
            f'<span class="quant-dot" style="left: {100 if last else 50}%; '
            f'top: {y(values[-1]):.2f}%"></span>'
        )
    else:
        marks = (
            '<div class="quant-bars">'
            + "".join(
                f'<span style="height: {(v or 0) / top * 100:.2f}%"></span>'
                for v in slots
            )
            + "</div>"
        )
    summary = f"{label}: {values[-1]} on {dates[-1]}, {delta_text(values, dates)}"
    return (
        f'<div class="quant-plot" data-kind="{kind}" data-label="{escape(label)}" '
        f"data-dates='{json.dumps(days)}' data-values='{json.dumps(slots)}' "
        f'tabindex="0" role="img" aria-label="{escape(summary)}">{grid}{marks}'
        '<span class="quant-cross" hidden></span>'
        '<span class="quant-tip" hidden></span></div>'
        f'<div class="quant-axis"><span>{short_date(days[0])}</span>'
        f"<span>{short_date(days[-1])}</span></div>"
    )


def week_total(values: list[int], dates: list[str]) -> str:
    """Sum the last seven recorded days."""
    latest = date.fromisoformat(dates[-1])
    week_ago = (latest - timedelta(days=7)).isoformat()
    total = sum(v for v, d in zip(values, dates, strict=True) if d > week_ago)
    return f"{total} in the last 7 days"


def headline(
    title: str, values: list[int], dates: list[str], kind: str, note: str
) -> str:
    """Render a chart card with the latest value and a one-line summary."""
    return (
        f'<section class="quant-chart quant-trend"><div class="quant-trend-head">'
        f"<h2>{title}</h2><p><strong>{values[-1]}</strong> "
        f"<span>{note}</span></p></div>"
        f"{plot(values, dates, kind, title)}</section>"
    )


def sparkline(values: list[int], dates: list[str]) -> str:
    """Render a small line over calendar days, scaled to the category's range."""
    low, high = min(values), max(values)
    _, slots = calendar(dates, values)

    def y(value: int) -> float:
        return 50 if high == low else 90 - (value - low) / (high - low) * 80

    return (
        '<svg viewBox="0 0 100 100" preserveAspectRatio="none" aria-hidden="true">'
        f'<path d="{path(slots, y, area=False)}" '
        'vector-effect="non-scaling-stroke"/></svg>'
    )


def small_multiples(days: list[Day], group: str, dimension: Dimension) -> str:
    """Render one tile per category with its count, weekly change, and sparkline."""
    dates = [day["date"] for day in days]
    names = {name for day in days for name in day["groups"][group][dimension]}
    series = {
        name: [day["groups"][group][dimension].get(name, 0) for day in days]
        for name in names
    }
    ranked = sorted(series, key=lambda name: (-series[name][-1], name.casefold()))
    if dimension in LONG_DIMENSIONS:
        ranked = ranked[:TOP_TILES]
    tiles = "".join(
        f'<li><span class="quant-spark-name">{escape(name)}</span>'
        f'<span class="quant-spark-delta">{delta_text(series[name], dates)}</span>'
        f"<strong>{series[name][-1]}</strong>"
        f"{sparkline(series[name], dates)}</li>"
        for name in ranked
    )
    note = f" · top {TOP_TILES}" if dimension in LONG_DIMENSIONS else ""
    return (
        f'<section class="quant-chart quant-multiples"><h2>{DIMENSIONS[dimension]}'
        f'<span class="quant-chart-sub">{note}</span></h2>'
        f'<ul class="quant-sparks">{tiles}</ul></section>'
    )


def lifetimes(days: list[Day], group: str) -> str:
    """Render the median time listings stayed on their boards, once enough closed."""
    closed = [item for day in days for item in day["closed"].get(group, [])]
    if len(closed) < MIN_CLOSED:
        return (
            '<p class="quant-chart-note">Median time on the board appears once '
            f"{MIN_CLOSED} listings have closed ({len(closed)} so far).</p>"
        )
    by_role: dict[str, list[int]] = {}
    for role, lived in closed:
        by_role.setdefault(role, []).append(lived)
    rows = "".join(
        f'<tr><th scope="row">{escape(role)}</th><td>{median(spans):g}</td>'
        f"<td>{len(spans)}</td></tr>"
        for role, spans in sorted(by_role.items(), key=lambda item: -len(item[1]))
    )
    everyone = median(lived for _, lived in closed)
    return (
        '<section class="quant-chart quant-lifetimes"><h2>Time on the board'
        f'<span class="quant-chart-sub"> · median {everyone:g} days</span></h2>'
        '<table class="quant-trend-data"><thead><tr><th scope="col">Role family</th>'
        '<th scope="col">Median days</th><th scope="col">Closed</th></tr></thead>'
        f"<tbody>{rows}</tbody></table>"
        '<p class="quant-chart-note">Closed listings first seen after tracking '
        "began, counted when a refresh no longer finds them.</p></section>"
    )


def trends(history: list[Day], group: str) -> str:
    """Render the trend section for one source group, or a note while it builds."""
    days = [day for day in history if group in day["groups"]]
    if days:
        latest = date.fromisoformat(days[-1]["date"])
        start = (latest - timedelta(days=WINDOW_DAYS - 1)).isoformat()
        days = [day for day in days if day["date"] >= start]
    if len(days) < MIN_DAYS:
        began = f" History began on {short_date(days[0]['date'])}." if days else ""
        return (
            '<div class="quant-trends"><p class="quant-chart-note">Trends appear '
            f"after the second daily refresh.{began}</p></div>"
        )
    dates = [day["date"] for day in days]
    totals = [day["groups"][group]["total"] for day in days]
    added = [day["groups"][group]["added"] for day in days]
    open_roles = headline(
        "Open roles", totals, dates, "line", delta_text(totals, dates)
    )
    removed = [day["groups"][group]["removed"] for day in days]
    closed_chart = headline(
        "Listings closed per day", removed, dates, "columns", week_total(removed, dates)
    )
    added_chart = headline(
        "Listings added per day", added, dates, "columns", week_total(added, dates)
    )
    rows = "".join(
        f'<tr><th scope="row">{d}</th><td>{t}</td><td>{a}</td><td>{r}</td></tr>'
        for d, t, a, r in reversed(
            list(zip(dates, totals, added, removed, strict=True))
        )
    )
    return (
        '<div class="quant-trends">'
        f'<p class="quant-graph-count">Trends over <strong>{len(days)}</strong> daily '
        "snapshots</p>"
        '<div class="quant-trend-charts">'
        f"{open_roles}{added_chart}{closed_chart}"
        "</div>"
        '<div class="quant-charts">'
        + "".join(small_multiples(days, group, dimension) for dimension in DIMENSIONS)
        + f"</div>{lifetimes(days, group)}"
        '<details class="quant-trend-table"><summary>Daily numbers</summary>'
        '<table class="quant-trend-data"><thead><tr><th scope="col">Date</th>'
        '<th scope="col">Open roles</th><th scope="col">Added</th>'
        '<th scope="col">Closed</th></tr></thead>'
        f"<tbody>{rows}</tbody></table></details>"
        '<h2 class="quant-section-title">Today</h2></div>'
    )
