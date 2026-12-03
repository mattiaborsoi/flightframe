"""The tracker, flown end to end against a simulated FlightAware.

No network. `FakeFlightAware` answers the three AeroAPI calls the way the
real service does (same URLs, same field names, checked against the real
answers in tests/fixtures/), from a script of when each flight leaves the
gate, takes off and lands. The engine is then stepped through whole flights
on a fake clock, one renderer pass at a time.

Each class below is one promise, and most are a failure that really
happened on a six-flight trip in November 2026.

    python -m unittest tests.test_tracking -v
"""
from __future__ import annotations

import json
import time
import unittest
import urllib.parse
from datetime import datetime, timezone
from pathlib import Path
from tempfile import TemporaryDirectory

from flightframe import apilog, config, flightaware, tracking
from flightframe.device import DeviceAPI
from flightframe.registry import Registry
from flightframe.tracking import AIRBORNE, LANDED, SCHEDULED

FIXTURES = Path(__file__).parent / "fixtures"
PASS_S = 180                       # the renderer's loop


def utc(y, mo, d, h=0, mi=0) -> float:
    return datetime(y, mo, d, h, mi, tzinfo=timezone.utc).timestamp()


def iso(epoch: float | None) -> str | None:
    if epoch is None:
        return None
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(epoch))


AIRPORTS = {
    "LHR": ("EGLL", "London", "Europe/London"),
    "CPH": ("EKCH", "Copenhagen", "Europe/Copenhagen"),
    "ICN": ("RKSI", "Seoul", "Asia/Seoul"),
    "ARN": ("ESSA", "Stockholm", "Europe/Stockholm"),
    "JFK": ("KJFK", "New York", "America/New_York"),
    "TSA": ("RCSS", "Taipei", "Asia/Taipei"),
}


class FakeFlightAware:
    """Scripted flights, served as AeroAPI would serve them at `clock()`."""

    def __init__(self, clock):
        self.clock = clock
        self.flights: dict[str, dict] = {}
        self.calls: list[tuple[str, str]] = []     # (op, ident-or-id)
        self.down = False                          # True -> every call 503s

    def add(self, fid, ident_iata, ident_icao, origin, destination, *,
            sched_out, out=None, off=None, on=None, reg="SE-ABC",
            typ="A20N", cancelled=False, delay_known_at=None):
        """`out`/`off`/`on` are when things really happen; None = never.
        Before `delay_known_at` the estimates still equal the schedule."""
        out = sched_out if out is None else out
        self.flights[fid] = dict(
            fid=fid, ident_iata=ident_iata, ident_icao=ident_icao,
            origin=origin, destination=destination, sched_out=sched_out,
            out=out, off=off if off is not None else out + 900, on=on,
            reg=reg, typ=typ, cancelled=cancelled,
            delay_known_at=delay_known_at)
        return fid

    # -- AeroAPI payloads -------------------------------------------------

    def _airport(self, code):
        icao, city, tz = AIRPORTS[code]
        return {"code": icao, "code_icao": icao, "code_iata": code,
                "code_lid": None, "timezone": tz, "name": city, "city": city,
                "airport_info_url": f"/airports/{icao}"}

    def _record(self, f, now):
        block = (f["on"] - f["off"]) if f["on"] else 2 * 3600
        sched_off = f["sched_out"] + 900
        sched_on = sched_off + block
        knows = f["delay_known_at"] is None or now >= f["delay_known_at"]
        left, up = now >= f["out"], now >= f["off"]
        down = f["on"] is not None and now >= f["on"]
        est_out = f["out"] if (knows or left) else f["sched_out"]
        est_off = f["off"] if (knows or up) else sched_off
        est_on = (f["on"] if f["on"] else est_off + block) \
            if (knows or up) else sched_on
        progress = 0
        if down:
            progress = 100
        elif up:
            progress = int(100 * (now - f["off"]) / max(1, est_on - f["off"]))
            progress = max(0, min(99, progress))
        status = ("Cancelled" if f["cancelled"] else "Arrived / Gate Arrival"
                  if down else "En Route / On Time" if up else
                  "Taxiing / Left Gate" if left else "Scheduled")
        return {
            "ident": f["ident_icao"], "ident_icao": f["ident_icao"],
            "ident_iata": f["ident_iata"], "fa_flight_id": f["fid"],
            "operator": f["ident_icao"][:3], "operator_icao": f["ident_icao"][:3],
            "registration": f["reg"], "blocked": False, "diverted": False,
            "cancelled": f["cancelled"], "position_only": False,
            "origin": self._airport(f["origin"]),
            "destination": self._airport(f["destination"]),
            "filed_ete": int(block),
            "scheduled_out": iso(f["sched_out"]), "estimated_out": iso(est_out),
            "actual_out": iso(f["out"]) if left and not f["cancelled"] else None,
            "scheduled_off": iso(sched_off), "estimated_off": iso(est_off),
            "actual_off": iso(f["off"]) if up and not f["cancelled"] else None,
            "scheduled_on": iso(sched_on), "estimated_on": iso(est_on),
            "actual_on": iso(f["on"]) if down else None,
            "scheduled_in": iso(sched_on + 600), "estimated_in": iso(est_on + 600),
            "actual_in": iso(f["on"] + 600) if down and now >= f["on"] + 600 else None,
            "progress_percent": progress, "status": status,
            "aircraft_type": f["typ"], "route_distance": 600,
            "gate_origin": "B33", "gate_destination": None,
            "terminal_origin": "5", "terminal_destination": None,
            "type": "Airline",
        }

    def _position(self, f, now):
        up = now >= f["off"] and not (f["on"] and now >= f["on"])
        last = None
        if up:
            last = {"fa_flight_id": f["fid"], "altitude": 380,
                    "altitude_change": "-", "groundspeed": 450, "heading": 90,
                    "latitude": 55.0, "longitude": 5.0,
                    "timestamp": iso(now - 30), "update_type": "A"}
        return {"ident": f["ident_icao"], "fa_flight_id": f["fid"],
                "actual_off": iso(f["off"]) if now >= f["off"] else None,
                "actual_on": None, "last_position": last}

    # -- the HTTP face ----------------------------------------------------

    def fetch(self, url: str, headers: dict) -> tuple[int, bytes]:
        assert headers.get("x-apikey"), "calls must carry the API key"
        parsed = urllib.parse.urlparse(url)
        query = urllib.parse.parse_qs(parsed.query)
        parts = parsed.path.split("/aeroapi/flights/", 1)[1].split("/")
        target = urllib.parse.unquote(parts[0])
        now = self.clock()
        if len(parts) == 2 and parts[1] == "position":
            op = "position"
        elif query.get("ident_type") == ["fa_flight_id"]:
            op = "flight"
        else:
            op = "lookup"
        self.calls.append((op, target))
        if self.down:
            return 503, b'{"title":"Service Unavailable"}'
        if op == "position":
            f = self.flights.get(target)
            return (200, json.dumps(self._position(f, now)).encode()) if f \
                else (404, b"{}")
        if op == "flight":
            f = self.flights.get(target)
            found = [self._record(f, now)] if f else []
            return 200, json.dumps({"flights": found}).encode()
        start = flightaware.epoch(query["start"][0])
        end = flightaware.epoch(query["end"][0])
        found = [self._record(f, now) for f in self.flights.values()
                 if target in (f["ident_iata"], f["ident_icao"])
                 and start <= f["sched_out"] <= end]
        found.sort(key=lambda r: r["scheduled_out"], reverse=True)
        return 200, json.dumps({"flights": found}).encode()


