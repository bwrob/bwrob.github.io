"""Render the Jobs Panel snapshot as static HTML."""

import json
import re
from collections import Counter
from datetime import UTC, date, datetime, timedelta
from email.utils import format_datetime
from hashlib import sha256
from html import escape
from pathlib import Path
from string import Template
from typing import Annotated
from urllib.parse import urlsplit

import typer

from scripts.quant_jobs.models import Job, Source
from scripts.quant_jobs.trends import Counts, Day, trends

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
    "BNP Paribas Bank Polska": "https://www.pracuj.pl/praca/bnp%20paribas%20bank%20polska;kw",
    "Alior Bank": "https://www.pracuj.pl/praca/alior%20bank;kw",
    "ENEQUANT": "https://www.pracuj.pl/praca/enequant;kw",
    "E.ON Polska": "https://www.pracuj.pl/praca/e.on%20polska;kw",
    "Veolia Energy Contracting": "https://www.pracuj.pl/praca/veolia%20energy%20contracting;kw",
    "Tauron Nowa Energia": "https://www.pracuj.pl/praca/tauron%20nowa%20energia;kw",
    "VeloBank": "https://www.pracuj.pl/praca/velobank;kw",
    "Toyota Bank Polska": "https://www.pracuj.pl/praca/toyota%20bank%20polska;kw",
    "SMARTT RE": "https://www.pracuj.pl/praca/smartt%20re;kw",
    "IPOPEMA Securities": "https://www.pracuj.pl/praca/ipopema%20securities;kw",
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
    "Aviva": "https://aviva.wd1.myworkdayjobs.com/External",
    "Pexapark": "https://jobs.pexapark.com/jobs",
    "Nationale-Nederlanden": "https://www.nn.pl/kariera",
    "Warta": "https://www.warta.pl/kariera/oferty-pracy-warta/",
    "JustJoin.it": "https://justjoin.it/job-offers/all-locations/data",
    "Bank Pekao": "https://karieranabank.pl/search/",
    "Bank Millennium": (
        "https://millenniumelearning.csod.com/ux/ats/careersite/2/home"
        "?c=millenniumelearning"
    ),
    "Michael Page": "https://www.michaelpage.pl/en/jobs",
    "GTS": "https://careers-gtsx.icims.com/jobs/search",
    "Euroclear": "https://don.fa.em2.oraclecloud.com/hcmUI/CandidateExperience/en/sites/CX_1003/jobs",
}
INTERMEDIARIES = {
    "ALTEN",
    "Aon",
    "B2Bnetwork",
    "Belvedere Recruitment",
    "Capco",
    "Capgemini",
    "CompatibL",
    "Crisil",
    "Cyclad",
    "Deloitte",
    "emagine Polska",
    "EY",
    "Globaldev Group",
    "Grafton Recruitment",
    "Hays",
    "ITDS",
    "KPMG",
    "Link Group",
    "Luxoft",
    "Management Solutions",
    "Michael Page",
    "Mindbox Group",
    "Optiveum",
    "PeopleTrust",
    "PwC",
    "SNI Consulting",
    "Sollers Consulting",
    "TALENT HUNTER",
    "Verita HR",
    "Vistulo",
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
NEW_WINDOW = timedelta(days=7)
STATUS_ORDER = {"Unavailable": 0, "Stale": 1, "Current": 2}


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


def tracked_long_enough(source: Source, now: datetime) -> bool:
    """Whether a source has a full window of first-seen history."""
    since = source.get("tracked_since")
    return bool(since) and now - datetime.fromisoformat(since) >= NEW_WINDOW


def is_new(job: Job, source: Source, now: datetime) -> bool:
    """Whether the listing's date falls within the last week.

    Boards that publish a posting date use it. Otherwise the first-seen date
    counts, but only once the source has a week of history, and never for
    listings already on the board when tracking began.
    """
    cutoff = (now - NEW_WINDOW).date().isoformat()
    if job["updated"]:
        return job["updated"] >= cutoff
    first_seen = job.get("first_seen", "")
    since = source.get("tracked_since", "")
    return (
        tracked_long_enough(source, now)
        and first_seen > since[:10]
        and first_seen >= cutoff
    )


PAGE_URL = "https://bwrob.dev/quant-jobs-watch/"
FEED_ITEMS = 50


def feed_xml(new_jobs: list[Job], now: datetime) -> str:
    """Render the new listings as an RSS 2.0 feed, newest first."""
    items: list[str] = []
    for job in sorted(new_jobs, key=shown_date, reverse=True)[:FEED_ITEMS]:
        day = shown_date(job)
        posted = (
            format_datetime(datetime.fromisoformat(day).replace(tzinfo=UTC))
            if day
            else format_datetime(now)
        )
        text = f"{job['employer']} · {job['location']} · {job['category']}"
        items.append(
            "<item>"
            f"<title>{escape(job['title'])} ({escape(job['employer'])})</title>"
            f"<link>{escape(job['url'])}</link>"
            f'<guid isPermaLink="false">{escape(job["url"])}</guid>'
            f"<pubDate>{posted}</pubDate>"
            f"<description>{escape(text)}</description>"
            "</item>"
        )
    return (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<rss version="2.0" xmlns:atom="http://www.w3.org/2005/Atom"><channel>'
        "<title>Quant Jobs in Poland: new listings</title>"
        f"<link>{PAGE_URL}</link>"
        "<description>Listings from the last week at tracked employers.</description>"
        f"<lastBuildDate>{format_datetime(now)}</lastBuildDate>"
        f'<atom:link href="{PAGE_URL}feed.xml" rel="self" type="application/rss+xml"/>'
        + "".join(items)
        + "</channel></rss>\n"
    )


def shown_date(job: Job) -> str:
    """Return the posting date, or the first-seen date when the board has none."""
    return job["updated"] or job.get("first_seen", "")


def job_row(job: Job, *, new: bool) -> str:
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
    first_seen = escape(job.get("first_seen", ""))
    shown = escape(shown_date(job))
    date = ""
    if updated:
        date = f'<time datetime="{updated}" title="Posted">{updated}</time>'
    elif first_seen:
        date = (
            f'<time class="quant-seen" datetime="{first_seen}" '
            f'title="No posting date; first seen by this tracker">'
            f"seen {first_seen}</time>"
        )
    url = job["url"]
    link = f'<span class="quant-title">{title}</span>'
    if urlsplit(url).scheme in {"http", "https"}:
        link = (
            f'<a href="{escape(url)}" target="_blank" rel="noopener noreferrer">'
            f'{link} <span class="quant-arrow" aria-hidden="true">↗</span></a>'
        )
    badge = '<span class="quant-new">New</span>' if new else ""
    return (
        f'<li class="quant-job" data-employer="{employer}" data-group="{group}" '
        f'data-category="{category}" data-location="{location}" data-title="{title}"'
        f' data-career-stage="{stage}" data-date="{shown}"'
        f' data-new="{str(new).lower()}">'
        f'<span class="quant-employer">{employer}</span>'
        f'<div class="quant-job-main">{badge}{link}'
        f'<div class="quant-job-meta">{location} · {category}'
        f"{source_label} · {career_label}</div>"
        f"</div>{date}</li>\n"
    )


def source_status(source: Source | None, now: datetime) -> str:
    """Classify a source as Current, Stale, or Unavailable."""
    if not source or not source["checked"]:
        return "Unavailable"
    age = now - datetime.fromisoformat(source["checked"])
    return "Stale" if source["stale"] or age > timedelta(hours=36) else "Current"


def source_order(
    name: str, source: Source | None, now: datetime
) -> tuple[int, int, str]:
    """Sort problems first, then the sources with the most positions."""
    count = len(source["jobs"]) if source and source["checked"] else -1
    return (STATUS_ORDER[source_status(source, now)], -count, name.casefold())


def source_row(name: str, source: Source | None, now: datetime) -> str:
    """Render the last known status for one source."""
    count = "—"
    checked = ""
    status = source_status(source, now)
    if source and source["checked"]:
        count = str(len(source["jobs"]))
        checked = source["checked"]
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


def added_on(job: Job, source: Source, day: str) -> bool:
    """Whether the listing first appeared on this day, after tracking began."""
    first_seen = job.get("first_seen", "")
    return first_seen == day and first_seen > source.get("tracked_since", "")[:10]


def day_counts(
    sources: dict[str, Source],
    day: str,
    before: dict[str, Source] | None = None,
) -> Day:
    """Count one snapshot's listings per group, role family, city, and stage.

    With the previous snapshot, also count the listings that closed since then.
    A listing counts as closed only when its source was fresh in both snapshots,
    so a broken adapter does not look like a wave of closures.
    """
    listed = [(job, source) for source in sources.values() for job in source["jobs"]]
    gone: list[tuple[Job, int | None]] = []
    if before:
        for name, source in sources.items():
            old = before.get(name)
            if not old or source["stale"] or old["stale"] or not source["checked"]:
                continue
            current = {job["url"] for job in source["jobs"]}
            since = old.get("tracked_since", "")[:10]
            for job in old["jobs"]:
                if job["url"] in current:
                    continue
                first_seen = job.get("first_seen", "")
                lived = (
                    (date.fromisoformat(day) - date.fromisoformat(first_seen)).days
                    if first_seen and since and first_seen > since
                    else None
                )
                gone.append((job, lived))
    groups: dict[str, Counts] = {}
    closed: dict[str, list[tuple[str, int]]] = {}
    for group in SOURCE_TYPES:
        selected = [
            (job, source)
            for job, source in listed
            if not group or source_type(job) == group
        ]
        jobs = [job for job, _ in selected]
        leaving = [
            (job, lived)
            for job, lived in gone
            if not group or source_type(job) == group
        ]
        closed[group] = [
            (job["category"], lived) for job, lived in leaving if lived is not None
        ]
        groups[group] = Counts(
            total=len(jobs),
            added=sum(added_on(job, source, day) for job, source in selected),
            removed=len(leaving),
            role=dict(Counter(job["category"] for job in jobs)),
            location=dict(
                Counter(
                    city for job in jobs for city in set(job["location"].split(", "))
                )
            ),
            stage=dict(Counter(CAREER_STAGES[career_stage(job)] for job in jobs)),
            employer=dict(Counter(job["employer"] for job in jobs)),
        )
    return Day(date=day, groups=groups, closed=closed)


def load_history(snapshots: Path | None) -> list[Day]:
    """Read the daily snapshot archive (one YYYY-MM-DD.json per day)."""
    if snapshots is None or not snapshots.is_dir():
        return []
    days: list[Day] = []
    before: dict[str, Source] | None = None
    for path in sorted(snapshots.glob("????-??-??.json")):
        sources: dict[str, Source] = json.loads(path.read_text(encoding="utf-8"))
        days.append(day_counts(sources, path.stem, before))
        before = sources
    return days


def week_summary(history: list[Day], now: datetime) -> str:
    """Headline for the Stats tab: roles added and closed in the last 7 days."""
    cutoff = (now - timedelta(days=7)).date().isoformat()
    recent = [day["groups"][""] for day in history[1:] if day["date"] > cutoff]
    if not recent:
        return ""
    added = sum(counts["added"] for counts in recent)
    removed = sum(counts["removed"] for counts in recent)
    return (
        f'<p class="quant-headline"><strong>{added}</strong> added · '
        f"<strong>{removed}</strong> closed in the last 7 days</p>"
    )


def graph_panel(group: str, jobs: list[Job], history: list[Day]) -> str:
    """Render trends and today's charts for one source group."""
    selected = [job for job in jobs if not group or source_type(job) == group]
    hidden = " hidden" if group else ""
    if not selected:
        return (
            f'<div data-graph-group="{group}"{hidden}>{trends(history, group)}'
            '<p class="quant-empty">No listings for these sources.</p></div>'
        )
    roles = Counter(job["category"] for job in selected)
    cities = Counter(
        city for job in selected for city in set(job["location"].split(", "))
    )
    stages = Counter(dict.fromkeys(CAREER_STAGES.values(), 0))
    stages.update(CAREER_STAGES[career_stage(job)] for job in selected)
    return (
        f'<div data-graph-group="{group}"{hidden}>{trends(history, group)}'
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
    snapshots: Annotated[
        Path | None, typer.Option(help="Directory of daily YYYY-MM-DD.json snapshots.")
    ] = None,
) -> None:
    """Render Quant Jobs in Poland for GitHub Pages."""
    sources: dict[str, Source] = json.loads(snapshot.read_text(encoding="utf-8"))
    now = datetime.now().astimezone()
    history = load_history(snapshots)
    listed = sorted(
        (
            (job, is_new(job, source, now))
            for source in sources.values()
            for job in source["jobs"]
        ),
        key=lambda item: (
            item[0]["title"].casefold(),
            item[0]["employer"].casefold(),
            item[0]["location"].casefold(),
        ),
    )
    jobs = [job for job, _ in listed]
    new_ready = any(new for _, new in listed)
    checked_times = [
        datetime.fromisoformat(source["checked"])
        for source in sources.values()
        if source["checked"]
    ]
    stamp = max(checked_times).strftime("%d %b %Y, %H:%M UTC") if checked_times else ""
    caption = f"Last successful refresh · {stamp}" if stamp else "Job sources"
    updated = f" · updated {stamp}" if stamp else ""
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
    source_names = sorted(
        BOARDS, key=lambda name: source_order(name, sources.get(name), now)
    )
    employers = sorted({job["employer"] for job in jobs}, key=str.casefold)
    page = template.substitute(
        assets_version=sha256(assets).hexdigest()[:12],
        count=len(jobs),
        updated=updated,
        new_hidden="" if new_ready else " hidden",
        empty=empty,
        empty_hidden=" hidden" if jobs else "",
        headline=week_summary(history, now),
        source_options=options(
            {"": "All sources"} | {name: name for name in employers}
        ),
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
        jobs="".join(job_row(job, new=new) for job, new in listed),
        caption=caption,
        sources="".join(
            source_row(name, sources.get(name), now) for name in source_names
        ),
        graph_options="".join(
            f'<label><input type="radio" name="graph-source" value="{group}"'
            f"{' checked' if not group else ''}> {label}</label>"
            for group, label in SOURCE_TYPES.items()
        ),
        graphs="".join(graph_panel(group, jobs, history) for group in SOURCE_TYPES),
    )
    output.write_text(page, encoding="utf-8")
    new_jobs = [job for job, new in listed if new]
    (output.parent / "feed.xml").write_text(feed_xml(new_jobs, now), encoding="utf-8")


if __name__ == "__main__":
    typer.run(main)
