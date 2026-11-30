"""Browse quantitative jobs in Poland from public job boards."""

# Marimo executes imports and reactive cell definitions in the browser.
# ruff: noqa: ANN001, ANN202, INP001, PLC0415, PLR1711
import marimo

__generated_with = "0.26.0"
app = marimo.App(width="full", app_title="Quant Jobs in Poland | bwrob.dev")


@app.cell
def _():
    import json
    import pathlib
    from datetime import datetime, timedelta
    from html import escape

    import marimo as mo

    return datetime, escape, json, mo, pathlib, timedelta


@app.cell
def _():
    boards = {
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
    }
    intermediaries = {
        "ALTEN",
        "Belvedere Recruitment",
        "Capgemini",
        "CompatibL",
        "Crisil",
        "EY",
        "Grafton Recruitment",
        "Hays",
        "ITDS",
        "KPMG",
        "Luxoft",
        "Mindbox Group",
        "SNI Consulting",
        "Verita HR",
        "Yard Corporate",
    }
    return boards, intermediaries


@app.cell
def _(boards, mo):
    search = mo.ui.text(
        placeholder="e.g. credit risk", label="Search", debounce=250, full_width=True
    )
    source_filter = mo.ui.dropdown(
        ["All sources", "Direct employers", "Agencies and consultancies", *boards],
        value="All sources",
        label="Source",
        full_width=True,
    )
    return search, source_filter


@app.cell
def _(mo):
    mo.Html("""
      <nav class="quant-breadcrumb" aria-label="Breadcrumb">
        <a href="../">bwrob.dev</a><span aria-hidden="true"> / </span>Quant jobs
      </nav>
      <header class="quant-hero">
        <div class="quant-kicker"><span></span> POLAND · DAILY JOB WATCH</div>
        <h1>Quant Jobs in Poland</h1>
        <p>Browse jobs in quantitative finance, risk modelling, model validation,
          valuation, and engineering for markets and investment analytics.</p>
      </header>
    """)
    return


@app.cell
async def _(intermediaries, json, mo, pathlib):
    location = mo.notebook_location()
    snapshot_path = location / "public" / "jobs.json" if location else None
    sources = {}
    if snapshot_path is not None:
        snapshot_url = str(snapshot_path)
        if snapshot_url.startswith(("http://", "https://")):
            from pyodide.ffi import JsException
            from pyodide.http import pyfetch

            try:
                response = await pyfetch(snapshot_url, cache="no-cache")
                if response.ok:
                    sources = await response.json()
            except (JsException, OSError, ValueError):
                pass
        elif pathlib.Path(snapshot_path).is_file():
            sources = json.loads(
                pathlib.Path(snapshot_path).read_text(encoding="utf-8")
            )
    jobs = sorted(
        (
            {**job, "intermediary": job["employer"] in intermediaries}
            for source in sources.values()
            for job in source["jobs"]
        ),
        key=lambda job: (
            job["title"].casefold(),
            job["employer"].casefold(),
            job["location"].casefold(),
        ),
    )
    return jobs, sources


@app.cell
def _(boards, datetime, mo, sources, timedelta):
    from html import escape as _escape

    def source_status(name: str, board: str) -> str:
        source = sources.get(name)
        count = "—"
        status = "Unavailable"
        if source and source["checked"]:
            count = str(len(source["jobs"]))
            checked = datetime.fromisoformat(source["checked"])
            stale = source["stale"] or datetime.now(
                checked.tzinfo
            ) - checked > timedelta(hours=36)
            status = "Stale" if stale else "Current"
        return (
            f'<tr><th scope="row"><a href="{_escape(board)}">{_escape(name)}</a></th>'
            f'<td>{count}</td><td data-status="{status}">{status}</td></tr>'
        )

    checked_times = [
        datetime.fromisoformat(source["checked"])
        for source in sources.values()
        if source["checked"]
    ]
    stamp = max(checked_times).strftime("%d %b %Y, %H:%M UTC") if checked_times else ""
    caption = f"Last successful refresh · {stamp}" if stamp else "Job sources"

    rows = "".join(
        source_status(name, boards[name]) for name in sorted(boards, key=str.casefold)
    )
    fetch_status = mo.Html(f"""
      <div class="quant-fetch">
        <table class="quant-sources">
          <caption>{caption}</caption>
          <thead><tr><th scope="col">Source</th><th scope="col">Matches</th>
            <th scope="col">Status</th></tr></thead>
          <tbody>{rows}</tbody>
        </table>
      </div>
    """)
    return (fetch_status,)


@app.cell
def _(jobs, mo):
    categories = sorted({job["category"] for job in jobs})
    role_filter = mo.ui.dropdown(
        ["All role families", *categories],
        value="All role families",
        label="Role family",
        full_width=True,
    )
    locations = sorted({city for job in jobs for city in job["location"].split(", ")})
    location_filter = mo.ui.dropdown(
        ["All locations", *locations],
        value="All locations",
        label="Location",
        full_width=True,
    )
    return location_filter, role_filter