class World:
    """A data folder, a registry with a traveller and a follower, a fake
    FlightAware and a clock."""

    def __init__(self, tmp: str, start: float, cap_usd: float = 4.50):
        self.dir = Path(tmp)
        self.now = start
        self.registry = Registry(self.dir / "app.sqlite")
        self.registry.tenant_add("traveller", "Traveller", 51.5, -0.1, "London",
                                 tz="Europe/London")
        self.registry.tenant_add("family", "Family", 45.9, 12.5, "Casa",
                                 tz="Europe/Rome")
        self.registry.tenant_admin_update(
            "family", {"follows_flights_of": "traveller"})
        self.fa = FakeFlightAware(lambda: self.now)
        self.store = tracking.Store(self.dir)
        self.client = flightaware.Client("test-key", self.dir, "test/0.1",
                                         cap_usd=cap_usd, fetch=self.fa.fetch)
        self.engine = tracking.Engine(self.store, self.client, self.registry)

    def tenant(self, tid):
        return self.registry.tenant(tid)

    def list_flight(self, flight_no, date, dep_hhmm, dep_off, arr_hhmm,
                    arr_off, origin, destination, arr_day=0) -> int:
        fid = self.registry.flight_add("traveller", flight_no, date,
                                       origin=origin, destination=destination)
        self.registry.flight_refresh(fid, {
            "dep_time": dep_hhmm, "dep_offset_min": dep_off,
            "arr_time": arr_hhmm, "arr_offset_min": arr_off,
            "arr_day_offset": arr_day or None,
            "airline_status": "Expected"}, self.now)
        return fid

    def row(self, fid) -> dict:
        rows = self.registry.flights_for("traveller", include_done=True)
        return next(r for r in rows if r["id"] == fid)

    def shown(self, tid) -> tracking.Session | None:
        return tracking.for_tenant(self.store, self.registry,
                                   self.tenant(tid), self.now)

    def run_until(self, end: float, watch=None) -> None:
        """One renderer pass every three minutes until `end`."""
        while self.now < end:
            self.engine.run(self.now)
            if watch:
                watch(self.now)
            self.now += PASS_S

    def cost(self) -> float:
        return apilog.month_cost(self.dir, flightaware.SERVICE)

    def archived(self) -> list[Path]:
        return self.store.archived(50)

    def events(self, folder: Path) -> list[str]:
        return [json.loads(line)["event"] for line in
                (folder / "events.jsonl").read_text().splitlines()]


# -- the right dated flight ---------------------------------------------------

