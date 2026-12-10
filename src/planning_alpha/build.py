"""One command from raw snapshots to everything the API serves.

artifacts/
  features/features.parquet, data_card.json
  models/approval/<version>/{model.joblib, card.json}
  models/timing/<version>/{model.joblib, card.json}
  site_scores.parquet       one row per scheme: odds, timing, explanations
  backtest.json
  manifest.json             what was built, from which data, when
"""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from planning_alpha.features.build import build_features, save
from planning_alpha.models import approval, registry, timing
from planning_alpha.models.backtest import walk_forward
from planning_alpha.pipeline.download import latest_snapshot

SCORE_COLUMNS = [
    "app_id",
    "source",
    "council",
    "description",
    "x",
    "y",
    "units",
    "received",
    "final_outcome",
    "final_decision_date",
    "appealed",
    "post_reform",
    "council_refusal_rate_3y",
    "local_refusal_rate_3y",
    "local_decided_3y",
    "site_prior_apps",
    "site_prior_refusal",
    "protected",
    "flood_text",
    "tall",
]


def score_sites(
    features: pd.DataFrame, am: approval.ApprovalModel, tm: timing.TimingModel
) -> pd.DataFrame:
    out = features[SCORE_COLUMNS].copy()
    out["p_approval"] = am.predict(features)
    curves = tm.decision_curve(features)
    for h in (6, 12, 18, 24):
        out[f"p_decided_{h}m"] = curves[:, h]
    out["median_decision_months"] = tm.median_months(features)
    out["decision_cdf"] = [json.dumps([round(float(v), 4) for v in row]) for row in curves]
    return out


def build_all(
    raw_root: Path | None, out: Path, synthetic: bool = False, snapshot: pd.Timestamp | None = None
) -> dict[str, Any]:
    started = datetime.now(UTC)
    if synthetic:
        from planning_alpha.synthetic import SNAPSHOT, make_planning, make_shd

        planning, shd, label = make_planning(4000), make_shd(), "synthetic"
        snapshot = snapshot or SNAPSHOT
        sources = {"planning": "synthetic", "shd": "synthetic"}
    else:
        assert raw_root is not None
        p_path = latest_snapshot(raw_root, "planning")
        planning = pd.read_parquet(p_path)
        try:
            s_path = latest_snapshot(raw_root, "shd")
            shd = pd.read_parquet(s_path)
        except FileNotFoundError:
            s_path, shd = None, None
        label = "real"
        snapshot = snapshot or pd.Timestamp(p_path.parent.name, tz="UTC")
        sources = {"planning": str(p_path), "shd": str(s_path) if s_path else "missing"}

    fb = build_features(planning, shd, snapshot, label=label)
    save(fb, out / "features")
    am = approval.train(fb.table, label)
    tm = timing.train(fb.table, label)
    version = started.strftime("%Y%m%d-%H%M%S") + ("-synthetic" if synthetic else "")
    registry.save(am, "approval", out / "models", version)
    registry.save(tm, "timing", out / "models", version)
    scores = score_sites(fb.table, am, tm)
    scores.to_parquet(out / "site_scores.parquet", index=False)
    bt = walk_forward(fb.table, model=am.name)
    (out / "backtest.json").write_text(json.dumps(bt, indent=2), encoding="utf-8")
    manifest = {
        "built_utc": started.isoformat(timespec="seconds"),
        "data": label,
        "snapshot": snapshot.isoformat(),
        "sources": sources,
        "version": version,
        "rows": {"features": len(fb.table), "scored": len(scores)},
        "approval": {
            "chosen": am.name,
            "test": {k: am.card["test"].get(k) for k in ("rows", "auc", "brier", "max_decile_gap")},
            "gates": am.card["gates"],
        },
        "timing": {"test": {k: v for k, v in tm.card["test"].items()}, "gates": tm.card["gates"]},
        "backtest": bt.get("overall"),
        "seconds": round((datetime.now(UTC) - started).total_seconds(), 1),
    }
    (out / "manifest.json").write_text(
        json.dumps(manifest, indent=2, default=_json), encoding="utf-8"
    )
    return manifest


def _json(v: Any) -> Any:
    if isinstance(v, np.generic):
        return v.item()
    return str(v)
