"""One tracked flight, from two hours before it leaves to half an hour
after it lands.

Built to be read from across a room while you are half paying attention: the
status line and the progress bar carry the whole story, and the numbers are
there if you walk closer.

Everything on it comes from tracking.Session, which is FlightAware's picture
of one dated flight. When FlightAware cannot be reached the poster does not
go blank or freeze: it shows progress worked out from the airline schedule
and says, in words, that this is an estimate.

Clock times are the airports' own ("local time"), matching the schedule
line underneath, which then repeats them in the viewer's clock.
"""
from __future__ import annotations

from datetime import datetime
from zoneinfo import ZoneInfo

from .. import airlines, names, palette
from ..canvas import Canvas
from ..tracking import AIRBORNE, LANDED, SCHEDULED, Session
from ..units import Units

BAR_X0, BAR_X1, BAR_Y = 120.0, 1080.0, 760.0


T = {
    "en": {
        "scheduled": "not yet airborne", "airborne": "in the air",
        "landed": "landed",
        "landed_at": "Landed at {hh}",
        "waiting": "Waiting for it to take off",
        "in_air": "In the air",
        "any_minute": "Landing any minute",
        "min_to_go": "About {m:,.0f} minutes to go",
        "hm_to_go": "About {h}h {m:02d}m to go",
        "hold": "showing for another {m:,.0f} minutes",
        "arriving": "arriving about {hh}",
        "local": "local time",
        "delayed": "Delayed · now leaving about {hh}",
        "left_gate": "Left the gate at {hh} · taxiing",
        "gate": "Gate {g}", "terminal": "Terminal {t}",
        "est_detail": "no live data right now · estimated from the schedule",
        "altitude": "Altitude", "speed": "Ground speed",
        "remaining": "Remaining",
        "climbing": "climbing", "descending": "descending",
        "level": "level",
        "of_total": "of {d} ({p:,.0f}% flown)",
        "est_note": "progress estimated from the schedule",
        "months": ["", "January", "February", "March", "April", "May",
                   "June", "July", "August", "September", "October",
                   "November", "December"],
    },
    "it": {
        "scheduled": "non ancora in volo", "airborne": "in volo",
        "landed": "atterrato",
        "landed_at": "Atterrato alle {hh}",
        "waiting": "In attesa del decollo",
        "in_air": "In volo",
        "any_minute": "Atterraggio a momenti",
        "min_to_go": "Circa {m:,.0f} minuti all'arrivo",
        "hm_to_go": "Circa {h}h {m:02d}m all'arrivo",
        "hold": "ancora {m:,.0f} minuti su questo schermo",
        "arriving": "arrivo previsto verso le {hh}",
        "local": "ora locale",
        "delayed": "In ritardo · partenza prevista verso le {hh}",
        "left_gate": "Ha lasciato il gate alle {hh} · in rullaggio",
        "gate": "Gate {g}", "terminal": "Terminal {t}",
        "est_detail": "nessun dato in diretta · stima basata sull'orario",
        "altitude": "Altitudine", "speed": "Velocità",
        "remaining": "Rimanenti",
        "climbing": "in salita", "descending": "in discesa",
        "level": "in quota",
        "of_total": "di {d} ({p:,.0f}% percorso)",
        "est_note": "avanzamento stimato dall'orario",
        "months": ["", "gennaio", "febbraio", "marzo", "aprile", "maggio",
                   "giugno", "luglio", "agosto", "settembre", "ottobre",
                   "novembre", "dicembre"],
    },
}


