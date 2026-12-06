"""Offline tests for the Quant Jobs Watch fetch and refresh logic."""

import threading
import time
from email.message import Message
from io import BytesIO
from typing import Self
from urllib.error import HTTPError

import pytest

from scripts.quant_jobs import adapters, refresh
from scripts.quant_jobs.models import Job, Source


def _job(url: str, title: str = "Software Engineer", category: str = "") -> Job:
    return Job(
        title=title,
        employer="Example",
        location="Warszawa",
        category=category,
        updated="",
        url=url,
    )


def _source(jobs: list[Job], *, checked: str = "", stale: bool = False) -> Source:
    return Source(jobs=jobs, checked=checked, stale=stale)


@pytest.fixture(autouse=True)
def no_sleep(monkeypatch: pytest.MonkeyPatch) -> list[float]:
    """Record waits instead of sleeping, and start each test with no pacing."""
    waits: list[float] = []
    monkeypatch.setattr(adapters.time, "sleep", waits.append)
    adapters._next_start.clear()
    return waits


def test_pace_spaces_requests_per_key(no_sleep: list[float]) -> None:
    """Requests that share a key wait in turn; another key does not wait."""
    for _ in range(3):
        adapters._pace("a", 2.0)
    adapters._pace("b", 2.0)
    assert [round(wait) for wait in no_sleep] == [0, 2, 4, 0]


def test_workday_clusters_are_paced_separately() -> None:
    """Tenants on one Workday cluster share a slot; other clusters do not."""
    adapters._workday_pace("https://one.wd3.myworkdayjobs.com/x")
    adapters._workday_pace("https://two.wd3.myworkdayjobs.com/x")
    adapters._workday_pace("https://three.wd1.myworkdayjobs.com/x")
    assert set(adapters._next_start) == {"workday:wd3", "workday:wd1"}


def test_pace_is_thread_safe() -> None:
    """Concurrent callers each get their own slot."""
    threads = [
        threading.Thread(target=adapters._pace, args=("k", 1.0)) for _ in range(8)
    ]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert adapters._next_start["k"] >= time.monotonic() + 6


class _Response(BytesIO):
    def __enter__(self) -> Self:
        return self

    def __exit__(self, *_: object) -> None:
        self.close()


def _http_error(code: int, retry_after: str | None = None) -> HTTPError:
    headers = Message()
    if retry_after:
        headers["Retry-After"] = retry_after
    return HTTPError("https://example.com", code, "error", headers, None)


def test_get_retries_rate_limits(
    monkeypatch: pytest.MonkeyPatch, no_sleep: list[float]
) -> None:
    """A 429 is retried, honouring Retry-After, until the page loads."""
    replies: list[HTTPError | _Response] = [
        _http_error(429, "30"),
        _http_error(503),
        _Response(b"ok"),
    ]

    def fake_urlopen(*_: object, **__: object) -> _Response:
        reply = replies.pop(0)
        if isinstance(reply, HTTPError):
            raise reply
        return reply

    monkeypatch.setattr(adapters, "urlopen", fake_urlopen)
    assert adapters._get("https://example.com") == "ok"
    assert no_sleep[0] >= 30
    assert adapters.RETRY_DELAYS[1] <= no_sleep[1]


def test_get_gives_up_and_does_not_retry_forbidden(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A 403 is final, and a 429 is raised once the retries run out."""
    calls: list[int] = []

    def forbidden(*_: object, **__: object) -> _Response:
        calls.append(403)
        raise _http_error(403)

    monkeypatch.setattr(adapters, "urlopen", forbidden)
    with pytest.raises(HTTPError):
        adapters._get("https://example.com")
    assert calls == [403]

    def limited(*_: object, **__: object) -> _Response:
        calls.append(429)
        raise _http_error(429)

    monkeypatch.setattr(adapters, "urlopen", limited)
    with pytest.raises(HTTPError):
        adapters._get("https://example.com")
    assert calls.count(429) == len(adapters.RETRY_DELAYS) + 1


def test_unreadable_description_marks_listing_unchecked() -> None:
    """A failed description fetch keeps the listing, flagged for the refresh."""

    def unreadable(_: str) -> str:
        msg = "429"
        raise OSError(msg)

    jobs = adapters._classify_postings([_job("u1")], unreadable)
    assert jobs["u1"].get("unchecked") is True


def test_unchecked_listing_keeps_its_last_category() -> None:
    """A known listing keeps its category; a new one waits for the next run."""
    known = _job("u1", category="Quant Dev")
    known["weak"] = True
    fresh = [_job("u1"), _job("u2")]
    for job in fresh:
        job["unchecked"] = True
    kept = refresh._resolve_unchecked("Example", fresh, _source([known]))
    assert kept == [{**_job("u1", category="Quant Dev"), "weak": True}]


def test_ci_blocked_source_raises_no_stale_alert() -> None:
    """A board known to block CI stays quiet; any other stale board alerts."""
    now = "2026-12-10T04:17:00+00:00"
    snapshot = {
        name: _source([], stale=True) for name in ("Respect Energy", "Other Board")
    }
    assert refresh.alerts({}, snapshot, now) == [
        "Other Board has never been fetched successfully"
    ]


@pytest.mark.parametrize(
    ("legend", "total"),
    [
        ("10\n\n results", 10),
        ("Displaying 1 - 10 of 1,234 results", 1234),
    ],
)
def test_deloitte_reads_both_result_counts(
    monkeypatch: pytest.MonkeyPatch, legend: str, total: int
) -> None:
    """Deloitte prints a bare count on one page and a range on several."""
    card = '<article class="article article--result">card</article>'
    html = f'<div class="list-controls__text__legend">{legend}\n</div>{card}'
    monkeypatch.setattr(adapters, "_get", lambda *_, **__: html)
    assert adapters._deloitte_page("Credit Risk", 0) == (total, ["card"])
