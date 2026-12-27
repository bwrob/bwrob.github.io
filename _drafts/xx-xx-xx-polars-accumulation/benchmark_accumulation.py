# /// script
# requires-python = ">=3.12"
# dependencies = [
#     "pandas>=2.2",
#     "polars>=1.0",
#     "pydantic>=2.0",
# ]
# ///
"""Companion script: Row-based vs columnar accumulation benchmark."""

from __future__ import annotations

import gc
import time
import tracemalloc
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import NamedTuple, TypedDict

import pandas as pd  # pyrefly: ignore[missing-import]
import polars as pl
from pydantic import BaseModel

type ColumnValue = list[int] | list[str] | list[float] | list[bool]

USER_SCHEMA = pl.Schema(
    {
        "user_id": pl.Int64,
        "username": pl.String,
        "email": pl.String,
        "age": pl.Int64,
        "balance": pl.Float64,
        "is_active": pl.Boolean,
        "department": pl.String,
        "role": pl.String,
    }
)


class UserModel(BaseModel):
    """Pydantic schema used strictly at ingress boundaries."""

    user_id: int
    username: str
    email: str
    age: int
    balance: float
    is_active: bool
    department: str
    role: str


class UserTuple(NamedTuple):
    """NamedTuple row representation."""

    user_id: int
    username: str
    email: str
    age: int
    balance: float
    is_active: bool
    department: str
    role: str


class TypedDictUser(TypedDict):
    """TypedDict row representation (plain dict at runtime)."""

    user_id: int
    username: str
    email: str
    age: int
    balance: float
    is_active: bool
    department: str
    role: str


@dataclass(slots=True)
class UserAccumulator:
    """Columnar accumulator guaranteeing equal column lengths via `append`."""

    user_id: list[int] = field(default_factory=list)
    username: list[str] = field(default_factory=list)
    email: list[str] = field(default_factory=list)
    age: list[int] = field(default_factory=list)
    balance: list[float] = field(default_factory=list)
    is_active: list[bool] = field(default_factory=list)
    department: list[str] = field(default_factory=list)
    role: list[str] = field(default_factory=list)

    def append(  # noqa: PLR0913
        self,
        *,
        user_id: int,
        username: str,
        email: str,
        age: int,
        balance: float,
        is_active: bool,
        department: str,
        role: str,
    ) -> None:
        """Append one validated row across all eight column lists."""
        self.user_id.append(user_id)
        self.username.append(username)
        self.email.append(email)
        self.age.append(age)
        self.balance.append(balance)
        self.is_active.append(is_active)
        self.department.append(department)
        self.role.append(role)

    def to_dict(self) -> dict[str, ColumnValue]:
        """Return columnar mapping for direct Arrow/Polars ingestion."""
        return {
            "user_id": self.user_id,
            "username": self.username,
            "email": self.email,
            "age": self.age,
            "balance": self.balance,
            "is_active": self.is_active,
            "department": self.department,
            "role": self.role,
        }


class ChunkedAccumulator:
    """Chunked columnar accumulator with explicit schema enforcement."""

    def __init__(self, chunk_size: int = 50_000) -> None:
        """Initialize accumulator with fixed chunk flush threshold."""
        if chunk_size <= 0:
            msg = f"chunk_size must be positive, got {chunk_size}"
            raise ValueError(msg)
        self._chunk_size = chunk_size
        self._chunks: list[pl.DataFrame] = []
        self._buffer = UserAccumulator()

    def append(  # noqa: PLR0913
        self,
        *,
        user_id: int,
        username: str,
        email: str,
        age: int,
        balance: float,
        is_active: bool,
        department: str,
        role: str,
    ) -> None:
        """Append one row and flush when `chunk_size` is reached."""
        self._buffer.append(
            user_id=user_id,
            username=username,
            email=email,
            age=age,
            balance=balance,
            is_active=is_active,
            department=department,
            role=role,
        )
        if len(self._buffer.user_id) >= self._chunk_size:
            self.flush()

    def flush(self) -> None:
        """Convert buffered Python lists into an Arrow-backed Polars chunk."""
        if not self._buffer.user_id:
            return
        self._chunks.append(pl.DataFrame(self._buffer.to_dict(), schema=USER_SCHEMA))
        self._buffer = UserAccumulator()

    def finalize(self) -> pl.DataFrame:
        """Flush remainder, concatenate chunks, and clear internal state."""
        self.flush()
        if not self._chunks:
            return pl.DataFrame(schema=USER_SCHEMA)
        df = pl.concat(self._chunks)
        self._chunks.clear()
        return df


def _build_columnar(n: int) -> dict[str, ColumnValue]:
    acc = UserAccumulator()
    for i in range(n):
        acc.append(
            user_id=i,
            username=f"user_{i}",
            email=f"user_{i}@example.com",
            age=20 + (i % 50),
            balance=float(i) * 1.25,
            is_active=(i % 2 == 0),
            department="Engineering",
            role="Developer",
        )
    return acc.to_dict()


def _build_tuples(n: int) -> list[tuple[object, ...]]:
    return [
        (
            i,
            f"user_{i}",
            f"user_{i}@example.com",
            20 + (i % 50),
            float(i) * 1.25,
            i % 2 == 0,
            "Engineering",
            "Developer",
        )
        for i in range(n)
    ]


