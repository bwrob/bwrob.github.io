# /// script
# requires-python = ">=3.12"
# dependencies = [
#     "QuantLib>=1.34",
# ]
# ///
"""Companion script: Scaffold `ql_shim/` and run the Black-Scholes smoke test."""

from __future__ import annotations

import importlib
import sys
import tempfile
from collections.abc import Generator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path

SHIM_INIT_PY = '''"""Runtime re-export shim for QuantLib."""

from QuantLib import (
    Actual365Fixed,
    AnalyticEuropeanEngine,
    BlackConstantVol,
    BlackScholesMertonProcess,
    BlackVolTermStructureHandle,
    Date,
    EuropeanExercise,
    FlatForward,
    NullCalendar,
    Option,
    PlainVanillaPayoff,
    QuoteHandle,
    Settings,
    SimpleQuote,
    VanillaOption,
    YieldTermStructureHandle,
)

__all__ = [
    "Actual365Fixed",
    "AnalyticEuropeanEngine",
    "BlackConstantVol",
    "BlackScholesMertonProcess",
    "BlackVolTermStructureHandle",
    "Date",
    "EuropeanExercise",
    "FlatForward",
    "NullCalendar",
    "Option",
    "PlainVanillaPayoff",
    "QuoteHandle",
    "Settings",
    "SimpleQuote",
    "VanillaOption",
    "YieldTermStructureHandle",
]
'''

SHIM_INIT_PYI = """import datetime as dt
from typing import ClassVar, Final, Literal, overload

type OptionType = Literal[1, -1]

class Quote: ...
class DayCounter: ...
class Calendar: ...
class YieldTermStructure: ...
class BlackVolTermStructure: ...
class PricingEngine: ...

class Date:
    @overload
    def __init__(self) -> None: ...
    @overload
    def __init__(self, serial: int, /) -> None: ...
    @overload
    def __init__(self, day: int, month: int, year: int, /) -> None: ...
    @staticmethod
    def from_date(d: dt.date, /) -> Date: ...
    def dayOfMonth(self) -> int: ...
    def month(self) -> int: ...
    def year(self) -> int: ...

class Option:
    Call: ClassVar[Final[Literal[1]]]
    Put: ClassVar[Final[Literal[-1]]]

class PlainVanillaPayoff:
    def __init__(self, option_type: OptionType, strike: float, /) -> None: ...
    def strike(self) -> float: ...

class EuropeanExercise:
    def __init__(self, date: Date, /) -> None: ...

class Actual365Fixed(DayCounter):
    def __init__(self) -> None: ...

class NullCalendar(Calendar):
    def __init__(self) -> None: ...

class SimpleQuote(Quote):
    def __init__(self, value: float, /) -> None: ...
    def value(self) -> float: ...
    def setValue(self, value: float, /) -> float: ...

class QuoteHandle:
    def __init__(self, quote: Quote, /) -> None: ...

class YieldTermStructureHandle:
    def __init__(self, term_structure: YieldTermStructure, /) -> None: ...

class FlatForward(YieldTermStructure):
    def __init__(
        self,
        reference_date: Date,
        forward: float | QuoteHandle,
        day_counter: DayCounter,
        /,
    ) -> None: ...

class BlackVolTermStructureHandle:
    def __init__(self, vol: BlackVolTermStructure, /) -> None: ...

class BlackConstantVol(BlackVolTermStructure):
    def __init__(
        self,
        reference_date: Date,
        calendar: Calendar,
        volatility: float | QuoteHandle,
        day_counter: DayCounter,
        /,
    ) -> None: ...

class BlackScholesMertonProcess:
    def __init__(
        self,
        s0: QuoteHandle,
        dividend_ts: YieldTermStructureHandle,
        risk_free_ts: YieldTermStructureHandle,
        vol_ts: BlackVolTermStructureHandle,
        /,
    ) -> None: ...

class AnalyticEuropeanEngine(PricingEngine):
    def __init__(self, process: BlackScholesMertonProcess, /) -> None: ...

class Settings:
    evaluationDate: Date
    @staticmethod
    def instance() -> Settings: ...

class VanillaOption:
    def __init__(
        self, payoff: PlainVanillaPayoff, exercise: EuropeanExercise, /
    ) -> None: ...
    def setPricingEngine(self, engine: PricingEngine, /) -> None: ...
    def NPV(self) -> float: ...
"""


