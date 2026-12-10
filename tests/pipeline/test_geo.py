"""Map layers: projection, polygon handling, flood return periods and the point-in-polygon
join, all on small made-up shapes."""

from __future__ import annotations

import io
import math
import zipfile
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
import pytest
import shapefile
import shapely
from shapely.geometry import Polygon, box

from planning_alpha.pipeline import geo
from planning_alpha.pipeline.arcgis import FieldInfo, LayerInfo

NOW = datetime(2026, 12, 7, tzinfo=UTC)


def _scalar_itm(lon: float, lat: float) -> tuple[float, float]:
    """Independent scalar implementation (as in scripts/make_ireland_outline.py)."""
    a, f = 6378137.0, 1 / 298.257222101
    k0, lat0, lon0, fe, fn = 0.99982, math.radians(53.5), math.radians(-8.0), 6e5, 7.5e5
    e2 = f * (2 - f)
    ep2 = e2 / (1 - e2)

    def m(phi: float) -> float:
        e4, e6 = e2 * e2, e2**3
        return a * (
            (1 - e2 / 4 - 3 * e4 / 64 - 5 * e6 / 256) * phi
            - (3 * e2 / 8 + 3 * e4 / 32 + 45 * e6 / 1024) * math.sin(2 * phi)
            + (15 * e4 / 256 + 45 * e6 / 1024) * math.sin(4 * phi)
            - (35 * e6 / 3072) * math.sin(6 * phi)
        )

    phi, lam = math.radians(lat), math.radians(lon)
    n = a / math.sqrt(1 - e2 * math.sin(phi) ** 2)
    t, c = math.tan(phi) ** 2, ep2 * math.cos(phi) ** 2
    aa = (lam - lon0) * math.cos(phi)
    x = fe + k0 * n * (
        aa + (1 - t + c) * aa**3 / 6 + (5 - 18 * t + t * t + 72 * c - 58 * ep2) * aa**5 / 120
    )
    y = fn + k0 * (
        m(phi)
        - m(lat0)
        + n
        * math.tan(phi)
        * (
            aa * aa / 2
            + (5 - t + 9 * c + 4 * c * c) * aa**4 / 24
            + (61 - 58 * t + t * t + 600 * c - 330 * ep2) * aa**6 / 720
        )
    )
    return x, y


def test_to_itm_matches_origin_and_scalar_version() -> None:
    x, y = geo.to_itm(np.array([-8.0]), np.array([53.5]))
    assert x[0] == pytest.approx(600_000, abs=1e-6)
    assert y[0] == pytest.approx(750_000, abs=1e-6)
    lon, lat = np.array([-6.2603, -8.4756, -9.0568]), np.array([53.3498, 51.8985, 53.2707])
    xs, ys = geo.to_itm(lon, lat)
    for i in range(3):
        sx, sy = _scalar_itm(lon[i], lat[i])
        assert xs[i] == pytest.approx(sx, abs=1e-6)
        assert ys[i] == pytest.approx(sy, abs=1e-6)
    # Dublin's Spire sits near E 715,8xx N 734,6xx.
    assert 715_500 < xs[0] < 716_200
    assert 734_300 < ys[0] < 735_000


def test_rings_even_odd_makes_holes() -> None:
    outer = [[0, 0], [0, 10], [10, 10], [10, 0], [0, 0]]
    hole = [[3, 3], [7, 3], [7, 7], [3, 7], [3, 3]]
    g = geo.rings_to_geometry([outer, hole])
    assert g is not None
    assert g.area == pytest.approx(84)
    assert not shapely.Point(5, 5).within(g)
    assert shapely.Point(1, 1).within(g)
    assert geo.rings_to_geometry([]) is None


def test_return_period_from_name_or_attributes() -> None:
    assert geo.return_period("esds_floodmap_ext_f_c_0100") == 100
    assert geo.return_period("ext_c_c_1000") == 1000
    assert geo.return_period("whatever", {"AEP": 1.0}) == 100
    assert geo.return_period("whatever", {"RP": 200}) == 200
    assert geo.return_period("flood_extents") is None


def test_zone_groups() -> None:
    assert geo.zone_group("R1") == "residential_new"
    assert geo.zone_group("R2") == "residential_existing"
    assert geo.zone_group("R4") == "reserve"
    assert geo.zone_group("M2") == "centre_mixed"
    assert geo.zone_group("P1") == "rural"
    assert geo.zone_group(None) == "unknown"


def _shapefile_zip(polys: dict[str, list[Polygon]], prj: str | None = None) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        for stem, shapes in polys.items():
            shp, shx, dbf = io.BytesIO(), io.BytesIO(), io.BytesIO()
            w = shapefile.Writer(shp=shp, shx=shx, dbf=dbf, shapeType=shapefile.POLYGON)
            w.field("ID", "N")
            for i, p in enumerate(shapes):
                w.poly([list(p.exterior.coords)[::-1]])  # clockwise outer ring
                w.record(i)
            w.close()
            zf.writestr(f"data/{stem}.shp", shp.getvalue())
            zf.writestr(f"data/{stem}.shx", shx.getvalue())
            zf.writestr(f"data/{stem}.dbf", dbf.getvalue())
            if prj:
                zf.writestr(f"data/{stem}.prj", prj)
    return buf.getvalue()


