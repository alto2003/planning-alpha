"""One command from raw snapshots to everything the API serves.

artifacts/
  features/features.parquet, data_card.json
  models/approval/<version>/{model.joblib, card.json}
  models/approval_live/<version>/{model.joblib, card.json}   knows further-info requests
  models/timing/<version>/{model.joblib, card.json}
  site_scores.parquet       one row per scheme: odds (live where known), timing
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
    "fi_requested",
    "zone_gzt",
    "zone_group",
    "flood_zone",
    "on_rzlt",
]


def score_sites(
    features: pd.DataFrame,
    am: approval.ApprovalModel,
    tm: timing.TimingModel,
    live: approval.ApprovalModel | None = None,
) -> pd.DataFrame:
    """p_approval is the best odds today: the live model for waiting schemes where the
    council has asked for further information, the at-filing model everywhere else.
    p_filing keeps the at-filing odds for every scheme."""
    out = features[SCORE_COLUMNS].copy()
    out["p_filing"] = am.predict(features)
    out["p_approval"] = out["p_filing"]
    out["odds_basis"] = "filing"
    if live is not None:
        mask = (features["final_outcome"] == "pending") & features["fi_requested"].astype(bool)
        if mask.any():
            out.loc[mask, "p_approval"] = live.predict(features[mask])
            out.loc[mask, "odds_basis"] = "further_info"
    curves = tm.decision_curve(features)
    for h in (6, 12, 18, 24):
        out[f"p_decided_{h}m"] = curves[:, h]
    out["median_decision_months"] = tm.median_months(features)
    out["decision_cdf"] = [json.dumps([round(float(v), 4) for v in row]) for row in curves]
    return out


def build_all(
    raw_root: Path | None,
    out: Path,
    synthetic: bool = False,
    snapshot: pd.Timestamp | None = None,
    geo_root: Path | None = None,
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

    fb = build_features(planning, shd, snapshot, label=label, geo_root=geo_root)
    save(fb, out / "features")
    am = approval.train(fb.table, label)
    live = approval.train(fb.table, label, live=True)
    tm = timing.train(fb.table, label)
    version = started.strftime("%Y%m%d-%H%M%S") + ("-synthetic" if synthetic else "")
    registry.save(am, "approval", out / "models", version)
    registry.save(live, "approval_live", out / "models", version)
    registry.save(tm, "timing", out / "models", version)
    scores = score_sites(fb.table, am, tm, live)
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
        "map_layers": fb.card.get("map_layers", {}),
        "approval": {
            "chosen": am.name,
            "test": {
                k: am.card["test"].get(k)
                for k in ("rows", "auc", "brier", "max_decile_gap", "average_gap")
            },
            "gates": am.card["gates"],
        },
        "approval_live": {
            "chosen": live.name,
            "test": {
                k: live.card["test"].get(k)
                for k in ("rows", "auc", "brier", "max_decile_gap", "average_gap")
            },
            "gates": live.card["gates"],
            "scored_live": int((scores["odds_basis"] != "filing").sum()),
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