@app.cell
def _(location_filter, mo, role_filter, search, source_filter):
    fields = "".join(
        f"<div>{control.text}</div>"
        for control in (search, source_filter, role_filter, location_filter)
    )
    job_filters = mo.Html(f'<div class="quant-filters">{fields}</div>')
    return (job_filters,)


@app.cell
def _(jobs, location_filter, role_filter, search, source_filter):
    words = search.value.casefold().split()
    chosen_source = source_filter.value
    matching = [
        job
        for job in jobs
        if (
            (
                chosen_source
                in (
                    "All sources",
                    job["employer"],
                    "Agencies and consultancies"
                    if job["intermediary"]
                    else "Direct employers",
                )
            )
            and (role_filter.value in ("All role families", job["category"]))
            and (
                location_filter.value == "All locations"
                or location_filter.value in job["location"].split(", ")
            )
            and all(
                word
                in " ".join(
                    (job["title"], job["employer"], job["category"], job["location"])
                ).casefold()
                for word in words
            )
        )
    ]
    return (matching,)


@app.cell
def _(escape, jobs, matching, mo, sources):
    def job_row(job: dict) -> str:
        employer = escape(job["employer"])
        source_type = " · Agency or consultancy" if job["intermediary"] else ""
        date = (
            f"<time datetime='{escape(job['updated'])}'>{escape(job['updated'])}</time>"
            if job["updated"]
            else ""
        )
        return (
            '<li class="quant-job">'
            f'<span class="quant-employer">{employer}</span>'
            '<div class="quant-job-main">'
            f'<a href="{escape(job["url"])}" target="_blank" rel="noopener noreferrer">'
            f'{escape(job["title"])} <span aria-hidden="true">↗</span></a>'
            f'<div class="quant-job-meta">{escape(job["location"])} · '
            f"{escape(job['category'])}{source_type}</div>"
            f"</div>{date}</li>"
        )

    if matching:
        results = '<ul class="quant-jobs">' + "".join(map(job_row, matching)) + "</ul>"
    elif jobs:
        results = '<p class="quant-empty">No listings match these filters.</p>'
    elif any(source["checked"] for source in sources.values()):
        results = (
            '<p class="quant-empty">No matching roles on the boards we could check.</p>'
        )
    else:
        results = (
            '<p class="quant-empty">The job boards could not be loaded. '
            "Check the Fetch status tab for source details.</p>"
        )

    job_results = mo.Html(f"""
      <section class="quant-results" aria-label="Open roles" aria-live="polite">
        <div class="quant-results-heading"><h2>Open roles</h2>
          <span>{len(matching)} of {len(jobs)} listed</span></div>
        {results}
      </section>
    """)
    return (job_results,)


@app.cell
def _(mo):
    graph_sources = mo.ui.radio(
        ["All sources", "Direct employers", "Agencies and consultancies"],
        value="All sources",
        label="Sources",
        inline=True,
    )
    return (graph_sources,)


@app.cell
def _(escape, graph_sources, jobs, mo):
    from collections import Counter

    selected = [
        job
        for job in jobs
        if graph_sources.value
        in (
            "All sources",
            "Agencies and consultancies" if job["intermediary"] else "Direct employers",
        )
    ]

    def bar_chart(title: str, counts: Counter[str]) -> str:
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

    if selected:
        roles = Counter(job["category"] for job in selected)
        city_counts = Counter(
            city for job in selected for city in set(job["location"].split(", "))
        )
        graph_results = mo.Html(f"""
          <p class="quant-graph-count" aria-live="polite">
            <strong>{len(selected)}</strong> listings in this snapshot
          </p>
          <div class="quant-charts">
            {bar_chart("By role family", roles)}
            {bar_chart("By location", city_counts)}
          </div>
          <p class="quant-chart-note">
            Listings with several locations count once in each location shown.
          </p>
        """)
    else:
        graph_results = mo.Html(
            '<p class="quant-empty" aria-live="polite">'
            "No listings for these sources.</p>"
        )
    graphs_panel = mo.vstack([graph_sources, graph_results])
    return (graphs_panel,)


@app.cell
def _(job_filters, job_results, mo):
    jobs_panel = mo.vstack([job_filters, job_results])
    return (jobs_panel,)


@app.cell
def _(mo):
    tab_state = mo.state("Jobs")
    return (tab_state,)


@app.cell
def _(fetch_status, graphs_panel, jobs_panel, mo, tab_state):
    get_tab, set_tab = tab_state
    mo.ui.tabs(
        {"Jobs": jobs_panel, "Graphs": graphs_panel, "Fetch status": fetch_status},
        value=get_tab(),
        on_change=set_tab,
    )
    return


if __name__ == "__main__":
    app.run()