def test_read_shapefile_zip_keeps_return_periods() -> None:
    data = _shapefile_zip(
        {
            "ext_f_c_0100": [box(700_000, 730_000, 701_000, 731_000)],
            "ext_f_c_1000": [box(700_000, 730_000, 702_000, 732_000)],
        }
    )
    df = geo.read_shapefile_zip(data)
    assert sorted(df["return_period"].tolist()) == [100.0, 1000.0]
    g = shapely.from_wkb(df["geometry"].to_numpy())
    assert all(shapely.is_valid(g))


def test_read_shapefile_zip_projects_lonlat() -> None:
    data = _shapefile_zip({"x_0100": [box(-6.3, 53.3, -6.2, 53.4)]})
    df = geo.read_shapefile_zip(data)
    b = shapely.total_bounds(shapely.from_wkb(df["geometry"].to_numpy()))
    assert geo.looks_like(tuple(b)) == "itm"


def _layer(name: str, use: str) -> geo.GeoLayer:
    return geo.GeoLayer(
        name=name,
        kind="arcgis",
        use=use,  # type: ignore[arg-type]
        title=name,
        url="https://example.org/x",  # type: ignore[arg-type]
        publisher="test",
        licence="test",
    )


def _save(root: Path, name: str, use: str, df: pd.DataFrame) -> None:
    df = df.assign(geometry=shapely.to_wkb(df["geometry"].to_numpy()))
    geo._write(_layer(name, use), df, root, NOW, 0.0)


def _ms(day: str) -> pd.Timestamp:
    return pd.Timestamp(day, tz="UTC")


@pytest.fixture
def geo_root(tmp_path: Path) -> Path:
    site = box(700_000, 730_000, 701_000, 731_000)
    _save(
        tmp_path,
        "zoning_expired",
        "zoning",
        pd.DataFrame(
            {
                "ZONE_GZT": ["P1"],
                "PLAN_FROM": [_ms("2010-01-01")],
                "PLAN_TO": [_ms("2020-12-31")],
                "CURRENT_PLAN": [0],
                "geometry": [site],
            }
        ),
    )
    _save(
        tmp_path,
        "zoning_current",
        "zoning",
        pd.DataFrame(
            {
                "ZONE_GZT": ["R1"],
                "PLAN_FROM": [_ms("2022-03-01")],
                "PLAN_TO": [_ms("2028-03-01")],
                "CURRENT_PLAN": [1],
                "geometry": [site],
            }
        ),
    )
    _save(
        tmp_path,
        "flood_river_cfram",
        "flood",
        pd.DataFrame(
            {
                "source_file": ["f_0100", "f_1000"],
                "return_period": [100.0, 1000.0],
                "geometry": [
                    box(700_000, 730_000, 700_200, 730_200),
                    box(700_000, 730_000, 700_600, 730_600),
                ],
            }
        ),
    )
    _save(
        tmp_path,
        "rzlt_2026",
        "rzlt",
        pd.DataFrame({"geometry": [box(700_800, 730_800, 701_000, 731_000)]}),
    )
    return tmp_path


def test_geo_features_use_the_plan_in_force_at_filing(geo_root: Path) -> None:
    rows = pd.DataFrame(
        {
            "x": [700_100, 700_500, 700_900, 700_100, 650_000, np.nan],
            "y": [730_100, 730_500, 730_900, 730_100, 700_000, np.nan],
            "received": pd.to_datetime(
                [
                    "2018-05-01",
                    "2023-05-01",
                    "2026-02-01",
                    "2021-06-01",
                    "2023-01-01",
                    "2023-01-01",
                ],
                utc=True,
            ),
        },
        index=[10, 11, 12, 13, 14, 15],
    )
    out, card = geo.geo_features(rows, geo_root)
    assert out.index.tolist() == rows.index.tolist()
    # Same spot, different filing dates: the expired plan for 2018, the current one for 2023,
    # nothing in force in the 2021 gap between plans.
    assert out.loc[10, "zone_group"] == "rural"
    assert out.loc[11, "zone_group"] == "residential_new"
    assert out.loc[12, "zone_gzt"] == "R1"
    assert out.loc[13, "zone_group"] == "unknown"
    assert out.loc[14, "zone_group"] == "unknown"
    assert out.loc[15, "zone_group"] == "unknown"
    assert out["flood_zone"].tolist()[:3] == ["A", "B", "none"]
    assert out.loc[10, "flood_a"] == 1.0
    assert out.loc[11, "flood_a"] == 0.0
    assert out.loc[11, "flood_b"] == 1.0
    assert out["on_rzlt"].tolist() == [0.0, 0.0, 1.0, 0.0, 0.0, 0.0]
    assert set(card["layers"]) == {
        "zoning_expired",
        "zoning_current",
        "flood_river_cfram",
        "rzlt_2026",
    }