class Pinning(unittest.TestCase):
    """A flight number flies every day. Picking the wrong day, or the
    wrong leg, is how a tracker ends up following someone else's flight."""

    def setUp(self):
        self.flights = json.loads(
            (FIXTURES / "aeroapi_lookup_14_days.json").read_text())["flights"]

    def pick(self, **kw):
        base = dict(hint_dep=None, origin=None, destination=None, date=None,
                    now=utc(2026, 12, 3, 15, 0))
        base.update(kw)
        return tracking.pick_instance(self.flights, **base)

    def test_fourteen_days_of_one_number_and_the_listed_day_wins(self):
        pick, why = self.pick(hint_dep=utc(2026, 11, 30, 8, 20),
                              origin="LHR", destination="JFK")
        self.assertEqual(pick["scheduled_out"], "2026-11-30T08:20:00Z")
        self.assertIn("0 min", why)

    def test_a_long_delay_cannot_tip_it_onto_the_next_day(self):
        """The list's time is the airline's REVISED time. Five hours late
        is still today's flight, not tomorrow's."""
        pick, _ = self.pick(hint_dep=utc(2026, 11, 30, 13, 20))
        self.assertEqual(pick["scheduled_out"], "2026-11-30T08:20:00Z")

    def test_nothing_within_twelve_hours_is_nothing_at_all(self):
        pick, why = self.pick(hint_dep=utc(2026, 12, 9, 8, 20))
        self.assertIsNone(pick)
        self.assertIn("from the expected time", why)

    def test_a_date_alone_is_read_on_the_departure_airports_calendar(self):
        pick, _ = self.pick(date="2026-11-27")
        self.assertEqual(pick["scheduled_out"], "2026-11-27T08:20:00Z")
        self.assertIsNone(self.pick(date="2026-10-01")[0])

    def test_typed_into_the_dashboard_means_the_one_in_the_air(self):
        pick, why = self.pick()
        self.assertEqual(pick["fa_flight_id"],
                         "BAW117-1796112815-airline-839p")
        self.assertEqual(why, "in the air now")

    def test_typed_in_with_nothing_flying_means_the_next_to_leave(self):
        pick, why = self.pick(now=utc(2026, 12, 3, 20, 0))
        # by then today's has landed in this snapshot's future; drop it
        later = [f for f in self.flights if not f["actual_off"]]
        pick, why = tracking.pick_instance(
            later, hint_dep=None, origin=None, destination=None, date=None,
            now=utc(2026, 12, 3, 20, 0))
        self.assertEqual(pick["scheduled_out"], "2026-12-04T08:20:00Z")
        self.assertEqual(why, "next departure")

    def test_two_legs_under_one_number_are_told_apart_by_route(self):
        def leg(fid, o, d, out):
            return {"fa_flight_id": fid, "scheduled_out": iso(out),
                    "origin": {"code_iata": o, "timezone": "UTC"},
                    "destination": {"code_iata": d, "timezone": "UTC"}}
        legs = [leg("a", "SYD", "SIN", utc(2026, 12, 3, 6, 0)),
                leg("b", "SIN", "LHR", utc(2026, 12, 3, 15, 0))]
        pick, _ = tracking.pick_instance(
            legs, hint_dep=utc(2026, 12, 3, 9, 0), origin="SIN",
            destination="LHR", date=None, now=utc(2026, 12, 3, 8, 0))
        self.assertEqual(pick["fa_flight_id"], "b")


class RealAnswers(unittest.TestCase):
    """The parser, against answers saved from the real API (BA117,
    3 December 2026, mid-Atlantic)."""

    def session(self):
        return tracking.Session(key="row1", flight_no="BA117", owner="t",
                                created_at=0.0, fa_flight_id="x")

    def test_a_flight_in_the_air(self):
        fa = json.loads((FIXTURES / "aeroapi_flight_enroute.json")
                        .read_text())["flights"][0]
        s = self.session()
        now = utc(2026, 12, 3, 14, 51)
        notes = tracking.apply_flight(s, fa, now)
        self.assertEqual(s.phase, AIRBORNE)
        self.assertEqual((s.ident_iata, s.registration, s.aircraft_type),
                         ("BA117", "G-VIIF", "B772"))
        self.assertEqual(s.origin["iata"], "LHR")
        self.assertEqual(s.destination["tz"], "America/New_York")
        self.assertEqual(s.t("act_off"), utc(2026, 12, 3, 8, 43) + 37)
        self.assertIsNone(s.t("act_on"))
        self.assertAlmostEqual(s.route_km, 3446 * 1.609344, places=0)
        self.assertTrue(any("took off" in n for n in notes))
        view = s.view(now)
        self.assertFalse(view.estimated)
        self.assertAlmostEqual(view.eta_minutes, 56, delta=1)
        self.assertAlmostEqual(view.progress, 0.868, delta=0.01)

    def test_a_position(self):
        pos = json.loads((FIXTURES / "aeroapi_position.json").read_text())
        s = self.session()
        s.phase = AIRBORNE
        tracking.apply_position(s, pos, utc(2026, 12, 3, 14, 51))
        self.assertEqual(s.position["alt_ft"], 40_000)      # FL400
        self.assertEqual(s.position["gs"], 445)
        self.assertEqual(s.position["change"], "D")
        self.assertAlmostEqual(s.position["lat"], 44.37955)


# -- whole flights ------------------------------------------------------------

