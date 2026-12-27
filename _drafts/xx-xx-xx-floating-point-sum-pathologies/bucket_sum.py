# /// script
# requires-python = ">=3.12"
# dependencies = [
#     "numba>=0.60",
#     "numpy>=2.0",
# ]
# ///
"""Companion script: Floating-point summation pathologies & bucket sum."""

from __future__ import annotations

import math
import time
from collections.abc import Callable

import numpy as np
from numba import njit  # pyrefly: ignore[missing-import]
from numpy.typing import NDArray

type FloatArray = NDArray[np.float64]


def generate_avalanche(n: int = 10_000_000) -> FloatArray:
    """Sequential swallowed-addend sequence (true sum = n)."""
    arr = np.ones(n + 2, dtype=np.float64)
    arr[0] = 1e16
    arr[-1] = -1e16
    return arr


def generate_kahan_killer(n: int = 1_000_000) -> FloatArray:
    """Alternating |x| > |s| sequence breaking Kahan (true sum = n * 1e-10)."""
    arr = np.empty(n * 3, dtype=np.float64)
    arr[0::3] = 1e-10
    arr[1::3] = 1e16
    arr[2::3] = -1e16
    return arr


def generate_precision_annihilator(n: int = 500_000, seed: int = 42) -> FloatArray:
    """Upper-mantissa cancellation sequence (true sum = n * 1e-5)."""
    rng = np.random.default_rng(seed)
    arr = np.empty(n * 4, dtype=np.float64)
    arr[0::4] = 1e16 + 2.0
    arr[1::4] = -1e16
    arr[2::4] = -2.0
    arr[3::4] = 1e-5
    rng.shuffle(arr)
    return arr


def generate_subnormal_survivor(seed: int = 42) -> FloatArray:
    """Subnormal addends flanked by large anchors (true sum = 1000 * 2^-1074)."""
    rng = np.random.default_rng(seed)
    arr = np.array([1e16] + [5e-324] * 1000 + [-1e16], dtype=np.float64)
    rng.shuffle(arr)
    return arr


def generate_exponent_staircase(seed: int = 42) -> FloatArray:
    """200 decades of dynamic range plus 1000 * pi (1,400 elements)."""
    rng = np.random.default_rng(seed)
    staircase = (
        [10.0**i for i in range(-100, 100)]
        + [-(10.0**i) for i in range(-100, 100)]
        + [math.pi] * 1000
    )
    arr = np.array(staircase, dtype=np.float64)
    rng.shuffle(arr)
    return arr


def kahan_sum(arr: FloatArray) -> float:
    """Classic Kahan compensated summation (breaks when |x| > |s|)."""
    s = 0.0
    c = 0.0
    for raw in arr:
        x = float(raw)
        y = x - c
        t = s + y
        c = (t - s) - y
        s = t
    return s


def neumaier_sum(arr: FloatArray) -> float:
    """Neumaier improved Kahan-Babuska summation."""
    s = 0.0
    c = 0.0
    for raw in arr:
        x = float(raw)
        t = s + x
        c += (s - t) + x if abs(s) >= abs(x) else (x - t) + s
        s = t
    return s + c


@njit(fastmath=False)
def numba_neumaier(arr: FloatArray) -> float:
    """Compiled single-threaded Neumaier summation (`fastmath=False`)."""
    s = 0.0
    c = 0.0
    for i in range(len(arr)):
        x = arr[i]
        t = s + x
        if abs(s) >= abs(x):
            c += (s - t) + x
        else:
            c += (x - t) + s
        s = t
    return s + c


@njit(fastmath=True)
def neumaier_fast(arr: FloatArray) -> float:
    """Broken Neumaier kernel demonstrating LLVM `fastmath=True` reassociation."""
    s = 0.0
    c = 0.0
    for i in range(len(arr)):
        x = arr[i]
        t = s + x
        if abs(s) >= abs(x):
            c += (s - t) + x
        else:
            c += (x - t) + s
        s = t
    return s + c


