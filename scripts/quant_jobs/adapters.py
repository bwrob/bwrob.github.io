"""Public employer board adapters: each returns that board's matching Polish jobs."""

import json
import logging
import random
import re
import shutil
import subprocess
import time
from collections.abc import Callable, Generator, Iterable, Iterator
from concurrent.futures import Future, ThreadPoolExecutor
from contextlib import contextmanager
from contextvars import ContextVar, copy_context
from datetime import UTC, datetime, timedelta
from functools import cache
from html import unescape
from html.parser import HTMLParser
from importlib import import_module
from threading import Lock
from typing import NotRequired, TypedDict, cast, override
from urllib.error import HTTPError, URLError
from urllib.parse import parse_qs, quote, unquote, urlencode, urljoin, urlsplit
from urllib.request import Request, urlopen
from xml.etree import ElementTree as ET

from scripts.quant_jobs.models import Job

LOGGER = logging.getLogger(__name__)
UBS_BOARD = "https://jobs.ubs.com/TGnewUI/Search/home/HomeWithPreLoad"
UBS_PARAMS = {"partnerid": "25008", "siteid": "5012"}
GREENHOUSE = "https://boards-api.greenhouse.io/v1/boards"
POINT72_API = f"{GREENHOUSE}/point72/jobs"
HSBC_PORTAL = "https://portal.careers.hsbc.com"
BNY_PORTAL = "https://eofe.fa.us2.oraclecloud.com"
BNY_SITE = "BNY-Careers"
JPM_PORTAL = "https://jpmc.fa.oraclecloud.com"
ING_PORTAL = "https://careers.ing.com"
CITI_PORTAL = "https://jobs.citi.com"
STATE_PORTAL = "https://statestreet.wd1.myworkdayjobs.com"
COMMERZ_PORTAL = "https://recruitment-pl.commerzsystems.com"
BAM_PORTAL = "https://bambusdev.my.site.com"
USER_AGENT = (
    "Mozilla/5.0 (compatible; QuantJobsWatch/1.0; +https://bwrob.dev/quant-jobs-watch/)"
)
ICIMS_MAX_PAGES = 20
JUSTJOIN = "https://justjoin.it"
PRACUJ = "https://www.pracuj.pl"
PRACUJ_MAX_PAGES = 10
PWC_PORTAL = "https://kariera.pwc.pl/pl/pl"
JUSTJOIN_MIN_KEY = 5
JUSTJOIN_ALIASES = ("citigroup-", "jp-morgan", "jpmorgan")
JUSTJOIN_SLUGS = re.compile(
    r"quant|actuar|risk|financ(?:ial)?-engineer|valuation|pricing|derivativ|xva|model|kwant"
)
PEKAO_PAGE = 25
PEKAO_MAX_ROWS = 1000
CORNERSTONE_MAX_PAGES = 40
MICHAEL_PAGE_MAX_PAGES = 30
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


class UbsSearchJob(TypedDict):
    """UBS vacancy fields from its listing preload."""

    Questions: list[dict[str, str]]


class GreenhouseJob(TypedDict):
    """The public Greenhouse fields used by the adapter."""

    title: str
    location: dict[str, str]
    updated_at: str
    absolute_url: str
    content: NotRequired[str]


class HsbcPosition(TypedDict):
    """The fields used from HSBC's careers search."""

    id: int
    name: str
    locations: list[str]
    t_update: int | None


class BnyPosition(TypedDict):
    """The fields used from BNY's Oracle careers search."""

    Id: str
    Title: str
    PrimaryLocation: str
    PrimaryLocationCountry: str
    PostedDate: str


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
WORKDAY_GAPS = {"wd1": 3.0, "wd3": 4.0, "wd5": 2.5}
WORKDAY_SITEMAP_LIMIT = 100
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


def _ubs_data(params: dict[str, str]) -> dict[str, object]:
    parser = Preload()
    parser.feed(_get(f"{UBS_BOARD}?{urlencode({**UBS_PARAMS, **params})}"))
    if parser.data is None:
        msg = "UBS listing data missing"
        raise ValueError(msg)
    return cast("dict[str, object]", json.loads(parser.data))


# Corporate-finance and accounting roles that merely mention valuation.
_NOT_QUANT_TITLE = re.compile(
    r"fund accounting|\bM&A\b|deal advisory|real estate|nieruchomo\w+|"
    r"rzeczoznawc\w+|appraisal",
    re.IGNORECASE,
)
_CATEGORIES = {
    "Model validation": re.compile(
        r"model validat\w+|model risk|model review|model assurance|"
        r"model\w* governance and validation|"
        r"walidacj\w+\s+(?:\w+\s+)?model\w*|ryzyk\w*\s+model\w*",
        re.IGNORECASE,
    ),
    "Valuation & pricing": re.compile(
        r"\bvaluations?\b|(?:derivative|quantitative) pricing|"
        r"independent price verification|\bipv\b|\bwycen\w*\s+"
        r"(?:instrument\w*|portfel\w*|derywat\w*|papier\w*|aktyw\w*)",
        re.IGNORECASE,
    ),
    "Risk modelling": re.compile(
        r"\bmodel\w*\b.*\brisk\b|\brisk\b.*\bmodel\w*\b|stress test|"
        r"\bcredit loss\b.*\b(?:model\w*|forecast\w*)\b|"
        r"\b(?:model\w*|scoring)\b.*\bifrs[ -]?9\b|"
        r"\bifrs[ -]?9\b.*\b(?:model\w*|scoring)\b|"
        r"credit scenario|loss model\w*|budow\w* model\w*|scenario engineering|"
        r"counterparty credit risk|"
        r"model\w*\s+(?:(?:monitorowan|rozwoj|rozwoju)\w*\s+)?ryzyk\w*|"
        r"model\w*\s+(?:kredytow|scoringow)\w*|test\w*\s+warunków\s+skrajnych|"
        r"data scientist.*ryzyk\w*|"
        r"market risk(?:\s*/\s*trading risk)?\s+"
        r"(?:(?:senior|junior|lead|intermediate|associate)\s+)?analyst|"
        r"analiz\w* ryzyka (?:rynkowego|finansowego)|\bmodel data analyst\b",
        re.IGNORECASE,
    ),
    "Quant research & analysis": re.compile(
        r"\bquant\b|\bquant(?:it)?ative\b|"  # spellchecker:disable-line
        r"systematic research|systematic strategist|"
        r"\balgorithmic trader\b|(?<!sales )\btrader\b|"
        r"algorithmic trading.*\b(?:analyst|researcher|trader)\b|"
        r"\b(?:analyst|researcher|trader)\b.*algorithmic trading|"
        r"microstructure researcher|kwantytatywn\w*|ilościow\w*.*ryzyk\w*",
        re.IGNORECASE,
    ),
    "Actuarial & insurance pricing": re.compile(
        r"\bactuar\w*|\baktuar\w*|\btaryfikacj\w*|reinsurance pricing|"
        r"insurance pricing|head of pricing|wycen\w*\s+produkt\w*|"
        r"wycen\w*\s+ryzyka\s+ubezpieczeniow\w*",
        re.IGNORECASE,
    ),
}


_ENGINEERING_TITLE = re.compile(
    # Model developers retain their modelling category.
    r"(?<!model )\bdeveloper\b|\b(?:programist\w*|software engineering|"
    r"financial engineer(?:ing)?|murex consultant)\b|"
    r"(?:\b(?:software|python|java|c\+\+|c#|quant(?:itative)?|"
    r"backend|back-end|full[- ]stack|systems?|product|platform|data|devops|technology|"
    r"machine learning|qa|techops)|\.net)"
    r"\s+engineer\b|\b(?:it analyst|engineer, (?:execution|trading)|"
    r"c\+\+(?:\s+\d+)? specialist)\b|"
    r"\binżynier\w*\s+oprogramowania\b",
    re.IGNORECASE,
)
_ENGINEERING_DOMAIN = (
    r"\b(?:quant(?:itative)? (?:risk )?"
    r"(?:developer|development|engineer\w*|research|finance)|"
    r"market (?:microstructure|data|making|risk)|capital markets\s*[-\u2013]?\s*risk|"
    r"financial (?:risk|markets)|risk (?:developer|platform)|"
    r"counterparty (?:credit )?risk|"
    r"(?:algo(?:rithmic)?|systematic|quantitative|electronic|high[- ]frequency|live|"
    r"active and ongoing|fixed[- ]income) trading|"
    r"trading (?:and compliance )?(?:systems?|platforms?|technology|"
    r"infrastructure|tools?|analytics)|"
    r"trade execution|execution technology|"
    r"order (?:execution|routing|gateways?|book|management systems?)|"
    r"portfolio (?:analytics|analysis|construction|optimization|optimisation)|"
    r"derivatives? (?:pricing|analytics|operations|trading)|"
    r"otc (?:derivatives?|product)|"
    r"(?:pricing|valuation) (?:engines?|libraries)|"
    r"(?:risk|pricing|valuation) (?:models?|modelling|modeling)|"
    r"model(?:ing|ling) platform|"
    r"dane rynkowe|danych rynkowych|wycen\w* instrument\w*|aplikacj\w* tradingow\w*|"
    r"model\w* ryzyka|analit\w* portfel\w*)\b"
)
_ENGINEERING_DOMAIN_IN_TITLE = re.compile(_ENGINEERING_DOMAIN, re.IGNORECASE)
# The part of the domain that is quantitative work. The rest of
# _ENGINEERING_DOMAIN (market data, trading systems, order gateways, OTC product
# areas) is finance-specific software engineering, not quant work.
_QUANT_TITLE_DOMAIN = re.compile(
    r"\b(?:quant(?:itative)? (?:risk )?"
    r"(?:developer|development|engineer\w*|research|finance)|"
    r"market microstructure|capital markets\s*[-\u2013]?\s*risk|financial risk|"
    r"market risk|"
    r"risk (?:developer|platform)|"
    r"counterparty (?:credit )?risk|"
    r"(?:algo(?:rithmic)?|systematic|quantitative|high[- ]frequency) trading|"
    r"portfolio (?:analytics|analysis|construction|optimi[sz]ation)|"
    r"derivatives? (?:pricing|analytics)|(?:pricing|valuation) (?:engines?|libraries)|"
    r"(?:risk|pricing|valuation) (?:models?|modelling|modeling)|"
    r"model(?:ing|ling) platform|"
    r"wycen\w* instrument\w*|model\w* ryzyka|analit\w* portfel\w*)\b",
    re.IGNORECASE,
)
# What a generic developer title must show in its description to count as quant
# work. Trading infrastructure alone (order gateways, market data feeds, trading
# platforms) is ordinary software engineering and does not qualify.
_QUANT_DOMAIN = (
    r"\b(?:quant(?:itative)? (?:risk )?"
    r"(?:developer|development|engineer\w*|research|finance|models?|libraries|analytics)|"
    r"market microstructure|capital markets risk|financial risk|"
    r"(?:market|counterparty(?: credit)?) risk (?:models?|engines?|calculations?|"
    r"analytics|measures?)|"
    r"(?:algo(?:rithmic)?|systematic|quantitative|high[- ]frequency) trading "
    r"(?:strategies|research|models?|signals?)|"
    r"portfolio (?:analytics|construction|optimi[sz]ation)|"
    r"derivatives? (?:pricing|analytics|valuation)|"
    r"(?:pricing|valuation) (?:engines?|libraries|models?)|"
    r"(?:risk|pricing|valuation) (?:models?|modelling|modeling)|"
    r"xva|frtb|monte carlo|stochastic|"
    r"model\w* ryzyka|analit\w* portfel\w*)\b"
)
_ENGINEERING_RESPONSIBILITIES = re.compile(
    r"\b(?:build\w*|develop(?:s|ed|ing)?|design\w*|implement\w*|maintain\w*|"
    r"evolv\w*|work on|work within|budow\w*|tworz\w*)\b[^.!?]{0,120}" + _QUANT_DOMAIN,
    re.IGNORECASE,
)
_INVESTMENT_ENGINEERING = re.compile(
    r"\b(?:design\w*|build\w*|develop(?:s|ed|ing)?)\b[^.!?]{0,100}"
    r"\b(?:research products|proprietary research|investment research|"
    r"investment professionals)\b",
    re.IGNORECASE,
)
_RISK_SOFTWARE_WORK = re.compile(
    r"\b(?:build\w*|develop(?:s|ed|ing)?|design\w*|maintain\w*|"
    r"evolv\w*|implement\w*|implementation of)\b[^.!?]{0,105}"
    r"\brisk (?:platforms?|systems?|management software|libraries)\b",
    re.IGNORECASE,
)
_MARKETS_CONTEXT = re.compile(
    r"\b(?:capital markets|counterparty risk|derivatives|margin algorithms|"
    r"(?:traded|market|commodities trade) risk)\b",
    re.IGNORECASE,
)
_TRADING_PLATFORM = re.compile(
    r"\b(?:calypso|front arena|kondor|murex)\b", re.IGNORECASE
)
_RESEARCH_TITLE = re.compile(
    r"\b(?:research (?:analyst|specialist)|(?:power|gas|energy) trader)\b",
    re.IGNORECASE,
)
_COMMODITY_MARKET_RESEARCH = re.compile(
    r"\b(?:develop|build|maintain)\w*\b[^.!?]{0,90}\bforecast(?:ing models|s)\b",
    re.IGNORECASE,
)
_FINANCIAL_RISK_TITLE = re.compile(
    r"\b(?:financial risk|market risk|credit risk|counterparty risk|traded risk|"
    r"investment risk|fund risk|risk management\s*\(fund governance|"
    r"risk (?:analytics|measurement)|risk (?:and|&) capital management|"
    r"capital adequacy|ifrs[ -]?9|irrbb|scoring|metodyk\w* kredytow\w*|"
    r"ryzyk\w* (?:kredytow\w*|rynkow\w*|finansow\w*))\b",
    re.IGNORECASE,
)
_MODEL_VALIDATION_WORK = re.compile(
    r"\b(?:independent validation of [^.!?]{0,40}(?:risk|pricing|valuation) models?|"
    r"validat(?:e|es|ing) [^.!?]{0,30}(?:risk|pricing|valuation) models?|"
    r"(?:projects|work) related to model validation|"
    r"walidacj\w*\s+(?:\w+\s+)?model\w*\s+ryzyka)\b",
    re.IGNORECASE,
)
_FINANCIAL_RISK_WORK = re.compile(
    r"\b(?:develop|oversee|validate|challenge|perform|manage)\w*\b[^.!?]{0,100}"
    r"\b(?:stress testing|valuation models?|risk models?|credit loss models?|"
    r"credit risk scorecards?)\b|"
    r"\bperform\w* impact analys\w* on rwa\b[^.!?]{0,100}\bloan loss provisions\b|"
    r"\bdevelop\w* tools for risk model[ll]?ing\b|"
    r"\b(?:creat|develop|build)\w*[^.!?]{0,100}\brisk-weighted asset calculations\b|"
    r"\bmanag\w*[^.!?]{0,40}\brisk measures\b[^.!?]{0,125}\bstress testing\b|"
    r"\bparametryzacj\w* wskaźnik\w* ostrożnościow\w*[^.!?]{0,150}"
    r"\bsilniku decyzyjnym\b|"
    r"\b(?:budow|tworz|twórz|rozw)[\w-]*\b[^.!?]{0,75}"
    r"\bmodel\w* (?:\w+\s+)?ryzyka\b",
    re.IGNORECASE,
)