@dataclass(frozen=True, slots=True, kw_only=True)
class EuropeanCallSpec:
    """Immutable market and contract inputs for a European call option."""

    spot: float
    strike: float
    eval_date: object
    maturity_date: object
    vol: float
    rate: float
    dividend: float


def scaffold_shim(root: Path) -> Path:
    """Write the three-file PEP 561 `ql_shim/` package under `root`."""
    pkg = root / "ql_shim"
    pkg.mkdir(parents=True, exist_ok=True)
    (pkg / "py.typed").write_text("", encoding="utf-8")
    (pkg / "__init__.py").write_text(SHIM_INIT_PY, encoding="utf-8")
    (pkg / "__init__.pyi").write_text(SHIM_INIT_PYI, encoding="utf-8")
    return pkg


@contextmanager
def evaluation_date(ql_mod: object, target: object) -> Generator[None]:
    """Temporarily set QuantLib's process-global evaluation date."""
    settings = ql_mod.Settings.instance()  # type: ignore[attr-defined]
    previous = settings.evaluationDate
    settings.evaluationDate = target
    try:
        yield
    finally:
        settings.evaluationDate = previous


def main() -> None:
    """Scaffold `ql_shim/`, verify zero-overhead identity, and price a call."""
    import QuantLib  # noqa: PLC0415  # pyrefly: ignore[missing-import]

    with tempfile.TemporaryDirectory() as tmp:
        tmp_path = Path(tmp)
        scaffold_shim(tmp_path)
        sys.path.insert(0, str(tmp_path))
        try:
            ql = importlib.import_module("ql_shim")
            if ql.Date is not QuantLib.Date:
                msg = "Expected zero-overhead identity: ql_shim.Date is QuantLib.Date"
                raise RuntimeError(msg)

            spec = EuropeanCallSpec(
                spot=127.62,
                strike=130.0,
                eval_date=ql.Date(8, 5, 2015),
                maturity_date=ql.Date(15, 1, 2016),
                vol=0.20,
                rate=0.001,
                dividend=0.0163,
            )
            with evaluation_date(ql, spec.eval_date):
                payoff = ql.PlainVanillaPayoff(ql.Option.Call, spec.strike)
                exercise = ql.EuropeanExercise(spec.maturity_date)
                option = ql.VanillaOption(payoff, exercise)

                day_counter = ql.Actual365Fixed()
                calendar = ql.NullCalendar()
                spot_handle = ql.QuoteHandle(ql.SimpleQuote(spec.spot))
                rate_ts = ql.YieldTermStructureHandle(
                    ql.FlatForward(spec.eval_date, spec.rate, day_counter)
                )
                div_ts = ql.YieldTermStructureHandle(
                    ql.FlatForward(spec.eval_date, spec.dividend, day_counter)
                )
                vol_ts = ql.BlackVolTermStructureHandle(
                    ql.BlackConstantVol(spec.eval_date, calendar, spec.vol, day_counter)
                )
                process = ql.BlackScholesMertonProcess(
                    spot_handle, div_ts, rate_ts, vol_ts
                )
                option.setPricingEngine(ql.AnalyticEuropeanEngine(process))
                print("Verified identity: ql_shim.Date is QuantLib.Date")
                print(f"Calculated NPV: {float(option.NPV()):.4f}")
        finally:
            sys.path.remove(str(tmp_path))


if __name__ == "__main__":
    main()
