"""Load the built artifacts once at start-up. With no artifacts, build the synthetic demo."""

from __future__ import annotations

import json
import os
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from planning_alpha.build import build_all
from planning_alpha.features.build import one_row_per_application
from planning_alpha.models import registry
from planning_alpha.models.approval import ApprovalModel
from planning_alpha.models.timing import TimingModel


@dataclass
class AppState:
    root: Path
    manifest: dict[str, Any]
    scores: pd.DataFrame
    features: pd.DataFrame
    approval: ApprovalModel
    timing: TimingModel
    approval_card: dict[str, Any]
    timing_card: dict[str, Any]
    driver_cache: dict[str, list[dict[str, Any]]] = field(default_factory=dict)
    approval_live: ApprovalModel | None = None
    approval_live_card: dict[str, Any] = field(default_factory=dict)

    def odds_model(self, app_id: str) -> ApprovalModel:
        """The model behind a site's current odds (live once further info is requested)."""
        basis = self.scores.loc[app_id].get("odds_basis", "filing")
        if basis != "filing" and self.approval_live is not None:
            return self.approval_live
        return self.approval

    @property
    def synthetic(self) -> bool:
        return self.manifest.get("data") == "synthetic"

    def site(self, app_id: str) -> pd.Series | None:
        if app_id not in self.scores.index:
            return None
        return self.scores.loc[app_id]

    def decision_cdf(self, app_id: str) -> list[float]:
        return [float(v) for v in json.loads(str(self.scores.loc[app_id, "decision_cdf"]))]

    def council_cdf(self, council: str | None) -> list[float]:
        """Average decision curve for a council (or everywhere), for deals not on the map."""
        rows = self.scores if not council else self.scores[self.scores["council"] == council]
        if rows.empty:
            rows = self.scores
        curves = np.array([json.loads(str(c)) for c in rows["decision_cdf"].head(2000)])
        return [round(float(v), 4) for v in curves.mean(axis=0)]


def load_state(root: Path | None = None) -> AppState:
    root = root or Path(os.environ.get("PA_ARTIFACTS", "artifacts"))
    if not (root / "manifest.json").exists():
        if os.environ.get("PA_DEMO_IF_EMPTY", "1") != "1":
            raise RuntimeError(f"no artifacts at {root}; run `pa build` first")
        try:
            root.mkdir(parents=True, exist_ok=True)
            probe = root / ".write-test"
            probe.write_text("ok", encoding="utf-8")
            probe.unlink()
        except OSError:
            root = Path(tempfile.mkdtemp(prefix="pa-artifacts-"))
        build_all(None, root, synthetic=True)
    manifest = json.loads((root / "manifest.json").read_text(encoding="utf-8"))
    # One row per application, even if an older build let a repeated feed record through:
    # a repeated id would make every lookup of that scheme ambiguous.
    scores = one_row_per_application(pd.read_parquet(root / "site_scores.parquet"))
    features = one_row_per_application(pd.read_parquet(root / "features" / "features.parquet"))
    scores = scores.set_index("app_id", drop=False)
    features = features.set_index("app_id", drop=False)
    approval, a_card = registry.load("approval", root / "models")
    timing, t_card = registry.load("timing", root / "models")
    state = AppState(root, manifest, scores, features, approval, timing, a_card, t_card)
    if (root / "models" / "approval_live").exists():
        state.approval_live, state.approval_live_card = registry.load(
            "approval_live", root / "models"
        )
    if "odds_basis" not in state.scores:
        state.scores["odds_basis"] = "filing"
        state.scores["p_filing"] = state.scores["p_approval"]
    return state
