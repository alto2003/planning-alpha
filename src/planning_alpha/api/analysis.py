"""The underwriting answer in one place, shared by the API, the web page and the IC memo."""

from __future__ import annotations

from typing import Any

import numpy as np
import pandas as pd
from pydantic import BaseModel, Field, model_validator

from planning_alpha.api.labels import FEATURE_LABELS, eur, mult, pct, site_facts
from planning_alpha.api.state import AppState
from planning_alpha.engine.deal import (
    DealInputs,
    Scenario,
    max_price,
    probability_weighted,
    run_deal,
)
from planning_alpha.engine.irr import irr_or_total_loss
from planning_alpha.engine.simulate import (
    OptionTerms,
    SimInputs,
    conditional_cdf,
    max_price_simulated,
    run,
)
from planning_alpha.engine.waterfall import WaterfallTerms, run_waterfall
from planning_alpha.examples import MONTHLY


class DealRequest(BaseModel):
    deal: DealInputs = Field(default_factory=lambda: MONTHLY.model_copy())
    site_id: str | None = Field(default=None, max_length=200)
    council: str | None = Field(default=None, max_length=100)
    p_approval: float | None = Field(
        default=None, ge=0, le=1, description="Leave empty to use the model's odds"
    )
    value_approved: float = Field(default=15_000_000, gt=0, le=5e9)
    value_refused: float = Field(default=7_500_000, ge=0, le=5e9)
    target_irr: float = Field(default=0.15, ge=0, le=1)
    waterfall: WaterfallTerms = Field(default_factory=WaterfallTerms)
    exit_vol: float = Field(default=0.15, ge=0, le=1)
    paths: int = Field(default=5_000, ge=500, le=20_000)
    seed: int = Field(default=42, ge=0, le=2**31)
    options: OptionTerms = Field(default_factory=OptionTerms)
    auto_sale_month: bool = Field(
        default=True,
        description="Sell at lodging + expected decision + months to sell, instead of the "
        "fixed hold in the deal terms",
    )
    size_to_site: bool = Field(
        default=False,
        description="Replace the money terms with ones sized to the chosen site's homes "
        "(see size_terms); the sized terms come back in the answer",
    )

    @model_validator(mode="after")
    def _monthly(self) -> DealRequest:
        if self.deal.periods_per_year != 12:
            raise ValueError("the app works in months: set periods_per_year to 12")
        if self.deal.price > 5e9:
            raise ValueError("price above €5bn: check the units")
        return self


# ------------------------------------------------------------------ sizing a deal to a site
# Site value with planning, per home. SCSI, The Real Cost of New Housing Delivery 2023: land
# and acquisition are about 13% of the cost of delivering a home, which is EUR 461k in the
# Greater Dublin Area and EUR 354k in the North-West, so about EUR 60k and EUR 46k a home.
# Its 2025 apartment report puts site cost at up to EUR 65k a unit, in the same range.
GDA_COUNCILS = frozenset(
    {
        "Dublin City Council",
        "Dun Laoghaire Rathdown County Council",
        "Fingal County Council",
        "South Dublin County Council",
        "Kildare County Council",
        "Meath County Council",
        "Wicklow County Council",
    }
)
SITE_VALUE_PER_HOME = {"Greater Dublin Area": 60_000.0, "Rest of Ireland": 46_000.0}
SIZING_SOURCE = (
    "SCSI, The Real Cost of New Housing Delivery 2023: land is about 13% of the cost of a "
    "new home (EUR 461k in the Greater Dublin Area, EUR 354k in the North-West)."
)
# Appeal and redesign costs scale too, but never below these (fees and reports still cost).
OPTION_COST_FLOOR = {"appeal_cost": 25_000.0, "redesign_cost": 50_000.0}


