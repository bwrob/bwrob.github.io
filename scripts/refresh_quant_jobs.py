"""Read public employer boards and write the Jobs Panel snapshot."""

# ruff: noqa: INP001

import json
import logging
import re
import shutil
import subprocess
from collections.abc import Callable, Iterator
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from html import unescape
from html.parser import HTMLParser
from importlib import import_module
from pathlib import Path
from typing import Annotated, TypedDict, cast, override
from urllib.parse import quote, unquote, urlencode, urljoin, urlsplit
from urllib.request import Request, urlopen

import typer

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
SOURCE_ERRORS = (AttributeError, IndexError, KeyError, OSError, TypeError, ValueError)


class Job(TypedDict):
    """The fields shown for each opening."""

    title: str
    employer: str
    location: str
    category: str
    updated: str
    url: str


class Source(TypedDict):
    """Jobs and metadata from the last successful check of one employer."""

    jobs: list[Job]
    checked: str
    stale: bool


class UbsSearchJob(TypedDict):
    """UBS vacancy fields from its listing preload."""

    Questions: list[dict[str, str]]


class GreenhouseJob(TypedDict):
    """The public Greenhouse fields used by the adapter."""

    title: str
    location: dict[str, str]
    updated_at: str
    absolute_url: str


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


def _get(
    url: str, headers: dict[str, str] | None = None, *, data: bytes | None = None
) -> str:
    request = Request(url, data=data, headers=headers or {})  # noqa: S310  # Fixed HTTPS boards.
    with urlopen(request, timeout=15) as response:  # noqa: S310  # Fixed HTTPS boards.
        return response.read().decode("utf-8-sig")


def _ubs_data(params: dict[str, str]) -> dict[str, object]:
    parser = Preload()
    parser.feed(_get(f"{UBS_BOARD}?{urlencode({**UBS_PARAMS, **params})}"))
    if parser.data is None:
        msg = "UBS listing data missing"
        raise ValueError(msg)
    return cast("dict[str, object]", json.loads(parser.data))


_CATEGORIES = {
    "Model validation": re.compile(
        r"model validat\w+|model risk|model review|model assurance", re.IGNORECASE
    ),
    "Valuation & pricing": re.compile(
        r"\bvaluations?\b|(?:derivative|quantitative) pricing|"
        r"independent price verification|\bipv\b",
        re.IGNORECASE,
    ),
    "Risk modelling": re.compile(
        r"\bmodel\w*\b.*\brisk\b|\brisk\b.*\bmodel\w*\b|stress test|"
        r"credit scenario|transaction monitoring model",
        re.IGNORECASE,
    ),
    "Quant research & analysis": re.compile(
        r"\bquant\b|\bquantitative\b|systematic research|systematic strategist|"
        r"microstructure researcher",
        re.IGNORECASE,
    ),
}


def _category(title: str) -> str:
    for category, pattern in _CATEGORIES.items():
        if pattern.search(title):
            return category
    return ""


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
            category = _category(unescape(fields["jobtitle"]))
            if category:
                candidates[request_id] = (fields, category)
    with ThreadPoolExecutor(max_workers=4) as pool:
        futures = [
            pool.submit(_ubs_job, key, *value) for key, value in candidates.items()
        ]
        return [job for future in futures if (job := future.result()) is not None]


def _greenhouse(employer: str, api: str) -> list[Job]:
    payload = cast("dict[str, list[GreenhouseJob]]", json.loads(_get(api)))
    jobs: list[Job] = []
    for source in payload["jobs"]:
        locations = _polish_cities(source["location"]["name"])
        title = unescape(source["title"]).strip()
        category = _category(title)
        url = urlsplit(source["absolute_url"])
        if (
            locations
            and category
            and url.scheme == "https"
            and url.hostname
            in {
                "boards.greenhouse.io",
                "job-boards.greenhouse.io",
                "job-boards.eu.greenhouse.io",
                "careers.point72.com",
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
        _get(f"{HSBC_PORTAL}/api/apply/v2/jobs?{query}", {"User-Agent": "Mozilla/5.0"})
    )
    return payload["count"], payload["positions"]


def _hsbc() -> list[Job]:
    jobs: dict[int, Job] = {}
    for row in _pages(_hsbc_page):
        title = unescape(row["name"]).strip()
        category = _category(title)
        cities = sorted(
            {
                _city(location)
                for location in row["locations"]
                if location.rsplit(",", 1)[-1].strip().casefold() == "poland"
            }
        )
        if not category or not cities:
            continue
        updated = row["t_update"]
        jobs[row["id"]] = Job(
            title=title,
            employer="HSBC",
            location=", ".join(cities),
            category=category,
            updated=datetime.fromtimestamp(updated, UTC).date().isoformat()
            if updated
            else "",
            url=f"{HSBC_PORTAL}/careers/job/{row['id']}?domain=hsbc.com",
        )
    return list(jobs.values())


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
        "wroclaw": "Wrocław",
        "wrocław": "Wrocław",
        "katowice": "Katowice",
        "gdansk": "Gdańsk",
        "gdańsk": "Gdańsk",
        "lodz": "Łódź",
        "łódź": "Łódź",
        "olsztyn": "Olsztyn",
        "poznan": "Poznań",
        "poznań": "Poznań",
    }
    words = re.findall(r"[^\W_]+", location.casefold())
    cities = dict.fromkeys(names[word] for word in words if word in names)
    return ", ".join(cities) or ("Poland" if "poland" in words else "")


