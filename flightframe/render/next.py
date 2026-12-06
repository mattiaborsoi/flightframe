"""Where is <name> flying next: Swiss aviation & boarding-pass travel board.

Redesigned for 13.3-inch six-colour Spectra 6 e-paper (1200x1600):
- Solid ink-blocked masthead and full-width urgency banner (yellow always carries black ink)
- Split IATA + city hero route so long city names never shrink the route
- Boarding-pass perforation notches and structured 3-column ticket stub
- Adaptive lower half: compact great-circle route preview for 1-3 flights, full
  6-row Swiss timetable for busy schedules, and framed standby artwork when empty
- Preserves exact render() signature, EN/IT strings, and all smoke-test assertions
"""
from __future__ import annotations

from datetime import date, datetime

from .. import airlines, names, palette
from ..canvas import DISPLAY, MONO, SANS, Canvas, fit, measure
from . import world_map

STRINGS = {
    "en": {
        "title": "Where is {name} flying next",
        "today": "TODAY",
        "tomorrow": "TOMORROW",
        "days": "IN {n} DAYS",
        "cancelled": "CANCELLED",
        "no_flights": "No flights planned",
        "no_flights_sub": "the sky can wait",
        "later": "AND AFTER THAT",
        "flights_one": "01 FLIGHT",
        "flights_many": "{n:02d} FLIGHTS",
        "standby": "STANDBY",
        "col_dep": "SCHEDULE",
        "col_gate": "GATE & TERMINAL",
        "col_dist": "DISTANCE",
        "col_info": "AIRCRAFT",
        "col_note": "NOTE",
        "terminal": "Terminal {t}",
        "gate": "Gate {g}",
        "delayed": "Delayed {m} min",
        "more": "and {n} more flights",
        "more_one": "and 1 more flight",
        "route_preview": "NEXT ROUTE",
        "board_tag": "TRAVEL BOARD",
    },
    "it": {
        "title": "Dove sta volando {name}",
        "today": "OGGI",
        "tomorrow": "DOMANI",
        "days": "FRA {n} GIORNI",
        "cancelled": "CANCELLATO",
        "no_flights": "Nessun volo in programma",
        "no_flights_sub": "il cielo può aspettare",
        "later": "E POI",
        "flights_one": "01 VOLO",
        "flights_many": "{n:02d} VOLI",
        "standby": "IN PAUSA",
        "col_dep": "ORARIO",
        "col_gate": "TERMINAL E USCITA",
        "col_dist": "DISTANZA",
        "col_info": "AEREO",
        "col_note": "NOTA",
        "terminal": "Terminal {t}",
        "gate": "Uscita {g}",
        "delayed": "In ritardo di {m} min",
        "more": "e altri {n} voli",
        "more_one": "e un altro volo",
        "route_preview": "PROSSIMA ROTTA",
        "board_tag": "TABELLONE VOLI",
    },
}

MONTHS_IT = ["", "Gen", "Feb", "Mar", "Apr", "Mag", "Giu",
             "Lug", "Ago", "Set", "Ott", "Nov", "Dic"]
WEEKDAYS_IT = ["lun", "mar", "mer", "gio", "ven", "sab", "dom"]
_CANCELLED_SENTINEL = object()


def _date_str(d: date, lang: str) -> str:
    mon = MONTHS_IT[d.month] if lang == "it" else f"{d:%b}"
    return f"{d.day:02d}/{mon}/{d.year}"


def _hero_date_str(d: date, lang: str) -> str:
    wd = WEEKDAYS_IT[d.weekday()] if lang == "it" else f"{d:%a}"
    return f"{wd} {_date_str(d, lang)}"


def _short_city(city: str | None, limit: int = 14) -> str:
    """Kept as the board's local name for the shared shortener."""
    return names.short_city(city, limit=limit)


def _times(row: dict) -> str:
    out = row.get("dep_time") or ""
    if out and row.get("arr_time"):
        out += f"–{row['arr_time']}"
        if row.get("arr_day_offset"):
            out += f" +{row['arr_day_offset']}"
    return out


