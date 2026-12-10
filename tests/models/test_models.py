"""Phases 3-4 on synthetic data: models train, behave and save. Real-data quality gates are
reported in the model cards, not asserted here (synthetic data is only a plumbing check)."""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from planning_alpha.features.build import build_features
from planning_alpha.models import approval, registry, timing
from planning_alpha.models.backtest import walk_forward
from planning_alpha.synthetic import SNAPSHOT, make_planning, make_shd


@pytest.fixture(scope="module")
def features() -> pd.DataFrame:
    return build_features(
        make_planning(3000, seed=5), make_shd(80), SNAPSHOT, label="synthetic"
    ).table


@pytest.fixture(scope="module")
def am(features: pd.DataFrame) -> approval.ApprovalModel:
    return approval.train(features, "synthetic")


@pytest.fixture(scope="module")
def tm(features: pd.DataFrame) -> timing.TimingModel:
    return timing.train(features, "synthetic")


def test_split_is_by_time(features: pd.DataFrame) -> None:
    tr, va, te = approval.split_by_time(features, approval.TRAIN_END, approval.VALID_END)
    assert tr["received"].max() <= approval.TRAIN_END < va["received"].min()
    assert va["received"].max() <= approval.VALID_END < te["received"].min()
    assert tr["approved"].notna().all()


def test_approval_learns_real_signal(am: approval.ApprovalModel) -> None:
    assert am.name in {"logistic", "boosting", "text"}
    assert set(am.card["valid"]["scores"]) == {"logistic", "boosting", "text"}
    assert am.card["test"]["auc"] > 0.6
    assert am.card["data"] == "synthetic"
    assert set(am.card["gates"]) == {
        "auc_at_least_0_70",
        "beats_or_is_logistic_baseline",
        "decile_gap_within_5_points",
    }


def test_probabilities_are_sane(am: approval.ApprovalModel, features: pd.DataFrame) -> None:
    p = am.predict(features)
    assert ((p > 0) & (p < 1)).all()
    labelled = features[features["approved"].notna()].sort_values("received")
    # Calibrated to today: average odds on the latest fifth of decided schemes match what
    # happened to them, moved by at most half a year's drift.
    recent = labelled.iloc[-(len(labelled) // 5) :]
    assert abs(am.predict(recent).mean() - recent["approved"].mean()) < 0.06
    assert am.card["calibration"]["recent_rows"] == len(recent)


def test_risk_factors_push_the_right_way(
    am: approval.ApprovalModel, features: pd.DataFrame
) -> None:
    row = features.iloc[[len(features) // 2]].copy()
    clean = row.assign(protected=0, flood_text=0)
    risky = row.assign(protected=1, flood_text=1)
    assert am.predict(risky)[0] < am.predict(clean)[0]


def test_explain_lists_biggest_drivers(am: approval.ApprovalModel, features: pd.DataFrame) -> None:
    effects = am.explain(features.iloc[[10]], top=4)
    assert len(effects) == 4
    sizes = [abs(e["effect"]) for e in effects]
    assert sizes == sorted(sizes, reverse=True)


def test_calibration_table_covers_every_row() -> None:
    rng = np.random.default_rng(0)
    p = rng.random(1000)
    y = (rng.random(1000) < p).astype(int)
    table = approval.calibration_table(y, p, bins=10)
    assert sum(r["rows"] for r in table) == 1000
    m = approval.metrics(y, p)
    assert 0.7 < m["auc"] < 0.9
    assert m["max_decile_gap"] < 0.1


def test_timing_curves(tm: timing.TimingModel, features: pd.DataFrame) -> None:
    curves = tm.decision_curve(features.head(200))
    assert curves.shape == (200, 61)
    assert ((curves >= 0) & (curves <= 1)).all()
    assert (np.diff(curves, axis=1) >= -1e-12).all()
    months = tm.median_months(features.head(200))
    assert np.nanmin(months) >= 1
    assert tm.card["test"]["concordance"] > 0.5
    assert {"km_by_council", "km_by_size", "km_by_regime"} <= set(tm.card)


def test_slower_council_takes_longer(tm: timing.TimingModel, features: pd.DataFrame) -> None:
    row = features.iloc[[0]]
    dcc = tm.decision_curve(row.assign(council="Dublin City Council"))[0, 12]
    fingal = tm.decision_curve(row.assign(council="Fingal County Council"))[0, 12]
    assert dcc < fingal  # synthetic Dublin City is built 1.4x slower


def test_registry_round_trip(
    am: approval.ApprovalModel, features: pd.DataFrame, tmp_path: Path
) -> None:
    registry.save(am, "approval", tmp_path, "20260101-000000")
    registry.save(am, "approval", tmp_path, "20260102-000000")
    assert registry.latest("approval", tmp_path).name == "20260102-000000"
    loaded, card = registry.load("approval", tmp_path)
    assert card["version"] == "20260102-000000"
    np.testing.assert_allclose(loaded.predict(features.head(50)), am.predict(features.head(50)))
    with pytest.raises(FileNotFoundError):
        registry.latest("timing", tmp_path)


def test_walk_forward_backtest(features: pd.DataFrame) -> None:
    bt = walk_forward(features, "logistic")
    assert len(bt["quarters"]) >= 4
    assert 0 <= bt["overall"]["predicted_approval"] <= 1
    assert bt["overall"]["auc"] > 0.6
    assert isinstance(bt["gate_within_5_points"], bool)


def test_yearly_drift_follows_rising_rates() -> None:
    years = np.repeat([2023, 2024, 2025], 200)
    approved = np.concatenate(
        [
            np.r_[np.ones(140), np.zeros(60)],
            np.r_[np.ones(160), np.zeros(40)],
            np.r_[np.ones(170), np.zeros(30)],
        ]
    )
    df = pd.DataFrame(
        {"received": pd.to_datetime([f"{y}-06-01" for y in years], utc=True), "approved": approved}
    )
    expected = np.log(0.85 / 0.15) - np.log(0.8 / 0.2)
    assert approval.yearly_drift(df) == pytest.approx(expected, abs=1e-3)
    assert approval.yearly_drift(df.iloc[:150]) == 0.0


def test_live_model_reads_further_information(features: pd.DataFrame) -> None:
    live = approval.train(features, "synthetic", live=True)
    assert live.name.endswith("_live")
    assert "fi_requested" in approval.columns(live.name)
    assert live.card["model"] == "approval_live"
