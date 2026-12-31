"""HTTP fetching, pacing, budgets, and shared parsing helpers."""

from __future__ import annotations

import json
import logging
import random
import re
import time
from collections.abc import Callable, Generator, Iterable, Iterator
from concurrent.futures import Future, ThreadPoolExecutor
from contextlib import contextmanager
from contextvars import ContextVar, copy_context
from html import unescape
from html.parser import HTMLParser
from threading import Lock
from typing import override
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import Request, urlopen
from xml.etree import ElementTree as ET

from dashboards.jobs_panel.quant_jobs.heuristics import (
    _cached_verdict,
    _category,
    _needs_description,
    _remember_verdict,
)
from dashboards.jobs_panel.quant_jobs.models import Job

LOGGER = logging.getLogger(__name__)

USER_AGENT = (
    "Mozilla/5.0 (compatible; QuantJobsWatch/1.0; +https://bwrob.dev/quant-jobs-watch/)"
)

HTTP_NOT_FOUND = 404

HTTP_GONE = 410

HTTP_MISSING = frozenset({HTTP_NOT_FOUND, HTTP_GONE})

HTTP_TOO_MANY_REQUESTS = 429

SOURCE_ERRORS = (
    AttributeError,
    ET.ParseError,
    IndexError,
    KeyError,
    OSError,
    TypeError,
    ValueError,
)


class Preload(HTMLParser):
    """Read the job data from the UBS job board's hidden preload input."""

    data: str | None = None

    @override
    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        """Capture the preload value with HTML character references decoded."""
        attributes = dict(attrs)
        if tag == "input" and attributes.get("id") == "preLoadJSON":
            self.data = attributes.get("value")


# Shared CI runner addresses hit rate limits that a home connection never sees.
RETRY_DELAYS = (5, 15, 40)

RETRY_AFTER_MAX = 120

RETRYABLE_STATUS = (429, 502, 503, 504)

# Timeouts and dropped connections get fewer retries than a rate limit: a host
# that is down should not use up the board's time budget.
NETWORK_RETRIES = 2

# curl exit codes for DNS, connect, timeout, TLS handshake, empty reply, receive.
CURL_NETWORK_ERRORS = frozenset({6, 7, 28, 35, 52, 56})

# Workday serves many employers from one cluster (wd1, wd3, wd5, ...): pace each.
# Shared clusters answer 429 when concurrent boards or description workers burst.
WORKDAY_GAP = 2.0

WORKDAY_GAPS = {"wd1": 4.0, "wd3": 6.0, "wd5": 3.0, "wd103": 4.0}

# Minimum cluster-wide pause after a Workday 429 even when Retry-After is absent.
WORKDAY_429_COOLDOWN = 15.0

# Hosts that several boards share, and the gap between requests to each.
# Pracuj.pl turns away bursts with 403 Forbidden.
HOST_GAPS = {
    "www.pracuj.pl": 2.0,
    "kariera.pwc.pl": 1.0,
    "jobs.engie.com": 1.0,
    "jobs.standardchartered.com": 1.0,
}

_next_start: dict[str, float] = {}

_pace_lock = Lock()

_deadline: ContextVar[float | None] = ContextVar("board_deadline", default=None)


@contextmanager
def board_budget(seconds: float) -> Generator[None]:
    """Make every request of one board fail once the board has run this long."""
    token = _deadline.set(time.monotonic() + seconds)
    try:
        yield
    finally:
        _deadline.reset(token)


class BudgetExceededError(TimeoutError):
    """A board ran past its time budget; retrying it soon would not help."""


def _check_budget() -> None:
    deadline = _deadline.get()
    if deadline is not None and time.monotonic() > deadline:
        msg = "board time budget used up"
        raise BudgetExceededError(msg)


def is_transient(error: BaseException) -> bool:
    """Tell whether a failed board is worth another try later in the run."""
    if isinstance(error, BudgetExceededError):
        return False
    if isinstance(error, HTTPError):
        return error.code in RETRYABLE_STATUS
    if isinstance(error, (URLError, TimeoutError, ConnectionError)):
        return True
    # Workday requests go through curl, which reports the status in its message.
    if status := re.search(r"returned error: (\d{3})", str(error)):
        return int(status[1]) in RETRYABLE_STATUS
    exit_code = re.match(r"curl: \((\d+)\)", str(error))
    return exit_code is not None and int(exit_code[1]) in CURL_NETWORK_ERRORS


class ContextPool(ThreadPoolExecutor):
    """A thread pool whose tasks run within the submitter's board budget."""

    @override
    def submit[**P, T](
        self, fn: Callable[P, T], /, *args: P.args, **kwargs: P.kwargs
    ) -> Future[T]:
        return super().submit(copy_context().run, fn, *args, **kwargs)


