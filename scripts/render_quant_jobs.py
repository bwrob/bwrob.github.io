"""Render the Jobs Panel snapshot as static HTML."""

# ruff: noqa: INP001

import json
import re
from collections import Counter
from datetime import datetime, timedelta
from hashlib import sha256
from html import escape
from pathlib import Path
from string import Template
from typing import Annotated
from urllib.parse import urlsplit

import typer

from scripts.refresh_quant_jobs import Job, Source

BOARDS = {
    "UBS": "https://www.ubs.com/global/en/careers/about-us/locations/poland.html",
    "Point72": "https://careers.point72.com/",
    "HSBC": "https://portal.careers.hsbc.com/careers?domain=hsbc.com&location=Poland",
    "BNY": "https://www.bny.com/corporate/pl/en.html",
    "ING Hubs": "https://careers.ing.com/en/poland-hubs-jobs",
    "Citi": "https://jobs.citi.com/location/poland-jobs/287/798544/2",
    "JPMorgan": (
        "https://jpmc.fa.oraclecloud.com/hcmUI/CandidateExperience"
        "/en/sites/CX_1001/jobs"
    ),
    "Goldman Sachs": "https://higher.gs.com/results?LOCATION=Warsaw",
    "Qube Research": "https://job-boards.greenhouse.io/quberesearchandtechnologies",
    "State Street": "https://careers.statestreet.com/poland",
    "Revolut": "https://www.revolut.com/en-PL/careers/",
    "Commerzbank": "https://recruitment-pl.commerzsystems.com/",
    "Arini": "https://job-boards.eu.greenhouse.io/arinicapitalmanagement",
    "Balyasny": "https://bambusdev.my.site.com/s/",
    "Crisil": "https://www.crisil.com/en/home/careers.html",
    "Luxoft": "https://career.luxoft.com/jobs?country%5B0%5D=Poland",
    "ALTEN": "https://oferty.alten-polska.pl/jobs",
    "SimCorp": "https://simcorp.wd3.myworkdayjobs.com/SimCorp_Jobs",
    "Nasdaq": "https://nasdaq.wd1.myworkdayjobs.com/Global_External_Site",
    "BNP Paribas": "https://group.bnpparibas/en/careers/all-job-offers/risk/warsaw",
    "Nordea": "https://careers.nordea.com/search/?q=&locationsearch=Poland",
    "Standard Chartered": "https://www.sc.com/pl-en/careers/",
    "Erste Bank Polska": "https://erstebp.wd502.myworkdayjobs.com/Kariera",
    "Raiffeisen Bank International": "https://www.rbinternational.com.pl/kariera/oferty-pracy/",
    "StratsLab": "https://www.stratslab.com/careers",
    "CompatibL": "https://www.compatibl.com/careers/",
    "Cantor Fitzgerald": (
        "https://cantor.tal.net/vx/lang-en-GB/mobile-1/appcentre-ext/brand-4"
        "/candidate/jobboard/vacancy/3/adv/"
    ),
    "mBank": "https://www.mbank.pl/kariera/wyszukiwarka-ofert/",
    "PKO Bank Polski": "https://kariera.pkobp.pl/search/",
    "Credit Agricole": "https://www.credit-agricole.pl/kariera",
    "LSEG": "https://lseg.wd3.myworkdayjobs.com/Careers",
    "KPMG": "https://kpmg.com/pl/pl/kariera/oferty-pracy-i-praktyk.html",
    "EY": "https://careers.ey.com/ey/search/?q=&locationsearch=Poland",
    "Axpo": "https://careers.axpo.com/pl/jobs",
    "PZU": "https://www.pzu.pl/kariera/oferty-pracy",
    "Allianz": "https://careers.allianz.com/global/en/search-results?qcountry=Poland",
    "AXA XL": "https://careers.axa.com/careers-home/jobs?location=Poland",
    "Belvedere Recruitment": "https://blvdrglobal.com/jobs/",
    "Yard Corporate": "https://www.yardcorporate.com/oferty-pracy",
    "ITDS": "https://itds.pl/it-jobs/",
    "Hays": "https://www.hays.com/en-PL/job-search",
    "Squarepoint Capital": "https://www.squarepoint-capital.com/open-opportunities",
    "XTB": "https://www.xtb.com/careers",
    "ENGIE": "https://jobs.engie.com/search/?q=&locationsearch=Poland",
    "Verita HR": "https://veritahr.com/jobs/",
    "Grafton Recruitment": "https://pl.grafton.com/pl/job-search",
    "Capgemini": "https://careers.capgemini.com/search/?q=&locationsearch=Poland",
    "Mindbox Group": "https://mindboxgroup.com/career/job-offers/",
    "SNI Consulting": "https://www.sniconsulting.net/jobs-list/",
    "SGB-Bank": "https://www.sgb.pl/grupa-sgb/kariera/",
    "Franklin Templeton": (
        "https://careers.franklintempleton.com/us/en/search-results"
        "?location=Poznan%2C%20Poland"
    ),
    "BFF Banking Group": "https://careers.bff.com/jobs.php?language=en",
    "Universal Investment": (
        "https://www.universal-investment.com/global/en/about-us/career/"
    ),
    "Nest Bank": "https://nestbank.pl/oferty-pracy",
    "ERGO Technology & Services": "https://ets-career.com/",
    "S&P Global": "https://spgi.wd5.myworkdayjobs.com/SPGI_Careers",
    "Aon": "https://jobs.aon.com/jobs?location=Poland",
    "IG Group": "https://ig.wd103.myworkdayjobs.com/EXT_IG",
    "PwC": "https://jobs-cee.pwc.com/ce/en/",
    "OANDA": "https://oanda.wd10.myworkdayjobs.com/External",
    "Innocap": "https://www.innocap.com/en/careers/",
    "StoneX": "https://join.stonex.com/jobs?location=Poland",
    "Respect Energy": "https://respect.energy/o-nas/kariera/",
    "Management Solutions": "https://recruiting.managementsolutions.com/Default.aspx",
    "MKM Consulting": "https://www.mkmconsulting.pl/careers",
    "MET Group": "https://careers.smartrecruiters.com/METGroup",
    "CMC Markets": "https://cmcmarkets.wd3.myworkdayjobs.com/CMC_Markets_Careers",
    "Deloitte": "https://apply.deloittece.com/en_US/careers/SearchJobs",
    "Bream Trading": "https://breamtrading.com/#careers",
    "Vistulo": "https://vistulo.com/roles/",
    "Capco": "https://job-boards.greenhouse.io/capco",
    "SEB": "https://jobs.eu.lever.co/seb/",
    "Globaldev Group": "https://apply.workable.com/globaldevgroup/",
    "finQbit": "https://finqbit.pl/career/",
    "Euroclear": "https://don.fa.em2.oraclecloud.com/hcmUI/CandidateExperience/en/sites/CX_1003/jobs",
}
INTERMEDIARIES = {
    "ALTEN",
    "Aon",
    "Belvedere Recruitment",
    "Capco",
    "Capgemini",
    "CompatibL",
    "Crisil",
    "Deloitte",
    "EY",
    "Grafton Recruitment",
    "Globaldev Group",
    "Hays",
    "ITDS",
    "KPMG",
    "Luxoft",
    "Management Solutions",
    "Mindbox Group",
    "PwC",
    "SNI Consulting",
    "Vistulo",
    "Verita HR",
    "Yard Corporate",
}

