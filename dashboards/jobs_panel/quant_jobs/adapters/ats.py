"""Reusable ATS clients (Workday, Greenhouse, Lever, Oracle, iCIMS, etc.)."""

from __future__ import annotations

import json
import re
import shutil
import subprocess
from collections.abc import Callable, Iterator
from datetime import UTC, datetime
from html import unescape
from html.parser import HTMLParser
from typing import NotRequired, TypedDict, cast, override
from urllib.error import HTTPError
from urllib.parse import parse_qs, quote, unquote, urlencode, urljoin, urlsplit
from xml.etree import ElementTree as ET

from dashboards.jobs_panel.quant_jobs.adapters import http
from dashboards.jobs_panel.quant_jobs.heuristics import (
    _category,
    _heuristic_category,
    _needs_description,
)
from dashboards.jobs_panel.quant_jobs.models import Job

GREENHOUSE = "https://boards-api.greenhouse.io/v1/boards"

ICIMS_MAX_PAGES = 20

PRACUJ = "https://www.pracuj.pl"

PRACUJ_MAX_PAGES = 10

WORKDAY_SITEMAP_LIMIT = 100


class GreenhouseJob(TypedDict):
    """The public Greenhouse fields used by the adapter."""

    title: str
    location: dict[str, str]
    updated_at: str
    absolute_url: str
    content: NotRequired[str]


class BnyPosition(TypedDict):
    """The fields used from BNY's Oracle careers search."""

    Id: str
    Title: str
    PrimaryLocation: str
    PrimaryLocationCountry: str
    PostedDate: str


def _greenhouse(employer: str, api: str) -> list[Job]:
    payload = cast(
        "dict[str, list[GreenhouseJob]]", json.loads(http._get(f"{api}?content=true"))
    )
    jobs: list[Job] = []
    for source in payload["jobs"]:
        locations = http._polish_cities(source["location"]["name"])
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


def _lever(employer: str, board: str) -> list[Job]:
    rows = json.loads(
        http._get(f"https://api.eu.lever.co/v0/postings/{board}?mode=json")
    )
    jobs: dict[str, Job] = {}
    for row in rows:
        url = row["hostedUrl"]
        location = ", ".join(row["categories"].get("allLocations") or [])
        location = http._polish_cities(location or row["categories"]["location"])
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
        http._add_job(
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
        markup = http._get(f"{portal}/jobs/search?ss=1&in_iframe=1&pr={page}")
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
                http._polish_cities(place)
                or ("Poland" if place.startswith("PL") else "")
                for place in where.group(1).split("|")
            ]
            location = ", ".join(dict.fromkeys(place for place in places if place))
            description = re.search(r'class="col-xs-12 description">\s*([^<]+)', card)
            http._add_job(
                jobs,
                employer,
                link.group(2),
                location,
                link.group(1).split("?")[0],
                description=description.group(1) if description else "",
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
        http._get(f"{portal}{path}?{query}", {"REST-Framework-Version": "4"})
    )
    page = payload["items"][0]
    return page["TotalJobsCount"], page["requisitionList"]["items"]


def _oracle(employer: str, portal: str, site: str) -> list[Job]:
    jobs: dict[str, Job] = {}
    for row in http._pages(lambda offset: _oracle_page(portal, site, offset)):
        title = unescape(row["Title"]).strip()
        category = _category(title)
        if not category or row["PrimaryLocationCountry"] != "PL":
            continue
        job_id = row["Id"]
        jobs[job_id] = Job(
            title=title,
            employer=employer,
            location=http._city(row["PrimaryLocation"]),
            category=category,
            updated=row["PostedDate"],
            url=f"{portal}/hcmUI/CandidateExperience/en/sites/{site}/job/{job_id}",
        )
    return list(jobs.values())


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
        board.feed(http._get(page_url(page)))
        if board.page != page:
            msg = f"{employer} jobs page {page} missing or returned the wrong page"
            raise ValueError(msg)
        for link, title in board.links.items():
            city = unquote(link.split("/job/")[1].split("/")[0]).replace("-", " ")
            location = http._polish_cities(city) or "Poland"
            http._add_job(jobs, employer, title, location, urljoin(portal, link))
        if page >= board.pages:
            return list(jobs.values())
        page += 1


