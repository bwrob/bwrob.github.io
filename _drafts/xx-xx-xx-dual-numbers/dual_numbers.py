# /// script
# requires-python = ">=3.12"
# ///
"""Idiomatic, strictly typed DualNumber for forward-mode automatic differentiation."""

from __future__ import annotations

import math
from collections.abc import Callable
from dataclasses import dataclass
from typing import Final, override

type RealScalar = int | float
type DualLike = DualNumber | RealScalar

_INV_SQRT2: Final[float] = 1.0 / math.sqrt(2.0)
_INV_SQRT2PI: Final[float] = 1.0 / math.sqrt(2.0 * math.pi)


def _coerce_other(value: object) -> tuple[float, float] | None:
    """Extract `(real, dual)` from a `DualNumber` or real scalar, rejecting `bool`."""
    if type(value) is DualNumber:
        return value.real, value.dual
    if isinstance(value, bool):
        return None
    if isinstance(value, int | float):
        return float(value), 0.0
    if isinstance(value, DualNumber):
        # Support future subclasses while avoiding virtual-subclass attribute traps.
        return float(value.real), float(getattr(value, "dual", 0.0))
    return None


class _DualMeta(type):
    """Treat `float` and non-`bool` `int` values as virtual `DualNumber`s."""

    @override
    def __instancecheck__(cls, instance: object) -> bool:
        if super().__instancecheck__(instance):
            return True
        if cls is DualNumber and not isinstance(instance, bool):
            return isinstance(instance, int | float)
        return False

    @override
    def __subclasscheck__(cls, subclass: type) -> bool:
        if super().__subclasscheck__(subclass):
            return True
        if cls is DualNumber and not issubclass(subclass, bool):
            return issubclass(subclass, int | float)
        return False


