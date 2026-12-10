"""Read deal assumptions from an uploaded copy of the Excel deal engine (named input cells)."""

from __future__ import annotations

import contextlib
import io
from typing import Any

from openpyxl import load_workbook

from planning_alpha.engine.deal import DealInputs
from planning_alpha.engine.waterfall import WaterfallTerms

MAX_BYTES = 5 * 1024 * 1024
NEEDED = [
    "Price",
    "AcqCosts",
    "LoanToValue",
    "RateAnnual",
    "InterestPaid",
    "Hold",
    "PlanSpend",
    "SpendStart",
    "SpendEnd",
    "ConsCost",
    "ConsStart",
    "ConsMonths",
    "SellCost",
    "ProbApproval",
    "SaleApproval",
    "SaleRefusal",
]


class WorkbookError(ValueError):
    pass


def _named(wb: Any, name: str) -> Any:
    defined = wb.defined_names.get(name)
    if defined is None:
        raise WorkbookError(f"named cell '{name}' not found: is this the Planning Alpha workbook?")
    for sheet, ref in defined.destinations:
        return wb[sheet][ref.replace("$", "")].value
    raise WorkbookError(f"named cell '{name}' points nowhere")


def read_assumptions(data: bytes) -> dict[str, Any]:
    if len(data) > MAX_BYTES:
        raise WorkbookError("file is larger than 5 MB")
    try:
        wb = load_workbook(io.BytesIO(data), read_only=False, data_only=False)
    except Exception as exc:
        raise WorkbookError("not a readable .xlsx file") from exc
    v = {n: _named(wb, n) for n in NEEDED}
    for n, val in v.items():
        if not isinstance(val, int | float) or isinstance(val, bool):
            raise WorkbookError(f"'{n}' must be a number, found {val!r}")
    deal = DealInputs(
        price=v["Price"],
        acquisition_costs=v["AcqCosts"],
        ltv=v["LoanToValue"],
        interest_rate=v["RateAnnual"],
        interest_mode="paid" if int(v["InterestPaid"]) == 1 else "rolled",
        periods_per_year=12,
        hold_periods=int(v["Hold"]),
        planning_spend=v["PlanSpend"],
        planning_spend_start=int(v["SpendStart"]),
        planning_spend_end=int(v["SpendEnd"]),
        construction_cost=v["ConsCost"],
        construction_start=int(v["ConsStart"]),
        construction_periods=int(v["ConsMonths"]),
        selling_costs_pct=v["SellCost"],
    )
    terms = {}
    for key, name in [
        ("gp_commitment", "GPCommit"),
        ("pref_rate", "PrefRate"),
        ("catch_up", "CatchUp"),
        ("carry", "Carry"),
    ]:
        try:
            terms[key] = float(_named(wb, name))
        except (WorkbookError, TypeError, ValueError):
            continue
    target = None
    with contextlib.suppress(WorkbookError, TypeError, ValueError):
        target = float(_named(wb, "TargetIRR"))
    return {
        "deal": deal.model_dump(),
        "p_approval": float(v["ProbApproval"]),
        "value_approved": float(v["SaleApproval"]),
        "value_refused": float(v["SaleRefusal"]),
        "waterfall": WaterfallTerms(**terms).model_dump(),
        "target_irr": target,
    }
