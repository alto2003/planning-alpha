"""Map layers joined to every scheme's location.

- Zoning: the Generalised Zoning Type (GZT) of the development plan in force on the day the
  scheme was filed (current plus expired plans, so older schemes are not judged by a plan
  adopted after their decision).
- Serviced land: whether the site sits on the 2026 Residential Zoned Land Tax map. Shown as a
  site fact only; the map is drawn after the decisions the model learns from.
- Flood: whether the site sits inside an OPW flood extent. Zone A = 1-in-100-year river or
  1-in-200-year coastal flood; zone B = 1-in-1000-year. Physical hazard, so no look-ahead.

Downloads (run by the weekly GitHub job; config/geo.yaml lists the layers):

    data/geo/<layer>/<YYYY-MM-DD>/<layer>.parquet   attributes + geometry as WKB, ITM metres
    data/geo/<layer>/<YYYY-MM-DD>/manifest.json

The join is a point-in-polygon test per scheme on an STR-tree index.
"""

from __future__ import annotations

import io
import json
import logging
import re
import tempfile
import time
import zipfile
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal

import numpy as np
import pandas as pd
import pyproj
import requests
import shapefile
import shapely
import yaml
from pydantic import BaseModel, HttpUrl
from shapely.geometry import Polygon, shape

from planning_alpha.config import REPO_ROOT
from planning_alpha.pipeline.arcgis import ArcGISClient, ArcGISError, is_personal_field
from planning_alpha.pipeline.download import epoch_ms_to_utc, latest_snapshot

log = logging.getLogger(__name__)

GEO_FILE = REPO_ROOT / "config" / "geo.yaml"
ITM = 2157
# Bounding box of the island of Ireland in ITM metres, with a margin.
ITM_X = (380_000.0, 800_000.0)
ITM_Y = (480_000.0, 1_000_000.0)

GEO_COLUMNS = ["zone_gzt", "zone_group", "flood_zone", "flood_a", "flood_b", "on_rzlt"]

# GZT code prefix -> the group the model sees. R2 (existing residential) is kept apart from
# R1/R3 (new or mixed residential): infill and new estates face different objections.
ZONE_GROUPS: list[tuple[str, str]] = [
    ("R1", "residential_new"),
    ("R3", "residential_new"),
    ("R2", "residential_existing"),
    ("R4", "reserve"),
    ("O", "reserve"),
    ("M", "centre_mixed"),
    ("C", "commercial"),
    ("S", "community"),
    ("G", "green"),
    ("P", "rural"),
    ("N", "infrastructure"),
]


class GeoLayer(BaseModel):
    name: str
    kind: Literal["arcgis", "shapefile_zip"]
    use: Literal["zoning", "rzlt", "flood"]
    title: str
    url: HttpUrl
    publisher: str
    licence: str
    licence_url: HttpUrl | None = None
    fields: list[str] = []
    max_offset_m: float = 1.0
    note: str = ""


def load_geo_layers(path: Path = GEO_FILE) -> dict[str, GeoLayer]:
    raw: dict[str, Any] = yaml.safe_load(path.read_text(encoding="utf-8"))
    return {n: GeoLayer(name=n, **spec) for n, spec in raw.get("layers", {}).items()}


def zone_group(code: Any) -> str:
    if code is None or pd.isna(code):
        return "unknown"
    c = str(code).strip().upper()
    for prefix, group in ZONE_GROUPS:
        if c.startswith(prefix):
            return group
    return "other"


# ----------------------------------------------------------------------------- geometry
_A, _F = 6378137.0, 1 / 298.257222101
_K0, _LAT0, _LON0, _FE, _FN = 0.99982, np.radians(53.5), np.radians(-8.0), 600000.0, 750000.0
_E2 = _F * (2 - _F)
_EP2 = _E2 / (1 - _E2)


def _meridian(phi: np.ndarray) -> np.ndarray:
    e4, e6 = _E2 * _E2, _E2**3
    return np.asarray(
        _A
        * (
            (1 - _E2 / 4 - 3 * e4 / 64 - 5 * e6 / 256) * phi
            - (3 * _E2 / 8 + 3 * e4 / 32 + 45 * e6 / 1024) * np.sin(2 * phi)
            + (15 * e4 / 256 + 45 * e6 / 1024) * np.sin(4 * phi)
            - (35 * e6 / 3072) * np.sin(6 * phi)
        ),
        dtype=float,
    )


