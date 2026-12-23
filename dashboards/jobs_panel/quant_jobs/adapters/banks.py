"""Bank, insurer, asset manager, and market-infrastructure board adapters."""

from __future__ import annotations

import json
import re
from datetime import UTC, datetime
from functools import cache
from html import unescape
from typing import TypedDict, cast
from urllib.parse import unquote, urlencode, urljoin, urlsplit
from xml.etree import ElementTree as ET

from dashboards.jobs_panel.quant_jobs.adapters import ats, http
from dashboards.jobs_panel.quant_jobs.heuristics import (
    DescriptionText,
    _category,
)
from dashboards.jobs_panel.quant_jobs.models import Job

UBS_BOARD = "https://jobs.ubs.com/TGnewUI/Search/home/HomeWithPreLoad"

UBS_PARAMS = {"partnerid": "25008", "siteid": "5012"}

HSBC_PORTAL = "https://portal.careers.hsbc.com"

BNY_PORTAL = "https://eofe.fa.us2.oraclecloud.com"

BNY_SITE = "BNY-Careers"

JPM_PORTAL = "https://jpmc.fa.oraclecloud.com"

ING_PORTAL = "https://careers.ing.com"

CITI_PORTAL = "https://jobs.citi.com"

STATE_PORTAL = "https://statestreet.wd1.myworkdayjobs.com"

COMMERZ_PORTAL = "https://recruitment-pl.commerzsystems.com"

PEKAO_PAGE = 25

PEKAO_MAX_ROWS = 1000

CORNERSTONE_MAX_PAGES = 40


class UbsSearchJob(TypedDict):
    """UBS vacancy fields from its listing preload."""

    Questions: list[dict[str, str]]


class HsbcPosition(TypedDict):
    """The fields used from HSBC's careers search."""

    id: int
    name: str
    locations: list[str]
    t_update: int | None


class GoldmanPosition(TypedDict):
    """The public role fields returned by Goldman Sachs."""

    jobTitle: str
    externalSource: dict[str, str]
    locations: list[dict[str, str]]


class StackJob(TypedDict):
    """Listing fields from The Stack's public jobs API."""

    title: str
    slug: str
    company: str
    country: str
    location: str | None
    date_posted: str
    apply_url: str


class AllianzPosition(TypedDict):
    """The Poland-scoped fields used from the Allianz public board."""

    title: str
    jobId: str
    multi_location: list[str]
    postedDate: str


def _ubs_data(params: dict[str, str]) -> dict[str, object]:
    parser = http.Preload()
    parser.feed(http._get(f"{UBS_BOARD}?{urlencode({**UBS_PARAMS, **params})}"))
    if parser.data is None:
        msg = "UBS listing data missing"
        raise ValueError(msg)
    return cast("dict[str, object]", json.loads(parser.data))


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
    except http.SOURCE_ERRORS as error:
        http.LOGGER.warning("UBS job %s city unavailable: %s", request_id, error)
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
    with http.ContextPool(max_workers=4) as pool:
        futures = [
            pool.submit(_ubs_job, key, *value) for key, value in candidates.items()
        ]
        return [job for future in futures if (job := future.result()) is not None]


def _hsbc_page(offset: int) -> tuple[int, list[HsbcPosition]]:
    query = urlencode({"domain": "hsbc.com", "location": "Poland", "start": offset})
    payload = json.loads(
        http._get(
            f"{HSBC_PORTAL}/api/apply/v2/jobs?{query}", {"User-Agent": http.USER_AGENT}
        )
    )
    return payload["count"], payload["positions"]


