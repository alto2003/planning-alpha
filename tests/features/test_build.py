"""Phase 2: the feature table must never use information from after each filing date."""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from planning_alpha.features.build import (
    APPROVAL_FEATURES_NUM,
    _final_outcome,
    build_features,
    save,
)
from planning_alpha.synthetic import SNAPSHOT, make_planning, make_shd

HISTORY = [
    "council_refusal_rate_3y",
    "local_refusal_rate_3y",
    "local_decided_3y",
    "log_local_decided_3y",
    "site_prior_apps",
    "site_prior_refusal",
]


@pytest.fixture(scope="module")
def planning() -> pd.DataFrame:
    return make_planning(1500, seed=3)


@pytest.fixture(scope="module")
def built(planning: pd.DataFrame) -> pd.DataFrame:
    return build_features(planning, make_shd(60), SNAPSHOT, label="synthetic").table


def test_no_look_ahead(planning: pd.DataFrame) -> None:
    """Flip every decision made after a cut-off date: features of schemes filed before the
    cut-off must not move at all."""
    cut = pd.Timestamp("2022-06-30", tz="UTC")
    flipped = planning.copy()
    swap = {
        "GRANT PERMISSION": "REFUSE PERMISSION",
        "REFUSE PERMISSION": "GRANT PERMISSION",
        "Conditional": "Refused",
        "Refused": "Conditional",
    }
    late = flipped["DecisionDate"] > cut
    flipped.loc[late, "Decision"] = flipped.loc[late, "Decision"].map(lambda d: swap.get(str(d), d))
    late_appeal = flipped["AppealDecisionDate"] > cut
    flipped.loc[late_appeal, "AppealDecision"] = flipped.loc[late_appeal, "AppealDecision"].map(
        lambda d: swap.get(str(d), d)
    )
    assert late.sum() > 100

    a = build_features(planning, None, SNAPSHOT).table.set_index("app_id")
    b = build_features(flipped, None, SNAPSHOT).table.set_index("app_id")
    early = a.index[a["received"] <= cut]
    assert len(early) > 100
    pd.testing.assert_frame_equal(a.loc[early, HISTORY], b.loc[early, HISTORY])
    # ...and the flip really did change later schemes, so the test has teeth.
    later = a.index[a["received"] > cut + pd.Timedelta(365, unit="D")]
    assert not a.loc[later, "council_refusal_rate_3y"].equals(
        b.loc[later, "council_refusal_rate_3y"]
    )


def _rows(**cols: list[object]) -> pd.DataFrame:
    n = len(next(iter(cols.values())))
    base: dict[str, object] = {
        "appealed": [False] * n,
        "appeal_outcome": ["none"] * n,
        "appeal_decision_date": [pd.NaT] * n,
        "council_decision_date": [pd.Timestamp("2024-03-01", tz="UTC")] * n,
    }
    base.update(cols)
    df = pd.DataFrame(base)
    for c in ("appeal_decision_date", "council_decision_date"):
        df[c] = pd.to_datetime(df[c], utc=True)
    return df


def test_final_outcome_rules() -> None:
    appeal_day = pd.Timestamp("2024-09-01", tz="UTC")
    rows = _rows(
        council_outcome=[
            "granted",
            "refused",
            "granted",
            "granted",
            "withdrawn",
            "interim",
            "split",
        ],
        appealed=[False, True, True, True, False, False, False],
        appeal_outcome=["none", "granted", "none", "appeal_withdrawn", "none", "none", "none"],
        appeal_decision_date=[pd.NaT, appeal_day, pd.NaT, pd.NaT, pd.NaT, pd.NaT, pd.NaT],
    )
    out = _final_outcome(rows)
    assert list(out["final_outcome"]) == [
        "granted",  # council decision stands
        "granted",  # appeal overturns the refusal
        "pending",  # under appeal, not decided yet
        "granted",  # appeal withdrawn: council grant stands
        "withdrawn",
        "pending",
        "split",
    ]
    assert out["final_decision_date"].iloc[1] == appeal_day
    assert pd.isna(out["final_decision_date"].iloc[2])
    assert list(out["approved"].fillna(-1)) == [1, 1, -1, 1, -1, -1, 1]


def test_timing_censoring(built: pd.DataFrame) -> None:
    decided = built[built["event"] == 1]
    gap = (
        (decided["final_decision_date"] - decided["received"]).dt.total_seconds() / 86400 / 30.4375
    )
    assert np.allclose(decided["duration_months"], gap.clip(lower=0.03), atol=1e-6)
    pending = built[built["final_outcome"] == "pending"]
    assert len(pending) > 0
    assert (pending["event"] == 0).all()
    gap_p = (SNAPSHOT - pending["received"]).dt.total_seconds() / 86400 / 30.4375
    assert np.allclose(pending["duration_months"], gap_p.clip(lower=0.03), atol=1e-6)
    invalid = built[built["final_outcome"] == "invalid"]
    assert invalid["duration_months"].isna().all()
    assert (built["duration_months"].dropna() > 0).all()


def test_shd_rows_join_the_same_table(built: pd.DataFrame) -> None:
    shd = built[built["source"] == "shd"]
    assert len(shd) > 0
    assert shd["app_id"].str.startswith("SHD/").all()
    assert not shd["appealed"].any()
    assert (shd["source_shd"] == 1).all()