@dataclass(frozen=True, slots=True)
class DualNumber(metaclass=_DualMeta):
    """Immutable, slotted dual number `a + bε` with `ε² = 0`.

    Uses `_DualMeta` so `isinstance(0.0, DualNumber)` and
    `issubclass(float, DualNumber)` return `True` while rejecting `bool`.
    Intentionally omits `__float__` and `__int__` (matching `complex`) so
    calling `math.exp(z)` fails loudly instead of silently dropping `.dual`.
    """

    real: float = 0.0
    dual: float = 0.0

    def __post_init__(self) -> None:
        """Normalize real inputs to `float` and reject `bool` or non-numeric types."""
        if (
            isinstance(self.real, bool)
            or isinstance(self.dual, bool)
            or not isinstance(self.real, int | float)
            or not isinstance(self.dual, int | float)
        ):
            msg = "DualNumber components must be int or float (not bool)"
            raise TypeError(msg)
        object.__setattr__(self, "real", float(self.real))
        object.__setattr__(self, "dual", float(self.dual))

    @classmethod
    def variable(cls, value: RealScalar) -> DualNumber:
        """Construct a differentiation seed `x + 1ε`."""
        return cls(value, 1.0)

    @classmethod
    def constant(cls, value: RealScalar) -> DualNumber:
        """Construct a constant dual number `c + 0ε`."""
        return cls(value, 0.0)

    def __str__(self) -> str:
        """Format as human-readable `a + bε` or `a - bε`."""
        sign = "+" if math.isnan(self.dual) or self.dual >= 0.0 else "-"
        return f"{self.real:g} {sign} {abs(self.dual):g}ε"

    def __format__(self, format_spec: str) -> str:
        """Support format specs such as `f'{z:.4f}'`."""
        if not format_spec:
            return str(self)
        sign = "+" if math.isnan(self.dual) or self.dual >= 0.0 else "-"
        return (
            f"{format(self.real, format_spec)} {sign} "
            f"{format(abs(self.dual), format_spec)}ε"
        )

    def __bool__(self) -> bool:
        """Return `True` when either component is non-zero."""
        return self.real != 0.0 or self.dual != 0.0

    def __pos__(self) -> DualNumber:
        """Unary plus (`+z`)."""
        return self

    def __neg__(self) -> DualNumber:
        """Unary negation (`-z`)."""
        return DualNumber(-self.real, -self.dual)

    def __abs__(self) -> DualNumber:
        """Absolute value `|a + bε|` (undefined derivative at `a == 0, b != 0`)."""
        if math.isnan(self.real):
            return DualNumber(math.nan, math.nan)
        if self.real > 0.0:
            return self
        if self.real < 0.0:
            return -self
        if self.dual == 0.0:
            return DualNumber(0.0, 0.0)
        msg = "Derivative of abs(x) is undefined at x = 0"
        raise ValueError(msg)

    def __add__(self, other: object) -> DualNumber:
        """Add two dual numbers or a dual number and a real scalar."""
        parts = _coerce_other(other)
        if parts is None:
            return NotImplemented
        o_real, o_dual = parts
        return DualNumber(self.real + o_real, self.dual + o_dual)

    def __radd__(self, other: object) -> DualNumber:
        """Right-hand addition (`other + self`)."""
        return self.__add__(other)

    def __sub__(self, other: object) -> DualNumber:
        """Subtract a dual number or real scalar."""
        parts = _coerce_other(other)
        if parts is None:
            return NotImplemented
        o_real, o_dual = parts
        return DualNumber(self.real - o_real, self.dual - o_dual)

    def __rsub__(self, other: object) -> DualNumber:
        """Right-hand subtraction (`other - self`)."""
        parts = _coerce_other(other)
        if parts is None:
            return NotImplemented
        o_real, o_dual = parts
        return DualNumber(o_real - self.real, o_dual - self.dual)

    def __mul__(self, other: object) -> DualNumber:
        """Multiply using `(a + bε)(c + dε) = ac + (ad + bc)ε`."""
        parts = _coerce_other(other)
        if parts is None:
            return NotImplemented
        o_real, o_dual = parts
        return DualNumber(
            self.real * o_real,
            self.real * o_dual + self.dual * o_real,
        )

    def __rmul__(self, other: object) -> DualNumber:
        """Right-hand multiplication (`other * self`)."""
        return self.__mul__(other)

    def __truediv__(self, other: object) -> DualNumber:
        """Divide using overflow-safe `(a/c) + ((b - (a/c)·d) / c)ε`."""
        parts = _coerce_other(other)
        if parts is None:
            return NotImplemented
        o_real, o_dual = parts
        if o_real == 0.0:
            msg = "Division by a dual number with zero real part"
            raise ZeroDivisionError(msg)
        real_part = self.real / o_real
        dual_part = (self.dual - real_part * o_dual) / o_real
        return DualNumber(real_part, dual_part)

    def __rtruediv__(self, other: object) -> DualNumber:
        """Right-hand division (`other / self`)."""
        parts = _coerce_other(other)
        if parts is None:
            return NotImplemented
        o_real, o_dual = parts
        if self.real == 0.0:
            msg = "Division by a dual number with zero real part"
            raise ZeroDivisionError(msg)
        real_part = o_real / self.real
        dual_part = (o_dual - real_part * self.dual) / self.real
        return DualNumber(real_part, dual_part)

    def __pow__(self, exponent: object, modulo: object = None) -> DualNumber:
        """Raise `self` to a real or dual exponent (`u ** v`)."""
        if modulo is not None:
            return NotImplemented
        parts = _coerce_other(exponent)
        if parts is None:
            return NotImplemented
        n, dn = parts
        if dn == 0.0:
            return self._pow_real(n)
        if self.real <= 0.0:
            msg = "Dual exponent requires a strictly positive base real part"
            raise ValueError(msg)
        real_part = self.real**n
        dual_part = real_part * (dn * math.log(self.real) + n * self.dual / self.real)
        return DualNumber(real_part, dual_part)

    def _pow_real(self, n: float) -> DualNumber:
        """Raise `self` to real exponent `n`, guarding domain/zero singularities."""
        if n == 0.0:
            return DualNumber(1.0, 0.0)
        if n == 1.0:
            return self
        if self.real < 0.0 and not n.is_integer():
            msg = f"Cannot raise negative base {self.real} to fractional power {n}"
            raise ValueError(msg)
        if self.real == 0.0:
            if n < 0.0:
                msg = f"0.0 cannot be raised to negative power {n}"
                raise ZeroDivisionError(msg)
            if n < 1.0 and self.dual != 0.0:
                msg = f"Derivative of x**{n} is undefined at x = 0"
                raise ZeroDivisionError(msg)
            return DualNumber(0.0, 0.0)
        real_part = self.real**n
        dual_part = n * (self.real ** (n - 1.0)) * self.dual
        return DualNumber(real_part, dual_part)

    def __rpow__(self, base: object) -> DualNumber:
        """Right-hand exponentiation (`base ** self`)."""
        parts = _coerce_other(base)
        if parts is None:
            return NotImplemented
        b_real, b_dual = parts
        return DualNumber(b_real, b_dual).__pow__(self)

    def __eq__(self, other: object) -> bool:
        """Compare exact equality across `DualNumber`, `int`, and `float`."""
        if type(other) is DualNumber:
            return self.real == other.real and self.dual == other.dual
        if isinstance(other, bool):
            return NotImplemented
        if isinstance(other, int | float):
            return self.real == other and self.dual == 0.0
        if isinstance(other, DualNumber):
            return self.real == other.real and self.dual == getattr(other, "dual", 0.0)
        return NotImplemented

    def __hash__(self) -> int:
        """Preserve Python's `a == b => hash(a) == hash(b)` invariant."""
        if self.dual == 0.0:
            return hash(self.real)
        return hash((self.real, self.dual))


EPSILON: Final[DualNumber] = DualNumber(0.0, 1.0)


