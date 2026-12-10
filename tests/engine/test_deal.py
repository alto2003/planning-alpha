import numpy as np
import pytest
from hypothesis import given, settings
from hypothesis import strategies as st
from pydantic import ValidationError

from planning_alpha.engine import DealInputs, Scenario, max_price, probability_weighted, run_deal
from planning_alpha.examples import MONTHLY, QUARTERLY, SCENARIOS

# ---------------------------------------------------------------- golden: corrected brief


def test_brief_approval_case() -> None:
    r = run_deal(QUARTERLY, 15_000_000)
    assert r.equity_in == pytest.approx(5_402_000, abs=1)
    assert r.equity_out == pytest.approx(10_122_000, abs=1)
    assert round(r.multiple, 2) == 1.87
    assert round(r.irr_annual, 3) == 0.321


def test_brief_refusal_case() -> None:
    r = run_deal(QUARTERLY, 7_500_000)
    assert r.equity_out == pytest.approx(2_622_000, abs=1)
    assert round(r.multiple, 2) == 0.49
    assert round(r.irr_annual, 3) == -0.283


def test_brief_probability_weighted() -> None:
    w = probability_weighted(QUARTERLY, SCENARIOS)
    assert w.equity_out == pytest.approx(6_747_000, abs=1)
    assert round(w.multiple, 2) == 1.25
    assert round(w.irr_annual, 3) == 0.105
    assert w.chance_of_loss == pytest.approx(0.45)


def test_brief_max_price() -> None:
    p15 = max_price(QUARTERLY, SCENARIOS, 0.15, scale_costs=False)
    p17 = max_price(QUARTERLY, SCENARIOS, 0.17, scale_costs=False)
    assert p15 == pytest.approx(7_500_000, abs=5_000)
    assert p17 == pytest.approx(7_290_000, abs=5_000)


def test_monthly_within_half_a_point_of_quarterly() -> None:
    """Phase 1 gate: the monthly (Excel) form stays within 0.5 points of IRR."""
    q = probability_weighted(QUARTERLY, SCENARIOS)
    m = probability_weighted(MONTHLY, SCENARIOS)
    for name in ("approval", "refusal"):
        assert abs(q.scenarios[name].irr_annual - m.scenarios[name].irr_annual) < 0.005
    assert abs(q.irr_annual - m.irr_annual) < 0.005


# ---------------------------------------------------------------- behaviour


def test_rolled_interest_compounds_into_the_loan() -> None:
    inputs = QUARTERLY.model_copy(update={"interest_mode": "rolled"})
    r = run_deal(inputs, 15_000_000)
    expected_repay = inputs.debt * (1 + inputs.interest_rate / 4) ** inputs.hold_periods
    assert r.ledger["debt_repay"].iloc[-1] == pytest.approx(expected_repay)
    assert r.ledger["interest_paid"].sum() == 0


def test_shortfall_at_exit_is_met_by_equity() -> None:
    r = run_deal(QUARTERLY, 3_000_000)  # sale below the loan
    last = r.ledger.iloc[-1]
    assert last["equity_in"] > 0
    assert last["equity_out"] == 0


def test_selling_costs_reduce_proceeds() -> None:
    base = run_deal(QUARTERLY, 15_000_000)
    costly = run_deal(QUARTERLY.model_copy(update={"selling_costs_pct": 0.02}), 15_000_000)
    assert base.equity_out - costly.equity_out == pytest.approx(300_000)


def test_probabilities_must_sum_to_one() -> None:
    bad = [
        Scenario(name="a", probability=0.5, sale_price=1),
        Scenario(name="b", probability=0.4, sale_price=1),
    ]
    with pytest.raises(ValueError, match="sum"):
        probability_weighted(QUARTERLY, bad)


def test_max_price_none_when_target_unreachable() -> None:
    hopeless = [Scenario(name="only", probability=1.0, sale_price=1_000_000)]
    assert max_price(QUARTERLY, hopeless, 0.15) is None


