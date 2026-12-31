"""Consultancy, Big 4, recruitment agency, and job aggregator adapters."""

from __future__ import annotations

import json
import re
from concurrent.futures import Future
from datetime import UTC, datetime
from html import unescape
from importlib import import_module
from typing import TypedDict, cast
from urllib.error import HTTPError
from urllib.parse import parse_qs, quote, unquote, urlencode, urljoin, urlsplit
from xml.etree import ElementTree as ET

from dashboards.jobs_panel.quant_jobs.adapters import ats, http
from dashboards.jobs_panel.quant_jobs.heuristics import (
    _ENGINEERING_TITLE,
    DescriptionText,
    _heuristic_category,
)
from dashboards.jobs_panel.quant_jobs.models import Job

JUSTJOIN = "https://justjoin.it"

JOBHUNT = "https://jobhunt.pl"

PWC_PORTAL = "https://kariera.pwc.pl/pl/pl"

JUSTJOIN_MIN_KEY = 5

JUSTJOIN_ALIASES = ("citigroup-", "ergo-", "jp-morgan", "jpmorgan", "sni-")

JUSTJOIN_SLUGS = re.compile(
    r"quant|actuar|risk|financ(?:ial)?-engineer|valuation|pricing|derivativ|xva|model|kwant"
)

JOBHUNT_SLUGS = re.compile(
    r"quant|actuar|aktuar|risk|ryzyk|financ(?:ial)?-engineer|valuation|wycen|pricing|"
    r"derivativ|xva|model|kwant|walidacj|murex|calypso|kondor|front-arena|trading"
)

_JOBHUNT_JUSTJOIN_LINK = re.compile(
    r"https?://justjoin\.it/(?:offers|job-offer)/([^\"'<>\\\s]+)"
)

_LEGAL_SUFFIX = re.compile(
    r"\s+(?:sp\.?\s*z\s*o\.?\s*o\.?|spółka\s+z\s+ograniczoną\s+odpowiedzialnością|"
    r"s\.a\.)$",
    re.IGNORECASE,
)

MICHAEL_PAGE_MAX_PAGES = 30


class PwcPosition(TypedDict):
    """Fields from one posting on the PwC Poland careers site."""

    jobId: str
    title: str
    country: str
    multi_location: list[str]
    postedDate: str


class PwcDetail(TypedDict):
    """Fields from the public job-detail widget."""

    jobId: str
    title: str
    country: str
    multi_location: list[dict[str, str]]
    postedDate: str
    jobDescription: str


def _justjoin_tracked(slug: str) -> bool:
    """Whether a posting's company already has its own adapter."""
    if slug.startswith(JUSTJOIN_ALIASES):
        return True
    from dashboards.jobs_panel.quant_jobs.adapters import ADAPTERS  # noqa: PLC0415

    for name in ADAPTERS:
        key = http._squash(name)
        if slug.startswith(f"{name.casefold().replace(' ', '-')}-") or (
            len(key) >= JUSTJOIN_MIN_KEY and http._squash(slug).startswith(key)
        ):
            return True
    return False


