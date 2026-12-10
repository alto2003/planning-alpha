"""Period-by-period deal ledger for a site bought with debt and sold at the end of a hold.

Each period, uses (purchase, costs, interest, planning spend, construction, debt repayment)
are met first by debt and sale proceeds; equity covers any shortfall and receives any surplus.
So for every period:

    debt drawn + sale proceeds + equity in  ==  uses + equity out

which the tests check for random inputs.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Literal

import numpy as np
import pandas as pd
from pydantic import BaseModel, Field, model_validator

from planning_alpha.engine.irr import IRRResult, annualise, irr


class DealInputs(BaseModel):
    """Everything except the sale price, which depends on the planning outcome."""

    price: float = Field(gt=0, description="Purchase price, EUR")
    acquisition_costs: float = Field(ge=0, description="Stamp duty, legal, fees, EUR")
    ltv: float = Field(ge=0, le=0.95, description="Debt as a share of purchase price")
    interest_rate: float = Field(ge=0, le=1, description="Annual simple rate on the loan")
    interest_mode: Literal["paid", "rolled"] = "paid"
    periods_per_year: Literal[1, 4, 12] = 12
    hold_periods: int = Field(gt=0, le=600, description="Sale happens at this period")
    planning_spend: float = Field(ge=0, default=0.0, description="Planning and design, EUR")
    planning_spend_start: int = Field(ge=1, default=1)
    planning_spend_end: int = Field(ge=1, default=1)
    construction_cost: float = Field(ge=0, default=0.0, description="Equity-funded build, EUR")
    construction_start: int = Field(ge=1, default=1)
    construction_periods: int = Field(ge=0, default=0)
    selling_costs_pct: float = Field(ge=0, lt=1, default=0.0)

    @model_validator(mode="after")
    def _windows(self) -> DealInputs:
        if self.planning_spend_end < self.planning_spend_start:
            raise ValueError("planning_spend_end is before planning_spend_start")
        if self.planning_spend > 0 and self.planning_spend_end > self.hold_periods:
            raise ValueError("planning spend runs past the sale")
        if self.construction_periods and (
            self.construction_start + self.construction_periods - 1 > self.hold_periods
        ):
            raise ValueError("construction runs past the sale")
        return self

    @property
    def debt(self) -> float:
        return self.ltv * self.price

    @property
    def total_cost(self) -> float:
        return self.price + self.acquisition_costs + self.planning_spend + self.construction_cost

    @property
    def ltc(self) -> float:
        """Loan to cost: debt over purchase, costs, planning and construction."""
        return self.debt / self.total_cost

    def delayed(self, months: int) -> DealInputs:
        """Same deal with the sale pushed back `months` periods (e.g. a planning delay)."""
        return self.model_copy(update={"hold_periods": self.hold_periods + months})

    def with_price(self, price: float) -> DealInputs:
        return self.model_copy(update={"price": price})


class Scenario(BaseModel):
    name: str
    probability: float = Field(ge=0, le=1)
    sale_price: float = Field(ge=0)


@dataclass(frozen=True)
class DealResult:
    ledger: pd.DataFrame
    periods_per_year: int

    @property
    def equity_cf(self) -> np.ndarray:
        return np.asarray(self.ledger["equity_cf"], dtype=float)

    @property
    def equity_in(self) -> float:
        return float(self.ledger["equity_in"].sum())

    @property
    def equity_out(self) -> float:
        return float(self.ledger["equity_out"].sum())

    @property
    def multiple(self) -> float:
        return self.equity_out / self.equity_in if self.equity_in else float("nan")

    @property
    def profit(self) -> float:
        return self.equity_out - self.equity_in

    @property
    def peak_equity(self) -> float:
        return float(np.max(-np.cumsum(self.equity_cf)))

    @property
    def irr(self) -> IRRResult:
        return irr(self.equity_cf)

    @property
    def irr_annual(self) -> float | None:
        return annualise(self.irr.rate, self.periods_per_year)

    @property
    def unlevered_cf(self) -> np.ndarray:
        led = self.ledger
        out = led["sale_net"] - led["acquisition"] - led["planning_spend"] - led["construction"]
        return np.asarray(out, dtype=float)

    @property
    def unlevered_irr_annual(self) -> float | None:
        return annualise(irr(self.unlevered_cf).rate, self.periods_per_year)


def _spread(total: float, start: int, count: int, n_periods: int) -> np.ndarray:
    out = np.zeros(n_periods + 1)
    if total and count:
        out[start : start + count] = total / count
    return out


def run_deal(inputs: DealInputs, sale_price: float) -> DealResult:
    n = inputs.hold_periods
    ppy = inputs.periods_per_year
    rate = inputs.interest_rate / ppy
    t = np.arange(n + 1)

    acquisition = np.zeros(n + 1)
    acquisition[0] = inputs.price + inputs.acquisition_costs
    planning = _spread(
        inputs.planning_spend,
        inputs.planning_spend_start,
        inputs.planning_spend_end - inputs.planning_spend_start + 1,
        n,
    )
    construction = _spread(
        inputs.construction_cost, inputs.construction_start, inputs.construction_periods, n
    )
    sale_net = np.zeros(n + 1)
    sale_net[n] = sale_price * (1 - inputs.selling_costs_pct)

    debt_open = np.zeros(n + 1)
    debt_draw = np.zeros(n + 1)
    interest = np.zeros(n + 1)
    interest_paid = np.zeros(n + 1)
    debt_repay = np.zeros(n + 1)
    debt_close = np.zeros(n + 1)
    debt_draw[0] = inputs.debt
    for p in range(n + 1):
        debt_open[p] = debt_close[p - 1] if p else 0.0
        interest[p] = debt_open[p] * rate
        rolled = interest[p] if inputs.interest_mode == "rolled" else 0.0
        interest_paid[p] = interest[p] - rolled
        balance = debt_open[p] + debt_draw[p] + rolled
        debt_repay[p] = balance if p == n else 0.0
        debt_close[p] = balance - debt_repay[p]

    uses = acquisition + interest_paid + planning + construction + debt_repay
    sources = debt_draw + sale_net
    equity_in = np.maximum(uses - sources, 0.0)
    equity_out = np.maximum(sources - uses, 0.0)
    ledger = pd.DataFrame(
        {
            "period": t,
            "year": t / ppy,
            "debt_open": debt_open,
            "debt_draw": debt_draw,
            "interest": interest,
            "interest_paid": interest_paid,
            "debt_repay": debt_repay,
            "debt_close": debt_close,
            "acquisition": acquisition,
            "planning_spend": planning,
            "construction": construction,
            "sale_net": sale_net,
            "uses": uses,
            "sources_before_equity": sources,
            "equity_in": equity_in,
            "equity_out": equity_out,
            "equity_cf": equity_out - equity_in,
        }
    )
    return DealResult(ledger, ppy)


@dataclass(frozen=True)
class WeightedResult:
    scenarios: dict[str, DealResult]
    probabilities: dict[str, float]
    expected_cf: np.ndarray
    periods_per_year: int

    @property
    def equity_in(self) -> float:
        return float(np.sum(np.maximum(-self.expected_cf, 0)))

    @property
    def equity_out(self) -> float:
        return float(np.sum(np.maximum(self.expected_cf, 0)))

    @property
    def multiple(self) -> float:
        return self.equity_out / self.equity_in if self.equity_in else float("nan")

    @property
    def irr(self) -> IRRResult:
        return irr(self.expected_cf)

    @property
    def irr_annual(self) -> float | None:
        return annualise(self.irr.rate, self.periods_per_year)

    @property
    def chance_of_loss(self) -> float:
        return sum(p for name, p in self.probabilities.items() if self.scenarios[name].profit < 0)


def probability_weighted(inputs: DealInputs, scenarios: Sequence[Scenario]) -> WeightedResult:
    total = sum(s.probability for s in scenarios)
    if abs(total - 1.0) > 1e-9:
        raise ValueError(f"scenario probabilities sum to {total}, not 1")
    results = {s.name: run_deal(inputs, s.sale_price) for s in scenarios}
    expected = sum(s.probability * results[s.name].equity_cf for s in scenarios)
    return WeightedResult(
        results,
        {s.name: s.probability for s in scenarios},
        np.asarray(expected, dtype=float),
        inputs.periods_per_year,
    )


def max_price(
    inputs: DealInputs,
    scenarios: Sequence[Scenario],
    target_irr: float,
    low: float | None = None,
    high: float | None = None,
    tol: float = 1.0,
    scale_costs: bool = True,
) -> float | None:
    """Highest purchase price at which the probability-weighted annual IRR meets the target.

    Debt always scales with price (LTV). Acquisition costs keep their share of price when
    `scale_costs` is True (realistic: stamp duty and fees follow price), else stay fixed.
    Returns None if even the lowest price misses the target.
    """
    cost_share = inputs.acquisition_costs / inputs.price
    low = low if low is not None else inputs.price * 0.05
    high = high if high is not None else inputs.price * 5

    def annual_irr(price: float) -> float:
        costs = price * cost_share if scale_costs else inputs.acquisition_costs
        trial = inputs.model_copy(update={"price": price, "acquisition_costs": costs})
        value = probability_weighted(trial, scenarios).irr_annual
        return -1.0 if value is None else value

    if annual_irr(low) < target_irr:
        return None
    if annual_irr(high) >= target_irr:
        return high
    while high - low > tol:
        mid = (low + high) / 2
        if annual_irr(mid) >= target_irr:
            low = mid
        else:
            high = mid
    return low
