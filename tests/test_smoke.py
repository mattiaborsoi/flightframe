"""Smoke tests: every design must produce a panel-legal image from junk data.

Deliberately offline — no network, no cached shapes, no history. If a renderer
only works when an API is up and the shape library has been fetched, it will
fail on the frame at 3am and nobody will know why.

The tracker itself is covered in test_tracking.py.

    python -m unittest discover tests -v
"""
from __future__ import annotations

import os
import time
import unittest
from datetime import datetime
from unittest import mock
from pathlib import Path
from tempfile import TemporaryDirectory

from flightframe import canvas, config, palette, units
from flightframe.render import DESIGNS, flight
from flightframe.tracking import AIRBORNE, LANDED, SCHEDULED, Session

M = units.METRIC


class NullShapes:
    """Stands in for the shape library with nothing cached and no network."""

    def get(self, _code):
        return None

    def resolve(self, _code):
        return "Unidentified"



def _flight(status: str, now: float | None = None) -> Session:
    """A London-New York session in the given phase, as FlightAware would
    have left it a minute ago."""
    now = now or time.time()
    s = Session(key="row1", flight_no="BA117", owner="t", created_at=now,
                fa_flight_id="BAW117-1-airline-1p", ident_iata="BA117",
                ident_icao="BAW117", airline_icao="BAW",
                origin={"iata": "LHR", "city": "London", "tz": "Europe/London"},
                destination={"iata": "JFK", "city": "New York",
                             "tz": "America/New_York"},
                registration="G-VIIF", aircraft_type="B772", phase=status,
                route_km=5546.0, last_try_at=now - 60, last_ok_at=now - 60)
    s.times = {"sched_out": now + 3600, "est_out": now + 3600,
               "sched_on": now + 9 * 3600, "est_on": now + 9 * 3600}
    if status != SCHEDULED:
        s.times.update(act_out=now - 4 * 3600, act_off=now - 4 * 3600 + 900,
                       est_on=now + 4 * 3600)
        s.position = {"lat": 52.0, "lon": -20.0, "alt_ft": 37_000.0,
                      "gs": 480.0, "heading": 280, "change": "-",
                      "ts": now - 120}
    if status == LANDED:
        s.times["act_on"] = now - 300
    return s

class PanelFormat(unittest.TestCase):
    def test_pack_roundtrip_and_verify(self):
        c = canvas.Canvas()
        c.text(100, 100, "hello")
        packed = palette.pack(palette.quantise(c.rasterise()))
        self.assertEqual(len(packed), palette.PACKED_BYTES)
        palette.verify(packed)

    def test_verify_rejects_illegal_index(self):
        # 0x4 is not a hardware ink; the firmware would drop the whole image.
        bad = bytes([0x44]) * palette.PACKED_BYTES
        with self.assertRaises(ValueError):
            palette.verify(bad)

    def test_verify_rejects_wrong_size(self):
        with self.assertRaises(ValueError):
            palette.verify(b"\x01" * 100)


class Units(unittest.TestCase):
    def test_km_helpers_are_not_interchangeable(self):
        """from_km takes km; distance takes nautical miles. Confusing them put
        Guam 22,275 km from London, beyond any distance on Earth."""
        self.assertAlmostEqual(M.from_km(12_028), 12_028, places=3)
        self.assertAlmostEqual(M.distance(6_495), 12_028, delta=2)
        self.assertAlmostEqual(units.AVIATION.from_km(12_028), 6_495, delta=2)

    def test_no_route_exceeds_earth(self):
        self.assertLess(M.from_km(12_028), 20_015)

    def test_short_city_always_terminates(self):
        """City shorteners must return on every input: the trace design's
        version once looped forever on 'La Rochelle/Île de Ré' and pinned
        the droplet at 100% CPU for an hour. The design is gone; the
        lesson guards its successor."""
        from flightframe.render.next import _short_city
        self.assertTrue(_short_city("La Rochelle/Île de Ré"))
        self.assertTrue(_short_city("Le Grand-Quevilly"))
        self.assertEqual(_short_city("Paisley, Renfrewshire"), "Paisley")


class Config(unittest.TestCase):
    def test_defaults_are_the_public_placeholder(self):
        """A fresh clone must never carry a real home location.

        The environment has to be cleared explicitly. Real variables correctly
        take precedence over the .env file, so inside a container with
        env_file set this test passed on a laptop and failed on the target —
        the code was right and the test was reading the deployment's own
        configuration back to itself.
        """
        drop = [k for k in os.environ if k.startswith(("HOME_", "RADIUS_",
                                                       "UNITS", "SECTION_"))]
        with mock.patch.dict(os.environ, {}, clear=False):
            for k in drop:
                os.environ.pop(k, None)
            with TemporaryDirectory() as tmp:
                s = config.load(env_file=Path(tmp) / "absent.env")
                self.assertTrue(s.is_default_location)
                self.assertEqual(s.label, config.DEFAULT_LABEL)
                self.assertEqual(round(s.lat, 4), config.DEFAULT_LAT)


