"""Phase 7: walk-forward backtest of the approval model.

For each quarter, train only on applications whose final decision was known before the
quarter began, then predict the applications filed in that quarter. This is what the model
would really have said at the time. The same drift step as the live model is applied: half
the latest yearly change in approval log-odds among decisions known by then.
"""

from __future__ import annotations

from typing import Any

import numpy as np
import pandas as pd
from sklearn.metrics import roc_auc_score

from planning_alpha.models.approval import DRIFT_WEIGHT, _logit, candidates, design, yearly_drift

GATE_GAP = 0.05


def walk_forward(
    features: pd.DataFrame,
    model: str = "logistic",
    start: str = "2024-01-01",
    end: str = "2025-12-31",
) -> dict[str, Any]:
    labelled = features[features["approved"].notna()]
    quarters = pd.period_range(start, end, freq="Q")
    rows, all_p, all_y = [], [], []
    for q in quarters:
        q_start = q.start_time.tz_localize("UTC")
        q_end = q.end_time.tz_localize("UTC")
        known = labelled[labelled["final_decision_date"] < q_start]
        target = labelled[(labelled["received"] >= q_start) & (labelled["received"] <= q_end)]
        if len(known) < 100 or len(target) < 10 or known["approved"].nunique() < 2:
            continue
        pipe = candidates()[model].fit(design(known, model), known["approved"].astype(int))
        raw = pipe.predict_proba(design(target, model))[:, 1]
        z = _logit(raw) + DRIFT_WEIGHT * yearly_drift(known)
        p = 1 / (1 + np.exp(-z))
        y = target["approved"].to_numpy()
        all_p.append(p)
        all_y.append(y)
        rows.append(
            {
                "quarter": str(q),
                "rows": len(target),
                "predicted_approval": round(float(p.mean()), 4),
                "actual_approval": round(float(y.mean()), 4),
            }
        )
    if not rows:
        return {"quarters": [], "overall": None, "gate_within_5_points": None}
    p_all, y_all = np.concatenate(all_p), np.concatenate(all_y)
    gap = abs(float(p_all.mean()) - float(y_all.mean()))
    return {
        "model": model,
        "quarters": rows,
        "overall": {
            "rows": len(y_all),
            "predicted_approval": round(float(p_all.mean()), 4),
            "actual_approval": round(float(y_all.mean()), 4),
            "gap": round(gap, 4),
            "auc": round(float(roc_auc_score(y_all, p_all)), 4)
            if len(np.unique(y_all)) == 2
            else None,
        },
        "gate_within_5_points": gap <= GATE_GAP,
    }
