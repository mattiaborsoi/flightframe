"""A small route map for the posters, drawn without any map service.

Three things live here: a table of airport coordinates for when the dated
schedule has not supplied them, a great-circle route between two points,
and the world to draw it over: coastlines (land.json) and country borders
(borders.json), both thinned from Natural Earth by tools/build_land.py and
tools/build_borders.py. Nothing here touches the network, so a render is
the same on every machine and in every test.
"""
from __future__ import annotations

import json
import math
from pathlib import Path

from .. import canvas as canvas_mod
from .. import palette

DEG = math.pi / 180.0
RAD = 180.0 / math.pi
EARTH_KM = 6371.0

AIRPORT_COORDS: dict[str, tuple[float, float]] = {
    "LHR": (51.470, -0.454),
    "LGW": (51.148, -0.190),
    "STN": (51.885, 0.235),
    "LTN": (51.875, -0.368),
    "LCY": (51.505, 0.055),
    "MAN": (53.354, -2.275),
    "EDI": (55.950, -3.373),
    "GLA": (55.872, -4.433),
    "BRS": (51.383, -2.719),
    "DUB": (53.421, -6.270),
    "BSL": (47.590, 7.529),
    "ZRH": (47.465, 8.549),
    "GVA": (46.238, 6.109),
    "CDG": (49.010, 2.548),
    "ORY": (48.723, 2.379),
    "NCE": (43.658, 7.216),
    "LYS": (45.726, 5.091),
    "AMS": (52.309, 4.764),
    "BRU": (50.901, 4.484),
    "FRA": (50.033, 8.571),
    "MUC": (48.354, 11.786),
    "BER": (52.367, 13.503),
    "HAM": (53.630, 9.988),
    "DUS": (51.289, 6.767),
    "VIE": (48.110, 16.570),
    "PRG": (50.101, 14.260),
    "WAW": (52.166, 20.967),
    "BUD": (47.437, 19.256),
    "VCE": (45.505, 12.352),
    "TSF": (45.648, 12.194),
    "TRS": (45.828, 13.472),
    "FCO": (41.800, 12.239),
    "MXP": (45.631, 8.728),
    "LIN": (45.445, 9.277),
    "BGY": (45.674, 9.704),
    "BLQ": (44.535, 11.289),
    "FLR": (43.810, 11.205),
    "PSA": (43.684, 10.393),
    "NAP": (40.886, 14.291),
    "CTA": (37.467, 15.066),
    "PMO": (38.176, 13.091),
    "MAD": (40.472, -3.561),
    "BCN": (41.297, 2.078),
    "PMI": (39.552, 2.739),
    "AGP": (36.675, -4.499),
    "LIS": (38.781, -9.136),
    "OPO": (41.248, -8.681),
    "ATH": (37.936, 23.944),
    "IST": (41.275, 28.752),
    "CPH": (55.618, 12.656),
    "ARN": (59.652, 17.919),
    "OSL": (60.194, 11.100),
    "HEL": (60.317, 24.963),
    "KEF": (63.985, -22.606),
    "JFK": (40.640, -73.779),
    "EWR": (40.693, -74.169),
    "BOS": (42.366, -71.010),
    "IAD": (38.945, -77.456),
    "ORD": (41.979, -87.905),
    "ATL": (33.637, -84.428),
    "MIA": (25.793, -80.291),
    "DFW": (32.897, -97.038),
    "DEN": (39.862, -104.673),
    "LAX": (33.943, -118.408),
    "SFO": (37.619, -122.375),
    "SEA": (47.449, -122.309),
    "YYZ": (43.677, -79.631),
    "YUL": (45.471, -73.741),
    "YVR": (49.194, -123.184),
    "MEX": (19.436, -99.072),
    "DXB": (25.253, 55.364),
    "AUH": (24.433, 54.651),
    "DOH": (25.273, 51.608),
    "TLV": (32.011, 34.887),
    "CAI": (30.122, 31.406),
    "CMN": (33.368, -7.590),
    "JNB": (-26.139, 28.246),
    "CPT": (-33.965, 18.602),
    "ICN": (37.469, 126.451),
    "GMP": (37.558, 126.791),
    "TPE": (25.078, 121.233),
    "TSA": (25.070, 121.553),
    "HND": (35.552, 139.780),
    "NRT": (35.765, 140.386),
    "KIX": (34.427, 135.244),
    "PVG": (31.143, 121.805),
    "PEK": (40.080, 116.585),
    "HKG": (22.309, 113.915),
    "SIN": (1.350, 103.994),
    "BKK": (13.681, 100.747),
    "KUL": (2.746, 101.710),
    "DEL": (28.567, 77.103),
    "BOM": (19.089, 72.868),
    "SYD": (-33.946, 151.177),
    "MEL": (-37.673, 144.843),
    "AKL": (-37.008, 174.792),
    "GRU": (-23.432, -46.470),
    "EZE": (-34.822, -58.536),
    "BOG": (4.702, -74.147),
    "SCL": (-33.393, -70.786),
}

