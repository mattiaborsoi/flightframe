"""Render sample posters without a server, an API key or a frame.

    PYTHONPATH=. python tools/preview_posters.py out/preview [epoch]

Writes a PNG of every state of both posters, in both languages, plus the
layouts that break first (long names, eight queued flights, a route across
the date line, airports the map does not know). The PNGs use the panel's
own six inks, so they are what the glass will show. All the data is made
up. Pass an epoch to pin the clock, for comparing two machines' renders.

Wants the three poster fonts installed (see the Dockerfile).
"""
import sys
import time
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

from flightframe import canvas, shapes, units
from flightframe.render import (charge as charge_design,
                                flight as flight_design, next as next_design)
from flightframe.tracking import AIRBORNE, LANDED, SCHEDULED, Session

out = Path(sys.argv[1])
out.mkdir(parents=True, exist_ok=True)
lib = shapes.Library(Path("cache"))
now = float(sys.argv[2]) if len(sys.argv) > 2 else time.time()
viewer = datetime.fromtimestamp(now, ZoneInfo("Europe/London"))


def session(phase: str) -> Session:
    s = Session(
        key="row1", flight_no="BA117", owner="t", created_at=now,
        fa_flight_id="BAW117-1-airline-1p", ident_iata="BA117",
        ident_icao="BAW117", airline_icao="BAW",
        origin={"iata": "LHR", "city": "London", "tz": "Europe/London"},
        destination={"iata": "JFK", "city": "New York", "tz": "America/New_York"},
        registration="G-VIIF", aircraft_type="B772", phase=phase,
        route_km=5546.0, last_try_at=now - 60, last_ok_at=now - 60,
        terminal_origin="5", gate_origin="B36",
        terminal_destination="8", gate_destination="12",
    )
    s.hint = {"airline": "British Airways"}
    s.times = {"sched_out": now + 3600, "est_out": now + 4500,
               "sched_on": now + 9 * 3600, "est_on": now + 9 * 3600}
    if phase != SCHEDULED:
        s.times.update(act_out=now - 4 * 3600, act_off=now - 4 * 3600 + 900,
                       est_on=now + 3 * 3600)
        s.position = {"lat": 52.0, "lon": -38.5, "alt_ft": 37000.0, "gs": 480.0,
                      "heading": 262, "change": "-", "ts": now - 120}
    if phase == LANDED:
        s.times["act_on"] = now - 300
    return s


foot = ("Next", "New York → London", "BA112 · 12/Dec/2026 · 18:30")
for phase in (SCHEDULED, AIRBORNE, LANDED):
    s = session(phase)
    for lang in ("en", "it"):
        c = flight_design.render(
            s, label="Sample frame", shapes=lib, units=units.get("metric"),
            now=viewer, footnote=foot,
            schedule_line=flight_design.schedule_line(s, "Europe/London", lang),
            lang=lang,
        )
        canvas.render(c, out, f"flight-{phase}-{lang}")

s = session(AIRBORNE)
s.last_ok_at = now - 3 * 3600
canvas.render(
    flight_design.render(s, label="Sample frame", shapes=lib, units=units.get("metric"),
                         now=viewer, lang="en"),
    out, "flight-estimated-en",
)

d = viewer.date()
rows = [
    dict(id=1, flight_no="BA432", date=str(d + timedelta(days=13)), dep_time="07:25", arr_time="09:45",
         origin="LHR", destination="AMS", origin_city="London", destination_city="Amsterdam",
         aircraft="Airbus A320", airline_icao="BAW", airline_name="British Airways"),
    dict(id=2, flight_no="BA433", date=str(d + timedelta(days=17)), dep_time="18:55", arr_time="19:15",
         origin="AMS", destination="LHR", origin_city="Amsterdam", destination_city="London",
         aircraft="Airbus A319", airline_icao="BAW", airline_name="British Airways"),
    dict(id=3, flight_no="SK987", date=str(d + timedelta(days=40)), dep_time="23:20", arr_time="19:00",
         arr_day_offset=1, origin="CPH", destination="ICN", origin_city="Copenhagen",
         destination_city="Seoul", aircraft="Airbus A350-900", airline_icao="SAS", airline_name="SAS"),
]
for lang in ("en", "it"):
    canvas.render(
        next_design.render(rows, name="Sam", lang=lang, now=viewer.replace(tzinfo=None), shapes=lib),
        out, f"next-{lang}",
    )