def size_terms(req: DealRequest, units: int, council: str) -> tuple[DealRequest, dict[str, Any]]:
    """The default deal scaled to a site: value with planning = homes x site value per home,
    and every other money term (price, fees, planning spend, value if refused, appeal and
    redesign costs) keeps its ratio to that value in the default deal. Loan terms, timing,
    target return and odds stay as the user set them, and so do construction costs."""
    region = "Greater Dublin Area" if council in GDA_COUNCILS else "Rest of Ireland"
    per_home = SITE_VALUE_PER_HOME[region]
    base = DealRequest()
    value = float(units) * per_home
    k = value / base.value_approved

    def money(v: float) -> float:
        return float(max(1_000.0, round(v * k, -3)))

    deal = req.deal.model_copy(
        update={
            "price": money(base.deal.price),
            "acquisition_costs": money(base.deal.acquisition_costs),
            "planning_spend": money(base.deal.planning_spend),
        }
    )
    options = req.options.model_copy(
        update={
            key: max(floor, round(getattr(base.options, key) * k, -3))
            for key, floor in OPTION_COST_FLOOR.items()
        }
    )
    sized = req.model_copy(
        update={
            "deal": deal,
            "options": options,
            "value_approved": money(base.value_approved),
            "value_refused": money(base.value_refused),
            "size_to_site": False,
        }
    )
    info = {
        "units": int(units),
        "region": region,
        "value_per_home": per_home,
        "source": SIZING_SOURCE,
        "deal": {k_: getattr(deal, k_) for k_ in ("price", "acquisition_costs", "planning_spend")},
        "value_approved": sized.value_approved,
        "value_refused": sized.value_refused,
        "options": {key: getattr(options, key) for key in OPTION_COST_FLOOR},
    }
    return sized, info


def resolve_request(state: AppState, req: DealRequest) -> tuple[DealRequest, dict[str, Any] | None]:
    """The request every calculation should use: sized to the site when it asks to be."""
    if not (req.size_to_site and req.site_id):
        return req, None
    site = state.site(req.site_id)
    if site is None:
        raise KeyError(req.site_id)
    return size_terms(req, int(site["units"]), str(site["council"]))


class UnknownCouncilError(KeyError):
    """A council name that is not in the data: never price it on made-up odds."""


def _site_block(state: AppState, req: DealRequest) -> dict[str, Any]:
    if req.site_id:
        site = state.site(req.site_id)
        if site is None:
            raise KeyError(req.site_id)
        cdf = state.decision_cdf(req.site_id)
        lodged = site["final_outcome"] == "pending"
        if lodged:
            snapshot = pd.Timestamp(state.manifest["snapshot"])
            waited = (snapshot - pd.Timestamp(site["received"])).days / 30.4375
            cdf = conditional_cdf(cdf, waited)
        drivers = state.driver_cache.get(req.site_id)
        if drivers is None:
            row = state.features.loc[[req.site_id]]
            drivers = [
                {**d, "label": FEATURE_LABELS.get(d["feature"], d["feature"])}
                for d in state.odds_model(req.site_id).explain(row, top=5)
            ]
            if len(state.driver_cache) > 20_000:
                state.driver_cache.clear()
            state.driver_cache[req.site_id] = drivers
        model_p = float(site["p_approval"])
        info: dict[str, Any] = {
            "app_id": req.site_id,
            "council": site["council"],
            "description": str(site["description"])[:400],
            "units": int(site["units"]),
            "received": str(pd.Timestamp(site["received"]).date()),
            "status": site["final_outcome"],
            "already_lodged": bool(lodged),
            "drivers": drivers,
            "odds_basis": str(site.get("odds_basis", "filing")),
            "site_facts": site_facts(site),
            "p_filing": round(float(site.get("p_filing", site["p_approval"])), 4),
        }
    else:
        if req.council and not (state.scores["council"] == req.council).any():
            raise UnknownCouncilError(req.council)
        cdf = state.council_cdf(req.council)
        rows = (
            state.scores
            if not req.council
            else state.scores[state.scores["council"] == req.council]
        )
        model_p = float(rows["p_approval"].mean()) if len(rows) else 0.6
        info = {
            "app_id": None,
            "council": req.council or "All councils",
            "drivers": [],
            "already_lodged": False,
        }
    p = req.p_approval if req.p_approval is not None else model_p
    arr = np.asarray(cdf)
    median = int((arr >= 0.5).argmax()) if arr[-1] >= 0.5 else None
    info.update(
        {
            "p_approval": round(p, 4),
            "p_approval_model": round(model_p, 4),
            "odds_source": "your input" if req.p_approval is not None else "model",
            "decision_cdf": [round(float(v), 4) for v in cdf],
            "p_decided_12m": round(float(arr[min(12, len(arr) - 1)]), 4),
            "p_decided_24m": round(float(arr[min(24, len(arr) - 1)]), 4),
            "median_decision_months": median,
        }
    )
    return info