def _build_namedtuples(n: int) -> list[UserTuple]:
    return [
        UserTuple(
            i,
            f"user_{i}",
            f"user_{i}@example.com",
            20 + (i % 50),
            float(i) * 1.25,
            i % 2 == 0,
            "Engineering",
            "Developer",
        )
        for i in range(n)
    ]


def _build_typeddicts(n: int) -> list[TypedDictUser]:
    return [
        {
            "user_id": i,
            "username": f"user_{i}",
            "email": f"user_{i}@example.com",
            "age": 20 + (i % 50),
            "balance": float(i) * 1.25,
            "is_active": i % 2 == 0,
            "department": "Engineering",
            "role": "Developer",
        }
        for i in range(n)
    ]


def _build_pydantic(n: int) -> list[UserModel]:
    return [
        UserModel(
            user_id=i,
            username=f"user_{i}",
            email=f"user_{i}@example.com",
            age=20 + (i % 50),
            balance=float(i) * 1.25,
            is_active=i % 2 == 0,
            department="Engineering",
            role="Developer",
        )
        for i in range(n)
    ]


def _measure_strategy[T](
    name: str,
    build: Callable[[int], T],
    to_polars: Callable[[T], pl.DataFrame],
    to_pandas: Callable[[T], pd.DataFrame],
    n: int,
) -> None:
    """Measure wall-clock timing cleanly (tracemalloc OFF) then Python heap peak."""
    gc.collect()
    t0 = time.perf_counter()
    data = build(n)
    t1 = time.perf_counter()
    df_pl = to_polars(data)
    t2 = time.perf_counter()
    df_pd = to_pandas(data)
    t3 = time.perf_counter()

    pl_mib = df_pl.estimated_size("mb")
    pd_mib = float(df_pd.memory_usage(deep=True).sum()) / (1024**2)
    del data, df_pl, df_pd
    gc.collect()

    tracemalloc.start()
    mem_data = build(n)
    _, peak = tracemalloc.get_traced_memory()
    tracemalloc.stop()
    del mem_data

    print(
        f"{name:20s} | gen={t1 - t0:.3f}s | pl={t2 - t1:.3f}s | pd={t3 - t2:.3f}s "
        f"| py_peak={peak / (1024**2):5.1f} MiB | pl={pl_mib:4.1f} MiB "
        f"| pd={pd_mib:4.1f} MiB"
    )


def _measure_chunked(n: int, chunk_size: int = 50_000) -> None:
    """Measure chunked streaming accumulator (timing separated from tracemalloc)."""

    def _run() -> pl.DataFrame:
        acc = ChunkedAccumulator(chunk_size=chunk_size)
        for i in range(n):
            acc.append(
                user_id=i,
                username=f"user_{i}",
                email=f"user_{i}@example.com",
                age=20 + (i % 50),
                balance=float(i) * 1.25,
                is_active=(i % 2 == 0),
                department="Engineering",
                role="Developer",
            )
        return acc.finalize()

    gc.collect()
    t0 = time.perf_counter()
    df = _run()
    t1 = time.perf_counter()
    pl_mib = df.estimated_size("mb")
    del df
    gc.collect()

    tracemalloc.start()
    df_mem = _run()
    _, peak = tracemalloc.get_traced_memory()
    tracemalloc.stop()
    del df_mem

    print(
        f"Chunked ({chunk_size // 1000}k)        | total={t1 - t0:.3f}s "
        f"| py_peak={peak / (1024**2):5.1f} MiB (Python heap only) "
        f"| pl={pl_mib:4.1f} MiB"
    )


def main() -> None:
    """Run all accumulation strategies at N = 200,000 rows."""
    n = 200_000
    cols = list(USER_SCHEMA.keys())
    print(f"Benchmarking {n:,} rows (8 columns; timing with tracemalloc OFF)...")
    _measure_strategy(
        "Columnar Dataclass",
        _build_columnar,
        lambda d: pl.DataFrame(d, schema=USER_SCHEMA),
        pd.DataFrame,
        n,
    )
    _measure_strategy(
        "Standard Tuple",
        _build_tuples,
        lambda rows: pl.DataFrame(rows, schema=USER_SCHEMA, orient="row"),
        lambda rows: pd.DataFrame(rows, columns=cols),
        n,
    )
    _measure_strategy(
        "NamedTuple",
        _build_namedtuples,
        lambda rows: pl.DataFrame(rows, schema=USER_SCHEMA, orient="row"),
        pd.DataFrame,
        n,
    )
    _measure_strategy(
        "TypedDict",
        _build_typeddicts,
        lambda rows: pl.DataFrame(rows, schema=USER_SCHEMA),
        pd.DataFrame,
        n,
    )
    _measure_strategy(
        "Pydantic v2",
        _build_pydantic,
        lambda rows: pl.DataFrame([r.model_dump() for r in rows], schema=USER_SCHEMA),
        lambda rows: pd.DataFrame([r.model_dump() for r in rows]),
        n,
    )
    _measure_chunked(n, chunk_size=50_000)


if __name__ == "__main__":
    main()
