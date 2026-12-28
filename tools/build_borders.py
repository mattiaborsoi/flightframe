"""Build flightframe/render/borders.json, the country borders the route
map draws over the land.

    python tools/build_borders.py ne_50m_admin_0_boundary_lines_land.geojson

The input is Natural Earth's 1:50m land boundary lines (the same source
and scale as the coastlines: see build_land.py). Borders are thinned the
way the coasts are (Douglas-Peucker to the same tolerance, two decimals),
so a border still ends on the coast it runs to.

The output is a list of lines; a line is a flat list
[lon, lat, lon, lat, ...]. Only this script needs the big file.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

from build_land import TOLERANCE, simplify

OUT = Path(__file__).resolve().parent.parent / "flightframe/render/borders.json"


def main(path: str) -> int:
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    out, before, after = [], 0, 0
    for feature in data["features"]:
        geom = feature["geometry"]
        lines = ([geom["coordinates"]] if geom["type"] == "LineString"
                 else geom["coordinates"])
        for line in lines:
            before += len(line)
            pts = simplify([(float(p[0]), float(p[1])) for p in line], TOLERANCE)
            if len(pts) < 2:
                continue
            flat: list[float] = []
            for x, y in pts:
                flat += [round(x, 2), round(y, 2)]
            out.append(flat)
            after += len(pts)
    out.sort(key=lambda line: -len(line))
    OUT.write_text(json.dumps(out, separators=(",", ":")), encoding="utf-8")
    print(f"{before} points -> {len(out)} lines, {after} points, "
          f"{OUT.stat().st_size // 1024} KB")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1]))