def _retry_delay(delay: float, retry_after: str | None = None) -> float:
    """Apply a bounded Retry-After header when present."""
    if retry_after and retry_after.isdigit():
        return max(delay, min(int(retry_after), RETRY_AFTER_MAX))
    return delay


def _backoff(delay: float, retry_after: str | None = None) -> None:
    """Wait before a retry, honouring Retry-After and spreading out the threads."""
    wait = _retry_delay(delay, retry_after) * random.uniform(1, 1.5)  # noqa: S311  # Jitter, not crypto.
    if (deadline := _deadline.get()) is not None:
        wait = min(wait, max(0.0, deadline - time.monotonic()))
    time.sleep(wait)


def _pace(key: str, gap: float) -> None:
    """Start at most one request per gap for each key, across all threads."""
    with _pace_lock:
        now = time.monotonic()
        start = max(now, _next_start.get(key, 0.0))
        if (deadline := _deadline.get()) is not None and start >= deadline:
            msg = "board time budget used up"
            raise BudgetExceededError(msg)
        _next_start[key] = start + gap
    time.sleep(start - now)


def _cool_down(key: str, delay: float, retry_after: str | None = None) -> None:
    """Pause every thread sharing a paced host or cluster after a 429."""
    wait = _retry_delay(delay, retry_after)
    with _pace_lock:
        until = time.monotonic() + wait
        _next_start[key] = max(_next_start.get(key, 0.0), until)


def _workday_cluster(url: str) -> str:
    host = urlsplit(url).hostname or ""
    return host.split(".")[1] if host.count(".") >= 2 else host  # noqa: PLR2004


def _workday_pace(url: str) -> None:
    """Start at most one request per WORKDAY_GAP on each Workday cluster."""
    cluster = _workday_cluster(url)
    _pace(f"workday:{cluster}", WORKDAY_GAPS.get(cluster, WORKDAY_GAP))


def _get(
    url: str, headers: dict[str, str] | None = None, *, data: bytes | None = None
) -> str:
    return _get_with_url(url, headers, data=data)[0]


def _get_with_url(
    url: str, headers: dict[str, str] | None = None, *, data: bytes | None = None
) -> tuple[str, str]:
    request = Request(  # noqa: S310  # Fixed HTTPS boards.
        url, data=data, headers={"User-Agent": USER_AGENT, **(headers or {})}
    )
    host = urlsplit(url).hostname or ""
    for attempt, delay in enumerate((*RETRY_DELAYS, None)):
        if gap := HOST_GAPS.get(host):
            _pace(host, gap)
        _check_budget()
        try:
            with urlopen(request, timeout=15) as response:  # noqa: S310  # Fixed HTTPS boards.
                return response.read().decode("utf-8-sig"), response.url
        except HTTPError as error:
            if error.code not in RETRYABLE_STATUS or delay is None:
                raise
            retry_after = error.headers.get("Retry-After")
            if error.code == HTTP_TOO_MANY_REQUESTS and host in HOST_GAPS:
                _cool_down(host, delay, retry_after)
            _backoff(delay, retry_after)
        except (URLError, TimeoutError, ConnectionError):
            if delay is None or attempt >= NETWORK_RETRIES:
                raise
            _backoff(delay)
    raise AssertionError  # pragma: no cover


def _post_json(url: str, payload: dict[str, object]) -> str:
    return _get(
        url,
        {
            "Content-Type": "application/json",
            "Accept": "application/json",
            "User-Agent": USER_AGENT,
        },
        data=json.dumps(payload, separators=(",", ":")).encode(),
    )


def _classify_postings(
    postings: Iterable[Job], read_description: Callable[[str], str]
) -> dict[str, Job]:
    jobs: dict[str, Job] = {}
    with ContextPool(max_workers=4) as pool:
        pending: list[tuple[Job, Future[str]]] = []
        for posting in postings:
            title = unescape(posting["title"]).strip()
            if not posting["location"]:
                continue
            category = _category(title)
            job = posting.copy()
            job["title"] = title
            job["category"] = category
            if category:
                jobs[job["url"]] = job
            elif _needs_description(title):
                if (cached := _cached_verdict(job)) is not None:
                    if cached:
                        job["category"] = cached
                        job["weak"] = True
                        jobs[job["url"]] = job
                    continue
                pending.append((job, pool.submit(read_description, job["url"])))
        for job, detail in pending:
            try:
                description = detail.result()
            except SOURCE_ERRORS as error:
                # Let the refresh keep the last known category for this listing.
                LOGGER.warning(
                    "Could not check description for %s: %s", job["url"], error
                )
                job["unchecked"] = True
                jobs[job["url"]] = job
                continue
            category = _category(job["title"], description=description)
            _remember_verdict(job, category)
            if category:
                job["category"] = category
                job["weak"] = True
                jobs[job["url"]] = job
    return jobs