def _row_route(row: dict, limit: int = 13) -> str:
    def side(key: str) -> str:
        city = names.short_city(row.get(f"{key}_city"), limit=limit, iata=row.get(key))
        return city or (row.get(key) or "?").upper()
    return f"{side('origin')} → {side('destination')}"


def _cancelled(row: dict) -> bool:
    return str(row.get("airline_status") or "").startswith("Cancel")


def _countdown(days, t: dict) -> tuple[str, str, str]:
    """Return (label, band_ink, text_hex). Yellow bar always carries black ink."""
    if days is _CANCELLED_SENTINEL:
        return t["cancelled"], "red", palette.PAPER
    if days <= 0:
        return t["today"], "red", palette.PAPER
    if days == 1:
        return t["tomorrow"], "red", palette.PAPER
    if days <= 7:
        return t["days"].format(n=days), "yellow", palette.INK
    return t["days"].format(n=days), "green", palette.PAPER


def _livery(row: dict) -> str:
    brand = airlines.lookup(row.get("airline_icao"), row.get("airline_name"))
    return palette.HEX[brand.body]


# Top-view airliner, nose-up, unit coords — the same silhouette as the app
# icon, so the mark and the posters agree on what a plane looks like.
_PLANE_HALF = [
    (0.000, -0.460), (0.052, -0.380), (0.060, -0.130), (0.420, 0.100),
    (0.420, 0.170), (0.066, 0.080), (0.058, 0.300), (0.190, 0.410),
    (0.190, 0.462), (0.040, 0.410), (0.000, 0.470),
]
_PLANE = _PLANE_HALF + [(-x, y) for x, y in reversed(_PLANE_HALF)]


def _plane(c: Canvas, x: float, y: float, size: float, fill: str,
           heading_right: bool = True, outline: bool = False) -> None:
    """Draw the airliner at (x, y), nose to the right (or up)."""
    pts = []
    for px, py in _PLANE:
        if heading_right:
            px, py = -py, px          # rotate nose-up -> nose-right
        pts.append(f"{x + px * size:.1f},{y + py * size:.1f}")
    stroke = (f' stroke="{palette.INK}" stroke-width="2"'
              f' stroke-linejoin="round"') if outline else ""
    c.add(f'<polygon points="{" ".join(pts)}" fill="{fill}"{stroke}/>')


# Schedule APIs name the metal ("Airbus A350-900"); the shape library is
# keyed by ICAO type code (A359). Ordered longest-match-first over a
# condensed string, so "A320 NEO" never falls through to plain A320.
_MODEL_CODES = [
    ("A3501000", "A35K"), ("A350900", "A359"), ("A350", "A359"),
    ("A330900", "A339"), ("A330800", "A338"), ("A330300", "A333"),
    ("A330200", "A332"), ("A330NEO", "A339"), ("A330", "A333"),
    ("A340600", "A346"), ("A340", "A343"), ("A380", "A388"),
    ("A321NEO", "A21N"), ("A321XLR", "A21N"), ("A321LR", "A21N"),
    ("A320NEO", "A20N"), ("A319NEO", "A19N"),
    ("A321", "A321"), ("A320", "A320"), ("A319", "A319"), ("A318", "A318"),
    ("A220300", "BCS3"), ("A220100", "BCS1"), ("A220", "BCS3"),
    # Boeing's own "737-8" and the airlines' "737 MAX 8" are one aeroplane.
    ("737MAX10", "B3XM"), ("737MAX9", "B39M"), ("737MAX8", "B38M"),
    ("737MAX", "B38M"), ("737900", "B739"), ("737800", "B738"),
    ("737700", "B737"), ("73710", "B3XM"), ("7379", "B39M"), ("7378", "B38M"),
    ("7478", "B748"), ("747400", "B744"), ("747", "B744"),
    ("777300", "B77W"), ("777200", "B772"), ("7779", "B779"),
    ("7778", "B778"), ("777", "B772"),
    ("78710", "B78X"), ("7879", "B789"), ("7878", "B788"), ("787", "B789"),
    ("767", "B763"), ("757300", "B753"), ("757", "B752"),
    ("E195E2", "E295"), ("E190E2", "E290"), ("E195", "E195"),
    ("E190", "E190"), ("E175", "E75L"), ("E170", "E170"),
    ("CRJ1000", "CRJX"), ("CRJ900", "CRJ9"), ("CRJ700", "CRJ7"),
    ("CRJ", "CRJ9"), ("ATR72", "AT76"), ("ATR42", "AT45"),
    ("Q400", "DH8D"), ("DASH8400", "DH8D"), ("DHC8400", "DH8D"),
    ("DASH8", "DH8D"),
]
_CODE_RE = __import__("re").compile(r"^[A-Z]{1,2}\d{2,3}[A-Z]{0,2}$")


