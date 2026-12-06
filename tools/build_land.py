"""Build flightframe/render/land.json, the coastlines the route map draws.

    python tools/build_land.py ne_50m_land.geojson

The input is Natural Earth's 1:50m land (naturalearthdata.com; the GeoJSON
is in github.com/nvkelso/natural-earth-vector under geojson/). It is 1.6 MB
and far more detailed than a 1028-pixel map can show, so this thins it:

  * each ring is simplified (Douglas-Peucker) to TOLERANCE degrees, about
    three pixels at the tightest zoom the posters use;
  * islands too small to draw as more than a speck are dropped;
  * coordinates are rounded to two decimals, about a kilometre.

The output is a list of polygons; a polygon is a list of rings (the first
the coast, any others holes such as the Caspian); a ring is a flat list
[lon, lat, lon, lat, ...]. Only this script needs the big file: the result
is committed, so a render never touches the network.
"""
from __future__ import annotations

import json
import math
import sys
from pathlib import Path

TOLERANCE = 0.08          # degrees
MIN_DIAGONAL = 0.35       # degrees: a ring whose bounding box is smaller goes
OUT = Path(__file__).resolve().parent.parent / "flightframe/render/land.json"


def simplify(ring: list[tuple[float, float]], tol: float) -> list[tuple[float, float]]:
    """Douglas-Peucker, iteratively (the big rings are 10,000 points)."""
    if len(ring) < 5:
        return ring
    keep = [False] * len(ring)
    keep[0] = keep[-1] = True
    # A closed ring's two ends are the same point, which gives the first
    # split no chord to measure from: pin the farthest point from the start.
    far = max(range(len(ring)), key=lambda i: (ring[i][0] - ring[0][0]) ** 2
              + (ring[i][1] - ring[0][1]) ** 2)
    keep[far] = True
    stack = [(0, far), (far, len(ring) - 1)]
    while stack:
        a, b = stack.pop()
        if b - a < 2:
            continue
        ax, ay = ring[a]
        bx, by = ring[b]
        dx, dy = bx - ax, by - ay
        norm = (dx * dx + dy * dy) ** 0.5
        worst, at = 0.0, None
        for i in range(a + 1, b):
            px, py = ring[i]
            if norm:
                dist = abs(dy * (px - ax) - dx * (py - ay)) / norm
            else:
                dist = ((px - ax) ** 2 + (py - ay) ** 2) ** 0.5
            if dist > worst:
                worst, at = dist, i
        if at is not None and worst > tol:
            keep[at] = True
            stack += [(a, at), (at, b)]
    return [p for p, k in zip(ring, keep) if k]


def main(path: str) -> int:
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    polygons = []
    for feature in data["features"]:
        geom = feature["geometry"]
        polygons += ([geom["coordinates"]] if geom["type"] == "Polygon"
                     else geom["coordinates"])
    out, before, after = [], 0, 0
    for rings in polygons:
        kept = []
        for n, ring in enumerate(rings):
            before += len(ring)
            pts = [(float(x), float(y)) for x, y in ring]
            xs, ys = [p[0] for p in pts], [p[1] for p in pts]
            if math.hypot(max(xs) - min(xs),
                          max(ys) - min(ys)) < MIN_DIAGONAL:
                if n == 0:
                    break               # a speck of an island: skip it all
                continue                # a speck of a lake: fill it in
            pts = simplify(pts, TOLERANCE)
            if len(pts) < 4:
                if n == 0:
                    break
                continue
            flat: list[float] = []
            for x, y in pts:
                flat += [round(x, 2), round(y, 2)]
            kept.append(flat)
            after += len(pts)
        if kept:
            out.append(kept)
    out.sort(key=lambda rings: -len(rings[0]))
    OUT.write_text(json.dumps(out, separators=(",", ":")), encoding="utf-8")
    print(f"{len(polygons)} polygons, {before} points -> "
          f"{len(out)} polygons, {after} points, {OUT.stat().st_size // 1024} KB")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1]))