SOURCE_TYPES = {
    "": "All sources",
    "employers": "Direct employers",
    "agencies": "Agencies and consultancies",
}
EARLY_CAREERS = re.compile(
    r"\b(?:intern(?:s|ship\w*)?|(?:new |recent )?grad(?:s|uate\w*)?|trainee\w*|"
    r"work(?:ing)? student|summer analyst|spring week|"
    r"sta[żz]\w*|praktyk(?:a|i|ant\w*|ę|ach)|absolwen\w*)\b",
    re.IGNORECASE,
)
SENIOR_CAREERS = re.compile(
    r"\b(?:senior|sr\.?|lead|principal|staff|head|director|vice president|"
    r"vp|avp|starsz\w*|ekspert\w*|dyrektor\w*|kierownik\w*|menedżer\w*)\b",
    re.IGNORECASE,
)
CAREER_STAGES = {"early": "Early careers", "regular": "Regular", "senior": "Senior"}


def source_type(job: Job) -> str:
    """Return the group used by the jobs and graph filters."""
    return "agencies" if job["employer"] in INTERMEDIARIES else "employers"


def career_stage(job: Job) -> str:
    """Classify seniority using job titles and employers' graduate labels."""
    title = job["title"]
    if job.get("early_career") or EARLY_CAREERS.search(title):
        return "early"
    return "senior" if SENIOR_CAREERS.search(title) else "regular"


def options(values: dict[str, str]) -> str:
    """Render the options for one select."""
    return "".join(
        f'<option value="{escape(value)}">{escape(label)}</option>'
        for value, label in values.items()
    )


def job_row(job: Job) -> str:
    """Render a listing with the fields used for browser filtering."""
    employer = escape(job["employer"])
    group = source_type(job)
    source_label = " · Agency or consultancy" if group == "agencies" else ""
    stage = career_stage(job)
    career_label = CAREER_STAGES[stage]
    category = escape(job["category"])
    location = escape(job["location"])
    title = escape(job["title"])
    updated = escape(job["updated"])
    date = f'<time datetime="{updated}">{updated}</time>' if updated else ""
    url = job["url"]
    link = title
    if urlsplit(url).scheme in {"http", "https"}:
        link = (
            f'<a href="{escape(url)}" target="_blank" rel="noopener noreferrer">'
            f'{title} <span aria-hidden="true">↗</span></a>'
        )
    return (
        f'<li class="quant-job" data-employer="{employer}" data-group="{group}" '
        f'data-category="{category}" data-location="{location}" data-title="{title}"'
        f' data-career-stage="{stage}">'
        f'<span class="quant-employer">{employer}</span>'
        f'<div class="quant-job-main">{link}'
        f'<div class="quant-job-meta">{location} · {category}'
        f"{source_label} · {career_label}</div>"
        f"</div>{date}</li>\n"
    )