def _read_html_description(url: str) -> str:
    html = _get(url, {"User-Agent": USER_AGENT})
    main = re.search(r"<main\b[^>]*>(.*?)</main>", html, re.DOTALL | re.IGNORECASE)
    return re.sub(
        r"<(script|style|nav)\b[^>]*>.*?</\1>",
        " ",
        main[1] if main else html,
        flags=re.DOTALL | re.IGNORECASE,
    )


def _or_empty(read: Callable[[str], str], url: str) -> str:
    """Read a listing page, or return nothing when it cannot be read."""
    try:
        return read(url)
    except SOURCE_ERRORS as error:
        LOGGER.warning("Could not check listing description for %s: %s", url, error)
        return ""


def _html_description(url: str) -> str:
    """Read a listing page, or return nothing when it cannot be read."""
    return _or_empty(_read_html_description, url)


def _squash(text: str) -> str:
    return re.sub(r"[^a-z0-9]", "", text.casefold())


def _job_posting(markup: str) -> dict[str, object] | None:
    """Read a schema.org JobPosting from a public listing page."""
    for block in re.findall(
        r'<script type="application/ld\+json"[^>]*>(.*?)</script>', markup, re.DOTALL
    ):
        data = json.loads(block)
        if isinstance(data, dict) and data.get("@type") == "JobPosting":
            return data
    return None


def _pages[T](read: Callable[[int], tuple[int, list[T]]]) -> Iterator[T]:
    total, rows = read(0)
    offset = 0
    while True:
        yield from rows
        offset += len(rows)
        if offset >= total:
            return
        if not rows:
            msg = f"Job board returned an empty page at offset {offset} of {total}"
            raise ValueError(msg)
        _, rows = read(offset)


def _city(location: str) -> str:
    city = location.partition(",")[0].strip()
    return _polish_cities(city) or city


def _polish_cities(location: str) -> str:
    names = {
        "warsaw": "Warsaw",
        "warszawa": "Warsaw",
        "krakow": "Kraków",
        "kraków": "Kraków",
        "cracow": "Kraków",
        "wroclaw": "Wrocław",
        "wrocław": "Wrocław",
        "katowice": "Katowice",
        "gdansk": "Gdańsk",
        "gdynia": "Gdynia",
        "sopot": "Sopot",
        "bydgoszcz": "Bydgoszcz",
        "torun": "Toruń",
        "toruń": "Toruń",
        "gdańsk": "Gdańsk",
        "lodz": "Łódź",
        "łódź": "Łódź",
        "olsztyn": "Olsztyn",
        "poznan": "Poznań",
        "poznań": "Poznań",
        "rzeszow": "Rzeszów",
        "rzeszów": "Rzeszów",
    }
    words = re.findall(r"[^\W_]+", location.casefold())
    cities = dict.fromkeys(names[word] for word in words if word in names)
    return ", ".join(cities) or ("Poland" if {"poland", "polska"} & set(words) else "")


def _add_job(  # noqa: PLR0913
    jobs: dict[str, Job],
    employer: str,
    title: str,
    location: str,
    url: str,
    *,
    updated: str = "",
    description: str = "",
) -> None:
    title = unescape(title).strip()
    category = _category(title, description=description)
    if category and location:
        jobs[url] = Job(
            title=title,
            employer=employer,
            location=location,
            category=category,
            updated=updated,
            url=url,
        )


class BoardLinks(HTMLParser):
    """Extract link titles from a board without running its scripts."""

    def __init__(self) -> None:
        """Initialize the current anchor and completed job links."""
        super().__init__()
        self.links: dict[str, str] = {}
        self._href = ""
        self._title: list[str] = []
        self._ignore = False

    @override
    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        """Start a visible anchor and skip embedded location metadata."""
        values = dict(attrs)
        if tag == "a":
            self._href = values.get("href") or ""
            self._title.clear()
            self._ignore = False
        elif tag == "span" and values.get("class") == "job__meta":
            self._ignore = True

    @override
    def handle_data(self, data: str) -> None:
        """Collect the title text from the current anchor."""
        if self._href and not self._ignore and data.strip():
            self._title.append(data.strip())

    @override
    def handle_endtag(self, tag: str) -> None:
        """Save the first visible title for each destination."""
        if tag == "a" and self._href:
            if self._title:
                self.links.setdefault(self._href, " ".join(self._title))
            self._href = ""


def _links(html: str) -> dict[str, str]:
    parser = BoardLinks()
    parser.feed(html)
    return parser.links
