import json
from datetime import UTC, datetime
from pathlib import Path

import pandas as pd
import pytest

from planning_alpha.config import SourceConfig, load_sources
from planning_alpha.pipeline.arcgis import ArcGISClient, ArcGISError
from planning_alpha.pipeline.download import download_snapshot, latest_snapshot
from tests.pipeline.fakes import LAYER_URL, FakeServer, make_feature

NOW = datetime(2026, 12, 14, 6, 0, tzinfo=UTC)


def _source(**overrides: object) -> SourceConfig:
    spec: dict[str, object] = {
        "name": "planning",
        "title": "test",
        "url": LAYER_URL,
        "publisher": "test",
        "licence": "CC BY 4.0",
        "page_size": 2,
        "drop_fields": ["ApplicantForename", "ApplicantSurname", "ApplicantAddress"],
    }
    spec.update(overrides)
    return SourceConfig(**spec)  # type: ignore[arg-type]


def _run(tmp_path: Path, server: FakeServer, **overrides: object) -> pd.DataFrame:
    client = ArcGISClient(LAYER_URL, session=server, sleep=lambda _s: None)
    result = download_snapshot(_source(**overrides), tmp_path, client=client, now=NOW)
    return pd.read_parquet(result.parquet_path)


def test_snapshot_has_every_row_and_no_personal_data(tmp_path: Path) -> None:
    server = FakeServer([make_feature(i) for i in range(1, 6)])
    df = _run(tmp_path, server)
    assert len(df) == 5
    assert not {"ApplicantForename", "ApplicantSurname", "ApplicantAddress"} & set(df.columns)
    for call in server.calls:
        assert "Applicant" not in call.get("outFields", "")


def test_dates_become_utc_timestamps(tmp_path: Path) -> None:
    df = _run(tmp_path, FakeServer([make_feature(1)]))
    assert str(df["ReceivedDate"].dt.tz) == "UTC"
    assert df["ReceivedDate"].iloc[0] == pd.Timestamp("2024-01-02", tz="UTC")
    assert df["WithdrawnDate"].isna().all()


def test_impossible_dates_become_blank_not_a_crash(tmp_path: Path) -> None:
    year_22000 = 632_000_000_000_000
    year_69 = -60_000_000_000_000
    df = _run(
        tmp_path,
        FakeServer([make_feature(1, ExpiryDate=year_22000), make_feature(2, GrantDate=year_69)]),
    )
    assert df["ExpiryDate"].isna().all()
    assert df["GrantDate"].isna().all()
    assert df["ReceivedDate"].notna().all()


def test_epoch_conversion_edge_values() -> None:
    from planning_alpha.pipeline.download import epoch_ms_to_utc

    out = epoch_ms_to_utc(pd.Series([1_704_153_600_000, None, 9.3e18, -9.3e18, "bad"]))
    assert str(out.dtype) == "datetime64[ms, UTC]"
    assert out.iloc[0] == pd.Timestamp("2024-01-02", tz="UTC")
    assert out.iloc[1:].isna().all()


def test_point_layers_keep_their_coordinates(tmp_path: Path) -> None:
    feats = [make_feature(1), make_feature(2)]
    feats[0]["geometry"] = {"x": 715_826.5, "y": 734_697.6}
    feats[1]["geometry"] = {"x": None, "y": None}
    df = _run(tmp_path, FakeServer(feats), return_geometry=True)
    assert df["itm_x"].iloc[0] == pytest.approx(715_826.5)
    assert df["itm_y"].iloc[0] == pytest.approx(734_697.6)
    assert pd.isna(df["itm_x"].iloc[1])


def test_types_follow_the_server_schema(tmp_path: Path) -> None:
    df = _run(tmp_path, FakeServer([make_feature(1), make_feature(2, NumResidentialUnits=None)]))
    assert str(df["NumResidentialUnits"].dtype) == "Int64"
    assert str(df["PlanningAuthority"].dtype) == "string"
    assert df["NumResidentialUnits"].isna().sum() == 1


def test_manifest_records_what_was_saved(tmp_path: Path) -> None:
    server = FakeServer([make_feature(i) for i in range(1, 4)])
    client = ArcGISClient(LAYER_URL, session=server, sleep=lambda _s: None)
    result = download_snapshot(_source(), tmp_path, client=client, now=NOW)
    manifest = json.loads(result.manifest_path.read_text())
    assert manifest["rows"] == 3
    assert manifest["server_count"] == 3
    assert manifest["snapshot_utc"] == "2026-12-14T06:00:00+00:00"
    assert "ApplicantSurname" in manifest["dropped_fields"]
    assert len(manifest["parquet_sha256"]) == 64
    assert result.parquet_path.parent.name == "2026-12-14"


def test_count_mismatch_fails(tmp_path: Path) -> None:
    server = FakeServer([make_feature(i) for i in range(1, 4)], count_override=10)
    with pytest.raises(ArcGISError, match="counted 10"):
        _run(tmp_path, server)


def test_duplicate_ids_fail(tmp_path: Path) -> None:
    server = FakeServer([make_feature(1), make_feature(1)])
    with pytest.raises(ArcGISError, match="duplicate"):
        _run(tmp_path, server)


def test_new_personal_field_on_server_is_dropped(tmp_path: Path) -> None:
    from tests.pipeline.fakes import FIELDS

    fields = [*FIELDS, {"name": "AgentName", "type": "esriFieldTypeString"}]
    server = FakeServer([make_feature(1, AgentName="Someone")], fields=fields)
    df = _run(tmp_path, server)
    assert "AgentName" not in df.columns


def test_no_pagination_support_fails(tmp_path: Path) -> None:
    server = FakeServer(
        [make_feature(1)], extra_meta={"advancedQueryCapabilities": {"supportsPagination": False}}
    )
    with pytest.raises(ArcGISError, match="pagination"):
        _run(tmp_path, server)


def test_polygon_layers_get_a_centroid(tmp_path: Path) -> None:
    fields = [
        {"name": "OBJECTID", "type": "esriFieldTypeOID"},
        {"name": "ABPCASEID", "type": "esriFieldTypeString"},
    ]
    feature = {
        "attributes": {"OBJECTID": 1, "ABPCASEID": "TA29N.300000"},
        "geometry": {
            "rings": [
                [
                    [700000, 730000],
                    [700000, 730100],
                    [700100, 730100],
                    [700100, 730000],
                    [700000, 730000],
                ]
            ]
        },
    }
    server = FakeServer([feature], fields=fields)
    df = _run(tmp_path, server, name="shd", return_geometry=True, out_sr=2157, drop_fields=[])
    assert df.loc[0, "itm_x"] == pytest.approx(700050)
    assert df.loc[0, "itm_y"] == pytest.approx(730050)


def test_latest_snapshot_picks_newest(tmp_path: Path) -> None:
    for day in ("2026-12-07", "2026-12-14"):
        folder = tmp_path / "planning" / day
        folder.mkdir(parents=True)
        (folder / "planning.parquet").write_bytes(b"x")
    assert latest_snapshot(tmp_path, "planning").parent.name == "2026-12-14"
    with pytest.raises(FileNotFoundError):
        latest_snapshot(tmp_path, "shd")


def test_repo_config_loads() -> None:
    sources = load_sources()
    assert {"planning", "shd"} <= set(sources)
    assert "ApplicantSurname" in sources["planning"].drop_fields
    assert sources["shd"].return_geometry