canvas.render(next_design.render([], name="Sam", lang="en", shapes=lib), out, "next-empty-en")
for lang in ("en", "it"):
    canvas.render(charge_design.render(label="Sample frame", lang=lang),
                  out, f"charge-{lang}")
print(sorted(p.name for p in out.glob("*.png")))


# -- stress cases: the layouts that break first -----------------------------
def stress():
    from flightframe.render import world_map
    # 1. Italian, overnight long-haul, long names, climbing, no next flight
    s = session(AIRBORNE)
    s.flight_no = s.ident_iata = "SK987"; s.airline_icao = "SAS"
    s.hint = {"airline": "Scandinavian Airlines System"}
    s.origin = {"iata": "CPH", "city": "Copenhagen", "tz": "Europe/Copenhagen"}
    s.destination = {"iata": "ICN", "city": "Seoul", "tz": "Asia/Seoul"}
    s.aircraft_type, s.registration, s.route_km = "A359", "SE-RSF", 8100.0
    s.times.update(act_off=now - 1200, act_out=now - 2000, est_on=now + 9.5 * 3600)
    s.position = {"lat": 59.5, "lon": 22.0, "alt_ft": 21000.0, "gs": 410.0,
                  "heading": 62, "change": "C", "ts": now - 120}
    canvas.render(flight_design.render(
        s, label="Sample frame", shapes=lib, units=units.get("metric"), now=viewer,
        schedule_line=flight_design.schedule_line(s, "Europe/Rome", "it"), lang="it"),
        out, "stress-flight-longhaul-it")
    # 2. Across the date line, imperial, descending, overdue
    s = session(AIRBORNE)
    s.flight_no = s.ident_iata = "NH106"; s.airline_icao = "ANA"
    s.hint = {"airline": "All Nippon Airways"}
    s.origin = {"iata": "HND", "city": "Tokyo", "tz": "Asia/Tokyo"}
    s.destination = {"iata": "LAX", "city": "Los Angeles", "tz": "America/Los_Angeles"}
    s.aircraft_type, s.registration, s.route_km = "B77W", "JA790A", 8830.0
    s.times.update(act_off=now - 9 * 3600, act_out=now - 9.3 * 3600, est_on=now - 240)
    s.position = {"lat": 34.5, "lon": -121.0, "alt_ft": 9000.0, "gs": 260.0,
                  "heading": 110, "change": "D", "ts": now - 200}
    canvas.render(flight_design.render(
        s, label="Sample frame", shapes=lib, units=units.get("aviation"), now=viewer,
        footnote=("Next", "Los Angeles → San Francisco", "UA1234 · 14/Dec/2026 · 09:10"),
        schedule_line=flight_design.schedule_line(s, "Europe/London", "en"), lang="en"),
        out, "stress-flight-dateline-en")
    # 3. Waiting, on time, no gate yet, unknown airports, unknown type
    s = session(SCHEDULED)
    s.terminal_origin = s.gate_origin = None
    s.origin = {"iata": "XQP", "city": "Quepos", "tz": "America/Costa_Rica"}
    s.destination = {"iata": "SJO", "city": "San José", "tz": "America/Costa_Rica"}
    s.aircraft_type, s.registration = "C208", None
    s.times.update(est_out=now + 3600)
    canvas.render(flight_design.render(
        s, label="Sample frame", shapes=lib, units=units.get("metric"), now=viewer,
        schedule_line=flight_design.schedule_line(s, "Europe/London", "en"), lang="en"),
        out, "stress-flight-waiting-bare-en")
    # 4. Short hop in Italy, landed, Italian
    s = session(LANDED)
    s.flight_no = s.ident_iata = "AZ1463"; s.airline_icao = "ITY"
    s.hint = {"airline": "ITA Airways"}
    s.origin = {"iata": "VCE", "city": "Venice", "tz": "Europe/Rome"}
    s.destination = {"iata": "FCO", "city": "Rome", "tz": "Europe/Rome"}
    s.aircraft_type, s.registration, s.route_km = "BCS3", "EI-HHM", 410.0
    canvas.render(flight_design.render(
        s, label="Sample frame", shapes=lib, units=units.get("metric"), now=viewer,
        footnote=("Poi", "Rome → London", "BA553 · 21/Dic/2026 · 12:40"),
        schedule_line=flight_design.schedule_line(s, "Europe/Rome", "it"), lang="it"),
        out, "stress-flight-landed-short-it")

    # travel board: eight flights, tomorrow, delayed with gate, a cancellation
    base = dict(airline_icao="BAW", airline_name="British Airways")
    many = [
        dict(base, id=1, flight_no="BA2578", date=str(d + timedelta(days=1)), dep_time="06:40",
             arr_time="09:55", origin="LGW", destination="VCE", origin_city="London",
             destination_city="Venice", aircraft="Airbus A320 NEO", delay_min=35,
             dep_terminal="S", dep_gate="104", registration="G-TTNA",
             origin_lat=51.148, origin_lon=-0.190, destination_lat=45.505, destination_lon=12.352),
        dict(base, id=2, flight_no="BA2579", date=str(d + timedelta(days=4)), dep_time="10:45",
             arr_time="12:00", origin="VCE", destination="LGW", origin_city="Venice",
             destination_city="London", aircraft="Airbus A320 NEO", airline_status="Cancelled"),
    ] + [
        dict(id=10 + i, flight_no=f"SK{900 + i}", date=str(d + timedelta(days=9 + 6 * i)),
             dep_time="12:15", arr_time="07:30", arr_day_offset=1, origin="CPH", destination="SFO",
             origin_city="Copenhagen", destination_city="San Francisco", aircraft="Airbus A350-900",
             airline_icao="SAS", airline_name="SAS") for i in range(6)
    ]
    for lang in ("en", "it"):
        canvas.render(next_design.render(many, name="Sam", lang=lang,
                                         now=viewer.replace(tzinfo=None), shapes=lib),
                      out, f"stress-next-busy-{lang}")
    # one flight in five days (yellow band), a note, across the date line
    one = [dict(id=1, flight_no="NH106", date=str(d + timedelta(days=5)), dep_time="21:55",
                arr_time="14:55", origin="HND", destination="LAX", origin_city="Tokyo",
                destination_city="Los Angeles", aircraft="Boeing 777-300ER",
                airline_icao="ANA", airline_name="All Nippon Airways", note="Seat 34K, window")]
    canvas.render(next_design.render(one, name="Maria Giovanna", lang="it",
                                     now=viewer.replace(tzinfo=None), shapes=lib),
                  out, "stress-next-single-it")
    # five flights: the most that still gets the route map
    canvas.render(next_design.render(rows + many[3:5], name="Sam", lang="en",
                                     now=viewer.replace(tzinfo=None), shapes=lib),
                  out, "stress-next-five-en")
    # two flights, tomorrow, gate and tail number published, in nautical miles
    two = [dict(many[0], delay_min=0), many[2]]
    canvas.render(next_design.render(two, name="Sam", lang="en",
                                     now=viewer.replace(tzinfo=None), shapes=lib,
                                     units=units.get("aviation")),
                  out, "stress-next-two-en")


stress()
for f in out.glob("*.bin"):
    f.unlink()
print(sorted(p.name for p in out.glob("stress-*.png")))