def _type_code(model: str | None) -> str | None:
    if not model:
        return None
    raw = model.strip().upper()
    if _CODE_RE.match(raw):
        return raw                     # already an ICAO type code
    condensed = "".join(ch for ch in raw if ch.isalnum())
    # "Embraer 190" carries no "E190" substring; fold the maker's name into
    # the type prefix it stands for so the E-Jet needles can match.
    condensed = condensed.replace("EMBRAER", "E").replace("ERJ", "E")
    for needle, code in _MODEL_CODES:
        if needle in condensed:
            return code
    return None


def _draw_aircraft(c: Canvas, row: dict, cx: float, cy: float, size: float,
                   shapes) -> None:
    """The actual airframe in its airline's colour, nose to the right. Falls
    back to the shared icon when the shape library is absent (tests) or the
    type is unknown, so a row never loses its aeroplane."""
    fill = _livery(row)
    shape = shapes.get(_type_code(row.get("aircraft"))) if shapes else None
    if shape:
        c.add(shape.group(cx, cy, size, fill=fill, stroke=palette.INK,
                          stroke_width=2, rotate=90))
    else:
        _plane(c, cx, cy, size * 0.8, fill, outline=True)


def render(
    flights: list[dict],
    *,
    name: str,
    lang: str = "en",
    now: datetime | None = None,
    shapes=None,
    units=None,
) -> Canvas:
    now = now or datetime.now()
    t = STRINGS.get(lang, STRINGS["en"])
    c = Canvas(background=palette.PAPER)
    ink, paper = palette.INK, palette.PAPER
    blue, red = palette.HEX["blue"], palette.HEX["red"]

    # Outer Swiss editorial border & solid black masthead
    c.rect(52, 52, 1096, 1496, paper, stroke=ink, stroke_width="4")
    c.rect(52, 52, 1096, 88, ink)
    badge = (t["standby"] if not flights
             else (t["flights_one"] if len(flights) == 1
                   else t["flights_many"].format(n=len(flights))))
    title = t["title"].format(name=name)
    c.text(86, 112, title, weight="700", fill=paper, family=DISPLAY, spacing=1,
           size=fit(title, 44, 1028 - 40 - measure(badge, 24, family=MONO,
                                                   weight="700"),
                    family=DISPLAY, weight="700", spacing=1))
    c.text(1114, 106, badge, size=24, weight="700", fill=paper, family=MONO, anchor="end")

    if not flights:
        c.rect(86, 210, 1028, 470, paper, stroke=ink, stroke_width="4")
        c.add(
            f'<defs><pattern id="empty-stipple" width="12" height="12" patternUnits="userSpaceOnUse">'
            f'<rect width="12" height="12" fill="{paper}"/>'
            f'<rect x="0" y="0" width="2" height="2" fill="{blue}"/>'
            f'<rect x="6" y="6" width="2" height="2" fill="{blue}"/></pattern></defs>'
            f'<rect x="88" y="212" width="1024" height="230" fill="url(#empty-stipple)"/>'
        )
        c.line(86, 442, 1114, 442, stroke=ink, width=4)
        c.line(210, 442, 990, 442, stroke=red, width=6)
        for tx in range(140, 1061, 92):
            c.line(tx, 430, tx, 454, stroke=ink, width=4)
        c.circle(600, 442, 142, fill=paper, stroke=ink, width=4)
        c.circle(600, 442, 118, fill="none", stroke=blue, width=2)
        shape = shapes.get("A320") if shapes else None
        if shape:
            c.add(shape.group(600, 442, 136, fill=paper, stroke=ink, stroke_width=4, rotate=0))
        else:
            _plane(c, 600, 442, 110, paper, heading_right=False, outline=True)
        c.text(600, 846, t["no_flights"], size=88, weight="700", family=DISPLAY, anchor="middle")
        c.line(420, 886, 780, 886, stroke=red, width=6)
        c.text(600, 956, t["no_flights_sub"], size=38, weight="400", fill=blue, anchor="middle")
        c.line(52, 1474, 1148, 1474, stroke=ink, width=4)
        c.text(86, 1520, name.upper(), size=23, weight="700", family=MONO)
        c.text(1114, 1520, t["board_tag"], size=23, weight="400", fill=blue, family=MONO, anchor="end")
        return c

    hero, rest = flights[0], flights[1:]
    shown = rest[:6]
    hidden = len(rest) - len(shown)
    # The next flight comes with its route map for as long as the whole
    # list still fits beneath it: five flights. A longer list is a timetable.
    with_map = len(flights) <= 5

    hero_date = date.fromisoformat(hero["date"])
    days = (hero_date - now.date()).days
    cd_label, band, cd_text = _countdown(_CANCELLED_SENTINEL if _cancelled(hero) else days, t)

    # 1. Urgency color-blocked boarding pass top strip
    c.rect(52, 140, 1096, 86, palette.HEX[band])
    c.line(52, 226, 1148, 226, stroke=ink, width=4)
    c.text(86, 200, cd_label, size=56, weight="700", fill=cd_text, family=DISPLAY, spacing=1.5)
    c.text(1114, 194, _hero_date_str(hero_date, lang), size=28, weight="700",
           fill=cd_text, family=MONO, anchor="end")

    # 2. Split IATA + City Route Hero
    o_iata = (hero.get("origin") or "???").upper()
    d_iata = (hero.get("destination") or "???").upper()
    o_city = names.city(hero.get("origin_city"), hero.get("origin"))
    d_city = names.city(hero.get("destination_city"), hero.get("destination"))
    hero_times = _times(hero)
    hero_craft = names.aircraft(hero.get("aircraft"))
    o_ll = (hero["origin_lat"], hero["origin_lon"]) if hero.get("origin_lat") is not None else world_map.lookup_airport(o_iata)
    d_ll = (hero["destination_lat"], hero["destination_lon"]) if hero.get("destination_lat") is not None else world_map.lookup_airport(d_iata)
    hero_km = world_map.haversine_km(o_ll, d_ll) if (o_ll and d_ll) else None
    # Kilometres unless the frame is set to miles, as on the flight poster.
    hero_dist = ("" if not hero_km
                 else f"{units.from_km(hero_km):,.0f} {units.distance_suffix}"
                 if units else f"{hero_km:,.0f} km")
    is_delayed = (hero.get("delay_min") or 0) > 0

    c.text(86, 382, o_iata, size=146, weight="700", family=DISPLAY, spacing=2)
    c.text(86, 428, o_city, size=34, weight="400", family=SANS)
    c.text(1114, 382, d_iata, size=146, weight="700", family=DISPLAY, anchor="end", spacing=2)
    c.text(1114, 428, d_city, size=34, weight="400", family=SANS, anchor="end")

    c.line(364, 330, 824, 330, stroke=blue, width=4, stroke_dasharray="10 10")
    c.line(364, 330, 554, 330, stroke=red, width=6)
    c.circle(364, 330, 8, fill=ink, stroke="none", width=0)
    c.path("M 812 316 L 834 330 L 812 344", stroke=red, width=6, stroke_linecap="round", stroke_linejoin="round")
    _draw_aircraft(c, hero, 600, 330, 102, shapes)
    # Only print times under the plane when stub Col 1 is taken by a delay badge
    if is_delayed and hero_times:
        c.text(600, 426, hero_times, size=30, weight="700", fill=blue, family=MONO, anchor="middle")

    fn_w = max(132.0, measure(hero["flight_no"], 28, family=MONO,
                              weight="700") + 40)
    c.rect(86, 466, fn_w, 46, ink)
    c.text(86 + fn_w / 2, 499, hero["flight_no"], size=28, weight="700", fill=paper, family=MONO, anchor="middle")
    brand = airlines.lookup(hero.get("airline_icao"), hero.get("airline_name"))
    # Identity line carries airline only; aircraft lives once in stub Column 3
    ident = brand.name or hero.get("airline_name") or ""
    if ident:
        c.text(86 + fn_w + 24, 500, ident, weight="400", family=SANS,
               size=fit(ident, 30, 1114 - (86 + fn_w + 24), weight="400"))

    # 3. Ticket perforation & side punch notches
    perf_y = 542
    c.line(74, perf_y, 1126, perf_y, stroke=ink, width=2, stroke_dasharray="10 10")
    c.path(f"M 52 {perf_y - 22} A 22 22 0 0 1 52 {perf_y + 22}", fill=paper, stroke=ink, width=4)
    c.line(52, perf_y - 20, 52, perf_y + 20, stroke=paper, width=6)
    c.path(f"M 1148 {perf_y - 22} A 22 22 0 0 0 1148 {perf_y + 22}", fill=paper, stroke=ink, width=4)
    c.line(1148, perf_y - 20, 1148, perf_y + 20, stroke=paper, width=6)

    # 4. 3-Column Ticket Stub
    stub_bottom = 682
    c.line(420, perf_y + 14, 420, stub_bottom - 14, stroke=ink, width=2)
    c.line(784, perf_y + 14, 784, stub_bottom - 14, stroke=ink, width=2)
    c.line(52, stub_bottom, 1148, stub_bottom, stroke=ink, width=4)

    c.text(86, perf_y + 46, t["col_dep"], size=23, weight="700", fill=blue, family=MONO)
    if is_delayed:
        late = t["delayed"].format(m=hero["delay_min"])
        late_size = fit(late, 27, 280, weight="700")
        c.rect(86, perf_y + 62,
               measure(late, late_size, weight="700") + 32, 48, red)
        c.text(102, perf_y + 95, late, size=late_size, weight="700", fill=paper)
    else:
        c.text(86, perf_y + 98, hero_times or "—", size=34, weight="700", family=MONO)

    where = [t["terminal"].format(t=hero["dep_terminal"]) if hero.get("dep_terminal") else "",
             t["gate"].format(g=hero["dep_gate"]) if hero.get("dep_gate") else ""]
    where_str = " · ".join(w for w in where if w)
    if where_str:
        c.text(448, perf_y + 46, t["col_gate"], size=23, weight="700", fill=blue, family=MONO)
        c.text(448, perf_y + 98, where_str, weight="700",
               size=fit(where_str, 30, 310, weight="700"))
    else:
        # Weeks before departure: show route distance instead of "Gate TBA" filler
        c.text(448, perf_y + 46, t["col_dist"], size=23, weight="700", fill=blue, family=MONO)
        dist_val = hero_dist or f"{o_iata} → {d_iata}"
        c.text(448, perf_y + 98, dist_val, size=34, weight="700", family=MONO)

    col3_lbl = t["col_note"] if hero.get("note") else t["col_info"]
    craft_with_reg = " · ".join(x for x in (hero_craft, hero.get("registration")) if x)
    col3_val = hero.get("note") or craft_with_reg or brand.name or "—"
    c.text(812, perf_y + 46, col3_lbl, size=23, weight="700", fill=blue, family=MONO)
    c.text(812, perf_y + 98, col3_val, weight="400",
           size=fit(col3_val, 28, 302, weight="400"))

    # 5. Lower half: the route map with the queue under it, or a timetable
    queue_start_y = 716
    if with_map:
        # The map takes what the queue leaves, so there is no blank band:
        # alone 724 px, then 480, 360, 300, and 280 over four rows.
        map_h = {0: 724, 1: 480, 2: 360, 3: 300}.get(len(shown), 280)
        map_y = 712
        world_map.render_route_map(
            c, x=86, y=map_y, width=1028, height=map_h,
            origin_iata=o_iata, dest_iata=d_iata,
            origin_coords=o_ll, dest_coords=d_ll,
            progress=0.0, accent_hex=red if band == "yellow" else palette.HEX[band],
            show_plane=False, compact=True, pattern_id="next-hero-map",
        )
        # The distance goes on the map only when the stub above is busy
        # with a terminal or gate; otherwise it is already printed there.
        dist_tag = (f"{t['route_preview']} · {hero_dist}"
                    if hero_dist and where_str else t["route_preview"])
        tag_w = measure(dist_tag, 23, family=MONO, weight="700") + 34
        c.rect(86, map_y, tag_w, 42, ink)
        c.text(102, map_y + 29, dist_tag, size=23, weight="700", fill=paper, family=MONO)
        queue_start_y = map_y + map_h + 38

    if shown:
        c.text(86, queue_start_y + 28, t["later"], size=24, weight="700", fill=blue, family=MONO, spacing=1.5)
        c.line(86, queue_start_y + 46, 1114, queue_start_y + 46, stroke=ink, width=2)
        list_top = int(queue_start_y + 64)
        list_floor = 1424 if hidden > 0 else 1462
        # Whole pixels throughout: a two-pixel rule on a half-pixel
        # boundary is drawn as four rows of grey, and the panel has no
        # grey; it comes out as a speckle of whichever ink is nearest.
        row_h = int(max(82, min(176, (list_floor - list_top) // len(shown))))
        for idx, row in enumerate(shown):
            y_top = list_top + idx * row_h
            d2 = date.fromisoformat(row["date"])
            dd = (d2 - now.date()).days
            small, band2, _ = _countdown(_CANCELLED_SENTINEL if _cancelled(row) else dd, t)
            base = y_top + int(row_h * 0.43)
            c.rect(86, y_top + 14, 8, max(46, row_h - 30), palette.HEX[band2])
            _draw_aircraft(c, row, 132, y_top + int(row_h * 0.46), 46, shapes)
            line = f"{_row_route(row)}  ·  {row['flight_no']}"
            c.text(176, base, line, weight="700",
                   size=fit(line, 30, 700, weight="700"))
            sub = " · ".join(x for x in (_times(row) or row.get("dep_time"), names.aircraft(row.get("aircraft"))) if x)
            if sub:
                c.text(176, base + 34, sub, size=23, weight="400", fill=blue, family=MONO)
            c.text(1114, base, _date_str(d2, lang), size=25, weight="700", family=MONO, anchor="end")
            c.text(1114, base + 34, small.lower(), size=23, weight="400",
                   fill=red if band2 == "red" else blue, family=MONO, anchor="end")
            if idx < len(shown) - 1:
                c.line(86, y_top + row_h - 2, 1114, y_top + row_h - 2, stroke=blue, width=2)
        if hidden > 0:
            more = t["more_one"] if hidden == 1 else t["more"].format(n=hidden)
            c.text(86, 1454, f"+ {more}", size=24, weight="700", fill=blue, family=MONO)

    # 6. Quiet Swiss colophon footer
    c.line(52, 1474, 1148, 1474, stroke=ink, width=4)
    c.text(86, 1520, name.upper(), size=23, weight="700", family=MONO)
    c.text(1114, 1520, t["board_tag"], size=23, weight="400", fill=blue, family=MONO, anchor="end")
    return c
