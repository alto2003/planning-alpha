"""European (whole-fund) distribution waterfall, period by period.

Tiers, in order, applied to each period's distributable cash:
1. Return of capital to all investors, pro rata to capital (LP and GP co-invest).
2. Preferred return, compounding annually at `pref_rate` on unreturned capital and unpaid pref.
3. GP catch-up: `catch_up` share of each euro to the GP until the GP's promote equals `carry`
   of all profit paid so far (pref + catch-up).
4. Split: `carry` to the GP as promote, the rest to investors pro rata.

Contributions made in a period start earning pref from the next period, matching the Excel
model. For every period LP + GP distributions equal the cash distributed.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

import numpy as np
from pydantic import BaseModel, Field, model_validator

from planning_alpha.engine.irr import annualise, irr


class WaterfallTerms(BaseModel):
    gp_commitment: float = Field(default=0.10, ge=0, lt=1, description="GP share of equity")
    pref_rate: float = Field(default=0.08, ge=0, le=1, description="Annual, compounding")
    catch_up: float = Field(default=1.0, gt=0, le=1, description="GP share during catch-up")
    carry: float = Field(default=0.20, ge=0, lt=1, description="GP promote share of profit")

    @model_validator(mode="after")
    def _catch_up_above_carry(self) -> WaterfallTerms:
        if self.carry > 0 and self.catch_up <= self.carry:
            raise ValueError("catch_up must be above carry, or the GP never catches up")
        return self


@dataclass(frozen=True)
class WaterfallResult:
    lp_cf: np.ndarray
    gp_cf: np.ndarray
    tiers: dict[str, float]  # totals paid per tier (all partners)
    lp_tiers: dict[str, float]
    gp_tiers: dict[str, float]
    periods_per_year: int

    @property
    def lp_multiple(self) -> float:
        paid_in = -self.lp_cf[self.lp_cf < 0].sum()
        return float(self.lp_cf[self.lp_cf > 0].sum() / paid_in) if paid_in else float("nan")

    @property
    def lp_irr_annual(self) -> float | None:
        return annualise(irr(self.lp_cf).rate, self.periods_per_year)

    @property
    def gp_irr_annual(self) -> float | None:
        return annualise(irr(self.gp_cf).rate, self.periods_per_year)

    @property
    def gp_promote(self) -> float:
        return self.gp_tiers["catch_up"] + self.gp_tiers["split_promote"]


def run_waterfall(
    contributions: Sequence[float],
    distributions: Sequence[float],
    terms: WaterfallTerms,
    periods_per_year: int,
) -> WaterfallResult:
    contrib = np.asarray(contributions, dtype=float)
    dist = np.asarray(distributions, dtype=float)
    if contrib.shape != dist.shape:
        raise ValueError("contributions and distributions differ in length")
    if (contrib < 0).any() or (dist < 0).any():
        raise ValueError("pass contributions and distributions as positive amounts")

    g = terms.gp_commitment
    r = (1 + terms.pref_rate) ** (1 / periods_per_year) - 1
    capital = 0.0
    pref_due = 0.0
    pref_paid_total = 0.0
    catch_up_total = 0.0
    promote_total = 0.0
    tiers = {"return_of_capital": 0.0, "pref": 0.0, "catch_up": 0.0, "split": 0.0}
    lp_t = {"return_of_capital": 0.0, "pref": 0.0, "catch_up": 0.0, "split": 0.0}
    gp_t = {
        "return_of_capital": 0.0,
        "pref": 0.0,
        "catch_up": 0.0,
        "split_investor": 0.0,
        "split_promote": 0.0,
    }
    lp_cf = -(1 - g) * contrib
    gp_cf = -g * contrib

    for p in range(len(dist)):
        if p:
            pref_due += (capital + pref_due) * r
        capital += contrib[p]
        cash = dist[p]
        if cash <= 0:
            continue

        roc = min(cash, capital)
        capital -= roc
        cash -= roc
        tiers["return_of_capital"] += roc
        lp_t["return_of_capital"] += (1 - g) * roc
        gp_t["return_of_capital"] += g * roc

        pref = min(cash, pref_due)
        pref_due -= pref
        cash -= pref
        pref_paid_total += pref
        tiers["pref"] += pref
        lp_t["pref"] += (1 - g) * pref
        gp_t["pref"] += g * pref

        cu = 0.0
        if terms.carry > 0 and cash > 0:
            target = terms.carry * pref_paid_total / (terms.catch_up - terms.carry)
            cu = min(cash, max(target - catch_up_total, 0.0))
            catch_up_total += cu
            cash -= cu
            to_gp = terms.catch_up * cu
            promote_total += to_gp
            tiers["catch_up"] += cu
            gp_t["catch_up"] += to_gp
            lp_t["catch_up"] += (1 - terms.catch_up) * cu * (1 - g)
            gp_t["split_investor"] += (1 - terms.catch_up) * cu * g

        promote = terms.carry * cash
        investors = cash - promote
        promote_total += promote
        tiers["split"] += cash
        lp_t["split"] += (1 - g) * investors
        gp_t["split_investor"] += g * investors
        gp_t["split_promote"] += promote

        paid_lp = (1 - g) * (roc + pref + investors) + (1 - terms.catch_up) * cu * (1 - g)
        lp_cf[p] += paid_lp
        gp_cf[p] += dist[p] - paid_lp

    return WaterfallResult(lp_cf, gp_cf, tiers, lp_t, gp_t, periods_per_year)