class ShortFlight(unittest.TestCase):
    """London to Copenhagen, 25 minutes late: the ordinary case, start to
    finish, on both frames at once."""

    def setUp(self):
        self.tmp = TemporaryDirectory()
        self.w = World(self.tmp.name, utc(2026, 11, 19, 15, 0))
        w = self.w
        self.row = w.list_flight("SK1516", "2026-11-19", "18:40", 0,
                                 "21:30", 60, "LHR", "CPH")
        self.off, self.on = utc(2026, 11, 19, 19, 5), utc(2026, 11, 19, 20, 38)
        w.fa.add("SAS1516-today", "SK1516", "SAS1516", "LHR", "CPH",
                 sched_out=utc(2026, 11, 19, 18, 40),
                 out=utc(2026, 11, 19, 18, 52), off=self.off, on=self.on,
                 reg="EI-SIH", delay_known_at=utc(2026, 11, 19, 18, 30))
        # the same number yesterday and tomorrow, and the aircraft's next leg
        w.fa.add("SAS1516-yesterday", "SK1516", "SAS1516", "LHR", "CPH",
                 sched_out=utc(2026, 11, 18, 18, 40),
                 on=utc(2026, 11, 18, 20, 30))
        w.fa.add("SAS1516-tomorrow", "SK1516", "SAS1516", "LHR", "CPH",
                 sched_out=utc(2026, 11, 20, 18, 40))
        w.fa.add("SAS1706-nextleg", "SK1706", "SAS1706", "CPH", "ARN",
                 sched_out=utc(2026, 11, 19, 21, 30), reg="EI-SIH")

    def tearDown(self):
        self.tmp.cleanup()

    def test_start_to_finish(self):
        w = self.w
        seen: dict[str, list] = {"traveller": [], "family": []}

        def watch(now):
            for tid in seen:
                s = w.shown(tid)
                seen[tid].append((now, s.view(now).phase if s else None,
                                  s.fa_flight_id if s else None))
        w.run_until(utc(2026, 11, 19, 22, 0), watch)

        # Both frames saw the same thing at every pass.
        self.assertEqual(seen["traveller"], seen["family"])
        phases = {now: phase for now, phase, _ in seen["traveller"]}

        def at(h, m):
            return phases[utc(2026, 11, 19, h, m)]
        self.assertIsNone(at(16, 30))                 # before the takeover
        self.assertEqual(at(16, 45), SCHEDULED)       # two hours before 18:40
        self.assertEqual(at(18, 57), SCHEDULED)       # left the gate, taxiing
        self.assertEqual(at(19, 15), AIRBORNE)        # off at 19:05
        self.assertEqual(at(20, 30), AIRBORNE)
        self.assertEqual(at(20, 45), LANDED)          # on at 20:38
        self.assertEqual(at(21, 6), LANDED)           # the half-hour hold
        self.assertIsNone(at(21, 15))                 # and gone

        # It only ever followed today's flight.
        self.assertEqual({fid for _, _, fid in seen["traveller"] if fid},
                         {"SAS1516-today"})
        asked = {target for op, target in w.fa.calls if op != "lookup"}
        self.assertEqual(asked, {"SAS1516-today"})

        self.assertEqual(w.row(self.row)["status"], "done")
        self.assertEqual(w.row(self.row)["registration"], "EI-SIH")
        self.assertEqual(w.store.active(), [])

    def test_the_take_off_is_noticed_within_minutes(self):
        w = self.w
        first_airborne = []

        def watch(now):
            s = w.shown("traveller")
            if s and s.phase == AIRBORNE and not first_airborne:
                first_airborne.append(now)
        w.run_until(utc(2026, 11, 19, 19, 40), watch)
        self.assertLessEqual(first_airborne[0] - self.off, 7 * 60)

    def test_everything_is_on_the_record(self):
        w = self.w
        w.run_until(utc(2026, 11, 19, 22, 0))
        folder, = w.archived()
        events = w.events(folder)
        text = "\n".join(events)
        self.assertIn("opened from the flight list", events[0])
        self.assertIn("pinned to SAS1516-today", text)
        self.assertIn("phase scheduled -> airborne: took off 19:05Z", text)
        self.assertIn("phase airborne -> landed: landed 20:38Z", text)
        self.assertIn("aircraft: EI-SIH", text)
        self.assertEqual(events[-1], "ended: landed")
        raw = sorted(p.name for p in (folder / "raw").iterdir())
        self.assertTrue(any(n.endswith("-lookup.json") for n in raw))
        self.assertTrue(any(n.endswith("-position.json") for n in raw))
        self.assertGreater(len(raw), 10)
        state = json.loads((folder / "state.json").read_text())
        self.assertEqual(state["end_reason"], "landed")

    def test_it_costs_cents(self):
        w = self.w
        w.run_until(utc(2026, 11, 19, 22, 0))
        calls = len(w.fa.calls)
        self.assertLess(calls, 55, f"{calls} FlightAware calls for a 90-minute flight")
        self.assertLess(w.cost(), 0.40)
        usage = apilog.usage(w.dir)
        month = next(iter(usage.values()))
        self.assertEqual(sum(r["calls"] for r in month.values()), calls)
        self.assertEqual(sum(r["failed"] for r in month.values()), 0)


