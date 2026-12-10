"""The Phase 1 gate: the Python engine matches the Excel model to the euro.

Reads the inputs and the recalculated outputs straight from the workbook (by defined name),
runs the Python engine on those same inputs, and compares. Change an input in Excel, save,
and this test re-checks the match.
"""

from __future__ import annotations

import calendar
import os
from datetime import date, datetime
from pathlib import Path
from typing import Any

import pytest

from planning_alpha.engine import (
    DealInputs,
    Scenario,
    WaterfallTerms,
    max_price,
    probability_weighted,
    run_deal,
    run_waterfall,
    xirr,
)

openpyxl = pytest.importorskip("openpyxl")
ROOT = Path(__file__).resolve().parents[2]
# The model itself plus two variants with very different inputs (rolled-up interest,
# construction, selling costs, refusal waterfall, short hold, other fund terms).
WORKBOOKS = (
    [Path(os.environ["PA_WORKBOOK"])]
    if "PA_WORKBOOK" in os.environ
    else [
        ROOT / "excel" / "planning_alpha_deal_engine.xlsx",
        ROOT / "tests" / "fixtures" / "deal_rolled_interest_with_build.xlsx",
        ROOT / "tests" / "fixtures" / "deal_short_hold_other_terms.xlsx",
    ]
)


@pytest.fixture(scope="module", params=WORKBOOKS, ids=lambda p: p.stem)
def xl(request: pytest.FixtureRequest) -> dict[str, Any]:
    workbook: Path = request.param
    if not workbook.exists():
        pytest.skip(f"{workbook.name} not built")
    wb = openpyxl.load_workbook(workbook, data_only=True)
    values: dict[str, Any] = {}
    for name in wb.defined_names:
        dests = list(wb.defined_names[name].destinations)
        if len(dests) == 1:
            sheet, ref = dests[0]
            values[name] = wb[sheet][ref.replace("$", "")].value
    if values.get("Out_A_in") is None:
        pytest.skip("workbook has no cached values: run the xlsx recalc script")
    return values


@pytest.fixture(scope="module")
def inputs(xl: dict[str, Any]) -> DealInputs:
    return DealInputs(
        price=xl["Price"],
        acquisition_costs=xl["AcqCosts"],
        ltv=xl["LoanToValue"],
        interest_rate=xl["RateAnnual"],
        interest_mode="paid" if xl["InterestPaid"] == 1 else "rolled",
        periods_per_year=12,
        hold_periods=int(xl["Hold"]),
        planning_spend=xl["PlanSpend"],
        planning_spend_start=int(xl["SpendStart"]),
        planning_spend_end=int(xl["SpendEnd"]),
        construction_cost=xl["ConsCost"],
        construction_start=int(xl["ConsStart"]),
        construction_periods=int(xl["ConsMonths"]),
        selling_costs_pct=xl["SellCost"],
    )


@pytest.fixture(scope="module")
def scenarios(xl: dict[str, Any]) -> list[Scenario]:
    p = xl["ProbApproval"]
    return [
        Scenario(name="approval", probability=p, sale_price=xl["SaleApproval"]),
        Scenario(name="refusal", probability=1 - p, sale_price=xl["SaleRefusal"]),
    ]


def _edate(start: date, months: int) -> date:
    """Excel's EDATE: same day, `months` later, clamped to the month's last day."""
    y, m = divmod(start.month - 1 + months, 12)
    year, month = start.year + y, m + 1
    return date(year, month, min(start.day, calendar.monthrange(year, month)[1]))


def _dates(xl: dict[str, Any], n: int) -> list[date]:
    start = xl["StartDate"]
    start = start.date() if isinstance(start, datetime) else start
    return [_edate(start, k) for k in range(n)]


def test_excel_checks_all_pass(xl: dict[str, Any]) -> None:
    assert xl["Out_all_checks"] == "ALL PASS"


