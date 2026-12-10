"""Finance engine: deal cash flows, returns, LP/GP waterfall and reverse underwriting.

Every function here is pure (inputs in, numbers out) so it can be tested against the Excel
model in excel/ to the euro.
"""

from planning_alpha.engine.deal import (
    DealInputs,
    DealResult,
    Scenario,
    WeightedResult,
    max_price,
    probability_weighted,
    run_deal,
)
from planning_alpha.engine.irr import IRRResult, annualise, irr, npv, xirr
from planning_alpha.engine.waterfall import WaterfallResult, WaterfallTerms, run_waterfall

__all__ = [
    "DealInputs",
    "DealResult",
    "IRRResult",
    "Scenario",
    "WaterfallResult",
    "WaterfallTerms",
    "WeightedResult",
    "annualise",
    "irr",
    "max_price",
    "npv",
    "probability_weighted",
    "run_deal",
    "run_waterfall",
    "xirr",
]