class LongHaulOvernight(unittest.TestCase):
    """Copenhagen to Seoul, 23:20 to 19:00 the next day. The old tracker
    declared it landed five and a half hours early, and its schedule
    stopped updating at midnight UTC."""

    def setUp(self):
        self.tmp = TemporaryDirectory()
        self.w = World(self.tmp.name, utc(2026, 11, 19, 20, 0))
        self.row = self.w.list_flight("SK987", "2026-11-19", "23:20", 60,
                                      "19:00", 540, "CPH", "ICN", arr_day=1)
        self.off, self.on = utc(2026, 11, 19, 22, 41), utc(2026, 11, 20, 9, 48)
        self.w.fa.add("SAS987-today", "SK987", "SAS987", "CPH", "ICN",
                      sched_out=utc(2026, 11, 19, 22, 20), off=self.off,
                      on=self.on, reg="SE-RSF", typ="A359")

    def tearDown(self):
        self.tmp.cleanup()

    def test_airborne_from_wheels_up_to_wheels_down_and_not_a_pass_less(self):
        w = self.w
        wrong = []

        def watch(now):
            s = w.shown("family")
            phase = s.view(now).phase if s else None
            if self.off + 420 <= now < self.on and phase != AIRBORNE:
                wrong.append((tracking._hm(now), phase))
            if now < self.off and phase not in (None, SCHEDULED):
                wrong.append((tracking._hm(now), phase))
        w.run_until(utc(2026, 11, 20, 11, 0), watch)
        self.assertEqual(wrong, [])
        self.assertEqual(w.row(self.row)["status"], "done")
        folder, = w.archived()
        self.assertIn("phase airborne -> landed: landed 09:48Z",
                      "\n".join(w.events(folder)))

    def test_eleven_hours_cost_well_under_a_dollar(self):
        w = self.w
        w.run_until(utc(2026, 11, 20, 11, 0))
        self.assertLess(len(w.fa.calls), 90)
        self.assertLess(w.cost(), 0.80)

    def test_a_cruising_frame_sleeps_longer_than_one_on_approach(self):
        w = self.w
        w.run_until(utc(2026, 11, 20, 3, 0))
        self.assertEqual(w.shown("traveller").view(w.now).panel_interval_s, 1800)
        w.run_until(utc(2026, 11, 20, 9, 30))
        self.assertEqual(w.shown("traveller").view(w.now).panel_interval_s, 600)
        w.run_until(utc(2026, 11, 20, 9, 40))
        self.assertEqual(w.shown("traveller").view(w.now).panel_interval_s, 300)


class Connection(unittest.TestCase):
    """SK1516 into Copenhagen, SK987 out two hours later. The old tracker
    was still stuck on the first flight when the second left, never
    followed it, and filed it as "missed"."""

    def test_the_second_flight_is_followed_and_takes_the_glass(self):
        with TemporaryDirectory() as tmp:
            w = World(tmp, utc(2026, 11, 19, 16, 0))
            first = w.list_flight("SK1516", "2026-11-19", "18:40", 0,
                                  "21:30", 60, "LHR", "CPH")
            second = w.list_flight("SK987", "2026-11-19", "23:20", 60,
                                   "19:00", 540, "CPH", "ICN", arr_day=1)
            w.fa.add("one", "SK1516", "SAS1516", "LHR", "CPH",
                     sched_out=utc(2026, 11, 19, 18, 40),
                     off=utc(2026, 11, 19, 19, 5), on=utc(2026, 11, 19, 20, 38))
            w.fa.add("two", "SK987", "SAS987", "CPH", "ICN",
                     sched_out=utc(2026, 11, 19, 22, 20),
                     off=utc(2026, 11, 19, 22, 41), on=utc(2026, 11, 20, 9, 48))
            shown = {}
            w.run_until(utc(2026, 11, 20, 0, 0), lambda now: shown.update(
                {now: (s.label, s.view(now).phase)
                 if (s := w.shown("traveller")) else None}))

            def at(h, m):
                return shown[utc(2026, 11, 19, h, m)]
            # Both are open at once; the one in the air has the glass.
            self.assertEqual(at(20, 30), ("SK1516", AIRBORNE))
            self.assertEqual(at(20, 51), ("SK1516", LANDED))
            # The first flight's half hour is up; the connection waits.
            self.assertEqual(at(21, 30), ("SK987", SCHEDULED))
            self.assertEqual(at(23, 0), ("SK987", AIRBORNE))
            self.assertEqual(w.row(first)["status"], "done")
            self.assertEqual(w.row(second)["status"], "tracking")


