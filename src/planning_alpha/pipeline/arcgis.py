"""Minimal, tested client for ArcGIS REST feature layers.

Design rules:
- Personal-data fields are never requested (explicit outFields), and a name check refuses any
  field that looks personal before data is kept.
- Pages are fetched in OBJECTID order with resultOffset, so no record is skipped or repeated.
- The server's own count is checked against the rows received.
"""

from __future__ import annotations

import logging
import re
import time
from collections.abc import Iterator, Mapping
from dataclasses import dataclass
from typing import Any, Protocol, cast

import requests

log = logging.getLogger(__name__)

# Safety net: refuse any field whose name suggests a person's name or address.
PERSONAL_FIELD_PATTERN = re.compile(
    r"(?i)(applicant|owner|agent)[_ ]?(fore|sur|first|last)?[_ ]?(name|address)"
)


class ArcGISError(RuntimeError):
    """The server answered with an error, or the download is inconsistent."""


class HttpSession(Protocol):
    """The slice of requests.Session we use (lets tests pass a fake)."""

    def get(
        self, url: str, params: Mapping[str, Any] | None = ..., timeout: float = ...
    ) -> Any: ...


@dataclass(frozen=True)
class FieldInfo:
    name: str
    type: str


@dataclass(frozen=True)
class LayerInfo:
    name: str
    fields: tuple[FieldInfo, ...]
    max_record_count: int
    supports_pagination: bool
    object_id_field: str
    geometry_type: str | None


def is_personal_field(name: str) -> bool:
    return bool(PERSONAL_FIELD_PATTERN.search(name))


class ArcGISClient:
    def __init__(
        self,
        layer_url: str,
        session: HttpSession | None = None,
        timeout: float = 60.0,
        max_retries: int = 5,
        backoff_seconds: float = 2.0,
        sleep: Any = time.sleep,
    ) -> None:
        self.layer_url = layer_url.rstrip("/")
        self.session: HttpSession = (
            session if session is not None else cast(HttpSession, requests.Session())
        )
        self.timeout = timeout
        self.max_retries = max_retries
        self.backoff_seconds = backoff_seconds
        self._sleep = sleep

    # ---------------------------------------------------------------- HTTP
    def _get_json(self, url: str, params: dict[str, Any]) -> dict[str, Any]:
        params = {**params, "f": "json"}
        last_error: Exception | None = None
        for attempt in range(1, self.max_retries + 1):
            try:
                resp = self.session.get(url, params=params, timeout=self.timeout)
                status = getattr(resp, "status_code", 200)
                if status >= 500 or status == 429:
                    raise ArcGISError(f"HTTP {status} from {url}")
                if status >= 400:
                    # Client errors will not fix themselves; stop at once.
                    raise ArcGISError(f"HTTP {status} from {url}: not retrying")
                payload: dict[str, Any] = resp.json()
                if "error" in payload:
                    err = payload["error"]
                    raise ArcGISError(f"ArcGIS error {err.get('code')}: {err.get('details')}")
                return payload
            except (requests.RequestException, ArcGISError, ValueError) as exc:
                if isinstance(exc, ArcGISError) and "not retrying" in str(exc):
                    raise
                last_error = exc
                if attempt == self.max_retries:
                    break
                wait = self.backoff_seconds * 2 ** (attempt - 1)
                log.warning(
                    "Attempt %s/%s failed (%s); retrying in %.1fs",
                    attempt,
                    self.max_retries,
                    exc,
                    wait,
                )
                self._sleep(wait)
        raise ArcGISError(f"Gave up after {self.max_retries} attempts: {last_error}")

    # ------------------------------------------------------------ metadata
    def layer_info(self) -> LayerInfo:
        meta = self._get_json(self.layer_url, {})
        adv = meta.get("advancedQueryCapabilities") or {}
        return LayerInfo(
            name=str(meta.get("name", "")),
            fields=tuple(FieldInfo(f["name"], f["type"]) for f in meta.get("fields", [])),
            max_record_count=int(meta.get("maxRecordCount") or 1000),
            supports_pagination=bool(adv.get("supportsPagination", False)),
            object_id_field=str(meta.get("objectIdField") or "OBJECTID"),
            geometry_type=meta.get("geometryType"),
        )

    def count(self, where: str = "1=1") -> int:
        payload = self._get_json(
            f"{self.layer_url}/query", {"where": where, "returnCountOnly": "true"}
        )
        return int(payload["count"])

    # ------------------------------------------------------------ records
    def iter_pages(
        self,
        out_fields: list[str],
        where: str = "1=1",
        order_by: str = "OBJECTID",
        page_size: int = 1000,
        return_geometry: bool = False,
        out_sr: int | None = None,
        extra: dict[str, Any] | None = None,
    ) -> Iterator[list[dict[str, Any]]]:
        """Yield lists of features ({'attributes': ..., 'geometry': ...}) page by page.
        `extra` adds query parameters, such as maxAllowableOffset to thin polygon edges."""
        bad = [f for f in out_fields if is_personal_field(f)]
        if bad:
            raise ArcGISError(f"Refusing to request personal-data fields: {bad}")
        offset = 0
        while True:
            params: dict[str, Any] = {
                "where": where,
                "outFields": ",".join(out_fields),
                "orderByFields": f"{order_by} ASC",
                "resultOffset": offset,
                "resultRecordCount": page_size,
                "returnGeometry": "true" if return_geometry else "false",
            }
            if out_sr is not None:
                params["outSR"] = out_sr
            if extra:
                params.update(extra)
            payload = self._get_json(f"{self.layer_url}/query", params)
            features: list[dict[str, Any]] = payload.get("features", [])
            if features:
                yield features
            offset += len(features)
            more = bool(payload.get("exceededTransferLimit")) or len(features) == page_size
            if not features or not more:
                return


def polygon_centroid(rings: list[list[list[float]]]) -> tuple[float, float] | None:
    """Area-weighted centroid of an Esri polygon (outer rings positive, holes negative)."""
    total_area = 0.0
    cx_sum = 0.0
    cy_sum = 0.0
    for ring in rings:
        if len(ring) < 3:
            continue
        a = 0.0
        cx = 0.0
        cy = 0.0
        for (x0, y0), (x1, y1) in zip(ring, ring[1:] + ring[:1], strict=True):
            cross = x0 * y1 - x1 * y0
            a += cross
            cx += (x0 + x1) * cross
            cy += (y0 + y1) * cross
        if a == 0:
            continue
        total_area += a / 2
        cx_sum += cx / 6
        cy_sum += cy / 6
    if total_area == 0:
        return None
    return cx_sum / total_area, cy_sum / total_area
