from pathlib import Path

import pandas as pd
import pandera.errors
import pytest

from planning_alpha.pipeline.arcgis import ArcGISClient
from planning_alpha.pipeline.download import download_snapshot
from planning_alpha.pipeline.profile import council_profile, enrich, run_profile
from planning_alpha.pipeline.schemas import validate
from tests.pipeline.fakes import LAYER_URL, FakeServer, make_feature
from tests.pipeline.test_download import NOW, _source


def _snapshot(tmp_path: Path) -> Path:
    features = [
        make_feature(1),
        make_feature(2, Decision="REFUSE PERMISSION", NumResidentialUnits=40),
        make_feature(
            3,
            PlanningAuthority="Dun Laoghaire Rathdown County Council",
            NumResidentialUnits=None,
            DevelopmentDescription="Construction of 30 no. apartments",
            Decision="Refused",
        ),
        make_feature(
            4,
            PlanningAuthority="Fingal County Council",
            NumResidentialUnits=2,
            DevelopmentDescription="Construction of 2 no. houses",
        ),
        make_feature(5, Decision="ADDITIONAL INFORMATION", AppealRefNumber="ABP-300000-24"),
        make_feature(6, PlanningAuthority="Cork City Council"),
    ]
    client = ArcGISClient(
        LAYER_URL, session=FakeServer(features, max_record_count=4), sleep=lambda _s: None
    )
    return download_snapshot(_source(), tmp_path, client=client, now=NOW).parquet_path


def test_valid_snapshot_passes(tmp_path: Path) -> None:
    df = pd.read_parquet(_snapshot(tmp_path))
    assert len(validate("planning", df)) == 6


def test_personal_column_fails(tmp_path: Path) -> None:
    df = pd.read_parquet(_snapshot(tmp_path)).assign(ApplicantSurname="x")
    with pytest.raises(pandera.errors.SchemaErrors, match="personal"):
        validate("planning", df)


def test_negative_unit_typo_warns_but_passes(tmp_path: Path) -> None:
    df = pd.read_parquet(_snapshot(tmp_path))
    df.loc[0, "NumResidentialUnits"] = -21
    with pytest.warns(UserWarning, match="greater_than_or_equal_to"):
        assert len(validate("planning", df)) == 6


def test_unknown_council_fails(tmp_path: Path) -> None:
    df = pd.read_parquet(_snapshot(tmp_path))
    df.loc[0, "PlanningAuthority"] = "Atlantis County Council"
    with pytest.raises(pandera.errors.SchemaErrors):
        validate("planning", df)


def test_missing_required_column_fails(tmp_path: Path) -> None:
    df = pd.read_parquet(_snapshot(tmp_path)).drop(columns=["DecisionDate"])
    with pytest.raises(pandera.errors.SchemaErrors):
        validate("planning", df)


def test_profile_counts(tmp_path: Path) -> None:
    df = pd.read_parquet(_snapshot(tmp_path))
    dublin = enrich(df[df["PlanningAuthority"] != "Cork City Council"])
    prof = council_profile(dublin).set_index("council")
    dcc = prof.loc["Dublin City Council"]
    assert dcc["rows"] == 3
    assert dcc["schemes_10plus"] == 3
    assert dcc["granted"] == 1
    assert dcc["refused"] == 1
    assert dcc["refusal_pct_of_final"] == 50.0
    assert dcc["appealed"] == 1
    dlr = prof.loc["Dun Laoghaire Rathdown County Council"]
    assert dlr["units_field_filled_pct"] == 0.0
    assert dlr["schemes_10plus_units_from_text"] == 1
    assert dlr["refused"] == 1
    assert prof.loc["Fingal County Council", "schemes_10plus"] == 0


def test_run_profile_writes_all_files(tmp_path: Path) -> None:
    outputs = run_profile(_snapshot(tmp_path / "raw"), tmp_path / "reports")
    for path in (
        outputs.profile_csv,
        outputs.profile_md,
        outputs.decision_review_csv,
        outputs.units_agreement_csv,
        outputs.units_handcheck_csv,
    ):
        assert path.exists()
    review = pd.read_csv(outputs.decision_review_csv)
    assert "Cork City Council" in set(review["PlanningAuthority"])
    assert "Dublin data profile" in outputs.profile_md.read_text()