def _workday_request(url: str, *, payload: str = "") -> str:
    curl = shutil.which("curl")
    if not curl:
        msg = "The Workday feed requires curl"
        raise OSError(msg)
    post = ["--header", "Content-Type: application/json", "--data", payload]
    # The Workday endpoint can rate-limit the Python HTTP client.
    for attempt, delay in enumerate((*http.RETRY_DELAYS, None)):
        http._workday_pace(url)
        http._check_budget()
        result = subprocess.run(  # noqa: S603  # Fixed command and public host.
            [
                curl,
                "--fail",
                "--silent",
                "--show-error",
                "--max-time",
                "15",
                "--user-agent",
                http.USER_AGENT,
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
        throttled = status_code in http.RETRYABLE_STATUS
        network = result.returncode in http.CURL_NETWORK_ERRORS
        if delay is None or not (
            throttled or (network and attempt < http.NETWORK_RETRIES)
        ):
            raise OSError(result.stderr.strip())
        retry_after_header = retry_after.strip()
        if status_code == http.HTTP_TOO_MANY_REQUESTS:
            http._cool_down(
                f"workday:{http._workday_cluster(url)}",
                max(delay, http.WORKDAY_429_COOLDOWN),
                retry_after_header,
            )
        http._backoff(delay, retry_after_header)
    raise AssertionError  # pragma: no cover


class WorkdayFacet(TypedDict):
    """A location filter, nested filter group, or individual filter value."""

    facetParameter: str
    descriptor: str
    id: str
    values: list[WorkdayFacet]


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
    except http.SOURCE_ERRORS as error:
        http.LOGGER.warning("Could not check Workday locations for %s: %s", url, error)
        return ""
    return http._polish_cities(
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
            if http._polish_cities(item["descriptor"])
        ]
        if not locations:
            return []
    else:
        # The Poland option in Workday's Location Country facet.
        locations = ["131d5ac7e3ee4d7b962bdc96e498e412"]
    filters: dict[str, list[str]] = {facet: locations} if facet else {}
    postings: list[Job] = []
    multiple_locations: dict[str, str] = {}
    for row in http._pages(
        lambda offset: _workday_page(f"{api}/jobs", filters, offset)
    ):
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
                location=http._polish_cities(locations)
                or http._polish_cities(path.split("/")[2].replace("-", " "))
                or "Poland",
                category="",
                updated="",
                url=url,
            )
        )
    selected = http._classify_postings(
        postings, lambda url: _workday_description(f"{api}{url.removeprefix(root)}")
    )
    for url, details in multiple_locations.items():
        if job := selected.get(url):
            job["location"] = _workday_locations(details) or job["location"]
    return list(selected.values())


def _workday_sitemap(employer: str, root: str, tenant: str, facet: str) -> list[Job]:
    """Use public posting pages on boards that fit in Workday's sitemap."""
    sitemap_url = f"{root}/siteMap.xml"
    sitemap = ET.fromstring(  # noqa: S314  # Public HTTPS sitemap.
        _workday_request(sitemap_url)
    )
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
            http._polish_cities(hint)
            or re.search(r"\b(?:pol|poland)\b", hint, re.IGNORECASE)
        ):
            continue
        title_hint = unquote((title_slug or place).rsplit("_", 1)[0]).replace("-", " ")
        if not (_category(title_hint) or _needs_description(title_hint)):
            continue
        try:
            data = http._job_posting(_workday_request(url))
        except OSError as error:
            if any(
                f"returned error: {code}" in str(error) for code in http.HTTP_MISSING
            ):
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
            http._polish_cities(address["addressLocality"]) or "Poland"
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
    return list(http._classify_postings(postings, descriptions.__getitem__).values())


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