def as_dual(x: DualLike) -> DualNumber:
    """Promote a real scalar to `DualNumber(x, 0.0)` or pass a `DualNumber` through."""
    parts = _coerce_other(x)
    if parts is None:
        msg = f"Expected a real or DualNumber, got {type(x).__name__}"
        raise TypeError(msg)
    if type(x) is DualNumber:
        return x
    return DualNumber(parts[0], parts[1])


def sqrt(x: DualLike) -> DualNumber:
    """Compute `√(a + bε) = √a + (b / (2√a))ε`."""
    z = as_dual(x)
    if z.real < 0.0:
        msg = "sqrt domain error: real part must be non-negative"
        raise ValueError(msg)
    root = math.sqrt(z.real)
    if root == 0.0:
        if z.dual == 0.0:
            return DualNumber(0.0, 0.0)
        msg = "Derivative of sqrt(x) is undefined at x = 0"
        raise ZeroDivisionError(msg)
    return DualNumber(root, z.dual / (2.0 * root))


def exp(x: DualLike) -> DualNumber:
    """Compute `exp(a + bε) = eᵃ + (eᵃ · b)ε`."""
    z = as_dual(x)
    val = math.exp(z.real)
    return DualNumber(val, val * z.dual)


def log(x: DualLike) -> DualNumber:
    """Compute `ln(a + bε) = ln(a) + (b / a)ε`."""
    z = as_dual(x)
    if z.real <= 0.0:
        msg = "log domain error: real part must be strictly positive"
        raise ValueError(msg)
    return DualNumber(math.log(z.real), z.dual / z.real)


def sin(x: DualLike) -> DualNumber:
    """Compute the dual sine `sin(a) + (cos(a) · b)ε`."""
    z = as_dual(x)
    return DualNumber(math.sin(z.real), math.cos(z.real) * z.dual)


def cos(x: DualLike) -> DualNumber:
    """Compute the dual cosine `cos(a) - (sin(a) · b)ε`."""
    z = as_dual(x)
    return DualNumber(math.cos(z.real), -math.sin(z.real) * z.dual)


def norm_cdf(x: DualLike) -> DualNumber:
    """Evaluate the standard normal CDF `Φ(z)` with exact derivative `φ(z) · z'`."""
    z = as_dual(x)
    cdf = 0.5 * math.erfc(-z.real * _INV_SQRT2)
    pdf = math.exp(-0.5 * z.real * z.real) * _INV_SQRT2PI
    return DualNumber(cdf, pdf * z.dual)


def diff(fn: Callable[[DualNumber], DualNumber], x: float) -> tuple[float, float]:
    """Evaluate `(f(x), f'(x))` in one forward pass."""
    out = fn(DualNumber.variable(x))
    return out.real, out.dual


def black_scholes_call(
    spot: DualLike,
    strike: DualLike,
    time_to_expiry: DualLike,
    rate: DualLike,
    vol: DualLike,
) -> DualNumber:
    """Black-Scholes European call price supporting dual-number inputs."""
    s = as_dual(spot)
    k = as_dual(strike)
    t = as_dual(time_to_expiry)
    r = as_dual(rate)
    sigma = as_dual(vol)

    sqrt_t = sqrt(t)
    d1 = (log(s / k) + (r + 0.5 * sigma * sigma) * t) / (sigma * sqrt_t)
    d2 = d1 - sigma * sqrt_t
    return s * norm_cdf(d1) - k * exp(-r * t) * norm_cdf(d2)


def main() -> None:
    """Verify virtual subclassing, hash invariants, and Black-Scholes Greeks."""
    print("=== Virtual Subclassing & Hash Contract ===")
    flag = True
    scalar = 5
    z = DualNumber(scalar, 0)
    print(f"isinstance(0.0, DualNumber)   = {isinstance(0.0, DualNumber)}")
    print(f"isinstance(5, DualNumber)     = {isinstance(scalar, DualNumber)}")
    print(f"isinstance(True, DualNumber)  = {isinstance(flag, DualNumber)}")
    print(f"issubclass(float, DualNumber) = {issubclass(float, DualNumber)}")
    print(f"DualNumber(5, 0) == 5         = {z == scalar}")
    print(f"hash(DualNumber(5, 0)) == hash(5): {hash(z) == hash(scalar)}")

    print("\n=== Forward-Mode AD: Black-Scholes Greeks ===")
    spot, strike, t, r, vol = 100.0, 105.0, 1.0, 0.05, 0.20
    res_delta = black_scholes_call(DualNumber.variable(spot), strike, t, r, vol)
    res_vega = black_scholes_call(spot, strike, t, r, DualNumber.variable(vol))
    res_rho = black_scholes_call(spot, strike, t, DualNumber.variable(r), vol)
    print(f"Price : {res_delta.real:.6f}")
    print(f"Delta : {res_delta.dual:.6f}")
    print(f"Vega  : {res_vega.dual:.6f}")
    print(f"Rho   : {res_rho.dual:.6f}")


if __name__ == "__main__":
    main()
