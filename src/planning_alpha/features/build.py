"""Phase 2: turn raw snapshots into one row per residential scheme, ready for modelling.

Rules that keep the models honest:
- Features only use what was known on the day the application was filed. Precedent features
  (local and council refusal rates, site history) count decisions made BEFORE the filing date.
- Withdrawn and invalid applications are outcomes of their own, never refusals.
- The appeal decision, when there is one, is the final outcome; the council's stands otherwise.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
from scipy.spatial import cKDTree

from planning_alpha.pipeline.decisions import (
    Outcome,
    appeal_flag,
    classify,
    classify_series,
    permission_kind,
)
from planning_alpha.pipeline.geo import geo_features
from planning_alpha.pipeline.units import best_units, units_series

REFORM_DATE = pd.Timestamp("2025-06-18", tz="UTC")  # An Coimisiún Pleanála established
DAYS_PER_MONTH = 30.4375
LOCAL_RADIUS_M = 1_000.0
SITE_RADIUS_M = 25.0
LOOKBACK = pd.Timedelta(3 * 365, unit="D")
# No decision on record three years after lodging: almost always a gap in the council's
# records, not a scheme still in the system. Such rows are "unrecorded": they are not counted
# as waiting, and the timing model leaves them out instead of treating them as decades-long waits.
STALE_AFTER = pd.Timedelta(3 * 365, unit="D")
PRIOR_WEIGHT = 10.0  # shrinks thin local rates toward the council rate

FINAL = {Outcome.GRANTED.value, Outcome.REFUSED.value, Outcome.SPLIT.value}

TEXT_FLAGS = {
    "is_apartment": r"apartment|duplex",
    "is_house": r"\bhouses?\b|dwelling|townhouse",
    "btr": r"build[- ]to[- ]rent|\bBTR\b",
    "student": r"student",
    "demolition": r"demoli",
    "protected": r"protected structure|\bRPS\b|architectural conservation",
    "mixed_use": r"retail|commercial|office|creche|cafe|restaurant",
    "tall": r"\b(?:[6-9]|[1-4]\d)\s*(?:no\.?\s*)?(?:-|\s)?storey",
    "flood_text": r"flood",
    # Added after the first real-data build (Dec 2026): each lifted held-out accuracy.
    "lrd": r"large[- ]scale residential|\bLRD\b",
    "amend": r"amend|alteration|modif|revis",
    "retention": r"retention|to retain",
    "ext_duration": r"extension of (?:the )?duration|extend the (?:appropriate|life)",
    "change_use": r"change of use",
    "phase": r"\bphase\b",
    "care": r"nursing|care home|assisted living|older person",
}
STOREYS = r"(\d{1,2})\s*(?:no\.?\s*)?(?:-|\s)?(?:storey|story|stories|floor)"

APPROVAL_FEATURES_NUM = [
    "log_units",
    "is_apartment",
    "is_house",
    "btr",
    "student",
    "demolition",
    "protected",
    "mixed_use",
    "tall",
    "flood_text",
    "post_reform",
    "council_refusal_rate_3y",
    "local_refusal_rate_3y",
    "log_local_decided_3y",
    "site_prior_apps",
    "site_prior_refusal",
    "source_shd",
    "lrd",
    "amend",
    "retention",
    "ext_duration",
    "change_use",
    "phase",
    "care",
    "storeys_max",
    "log_desc_len",
    "log_density",
    # From the map layers (pipeline/geo.py); blank when the layers are missing.
    "flood_a",
    "flood_b",
]
APPROVAL_FEATURES_CAT = ["council", "zone_group"]


@dataclass(frozen=True)
class FeatureBuild:
    table: pd.DataFrame
    card: dict[str, Any]


# The register uses several names for some councils (old areas, hyphens, merged authorities).
COUNCIL_ALIASES = {
    "Dublin City Council North": "Dublin City Council",
    "Dublin City Council South": "Dublin City Council",
    "Dun Laoghaire-Rathdown County Council": "Dun Laoghaire Rathdown County Council",
    "Dún Laoghaire-Rathdown County Council": "Dun Laoghaire Rathdown County Council",
    "Limerick County Council": "Limerick City and County Council",
    "Limerick City Council": "Limerick City and County Council",
    "Waterford County Council": "Waterford City and County Council",
    "Waterford City Council": "Waterford City and County Council",
    "North Tipperary County Council": "Tipperary County Council",
    "South Tipperary County Council": "Tipperary County Council",
}


def canonical_council(names: pd.Series) -> pd.Series:
    clean = names.astype("string").str.strip()
    return clean.replace(COUNCIL_ALIASES).astype(str)


def _coord(df: pd.DataFrame, attr: str, geom: str) -> pd.Series:
    """Attribute coordinate when filled, else the point geometry (both ITM metres)."""
    a = pd.to_numeric(df[attr], errors="coerce").astype("float64") if attr in df else None
    g = pd.to_numeric(df[geom], errors="coerce").astype("float64") if geom in df else None
    if a is None and g is None:
        return pd.Series(np.nan, index=df.index)
    if a is None:
        out = g
    elif g is None:
        out = a
    else:
        out = a.where(a.notna() & (a > 0), g)
    assert out is not None
    return out.where(out > 0)


def _planning_rows(df: pd.DataFrame) -> pd.DataFrame:
    units = best_units(df["NumResidentialUnits"], df["DevelopmentDescription"])
    council_outcome = classify_series(df["Decision"])
    appeal_outcome = classify_series(df["AppealDecision"])
    return pd.DataFrame(
        {
            "app_id": (
                df["PlanningAuthority"].astype(str) + "/" + df["ApplicationNumber"].astype(str)
            ),
            "source": "council",
            "council": canonical_council(df["PlanningAuthority"]),
            "description": df["DevelopmentDescription"].astype("string"),
            "x": _coord(df, "ITMEasting", "itm_x"),
            "y": _coord(df, "ITMNorthing", "itm_y"),
            "units": units["units"],
            "units_source": units["units_source"],
            "site_area": df["AreaofSite"].astype("float64"),
            "received": df["ReceivedDate"],
            "council_outcome": council_outcome,
            "council_decision_date": df["DecisionDate"],
            "withdrawn_date": df["WithdrawnDate"],
            "appealed": appeal_flag(df["AppealRefNumber"], appeal_outcome),
            "appeal_outcome": appeal_outcome,
            "appeal_decision_date": df["AppealDecisionDate"],
            "fi_requested": df["FIRequestDate"].notna(),
            "permission_kind": df["Decision"].map(permission_kind).astype("string"),
        }
    )


def _shd_rows(df: pd.DataFrame) -> pd.DataFrame:
    outcome = df["DECISION"].map(lambda s: classify(s).value).astype("string")
    return pd.DataFrame(
        {
            "app_id": "SHD/" + df["ABPCASEID"].astype(str),
            "source": "shd",
            "council": canonical_council(df["PLANINGATY"]),
            "description": df["DEVDESC"].astype("string"),
            "x": df["itm_x"].astype("float64"),
            "y": df["itm_y"].astype("float64"),
            "units": units_series(df["DEVDESC"]),
            "units_source": "parsed",
            "site_area": np.nan,
            "received": df["LODGEDON"],
            # SHD cases were decided by the Board directly: no council stage, no appeal.
            "council_outcome": outcome,
            "council_decision_date": df["DECIDED_ON"],
            "withdrawn_date": pd.Series(pd.NaT, index=df.index, dtype="datetime64[ms, UTC]"),
            "appealed": False,
            "appeal_outcome": Outcome.NONE.value,
            "appeal_decision_date": pd.Series(pd.NaT, index=df.index, dtype="datetime64[ms, UTC]"),
            "fi_requested": False,
            "permission_kind": "full",
        }
    )


# Which record to keep when a feed lists the same application more than once (it happens
# for sites drawn as several parts): a decided outcome beats "waiting", which beats "no
# decision on record"; then the most recent decision; then the first listed.
_OUTCOME_RANK = {"pending": 1, "unrecorded": 2}


def one_row_per_application(rows: pd.DataFrame) -> pd.DataFrame:
    """Drop repeated app_ids, keeping the most informative record for each."""
    if not rows["app_id"].duplicated().any():
        return rows
    order = rows.assign(
        _rank=rows["final_outcome"].map(_OUTCOME_RANK).fillna(0),
        _decided=pd.to_datetime(
            rows.get("council_decision_date", pd.NaT),
            utc=True,
        ),
        _pos=np.arange(len(rows)),
    ).sort_values(["_rank", "_decided", "_pos"], ascending=[True, False, True])
    kept = order.drop_duplicates("app_id", keep="first").sort_values("_pos")
    return rows.loc[kept.index]


def _final_outcome(rows: pd.DataFrame) -> pd.DataFrame:
    appeal_final = rows["appealed"] & rows["appeal_outcome"].isin(FINAL)
    council_final = rows["council_outcome"].isin(FINAL)
    out = np.where(
        appeal_final,
        rows["appeal_outcome"],
        np.where(
            council_final,
            rows["council_outcome"],
            np.where(
                rows["council_outcome"].isin(["withdrawn", "invalid"]),
                rows["council_outcome"],
                "pending",
            ),
        ),
    )
    # A council decision under appeal is not final until the appeal is decided.
    under_appeal = (
        rows["appealed"]
        & ~rows["appeal_outcome"].isin(FINAL)
        & ~rows["appeal_outcome"].isin([Outcome.APPEAL_WITHDRAWN.value, Outcome.WITHDRAWN.value])
    )
    out = np.where(under_appeal & council_final, "pending", out)
    date = rows["appeal_decision_date"].where(appeal_final, rows["council_decision_date"])
    rows = rows.assign(
        final_outcome=pd.array(out, dtype="string"),
        final_decision_date=date.where(pd.Series(out, index=rows.index).isin(list(FINAL))),
    )
    rows["approved"] = (
        rows["final_outcome"].map({"granted": 1.0, "split": 1.0, "refused": 0.0}).astype("float64")
    )
    return rows


def _text_flags(rows: pd.DataFrame) -> pd.DataFrame:
    text = rows["description"].fillna("")
    for name, pattern in TEXT_FLAGS.items():
        rows[name] = text.str.contains(pattern, case=False, regex=True).astype(int)
    return description_facts(rows)


def description_facts(rows: pd.DataFrame) -> pd.DataFrame:
    """Numbers read from the description and site area: tallest storey count mentioned,
    description length (bigger, more complex schemes say more) and homes per hectare."""
    text = rows["description"].fillna("").astype(str)
    found = text.str.findall(STOREYS, flags=re.IGNORECASE)
    rows["storeys_max"] = found.map(
        lambda xs: max((int(x) for x in xs if int(x) < 60), default=np.nan)
    ).astype("float64")
    rows["log_desc_len"] = np.log1p(text.str.len()).astype("float64")
    area = pd.to_numeric(rows.get("site_area"), errors="coerce")
    if area is None:
        area = pd.Series(np.nan, index=rows.index)
    density = (rows["units"] / area.where(area > 0.01)).clip(upper=2000)
    rows["log_density"] = np.log1p(density).astype("float64")
    return rows


def _days(s: pd.Series) -> np.ndarray:
    """Timestamps as float days since 1970 (NaN for missing): fast, NaN-safe comparisons."""
    epoch = pd.Timestamp("1970-01-01", tz="UTC")
    return np.asarray(
        (pd.to_datetime(s, utc=True) - epoch).dt.total_seconds() / 86400.0, dtype=float
    )


def _history(rows: pd.DataFrame) -> pd.DataFrame:
    """Precedent features using only decisions made before each filing date."""
    rows = rows.sort_values("received").reset_index(drop=True)
    n = len(rows)
    xy = rows[["x", "y"]].to_numpy()
    has_xy = ~np.isnan(xy).any(axis=1)
    # Rows without a location get their own far-away spot, so they never neighbour each other.
    far = np.column_stack([1e12 + np.arange(n) * 1e7, np.full(n, 1e12)])
    xy_q = np.where(has_xy[:, None], xy, far)
    tree = cKDTree(xy_q)
    received = _days(rows["received"])
    decided = _days(rows["final_decision_date"])  # NaN when not decided
    refused = (rows["final_outcome"] == "refused").to_numpy()
    final = rows["final_outcome"].isin(list(FINAL)).to_numpy()
    council = rows["council"].to_numpy()
    lookback = LOOKBACK.days

    # Council-level rate: decided in [t - 3y, t) in the same council.
    council_rate = np.full(n, np.nan)
    global_rate = np.full(n, np.nan)
    for i in range(n):
        t = received[i]
        window = final & (decided < t) & (decided >= t - lookback)
        if window.any():
            global_rate[i] = refused[window].mean()
        same = window & (council == council[i])
        k = same.sum()
        prior = global_rate[i] if not np.isnan(global_rate[i]) else 0.25
        council_rate[i] = (refused[same].sum() + PRIOR_WEIGHT * prior) / (k + PRIOR_WEIGHT)

    local_rate = np.full(n, np.nan)
    local_count = np.zeros(n)
    site_apps = np.zeros(n)
    site_refusal = np.zeros(n)
    neighbours = tree.query_ball_point(xy_q, r=LOCAL_RADIUS_M)
    for i in range(n):
        t = received[i]
        if not has_xy[i]:
            local_rate[i] = council_rate[i]
            continue
        nb = np.asarray([j for j in neighbours[i] if j != i], dtype=int)
        if nb.size:
            ok = final[nb] & (decided[nb] < t) & (decided[nb] >= t - lookback)
            k = ok.sum()
            local_count[i] = k
            local_rate[i] = (refused[nb][ok].sum() + PRIOR_WEIGHT * council_rate[i]) / (
                k + PRIOR_WEIGHT
            )
            d = np.hypot(xy[nb, 0] - xy[i, 0], xy[nb, 1] - xy[i, 1])
            near = nb[d <= SITE_RADIUS_M]
            site_apps[i] = (received[near] < t).sum()
            site_refusal[i] = float((refused[near] & final[near] & (decided[near] < t)).any())
        else:
            local_rate[i] = council_rate[i]
    rows["council_refusal_rate_3y"] = council_rate
    rows["local_refusal_rate_3y"] = local_rate
    rows["local_decided_3y"] = local_count
    rows["log_local_decided_3y"] = np.log1p(local_count)
    rows["site_prior_apps"] = site_apps
    rows["site_prior_refusal"] = site_refusal
    return rows


def _timing(rows: pd.DataFrame, snapshot: pd.Timestamp) -> pd.DataFrame:
    decided = rows["final_outcome"].isin(list(FINAL))
    pending = rows["final_outcome"] == "pending"
    withdrawn = (rows["final_outcome"] == "withdrawn") & rows["withdrawn_date"].notna()
    # Decided: clock stops at the final decision. Pending: censored at the snapshot.
    # Withdrawn: censored when withdrawn. Invalid, unrecorded, or withdrawn with no date:
    # left out (NaN).
    end = pd.Series(pd.NaT, index=rows.index, dtype="datetime64[ms, UTC]")
    end = end.mask(decided, rows["final_decision_date"])
    end = end.mask(withdrawn, rows["withdrawn_date"])
    end = end.mask(pending, snapshot)
    months = (end - rows["received"]).dt.total_seconds() / 86400 / DAYS_PER_MONTH
    rows["duration_months"] = months.clip(lower=0.03)
    rows["event"] = decided.astype(int)
    return rows


def build_features(
    planning: pd.DataFrame,
    shd: pd.DataFrame | None = None,
    snapshot: pd.Timestamp | None = None,
    min_units: int = 10,
    councils: list[str] | None = None,
    label: str = "real",
    geo_root: Path | None = None,
) -> FeatureBuild:
    snapshot = snapshot if snapshot is not None else pd.Timestamp.now(tz="UTC").floor("D")
    parts = [_planning_rows(planning)]
    if shd is not None and len(shd):
        parts.append(_shd_rows(shd))
    rows = pd.concat(parts, ignore_index=True)
    rows = rows[rows["units"].fillna(0) >= min_units]
    rows = rows[~rows["description"].fillna("").str.contains("student", case=False)]
    rows = rows[rows["received"].notna()]
    rows = _final_outcome(rows.reset_index(drop=True))
    stale = (rows["final_outcome"] == "pending") & (rows["received"] < snapshot - STALE_AFTER)
    rows.loc[stale, "final_outcome"] = "unrecorded"
    rows = one_row_per_application(rows).reset_index(drop=True)
    rows = _text_flags(rows)
    rows["post_reform"] = (rows["received"] >= REFORM_DATE).astype(int)
    rows["source_shd"] = (rows["source"] == "shd").astype(int)
    rows["log_units"] = np.log(rows["units"].astype("float64"))
    rows["year"] = rows["received"].dt.year
    rows = _history(rows)
    rows = _timing(rows, snapshot)
    if councils:
        rows = rows[rows["council"].isin(councils)]
    rows = rows.sort_values("received").reset_index(drop=True)
    geo, geo_card = geo_features(rows, geo_root)
    rows = pd.concat([rows, geo], axis=1)
    card = data_card(rows, snapshot, label)
    card["map_layers"] = geo_card
    return FeatureBuild(rows, card)


def data_card(rows: pd.DataFrame, snapshot: pd.Timestamp, label: str) -> dict[str, Any]:
    by_outcome = rows.groupby(["council", "final_outcome"]).size().unstack(fill_value=0)
    return {
        "data": label,
        "snapshot": snapshot.isoformat(),
        "rows": len(rows),
        "received_from": str(rows["received"].min().date()) if len(rows) else None,
        "received_to": str(rows["received"].max().date()) if len(rows) else None,
        "labelled_for_approval": int(rows["approved"].notna().sum()),
        "approval_rate": round(float(rows["approved"].mean()), 4) if len(rows) else None,
        "by_council_outcome": {
            c: {k: int(v) for k, v in r.items()} for c, r in by_outcome.iterrows()
        },
        "by_year": {int(k): int(v) for k, v in rows.groupby("year").size().items()},
        "units_from_text_share": round(float((rows["units_source"] == "parsed").mean()), 4)
        if len(rows)
        else None,
        "post_reform_rows": int(rows["post_reform"].sum()),
        "waiting_rows": int((rows["final_outcome"] == "pending").sum()),
        "unrecorded_rows": int((rows["final_outcome"] == "unrecorded").sum()),
    }


def save(build: FeatureBuild, out_dir: Path) -> Path:
    out_dir.mkdir(parents=True, exist_ok=True)
    path = out_dir / "features.parquet"
    build.table.to_parquet(path, index=False)
    (out_dir / "data_card.json").write_text(
        json.dumps(build.card, indent=2, default=str), encoding="utf-8"
    )
    return path