def _wordpress_jobs(endpoint: str, fields: str) -> Iterator[dict[str, object]]:
    page_size = 100
    offset = 0
    while True:
        query = urlencode({"per_page": page_size, "offset": offset, "_fields": fields})
        rows = cast(
            "list[dict[str, object]]",
            json.loads(
                http._get(f"{endpoint}?{query}", {"User-Agent": http.USER_AGENT})
            ),
        )
        yield from rows
        if len(rows) < page_size:
            return
        offset += len(rows)


def _successfactors(employer: str, root: str, query: str) -> list[Job]:
    postings: dict[str, Job] = {}
    job_prefix = f"{urlsplit(root).path}/job/"
    offset = 0
    while True:
        html = http._get(f"{root}/search/?{query}&startrow={offset}")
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
        for link, title in http._links(html).items():
            if not link.startswith(job_prefix):
                continue
            slug = link.removeprefix(job_prefix).split("/", 1)[0]
            city = http._polish_cities(unquote(slug).replace("-", " "))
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
                http._classify_postings(
                    postings.values(), http._read_html_description
                ).values()
            )
        offset = last


def _pracuj(employer: str, keyword: str, company: str) -> list[Job]:
    """Read one employer's public Pracuj.pl listings from the search page data."""
    postings: dict[str, Job] = {}
    teasers: dict[str, str] = {}
    groups_seen = 0
    for number in range(1, PRACUJ_MAX_PAGES + 1):
        html = http._get(f"{PRACUJ}/praca/{quote(keyword)};kw?pn={number}")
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
                    location=http._polish_cities(offer["displayWorkplace"]),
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
        http._classify_postings(postings.values(), lambda url: teasers[url]).values()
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
    sitemap = ET.fromstring(  # noqa: S314  # Public HTTPS sitemap.
        http._get(f"{root}/sitemap.xml")
    )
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
        city = http._polish_cities(town)
        if not city:
            continue
        try:
            html, destination = http._get_with_url(url)
            title = re.search(title_pattern, html)
            if (
                not title
                and destination != url
                and destination.startswith(f"{root}/job/")
            ):
                # The redirect can return a blank template for a valid posting.
                html = http._get(destination)
                title = re.search(title_pattern, html)
        except HTTPError as error:
            if error.code in http.HTTP_MISSING:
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
        http._add_job(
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


def _teamtailor(employer: str, root: str, feed: str = "jobs.rss") -> list[Job]:
    xml = ET.fromstring(http._get(f"{root}/{feed}"))  # noqa: S314
    jobs: dict[str, Job] = {}
    for item in xml.findall("./channel/item"):
        location = item.findtext(".//{https://teamtailor.com/locations}country", "")
        if location != "Poland":
            continue
        link = item.findtext("link", "")
        city = item.findtext(".//{https://teamtailor.com/locations}city", "")
        if urlsplit(link).hostname == urlsplit(root).hostname:
            http._add_job(
                jobs,
                employer,
                item.findtext("title", ""),
                http._polish_cities(city) or "Poland",
                link,
            )
    return list(jobs.values())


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
        body = http._get(f"{root}/GetHtml.ashx?{params}").strip()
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
                location=http._polish_cities(location) or "Poland",
                category="",
                updated="",
                url=link,
            )
        if page >= listing.pages:
            return _merge_erecruiter_locations(
                http._classify_postings(postings.values(), http._read_html_description)
            )
        page += 1


def _jibe_page(root: str, offset: int) -> tuple[int, list[dict[str, dict[str, str]]]]:
    query = urlencode({"location": "Poland", "page": offset // 10 + 1})
    data = json.loads(http._get(f"{root}/api/jobs?{query}"))
    return data["totalCount"], data["jobs"]


def _jibe_jobs(employer: str, root: str) -> list[Job]:
    jobs: dict[str, Job] = {}
    for item in http._pages(lambda offset: _jibe_page(root, offset)):
        row = item["data"]
        if row["country_code"] != "PL":
            continue
        http._add_job(
            jobs,
            employer,
            row["title"],
            http._polish_cities(row["city"]) or "Poland",
            f"{root}/jobs/{row['slug']}",
            updated=row["posted_date"][:10],
            description=row["description"],
        )
    return list(jobs.values())
