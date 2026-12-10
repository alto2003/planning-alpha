"""The corrected illustrative deal from the brief, used by the CLI, tests and Excel tie-out.

All numbers are made up to show the method. They are not Irish transaction data.
"""

from __future__ import annotations

from planning_alpha.engine.deal import DealInputs, Scenario

QUARTERLY = DealInputs(
    price=8_000_000,
    acquisition_costs=500_000,
    ltv=0.60,
    interest_rate=0.065,
    interest_mode="paid",
    periods_per_year=4,
    hold_periods=10,
    planning_spend=1_000_000,
    planning_spend_start=1,
    planning_spend_end=4,
)

# Same deal on monthly periods: the form the Excel model uses.
MONTHLY = QUARTERLY.model_copy(
    update={"periods_per_year": 12, "hold_periods": 30, "planning_spend_end": 12}
)

SCENARIOS = (
    Scenario(name="approval", probability=0.55, sale_price=15_000_000),
    Scenario(name="refusal", probability=0.45, sale_price=7_500_000),
)