def to_itm(lon: np.ndarray, lat: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """WGS84/ETRS89 degrees -> Irish Transverse Mercator metres (EPSG:2157), vectorised.
    Transverse Mercator series; under a millimetre across Ireland."""
    phi, lam = np.radians(np.asarray(lat, float)), np.radians(np.asarray(lon, float))
    n = _A / np.sqrt(1 - _E2 * np.sin(phi) ** 2)
    t = np.tan(phi) ** 2
    c = _EP2 * np.cos(phi) ** 2
    a = (lam - _LON0) * np.cos(phi)
    x = _FE + _K0 * n * (
        a + (1 - t + c) * a**3 / 6 + (5 - 18 * t + t * t + 72 * c - 58 * _EP2) * a**5 / 120
    )
    y = _FN + _K0 * (
        _meridian(phi)
        - _meridian(np.array(_LAT0))
        + n
        * np.tan(phi)
        * (
            a * a / 2
            + (5 - t + 9 * c + 4 * c * c) * a**4 / 24
            + (61 - 58 * t + t * t + 600 * c - 330 * _EP2) * a**6 / 720
        )
    )
    return x, y


def looks_like(bounds: tuple[float, float, float, float]) -> str:
    """'itm', 'lonlat' or 'unknown' from a layer's bounding box."""
    x0, y0, x1, y1 = bounds
    if ITM_X[0] <= x0 <= x1 <= ITM_X[1] and ITM_Y[0] <= y0 <= y1 <= ITM_Y[1]:
        return "itm"
    if -11.5 <= x0 <= x1 <= -5.0 and 51.0 <= y0 <= y1 <= 56.0:
        return "lonlat"
    return "unknown"


def guess_crs(geoms: np.ndarray) -> int | None:
    """EPSG code from where most shapes sit, for files without a .prj. One stray shape
    (a 0,0 sliver, say) cannot change the answer."""
    c = shapely.get_coordinates(shapely.point_on_surface(geoms))
    if not len(c):
        return None
    x, y = float(np.median(c[:, 0])), float(np.median(c[:, 1]))
    if ITM_X[0] <= x <= ITM_X[1] and ITM_Y[0] <= y <= ITM_Y[1]:
        return ITM
    if -11.5 <= x <= -5.0 and 51.0 <= y <= 56.0:
        return 4326
    if 0 <= x <= 380_000 and 0 <= y <= 480_000:
        return 29902  # Irish Grid (TM65)
    if -1_300_000 <= x <= -500_000 and 6_600_000 <= y <= 7_600_000:
        return 3857  # web Mercator
    return None


def to_itm_geoms(geoms: np.ndarray, source: Any) -> np.ndarray:
    """Reproject shapes from any CRS pyproj understands (EPSG code or .prj WKT) to ITM."""
    crs = pyproj.CRS.from_user_input(source)
    if crs.to_epsg() == ITM:
        return geoms
    tr = pyproj.Transformer.from_crs(crs, ITM, always_xy=True)
    return np.asarray(
        shapely.transform(geoms, lambda xy: np.column_stack(tr.transform(xy[:, 0], xy[:, 1]))),
        dtype=object,
    )


def inside_island(geoms: np.ndarray) -> np.ndarray:
    c = shapely.get_coordinates(shapely.point_on_surface(geoms))
    return np.asarray(
        (c[:, 0] >= ITM_X[0])
        & (c[:, 0] <= ITM_X[1])
        & (c[:, 1] >= ITM_Y[0])
        & (c[:, 1] <= ITM_Y[1])
    )


def _signed_area(ring: list[list[float]]) -> float:
    xy = np.asarray(ring, dtype=float)[:, :2]
    x, y = xy[:, 0], xy[:, 1]
    return float(0.5 * np.sum(x[:-1] * y[1:] - x[1:] * y[:-1]))


def _polygonal(g: shapely.Geometry) -> shapely.Geometry | None:
    """Keep only the area parts (make_valid can leave stray lines and points)."""
    if g is None or g.is_empty:
        return None
    if g.geom_type in ("Polygon", "MultiPolygon"):
        return g
    parts = [p for p in shapely.get_parts(g) if p.geom_type in ("Polygon", "MultiPolygon")]
    return shapely.union_all(parts) if parts else None


def rings_to_geometry(rings: list[list[list[float]]]) -> shapely.Geometry | None:
    """Esri polygon rings -> one valid geometry. Esri draws outer rings clockwise and holes
    anticlockwise; each ring is repaired on its own before outers are joined and holes cut,
    so a council's self-crossing boundary cannot sink the whole layer."""
    parts = [(r, _signed_area(r)) for r in rings if len(r) >= 4]
    if not parts:
        return None
    fixed = [(_polygonal(shapely.make_valid(Polygon(r))), a) for r, a in parts]
    fixed = [(g, a) for g, a in fixed if g is not None]
    if not fixed:
        return None
    outers = [g for g, a in fixed if a < 0]
    holes = [g for g, a in fixed if a > 0]
    if not outers:  # wrong winding throughout: treat every ring as an outer
        outers, holes = [g for g, _ in fixed], []
    try:
        geom = shapely.union_all(outers)
        if holes:
            geom = geom.difference(shapely.union_all(holes))
    except shapely.errors.GEOSException:
        geom = outers[0]
    if not geom.is_valid:
        geom = shapely.make_valid(geom)
    return _polygonal(geom)


# ----------------------------------------------------------------------------- download
def _write(
    layer: GeoLayer, df: pd.DataFrame, out_root: Path, now: datetime, started: float
) -> Path:
    folder = out_root / layer.name / now.strftime("%Y-%m-%d")
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"{layer.name}.parquet"
    df.to_parquet(path, index=False)
    geoms = shapely.from_wkb(df["geometry"].to_numpy()) if len(df) else np.array([])
    bounds = [round(float(v)) for v in shapely.total_bounds(geoms)] if len(df) else None
    manifest = {
        "layer": layer.name,
        "use": layer.use,
        "title": layer.title,
        "url": str(layer.url),
        "publisher": layer.publisher,
        "licence": layer.licence,
        "snapshot_utc": now.isoformat(timespec="seconds"),
        "rows": len(df),
        "crs": f"EPSG:{ITM}",
        "bounds_itm": bounds,
        "seconds": round(time.monotonic() - started, 1),
        "note": layer.note,
    }
    (folder / "manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    log.info("%s: saved %s shapes to %s", layer.name, len(df), path)
    return path


def download_arcgis_layer(
    layer: GeoLayer, out_root: Path, client: ArcGISClient | None = None, now: datetime | None = None
) -> Path:
    started = time.monotonic()
    now = now or datetime.now(UTC)
    client = client or ArcGISClient(str(layer.url), timeout=120.0)
    info = client.layer_info()
    have = {f.name: f.type for f in info.fields}
    fields = [f for f in layer.fields if f in have and not is_personal_field(f)]
    missing = sorted(set(layer.fields) - set(fields))
    if missing:
        log.warning("%s: fields not on the server, skipped: %s", layer.name, missing)
    oid = info.object_id_field
    rows: list[dict[str, Any]] = []
    bad_shapes = 0
    for page in client.iter_pages(
        out_fields=[oid, *fields],
        order_by=oid,
        page_size=min(500, info.max_record_count),
        return_geometry=True,
        out_sr=ITM,
        extra={"maxAllowableOffset": layer.max_offset_m, "geometryPrecision": 1},
    ):
        for feat in page:
            try:
                geom = rings_to_geometry((feat.get("geometry") or {}).get("rings") or [])
            except (shapely.errors.GEOSException, ValueError) as exc:
                bad_shapes += 1
                log.debug("%s: unusable shape skipped (%s)", layer.name, exc)
                continue
            if geom is None or geom.is_empty:
                continue
            attrs = feat.get("attributes") or {}
            rows.append({**{f: attrs.get(f) for f in [oid, *fields]}, "geometry": geom.wkb})
        log.info("%s: %s shapes so far", layer.name, len(rows))
    if bad_shapes:
        log.warning("%s: skipped %s unusable shapes", layer.name, bad_shapes)
    df = pd.DataFrame(rows, columns=[oid, *fields, "geometry"])
    for f in fields:
        if have[f] == "esriFieldTypeDate":
            df[f] = epoch_ms_to_utc(pd.to_numeric(df[f], errors="coerce"))
    if len(df):
        geoms = shapely.from_wkb(df["geometry"].to_numpy())
        if guess_crs(geoms) != ITM:
            raise ArcGISError(f"{layer.name}: shapes are not in ITM")
        keep = inside_island(geoms)
        if not keep.all():
            log.warning("%s: dropped %s shapes outside Ireland", layer.name, int((~keep).sum()))
            df = df[keep].reset_index(drop=True)
    return _write(layer, df, out_root, now, started)


def return_period(stem: str, record: dict[str, Any] | None = None) -> float | None:
    """Return period in years from a flood file name (…_0100, 1000yr) or its attributes."""
    for key, value in (record or {}).items():
        k = key.lower()
        try:
            v = float(value)
        except (TypeError, ValueError):
            continue
        if k.startswith(("rp", "return")) and v > 0:
            return v
        if k.startswith(("aep", "prob")) and 0 < v <= 100:
            return 100.0 / v
    found = re.findall(r"(\d{2,4})(?:yr|_?y)?(?!.*\d)", stem.lower())
    if found:
        return float(found[-1])
    return None


def read_shapefile_zip(data: bytes) -> pd.DataFrame:
    """Every polygon in every shapefile of a zip, as ITM WKB with its return period."""
    zf = zipfile.ZipFile(io.BytesIO(data))
    names = {n.lower(): n for n in zf.namelist()}
    frames = []
    for lower, name in names.items():
        if not lower.endswith(".shp"):
            continue
        base = lower[:-4]
        if base + ".dbf" not in names or base + ".shx" not in names:
            log.warning("skipping %s: no .dbf/.shx beside it", name)
            continue
        reader = shapefile.Reader(
            shp=io.BytesIO(zf.read(name)),
            shx=io.BytesIO(zf.read(names[base + ".shx"])),
            dbf=io.BytesIO(zf.read(names[base + ".dbf"])),
        )
        prj = (
            zf.read(names[base + ".prj"]).decode("utf-8", "replace")
            if base + ".prj" in names
            else None
        )
        stem = Path(name).stem
        geoms, rps = [], []
        for sr in reader.iterShapeRecords():
            if sr.shape.shapeType == shapefile.NULL:
                continue
            g = shape(sr.shape.__geo_interface__)
            if g.is_empty or g.geom_type not in ("Polygon", "MultiPolygon"):
                continue
            geoms.append(g)
            rps.append(return_period(stem, sr.record.as_dict()))
        if not geoms:
            continue
        arr = np.asarray(geoms, dtype=object)
        source: Any = prj or guess_crs(arr)
        if source is None:
            log.warning("skipping %s: no .prj and the coordinates are not recognised", name)
            continue
        try:
            arr = to_itm_geoms(arr, source)
        except pyproj.exceptions.CRSError as exc:
            guessed = guess_crs(arr)
            if guessed is None:
                log.warning("skipping %s: unreadable .prj (%s)", name, exc)
                continue
            arr = to_itm_geoms(arr, guessed)
        keep = inside_island(arr)
        if not keep.all():
            log.warning("%s: dropped %s shapes outside Ireland", name, int((~keep).sum()))
            arr, rps = arr[keep], [r for r, k in zip(rps, keep, strict=True) if k]
        if not len(arr):
            log.warning("skipping %s: nothing left inside Ireland", name)
            continue
        log.info("%s: %s shapes, CRS %s", name, len(arr), "from .prj" if prj else source)
        bad = ~shapely.is_valid(arr)
        if bad.any():
            arr[bad] = shapely.make_valid(arr[bad])
        frames.append(
            pd.DataFrame(
                {"source_file": stem, "return_period": rps, "geometry": shapely.to_wkb(arr)}
            )
        )
    if not frames:
        return pd.DataFrame(columns=["source_file", "return_period", "geometry"])
    return pd.concat(frames, ignore_index=True)


def download_shapefile_zip(
    layer: GeoLayer, out_root: Path, now: datetime | None = None, timeout: float = 600.0
) -> Path:
    started = time.monotonic()
    now = now or datetime.now(UTC)
    with tempfile.TemporaryFile() as tmp:
        with requests.get(str(layer.url), stream=True, timeout=timeout) as resp:
            resp.raise_for_status()
            for chunk in resp.iter_content(chunk_size=1 << 20):
                tmp.write(chunk)
        tmp.seek(0)
        df = read_shapefile_zip(tmp.read())
    return _write(layer, df, out_root, now, started)


def download_layer(layer: GeoLayer, out_root: Path) -> Path:
    if layer.kind == "arcgis":
        return download_arcgis_layer(layer, out_root)
    return download_shapefile_zip(layer, out_root)


# ----------------------------------------------------------------------------- join
def load_layer(root: Path, name: str) -> pd.DataFrame | None:
    try:
        path = latest_snapshot(root, name)
    except FileNotFoundError:
        return None
    df = pd.read_parquet(path)
    df["geometry"] = shapely.from_wkb(df["geometry"].to_numpy())
    return df


def containing(x: np.ndarray, y: np.ndarray, polygons: np.ndarray) -> tuple[np.ndarray, ...]:
    """(point index, polygon index) for every point inside a polygon. Missing points skip."""
    ok = np.flatnonzero(~(np.isnan(x) | np.isnan(y)))
    if not len(ok) or not len(polygons):
        return np.array([], dtype=int), np.array([], dtype=int)
    tree = shapely.STRtree(polygons)
    pts = shapely.points(x[ok], y[ok])
    pair = tree.query(pts, predicate="within")
    return ok[pair[0]], pair[1]


def _plan_date(z: pd.DataFrame, col: str) -> pd.Series:
    """Plan dates as naive UTC datetime64 (NaT when absent), for fast comparisons."""
    if col not in z:
        return pd.Series(pd.NaT, index=z.index, dtype="datetime64[ns]")
    return pd.to_datetime(z[col], utc=True, errors="coerce").dt.tz_localize(None)


def geo_features(rows: pd.DataFrame, root: Path | None) -> tuple[pd.DataFrame, dict[str, Any]]:
    """Zoning in force at filing, flood zone and RZLT flag for each row (same index)."""
    n = len(rows)
    out = pd.DataFrame(
        {
            "zone_gzt": pd.Series([None] * n, index=rows.index, dtype="string"),
            "zone_group": "unknown",
            "flood_zone": pd.Series([None] * n, index=rows.index, dtype="string"),
            "flood_a": np.nan,
            "flood_b": np.nan,
            "on_rzlt": np.nan,
        },
        index=rows.index,
    )
    card: dict[str, Any] = {"layers": {}}
    if root is None or not Path(root).exists():
        card["note"] = "no map layers: zoning, flood and RZLT left unknown"
        return out, card
    layers = load_geo_layers()
    x = rows["x"].to_numpy(dtype=float)
    y = rows["y"].to_numpy(dtype=float)
    pos = rows.index.to_numpy()
    by_use: dict[str, list[pd.DataFrame]] = {"zoning": [], "rzlt": [], "flood": []}
    for name, layer in layers.items():
        df = load_layer(Path(root), name)
        if df is None:
            continue
        by_use[layer.use].append(df)
        card["layers"][name] = {"rows": len(df), "licence": layer.licence}

    if by_use["zoning"]:
        z = pd.concat(by_use["zoning"], ignore_index=True)
        pi, gi = containing(x, y, z["geometry"].to_numpy())
        if len(pi):
            cand = pd.DataFrame({"pt": pi, "poly": gi})
            received = pd.to_datetime(rows["received"], utc=True).dt.tz_localize(None)
            cand["received"] = received.iloc[pi].to_numpy()
            cand["from"] = _plan_date(z, "PLAN_FROM").iloc[gi].to_numpy()
            cand["to"] = _plan_date(z, "PLAN_TO").iloc[gi].to_numpy()
            current = (
                pd.to_numeric(z["CURRENT_PLAN"], errors="coerce").fillna(0).to_numpy() == 1
                if "CURRENT_PLAN" in z
                else np.zeros(len(z), bool)
            )
            cand.loc[current[gi], "to"] = pd.NaT  # a current plan stays in force until replaced
            ok = (cand["from"].isna() | (cand["from"] <= cand["received"])) & (
                cand["to"].isna() | (cand["received"] <= cand["to"])
            )
            cand = cand[ok].sort_values("from", ascending=False, na_position="last")
            cand = cand.drop_duplicates("pt")
            codes = z["ZONE_GZT"].astype("string").to_numpy()[cand["poly"].to_numpy()]
            idx = pos[cand["pt"].to_numpy()]
            out.loc[idx, "zone_gzt"] = codes
            out.loc[idx, "zone_group"] = [zone_group(c) for c in codes]
        card["zoning_known_share"] = round(float((out["zone_group"] != "unknown").mean()), 4)

    if by_use["flood"]:
        f = pd.concat(by_use["flood"], ignore_index=True)
        pi, gi = containing(x, y, f["geometry"].to_numpy())
        rp = pd.to_numeric(f["return_period"], errors="coerce").to_numpy()[gi]
        a = np.zeros(n, bool)
        b = np.zeros(n, bool)
        b[pi] = True
        a[pi[np.nan_to_num(rp, nan=1e9) <= 200]] = True
        out["flood_a"] = a.astype(float)
        out["flood_b"] = b.astype(float)
        out["flood_zone"] = np.where(a, "A", np.where(b, "B", "none"))
        card["flood_a_share"] = round(float(a.mean()), 4)
        card["flood_b_share"] = round(float(b.mean()), 4)

    if by_use["rzlt"]:
        r = pd.concat(by_use["rzlt"], ignore_index=True)
        if "ZONE_SYMBOLOGY" in r:  # 3 and 4 mark land proposed to be taken off the map
            sym = pd.to_numeric(r["ZONE_SYMBOLOGY"], errors="coerce")
            r = r[~sym.isin([3, 4])].reset_index(drop=True)
        pi, _ = containing(x, y, r["geometry"].to_numpy())
        flag = np.zeros(n, float)
        flag[pi] = 1.0
        out["on_rzlt"] = flag
        card["on_rzlt_share"] = round(float(flag.mean()), 4)
    return out, card