class DescriptionText(HTMLParser):
    """Collect readable text from job descriptions."""

    def __init__(self) -> None:
        """Initialize the text buffer."""
        super().__init__()
        self.parts: list[str] = []

    @override
    def handle_data(self, data: str) -> None:
        """Collect text from the current node."""
        self.parts.append(data)

    @override
    def handle_endtag(self, tag: str) -> None:
        """Keep duties and qualifications in separate text blocks."""
        if tag in {"p", "li", "h1", "h2", "h3", "h4", "h5", "h6"}:
            self.parts.append(".")


def _description_category(title: str, description: str, *, engineering: bool) -> str:
    risk = _FINANCIAL_RISK_TITLE.search(title) or (
        engineering and re.search(r"\brisk\b", title, re.IGNORECASE)
    )
    research = _RESEARCH_TITLE.search(title)
    if not description or not (engineering or risk or research):
        return ""
    parser = DescriptionText()
    parser.feed(unescape(description))
    text = " ".join(" ".join(parser.parts).split())
    if engineering and (
        _ENGINEERING_RESPONSIBILITIES.search(text)
        or (_RISK_SOFTWARE_WORK.search(text) and _MARKETS_CONTEXT.search(text))
        or (
            _INVESTMENT_ENGINEERING.search(text)
            and re.search(
                r"\b(?:alternative data|trading|quantitative research)\b",
                text,
                re.IGNORECASE,
            )
        )
    ):
        return "Quant engineering"
    if (
        research
        and _COMMODITY_MARKET_RESEARCH.search(text)
        and re.search(
            r"\b(?:power|gas|energy|commodity|commodities) markets\b",
            text,
            re.IGNORECASE,
        )
    ):
        return "Quant research & analysis"
    if risk and _MODEL_VALIDATION_WORK.search(text):
        return "Model validation"
    if risk and _FINANCIAL_RISK_WORK.search(text):
        return "Quant engineering" if engineering else "Risk modelling"
    return ""


UNFILTERED = False
"""Keep every listing, labelled by what the heuristics made of it (review mode)."""


def set_unfiltered(*, enabled: bool) -> None:
    """Turn review mode on or off for every adapter."""
    global UNFILTERED  # noqa: PLW0603
    UNFILTERED = enabled


# What a listing's description said about it, kept between runs so that each
# board's descriptions are read once rather than every day.
VERDICT_DAYS = 30


class Verdict(TypedDict):
    """The category a description gave a listing ("" if rejected), and when."""

    category: str
    checked: str


_verdicts: dict[str, Verdict] = {}
_verdict_lock = Lock()


def set_verdicts(verdicts: dict[str, Verdict]) -> None:
    """Use these stored verdicts, and record new ones into the same mapping."""
    global _verdicts  # noqa: PLW0603
    _verdicts = verdicts


def _verdict_key(job: Job) -> str:
    return f"{job['url']}\n{job['title']}"


def _cached_verdict(job: Job) -> str | None:
    if UNFILTERED:
        return None
    with _verdict_lock:
        entry = _verdicts.get(_verdict_key(job))
    if entry is None:
        return None
    oldest = datetime.now(UTC).date() - timedelta(days=VERDICT_DAYS)
    if datetime.fromisoformat(entry["checked"]).date() < oldest:
        return None
    return entry["category"]


def _remember_verdict(job: Job, category: str) -> None:
    if UNFILTERED:
        return
    today = datetime.now(UTC).date().isoformat()
    with _verdict_lock:
        _verdicts[_verdict_key(job)] = Verdict(category=category, checked=today)


def _category(title: str, *, description: str = "") -> str:
    category = _heuristic_category(title, description=description)
    if category or not UNFILTERED:
        return category
    return "Excluded" if _NOT_QUANT_TITLE.search(title) else "Unmatched"


def _heuristic_category(title: str, *, description: str = "") -> str:
    if _NOT_QUANT_TITLE.search(title):
        return ""
    engineering = bool(_ENGINEERING_TITLE.search(title))
    if engineering and _QUANT_TITLE_DOMAIN.search(title):
        return "Quant engineering"
    if (engineering and _ENGINEERING_DOMAIN_IN_TITLE.search(title)) or (
        _TRADING_PLATFORM.search(title)
    ):
        return "Markets technology"
    details = _description_category(title, description, engineering=engineering)
    if details == "Quant engineering":
        return details
    return next(
        (
            category
            for category, pattern in _CATEGORIES.items()
            if pattern.search(title)
        ),
        details,
    )


