"""Hedge fund, trading, broker, energy, and quant fintech board adapters."""

from __future__ import annotations

import json
import re
from html import unescape
from typing import TypedDict, cast
from urllib.parse import quote, unquote, urlencode, urljoin

from dashboards.jobs_panel.quant_jobs.adapters import ats, http
from dashboards.jobs_panel.quant_jobs.heuristics import (
    _ENGINEERING_TITLE,
    DescriptionText,
    _heuristic_category,
)
from dashboards.jobs_panel.quant_jobs.models import Job

POINT72_API = f"{ats.GREENHOUSE}/point72/jobs"

BAM_PORTAL = "https://bambusdev.my.site.com"


class MetPosting(TypedDict):
    """The fields in MET Group's public job listing."""

    id: str
    name: str
    location: dict[str, str]
    releasedDate: str


def _point72() -> list[Job]:
    return ats._greenhouse("Point72", POINT72_API)


def _qube() -> list[Job]:
    return ats._greenhouse(
        "Qube Research", f"{ats.GREENHOUSE}/quberesearchandtechnologies/jobs"
    )


def _arini() -> list[Job]:
    return ats._greenhouse("Arini", f"{ats.GREENHOUSE}/arinicapitalmanagement/jobs")


def _squarepoint() -> list[Job]:
    return ats._greenhouse(
        "Squarepoint Capital", f"{ats.GREENHOUSE}/squarepointcapital/jobs"
    )


def _xtb() -> list[Job]:
    return ats._lever("XTB", "xtb")


def _ig_group() -> list[Job]:
    return ats._workday(
        "IG Group", "https://ig.wd103.myworkdayjobs.com/EXT_IG", "ig", "locations"
    )


def _oanda() -> list[Job]:
    return ats._workday(
        "OANDA", "https://oanda.wd10.myworkdayjobs.com/External", "oanda", "locations"
    )


def _innocap() -> list[Job]:
    return ats._workday(
        "Innocap",
        "https://innocap.wd10.myworkdayjobs.com/Innocap-External-Career-Site",
        "innocap",
        "locations",
    )


def _cmc_markets() -> list[Job]:
    return ats._workday_sitemap(
        "CMC Markets",
        "https://cmcmarkets.wd3.myworkdayjobs.com/CMC_Markets_Careers",
        "cmcmarkets",
        "locations",
    )


def _belvedere() -> list[Job]:
    board = "https://recruiterflow.com/belvedere/jobs"
    html = http._get(f"{board}-page-widget")
    _, marker, payload = html.partition("window.jobsList = ")
    if not marker:
        msg = "Belvedere's embedded job list is missing"
        raise ValueError(msg)
    listing, _ = json.JSONDecoder().raw_decode(payload.lstrip())
    jobs: dict[str, Job] = {}
    for location, rows in listing["location"]:
        city = http._polish_cities(location)
        if not city:
            continue
        for row in rows:
            url = f"{board}/{int(row['job_id'])}"
            if url in jobs:
                city_list = jobs[url]["location"].split(", ")
                jobs[url]["location"] = ", ".join(dict.fromkeys([*city_list, city]))
                continue
            http._add_job(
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
    html = http._get(f"{root}/oferty-pracy")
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
            link and heading and location and (city := http._polish_cities(location[1]))
        ):
            continue
        url = f"{root}{link[1]}"
        title = unescape(heading[1]).strip()
        description = ""
        if _ENGINEERING_TITLE.search(title) and not _heuristic_category(title):
            try:
                detail = http._get(url)
                _, marker, body = detail.partition(
                    '<div class="rich-text-block w-richtext">'
                )
                if marker:
                    description = body.split("</div>", 1)[0]
            except http.SOURCE_ERRORS as error:
                http.LOGGER.warning(
                    "Could not check Yard Corporate listing %s: %s", url, error
                )
        http._add_job(jobs, "Yard Corporate", title, city, url, description=description)
    return list(jobs.values())


def _balyasny() -> list[Job]:
    html = unquote(http._get(f"{BAM_PORTAL}/s/"))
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
        http._get(
            endpoint, {"Content-Type": "application/x-www-form-urlencoded"}, data=body
        )
    )
    jobs: dict[str, Job] = {}
    for row in result["actions"][0]["returnValue"]["returnValue"]:
        locations = http._polish_cities(
            ", ".join(
                position["Location__r"]["External_Name__c"]
                for position in row.get("Job_Requisition_Positions__r", [])
                if position.get("Location__r")
            )
        )
        slug = quote(
            f"{row['Job_Req_Title_in_URL__c']}_{row['Requisition_Number__c']}", safe=""
        )
        http._add_job(
            jobs,
            "Balyasny",
            row["Publish_Title__c"],
            locations,
            f"{BAM_PORTAL}/s/details?jobReq={slug}",
        )
    return list(jobs.values())


