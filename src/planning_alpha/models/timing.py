"""Phase 4: how long until a final planning decision (appeals included), at filing.

Survival analysis, because many applications are still undecided when we look: they are
"censored", not missing. Kaplan-Meier curves describe the data; a Cox model predicts a curve
for one site from what is known at filing.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

import numpy as np
import pandas as pd
from lifelines import CoxPHFitter, KaplanMeierFitter
from lifelines.utils import concordance_index

from planning_alpha.models.approval import VALID_END

HORIZONS = (6, 12, 18, 24)
MONTHS = np.arange(0, 61)
NUM = [
    "log_units",
    "is_apartment",
    "post_reform",
    "council_refusal_rate_3y",
    "local_refusal_rate_3y",
    "source_shd",
    "protected",
    "tall",
]
MIN_CONCORDANCE = 0.65
MAX_HORIZON_GAP = 0.05


def _design(df: pd.DataFrame, councils: list[str]) -> pd.DataFrame:
    out = df[NUM].astype(float).copy()
    for c in councils[1:]:  # first council is the reference level
        out[f"council={c}"] = (df["council"] == c).astype(float)
    return out.fillna(out.median(numeric_only=True)).fillna(0.0)


def _usable(df: pd.DataFrame) -> pd.DataFrame:
    return df[df["duration_months"].notna() & (df["duration_months"] > 0)]


def _fit_cox(df: pd.DataFrame, councils: list[str]) -> tuple[CoxPHFitter, list[str]]:
    design = _design(df, councils)
    # Columns that never vary (e.g. post_reform before June 2025) carry no information.
    columns = [c for c in design.columns if design[c].std() > 1e-9]
    design = design[columns].copy()
    design["duration_months"] = df["duration_months"].to_numpy()
    design["event"] = df["event"].to_numpy()
    cox = CoxPHFitter(penalizer=0.1)
    cox.fit(design, duration_col="duration_months", event_col="event")
    return cox, columns


@dataclass
class TimingModel:
    councils: list[str]
    cox: CoxPHFitter
    columns: list[str] = field(default_factory=list)
    card: dict[str, Any] = field(default_factory=dict)

    def _x(self, df: pd.DataFrame) -> pd.DataFrame:
        return _design(df, self.councils).reindex(columns=self.columns, fill_value=0.0)

    def risk(self, df: pd.DataFrame) -> np.ndarray:
        return np.asarray(self.cox.predict_partial_hazard(self._x(df)), dtype=float)

    def decision_curve(self, df: pd.DataFrame) -> np.ndarray:
        """P(final decision by month m), m = 0..60, one row per site."""
        surv = self.cox.predict_survival_function(self._x(df), times=MONTHS)
        return np.asarray(1.0 - surv.to_numpy().T, dtype=float)

    def median_months(self, df: pd.DataFrame) -> np.ndarray:
        curves = self.decision_curve(df)
        idx = (curves >= 0.5).argmax(axis=1).astype(float)
        idx[curves[:, -1] < 0.5] = np.nan
        return idx


def km_table(df: pd.DataFrame, by: str) -> list[dict[str, Any]]:
    rows = []
    for key, g in _usable(df).groupby(by, observed=True):
        if len(g) < 20:
            continue
        km = KaplanMeierFitter().fit(g["duration_months"], g["event"])
        row: dict[str, Any] = {
            by: str(key),
            "rows": len(g),
            "median_months": _finite(km.median_survival_time_),
        }
        for h in HORIZONS:
            row[f"decided_by_{h}m"] = round(float(1 - km.survival_function_at_times(h).iloc[0]), 4)
        rows.append(row)
    return rows


def _finite(v: float) -> float | None:
    return None if not np.isfinite(v) else round(float(v), 2)


def train(features: pd.DataFrame, data_label: str = "real") -> TimingModel:
    df = _usable(features).copy()
    df["size_band"] = pd.cut(
        df["units"].astype(float),
        [0, 49, 99, 199, 10_000],
        labels=["10-49", "50-99", "100-199", "200+"],
    )
    tr = df[df["received"] <= VALID_END]
    te = df[df["received"] > VALID_END]
    councils = sorted(df["council"].unique().tolist())
    cox, columns = _fit_cox(tr, councils)
    model = TimingModel(councils, cox, columns)

    test: dict[str, Any] = {"rows": len(te)}
    if len(te) >= 30 and te["event"].sum() >= 10:
        risk = model.risk(te)
        test["concordance"] = round(
            float(concordance_index(te["duration_months"], -risk, te["event"])), 4
        )
        km = KaplanMeierFitter().fit(te["duration_months"], te["event"])
        curves = model.decision_curve(te)
        gaps = {}
        for h in HORIZONS:
            if te["duration_months"].max() < h:
                continue
            observed = float(1 - km.survival_function_at_times(h).iloc[0])
            predicted = float(curves[:, h].mean())
            gaps[f"{h}m"] = {
                "predicted": round(predicted, 4),
                "observed": round(observed, 4),
                "gap": round(abs(predicted - observed), 4),
            }
        test["horizons"] = gaps
    max_gap = max((g["gap"] for g in test.get("horizons", {}).values()), default=None)
    # Evaluated on the time split above; deployed after a refit on every row, so the
    # post-June-2025 regime is learned too.
    final_cox, final_columns = _fit_cox(df, councils)
    model = TimingModel(councils, final_cox, final_columns)
    model.card = {
        "model": "timing",
        "data": data_label,
        "method": "Cox proportional hazards (penalizer 0.1); Kaplan-Meier for description",
        "train": {"rows": len(tr), "events": int(tr["event"].sum()), "to": str(VALID_END.date())},
        "final_fit": {
            "rows": len(df),
            "events": int(df["event"].sum()),
            "covariates": final_columns,
        },
        "test": test,
        "km_by_council": km_table(df, "council"),
        "km_by_size": km_table(df, "size_band"),
        "km_by_regime": km_table(
            df.assign(regime=np.where(df["post_reform"] == 1, "after Jun 2025", "before")), "regime"
        ),
        "gates": {
            "concordance_at_least_0_65": None
            if "concordance" not in test
            else test["concordance"] >= MIN_CONCORDANCE,
            "horizon_gap_within_5_points": None if max_gap is None else max_gap <= MAX_HORIZON_GAP,
        },
        "limits": [
            "Clock runs from receipt to the final decision, appeals included.",
            "Withdrawn and pending applications are censored, not dropped.",
            "Invalid applications are excluded.",
        ],
    }
    return model