class Renderers(unittest.TestCase):
    """Every design, rendered offline, packed, and verified."""

    def _check(self, c, name):
        with TemporaryDirectory() as tmp:
            written = canvas.render(c, Path(tmp), name)
            data = written["bin"].read_bytes()
            self.assertEqual(len(data), palette.PACKED_BYTES, name)
            palette.verify(data)

    def test_next_board_both_languages(self):
        from datetime import date, timedelta
        from flightframe.render import next as next_design
        flights = [{"flight_no": "BA560",
                    "date": (date.today() + timedelta(days=3)).isoformat(),
                    "dep_time": "09:40", "origin": "LHR",
                    "destination": "FCO", "aircraft": "A320neo",
                    "origin_city": "London", "destination_city": "Rome",
                    "arr_time": "13:10", "dep_terminal": "5",
                    "dep_gate": "A10", "delay_min": 25,
                    "registration": "G-TTNA",
                    "note": None, "status": "upcoming"}]
        for lang in ("en", "it"):
            with self.subTest(lang=lang):
                self._check(next_design.render(flights, name="Test",
                                               lang=lang), f"next-{lang}")
        self._check(next_design.render([], name="Test", lang="it"), "next-0")

    def test_aerodatabox_parsing(self):
        """The provider reads AeroDataBox's leg shape into our row fields,
        including a delay derived from revised-vs-scheduled times."""
        from unittest.mock import patch
        from flightframe import schedule
        leg = [{
            "departure": {"airport": {"iata": "LHR"},
                          "scheduledTime": {"local": "2026-08-22 08:20+01:00"},
                          "revisedTime": {"local": "2026-08-22 08:45+01:00"},
                          "terminal": "5", "gate": "A10"},
            "arrival": {"airport": {"iata": "VCE"},
                        "scheduledTime": {"local": "2026-08-22 11:40+02:00"}},
            "aircraft": {"reg": "G-TTNA", "model": "Airbus A320neo"},
        }]
        with patch.object(schedule.sources, "fetch", return_value=(200, leg, None)):
            out = schedule.scheduled_details("BA588", "2026-08-22", "k", "ua",
                                             provider="aerodatabox")
        self.assertEqual(out["dep_time"], "08:45")
        self.assertEqual(out["arr_time"], "11:40")
        self.assertEqual(out["delay_min"], 25)
        self.assertEqual(out["dep_terminal"], "5")
        self.assertEqual(out["dep_gate"], "A10")
        self.assertEqual(out["origin"], "LHR")
        self.assertEqual(out["destination"], "VCE")
        self.assertEqual(out["aircraft"], "Airbus A320neo")
        self.assertEqual(out["registration"], "G-TTNA")
        # airport UTC offsets ride along, per-date so DST is pre-applied
        self.assertEqual(out["dep_offset_min"], 60)
        self.assertEqual(out["arr_offset_min"], 120)
        # Red-eye disambiguation: for a date the flight number serves twice
        # (arriving AND departing), the leg departing that date wins, and
        # landing past midnight sets the day offset.
        legs2 = [
            {"departure": {"airport": {"iata": "CPH"},
                           "scheduledTime": {"local": "2026-11-18 23:20+01:00"}},
             "arrival": {"airport": {"iata": "ICN"},
                         "scheduledTime": {"local": "2026-11-19 19:00+09:00"}}},
            {"departure": {"airport": {"iata": "CPH"},
                           "scheduledTime": {"local": "2026-11-19 23:20+01:00"}},
             "arrival": {"airport": {"iata": "ICN"},
                         "scheduledTime": {"local": "2026-11-20 19:00+09:00"}}},
        ]
        with patch.object(schedule.sources, "fetch", return_value=(200, legs2, None)):
            out = schedule.scheduled_details("SK987", "2026-11-19", "k", "ua",
                                             provider="aerodatabox")
        self.assertEqual(out["dep_time"], "23:20")
        self.assertEqual(out["arr_day_offset"], 1)
        with patch.object(schedule.sources, "fetch", return_value=(204, None, None)):
            self.assertEqual(schedule.scheduled_details(
                "BA588", "2026-08-22", "k", "ua",
                provider="aerodatabox"), {})

    def test_schedule_line_converts_clocks(self):
        """A 12:31 Tampa departure reads 18:31 on an Italian frame."""
        from flightframe.cli import _schedule_line
        row = {"date": "2026-08-28", "dep_time": "12:31", "arr_time": "15:16",
               "origin": "TPA", "destination": "PHL",
               "dep_offset_min": -240, "arr_offset_min": -240}
        line = _schedule_line(row, {"tz": "Europe/Rome", "lang": "it"})
        self.assertEqual(
            line, "TPA 12:31 – PHL 15:16   ·   in Italia 18:31 – 21:16")
        # and without stored offsets, only the airports' clocks appear
        bare = dict(row, dep_offset_min=None)
        self.assertEqual(_schedule_line(bare, {"tz": "Europe/Rome"}),
                         "TPA 12:31 – PHL 15:16")

    def test_flight_estimated_from_the_schedule(self):
        """FlightAware silent, airline says EnRoute: the poster shows a
        clock-estimated flight and says that it is an estimate."""
        now = time.time()
        f = _flight(SCHEDULED, now)
        f.fa_flight_id, f.last_ok_at = None, None
        f.hint = {"dep": now - 3600, "arr": now + 3600, "status": "EnRoute",
                  "origin": "LHR", "destination": "IST"}
        view = f.view(now)
        self.assertEqual(view.phase, AIRBORNE)
        self.assertTrue(view.estimated)
        self.assertAlmostEqual(view.progress, 0.5, places=2)
        c = flight.render(f, label="Test", shapes=NullShapes(), units=M,
                          schedule_line="LHR 18:34 – IST 22:35")
        self._check(c, "estimated")
        svg = c.svg()
        self.assertIn("estimated from the schedule", svg)
        self.assertIn("no live data right now", svg)

    def test_waiting_poster_is_byte_stable(self):
        """Before take-off nothing on the poster may depend on the clock:
        the frame blits on hash change, and a ticking minute would force a
        30-second panel refresh of an unchanged screen every pass."""
        from datetime import timedelta
        f = _flight(SCHEDULED)
        at = datetime.now().astimezone()
        a = flight.render(f, label="Test", shapes=NullShapes(), units=M, now=at)
        b = flight.render(f, label="Test", shapes=NullShapes(), units=M,
                          now=at + timedelta(minutes=7))
        self.assertEqual(a.svg(), b.svg())

    def test_flight_every_state(self):
        for status in (SCHEDULED, AIRBORNE, LANDED):
            for lang in ("en", "it"):
                with self.subTest(status=status, lang=lang):
                    self._check(flight.render(
                        _flight(status), label="Test", shapes=NullShapes(),
                        units=M, lang=lang), status)

    def test_clock_times_are_the_airports_own(self):
        """The server runs on London time and the frame may hang in Italy;
        "landed at" used to print in the server's clock for both."""
        from datetime import timezone
        f = _flight(LANDED)
        landed = datetime(2026, 12, 3, 15, 47, tzinfo=timezone.utc).timestamp()
        f.times["act_on"] = landed
        svg = flight.render(f, label="Test", shapes=NullShapes(), units=M,
                            now=datetime.fromtimestamp(landed + 600,
                                                       timezone.utc)).svg()
        self.assertIn("Landed at 10:47 local time", svg)     # New York
        line = flight.schedule_line(f, "Europe/Rome", "it")
        self.assertIn("LHR", line)
        self.assertIn("in Italia", line)


