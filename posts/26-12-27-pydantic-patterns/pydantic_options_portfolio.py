# /// script
# requires-python = ">=3.12"
# dependencies = [
#     "pycountry>=26.2.16",
#     "pydantic>=2.11.7,<3",
#     "pydantic-extra-types>=2.11.1",
# ]
# ///
"""Patterns for representing nested, non-tabular data with Pydantic.

Demonstrated with an equity options portfolio across exercise styles.
"""

import datetime as dt
from enum import StrEnum, auto
from itertools import pairwise
from typing import Annotated, Literal, NamedTuple, Self

from pydantic import (
    AfterValidator,
    BaseModel,
    BeforeValidator,
    ConfigDict,
    Field,
    PositiveFloat,
    PositiveInt,
    computed_field,
    field_validator,
    model_validator,
)
from pydantic_extra_types.currency_code import Currency


class Model(BaseModel):
    """Base Pydantic model with strict shared validation defaults."""

    model_config = ConfigDict(
        # Make models immutable so post-init mutations cannot bypass validators.
        frozen=True,
        # Strip surrounding whitespace before checking minimum string length.
        str_strip_whitespace=True,
        # Disallow empty strings, this is usually a sign of malformed data.
        # Allow per model where it is a confirmed valid value.
        str_min_length=1,
        # Forbid additional fields when validating.
        extra="forbid",
        # Guard against nan and infinite values in floats.
        allow_inf_nan=False,
        # Populate field descriptions in JSON Schema from attribute docstrings.
        use_attribute_docstrings=True,
    )


class ExerciseType(StrEnum):
    """Supported option exercise styles."""

    european = auto()
    american = auto()


class OptionRight(StrEnum):
    """Option payoff direction."""

    call = auto()
    put = auto()


_COMPACT_DATE_LEN = 8


def _parse_compact_date(value: object) -> object:
    """Accept compact YYYYMMDD strings or ints alongside standard ISO dates."""
    if isinstance(value, int) and not isinstance(value, bool):
        text = str(value)
        if len(text) != _COMPACT_DATE_LEN:
            msg = f"Expected an 8-digit YYYYMMDD date integer, got {value!r}."
            raise ValueError(msg)
        return dt.date.fromisoformat(text)
    if isinstance(value, str):
        stripped = value.strip()
        if (
            len(stripped) == _COMPACT_DATE_LEN
            and stripped.isascii()
            and stripped.isdigit()
        ):
            return dt.date.fromisoformat(stripped)
        return stripped
    return value


type MarketDate = Annotated[dt.date, BeforeValidator(_parse_compact_date)]


class EuropeanExercise(Model):
    """European exercise terms: exercisable only on `expiry` at `strike`."""

    exercise_type: Literal[ExerciseType.european] = ExerciseType.european
    """Exercise style discriminator."""
    strike: PositiveFloat
    """Strike price in the option's currency."""
    expiry: MarketDate
    """Single date on which the option may be exercised."""


class AmericanExercise(Model):
    """American exercise terms: exercisable on any date in the window at `strike`."""

    exercise_type: Literal[ExerciseType.american] = ExerciseType.american
    """Exercise style discriminator."""
    strike: PositiveFloat
    """Strike price in the option's currency."""
    window_start: MarketDate
    """First permitted exercise date (inclusive)."""
    window_end: MarketDate
    """Last permitted exercise date (inclusive)."""

    @model_validator(mode="after")
    def validate_window(self) -> Self:
        """Ensure the American exercise window spans more than one day.

        Single-day exercise rights must be booked as `EuropeanExercise`.
        """
        if self.window_end <= self.window_start:
            msg = f"Invalid window {self.window_start}-{self.window_end}."
            raise ValueError(msg)
        return self


type Exercise = Annotated[
    EuropeanExercise | AmericanExercise,
    Field(discriminator="exercise_type"),
]


class ExerciseSpan(NamedTuple):
    """Inclusive date bounds for an exercise entry."""

    start: dt.date
    end: dt.date


def _exercise_span(exercise: Exercise) -> ExerciseSpan:
    """Return inclusive `(start, end)` dates for an exercise entry."""
    match exercise:
        case EuropeanExercise(expiry=expiry):
            return ExerciseSpan(expiry, expiry)
        case AmericanExercise(window_start=start, window_end=end):
            return ExerciseSpan(start, end)


type SecurityId = Annotated[
    str,
    Field(pattern=r"^[A-Za-z0-9._-]+$"),
    AfterValidator(str.upper),
]


