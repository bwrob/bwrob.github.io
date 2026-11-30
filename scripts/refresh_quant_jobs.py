"""Read public employer boards and write the Jobs Panel snapshot."""

# ruff: noqa: INP001

import json
import logging
import re
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from html import unescape
from html.parser import HTMLParser
from pathlib import Path
from typing import Annotated, TypedDict, cast, override
from urllib.parse import urlencode, urlsplit
from urllib.request import urlopen

import typer

LOGGER = logging.getLogger(__name__)
UBS_BOARD = "https://jobs.ubs.com/TGnewUI/Search/home/HomeWithPreLoad"
UBS_PARAMS = {"partnerid": "25008", "siteid": "5012"}
POINT72_API = "https://boards-api.greenhouse.io/v1/boards/point72/jobs"
SOURCE_ERRORS = (KeyError, OSError, TypeError, ValueError, AttributeError)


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


class Preload(HTMLParser):
    """Read the job data from the UBS job board's hidden preload input."""

    data: str | None = None

    @override
    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        """Capture the preload value with HTML character references decoded."""
        attributes = dict(attrs)
        if tag == "input" and attributes.get("id") == "preLoadJSON":
            self.data = attributes.get("value")


def _get(url: str) -> str:
    with urlopen(url, timeout=15) as response:  # noqa: S310  # Fixed HTTPS boards.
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


def _point72() -> list[Job]:
    payload = cast("dict[str, list[GreenhouseJob]]", json.loads(_get(POINT72_API)))
    jobs: list[Job] = []
    for source in payload["jobs"]:
        location = source["location"]["name"]
        if not re.search(r"\b(?:warsaw|warszawa|poland)\b", location, re.IGNORECASE):
            continue
        title = unescape(source["title"]).strip()
        category = _category(title)
        if not category:
            continue
        url = urlsplit(source["absolute_url"])
        if url.scheme != "https" or url.hostname not in {
            "boards.greenhouse.io",
            "job-boards.greenhouse.io",
            "careers.point72.com",
        }:
            continue
        jobs.append(
            Job(
                title=title,
                employer="Point72",
                location="Warsaw"
                if re.search(r"warsaw|warszawa", location, re.IGNORECASE)
                else "Poland",
                category=category,
                updated=source["updated_at"][:10],
                url=url.geturl(),
            )
        )
    return jobs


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
    with ThreadPoolExecutor(max_workers=2) as pool:
        adapters = {"UBS": _ubs, "Point72": _point72}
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
