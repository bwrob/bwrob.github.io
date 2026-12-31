"""Offline tests for the Quant Jobs Watch fetch and refresh logic."""

import hashlib
import json
import re
import subprocess
import threading
import time
from collections import Counter
from datetime import UTC, datetime, timedelta
from email.message import Message
from io import BytesIO
from pathlib import Path
from urllib.error import HTTPError
from urllib.parse import urlsplit
from xml.etree import ElementTree as ET

import pytest

from dashboards.jobs_panel.quant_jobs import (
    adapters,
    heuristics,
    refresh,
    render,
    sync,
)
from dashboards.jobs_panel.quant_jobs.adapters import (
    ats,
    banks,
    consulting_boards,
    http,
)
from dashboards.jobs_panel.quant_jobs.models import Job, Source

REPO_ROOT = Path(__file__).resolve().parents[1]
REQUIRED_PALETTE_TOKENS = frozenset(
    {
        "--color-accent",
        "--color-cyan",
        "--color-green",
        "--color-ink",
        "--color-ink-2",
        "--color-magenta",
        "--color-muted",
        "--color-orange",
        "--color-paper",
        "--color-paper-2",
        "--color-red",
        "--color-rule",
    }
)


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
    """Record waits instead of sleeping, and start each test with clean state."""
    waits: list[float] = []
    monkeypatch.setattr(http.time, "sleep", waits.append)
    monkeypatch.setattr(heuristics, "UNFILTERED", False)
    http._next_start.clear()
    return waits


def test_pace_spaces_requests_per_key(no_sleep: list[float]) -> None:
    """Requests that share a key wait in turn; another key does not wait."""
    for _ in range(3):
        http._pace("a", 2.0)
    http._pace("b", 2.0)
    assert [round(wait) for wait in no_sleep] == [0, 2, 4, 0]


def test_workday_clusters_are_paced_separately() -> None:
    """Tenants on one Workday cluster share a slot; other clusters do not."""
    http._workday_pace("https://one.wd3.myworkdayjobs.com/x")
    http._workday_pace("https://two.wd3.myworkdayjobs.com/x")
    http._workday_pace("https://three.wd1.myworkdayjobs.com/x")
    assert set(http._next_start) == {"workday:wd3", "workday:wd1"}