def test_filters_and_columns(built: pd.DataFrame) -> None:
    assert (built["units"] >= 10).all()
    assert not built["description"].str.contains("student", case=False).any()
    assert built["app_id"].is_unique
    assert built["received"].is_monotonic_increasing
    for col in APPROVAL_FEATURES_NUM:
        assert col in built.columns
    assert not [c for c in built.columns if "applicant" in c.lower()]
    rates = built[["council_refusal_rate_3y", "local_refusal_rate_3y"]]
    assert ((rates >= 0) & (rates <= 1)).all().all()


def test_council_filter(planning: pd.DataFrame) -> None:
    t = build_features(planning, None, SNAPSHOT, councils=["Dublin City Council"]).table
    assert set(t["council"]) == {"Dublin City Council"}


def test_save_writes_table_and_card(planning: pd.DataFrame, tmp_path: Path) -> None:
    fb = build_features(planning, None, SNAPSHOT, label="synthetic")
    path = save(fb, tmp_path)
    assert path.exists()
    back = pd.read_parquet(path)
    assert len(back) == len(fb.table)
    card = (tmp_path / "data_card.json").read_text(encoding="utf-8")
    assert '"synthetic"' in card
    assert fb.card["rows"] == len(fb.table)


def test_coordinates_fall_back_to_point_geometry(planning: pd.DataFrame) -> None:
    geo = planning.assign(
        itm_x=planning["ITMEasting"],
        itm_y=planning["ITMNorthing"],
        ITMEasting=np.nan,
        ITMNorthing=np.nan,
    )
    t = build_features(geo, None, SNAPSHOT).table
    assert t["x"].notna().mean() > 0.99
    assert (t["local_decided_3y"] > 0).any()
    no_xy = geo.assign(itm_x=np.nan, itm_y=np.nan)
    t2 = build_features(no_xy, None, SNAPSHOT).table  # must not crash without locations
    assert t2["local_refusal_rate_3y"].notna().all()


def test_council_name_variants_are_merged() -> None:
    from planning_alpha.features.build import canonical_council

    names = pd.Series(
        [
            "Dublin City Council North",
            "Dun Laoghaire-Rathdown County Council",
            "Limerick County Council",
            " Fingal County Council ",
        ]
    )
    assert canonical_council(names).tolist() == [
        "Dublin City Council",
        "Dun Laoghaire Rathdown County Council",
        "Limerick City and County Council",
        "Fingal County Council",
    ]


def test_schemes_without_location_are_not_neighbours(planning: pd.DataFrame) -> None:
    no_xy = planning.assign(ITMEasting=np.nan, ITMNorthing=np.nan)
    t = build_features(no_xy, None, SNAPSHOT).table
    assert (t["local_decided_3y"] == 0).all()
    assert (t["site_prior_apps"] == 0).all()


def test_description_facts() -> None:
    from planning_alpha.features.build import _text_flags

    rows = pd.DataFrame(
        {
            "description": [
                "Large-scale Residential Development of 120 apartments in blocks of 4 to 9 storeys",
                "Permission for amendments to permitted scheme, change of use and retention",
                "",
            ],
            "units": [120, 40, 10],
            "site_area": [1.5, np.nan, 0.0],
        }
    )
    out = _text_flags(rows)
    assert out["lrd"].tolist() == [1, 0, 0]
    assert out["amend"].tolist() == [0, 1, 0]
    assert out["retention"].tolist() == [0, 1, 0]
    assert out["change_use"].tolist() == [0, 1, 0]
    assert out["storeys_max"].iloc[0] == 9
    assert np.isnan(out["storeys_max"].iloc[1])
    assert out["log_density"].iloc[0] == pytest.approx(np.log1p(80))
    assert np.isnan(out["log_density"].iloc[1])
    assert np.isnan(out["log_density"].iloc[2])


def test_old_schemes_with_no_decision_are_unrecorded_not_waiting() -> None:
    snapshot = pd.Timestamp("2026-12-10", tz="UTC")
    planning = make_planning(400)
    fb = build_features(planning, None, snapshot, label="synthetic")
    rows = fb.table
    old = rows["received"] < snapshot - pd.Timedelta(3 * 365, unit="D")
    assert not ((rows["final_outcome"] == "pending") & old).any()
    unrec = rows["final_outcome"] == "unrecorded"
    assert rows.loc[unrec, "duration_months"].isna().all()
    assert fb.card["waiting_rows"] == int((rows["final_outcome"] == "pending").sum())


def test_one_row_per_application_keeps_the_most_informative_record() -> None:
    import pandas as pd

    from planning_alpha.features.build import one_row_per_application

    rows = pd.DataFrame(
        {
            "app_id": ["A", "A", "B", "C", "C", "C"],
            "final_outcome": ["pending", "granted", "refused", "unrecorded", "pending", "refused"],
            "council_decision_date": pd.to_datetime(
                [None, "2024-01-01", "2023-01-01", None, None, "2022-05-01"], utc=True
            ),
            "units": [10, 10, 20, 30, 30, 30],
        }
    )
    out = one_row_per_application(rows)
    assert list(out["app_id"]) == ["A", "B", "C"]
    assert dict(zip(out["app_id"], out["final_outcome"], strict=True)) == {
        "A": "granted",
        "B": "refused",
        "C": "refused",
    }
    assert one_row_per_application(out) is out  # nothing to drop: returned as is