def _justjoin() -> list[Job]:
    """Find finance-modelling offers through JustJoin.it's public sitemap.

    Companies with their own adapter are skipped, so this adds only employers
    the other adapters do not cover.
    """
    index = http._get(
        f"{JUSTJOIN}/sitemaps/active-jobs.xml", {"User-Agent": http.USER_AGENT}
    )
    urls: list[str] = []
    for part in re.findall(r"<loc>([^<]+)</loc>", index):
        urls += re.findall(
            r"<loc>([^<]+/job-offer/[^<]+)</loc>",
            http._get(part, {"User-Agent": http.USER_AGENT}),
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
            posting = http._job_posting(http._get(url))
        except http.SOURCE_ERRORS as error:
            http.LOGGER.warning("JustJoin.it offer %s failed: %s", url, error)
            failures += 1
            continue
        if not posting:
            continue
        organization = cast("dict[str, str]", posting["hiringOrganization"])
        employer = _LEGAL_SUFFIX.sub("", organization["name"]).strip()
        if _justjoin_tracked(f"{employer.casefold().replace(' ', '-')}-"):
            continue
        places = posting["jobLocation"]
        places = places if isinstance(places, list) else [places]
        address = [
            cast("dict[str, dict[str, str]]", place)["address"] for place in places
        ]
        location = ", ".join(
            dict.fromkeys(
                http._polish_cities(place.get("addressLocality", "")) or "Poland"
                for place in address
                if place.get("addressCountry") == "PL"
            )
        )
        http._add_job(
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


def _jobhunt_location(posting: dict[str, object]) -> str:
    """Return normalized Polish location(s) for a JobHunt.pl JSON-LD posting."""
    raw_places = posting.get("jobLocation")
    places = (
        raw_places
        if isinstance(raw_places, list)
        else ([raw_places] if isinstance(raw_places, dict) else [])
    )
    polish_countries = {"pl", "poland", "polska"}
    cities: list[str] = []
    has_polish_place = False
    for place in places:
        if not isinstance(place, dict):
            continue
        address = place.get("address")
        if not isinstance(address, dict):
            continue
        country = str(address.get("addressCountry") or "").casefold()
        if country in polish_countries:
            has_polish_place = True
            if city := http._polish_cities(str(address.get("addressLocality") or "")):
                cities.append(city)
    if has_polish_place:
        return ", ".join(dict.fromkeys(cities)) or "Poland"
    if posting.get("jobLocationType") == "TELECOMMUTE":
        raw_reqs = posting.get("applicantLocationRequirements")
        reqs = (
            raw_reqs
            if isinstance(raw_reqs, list)
            else ([raw_reqs] if isinstance(raw_reqs, dict) else [])
        )
        if not reqs or any(
            isinstance(req, dict)
            and str(req.get("name") or "").casefold() in polish_countries
            for req in reqs
        ):
            return "Poland"
    return ""


def _jobhunt_fetch(url: str) -> tuple[str, str]:
    """Fetch one JobHunt.pl offer page, returning empty HTML on source errors."""
    try:
        return url, http._get(url)
    except http.BudgetExceededError:
        raise
    except http.SOURCE_ERRORS as error:
        http.LOGGER.warning("JobHunt.pl offer %s failed: %s", url, error)
        return url, ""


def _jobhunt_add_offer(
    jobs: dict[str, Job], url: str, html: str, now: datetime
) -> None:
    """Parse one JobHunt.pl offer page and add it when eligible."""
    if any(
        JUSTJOIN_SLUGS.search(slug) for slug in _JOBHUNT_JUSTJOIN_LINK.findall(html)
    ):
        return
    posting = http._job_posting(html)
    if not posting:
        return
    if (expiry := str(posting.get("validThrough") or "")) and (
        datetime.fromisoformat(expiry) < now
    ):
        return
    organization = posting.get("hiringOrganization")
    if not isinstance(organization, dict):
        return
    employer = _LEGAL_SUFFIX.sub("", str(organization.get("name") or "")).strip()
    if not employer or _justjoin_tracked(f"{employer.casefold().replace(' ', '-')}-"):
        return
    http._add_job(
        jobs,
        employer,
        str(posting.get("title") or ""),
        _jobhunt_location(posting),
        url,
        updated=str(posting.get("datePosted") or "")[:10],
        description=str(posting.get("description") or ""),
    )


def _jobhunt() -> list[Job]:
    """Find Polish quant and markets-tech offers through JobHunt.pl's public sitemap.

    Skips companies with their own adapter and offers already covered by
    JustJoin.it's sitemap filter.
    """
    index = http._get(f"{JOBHUNT}/sitemap.xml")
    parts = re.findall(r"<loc>([^<]+)</loc>", index)
    if not parts:
        msg = "JobHunt.pl sitemap index missing"
        raise ValueError(msg)
    urls: list[str] = []
    for part in parts:
        urls += re.findall(r"<loc>([^<]+/oferta/[^<]+)</loc>", http._get(part))
    if not urls:
        msg = "JobHunt.pl sitemap returned no job offers"
        raise ValueError(msg)
    candidates = [
        url
        for url in dict.fromkeys(urls)
        if JOBHUNT_SLUGS.search(url.rsplit("/", 1)[1])
    ]
    jobs: dict[str, Job] = {}
    failures = 0
    now = datetime.now(UTC)
    with http.ContextPool(max_workers=4) as pool:
        pages = list(pool.map(_jobhunt_fetch, candidates))
    for url, html in pages:
        if not html:
            failures += 1
            continue
        _jobhunt_add_offer(jobs, url, html, now)
    if candidates and failures == len(candidates):
        msg = "JobHunt.pl offer pages could not be read"
        raise OSError(msg)
    return list(jobs.values())


def _pwc_widget(url: str, widget: str) -> dict[str, object]:
    html = http._get(url)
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


def _pwc_detail(url: str) -> PwcDetail:
    data = _pwc_widget(url, "jobDetail")
    return cast("dict[str, PwcDetail]", data["data"])["job"]


def _pwc_sitemap() -> set[str]:
    sitemap = ET.fromstring(  # noqa: S314  # Public HTTPS sitemap.
        http._get(f"{PWC_PORTAL}/sitemap.xml")
    )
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
    listed = list(http._pages(lambda offset: _pwc_page(offset, seen_pages)))
    rows = {row["jobId"]: row for row in listed}
    descriptions: dict[str, str] = {}
    if len(rows) < len(listed):
        # The public search can repeat individual jobs across offsets.
        for job_id in sorted(_pwc_sitemap() - rows.keys()):
            try:
                detail = _pwc_detail(f"{PWC_PORTAL}/job/{quote(job_id, safe='')}")
            except HTTPError as error:
                if error.code in http.HTTP_MISSING:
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
        location = http._polish_cities(", ".join(row["multi_location"])) or "Poland"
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

    return list(http._classify_postings(postings, description).values())


def _luxoft() -> list[Job]:
    root = "https://career.luxoft.com"
    jobs: dict[str, Job] = {}
    page = 1
    while True:
        listing = ats.ConsultingBoard()
        listing.feed(http._get(f"{root}/jobs?country%5B0%5D=Poland&page={page}"))
        if not listing.luxoft:
            msg = f"Luxoft job cards missing on page {page}"
            raise ValueError(msg)
        for row in listing.luxoft:
            path = row["url"]
            if row["location"] == "Poland" and path.startswith("/jobs/"):
                http._add_job(
                    jobs,
                    "Luxoft",
                    row["title"],
                    http._city(row["city"]),
                    f"{root}{path}",
                )
        if page >= listing.last_page:
            return list(jobs.values())
        page += 1


def _alten() -> list[Job]:
    root = "https://oferty.alten-polska.pl"
    jobs: dict[str, Job] = {}
    page = 1
    while True:
        html = http._get(f"{root}/jobs?page={page}", {"User-Agent": http.USER_AGENT})
        listing = ats.ConsultingBoard()
        listing.feed(html)
        paging = re.search(r"total:\d+,page:(\d+),pageSize:\d+,totalPages:(\d+)", html)
        if not paging or int(paging[1]) != page:
            msg = f"ALTEN listings or pagination missing for page {page}"
            raise ValueError(msg)
        for path, title in listing.alten.items():
            http._add_job(jobs, "ALTEN", title, "Poland", f"{root}{path}")
        if page >= int(paging[2]):
            return list(jobs.values())
        page += 1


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
        rows = json.loads(
            http._get(f"{root}/wp-json/wp/v2/matador-job-listings?{query}")
        )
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
            http._add_job(
                jobs,
                "ITDS",
                row["title"]["rendered"],
                http._polish_cities(locations) or "Poland",
                row["link"],
                updated=row["date"][:10],
                description=row["content"]["rendered"],
            )
        if len(rows) < page_size:
            return list(jobs.values())
        offset += len(rows)


def _verita_description(url: str) -> str:
    try:
        html = http._get(url)
        markup = re.search(
            r'<script[^>]+class="vhr-jobposting"[^>]*>(.*?)</script>', html, re.DOTALL
        )
        return cast("str", json.loads(markup[1])["description"]) if markup else ""
    except http.SOURCE_ERRORS as error:
        http.LOGGER.warning("Could not check Verita HR listing %s: %s", url, error)
        return ""


def _verita() -> list[Job]:
    root = "https://veritahr.com"
    today = datetime.now(UTC).strftime("%Y%m%d")
    jobs: dict[str, Job] = {}
    with http.ContextPool(max_workers=4) as pool:
        pending: list[tuple[str, str, str, str, Future[str]]] = []
        for row in ats._wordpress_jobs(
            f"{root}/wp-json/wp/v2/jobs",
            "link,title,date,acf.city,acf.country,acf.valid_until",
        ):
            url = cast("str", row["link"])
            place = cast("dict[str, str]", row["acf"])
            if (
                not url.startswith(f"{root}/job/")
                or not http._polish_cities(place["country"])
                or (place["valid_until"] and place["valid_until"] < today)
            ):
                continue
            title = unescape(cast("dict[str, str]", row["title"])["rendered"])
            date = cast("str", row["date"])[:10]
            city = http._polish_cities(place.get("city", "")) or "Poland"
            if not _heuristic_category(title) and _ENGINEERING_TITLE.search(title):
                pending.append(
                    (title, city, url, date, pool.submit(_verita_description, url))
                )
            else:
                http._add_job(jobs, "Verita HR", title, city, url, updated=date)
        for title, city, url, date, detail in pending:
            http._add_job(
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
    for row in ats._wordpress_jobs(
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
        http._add_job(
            jobs,
            "SNI Consulting",
            cast("dict[str, str]", row["title"])["rendered"],
            http._polish_cities(city) or "Poland",
            url,
            updated=cast("str", row["date"])[:10],
            description=cast("dict[str, str]", row["content"])["rendered"],
        )
    return list(jobs.values())


def _mindbox_description(url: str) -> str:
    try:
        html = http._get(url)
        main = re.search(r"<main\b[^>]*>(.*?)</main>", html, re.DOTALL)
        return main[1] if main else ""
    except http.SOURCE_ERRORS as error:
        http.LOGGER.warning("Could not check Mindbox Group listing %s: %s", url, error)
        return ""


def _mindbox() -> list[Job]:
    root = "https://mindboxgroup.com"
    jobs: dict[str, Job] = {}
    with http.ContextPool(max_workers=4) as pool:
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
            data = json.loads(http._get(f"{root}/wp-json/ws-theme/posts-list?{query}"))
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
                city = http._polish_cities(location[1])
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
                    http._add_job(jobs, "Mindbox Group", title, city, link[1])
            if page >= data["max_num_pages"]:
                break
            page += 1
        for title, city, url, detail in pending:
            http._add_job(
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
            place = http._polish_cities(", ".join(map(str, row.get("city_name", []))))
            job_id = int(row["nid"][0])
            http._add_job(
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
                    http._polish_cities(", ".join(row["locations"] or [])) or "Poland"
                )
                http._add_job(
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


def _compatibl() -> list[Job]:
    root = "https://www.compatibl.com/careers/"
    html = http._get(root)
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
        if not (city := http._polish_cities(location)):
            continue
        title = re.search(r'<h3 class="careerList_vacancyName">\s*([^<]+)', card)
        url = next((link for link in http._links(card) if link.startswith(root)), None)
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
    return list(http._classify_postings(postings, http._read_html_description).values())


def _crisil_posting(url: str, now: datetime, jobs: dict[str, Job]) -> None:
    try:
        posting = http._job_posting(http._get(url))
    except HTTPError as error:
        if error.code == http.HTTP_NOT_FOUND:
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
    http._add_job(
        jobs,
        "Crisil",
        cast("str", posting["title"]),
        http._polish_cities(address["addressLocality"]) or "Poland",
        url,
        updated=cast("str", posting["datePosted"])[:10],
        description=cast("str", posting["description"]),
    )


def _crisil() -> list[Job]:
    """Discover Crisil's Polish ads and verify them on the original job board."""
    root = "https://praca.txo.pl"
    html = http._get(f"{root}/pracodawcy/crisil-poland")
    if "Crisil Poland" not in html:
        msg = "Crisil Poland employer profile missing"
        raise ValueError(msg)
    jobs: dict[str, Job] = {}
    now = datetime.now(UTC)
    for path in http._links(html):
        if not path.startswith("/ogloszenia/"):
            continue
        links = http._links(http._get(f"{root}{path}"))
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


def _michael_page() -> list[Job]:
    """Page through Michael Page Poland's public, server-rendered job list."""
    root = "https://www.michaelpage.pl"
    postings: dict[str, Job] = {}
    for page in range(MICHAEL_PAGE_MAX_PAGES):
        try:
            html = http._get(
                f"{root}/en/jobs?page={page}", {"User-Agent": http.USER_AGENT}
            )
        except HTTPError as error:
            if error.code == http.HTTP_NOT_FOUND and page:  # Past the last page.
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
                location=http._polish_cities(location.strip()),
                category="",
                updated="",
                url=url,
            )
    return list(
        http._classify_postings(postings.values(), http._read_html_description).values()
    )


def _ey() -> list[Job]:
    return ats._successfactors(
        "EY", "https://careers.ey.com/ey", "q=&locationsearch=Poland"
    )


def _capgemini() -> list[Job]:
    root = "https://careers.capgemini.com"
    sitemap = ET.fromstring(http._get(f"{root}/sitemap.xml"))  # noqa: S314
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
        if (
            not http._polish_cities(city)
            or not topic.search(title_hint)
            or job_id in seen
        ):
            continue
        seen.add(job_id)
        html = http._get(url)
        heading = re.search(r"<h1\b[^>]*>\s*([^<]+)", html)
        if heading:
            http._add_job(
                jobs,
                "Capgemini",
                heading[1],
                http._polish_cities(city),
                url,
                description=html,
            )
    return list(jobs.values())


def _kpmg() -> list[Job]:
    return ats._erecruiter("KPMG", "625d1337e8414c209287807af96b71bc")


def _management_solutions() -> list[Job]:
    root = "https://recruiting.managementsolutions.com/"
    html = http._get(f"{root}Default.aspx")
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
        city = http._polish_cities(unescape(location[1])) if location else "Poland"
        for relative, title in http._links(entry).items():
            if not relative.startswith("VerOfertas.aspx?num="):
                continue
            link = urljoin(root, relative)
            http._add_job(jobs, "Management Solutions", title, city, link)
            if link in jobs and re.search(
                r'id="MainContent_tipo\d+"[^>]*>\s*(?:<font[^>]*>)?\s*(?:&nbsp;\s*)?Graduate\b',
                entry,
            ):
                jobs[link]["early_career"] = True
    return list(jobs.values())


def _mkm_consulting() -> list[Job]:
    root = "https://www.mkmconsulting.pl"
    board = http._get(f"{root}/careers")
    main = re.search(r"<main\b[^>]*>(.*?)</main>", board, re.DOTALL | re.IGNORECASE)
    if main is None:
        msg = "MKM Consulting careers listings missing"
        raise ValueError(msg)
    jobs: dict[str, Job] = {}
    for link, label in http._links(main[1]).items():
        if not link.startswith(f"{root}/") or label.casefold() != "learn more":
            continue
        details = http._html_description(link)
        parser = DescriptionText()
        parser.feed(details)
        place = re.search(r"\bLocation:\s*([^.!?]+)", " ".join(parser.parts))
        if not place:
            continue
        for apply in http._links(details):
            title = parse_qs(urlsplit(apply).query).get("subject", [""])[0]
            if apply.startswith("mailto:careers@mkmconsulting.pl?") and title:
                http._add_job(
                    jobs, "MKM Consulting", title, http._polish_cities(place[1]), link
                )
    return list(jobs.values())


def _deloitte_page(keyword: str, offset: int) -> tuple[int, list[str]]:
    root = "https://apply.deloittece.com/en_US/careers/SearchJobs"
    url = f"{root}/{quote(keyword)}/?jobRecordsPerPage=10&jobOffset={offset}"
    html = http._get(url)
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
        for card in http._pages(
            lambda offset, keyword=keyword: _deloitte_page(keyword, offset)
        ):
            place = re.search(
                r'class="article__header__text__subtitle"[^>]*>\s*<span>\s*([^<]+)',
                card,
            )
            if not place or not place[1].strip().endswith(" - Poland"):
                continue
            for link, title in http._links(card).items():
                if link.startswith(root):
                    postings[link] = Job(
                        title=title,
                        employer="Deloitte",
                        location=http._polish_cities(place[1]) or "Poland",
                        category="",
                        updated="",
                        url=link,
                    )
    return list(
        http._classify_postings(postings.values(), http._read_html_description).values()
    )


def _capco() -> list[Job]:
    return ats._greenhouse("Capco", f"{ats.GREENHOUSE}/capco/jobs")


def _globaldev() -> list[Job]:
    root = "https://apply.workable.com"
    payload = json.loads(http._get(f"{root}/api/v1/widget/accounts/globaldevgroup"))
    jobs: dict[str, Job] = {}
    for row in payload["jobs"]:
        if row["country"] != "Poland":
            continue
        url = f"{root}/globaldevgroup/j/{row['shortcode']}/"
        title = row["title"]
        description = http._html_description(url)
        if re.search(r"algorithm researcher", title, re.IGNORECASE) and re.search(
            r"high.frequency trading|algorithmic trading", description, re.IGNORECASE
        ):
            title = f"{title} - Algorithmic Trading"
        http._add_job(
            jobs,
            "Globaldev Group",
            title,
            http._polish_cities(row["city"]) or "Poland",
            url,
            updated=row["published_on"],
            description=description,
        )
    return list(jobs.values())
