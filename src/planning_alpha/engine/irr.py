"""IRR that never returns a wrong number.

- No sign change in the cash flows -> no IRR (returned as None, with a reason).
- More than one root -> the root nearest zero is returned and `unique` is False, so the UI can
  warn instead of printing a misleading figure.
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date

import numpy as np
from numpy.typing import ArrayLike
from scipy.optimize import brentq

_GRID = np.linspace(math.log(0.01), math.log(11.0), 6001)  # periodic rate from -99% to +1000%


@dataclass(frozen=True)
class IRRResult:
    rate: float | None  # per period
    unique: bool
    reason: str = ""


def npv(rate: float, cashflows: ArrayLike, times: ArrayLike | None = None) -> float:
    """NPV at `rate` per period; `times` defaults to 0, 1, 2, ..."""
    cf = np.asarray(cashflows, dtype=float)
    t = np.arange(len(cf), dtype=float) if times is None else np.asarray(times, dtype=float)
    return float(np.sum(cf / (1.0 + rate) ** t))


def _roots(cf: np.ndarray, t: np.ndarray) -> list[float]:
    growth = np.exp(_GRID)  # 1 + r
    with np.errstate(over="ignore", invalid="ignore"):
        vals = (cf[None, :] / growth[:, None] ** t[None, :]).sum(axis=1)
    a, b = vals[:-1], vals[1:]
    finite = np.isfinite(a) & np.isfinite(b)
    exact = np.flatnonzero(finite & (a == 0))
    change = np.flatnonzero(finite & (a * b < 0))
    roots = [float(growth[i] - 1) for i in exact]
    for i in change:
        # Brent's method inside the bracketing grid cell: exact to machine precision.
        roots.append(
            float(
                brentq(
                    lambda r: npv(r, cf, t),
                    growth[i] - 1,
                    growth[i + 1] - 1,
                    xtol=1e-15,
                    rtol=4 * np.finfo(float).eps,
                    maxiter=200,
                )
            )
        )
    return sorted(roots)


def _solve(cf: np.ndarray, t: np.ndarray) -> IRRResult:
    if not (np.any(cf < 0) and np.any(cf > 0)):
        return IRRResult(None, True, "cash flows never change sign")
    roots = _roots(cf, t)
    if not roots:
        return IRRResult(None, True, "no root between -99% and +1000% per period")
    best = min(roots, key=abs)
    unique = len(roots) == 1
    return IRRResult(best, unique, "" if unique else f"{len(roots)} roots: {roots}")


def irr(cashflows: ArrayLike) -> IRRResult:
    """IRR per period for evenly spaced cash flows (period 0 first)."""
    cf = np.asarray(cashflows, dtype=float)
    return _solve(cf, np.arange(len(cf), dtype=float))


def xirr(dates: Sequence[date], cashflows: ArrayLike) -> IRRResult:
    """Annual IRR for dated cash flows, ACT/365 like Excel's XIRR."""
    cf = np.asarray(cashflows, dtype=float)
    if len(dates) != len(cf):
        raise ValueError("dates and cashflows differ in length")
    d0 = min(dates)
    t = np.array([(d - d0).days / 365.0 for d in dates])
    return _solve(cf, t)


def annualise(rate: float | None, periods_per_year: int) -> float | None:
    return None if rate is None else (1.0 + rate) ** periods_per_year - 1.0


def irr_or_total_loss(cashflows: ArrayLike, periods_per_year: int) -> float | None:
    """Annual IRR, with a total loss (money in, nothing back) reported as -100% rather than
    as no answer. None only when there is no investment at all or no root exists."""
    cf = np.asarray(cashflows, dtype=float)
    if (cf < 0).any() and not (cf > 0).any():
        return -1.0
    return annualise(irr(cf).rate, periods_per_year)
