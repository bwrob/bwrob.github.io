"""Offline tests for the Quant Jobs Watch fetch and refresh logic."""

import json
import threading
import time
from collections import Counter
from email.message import Message
from io import BytesIO
from pathlib import Path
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


def test_get_retries_network_errors_fewer_times(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A timeout is retried, but less often than a rate limit."""
    calls: list[str] = []

    def timeout(*_: object, **__: object) -> _Response:
        calls.append("timeout")
        raise TimeoutError

    monkeypatch.setattr(adapters, "urlopen", timeout)
    with pytest.raises(TimeoutError):
        adapters._get("https://example.com")
    assert len(calls) == adapters.NETWORK_RETRIES + 1


def test_board_budget_stops_requests_and_reaches_worker_threads(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Once a board's budget is used up, its requests fail, in pool threads too."""
    monkeypatch.setattr(adapters, "urlopen", lambda *_, **__: _Response(b"ok"))
    with adapters.board_budget(-1), adapters.ContextPool(max_workers=2) as pool:
        with pytest.raises(TimeoutError):
            adapters._get("https://example.com")
        with pytest.raises(TimeoutError):
            pool.submit(adapters._get, "https://example.com").result()
    assert adapters._get("https://example.com") == "ok"


def test_wd3_cluster_gets_a_longer_gap(no_sleep: list[float]) -> None:
    """The busiest Workday cluster is paced more slowly than the others."""
    for _ in range(2):
        adapters._workday_pace("https://simcorp.wd3.myworkdayjobs.com/x")
    for _ in range(2):
        adapters._workday_pace("https://aviva.wd1.myworkdayjobs.com/x")
    assert [round(wait) for wait in no_sleep] == [0, 3, 0, 1]


class _Completed:
    def __init__(self, code: int, stderr: str = "") -> None:
        self.returncode = code
        self.stderr = stderr
        self.stdout = "{}"


@pytest.mark.parametrize(
    ("failure", "attempts"),
    [
        (_Completed(22, "curl: (22) The requested URL returned error: 429"), 4),
        (_Completed(22, "curl: (22) The requested URL returned error: 504"), 4),
        (_Completed(28, "curl: (28) Operation timed out"), 3),
        (_Completed(22, "curl: (22) The requested URL returned error: 404"), 1),
    ],
)
def test_workday_retries_by_failure(
    monkeypatch: pytest.MonkeyPatch, failure: _Completed, attempts: int
) -> None:
    """Rate limits and gateway errors retry fully, timeouts less, a 404 never."""
    calls: list[int] = []

    def run(*_: object, **__: object) -> _Completed:
        calls.append(failure.returncode)
        return failure

    monkeypatch.setattr(adapters.subprocess, "run", run)
    with pytest.raises(OSError, match="curl"):
        adapters._workday_request("https://x.wd3.myworkdayjobs.com/wday/cxs/x/y")
    assert len(calls) == attempts


def test_verdict_cache_skips_known_descriptions() -> None:
    """A stored verdict replaces the description fetch, match or not."""
    today = time.strftime("%Y-%m-%d", time.gmtime())
    matched, rejected, new = _job("u1"), _job("u2"), _job("u3")
    adapters.set_verdicts(
        {
            adapters._verdict_key(matched): {"category": "Quant Dev", "checked": today},
            adapters._verdict_key(rejected): {"category": "", "checked": today},
        }
    )
    fetched: list[str] = []

    def read(url: str) -> str:
        fetched.append(url)
        return "nothing quantitative here"

    try:
        jobs = adapters._classify_postings([matched, rejected, new], read)
    finally:
        adapters.set_verdicts({})
    assert fetched == ["u3"]
    assert jobs["u1"]["category"] == "Quant Dev"
    assert jobs["u1"].get("weak") is True
    assert "u2" not in jobs


def test_failed_fetch_is_not_remembered_as_a_rejection() -> None:
    """Only a description that was read becomes a verdict."""
    store: dict[str, adapters.Verdict] = {}
    adapters.set_verdicts(store)

    def unreadable(_: str) -> str:
        raise TimeoutError

    try:
        adapters._classify_postings([_job("u1")], unreadable)
        adapters._classify_postings([_job("u2")], lambda _: "plain web work")
    finally:
        adapters.set_verdicts({})
    assert list(store) == [adapters._verdict_key(_job("u2"))]


def test_saved_verdicts_expire_and_reset_with_the_heuristics(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Old verdicts are dropped on save; a heuristics change discards them all."""
    path = tmp_path / "verdicts.json"
    refresh.save_verdicts(
        path,
        {
            "fresh": {"category": "", "checked": "2026-12-01"},
            "old": {"category": "", "checked": "2026-10-01"},
        },
        "2026-12-06T04:17:00+00:00",
    )
    assert list(refresh.load_verdicts(path)) == ["fresh"]
    monkeypatch.setattr(refresh, "_verdicts_version", lambda: "changed")
    assert refresh.load_verdicts(path) == {}


@pytest.mark.parametrize(
    ("error", "transient"),
    [
        (OSError("curl: (22) The requested URL returned error: 429"), True),
        (OSError("curl: (28) Operation timed out after 15001 milliseconds"), True),
        (OSError("curl: (22) The requested URL returned error: 404"), False),
        (_http_error(503), True),
        (_http_error(403), False),
        (TimeoutError(), True),
        (adapters.BudgetExceededError(), False),
        (ValueError("Deloitte did not return pagination"), False),
    ],
)
def test_transient_failures(error: Exception, *, transient: bool) -> None:
    """Rate limits and network trouble are worth a later try; the rest are not."""
    assert adapters.is_transient(error) is transient


def test_second_pass_retries_only_transient_failures(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """A rate-limited board is fetched again; a broken board is not."""
    calls: Counter[str] = Counter()

    def limited_once() -> list[Job]:
        calls["limited"] += 1
        if calls["limited"] == 1:
            raise _http_error(429)
        return [_job("u1", title="Quant Analyst", category="Quant")]

    def broken() -> list[Job]:
        calls["broken"] += 1
        msg = "layout changed"
        raise ValueError(msg)

    monkeypatch.setattr(refresh, "ADAPTERS", {"A": limited_once, "B": broken})
    monkeypatch.setattr(refresh, "RETRY_PASS_DELAY_SECONDS", 0)
    monkeypatch.setattr(refresh.time, "sleep", lambda _: None)
    monkeypatch.delenv("JOBS_PANEL_ALERTS", raising=False)
    monkeypatch.delenv("GITHUB_STEP_SUMMARY", raising=False)
    output = tmp_path / "jobs.json"
    refresh.main(output)
    assert calls == {"limited": 2, "broken": 1}
    snapshot = json.loads(output.read_text(encoding="utf-8"))
    assert snapshot["A"]["stale"] is False
    assert snapshot["B"]["stale"] is True