class LateAndEarly(unittest.TestCase):
    def test_three_hours_late_waits_on_the_ground(self):
        """The clock passing the scheduled departure means nothing. Only
        an actual take-off time makes a flight airborne."""
        with TemporaryDirectory() as tmp:
            w = World(tmp, utc(2026, 11, 19, 16, 0))
            w.list_flight("SK1516", "2026-11-19", "18:40", 0, "21:30", 60,
                          "LHR", "CPH")
            off = utc(2026, 11, 19, 21, 50)
            w.fa.add("late", "SK1516", "SAS1516", "LHR", "CPH",
                     sched_out=utc(2026, 11, 19, 18, 40),
                     out=utc(2026, 11, 19, 21, 35), off=off,
                     on=utc(2026, 11, 19, 23, 25),
                     delay_known_at=utc(2026, 11, 19, 18, 0))
            early_airborne = []

            def watch(now):
                s = w.shown("traveller")
                if s and now < off and s.view(now).phase != SCHEDULED:
                    early_airborne.append(tracking._hm(now))
            w.run_until(utc(2026, 11, 19, 21, 30), watch)
            self.assertEqual(early_airborne, [])
            view = w.shown("traveller").view(w.now)
            self.assertAlmostEqual(view.delay_minutes, 175, delta=1)
            w.run_until(utc(2026, 11, 19, 22, 5))
            self.assertEqual(w.shown("traveller").phase, AIRBORNE)
            # and the wait did not turn into hours of five-minute calls
            self.assertLess(len(w.fa.calls), 60)

    def test_ten_minutes_early_is_caught_too(self):
        with TemporaryDirectory() as tmp:
            w = World(tmp, utc(2026, 11, 19, 16, 0))
            w.list_flight("SK1516", "2026-11-19", "18:40", 0, "21:30", 60,
                          "LHR", "CPH")
            off = utc(2026, 11, 19, 18, 42)           # off before sched_off
            w.fa.add("early", "SK1516", "SAS1516", "LHR", "CPH",
                     sched_out=utc(2026, 11, 19, 18, 40),
                     out=utc(2026, 11, 19, 18, 30), off=off,
                     on=utc(2026, 11, 19, 20, 5))
            w.run_until(utc(2026, 11, 19, 18, 51))
            self.assertEqual(w.shown("traveller").phase, AIRBORNE)
            w.run_until(utc(2026, 11, 19, 20, 15))
            self.assertEqual(w.shown("traveller").phase, LANDED)

    def test_cancelled_leaves_the_frame_and_is_filed_as_missed(self):
        with TemporaryDirectory() as tmp:
            w = World(tmp, utc(2026, 11, 19, 16, 0))
            row = w.list_flight("SK1516", "2026-11-19", "18:40", 0, "21:30",
                                60, "LHR", "CPH")
            w.fa.add("gone", "SK1516", "SAS1516", "LHR", "CPH",
                     sched_out=utc(2026, 11, 19, 18, 40), cancelled=True)
            w.run_until(utc(2026, 11, 19, 17, 0))
            self.assertIsNone(w.shown("traveller"))
            self.assertEqual(w.row(row)["status"], "missed")
            self.assertEqual(w.events(w.archived()[0])[-1], "ended: cancelled")


class WhenFlightAwareFails(unittest.TestCase):
    """No answer is not an answer. The old tracker read silence as a
    landing; this one reads it as silence."""

    def world(self, tmp):
        w = World(tmp, utc(2026, 11, 19, 20, 0))
        self.row = w.list_flight("SK987", "2026-11-19", "23:20", 60, "19:00",
                                 540, "CPH", "ICN", arr_day=1)
        self.on = utc(2026, 11, 20, 9, 48)
        w.fa.add("two", "SK987", "SAS987", "CPH", "ICN",
                 sched_out=utc(2026, 11, 19, 22, 20),
                 off=utc(2026, 11, 19, 22, 41), on=self.on)
        return w

    def test_an_outage_mid_flight_is_an_estimate_not_a_landing(self):
        with TemporaryDirectory() as tmp:
            w = self.world(tmp)
            w.run_until(utc(2026, 11, 20, 2, 0))
            self.assertFalse(w.shown("traveller").view(w.now).estimated)
            w.fa.down = True
            phases = set()
            w.run_until(utc(2026, 11, 20, 7, 0), lambda now: phases.add(
                (w.shown("traveller").view(now).phase,
                 w.shown("traveller").view(now).estimated)))
            self.assertIn((AIRBORNE, True), phases)
            self.assertNotIn(LANDED, {p for p, _ in phases})
            view = w.shown("traveller").view(w.now)
            self.assertIsNone(view.position)        # no made-up altitude
            self.assertIsNotNone(view.progress)     # but the bar still moves
            # FlightAware comes back: live again, and it lands when it lands.
            w.fa.down = False
            w.run_until(utc(2026, 11, 20, 9, 0))
            self.assertFalse(w.shown("traveller").view(w.now).estimated)
            w.run_until(utc(2026, 11, 20, 10, 0))
            self.assertEqual(w.shown("traveller").phase, LANDED)
            failed = apilog.recent(w.dir, 500, errors_only=True)
            self.assertTrue(failed and all(r["status"] == 503 for r in failed))
            self.assertTrue(all(r["cost"] == 0 for r in failed))

    def test_an_outage_that_never_ends_still_ends_the_session(self):
        """Seventeen hours of a finished flight on the wall, last time.
        Now: three hours past the estimated landing, at the outside."""
        with TemporaryDirectory() as tmp:
            w = self.world(tmp)
            w.run_until(utc(2026, 11, 20, 2, 0))
            w.fa.down = True
            w.run_until(utc(2026, 11, 20, 12, 40))
            self.assertIsNotNone(w.shown("traveller"))
            w.run_until(utc(2026, 11, 20, 13, 0))
            self.assertIsNone(w.shown("traveller"))
            self.assertEqual(w.row(self.row)["status"], "done")
            self.assertIn("no landing reported",
                          w.events(w.archived()[0])[-1])

    def test_no_api_key_at_all_falls_back_to_the_airline_schedule(self):
        with TemporaryDirectory() as tmp:
            w = self.world(tmp)
            w.client.key = ""
            w.run_until(utc(2026, 11, 19, 22, 0))
            self.assertEqual(w.shown("traveller").view(w.now).phase, SCHEDULED)
            # the schedule feed says it left; show an estimate
            self.registry_status(w, "EnRoute")
            w.now = utc(2026, 11, 20, 3, 0)
            w.engine.run(w.now)
            view = w.shown("traveller").view(w.now)
            self.assertEqual((view.phase, view.estimated), (AIRBORNE, True))
            self.assertEqual(w.fa.calls, [])
            # the airline says arrived: half an hour on the glass, then done
            self.registry_status(w, "Arrived")
            w.now = utc(2026, 11, 20, 10, 10)
            w.engine.run(w.now)
            self.assertEqual(w.shown("traveller").view(w.now).phase, LANDED)
            w.now = utc(2026, 11, 20, 10, 40)
            w.engine.run(w.now)
            self.assertIsNone(w.shown("traveller"))
            self.assertEqual(w.row(self.row)["status"], "done")

    def registry_status(self, w, status):
        w.registry.flight_refresh(self.row, {"airline_status": status}, w.now)

    def test_a_flight_flightaware_never_lists_is_given_up_on(self):
        with TemporaryDirectory() as tmp:
            w = World(tmp, utc(2026, 11, 19, 16, 0))
            row = w.list_flight("ZZ999", "2026-11-19", "18:40", 0, "21:30",
                                60, "LHR", "CPH")
            w.run_until(utc(2026, 11, 20, 2, 0))
            self.assertIsNotNone(w.shown("traveller"))
            w.run_until(utc(2026, 11, 20, 3, 0))
            self.assertIsNone(w.shown("traveller"))
            self.assertEqual(w.row(row)["status"], "missed")
            lookups = [c for c in w.fa.calls if c[0] == "lookup"]
            self.assertLess(len(lookups), 16)       # it did not hammer