def render(flight: Session, *, label: str, shapes, units: Units,
           now: datetime | None = None,
           footnote: tuple | None = None,
           schedule_line: str | None = None,
           lang: str = "en") -> Canvas:
    """`now` should be aware and in the viewer's timezone; it stamps the
    footer and is the instant the progress is worked out for."""
    t = T.get(lang, T["en"])
    now = now or datetime.now().astimezone()
    view = flight.view(now.timestamp())
    c = Canvas(background=palette.PAPER)
    blue, red, ink = palette.HEX["blue"], palette.HEX["red"], palette.INK
    brand = airlines.lookup(flight.airline_icao, flight.airline)

    accent = {
        SCHEDULED: blue,
        AIRBORNE: palette.HEX["green"],
        LANDED: red,
    }.get(view.phase, blue)

    # -- header -----------------------------------------------------------
    c.text(90, 148, t.get(view.phase, view.phase), size=34, fill=accent,
           spacing=3)
    c.line(90, 184, 1110, 184, stroke=accent, width=5)

    c.text(90, 316, flight.label, size=140, weight="500", spacing=-2)
    subtitle = " · ".join(x for x in [flight.airline, flight.aircraft_type,
                                      flight.registration] if x)
    c.text(90, 378, subtitle, size=34)

    # -- route ------------------------------------------------------------
    o, d = flight.place("origin"), flight.place("destination")
    c.text(BAR_X0, 560, str(o.get("iata") or "???"), size=112, weight="500", fill=blue)
    c.text(BAR_X1, 560, str(d.get("iata") or "???"), size=112, weight="500",
           fill=blue, anchor="end")
    # Through the shared normaliser: FlightAware's airport record and the
    # board's schedule rows must agree on what to call a city.
    c.text(BAR_X0, 610, names.city(o.get("city"), o.get("iata")), size=30)
    c.text(BAR_X1, 610, names.city(d.get("city"), d.get("iata")), size=30,
           anchor="end")

    # -- progress ---------------------------------------------------------
    progress = view.progress
    c.line(BAR_X0, BAR_Y, BAR_X1, BAR_Y, stroke=blue, width=5,
           stroke_dasharray="2 12")
    if progress is not None:
        x = BAR_X0 + progress * (BAR_X1 - BAR_X0)
        c.line(BAR_X0, BAR_Y, x, BAR_Y, stroke=accent, width=9)
        shape = shapes.get(flight.aircraft_type)
        if shape and view.phase != LANDED:
            c.add(shape.group(x, BAR_Y - 62, 108,
                              fill=palette.HEX[brand.body], stroke=ink,
                              stroke_width=2.4, rotate=90))
        else:
            c.circle(x, BAR_Y, 15, fill=accent, stroke="none", width=0)
    c.circle(BAR_X0, BAR_Y, 13, fill=blue, stroke="none", width=0)
    c.circle(BAR_X1, BAR_Y, 13, fill=palette.PAPER, stroke=blue, width=5)

    # -- the sentence you read from the sofa ------------------------------
    c.text(90, 900, _headline(flight, view, t), size=52, weight="500")
    detail = _detail(flight, view, t)
    if detail:
        c.text(90, 952, detail, size=30, fill=blue)

    # -- numbers ----------------------------------------------------------
    if schedule_line:
        # Scheduled times in both clocks: the airports' own, the viewer's.
        # Below the live detail line when one is present — they overprinted
        # each other on TK1986's final approach.
        c.text(90, 1000 if detail else 970, schedule_line,
               size=28 if detail else 32, fill=blue)
    c.line(90, 1030, 1110, 1030, width=3)
    pos = view.position or {}
    _stat(c, 90, 1120, t["altitude"],
          units.altitude_str(pos["alt_ft"]) if pos.get("alt_ft") else "—",
          _vs_note(pos, t))
    _stat(c, 640, 1120, t["speed"],
          units.speed_str(pos["gs"]) if pos.get("gs") else "—", "")
    remaining = "—"
    if view.remaining_km is not None:
        remaining = (f"{units.from_km(view.remaining_km):,.0f} "
                     f"{units.distance_suffix}")
    _stat(c, 90, 1330, t["remaining"], remaining,
          t["est_note"] if view.estimated else _route_note(flight, view,
                                                            units, t))

    if footnote:
        # The traveller's next hop, in the stats grid's empty right cell —
        # most useful mid-connection, when the person watching the frame
        # wants to know what comes after this leg.
        word, route, next_detail = footnote
        c.text(640, 1319, word, size=30, fill=blue)
        c.text(640, 1390, route, size=42, weight="500")
        c.text(640, 1438, next_detail, size=27, fill=blue)
    c.line(90, 1500, 1110, 1500, stroke=accent, width=5)
    # The clock appears only while airborne, as an "as of" stamp. In the
    # waiting and landed states every render must be byte-identical: the
    # frame blits on hash change, and a footer minute-hand was forcing a
    # full 30-second panel refresh of an otherwise unchanged screen.
    day = f"{now.day} {t['months'][now.month]} {now.year}"
    if view.phase == AIRBORNE:
        c.text(90, 1552, f"{day} · {now:%H:%M} · {label}",
               size=30, fill=blue)
    else:
        c.text(90, 1552, f"{day} · {label}", size=30, fill=blue)
    return c


