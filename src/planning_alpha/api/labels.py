"""Words a finance reader sees. Every model feature and metric gets a plain-English name."""

from __future__ import annotations

from typing import Any

FEATURE_LABELS: dict[str, str] = {
    "log_units": "Scheme size (number of homes)",
    "is_apartment": "Apartments in the scheme",
    "is_house": "Houses in the scheme",
    "btr": "Build-to-rent",
    "student": "Student housing",
    "demolition": "Demolition involved",
    "protected": "Protected structure or conservation area",
    "mixed_use": "Shops, offices or creche included",
    "tall": "Six storeys or more",
    "flood_text": "Flood risk mentioned",
    "post_reform": "Filed after the June 2025 planning reform",
    "council_refusal_rate_3y": "Council's refusal rate, last 3 years",
    "local_refusal_rate_3y": "Refusal rate within 1 km, last 3 years",
    "log_local_decided_3y": "Number of nearby decisions, last 3 years",
    "site_prior_apps": "Earlier applications on the same site",
    "site_prior_refusal": "Earlier refusal on the same site",
    "source_shd": "Fast-track SHD scheme (decided by the Board)",
    "lrd": "Large-scale residential development (LRD)",
    "amend": "Amends an earlier permission",
    "retention": "Asks to keep work already built (retention)",
    "ext_duration": "Asks for more time on an existing permission",
    "change_use": "Change of use",
    "phase": "One phase of a bigger scheme",
    "care": "Nursing home or older people's housing",
    "storeys_max": "Tallest building (storeys)",
    "log_desc_len": "Length of the description",
    "log_density": "Homes per hectare",
    "fi_requested": "Council asked for further information",
    "flood_a": "In flood zone A (1 in 100 river, 1 in 200 sea)",
    "flood_b": "In flood zone A or B (1 in 1000)",
}

ZONE_WORDS: dict[str, str] = {
    "residential_new": "New housing",
    "residential_existing": "Existing housing",
    "reserve": "Strategic reserve",
    "centre_mixed": "Town centre or mixed use",
    "commercial": "Commercial or industrial",
    "community": "Community use",
    "green": "Open space or amenity",
    "rural": "Agricultural or rural",
    "infrastructure": "Transport or utilities",
    "other": "Other zoning",
}


def site_facts(site: Any) -> list[dict[str, str]]:
    """Map facts for a scheme, in words, for chips beside its description."""
    out: list[dict[str, str]] = []

    def text(key: str) -> str | None:
        v = site.get(key)
        return v if isinstance(v, str) and v else None

    group, code = text("zone_group"), text("zone_gzt")
    if group in ZONE_WORDS:
        out.append(
            {
                "label": f"Zoned: {ZONE_WORDS[group]}" + (f" ({code})" if code else ""),
                "detail": "Development plan zoning in force on the day it was lodged (MyPlan GZT).",
            }
        )
    flood = text("flood_zone")
    if flood == "A":
        out.append(
            {
                "label": "Flood zone A",
                "detail": "Inside the OPW 1-in-100-year river or "
                "1-in-200-year coastal flood extent. Community-scale map, not a survey.",
            }
        )
    elif flood == "B":
        out.append(
            {
                "label": "Flood zone B",
                "detail": "Inside the OPW 1-in-1000-year flood "
                "extent. Community-scale map, not a survey.",
            }
        )
    rzlt = site.get("on_rzlt")
    if isinstance(rzlt, int | float) and rzlt == 1:
        out.append(
            {
                "label": "On the 2026 RZLT map",
                "detail": "Zoned, serviced land liable "
                "to Residential Zoned Land Tax: 3% of market value a year while it sits idle.",
            }
        )
    return out


GLOSSARY: dict[str, str] = {
    "IRR": "Annual return on the equity, counting when each euro goes in and comes out.",
    "Multiple": "Cash back divided by cash in. 1.5x means every €1 came back as €1.50.",
    "Expected IRR": "IRR of the average cash flows across every simulated outcome.",
    "Chance of loss": "Share of outcomes where the equity gets back less than it put in.",
    "Max bid": "Highest land price that still meets the target IRR, given the planning odds.",
    "Approval odds": "Model's chance the scheme ends up granted, after any appeal.",
    "Live odds": "For schemes still waiting: odds updated once the council has asked for "
    "further information, which tells the model the council is engaging with the scheme.",
    "Decision timing": "Chance the final decision has arrived by each month after filing.",
    "Value of flexibility": "Extra value from being able to appeal or redesign after a "
    "refusal instead of selling straight away.",
    "LP / GP": "LP = outside investors. GP = the manager, who earns carry above the "
    "8% preferred return.",
    "P5 / P50 / P95": "Bad case / middle case / good case: 5%, 50% and 95% of outcomes are "
    "at or below these returns.",
}


def pct(v: float | None, digits: int = 1) -> str:
    return "n/a" if v is None else f"{v * 100:.{digits}f}%"


def eur(v: float | None) -> str:
    if v is None:
        return "n/a"
    sign = "−" if v < 0 else ""
    if abs(v) >= 1e6:
        return f"{sign}€{abs(v) / 1e6:,.2f}m"
    return f"{sign}€{abs(v):,.0f}"


def mult(v: float | None) -> str:
    return "n/a" if v is None else f"{v:.2f}x"
