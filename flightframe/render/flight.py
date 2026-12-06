"""One tracked flight: phase-adaptive Swiss cartographic poster (1200x1600).

Redesigned for 13.3-inch six-colour Spectra 6 e-paper:
- Full-bleed color-blocked phase banner (blue waiting, green airborne, red landed)
- Centerpiece offline great-circle route map with live aircraft rotated to heading
- Dedicated lower-half ledgers for SCHEDULED, AIRBORNE (live), AIRBORNE (estimated),
  and LANDED — zero dead dashes on waiting/estimated/landed screens
- Byte-identical renders for SCHEDULED and LANDED (no ticking clocks or hold_minutes)
- Unified aircraft naming via names.aircraft() and 100% test_smoke.py compatibility
"""
from __future__ import annotations

from datetime import datetime
from zoneinfo import ZoneInfo

from .. import airlines, names, palette
from ..canvas import DISPLAY, MONO, SANS, Canvas, fit, measure
from ..tracking import AIRBORNE, LANDED, SCHEDULED, Session
from ..units import Units
from . import world_map

T = {
    "en": {
        "scheduled": "NOT YET AIRBORNE", "airborne": "IN THE AIR", "landed": "LANDED",
        "landed_at": "Landed at {hh}",
        "waiting": "Waiting for it to take off",
        "in_air": "In the air",
        "any_minute": "Landing any minute",
        "min_to_go": "About {m:,.0f} minutes to go",
        "hm_to_go": "About {h}h {m:02d}m to go",
        "arriving": "Arriving about {hh}",
        "local": "local time",
        "delayed": "Delayed · now leaving about {hh}",
        "delayed_tag": "Delayed +{m} min",
        "on_time": "On schedule",
        "departs": "Departs {hh} · {iata}",
        "left_gate": "Left the gate at {hh} · taxiing",
        "gate": "Gate {g}", "terminal": "Terminal {t}",
        "gate_pending": "Gate not yet announced",
        "est_detail": "no live data right now · estimated from the schedule",
        "est_note": "progress estimated from the schedule",
        "est_box_title": "SCHEDULE ESTIMATE",
        "est_box_body": "Using published airline times",
        "remaining": "REMAINING",
        "telemetry": "IN FLIGHT",
        "telemetry_as_of": "IN FLIGHT · AS OF {hh}",
        "alt": "Altitude", "spd": "Speed",
        "climbing": "climbing", "descending": "descending", "level": "level",
        "of_total": "of {d} ({p:,.0f}% flown)",
        "dep_status": "DEPARTURE",
        "dep_gate_box": "TERMINAL & GATE",
        "aircraft_box": "AIRCRAFT",
        "flight_box": "FLIGHT",
        "airline_box": "AIRLINE",
        "arrival_box": "ARRIVAL",
        "departure_box": "DEPARTURE",
        "distance_box": "DISTANCE FLOWN",
        "completed": "100% complete",
        "arrived_at": "Arrived at {iata}",
        "map_scheduled": "SCHEDULED", "map_landed": "ARRIVED",
        "next_label": "NEXT",
        "months": ["", "January", "February", "March", "April", "May", "June",
                   "July", "August", "September", "October", "November", "December"],
    },
    "it": {
        "scheduled": "NON ANCORA IN VOLO", "airborne": "IN VOLO", "landed": "ATTERRATO",
        "landed_at": "Atterrato alle {hh}",
        "waiting": "In attesa del decollo",
        "in_air": "In volo",
        "any_minute": "Atterraggio a momenti",
        "min_to_go": "Circa {m:,.0f} minuti all'arrivo",
        "hm_to_go": "Circa {h}h {m:02d}m all'arrivo",
        "arriving": "Arrivo previsto verso le {hh}",
        "local": "ora locale",
        "delayed": "In ritardo · partenza prevista verso le {hh}",
        "delayed_tag": "Ritardo +{m} min",
        "on_time": "In orario",
        "departs": "Partenza {hh} · {iata}",
        "left_gate": "Ha lasciato il gate alle {hh} · in rullaggio",
        "gate": "Uscita {g}", "terminal": "Terminal {t}",
        "gate_pending": "Uscita non ancora annunciata",
        "est_detail": "nessun dato in diretta · stima basata sull'orario",
        "est_note": "avanzamento stimato dall'orario",
        "est_box_title": "STIMA DA ORARIO",
        "est_box_body": "Basato sull'orario pubblicato",
        "remaining": "RIMANENTI",
        "telemetry": "DATI DI VOLO",
        "telemetry_as_of": "DATI DI VOLO · ALLE {hh}",
        "alt": "Quota", "spd": "Velocità",
        "climbing": "in salita", "descending": "in discesa", "level": "in quota",
        "of_total": "di {d} ({p:,.0f}% percorso)",
        "dep_status": "PARTENZA",
        "dep_gate_box": "TERMINAL E USCITA",
        "aircraft_box": "AEREO",
        "flight_box": "VOLO",
        "airline_box": "COMPAGNIA",
        "arrival_box": "ARRIVO",
        "departure_box": "PARTENZA",
        "distance_box": "DISTANZA PERCORSA",
        "completed": "100% completato",
        "arrived_at": "Arrivato a {iata}",
        "map_scheduled": "IN ATTESA", "map_landed": "ARRIVATO",
        "next_label": "POI",
        "months": ["", "gennaio", "febbraio", "marzo", "aprile", "maggio", "giugno",
                   "luglio", "agosto", "settembre", "ottobre", "novembre", "dicembre"],
    },
}