def _clock(epoch: float, flight: Session, side: str, t: dict) -> str:
    """"21:38 local time" in that airport's own clock; a bare UTC-free
    "21:38" in the server's when the airport's zone is not known yet."""
    tz = flight.place(side).get("tz")
    try:
        zone = ZoneInfo(tz) if tz else None
    except (KeyError, ValueError):
        zone = None
    if zone is None:
        return f"{datetime.fromtimestamp(epoch):%H:%M}"
    return f"{datetime.fromtimestamp(epoch, zone):%H:%M} {t['local']}"


def _headline(flight: Session, view, t: dict) -> str:
    if view.phase == LANDED:
        if view.landed_at is None:
            return t["landed"].capitalize()
        return t["landed_at"].format(
            hh=_clock(view.landed_at, flight, "destination", t))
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


def _detail(flight: Session, view, t: dict) -> str:
    if view.phase == LANDED:
        if view.hold_minutes is None:
            return ""
        return t["hold"].format(m=view.hold_minutes)
    if view.phase == SCHEDULED:
        if view.left_gate_at:
            return t["left_gate"].format(
                hh=_clock(view.left_gate_at, flight, "origin", t))
        if view.delay_minutes and flight.t("est_out"):
            return t["delayed"].format(
                hh=_clock(flight.t("est_out"), flight, "origin", t))
        where = []
        if flight.terminal_origin:
            where.append(t["terminal"].format(t=flight.terminal_origin))
        if flight.gate_origin:
            where.append(t["gate"].format(g=flight.gate_origin))
        return " · ".join(where)
    if view.estimated:
        return t["est_detail"]
    due = flight.arr_due
    if due and not view.overdue:
        return t["arriving"].format(hh=_clock(due, flight, "destination", t))
    return ""


def _route_note(flight: Session, view, units: Units, t: dict) -> str:
    total = flight.route_km
    if total is None:
        return ""
    return t["of_total"].format(
        d=f"{units.from_km(total):,.0f} {units.distance_suffix}",
        p=(view.progress or 0) * 100)


def _vs_note(pos: dict, t: dict) -> str:
    change = pos.get("change")
    if change == "C":
        return t["climbing"]
    if change == "D":
        return t["descending"]
    return t["level"] if pos.get("alt_ft") else ""


def _stat(c: Canvas, x: float, y: float, caption: str, value: str,
          note: str) -> None:
    c.text(x, y, caption, size=30, fill=palette.HEX["blue"])
    c.text(x, y + 78, value, size=76, weight="500")
    if note:
        c.text(x, y + 122, note, size=27)


def schedule_line(flight: Session, viewer_tz: str, lang: str = "en") -> str | None:
    """"LHR 19:05 – CPH 21:38   ·   in Italia 20:05 – 22:38": the flight's
    gate times as FlightAware has them now (actual, else estimated, else
    scheduled), in the airports' own clocks and then the viewer's. None
    until FlightAware has given both times and both airports' zones."""
    out = flight.first("act_out", "est_out", "sched_out", "act_off",
                       "est_off", "sched_off")
    arr = flight.first("act_in", "est_in", "sched_in", "act_on", "est_on",
                       "sched_on")
    o, d = flight.place("origin"), flight.place("destination")
    if not (out and arr and o.get("tz") and d.get("tz")):
        return None
    try:
        oz, dz, vz = ZoneInfo(o["tz"]), ZoneInfo(d["tz"]), ZoneInfo(viewer_tz)
    except (KeyError, ValueError):
        return None
    dep_local = datetime.fromtimestamp(out, oz)
    arr_local = datetime.fromtimestamp(arr, dz)
    left = (f"{o.get('iata') or ''} {dep_local:%H:%M} – "
            f"{d.get('iata') or ''} {arr_local:%H:%M}")
    dep_v = datetime.fromtimestamp(out, vz)
    arr_v = datetime.fromtimestamp(arr, vz)
    where = ("in Italia" if lang == "it"
             else vz.key.rsplit("/", 1)[-1].replace("_", " "))
    return (f"{left}   ·   {where} {dep_v:%H:%M} – {arr_v:%H:%M}"
            + (" +1" if arr_v.date() > dep_v.date() else ""))