def expected_decision_months(cdf: list[float]) -> float:
    """Average months to a final decision from the curve (capped at its last month)."""
    arr = np.asarray(cdf, dtype=float)
    return float(np.sum(1.0 - arr[:-1]))


def effective_deal(req: DealRequest, planning: dict[str, Any]) -> DealInputs:
    """The deal as underwritten: with auto sale month, the sale follows the planning
    decision so the fixed plan and the simulation tell the same story."""
    if not req.auto_sale_month:
        return req.deal
    d = req.deal
    filing = 0 if planning["already_lodged"] else d.planning_spend_end
    hold = filing + round(expected_decision_months(planning["decision_cdf"]))
    hold += req.options.sale_lag_months
    floor = max(
        1,
        d.planning_spend_end if d.planning_spend > 0 else 1,
        d.construction_start + d.construction_periods - 1 if d.construction_periods else 1,
    )
    return d.model_copy(update={"hold_periods": int(max(hold, floor))})


def _case(result: Any) -> dict[str, Any]:
    return {
        "equity_in": round(result.equity_in, 0),
        "equity_out": round(result.equity_out, 0),
        "profit": round(result.equity_out - result.equity_in, 0),
        "multiple": round(result.multiple, 4),
        "irr": _round(_irr(result)),
    }


def underwrite(state: AppState, req: DealRequest) -> dict[str, Any]:
    req, sizing = resolve_request(state, req)
    planning = _site_block(state, req)
    deal = effective_deal(req, planning)
    p = planning["p_approval"]
    scenarios = [
        Scenario(name="approval", probability=p, sale_price=req.value_approved),
        Scenario(name="refusal", probability=1 - p, sale_price=req.value_refused),
    ]
    approved = run_deal(deal, req.value_approved)
    refused = run_deal(deal, req.value_refused)
    weighted = probability_weighted(deal, scenarios)
    bid = max_price(deal, scenarios, req.target_irr, tol=1_000)
    wf = run_waterfall(
        approved.ledger["equity_in"], approved.ledger["equity_out"], req.waterfall, 12
    )
    delays = {f"{m}m": _round(_irr(run_deal(deal.delayed(m), req.value_approved))) for m in (6, 12)}
    out: dict[str, Any] = {
        "planning": planning,
        "deal": {
            "price": deal.price,
            "total_cost": round(deal.total_cost, 0),
            "debt": round(deal.debt, 0),
            "loan_to_cost": round(deal.ltc, 4),
            "hold_months": deal.hold_periods,
            "auto_sale_month": req.auto_sale_month,
            "expected_decision_months": round(
                expected_decision_months(planning["decision_cdf"]), 1
            ),
        },
        "cases": {
            "approval": _case(approved),
            "refusal": _case(refused),
            "weighted": {
                **_case(weighted),
                "chance_of_loss": round(weighted.chance_of_loss, 4),
            },
        },
        "approval_irr_if_delayed": delays,
        "max_bid": None if bid is None else round(bid, -3),
        "target_irr": req.target_irr,
        "lp_gp_if_approved": {
            "lp_irr": _round(wf.lp_irr_annual),
            "lp_multiple": round(wf.lp_multiple, 4),
            "gp_promote": round(wf.gp_promote, 0),
        },
    }
    out["effective_deal"] = deal.model_dump()
    out["values"] = {"approved": req.value_approved, "refused": req.value_refused}
    out["sizing"] = sizing
    out["headline"] = _headline(out)
    return out