class Tracking(unittest.TestCase):
    def test_cruise_is_cheaper_than_approach(self):
        """The whole point of the adaptive cadence."""
        now = time.time()
        cruise = _flight(AIRBORNE, now)
        approach = _flight(AIRBORNE, now)
        approach.times["est_on"] = now + 20 * 60
        self.assertGreater(cruise.view(now).panel_interval_s,
                           approach.view(now).panel_interval_s)
        self.assertLessEqual(approach.view(now).panel_interval_s, 600)

    def test_the_frame_looks_often_only_when_the_landing_is_close(self):
        """Every wake in the air is a repaint, so the pace follows the
        minutes left: half-hourly in cruise, five minutes at the end."""
        now = time.time()
        f = _flight(AIRBORNE, now)
        f.times["act_off"] = now - 3 * 3600
        paces = []
        for minutes_left in (300, 119, 44, 14, 3):
            f.times["est_on"] = now + minutes_left * 60
            paces.append(f.view(now).panel_interval_s // 60)
        self.assertEqual(paces, [30, 15, 10, 5, 5])

    def test_a_flight_past_its_estimate_is_watched_closely(self):
        """BA1454 on 3 Dec 2026 ran seven minutes past its estimate and the
        frame, told to come back in ten, showed the landing late."""
        now = time.time()
        f = _flight(AIRBORNE, now)
        f.times["est_on"] = now - 4 * 60
        self.assertTrue(f.view(now).overdue)
        self.assertEqual(f.view(now).panel_interval_s, 5 * 60)
        f.times["est_on"] = now - 50 * 60
        self.assertEqual(f.view(now).panel_interval_s, 10 * 60)

    def test_one_look_soon_after_take_off_on_a_long_flight(self):
        now = time.time()
        f = _flight(AIRBORNE, now)
        f.times["est_on"] = now + 8 * 3600
        f.times["act_off"] = now - 5 * 60
        self.assertEqual(f.view(now).panel_interval_s, 15 * 60)
        f.times["act_off"] = now - 40 * 60
        self.assertEqual(f.view(now).panel_interval_s, 30 * 60)

    def test_progress_stays_on_the_bar(self):
        now = time.time()
        f = _flight(AIRBORNE, now)
        f.times["est_on"] = now - 3600          # an hour overdue
        view = f.view(now)
        self.assertLess(view.progress, 1.0)
        self.assertTrue(view.overdue)
        self.assertIsNone(view.eta_minutes)


class DisplaySelection(unittest.TestCase):
    def test_set_get_and_reject(self):
        from flightframe.display import Selection
        with TemporaryDirectory() as tmp:
            sel = Selection(Path(tmp))
            self.assertEqual(sel.current(), "next")           # sane default
            self.assertTrue(sel.set("next")[0])
            self.assertEqual(sel.current(), "next")
            self.assertFalse(sel.set("nonsense")[0])
            self.assertFalse(sel.set("rose")[0])              # removed Sept 2026
            self.assertFalse(sel.set("flight")[0])            # tracker owns this
            self.assertEqual(sel.current(), "next")           # unchanged by failures

    def test_tracked_flight_overrides(self):
        from flightframe.display import Selection
        with TemporaryDirectory() as tmp:
            sel = Selection(Path(tmp))
            sel.set("next")
            self.assertEqual(sel.effective(tracking_active=False), "next")
            self.assertEqual(sel.effective(tracking_active=True), "flight")

    def test_corrupt_file_falls_back(self):
        from flightframe.display import Selection
        with TemporaryDirectory() as tmp:
            sel = Selection(Path(tmp))
            sel.path.write_text("{ not json")
            self.assertEqual(sel.current(), "next")


class DeviceTokens(unittest.TestCase):
    def test_token_is_64_lowercase_hex(self):
        """The firmware validates the shape (fp_device_token_valid) and
        silently discards anything else, then retries setup forever."""
        from flightframe.registry import Registry as Reg
        with TemporaryDirectory() as tmp:
            reg = Reg(Path(tmp) / "app.sqlite")
            reg.tenant_add("t1", "T", 51.5, -0.1, "L")
            token = reg.device_register("t1", "aa:bb:cc:dd:ee:ff", "test")
            self.assertRegex(token, r"^[0-9a-f]{64}$")

    def test_reregister_moves_and_rotates(self):
        """A frame re-provisioned with another tenant's secret must move,
        and its old bearer token must die with the move."""
        from flightframe.registry import Registry as Reg
        with TemporaryDirectory() as tmp:
            reg = Reg(Path(tmp) / "app.sqlite")
            reg.tenant_add("t1", "A", 51.5, -0.1, "L1")
            reg.tenant_add("t2", "B", 45.0, 9.0, "L2")
            tok1 = reg.device_register("t1", "aa:bb:cc:dd:ee:ff", "hw")
            tok2 = reg.device_register("t2", "aa:bb:cc:dd:ee:ff", "hw")
            self.assertIsNone(reg.device_by_token(tok1))
            self.assertEqual(reg.device_by_token(tok2)["tenant_id"], "t2")


class Registry(unittest.TestCase):
    def test_every_design_is_importable(self):
        import flightframe.render as r
        for d in DESIGNS:
            self.assertTrue(hasattr(r, d.name), d.name)

    def test_cli_and_web_agree(self):
        """These drifted once and the gallery silently lost a design."""
        from flightframe.cli import DESIGNS as cli_names
        from flightframe.web import DESIGNS as web_rows
        self.assertEqual(list(cli_names), [row[0] for row in web_rows])


class Names(unittest.TestCase):
    """One spelling per city and per aircraft, whichever source answered."""

    def test_city_normalisation(self):
        from flightframe import names
        cases = {
            ("Seoul-si", "GMP"): "Seoul", ("Seoul", "ICN"): "Seoul",
            ("Taipei City", "TSA"): "Taipei", ("Taoyuan City", "TPE"): "Taipei",
            (None, "TSA"): "Taipei",              # an override needs no text
            ("Roissy-en-France", "CDG"): "Paris",
            ("Bâle/Mulhouse", "BSL"): "Basel",
            ("Frankfurt-am-Main", None): "Frankfurt",
            ("Newcastle upon Tyne", None): "Newcastle",
            ("Kingston upon Hull", None): "Hull",
            ("Busan Metropolitan City", None): "Busan",
            ("Seoul Special City", None): "Seoul",
            ("Sapporo-shi", None): "Sapporo",
            ("Shanghai Shi", None): "Shanghai",
            ("Mexico City", None): "Mexico City",
            ("Ho Chi Minh City", None): "Ho Chi Minh City",
            ("Thành phố Hồ Chí Minh", None): "Ho Chi Minh City",
            ("Rio de Janeiro", None): "Rio de Janeiro",
            ("Santa Cruz de Tenerife", None): "Santa Cruz",
            ("Paisley, Renfrewshire", None): "Paisley",
            ("Milano", None): "Milan", ("Genève", "GVA"): "Geneva",
            ("Bergamo", "BGY"): "Bergamo",        # honest town, not "Milan"
            ("London", None): "London",
            (None, None): "", ("", "XXX"): "",
        }
        for (raw, iata), want in cases.items():
            with self.subTest(raw=raw, iata=iata):
                self.assertEqual(names.city(raw, iata), want)

    def test_same_city_from_two_sources(self):
        """The bug that motivated the module: the schedule API's municipality
        for Gimpo ("Seoul-si") and the route database's for Incheon
        ("Seoul") printed as two different cities on one board."""
        from flightframe import names
        self.assertEqual(names.city("Seoul-si", "GMP"),
                         names.city("Seoul", "ICN"))
        self.assertEqual(names.city("Taipei City", "TSA"),
                         names.city("Taipei", "TPE"))

    def test_short_city_bounded(self):
        from flightframe import names
        self.assertEqual(names.short_city("Santa Cruz de Tenerife"), "Santa Cruz")
        self.assertEqual(names.short_city("Frankfurt-am-Main"), "Frankfurt")
        self.assertTrue(names.short_city("La Rochelle/Île de Ré"))
        self.assertLessEqual(len(names.short_city("Antananarivo-Renivohitra", 10)), 10)

    def test_aircraft_styling(self):
        from flightframe import names
        self.assertEqual(names.aircraft("Airbus A320 NEO"), "Airbus A320neo")
        self.assertEqual(names.aircraft("Airbus A321 NEO"), "Airbus A321neo")
        self.assertEqual(names.aircraft("Airbus A330-900 NEO"), "Airbus A330-900")
        self.assertEqual(names.aircraft("Boeing 787-9 Dreamliner"), "Boeing 787-9")
        self.assertEqual(names.aircraft("Boeing 737 MAX 8"), "Boeing 737 MAX 8")
        self.assertEqual(names.aircraft("Boeing 737 MAX8"), "Boeing 737 MAX 8")
        self.assertEqual(names.aircraft("Airbus A320 (sharklets)"), "Airbus A320")
        self.assertIsNone(names.aircraft(None))

    def test_type_codes_for_shapes(self):
        """Schedule model names must reach the right silhouette."""
        from flightframe.render.next import _type_code
        for model, code in (("Airbus A320 NEO", "A20N"), ("Embraer 190", "E190"),
                            ("Embraer 175", "E75L"), ("Embraer E195-E2", "E295"),
                            ("Boeing 737-8", "B38M"), ("Boeing 737-800", "B738"),
                            ("Boeing 737-900", "B739"), ("Boeing 737 MAX 8", "B38M"),
                            ("Airbus A319neo", "A19N"), ("Airbus A321-200", "A321"),
                            ("Boeing 777-9", "B779"), ("Boeing 777-300ER", "B77W"),
                            ("Airbus A350-1000", "A35K"), ("Airbus A330-900", "A339"),
                            ("ATR 72-600", "AT76"), ("Bombardier CRJ-900", "CRJ9"),
                            ("De Havilland Dash 8-400", "DH8D"), ("A20N", "A20N")):
            with self.subTest(model=model):
                self.assertEqual(_type_code(model), code)

    def test_airline_table_knows_new_carriers(self):
        from flightframe import airlines
        self.assertEqual(airlines.lookup("CAL").name, "China Airlines")
        self.assertEqual(airlines.lookup("SZS").body, airlines.lookup("SAS").body)
        self.assertEqual(airlines.lookup(None, "Unknown Air").body, "white")

    def test_board_prints_one_spelling(self):
        """A Gimpo row and an Incheon row on the same board both say Seoul,
        and the API's "A320 NEO" prints as Airbus writes it."""
        from datetime import date, timedelta
        from flightframe.render import next as next_design
        def row(no, days, o, d, oc, dc, craft):
            return {"flight_no": no, "status": "upcoming",
                    "date": (date.today() + timedelta(days=days)).isoformat(),
                    "dep_time": "10:00", "arr_time": "12:00",
                    "origin": o, "destination": d,
                    "origin_city": oc, "destination_city": dc,
                    "aircraft": craft}
        flights = [row("SK1516", 2, "LHR", "CPH", "London", "Copenhagen",
                       "Airbus A320 NEO"),
                   row("SK987", 3, "CPH", "ICN", "Copenhagen", "Seoul",
                       "Airbus A350-900"),
                   row("CI261", 5, "GMP", "TSA", "Seoul-si", "Taipei City",
                       "Boeing 737-800"),
                   row("CI260", 9, "TSA", "GMP", "Taipei City", "Seoul-si",
                       "Boeing 737-800")]
        svg = next_design.render(flights, name="Test", lang="it").svg()
        self.assertNotIn("Seoul-si", svg)
        self.assertNotIn("Taipei City", svg)
        self.assertNotIn("A320 NEO", svg)
        self.assertIn("Seoul → Taipei", svg)
        self.assertIn("Taipei → Seoul", svg)
        self.assertIn("Copenhagen → Seoul", svg)
        self.assertIn("Airbus A320neo", svg)


class Callsigns(unittest.TestCase):
    """A zero-padded flight number must still reach the route database."""

    def test_unpad_only_strips_real_padding(self):
        from flightframe.sources import unpad_callsign
        self.assertEqual(unpad_callsign("BA0607"), "BA607")
        self.assertEqual(unpad_callsign("BAW0607"), "BAW607")
        self.assertEqual(unpad_callsign("U20123"), "U2123")
        for untouched in ("SK987", "F92538", "TK1986", "BA994", ""):
            with self.subTest(cs=untouched):
                self.assertIsNone(unpad_callsign(untouched))

    def test_route_falls_back_to_unpadded(self):
        """BA0607 sat "upcoming" through its whole takeover window: the
        route database answers "unknown callsign" to the padded number, so
        Tracker.start() returned None on every renderer pass, silently."""
        from unittest.mock import patch
        from tempfile import TemporaryDirectory
        from flightframe import sources
        answers = {
            "BA0607": {"response": "unknown callsign"},
            "BA607": {"response": {"flightroute": {
                "callsign_icao": "BAW607", "callsign_iata": "BA607",
                "airline": {"name": "British Airways", "icao": "BAW"},
                "origin": {"iata_code": "VCE", "latitude": 45.5,
                           "longitude": 12.35, "municipality": "Venice"},
                "destination": {"iata_code": "LHR", "latitude": 51.47,
                                "longitude": -0.46, "municipality": "London"}}}},
        }
        asked = []

        def fake_get(url, *a, **k):
            cs = url.rsplit("/", 1)[-1]
            asked.append(cs)
            return answers.get(cs)

        with TemporaryDirectory() as tmp:
            with patch.object(sources, "_get", fake_get):
                enricher = sources.Enricher(Path(tmp), "test/0.1")
                route = enricher.route("BA0607")
        self.assertIsNotNone(route)
        self.assertEqual(route["callsign_icao"], "BAW607")
        self.assertEqual(route["origin"]["iata_code"], "VCE")
        self.assertEqual(asked, ["BA0607", "BA607"])   # exact first, then bare


class ScheduleAirports(unittest.TestCase):
    def test_aerodatabox_captures_airport_coordinates(self):
        """The keyless route table is static and drifts a season behind
        (it still flew BA607 out of Pisa when the schedule said Venice);
        the dated schedule knows which field the aeroplane leaves from."""
        from unittest.mock import patch
        from flightframe import schedule
        leg = [{
            "departure": {"airport": {"iata": "VCE", "municipalityName": "Venice",
                                      "location": {"lat": 45.5053, "lon": 12.3519}},
                          "scheduledTime": {"local": "2026-09-14 17:05+02:00"}},
            "arrival": {"airport": {"iata": "LHR", "municipalityName": "London",
                                    "location": {"lat": 51.4706, "lon": -0.461941}},
                        "scheduledTime": {"local": "2026-09-14 18:25+01:00"}},
        }]
        with patch.object(schedule.sources, "fetch", lambda *a, **k: (200, leg, None)):
            out = schedule.scheduled_details("BA0607", "2026-09-14", "k", "ua",
                                             provider="aerodatabox")
        self.assertAlmostEqual(out["origin_lat"], 45.5053, places=4)
        self.assertAlmostEqual(out["origin_lon"], 12.3519, places=4)
        self.assertAlmostEqual(out["destination_lat"], 51.4706, places=4)
        self.assertEqual(out["origin"], "VCE")


class RefreshAccuracy(unittest.TestCase):
    """The five accuracy repairs of 15 Sep 2026."""

    def test_zero_offset_survives_the_refresh(self):
        """Heathrow in winter is +00:00. A truthiness test threw that away
        and left the flight with no departure instant at all."""
        from tempfile import TemporaryDirectory
        from flightframe.registry import Registry
        with TemporaryDirectory() as tmp:
            reg = Registry(Path(tmp) / "app.sqlite")
            reg.tenant_add("t1", "T", 51.5, -0.1, "L")
            fid = reg.flight_add("t1", "BA758", "2026-12-19")
            reg.flight_refresh(fid, {"dep_time": "13:40", "dep_offset_min": 0,
                                     "delay_min": 0}, 1000.0)
            row = reg.flights_for("t1")[0]
        self.assertEqual(row["dep_offset_min"], 0)
        self.assertEqual(row["delay_min"], 0)

    def test_withdrawn_gate_is_cleared(self):
        from tempfile import TemporaryDirectory
        from flightframe.registry import Registry
        with TemporaryDirectory() as tmp:
            reg = Registry(Path(tmp) / "app.sqlite")
            reg.tenant_add("t1", "T", 51.5, -0.1, "L")
            fid = reg.flight_add("t1", "BA758", "2026-12-19")
            reg.flight_refresh(fid, {"dep_gate": "A10", "delay_min": 25}, 1000.0)
            self.assertEqual(reg.flights_for("t1")[0]["dep_gate"], "A10")
            reg.flight_refresh(fid, {"dep_gate": None, "delay_min": None}, 2000.0)
            row = reg.flights_for("t1")[0]
        self.assertIsNone(row["dep_gate"])
        self.assertIsNone(row["delay_min"])

    def test_empty_answer_never_retries_faster_than_the_cadence(self):
        """An empty answer used to backdate a flat eleven hours, which on
        a departure day metered at twenty minutes meant a retry on every
        renderer pass: ten times the call volume, feeding a rate limit."""
        from unittest.mock import patch
        from datetime import date, datetime, timezone, timedelta
        from flightframe import schedule
        today = date.today().isoformat()
        dep = datetime.fromisoformat(f"{today} 17:05").replace(
            tzinfo=timezone(timedelta(minutes=120))).timestamp()

        class FakeReg:
            def __init__(self, row): self.row = row
            def flights_for(self, tid, **kw): return [dict(self.row)]
            def flight_refresh(self, fid, fields, now):
                self.row["last_refreshed"] = now

        reg = FakeReg({"id": 1, "flight_no": "BA0607", "date": today,
                       "origin": "VCE", "destination": "LHR",
                       "dep_time": "17:05", "dep_offset_min": 120,
                       "last_refreshed": dep - 12 * 3600})
        calls = []
        now = [dep - 6 * 3600]
        with patch.object(schedule, "scheduled_details",
                          lambda *a, **k: calls.append(now[0]) or {}), \
             patch.object(schedule.time, "sleep", lambda s: None):
            while now[0] < dep + 2 * 3600:
                schedule.refresh_due(reg, "t", "k", "/tmp", "ua", now=now[0],
                                     provider="aerodatabox")
                now[0] += 180
        self.assertLess(len(calls), 30, f"{len(calls)} calls in 8h is a storm")
        gaps = [b - a for a, b in zip(calls, calls[1:])]
        self.assertTrue(all(g >= 1180 for g in gaps),
                        f"retried faster than the 20-minute cadence: {gaps}")

    def test_a_broadcast_callsign_with_a_space_cannot_reach_a_url(self):
        """'BAW671 0' really flew overhead and cost the frame 60 render
        passes in a day."""
        from tempfile import TemporaryDirectory
        from unittest.mock import patch
        from flightframe import sources
        calls = []
        with TemporaryDirectory() as tmp:
            with patch.object(sources, "_get",
                              lambda url, *a, **k: calls.append(url)):
                enr = sources.Enricher(Path(tmp), "ua")
                self.assertIsNone(enr.route("BAW671 0"))
        self.assertEqual(calls, [], "a malformed callsign must not be fetched")

class MidnightDelay(unittest.TestCase):
    """A 23:50 departure put back to 00:20 belongs to the next day."""

    LEG = [{
        "departure": {"airport": {"iata": "CPH", "municipalityName": "Copenhagen",
                                  "location": {"lat": 55.6, "lon": 12.65}},
                      "scheduledTime": {"local": "2026-11-19 23:20+01:00"},
                      "revisedTime": {"local": "2026-11-20 00:05+01:00"}},
        "arrival": {"airport": {"iata": "ICN", "municipalityName": "Seoul",
                                "location": {"lat": 37.46, "lon": 126.44}},
                    "scheduledTime": {"local": "2026-11-20 19:00+09:00"}},
        "status": "Delayed",
    }]

    def _parse(self):
        from unittest.mock import patch
        from flightframe import schedule
        with patch.object(schedule.sources, "fetch", lambda *a, **k: (200, self.LEG, None)):
            return schedule.scheduled_details("SK987", "2026-11-19", "k", "ua",
                                              provider="aerodatabox")

    def test_delay_is_positive_across_midnight(self):
        """Subtracting clock faces made this 45-minute delay read as
        1,395 minutes EARLY."""
        self.assertEqual(self._parse()["delay_min"], 45)

    def test_departure_day_offset_is_recorded(self):
        out = self._parse()
        self.assertEqual(out["dep_time"], "00:05")
        self.assertEqual(out["dep_day_offset"], 1)

    def test_instants_land_on_the_right_day(self):
        from flightframe.schedule import dep_instant as _dep_instant, arr_instant as _arr_instant
        row = dict(self._parse(), date="2026-11-19")
        dep, arr = _dep_instant(row), _arr_instant(row)
        self.assertEqual(dep.isoformat(), "2026-11-20T00:05:00+01:00")
        self.assertEqual(arr.isoformat(), "2026-11-20T19:00:00+09:00")
        self.assertGreater(arr, dep)

    def test_refresh_survives_utc_midnight(self):
        """SK987 left Copenhagen at 23:20 and its schedule stopped being
        refreshed forty minutes later, at midnight UTC, with ten hours
        still to fly."""
        from datetime import datetime, timezone
        from flightframe import schedule
        row = {"date": "2026-11-19", "dep_time": "23:20", "dep_offset_min": 60,
               "arr_time": "19:00", "arr_offset_min": 540, "arr_day_offset": 1}
        at = lambda d, h, m: datetime(2026, 11, d, h, m,
                                      tzinfo=timezone.utc).timestamp()
        self.assertEqual(schedule.refresh_cadence(row, at(19, 23, 0)), 1200)
        self.assertEqual(schedule.refresh_cadence(row, at(20, 0, 30)), 1200)
        self.assertEqual(schedule.refresh_cadence(row, at(20, 9, 30)), 1200)
        self.assertIsNone(schedule.refresh_cadence(row, at(20, 11, 30)))
        # and it is cheap far ahead, tightening as the day approaches
        self.assertEqual(schedule.refresh_cadence(row, at(1, 12, 0)),
                         30 * 86400)
        self.assertEqual(schedule.refresh_cadence(row, at(15, 12, 0)),
                         12 * 3600)
        self.assertEqual(schedule.refresh_cadence(row, at(19, 6, 0)),
                         3 * 3600)


class CancelledOnTheGlass(unittest.TestCase):
    def test_a_cancelled_flight_says_so_instead_of_counting_down(self):
        from datetime import date, timedelta
        from flightframe.render import next as nx
        soon = (date.today() + timedelta(days=3)).isoformat()
        row = lambda st: {"flight_no": "BA758", "date": soon, "status": "upcoming",
                          "origin": "LHR", "destination": "BSL",
                          "origin_city": "London", "destination_city": "Basel",
                          "dep_time": "13:40", "arr_time": "16:25",
                          "airline_status": st}
        svg = nx.render([row("Canceled"), row("Expected")], name="T",
                        lang="it").svg()
        self.assertIn("CANCELLATO", svg)
        en = nx.render([row("Canceled")], name="T", lang="en").svg()
        self.assertIn("CANCELLED", en)
        # an untouched flight still counts down
        ok = nx.render([row("Expected")], name="T", lang="en").svg()
        self.assertNotIn("CANCELLED", ok)
        self.assertIn("3 DAYS", ok)


if __name__ == "__main__":
    unittest.main()