def _add_job(  # noqa: PLR0913
    jobs: dict[str, Job],
    employer: str,
    title: str,
    location: str,
    url: str,
    *,
    updated: str = "",
) -> None:
    title = unescape(title).strip()
    category = _category(title)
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
            "User-Agent": "Mozilla/5.0",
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


def _workday_page(
    board: str, facet: str, offset: int
) -> tuple[int, list[dict[str, str]]]:
    curl = shutil.which("curl")
    if not curl:
        msg = "The Workday feed requires curl"
        raise OSError(msg)
    payload = {
        # The Poland option in Workday's Location Country facet.
        "appliedFacets": {facet: ["131d5ac7e3ee4d7b962bdc96e498e412"]},
        "limit": 20,
        "offset": offset,
        "searchText": "",
    }
    # The Workday endpoint can rate-limit the Python HTTP client.
    result = subprocess.run(  # noqa: S603  # Fixed command and public host.
        [
            curl,
            "--fail",
            "--silent",
            "--show-error",
            "--max-time",
            "15",
            "--header",
            "Content-Type: application/json",
            "--data",
            json.dumps(payload, separators=(",", ":")),
            board,
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    if result.returncode:
        raise OSError(result.stderr.strip())
    data = json.loads(result.stdout)
    return data["total"], data["jobPostings"]


def _workday(employer: str, root: str, tenant: str, facet: str) -> list[Job]:
    portal, site = root.rsplit("/", 1)
    board = f"{portal}/wday/cxs/{tenant}/{site}/jobs"
    jobs: dict[str, Job] = {}
    for row in _pages(lambda offset: _workday_page(board, facet, offset)):
        path = row["externalPath"]
        if not path.startswith("/job/"):
            continue
        location = path.split("/")[2].replace("-", " ")
        _add_job(
            jobs,
            employer,
            row["title"],
            _polish_cities(location) or "Poland",
            f"{root}{path}",
        )
    return list(jobs.values())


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
        html = _get(f"{root}/jobs?page={page}", {"User-Agent": "Mozilla/5.0"})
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


def _hays() -> list[Job]:
    # The public search page obtains its anonymous session through its own client.
    try:
        browser_api = import_module("playwright.sync_api")
    except ImportError as error:
        msg = "Hays public search requires Playwright"
        raise OSError(msg) from error

    jobs: dict[str, Job] = {}
    terms = (
        "quant",
        "quantitative",
        "model validation",
        "model risk",
        "risk modelling",
        "risk modeling",
        "valuation",
        "stress testing",
    )
    try:
        with browser_api.sync_playwright() as playwright:
            browser = playwright.chromium.launch()
            page = browser.new_page()
            for term in terms:
                url = f"https://www.hays.com/en-PL/job-search?{urlencode({'q': term})}"
                with page.expect_response(
                    lambda response, term=term: (  # pyrefly: ignore [implicit-any-lambda]
                        response.url.endswith("/jobsweb")
                        and response.ok
                        and response.request.post_data_json["isSponsored"] is False
                        and response.request.post_data_json["query"].casefold() == term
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
                        msg = f"Hays search returned an incomplete page for {term}"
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
                    locations = (
                        _polish_cities(", ".join(row["locations"] or [])) or "Poland"
                    )
                    _add_job(jobs, "Hays", row["title"], locations, link)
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
            _add_job(
                jobs,
                "Commerzbank",
                row["name"],
                ", ".join(cities),
                url.geturl(),
                updated=row["published_date"][:10],
            )
    return list(jobs.values())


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


def _refresh(
    name: str, adapter: Callable[[], list[Job]], previous: Source | None
) -> Source:
    try:
        jobs = sorted(
            adapter(), key=lambda job: (job["updated"], job["title"]), reverse=True
        )
    except SOURCE_ERRORS as error:
        LOGGER.warning("%s refresh failed: %s", name, error)
        return (
            {**previous, "stale": True}
            if previous
            else Source(jobs=[], checked="", stale=True)
        )
    return Source(
        jobs=jobs, checked=datetime.now(UTC).isoformat(timespec="seconds"), stale=False
    )


def main(
    output: Annotated[Path, typer.Argument(help="Destination for the JSON snapshot.")],
    previous: Annotated[
        Path | None, typer.Option(help="Previously published snapshot.")
    ] = None,
) -> None:
    """Refresh each board independently and retain its last good results on failure."""
    last: dict[str, Source] = {}
    if previous is not None and previous.is_file() and previous.stat().st_size:
        last = json.loads(previous.read_text(encoding="utf-8"))
    adapters = {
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
        "Hays": _hays,
        "SimCorp": _simcorp,
        "Nasdaq": _nasdaq,
    }
    with ThreadPoolExecutor(max_workers=8) as pool:
        pending = {
            name: pool.submit(_refresh, name, adapter, last.get(name))
            for name, adapter in adapters.items()
        }
        snapshot = {name: future.result() for name, future in pending.items()}
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(snapshot, ensure_ascii=False) + "\n", encoding="utf-8")
    for name, source in snapshot.items():
        status = "stale" if source["stale"] else "fresh"
        typer.echo(f"{name}: {len(source['jobs'])} matches ({status})")


if __name__ == "__main__":
    typer.run(main)
