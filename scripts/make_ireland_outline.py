"""Build static/ireland-itm.json: the island of Ireland's coastline in Irish Transverse Mercator.

Source: Natural Earth 1:10m land via the world-atlas npm package (public domain).
Run once; the output is committed. `python scripts/make_ireland_outline.py land-10m.json`
"""

from __future__ import annotations

import json
import math
import sys
from pathlib import Path

OUT = Path(__file__).resolve().parents[1] / "src/planning_alpha/api/static/ireland-itm.json"

# ITM (EPSG:2157): GRS80, transverse Mercator.
A, F = 6378137.0, 1 / 298.257222101
K0, LAT0, LON0, FE, FN = 0.99982, math.radians(53.5), math.radians(-8.0), 600000.0, 750000.0
E2 = F * (2 - F)
EP2 = E2 / (1 - E2)


def _m(phi: float) -> float:
    e4, e6 = E2 * E2, E2 * E2 * E2
    return A * (
        (1 - E2 / 4 - 3 * e4 / 64 - 5 * e6 / 256) * phi
        - (3 * E2 / 8 + 3 * e4 / 32 + 45 * e6 / 1024) * math.sin(2 * phi)
        + (15 * e4 / 256 + 45 * e6 / 1024) * math.sin(4 * phi)
        - (35 * e6 / 3072) * math.sin(6 * phi)
    )


M0 = _m(LAT0)


def to_itm(lon: float, lat: float) -> tuple[float, float]:
    phi, lam = math.radians(lat), math.radians(lon)
    n = A / math.sqrt(1 - E2 * math.sin(phi) ** 2)
    t = math.tan(phi) ** 2
    c = EP2 * math.cos(phi) ** 2
    a = (lam - LON0) * math.cos(phi)
    x = FE + K0 * n * (
        a + (1 - t + c) * a**3 / 6 + (5 - 18 * t + t * t + 72 * c - 58 * EP2) * a**5 / 120
    )
    y = FN + K0 * (
        _m(phi)
        - M0
        + n
        * math.tan(phi)
        * (
            a * a / 2
            + (5 - t + 9 * c + 4 * c * c) * a**4 / 24
            + (61 - 58 * t + t * t + 600 * c - 330 * EP2) * a**6 / 720
        )
    )
    return x, y


def decode(topo: dict) -> list[list[list[tuple[float, float]]]]:
    sx, sy = topo["transform"]["scale"]
    tx, ty = topo["transform"]["translate"]
    arcs = []
    for arc in topo["arcs"]:
        x = y = 0
        pts = []
        for dx, dy in arc:
            x += dx
            y += dy
            pts.append((x * sx + tx, y * sy + ty))
        arcs.append(pts)

    def ring(idx: list[int]) -> list[tuple[float, float]]:
        out: list[tuple[float, float]] = []
        for i in idx:
            pts = arcs[i] if i >= 0 else arcs[~i][::-1]
            out.extend(pts if not out else pts[1:])
        return out

    polys = []
    for geom in topo["objects"]["land"]["geometries"]:
        groups = geom["arcs"] if geom["type"] == "MultiPolygon" else [geom["arcs"]]
        for poly in groups:
            polys.append([ring(r) for r in poly])
    return polys


def main(path: str) -> None:
    topo = json.loads(Path(path).read_text())
    keep = []
    for poly in decode(topo):
        outer = poly[0]
        lons = [p[0] for p in outer]
        lats = [p[1] for p in outer]
        cx, cy = sum(lons) / len(lons), sum(lats) / len(lats)
        if max(lons) < -5.3 and cx > -11.0 and 51.2 < cy < 55.45 and min(lats) > 51.2:
            keep.append([[[round(v, 0) for v in to_itm(lon, lat)] for lon, lat in r] for r in poly])
    keep.sort(key=lambda p: -len(p[0]))
    OUT.write_text(
        json.dumps(
            {"crs": "EPSG:2157", "source": "Natural Earth 1:10m land", "polygons": keep},
            separators=(",", ":"),
        )
    )
    print(f"{len(keep)} polygons, {sum(len(r) for p in keep for r in p)} points -> {OUT}")
    print("Dublin check (should be about 715800, 734700):", to_itm(-6.2603, 53.3498))


if __name__ == "__main__":
    main(sys.argv[1])