def _hsbc() -> list[Job]:
    postings: list[Job] = []
    for row in http._pages(_hsbc_page):
        cities = sorted(
            {
                http._city(location)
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
    return list(http._classify_postings(postings, _hsbc_description).values())


def _hsbc_description(url: str) -> str:
    endpoint = url.replace("/careers/job/", "/api/apply/v2/jobs/", 1)
    data = json.loads(http._get(endpoint, {"User-Agent": http.USER_AGENT}))
    return cast("str", data["job_description"])


def _bny() -> list[Job]:
    return ats._oracle("BNY", BNY_PORTAL, BNY_SITE)


def _jpmorgan() -> list[Job]:
    return ats._oracle("JPMorgan", JPM_PORTAL, "CX_1001")


def _ing() -> list[Job]:
    query = urlencode(
        {
            "acm": "ALL",
            "alrpm": "798544",
            "ascf": json.dumps([{"key": "custom_fields.IsHubs", "value": "ING Hubs"}]),
        }
    )
    return ats._talentbrew(
        "ING Hubs",
        ING_PORTAL,
        lambda page: f"{ING_PORTAL}/en/search-jobs?{query}&p={page}",
    )


def _citi() -> list[Job]:
    return ats._talentbrew(
        "Citi",
        CITI_PORTAL,
        lambda page: f"{CITI_PORTAL}/location/poland-jobs/287/798544/2/{page}",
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
        http._post_json("https://api-higher.gs.com/gateway/api/v1/graphql", payload)
    )
    rows = data["data"]["roleSearch"]
    return rows["totalCount"], rows["items"]


def _goldman() -> list[Job]:
    jobs: dict[str, Job] = {}
    for value in http._pages(_goldman_page):
        row = cast("GoldmanPosition", value)
        locations = sorted(
            {
                place["city"]
                for place in row["locations"]
                if place["country"] == "Poland" and place["city"]
            }
        )
        job_id = row["externalSource"]["sourceId"]
        http._add_job(
            jobs,
            "Goldman Sachs",
            row["jobTitle"],
            ", ".join(locations),
            f"https://higher.gs.com/roles/{job_id}",
        )
    return list(jobs.values())


def _state_street() -> list[Job]:
    return ats._workday(
        "State Street", f"{STATE_PORTAL}/Global", "statestreet", "Location_Country"
    )


def _simcorp() -> list[Job]:
    return ats._workday(
        "SimCorp",
        "https://simcorp.wd3.myworkdayjobs.com/SimCorp_Jobs",
        "simcorp",
        "locationCountry",
    )


def _nasdaq() -> list[Job]:
    return ats._workday(
        "Nasdaq",
        "https://nasdaq.wd1.myworkdayjobs.com/Global_External_Site",
        "nasdaq",
        "Location_Country",
    )


def _universal_investment() -> list[Job]:
    return ats._workday_sitemap(
        "Universal Investment",
        "https://universalinvestment.wd3.myworkdayjobs.com/External",
        "universalinvestment",
        "locationCountry",
    )


def _sp_global() -> list[Job]:
    return ats._workday(
        "S&P Global",
        "https://spgi.wd5.myworkdayjobs.com/SPGI_Careers",
        "spgi",
        "Location_Country",
    )


def _aviva() -> list[Job]:
    return ats._workday(
        "Aviva",
        "https://aviva.wd1.myworkdayjobs.com/External",
        "aviva",
        "Location_Country",
    )


def _nn() -> list[Job]:
    return ats._workday(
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
    page = http._get("https://www.warta.pl/kariera/oferty-pracy-warta/")
    postings = [
        Job(
            title=row["title"],
            employer="Warta",
            location=http._polish_cities(row["city"]),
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
    return list(http._classify_postings(postings, http._read_html_description).values())


def _franklin_page(offset: int) -> tuple[int, list[dict[str, str]]]:
    root = "https://careers.franklintempleton.com/us/en/search-results"
    query = urlencode({"location": "Poznan, Poland", "from": offset})
    _, marker, data = http._get(f"{root}?{query}").partition('"eagerLoadRefineSearch":')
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
            location=http._polish_cities(row["city"]) or "Poland",
            category="",
            updated=row["postedDate"][:10],
            url=row["applyUrl"].removesuffix("/apply"),
        )
        for row in http._pages(_franklin_page)
        if row["country"] == "Poland" and row["applyUrl"].startswith(f"{site}/job/")
    ]
    return list(
        http._classify_postings(
            postings,
            lambda url: ats._workday_description(f"{api}{url.removeprefix(site)}"),
        ).values()
    )


def _commerzbank() -> list[Job]:
    jobs: dict[str, Job] = {}
    for row in json.loads(http._get(f"{COMMERZ_PORTAL}/json")):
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
    description = cache(http._read_html_description)
    selected = http._classify_postings(jobs.values(), description)
    for job in selected.values():
        parser = DescriptionText()
        parser.feed(http._or_empty(description, job["url"]))
        text = " ".join(" ".join(parser.parts).split())
        work_location = re.search(r"\bhybrid in ([^.!?]{1,60})", text, re.IGNORECASE)
        if work_location:
            job["location"] = http._polish_cities(
                f"{job['location']}, {work_location[1]}"
            )
    return list(selected.values())


def _stack_call(name: str, arguments: dict[str, object]) -> dict[str, object]:
    payload = {
        "jsonrpc": "2.0",
        "id": 1,
        "method": "tools/call",
        "params": {"name": name, "arguments": arguments},
    }
    response = json.loads(
        http._get(
            "https://mcp.trythestack.co",
            {
                "Content-Type": "application/json",
                "Accept": "application/json, text/event-stream",
            },
            data=json.dumps(payload).encode(),
        )
    )
    return response["result"]["structuredContent"]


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
    for row in http._pages(_revolut_page):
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
                location=http._polish_cities(row["location"] or "") or "Poland",
                category="",
                updated=row["date_posted"][:10],
                url=url,
            )
        )

    def description(url: str) -> str:
        return cast("str", _stack_call("get_job", {"slug": slugs[url]})["description"])

    return list(http._classify_postings(postings, description).values())


def _millennium() -> list[Job]:
    """Read Bank Millennium's Cornerstone careers site with its public page token."""
    site = "https://millenniumelearning.csod.com"
    page = http._get(f"{site}/ux/ats/careersite/2/home?c=millenniumelearning")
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
            http._get(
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
                http._polish_cities(place.get("city", ""))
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
        http._classify_postings(
            postings.values(), lambda url: descriptions[url]
        ).values()
    )


def _pekao() -> list[Job]:
    """Page through Pekao's SuccessFactors board, which shows no result totals."""
    root = "https://karieranabank.pl"
    postings: dict[str, Job] = {}
    for offset in range(0, PEKAO_MAX_ROWS, PEKAO_PAGE):
        found = {
            link: title
            for link, title in http._links(
                http._get(f"{root}/search/?q=&startrow={offset}")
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
                location=http._polish_cities(unquote(slug).replace("-", " ")),
                category="",
                updated="",
                url=url,
            )
    return list(
        http._classify_postings(postings.values(), http._read_html_description).values()
    )


def _nordea() -> list[Job]:
    return ats._successfactors(
        "Nordea", "https://careers.nordea.com", "q=&locationsearch=Poland"
    )


def _pko() -> list[Job]:
    return ats._successfactors("PKO Bank Polski", "https://kariera.pkobp.pl", "q=")


def _standard_chartered() -> list[Job]:
    return ats._sap_public_jobs(
        "Standard Chartered", "https://jobs.standardchartered.com", "%d/%m/%Y"
    )


def _erste() -> list[Job]:
    return ats._workday(
        "Erste Bank Polska",
        "https://erstebp.wd502.myworkdayjobs.com/Kariera",
        "erstebp",
        "",
    )


def _lseg() -> list[Job]:
    return ats._workday(
        "LSEG", "https://lseg.wd3.myworkdayjobs.com/Careers", "lseg", "locationCountry"
    )


def _raiffeisen() -> list[Job]:
    root = "https://www.rbinternational.com.pl"
    html = http._get(f"{root}/kariera/oferty-pracy/", {"User-Agent": http.USER_AGENT})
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
        place = http._polish_cities(block)
        for href in http._links(block):
            http._add_job(
                jobs,
                "Raiffeisen Bank International",
                re.sub(r"<[^>]+>", "", heading[1]).strip(),
                place,
                urljoin(root, href),
            )
    return list(jobs.values())


def _mbank() -> list[Job]:
    data = json.loads(http._get("https://www.mbank.pl/api/job-offers/job_offers.json"))
    jobs: dict[str, Job] = {}
    for row in data["jobOffers"]:
        link = row["url"]
        if urlsplit(link).hostname in {"skk.erecruiter.pl", "www.mbank.pl"}:
            http._add_job(
                jobs,
                "mBank",
                row["title"],
                http._polish_cities(row["location"]) or "Poland",
                link,
                updated=row["publishDate"],
            )
    return list(jobs.values())


def _credit_agricole() -> list[Job]:
    root = "https://www.credit-agricole.pl"
    jobs: dict[str, Job] = {}
    page = 1
    while True:
        html = http._get(f"{root}/kariera?page={page}", {"User-Agent": http.USER_AGENT})
        if not re.search(r'id="?mithril-offers', html):
            msg = "Credit Agricole listing table missing"
            raise ValueError(msg)
        for block in re.findall(
            r'<td class="?job"?>(.*?)(?:</td>|<td )', html, re.DOTALL
        ):
            for link, title in http._links(block).items():
                if link.startswith("https://skk.erecruiter.pl/Offer.aspx?"):
                    place = re.search(
                        r'<span class="?job__city"?>([^<]+)</span>', block
                    )
                    city = place[1].strip() if place else ""
                    http._add_job(
                        jobs,
                        "Credit Agricole",
                        title,
                        http._polish_cities(city) or "Poland",
                        link,
                    )
        pages = [
            int(value) for value in re.findall(r'href="?/kariera\?page=(\d+)', html)
        ]
        if page >= max(pages, default=page):
            return ats._merge_erecruiter_locations(jobs)
        page += 1


def _sgb() -> list[Job]:
    return ats._erecruiter("SGB-Bank", "1ffcd9b392704db1ad7db09832fcff6f")


def _nest_bank() -> list[Job]:
    # Public eRecruiter feed loaded by the bank's careers page.
    root = "https://offers.erecruiter.pl/skk/company/20132515/offers.xml"
    feed_hash = (
        "F7EC94CF0631393C26E20938F054EF7C95EABBDA77B0B23D2312A8932C3CC27B69"
        "D2B1720D2AD6A4C5B2F6AD82421FF5730254B194C3200DA63307C15A29EAC3"
    )
    xml = ET.fromstring(http._get(f"{root}?hash={feed_hash}"))  # noqa: S314
    if xml.tag != "jobs":
        msg = "Nest Bank job feed missing"
        raise ValueError(msg)
    jobs: dict[str, Job] = {}
    for row in xml.findall("job"):
        link = row.findtext("urlWithLayout", "")
        if not link.startswith("https://skk.erecruiter.pl/Offer.aspx?"):
            continue
        http._add_job(
            jobs,
            "Nest Bank",
            row.findtext("title", ""),
            http._polish_cities(row.findtext("location", "")),
            link,
            updated=row.findtext("publishDate", ""),
        )
    return list(jobs.values())


def _ergo_technology_services() -> list[Job]:
    root = "https://ets-career.com/"
    postings: dict[str, Job] = {}
    page = 1
    while True:
        html = http._get(f"{root}?sf_paged={page}")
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
                location=http._polish_cities(unescape(location)),
                category="",
                updated="",
                url=link,
            )
        if page >= int(page_count[2]):
            break
        page += 1
    description = cache(http._read_html_description)
    selected = http._classify_postings(postings.values(), description)
    jobs: dict[str, Job] = {}
    for job in selected.values():
        application = next(
            (
                link
                for link in http._links(http._or_empty(description, job["url"]))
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
        html = http._get(f"{root}/jobs.php?language=en&page={page}")
        total = re.search(r'id="totalResultsCount">\s*(\d+)', html)
        if total is None:
            msg = "BFF Banking Group listing count missing"
            raise ValueError(msg)
        before = len(seen)
        for card in html.split('<div class="singleResult responsiveOnly"')[1:]:
            listing = next(
                (
                    (urljoin(root, link), title)
                    for link, title in http._links(card).items()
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
                http._add_job(
                    jobs,
                    "BFF Banking Group",
                    title,
                    http._polish_cities(unescape(city[1])) or unescape(city[1]).strip(),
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
    data = json.loads(http._get(f"{root}?{query}", {"User-Agent": http.USER_AGENT}))
    return data["queryRecordCount"], data["records"]


def _pzu() -> list[Job]:
    jobs: dict[str, Job] = {}
    for row in http._pages(_pzu_page):
        path = row["url"]
        if path.startswith("/kariera/"):
            http._add_job(
                jobs,
                "PZU",
                row["position"],
                http._polish_cities(row["city"]) or "Poland",
                f"https://www.pzu.pl{path}",
            )
    return list(jobs.values())


def _allianz_page(offset: int) -> tuple[int, list[AllianzPosition]]:
    root = "https://careers.allianz.com/global/en/search-results"
    html = http._get(
        f"{root}?qcountry=Poland&size=100&from={offset}",
        {"User-Agent": http.USER_AGENT},
    )
    match = re.search(r'"eagerLoadRefineSearch":\s*', html)
    if not match:
        msg = "Allianz Poland search data missing"
        raise ValueError(msg)
    data, _ = json.JSONDecoder().raw_decode(html, match.end())
    return data["totalHits"], data["data"]["jobs"]


def _allianz() -> list[Job]:
    jobs: dict[str, Job] = {}
    for row in http._pages(_allianz_page):
        location = ", ".join(
            sorted(
                {
                    http._polish_cities(place)
                    for place in row["multi_location"]
                    if re.search(r"\bPoland\b", place, re.IGNORECASE)
                }
            )
        )
        http._add_job(
            jobs,
            "Allianz",
            row["title"],
            location,
            f"https://careers.allianz.com/global/en/job/{row['jobId']}",
            updated=row["postedDate"][:10],
        )
    return list(jobs.values())


def _axa() -> list[Job]:
    jobs: dict[str, Job] = {}
    for item in http._pages(
        lambda offset: ats._jibe_page("https://careers.axa.com", offset)
    ):
        row = item["data"]
        if row["country_code"] != "PL":
            continue
        http._add_job(
            jobs,
            "AXA XL",
            row["title"],
            http._polish_cities(row["city"]) or "Poland",
            f"https://careers.axa.com/careers-home/jobs/{row['slug']}",
        )
    return list(jobs.values())


def _aon() -> list[Job]:
    return ats._jibe_jobs("Aon", "https://jobs.aon.com")
