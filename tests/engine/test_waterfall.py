import numpy as np
import pytest
from hypothesis import given, settings
from hypothesis import strategies as st
from pydantic import ValidationError

from planning_alpha.engine import WaterfallTerms, run_waterfall


def test_hand_worked_example() -> None:
    """100 in, 150 out after one year. Pref 8, catch-up 2, split 40 -> GP promote 10 = 20% of 50."""
    terms = WaterfallTerms(gp_commitment=0.0, pref_rate=0.08, catch_up=1.0, carry=0.20)
    wf = run_waterfall([100, 0], [0, 150], terms, periods_per_year=1)
    assert wf.tiers["return_of_capital"] == pytest.approx(100)
    assert wf.tiers["pref"] == pytest.approx(8)
    assert wf.tiers["catch_up"] == pytest.approx(2)
    assert wf.tiers["split"] == pytest.approx(40)
    assert wf.gp_promote == pytest.approx(10)
    assert wf.lp_cf.tolist() == pytest.approx([-100, 140])


def test_gp_coinvest_shares_investor_tiers() -> None:
    terms = WaterfallTerms(gp_commitment=0.10)
    wf = run_waterfall([100, 0], [0, 150], terms, periods_per_year=1)
    # LP: 90% of (100 + 8 + 32); GP: 10% of the same + promote 10.
    assert wf.lp_cf[1] == pytest.approx(0.9 * 140)
    assert wf.gp_cf[1] == pytest.approx(0.1 * 140 + 10)


def test_partial_catch_up_when_cash_runs_out() -> None:
    terms = WaterfallTerms(gp_commitment=0.0)
    wf = run_waterfall([100, 0], [0, 109], terms, periods_per_year=1)
    assert wf.tiers["catch_up"] == pytest.approx(1)
    assert wf.gp_promote == pytest.approx(1)


def test_loss_pays_no_promote() -> None:
    wf = run_waterfall([100, 0], [0, 60], WaterfallTerms(), periods_per_year=1)
    assert wf.gp_promote == 0
    assert wf.lp_multiple == pytest.approx(0.6)


def test_pref_compounds_monthly_to_annual_rate() -> None:
    terms = WaterfallTerms(gp_commitment=0.0, carry=0.0)
    flows_in = [100] + [0] * 12
    flows_out = [0] * 12 + [200]
    wf = run_waterfall(flows_in, flows_out, terms, periods_per_year=12)
    assert wf.tiers["pref"] == pytest.approx(8, abs=1e-9)


def test_catch_up_must_exceed_carry() -> None:
    with pytest.raises(ValidationError, match="catch_up"):
        WaterfallTerms(catch_up=0.2, carry=0.2)


def test_rejects_negative_inputs() -> None:
    with pytest.raises(ValueError, match="positive"):
        run_waterfall([-1], [0], WaterfallTerms(), 12)


@settings(max_examples=200, deadline=None)
@given(
    contrib=st.lists(st.floats(0, 1e7), min_size=2, max_size=40),
    out_mult=st.floats(0, 4),
    g=st.floats(0, 0.5),
    pref=st.floats(0, 0.2),
    carry=st.floats(0, 0.3),
    catch=st.floats(0.31, 1.0),
)
def test_lp_plus_gp_equals_cash_each_period(
    contrib: list[float], out_mult: float, g: float, pref: float, carry: float, catch: float
) -> None:
    n = len(contrib)
    dist = [0.0] * (n - 1) + [sum(contrib) * out_mult]
    terms = WaterfallTerms(gp_commitment=g, pref_rate=pref, carry=carry, catch_up=catch)
    wf = run_waterfall(contrib, dist, terms, periods_per_year=12)
    net = np.asarray(dist) - np.asarray(contrib)
    np.testing.assert_allclose(wf.lp_cf + wf.gp_cf, net, rtol=1e-9, atol=1e-3)
    profit = max(sum(dist) - sum(contrib), 0)
    assert wf.gp_promote <= carry * profit + 1e-3