def _needs_description(title: str) -> bool:
    return any(
        pattern.search(title)
        for pattern in (_ENGINEERING_TITLE, _FINANCIAL_RISK_TITLE, _RESEARCH_TITLE)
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


def _ubs_listing(link_id: str) -> list[UbsSearchJob]:
    preload = _ubs_data(
        {
            "PageType": "searchResults",
            "SearchType": "linkquery",
            "LinkID": link_id,
        }
    )
    results = cast("dict[str, object]", preload["searchResultsResponse"])
    container = cast("dict[str, list[UbsSearchJob]] | None", results["Jobs"])
    rows = (container or {}).get("Job") or []
    if len(rows) != results["JobsCount"]:
        msg = f"UBS returned an incomplete listing for board {link_id}"
        raise ValueError(msg)
    return rows


def _ubs_job(request_id: str, fields: dict[str, str], category: str) -> Job | None:
    params = {"PageType": "JobDetails", "jobid": request_id}
    city = "Poland"
    try:
        details = cast("dict[str, object]", _ubs_data(params)["Jobdetails"])
        if details["isActive"] is False:
            return None
        answers = cast("list[dict[str, str]]", details["JobDetailQuestions"])
        city = (
            next(
                (
                    unescape(item["AnswerValue"]).strip()
                    for item in answers
                    if item["VerityZone"] == "formtext2"
                ),
                "Poland",
            )
            or "Poland"
        )
    except SOURCE_ERRORS as error:
        LOGGER.warning("UBS job %s city unavailable: %s", request_id, error)
    city = city.replace("Wroclaw", "Wrocław").replace("Krakow", "Kraków")
    updated = fields.get("lastupdated", "")
    return Job(
        title=unescape(fields["jobtitle"]).strip(),
        employer="UBS",
        location=city,
        category=category,
        updated=datetime.strptime(updated, "%d-%b-%Y")
        .replace(tzinfo=UTC)
        .date()
        .isoformat()
        if updated
        else "",
        url=f"{UBS_BOARD}?{urlencode({**UBS_PARAMS, **params})}",
    )


def _ubs() -> list[Job]:
    # The experienced and internship listings linked from the UBS Poland careers page.
    candidates: dict[str, tuple[dict[str, str], str]] = {}
    for board in ("15600", "15617"):
        for row in _ubs_listing(board):
            fields = {q["QuestionName"]: q["Value"] for q in row["Questions"]}
            request_id = fields["reqid"]
            if (
                not request_id.isdecimal()
                or "poland" not in fields["formtext23"].casefold()
            ):
                continue
            category = _category(
                unescape(fields["jobtitle"]),
                description=fields.get("jobdescription", ""),
            )
            if category:
                candidates[request_id] = (fields, category)
    with ContextPool(max_workers=4) as pool:
        futures = [
            pool.submit(_ubs_job, key, *value) for key, value in candidates.items()
        ]
        return [job for future in futures if (job := future.result()) is not None]


def _greenhouse(employer: str, api: str) -> list[Job]:
    payload = cast(
        "dict[str, list[GreenhouseJob]]", json.loads(_get(f"{api}?content=true"))
    )
    jobs: list[Job] = []
    for source in payload["jobs"]:
        locations = _polish_cities(source["location"]["name"])
        if not locations:
            continue
        title = unescape(source["title"]).strip()
        category = _category(title, description=source.get("content", ""))
        url = urlsplit(source["absolute_url"])
        if (
            category
            and url.scheme == "https"
            and url.hostname
            in {
                "boards.greenhouse.io",
                "job-boards.greenhouse.io",
                "job-boards.eu.greenhouse.io",
                "careers.point72.com",
                "www.squarepoint-capital.com",
            }
        ):
            jobs.append(
                Job(
                    title=title,
                    employer=employer,
                    location=locations,
                    category=category,
                    updated=source["updated_at"][:10],
                    url=url.geturl(),
                )
            )
    return jobs


def _point72() -> list[Job]:
    return _greenhouse("Point72", POINT72_API)


def _qube() -> list[Job]:
    return _greenhouse(
        "Qube Research", f"{GREENHOUSE}/quberesearchandtechnologies/jobs"
    )


def _arini() -> list[Job]:
    return _greenhouse("Arini", f"{GREENHOUSE}/arinicapitalmanagement/jobs")


def _squarepoint() -> list[Job]:
    return _greenhouse("Squarepoint Capital", f"{GREENHOUSE}/squarepointcapital/jobs")


def _xtb() -> list[Job]:
    return _lever("XTB", "xtb")


def _lever(employer: str, board: str) -> list[Job]:
    rows = json.loads(_get(f"https://api.eu.lever.co/v0/postings/{board}?mode=json"))
    jobs: dict[str, Job] = {}
    for row in rows:
        url = row["hostedUrl"]
        location = ", ".join(row["categories"].get("allLocations") or [])
        location = _polish_cities(location or row["categories"]["location"])
        if not (row.get("country") == "PL" or location) or not url.startswith(
            f"https://jobs.eu.lever.co/{board}/"
        ):
            continue
        description = " ".join(
            [
                row["descriptionPlain"],
                *(part["content"] for part in row.get("lists", [])),
            ]
        )
        _add_job(
            jobs,
            employer,
            row["text"],
            location or "Poland",
            url,
            updated=datetime.fromtimestamp(row["createdAt"] / 1000, UTC)
            .date()
            .isoformat(),
            description=description,
        )
    return list(jobs.values())


def _icims(employer: str, portal: str) -> list[Job]:
    """Read an iCIMS career portal's public search pages, keeping Polish roles."""
    jobs: dict[str, Job] = {}
    for page in range(ICIMS_MAX_PAGES):
        markup = _get(f"{portal}/jobs/search?ss=1&in_iframe=1&pr={page}")
        cards = markup.split('<li class="iCIMS_JobCardItem">')[1:]
        if not cards:
            break
        for card in cards:
            link = re.search(
                r'href="([^"]+/jobs/\d+/[^"]+)"[^>]*>\s*<span[^>]*>.*?'
                r"<h3[^>]*>\s*([^<]+)",
                card,
                re.DOTALL,
            )
            where = re.search(r'iCIMS_JobHeaderData">\s*<span[^>]*>\s*([^<]+)', card)
            if not (link and where):
                continue
            places = [
                _polish_cities(place) or ("Poland" if place.startswith("PL") else "")
                for place in where.group(1).split("|")
            ]
            location = ", ".join(dict.fromkeys(place for place in places if place))
            description = re.search(r'class="col-xs-12 description">\s*([^<]+)', card)
            _add_job(
                jobs,
                employer,
                link.group(2),
                location,
                link.group(1).split("?")[0],
                description=description.group(1) if description else "",
            )
    return list(jobs.values())


def _squash(text: str) -> str:
    return re.sub(r"[^a-z0-9]", "", text.casefold())


def _justjoin_tracked(slug: str) -> bool:
    """Whether a posting's company already has its own adapter."""
    if slug.startswith(JUSTJOIN_ALIASES):
        return True
    for name in ADAPTERS:
        key = _squash(name)
        if slug.startswith(f"{name.casefold().replace(' ', '-')}-") or (
            len(key) >= JUSTJOIN_MIN_KEY and _squash(slug).startswith(key)
        ):
            return True
    return False


def _job_posting(markup: str) -> dict[str, object] | None:
    """Read a schema.org JobPosting from a public listing page."""
    for block in re.findall(
        r'<script type="application/ld\+json"[^>]*>(.*?)</script>', markup, re.DOTALL
    ):
        data = json.loads(block)
        if isinstance(data, dict) and data.get("@type") == "JobPosting":
            return data
    return None


def _justjoin() -> list[Job]:
    """Find finance-modelling offers through JustJoin.it's public sitemap.

    Companies with their own adapter are skipped, so this adds only employers
    the other adapters do not cover.
    """
    index = _get(f"{JUSTJOIN}/sitemaps/active-jobs.xml", {"User-Agent": USER_AGENT})
    urls: list[str] = []
    for part in re.findall(r"<loc>([^<]+)</loc>", index):
        urls += re.findall(
            r"<loc>([^<]+/job-offer/[^<]+)</loc>",
            _get(part, {"User-Agent": USER_AGENT}),
        )
    jobs: dict[str, Job] = {}
    failures = 0
    candidates = [
        url
        for url in urls
        if JUSTJOIN_SLUGS.search(url.rsplit("/", 1)[1])
        and not _justjoin_tracked(url.rsplit("/", 1)[1])
    ]
    for url in candidates:
        try:
            posting = _job_posting(_get(url))
        except SOURCE_ERRORS as error:
            LOGGER.warning("JustJoin.it offer %s failed: %s", url, error)
            failures += 1
            continue
        if not posting:
            continue
        organization = cast("dict[str, str]", posting["hiringOrganization"])
        employer = re.sub(
            r"\s+(?:sp\.?\s*z\s*o\.?\s*o\.?|s\.a\.)$",
            "",
            organization["name"],
            flags=re.IGNORECASE,
        ).strip()
        if _justjoin_tracked(f"{employer.casefold().replace(' ', '-')}-"):
            continue
        places = posting["jobLocation"]
        places = places if isinstance(places, list) else [places]
        address = [
            cast("dict[str, dict[str, str]]", place)["address"] for place in places
        ]
        location = ", ".join(
            dict.fromkeys(
                _polish_cities(place.get("addressLocality", "")) or "Poland"
                for place in address
                if place.get("addressCountry") == "PL"
            )
        )
        _add_job(
            jobs,
            employer,
            cast("str", posting["title"]),
            location,
            url,
            updated=cast("str", posting.get("datePosted", ""))[:10],
            description=cast("str", posting.get("description", "")),
        )
    if candidates and failures == len(candidates):
        msg = "JustJoin.it offer pages could not be read"
        raise OSError(msg)
    return list(jobs.values())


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


def _hsbc_page(offset: int) -> tuple[int, list[HsbcPosition]]:
    query = urlencode({"domain": "hsbc.com", "location": "Poland", "start": offset})
    payload = json.loads(
        _get(f"{HSBC_PORTAL}/api/apply/v2/jobs?{query}", {"User-Agent": USER_AGENT})
    )
    return payload["count"], payload["positions"]


def _hsbc() -> list[Job]:
    postings: list[Job] = []
    for row in _pages(_hsbc_page):
        cities = sorted(
            {
                _city(location)
                for location in row["locations"]
                if location.rsplit(",", 1)[-1].strip().casefold() == "poland"
            }
        )
        if not cities:
            continue
        updated = row["t_update"]
        postings.append(
            Job(
                title=row["name"],
                employer="HSBC",
                location=", ".join(cities),
                category="",
                updated=datetime.fromtimestamp(updated, UTC).date().isoformat()
                if updated
                else "",
                url=f"{HSBC_PORTAL}/careers/job/{row['id']}?domain=hsbc.com",
            )
        )
    return list(_classify_postings(postings, _hsbc_description).values())


def _hsbc_description(url: str) -> str:
    endpoint = url.replace("/careers/job/", "/api/apply/v2/jobs/", 1)
    data = json.loads(_get(endpoint, {"User-Agent": USER_AGENT}))
    return cast("str", data["job_description"])


def _oracle_page(portal: str, site: str, offset: int) -> tuple[int, list[BnyPosition]]:
    finder = f"findReqs;siteNumber={site},location=Poland,limit=25,offset={offset}"
    query = urlencode(
        {
            "finder": finder,
            "expand": "requisitionList",
        }
    )
    path = "/hcmRestApi/resources/latest/recruitingCEJobRequisitions"
    payload = json.loads(
        _get(f"{portal}{path}?{query}", {"REST-Framework-Version": "4"})
    )
    page = payload["items"][0]
    return page["TotalJobsCount"], page["requisitionList"]["items"]


def _oracle(employer: str, portal: str, site: str) -> list[Job]:
    jobs: dict[str, Job] = {}
    for row in _pages(lambda offset: _oracle_page(portal, site, offset)):
        title = unescape(row["Title"]).strip()
        category = _category(title)
        if not category or row["PrimaryLocationCountry"] != "PL":
            continue
        job_id = row["Id"]
        jobs[job_id] = Job(
            title=title,
            employer=employer,
            location=_city(row["PrimaryLocation"]),
            category=category,
            updated=row["PostedDate"],
            url=f"{portal}/hcmUI/CandidateExperience/en/sites/{site}/job/{job_id}",
        )
    return list(jobs.values())


def _bny() -> list[Job]:
    return _oracle("BNY", BNY_PORTAL, BNY_SITE)


def _jpmorgan() -> list[Job]:
    return _oracle("JPMorgan", JPM_PORTAL, "CX_1001")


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


class TalentBrew(HTMLParser):
    """Read job links and pagination from a public TalentBrew results page."""

    def __init__(self) -> None:
        """Initialize the result and anchor state."""
        super().__init__()
        self.page: int | None = None
        self.pages: int = 0
        self.links: dict[str, str] = {}
        self._url = ""
        self._title: list[str] = []
        self._heading_done = False

    @override
    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        """Read the job anchor or the results section's paging metadata."""
        values = dict(attrs)
        if values.get("id") == "search-results":
            self.page = int(values.get("data-current-page") or "0")
            self.pages = int(values.get("data-total-pages") or "0")
        href = values.get("href") or ""
        if (
            tag == "a"
            and values.get("data-job-id")
            and re.match(r"^/(?:en/)?job/", href)
        ):
            self._url = href
            self._title.clear()
            self._heading_done = False

    @override
    def handle_data(self, data: str) -> None:
        """Collect the title text before any extra card markup."""
        if self._url and not self._heading_done and data.strip():
            self._title.append(data.strip())

    @override
    def handle_endtag(self, tag: str) -> None:
        """Save the title once the anchor closes."""
        if tag == "h2":
            self._heading_done = True
        if tag == "a" and self._url:
            if self._title:
                self.links.setdefault(self._url, " ".join(self._title))
            self._url = ""


def _talentbrew(
    employer: str, portal: str, page_url: Callable[[int], str]
) -> list[Job]:
    jobs: dict[str, Job] = {}
    page = 1
    while True:
        board = TalentBrew()
        board.feed(_get(page_url(page)))
        if board.page != page:
            msg = f"{employer} jobs page {page} missing or returned the wrong page"
            raise ValueError(msg)
        for link, title in board.links.items():
            city = unquote(link.split("/job/")[1].split("/")[0]).replace("-", " ")
            location = _polish_cities(city) or "Poland"
            _add_job(jobs, employer, title, location, urljoin(portal, link))
        if page >= board.pages:
            return list(jobs.values())
        page += 1


def _ing() -> list[Job]:
    query = urlencode(
        {
            "acm": "ALL",
            "alrpm": "798544",
            "ascf": json.dumps([{"key": "custom_fields.IsHubs", "value": "ING Hubs"}]),
        }
    )
    return _talentbrew(
        "ING Hubs",
        ING_PORTAL,
        lambda page: f"{ING_PORTAL}/en/search-jobs?{query}&p={page}",
    )


def _citi() -> list[Job]:
    return _talentbrew(
        "Citi",
        CITI_PORTAL,
        lambda page: f"{CITI_PORTAL}/location/poland-jobs/287/798544/2/{page}",
    )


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


def _goldman_page(offset: int) -> tuple[int, list[dict[str, object]]]:
    empty_subfilters: list[object] = []
    payload: dict[str, object] = {
        "query": """query GetRoles($searchQueryInput: RoleSearchQueryInput!) {
          roleSearch(searchQueryInput: $searchQueryInput) {
            totalCount
            items { jobTitle externalSource { sourceId } locations { country city } }
          }
        }""",
        "operationName": "GetRoles",
        "variables": {
            "searchQueryInput": {
                "page": {"pageSize": 20, "pageNumber": offset // 20},
                "sort": {"sortStrategy": "RELEVANCE", "sortOrder": "DESC"},
                "filters": [
                    {
                        "filterCategoryType": "LOCATION",
                        "filters": [
                            {"filter": "Poland", "subFilters": empty_subfilters}
                        ],
                    }
                ],
                "experiences": ["EARLY_CAREER", "PROFESSIONAL"],
                "searchTerm": "",
            }
        },
    }
    data = json.loads(
        _post_json("https://api-higher.gs.com/gateway/api/v1/graphql", payload)
    )
    rows = data["data"]["roleSearch"]
    return rows["totalCount"], rows["items"]


class GoldmanPosition(TypedDict):
    """The public role fields returned by Goldman Sachs."""

    jobTitle: str
    externalSource: dict[str, str]
    locations: list[dict[str, str]]


def _goldman() -> list[Job]:
    jobs: dict[str, Job] = {}
    for value in _pages(_goldman_page):
        row = cast("GoldmanPosition", value)
        locations = sorted(
            {
                place["city"]
                for place in row["locations"]
                if place["country"] == "Poland" and place["city"]
            }
        )
        job_id = row["externalSource"]["sourceId"]
        _add_job(
            jobs,
            "Goldman Sachs",
            row["jobTitle"],
            ", ".join(locations),
            f"https://higher.gs.com/roles/{job_id}",
        )
    return list(jobs.values())


def _workday_request(url: str, *, payload: str = "") -> str:
    curl = shutil.which("curl")
    if not curl:
        msg = "The Workday feed requires curl"
        raise OSError(msg)
    post = ["--header", "Content-Type: application/json", "--data", payload]
    # The Workday endpoint can rate-limit the Python HTTP client.
    for attempt, delay in enumerate((*RETRY_DELAYS, None)):
        _workday_pace(url)
        _check_budget()
        result = subprocess.run(  # noqa: S603  # Fixed command and public host.
            [
                curl,
                "--fail",
                "--silent",
                "--show-error",
                "--max-time",
                "15",
                "--user-agent",
                USER_AGENT,
                "--write-out",
                "\n%header{retry-after}",
                *(post if payload else []),
                url,
            ],
            capture_output=True,
            text=True,
            encoding="utf-8",
            check=False,
        )
        body, _, retry_after = result.stdout.rpartition("\n")
        if not result.returncode:
            return body
        status = re.search(r"returned error: (\d{3})", result.stderr)
        status_code = int(status[1]) if status is not None else None
        throttled = status_code in RETRYABLE_STATUS
        network = result.returncode in CURL_NETWORK_ERRORS
        if delay is None or not (throttled or (network and attempt < NETWORK_RETRIES)):
            raise OSError(result.stderr.strip())
        retry_after_header = retry_after.strip()
        if status_code == HTTP_TOO_MANY_REQUESTS:
            _cool_down(f"workday:{_workday_cluster(url)}", delay, retry_after_header)
        _backoff(delay, retry_after_header)
    raise AssertionError  # pragma: no cover


class WorkdayFacet(TypedDict):
    """A location filter, nested filter group, or individual filter value."""

    facetParameter: str
    descriptor: str
    id: str
    values: list["WorkdayFacet"]


class WorkdaySearch(TypedDict):
    """The search results and available filters from a Workday careers site."""

    total: int
    jobPostings: list[dict[str, str]]
    facets: list[WorkdayFacet]


def _workday_search(
    board: str, facets: dict[str, list[str]], offset: int
) -> WorkdaySearch:
    payload = {
        "appliedFacets": facets,
        "limit": 20,
        "offset": offset,
        "searchText": "",
    }
    return json.loads(
        _workday_request(board, payload=json.dumps(payload, separators=(",", ":")))
    )


def _workday_page(
    board: str, facets: dict[str, list[str]], offset: int
) -> tuple[int, list[dict[str, str]]]:
    data = _workday_search(board, facets, offset)
    return data["total"], data["jobPostings"]


def _workday_description(url: str) -> str:
    detail = json.loads(_workday_request(url))
    return cast("str", detail["jobPostingInfo"]["jobDescription"])


def _workday_locations(url: str) -> str:
    """List a posting's Polish cities, or nothing when its details cannot be read."""
    try:
        data = json.loads(_workday_request(url))["jobPostingInfo"]
    except SOURCE_ERRORS as error:
        LOGGER.warning("Could not check Workday locations for %s: %s", url, error)
        return ""
    return _polish_cities(
        ", ".join([data["location"], *(data.get("additionalLocations") or [])])
    )


def _workday(employer: str, root: str, tenant: str, facet: str) -> list[Job]:
    portal, site = root.rsplit("/", 1)
    api = f"{portal}/wday/cxs/{tenant}/{site}"
    if facet == "locations":
        search = _workday_search(f"{api}/jobs", {}, 0)
        filters_found = [
            section
            for group in search["facets"]
            if group["facetParameter"] == "locationMainGroup"
            for section in group["values"]
            if section["facetParameter"] == "locations"
        ]
        if search["total"] and not filters_found:
            msg = f"{employer} Workday feed did not provide its location filters"
            raise ValueError(msg)
        locations = [
            item["id"]
            for section in filters_found
            for item in section["values"]
            if _polish_cities(item["descriptor"])
        ]
        if not locations:
            return []
    else:
        # The Poland option in Workday's Location Country facet.
        locations = ["131d5ac7e3ee4d7b962bdc96e498e412"]
    filters: dict[str, list[str]] = {facet: locations} if facet else {}
    postings: list[Job] = []
    multiple_locations: dict[str, str] = {}
    for row in _pages(lambda offset: _workday_page(f"{api}/jobs", filters, offset)):
        path = row.get("externalPath", "")
        if not path.startswith("/job/"):
            continue
        url = f"{root}{path}"
        locations = row.get("locationsText", "")
        if re.fullmatch(r"\d+ Locations", locations, re.IGNORECASE):
            multiple_locations[url] = f"{api}{path}"
        postings.append(
            Job(
                title=row["title"],
                employer=employer,
                location=_polish_cities(locations)
                or _polish_cities(path.split("/")[2].replace("-", " "))
                or "Poland",
                category="",
                updated="",
                url=url,
            )
        )
    selected = _classify_postings(
        postings, lambda url: _workday_description(f"{api}{url.removeprefix(root)}")
    )
    for url, details in multiple_locations.items():
        if job := selected.get(url):
            job["location"] = _workday_locations(details) or job["location"]
    return list(selected.values())


def _workday_sitemap(employer: str, root: str, tenant: str, facet: str) -> list[Job]:
    """Use public posting pages on boards that fit in Workday's sitemap."""
    sitemap_url = f"{root}/siteMap.xml"
    sitemap = ET.fromstring(_workday_request(sitemap_url))  # noqa: S314  # Public HTTPS sitemap.
    prefix = f"{root}/job/"
    urls = {
        link.text
        for link in sitemap.findall(".//{*}loc")
        if link.text and link.text.startswith(prefix)
    }
    if not urls or len(urls) >= WORKDAY_SITEMAP_LIMIT:
        return _workday(employer, root, tenant, facet)

    postings: list[Job] = []
    descriptions: dict[str, str] = {}
    for url in sorted(urls):
        path = url.removeprefix(prefix)
        place, separator, title_slug = path.partition("/")
        hint = unquote(place).replace("-", " ")
        if separator and not (
            _polish_cities(hint)
            or re.search(r"\b(?:pol|poland)\b", hint, re.IGNORECASE)
        ):
            continue
        title_hint = unquote((title_slug or place).rsplit("_", 1)[0]).replace("-", " ")
        if not (_category(title_hint) or _needs_description(title_hint)):
            continue
        try:
            data = _job_posting(_workday_request(url))
        except OSError as error:
            if any(f"returned error: {code}" in str(error) for code in HTTP_MISSING):
                continue
            raise
        if not data:
            msg = f"{employer} Workday posting data missing for {url}"
            raise ValueError(msg)
        location = data["jobLocation"]
        places = location if isinstance(location, list) else [location]
        addresses = [
            cast("dict[str, dict[str, str]]", place)["address"] for place in places
        ]
        cities = [
            _polish_cities(address["addressLocality"]) or "Poland"
            for address in addresses
            if address["addressCountry"].casefold() in {"poland", "pl", "pol"}
        ]
        descriptions[url] = cast("str", data["description"])
        postings.append(
            Job(
                title=cast("str", data["title"]),
                employer=employer,
                location=", ".join(dict.fromkeys(cities)),
                category="",
                updated=cast("str", data.get("datePosted", ""))[:10],
                url=url,
            )
        )
    return list(_classify_postings(postings, descriptions.__getitem__).values())


def _state_street() -> list[Job]:
    return _workday(
        "State Street", f"{STATE_PORTAL}/Global", "statestreet", "Location_Country"
    )


def _simcorp() -> list[Job]:
    return _workday(
        "SimCorp",
        "https://simcorp.wd3.myworkdayjobs.com/SimCorp_Jobs",
        "simcorp",
        "locationCountry",
    )


def _nasdaq() -> list[Job]:
    return _workday(
        "Nasdaq",
        "https://nasdaq.wd1.myworkdayjobs.com/Global_External_Site",
        "nasdaq",
        "Location_Country",
    )


def _universal_investment() -> list[Job]:
    return _workday_sitemap(
        "Universal Investment",
        "https://universalinvestment.wd3.myworkdayjobs.com/External",
        "universalinvestment",
        "locationCountry",
    )


def _sp_global() -> list[Job]:
    return _workday(
        "S&P Global",
        "https://spgi.wd5.myworkdayjobs.com/SPGI_Careers",
        "spgi",
        "Location_Country",
    )


class PwcPosition(TypedDict):
    """Fields from one posting on the PwC Poland careers site."""

    jobId: str
    title: str
    country: str
    multi_location: list[str]
    postedDate: str


def _pwc_widget(url: str, widget: str) -> dict[str, object]:
    html = _get(url)
    match = re.search(r"\bphApp\.ddo\s*=\s*", html)
    if not match:
        msg = f"PwC careers page did not contain {widget}"
        raise ValueError(msg)
    page, _ = json.JSONDecoder().raw_decode(html, match.end())
    response = page[widget]
    if response["status"] != 200:  # noqa: PLR2004
        msg = f"PwC careers page returned an error for {widget}"
        raise ValueError(msg)
    return response


def _pwc_page(
    offset: int, seen_pages: set[frozenset[str]]
) -> tuple[int, list[PwcPosition]]:
    data = _pwc_widget(
        f"{PWC_PORTAL}/search-results?from={offset}&s=1", "eagerLoadRefineSearch"
    )
    rows = cast("dict[str, list[PwcPosition]]", data["data"])["jobs"]
    page_ids = frozenset(row["jobId"] for row in rows)
    if page_ids in seen_pages:
        msg = f"PwC search repeated a page at offset {offset}"
        raise ValueError(msg)
    seen_pages.add(page_ids)
    return cast("int", data["totalHits"]), rows


class PwcDetail(TypedDict):
    """Fields from the public job-detail widget."""

    jobId: str
    title: str
    country: str
    multi_location: list[dict[str, str]]
    postedDate: str
    jobDescription: str


def _pwc_detail(url: str) -> PwcDetail:
    data = _pwc_widget(url, "jobDetail")
    return cast("dict[str, PwcDetail]", data["data"])["job"]


def _pwc_sitemap() -> set[str]:
    sitemap = ET.fromstring(_get(f"{PWC_PORTAL}/sitemap.xml"))  # noqa: S314  # Public HTTPS sitemap.
    prefix = f"{PWC_PORTAL}/job/"
    job_ids = {
        link.text.removeprefix(prefix).split("/", 1)[0]
        for link in sitemap.findall(".//{*}loc")
        if link.text and link.text.startswith(prefix)
    }
    if not job_ids:
        msg = "PwC jobs missing from the sitemap"
        raise ValueError(msg)
    return job_ids


def _pwc() -> list[Job]:
    seen_pages: set[frozenset[str]] = set()
    listed = list(_pages(lambda offset: _pwc_page(offset, seen_pages)))
    rows = {row["jobId"]: row for row in listed}
    descriptions: dict[str, str] = {}
    if len(rows) < len(listed):
        # The public search can repeat individual jobs across offsets.
        for job_id in sorted(_pwc_sitemap() - rows.keys()):
            try:
                detail = _pwc_detail(f"{PWC_PORTAL}/job/{quote(job_id, safe='')}")
            except HTTPError as error:
                if error.code in HTTP_MISSING:
                    continue  # The sitemap can outlive a closed posting.
                raise
            if detail["jobId"] != job_id:
                msg = f"PwC sitemap returned the wrong posting for {job_id}"
                raise ValueError(msg)
            rows[job_id] = PwcPosition(
                jobId=job_id,
                title=detail["title"],
                country=detail["country"],
                multi_location=[
                    place["location"] for place in detail["multi_location"]
                ],
                postedDate=detail["postedDate"],
            )
            descriptions[job_id] = detail["jobDescription"]
    postings: list[Job] = []
    for job_id, row in rows.items():
        if row["country"] != "Poland":
            continue
        location = _polish_cities(", ".join(row["multi_location"])) or "Poland"
        postings.append(
            Job(
                title=row["title"],
                employer="PwC",
                location=location,
                category="",
                updated=row["postedDate"][:10],
                url=f"{PWC_PORTAL}/job/{quote(job_id, safe='')}",
            )
        )

    def description(url: str) -> str:
        if (job_id := unquote(url.rsplit("/", 1)[1])) in descriptions:
            return descriptions[job_id]
        return _pwc_detail(url)["jobDescription"]

    return list(_classify_postings(postings, description).values())


def _aviva() -> list[Job]:
    return _workday(
        "Aviva",
        "https://aviva.wd1.myworkdayjobs.com/External",
        "aviva",
        "Location_Country",
    )


def _nn() -> list[Job]:
    return _workday(
        "Nationale-Nederlanden",
        "https://nngroup.wd3.myworkdayjobs.com/WDExternal",
        "nngroup",
        "locationCountry",
    )


_WARTA_ROW = re.compile(
    r'<a href="(?P<url>[^"]+Offer\.aspx[^"]+)"[^>]*class="job-offers-listing__item">'
    r'.*?__position">\s*(?P<title>.*?)\s*</div>'
    r".*?</span>\s*(?P<date>\d{2}\.\d{2}\.\d{4})\s*</div>"
    r".*?</span>\s*(?P<city>[^<]*?)\s*</div>",
    re.DOTALL,
)


def _warta() -> list[Job]:
    page = _get("https://www.warta.pl/kariera/oferty-pracy-warta/")
    postings = [
        Job(
            title=row["title"],
            employer="Warta",
            location=_polish_cities(row["city"]),
            category="",
            updated=datetime.strptime(row["date"], "%d.%m.%Y")  # noqa: DTZ007
            .date()
            .isoformat(),
            url=unescape(row["url"]),
        )
        for row in _WARTA_ROW.finditer(page)
    ]
    if not postings:
        msg = "Warta listing rows missing"
        raise ValueError(msg)
    return list(_classify_postings(postings, _read_html_description).values())


def _ig_group() -> list[Job]:
    return _workday(
        "IG Group", "https://ig.wd103.myworkdayjobs.com/EXT_IG", "ig", "locations"
    )


def _oanda() -> list[Job]:
    return _workday(
        "OANDA", "https://oanda.wd10.myworkdayjobs.com/External", "oanda", "locations"
    )


def _innocap() -> list[Job]:
    return _workday(
        "Innocap",
        "https://innocap.wd10.myworkdayjobs.com/Innocap-External-Career-Site",
        "innocap",
        "locations",
    )


def _cmc_markets() -> list[Job]:
    return _workday_sitemap(
        "CMC Markets",
        "https://cmcmarkets.wd3.myworkdayjobs.com/CMC_Markets_Careers",
        "cmcmarkets",
        "locations",
    )


def _franklin_page(offset: int) -> tuple[int, list[dict[str, str]]]:
    root = "https://careers.franklintempleton.com/us/en/search-results"
    query = urlencode({"location": "Poznan, Poland", "from": offset})
    _, marker, data = _get(f"{root}?{query}").partition('"eagerLoadRefineSearch":')
    if not marker:
        msg = "Franklin Templeton search data missing"
        raise ValueError(msg)
    result, _ = json.JSONDecoder().raw_decode(data)
    return result["totalHits"], result["data"]["jobs"]


def _franklin_templeton() -> list[Job]:
    portal = "https://franklintempleton.wd5.myworkdayjobs.com"
    site = f"{portal}/Primary-External-1"
    api = f"{portal}/wday/cxs/franklintempleton/Primary-External-1"
    postings = [
        Job(
            title=row["title"],
            employer="Franklin Templeton",
            location=_polish_cities(row["city"]) or "Poland",
            category="",
            updated=row["postedDate"][:10],
            url=row["applyUrl"].removesuffix("/apply"),
        )
        for row in _pages(_franklin_page)
        if row["country"] == "Poland" and row["applyUrl"].startswith(f"{site}/job/")
    ]
    return list(
        _classify_postings(
            postings, lambda url: _workday_description(f"{api}{url.removeprefix(site)}")
        ).values()
    )


class ConsultingBoard(HTMLParser):
    """Read published job cards and paging links from consulting boards."""

    def __init__(self) -> None:
        """Initialize the page's job cards and page numbers."""
        super().__init__()
        self.luxoft: list[dict[str, str]] = []
        self.alten: dict[str, str] = {}
        self.last_page = 1

    @override
    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        """Decode card metadata and count the available pages."""
        fields = dict(attrs)
        href = fields.get("href") or ""
        if tag == "a" and href.startswith("/jobs?"):
            match = re.search(r"[?&]page=(\d+)", href)
            if match:
                self.last_page = max(self.last_page, int(match[1]))
        label = fields.get("aria-label") or ""
        prefix = "Zobacz szczegóły oferty: "
        if tag == "a" and href.startswith("/jobs/") and label.startswith(prefix):
            self.alten[href] = label.removeprefix(prefix)
        job = fields.get("data-job")
        if job:
            self.luxoft.append(json.loads(job))


def _luxoft() -> list[Job]:
    root = "https://career.luxoft.com"
    jobs: dict[str, Job] = {}
    page = 1
    while True:
        listing = ConsultingBoard()
        listing.feed(_get(f"{root}/jobs?country%5B0%5D=Poland&page={page}"))
        if not listing.luxoft:
            msg = f"Luxoft job cards missing on page {page}"
            raise ValueError(msg)
        for row in listing.luxoft:
            path = row["url"]
            if row["location"] == "Poland" and path.startswith("/jobs/"):
                _add_job(
                    jobs, "Luxoft", row["title"], _city(row["city"]), f"{root}{path}"
                )
        if page >= listing.last_page:
            return list(jobs.values())
        page += 1


def _alten() -> list[Job]:
    root = "https://oferty.alten-polska.pl"
    jobs: dict[str, Job] = {}
    page = 1
    while True:
        html = _get(f"{root}/jobs?page={page}", {"User-Agent": USER_AGENT})
        listing = ConsultingBoard()
        listing.feed(html)
        paging = re.search(r"total:\d+,page:(\d+),pageSize:\d+,totalPages:(\d+)", html)
        if not paging or int(paging[1]) != page:
            msg = f"ALTEN listings or pagination missing for page {page}"
            raise ValueError(msg)
        for path, title in listing.alten.items():
            _add_job(jobs, "ALTEN", title, "Poland", f"{root}{path}")
        if page >= int(paging[2]):
            return list(jobs.values())
        page += 1


def _belvedere() -> list[Job]:
    board = "https://recruiterflow.com/belvedere/jobs"
    html = _get(f"{board}-page-widget")
    _, marker, payload = html.partition("window.jobsList = ")
    if not marker:
        msg = "Belvedere's embedded job list is missing"
        raise ValueError(msg)
    listing, _ = json.JSONDecoder().raw_decode(payload.lstrip())
    jobs: dict[str, Job] = {}
    for location, rows in listing["location"]:
        city = _polish_cities(location)
        if not city:
            continue
        for row in rows:
            url = f"{board}/{int(row['job_id'])}"
            if url in jobs:
                city_list = jobs[url]["location"].split(", ")
                jobs[url]["location"] = ", ".join(dict.fromkeys([*city_list, city]))
                continue
            _add_job(
                jobs,
                "Belvedere Recruitment",
                row["job_name"],
                city,
                url,
                updated=row["last_opened"][:10],
            )
    return list(jobs.values())


def _yard() -> list[Job]:
    root = "https://www.yardcorporate.com"
    html = _get(f"{root}/oferty-pracy")
    cards = re.split(r'<div role="listitem" class="collection-item\b', html)[1:]
    if not cards:
        msg = "Yard Corporate's job cards are missing"
        raise ValueError(msg)
    jobs: dict[str, Job] = {}
    for card in cards:
        link = re.search(r'href="(/jobs/[\w-]+)"', card)
        heading = re.search(r"<h4\b[^>]*>([^<]+)</h4>", card)
        location = re.search(r'class="person-s-function">([^<]+)', card)
        if not (
            link and heading and location and (city := _polish_cities(location[1]))
        ):
            continue
        url = f"{root}{link[1]}"
        title = unescape(heading[1]).strip()
        description = ""
        if _ENGINEERING_TITLE.search(title) and not _heuristic_category(title):
            try:
                detail = _get(url)
                _, marker, body = detail.partition(
                    '<div class="rich-text-block w-richtext">'
                )
                if marker:
                    description = body.split("</div>", 1)[0]
            except SOURCE_ERRORS as error:
                LOGGER.warning(
                    "Could not check Yard Corporate listing %s: %s", url, error
                )
        _add_job(jobs, "Yard Corporate", title, city, url, description=description)
    return list(jobs.values())


def _itds() -> list[Job]:
    root = "https://itds.pl"
    jobs: dict[str, Job] = {}
    page_size = 100
    offset = 0
    while True:
        query = urlencode(
            {
                "per_page": page_size,
                "offset": offset,
                "_fields": "link,date,title,content,class_list",
            }
        )
        rows = json.loads(_get(f"{root}/wp-json/wp/v2/matador-job-listings?{query}"))
        for row in rows:
            classes = row["class_list"]
            if "matador-choose-website-to-publis-poland" not in classes or not row[
                "link"
            ].startswith(f"{root}/it-jobs/"):
                continue
            locations = " ".join(
                field.removeprefix("matador-place-").replace("-", " ")
                for field in classes
                if field.startswith("matador-place-")
            )
            _add_job(
                jobs,
                "ITDS",
                row["title"]["rendered"],
                _polish_cities(locations) or "Poland",
                row["link"],
                updated=row["date"][:10],
                description=row["content"]["rendered"],
            )
        if len(rows) < page_size:
            return list(jobs.values())
        offset += len(rows)


def _wordpress_jobs(endpoint: str, fields: str) -> Iterator[dict[str, object]]:
    page_size = 100
    offset = 0
    while True:
        query = urlencode({"per_page": page_size, "offset": offset, "_fields": fields})
        rows = cast(
            "list[dict[str, object]]",
            json.loads(_get(f"{endpoint}?{query}", {"User-Agent": USER_AGENT})),
        )
        yield from rows
        if len(rows) < page_size:
            return
        offset += len(rows)


def _verita_description(url: str) -> str:
    try:
        html = _get(url)
        markup = re.search(
            r'<script[^>]+class="vhr-jobposting"[^>]*>(.*?)</script>', html, re.DOTALL
        )
        return cast("str", json.loads(markup[1])["description"]) if markup else ""
    except SOURCE_ERRORS as error:
        LOGGER.warning("Could not check Verita HR listing %s: %s", url, error)
        return ""


def _verita() -> list[Job]:
    root = "https://veritahr.com"
    today = datetime.now(UTC).strftime("%Y%m%d")
    jobs: dict[str, Job] = {}
    with ContextPool(max_workers=4) as pool:
        pending: list[tuple[str, str, str, str, Future[str]]] = []
        for row in _wordpress_jobs(
            f"{root}/wp-json/wp/v2/jobs",
            "link,title,date,acf.city,acf.country,acf.valid_until",
        ):
            url = cast("str", row["link"])
            place = cast("dict[str, str]", row["acf"])
            if (
                not url.startswith(f"{root}/job/")
                or not _polish_cities(place["country"])
                or (place["valid_until"] and place["valid_until"] < today)
            ):
                continue
            title = unescape(cast("dict[str, str]", row["title"])["rendered"])
            date = cast("str", row["date"])[:10]
            city = _polish_cities(place.get("city", "")) or "Poland"
            if not _heuristic_category(title) and _ENGINEERING_TITLE.search(title):
                pending.append(
                    (title, city, url, date, pool.submit(_verita_description, url))
                )
            else:
                _add_job(jobs, "Verita HR", title, city, url, updated=date)
        for title, city, url, date, detail in pending:
            _add_job(
                jobs,
                "Verita HR",
                title,
                city,
                url,
                updated=date,
                description=detail.result(),
            )
    return list(jobs.values())


def _sni() -> list[Job]:
    root = "https://www.sniconsulting.net"
    jobs: dict[str, Job] = {}
    for row in _wordpress_jobs(
        f"{root}/wp-json/wp/v2/job", "link,title,date,class_list,content"
    ):
        url = cast("str", row["link"])
        classes = cast("list[str]", row["class_list"])
        if not url.startswith(f"{root}/job/") or "job-locations-poland" not in classes:
            continue
        city = " ".join(
            field.removeprefix("job-locations-").replace("-", " ")
            for field in classes
            if field.startswith("job-locations-")
        )
        _add_job(
            jobs,
            "SNI Consulting",
            cast("dict[str, str]", row["title"])["rendered"],
            _polish_cities(city) or "Poland",
            url,
            updated=cast("str", row["date"])[:10],
            description=cast("dict[str, str]", row["content"])["rendered"],
        )
    return list(jobs.values())


def _mindbox_description(url: str) -> str:
    try:
        html = _get(url)
        main = re.search(r"<main\b[^>]*>(.*?)</main>", html, re.DOTALL)
        return main[1] if main else ""
    except SOURCE_ERRORS as error:
        LOGGER.warning("Could not check Mindbox Group listing %s: %s", url, error)
        return ""


def _mindbox() -> list[Job]:
    root = "https://mindboxgroup.com"
    jobs: dict[str, Job] = {}
    with ContextPool(max_workers=4) as pool:
        pending: list[tuple[str, str, str, Future[str]]] = []
        page = 1
        while True:
            query = urlencode(
                {
                    "view": "job-offer",
                    "featuredView": "null",
                    "page": page,
                    "show": 50,
                    "scope": "job-offer",
                    "sort": "date_desc",
                    "exclude": "",
                    "urlParamsPrefix": "list_",
                    "lang": "en",
                }
            )
            data = json.loads(_get(f"{root}/wp-json/ws-theme/posts-list?{query}"))
            cards = re.findall(
                r"<article\b[^>]*>(.*?)</article>", data["list"], re.DOTALL
            )
            if not cards and data["found_posts"]:
                msg = f"Mindbox Group returned no job cards on page {page}"
                raise ValueError(msg)
            for card in cards:
                link = re.search(r'href="([^"]+)"', card)
                heading = re.search(r"<h2\b[^>]*>([^<]+)</h2>", card)
                location = re.search(r"<p>([^<]+)</p>", card)
                if not (
                    link and heading and location and link[1].startswith(f"{root}/")
                ):
                    continue
                title = unescape(heading[1]).strip()
                city = _polish_cities(location[1])
                if (
                    city
                    and not _heuristic_category(title)
                    and _ENGINEERING_TITLE.search(title)
                ):
                    pending.append(
                        (
                            title,
                            city,
                            link[1],
                            pool.submit(_mindbox_description, link[1]),
                        )
                    )
                else:
                    _add_job(jobs, "Mindbox Group", title, city, link[1])
            if page >= data["max_num_pages"]:
                break
            page += 1
        for title, city, url, detail in pending:
            _add_job(
                jobs, "Mindbox Group", title, city, url, description=detail.result()
            )
    return list(jobs.values())


def _grafton() -> list[Job]:
    root = "https://pl.grafton.com"
    try:
        browser_api = import_module("playwright.sync_api")
    except ImportError as error:
        msg = "Grafton public search requires Playwright"
        raise OSError(msg) from error

    def collect(data: dict[str, object]) -> tuple[int, int]:
        hits = cast("dict[str, object]", data["hits"])
        count = cast("dict[str, int]", hits["total"])["value"]
        rows = cast("list[dict[str, dict[str, list[str | int]]]]", hits["hits"])
        for item in rows:
            row = item["_source"]
            place = _polish_cities(", ".join(map(str, row.get("city_name", []))))
            job_id = int(row["nid"][0])
            _add_job(
                jobs,
                "Grafton Recruitment",
                str(row["title"][0]),
                place,
                f"{root}/pl/node/{job_id}",
                updated=datetime.fromtimestamp(int(row["changed"][0]), UTC)
                .date()
                .isoformat(),
                description=str((row.get("position_description") or [""])[0]),
            )
        return count, len(rows)

    jobs: dict[str, Job] = {}
    endpoint = (
        f"{root}/elasticsearchengine/elasticsearch_index_grafton_pl_grafton/_search"
    )
    try:
        with browser_api.sync_playwright() as playwright:
            browser = playwright.chromium.launch()
            page = browser.new_page()
            with page.expect_response(
                lambda response: response.url == endpoint and response.ok,  # pyrefly: ignore [implicit-any-lambda]
                timeout=15000,
            ) as first:
                page.goto(f"{root}/pl/job-search", wait_until="domcontentloaded")
            total, loaded = collect(first.value.json())
            next_page = page.locator(".jobs-listing-footer").get_by_text(
                "Next", exact=True
            )
            while loaded < total:
                with page.expect_response(
                    lambda response: response.url == endpoint and response.ok,  # pyrefly: ignore [implicit-any-lambda]
                    timeout=15000,
                ) as following:
                    next_page.dispatch_event("click", timeout=10000)
                response = following.value
                _, returned = collect(response.json())
                if not returned or response.request.post_data_json["from"] != loaded:
                    msg = "Grafton public search returned incomplete results"
                    raise ValueError(msg)
                loaded += returned
    except browser_api.Error as error:
        msg = "Grafton public search did not return results"
        raise OSError(msg) from error
    return list(jobs.values())


def _hays() -> list[Job]:
    # The public search page obtains its anonymous session through its own client.
    try:
        browser_api = import_module("playwright.sync_api")
    except ImportError as error:
        msg = "Hays public search requires Playwright"
        raise OSError(msg) from error

    jobs: dict[str, Job] = {}
    try:
        with browser_api.sync_playwright() as playwright:
            browser = playwright.chromium.launch()
            page = browser.new_page()
            url = "https://www.hays.com/en-PL/job-search?q="
            with page.expect_response(
                lambda response: (  # pyrefly: ignore [implicit-any-lambda]
                    response.url.endswith("/jobsweb")
                    and response.ok
                    and response.request.post_data_json["isSponsored"] is False
                    and not response.request.post_data_json["query"]
                ),
                timeout=15000,
            ) as search:
                page.goto(url, wait_until="domcontentloaded", timeout=15000)
            response = search.value
            request = response.request
            results = response.json()["data"]["result"]
            expected = results["pageableCount"]
            seen: set[str] = set()
            next_token = results["nextPageToken"]
            rows = list(results["jobs"] or [])
            while len(rows) < expected:
                if not next_token or next_token in seen:
                    msg = "Hays Poland search returned an incomplete page"
                    raise ValueError(msg)
                seen.add(next_token)
                payload = {**request.post_data_json, "pageToken": next_token}
                response = page.request.post(
                    request.url,
                    data=payload,
                    headers=request.headers,
                    timeout=15000,
                    fail_on_status_code=True,
                )
                results = response.json()["data"]["result"]
                rows.extend(results["jobs"] or [])
                next_token = results["nextPageToken"]
            for row in rows:
                link = row["applicationUrl"]
                if not link or urlsplit(link).hostname != "www.hays.com":
                    continue
                countries = {
                    place["countryCode"]
                    for place in row.get("geoLocations") or []
                    if place.get("countryCode")
                }
                if countries and "PL" not in countries:
                    continue
                locations = (
                    _polish_cities(", ".join(row["locations"] or [])) or "Poland"
                )
                _add_job(
                    jobs,
                    "Hays",
                    row["title"],
                    locations,
                    link,
                    description=row.get("description") or "",
                )
    except browser_api.Error as error:
        msg = "Hays public search did not return results"
        raise OSError(msg) from error
    return list(jobs.values())


def _commerzbank() -> list[Job]:
    jobs: dict[str, Job] = {}
    for row in json.loads(_get(f"{COMMERZ_PORTAL}/json")):
        cities = sorted(
            {
                place.get("city") or "Poland"
                for place in row["locations"]
                if place["country"]["id"] == "PL"
            }
        )
        url = urlsplit(row["url"])
        if url.scheme == "https" and url.hostname == "commerzbank-poland.breezy.hr":
            jobs[url.geturl()] = Job(
                title=row["name"],
                employer="Commerzbank",
                location=", ".join(cities),
                category="",
                url=url.geturl(),
                updated=row["published_date"][:10],
            )
    description = cache(_read_html_description)
    selected = _classify_postings(jobs.values(), description)
    for job in selected.values():
        parser = DescriptionText()
        parser.feed(_or_empty(description, job["url"]))
        text = " ".join(" ".join(parser.parts).split())
        work_location = re.search(r"\bhybrid in ([^.!?]{1,60})", text, re.IGNORECASE)
        if work_location:
            job["location"] = _polish_cities(f"{job['location']}, {work_location[1]}")
    return list(selected.values())


def _balyasny() -> list[Job]:
    html = unquote(_get(f"{BAM_PORTAL}/s/"))
    # Salesforce includes the active public Aura version in its page bootstrap.
    context = re.search(r'\{"ac":.*?"fwuid":.*?"loaded":\{[^}]+\}', html)
    if context is None:
        msg = "Balyasny careers bootstrap missing"
        raise ValueError(msg)
    app = re.search(r'"fwuid":"([^"]+)".*?"loaded":(\{[^}]+\})', context[0])
    if app is None:
        msg = "Balyasny careers version missing"
        raise ValueError(msg)
    empty_filters: list[str] = []
    message = {
        "actions": [
            {
                "id": "1;a",
                "descriptor": "aura://ApexActionController/ACTION$execute",
                "callingDescriptor": "UNKNOWN",
                "params": {
                    "namespace": "",
                    "classname": "BamJobRequisitionInfoDataService",
                    "method": "searchJobRequisitions",
                    "cacheable": True,
                    "isContinuation": False,
                    "params": {
                        "isVendorPortal": False,
                        "site": "BAM Website",
                        "searchKey": "",
                        "locationFilters": empty_filters,
                        "departmentFilter": empty_filters,
                        "availableLocations": empty_filters,
                        "experienceLevelFilter": empty_filters,
                    },
                },
            }
        ]
    }
    body = urlencode(
        {
            "message": json.dumps(message),
            "aura.context": json.dumps(
                {
                    "mode": "PROD",
                    "fwuid": app[1],
                    "app": "siteforce:communityApp",
                    "loaded": json.loads(app[2]),
                    "dn": [],
                    "globals": {},
                    "uad": True,
                }
            ),
            "aura.pageURI": "/s/",
            "aura.token": "null",
        }
    ).encode()
    endpoint = f"{BAM_PORTAL}/s/sfsites/aura?r=2&aura.ApexAction.execute=1"
    result = json.loads(
        _get(endpoint, {"Content-Type": "application/x-www-form-urlencoded"}, data=body)
    )
    jobs: dict[str, Job] = {}
    for row in result["actions"][0]["returnValue"]["returnValue"]:
        locations = _polish_cities(
            ", ".join(
                position["Location__r"]["External_Name__c"]
                for position in row.get("Job_Requisition_Positions__r", [])
                if position.get("Location__r")
            )
        )
        slug = quote(
            f"{row['Job_Req_Title_in_URL__c']}_{row['Requisition_Number__c']}", safe=""
        )
        _add_job(
            jobs,
            "Balyasny",
            row["Publish_Title__c"],
            locations,
            f"{BAM_PORTAL}/s/details?jobReq={slug}",
        )
    return list(jobs.values())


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


def _compatibl() -> list[Job]:
    root = "https://www.compatibl.com/careers/"
    html = _get(root)
    cards = re.findall(
        r'<li class="careerList_vacancy[^"]*" data-category="([^"]+)">(.*?)</li>',
        html,
        re.DOTALL,
    )
    if not cards:
        msg = "CompatibL vacancies missing from the careers page"
        raise ValueError(msg)
    postings: list[Job] = []
    for location, card in cards:
        if not (city := _polish_cities(location)):
            continue
        title = re.search(r'<h3 class="careerList_vacancyName">\s*([^<]+)', card)
        url = next((link for link in _links(card) if link.startswith(root)), None)
        if not title or not url:
            msg = "CompatibL vacancy title or link missing"
            raise ValueError(msg)
        postings.append(
            Job(
                title=title[1],
                employer="CompatibL",
                location=city,
                category="",
                updated="",
                url=url,
            )
        )
    return list(_classify_postings(postings, _read_html_description).values())


def _crisil_posting(url: str, now: datetime, jobs: dict[str, Job]) -> None:
    try:
        posting = _job_posting(_get(url))
    except HTTPError as error:
        if error.code == HTTP_NOT_FOUND:
            return
        raise
    if not posting:
        msg = "Crisil Poland posting data missing on Aplikuj.pl"
        raise ValueError(msg)
    hiring = cast("dict[str, str]", posting["hiringOrganization"])["name"]
    if hiring.casefold() != "crisil poland":
        return
    if (expiry := cast("str", posting.get("validThrough", ""))) and (
        datetime.fromisoformat(expiry) < now
    ):
        return
    address = cast("dict[str, dict[str, str]]", posting["jobLocation"])["address"]
    if address["addressCountry"].casefold() not in {"pl", "poland", "polska"}:
        return
    _add_job(
        jobs,
        "Crisil",
        cast("str", posting["title"]),
        _polish_cities(address["addressLocality"]) or "Poland",
        url,
        updated=cast("str", posting["datePosted"])[:10],
        description=cast("str", posting["description"]),
    )


def _crisil() -> list[Job]:
    """Discover Crisil's Polish ads and verify them on the original job board."""
    root = "https://praca.txo.pl"
    html = _get(f"{root}/pracodawcy/crisil-poland")
    if "Crisil Poland" not in html:
        msg = "Crisil Poland employer profile missing"
        raise ValueError(msg)
    jobs: dict[str, Job] = {}
    now = datetime.now(UTC)
    for path in _links(html):
        if not path.startswith("/ogloszenia/"):
            continue
        links = _links(_get(f"{root}{path}"))
        url = next(
            (
                link
                for link in links
                if link.startswith("https://www.aplikuj.pl/oferta/")
            ),
            None,
        )
        if url:
            _crisil_posting(url, now, jobs)
    return list(jobs.values())


def _stack_call(name: str, arguments: dict[str, object]) -> dict[str, object]:
    payload = {
        "jsonrpc": "2.0",
        "id": 1,
        "method": "tools/call",
        "params": {"name": name, "arguments": arguments},
    }
    response = json.loads(
        _get(
            "https://mcp.trythestack.co",
            {
                "Content-Type": "application/json",
                "Accept": "application/json, text/event-stream",
            },
            data=json.dumps(payload).encode(),
        )
    )
    return response["result"]["structuredContent"]


class StackJob(TypedDict):
    """Listing fields from The Stack's public jobs API."""

    title: str
    slug: str
    company: str
    country: str
    location: str | None
    date_posted: str
    apply_url: str


def _revolut_page(offset: int) -> tuple[int, list[StackJob]]:
    data = _stack_call(
        "search_jobs",
        {"query": "revolut", "country": "Poland", "limit": 25, "offset": offset},
    )
    return cast("int", data["total"]), cast("list[StackJob]", data["jobs"])


def _revolut() -> list[Job]:
    """Track publicly syndicated visa-sponsored tech roles based in Poland."""
    postings: list[Job] = []
    slugs: dict[str, str] = {}
    for row in _pages(_revolut_page):
        url = row["apply_url"]
        if (
            row["company"].casefold() != "revolut"
            or row["country"] != "Poland"
            or not url.startswith("https://www.revolut.com/careers/position/")
        ):
            continue
        slugs[url] = row["slug"]
        postings.append(
            Job(
                title=row["title"],
                employer="Revolut",
                location=_polish_cities(row["location"] or "") or "Poland",
                category="",
                updated=row["date_posted"][:10],
                url=url,
            )
        )

    def description(url: str) -> str:
        return cast("str", _stack_call("get_job", {"slug": slugs[url]})["description"])

    return list(_classify_postings(postings, description).values())


def _successfactors(employer: str, root: str, query: str) -> list[Job]:
    postings: dict[str, Job] = {}
    job_prefix = f"{urlsplit(root).path}/job/"
    offset = 0
    while True:
        html = _get(f"{root}/search/?{query}&startrow={offset}")
        paging = re.search(
            r'class="paginationLabel"[^>]*>[^<]+<b>([\d,]+)\s*[\u2013-]\s*'
            r"([\d,]+)</b>[^<]+<b>([\d,]+)</b>",
            html,
        )
        if not paging:
            msg = f"{employer} could not read job board pagination"
            raise ValueError(msg)
        first, last, total = (int(value.replace(",", "")) for value in paging.groups())
        if first != offset + 1 or last < first:
            msg = f"{employer} returned the wrong jobs page"
            raise ValueError(msg)
        for link, title in _links(html).items():
            if not link.startswith(job_prefix):
                continue
            slug = link.removeprefix(job_prefix).split("/", 1)[0]
            city = _polish_cities(unquote(slug).replace("-", " "))
            url = urljoin(root, link)
            postings[url] = Job(
                title=title,
                employer=employer,
                location=city,
                category="",
                updated="",
                url=url,
            )
        if last >= total:
            return list(
                _classify_postings(postings.values(), _read_html_description).values()
            )
        offset = last


def _michael_page() -> list[Job]:
    """Page through Michael Page Poland's public, server-rendered job list."""
    root = "https://www.michaelpage.pl"
    postings: dict[str, Job] = {}
    for page in range(MICHAEL_PAGE_MAX_PAGES):
        try:
            html = _get(f"{root}/en/jobs?page={page}", {"User-Agent": USER_AGENT})
        except HTTPError as error:
            if error.code == HTTP_NOT_FOUND and page:  # Past the last page.
                break
            raise
        tiles = re.findall(
            r'<h3><a href="(/job-detail/[^"?]+)[^"]*"[^>]*>([^<]+)</a></h3>'
            r'.*?class="job-location">(?:<i[^>]*></i>)?([^<]*)<',
            html,
            re.DOTALL,
        )
        fresh = {urljoin(root, path) for path, _, _ in tiles} - postings.keys()
        if not fresh:
            break
        for path, title, location in tiles:
            url = urljoin(root, path)
            postings[url] = Job(
                title=title,
                employer="Michael Page",
                location=_polish_cities(location.strip()),
                category="",
                updated="",
                url=url,
            )
    return list(_classify_postings(postings.values(), _read_html_description).values())


def _millennium() -> list[Job]:
    """Read Bank Millennium's Cornerstone careers site with its public page token."""
    site = "https://millenniumelearning.csod.com"
    page = _get(f"{site}/ux/ats/careersite/2/home?c=millenniumelearning")
    token = re.search(r'"token":"([^"]+)"', page)
    if not token:
        msg = "Bank Millennium page token missing"
        raise ValueError(msg)
    headers = {
        "Authorization": f"Bearer {token[1]}",
        "Content-Type": "application/json",
    }
    no_filters: list[str] = []
    postings: dict[str, Job] = {}
    descriptions: dict[str, str] = {}
    for number in range(1, CORNERSTONE_MAX_PAGES + 1):
        payload = {
            "careerSiteId": 2,
            "careerSitePageId": 2,
            "pageNumber": number,
            "pageSize": 25,
            "cultureId": 1,
            "cultureName": "en-US",
            "searchText": "",
            "states": no_filters,
            "countryCodes": no_filters,
            "cities": no_filters,
            "customFieldCheckboxKeys": no_filters,
            "customFieldDropdowns": no_filters,
            "customFieldRadios": no_filters,
        }
        data = json.loads(
            _get(
                "https://uk.api.csod.com/rec-job-search/external/jobs",
                headers,
                data=json.dumps(payload, separators=(",", ":")).encode(),
            )
        )["data"]
        rows = data["requisitions"]
        if not rows:
            break
        for row in rows:
            url = (
                f"{site}/ux/ats/careersite/2/home/requisition/"
                f"{row['requisitionId']}?c=millenniumelearning"
            )
            cities = [
                _polish_cities(place.get("city", ""))
                for place in row["locations"]
                if place.get("country") == "PL"
            ]
            descriptions[url] = row.get("externalDescription") or ""
            postings[url] = Job(
                title=row["displayJobTitle"],
                employer="Bank Millennium",
                location=", ".join(dict.fromkeys(filter(None, cities))),
                category="",
                updated="",
                url=url,
            )
    return list(
        _classify_postings(postings.values(), lambda url: descriptions[url]).values()
    )


def _pracuj(employer: str, keyword: str, company: str) -> list[Job]:
    """Read one employer's public Pracuj.pl listings from the search page data."""
    postings: dict[str, Job] = {}
    teasers: dict[str, str] = {}
    groups_seen = 0
    for number in range(1, PRACUJ_MAX_PAGES + 1):
        html = _get(f"{PRACUJ}/praca/{quote(keyword)};kw?pn={number}")
        state = re.search(
            r'<script id="__NEXT_DATA__"[^>]*>(.*?)</script>', html, re.DOTALL
        )
        if not state:
            msg = f"{employer} could not read Pracuj.pl search data"
            raise ValueError(msg)
        queries = json.loads(state[1])["props"]["pageProps"]["dehydratedState"][
            "queries"
        ]
        search = next(
            (
                query["state"]["data"]
                for query in queries
                if query["queryKey"][0] == "jobOffers"
                and query["queryKey"][1]["pn"] == number
                and query["queryKey"][1]["kw"] == [keyword]
                and query["state"]["status"] == "success"
            ),
            None,
        )
        if search is None:
            msg = f"{employer} could not read Pracuj.pl results for page {number}"
            raise ValueError(msg)
        groups = search["groupedOffers"]
        total = search["groupedOffersTotalCount"]
        groups_seen += len(groups)
        if not groups and groups_seen < total:
            msg = f"{employer} Pracuj.pl returned an incomplete search"
            raise ValueError(msg)
        for group in groups:
            if not group["companyName"].casefold().startswith(company.casefold()):
                continue
            for offer in group["offers"]:
                url = offer["offerAbsoluteUri"]
                teasers[url] = group["jobDescription"]
                postings[url] = Job(
                    title=group["jobTitle"],
                    employer=employer,
                    location=_polish_cities(offer["displayWorkplace"]),
                    category="",
                    updated="",
                    url=url,
                )
        if groups_seen >= total:
            break
    else:
        msg = f"{employer} Pracuj.pl search exceeded {PRACUJ_MAX_PAGES} pages"
        raise ValueError(msg)
    return list(
        _classify_postings(postings.values(), lambda url: teasers[url]).values()
    )


def _pekao() -> list[Job]:
    """Page through Pekao's SuccessFactors board, which shows no result totals."""
    root = "https://karieranabank.pl"
    postings: dict[str, Job] = {}
    for offset in range(0, PEKAO_MAX_ROWS, PEKAO_PAGE):
        found = {
            link: title
            for link, title in _links(
                _get(f"{root}/search/?q=&startrow={offset}")
            ).items()
            if link.startswith("/job/")
        }
        if not found.keys() - {urlsplit(url).path for url in postings}:
            break
        for link, title in found.items():
            slug = link.removeprefix("/job/").split("/", 1)[0]
            url = urljoin(root, link)
            postings[url] = Job(
                title=title,
                employer="Bank Pekao",
                location=_polish_cities(unquote(slug).replace("-", " ")),
                category="",
                updated="",
                url=url,
            )
    return list(_classify_postings(postings.values(), _read_html_description).values())


def _nordea() -> list[Job]:
    return _successfactors(
        "Nordea", "https://careers.nordea.com", "q=&locationsearch=Poland"
    )


def _pko() -> list[Job]:
    return _successfactors("PKO Bank Polski", "https://kariera.pkobp.pl", "q=")


def _ey() -> list[Job]:
    return _successfactors(
        "EY", "https://careers.ey.com/ey", "q=&locationsearch=Poland"
    )


def _sap_posting_date(html: str, date_format: str) -> str:
    if stamp := re.search(
        r"Posting Start Date:[^<]*</span>\s*<span[^>]*>([^<]+)", html
    ):
        try:
            return datetime.strptime(stamp[1].strip(), date_format).date().isoformat()  # noqa: DTZ007
        except ValueError:
            return ""
    return ""


def _sap_public_jobs(employer: str, root: str, date_format: str) -> list[Job]:
    """Use the public sitemap and posting pages for SuccessFactors career sites."""
    sitemap = ET.fromstring(_get(f"{root}/sitemap.xml"))  # noqa: S314  # Public HTTPS sitemap.
    urls = {
        link.text
        for link in sitemap.findall(".//{*}loc")
        if link.text and link.text.startswith(f"{root}/job/")
    }
    if not urls:
        msg = f"{employer} jobs missing from the sitemap"
        raise ValueError(msg)
    jobs: dict[str, Job] = {}
    parsed = 0
    skipped_broken = 0
    title_pattern = r'itemprop="title"[^>]*>\s*([^<]+)'
    for url in sorted(urls):
        slug = unquote(urlsplit(url).path.split("/")[2])
        town, _, title_hint = slug.partition("-")
        city = _polish_cities(town)
        if not city:
            continue
        try:
            html, destination = _get_with_url(url)
            title = re.search(title_pattern, html)
            if (
                not title
                and destination != url
                and destination.startswith(f"{root}/job/")
            ):
                # The redirect can return a blank template for a valid posting.
                html = _get(destination)
                title = re.search(title_pattern, html)
        except HTTPError as error:
            if error.code in HTTP_MISSING:
                continue  # The sitemap can outlive a closed posting.
            raise
        if not title:
            broken_page = f'rel="canonical" href="{root}/job///"' in html or (
                destination.startswith(f"{root}/errorpage/")
            )
            if broken_page and not _heuristic_category(title_hint.replace("-", " ")):
                skipped_broken += 1
                # SuccessFactors left a blank or error page for an unrelated role.
                continue
            msg = f"{employer} job title missing from {url}"
            raise ValueError(msg)
        parsed += 1
        _add_job(
            jobs,
            employer,
            title[1],
            city,
            url,
            updated=_sap_posting_date(html, date_format),
        )
    if skipped_broken and not parsed:
        msg = f"{employer} returned no valid job pages ({skipped_broken} broken)"
        raise ValueError(msg)
    return list(jobs.values())


def _standard_chartered() -> list[Job]:
    return _sap_public_jobs(
        "Standard Chartered", "https://jobs.standardchartered.com", "%d/%m/%Y"
    )


def _engie() -> list[Job]:
    return _sap_public_jobs("ENGIE", "https://jobs.engie.com", "%m/%d/%y")


def _capgemini() -> list[Job]:
    root = "https://careers.capgemini.com"
    sitemap = ET.fromstring(_get(f"{root}/sitemap.xml"))  # noqa: S314
    jobs: dict[str, Job] = {}
    seen: set[str] = set()
    topic = re.compile(
        r"\b(?:quant\w*|valuation|wycen\w*|murex|capital markets|trading|"
        r"market risk|financial risk|credit risk|model valida\w*|model risk|"
        r"risk model\w*|walidacj\w* model\w*|derivative\w*)\b",
        re.IGNORECASE,
    )
    for link in sitemap.findall(".//{*}loc"):
        url = link.text or ""
        if not url.startswith(f"{root}/job/"):
            continue
        path, job_id = urlsplit(url).path.strip("/").split("/")[1:3]
        city, _, slug = unquote(path).partition("-")
        title_hint = slug.replace("-", " ")
        if not _polish_cities(city) or not topic.search(title_hint) or job_id in seen:
            continue
        seen.add(job_id)
        html = _get(url)
        heading = re.search(r"<h1\b[^>]*>\s*([^<]+)", html)
        if heading:
            _add_job(
                jobs,
                "Capgemini",
                heading[1],
                _polish_cities(city),
                url,
                description=html,
            )
    return list(jobs.values())


def _erste() -> list[Job]:
    return _workday(
        "Erste Bank Polska",
        "https://erstebp.wd502.myworkdayjobs.com/Kariera",
        "erstebp",
        "",
    )


def _lseg() -> list[Job]:
    return _workday(
        "LSEG", "https://lseg.wd3.myworkdayjobs.com/Careers", "lseg", "locationCountry"
    )


def _raiffeisen() -> list[Job]:
    root = "https://www.rbinternational.com.pl"
    html = _get(f"{root}/kariera/oferty-pracy/", {"User-Agent": USER_AGENT})
    jobs: dict[str, Job] = {}
    blocks = re.findall(
        r'<div class="fxf-subpage-subtitle">(.*?)</div>', html, re.DOTALL
    )
    if 'id="oferty-pracy"' not in html:
        msg = "Raiffeisen vacancies page missing"
        raise ValueError(msg)
    for block in blocks:
        heading = re.search(r"<strong>(.*?)</strong>", block, re.DOTALL)
        if not heading:
            continue
        place = _polish_cities(block)
        for href in _links(block):
            _add_job(
                jobs,
                "Raiffeisen Bank International",
                re.sub(r"<[^>]+>", "", heading[1]).strip(),
                place,
                urljoin(root, href),
            )
    return list(jobs.values())


def _stratslab() -> list[Job]:
    links = _links(_get("https://www.stratslab.com/careers"))
    official = "https://stratslab.traffit.com/public/an/"
    listings = {url: title for url, title in links.items() if url.startswith(official)}
    if not listings:
        msg = "StratsLab listing links missing"
        raise ValueError(msg)
    postings = (
        Job(
            title=title.removesuffix(" Warsaw, Poland"),
            employer="StratsLab",
            location=_polish_cities(title),
            category="",
            updated="",
            url=link,
        )
        for link, title in listings.items()
    )
    return list(_classify_postings(postings, _read_html_description).values())


def _cantor() -> list[Job]:
    root = "https://cantor.tal.net"
    path = (
        "/vx/lang-en-GB/mobile-1/appcentre-ext/brand-4"
        "/candidate/jobboard/vacancy/3/adv/"
    )
    html = _get(root + path)
    if 'id="tile-results-list"' not in html:
        msg = "Cantor Fitzgerald listings missing"
        raise ValueError(msg)
    jobs: dict[str, Job] = {}
    for link, title in _links(html).items():
        if link.startswith(root) and "/opp/" in link:
            _add_job(jobs, "Cantor Fitzgerald", title, _polish_cities(title), link)
    return list(jobs.values())


def _mbank() -> list[Job]:
    data = json.loads(_get("https://www.mbank.pl/api/job-offers/job_offers.json"))
    jobs: dict[str, Job] = {}
    for row in data["jobOffers"]:
        link = row["url"]
        if urlsplit(link).hostname in {"skk.erecruiter.pl", "www.mbank.pl"}:
            _add_job(
                jobs,
                "mBank",
                row["title"],
                _polish_cities(row["location"]) or "Poland",
                link,
                updated=row["publishDate"],
            )
    return list(jobs.values())


def _merge_erecruiter_locations(jobs: dict[str, Job]) -> list[Job]:
    merged: dict[str, Job] = {}
    for link, job in jobs.items():
        requisition = parse_qs(urlsplit(link).query).get("ejoId", [link])[0]
        previous = merged.get(requisition)
        if previous is None:
            merged[requisition] = job
        else:
            cities = {
                city
                for listing in (previous, job)
                for city in listing["location"].split(", ")
            }
            previous["location"] = ", ".join(sorted(cities))
    return list(merged.values())


def _credit_agricole() -> list[Job]:
    root = "https://www.credit-agricole.pl"
    jobs: dict[str, Job] = {}
    page = 1
    while True:
        html = _get(f"{root}/kariera?page={page}", {"User-Agent": USER_AGENT})
        if not re.search(r'id="?mithril-offers', html):
            msg = "Credit Agricole listing table missing"
            raise ValueError(msg)
        for block in re.findall(
            r'<td class="?job"?>(.*?)(?:</td>|<td )', html, re.DOTALL
        ):
            for link, title in _links(block).items():
                if link.startswith("https://skk.erecruiter.pl/Offer.aspx?"):
                    place = re.search(
                        r'<span class="?job__city"?>([^<]+)</span>', block
                    )
                    city = place[1].strip() if place else ""
                    _add_job(
                        jobs,
                        "Credit Agricole",
                        title,
                        _polish_cities(city) or "Poland",
                        link,
                    )
        pages = [
            int(value) for value in re.findall(r'href="?/kariera\?page=(\d+)', html)
        ]
        if page >= max(pages, default=page):
            return _merge_erecruiter_locations(jobs)
        page += 1


def _teamtailor(employer: str, root: str, feed: str = "jobs.rss") -> list[Job]:
    xml = ET.fromstring(_get(f"{root}/{feed}"))  # noqa: S314
    jobs: dict[str, Job] = {}
    for item in xml.findall("./channel/item"):
        location = item.findtext(".//{https://teamtailor.com/locations}country", "")
        if location != "Poland":
            continue
        link = item.findtext("link", "")
        city = item.findtext(".//{https://teamtailor.com/locations}city", "")
        if urlsplit(link).hostname == urlsplit(root).hostname:
            _add_job(
                jobs,
                employer,
                item.findtext("title", ""),
                _polish_cities(city) or "Poland",
                link,
            )
    return list(jobs.values())


def _axpo() -> list[Job]:
    return _teamtailor("Axpo", "https://careers.axpo.com", "pl/jobs.rss")


def _pexapark() -> list[Job]:
    return _teamtailor("Pexapark", "https://jobs.pexapark.com")


class RecruiterRows(HTMLParser):
    """Read eRecruiter listing rows and pagination data attributes."""

    def __init__(self) -> None:
        """Initialize row, column, and pagination state."""
        super().__init__()
        self.page = 0
        self.pages = 0
        self.rows: list[tuple[dict[str, str], list[str]]] = []
        self._row: dict[str, str] = {}
        self._columns: list[str] = []
        self._text: list[str] = []
        self._in_cell = False

    @override
    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        """Collect listing IDs and identify the title and location cells."""
        values = {key: value or "" for key, value in attrs}
        if tag == "tr":
            if values.get("skkresult") == "offer":
                self._row = values
                self._columns = []
            elif "tp" in values:
                self.page = int(values["pn"])
                self.pages = int(values["tp"])
        elif tag == "td" and self._row:
            self._in_cell = True
            self._text.clear()

    @override
    def handle_data(self, data: str) -> None:
        """Collect text while reading an offer cell."""
        if self._in_cell:
            self._text.append(data)

    @override
    def handle_endtag(self, tag: str) -> None:
        """Save each completed cell and offer row."""
        if tag == "td" and self._in_cell:
            self._columns.append(" ".join("".join(self._text).split()))
            self._in_cell = False
        elif tag == "tr" and self._row:
            self.rows.append((self._row, self._columns))
            self._row = {}


def _erecruiter(employer: str, cfg: str) -> list[Job]:
    root = "https://skk.erecruiter.pl"
    postings: dict[str, Job] = {}
    page = 1
    while True:
        params = urlencode(
            {"cfg": cfg, "grid": "rows", "pn": page, "jsoncallback": "callback"}
        )
        body = _get(f"{root}/GetHtml.ashx?{params}").strip()
        listing = RecruiterRows()
        listing.feed(
            json.loads(body.removeprefix("callback(").removesuffix(")"))["htm"]
        )
        if listing.page != page:
            msg = f"{employer} page {page} missing or returned the wrong page"
            raise ValueError(msg)
        for row, columns in listing.rows:
            title, location = columns[0], columns[-1]
            query = urlencode(
                {
                    "oid": row["offerid"],
                    "cfg": cfg,
                    "ejoId": row["externaljobofferid"],
                    "ejorId": row["externaljobofferregionid"],
                    "comId": row["comid"],
                }
            )
            link = f"{root}/Offer.aspx?{query}"
            postings[link] = Job(
                title=title,
                employer=employer,
                location=_polish_cities(location) or "Poland",
                category="",
                updated="",
                url=link,
            )
        if page >= listing.pages:
            return _merge_erecruiter_locations(
                _classify_postings(postings.values(), _read_html_description)
            )
        page += 1


def _kpmg() -> list[Job]:
    return _erecruiter("KPMG", "625d1337e8414c209287807af96b71bc")


def _sgb() -> list[Job]:
    return _erecruiter("SGB-Bank", "1ffcd9b392704db1ad7db09832fcff6f")


def _nest_bank() -> list[Job]:
    # Public eRecruiter feed loaded by the bank's careers page.
    root = "https://offers.erecruiter.pl/skk/company/20132515/offers.xml"
    feed_hash = (
        "F7EC94CF0631393C26E20938F054EF7C95EABBDA77B0B23D2312A8932C3CC27B69"
        "D2B1720D2AD6A4C5B2F6AD82421FF5730254B194C3200DA63307C15A29EAC3"
    )
    xml = ET.fromstring(_get(f"{root}?hash={feed_hash}"))  # noqa: S314
    if xml.tag != "jobs":
        msg = "Nest Bank job feed missing"
        raise ValueError(msg)
    jobs: dict[str, Job] = {}
    for row in xml.findall("job"):
        link = row.findtext("urlWithLayout", "")
        if not link.startswith("https://skk.erecruiter.pl/Offer.aspx?"):
            continue
        _add_job(
            jobs,
            "Nest Bank",
            row.findtext("title", ""),
            _polish_cities(row.findtext("location", "")),
            link,
            updated=row.findtext("publishDate", ""),
        )
    return list(jobs.values())


def _ergo_technology_services() -> list[Job]:
    root = "https://ets-career.com/"
    postings: dict[str, Job] = {}
    page = 1
    while True:
        html = _get(f"{root}?sf_paged={page}")
        page_count = re.search(r'class="pageNo">Page (\d+) of (\d+)<', html)
        if page_count is None or int(page_count[1]) != page:
            msg = f"ERGO Technology & Services did not return page {page}"
            raise ValueError(msg)
        cards = re.findall(
            r'<div class="jobPos">\s*<a href="(https://ets-career\.com/\?p=\d+)">'
            r"<h3>(.*?)</h3></a>\s*([^<]+)",
            html,
            re.DOTALL,
        )
        if len(cards) != html.count('<div class="jobPos">'):
            msg = (
                f"ERGO Technology & Services did not return usable cards on page {page}"
            )
            raise ValueError(msg)
        for link, title, location in cards:
            postings[link] = Job(
                title=title,
                employer="ERGO Technology & Services",
                location=_polish_cities(unescape(location)),
                category="",
                updated="",
                url=link,
            )
        if page >= int(page_count[2]):
            break
        page += 1
    description = cache(_read_html_description)
    selected = _classify_postings(postings.values(), description)
    jobs: dict[str, Job] = {}
    for job in selected.values():
        application = next(
            (
                link
                for link in _links(_or_empty(description, job["url"]))
                if link.startswith(
                    "https://system.erecruiter.pl/FormTemplates/RecruitmentForm.aspx?"
                )
            ),
            job["url"],
        )
        if previous := jobs.get(application):
            cities = previous["location"].split(", ") + job["location"].split(", ")
            previous["location"] = ", ".join(sorted(set(cities), key=str.casefold))
        else:
            jobs[application] = job
    return list(jobs.values())


def _bff() -> list[Job]:
    root = "https://careers.bff.com"
    jobs: dict[str, Job] = {}
    seen: set[str] = set()
    page = 1
    while True:
        html = _get(f"{root}/jobs.php?language=en&page={page}")
        total = re.search(r'id="totalResultsCount">\s*(\d+)', html)
        if total is None:
            msg = "BFF Banking Group listing count missing"
            raise ValueError(msg)
        before = len(seen)
        for card in html.split('<div class="singleResult responsiveOnly"')[1:]:
            listing = next(
                (
                    (urljoin(root, link), title)
                    for link, title in _links(card).items()
                    if urljoin(root, link).startswith(f"{root}/job/view-job.php?")
                ),
                None,
            )
            if listing is None:
                continue
            link, title = listing
            seen.add(link)
            city = re.search(
                r'>\s*Poland\s*</span>[^\r\n]*?class="citySpan">([^<]+)', card
            )
            if city:
                _add_job(
                    jobs,
                    "BFF Banking Group",
                    title,
                    _polish_cities(unescape(city[1])) or unescape(city[1]).strip(),
                    link,
                )
        if len(seen) >= int(total[1]):
            return list(jobs.values())
        if len(seen) == before:
            msg = f"BFF Banking Group returned no new listings on page {page}"
            raise ValueError(msg)
        page += 1


def _pzu_page(offset: int) -> tuple[int, list[dict[str, str]]]:
    root = "https://www.pzu.pl/kariera/oferty-pracy"
    query = urlencode(
        {
            "action": "component_request.action",
            "component.action": "query_offers",
            "component.id": "3752651",
            "page": offset // 10 + 1,
            "perPage": 10,
            "offset": offset,
        }
    )
    data = json.loads(_get(f"{root}?{query}", {"User-Agent": USER_AGENT}))
    return data["queryRecordCount"], data["records"]


def _pzu() -> list[Job]:
    jobs: dict[str, Job] = {}
    for row in _pages(_pzu_page):
        path = row["url"]
        if path.startswith("/kariera/"):
            _add_job(
                jobs,
                "PZU",
                row["position"],
                _polish_cities(row["city"]) or "Poland",
                f"https://www.pzu.pl{path}",
            )
    return list(jobs.values())


class AllianzPosition(TypedDict):
    """The Poland-scoped fields used from the Allianz public board."""

    title: str
    jobId: str
    multi_location: list[str]
    postedDate: str


def _allianz_page(offset: int) -> tuple[int, list[AllianzPosition]]:
    root = "https://careers.allianz.com/global/en/search-results"
    html = _get(
        f"{root}?qcountry=Poland&size=100&from={offset}", {"User-Agent": USER_AGENT}
    )
    match = re.search(r'"eagerLoadRefineSearch":\s*', html)
    if not match:
        msg = "Allianz Poland search data missing"
        raise ValueError(msg)
    data, _ = json.JSONDecoder().raw_decode(html, match.end())
    return data["totalHits"], data["data"]["jobs"]


def _allianz() -> list[Job]:
    jobs: dict[str, Job] = {}
    for row in _pages(_allianz_page):
        location = ", ".join(
            sorted(
                {
                    _polish_cities(place)
                    for place in row["multi_location"]
                    if re.search(r"\bPoland\b", place, re.IGNORECASE)
                }
            )
        )
        _add_job(
            jobs,
            "Allianz",
            row["title"],
            location,
            f"https://careers.allianz.com/global/en/job/{row['jobId']}",
            updated=row["postedDate"][:10],
        )
    return list(jobs.values())


def _jibe_page(root: str, offset: int) -> tuple[int, list[dict[str, dict[str, str]]]]:
    query = urlencode({"location": "Poland", "page": offset // 10 + 1})
    data = json.loads(_get(f"{root}/api/jobs?{query}"))
    return data["totalCount"], data["jobs"]


def _axa() -> list[Job]:
    jobs: dict[str, Job] = {}
    for item in _pages(lambda offset: _jibe_page("https://careers.axa.com", offset)):
        row = item["data"]
        if row["country_code"] != "PL":
            continue
        _add_job(
            jobs,
            "AXA XL",
            row["title"],
            _polish_cities(row["city"]) or "Poland",
            f"https://careers.axa.com/careers-home/jobs/{row['slug']}",
        )
    return list(jobs.values())


def _jibe_jobs(employer: str, root: str) -> list[Job]:
    jobs: dict[str, Job] = {}
    for item in _pages(lambda offset: _jibe_page(root, offset)):
        row = item["data"]
        if row["country_code"] != "PL":
            continue
        _add_job(
            jobs,
            employer,
            row["title"],
            _polish_cities(row["city"]) or "Poland",
            f"{root}/jobs/{row['slug']}",
            updated=row["posted_date"][:10],
            description=row["description"],
        )
    return list(jobs.values())


def _aon() -> list[Job]:
    return _jibe_jobs("Aon", "https://jobs.aon.com")


def _stonex() -> list[Job]:
    return _jibe_jobs("StoneX", "https://join.stonex.com")


def _respect_energy() -> list[Job]:
    root = "https://respect.energy/o-nas/kariera/"
    html = _get(root)
    if "Aktualne oferty pracy" not in html:
        msg = "Respect Energy jobs section missing"
        raise ValueError(msg)
    jobs: dict[str, Job] = {}
    for card in re.findall(
        r'<article class="nm-job-offer-card\b[^>]*>(.*?)</article>', html, re.DOTALL
    ):
        fields = re.search(r"<h3[^>]*>([^<]+)</h3>\s*<p[^>]*>([^<]+)</p>", card)
        if not fields:
            msg = "Respect Energy job card missing title or location"
            raise ValueError(msg)
        for link in _links(card):
            if link.startswith(
                "https://system.erecruiter.pl/FormTemplates/RecruitmentForm.aspx?"
            ):
                _add_job(
                    jobs,
                    "Respect Energy",
                    fields[1],
                    _polish_cities(unescape(fields[2])),
                    link,
                )
    return list(jobs.values())


def _management_solutions() -> list[Job]:
    root = "https://recruiting.managementsolutions.com/"
    html = _get(f"{root}Default.aspx")
    if 'id="MainContent_div1"' not in html:
        msg = "Management Solutions job listings missing"
        raise ValueError(msg)
    jobs: dict[str, Job] = {}
    for entry in re.split(r"<hr\s*/?>", html):
        country = re.search(
            r'id="MainContent_pais\d+"[^>]*>\s*(?:<font[^>]*>)?([^<]+)', entry
        )
        if not country or country[1].strip() != "Poland":
            continue
        location = re.search(
            r'id="MainContent_provincia\d+"[^>]*>\s*(?:<font[^>]*>)?([^<]+)', entry
        )
        city = _polish_cities(unescape(location[1])) if location else "Poland"
        for relative, title in _links(entry).items():
            if not relative.startswith("VerOfertas.aspx?num="):
                continue
            link = urljoin(root, relative)
            _add_job(jobs, "Management Solutions", title, city, link)
            if link in jobs and re.search(
                r'id="MainContent_tipo\d+"[^>]*>\s*(?:<font[^>]*>)?\s*(?:&nbsp;\s*)?Graduate\b',
                entry,
            ):
                jobs[link]["early_career"] = True
    return list(jobs.values())


def _mkm_consulting() -> list[Job]:
    root = "https://www.mkmconsulting.pl"
    board = _get(f"{root}/careers")
    main = re.search(r"<main\b[^>]*>(.*?)</main>", board, re.DOTALL | re.IGNORECASE)
    if main is None:
        msg = "MKM Consulting careers listings missing"
        raise ValueError(msg)
    jobs: dict[str, Job] = {}
    for link, label in _links(main[1]).items():
        if not link.startswith(f"{root}/") or label.casefold() != "learn more":
            continue
        details = _html_description(link)
        parser = DescriptionText()
        parser.feed(details)
        place = re.search(r"\bLocation:\s*([^.!?]+)", " ".join(parser.parts))
        if not place:
            continue
        for apply in _links(details):
            title = parse_qs(urlsplit(apply).query).get("subject", [""])[0]
            if apply.startswith("mailto:careers@mkmconsulting.pl?") and title:
                _add_job(jobs, "MKM Consulting", title, _polish_cities(place[1]), link)
    return list(jobs.values())


class MetPosting(TypedDict):
    """The fields in MET Group's public job listing."""

    id: str
    name: str
    location: dict[str, str]
    releasedDate: str


def _met_page(offset: int) -> tuple[int, list[MetPosting]]:
    root = "https://api.smartrecruiters.com/v1/companies/METGroup/postings"
    query = urlencode({"country": "pl", "limit": 100, "offset": offset})
    payload = json.loads(_get(f"{root}?{query}"))
    return payload["totalFound"], payload["content"]


def _met_description(url: str) -> str:
    job_id = url.rsplit("/", 1)[-1]
    root = "https://api.smartrecruiters.com/v1/companies/METGroup/postings"
    payload = json.loads(_get(f"{root}/{job_id}"))
    return cast("str", payload["jobAd"]["sections"]["jobDescription"]["text"])


def _met_group() -> list[Job]:
    postings = [
        Job(
            title=row["name"],
            employer="MET Group",
            location=_polish_cities(row["location"]["city"]) or "Poland",
            category="",
            updated=row["releasedDate"][:10],
            url=f"https://jobs.smartrecruiters.com/METGroup/{row['id']}",
        )
        for row in _pages(_met_page)
        if row["location"]["country"] == "pl"
    ]
    return list(_classify_postings(postings, _met_description).values())


def _deloitte_page(keyword: str, offset: int) -> tuple[int, list[str]]:
    root = "https://apply.deloittece.com/en_US/careers/SearchJobs"
    url = f"{root}/{quote(keyword)}/?jobRecordsPerPage=10&jobOffset={offset}"
    html = _get(url)
    # A single page of results says "10 results" rather than "Displaying 1 - 10 of N".
    total = re.search(
        r"(?:Displaying\s+\d+\s*-\s*\d+\s+of\s+)?([\d,]+)\s+results\s*</div>", html
    )
    if not total:
        if not offset and "No jobs found" in html:
            return 0, []
        msg = f"Deloitte did not return pagination for {keyword}"
        raise ValueError(msg)
    cards = re.findall(
        r'<article class="article article--result">(.*?)</article>', html, re.DOTALL
    )
    return int(total[1].replace(",", "")), cards


def _deloitte() -> list[Job]:
    root = "https://apply.deloittece.com/en_US/careers/JobDetail/"
    postings: dict[str, Job] = {}
    for keyword in (
        "Financial Risk",
        "Market Risk",
        "Credit Risk",
        "Model Validation",
        "Valuation",
        "Actuarial",
    ):
        for card in _pages(
            lambda offset, keyword=keyword: _deloitte_page(keyword, offset)
        ):
            place = re.search(
                r'class="article__header__text__subtitle"[^>]*>\s*<span>\s*([^<]+)',
                card,
            )
            if not place or not place[1].strip().endswith(" - Poland"):
                continue
            for link, title in _links(card).items():
                if link.startswith(root):
                    postings[link] = Job(
                        title=title,
                        employer="Deloitte",
                        location=_polish_cities(place[1]) or "Poland",
                        category="",
                        updated="",
                        url=link,
                    )
    return list(_classify_postings(postings.values(), _read_html_description).values())


def _bream_trading() -> list[Job]:
    root = "https://breamtrading.com/"
    html = _get(root, {"User-Agent": USER_AGENT})
    careers = re.search(
        r'<section\b[^>]*\bid="careers"[^>]*>(.*?)</section>', html, re.DOTALL
    )
    if careers is None:
        msg = "Bream Trading careers section missing"
        raise ValueError(msg)
    jobs: dict[str, Job] = {}
    for heading in re.findall(r"<h3\b[^>]*>([^<]+)</h3>", careers[1]):
        title = unescape(heading).strip()
        _add_job(
            jobs,
            "Bream Trading",
            title,
            "Warsaw",
            f"{root}#careers:~:text={quote(title)}",
        )
    return list(jobs.values())


def _vistulo() -> list[Job]:
    root = "https://vistulo.com"
    html = _get(f"{root}/roles/")
    if not re.search(r'<button\b[^>]*value="PL"[^>]*aria-pressed="true"', html):
        msg = "Vistulo board did not select Poland"
        raise ValueError(msg)
    postings = (
        Job(
            employer="Vistulo",
            title=title,
            location="Poland",
            category="",
            url=urljoin(root, link),
            updated="",
        )
        for link, title in _links(html).items()
        if re.fullmatch(r"/roles/[0-9a-f-]{36}/[\w-]+/", link)
    )
    return list(_classify_postings(postings, _read_html_description).values())


def _capco() -> list[Job]:
    return _greenhouse("Capco", f"{GREENHOUSE}/capco/jobs")


def _globaldev() -> list[Job]:
    root = "https://apply.workable.com"
    payload = json.loads(_get(f"{root}/api/v1/widget/accounts/globaldevgroup"))
    jobs: dict[str, Job] = {}
    for row in payload["jobs"]:
        if row["country"] != "Poland":
            continue
        url = f"{root}/globaldevgroup/j/{row['shortcode']}/"
        title = row["title"]
        description = _html_description(url)
        if re.search(r"algorithm researcher", title, re.IGNORECASE) and re.search(
            r"high.frequency trading|algorithmic trading", description, re.IGNORECASE
        ):
            title = f"{title} - Algorithmic Trading"
        _add_job(
            jobs,
            "Globaldev Group",
            title,
            _polish_cities(row["city"]) or "Poland",
            url,
            updated=row["published_on"],
            description=description,
        )
    return list(jobs.values())


def _finqbit() -> list[Job]:
    board = "https://finqbit.pl/career/"
    html = _get(board, {"User-Agent": USER_AGENT})
    entries = re.findall(r"<details\b[^>]*>.*?</details>", html, re.DOTALL)
    if not entries:
        msg = "finQbit careers listings missing"
        raise ValueError(msg)
    jobs: dict[str, Job] = {}
    for entry in entries:
        heading = re.search(
            r'class="e-n-accordion-item-title-text"[^>]*>([^<]+)', entry
        )
        if not heading or re.search(r"position\s+closed", entry, re.IGNORECASE):
            continue
        parser = DescriptionText()
        parser.feed(entry)
        details = " ".join(parser.parts)
        location = re.search(r"Location:\s*([^.!?]+)", details, re.IGNORECASE)
        if location:
            title = unescape(heading[1]).strip()
            url = f"{board}#:~:text={quote(title)}"
            _add_job(
                jobs,
                "finQbit",
                title,
                _polish_cities(location[1]),
                url,
                description=details,
            )
    return list(jobs.values())


ADAPTERS: dict[str, Callable[[], list[Job]]] = {
    "UBS": _ubs,
    "Point72": _point72,
    "HSBC": _hsbc,
    "BNY": _bny,
    "ING Hubs": _ing,
    "Citi": _citi,
    "JPMorgan": _jpmorgan,
    "Goldman Sachs": _goldman,
    "Qube Research": _qube,
    "State Street": _state_street,
    "Commerzbank": _commerzbank,
    "Arini": _arini,
    "Balyasny": _balyasny,
    "Luxoft": _luxoft,
    "ALTEN": _alten,
    "SimCorp": _simcorp,
    "Nasdaq": _nasdaq,
    "Nordea": _nordea,
    "Standard Chartered": _standard_chartered,
    "Erste Bank Polska": _erste,
    "Raiffeisen Bank International": _raiffeisen,
    "StratsLab": _stratslab,
    "Cantor Fitzgerald": _cantor,
    "mBank": _mbank,
    "PKO Bank Polski": _pko,
    "Credit Agricole": _credit_agricole,
    "LSEG": _lseg,
    "Axpo": _axpo,
    "KPMG": _kpmg,
    "EY": _ey,
    "PZU": _pzu,
    "Allianz": _allianz,
    "AXA XL": _axa,
    "Belvedere Recruitment": _belvedere,
    "Yard Corporate": _yard,
    "ITDS": _itds,
    "Hays": _hays,
    "Squarepoint Capital": _squarepoint,
    "XTB": _xtb,
    "ENGIE": _engie,
    "Verita HR": _verita,
    "Grafton Recruitment": _grafton,
    "Capgemini": _capgemini,
    "CompatibL": _compatibl,
    "Crisil": _crisil,
    "Revolut": _revolut,
    "Mindbox Group": _mindbox,
    "SNI Consulting": _sni,
    "SGB-Bank": _sgb,
    "Franklin Templeton": _franklin_templeton,
    "BFF Banking Group": _bff,
    "Universal Investment": _universal_investment,
    "Nest Bank": _nest_bank,
    "ERGO Technology & Services": _ergo_technology_services,
    "S&P Global": _sp_global,
    "Aon": _aon,
    "IG Group": _ig_group,
    "PwC": _pwc,
    "OANDA": _oanda,
    "Innocap": _innocap,
    "StoneX": _stonex,
    "Respect Energy": _respect_energy,
    "Management Solutions": _management_solutions,
    "MKM Consulting": _mkm_consulting,
    "MET Group": _met_group,
    "CMC Markets": _cmc_markets,
    "Deloitte": _deloitte,
    "Bream Trading": _bream_trading,
    "Vistulo": _vistulo,
    "Capco": _capco,
    "SEB": lambda: _lever("SEB", "seb"),
    "Globaldev Group": _globaldev,
    "finQbit": _finqbit,
    "Aviva": _aviva,
    "Pexapark": _pexapark,
    "Nationale-Nederlanden": _nn,
    "Warta": _warta,
    "JustJoin.it": _justjoin,
    "Bank Pekao": _pekao,
    "Bank Millennium": _millennium,
    "Alior Bank": lambda: _pracuj("Alior Bank", "alior bank", "alior"),
    "VeloBank": lambda: _pracuj("VeloBank", "velobank", "velobank"),
    "Toyota Bank Polska": lambda: _pracuj(
        "Toyota Bank Polska", "toyota bank polska", "toyota bank"
    ),
    "SMARTT RE": lambda: _pracuj("SMARTT RE", "smartt re", "smartt re"),
    "IPOPEMA Securities": lambda: _pracuj(
        "IPOPEMA Securities", "ipopema securities", "ipopema"
    ),
    "ENEQUANT": lambda: _pracuj("ENEQUANT", "enequant", "enequant"),
    "E.ON Polska": lambda: _pracuj("E.ON Polska", "e.on polska", "e.on polska"),
    "Veolia Energy Contracting": lambda: _pracuj(
        "Veolia Energy Contracting", "veolia energy contracting", "veolia energy"
    ),
    "Tauron Nowa Energia": lambda: _pracuj(
        "Tauron Nowa Energia", "tauron nowa energia", "tauron nowa energia"
    ),
    "BNP Paribas Bank Polska": lambda: _pracuj(
        "BNP Paribas Bank Polska", "bnp paribas bank polska", "bnp paribas bank"
    ),
    "Michael Page": _michael_page,
    "GTS": lambda: _icims("GTS", "https://careers-gtsx.icims.com"),
    "Euroclear": lambda: _oracle(
        "Euroclear", "https://don.fa.em2.oraclecloud.com", "CX_1003"
    ),
}
