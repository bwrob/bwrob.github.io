# /// script
# requires-python = ">=3.12"
# ///
"""Companion script: CPython reference counting & immortal object probes."""

from __future__ import annotations

import dis
import gc
import sys
import timeit

# Module-level bindings match Acts II and III in the article (globals + LOAD_NAME).
MODULE_LITERAL = 1111
MODULE_DYNAMIC = int("1111")


def probe_immortal_singletons() -> None:
    """Inspect sentinel refcounts for immortal singletons (PEP 683)."""
    count = sys.getrefcount(1)
    print(f"Python {sys.version_info.major}.{sys.version_info.minor}")
    print(f"sys.getrefcount(1) = {count} ({hex(count)})")


def probe(x: object) -> int:
    """Return refcount of argument inside a Python function frame."""
    return sys.getrefcount(x)


def probe_reassign(x: object) -> int:
    """Return refcount after binding one additional local name."""
    y = x  # noqa: F841
    return sys.getrefcount(x)


def main() -> None:
    """Run all five reference-counting probes."""
    print("=== Act I: Immortal Singletons ===")
    probe_immortal_singletons()

    print("\n=== Act II: Code Constants (Module Scope) ===")
    mod_code = sys._getframe(1).f_code  # noqa: SLF001
    print(f"module literal refcount = {sys.getrefcount(MODULE_LITERAL)}")
    print(f"in module co_consts? {MODULE_LITERAL in mod_code.co_consts}")
    print(f"co_consts tracked by GC? {gc.is_tracked(mod_code.co_consts)}")
    referrers = [type(r).__name__ for r in gc.get_referrers(MODULE_LITERAL)]
    print(f"gc.get_referrers types: {referrers}")

    print("\n=== Act III: Dynamic Allocation (Module Scope) ===")
    small = int("42")
    print(f"int('1111') refcount = {sys.getrefcount(MODULE_DYNAMIC)}")
    print(f"int('42') refcount (immortal cache) = {sys.getrefcount(small)}")

    print("\n=== Act IV: Function Frame Borrowing ===")
    print(f"probe(object()) = {probe(object())}")
    print(f"probe_reassign(object()) = {probe_reassign(object())}")
    dis.dis(probe)

    print("\n=== Act V: Vectorcall ===")
    print(f"sys.getrefcount(object()) = {sys.getrefcount(object())}")
    iters = 200_000
    direct_ns = timeit.timeit(
        "sys.getrefcount(object())", globals=globals(), number=iters
    )
    wrapped_ns = timeit.timeit("probe(object())", globals=globals(), number=iters)
    print(f"sys.getrefcount(object()): {direct_ns / iters * 1e9:.1f} ns/call")
    print(f"probe(object())          : {wrapped_ns / iters * 1e9:.1f} ns/call")


if __name__ == "__main__":
    main()