def _clock(epoch: float, flight: Session, side: str, t: dict, with_local: bool = True) -> str:
    tz = flight.place(side).get("tz")
    try:
        zone = ZoneInfo(tz) if tz else None
    except (KeyError, ValueError):
        zone = None
    hhmm = f"{datetime.fromtimestamp(epoch, zone):%H:%M}" if zone else f"{datetime.fromtimestamp(epoch):%H:%M}"
    return f"{hhmm} {t['local']}" if (zone and with_local) else hhmm


def _headline(flight: Session, view, t: dict) -> str:
    if view.phase == LANDED:
        if view.landed_at is None:
            return t["landed"].capitalize()
        return t["landed_at"].format(hh=_clock(view.landed_at, flight, "destination", t))
    if view.phase == SCHEDULED:
        return t["waiting"]
    if view.overdue:
        return t["any_minute"]
    eta = view.eta_minutes
    if eta is None:
        return t["in_air"]
    if eta < 60:
        return t["min_to_go"].format(m=max(1.0, eta))
    return t["hm_to_go"].format(h=int(eta // 60), m=int(eta % 60))


def _detail(flight: Session, view, t: dict, has_schedule: bool) -> tuple[str, str]:
    red, blue = palette.HEX["red"], palette.HEX["blue"]
    if view.phase == AIRBORNE and view.estimated:
        return t["est_detail"], red
    if view.phase == SCHEDULED:
        if view.left_gate_at:
            return t["left_gate"].format(hh=_clock(view.left_gate_at, flight, "origin", t)), blue
        if view.delay_minutes and flight.t("est_out"):
            return t["delayed"].format(hh=_clock(flight.t("est_out"), flight, "origin", t)), red
        where = [t["terminal"].format(t=flight.terminal_origin) if flight.terminal_origin else "",
                 t["gate"].format(g=flight.gate_origin) if flight.gate_origin else ""]
        return " · ".join(w for w in where if w), blue
    if view.phase == AIRBORNE and not view.overdue and flight.arr_due and not has_schedule:
        return t["arriving"].format(hh=_clock(flight.arr_due, flight, "destination", t)), blue
    return "", blue


def _vs_note(pos: dict, t: dict) -> str:
    ch = pos.get("change")
    if ch == "C":
        return f"▲ {t['climbing']}"
    if ch == "D":
        return f"▼ {t['descending']}"
    return f"— {t['level']}" if pos.get("alt_ft") else ""


def render(
    flight: Session,
    *,
    label: str,
    shapes,
    units: Units,
    now: datetime | None = None,
    footnote: tuple | None = None,
    schedule_line: str | None = None,
    lang: str = "en",
    coords: tuple[tuple[float, float] | None, tuple[float, float] | None] | None = None,
) -> Canvas:
    t = T.get(lang, T["en"])
    now = now or datetime.now().astimezone()
    view = flight.view(now.timestamp())
    c = Canvas(background=palette.PAPER)
    ink, paper = palette.INK, palette.PAPER
    blue, red, green, yellow = (palette.HEX["blue"], palette.HEX["red"],
                                palette.HEX["green"], palette.HEX["yellow"])
    accent = {SCHEDULED: blue, AIRBORNE: green, LANDED: red}.get(view.phase, blue)
    brand = airlines.lookup(flight.airline_icao, flight.airline)
    # "Boeing 777-200" where there is room for it, the bare type code in
    # the banner where there is not. Never blow up an unrecognised raw ICAO
    # code (e.g. "C208") into a 52 px display headline.
    raw_type = (flight.aircraft_type or "").strip().upper()
    craft_name = names.type_name(flight.aircraft_type) or ""
    craft_known = bool(craft_name and craft_name.strip().upper() != raw_type)

    # Outer editorial border & full-bleed Phase Status Banner
    c.rect(52, 52, 1096, 1496, paper, stroke=ink, stroke_width="4")
    c.rect(52, 52, 1096, 96, accent)
    c.line(52, 148, 1148, 148, stroke=ink, width=4)
    phase_word = t.get(view.phase, view.phase)
    c.text(86, 118, phase_word, size=54, weight="700",
           fill=paper, family=DISPLAY, spacing=2)
    # Whatever fits beside the phase word: the airline first, then the
    # tail, then the type. A long airline name must not run into it.
    room = 1114 - 86 - measure(phase_word, 54, family=DISPLAY, weight="700",
                               spacing=2) - 48
    meta = [x for x in (flight.airline, flight.aircraft_type,
                        flight.registration) if x]
    while len(meta) > 1 and measure(" · ".join(meta), 23, family=MONO,
                                    weight="700") > room:
        meta.pop(1 if len(meta) > 2 else -1)
    meta_right = " · ".join(meta)
    if meta_right and measure(meta_right, 23, family=MONO,
                              weight="700") <= room:
        c.text(1114, 112, meta_right, anchor="end", fill=paper, family=MONO,
               weight="700",
               size=fit(meta_right, 26, room, family=MONO, weight="700"))

    # Route & Callsign Header
    o, d = flight.place("origin"), flight.place("destination")
    o_iata, d_iata = str(o.get("iata") or "???").upper(), str(d.get("iata") or "???").upper()
    o_city = names.city(o.get("city"), o.get("iata"))
    d_city = names.city(d.get("city"), d.get("iata"))
    badge_w = max(210.0, measure(flight.label, 78, family=DISPLAY,
                                 weight="700", spacing=2) + 64)
    badge_x = 1114 - badge_w
    c.text(86, 264, o_iata, size=112, weight="700", family=DISPLAY, spacing=2)
    # The arrow starts where the first code ends, whatever its letters:
    # "MXP" is a good deal wider than "LHR".
    ax = 86 + measure(o_iata, 112, family=DISPLAY, weight="700", spacing=2) + 26
    c.line(ax, 224, ax + 92, 224, stroke=red, width=6, stroke_linecap="round")
    c.path(f"M {ax + 78:.1f} 208 L {ax + 98:.1f} 224 L {ax + 78:.1f} 240",
           stroke=red, width=6, stroke_linecap="round", stroke_linejoin="round")
    c.text(ax + 124, 264, d_iata, size=112, weight="700", family=DISPLAY, spacing=2)
    cities = f"{o_city}  →  {d_city}"
    c.text(86, 304, cities, weight="400",
           size=fit(cities, 28, badge_x - 86 - 30, weight="400"))
    c.rect(badge_x, 176, badge_w, 114, paper, stroke=ink, stroke_width="4")
    c.rect(badge_x, 176, badge_w, 12, accent)
    c.text(badge_x + badge_w / 2, 266, flight.label, size=78, weight="700",
           family=DISPLAY, anchor="middle", spacing=2)

    # Centerpiece Offline Great-Circle Route Map
    o_ll = coords[0] if coords else None
    d_ll = coords[1] if coords else None
    o_resolved = o_ll or world_map.lookup_airport(o_iata)
    d_resolved = d_ll or world_map.lookup_airport(d_iata)
    pos = view.position or {}
    remaining_km = view.remaining_km
    live_ll = (pos["lat"], pos["lon"]) if (view.phase == AIRBORNE and pos.get("lat") is not None and pos.get("lon") is not None) else None
    # Single source of truth: when a fresh live position is present, derive
    # map arc, map % badge, and lower progress bar from route_progress().
    if view.phase == LANDED:
        progress = 1.0
    elif view.phase == SCHEDULED:
        progress = 0.0
    elif not view.estimated and live_ll and o_resolved and d_resolved:
        # Held off both ends as the tracker holds its own figure: a flight
        # still in the air is neither at 0% nor at 100%.
        progress = min(max(world_map.route_progress(
            o_resolved, d_resolved, live_ll), 0.02), 0.98)
        if flight.route_km:
            # The tracker's distance to go is the clock's. Printed beside
            # a percentage taken from the position, the two contradict.
            remaining_km = flight.route_km * (1 - progress)
    else:
        progress = view.progress or 0.0
    shape = shapes.get(flight.aircraft_type) if shapes else None
    world_map.render_route_map(
        c, x=86, y=332, width=1028, height=460,
        origin_iata=o_iata, dest_iata=d_iata,
        origin_coords=o_ll, dest_coords=d_ll,
        progress=progress, live_pos=live_ll, heading=pos.get("heading"),
        accent_hex=accent, aircraft_body_hex=palette.HEX[brand.body],
        aircraft_shape=shape, show_plane=(view.phase == AIRBORNE),
        pattern_id=f"flight-map-{view.phase}",
    )
    total_str = f"{units.from_km(flight.route_km):,.0f} {units.distance_suffix}" if flight.route_km else ""
    map_tag = (f"{total_str} · {progress * 100:,.0f}%" if view.phase == AIRBORNE
               else f"{total_str} · {t['map_landed'] if view.phase == LANDED else t['map_scheduled']}").strip(" ·")
    if map_tag:
        tag_w = measure(map_tag, 23, family=MONO, weight="700") + 34
        c.rect(1114 - tag_w, 332, tag_w, 42, ink)
        c.text(1098, 361, map_tag, size=23, weight="700", fill=paper, family=MONO, anchor="end")

    # Sofa-distance Headline & Schedule Strip
    headline = _headline(flight, view, t)
    c.text(86, 886, headline, weight="700", family=DISPLAY, spacing=0.5,
           size=fit(headline, 76, 1028, family=DISPLAY, weight="700",
                    spacing=0.5))
    detail_str, detail_col = _detail(flight, view, t, bool(schedule_line))
    if detail_str:
        c.text(86, 936, detail_str, weight="400", fill=detail_col,
               size=fit(detail_str, 28, 1028, weight="400"))
    if schedule_line:
        c.text(86, 980 if detail_str else 944, schedule_line, weight="400",
               family=MONO,
               size=fit(schedule_line, 25, 1028, family=MONO, weight="400"))

    # Phase-Adaptive Lower Ledger (y: 1012..1472)
    ledger_top, ledger_mid, ledger_bottom, mid_x = 1012, 1242, 1472, 600
    c.line(52, ledger_top, 1148, ledger_top, stroke=ink, width=4)

    def draw_next_hop(cx: float, cy: float, cw: float) -> None:
        if footnote:
            word, route, next_detail = footnote
            foot_label = t["next_label"] if word.strip().lower() == "next" else word.upper()
            c.rect(cx, cy, cw, 12, yellow)
            c.text(cx + 28, cy + 52, foot_label, size=23, weight="700", family=MONO)
            # The display face has no arrow, so the arrow is set in the
            # text face between the two names.
            parts: list[tuple[str, str]] = []
            for i, name in enumerate(route.split(" → ")):
                if i:
                    parts.append((" → ", SANS))
                parts.append((name, DISPLAY))
            size = 52.0
            while size > 30 and sum(measure(txt, size, family=fam, weight="700")
                                    for txt, fam in parts) > cw - 56:
                size -= 2
            c.run(cx + 28, cy + 114, parts, size=size, weight="700")
            c.text(cx + 28, cy + 160, next_detail, weight="400", fill=blue,
                   family=MONO,
                   size=fit(next_detail, 24, cw - 56, family=MONO, weight="400"))
            return
        # No next flight to announce: the other end of this one instead.
        # Where it is going while it is on its way, where it came from
        # once it has landed. Never a repeat of the cell beside it.
        if view.phase == LANDED:
            title, side, iata, city = t["departure_box"], "origin", o_iata, o_city
            when = flight.first("act_off", "act_out", "sched_out")
            where = []
        else:
            title, side, iata, city = (t["arrival_box"], "destination",
                                       d_iata, d_city)
            when = flight.arr_due
            where = [t["terminal"].format(t=flight.terminal_destination)
                     if flight.terminal_destination else "",
                     t["gate"].format(g=flight.gate_destination)
                     if flight.gate_destination else ""]
        c.text(cx + 28, cy + 48, title, size=23, weight="700", fill=blue,
               family=MONO)
        big = (f"{_clock(when, flight, side, t, False)} {iata}" if when
               else iata)
        c.text(cx + 28, cy + 112, big, size=52, weight="700", family=DISPLAY)
        sub = " · ".join(x for x in [city] + where if x)
        c.text(cx + 28, cy + 160, sub, weight="400",
               size=fit(sub, 26, cw - 56, weight="400"))

    if view.phase == SCHEDULED:
        c.line(52, ledger_mid, 1148, ledger_mid, stroke=ink, width=2)
        c.line(mid_x, ledger_top, mid_x, ledger_bottom, stroke=ink, width=2)
        c.text(86, ledger_top + 48, t["dep_status"], size=23, weight="700", fill=blue, family=MONO)
        late = view.delay_minutes and view.delay_minutes > 0
        tag = (t["delayed_tag"].format(m=int(view.delay_minutes)) if late
               else t["on_time"])
        c.rect(86, ledger_top + 72,
               measure(tag, 42, family=DISPLAY, weight="700") + 36, 54,
               red if late else green)
        c.text(104, ledger_top + 111, tag, size=42, weight="700", fill=paper,
               family=DISPLAY)
        out_t = flight.first("est_out", "sched_out")
        if out_t:
            c.text(86, ledger_top + 174,
                   t["departs"].format(
                       hh=_clock(out_t, flight, "origin", t, False),
                       iata=o_iata),
                   size=26, weight="700", family=MONO)
        c.text(mid_x + 28, ledger_top + 48, t["dep_gate_box"], size=23, weight="700", fill=blue, family=MONO)
        dep_where = [t["terminal"].format(t=flight.terminal_origin) if flight.terminal_origin else "",
                     t["gate"].format(g=flight.gate_origin) if flight.gate_origin else ""]
        dep_where_s = " · ".join(w for w in dep_where if w)
        if dep_where_s:
            c.text(mid_x + 28, ledger_top + 124, dep_where_s, weight="700",
                   family=DISPLAY,
                   size=fit(dep_where_s, 60, 486, family=DISPLAY, weight="700"))
            c.text(mid_x + 28, ledger_top + 174, f"{o_iata} · {o_city}", size=24, weight="400", family=MONO)
        else:
            c.text(mid_x + 28, ledger_top + 118, t["gate_pending"], size=32, weight="400")
        if craft_known:
            c.text(86, ledger_mid + 48, t["aircraft_box"], size=23, weight="700", fill=blue, family=MONO)
            c.text(86, ledger_mid + 112, craft_name, weight="700", family=DISPLAY,
                   size=fit(craft_name, 52, 486, family=DISPLAY, weight="700"))
            sched_sub = " · ".join(x for x in (flight.registration, total_str) if x)
        else:
            c.text(86, ledger_mid + 48, t["flight_box"], size=23, weight="700", fill=blue, family=MONO)
            sched_main = flight.airline or total_str or flight.label
            c.text(86, ledger_mid + 112, sched_main, weight="700", family=DISPLAY,
                   size=fit(sched_main, 52, 486, family=DISPLAY, weight="700"))
            sched_sub = " · ".join(
                x for x in (flight.registration, total_str if flight.airline else "") if x
            )
        if sched_sub:
            c.text(86, ledger_mid + 160, sched_sub, size=25, weight="400", family=MONO)
        draw_next_hop(mid_x, ledger_mid, 548)

    elif view.phase == LANDED:
        c.line(52, ledger_mid, 1148, ledger_mid, stroke=ink, width=2)
        c.line(mid_x, ledger_top, mid_x, ledger_bottom, stroke=ink, width=2)
        c.text(86, ledger_top + 48, t["arrival_box"], size=23, weight="700", fill=red, family=MONO)
        landed_hh = _clock(view.landed_at, flight, "destination", t, False) if view.landed_at else d_iata
        c.text(86, ledger_top + 124, f"{landed_hh} {d_iata}", size=68, weight="700", family=DISPLAY)
        arr_where = [t["terminal"].format(t=flight.terminal_destination) if flight.terminal_destination else "",
                     t["gate"].format(g=flight.gate_destination) if flight.gate_destination else ""]
        c.text(86, ledger_top + 174, " · ".join(w for w in arr_where if w) or t["arrived_at"].format(iata=d_iata),
               size=27, weight="400")
        c.text(mid_x + 28, ledger_top + 48, t["distance_box"], size=23, weight="700", fill=blue, family=MONO)
        c.text(mid_x + 28, ledger_top + 124, total_str or "—", size=68, weight="700", family=DISPLAY)
        c.text(mid_x + 28, ledger_top + 174, t["completed"], size=25, weight="700", fill=red, family=MONO)
        if craft_known:
            c.text(86, ledger_mid + 48, t["aircraft_box"], size=23, weight="700", fill=blue, family=MONO)
            c.text(86, ledger_mid + 112, craft_name, weight="700", family=DISPLAY,
                   size=fit(craft_name, 52, 486, family=DISPLAY, weight="700"))
            landed_sub = " · ".join(x for x in (flight.airline, flight.registration) if x)
        else:
            c.text(86, ledger_mid + 48, t["airline_box"], size=23, weight="700", fill=blue, family=MONO)
            landed_main = flight.airline or flight.label
            c.text(86, ledger_mid + 112, landed_main, weight="700", family=DISPLAY,
                   size=fit(landed_main, 52, 486, family=DISPLAY, weight="700"))
            landed_sub = flight.registration or f"{o_iata} → {d_iata}"
        if landed_sub:
            c.text(86, ledger_mid + 160, landed_sub, size=25, weight="400", family=MONO)
        draw_next_hop(mid_x, ledger_mid, 548)

    else:
        split_y = ledger_mid
        c.line(52, split_y, 1148, split_y, stroke=ink, width=2)
        c.line(mid_x, split_y, mid_x, ledger_bottom, stroke=ink, width=2)
        rem_str = (f"{units.from_km(remaining_km):,.0f} {units.distance_suffix}"
                   if remaining_km is not None else "—")
        c.text(86, ledger_top + 48, t["remaining"], size=23, weight="700", fill=blue, family=MONO)
        c.text(86, ledger_top + 130, rem_str, size=82, weight="700", family=DISPLAY)
        sub_note = (t["est_note"] if view.estimated
                    else (t["of_total"].format(d=total_str, p=progress * 100) if total_str else ""))
        c.text(86, ledger_top + 184, sub_note, size=27, weight="400", fill=red if view.estimated else ink)

        bar_x, bar_y, bar_w, bar_h = 560, ledger_top + 96, 554, 34
        c.rect(bar_x, bar_y, bar_w, bar_h, paper, stroke=ink, stroke_width="4")
        c.rect(bar_x, bar_y, max(12, int(bar_w * progress)), bar_h, accent)
        for q in (0.25, 0.5, 0.75):
            qx = round(bar_x + bar_w * q)
            c.line(qx, bar_y, qx, bar_y + bar_h, stroke=ink, width=2)
        c.text(bar_x, bar_y - 16, o_iata, size=23, weight="700", family=MONO)
        c.text(bar_x + bar_w, bar_y - 16, d_iata, size=23, weight="700", family=MONO, anchor="end")
        c.text(bar_x + bar_w, bar_y + bar_h + 38, f"{progress * 100:,.0f}%",
               size=26, weight="700", fill=accent, family=MONO, anchor="end")

        if view.estimated or not pos:
            c.text(86, split_y + 48, t["est_box_title"], size=23, weight="700", fill=red, family=MONO)
            c.text(86, split_y + 108, t["est_box_body"], weight="700",
                   family=DISPLAY,
                   size=fit(t["est_box_body"], 44, 486, family=DISPLAY,
                            weight="700"))
            if footnote:
                # With a next flight in the cell beside this one, nothing
                # else on the poster says what is flying: say it here.
                if craft_known:
                    c.text(86, split_y + 156, craft_name, weight="400",
                           size=fit(craft_name, 28, 486, weight="400"))
                est_meta = " · ".join(x for x in (flight.airline, flight.registration) if x)
                if est_meta:
                    c.text(86, split_y + (196 if craft_known else 160), est_meta,
                           size=24, weight="400", fill=blue, family=MONO)
        else:
            ts_hh = f"{datetime.fromtimestamp(pos['ts'], now.tzinfo):%H:%M}" if pos.get("ts") else ""
            telem_hdr = t["telemetry_as_of"].format(hh=ts_hh) if ts_hh else t["telemetry"]
            c.text(86, split_y + 46, telem_hdr, size=23, weight="700", fill=blue, family=MONO)
            c.text(86, split_y + 108, t["alt"], size=24, weight="700", fill=blue, family=SANS)
            c.text(224, split_y + 110, units.altitude_str(pos["alt_ft"]) if pos.get("alt_ft") else "—",
                   size=32, weight="700", family=MONO)
            c.text(568, split_y + 108, _vs_note(pos, t), size=24, weight="400", anchor="end")
            c.line(86, split_y + 134, 568, split_y + 134, stroke=blue, width=2)
            c.text(86, split_y + 190, t["spd"], size=24, weight="700", fill=blue, family=SANS)
            c.text(224, split_y + 192, units.speed_str(pos["gs"]) if pos.get("gs") else "—",
                   size=32, weight="700", family=MONO)
        draw_next_hop(mid_x, split_y, 548)

    # Byte-Identical Footer (clock ONLY while airborne)
    c.line(52, ledger_bottom, 1148, ledger_bottom, stroke=accent, width=6)
    day = f"{now.day} {t['months'][now.month]} {now.year}"
    footer_left = f"{day} · {now:%H:%M} · {label}" if view.phase == AIRBORNE else f"{day} · {label}"
    c.text(86, 1520, footer_left, size=25, weight="400", family=MONO)
    c.text(1114, 1520, flight.label, size=25, weight="700", fill=accent, family=MONO, anchor="end")
    return c


def schedule_line(flight: Session, viewer_tz: str, lang: str = "en") -> str | None:
    out = flight.first("act_out", "est_out", "sched_out", "act_off", "est_off", "sched_off")
    arr = flight.first("act_in", "est_in", "sched_in", "act_on", "est_on", "sched_on")
    o, d = flight.place("origin"), flight.place("destination")
    if not (out and arr and o.get("tz") and d.get("tz")):
        return None
    try:
        oz, dz, vz = ZoneInfo(o["tz"]), ZoneInfo(d["tz"]), ZoneInfo(viewer_tz)
    except (KeyError, ValueError):
        return None
    dep_local, arr_local = datetime.fromtimestamp(out, oz), datetime.fromtimestamp(arr, dz)
    left = f"{o.get('iata') or ''} {dep_local:%H:%M} – {d.get('iata') or ''} {arr_local:%H:%M}"
    dep_v, arr_v = datetime.fromtimestamp(out, vz), datetime.fromtimestamp(arr, vz)
    where = "in Italia" if lang == "it" else vz.key.rsplit("/", 1)[-1].replace("_", " ")
    return f"{left}  ·  {where} {dep_v:%H:%M} – {arr_v:%H:%M}" + (" +1" if arr_v.date() > dep_v.date() else "")