class Budget(unittest.TestCase):
    def test_the_cap_is_a_wall(self):
        with TemporaryDirectory() as tmp:
            w = World(tmp, utc(2026, 11, 19, 16, 0), cap_usd=0.05)
            w.list_flight("SK1516", "2026-11-19", "18:40", 0, "21:30", 60,
                          "LHR", "CPH")
            w.fa.add("one", "SK1516", "SAS1516", "LHR", "CPH",
                     sched_out=utc(2026, 11, 19, 18, 40),
                     off=utc(2026, 11, 19, 19, 5), on=utc(2026, 11, 19, 20, 38))
            w.run_until(utc(2026, 11, 19, 22, 0))
            self.assertLessEqual(w.cost(), 0.05)
            self.assertLessEqual(len(w.fa.calls), 10)
            refused = [r for r in apilog.recent(w.dir, 500)
                       if r["status"] == "budget"]
            self.assertTrue(refused)
            self.assertIn("monthly cap", refused[0]["error"])

    def test_positions_stop_first_so_take_off_and_landing_still_work(self):
        with TemporaryDirectory() as tmp:
            w = World(tmp, utc(2026, 11, 19, 16, 0), cap_usd=1.00)
            row = w.list_flight("SK1516", "2026-11-19", "18:40", 0, "21:30",
                                60, "LHR", "CPH")
            w.fa.add("one", "SK1516", "SAS1516", "LHR", "CPH",
                     sched_out=utc(2026, 11, 19, 18, 40),
                     off=utc(2026, 11, 19, 19, 5), on=utc(2026, 11, 19, 20, 38))
            # most of the month's budget is already gone
            for _ in range(162):
                apilog.record(w.dir, flightaware.SERVICE, "flight",
                              status=200, cost=0.005)
            w.run_until(utc(2026, 11, 19, 22, 0))
            self.assertEqual([c for c in w.fa.calls if c[0] == "position"], [])
            self.assertEqual(w.row(row)["status"], "done")
            self.assertIn("positions paused",
                          "\n".join(w.events(w.archived()[0])))


class WhoSeesWhat(unittest.TestCase):
    def test_a_flight_typed_into_one_dashboard_stays_on_that_frame(self):
        """How the tracker is tried out on a real flight without the
        family's frame showing a flight nobody they know is on."""
        with TemporaryDirectory() as tmp:
            w = World(tmp, utc(2026, 12, 3, 14, 50))
            w.fa.add("live", "BA117", "BAW117", "LHR", "JFK",
                     sched_out=utc(2026, 12, 3, 8, 20),
                     off=utc(2026, 12, 3, 8, 43), on=utc(2026, 12, 3, 15, 47))
            session, message = w.engine.start_manual("traveller", "ba 117", w.now)
            self.assertEqual(message, "Tracking BA117: LHR to JFK.")
            self.assertEqual(w.shown("traveller").fa_flight_id, "live")
            self.assertIsNone(w.shown("family"))
            w.run_until(utc(2026, 12, 3, 16, 0))
            self.assertEqual(w.shown("traveller").phase, LANDED)
            self.assertIsNone(w.shown("family"))
            w.run_until(utc(2026, 12, 3, 16, 30))
            self.assertIsNone(w.shown("traveller"))

    def test_an_unknown_number_never_reaches_a_frame(self):
        with TemporaryDirectory() as tmp:
            w = World(tmp, utc(2026, 12, 3, 14, 50))
            session, message = w.engine.start_manual("traveller", "ZZ999", w.now)
            self.assertIsNone(session)
            self.assertIn("ZZ999", message)
            self.assertIsNone(w.shown("traveller"))
            self.assertIsNone(w.engine.start_manual("traveller", "!!", w.now)[0])

    def test_removing_a_flight_from_the_list_ends_its_tracking(self):
        with TemporaryDirectory() as tmp:
            w = World(tmp, utc(2026, 11, 19, 17, 0))
            row = w.list_flight("SK1516", "2026-11-19", "18:40", 0, "21:30",
                                60, "LHR", "CPH")
            w.fa.add("one", "SK1516", "SAS1516", "LHR", "CPH",
                     sched_out=utc(2026, 11, 19, 18, 40))
            w.run_until(utc(2026, 11, 19, 17, 10))
            self.assertIsNotNone(w.shown("family"))
            w.registry.flight_delete("traveller", row)
            w.run_until(utc(2026, 11, 19, 17, 20))
            self.assertIsNone(w.shown("family"))

    def test_stopping_from_the_dashboard_is_not_undone_by_the_renderer(self):
        with TemporaryDirectory() as tmp:
            w = World(tmp, utc(2026, 12, 3, 14, 50))
            w.fa.add("live", "BA117", "BAW117", "LHR", "JFK",
                     sched_out=utc(2026, 12, 3, 8, 20),
                     off=utc(2026, 12, 3, 8, 43), on=utc(2026, 12, 3, 15, 47))
            w.engine.start_manual("traveller", "BA117", w.now)
            stale = w.shown("traveller")       # the renderer read it...
            w.engine.stop(tracking.manual_key("traveller"), "stopped")
            self.assertFalse(w.store.save(stale))   # ...and may not resurrect it
            self.assertIsNone(w.shown("traveller"))


