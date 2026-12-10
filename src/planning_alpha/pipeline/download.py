"""Download a full, dated snapshot of an ArcGIS layer to Parquet plus a manifest.

Output layout (one folder per source per UTC day):

    data/raw/<source>/<YYYY-MM-DD>/<source>.parquet
    data/raw/<source>/<YYYY-MM-DD>/manifest.json

Raw values are kept as the server sends them, except that:
- personal-data fields are never requested;
- Esri dates (epoch milliseconds) become timezone-aware UTC timestamps;
- polygon geometry is reduced to an ITM centroid (itm_x, itm_y).
"""

from __future__ import annotations

import hashlib
import json
import logging
import time
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from planning_alpha.config import SourceConfig
from planning_alpha.pipeline.arcgis import (
    ArcGISClient,
    ArcGISError,
    is_personal_field,
    polygon_centroid,
)

log = logging.getLogger(__name__)

ESRI_TO_PANDAS: dict[str, str] = {
    "esriFieldTypeOID": "Int64",
    "esriFieldTypeInteger": "Int64",
    "esriFieldTypeSmallInteger": "Int64",
    "esriFieldTypeDouble": "float64",
    "esriFieldTypeSingle": "float64",
    "esriFieldTypeString": "string",
    "esriFieldTypeGUID": "string",
    "esriFieldTypeGlobalID": "string",
}

# Rows can change while a large layer downloads. Allow this much drift before failing.
COUNT_TOLERANCE = 0.001


@dataclass(frozen=True)
class SnapshotResult:
    source: str
    parquet_path: Path
    manifest_path: Path
    rows: int


MIN_DATE_MS = -2_208_988_800_000  # 1900-01-01
MAX_DATE_MS = 4_102_444_800_000  # 2100-01-01


def epoch_ms_to_utc(values: pd.Series) -> pd.Series:
    """Esri epoch milliseconds to UTC timestamps. Council typos can hold years like 20201 or
    0201: anything outside 1900-2100 becomes blank. Plain numpy, so no overflow is possible."""
    ms = pd.to_numeric(values, errors="coerce").to_numpy(dtype="float64", na_value=np.nan)
    ok = np.isfinite(ms) & (ms >= MIN_DATE_MS) & (ms <= MAX_DATE_MS)
    arr = (
        np.where(ok, np.round(np.where(ok, ms, 0.0)), 0.0).astype("int64").astype("datetime64[ms]")
    )
    arr[~ok] = np.datetime64("NaT", "ms")
    return pd.Series(arr, index=values.index).dt.tz_localize("UTC")


def _to_frame(
    features: list[dict[str, Any]],
    field_types: dict[str, str],
    with_centroid: bool,
) -> pd.DataFrame:
    records: list[dict[str, Any]] = []
    for feat in features:
        row = dict(feat.get("attributes") or {})
        if with_centroid:
            geom = feat.get("geometry") or {}
            if "x" in geom and "y" in geom:  # point layer
                centroid = (geom["x"], geom["y"]) if geom["x"] is not None else None
            else:
                centroid = polygon_centroid(geom.get("rings") or [])
            row["itm_x"], row["itm_y"] = centroid if centroid else (None, None)
        records.append(row)
    df = pd.DataFrame.from_records(records)
    for name, esri_type in field_types.items():
        if name not in df.columns:
            df[name] = pd.Series([None] * len(df), dtype="object")
        if esri_type == "esriFieldTypeDate":
            df[name] = epoch_ms_to_utc(df[name])
        elif esri_type in ESRI_TO_PANDAS:
            df[name] = df[name].astype(ESRI_TO_PANDAS[esri_type])
    if with_centroid:
        df["itm_x"] = df["itm_x"].astype("float64")
        df["itm_y"] = df["itm_y"].astype("float64")
    ordered = [c for c in field_types if c in df.columns]
    extra = [c for c in df.columns if c not in field_types]
    return df[ordered + extra]


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def download_snapshot(
    source: SourceConfig,
    out_root: Path,
    client: ArcGISClient | None = None,
    now: datetime | None = None,
) -> SnapshotResult:
    """Download every record of `source` into a dated folder under `out_root`."""
    started = time.monotonic()
    now = now or datetime.now(UTC)
    client = client or ArcGISClient(str(source.url))

    info = client.layer_info()
    if not info.supports_pagination:
        raise ArcGISError(f"{source.name}: layer does not support pagination")

    dropped = [f.name for f in info.fields if f.name in source.drop_fields]
    personal = [f.name for f in info.fields if is_personal_field(f.name)]
    unlisted_personal = sorted(set(personal) - set(source.drop_fields))
    if unlisted_personal:
        # A new personal field appeared on the server: drop it too, and say so loudly.
        log.warning(
            "%s: dropping unlisted personal-looking fields %s", source.name, unlisted_personal
        )
    skip = set(source.drop_fields) | set(personal)
    keep = [f for f in info.fields if f.name not in skip and f.type != "esriFieldTypeGeometry"]
    field_types = {f.name: f.type for f in keep}

    page_size = min(source.page_size, info.max_record_count)
    expected = client.count()
    frames: list[pd.DataFrame] = []
    for page in client.iter_pages(
        out_fields=list(field_types),
        order_by=source.order_by,
        page_size=page_size,
        return_geometry=source.return_geometry,
        out_sr=source.out_sr,
    ):
        frames.append(_to_frame(page, field_types, with_centroid=source.return_geometry))
        log.info("%s: %s rows so far", source.name, sum(len(f) for f in frames))

    df = (
        pd.concat(frames, ignore_index=True)
        if frames
        else _to_frame([], field_types, with_centroid=source.return_geometry)
    )
    oid = info.object_id_field
    if oid in df.columns and df[oid].duplicated().any():
        raise ArcGISError(f"{source.name}: duplicate {oid} values; pagination went wrong")
    if expected and abs(len(df) - expected) / expected > COUNT_TOLERANCE:
        raise ArcGISError(f"{source.name}: server counted {expected} rows but we got {len(df)}")
    leaked = [c for c in df.columns if is_personal_field(c)]
    if leaked:
        raise ArcGISError(f"{source.name}: personal-data columns present: {leaked}")

    day = now.strftime("%Y-%m-%d")
    folder = out_root / source.name / day
    folder.mkdir(parents=True, exist_ok=True)
    parquet_path = folder / f"{source.name}.parquet"
    df.to_parquet(parquet_path, index=False)

    manifest = {
        "source": source.name,
        "title": source.title,
        "url": str(source.url),
        "publisher": source.publisher,
        "licence": source.licence,
        "snapshot_utc": now.isoformat(timespec="seconds"),
        "rows": len(df),
        "server_count": expected,
        "fields": field_types,
        "dropped_fields": sorted(set(dropped) | set(personal)),
        "parquet_sha256": _sha256(parquet_path),
        "seconds": round(time.monotonic() - started, 1),
        "window_note": source.window_note,
    }
    manifest_path = folder / "manifest.json"
    manifest_path.write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    log.info("%s: saved %s rows to %s", source.name, len(df), parquet_path)
    return SnapshotResult(source.name, parquet_path, manifest_path, len(df))


def latest_snapshot(root: Path, source: str) -> Path:
    """Path to the newest <source>.parquet under root/<source>/<date>/."""
    folders = sorted(p for p in (root / source).glob("????-??-??") if p.is_dir())
    for folder in reversed(folders):
        candidate = folder / f"{source}.parquet"
        if candidate.exists():
            return candidate
    raise FileNotFoundError(f"No snapshot for '{source}' under {root}")