_LAND_FILE = Path(__file__).with_name("land.json")
_SPECK_PX = 24.0     # coastline shorter than this on the glass: not drawn
_LAND: list[tuple[tuple[float, float, float, float], list[list[float]]]] | None = None


def land() -> list[tuple[tuple[float, float, float, float], list[list[float]]]]:
    """The world's land as [(bounding box, rings)], loaded once.

    A ring is a flat [lon, lat, lon, lat, ...]; the first ring of a polygon
    is its coast and any others are holes (the Caspian). The box is
    (west, south, east, north), so a map can skip what it cannot see.
    Built from Natural Earth by tools/build_land.py.
    """
    global _LAND
    if _LAND is None:
        loaded = []
        try:
            polygons = json.loads(_LAND_FILE.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            polygons = []        # no coastlines is a plainer map, not a crash
        for rings in polygons:
            coast = rings[0]
            lons, lats = coast[0::2], coast[1::2]
            loaded.append(((min(lons), min(lats), max(lons), max(lats)), rings))
        _LAND = loaded
    return _LAND


_BORDERS_FILE = Path(__file__).with_name("borders.json")
_BORDER_MIN_PX = 28.0   # a border shorter than this on the glass: not drawn
_BORDER_DOT_PX = 6.0    # one dot this often along a border
_BORDERS: list[tuple[tuple[float, float, float, float], list[float]]] | None = None


def borders() -> list[tuple[tuple[float, float, float, float], list[float]]]:
    """Country borders over land as [(bounding box, line)], loaded once.

    A line is a flat [lon, lat, lon, lat, ...]. Built from Natural Earth
    by tools/build_borders.py.
    """
    global _BORDERS
    if _BORDERS is None:
        try:
            lines = json.loads(_BORDERS_FILE.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            lines = []           # no borders is a plainer map, not a crash
        _BORDERS = [((min(l[0::2]), min(l[1::2]), max(l[0::2]), max(l[1::2])), l)
                    for l in lines]
    return _BORDERS


def is_land(lat: float, lon: float) -> bool:
    """True when the point is on land, by the same outline the map draws."""
    for (west, south, east, north), rings in land():
        if not (west <= lon <= east and south <= lat <= north):
            continue
        inside = False
        for ring in rings:              # even-odd: a hole flips it back
            n = len(ring) // 2
            for i in range(n):
                x1, y1 = ring[2 * i], ring[2 * i + 1]
                j = (i + 1) % n
                x2, y2 = ring[2 * j], ring[2 * j + 1]
                if (y1 > lat) != (y2 > lat) and \
                        lon < x1 + (lat - y1) * (x2 - x1) / (y2 - y1):
                    inside = not inside
        if inside:
            return True
    return False


def lookup_airport(iata: str | None) -> tuple[float, float] | None:
    if not iata:
        return None
    return AIRPORT_COORDS.get(iata.strip().upper())


def haversine_km(a: tuple[float, float], b: tuple[float, float]) -> float:
    lat1, lon1 = a[0] * DEG, a[1] * DEG
    lat2, lon2 = b[0] * DEG, b[1] * DEG
    dlat, dlon = lat2 - lat1, lon2 - lon1
    h = math.sin(dlat / 2) ** 2 + math.cos(lat1) * math.cos(lat2) * math.sin(dlon / 2) ** 2
    return 2.0 * EARTH_KM * math.asin(min(1.0, math.sqrt(h)))


def great_circle_points(
    a: tuple[float, float], b: tuple[float, float], steps: int = 52
) -> list[tuple[float, float]]:
    lat1, lon1 = a[0] * DEG, a[1] * DEG
    lat2, lon2 = b[0] * DEG, b[1] * DEG
    x1, y1, z1 = math.cos(lat1) * math.cos(lon1), math.cos(lat1) * math.sin(lon1), math.sin(lat1)
    x2, y2, z2 = math.cos(lat2) * math.cos(lon2), math.cos(lat2) * math.sin(lon2), math.sin(lat2)
    dot = max(-1.0, min(1.0, x1 * x2 + y1 * y2 + z1 * z2))
    omega = math.acos(dot)
    pts: list[tuple[float, float]] = []
    for i in range(steps + 1):
        f = i / steps
        if omega < 1e-6:
            pts.append((a[0] + (b[0] - a[0]) * f, a[1] + (b[1] - a[1]) * f))
            continue
        sin_o = math.sin(omega)
        w1 = math.sin((1.0 - f) * omega) / sin_o
        w2 = math.sin(f * omega) / sin_o
        x = w1 * x1 + w2 * x2
        y = w1 * y1 + w2 * y2
        z = w1 * z1 + w2 * z2
        pts.append((math.atan2(z, math.hypot(x, y)) * RAD, math.atan2(y, x) * RAD))
    return pts


def _unwrap(points: list[tuple[float, float]]) -> list[tuple[float, float]]:
    """The same points with no jump of more than half a turn in longitude."""
    out: list[tuple[float, float]] = []
    for lat, lon in points:
        if out:
            lon += 360.0 * round((out[-1][1] - lon) / 360.0)
        out.append((lat, lon))
    return out


def route_progress(
    a: tuple[float, float],
    b: tuple[float, float],
    live_pos: tuple[float, float],
    steps: int = 100,
) -> float:
    """Project live_pos onto the unwrapped great-circle arc -> [0.0, 1.0].

    Single source of truth shared by the map's flown arc, map % badge, and
    lower progress bar whenever a fresh live position is present.
    """
    arc = _unwrap(great_circle_points(a, b, steps))
    mid_lon = arc[len(arc) // 2][1]
    u_lon = live_pos[1] + 360.0 * round((mid_lon - live_pos[1]) / 360.0)
    cos_lat = max(0.35, math.cos(live_pos[0] * DEG))
    best = min(
        range(len(arc)),
        key=lambda i: (arc[i][0] - live_pos[0]) ** 2
        + ((arc[i][1] - u_lon) * cos_lat) ** 2,
    )
    return best / float(steps)


def _grid_step(span: float) -> int:
    if span <= 12:
        return 5
    if span <= 32:
        return 10
    if span <= 75:
        return 15
    return 30


def render_route_map(
    c: canvas_mod.Canvas,
    *,
    x: float,
    y: float,
    width: float,
    height: float,
    origin_iata: str,
    dest_iata: str,
    origin_coords: tuple[float, float] | None = None,
    dest_coords: tuple[float, float] | None = None,
    progress: float | None = 0.0,
    live_pos: tuple[float, float] | None = None,
    heading: float | None = None,
    accent_hex: str = palette.HEX["green"],
    aircraft_body_hex: str = palette.PAPER,
    aircraft_shape=None,
    show_plane: bool = True,
    compact: bool = False,
    pattern_id: str = "ocean-stipple",
) -> None:
    """Draw a 6-ink Swiss cartographic great-circle map onto Canvas."""
    o = origin_coords or lookup_airport(origin_iata)
    d = dest_coords or lookup_airport(dest_iata)
    blue = palette.HEX["blue"]
    ink = palette.INK
    paper = palette.PAPER
    mono = canvas_mod.MONO

    if not o or not d:
        # Swiss technical range diagram when airport coordinates are unknown
        ix, iy, iw, ih = round(x), round(y), round(width), round(height)
        c.rect(ix, iy, iw, ih, paper, stroke=ink, stroke_width="4")
        for f in (0.25, 0.5, 0.75):
            gx = round(ix + iw * f)
            gy = round(iy + ih * f)
            c.line(gx, iy, gx, iy + ih, stroke=blue, width=2, stroke_dasharray="2 10")
            c.line(ix, gy, ix + iw, gy, stroke=blue, width=2, stroke_dasharray="2 10")
        x0, x1 = round(ix + 110), round(ix + iw - 110)
        base_y = round(iy + ih * 0.68)
        peak_y = round(iy + ih * 0.24)
        cx = (x0 + x1) / 2.0
        frac = max(0.0, min(1.0, progress or 0.0))
        # Calibrated quarter-tick range baseline
        c.line(x0, base_y, x1, base_y, stroke=blue, width=2)
        for q in (0.25, 0.5, 0.75):
            qx = round(x0 + (x1 - x0) * q)
            c.line(qx, base_y - 8, qx, base_y + 8, stroke=blue, width=2)
        # Planned quadratic arc + solid flown segment
        samples_xy = [
            (
                (1 - u) ** 2 * x0 + 2 * (1 - u) * u * cx + u ** 2 * x1,
                (1 - u) ** 2 * base_y + 2 * (1 - u) * u * peak_y + u ** 2 * base_y,
            )
            for u in (i / 48.0 for i in range(49))
        ]
        c.polyline(samples_xy, stroke=blue, width=4)
        split_i = round(frac * 48)
        if frac > 0.01 and split_i >= 1:
            c.polyline(samples_xy[: split_i + 1], stroke=paper, width=10)
            c.polyline(samples_xy[: split_i + 1], stroke=accent_hex, width=6.0)
        c.circle(x0, base_y, 10, fill=ink, stroke=paper, width=2)
        c.circle(x1, base_y, 10, fill=accent_hex if frac >= 0.99 else paper, stroke=ink, width=4)
        if show_plane and aircraft_shape:
            px, py = samples_xy[split_i]
            p_a = samples_xy[max(0, split_i - 1)]
            p_b = samples_xy[min(48, split_i + 1)]
            rot = math.degrees(math.atan2(p_b[1] - p_a[1], p_b[0] - p_a[0])) + 90.0
            c.add(aircraft_shape.group(px, py, 64 if compact else 84,
                                       fill=aircraft_body_hex, stroke=ink, stroke_width=2, rotate=rot))
        c.text(x0, base_y + 44, origin_iata, size=26, weight="700", family=mono, anchor="middle")
        c.text(x1, base_y + 44, dest_iata, size=26, weight="700", family=mono, anchor="middle")
        return

    # Longitudes are kept continuous along the route (Tokyo to Los Angeles
    # runs 140, 180, 220, not 140, 180, -140), so a flight across the date
    # line gets a map of the Pacific instead of one of the whole world.
    arc = _unwrap(great_circle_points(o, d, 52))
    o, d = arc[0], arc[-1]
    if live_pos:
        mid_lon = arc[len(arc) // 2][1]
        live_pos = (live_pos[0],
                    live_pos[1] + 360.0 * round((mid_lon - live_pos[1]) / 360.0))
    samples = list(arc) + ([live_pos] if live_pos else [])
    min_lat = min(p[0] for p in samples)
    max_lat = max(p[0] for p in samples)
    min_lon = min(p[1] for p in samples)
    max_lon = max(p[1] for p in samples)

    mid_lat = (min_lat + max_lat) / 2.0
    cos_lat = max(0.35, math.cos(mid_lat * DEG))
    raw_lat = max(max_lat - min_lat, 9.0 if compact else 11.0)
    raw_lon = max(max_lon - min_lon, (14.0 if compact else 18.0) / cos_lat)
    pad = 0.42 if compact else 0.36
    lat_span = raw_lat * (1.0 + 2 * pad)
    lon_span = raw_lon * (1.0 + 2 * pad)

    map_aspect = width / height
    if (lon_span * cos_lat) / lat_span > map_aspect:
        lat_span = (lon_span * cos_lat) / map_aspect
    else:
        lon_span = (lat_span * map_aspect) / cos_lat

    c_lat, c_lon = (min_lat + max_lat) / 2.0, (min_lon + max_lon) / 2.0
    min_lat, max_lat = max(-75.0, c_lat - lat_span / 2.0), min(82.0, c_lat + lat_span / 2.0)
    min_lon, max_lon = c_lon - lon_span / 2.0, c_lon + lon_span / 2.0

    def proj(lat: float, lon: float) -> tuple[float, float]:
        return (
            x + ((lon - min_lon) / (max_lon - min_lon)) * width,
            y + ((max_lat - lat) / (max_lat - min_lat)) * height,
        )

    clip_id = f"clip-{pattern_id}"
    c.add(
        f'<defs><pattern id="{pattern_id}" width="12" height="12" patternUnits="userSpaceOnUse">'
        f'<rect width="12" height="12" fill="{paper}"/>'
        f'<rect x="0" y="0" width="2" height="2" fill="{blue}"/>'
        f'<rect x="6" y="6" width="2" height="2" fill="{blue}"/>'
        f'</pattern><clipPath id="{clip_id}"><rect x="{x}" y="{y}" width="{width}" height="{height}"/></clipPath></defs>'
    )
    c.add(f'<rect x="{x}" y="{y}" width="{width}" height="{height}" fill="url(#{pattern_id})"/>')
    c.add(f'<g clip-path="url(#{clip_id})">')

    # Graticule (>=2px dashed Slate Blue)
    labels: list[tuple[float, float, str]] = []
    lon_step, lat_step = _grid_step(max_lon - min_lon), _grid_step(max_lat - min_lat)
    lon_v = math.ceil(min_lon / lon_step) * lon_step
    while lon_v <= max_lon:
        gx = round(proj(c_lat, lon_v)[0])
        if x + 36 < gx < x + width - 36:
            c.line(gx, round(y), gx, round(y + height), stroke=blue, width=2,
                   stroke_dasharray="2 10")
            if not compact:
                real = (lon_v + 180.0) % 360.0 - 180.0
                lbl = (f"{abs(real):.0f}°{'E' if real > 0 else 'W'}"
                       if real % 180 else f"{abs(real):.0f}°")
                if gx < x + width - 90:      # room for the whole label
                    labels.append((gx + 6, y + height - 12, lbl))
        lon_v += lon_step

    lat_v = math.ceil(min_lat / lat_step) * lat_step
    while lat_v <= max_lat:
        gy = round(proj(lat_v, c_lon)[1])
        if y + 28 < gy < y + height - 28:
            c.line(round(x), gy, round(x + width), gy, stroke=blue, width=2,
                   stroke_dasharray="2 10")
            if not compact:
                lbl = f"{abs(lat_v)}°{'N' if lat_v > 0 else 'S'}" if lat_v else "0°"
                if gy < y + height - 60:     # the bottom row is longitudes'
                    labels.append((x + 12, gy - 8, lbl))
        lat_v += lat_step

    # Landmasses
    for (west, south, east, north), rings in land():
        if north < min_lat or south > max_lat:
            continue
        for turn in (-360.0, 0.0, 360.0):
            if east + turn < min_lon or west + turn > max_lon:
                continue
            fill, coast = [], []
            for ring_no, ring in enumerate(rings):
                xy = [proj(ring[i + 1], ring[i] + turn)
                      for i in range(0, len(ring), 2)]
                if not ring_no and sum(
                        math.hypot(b[0] - a[0], b[1] - a[1])
                        for a, b in zip(xy, xy[1:] + xy[:1])) < _SPECK_PX:
                    break       # an island this small is a blot, not a shape
                pts = [f"{px:.1f} {py:.1f}" for px, py in xy]
                fill.append("M" + "L".join(pts) + "Z")
                # The data cuts Chukotka and Fiji along the 180th meridian.
                # That cut is not a coast: fill across it, do not outline it.
                n = len(pts)
                seam = [abs(ring[i]) > 179.99 for i in range(0, len(ring), 2)]
                pen_down = False
                for i in range(n + 1):
                    a, b = (i - 1) % n, i % n
                    if i and seam[a] and seam[b]:
                        pen_down = False
                        continue
                    coast.append(("L" if pen_down else "M") + pts[b])
                    pen_down = True
            if not fill:
                continue
            c.add(f'<path d="{"".join(fill)}" fill="{paper}" '
                  f'fill-rule="evenodd"/>')
            c.add(f'<path d="{"".join(coast)}" fill="none" stroke="{ink}" '
                  f'stroke-width="2" stroke-linejoin="round" '
                  f'stroke-linecap="round"/>')
    # Country borders, over the land and under everything else. On a map
    # of half the world the short ones (Luxembourg, the Balkans) are a
    # tangle of specks, so a border has to be worth drawing at this zoom.
    # They are dotted black: the route is the only blue line on the land.
    # Each dot is a whole 2x2 pixels on the pixel grid, like the sea's: a
    # dashed stroke this fine is all anti-aliasing, and grey edges come
    # out of the panel's six inks as green and yellow.
    dots: set[tuple[int, int]] = set()
    for (west, south, east, north), line in borders():
        if north < min_lat or south > max_lat:
            continue
        for turn in (-360.0, 0.0, 360.0):
            if east + turn < min_lon or west + turn > max_lon:
                continue
            xy = [proj(line[i + 1], line[i] + turn)
                  for i in range(0, len(line), 2)]
            if sum(math.hypot(b[0] - a[0], b[1] - a[1])
                   for a, b in zip(xy, xy[1:])) < _BORDER_MIN_PX:
                continue
            due = 0.0
            for (ax, ay), (bx, by) in zip(xy, xy[1:]):
                seg = math.hypot(bx - ax, by - ay)
                while seg and due <= seg:
                    t = due / seg
                    dots.add((round(ax + (bx - ax) * t) - 1,
                              round(ay + (by - ay) * t) - 1))
                    due += _BORDER_DOT_PX
                due -= seg
    # Only the dots inside the frame: a border runs on past the map's edge.
    dots = {(px, py) for px, py in dots
            if x - 2 <= px <= x + width and y - 2 <= py <= y + height}
    if dots:
        c.add('<path class="borders" d="'
              + "".join(f"M{px} {py}h2v2h-2z" for px, py in sorted(dots))
              + f'" fill="{ink}" shape-rendering="crispEdges"/>')
    for lx, ly, lbl in labels:
        c.halo_text(lx, ly, lbl, size=23, family=mono, weight="400", halo_width=6)

    # Route arc
    proj_arc = [proj(lat, lon) for lat, lon in arc]
    c.polyline(proj_arc, stroke=blue, width=4)
    frac = max(0.0, min(1.0, progress or 0.0))
    split_idx = round(frac * (len(proj_arc) - 1))
    plane_xy = None
    if live_pos and show_plane:
        # A reported position beats the clock: end the flown line at the
        # point of the route nearest the aeroplane, so the line and the
        # aeroplane never disagree about how far it has got.
        plane_xy = proj(*live_pos)
        split_idx = min(range(len(proj_arc)),
                        key=lambda i: (proj_arc[i][0] - plane_xy[0]) ** 2
                        + (proj_arc[i][1] - plane_xy[1]) ** 2)
    if frac > 0.01 and split_idx >= 1:
        flown = proj_arc[: split_idx + 1]
        c.polyline(flown, stroke=paper, width=10)
        c.polyline(flown, stroke=accent_hex, width=6.0)

    ox, oy = proj(*o)
    dx, dy = proj(*d)
    c.circle(ox, oy, 10, fill=ink, stroke=paper, width=2)
    c.circle(dx, dy, 10, fill=accent_hex if frac >= 0.99 else paper, stroke=ink, width=4)

    # Aircraft at live position or interpolated arc point
    if show_plane and aircraft_shape:
        if plane_xy and heading is not None:
            px, py = plane_xy
            rot = float(heading)
        else:
            px, py = proj_arc[split_idx]
            p_a = proj_arc[max(0, split_idx - 1)]
            p_b = proj_arc[min(len(proj_arc) - 1, split_idx + 1)]
            rot = math.degrees(math.atan2(p_b[1] - p_a[1], p_b[0] - p_a[0])) + 90.0
        c.add(aircraft_shape.group(px, py, 64 if compact else 88,
                                   fill=aircraft_body_hex, stroke=ink, stroke_width=2, rotate=rot))

    # Haloed airport IATA tags
    o_left = ox <= dx
    o_anchor = "start" if ox < x + 115 else ("end" if ox > x + width - 115 else ("end" if o_left else "start"))
    d_anchor = "start" if dx < x + 115 else ("end" if dx > x + width - 115 else ("start" if o_left else "end"))
    o_tx = max(x + 18, ox + 16) if o_anchor == "start" else min(x + width - 18, ox - 16)
    d_tx = max(x + 18, dx + 16) if d_anchor == "start" else min(x + width - 18, dx - 16)
    o_ty = oy + 38 if oy < y + 54 else oy - 18
    d_ty = dy + 38 if dy < y + 54 else dy - 18
    c.halo_text(o_tx, o_ty, origin_iata, size=24 if compact else 28, weight="700", family=mono, anchor=o_anchor, halo_width=6)
    c.halo_text(d_tx, d_ty, dest_iata, size=24 if compact else 28, weight="700", family=mono, anchor=d_anchor, halo_width=6)

    c.add("</g>")
    c.rect(round(x), round(y), round(width), round(height), "none",
           stroke=ink, stroke_width="4")