def test_pace_is_thread_safe() -> None:
    """Concurrent callers each get their own slot."""
    threads = [threading.Thread(target=http._pace, args=("k", 1.0)) for _ in range(8)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert http._next_start["k"] >= time.monotonic() + 6


def test_pace_leaves_slots_available_after_a_board_deadline(
    no_sleep: list[float],
) -> None:
    """A board that cannot use a slot leaves it for another board on the cluster."""
    http._pace("shared", 10)
    reserved_until = http._next_start["shared"]
    with adapters.board_budget(1), pytest.raises(adapters.BudgetExceededError):
        http._pace("shared", 10)
    assert http._next_start["shared"] == reserved_until
    assert no_sleep == [0]


class _Response(BytesIO):
    """In-memory HTTP response stub supporting context-manager protocol."""

    url = "https://example.com"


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

    monkeypatch.setattr(http, "urlopen", fake_urlopen)
    assert http._get("https://example.com") == "ok"
    assert no_sleep[0] >= 30
    assert http.RETRY_DELAYS[1] <= no_sleep[1]


def test_get_gives_up_and_does_not_retry_forbidden(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A 403 is final, and a 429 is raised once the retries run out."""
    calls: list[int] = []

    def forbidden(*_: object, **__: object) -> _Response:
        calls.append(403)
        raise _http_error(403)

    monkeypatch.setattr(http, "urlopen", forbidden)
    with pytest.raises(HTTPError):
        http._get("https://example.com")
    assert calls == [403]

    def limited(*_: object, **__: object) -> _Response:
        calls.append(429)
        raise _http_error(429)

    monkeypatch.setattr(http, "urlopen", limited)
    with pytest.raises(HTTPError):
        http._get("https://example.com")
    assert calls.count(429) == len(http.RETRY_DELAYS) + 1


def test_unreadable_description_marks_listing_unchecked() -> None:
    """A failed description fetch keeps the listing, flagged for the refresh."""

    def unreadable(_: str) -> str:
        msg = "429"
        raise OSError(msg)

    jobs = http._classify_postings([_job("u1")], unreadable)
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


def test_pwc_keeps_listing_history_across_career_sites() -> None:
    """The same requisition keeps its date and category when its URL changes."""
    known = _job(
        "https://pwc.wd3.myworkdayjobs.com/Global_Experienced_Careers/job/"
        "Warszawa/Risk-Consultant_660073WD-1",
        category="Risk modelling",
    )
    known["employer"] = "PwC"
    known["first_seen"] = "2026-11-30"
    fresh: Job = {
        **known,
        "url": "https://kariera.pwc.pl/pl/pl/job/660073WD",
        "location": "Warsaw, Kraków",
        "category": "",
        "unchecked": True,
    }
    fresh.pop("first_seen")
    previous = _source([known])
    [kept] = refresh._resolve_unchecked("PwC", [fresh], previous)
    refresh._carry_first_seen([kept], previous, "2026-12-11")
    assert kept["first_seen"] == "2026-11-30"
    assert kept["category"] == "Risk modelling"


def test_ci_blocked_source_raises_no_stale_alert() -> None:
    """A board known to block CI stays quiet; any other stale board alerts."""
    now = "2026-12-10T04:17:00+00:00"
    snapshot = {
        name: _source([], stale=True) for name in ("Respect Energy", "Other Board")
    }
    assert refresh.alerts({}, snapshot, now) == [
        "Other Board has never been fetched successfully"
    ]


def test_workday_sitemap_reads_polish_structured_postings(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Keep Polish postings from a complete public sitemap with their dates."""
    root = "https://one.wd3.myworkdayjobs.com/External"
    url = f"{root}/job/Warsaw/Quant-Analyst_1"
    sitemap = (
        "<urlset>"
        f"<url><loc>{url}</loc></url>"
        f"<url><loc>{root}/job/London/Quant-Analyst_2</loc></url>"
        "</urlset>"
    )
    posting = {
        "@type": "JobPosting",
        "title": "Quant Analyst",
        "description": "Review risk models",
        "datePosted": "2026-12-11",
        "jobLocation": {
            "address": {"addressCountry": "Poland", "addressLocality": "Warsaw"}
        },
    }

    def get(path: str) -> str:
        if path == f"{root}/siteMap.xml":
            return sitemap
        assert path == url
        return f'<script type="application/ld+json">{json.dumps(posting)}</script>'

    monkeypatch.setattr(ats, "_workday_request", get)
    [job] = ats._workday_sitemap("Example", root, "one", "locationCountry")
    assert job["url"] == url
    assert job["location"] == "Warsaw"
    assert job["updated"] == "2026-12-11"


def test_revolut_syndication_links_to_the_employer(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Keep only Revolut Poland roles with a direct employer application link."""
    url = "https://www.revolut.com/careers/position/123"
    row: banks.StackJob = {
        "title": "Quant Analyst",
        "slug": "example",
        "company": "Revolut",
        "country": "Poland",
        "location": None,
        "date_posted": "2026-12-11",
        "apply_url": url,
    }

    def call(name: str, arguments: dict[str, object]) -> dict[str, object]:
        assert name == "search_jobs"
        assert arguments["country"] == "Poland"
        return {"total": 2, "jobs": [row, {**row, "apply_url": "https://example.com"}]}

    monkeypatch.setattr(banks, "_stack_call", call)
    [job] = banks._revolut()
    assert job["url"] == url
    assert job["employer"] == "Revolut"
    assert job["location"] == "Poland"


@pytest.mark.parametrize(
    ("before", "after", "alert"),
    [(1, 0, False), (2, 0, False), (3, 0, True), (6, 2, True)],
)
def test_listing_drops_alert_only_on_large_changes(
    before: int, after: int, *, alert: bool
) -> None:
    """Keep alerts for meaningful drops when a source refresh succeeds."""
    last = {"Board": _source([_job(str(i)) for i in range(before)])}
    snapshot = {"Board": _source([_job(str(i)) for i in range(after)])}
    assert bool(refresh.alerts(last, snapshot, "2026-12-11T04:17:00+00:00")) is alert


@pytest.mark.parametrize("total", [0, 1, None])
def test_pracuj_requires_a_confirmed_empty_search(
    monkeypatch: pytest.MonkeyPatch, total: int | None
) -> None:
    """An explicit zero is fresh, while missing or inconsistent data is stale."""
    queries: list[dict[str, object]] = []
    if total is not None:
        queries.append(
            {
                "queryKey": ["jobOffers", {"kw": ["example"], "pn": 1}],
                "state": {
                    "status": "success",
                    "data": {"groupedOffers": [], "groupedOffersTotalCount": total},
                },
            }
        )
    payload = {"props": {"pageProps": {"dehydratedState": {"queries": queries}}}}
    html = f'<script id="__NEXT_DATA__">{json.dumps(payload)}</script>'

    def get(_: str) -> str:
        return html

    monkeypatch.setattr(http, "_get", get)

    if total == 0:
        assert ats._pracuj("Example", "example", "example") == []
    else:
        with pytest.raises(ValueError, match="Pracuj"):
            ats._pracuj("Example", "example", "example")


@pytest.mark.parametrize("repeat_page", [False, True])
def test_pwc_reads_polish_careers_pages(
    monkeypatch: pytest.MonkeyPatch, *, repeat_page: bool
) -> None:
    """Use public posting IDs and reject a search that keeps serving page one."""
    first = {
        "jobId": "123WD",
        "title": "Credit Risk Modelling",
        "country": "Poland",
        "multi_location": ["Warszawa, Poland", "Gdańsk, Poland"],
        "postedDate": "2026-12-11T00:00:00Z",
    }
    second = {**first, "jobId": "456WD", "country": "Germany"}

    def get(url: str) -> str:
        row = first if repeat_page or "from=0" in url else second
        data = {"status": 200, "totalHits": 2, "data": {"jobs": [row]}}
        payload = json.dumps({"eagerLoadRefineSearch": data})
        return f"<script>phApp.ddo = {payload}</script>"

    monkeypatch.setattr(http, "_get", get)
    if repeat_page:
        with pytest.raises(ValueError, match="PwC search repeated"):
            consulting_boards._pwc()
    else:
        [job] = consulting_boards._pwc()
        assert job["url"] == "https://kariera.pwc.pl/pl/pl/job/123WD"
        assert job["updated"] == "2026-12-11"
        assert set(job["location"].split(", ")) == {"Warsaw", "Gdańsk"}


def test_pwc_description_reads_top_level_widget(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Ignore tracking configuration that shares the posting widget's name."""
    data = {
        "siteConfig": {"jobDetail": "data.job"},
        "jobDetail": {
            "status": 200,
            "data": {"job": {"jobDescription": "<p>Quantitative analysis</p>"}},
        },
    }

    def get(_: str) -> str:
        return f"<script>phApp.ddo = {json.dumps(data)}</script>"

    monkeypatch.setattr(http, "_get", get)
    assert consulting_boards._pwc_detail("https://example.com")["jobDescription"] == (
        "<p>Quantitative analysis</p>"
    )


def test_pwc_fills_pagination_gaps_from_sitemap(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Recover a missing vacancy when neighboring search pages overlap."""
    root = consulting_boards.PWC_PORTAL
    row: consulting_boards.PwcPosition = {
        "jobId": "123WD",
        "title": "Credit Risk Modelling",
        "country": "Poland",
        "multi_location": ["Warszawa, Poland"],
        "postedDate": "2026-12-11",
    }

    def page(
        offset: int, _: set[frozenset[str]]
    ) -> tuple[int, list[consulting_boards.PwcPosition]]:
        return 3, [row, {**row, "jobId": "456WD"}] if offset == 0 else [row]

    def sitemap() -> set[str]:
        return {"123WD", "789WD"}

    def detail(url: str) -> consulting_boards.PwcDetail:
        assert url.endswith("/789WD")
        return {
            "jobId": "789WD",
            "title": "Quant Analyst",
            "country": "Poland",
            "multi_location": [{"location": "Wrocław, Poland"}],
            "postedDate": "2026-12-11",
            "jobDescription": "<p>Quantitative analysis</p>",
        }

    monkeypatch.setattr(consulting_boards, "_pwc_page", page)
    monkeypatch.setattr(consulting_boards, "_pwc_sitemap", sitemap)
    monkeypatch.setattr(consulting_boards, "_pwc_detail", detail)
    jobs = consulting_boards._pwc()
    assert {job["url"] for job in jobs} == {
        f"{root}/job/{job_id}" for job_id in ("123WD", "456WD", "789WD")
    }


def test_pwc_skips_gone_sitemap_entries(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Closed postings lingering in PwC's sitemap (404/410) do not fail the board."""
    root = consulting_boards.PWC_PORTAL
    row: consulting_boards.PwcPosition = {
        "jobId": "123WD",
        "title": "Credit Risk Modelling",
        "country": "Poland",
        "multi_location": ["Warszawa, Poland"],
        "postedDate": "2026-12-11",
    }

    def page(
        offset: int, _: set[frozenset[str]]
    ) -> tuple[int, list[consulting_boards.PwcPosition]]:
        return 3, [row, {**row, "jobId": "456WD"}] if offset == 0 else [row]

    def sitemap() -> set[str]:
        return {"123WD", "789WD", "999WD"}

    def detail(url: str) -> consulting_boards.PwcDetail:
        code = 410 if url.endswith("/789WD") else 404
        raise HTTPError(url, code, "Gone", Message(), None)

    monkeypatch.setattr(consulting_boards, "_pwc_page", page)
    monkeypatch.setattr(consulting_boards, "_pwc_sitemap", sitemap)
    monkeypatch.setattr(consulting_boards, "_pwc_detail", detail)
    jobs = consulting_boards._pwc()
    assert {job["url"] for job in jobs} == {
        f"{root}/job/123WD",
        f"{root}/job/456WD",
    }


def test_sap_public_jobs_skips_unrelated_errorpage_and_fails_on_total_outage(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Skip an unrelated /errorpage/ when other pages parse; fail if all break."""
    root = "https://jobs.example.com"
    good_url = f"{root}/job/Warszawa-Quant-Analyst/123/"
    broken_unrelated = f"{root}/job/Warsaw-Talent-Acquisition-Partner/456/"
    broken_quant = f"{root}/job/Warsaw-Quantitative-Analyst/789/"
    error_dest = f"{root}/errorpage/?errortype=Exception"
    posting = (
        '<span itemprop="title">Quant Analyst</span>'
        "<span>Posting Start Date:&nbsp;</span><span>01/12/2026</span>"
    )

    def make_sitemap(urls: list[str]) -> str:
        items = "".join(f"<url><loc>{u}</loc></url>" for u in urls)
        return (
            f'<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">'
            f"{items}</urlset>"
        )

    def get_with_url(path: str) -> tuple[str, str]:
        if path == good_url:
            return posting, path
        return "<title>Careers</title>", error_dest

    def serve_sitemap(urls: list[str]) -> None:
        sitemap = make_sitemap(urls)

        def get(_: str) -> str:
            return sitemap

        monkeypatch.setattr(http, "_get", get)

    monkeypatch.setattr(http, "_get_with_url", get_with_url)

    # Case 1: 1 valid posting + 1 unrelated errorpage -> succeeds with valid posting.
    serve_sitemap([good_url, broken_unrelated])
    [job] = ats._sap_public_jobs("Example", root, "%d/%m/%Y")
    assert job["url"] == good_url

    # Case 2: Broken posting's title hint matches quant -> fails loudly.
    serve_sitemap([good_url, broken_quant])
    with pytest.raises(ValueError, match="job title missing"):
        ats._sap_public_jobs("Example", root, "%d/%m/%Y")

    # Case 3: Every Poland posting redirects to /errorpage/ -> fails loudly.
    serve_sitemap([broken_unrelated])
    with pytest.raises(ValueError, match="no valid job pages"):
        ats._sap_public_jobs("Example", root, "%d/%m/%Y")


@pytest.mark.parametrize("redirect", [False, True])
def test_sap_public_jobs_reads_sitemap_and_posting(
    monkeypatch: pytest.MonkeyPatch, *, redirect: bool
) -> None:
    """Keep Polish postings and their publication dates using public pages."""
    root = "https://jobs.example.com"
    url = f"{root}/job/Warszawa-Quant-Analyst/123/"
    destination = f"{root}/job/Warszawa-Quant-Analyst/456-en_GB/"
    sitemap = (
        f'<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">'
        f"<url><loc>{url}</loc></url>"
        f"<url><loc>{root}/job/London-Quant-Analyst/456/</loc></url>"
        "</urlset>"
    )
    posting = (
        '<span itemprop="title">Quant Analyst</span>'
        "<span>Posting Start Date:&nbsp;</span><span>01/12/2026</span>"
    )
    pages = {f"{root}/sitemap.xml": sitemap, destination: posting}

    def get(path: str) -> str:
        return pages[path]

    def get_with_url(path: str) -> tuple[str, str]:
        assert path == url
        return (
            ("<title> Job Details</title>", destination) if redirect else (posting, url)
        )

    monkeypatch.setattr(http, "_get", get)
    monkeypatch.setattr(http, "_get_with_url", get_with_url)
    [job] = ats._sap_public_jobs("Example", root, "%d/%m/%Y")
    assert job["url"] == url
    assert job["updated"] == "2026-12-01"
    assert job["location"] == "Warsaw"


def test_compatibl_reads_warsaw_career_cards(monkeypatch: pytest.MonkeyPatch) -> None:
    """Keep Polish vacancies and reject a broken careers page."""
    root = "https://www.compatibl.com/careers/"
    card = (
        '<li class="careerList_vacancy filterTaber_item" data-category="{city}">'
        '<h3 class="careerList_vacancyName">Quantitative Analyst</h3>'
        f'<a href="{root}quant-analyst-{{city}}/">Learn More</a></li>'
    )
    markup = card.format(city="Warsaw") + card.format(city="Singapore")

    def get(_: str) -> str:
        return markup

    monkeypatch.setattr(http, "_get", get)
    [job] = consulting_boards._compatibl()
    assert job["location"] == "Warsaw"
    assert job["url"] == f"{root}quant-analyst-Warsaw/"
    markup = "<h1>Careers</h1>"
    with pytest.raises(ValueError, match="vacancies missing"):
        consulting_boards._compatibl()


@pytest.mark.parametrize(
    "expiry", ["2000-01-01T00:00:00+00:00", "2100-01-01T00:00:00+00:00"]
)
def test_crisil_checks_the_original_posting(
    monkeypatch: pytest.MonkeyPatch, expiry: str
) -> None:
    """Use the original Aplikuj.pl ad and honor its expiry date."""
    root = "https://praca.txo.pl"
    original = "https://www.aplikuj.pl/oferta/123/quant-analyst"
    posting = {
        "@type": "JobPosting",
        "title": "Quant Analyst",
        "description": "Build models for market risk.",
        "hiringOrganization": {"name": "Crisil Poland"},
        "datePosted": "2026-12-11",
        "validThrough": expiry,
        "jobLocation": {
            "address": {"addressCountry": "Polska", "addressLocality": "Wrocław"}
        },
    }
    detail_path = "/ogloszenia/quant-analyst-crisil"
    profile = f'<a href="{detail_path}">Crisil Poland</a>'
    pages = {
        f"{root}/pracodawcy/crisil-poland": profile,
        f"{root}{detail_path}": f'<a href="{original}">Aplikuj.pl</a>',
        original: f'<script type="application/ld+json">{json.dumps(posting)}</script>',
    }

    def get(url: str) -> str:
        return pages[url]

    monkeypatch.setattr(http, "_get", get)
    jobs = consulting_boards._crisil()
    assert [job["url"] for job in jobs] == (
        [original] if expiry.startswith("2100") else []
    )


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

    def fake_get(*_: object, **__: object) -> str:
        return html

    monkeypatch.setattr(http, "_get", fake_get)
    assert consulting_boards._deloitte_page("Credit Risk", 0) == (total, ["card"])


def test_get_retries_network_errors_fewer_times(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A timeout is retried, but less often than a rate limit."""
    calls: list[str] = []

    def timeout(*_: object, **__: object) -> _Response:
        calls.append("timeout")
        raise TimeoutError

    monkeypatch.setattr(http, "urlopen", timeout)
    with pytest.raises(TimeoutError):
        http._get("https://example.com")
    assert len(calls) == http.NETWORK_RETRIES + 1


def test_board_budget_stops_requests_and_reaches_worker_threads(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Once a board's budget is used up, its requests fail, in pool threads too."""

    def ok_urlopen(*_: object, **__: object) -> _Response:
        return _Response(b"ok")

    monkeypatch.setattr(http, "urlopen", ok_urlopen)
    with adapters.board_budget(-1), adapters.ContextPool(max_workers=2) as pool:
        with pytest.raises(TimeoutError):
            http._get("https://example.com")
        with pytest.raises(TimeoutError):
            pool.submit(http._get, "https://example.com").result()
    assert http._get("https://example.com") == "ok"


def test_wd3_cluster_gets_a_longer_gap(no_sleep: list[float]) -> None:
    """Shared Workday clusters are paced more slowly than lightly loaded ones."""
    for _ in range(2):
        http._workday_pace("https://simcorp.wd3.myworkdayjobs.com/x")
    for _ in range(2):
        http._workday_pace("https://aviva.wd1.myworkdayjobs.com/x")
    for _ in range(2):
        http._workday_pace("https://ig.wd103.myworkdayjobs.com/x")
    for _ in range(2):
        http._workday_pace("https://oanda.wd10.myworkdayjobs.com/x")
    assert [round(wait) for wait in no_sleep] == [0, 6, 0, 4, 0, 4, 0, 2]


def test_workday_429_cools_down_shared_cluster(
    monkeypatch: pytest.MonkeyPatch, no_sleep: list[float]
) -> None:
    """A 429 on one tenant pauses sibling tenants on the same Workday cluster."""
    limited = _Completed(22, "curl: (22) The requested URL returned error: 429")
    limited.stdout = "\n20"
    success = _Completed(0)
    success.stdout = '{"total": 0}\n'
    responses = iter([limited, success])

    def run(*_: object, **__: object) -> _Completed:
        return next(responses)

    monkeypatch.setattr(ats.subprocess, "run", run)
    ats._workday_request("https://aviva.wd1.myworkdayjobs.com/wday/cxs/aviva/x")
    no_sleep.clear()
    http._workday_pace("https://statestreet.wd1.myworkdayjobs.com/wday/cxs/ss/y")
    assert no_sleep
    assert no_sleep[0] >= 19


def test_workday_429_without_retry_after_enforces_minimum_cooldown(
    monkeypatch: pytest.MonkeyPatch, no_sleep: list[float]
) -> None:
    """A Workday 429 without Retry-After still cools down siblings for 15s+."""
    limited = _Completed(22, "curl: (22) The requested URL returned error: 429")
    limited.stdout = "\n"
    success = _Completed(0)
    success.stdout = '{"total": 0}\n'
    responses = iter([limited, success])

    def run(*_: object, **__: object) -> _Completed:
        return next(responses)

    monkeypatch.setattr(ats.subprocess, "run", run)
    ats._workday_request("https://simcorp.wd3.myworkdayjobs.com/wday/cxs/simcorp/x")
    no_sleep.clear()
    http._workday_pace("https://lseg.wd3.myworkdayjobs.com/wday/cxs/lseg/y")
    assert no_sleep
    assert no_sleep[0] >= http.WORKDAY_429_COOLDOWN - 1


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

    monkeypatch.setattr(ats.subprocess, "run", run)
    with pytest.raises(OSError, match="curl"):
        ats._workday_request("https://x.wd3.myworkdayjobs.com/wday/cxs/x/y")
    assert len(calls) == attempts


def test_workday_honours_retry_after(
    monkeypatch: pytest.MonkeyPatch, no_sleep: list[float]
) -> None:
    """Pass the server's wait through to backoff and strip it from the JSON."""
    limited = _Completed(22, "curl: (22) The requested URL returned error: 429")
    limited.stdout = "\n30"
    success = _Completed(0)
    success.stdout = '{"total": 0}\n'
    responses = iter([limited, success])

    def run(*_: object, **__: object) -> _Completed:
        return next(responses)

    monkeypatch.setattr(ats.subprocess, "run", run)
    result = ats._workday_request("https://x.wd3.myworkdayjobs.com/wday/cxs/x/y")
    assert result == '{"total": 0}'
    assert no_sleep[1] >= 30


def test_verdict_cache_skips_known_descriptions() -> None:
    """A stored verdict replaces the description fetch, match or not."""
    today = time.strftime("%Y-%m-%d", time.gmtime())
    matched, rejected, new = _job("u1"), _job("u2"), _job("u3")
    heuristics.set_verdicts(
        {
            heuristics._verdict_key(matched): {
                "category": "Quant Dev",
                "checked": today,
            },
            heuristics._verdict_key(rejected): {"category": "", "checked": today},
        }
    )
    fetched: list[str] = []

    def read(url: str) -> str:
        fetched.append(url)
        return "nothing quantitative here"

    try:
        jobs = http._classify_postings([matched, rejected, new], read)
    finally:
        heuristics.set_verdicts({})
    assert fetched == ["u3"]
    assert jobs["u1"]["category"] == "Quant Dev"
    assert jobs["u1"].get("weak") is True
    assert "u2" not in jobs


def test_failed_fetch_is_not_remembered_as_a_rejection() -> None:
    """Only a description that was read becomes a verdict."""
    store: dict[str, heuristics.Verdict] = {}
    heuristics.set_verdicts(store)

    def unreadable(_: str) -> str:
        raise TimeoutError

    try:
        http._classify_postings([_job("u1")], unreadable)
        http._classify_postings([_job("u2")], lambda _: "plain web work")
    finally:
        heuristics.set_verdicts({})
    assert list(store) == [heuristics._verdict_key(_job("u2"))]


def test_verdicts_version_hashes_heuristics_only() -> None:
    """Verdict cache version tracks heuristics.py, not unrelated adapter edits."""
    expected = hashlib.sha256(Path(heuristics.__file__).read_bytes()).hexdigest()[:16]
    adapters_hash = hashlib.sha256(Path(adapters.__file__).read_bytes()).hexdigest()[
        :16
    ]
    assert refresh._verdicts_version() == expected
    assert refresh._verdicts_version() != adapters_hash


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

    def noop_sleep(_: float) -> None:
        return None

    monkeypatch.setattr(refresh.time, "sleep", noop_sleep)
    monkeypatch.delenv("JOBS_PANEL_ALERTS", raising=False)
    monkeypatch.delenv("GITHUB_STEP_SUMMARY", raising=False)
    output = tmp_path / "jobs.json"
    refresh.main(output)
    assert calls == {"limited": 2, "broken": 1}
    snapshot = json.loads(output.read_text(encoding="utf-8"))
    assert snapshot["A"]["stale"] is False
    assert snapshot["B"]["stale"] is True


def test_adapter_registry_and_boards_invariants() -> None:
    """Every adapter must have a public HTTPS board link; CI_BLOCKED must be tracked."""
    missing_in_boards = set(adapters.ADAPTERS) - set(render.BOARDS)
    assert not missing_in_boards, (
        f"Adapters missing from render.BOARDS (causes KeyError on render): "
        f"{sorted(missing_in_boards)}"
    )
    unknown_ci_blocked = set(refresh.CI_BLOCKED) - set(adapters.ADAPTERS)
    assert not unknown_ci_blocked, (
        f"CI_BLOCKED names missing from ADAPTERS: {sorted(unknown_ci_blocked)}"
    )
    unknown_outages = set(refresh.KNOWN_OUTAGES) - set(adapters.ADAPTERS)
    assert not unknown_outages, (
        f"KNOWN_OUTAGES names missing from ADAPTERS: {sorted(unknown_outages)}"
    )
    for name, (until, reason) in refresh.KNOWN_OUTAGES.items():
        assert re.fullmatch(r"\d{4}-\d{2}-\d{2}", until), (
            f"KNOWN_OUTAGES[{name!r}] expiry must be YYYY-MM-DD, got {until!r}"
        )
        assert reason.strip(), f"KNOWN_OUTAGES[{name!r}] must include a reason"


def test_known_outages_suppress_stale_until_expiry_then_rearm(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Known outages quiet staleness until expiry, then re-arm; drops still alert."""
    monkeypatch.setattr(
        refresh,
        "KNOWN_OUTAGES",
        {"Aon": ("2026-12-31", "iCIMS/Jibe platform outage")},
    )
    stale_snapshot = {
        "Aon": _source([_job("u1")], checked="2026-12-17T04:17:00+00:00", stale=True)
    }
    assert refresh.alerts({}, stale_snapshot, "2026-12-21T04:17:00+00:00") == []
    assert refresh.suppressed_outages(stale_snapshot, "2026-12-21T04:17:00+00:00") == [
        "Aon: iCIMS/Jibe platform outage (muted until 2026-12-31)"
    ]
    assert refresh.alerts({}, stale_snapshot, "2026-12-31T23:59:00+00:00") == []
    expired = refresh.alerts({}, stale_snapshot, "2027-01-01T04:17:00+00:00")
    assert expired == ["Aon has been stale for 15 days"]
    assert refresh.suppressed_outages(stale_snapshot, "2027-01-01T04:17:00+00:00") == []
    previous = {"Aon": _source([_job(f"u{i}") for i in range(4)])}
    fresh_empty = {"Aon": _source([], checked="2026-12-21T04:17:00+00:00", stale=False)}
    assert refresh.alerts(previous, fresh_empty, "2026-12-21T04:17:00+00:00") == [
        "Aon went from 4 listings to none"
    ]
    for name, url in render.BOARDS.items():
        parsed = urlsplit(url)
        assert parsed.scheme == "https", (
            f"render.BOARDS[{name!r}] must use https://, got {url!r}"
        )
        assert parsed.netloc, (
            f"render.BOARDS[{name!r}] is missing hostname, got {url!r}"
        )


@pytest.mark.parametrize(
    "selector",
    [
        ":root",
        ':root[data-theme="dark"],\nbody.quarto-dark',
        ":root:not([data-theme]):not(:has(body.quarto-light))",
    ],
)
def test_palette_css_contract_for_jobs_panel(selector: str) -> None:
    """css/palette.css defines every token required by Quarto and panel.css."""
    palette_text = (REPO_ROOT / "css" / "palette.css").read_text(encoding="utf-8")
    pattern = rf"{re.escape(selector)} \{{\n(.*?)\n\s*\}}"
    match = re.search(pattern, palette_text, re.DOTALL)
    assert match is not None, (
        f"css/palette.css must contain a '{selector}' block with shared palette tokens"
    )
    defined_tokens = set(re.findall(r"(--[\w-]+):", match.group(1)))
    missing = REQUIRED_PALETTE_TOKENS - defined_tokens
    assert not missing, (
        f"css/palette.css '{selector}' block is missing tokens required by "
        f"panel.css: {sorted(missing)}"
    )


def test_render_produces_complete_html_and_valid_rss_feed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """render.main works from any CWD, expands all tokens, and emits valid RSS XML."""
    monkeypatch.chdir(tmp_path)
    today_dt = datetime.now(UTC)
    today = today_dt.date().isoformat()
    now_iso = f"{today}T04:17:00+00:00"
    snapshot_path = tmp_path / "jobs.json"
    output_html = tmp_path / "index.html"
    snapshots_dir = tmp_path / "snapshots"
    snapshots_dir.mkdir()

    sample_job = Job(
        title="Quantitative Researcher",
        employer="Point72",
        location="Warszawa",
        category="Quant research & analysis",
        updated=today,
        url="https://careers.point72.com/jobs/1",
        first_seen=today,
    )
    payload = {
        "Point72": Source(
            jobs=[sample_job],
            checked=now_iso,
            stale=False,
            tracked_since="2026-11-01T04:17:00+00:00",
        )
    }
    encoded = json.dumps(payload)
    snapshot_path.write_text(encoded, encoding="utf-8")
    (snapshots_dir / f"{today}.json").write_text(encoded, encoding="utf-8")

    render.main(snapshot_path, output_html, snapshots=snapshots_dir)

    html = output_html.read_text(encoding="utf-8")
    assert "Quantitative Researcher" in html
    assert 'class="quant-portal-nav"' in html
    assert 'aria-current="page">quant jobs</a>' in html
    assert not re.search(r"\$[a-z_]+", html), "Unexpanded Template placeholder in HTML"

    feed_path = tmp_path / "feed.xml"
    assert feed_path.is_file()
    rss_root = ET.fromstring(feed_path.read_text(encoding="utf-8"))  # noqa: S314
    assert rss_root.tag == "rss"
    items = rss_root.findall("./channel/item")
    assert len(items) == 1


def test_same_day_runs_merge_into_set_union() -> None:
    """Two runs on the same UTC day accumulate all discovered positions."""
    today = "2026-12-13"
    job_a = _job("https://example.com/a", title="Quant A", category="Quant")
    job_a["first_seen"] = "2026-12-10"
    job_b_old = _job("https://example.com/b", title="Quant B", category="Quant")
    job_b_old["first_seen"] = "2026-12-12"
    job_b_old["updated"] = "2026-12-12"
    previous = _source([job_a, job_b_old], checked=f"{today}T04:17:00+00:00")
    snapshot_before = [dict(job) for job in previous["jobs"]]

    job_b_new = _job(
        "https://example.com/b", title="Quant B Updated", category="Risk modelling"
    )
    job_b_new["updated"] = today
    job_c = _job("https://example.com/c", title="Quant C", category="Quant")

    source, transient = refresh._refresh(
        "Example", lambda: [job_b_new, job_c], previous, f"{today}T16:00:00+00:00"
    )
    assert transient is False
    assert source["stale"] is False
    by_url = {job["url"]: job for job in source["jobs"]}
    assert set(by_url) == {
        "https://example.com/a",
        "https://example.com/b",
        "https://example.com/c",
    }
    assert by_url["https://example.com/a"]["first_seen"] == "2026-12-10"
    assert by_url["https://example.com/b"]["title"] == "Quant B Updated"
    assert by_url["https://example.com/b"]["category"] == "Risk modelling"
    assert by_url["https://example.com/b"]["first_seen"] == "2026-12-12"
    assert by_url["https://example.com/c"]["first_seen"] == today
    assert [dict(job) for job in previous["jobs"]] == snapshot_before


def test_same_day_merge_deduplicates_pwc_requisitions() -> None:
    """Same-day PwC postings sharing a requisition ID do not duplicate."""
    today = "2026-12-13"
    workday_job = _job(
        "https://pwc.wd3.myworkdayjobs.com/Global_Experienced_Careers/job/"
        "Warszawa/Risk-Consultant_660073WD-1",
        category="Risk modelling",
    )
    workday_job["employer"] = "PwC"
    workday_job["first_seen"] = "2026-12-11"
    previous = _source([workday_job], checked=f"{today}T04:17:00+00:00")

    portal_job = _job(
        "https://kariera.pwc.pl/pl/pl/job/660073WD",
        category="Risk modelling",
    )
    portal_job["employer"] = "PwC"

    source, _ = refresh._refresh(
        "PwC", lambda: [portal_job], previous, f"{today}T12:00:00+00:00"
    )
    assert len(source["jobs"]) == 1
    assert source["jobs"][0]["url"] == "https://kariera.pwc.pl/pl/pl/job/660073WD"
    assert source["jobs"][0]["first_seen"] == "2026-12-11"


def test_next_day_run_does_not_carry_closed_positions() -> None:
    """Positions missing on a later UTC day are not carried over."""
    job_a = _job("https://example.com/a", title="Quant A", category="Quant")
    job_b = _job("https://example.com/b", title="Quant B", category="Quant")
    previous = _source([job_a, job_b], checked="2026-12-12T04:17:00+00:00")

    source, _ = refresh._refresh(
        "Example", lambda: [job_b], previous, "2026-12-13T04:17:00+00:00"
    )
    assert [job["url"] for job in source["jobs"]] == ["https://example.com/b"]


def test_same_day_stale_run_between_fresh_runs_preserves_union() -> None:
    """A failed run between two same-day fresh runs preserves earlier positions."""
    today = "2026-12-13"
    job_a = _job("https://example.com/a", title="Quant A", category="Quant")
    job_b = _job("https://example.com/b", title="Quant B", category="Quant")
    job_c = _job("https://example.com/c", title="Quant C", category="Quant")

    run1, _ = refresh._refresh(
        "Example", lambda: [job_a, job_b], None, f"{today}T04:17:00+00:00"
    )

    def broken() -> list[Job]:
        msg = "temporary failure"
        raise TimeoutError(msg)

    run2, transient = refresh._refresh(
        "Example", broken, run1, f"{today}T10:00:00+00:00"
    )
    assert transient is True
    assert run2["stale"] is True

    run3, _ = refresh._refresh(
        "Example", lambda: [job_b, job_c], run2, f"{today}T16:00:00+00:00"
    )
    assert run3["stale"] is False
    assert {job["url"] for job in run3["jobs"]} == {
        "https://example.com/a",
        "https://example.com/b",
        "https://example.com/c",
    }


def test_unfiltered_mode_disables_same_day_merge(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Review mode (--unfiltered) reports only the current run's listings."""
    today = refresh.datetime.now(refresh.UTC).date().isoformat()
    job_a = _job("https://example.com/a", title="Quant A", category="Quant")
    job_b = _job("https://example.com/b", title="Quant B", category="Quant")
    previous_path = tmp_path / "previous.json"
    previous_path.write_text(
        json.dumps({"A": _source([job_a], checked=f"{today}T04:17:00+00:00")}),
        encoding="utf-8",
    )

    monkeypatch.setattr(refresh, "ADAPTERS", {"A": lambda: [job_b]})
    output = tmp_path / "unfiltered.json"
    refresh.main(output, previous=previous_path, unfiltered=True)
    snapshot = json.loads(output.read_text(encoding="utf-8"))
    assert [job["url"] for job in snapshot["A"]["jobs"]] == ["https://example.com/b"]


def test_sync_summarize_diff_tracks_new_recovered_and_stale() -> None:
    """summarize_diff counts totals, PwC-deduped new roles, recovered, and stale."""
    pwc_old = _job(
        "https://pwc.wd3.myworkdayjobs.com/x/job/Warszawa/Role_111WD-1",
        category="Risk modelling",
    )
    pwc_old["employer"] = "PwC"
    pwc_new = _job("https://kariera.pwc.pl/pl/pl/job/111WD", category="Risk modelling")
    pwc_new["employer"] = "PwC"
    new_role = _job("https://example.com/new", title="Quant Dev", category="Quant")
    stale_role = _job(
        "https://example.com/stale", title="Actuary", category="Actuarial"
    )

    before = {
        "PwC": _source([pwc_old], checked="2026-12-13T04:17:00+00:00", stale=False),
        "Recovered": _source([], checked="2026-12-12T04:17:00+00:00", stale=True),
        "Broken": _source(
            [stale_role], checked="2026-12-12T04:17:00+00:00", stale=False
        ),
    }
    after = {
        "PwC": _source([pwc_new], checked="2026-12-13T16:59:00+00:00", stale=False),
        "Recovered": _source(
            [new_role], checked="2026-12-13T16:59:00+00:00", stale=False
        ),
        "Broken": _source(
            [stale_role], checked="2026-12-12T04:17:00+00:00", stale=True
        ),
    }

    before_total, after_total, newly_discovered, recovered, stale = sync.summarize_diff(
        before, after
    )
    assert before_total == 2
    assert after_total == 3
    assert newly_discovered == [("Recovered", new_role)]
    assert recovered == ["Recovered"]
    assert stale == ["Broken"]


@pytest.mark.parametrize("push", [True, False])
def test_sync_main_runs_build_and_pushes_when_enabled(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, *, push: bool
) -> None:
    """sync.main runs build.sh in a gh-pages worktree and pushes only when enabled."""
    wt = tmp_path / "wt"
    calls: list[tuple[list[str], dict[str, str] | None]] = []

    def fake_tool(name: str) -> str:
        return f"/usr/bin/{name}"

    def fake_mkdtemp(*, prefix: str = "") -> str:
        del prefix
        return str(wt)

    monkeypatch.setattr(sync, "_tool", fake_tool)
    monkeypatch.setattr(sync.tempfile, "mkdtemp", fake_mkdtemp)

    def fake_run(
        cmd: list[str],
        *,
        cwd: Path = sync.REPO_ROOT,
        env: dict[str, str] | None = None,
        capture: bool = False,
        check: bool = True,
    ) -> subprocess.CompletedProcess[str]:
        del cwd, capture, check
        calls.append((cmd, env))
        if cmd[1:3] == ["worktree", "add"]:
            jobs_file = wt / "quant-jobs-watch" / "public" / "jobs.json"
            jobs_file.parent.mkdir(parents=True, exist_ok=True)
            jobs_file.write_text(
                json.dumps(
                    {
                        "Example": _source(
                            [_job("https://example.com/1")],
                            checked="2026-12-13T04:17:00+00:00",
                        )
                    }
                ),
                encoding="utf-8",
            )
        elif cmd[0] == "/usr/bin/bash":
            jobs_file = wt / "quant-jobs-watch" / "public" / "jobs.json"
            jobs_file.write_text(
                json.dumps(
                    {
                        "Example": _source(
                            [
                                _job("https://example.com/1"),
                                _job("https://example.com/2"),
                            ],
                            checked="2026-12-13T17:10:00+00:00",
                        )
                    }
                ),
                encoding="utf-8",
            )
        elif cmd[3:5] == ["status", "--porcelain"]:
            return subprocess.CompletedProcess(
                cmd, 0, stdout=" M quant-jobs-watch/public/jobs.json\n", stderr=""
            )
        return subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")

    monkeypatch.setattr(sync, "_run", fake_run)
    sync.main(push=push)

    cmds = [cmd for cmd, _ in calls]
    assert any(cmd[0] == "/usr/bin/bash" for cmd in cmds)
    assert cmds[-1][1:4] == ["worktree", "remove", "--force"]
    pushed = [cmd for cmd, _ in calls if "push" in cmd]
    committed = [cmd for cmd, _ in calls if "commit" in cmd]
    if push:
        assert len(committed) == 1
        assert len(pushed) == 1
        assert pushed[0][-2:] == ["origin", "HEAD:refs/heads/gh-pages"]
    else:
        assert committed == []
        assert pushed == []


def test_sync_main_cleans_worktree_on_build_failure(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """A failing build still removes the temporary git worktree."""
    wt = tmp_path / "wt"
    removed: list[list[str]] = []

    def fake_tool(name: str) -> str:
        return f"/usr/bin/{name}"

    def fake_mkdtemp(*, prefix: str = "") -> str:
        del prefix
        return str(wt)

    monkeypatch.setattr(sync, "_tool", fake_tool)
    monkeypatch.setattr(sync.tempfile, "mkdtemp", fake_mkdtemp)

    def fake_run(
        cmd: list[str],
        *,
        cwd: Path = sync.REPO_ROOT,
        env: dict[str, str] | None = None,
        capture: bool = False,
        check: bool = True,
    ) -> subprocess.CompletedProcess[str]:
        del cwd, env, capture, check
        if cmd[1:3] == ["worktree", "add"]:
            wt.mkdir(parents=True, exist_ok=True)
        elif cmd[0] == "/usr/bin/bash":
            raise subprocess.CalledProcessError(1, cmd)
        elif cmd[1:4] == ["worktree", "remove", "--force"]:
            removed.append(cmd)
        return subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")

    monkeypatch.setattr(sync, "_run", fake_run)
    with pytest.raises(subprocess.CalledProcessError):
        sync.main(push=True)
    assert len(removed) == 1


@pytest.mark.parametrize(
    ("title", "expected"),
    [
        (
            "Quantative Risk Analyst",  # spellchecker:disable-line
            "Quant research & analysis",
        ),
        (
            "Ekspert / Ekspertka ds. wyceny ryzyka ubezpieczeniowego",
            "Actuarial & insurance pricing",
        ),
        ("Java Backend Developer \u2013 Modelling Platform", "Quant engineering"),
        (
            "Wholesale Banking Model Data Analyst (multiple seniority levels)",
            "Risk modelling",
        ),
        ("Senior Murex Consultant", "Markets technology"),
        ("Kondor+ / Fusion Risk Expert", "Markets technology"),
        (
            "Analityk(-czka) Biznesowy(-a) \u2013 Post Trade Markets ( Calypso )",
            "Markets technology",
        ),
        ("QA Engineer (Fixed Income Trading)", "Markets technology"),
        (
            "Trading Application Support / TechOps Engineer (Fixed Income Trading)",
            "Markets technology",
        ),
        ("Market Risk Senior Analyst", "Risk modelling"),
        ("Market Risk/Trading Risk Analyst", "Risk modelling"),
        (
            "Actuarial Consultant (Health Valuation) | f/m/d",
            "Actuarial & insurance pricing",
        ),
        (
            "Quantitative Enablement Platform Engineer - Global Banking & Markets",
            "Quant engineering",
        ),
        (
            "Kondor+ / Fusion Risk Developer / Technical Expert",
            "Markets technology",
        ),
        ("Front End Engineer, Risk Technology", "Markets technology"),
        (
            "Senior Application Support Engineer (SimCorp Dimension)",
            "Markets technology",
        ),
        (
            "Senior Data & Interfaces Analyst (Aladdin Integration Specialist)",
            "Markets technology",
        ),
        (
            "Risk Model Management Specialist \u2013 Financial Crime Prevention (AML)",
            "",
        ),
        ("Data Warehouse Modeller", ""),
        ("Associate/Senior Associate | Real Estate Advisory", ""),
    ],
)
def test_heuristic_category_catches_tuned_titles(title: str, expected: str) -> None:
    """Tuned heuristics catch typo, Polish insurance, platform, and trading titles."""
    assert heuristics._heuristic_category(title) == expected


def test_render_emits_ai_friendly_json_endpoint_and_preserves_snapshot(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """render.main writes api/jobs.json without clobbering the input snapshot."""
    monkeypatch.chdir(tmp_path)
    today = datetime.now(UTC).date()
    yesterday = (today - timedelta(days=1)).isoformat()
    today_iso = today.isoformat()
    now_iso = f"{today_iso}T04:17:00+00:00"
    tracked_since = f"{(today - timedelta(days=30)).isoformat()}T04:17:00+00:00"

    snapshot_path = tmp_path / "jobs.json"
    output_html = tmp_path / "index.html"
    snapshots_dir = tmp_path / "snapshots"
    snapshots_dir.mkdir()

    direct_job = Job(
        title="Quantitative Researcher",
        employer="Point72",
        location="Warsaw, Kraków",
        category="Quant research & analysis",
        updated=today_iso,
        url="https://careers.point72.com/jobs/1",
        first_seen=today_iso,
    )
    agency_job = Job(
        title="Senior Quant Developer",
        employer="Capco",
        location="Warsaw",
        category="Quant engineering",
        updated="",
        url="https://job-boards.greenhouse.io/capco/jobs/2",
        first_seen=today_iso,
    )
    closed_job = Job(
        title="Model Risk Analyst",
        employer="Point72",
        location="Warsaw",
        category="Model validation",
        updated=yesterday,
        url="https://careers.point72.com/jobs/old",
        first_seen=yesterday,
    )

    prev_payload = {
        "Point72": Source(
            jobs=[closed_job],
            checked=f"{yesterday}T04:17:00+00:00",
            stale=False,
            tracked_since=tracked_since,
        )
    }
    payload = {
        "Point72": Source(
            jobs=[direct_job],
            checked=now_iso,
            stale=False,
            tracked_since=tracked_since,
        ),
        "Capco": Source(
            jobs=[agency_job],
            checked=now_iso,
            stale=False,
            tracked_since=tracked_since,
        ),
    }
    encoded = json.dumps(payload)
    snapshot_path.write_text(encoded, encoding="utf-8")
    (snapshots_dir / f"{yesterday}.json").write_text(
        json.dumps(prev_payload), encoding="utf-8"
    )
    (snapshots_dir / f"{today_iso}.json").write_text(encoded, encoding="utf-8")

    render.main(snapshot_path, output_html, snapshots=snapshots_dir)

    assert json.loads(snapshot_path.read_text(encoding="utf-8")) == payload

    html = output_html.read_text(encoding="utf-8")
    assert 'rel="alternate"' in html
    assert 'type="application/json"' in html
    assert 'id="api-tab"' in html
    assert 'id="api"' in html
    for href in ("./api/jobs.json", "./api/jobs.schema.json", "./api/index.json"):
        assert f'href="{href}"' in html

    api_path = tmp_path / "api" / "jobs.json"
    assert api_path.is_file()
    assert (tmp_path / "api" / "jobs.schema.json").is_file()
    assert (tmp_path / "api" / "index.json").is_file()
    data = json.loads(api_path.read_text(encoding="utf-8"))
    assert data["$schema"] == render.JOBS_SCHEMA_URL
    assert data["schema_version"] == 1
    assert data["url"] == render.PAGE_URL
    assert data["json_url"] == render.JOBS_JSON_URL
    assert data["feed_url"] == render.FEED_URL
    assert data["updated_at"] == now_iso
    assert data["generated_at"]

    assert data["summary"] == {
        "total_jobs": 2,
        "new_this_week": 2,
        "employers_with_jobs": 2,
        "sources_total": len(render.BOARDS),
        "sources_current": 2,
        "sources_stale": 0,
        "sources_unavailable": len(render.BOARDS) - 2,
        "by_category": {
            "Quant engineering": 1,
            "Quant research & analysis": 1,
        },
        "by_source_type": {"employers": 1, "agencies": 1},
        "by_career_stage": {"early": 0, "regular": 1, "senior": 1},
        "by_location": {"Warsaw": 2, "Kraków": 1},
        "last_7_days": {"added": 2, "closed": 1},
    }


def test_api_json_serializes_jobs_sources_and_omits_internal_fields() -> None:
    """api_json includes derived metadata and omits internal fields."""
    now = datetime(2026, 12, 13, 12, 0, tzinfo=UTC)
    direct_job = Job(
        title="Quantitative Researcher",
        employer="Point72",
        location="Warsaw, Kraków",
        category="Quant research & analysis",
        updated="2026-12-10",
        url="https://careers.point72.com/jobs/1",
        first_seen="2026-12-10",
        weak=True,
        unchecked=True,
    )
    agency_job = Job(
        title="Senior Quant Developer",
        employer="Capco",
        location="Warsaw",
        category="Quant engineering",
        updated="",
        url="https://job-boards.greenhouse.io/capco/jobs/2",
        first_seen="2026-12-13",
    )
    sources = {
        "Point72": Source(
            jobs=[direct_job],
            checked="2026-12-13T04:17:00+00:00",
            stale=False,
            tracked_since="2026-11-01T04:17:00+00:00",
        ),
        "Capco": Source(
            jobs=[agency_job],
            checked="2026-12-13T04:17:00+00:00",
            stale=False,
            tracked_since="2026-11-01T04:17:00+00:00",
        ),
    }
    listed = [("Point72", direct_job, True), ("Capco", agency_job, True)]
    data = json.loads(render.api_json(sources, listed, [], now))

    by_url = {item["url"]: item for item in data["jobs"]}
    p72 = by_url["https://careers.point72.com/jobs/1"]
    assert p72["source_board"] == "Point72"
    assert p72["source_type"] == "employers"
    assert p72["career_stage"] == "regular"
    assert p72["locations"] == ["Warsaw", "Kraków"]
    assert p72["posted_date"] == "2026-12-10"
    assert p72["first_seen"] == "2026-12-10"
    assert p72["date"] == "2026-12-10"
    assert p72["is_new"] is True
    assert "weak" not in p72
    assert "unchecked" not in p72

    capco = by_url["https://job-boards.greenhouse.io/capco/jobs/2"]
    assert capco["source_board"] == "Capco"
    assert capco["source_type"] == "agencies"
    assert capco["career_stage"] == "senior"
    assert capco["posted_date"] is None
    assert capco["date"] == "2026-12-13"

    assert len(data["sources"]) == len(render.BOARDS)
    sources_by_name = {item["name"]: item for item in data["sources"]}
    assert sources_by_name["Point72"]["status"] == "Current"
    assert sources_by_name["Point72"]["job_count"] == 1
    assert sources_by_name["UBS"]["status"] == "Unavailable"
    assert sources_by_name["UBS"]["job_count"] is None


def test_api_json_without_history_reports_null_last_7_days() -> None:
    """api_json sets last_7_days to None when multi-day history is absent."""
    now = datetime(2026, 12, 13, 12, 0, tzinfo=UTC)
    payload = render.api_json({}, [], [], now)
    data = json.loads(payload)
    assert data["updated_at"] is None
    assert data["summary"]["total_jobs"] == 0
    assert data["summary"]["last_7_days"] is None


def test_api_schema_and_manifest_match_api_json() -> None:
    """JSON Schema and API manifest stay in sync with api_json keys and URLs."""
    now = datetime(2026, 12, 13, 12, 0, tzinfo=UTC)
    job = Job(
        title="Quant Researcher",
        employer="Point72",
        location="Warsaw",
        category="Quant research & analysis",
        updated="2026-12-10",
        url="https://careers.point72.com/jobs/1",
        first_seen="2026-12-10",
    )
    sources = {
        "Point72": Source(
            jobs=[job],
            checked="2026-12-13T04:17:00+00:00",
            stale=False,
            tracked_since="2026-11-01T04:17:00+00:00",
        )
    }
    data = json.loads(render.api_json(sources, [("Point72", job, True)], [], now))
    schema = json.loads(render.api_schema_json())

    assert schema["$id"] == render.JOBS_SCHEMA_URL
    assert data["$schema"] == schema["$id"]
    assert set(data) == set(schema["properties"]) == set(schema["required"])

    defs = schema["$defs"]
    assert (
        set(data["summary"])
        == set(defs["Summary"]["properties"])
        == set(defs["Summary"]["required"])
    )
    assert (
        set(data["jobs"][0])
        == set(defs["Job"]["properties"])
        == set(defs["Job"]["required"])
    )
    assert (
        set(data["sources"][0])
        == set(defs["Source"]["properties"])
        == set(defs["Source"]["required"])
    )

    manifest = json.loads(render.api_index_json(sources, now))
    assert manifest["updated_at"] == "2026-12-13T04:17:00+00:00"
    assert set(manifest["endpoints"]) == {"jobs", "schema", "manifest", "feed"}
    assert manifest["endpoints"]["jobs"]["url"] == render.JOBS_JSON_URL
    assert manifest["endpoints"]["schema"]["url"] == render.JOBS_SCHEMA_URL
    assert manifest["endpoints"]["manifest"]["url"] == render.API_INDEX_URL
    assert manifest["endpoints"]["feed"]["url"] == render.FEED_URL


def _ld_json_page(posting: dict[str, object], extra_html: str = "") -> str:
    return (
        f'<script type="application/ld+json">{json.dumps(posting)}</script>{extra_html}'
    )


def test_jobhunt_filters_tracked_justjoin_expired_and_non_polish(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Keep unique Polish offers and skip tracked, JustJoin-covered, or expired ads."""
    root = consulting_boards.JOBHUNT
    sitemap_index = (
        f"<sitemapindex><sitemap><loc>{root}/sitemap/2.xml</loc>"
        "</sitemap></sitemapindex>"
    )
    urls = {
        "keep_pl": f"{root}/oferta/credit-risk-model-analyst-us-bank",
        "keep_remote": f"{root}/oferta/calypso-developer-upvanta",
        "skip_tracked": f"{root}/oferta/actuarial-consultant-ergo",
        "skip_justjoin": f"{root}/oferta/quant-developer-link-group",
        "skip_expired": f"{root}/oferta/quant-researcher-expired-firm",
        "skip_foreign": f"{root}/oferta/quant-analyst-london-firm",
        "skip_non_finance": f"{root}/oferta/sr-pm-quantitative-growth-kraken",
    }
    child_sitemap = (
        "<urlset>"
        + "".join(f"<url><loc>{url}</loc></url>" for url in urls.values())
        + "</urlset>"
    )
    pages: dict[str, str] = {
        f"{root}/sitemap.xml": sitemap_index,
        f"{root}/sitemap/2.xml": child_sitemap,
        urls["keep_pl"]: _ld_json_page(
            {
                "@type": "JobPosting",
                "title": "Credit Risk Model Operations Analyst",
                "hiringOrganization": {"name": "U.S. Bank"},
                "jobLocation": {
                    "address": {
                        "addressLocality": "Warszawa, Śródmieście",
                        "addressCountry": "PL",
                    }
                },
                "datePosted": "2026-12-20T00:00:00.000Z",
                "validThrough": "2099-01-01T00:00:00.000Z",
                "description": "Maintain credit risk models.",
            }
        ),
        urls["keep_remote"]: _ld_json_page(
            {
                "@type": "JobPosting",
                "title": "Calypso Developer",
                "hiringOrganization": {
                    "name": "Upvanta Spółka z ograniczoną odpowiedzialnością"
                },
                "jobLocationType": "TELECOMMUTE",
                "applicantLocationRequirements": {"name": "Poland"},
                "datePosted": "2026-12-21T00:00:00.000Z",
                "description": "Build Calypso trading workflows.",
            },
            # Embedded JustJoin link does not match JUSTJOIN_SLUGS -> must be kept.
            extra_html='<a href="https://justjoin.it/offers/upvanta-calypso-developer-warszawa">jj</a>',
        ),
        urls["skip_tracked"]: _ld_json_page(
            {
                "@type": "JobPosting",
                "title": "Actuarial Consultant",
                "hiringOrganization": {"name": "ERGO"},
                "jobLocation": {
                    "address": {"addressLocality": "Warszawa", "addressCountry": "PL"}
                },
            }
        ),
        urls["skip_justjoin"]: _ld_json_page(
            {
                "@type": "JobPosting",
                "title": "Quantitative Developer",
                "hiringOrganization": {"name": "Link Group"},
                "jobLocation": {
                    "address": {"addressLocality": "Warszawa", "addressCountry": "PL"}
                },
            },
            extra_html='<a href="https://justjoin.it/offers/link-group-quant-developer-warszawa">jj</a>',
        ),
        urls["skip_expired"]: _ld_json_page(
            {
                "@type": "JobPosting",
                "title": "Quantitative Researcher",
                "hiringOrganization": {"name": "Old Firm"},
                "jobLocation": {
                    "address": {"addressLocality": "Warszawa", "addressCountry": "PL"}
                },
                "validThrough": "2020-01-01T00:00:00.000Z",
            }
        ),
        urls["skip_foreign"]: _ld_json_page(
            {
                "@type": "JobPosting",
                "title": "Quantitative Analyst",
                "hiringOrganization": {"name": "Foreign Firm"},
                "jobLocation": {
                    "address": {"addressLocality": "London", "addressCountry": "GB"}
                },
            }
        ),
        urls["skip_non_finance"]: _ld_json_page(
            {
                "@type": "JobPosting",
                "title": "Sr Product Manager - Quantitative Growth",
                "hiringOrganization": {"name": "Kraken"},
                "jobLocationType": "TELECOMMUTE",
            }
        ),
    }

    def fake_get(url: str, *_args: object, **_kwargs: object) -> str:
        return pages[url]

    monkeypatch.setattr(http, "_get", fake_get)
    result = {job["url"]: job for job in consulting_boards._jobhunt()}
    assert set(result) == {urls["keep_pl"], urls["keep_remote"]}
    assert result[urls["keep_pl"]]["employer"] == "U.S. Bank"
    assert result[urls["keep_pl"]]["location"] == "Warsaw"
    assert result[urls["keep_pl"]]["updated"] == "2026-12-20"
    assert result[urls["keep_remote"]]["employer"] == "Upvanta"
    assert result[urls["keep_remote"]]["location"] == "Poland"


def test_jobhunt_fails_loudly_on_missing_sitemap_or_all_offer_errors(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Broken sitemaps raise ValueError and total offer failure raises OSError."""
    root = consulting_boards.JOBHUNT

    def empty_index(_url: str) -> str:
        return "<sitemapindex/>"

    monkeypatch.setattr(http, "_get", empty_index)
    with pytest.raises(ValueError, match="sitemap index missing"):
        consulting_boards._jobhunt()

    def empty_offers(url: str) -> str:
        if url.endswith("/sitemap.xml"):
            return (
                f"<sitemapindex><sitemap><loc>{root}/sitemap/0.xml</loc>"
                "</sitemap></sitemapindex>"
            )
        return "<urlset><url><loc>https://jobhunt.pl/praca/python</loc></url></urlset>"

    monkeypatch.setattr(http, "_get", empty_offers)
    with pytest.raises(ValueError, match="no job offers"):
        consulting_boards._jobhunt()

    def failing_offers(url: str) -> str:
        if url.endswith("/sitemap.xml"):
            return (
                f"<sitemapindex><sitemap><loc>{root}/sitemap/2.xml</loc>"
                "</sitemap></sitemapindex>"
            )
        if url.endswith("/sitemap/2.xml"):
            return (
                f"<urlset><url><loc>{root}/oferta/quant-analyst-acme</loc>"
                "</url></urlset>"
            )
        msg = "down"
        raise OSError(msg)

    monkeypatch.setattr(http, "_get", failing_offers)
    with pytest.raises(OSError, match="could not be read"):
        consulting_boards._jobhunt()


@pytest.mark.parametrize(
    "title",
    [
        "Sr Product Manager - Quantitative Growth",
        "Senior Director, Clinical Data Science (R&D Data & Quantitative Sciences)",
    ],
)
def test_non_finance_quantitative_titles_are_excluded(title: str) -> None:
    """Growth PM and pharma clinical titles do not match quant finance roles."""
    assert heuristics._heuristic_category(title) == ""