@njit(fastmath=False)
def _neumaier_step(total: float, comp: float, val: float) -> tuple[float, float]:
    t = total + val
    if abs(total) >= abs(val):
        comp += (total - t) + val
    else:
        comp += (val - t) + total
    return t, comp


@njit(fastmath=False)
def numba_bucket_sum(arr: FloatArray) -> float:
    """Exponent-binned Neumaier accumulator for 1D `float64` arrays."""
    offset = 1100
    max_buckets = 2200
    totals = np.zeros(max_buckets, dtype=np.float64)
    compensations = np.zeros(max_buckets, dtype=np.float64)
    has_non_finite = False
    non_finite_acc = 0.0

    for i in range(len(arr)):
        val = arr[i]
        if val == 0.0:
            continue
        if not math.isfinite(val):
            has_non_finite = True
            non_finite_acc += val
            continue

        _, exp = math.frexp(val)
        idx = exp + offset

        t, comp = _neumaier_step(totals[idx], compensations[idx], val)
        if not math.isfinite(t):
            has_non_finite = True
            non_finite_acc += t
            continue
        totals[idx], compensations[idx] = t, comp

    if has_non_finite:
        return non_finite_acc

    final_total = 0.0
    final_comp = 0.0
    for i in range(max_buckets):
        for v in (compensations[i], totals[i]):
            if v != 0.0:
                final_total, final_comp = _neumaier_step(final_total, final_comp, v)

    return final_total + final_comp


def _bench_min_ms(
    fn: Callable[[FloatArray], float], arr: FloatArray, runs: int = 5
) -> float:
    """Return minimum execution time in milliseconds across `runs` calls."""
    fn(arr)  # warmup
    best = float("inf")
    for _ in range(runs):
        t0 = time.perf_counter()
        fn(arr)
        best = min(best, (time.perf_counter() - t0) * 1000.0)
    return best


def _np_sum(arr: FloatArray) -> float:
    return float(np.sum(arr))


def _builtin_sum(arr: FloatArray) -> float:
    return float(sum(arr))


def main() -> None:
    """Verify accuracy on five pathologies, IEEE-754 edge cases, and speed."""
    cases: list[tuple[str, FloatArray, float]] = [
        ("Avalanche (100k)", generate_avalanche(100_000), 100_000.0),
        ("Kahan Killer (300k)", generate_kahan_killer(100_000), 100_000 * 1e-10),
        ("Precision Annihilator", generate_precision_annihilator(100_000), 1.0),
        ("Subnormal Survivor", generate_subnormal_survivor(), 1000 * 5e-324),
        ("Exponent Staircase", generate_exponent_staircase(), 1000 * math.pi),
    ]
    print("=== Accuracy Verification ===")
    for name, arr, expected in cases:
        print(
            f"{name:24s} | true={expected:.6g} | np={float(np.sum(arr)):.6g} "
            f"| kahan={kahan_sum(arr):.6g} | neumaier={neumaier_sum(arr):.6g} "
            f"| fsum={math.fsum(arr):.6g} | bucket={numba_bucket_sum(arr):.6g}"
        )

    trap = np.array([1e16, 1.0, -1e16], dtype=np.float64)
    print(f"\nFastmath trap (`neumaier_fast`): {neumaier_fast(trap)} (expected 1.0)")
    print(
        "Edge checks:",
        f"[inf, -inf]={numba_bucket_sum(np.array([np.inf, -np.inf]))}",
        f"[1e308, 1e308]={numba_bucket_sum(np.array([1e308, 1e308]))}",
    )

    rng = np.random.default_rng(42)
    sample = rng.standard_normal(1_000_000)
    print("\n=== Speed Snapshot (N=1,000,000 standard normal) ===")
    for label, fn in (
        ("np.sum", _np_sum),
        ("numba_neumaier", numba_neumaier),
        ("numba_bucket_sum", numba_bucket_sum),
        ("math.fsum", math.fsum),
        ("builtin sum", _builtin_sum),
    ):
        print(f"{label:18s}: {_bench_min_ms(fn, sample):.2f} ms")


if __name__ == "__main__":
    main()