def source_row(name: str, source: Source | None, now: datetime) -> str:
    """Render the last known status for one source."""
    count = "—"
    checked = ""
    status = "Unavailable"
    if source and source["checked"]:
        count = str(len(source["jobs"]))
        checked = source["checked"]
        stale = source["stale"] or now - datetime.fromisoformat(checked) > timedelta(
            hours=36
        )
        status = "Stale" if stale else "Current"
    return (
        f'<tr><th scope="row"><a href="{escape(BOARDS[name])}">{escape(name)}</a></th>'
        f'<td>{count}</td><td data-status="{status}" '
        f'data-checked="{escape(checked)}">{status}</td></tr>\n'
    )


def bar_chart(title: str, counts: Counter[str]) -> str:
    """Render labelled bars scaled to the largest count in the chart."""
    longest = max(counts.values())
    bars = "".join(
        f"<li><span>{escape(label)}</span><strong>{count}</strong>"
        f'<span class="quant-bar-track" aria-hidden="true">'
        f'<span style="width: {count / longest:.2%}"></span></span></li>'
        for label, count in sorted(
            counts.items(), key=lambda item: (-item[1], item[0].casefold())
        )
    )
    return f'<section class="quant-chart"><h2>{title}</h2><ul>{bars}</ul></section>'


def graph_panel(group: str, jobs: list[Job]) -> str:
    """Render charts for one source group."""
    selected = [job for job in jobs if not group or source_type(job) == group]
    hidden = " hidden" if group else ""
    if not selected:
        return (
            f'<div data-graph-group="{group}"{hidden}>'
            '<p class="quant-empty">No listings for these sources.</p></div>'
        )
    roles = Counter(job["category"] for job in selected)
    cities = Counter(
        city for job in selected for city in set(job["location"].split(", "))
    )
    stages = Counter(dict.fromkeys(CAREER_STAGES.values(), 0))
    stages.update(CAREER_STAGES[career_stage(job)] for job in selected)
    return (
        f'<div data-graph-group="{group}"{hidden}>'
        f'<p class="quant-graph-count"><strong>{len(selected)}</strong> '
        'listings in this snapshot</p><div class="quant-charts">'
        f"{bar_chart('By role family', roles)}{bar_chart('By location', cities)}"
        f"{bar_chart('By career stage', stages)}</div>"
        '<p class="quant-chart-note">Listings with several locations count once '
        "in each location shown.</p></div>"
    )


def main(
    snapshot: Annotated[Path, typer.Argument(help="Jobs JSON snapshot.")],
    output: Annotated[Path, typer.Argument(help="Destination for the HTML page.")],
) -> None:
    """Render Quant Jobs in Poland for GitHub Pages."""
    sources: dict[str, Source] = json.loads(snapshot.read_text(encoding="utf-8"))
    jobs = sorted(
        (job for source in sources.values() for job in source["jobs"]),
        key=lambda job: (
            job["title"].casefold(),
            job["employer"].casefold(),
            job["location"].casefold(),
        ),
    )
    now = datetime.now().astimezone()
    checked_times = [
        datetime.fromisoformat(source["checked"])
        for source in sources.values()
        if source["checked"]
    ]
    stamp = max(checked_times).strftime("%d %b %Y, %H:%M UTC") if checked_times else ""
    caption = f"Last successful refresh · {stamp}" if stamp else "Job sources"
    empty = "No matching roles on the boards we could check."
    if jobs:
        empty = "No listings match these filters."
    elif not checked_times:
        empty = "The job boards could not be loaded. Check the Fetch status tab."
    panel_dir = Path("dashboards/jobs_panel")
    template = Template((panel_dir / "index.html").read_text(encoding="utf-8"))
    assets = (panel_dir / "panel.js").read_bytes() + (
        panel_dir / "panel.css"
    ).read_bytes()
    source_names = sorted(BOARDS, key=str.casefold)
    employers = sorted({job["employer"] for job in jobs}, key=str.casefold)
    page = template.substitute(
        assets_version=sha256(assets).hexdigest()[:12],
        count=len(jobs),
        empty=empty,
        empty_hidden=" hidden" if jobs else "",
        source_options=options(SOURCE_TYPES | {name: name for name in employers}),
        career_options=options({"": "All stages"} | CAREER_STAGES),
        role_options=options(
            {role: role for role in sorted({job["category"] for job in jobs})}
        ),
        location_options=options(
            {
                city: city
                for city in sorted(
                    {city for job in jobs for city in job["location"].split(", ")}
                )
            }
        ),
        jobs="".join(map(job_row, jobs)),
        caption=caption,
        sources="".join(
            source_row(name, sources.get(name), now) for name in source_names
        ),
        graph_options="".join(
            f'<label><input type="radio" name="graph-source" value="{group}"'
            f"{' checked' if not group else ''}> {label}</label>"
            for group, label in SOURCE_TYPES.items()
        ),
        graphs="".join(graph_panel(group, jobs) for group in SOURCE_TYPES),
    )
    output.write_text(page, encoding="utf-8")


if __name__ == "__main__":
    typer.run(main)
