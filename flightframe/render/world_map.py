"""A small route map for the posters, drawn without any map service.

Three things live here: a table of airport coordinates for when the dated
schedule has not supplied them, a great-circle route between two points,
and a very simplified outline of the world's land to draw it over. The
outline is a sketch, good for telling an ocean from a continent and no
more; it is not survey data. Nothing here touches the network, so a render
is the same on every machine and in every test.
"""
from __future__ import annotations

import math
from typing import Iterable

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

LAND_POLYGONS: tuple[list[tuple[float, float]], ...] = (
    [(-5.5, 50.1), (-2, 50.6), (1.4, 51.1), (1.7, 52.6), (0.1, 53.5), (-1.5, 55.6), (-2, 57.7), (-5.2, 58.6), (-5.8, 56.5), (-4.8, 55), (-3.2, 53.4), (-5.1, 51.7), (-5.5, 50.1)],
    [(-10.1, 51.8), (-6.2, 52.2), (-6, 54.4), (-7.5, 55.3), (-9.9, 54.2), (-10.1, 51.8)],
    [(-24, 64), (-14.2, 64.3), (-13.5, 66), (-22.6, 66.3), (-24, 64)],
    [(-9.3, 38.7), (-8.9, 37), (-5.5, 36), (-0.4, 38.3), (3.2, 42.4), (5.4, 43.3), (7.5, 43.8), (9, 44.4), (10.4, 43.5), (12.3, 41.7), (15.8, 38), (18.4, 40.1), (16, 41.9), (13.5, 43.6), (12.3, 45.4), (13.8, 45.6), (15.5, 43.6), (19.4, 41), (22.5, 36.7), (24, 38), (23, 40.5), (26.2, 40.6), (29, 41.2), (27, 38.4), (30.5, 36.5), (35.8, 36.7), (34.5, 31.3), (32.3, 31.3), (35, 29.5), (39, 21.5), (43.4, 12.6), (53, 16.5), (59.8, 22.5), (56.2, 26.2), (51, 25.5), (48.5, 30), (56.5, 27.1), (66.5, 25), (72.8, 19), (77.5, 8.1), (80.2, 13), (88.2, 21.8), (92.5, 21), (97.5, 16), (100.5, 13.5), (103.8, 1.3), (104.5, 8.5), (109.2, 13), (106.5, 20.8), (114.2, 22.3), (121.8, 31.2), (119.5, 34.8), (122.4, 37.3), (117.8, 39), (122, 40.5), (125, 39.5), (126.3, 34.7), (129.1, 35.1), (129.3, 37.6), (127.5, 39.2), (131, 42.6), (135.5, 44), (141, 53), (138, 59), (156.5, 51), (162, 60), (178, 66), (160, 70), (130, 72), (104, 77), (75, 72), (58, 69.5), (40, 67.5), (30, 70), (20, 70.2), (12, 66), (5, 61.5), (5.8, 58.6), (10.7, 59.8), (11.8, 57.5), (13, 55.4), (18.5, 59.5), (21, 65.5), (25.5, 65), (21.5, 60.5), (27.5, 60.2), (24.5, 59.4), (21, 56), (18.5, 54.5), (14, 54), (10.8, 54.4), (10.6, 57.6), (8.3, 56.5), (8.5, 53.9), (4.8, 53), (1.8, 50.9), (-1.8, 49.6), (-4.7, 48.3), (-1.5, 46.5), (-1.7, 43.4), (-9.1, 43.2), (-9.3, 38.7)],
    [(12.4, 37.8), (15.6, 38.2), (15.1, 36.7), (12.4, 37.8)],
    [(8.2, 41), (9.8, 41.2), (9.6, 39), (8.4, 39.1), (8.2, 41)],
    [(8.6, 42.6), (9.5, 42.9), (9.4, 41.4), (8.6, 41.7), (8.6, 42.6)],
    [(130, 31.5), (131.5, 33.8), (135.5, 34.4), (140.8, 35.8), (141.5, 41), (145.5, 43.5), (141.5, 45.3), (139.8, 41.5), (136.5, 37), (130.5, 33.8), (130, 31.5)],
    [(120.2, 22), (121.6, 22.8), (121.9, 25.2), (120.8, 24.9), (120.2, 22)],
    [(-44, 60), (-22, 70), (-18, 81.5), (-55, 82), (-70, 76.5), (-53, 68), (-44, 60)],
    [(-166, 60), (-150, 60.5), (-135, 57.5), (-125, 49), (-124.2, 40.5), (-120.5, 34.5), (-117.1, 32.5), (-110, 23), (-105, 20), (-95, 16), (-83, 9.5), (-77.5, 8.8), (-83.5, 15), (-87, 21.5), (-97, 21.5), (-97.2, 26), (-90, 29.2), (-82.5, 28), (-80.2, 25.5), (-81.2, 31), (-75.5, 35.5), (-74, 40.6), (-70, 41.8), (-66.5, 44.8), (-60, 46.5), (-55.5, 52), (-64, 60), (-78, 62.5), (-83, 55), (-94, 59), (-95, 69), (-135, 69.5), (-156, 71.2), (-166, 66), (-166, 60)],
    [(-59.3, 47.6), (-53, 46.8), (-53.2, 49.5), (-55.8, 51.5), (-59.3, 47.6)],
    [(-84.9, 21.9), (-74.2, 20.2), (-75.5, 21.2), (-84.9, 21.9)],
    [(-5.8, 35.8), (10.5, 37.2), (11.5, 33.2), (20, 32.5), (32.3, 31.3), (35, 27.5), (43.2, 12.6), (51.3, 11.8), (41.5, -1.5), (40.5, -15), (32.8, -26), (28, -33), (18.4, -34.4), (14.5, -22.5), (12, -6), (9.5, 4), (2.5, 6.4), (-7.5, 4.5), (-17.4, 14.7), (-16, 21), (-10, 30), (-5.8, 35.8)],
    [(44, -25), (47, -25), (50.2, -15.5), (49.3, -12), (44, -19.5), (44, -25)],
    [(-77.5, 8.8), (-71, 11.5), (-60, 8.5), (-50, 1), (-35, -6), (-38.5, -13), (-43, -23), (-53.5, -34), (-65, -43), (-68, -54.8), (-74.5, -52), (-73.5, -37), (-71, -18.5), (-81.3, -4.8), (-79.5, 2), (-77.5, 8.8)],
    [(114, -22), (122, -17.5), (131, -12), (142.5, -11), (153.5, -28), (150, -37.5), (138.5, -35.5), (129, -31.8), (115, -34.2), (114, -22)],
    [(167, -46), (174, -41.5), (178, -37.5), (173, -35), (170.5, -43), (167, -46)],
)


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
        # Clean geometric fallback if coordinates are unavailable
        c.rect(x, y, width, height, paper, stroke=ink, stroke_width="3")
        x0, x1 = x + 95, x + width - 95
        base_y, peak_y = y + height * 0.68, y + height * 0.24
        cx = (x0 + x1) / 2
        c.path(f"M {x0:.1f} {base_y:.1f} Q {cx:.1f} {peak_y:.1f} {x1:.1f} {base_y:.1f}",
               stroke=blue, width=4, stroke_dasharray="10 10")
        c.circle(x0, base_y, 9, fill=ink, stroke="none", width=0)
        c.circle(x1, base_y, 9, fill=paper, stroke=ink, width=4)
        c.text(x0, base_y + 42, origin_iata, size=26, weight="600", family=mono, anchor="middle")
        c.text(x1, base_y + 42, dest_iata, size=26, weight="600", family=mono, anchor="middle")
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
        gx, _ = proj(c_lat, lon_v)
        if x + 36 < gx < x + width - 36:
            c.line(gx, y, gx, y + height, stroke=blue, width=2, stroke_dasharray="3 9")
            if not compact:
                real = (lon_v + 180.0) % 360.0 - 180.0
                lbl = (f"{abs(real):.0f}°{'E' if real > 0 else 'W'}"
                       if real % 180 else f"{abs(real):.0f}°")
                if gx < x + width - 90:      # room for the whole label
                    labels.append((gx + 6, y + height - 12, lbl))
        lon_v += lon_step

    lat_v = math.ceil(min_lat / lat_step) * lat_step
    while lat_v <= max_lat:
        _, gy = proj(lat_v, c_lon)
        if y + 28 < gy < y + height - 28:
            c.line(x, gy, x + width, gy, stroke=blue, width=2, stroke_dasharray="3 9")
            if not compact:
                lbl = f"{abs(lat_v)}°{'N' if lat_v > 0 else 'S'}" if lat_v else "0°"
                if gy < y + height - 60:     # the bottom row is longitudes'
                    labels.append((x + 12, gy - 8, lbl))
        lat_v += lat_step

    # Landmasses
    for poly in LAND_POLYGONS:
        lons = [lon for lon, _ in poly]
        lats = [lat for _, lat in poly]
        if max(lats) < min_lat or min(lats) > max_lat:
            continue
        for turn in (-360.0, 0.0, 360.0):
            if max(lons) + turn < min_lon or min(lons) + turn > max_lon:
                continue
            pts = " ".join("{:.1f},{:.1f}".format(*proj(lat, lon + turn))
                           for lon, lat in poly)
            c.add(f'<polygon points="{pts}" fill="{paper}" stroke="{ink}" '
                  f'stroke-width="2.4" stroke-linejoin="round"/>')
    for lx, ly, lbl in labels:
        c.halo_text(lx, ly, lbl, size=23, family=mono, weight="500", halo_width=5)

    # Route arc
    proj_arc = [proj(lat, lon) for lat, lon in arc]
    c.polyline(proj_arc, stroke=blue, width=3.6)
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
        c.polyline(flown, stroke=paper, width=11.0)
        c.polyline(flown, stroke=accent_hex, width=6.0)

    ox, oy = proj(*o)
    dx, dy = proj(*d)
    c.circle(ox, oy, 10, fill=ink, stroke=paper, width=3)
    c.circle(dx, dy, 10, fill=accent_hex if frac >= 0.99 else paper, stroke=ink, width=3.5)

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
                                   fill=aircraft_body_hex, stroke=ink, stroke_width=2.6, rotate=rot))

    # Haloed airport IATA tags
    o_left = ox <= dx
    o_anchor = "start" if ox < x + 115 else ("end" if ox > x + width - 115 else ("end" if o_left else "start"))
    d_anchor = "start" if dx < x + 115 else ("end" if dx > x + width - 115 else ("start" if o_left else "end"))
    o_tx = max(x + 18, ox + 16) if o_anchor == "start" else min(x + width - 18, ox - 16)
    d_tx = max(x + 18, dx + 16) if d_anchor == "start" else min(x + width - 18, dx - 16)
    o_ty = oy + 38 if oy < y + 54 else oy - 18
    d_ty = dy + 38 if dy < y + 54 else dy - 18
    c.halo_text(o_tx, o_ty, origin_iata, size=24 if compact else 28, weight="600", family=mono, anchor=o_anchor, halo_width=7)
    c.halo_text(d_tx, d_ty, dest_iata, size=24 if compact else 28, weight="600", family=mono, anchor=d_anchor, halo_width=7)

    c.add("</g>")
    c.rect(x, y, width, height, "none", stroke=ink, stroke_width="3")
