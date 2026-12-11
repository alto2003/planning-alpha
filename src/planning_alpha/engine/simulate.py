"""Phase 5: Monte Carlo over planning outcome, decision timing and exit price, with choices.

Each path: the application is lodged at `filing_month` (default: when design spend ends), the
final decision arrives a random number of months later (from the timing model), it is
approved with the model's probability, and the exit price carries market noise. On refusal
the investor can sell, appeal or redesign; the flexible policy picks whichever has the higher
expected value at that moment, the fixed policy always sells. Value of flexibility is the
difference, measured with the same random draws (common random numbers).

All arrays are paths x months, so 10,000 paths run in well under 5 seconds.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Literal

import numpy as np
from pydantic import BaseModel, Field, model_validator

from planning_alpha.engine.deal import DealInputs
from planning_alpha.engine.waterfall import WaterfallTerms


class OptionTerms(BaseModel):
    sale_lag_months: int = Field(default=6, ge=0, le=36, description="Approval to sale")
    refusal_sale_lag_months: int = Field(default=3, ge=0, le=36, description="Refusal to sale")
    allow_appeal: bool = True
    appeal_cost: float = Field(default=150_000, ge=0)
    appeal_months: int = Field(default=6, ge=1, le=36)
    appeal_success: float = Field(default=0.30, ge=0, le=1)
    allow_redesign: bool = True
    redesign_cost: float = Field(default=300_000, ge=0)
    redesign_months: int = Field(default=12, ge=1, le=48)
    redesign_success: float = Field(default=0.60, ge=0, le=1)
    redesign_value_share: float = Field(
        default=0.85, gt=0, le=1.5, description="Approved value after redesign / original"
    )


class SimInputs(BaseModel):
    deal: DealInputs
    p_approval: float = Field(ge=0, le=1)
    decision_cdf: list[float] = Field(
        min_length=2, max_length=121, description="P(final decision by month m), m = 0, 1, ..."
    )
    value_approved: float = Field(gt=0)
    value_refused: float = Field(ge=0)
    exit_vol: float = Field(default=0.15, ge=0, le=1, description="Annual volatility of exit")
    paths: int = Field(default=10_000, ge=100, le=50_000)
    seed: int = 42
    filing_month: int | None = Field(
        default=None,
        ge=0,
        le=60,
        description="Month the planning application is lodged (0 = already lodged). "
        "Default: end of the design spend.",
    )
    max_months: int = Field(default=120, ge=24, le=180)
    options: OptionTerms = Field(default_factory=OptionTerms)
    hurdle: float = Field(default=0.15, ge=0, le=1, description="Annual rate for option choices")

    @model_validator(mode="after")
    def _monthly(self) -> SimInputs:
        if self.deal.periods_per_year != 12:
            raise ValueError("simulation runs on monthly periods (periods_per_year = 12)")
        cdf = np.asarray(self.decision_cdf)
        if np.any(np.diff(cdf) < -1e-9) or cdf.min() < 0 or cdf.max() > 1 + 1e-9:
            raise ValueError("decision_cdf must rise from 0 to at most 1")
        return self


# ---------------------------------------------------------------------- vectorised maths
def irr_many(cf: np.ndarray, tol: float = 1e-12) -> np.ndarray:
    """Monthly IRR for each row of cf (paths x months); NaN where flows never change sign.

    Bracketed root search: a few bisection steps to narrow [-99%, +100%] a month, then the
    Illinois variant of false position, which keeps the bracket (so it finds the same root as
    plain bisection) but converges in a handful of steps instead of ~90.
    """
    # Each path's value at its own last cash flow rather than at month 0: the same sign and
    # roots for r > -100% (it is the NPV times a positive factor), but it neither overflows on
    # long horizons nor underflows on short ones at the -99% end of the bracket.
    t = np.arange(cf.shape[1], dtype=float)
    nonzero = cf != 0
    last = np.where(nonzero.any(axis=1), cf.shape[1] - 1 - np.argmax(nonzero[:, ::-1], axis=1), 0)
    left = np.maximum(last[:, None] - t[None, :], 0.0)

    def value(r: np.ndarray, rows: np.ndarray | slice = slice(None)) -> np.ndarray:
        with np.errstate(over="ignore", invalid="ignore", divide="ignore"):
            grow = np.exp(np.log1p(r)[:, None] * left[rows])
            return np.asarray(np.einsum("ij,ij->i", cf[rows], grow))

    def npv(r: np.ndarray) -> np.ndarray:
        return value(r)

    n = cf.shape[0]
    lo = np.full(n, -0.99)
    hi = np.full(n, 1.0)
    f_lo, f_hi = npv(lo), npv(hi)
    ok = (
        (cf < 0).any(axis=1)
        & (cf > 0).any(axis=1)
        & np.isfinite(f_lo)
        & np.isfinite(f_hi)
        & (np.sign(f_lo) != np.sign(f_hi))
    )
    if not ok.any():
        return np.full(n, np.nan)
    lo, hi, f_lo, f_hi = lo[ok], hi[ok], f_lo[ok], f_hi[ok]
    kept = np.flatnonzero(ok)

    def npv_sub(r: np.ndarray, rows: np.ndarray) -> np.ndarray:
        return value(r, kept[rows])

    every = np.arange(len(lo))
    for _ in range(12):  # bracket width 2 -> ~5e-4
        mid = (lo + hi) / 2
        f_mid = npv_sub(mid, every)
        same = np.sign(f_mid) == np.sign(f_lo)
        lo, f_lo = np.where(same, mid, lo), np.where(same, f_mid, f_lo)
        hi, f_hi = np.where(same, hi, mid), np.where(same, f_hi, f_mid)
    side = np.zeros(len(lo), dtype=int)  # which end stayed put last step (Illinois halving)
    for _ in range(60):
        open_ = np.flatnonzero((hi - lo) > tol)
        if not open_.size:
            break
        a, b, fa, fb = lo[open_], hi[open_], f_lo[open_], f_hi[open_]
        with np.errstate(invalid="ignore", divide="ignore"):
            x = (a * fb - b * fa) / (fb - fa)
        bad = ~np.isfinite(x) | (x <= a) | (x >= b)
        x = np.where(bad, (a + b) / 2, x)
        fx = npv_sub(x, open_)
        exact = fx == 0
        same = (np.sign(fx) == np.sign(fa)) & ~exact
        # move the end on the same side as f(x); halve the other end's value if it stuck twice
        new_lo = np.where(same | exact, x, a)
        new_hi = np.where(same & ~exact, b, x)
        new_flo = np.where(same | exact, fx, fa)
        new_fhi = np.where(same & ~exact, fb, fx)
        stuck_hi = same & (side[open_] == 1)
        stuck_lo = ~same & ~exact & (side[open_] == -1)
        new_fhi = np.where(stuck_hi, new_fhi / 2, new_fhi)
        new_flo = np.where(stuck_lo, new_flo / 2, new_flo)
        side[open_] = np.where(same, 1, np.where(exact, 0, -1))
        lo[open_], hi[open_], f_lo[open_], f_hi[open_] = new_lo, new_hi, new_flo, new_fhi
        # a converged-by-value row closes its bracket
        hit = open_[exact]
        hi[hit] = lo[hit]
    out = np.full(n, np.nan)
    out[ok] = (lo + hi) / 2
    return out


def waterfall_many(cf: np.ndarray, terms: WaterfallTerms) -> dict[str, np.ndarray]:
    """European waterfall for every path at once (same rules as engine.waterfall)."""
    contrib = np.maximum(-cf, 0.0)
    dist = np.maximum(cf, 0.0)
    n, months = cf.shape
    g, c, carry = terms.gp_commitment, terms.catch_up, terms.carry
    r = (1 + terms.pref_rate) ** (1 / 12) - 1
    capital = np.zeros(n)
    pref_due = np.zeros(n)
    pref_paid = np.zeros(n)
    cu_paid = np.zeros(n)
    promote = np.zeros(n)
    lp_cf = -(1 - g) * contrib
    for p in range(months):
        if p:
            pref_due += (capital + pref_due) * r
        capital += contrib[:, p]
        cash = dist[:, p].copy()
        roc = np.minimum(cash, capital)
        capital -= roc
        cash -= roc
        pp = np.minimum(cash, pref_due)
        pref_due -= pp
        cash -= pp
        pref_paid += pp
        cu = np.zeros(n)
        if carry > 0:
            target = carry * pref_paid / (c - carry)
            cu = np.minimum(cash, np.maximum(target - cu_paid, 0.0))
            cu_paid += cu
            cash -= cu
            promote += c * cu
        prom = carry * cash
        promote += prom
        lp_cf[:, p] += (1 - g) * (roc + pp + cash - prom) + (1 - c) * cu * (1 - g)
    return {"lp_cf": lp_cf, "gp_cf": cf - lp_cf, "promote": promote}


# ---------------------------------------------------------------------- simulation
@dataclass
class SimResult:
    cf: np.ndarray  # paths x months equity cash flows
    irr_annual: np.ndarray
    multiple: np.ndarray
    action: np.ndarray  # 0 approved, 1 sold after refusal, 2 appealed, 3 redesigned
    decision_month: np.ndarray
    approved_final: np.ndarray
    sale_month: np.ndarray
    summary: dict[str, Any] = field(default_factory=dict)


def _decision_months(cdf: np.ndarray, u: np.ndarray) -> np.ndarray:
    """Inverse-CDF sampling; mass the curve never reaches lands on its last month."""
    idx = np.searchsorted(cdf, u, side="left")
    return np.clip(idx, 1, len(cdf) - 1)


def _shock(z: np.ndarray, months: np.ndarray, vol: float) -> np.ndarray:
    t = months / 12.0
    return np.asarray(np.exp(vol * np.sqrt(t) * z - 0.5 * vol**2 * t))


def _choose(inputs: SimInputs, month: int) -> int:
    """Best action after a refusal at `month`, by expected present value at the hurdle."""
    o = inputs.options
    m = (1 + inputs.hurdle) ** (1 / 12) - 1
    debt = inputs.deal.debt
    carry = debt * inputs.deal.interest_rate / 12  # monthly interest cost

    def pv(value: float, wait: int, cost: float) -> float:
        hold_cost = sum(carry / (1 + m) ** k for k in range(1, wait + 1))
        return float(value / (1 + m) ** wait - cost - hold_cost)

    sell = pv(inputs.value_refused, o.refusal_sale_lag_months, 0.0)
    best, best_v = 1, sell
    if o.allow_appeal:
        wait_ok = o.appeal_months + o.sale_lag_months
        wait_no = o.appeal_months + o.refusal_sale_lag_months
        v = (
            o.appeal_success * pv(inputs.value_approved, wait_ok, 0.0)
            + (1 - o.appeal_success) * pv(inputs.value_refused, wait_no, 0.0)
            - o.appeal_cost
        )
        if v > best_v:
            best, best_v = 2, v
    if o.allow_redesign:
        wait_ok = o.redesign_months + o.sale_lag_months
        wait_no = o.redesign_months + o.refusal_sale_lag_months
        v = (
            o.redesign_success * pv(inputs.value_approved * o.redesign_value_share, wait_ok, 0)
            + (1 - o.redesign_success) * pv(inputs.value_refused, wait_no, 0.0)
            - o.redesign_cost
        )
        if v > best_v:
            best = 3
    del month  # same choice at every month in v1.0: costs and values do not depend on it
    return best


def simulate(
    inputs: SimInputs,
    policy: Literal["flexible", "fixed"] = "flexible",
    with_irr: bool = True,
) -> SimResult:
    """One run of every path. with_irr=False skips the per-path IRR (the costly part) when only
    the cash flows are needed, as in the max-bid search and the fixed-plan comparison."""
    deal = inputs.deal
    o = inputs.options
    n, horizon = inputs.paths, inputs.max_months
    rng = np.random.default_rng(inputs.seed)
    u_time, u_ok, u_second = rng.random(n), rng.random(n), rng.random(n)
    z = rng.standard_normal(n)

    cdf = np.asarray(inputs.decision_cdf, dtype=float)
    filing = inputs.filing_month if inputs.filing_month is not None else deal.planning_spend_end
    t_dec = filing + _decision_months(cdf, u_time)
    approved = u_ok < inputs.p_approval
    action = np.where(approved, 0, 1)
    if policy == "flexible":
        action = np.where(approved, 0, _choose(inputs, 0))

    extra_cost = np.zeros(n)
    extra_month = np.zeros(n, dtype=int)
    extra_len = np.ones(n, dtype=int)
    sale = np.where(approved, t_dec + o.sale_lag_months, t_dec + o.refusal_sale_lag_months)
    value = np.where(approved, inputs.value_approved, inputs.value_refused).astype(float)
    final_ok = approved.copy()

    appeal = action == 2
    win = u_second < o.appeal_success
    sale = np.where(
        appeal,
        t_dec + o.appeal_months + np.where(win, o.sale_lag_months, o.refusal_sale_lag_months),
        sale,
    )
    value = np.where(appeal & win, inputs.value_approved, value)
    final_ok = final_ok | (appeal & win)
    extra_cost = np.where(appeal, o.appeal_cost, extra_cost)
    extra_month = np.where(appeal, t_dec + 1, extra_month)
    extra_len = np.where(appeal, 1, extra_len)

    redesign = action == 3
    win_r = u_second < o.redesign_success
    sale = np.where(
        redesign,
        t_dec + o.redesign_months + np.where(win_r, o.sale_lag_months, o.refusal_sale_lag_months),
        sale,
    )
    value = np.where(redesign & win_r, inputs.value_approved * o.redesign_value_share, value)
    final_ok = final_ok | (redesign & win_r)
    extra_cost = np.where(redesign, o.redesign_cost, extra_cost)
    extra_month = np.where(redesign, t_dec + 1, extra_month)
    extra_len = np.where(redesign, o.redesign_months, extra_len)

    sale = np.clip(sale, 1, horizon)
    price_at_sale = value * _shock(z, sale.astype(float), inputs.exit_vol)

    months = np.arange(horizon + 1)
    alive = (months[None, :] >= 1) & (months[None, :] <= sale[:, None])
    at_sale = months[None, :] == sale[:, None]
    cf = np.zeros((n, horizon + 1))
    cf[:, 0] = -(deal.price + deal.acquisition_costs - deal.debt)
    rate = deal.interest_rate / 12
    if deal.interest_mode == "paid":
        cf -= alive * deal.debt * rate
        repay = np.full(n, deal.debt)
    else:
        repay = deal.debt * (1 + rate) ** sale
    spend_n = deal.planning_spend_end - deal.planning_spend_start + 1
    spend = (months >= deal.planning_spend_start) & (months <= deal.planning_spend_end)
    cf -= alive * spend[None, :] * (deal.planning_spend / spend_n if deal.planning_spend else 0)
    if deal.construction_cost and deal.construction_periods:
        build = (months >= deal.construction_start) & (
            months < deal.construction_start + deal.construction_periods
        )
        cf -= alive * build[None, :] * deal.construction_cost / deal.construction_periods
    in_extra = (
        (months[None, :] >= extra_month[:, None])
        & (months[None, :] < extra_month[:, None] + extra_len[:, None])
        & alive
    )
    cf -= in_extra * (extra_cost / extra_len)[:, None]
    cf += at_sale * (price_at_sale * (1 - deal.selling_costs_pct) - repay)[:, None]

    if with_irr:
        irr_a = (1 + irr_many(cf)) ** 12 - 1
        # a path that never gets money back has lost everything: -100%, not "no IRR", so
        # the IRR percentiles and histogram count it instead of quietly dropping it
        irr_a[(cf < 0).any(axis=1) & ~(cf > 0).any(axis=1)] = -1.0
    else:
        irr_a = np.full(n, np.nan)
    out_ = np.maximum(cf, 0).sum(axis=1)
    in_ = np.maximum(-cf, 0).sum(axis=1)
    multiple = np.divide(out_, in_, out=np.zeros(n), where=in_ > 0)
    return SimResult(cf, irr_a, multiple, action, t_dec, final_ok, sale)


def _expected_irr(cf: np.ndarray) -> float | None:
    mean = cf.mean(axis=0, keepdims=True)
    if (mean < 0).any() and not (mean > 0).any():
        return -1.0  # nothing comes back on average: a total loss
    rate = irr_many(mean)[0]
    return None if np.isnan(rate) else float((1 + rate) ** 12 - 1)


def _npv(cf: np.ndarray, annual: float) -> np.ndarray:
    m = (1 + annual) ** (1 / 12) - 1
    return np.asarray(cf @ (1 / (1 + m) ** np.arange(cf.shape[1])))


def run(inputs: SimInputs, terms: WaterfallTerms | None = None) -> dict[str, Any]:
    """Flexible and fixed runs with the same draws, plus the summary the API and memo use."""
    flex = simulate(inputs, "flexible")
    fixed = simulate(inputs, "fixed", with_irr=False)
    irr = flex.irr_annual
    finite = irr[np.isfinite(irr)]
    pct = (
        {f"p{q}": round(float(np.percentile(finite, q)), 4) for q in (5, 25, 50, 75, 95)}
        if finite.size
        else {}
    )
    hist_edges = np.linspace(-0.6, 0.8, 29)
    hist, _ = np.histogram(np.clip(finite, -0.6, 0.8), bins=hist_edges)
    wf = waterfall_many(flex.cf, terms or WaterfallTerms())
    lp_cf = wf["lp_cf"]
    lp_irr = (1 + irr_many(lp_cf)) ** 12 - 1
    lp_irr[(lp_cf < 0).any(axis=1) & ~(lp_cf > 0).any(axis=1)] = -1.0  # LPs lost everything
    pref = (terms or WaterfallTerms()).pref_rate
    exp_flex, exp_fixed = _expected_irr(flex.cf), _expected_irr(fixed.cf)
    summary: dict[str, Any] = {
        "paths": inputs.paths,
        "seed": inputs.seed,
        "expected_irr": exp_flex,
        "irr_percentiles": pct,
        "mean_multiple": round(float(flex.multiple.mean()), 4),
        "multiple_percentiles": {
            f"p{q}": round(float(np.percentile(flex.multiple, q)), 4) for q in (5, 25, 50, 75, 95)
        },
        "mean_sale_month": round(float(flex.sale_month.mean()), 1),
        "chance_of_loss": round(float((flex.multiple < 1).mean()), 4),
        "chance_below_hurdle": round(float((np.nan_to_num(irr, nan=-1) < inputs.hurdle).mean()), 4),
        "mean_decision_month": round(float(flex.decision_month.mean()), 2),
        "approved_share": round(float(flex.approved_final.mean()), 4),
        "refusal_action": {
            "sell": round(float((flex.action == 1).mean()), 4),
            "appeal": round(float((flex.action == 2).mean()), 4),
            "redesign": round(float((flex.action == 3).mean()), 4),
        },
        "value_of_flexibility_eur": round(
            float((_npv(flex.cf, inputs.hurdle) - _npv(fixed.cf, inputs.hurdle)).mean()), 0
        ),
        "value_of_flexibility_irr_points": None
        if exp_flex is None or exp_fixed is None
        else round(exp_flex - exp_fixed, 4),
        "lp": {
            "median_irr": round(float(np.nanmedian(lp_irr)), 4),
            "chance_misses_pref": round(float((np.nan_to_num(lp_irr, nan=-1) < pref).mean()), 4),
            "mean_gp_promote_eur": round(float(wf["promote"].mean()), 0),
        },
        "multiple_histogram": _multiple_histogram(flex.multiple),
        "histogram": {
            "edges": [round(float(e), 3) for e in hist_edges],
            "counts": [int(c) for c in hist],
        },
    }
    return summary


def priced(deal: DealInputs, price: float, scale_costs: bool = True) -> DealInputs:
    """Same deal at another price; stamp duty and fees keep their share of price if asked."""
    costs = deal.acquisition_costs * price / deal.price if scale_costs else deal.acquisition_costs
    return deal.model_copy(update={"price": price, "acquisition_costs": costs})


def _multiple_histogram(multiple: np.ndarray) -> dict[str, list[Any]]:
    edges = np.round(np.arange(0.0, 3.01, 0.1), 2)
    counts, _ = np.histogram(np.clip(multiple, 0, 2.999), bins=edges)
    return {"edges": [float(e) for e in edges], "counts": [int(c) for c in counts]}


def max_price_simulated(
    inputs: SimInputs, target: float, tol: float = 5_000, scale_costs: bool = True
) -> float | None:
    """Highest price whose IRR of expected (mean) cash flows meets the target. Same random
    draws at every price, so the search is smooth."""

    def ok(p: float) -> bool:
        trial = inputs.model_copy(update={"deal": priced(inputs.deal, p, scale_costs)})
        v = _expected_irr(simulate(trial, "flexible", with_irr=False).cf)
        return v is not None and v >= target

    lo, hi = inputs.deal.price * 0.05, inputs.deal.price * 5
    if not ok(lo):
        return None
    if ok(hi):
        return hi
    while hi - lo > tol:
        mid = (lo + hi) / 2
        lo, hi = (mid, hi) if ok(mid) else (lo, mid)
    return lo


def conditional_cdf(cdf: list[float], elapsed_months: float) -> list[float]:
    """Decision curve for an application already waiting `elapsed_months`: P(decided within m
    more months | not decided yet). Falls back to the plain curve when the wait is off the
    curve's end."""
    arr = np.asarray(cdf, dtype=float)
    e = round(elapsed_months)
    if e <= 0 or e >= len(arr) - 1 or arr[e] > 0.95:
        return [float(v) for v in arr]
    later = arr[np.minimum(np.arange(len(arr)) + e, len(arr) - 1)]
    return [float(v) for v in np.clip((later - arr[e]) / (1 - arr[e]), 0, 1)]


def step_cdf(month: int, length: int = 61) -> list[float]:
    """Decision certain at `month` (for tests and simple what-ifs)."""
    return [0.0 if m < month else 1.0 for m in range(length)]