def _engie() -> list[Job]:
    return ats._sap_public_jobs("ENGIE", "https://jobs.engie.com", "%m/%d/%y")


def _stratslab() -> list[Job]:
    links = http._links(http._get("https://www.stratslab.com/careers"))
    official = "https://stratslab.traffit.com/public/an/"
    listings = {url: title for url, title in links.items() if url.startswith(official)}
    if not listings:
        msg = "StratsLab listing links missing"
        raise ValueError(msg)
    postings = (
        Job(
            title=title.removesuffix(" Warsaw, Poland"),
            employer="StratsLab",
            location=http._polish_cities(title),
            category="",
            updated="",
            url=link,
        )
        for link, title in listings.items()
    )
    return list(http._classify_postings(postings, http._read_html_description).values())


def _cantor() -> list[Job]:
    root = "https://cantor.tal.net"
    path = (
        "/vx/lang-en-GB/mobile-1/appcentre-ext/brand-4"
        "/candidate/jobboard/vacancy/3/adv/"
    )
    html = http._get(root + path)
    if 'id="tile-results-list"' not in html:
        msg = "Cantor Fitzgerald listings missing"
        raise ValueError(msg)
    jobs: dict[str, Job] = {}
    for link, title in http._links(html).items():
        if link.startswith(root) and "/opp/" in link:
            http._add_job(
                jobs, "Cantor Fitzgerald", title, http._polish_cities(title), link
            )
    return list(jobs.values())


def _axpo() -> list[Job]:
    return ats._teamtailor("Axpo", "https://careers.axpo.com", "pl/jobs.rss")


def _pexapark() -> list[Job]:
    return ats._teamtailor("Pexapark", "https://jobs.pexapark.com")


def _stonex() -> list[Job]:
    return ats._jibe_jobs("StoneX", "https://join.stonex.com")


def _respect_energy() -> list[Job]:
    root = "https://respect.energy/o-nas/kariera/"
    html = http._get(root)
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
        for link in http._links(card):
            if link.startswith(
                "https://system.erecruiter.pl/FormTemplates/RecruitmentForm.aspx?"
            ):
                http._add_job(
                    jobs,
                    "Respect Energy",
                    fields[1],
                    http._polish_cities(unescape(fields[2])),
                    link,
                )
    return list(jobs.values())


def _met_page(offset: int) -> tuple[int, list[MetPosting]]:
    root = "https://api.smartrecruiters.com/v1/companies/METGroup/postings"
    query = urlencode({"country": "pl", "limit": 100, "offset": offset})
    payload = json.loads(http._get(f"{root}?{query}"))
    return payload["totalFound"], payload["content"]


def _met_description(url: str) -> str:
    job_id = url.rsplit("/", 1)[-1]
    root = "https://api.smartrecruiters.com/v1/companies/METGroup/postings"
    payload = json.loads(http._get(f"{root}/{job_id}"))
    return cast("str", payload["jobAd"]["sections"]["jobDescription"]["text"])


def _met_group() -> list[Job]:
    postings = [
        Job(
            title=row["name"],
            employer="MET Group",
            location=http._polish_cities(row["location"]["city"]) or "Poland",
            category="",
            updated=row["releasedDate"][:10],
            url=f"https://jobs.smartrecruiters.com/METGroup/{row['id']}",
        )
        for row in http._pages(_met_page)
        if row["location"]["country"] == "pl"
    ]
    return list(http._classify_postings(postings, _met_description).values())


def _bream_trading() -> list[Job]:
    root = "https://breamtrading.com/"
    html = http._get(root, {"User-Agent": http.USER_AGENT})
    careers = re.search(
        r'<section\b[^>]*\bid="careers"[^>]*>(.*?)</section>', html, re.DOTALL
    )
    if careers is None:
        msg = "Bream Trading careers section missing"
        raise ValueError(msg)
    jobs: dict[str, Job] = {}
    for heading in re.findall(r"<h3\b[^>]*>([^<]+)</h3>", careers[1]):
        title = unescape(heading).strip()
        http._add_job(
            jobs,
            "Bream Trading",
            title,
            "Warsaw",
            f"{root}#careers:~:text={quote(title)}",
        )
    return list(jobs.values())


def _vistulo() -> list[Job]:
    root = "https://vistulo.com"
    html = http._get(f"{root}/roles/")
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
        for link, title in http._links(html).items()
        if re.fullmatch(r"/roles/[0-9a-f-]{36}/[\w-]+/", link)
    )
    return list(http._classify_postings(postings, http._read_html_description).values())


def _finqbit() -> list[Job]:
    board = "https://finqbit.pl/career/"
    html = http._get(board, {"User-Agent": http.USER_AGENT})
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
            http._add_job(
                jobs,
                "finQbit",
                title,
                http._polish_cities(location[1]),
                url,
                description=details,
            )
    return list(jobs.values())
