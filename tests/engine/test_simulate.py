"""Phase 5: the Monte Carlo must collapse to the deterministic engine when nothing is random."""

from __future__ import annotations

import time

import numpy as np
import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from planning_alpha.engine import run_deal, run_waterfall
from planning_alpha.engine.irr import irr
from planning_alpha.engine.simulate import (
    OptionTerms,
    SimInputs,
    conditional_cdf,
    irr_many,
    max_price_simulated,
    priced,
    run,
    simulate,
    step_cdf,
    waterfall_many,
)
from planning_alpha.engine.waterfall import WaterfallTerms
from planning_alpha.examples import MONTHLY, QUARTERLY

NO_OPTIONS = OptionTerms(allow_appeal=False, allow_redesign=False, refusal_sale_lag_months=6)


def _inputs(**kw: object) -> SimInputs:
    spec: dict[str, object] = {
        "deal": MONTHLY,
        "p_approval": 0.55,
        "decision_cdf": list(np.clip(1 - np.exp(-np.arange(61) / 9.0), 0, 1)),
        "value_approved": 15e6,
        "value_refused": 7.5e6,
        "paths": 2000,
    }
    spec.update(kw)
    return SimInputs(**spec)  # type: ignore[arg-type]


@pytest.mark.parametrize(("p", "value"), [(1.0, 15e6), (0.0, 7.5e6)])
def test_golden_matches_deterministic_engine(p: float, value: float) -> None:
    # Lodged at month 12 (end of design spend), decided 12 months later, sold at month 30.
    si = _inputs(
        p_approval=p, decision_cdf=step_cdf(12), exit_vol=0.0, paths=100, options=NO_OPTIONS
    )
    sim = simulate(si)
    det = run_deal(MONTHLY, value)
    n = len(det.equity_cf)
    np.testing.assert_allclose(sim.cf[:, :n], np.tile(det.equity_cf, (100, 1)), atol=1e-6)
    assert np.abs(sim.cf[:, n:]).max() == 0
    assert sim.irr_annual[0] == pytest.approx(det.irr_annual, abs=1e-9)


def test_already_lodged_application_starts_the_clock_at_zero() -> None:
    si = _inputs(
        p_approval=1.0,
        decision_cdf=step_cdf(24),
        exit_vol=0.0,
        paths=100,
        options=NO_OPTIONS,
        filing_month=0,
    )
    det = run_deal(MONTHLY, 15e6)
    np.testing.assert_allclose(simulate(si).cf[0, : len(det.equity_cf)], det.equity_cf, atol=1e-6)


def test_conditional_curve_for_a_waiting_application() -> None:
    base = list(np.clip(1 - np.exp(-np.arange(61) / 9.0), 0, 1))
    later = conditional_cdf(base, 6)
    assert later[0] == 0
    # Memoryless curve: waiting does not change the odds of the next 12 months.
    assert later[12] == pytest.approx(base[12], abs=1e-9)
    assert conditional_cdf(base, 0) == base
    assert conditional_cdf(base, 200) == base


def test_vectorised_waterfall_matches_scalar() -> None:
    det = run_deal(MONTHLY, 15e6)
    scalar = run_waterfall(det.ledger.equity_in, det.ledger.equity_out, WaterfallTerms(), 12)
    many = waterfall_many(det.equity_cf[None, :], WaterfallTerms())
    np.testing.assert_allclose(many["lp_cf"][0], scalar.lp_cf, atol=1e-6)
    assert many["promote"][0] == pytest.approx(scalar.gp_promote, abs=1e-6)


@settings(max_examples=40, deadline=None)
@given(st.lists(st.floats(-1e6, 1e6), min_size=3, max_size=24))
def test_irr_many_agrees_with_scalar_irr(flows: list[float]) -> None:
    cf = np.array([-1e6, *flows])
    one = irr(cf)
    many = irr_many(cf[None, :])[0]
    if one.rate is None or not one.unique or not -0.99 < one.rate < 1.0:
        return
    if np.isnan(many):
        return  # scalar search found a root outside the vector bracket
    assert many == pytest.approx(one.rate, abs=1e-6)


def test_no_sign_change_gives_nan() -> None:
    assert np.isnan(irr_many(np.array([[-1.0, -2.0, -3.0]]))[0])


def test_higher_approval_odds_raise_returns() -> None:
    low = run(_inputs(p_approval=0.3))
    high = run(_inputs(p_approval=0.8))
    assert high["expected_irr"] > low["expected_irr"]
    assert high["chance_of_loss"] < low["chance_of_loss"]


def test_flexibility_never_hurts_on_average() -> None:
    out = run(_inputs(paths=5000))
    assert out["value_of_flexibility_eur"] >= -1.0
    assert sum(out["refusal_action"].values()) == pytest.approx(1 - out["approved_share"], abs=0.35)


def test_no_options_means_no_flexibility_value() -> None:
    out = run(_inputs(options=NO_OPTIONS))
    assert out["value_of_flexibility_eur"] == 0
    assert out["refusal_action"]["sell"] > 0


def test_same_seed_same_answer() -> None:
    a, b = run(_inputs(seed=9)), run(_inputs(seed=9))
    assert a == b


def test_ten_thousand_paths_under_five_seconds() -> None:
    si = _inputs(paths=10_000)
    start = time.perf_counter()
    sim = simulate(si)
    assert time.perf_counter() - start < 5.0
    assert sim.cf.shape[0] == 10_000
    out = run(si)
    assert sum(out["histogram"]["counts"]) > 9_000


def test_simulated_max_price_hits_the_target() -> None:
    si = _inputs(paths=1500)
    price = max_price_simulated(si, 0.15)
    assert price is not None
    assert run(si.model_copy(update={"deal": priced(MONTHLY, price)}))["expected_irr"] >= 0.15
    above = priced(MONTHLY, price * 1.05)
    assert run(si.model_copy(update={"deal": above}))["expected_irr"] < 0.15


def test_rejects_quarterly_and_bad_curves() -> None:
    with pytest.raises(ValueError, match="monthly"):
        _inputs(deal=QUARTERLY)
    with pytest.raises(ValueError, match="decision_cdf"):
        _inputs(decision_cdf=[0.0, 0.8, 0.5])
