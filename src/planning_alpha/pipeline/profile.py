"""Profile a planning snapshot for the Phase 0 data audit.

Writes, for the 4 Dublin councils:
- dublin_profile.csv / .md : rows, blanks, unit-count fill rate, outcomes, refusal share
- decision_review.csv      : every raw decision string (all councils) with its mapped outcome
- units_agreement.csv      : parsed vs council unit counts where the council filled the field
- units_handcheck.csv      : 200 Dublin rows with blank unit counts, for checking by hand
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import pandas as pd

from planning_alpha.pipeline.decisions import (
    Outcome,
    appeal_flag,
    classify_series,
    review_table,
)
from planning_alpha.pipeline.schemas import DUBLIN_COUNCILS
from planning_alpha.pipeline.units import best_units, units_series

KEY_FIELDS = (
    "Decision",
    "DecisionDate",
    "ReceivedDate",
    "NumResidentialUnits",
    "FloorArea",
    "AreaofSite",
    "AppealRefNumber",
    "ITMEasting",
    "DevelopmentDescription",
)
MIN_UNITS = 10


@dataclass(frozen=True)
class ProfileOutputs:
    profile_csv: Path
    profile_md: Path
    decision_review_csv: Path
    units_agreement_csv: Path
    units_handcheck_csv: Path


def enrich(df: pd.DataFrame) -> pd.DataFrame:
    """Add outcome, appeal outcome and best-available unit count."""
    out = df.copy()
    out["outcome"] = classify_series(out["Decision"])
    out["appeal_outcome"] = classify_series(out["AppealDecision"])
    units = best_units(out["NumResidentialUnits"], out["DevelopmentDescription"])
    out["units"] = units["units"]
    out["units_source"] = units["units_source"]
    return out


def council_profile(df: pd.DataFrame, min_units: int = MIN_UNITS) -> pd.DataFrame:
    rows = []
    for council, g in df.groupby("PlanningAuthority", sort=True):
        big = g[g["units"].fillna(0) >= min_units]
        final = big[
            big["outcome"].isin(
                [o.value for o in (Outcome.GRANTED, Outcome.REFUSED, Outcome.SPLIT)]
            )
        ]
        row: dict[str, object] = {
            "council": council,
            "rows": len(g),
            "received_from": g["ReceivedDate"].min(),
            "received_to": g["ReceivedDate"].max(),
            "units_field_filled_pct": round(
                100 * (g["NumResidentialUnits"].fillna(0) > 0).mean(), 1
            ),
            f"schemes_{min_units}plus": len(big),
            f"schemes_{min_units}plus_units_from_text": int(
                (big["units_source"] == "parsed").sum()
            ),
            "granted": int((big["outcome"] == Outcome.GRANTED.value).sum()),
            "refused": int((big["outcome"] == Outcome.REFUSED.value).sum()),
            "split": int((big["outcome"] == Outcome.SPLIT.value).sum()),
            "withdrawn_or_invalid": int(
                big["outcome"].isin([Outcome.WITHDRAWN.value, Outcome.INVALID.value]).sum()
            ),
            "unknown_decision": int((big["outcome"] == Outcome.UNKNOWN.value).sum()),
            "refusal_pct_of_final": round(
                100 * (final["outcome"] == Outcome.REFUSED.value).mean(), 1
            )
            if len(final)
            else None,
            "appealed": int(appeal_flag(big["AppealRefNumber"], big["appeal_outcome"]).sum()),
        }
        for f in KEY_FIELDS:
            row[f"blank_pct_{f}"] = round(100 * g[f].isna().mean(), 1)
        rows.append(row)
    return pd.DataFrame(rows)


def units_agreement(df: pd.DataFrame) -> pd.DataFrame:
    """Where a council filled NumResidentialUnits, how often does the text parser agree?"""
    filled = df[df["NumResidentialUnits"].fillna(0) > 0].copy()
    filled["parsed"] = units_series(filled["DevelopmentDescription"])
    filled["exact"] = filled["parsed"] == filled["NumResidentialUnits"]
    filled["within_10pct"] = (
        filled["parsed"] - filled["NumResidentialUnits"]
    ).abs() <= 0.1 * filled["NumResidentialUnits"]
    filled["band"] = pd.cut(
        filled["NumResidentialUnits"].astype("float64"),
        [0, 1, 9, 49, 99, 10_000],
        labels=["1", "2-9", "10-49", "50-99", "100+"],
    )
    return (
        filled.groupby(["PlanningAuthority", "band"], observed=True)
        .agg(
            rows=("exact", "size"),
            parsed_found_pct=("parsed", lambda s: round(100 * s.notna().mean(), 1)),
            exact_pct=("exact", lambda s: round(100 * s.fillna(False).mean(), 1)),
            within_10pct=("within_10pct", lambda s: round(100 * s.fillna(False).mean(), 1)),
        )
        .reset_index()
    )


def units_handcheck(df: pd.DataFrame, n: int = 200, seed: int = 7) -> pd.DataFrame:
    """Random Dublin rows where the council left units blank but the text mentions homes."""
    blank = df[
        (df["NumResidentialUnits"].fillna(0) <= 0)
        & df["PlanningAuthority"].isin(DUBLIN_COUNCILS)
        & df["DevelopmentDescription"].str.contains(
            r"(?i)house|dwelling|apartment|home|residential|duplex", na=False
        )
    ]
    sample = blank.sample(n=min(n, len(blank)), random_state=seed)
    out = sample[
        ["OBJECTID", "PlanningAuthority", "ApplicationNumber", "DevelopmentDescription"]
    ].copy()
    out["parsed_units"] = units_series(out["DevelopmentDescription"])
    out["true_units_by_hand"] = pd.NA
    return out


def _markdown(profile: pd.DataFrame, snapshot: str) -> str:
    cols = [
        "council",
        "rows",
        "units_field_filled_pct",
        f"schemes_{MIN_UNITS}plus",
        f"schemes_{MIN_UNITS}plus_units_from_text",
        "granted",
        "refused",
        "split",
        "refusal_pct_of_final",
        "unknown_decision",
        "appealed",
    ]
    header = "| " + " | ".join(cols) + " |"
    sep = "| " + " | ".join("---" for _ in cols) + " |"
    lines = [f"# Dublin data profile\n\nSnapshot: `{snapshot}`\n", header, sep]
    for _, r in profile[cols].iterrows():
        lines.append("| " + " | ".join("" if pd.isna(v) else str(v) for v in r) + " |")
    return "\n".join(lines) + "\n"


def run_profile(snapshot: Path, out_dir: Path) -> ProfileOutputs:
    df = pd.read_parquet(snapshot)
    out_dir.mkdir(parents=True, exist_ok=True)
    review = review_table(df)
    dublin = enrich(df[df["PlanningAuthority"].isin(DUBLIN_COUNCILS)])
    profile = council_profile(dublin)
    paths = ProfileOutputs(
        profile_csv=out_dir / "dublin_profile.csv",
        profile_md=out_dir / "dublin_profile.md",
        decision_review_csv=out_dir / "decision_review.csv",
        units_agreement_csv=out_dir / "units_agreement.csv",
        units_handcheck_csv=out_dir / "units_handcheck.csv",
    )
    profile.to_csv(paths.profile_csv, index=False)
    paths.profile_md.write_text(_markdown(profile, str(snapshot)), encoding="utf-8")
    review.to_csv(paths.decision_review_csv, index=False)
    units_agreement(df).to_csv(paths.units_agreement_csv, index=False)
    units_handcheck(dublin).to_csv(paths.units_handcheck_csv, index=False)
    return paths