def test_geo_features_without_layers_are_unknown() -> None:
    rows = pd.DataFrame({"x": [700_000.0], "y": [730_000.0], "received": [_ms("2024-01-01")]})
    out, card = geo.geo_features(rows, None)
    assert out.loc[0, "zone_group"] == "unknown"
    assert np.isnan(out.loc[0, "flood_a"])
    assert "note" in card


class FakeClient:
    def __init__(self, features: list[dict[str, Any]]) -> None:
        self.features = features
        self.calls: list[dict[str, Any]] = []

    def layer_info(self) -> LayerInfo:
        return LayerInfo(
            name="GZT",
            fields=(
                FieldInfo("OBJECTID", "esriFieldTypeOID"),
                FieldInfo("ZONE_GZT", "esriFieldTypeString"),
                FieldInfo("PLAN_FROM", "esriFieldTypeDate"),
            ),
            max_record_count=2000,
            supports_pagination=True,
            object_id_field="OBJECTID",
            geometry_type="esriGeometryPolygon",
        )

    def iter_pages(self, **kw: Any) -> Any:
        self.calls.append(kw)
        yield self.features


def test_download_arcgis_layer_keeps_shapes_and_dates(tmp_path: Path) -> None:
    ring = [
        [700_000, 730_000],
        [700_000, 731_000],
        [701_000, 731_000],
        [701_000, 730_000],
        [700_000, 730_000],
    ]
    client = FakeClient(
        [
            {
                "attributes": {"OBJECTID": 1, "ZONE_GZT": "R1", "PLAN_FROM": 1_646_092_800_000},
                "geometry": {"rings": [ring]},
            },
            {"attributes": {"OBJECTID": 2, "ZONE_GZT": "G1", "PLAN_FROM": None}, "geometry": None},
        ]
    )
    layer = _layer("zoning_current", "zoning").model_copy(
        update={"fields": ["ZONE_GZT", "PLAN_FROM", "NOT_THERE"]}
    )
    path = geo.download_arcgis_layer(layer, tmp_path, client=client, now=NOW)  # type: ignore[arg-type]
    df = pd.read_parquet(path)
    assert len(df) == 1  # the shape-less feature is dropped
    assert df.loc[0, "PLAN_FROM"] == pd.Timestamp("2022-03-01", tz="UTC")
    assert client.calls[0]["out_sr"] == geo.ITM
    assert client.calls[0]["extra"]["maxAllowableOffset"] == 1.0
    assert (path.parent / "manifest.json").exists()


def test_download_arcgis_layer_refuses_non_itm(tmp_path: Path) -> None:
    ring = [[-6.3, 53.3], [-6.3, 53.4], [-6.2, 53.4], [-6.2, 53.3], [-6.3, 53.3]]
    client = FakeClient([{"attributes": {"OBJECTID": 1}, "geometry": {"rings": [ring]}}])
    with pytest.raises(Exception, match="not in ITM"):
        geo.download_arcgis_layer(
            _layer("zoning_current", "zoning"), tmp_path, client=client, now=NOW
        )  # type: ignore[arg-type]


def test_config_lists_every_layer() -> None:
    layers = geo.load_geo_layers()
    assert {"zoning_current", "zoning_expired", "rzlt_2026", "flood_river_cfram"} <= set(layers)
    assert all(lay.licence for lay in layers.values())
    assert {lay.use for lay in layers.values()} == {"zoning", "rzlt", "flood"}


def test_read_shapefile_zip_uses_the_prj() -> None:
    import pyproj

    wkt = pyproj.CRS.from_epsg(29902).to_wkt("WKT1_ESRI")
    # Irish Grid square around Dublin's Spire (E 315904, N 234671 in Irish Grid).
    data = _shapefile_zip({"x_0100": [box(315_800, 234_600, 316_000, 234_800)]}, prj=wkt)
    df = geo.read_shapefile_zip(data)
    g = shapely.from_wkb(df["geometry"].to_numpy())[0]
    assert shapely.Point(715_830, 734_697).within(g)


def test_read_shapefile_zip_drops_shapes_outside_ireland() -> None:
    data = _shapefile_zip(
        {
            "x_1000": [
                box(700_000, 730_000, 701_000, 731_000),
                box(0, 0, 10, 10),
                box(700_100, 730_100, 700_300, 730_300),
            ]
        }
    )
    df = geo.read_shapefile_zip(data)
    assert len(df) == 2


def test_rings_survive_bad_council_geometry() -> None:
    bowtie = [[0, 0], [0, 10], [10, 0], [10, 10], [0, 0]]  # crosses itself
    g = geo.rings_to_geometry([bowtie])
    assert g is not None
    assert g.geom_type in ("Polygon", "MultiPolygon")
    anticlockwise = [[0, 0], [10, 0], [10, 10], [0, 10], [0, 0]]  # wrong winding only
    g2 = geo.rings_to_geometry([anticlockwise])
    assert g2 is not None
    assert g2.area == pytest.approx(100)
    assert geo.guess_crs(np.array([box(700_000, 730_000, 700_010, 730_010)])) == geo.ITM
    assert geo.guess_crs(np.array([box(315_800, 234_600, 316_000, 234_800)])) == 29902
