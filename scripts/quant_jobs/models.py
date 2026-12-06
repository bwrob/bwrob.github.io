"""Shared record types for the Jobs Panel snapshot."""

from typing import NotRequired, TypedDict


class Job(TypedDict):
    """The fields shown for each opening."""

    title: str
    employer: str
    location: str
    category: str
    updated: str
    url: str
    early_career: NotRequired[bool]
    first_seen: NotRequired[str]
    weak: NotRequired[bool]
    # Set by adapters when the description could not be read; never published.
    unchecked: NotRequired[bool]


class Source(TypedDict):
    """Jobs and metadata from the last successful check of one employer."""

    jobs: list[Job]
    checked: str
    stale: bool
    tracked_since: NotRequired[str]