class NightFlights(unittest.TestCase):
    """Taipei to Seoul left at 01:37 UTC with both frames in their night
    sleep. Neither woke until it was over."""

    def setUp(self):
        self.tmp = TemporaryDirectory()
        self.w = World(self.tmp.name, utc(2026, 11, 28, 22, 0))
        self.w.list_flight("CI260", "2026-11-29", "09:20", 480, "12:45", 540,
                           "TSA", "ICN")          # 01:20 UTC
        app = config.AppConfig(
            data_dir=self.w.dir, out_dir=self.w.dir, cache_dir=self.w.dir,
            user_agent="test/0.1", app_hosts=frozenset())
        self.api = DeviceAPI(app, self.w.registry)
        self.tenant = self.w.tenant("traveller")     # awake 07:00-23:00, London
        self.settings = config.for_tenant(app, self.tenant)

    def tearDown(self):
        self.tmp.cleanup()

    def sleep(self, now, view=None):
        return self.api._sleep_s(self.settings, self.tenant, "aa:bb", view, now)

    def test_a_sleeping_frame_wakes_for_the_flight(self):
        now = utc(2026, 11, 28, 23, 10)                  # 23:10 in London
        seconds, why = self.sleep(now)
        takeover = utc(2026, 11, 28, 23, 20)             # two hours before
        self.assertEqual(why, "asleep until a flight starts")
        self.assertEqual(now + seconds, takeover + 240)

    def test_with_no_flight_it_sleeps_until_morning(self):
        now = utc(2026, 11, 27, 23, 10)                  # the night before
        seconds, why = self.sleep(now)
        self.assertEqual(why, "asleep until morning")
        self.assertEqual(seconds, 6 * 3600)              # the firmware's cap

    def test_it_looks_again_soon_if_the_session_is_not_open_yet(self):
        seconds, why = self.sleep(utc(2026, 11, 28, 23, 21))
        self.assertEqual((seconds, why), (300, "flight about to start"))

    def test_a_tracked_flight_sets_the_pace_through_the_night(self):
        w = self.w
        w.fa.add("ci", "CI260", "CAL260", "TSA", "ICN",
                 sched_out=utc(2026, 11, 29, 1, 20),
                 off=utc(2026, 11, 29, 1, 37), on=utc(2026, 11, 29, 3, 39))
        w.now = utc(2026, 11, 28, 23, 21)
        w.run_until(utc(2026, 11, 29, 2, 30))
        view = w.shown("traveller").view(w.now)
        self.assertEqual(view.phase, AIRBORNE)
        seconds, why = self.sleep(w.now, view)           # 02:30 in London
        self.assertEqual(why, "tracking")
        self.assertLessEqual(seconds, 900)


class ApiLog(unittest.TestCase):
    def test_calls_costs_and_failures_add_up(self):
        with TemporaryDirectory() as tmp:
            d = Path(tmp)
            apilog.record(d, "flightaware", "flight", status=200, ms=120,
                          cost=0.005, flight="BA117")
            apilog.record(d, "flightaware", "position", status=200, cost=0.01)
            apilog.record(d, "flightaware", "flight", status=429, ms=80,
                          flight="BA117", error="Too Many Requests")
            apilog.record(d, "aerodatabox", "flight", status="error",
                          error="timed out")
            month = next(iter(apilog.usage(d).values()))
            self.assertEqual(month["flightaware:flight"]["calls"], 2)
            self.assertEqual(month["flightaware:flight"]["failed"], 1)
            self.assertIn("429", month["flightaware:flight"]["last_error"])
            self.assertEqual(month["aerodatabox:flight"]["failed"], 1)
            self.assertAlmostEqual(apilog.month_cost(d, "flightaware"), 0.015)
            self.assertEqual(apilog.month_cost(d, "aerodatabox"), 0)
            self.assertEqual(len(apilog.recent(d)), 4)
            self.assertEqual(len(apilog.recent(d, errors_only=True)), 2)


if __name__ == "__main__":
    unittest.main()