def test_max_price_falls_as_target_rises() -> None:
    prices = [max_price(QUARTERLY, SCENARIOS, t) for t in (0.08, 0.12, 0.15, 0.20)]
    assert all(p is not None for p in prices)
    assert prices == sorted(prices, reverse=True)


@pytest.mark.parametrize(
    ("update", "message"),
    [
        ({"planning_spend_end": 20}, "past the sale"),
        ({"planning_spend_start": 5, "planning_spend_end": 3}, "before"),
        (
            {"construction_cost": 1, "construction_start": 8, "construction_periods": 5},
            "construction",
        ),
    ],
)
def test_input_validation(update: dict[str, int], message: str) -> None:
    with pytest.raises(ValidationError, match=message):
        DealInputs(**{**QUARTERLY.model_dump(), **update})


# ---------------------------------------------------------------- invariants (property-based)

deals = st.builds(
    lambda price, cost_pct, ltv, rate, mode, hold, spend_pct, sale_mult: (
        DealInputs(
            price=price,
            acquisition_costs=price * cost_pct,
            ltv=ltv,
            interest_rate=rate,
            interest_mode=mode,
            periods_per_year=12,
            hold_periods=hold,
            planning_spend=price * spend_pct,
            planning_spend_start=1,
            planning_spend_end=max(1, hold // 2),
        ),
        price * sale_mult,
    ),
    price=st.floats(100_000, 50_000_000),
    cost_pct=st.floats(0, 0.12),
    ltv=st.floats(0, 0.9),
    rate=st.floats(0, 0.15),
    mode=st.sampled_from(["paid", "rolled"]),
    hold=st.integers(2, 120),
    spend_pct=st.floats(0, 0.3),
    sale_mult=st.floats(0, 4),
)


@settings(max_examples=200, deadline=None)
@given(deal=deals)
def test_sources_equal_uses_every_period(deal: tuple[DealInputs, float]) -> None:
    inputs, sale = deal
    led = run_deal(inputs, sale).ledger
    lhs = led["sources_before_equity"] + led["equity_in"]
    rhs = led["uses"] + led["equity_out"]
    np.testing.assert_allclose(lhs, rhs, rtol=0, atol=1e-6)
    assert ((led["equity_in"] == 0) | (led["equity_out"] == 0)).all()


@settings(max_examples=200, deadline=None)
@given(deal=deals)
def test_debt_never_negative_and_repaid(deal: tuple[DealInputs, float]) -> None:
    inputs, sale = deal
    led = run_deal(inputs, sale).ledger
    assert (led["debt_close"] >= -1e-9).all()
    assert led["debt_close"].iloc[-1] == pytest.approx(0, abs=1e-6)


@settings(max_examples=100, deadline=None)
@given(deal=deals)
def test_profit_equals_sum_of_cash_flows(deal: tuple[DealInputs, float]) -> None:
    inputs, sale = deal
    r = run_deal(inputs, sale)
    assert r.profit == pytest.approx(r.equity_cf.sum(), abs=1e-4)


def test_unlevered_irr_ignores_debt() -> None:
    r = run_deal(QUARTERLY, 15_000_000)
    no_debt = run_deal(QUARTERLY.model_copy(update={"ltv": 0.0}), 15_000_000)
    assert r.unlevered_irr_annual == pytest.approx(no_debt.irr_annual, abs=1e-12)
    assert r.irr_annual > r.unlevered_irr_annual  # leverage helps when the deal works


def test_ltc() -> None:
    assert QUARTERLY.ltc == pytest.approx(4_800_000 / 9_500_000)


def test_delay_pushes_the_sale_and_costs_more() -> None:
    base = run_deal(QUARTERLY, 15_000_000)
    late = run_deal(QUARTERLY.delayed(4), 15_000_000)
    assert len(late.ledger) == len(base.ledger) + 4
    assert late.equity_in > base.equity_in  # more interest paid
    assert late.irr_annual < base.irr_annual