@pytest.mark.parametrize(("case", "scenario"), [("A", "approval"), ("B", "refusal")])
def test_scenarios_match_to_the_euro(
    xl: dict[str, Any], inputs: DealInputs, scenarios: list[Scenario], case: str, scenario: str
) -> None:
    r = probability_weighted(inputs, scenarios).scenarios[scenario]
    assert r.equity_in == pytest.approx(xl[f"Out_{case}_in"], abs=1)
    assert r.equity_out == pytest.approx(xl[f"Out_{case}_out"], abs=1)
    assert r.peak_equity == pytest.approx(xl[f"Out_{case}_peak"], abs=1)
    assert r.multiple == pytest.approx(xl[f"Out_{case}_multiple"], rel=1e-9)
    assert r.irr_annual == pytest.approx(xl[f"Out_{case}_irr_a"], abs=1e-7)
    assert r.unlevered_irr_annual == pytest.approx(xl[f"Out_{case}_unlev"], abs=1e-7)
    # Excel's XIRR runs over all 61 columns; trailing zeros change nothing.
    rate = xirr(_dates(xl, len(r.equity_cf)), r.equity_cf).rate
    assert rate == pytest.approx(xl[f"Out_{case}_xirr"], abs=1e-6)


def test_delay_case_matches(xl: dict[str, Any], inputs: DealInputs) -> None:
    r = run_deal(inputs.delayed(int(xl["DelayMonths"])), xl["SaleApproval"])
    assert r.equity_in == pytest.approx(xl["Out_D_in"], abs=1)
    assert r.equity_out == pytest.approx(xl["Out_D_out"], abs=1)
    assert r.peak_equity == pytest.approx(xl["Out_D_peak"], abs=1)
    assert r.irr_annual == pytest.approx(xl["Out_D_irr_a"], abs=1e-7)
    assert r.unlevered_irr_annual == pytest.approx(xl["Out_D_unlev"], abs=1e-7)


def test_probability_weighted_matches(
    xl: dict[str, Any], inputs: DealInputs, scenarios: list[Scenario]
) -> None:
    w = probability_weighted(inputs, scenarios)
    assert w.equity_in == pytest.approx(xl["Out_E_in"], abs=1)
    assert w.equity_out == pytest.approx(xl["Out_E_out"], abs=1)
    assert w.irr_annual == pytest.approx(xl["Out_E_irr_a"], abs=1e-7)
    assert w.chance_of_loss == pytest.approx(xl["Out_chance_of_loss"])


def test_max_price_matches_within_interpolation(
    xl: dict[str, Any], inputs: DealInputs, scenarios: list[Scenario]
) -> None:
    exact = max_price(inputs, scenarios, xl["TargetIRR"], scale_costs=xl["ScaleCosts"] == 1)
    grid_low = xl["GridStart"]
    grid_high = xl["GridStart"] + 20 * xl["GridStep"]
    shown = xl["Out_max_price"]
    if shown == "Above grid":
        assert exact is not None
        assert exact > grid_high
    elif shown == "Below grid":
        assert exact is None or exact < grid_low
    else:
        assert exact is not None
        # Excel interpolates between grid prices; the gap is interpolation error only.
        assert exact == pytest.approx(shown, abs=2_000)


def test_waterfall_matches(
    xl: dict[str, Any], inputs: DealInputs, scenarios: list[Scenario]
) -> None:
    name = "approval" if xl["WFScenario"] == 1 else "refusal"
    deal = probability_weighted(inputs, scenarios).scenarios[name]
    terms = WaterfallTerms(
        gp_commitment=xl["GPCommit"],
        pref_rate=xl["PrefRate"],
        catch_up=xl["CatchUp"],
        carry=xl["Carry"],
    )
    wf = run_waterfall(deal.ledger["equity_in"], deal.ledger["equity_out"], terms, 12)
    assert wf.gp_promote == pytest.approx(xl["Out_wf_gp_promote"], abs=1)
    assert wf.lp_multiple == pytest.approx(xl["Out_wf_lp_multiple"], rel=1e-9)
    assert wf.lp_irr_annual == pytest.approx(xl["Out_wf_lp_irr"], abs=1e-7)