def simulate_deal(state: AppState, req: DealRequest, with_bid: bool = True) -> dict[str, Any]:
    req, sizing = resolve_request(state, req)
    base = underwrite(state, req)
    base["sizing"] = sizing
    planning = base["planning"]
    si = SimInputs(
        deal=req.deal,
        p_approval=planning["p_approval"],
        decision_cdf=planning["decision_cdf"],
        value_approved=req.value_approved,
        value_refused=req.value_refused,
        exit_vol=req.exit_vol,
        paths=req.paths,
        seed=req.seed,
        options=req.options,
        hurdle=req.target_irr,
        filing_month=0 if planning["already_lodged"] else None,
    )
    sim = run(si, req.waterfall)
    if with_bid:
        fast = si.model_copy(update={"paths": min(req.paths, 3_000)})
        bid = max_price_simulated(fast, req.target_irr, tol=10_000)
        sim["max_bid"] = None if bid is None else round(bid, -3)
    base["simulation"] = sim
    base["headline"] = _headline(base)
    return base


def _irr(result: Any) -> float | None:
    """IRR of a deal or weighted result, -100% when it loses everything."""
    cf = result.expected_cf if hasattr(result, "expected_cf") else result.equity_cf
    return irr_or_total_loss(cf, result.periods_per_year)


def _round(v: float | None) -> float | None:
    return None if v is None else round(v, 4)


def _headline(out: dict[str, Any]) -> list[str]:
    pl, cases = out["planning"], out["cases"]
    lines = [
        f"Approval odds {pct(pl['p_approval'], 0)} ({pl['odds_source']}); "
        f"{pct(pl['p_decided_12m'], 0)} chance of a final decision within 12 months.",
        f"If approved: {mult(cases['approval']['multiple'])}, IRR {pct(cases['approval']['irr'])}."
        f" If refused: {mult(cases['refusal']['multiple'])}, "
        f"IRR {pct(cases['refusal']['irr'])}.",
        f"Odds-weighted: {mult(cases['weighted']['multiple'])}, "
        f"IRR {pct(cases['weighted']['irr'])}.",
    ]
    if out["max_bid"] is None:
        lines.append(f"No price meets the {pct(out['target_irr'], 0)} target at these odds.")
    else:
        verdict = "below" if out["max_bid"] < out["deal"]["price"] else "above"
        lines.append(
            f"Max bid for {pct(out['target_irr'], 0)}: {eur(out['max_bid'])}, "
            f"{verdict} the {eur(out['deal']['price'])} asking price."
        )
    sim = out.get("simulation")
    if sim:
        mults = sim["multiple_percentiles"]
        lines.append(
            f"Across {sim['paths']:,} simulated outcomes: expected IRR "
            f"{pct(sim['expected_irr'])}; multiple {mult(mults['p5'])} in a bad case (P5), "
            f"{mult(mults['p50'])} in the middle, {mult(mults['p95'])} in a good case (P95); "
            f"chance of loss {pct(sim['chance_of_loss'], 0)}."
        )
        lines.append(
            f"The simulation sells soon after the decision, on average at month "
            f"{sim['mean_sale_month']:.0f} (fixed plan: month {out['deal']['hold_months']}), "
            f"so its annual IRRs differ from the fixed view."
        )
        if sim["value_of_flexibility_eur"] > 0:
            lines.append(
                f"Being able to appeal or redesign after a refusal is worth "
                f"{eur(sim['value_of_flexibility_eur'])} today."
            )
    return lines