class InstrumentType(StrEnum):
    """Supported equity option types used as discriminated-union tags."""

    european_option = auto()
    american_option = auto()
    bermudan_option = auto()


class _BaseOption[T: InstrumentType, E: Exercise | tuple[Exercise, ...]](Model):
    """Common schema shared by all equity option instruments."""

    instrument_type: T
    """Option type discriminator tag."""
    option_right: OptionRight
    """Option payoff direction (`call` or `put`)."""
    exercise: E
    """Exercise terms or schedule for the option."""
    instrument_identifier: SecurityId
    """Option contract identifier (ISIN, FIGI, collapsed OCC symbol, or internal ID)."""
    instrument_currency: Currency
    """Option settlement/payoff currency (ISO 4217)."""
    underlying_identifier: SecurityId
    """Underlying equity identifier (e.g., ISIN, SEDOL, FIGI, or internal ID)."""
    underlying_amount: PositiveInt
    """Number of underlying shares covered by the option."""
    underlying_currency: Currency
    """Quoting currency of the underlying equity (ISO 4217)."""

    @computed_field
    @property
    def final_expiry(self) -> dt.date:
        """Latest date on which the option can be exercised."""
        match self.exercise:
            case tuple() as schedule:
                return max(_exercise_span(ex).end for ex in schedule)
            case exercise:
                return _exercise_span(exercise).end

    @model_validator(mode="after")
    def is_not_quanto(self) -> Self:
        """Reject cross-currency (quanto or composite) options."""
        if self.instrument_currency != self.underlying_currency:
            msg = (
                "Cross-currency (quanto/composite) options are forbidden by policy. "
                f"Policy violation for {self.instrument_identifier}."
            )
            raise ValueError(msg)
        return self


class EuropeanOption(
    _BaseOption[Literal[InstrumentType.european_option], EuropeanExercise]
):
    """Equity option exercisable only on a single expiry date."""

    instrument_type: Literal[InstrumentType.european_option] = (
        InstrumentType.european_option
    )
    """Discriminator tag for European options."""
    exercise: EuropeanExercise
    """Single-date exercise terms."""


class AmericanOption(
    _BaseOption[Literal[InstrumentType.american_option], AmericanExercise]
):
    """Equity option exercisable on any date within a continuous window."""

    instrument_type: Literal[InstrumentType.american_option] = (
        InstrumentType.american_option
    )
    """Discriminator tag for American options."""
    exercise: AmericanExercise
    """Continuous-window exercise terms."""


class BermudanOption(
    _BaseOption[Literal[InstrumentType.bermudan_option], tuple[Exercise, ...]]
):
    """Equity option exercisable on discrete dates or windows (typically OTC)."""

    instrument_type: Literal[InstrumentType.bermudan_option] = (
        InstrumentType.bermudan_option
    )
    """Discriminator tag for Bermudan options."""
    # Allow a 1-leg schedule for OTC wrappers that book a single Bermudan date.
    exercise: tuple[Exercise, ...] = Field(min_length=1)
    """Non-empty schedule of European dates or American exercise windows."""

    @field_validator("exercise", mode="after")
    @classmethod
    def validate_schedule(cls, value: tuple[Exercise, ...]) -> tuple[Exercise, ...]:
        """Sort exercise entries chronologically and reject overlapping dates."""
        ordered = tuple(sorted(value, key=_exercise_span))
        for prev, curr in pairwise(ordered):
            prev_end = _exercise_span(prev).end
            curr_start = _exercise_span(curr).start
            if curr_start <= prev_end:
                msg = (
                    "Overlapping or duplicate exercise dates in Bermudan schedule: "
                    f"{prev_end} and {curr_start}."
                )
                raise ValueError(msg)
        return ordered


type Instrument = Annotated[
    EuropeanOption | AmericanOption | BermudanOption,
    Field(discriminator="instrument_type"),
]


class Portfolio(Model):
    """Options trading portfolio."""

    name: str
    """Portfolio or trading book name."""
    manager: str
    """Portfolio manager or book owner."""
    accounting_currency: Currency
    """Portfolio base/reporting currency (ISO 4217)."""
    instruments: tuple[Instrument, ...]
    """Option instruments held in the portfolio."""

    @computed_field
    @property
    def currencies(self) -> tuple[Currency, ...]:
        """Sorted unique settlement currencies across portfolio instruments."""
        return tuple(sorted({inst.instrument_currency for inst in self.instruments}))
